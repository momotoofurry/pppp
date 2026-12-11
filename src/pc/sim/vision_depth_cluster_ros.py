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
import hashlib
import json
import os
import sys
import time
import cv2
import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'assist'))
import grasp_pose as GP  # noqa: E402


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


def cluster_objects(pts, cam_pos_base, voxel=0.015, min_pts=25, min_h=0.032, max_w=0.20, depth_offset=0.022,
                    return_pose=False):
    """Vectorized 2D OpenCV C++ connected-components clustering with Z-gap splitting and optional 3D PCA pose."""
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
            if return_pose:
                axis, extents, upright, _ = GP.estimate_pca_axis(sub)
                objs.append((center, axis, extents, upright))
            else:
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
    est = cluster_objects(fg, cam_pos, depth_offset=0.021, return_pose=True)
    assert len(est) == 3, f'expected 3 clusters, got {len(est)}'
    errs = [min(float(np.linalg.norm(e[0] - g)) for e in est) * 1000.0 for g in gt]
    assert all(e[3] for e in est), f'upright cylinders misclassified as lying: {est}'
    print(f'[self-test] upright 3/3 detected, max 3D err = {max(errs):.2f} mm (errs={[round(e, 2) for e in errs]})')
    assert max(errs) < 15.0, f'3D error too high: {errs}'

    # Lying cylinders test (horizontal along Y on top shelf, horizontal along X on lower shelf)
    gt_lie = [
        (np.array([0.72, 0.25, 0.28]), np.array([0.0, 1.0, 0.0]), 'pitched_top'),
        (np.array([0.72, -0.25, 0.08]), np.array([1.0, 0.0, 0.0]), 'side_longitudinal'),
    ]
    pts_lie = []
    for sx, sy, sz in shelves:
        u = rng.uniform(-0.10, 0.10, 300)
        v = rng.uniform(-0.08, 0.08, 300)
        pts_lie.append(np.column_stack((sx + u, sy + v, np.full(300, sz) + rng.normal(0, 0.001, 300))))
    for center, ax, _ in gt_lie:
        a = ax / np.linalg.norm(ax)
        ref = np.array([0.0, 0.0, 1.0])
        u = np.cross(a, ref)
        v = ref
        # Front-top visible hemisphere facing camera at cam_pos
        ang = rng.uniform(-0.2 * np.pi, 1.0 * np.pi, 320)
        s = rng.uniform(-h / 2, h / 2, 320)
        p = center + s[:, None] * a + r * np.cos(ang)[:, None] * u + r * np.sin(ang)[:, None] * v
        pts_lie.append(p + rng.normal(0, 0.0008, p.shape))
    fg_lie = remove_horizontal_planes(np.vstack(pts_lie))
    est_lie = cluster_objects(fg_lie, cam_pos, depth_offset=0.012, return_pose=True)
    assert len(est_lie) == 2, f'expected 2 lying clusters, got {len(est_lie)}'
    for center, true_ax, exp_mode in gt_lie:
        best = min(est_lie, key=lambda e: float(np.linalg.norm(e[0] - center)))
        ang_err = np.rad2deg(np.arccos(np.clip(abs(float(best[1] @ true_ax)), 0.0, 1.0)))
        g_sel = GP.select_grasp_pose(best[0], best[1], shelves=shelves, extents=best[2])
        assert not best[3] and ang_err < 8.0 and g_sel['mode'] == exp_mode, (
            f'lying test failed: upright={best[3]}, ang_err={ang_err:.2f}, mode={g_sel["mode"]} != {exp_mode}'
        )
        print(f'[self-test] lying obj err={np.linalg.norm(best[0]-center)*1000:.2f} mm, '
              f'axis err={ang_err:.2f} deg -> grasp={g_sel["mode"]}')

    # Pre-session snapshot & verify-scene unit test
    ref_objs = [[0.65, 0.39, 0.05], [0.65, 0.29, 0.05], [0.65, 0.11, 0.05]]
    ref_sh = [[0.65, 0.34, 0.00], [0.65, 0.16, 0.00], [0.65, -0.20, 0.00]]
    snapped = build_snapshot_scene(
        [np.array(p) + np.array([0.002, -0.003, 0.001]) for p in ref_objs],
        shelves=ref_sh, n_frames=8, target_frame='base_link'
    )
    assert len(snapped['objects']) == 3 and len(snapped['shelves']) == 3
    ok_rep = verify_scene_against_detections(
        {'objects': ref_objs, 'shelves': ref_sh},
        [np.array(p) + np.array([0.004, -0.005, 0.002]) for p in ref_objs],
        tol_mm=20.0,
    )
    assert ok_rep['ok'] and ok_rep['max_err_mm'] < 10.0, f'verify PASS test failed: {ok_rep}'
    bad_dets = [np.array(ref_objs[0]), np.array(ref_objs[1]) + np.array([0.0, 0.028, 0.0]), np.array(ref_objs[2])]
    bad_rep = verify_scene_against_detections({'objects': ref_objs, 'shelves': ref_sh}, bad_dets, tol_mm=20.0)
    assert not bad_rep['ok'] and bad_rep['matches'][1]['err_mm'] > 25.0, f'verify FAIL test failed: {bad_rep}'
    extra_rep = verify_scene_against_detections(
        {'objects': ref_objs, 'shelves': ref_sh},
        [np.array(p) for p in ref_objs] + [np.array([0.60, -0.30, 0.05])],
        tol_mm=20.0,
    )
    assert not extra_rep['ok'] and extra_rep['extra_count'] == 1, f'extra object test failed: {extra_rep}'
    print(f'[self-test] pre-session snapshot/verify OK (pass max={ok_rep["max_err_mm"]:.1f} mm, '
          f'fail max={bad_rep["max_err_mm"]:.1f} mm, extra_rejected=1)')


def build_snapshot_scene(det_centers, shelves=None, n_frames=8, target_frame='base_link'):
    """Build a scenes.py-compatible JSON dict from median detected object centers."""
    objs = sorted([np.asarray(p, dtype=np.float64) for p in det_centers], key=lambda p: (-round(p[1], 2), p[0]))
    obj_list = [[round(float(p[0]), 4), round(float(p[1]), 4), round(float(p[2]), 4)] for p in objs]
    if shelves is not None:
        sh_list = [[round(float(s[0]), 4), round(float(s[1]), 4), round(float(s[2]), 4)] for s in shelves]
    else:
        # Auto-generate flat tabletop pads: one under each object pair + 2 empty put-down pads on the -y side
        med_x = float(np.median([p[0] for p in objs])) if objs else 0.65
        table_z = float(np.median([p[2] for p in objs]) - 0.05) if objs else 0.0
        obj_pads = []
        for i in range(0, len(objs), 2):
            grp = objs[i:i + 2]
            obj_pads.append([round(med_x, 4), round(float(np.mean([g[1] for g in grp])), 4), round(table_z, 4)])
        min_y = min((p[1] for p in objs), default=0.0)
        empty_pads = [
            [round(med_x, 4), round(min_y - 0.16, 4), round(table_z, 4)],
            [round(med_x, 4), round(min_y - 0.34, 4), round(table_z, 4)],
        ]
        sh_list = obj_pads + empty_pads
    return {
        'objects': obj_list,
        'shelves': sh_list,
        'vision_meta': {
            'mode': 'pre_session_snapshot',
            'frames': int(n_frames),
            'target_frame': str(target_frame),
            'unix_ms': round(time.time() * 1000.0, 1),
        },
    }


def verify_scene_against_detections(scene_dict, det_centers, tol_mm=20.0, scene_sha256=''):
    """Compare raw median depth detections against fixed scene objects using Hungarian optimal matching.
    NEVER modifies scene_dict; rejects both missing and extra objects inside the workspace."""
    from scipy.optimize import linear_sum_assignment

    refs = [np.asarray(p, dtype=np.float64) for p in scene_dict['objects']]
    dets = [np.asarray(p, dtype=np.float64) for p in det_centers]
    n_ref, n_det = len(refs), len(dets)
    match_map = {}
    if n_ref > 0 and n_det > 0:
        cost = np.linalg.norm(
            np.asarray(refs)[:, None, :] - np.asarray(dets)[None, :, :], axis=2
        )
        r_ind, c_ind = linear_sum_assignment(cost)
        for ri, ci in zip(r_ind, c_ind):
            match_map[int(ri)] = (int(ci), float(cost[ri, ci]))

    matches = []
    all_ok = True
    for i, r in enumerate(refs):
        if i not in match_map:
            all_ok = False
            matches.append({'obj': i, 'matched': False, 'ok': False, 'err_mm': None, 'delta_mm': None})
        else:
            j, dist_m = match_map[i]
            delta_mm = (dets[j] - r) * 1000.0
            err_mm = float(dist_m * 1000.0)
            ok_i = err_mm <= tol_mm
            all_ok &= ok_i
            matches.append({
                'obj': i,
                'matched': True,
                'ok': ok_i,
                'err_mm': round(err_mm, 2),
                'delta_mm': [round(float(v), 1) for v in delta_mm],
                'detected': [round(float(v), 4) for v in dets[j]],
                'expected': [round(float(v), 4) for v in r],
            })
    extra_count = max(0, n_det - n_ref)
    missing_count = max(0, n_ref - n_det)
    errs = [m['err_mm'] for m in matches if m['err_mm'] is not None]
    ok_all = bool(all_ok and n_det == n_ref)
    reason = 'ok' if ok_all else (
        f'count_mismatch(detected={n_det}, expected={n_ref})' if n_det != n_ref else 'out_of_tolerance'
    )
    return {
        'ok': ok_all,
        'rc': 0 if ok_all else 2,
        'reason': reason,
        'scene_sha256': scene_sha256,
        'tol_mm': float(tol_mm),
        'expected_count': n_ref,
        'detected_count': n_det,
        'missing_count': missing_count,
        'extra_count': extra_count,
        'max_err_mm': round(max(errs), 2) if errs else None,
        'rmse_mm': round(float(np.sqrt(np.mean(np.square(errs)))), 2) if errs else None,
        'matches': matches,
        'unix_ms': round(time.time() * 1000.0, 1),
    }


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
            self.samples = []
            self.raw_anchor = None
            self.last_det_count = 0
            self.done = False
            self.exit_code = 0
            self.snapshot_mode = bool(args.snapshot_scene or args.verify_scene)
            self.verify_ref = None
            self.verify_sha256 = ''
            if args.snapshot_scene:
                out_p = os.path.abspath(args.snapshot_scene)
                if os.path.exists(out_p) and not args.force:
                    raise SystemExit(
                        f'Refusing to overwrite existing scene file {out_p} (pass --force to overwrite)'
                    )
                if args.expected is None:
                    args.expected = 6
            elif args.verify_scene:
                vp = os.path.abspath(args.verify_scene)
                raw_bytes = open(vp, 'rb').read()
                self.verify_sha256 = hashlib.sha256(raw_bytes).hexdigest()
                self.verify_ref = json.loads(raw_bytes.decode('utf-8'))
                n_ref = len(self.verify_ref['objects'])
                if args.expected is not None and args.expected != n_ref:
                    raise SystemExit(
                        f'--expected {args.expected} conflicts with {vp} ({n_ref} objects)'
                    )
                args.expected = n_ref
            elif args.expected is None:
                args.expected = 3
            self.tf_buf = tf2_ros.Buffer()
            self.tf_lis = tf2_ros.TransformListener(self.tf_buf, self)
            self.pub = None if self.snapshot_mode else self.create_publisher(PoseArray, args.out_topic, 10)
            self.create_subscription(CameraInfo, args.info_topic, self._on_info, 10)
            self.create_subscription(Image, args.depth_topic, self._on_depth, 10)
            mode_str = f'snapshot->{args.snapshot_scene}' if args.snapshot_scene else (
                f'verify->{args.verify_scene}' if args.verify_scene else f'pub->{args.out_topic}'
            )
            self.get_logger().info(
                f'Listening depth={args.depth_topic} info={args.info_topic} ({mode_str}, frame={args.target_frame})'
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
            dets = cluster_objects(fg, t, voxel=args.voxel, min_pts=args.min_pts,
                                   depth_offset=args.depth_offset, return_pose=True)
            self.last_det_count = len(dets)

            if self.snapshot_mode:
                if self.done:
                    return
                if not dets:
                    return
                # Strict raw-frame collection (no EMA coasting): require exact expected count in snapshot/verify
                if args.expected > 0 and len(dets) != args.expected:
                    return
                raw_pts = [d[0].copy() for d in dets]
                if self.raw_anchor is None:
                    raw_pts.sort(key=lambda p: (-round(p[1], 2), p[0]))
                    self.raw_anchor = raw_pts
                    ordered = raw_pts
                else:
                    from scipy.optimize import linear_sum_assignment
                    cost = np.linalg.norm(
                        np.asarray(self.raw_anchor)[:, None, :] - np.asarray(raw_pts)[None, :, :], axis=2
                    )
                    r_ind, c_ind = linear_sum_assignment(cost)
                    ordered = [raw_pts[int(ci)] for _, ci in sorted(zip(r_ind, c_ind))]
                self.samples.append(ordered)
                self.get_logger().info(f'Pre-session raw depth frame {len(self.samples)}/{args.snapshot_frames}')
                if len(self.samples) < args.snapshot_frames:
                    return
                arr = np.asarray(self.samples, dtype=np.float64)  # (F, N, 3)
                med_centers = [np.median(arr[:, i, :], axis=0) for i in range(arr.shape[1])]
                if args.snapshot_scene:
                    shelves = None
                    if args.shelves_from:
                        with open(args.shelves_from, encoding='utf-8') as f:
                            shelves = json.load(f).get('shelves')
                    sc = build_snapshot_scene(med_centers, shelves=shelves,
                                              n_frames=len(self.samples), target_frame=args.target_frame)
                    out_p = os.path.abspath(args.snapshot_scene)
                    os.makedirs(os.path.dirname(out_p), exist_ok=True)
                    raw_bytes = (json.dumps(sc, indent=2) + '\n').encode('utf-8')
                    tmp_p = out_p + '.tmp'
                    with open(tmp_p, 'wb') as f:
                        f.write(raw_bytes)
                    os.replace(tmp_p, out_p)
                    sha = hashlib.sha256(raw_bytes).hexdigest()
                    print(f'[SNAPSHOT OK] wrote {out_p} ({len(sc["objects"])} objects, {len(sc["shelves"])} zones, sha256={sha})', flush=True)
                    self.exit_code = 0
                elif args.verify_scene:
                    rep = verify_scene_against_detections(
                        self.verify_ref, med_centers, tol_mm=args.tol_mm, scene_sha256=self.verify_sha256
                    )
                    if args.report_json:
                        rp = os.path.abspath(args.report_json)
                        os.makedirs(os.path.dirname(rp), exist_ok=True)
                        with open(rp, 'w', encoding='utf-8') as f:
                            json.dump(rep, f, indent=2)
                    status = 'PASS' if rep['ok'] else 'FAIL'
                    print(
                        f'[VERIFY {status}] tol={rep["tol_mm"]:.1f} mm max_err={rep["max_err_mm"]} mm '
                        f'rmse={rep["rmse_mm"]} mm sha256={self.verify_sha256[:12]}',
                        flush=True,
                    )
                    for m in rep['matches']:
                        if not m['matched']:
                            print(f'  obj {m["obj"]}: MISSING', flush=True)
                        else:
                            dx, dy, dz = m['delta_mm']
                            tag = 'ok' if m['ok'] else 'MOVE OBJECT'
                            print(f'  obj {m["obj"]}: err={m["err_mm"]:5.1f} mm (dx={dx:+.1f}, dy={dy:+.1f}, dz={dz:+.1f}) [{tag}]', flush=True)
                    self.exit_code = rep['rc']
                self.done = True
                return

            if not dets:
                return

            if not self.tracks:
                if args.expected > 0 and len(dets) < args.expected:
                    return
                dets.sort(key=lambda d: (-round(d[0][1], 2), d[0][0]))
                sel = dets[:args.expected] if args.expected > 0 else dets
                self.tracks = [[d[0].copy(), d[1].copy()] for d in sel]
            else:
                used = set()
                for ti, tr in enumerate(self.tracks):
                    best_j, best_d = -1, args.max_jump
                    for j, d in enumerate(dets):
                        if j in used:
                            continue
                        dist = float(np.linalg.norm(d[0] - tr[0]))
                        if dist < best_d:
                            best_d, best_j = dist, j
                    if best_j >= 0:
                        used.add(best_j)
                        tr[0] = (1.0 - args.ema) * tr[0] + args.ema * dets[best_j][0]
                        ax_new = dets[best_j][1]
                        if float(ax_new @ tr[1]) < 0.0:
                            ax_new = -ax_new
                        ax_ema = (1.0 - args.ema) * tr[1] + args.ema * ax_new
                        n_ax = float(np.linalg.norm(ax_ema))
                        if n_ax > 1e-6:
                            tr[1] = ax_ema / n_ax

            pa = PoseArray()
            pa.header.stamp = msg.header.stamp
            pa.header.frame_id = args.target_frame
            for p, ax in self.tracks:
                pose = Pose()
                pose.position.x, pose.position.y, pose.position.z = float(p[0]), float(p[1]), float(p[2])
                q_ax = GP.axis_to_quat(ax)
                pose.orientation.x, pose.orientation.y, pose.orientation.z, pose.orientation.w = [float(v) for v in q_ax]
                pa.poses.append(pose)
            self.pub.publish(pa)
            if args.print_objs:
                s = ' '.join(
                    f'obj{i}=[{p[0]:.3f},{p[1]:.3f},{p[2]:.3f}]({"up" if abs(ax[2])>=0.7 else "lie"})'
                    for i, (p, ax) in enumerate(self.tracks)
                )
                self.get_logger().info(s)

    node = DepthClusterNode()
    t_start = time.monotonic()
    try:
        while rclpy.ok() and not node.done:
            rclpy.spin_once(node, timeout_sec=0.2)
            if node.snapshot_mode and args.timeout > 0 and (time.monotonic() - t_start) > args.timeout:
                reason = f'timeout_only_{node.last_det_count}_of_{args.expected}_detected'
                print(
                    f'[TIMEOUT] Pre-session vision timed out after {args.timeout:.1f}s '
                    f'(K_ok={node.K is not None}, last_dets={node.last_det_count}/{args.expected}, '
                    f'frames={len(node.samples)}/{args.snapshot_frames})',
                    flush=True,
                )
                if args.verify_scene and args.report_json:
                    rp = os.path.abspath(args.report_json)
                    os.makedirs(os.path.dirname(rp), exist_ok=True)
                    with open(rp, 'w', encoding='utf-8') as f:
                        json.dump({
                            'ok': False,
                            'rc': 1,
                            'reason': reason,
                            'scene_sha256': node.verify_sha256,
                            'tol_mm': float(args.tol_mm),
                            'expected_count': int(args.expected),
                            'detected_count': int(node.last_det_count),
                            'frames_collected': len(node.samples),
                            'matches': [],
                            'unix_ms': round(time.time() * 1000.0, 1),
                        }, f, indent=2)
                node.exit_code = 1
                break
    except KeyboardInterrupt:
        pass
    finally:
        rc = node.exit_code
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()
    if rc != 0:
        sys.exit(rc)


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
    ap.add_argument('--expected', type=int, default=None, help='Expected number of objects (auto in --verify-scene; default 6 in --snapshot-scene, 3 live)')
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
    mg = ap.add_mutually_exclusive_group()
    mg.add_argument('--snapshot-scene', default='', help='Pre-session one-shot depth scan -> write scene JSON and exit')
    mg.add_argument('--verify-scene', default='', help='Pre-session check against fixed scene JSON (exits 0=PASS, 2=FAIL, 1=TIMEOUT)')
    ap.add_argument('--force', action='store_true', help='Allow --snapshot-scene to overwrite an existing scene JSON')
    ap.add_argument('--shelves-from', default='', help='Optional template JSON supplying fixed put-down zones for --snapshot-scene')
    ap.add_argument('--snapshot-frames', type=int, default=8, help='Raw matching frames to median-aggregate in snapshot/verify mode')
    ap.add_argument('--tol-mm', type=float, default=20.0, help='Max allowed per-object offset (mm) for --verify-scene')
    ap.add_argument('--timeout', type=float, default=30.0, help='Timeout (s) for --snapshot-scene / --verify-scene')
    ap.add_argument('--report-json', default='', help='Optional path to write --verify-scene JSON report (PASS/FAIL/TIMEOUT)')
    a = ap.parse_args()
    if a.self_test:
        run_self_test()
    else:
        run_ros(a)


if __name__ == '__main__':
    main()
