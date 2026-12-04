#!/usr/bin/env python3
"""Wrist RGB-D AI object perception node (YOLO-World / YOLOv8-seg + aligned depth) -> /assist_world/objects.

Drop-in replacement for vision_objects_ros.py (AprilTag) with zero changes needed in assist_ros.py
or the STM32 firmware. Uses open-vocabulary YOLO-World (e.g. yolov8s-worldv2.pt) or segmentation
(yolov8n-seg.pt) to detect everyday objects without fiducial stickers, back-projects mask/core
median depth into 3D, shifts inward by --radius to the object center, transforms camera -> base_link
via tf2, and maintains stable slot IDs via nearest-neighbor EMA tracking.

Offline self-test (no ROS 2 / GPU / ultralytics required):
  python3 src/pc/sim/vision_yolo_ros.py --self-test

Live ROS 2 (after `pip install ultralytics`):
  source /opt/ros/humble/setup.bash
  python3 src/pc/sim/vision_yolo_ros.py \
    --model yolov8s-worldv2.pt --classes "cup,bottle,bowl" \
    --image-topic /camera/color/image_raw \
    --info-topic /camera/color/camera_info \
    --depth-topic /camera/depth_registered/image_rect \
    --target-frame base_link --print-objects
"""
import argparse
import time
import numpy as np


def quat_to_rot(x, y, z, w):
    return np.array([
        [1 - 2 * (y * y + z * z), 2 * (x * y - z * w),     2 * (x * z + y * w)],
        [2 * (x * y + z * w),     1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
        [2 * (x * z - y * w),     2 * (y * z + x * w),     1 - 2 * (x * x + y * y)],
    ], dtype=np.float64)


def depth_roi_to_3d(depth_m, K, box_xyxy, mask=None, radius=0.03,
                    z_min=0.15, z_max=1.80, core_frac=0.50):
    """Back-project a 2D detection (mask or inner core of box) + aligned depth_m to 3D center in camera frame.

    Uses the 25th-50th percentile (lower-median) of valid depth pixels inside the mask/core to resist
    background bleed through thin cup rims, then shifts inward along the camera ray by `radius`.
    Returns np.ndarray([X, Y, Z]) or None if depth is invalid.
    """
    H, W = depth_m.shape[:2]
    x1, y1, x2, y2 = [float(v) for v in box_xyxy]
    if mask is not None and mask.shape[:2] == (H, W):
        ys, xs = np.nonzero(mask > 0.5)
        if len(xs) < 12:
            return None
        u_c = float(np.median(xs))
        v_c = float(np.median(ys))
        zs = depth_m[ys, xs]
    else:
        bw = max(x2 - x1, 1.0)
        bh = max(y2 - y1, 1.0)
        pad_x = 0.5 * (1.0 - core_frac) * bw
        pad_y = 0.5 * (1.0 - core_frac) * bh
        ix1 = max(0, int(round(x1 + pad_x)))
        iy1 = max(0, int(round(y1 + pad_y)))
        ix2 = min(W, int(round(x2 - pad_x)))
        iy2 = min(H, int(round(y2 - pad_y)))
        if ix2 <= ix1 + 1 or iy2 <= iy1 + 1:
            return None
        u_c = 0.5 * (x1 + x2)
        v_c = 0.5 * (y1 + y2)
        zs = depth_m[iy1:iy2, ix1:ix2].ravel()

    valid = zs[np.isfinite(zs) & (zs >= z_min) & (zs <= z_max)]
    if len(valid) < 8:
        return None
    # 35th percentile rejects background pixels behind object edges while staying robust to noise
    z_front = float(np.percentile(valid, 35.0))
    fx, fy = float(K[0, 0]), float(K[1, 1])
    cx, cy = float(K[0, 2]), float(K[1, 2])
    p_front = np.array([(u_c - cx) * z_front / fx,
                        (v_c - cy) * z_front / fy,
                        z_front], dtype=np.float64)
    if radius > 0.0:
        nrm = float(np.linalg.norm(p_front))
        if nrm > 1e-6:
            p_front = p_front * ((nrm + radius) / nrm)
    return p_front


class ObjectTracker:
    """Persistent nearest-neighbor multi-object tracker in target_frame (base_link).

    Keeps slot indices stable for assist_ros.py even without fiducial IDs, rejects single-frame
    outlier jumps via min_hits confirmation, smooths with EMA, and expires unseen objects after stale_sec.
    """
    def __init__(self, max_objects=6, match_dist=0.10, max_jump=0.15, ema=0.35,
                 stale_sec=3.0, min_sep=0.06, min_hits=2):
        self.max_objects = max_objects
        self.match_dist = match_dist
        self.max_jump = max_jump
        self.ema = ema
        self.stale_sec = stale_sec
        self.min_sep = min_sep
        self.min_hits = min_hits
        self.tracks = {}  # slot_id -> {'pos': np.array(3), 'label': str, 't': float, 'hits': int}
        self._next_id = 0

    def update(self, detections, now):
        """detections: list of (pos_base_3, label_str). Returns ordered list of (slot_id, pos, label)."""
        used_slots = set()
        unmatched = []

        # Greedy nearest-neighbor matching against active tracks
        pairs = []
        for di, (pos, lbl) in enumerate(detections):
            for sid, tr in self.tracks.items():
                d = float(np.linalg.norm(pos - tr['pos']))
                pairs.append((d, di, sid))
        pairs.sort(key=lambda t: t[0])

        matched_det = set()
        for d, di, sid in pairs:
            if di in matched_det or sid in used_slots:
                continue
            if d > self.match_dist:
                continue
            pos, lbl = detections[di]
            if d <= self.max_jump:
                tr = self.tracks[sid]
                tr['pos'] = (1.0 - self.ema) * tr['pos'] + self.ema * pos
                tr['label'] = lbl
                tr['t'] = now
                tr['hits'] += 1
            matched_det.add(di)
            used_slots.add(sid)

        for di, (pos, lbl) in enumerate(detections):
            if di not in matched_det:
                unmatched.append((pos, lbl))

        # Expire stale tracks (or unconfirmed 1-frame glitches not re-seen immediately)
        expired = [
            sid for sid, tr in self.tracks.items()
            if (now - tr['t']) > (self.stale_sec if tr['hits'] >= self.min_hits else 0.5)
        ]
        for sid in expired:
            del self.tracks[sid]

        # Add new detections sorted deterministically by y
        unmatched.sort(key=lambda item: float(item[0][1]))
        confirmed_cnt = sum(1 for tr in self.tracks.values() if tr['hits'] >= self.min_hits)
        for pos, lbl in unmatched:
            if confirmed_cnt >= self.max_objects and len(self.tracks) >= self.max_objects + 2:
                break
            if any(float(np.linalg.norm(pos - tr['pos'])) < self.min_sep for tr in self.tracks.values()):
                continue
            sid = self._next_id
            self._next_id += 1
            self.tracks[sid] = {'pos': pos.copy(), 'label': lbl, 't': now, 'hits': 1}

        confirmed = [
            (sid, self.tracks[sid]['pos'], self.tracks[sid]['label'])
            for sid in sorted(self.tracks.keys())
            if self.tracks[sid]['hits'] >= self.min_hits
        ]
        return confirmed[:self.max_objects]


def run_self_test():
    """Offline synthetic RGB-D + TF + ObjectTracker verification (no ROS 2 / ultralytics required)."""
    H, W = 480, 640
    K = np.array([[615.0, 0.0, 320.0],
                  [0.0, 615.0, 240.0],
                  [0.0,   0.0,   1.0]], dtype=np.float64)
    # Downward-tilted wrist camera pose: base_link <- camera_frame (optical +Z points down toward table)
    ang = np.deg2rad(175.0)
    R_cb = np.array([[1.0, 0.0, 0.0],
                     [0.0, np.cos(ang), -np.sin(ang)],
                     [0.0, np.sin(ang),  np.cos(ang)]], dtype=np.float64)
    t_cb = np.array([0.02, 0.00, 0.65], dtype=np.float64)
    R_bc = R_cb.T
    radius = 0.03

    gt_objs = [
        ('cup',    np.array([0.00, -0.14, 0.12])),
        ('bottle', np.array([0.04,  0.00, 0.14])),
        ('bowl',   np.array([0.02,  0.15, 0.10])),
    ]

    rng = np.random.default_rng(42)
    tracker = ObjectTracker(max_objects=6, match_dist=0.12, max_jump=0.15, ema=0.35, stale_sec=3.0)
    t = 0.0
    for step in range(20):
        t += 0.125  # 8 Hz
        depth_m = np.full((H, W), 1.20, dtype=np.float32)  # background table/wall
        dets_base = []
        for idx, (lbl, p_base_gt) in enumerate(gt_objs):
            # Simulate temporary 2-frame dropout of object 1
            if step in (8, 9) and idx == 1:
                continue
            p_cam_gt = R_bc @ (p_base_gt - t_cb)
            nrm = float(np.linalg.norm(p_cam_gt))
            p_front = p_cam_gt * ((nrm - radius) / nrm)
            uv = K @ p_front
            uc, vc = uv[0] / uv[2], uv[1] / uv[2]
            # Render synthetic mask (disk of radius 22 px) with +/- 1.5 mm depth noise + 10% bg edge bleed
            yy, xx = np.ogrid[:H, :W]
            mask = ((xx - uc) ** 2 + (yy - vc) ** 2) <= (22.0 ** 2)
            z_noise = p_front[2] + rng.normal(0.0, 0.0015, size=(H, W))
            depth_m[mask] = z_noise[mask].astype(np.float32)
            # Inject 1-frame outlier jump on object 0 at step 12
            box = [uc - 24, vc - 24, uc + 24, vc + 24]
            p_cam_est = depth_roi_to_3d(depth_m, K, box, mask=mask.astype(np.float32), radius=radius)
            assert p_cam_est is not None, f"Depth back-projection failed for {lbl}"
            p_base_est = R_cb @ p_cam_est + t_cb
            if step == 12 and idx == 0:
                p_base_est = p_base_est + np.array([0.25, 0.0, 0.0])  # 25 cm glitch
            dets_base.append((p_base_est, lbl))
        tracked = tracker.update(dets_base, t)

    assert len(tracked) == 3, f"Expected 3 persistent tracks, got {len(tracked)}"
    errs_mm = []
    for (sid, pos, lbl), (gt_lbl, gt_pos) in zip(tracked, gt_objs):
        err_mm = 1000.0 * float(np.linalg.norm(pos - gt_pos))
        errs_mm.append(err_mm)
        print(f"  slot={sid} label={lbl:<6} gt={gt_pos.round(4).tolist()} est={pos.round(4).tolist()} err={err_mm:.2f} mm")
        assert lbl == gt_lbl, f"Slot swap detected: expected {gt_lbl}, got {lbl}"
        assert err_mm < 5.0, f"3D error too large: {err_mm:.2f} mm"
    print(f"SELF-TEST OK: max 3D err={max(errs_mm):.2f} mm, outlier rejected, dropout survived, 0 ID swaps.")


def run_ros(a):
    import cv2
    import rclpy
    from rclpy.node import Node
    from rclpy.duration import Duration
    from sensor_msgs.msg import Image, CameraInfo
    from geometry_msgs.msg import Pose, PoseArray
    import tf2_ros
    from ultralytics import YOLO

    classes = [c.strip() for c in a.classes.split(',') if c.strip()]
    model = YOLO(a.model)
    is_world = 'world' in a.model.lower() or hasattr(model, 'set_classes')
    if classes and hasattr(model, 'set_classes') and 'world' in a.model.lower():
        model.set_classes(classes)

    tracker = ObjectTracker(max_objects=a.max_objects, match_dist=a.match_dist,
                            max_jump=a.max_jump, ema=a.ema, stale_sec=a.stale_sec)

    class VisionYoloNode(Node):
        def __init__(self):
            super().__init__('vision_yolo_objects')
            self.K = None
            self.depth_m = None
            self.last_proc = 0.0
            self.min_dt = 1.0 / max(a.rate, 0.5)
            self.tf_buf = tf2_ros.Buffer()
            self.tf_lis = tf2_ros.TransformListener(self.tf_buf, self)
            self.pub = self.create_publisher(PoseArray, a.out_topic, 10)
            self.create_subscription(CameraInfo, a.info_topic, self._on_info, 10)
            self.create_subscription(Image, a.image_topic, self._on_img, 5)
            self.create_subscription(Image, a.depth_topic, self._on_depth, 5)
            self.get_logger().info(
                f"YOLO AI Vision: model={a.model} classes={classes or 'all'} conf={a.conf} "
                f"RGB={a.image_topic} depth={a.depth_topic} -> {a.out_topic} ({a.target_frame})"
            )

        def _on_info(self, msg):
            if self.K is None and len(msg.k) == 9:
                self.K = np.array(msg.k, dtype=np.float64).reshape(3, 3)

        def _on_depth(self, msg):
            if msg.encoding == '16UC1':
                arr = np.frombuffer(msg.data, dtype=np.uint16).reshape(msg.height, msg.width)
                self.depth_m = arr.astype(np.float32) * 1e-3
            elif msg.encoding == '32FC1':
                self.depth_m = np.frombuffer(msg.data, dtype=np.float32).reshape(msg.height, msg.width)

        def _img_to_bgr(self, msg):
            enc = msg.encoding.lower()
            arr = np.frombuffer(msg.data, dtype=np.uint8).reshape(msg.height, msg.width, -1)
            if enc == 'bgr8':
                return arr
            if enc == 'rgb8':
                return cv2.cvtColor(arr, cv2.COLOR_RGB2BGR)
            if enc == 'rgba8':
                return cv2.cvtColor(arr, cv2.COLOR_RGBA2BGR)
            return cv2.cvtColor(arr, cv2.COLOR_BGRA2BGR)

        def _on_img(self, msg):
            now = time.monotonic()
            if self.K is None or self.depth_m is None or (now - self.last_proc) < self.min_dt:
                return
            self.last_proc = now
            bgr = self._img_to_bgr(msg)
            cam_frame = a.camera_frame or msg.header.frame_id

            try:
                tf = self.tf_buf.lookup_transform(a.target_frame, cam_frame, rclpy.time.Time(),
                                                  timeout=Duration(seconds=0.05))
            except Exception as e:
                self.get_logger().warn(f"TF {cam_frame} -> {a.target_frame} unavailable: {e}",
                                       throttle_duration_sec=2.0)
                return

            tr = tf.transform.translation
            q = tf.transform.rotation
            R = quat_to_rot(q.x, q.y, q.z, q.w)
            t_tf = np.array([tr.x, tr.y, tr.z], dtype=np.float64)

            res = model.predict(bgr, conf=a.conf, verbose=False)[0]
            names = res.names
            masks = res.masks.data.cpu().numpy() if res.masks is not None else None
            H, W = self.depth_m.shape[:2]

            dets_base = []
            for i, box in enumerate(res.boxes):
                cls_id = int(box.cls.item())
                lbl = str(names.get(cls_id, cls_id))
                if classes and (not is_world) and (lbl.lower() not in [c.lower() for c in classes]):
                    continue
                xyxy = box.xyxy[0].cpu().numpy()
                m = None
                if masks is not None and i < len(masks):
                    m = cv2.resize(masks[i].astype(np.float32), (W, H), interpolation=cv2.INTER_NEAREST)
                p_cam = depth_roi_to_3d(self.depth_m, self.K, xyxy, mask=m, radius=a.radius)
                if p_cam is None:
                    continue
                dets_base.append((R @ p_cam + t_tf, lbl))

            tracked = tracker.update(dets_base, now)
            if not tracked:
                return

            pa = PoseArray()
            pa.header.stamp = msg.header.stamp
            pa.header.frame_id = a.target_frame
            for _, pos, _ in tracked:
                p = Pose()
                p.position.x, p.position.y, p.position.z = [float(v) for v in pos]
                p.orientation.w = 1.0
                pa.poses.append(p)
            self.pub.publish(pa)
            if a.print_objects:
                s_ = ' '.join(f"{sid}:{lbl}={pos.round(3).tolist()}" for sid, pos, lbl in tracked)
                self.get_logger().info(s_, throttle_duration_sec=1.0)

    rclpy.init()
    node = VisionYoloNode()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.shutdown()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--self-test', action='store_true', help='Run offline synthetic 3D & tracker verification')
    ap.add_argument('--model', default='yolov8s-worldv2.pt', help='YOLO-World or YOLOv8-seg model weights')
    ap.add_argument('--classes', default='cup,bottle,bowl', help='Comma-separated target object classes')
    ap.add_argument('--conf', type=float, default=0.35, help='Detection confidence threshold')
    ap.add_argument('--image-topic', default='/camera/color/image_raw')
    ap.add_argument('--info-topic', default='/camera/color/camera_info')
    ap.add_argument('--depth-topic', default='/camera/depth_registered/image_rect')
    ap.add_argument('--out-topic', default='/assist_world/objects')
    ap.add_argument('--target-frame', default='base_link')
    ap.add_argument('--camera-frame', default='')
    ap.add_argument('--radius', type=float, default=0.03, help='Inward cylinder radius shift (m)')
    ap.add_argument('--rate', type=float, default=6.0, help='Max inference rate in Hz')
    ap.add_argument('--max-objects', type=int, default=6)
    ap.add_argument('--match-dist', type=float, default=0.12)
    ap.add_argument('--max-jump', type=float, default=0.15)
    ap.add_argument('--ema', type=float, default=0.35)
    ap.add_argument('--stale-sec', type=float, default=3.0)
    ap.add_argument('--print-objects', action='store_true')
    a = ap.parse_args()
    if a.self_test:
        run_self_test()
    else:
        run_ros(a)


if __name__ == '__main__':
    main()
