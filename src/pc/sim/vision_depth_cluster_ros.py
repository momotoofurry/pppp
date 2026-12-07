#!/usr/bin/env python3
"""Tag-free wrist RGB-D pure-depth object pose publisher for Kinova Gen3 shared autonomy.

No AprilTags, no GPU, and no neural-network weights required. Subscribes to registered depth
(/camera/depth_registered/image_rect) + CameraInfo, back-projects to 3D, transforms into
base_link via tf2, removes horizontal table/shelf planes, clusters remaining foreground voxels
into 3D objects, applies front-surface depth-offset correction + EMA tracking, and publishes
geometry_msgs/PoseArray on /assist_world/objects for src/pc/sim/assist_ros.py.

Usage (WSL ROS 2 Humble):
  python3 src/pc/sim/vision_depth_cluster_ros.py --expected 3 --print-objs
  python3 src/pc/sim/vision_depth_cluster_ros.py --self-test
"""
import argparse
from collections import deque
import sys
import time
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
    """Iteratively strip flat horizontal shelf/tabletop slabs from base_link point cloud."""
    if len(pts) == 0:
        return pts
    keep = np.ones(len(pts), dtype=bool)
    for _ in range(max_planes):
        cur = pts[keep]
        if len(cur) < min_pts:
            break
        z_min, z_max = float(cur[:, 2].min()), float(cur[:, 2].max())
        if z_max - z_min < z_bin:
            break
        bins = np.arange(z_min, z_max + z_bin * 2, z_bin)
        hist, edges = np.histogram(cur[:, 2], bins=bins)
        peak_i = int(np.argmax(hist))
        if hist[peak_i] < min_pts // 2:
            break
        z_peak = 0.5 * (edges[peak_i] + edges[peak_i + 1])
        slab = np.abs(cur[:, 2] - z_peak) <= band
        slab_pts = cur[slab]
        if len(slab_pts) < min_pts:
            break
        # Check if slab has wide horizontal spread (table/shelf) vs narrow upright objects
        # Use 2D connected components on 2 cm XY grid so multiple distant objects at same z aren't merged
        xy_vox = np.floor(slab_pts[:, :2] / 0.02).astype(np.int32)
        vox_set = set(map(tuple, xy_vox))
        plane_voxels = set()
        visited = set()
        for v in vox_set:
            if v in visited:
                continue
            comp = []
            q = deque([v])
            visited.add(v)
            while q:
                cx, cy = q.popleft()
                comp.append((cx, cy))
                for dx in (-1, 0, 1):
                    for dy in (-1, 0, 1):
                        nb = (cx + dx, cy + dy)
                        if nb in vox_set and nb not in visited:
                            visited.add(nb)
                            q.append(nb)
            arr = np.array(comp)
            span_x = (arr[:, 0].max() - arr[:, 0].min() + 1) * 0.02
            span_y = (arr[:, 1].max() - arr[:, 1].min() + 1) * 0.02
            if max(span_x, span_y) >= min_xy_span and len(comp) >= 20:
                plane_voxels.update(comp)
        if not plane_voxels:
            break
        # Remove only points belonging to wide horizontal slabs at z_peak
        cur_idx = np.where(keep)[0]
        slab_idx = cur_idx[slab]
        drop_mask = np.array([tuple(v) in plane_voxels for v in xy_vox], dtype=bool)
        if not drop_mask.any():
            break
        keep[slab_idx[drop_mask]] = False
    return pts[keep]


def cluster_objects(pts, cam_pos_base, voxel=0.015, min_pts=25, min_h=0.04, max_w=0.20, depth_offset=0.022):
    """Cluster foreground points on a 3D voxel grid and return object centers (Nx3) in base_link."""
    if len(pts) < min_pts:
        return []
    vox = np.floor(pts / voxel).astype(np.int32)
    vox_to_idx = {}
    for i, v in enumerate(map(tuple, vox)):
        vox_to_idx.setdefault(v, []).append(i)

    visited = set()
    objs = []
    for v in vox_to_idx:
        if v in visited:
            continue
        comp_idx = []
        q = deque([v])
        visited.add(v)
        while q:
            vx, vy, vz = q.popleft()
            comp_idx.extend(vox_to_idx[(vx, vy, vz)])
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    for dz in (-1, 0, 1):
                        nb = (vx + dx, vy + dy, vz + dz)
                        if nb in vox_to_idx and nb not in visited:
                            visited.add(nb)
                            q.append(nb)
        if len(comp_idx) < min_pts:
            continue
        cpts = pts[comp_idx]
        lo = np.percentile(cpts, 3, axis=0)
        hi = np.percentile(cpts, 97, axis=0)
        size = hi - lo
        if size[2] < min_h or max(size[0], size[1]) > max_w:
            continue
        # Center: XY median + Z midpoint of visible height, plus inward offset along horizontal camera ray
        center = np.array([
            float(np.median(cpts[:, 0])),
            float(np.median(cpts[:, 1])),
            0.5 * float(lo[2] + hi[2]),
        ], dtype=np.float64)
        ray = center[:2] - cam_pos_base[:2]
        rn = float(np.linalg.norm(ray))
        if rn > 1e-4 and depth_offset > 0.0:
            center[:2] += (ray / rn) * depth_offset
        objs.append(center)
    return objs


def run_self_test():
    """Offline synthetic depth-clustering accuracy test (3 cylinders + 5 shelves, zero tags)."""
    rng = np.random.default_rng(7)
    gt = np.array([[0.75, 0.25, 0.10], [0.70, -0.25, 0.30], [0.77, 0.00, 0.10]])
    shelves = np.array([
        [0.75, 0.25, 0.05], [0.70, -0.25, 0.25], [0.77, 0.00, 0.05],
        [0.72, -0.25, 0.05], [0.72, 0.25, 0.25],
    ])
    cam_pos = np.array([0.15, 0.0, 0.40])
    pts = []
    # Sample shelf tops (20x16 cm)
    for sx, sy, sz in shelves:
        u = rng.uniform(-0.10, 0.10, 300)
        v = rng.uniform(-0.08, 0.08, 300)
        pts.append(np.column_stack((sx + u, sy + v, np.full(300, sz) + rng.normal(0, 0.001, 300))))
    # Sample front-facing cylinder surfaces (r=0.03, h=0.10)
    r, h = 0.03, 0.10
    for ox, oy, oz in gt:
        ang = rng.uniform(np.pi * 0.55, np.pi * 1.45, 250)  # front half facing -X
        z = rng.uniform(oz - h / 2, oz + h / 2, 250)
        x = ox + r * np.cos(ang) + rng.normal(0, 0.0008, 250)
        y = oy + r * np.sin(ang) + rng.normal(0, 0.0008, 250)
        pts.append(np.column_stack((x, y, z)))
    cloud = np.vstack(pts)
    fg = remove_horizontal_planes(cloud)
    est = cluster_objects(fg, cam_pos, depth_offset=0.021)
    assert len(est) == 3, f'expected 3 clusters, got {len(est)}'
    errs = []
    for g in gt:
        d = min(float(np.linalg.norm(e - g)) for e in est)
        errs.append(d * 1000.0)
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
            self.tracks = []  # list of np.array([x, y, z])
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

            # Workspace crop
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

            # Initialize or match tracks stably
            if not self.tracks:
                if args.expected > 0 and len(dets) < args.expected:
                    return
                # Deterministic initial order: left-to-right (+Y to -Y), then front-to-back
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
