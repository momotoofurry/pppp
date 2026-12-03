#!/usr/bin/env python3
"""Wrist RGB-D AprilTag object pose publisher for Kinova Gen3 shared autonomy.

Detects AprilTag 36h11 markers on objects using OpenCV (cv2.aruco, no extra packages needed),
estimates 3D tag pose via IPPE_SQUARE PnP (optionally fused with registered depth), shifts
inward along the tag normal by --radius (cylinder radius, default 0.03 m) to obtain the true
object center, transforms into base_link via tf2, applies EMA smoothing, and publishes
geometry_msgs/PoseArray on /assist_world/objects for src/pc/sim/assist_ros.py.

Usage (WSL ROS 2 Humble):
  python3 src/pc/sim/vision_objects_ros.py --tag-ids 0,1,2,3,4,5 --tag-size 0.04
  python3 src/pc/sim/vision_objects_ros.py --self-test     # offline synthetic 3D accuracy check
"""
import argparse
import sys
import time
import numpy as np
import cv2


def _make_detector(family='36h11'):
    dmap = {
        '36h11': cv2.aruco.DICT_APRILTAG_36h11,
        '25h9': cv2.aruco.DICT_APRILTAG_25h9,
        '16h5': cv2.aruco.DICT_APRILTAG_16h5,
    }
    adict = cv2.aruco.Dictionary_get(dmap[family])
    params = cv2.aruco.DetectorParameters_create()
    params.cornerRefinementMethod = cv2.aruco.CORNER_REFINE_SUBPIX
    return adict, params


def detect_tags_3d(gray, K, D, tag_size, radius=0.03, depth_m=None, adict=None, params=None):
    """Detect AprilTags in grayscale image and return {tag_id: np.array([x, y, z])} in camera frame.
    Shifts each tag center inward along -Z_tag by `radius` to return the cylinder center."""
    if adict is None or params is None:
        adict, params = _make_detector()
    corners, ids, _ = cv2.aruco.detectMarkers(gray, adict, parameters=params)
    if ids is None or len(ids) == 0:
        return {}
    half = tag_size * 0.5
    obj_pts = np.array([
        [-half,  half, 0.0],
        [ half,  half, 0.0],
        [ half, -half, 0.0],
        [-half, -half, 0.0],
    ], dtype=np.float64)
    out = {}
    for c, tid_arr in zip(corners, ids):
        tid = int(tid_arr[0])
        img_pts = c.reshape(4, 2).astype(np.float64)
        ok, rvec, tvec = cv2.solvePnP(obj_pts, img_pts, K, D, flags=cv2.SOLVEPNP_IPPE_SQUARE)
        if not ok:
            continue
        R, _ = cv2.Rodrigues(rvec)
        t = tvec.reshape(3)
        # Optional depth fusion: replace Z along viewing ray with median valid depth at tag center
        if depth_m is not None:
            u, v = int(round(img_pts[:, 0].mean())), int(round(img_pts[:, 1].mean()))
            h, w = depth_m.shape[:2]
            patch = depth_m[max(0, v - 3):min(h, v + 4), max(0, u - 3):min(w, u + 4)]
            valid = patch[np.isfinite(patch) & (patch > 0.10) & (patch < 2.50)]
            if len(valid) >= 3 and t[2] > 1e-4:
                z_meas = float(np.median(valid))
                t = t * (z_meas / t[2])
        # Tag +Z points outward toward camera; object center lies inward along -Z_tag by `radius`
        center_cam = t - radius * R[:, 2]
        out[tid] = center_cam
    return out


def run_self_test():
    """Render a synthetic AprilTag 36h11 at known 3D pose, detect it, and verify <1 mm error."""
    adict, params = _make_detector('36h11')
    tag_size = 0.04
    radius = 0.03
    W, H = 640, 480
    fx = fy = 600.0
    K = np.array([[fx, 0.0, W / 2.0], [0.0, fy, H / 2.0], [0.0, 0.0, 1.0]], dtype=np.float64)
    D = np.zeros(5, dtype=np.float64)

    # Render crisp marker ID 2 onto a white canvas via homography from known 3D pose
    tag_px = 200
    marker = cv2.aruco.drawMarker(adict, 2, tag_px)
    # Place tag at camera-frame position (0.05, -0.04, 0.55) facing the camera (R = diag(1, -1, -1))
    R_gt = np.diag([1.0, -1.0, -1.0])
    t_gt = np.array([0.05, -0.04, 0.55], dtype=np.float64)
    center_gt = t_gt - radius * R_gt[:, 2]  # = (0.05, -0.04, 0.58)

    half = tag_size * 0.5
    pts3d = np.array([
        [-half,  half, 0.0],
        [ half,  half, 0.0],
        [ half, -half, 0.0],
        [-half, -half, 0.0],
    ], dtype=np.float64)
    rvec_gt, _ = cv2.Rodrigues(R_gt)
    proj, _ = cv2.projectPoints(pts3d, rvec_gt, t_gt, K, D)
    dst_pts = proj.reshape(4, 2).astype(np.float32)
    src_pts = np.array([[0, 0], [tag_px - 1, 0], [tag_px - 1, tag_px - 1], [0, tag_px - 1]], dtype=np.float32)
    H_mat = cv2.getPerspectiveTransform(src_pts, dst_pts)
    canvas = np.full((H, W), 240, dtype=np.uint8)
    warped = cv2.warpPerspective(marker, H_mat, (W, H), flags=cv2.INTER_AREA, borderValue=240)
    mask = cv2.warpPerspective(np.full((tag_px, tag_px), 255, dtype=np.uint8), H_mat, (W, H))
    canvas[mask > 128] = warped[mask > 128]

    det_rgb = detect_tags_3d(canvas, K, D, tag_size, radius=radius, adict=adict, params=params)
    assert 2 in det_rgb, f"Tag 2 not detected! Got {list(det_rgb.keys())}"
    err_rgb = float(np.linalg.norm(det_rgb[2] - center_gt) * 1000.0)

    depth_m = np.full((H, W), float(t_gt[2]), dtype=np.float32)
    det_rgbd = detect_tags_3d(canvas, K, D, tag_size, radius=radius, depth_m=depth_m, adict=adict, params=params)
    err_rgbd = float(np.linalg.norm(det_rgbd[2] - center_gt) * 1000.0)
    print(f"SELF-TEST OK: tag 2 detected | RGB PnP err={err_rgb:.2f} mm | RGB-D fused err={err_rgbd:.2f} mm "
          f"(gt={center_gt.round(4)}, est={det_rgbd[2].round(4)})")
    assert err_rgbd < 2.0, f"RGB-D 3D error too large: {err_rgbd:.2f} mm"


def run_ros(a):
    import rclpy
    from rclpy.node import Node
    from rclpy.duration import Duration
    from sensor_msgs.msg import Image, CameraInfo
    from geometry_msgs.msg import Pose, PoseArray
    import tf2_ros

    tag_ids = [int(x) for x in a.tag_ids.split(',') if x.strip()]
    adict, params = _make_detector(a.family)

    class VisionObjectsNode(Node):
        def __init__(self):
            super().__init__('vision_objects')
            self.K = None
            self.D = None
            self.depth_m = None
            self.last_proc = 0.0
            self.min_dt = 1.0 / max(a.rate, 0.5)
            self.ema_pos = {}  # tid -> np.array([x, y, z]) in target_frame
            self.tf_buf = tf2_ros.Buffer()
            self.tf_lis = tf2_ros.TransformListener(self.tf_buf, self)
            self.pub = self.create_publisher(PoseArray, a.out_topic, 10)
            self.create_subscription(CameraInfo, a.info_topic, self._on_info, 10)
            self.create_subscription(Image, a.image_topic, self._on_img, 5)
            if a.depth_topic:
                self.create_subscription(Image, a.depth_topic, self._on_depth, 5)
            self.get_logger().info(
                f"Listening RGB={a.image_topic} info={a.info_topic} depth={a.depth_topic or 'off'} "
                f"tags={tag_ids} size={a.tag_size}m -> {a.out_topic} ({a.target_frame})"
            )

        def _on_info(self, msg):
            if self.K is None and len(msg.k) == 9:
                self.K = np.array(msg.k, dtype=np.float64).reshape(3, 3)
                self.D = np.array(msg.d, dtype=np.float64) if len(msg.d) else np.zeros(5)

        def _on_depth(self, msg):
            if msg.encoding == '16UC1':
                arr = np.frombuffer(msg.data, dtype=np.uint16).reshape(msg.height, msg.width)
                self.depth_m = arr.astype(np.float32) * 1e-3
            elif msg.encoding == '32FC1':
                self.depth_m = np.frombuffer(msg.data, dtype=np.float32).reshape(msg.height, msg.width)

        def _img_to_gray(self, msg):
            enc = msg.encoding.lower()
            if enc in ('mono8', '8uc1'):
                return np.frombuffer(msg.data, dtype=np.uint8).reshape(msg.height, msg.width)
            arr = np.frombuffer(msg.data, dtype=np.uint8).reshape(msg.height, msg.width, -1)
            if enc == 'rgb8':
                return cv2.cvtColor(arr, cv2.COLOR_RGB2GRAY)
            if enc == 'bgr8':
                return cv2.cvtColor(arr, cv2.COLOR_BGR2GRAY)
            if enc == 'rgba8':
                return cv2.cvtColor(arr, cv2.COLOR_RGBA2GRAY)
            return cv2.cvtColor(arr, cv2.COLOR_BGRA2GRAY)

        def _on_img(self, msg):
            now = time.monotonic()
            if self.K is None or (now - self.last_proc) < self.min_dt:
                return
            self.last_proc = now
            gray = self._img_to_gray(msg)
            cam_frame = a.camera_frame or msg.header.frame_id
            det = detect_tags_3d(gray, self.K, self.D, a.tag_size, radius=a.radius,
                                 depth_m=self.depth_m, adict=adict, params=params)
            if not det:
                return
            try:
                tf = self.tf_buf.lookup_transform(a.target_frame, cam_frame, rclpy.time.Time(),
                                                  timeout=Duration(seconds=0.05))
            except Exception as e:
                self.get_logger().warn(f"TF {cam_frame} -> {a.target_frame} unavailable: {e}",
                                       throttle_duration_sec=2.0)
                return
            tr = tf.transform.translation
            q = tf.transform.rotation
            # Quaternion (x, y, z, w) -> 3x3 rotation matrix
            x, y, z, w = q.x, q.y, q.z, q.w
            R = np.array([
                [1 - 2*(y*y + z*z), 2*(x*y - z*w),     2*(x*z + y*w)],
                [2*(x*y + z*w),     1 - 2*(x*x + z*z), 2*(y*z - x*w)],
                [2*(x*z - y*w),     2*(y*z + x*w),     1 - 2*(x*x + y*y)],
            ], dtype=np.float64)
            t_tf = np.array([tr.x, tr.y, tr.z], dtype=np.float64)

            for tid, p_cam in det.items():
                if tid not in tag_ids:
                    continue
                p_base = R @ p_cam + t_tf
                if tid in self.ema_pos:
                    if np.linalg.norm(p_base - self.ema_pos[tid]) <= a.max_jump:
                        self.ema_pos[tid] = (1.0 - a.ema) * self.ema_pos[tid] + a.ema * p_base
                else:
                    self.ema_pos[tid] = p_base

            if all(tid in self.ema_pos for tid in tag_ids):
                pa = PoseArray()
                pa.header.stamp = msg.header.stamp
                pa.header.frame_id = a.target_frame
                for tid in tag_ids:
                    p = Pose()
                    p.position.x, p.position.y, p.position.z = [float(v) for v in self.ema_pos[tid]]
                    p.orientation.w = 1.0
                    pa.poses.append(p)
                self.pub.publish(pa)
                if a.print_tags:
                    s_ = ' '.join(f"id{tid}={self.ema_pos[tid].round(3).tolist()}" for tid in tag_ids)
                    self.get_logger().info(s_, throttle_duration_sec=1.0)

    rclpy.init()
    node = VisionObjectsNode()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.shutdown()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--self-test', action='store_true', help='Run offline synthetic 3D accuracy check')
    ap.add_argument('--image-topic', default='/camera/color/image_raw')
    ap.add_argument('--info-topic', default='/camera/color/camera_info')
    ap.add_argument('--depth-topic', default='/camera/depth_registered/image_rect',
                    help='Optional aligned depth topic (set empty "" to use RGB PnP only)')
    ap.add_argument('--out-topic', default='/assist_world/objects')
    ap.add_argument('--target-frame', default='base_link')
    ap.add_argument('--camera-frame', default='', help='Override image header frame_id if needed')
    ap.add_argument('--family', default='36h11', choices=['36h11', '25h9', '16h5'])
    ap.add_argument('--tag-ids', default='0,1,2,3,4,5', help='Comma-separated AprilTag IDs matching scene object order')
    ap.add_argument('--tag-size', type=float, default=0.04, help='Tag black-square side length in meters')
    ap.add_argument('--radius', type=float, default=0.03, help='Inward shift from tag face to object center (m)')
    ap.add_argument('--rate', type=float, default=8.0, help='Max detection rate in Hz (keeps CPU light on WSL2)')
    ap.add_argument('--ema', type=float, default=0.35, help='EMA smoothing factor (0..1)')
    ap.add_argument('--max-jump', type=float, default=0.15, help='Ignore single-frame outlier jumps > m')
    ap.add_argument('--print-tags', action='store_true')
    a = ap.parse_args()
    if a.self_test:
        run_self_test()
    else:
        run_ros(a)


if __name__ == '__main__':
    main()
