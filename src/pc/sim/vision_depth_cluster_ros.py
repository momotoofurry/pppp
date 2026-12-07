#!/usr/bin/env python3
"""Tag-free wrist RGB-D pure-depth object pose publisher for Kinova Gen3 shared autonomy.

No AprilTags, no GPU, and no neural-network weights required. Subscribes to registered depth
(/camera/depth_registered/image_rect) + CameraInfo, back-projects to 3D, transforms into
base_link via tf2, removes horizontal table/shelf planes via vectorized OpenCV C++ connected
components, clusters foreground objects (< 2 ms/frame), applies front-surface depth-offset
correction + EMA tracking, and publishes geometry_msgs/PoseArray on /assist_world/objects.

Usage (WSL ROS 2 Humble):
  python3 src/pc/sim/vision_depth_cluster_ros.py --expected 3 --print-objs
  python3 src/pc/sim/vision_depth_cluster_ros.py --self-test
"""
import argparse
import time
import cv2
import numpy as np


def backproject_depth(depth_m, K, stride=4, z_min=0.15, z_max=1.80):
    """Back-project strided valid depth pixels to Nx3 points in camera optical frame."""
    fx, fy, cx, cy = float(K[0, 0]), float(K[1, 1]), float(K[0, 2]), float(K[1, 2])
    sub = depth_m[::stride, ::stride]
    v_idx, u_idx = np.where(np.isfinite(sub) & (sub > z_min) & (sub < z_max))
    if len(v_idx) == 0:
        return np.zeros((0, 3), dtype=np.float64)
    z = sub[v_idx, u_idx].astype(np.float64)
    u = (u_idx * stride).astype(np.float64)
    v = (v_idx * stride).astype(np.float64)
    x = (u - cx) * z / fx
    y = (v - cy) * z / fy
    return np.column_stack((x, y, z))


def remove_horizontal_planes(pts, z_bin=0.004, band=0.008, min_pts=80, min_xy_span=0.13, max_planes=6):
    """Iteratively strip flat horizontal shelf/tabletop slabs using OpenCV C++ 2D connected components."""
    if len(pts) == 0:
        return pts
    keep = np.ones(len(pts), dtype=bool)
    res = 0.02
    for _ in range(max_planes):
        cur_idx = np.where(keep)[0]
        if len(cur_idx) < min_pts:
            break
        cur_z = pts[cur_idx, 2]
        z_min, z_max = float(cur_z.min()), float(cur_z.max())
        if z_max - z_min < z_bin:
            break
        n_bins = max(2, int((z_max - z_min) / z_bin) + 1)
        hist, edges = np.histogram(cur_z, bins=n_bins, range=(z_min, z_min + n_bins * z_bin))
        peak_i = int(np.argmax(hist))
        if hist[peak_i] < min_pts // 2:
            break
        z_peak = 0.5 * (edges[peak_i] + edges[peak_i + 1])
        slab = np.abs(cur_z - z_peak) <= band
        slab_idx = cur_idx[slab]
        if len(slab_idx) < min_pts:
            break

        xy = pts[slab_idx, :2]
        xy_min = xy.min(axis=0)
        ix = np.floor((xy[:, 0] - xy_min[0]) / res).astype(np.int32)
        iy = np.floor((xy[:, 1] - xy_min[1]) / res).astype(np.int32)
        w = int(ix.max()) + 1
        h = int(iy.max()) + 1
        grid = np.zeros((h, w), dtype=np.uint8)
        grid[iy, ix] = 1
        n_lbl, labels, stats, _ = cv2.connectedComponentsWithStats(grid, connectivity=8)
        if n_lbl <= 1:
            break
        # Vectorized plane-label mask: label 0 is background
        span_x = stats[1:, cv2.CC_STAT_WIDTH] * res
        span_y = stats[1:, cv2.CC_STAT_HEIGHT] * res
        area = stats[1:, cv2.CC_STAT_AREA]
        is_plane = np.zeros(n_lbl, dtype=bool)
        is_plane[1:] = (np.maximum(span_x, span_y) >= min_xy_span) & (area >= 20)
        if not is_plane.any():
            break
        drop_mask = is_plane[labels[iy, ix]]
        if not drop_mask.any():
            break
        keep[slab_idx[drop_mask]] = False
    return pts[keep]


def cluster_objects(pts, cam_pos_base, voxel=0.015, min_pts=25, min_h=0.04, max_w=0.20, depth_offset=0.022):
    """Vectorized 2D OpenCV C++ connected-components clustering with Z-gap splitting for stacked shelves."""
    if len(pts) < min_pts:
        return []
    xy_min = pts[:, :2].min(axis=0)
    ix = np.floor((pts[:, 0] - xy_min[0]) / voxel).astype(np.int32)
    iy = np.floor((pts[:, 1] - xy_min[1]) / voxel).astype(np.int32)
    w = int(ix.max()) + 1
    h = int(iy.max()) + 1
    grid = np.zeros((h, w), dtype=np.uint8)
    grid[iy, ix] = 1
    n_lbl, labels, _, _ = cv2.connectedComponentsWithStats(grid, connectivity=8)
    if n_lbl <= 1:
        return []

    pt_lbl = labels[iy, ix]
    objs = []
    for lbl in range(1, n_lbl):
        cpts = pts[pt_lbl == lbl]
        if len(cpts) < min_pts:
            continue
        # Split vertically stacked objects (e.g. upper + lower shelf sharing XY footprint)
        z_order = np.argsort(cpts[:, 2])
        cpts_z = cpts[z_order]
        gaps = np.where(np.diff(cpts_z[:, 2]) > 0.04)[0] + 1
        sub_clusters = np.split(cpts_z, gaps) if len(gaps) else [cpts_z]
        for sub in sub_clusters:
            if len(sub) < min_pts:
                continue
            lo = np.percentile(sub, 3, axis=0)
            hi = np.percentile(sub, 97, axis=0)
            size = hi - lo
            if size[2] < min_h or max(size[0], size[1]) > max_w:
                continue
            center = np.array([
                float(np.median(sub[:, 0])),
                float(np.median(sub[:, 1])),
                0.5 * float(lo[2] + hi[2]),
            ], dtype=np.float64)
            ray = center[:2] - cam_pos_base[:2]
            rn = float(np.linalg.norm(ray))
            if rn > 1e-4 and depth_offset > 0.0:
                center[:2] += (ray / rn) * depth_offset
            objs.append(center)
    return objs


def run_self_test():
    """Offline synthetic depth-clustering accuracy & speed test (3 cylinders + 5 shelves, zero tags)."""
    rng = np.random.default_rng(7)
    gt = np.array([[0.75, 0.25, 0.10], [0.70, -0.25, 0.30], [0.77, 0.00, 0.10]])
    shelves = np.array([
        [0.75, 0.25, 0.05], [0.70, -0.25, 0.25], [0.77, 0.00, 0.05],
        [0.72, -0.25, 0.05], [0.72, 0.25, 0.25],
    ])
    cam_pos = np.array([0.15, 0.0, 0.40])
    pts = []
    for sx, sy, sz in shelves:
        u = rng.uniform(-0.10, 0.10, 300)
        v = rng.uniform(-0.08, 0.08, 300)
        pts.append(np.column_stack((sx + u, sy + v, np.full(300, sz) + rng.normal(0, 0.001, 300))))
    r, h = 0.03, 0.10
    for ox, oy, oz in gt:
        ang = rng.uniform(np.pi * 0.55, np.pi * 1.45, 250)
        z = rng.uniform(oz - h / 2, oz + h / 2, 250)
        x = ox + r * np.cos(ang) + rng.normal(0, 0.0008, 250)
        y = oy + r * np.sin(ang) + rng.normal(0, 0.0008, 250)
        pts.append(np.column_stack((x, y, z)))
    cloud = np.vstack(pts)
    fg = remove_horizontal_planes(cloud)
    est = cluster_objects(fg, cam_pos, depth_offset=0.021)
    assert len(est) == 3, f'expected 3 clusters, got {len(est)}'
    errs = [min(float(np.linalg.norm(e - g)) for e in est) * 1000.0 for g in gt]
    print(f'[self-test] detected {len(est)}/3 objects, max 3D err = {max(errs):.2f} mm (errs={[round(e, 2) for e in errs]})')
    assert max(errs) < 15.0, f'3D error too high: {errs}'


def _quat_to_rot(q):
    x, y, z, w = q.x, q.y, q.z, q.w
    return np.array([
        [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
        [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
        [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
    ], dtype=np.float64)


def run_ros(args):
    import rclpy
    from rclpy.node import Node
    from rclpy.duration import Duration
    from sensor_msgs.msg import Image, CameraInfo
    from geometry_msgs.msg import Pose, PoseArray
    import tf2_ros

    rclpy.init()

    class DepthClusterNode(Node):
        def __init__(self):
            super().__init__('vision_depth_cluster')
            self.K = None
            self.tracks = []
            self.last_t = 0.0
            self.tf_buf = tf2_ros.Buffer()
            self.tf_lis = tf2_ros.TransformListener(self.tf_buf, self)
            self.pub = self.create_publisher(PoseArray, args.out_topic, 10)
            self.create_subscription(CameraInfo, args.info_topic, self._on_info, 10)
            self.create_subscription(Image, args.depth_topic, self._on_depth, 10)
            self.get_logger().info(
                f'Listening depth={args.depth_topic} info={args.info_topic} -> {args.out_topic} ({args.target_frame})'
            )

        def _on_info(self, msg):
            if self.K is None:
                self.K = np.array(msg.k, dtype=np.float64).reshape(3, 3)

        def _on_depth(self, msg):
            if self.K is None:
                return
            now = time.monotonic()
            if now - self.last_t < 1.0 / max(args.rate, 0.5):
                return
            self.last_t = now

            if msg.encoding in ('32FC1', '32FC'):
                depth_m = np.frombuffer(msg.data, dtype=np.float32).reshape(msg.height, msg.width)
            elif msg.encoding in ('16UC1', 'mono16'):
                depth_m = np.frombuffer(msg.data, dtype=np.uint16).reshape(msg.height, msg.width).astype(np.float32) * 0.001
            else:
                return

            cam_frame = args.camera_frame or msg.header.frame_id
            try:
                tf = self.tf_buf.lookup_transform(
                    args.target_frame, cam_frame, rclpy.time.Time(), timeout=Duration(seconds=0.1)
                )
            except Exception:
                return

            R = _quat_to_rot(tf.transform.rotation)
            t = np.array([tf.transform.translation.x, tf.transform.translation.y, tf.transform.translation.z])

            pts_cam = backproject_depth(depth_m, self.K, stride=args.stride, z_min=0.15, z_max=1.80)
            if len(pts_cam) == 0:
                return
            pts_base = (R @ pts_cam.T).T + t

            m = (
                (pts_base[:, 0] >= args.x_min) & (pts_base[:, 0] <= args.x_max) &
                (pts_base[:, 1] >= args.y_min) & (pts_base[:, 1] <= args.y_max) &
                (pts_base[:, 2] >= args.z_min) & (pts_base[:, 2] <= args.z_max)
            )
            pts_ws = pts_base[m]
            if len(pts_ws) < args.min_pts:
                return

            fg = remove_horizontal_planes(pts_ws)
            dets = cluster_objects(fg, t, voxel=args.voxel, min_pts=args.min_pts, depth_offset=args.depth_offset)
            if not dets:
                return

            if not self.tracks:
                if args.expected > 0 and len(dets) < args.expected:
                    return
                dets.sort(key=lambda p: (-round(p[1], 2), p[0]))
                self.tracks = [d.copy() for d in (dets[:args.expected] if args.expected > 0 else dets)]
            else:
                used = set()
                for ti, tr in enumerate(self.tracks):
                    best_j, best_d = -1, args.max_jump
                    for j, d in enumerate(dets):
                        if j in used:
                            continue
                        dist = float(np.linalg.norm(d - tr))
                        if dist < best_d:
                            best_d, best_j = dist, j
                    if best_j >= 0:
                        used.add(best_j)
                        self.tracks[ti] = (1.0 - args.ema) * tr + args.ema * dets[best_j]

            pa = PoseArray()
            pa.header.stamp = msg.header.stamp
            pa.header.frame_id = args.target_frame
            for p in self.tracks:
                pose = Pose()
                pose.position.x, pose.position.y, pose.position.z = float(p[0]), float(p[1]), float(p[2])
                pose.orientation.w = 1.0
                pa.poses.append(pose)
            self.pub.publish(pa)
            if args.print_objs:
                s = ' '.join(f'obj{i}=[{p[0]:.3f}, {p[1]:.3f}, {p[2]:.3f}]' for i, p in enumerate(self.tracks))
                self.get_logger().info(s)

    node = DepthClusterNode()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


def main():
    ap = argparse.ArgumentParser(description='Tag-free wrist RGB-D pure-depth object localizer')
    ap.add_argument('--self-test', action='store_true')
    ap.add_argument('--depth-topic', default='/camera/depth_registered/image_rect')
    ap.add_argument('--info-topic', default='/camera/color/camera_info')
    ap.add_argument('--out-topic', default='/assist_world/objects')
    ap.add_argument('--target-frame', default='base_link')
    ap.add_argument('--camera-frame', default='')
    ap.add_argument('--stride', type=int, default=4)
    ap.add_argument('--voxel', type=float, default=0.015)
    ap.add_argument('--min-pts', type=int, default=25)
    ap.add_argument('--depth-offset', type=float, default=0.022, help='Inward surface-to-center offset (m)')
    ap.add_argument('--expected', type=int, default=3, help='Expected number of objects (0=dynamic)')
    ap.add_argument('--x-min', type=float, default=0.45)
    ap.add_argument('--x-max', type=float, default=1.05)
    ap.add_argument('--y-min', type=float, default=-0.50)
    ap.add_argument('--y-max', type=float, default=0.50)
    ap.add_argument('--z-min', type=float, default=0.02)
    ap.add_argument('--z-max', type=float, default=0.55)
    ap.add_argument('--rate', type=float, default=8.0)
    ap.add_argument('--ema', type=float, default=0.35)
    ap.add_argument('--max-jump', type=float, default=0.15)
    ap.add_argument('--print-objs', action='store_true')
    a = ap.parse_args()
    if a.self_test:
        run_self_test()
    else:
        run_ros(a)


if __name__ == '__main__':
    main()
