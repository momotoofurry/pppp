#!/usr/bin/env python3
"""3D PCA object orientation & automatic upright/lying grasp pose selector for Kinova Gen3 + Robotiq 2F-85.

Decouples 6-DoF wrist orientation from low-DoF human sEMG/IMU commands:
  - Estimates object principal axis e1 and bounding extents from a 3D depth cluster (<0.1 ms).
  - Automatically chooses a collision-aware Robotiq 2F-85 grasp orientation Rd whose finger-closing
    axis (tool +X) is strictly perpendicular to e1 (clamping the narrow diameter <= 85 mm):
      1. Upright (|e1_z| >= 0.70): horizontal +X side grasp (RD_SIDE)
      2. Lying + open top (clearance >= 17 cm): top-down -Z grasp with wrist yaw aligned perp to e1
      3. Lying inside shelf + longitudinal (|h_x| >= cos 30 deg): horizontal +X side grasp
      4. Lying inside shelf + transverse/angled: 38 deg pitched pinch aligned perp to e1
  - Provides exact SO(3) geodesic SLERP step for smooth wrist rotation in assist_ros.py.

Usage:
  python3 src/assist/grasp_pose.py --self-test
"""
import argparse
import os
import sys
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import kin  # noqa: E402

# Default horizontal side-grasp tool frame in base_link (matches assist_ros.py RD):
#   col 0 (tool +X, 2F-85 finger closing axis) = (0, -1, 0)
#   col 1 (tool +Y, finger thickness axis)     = (0,  0, -1)
#   col 2 (tool +Z, approach axis)             = (1,  0,  0)
RD_SIDE = np.array([[0.0, 0.0, 1.0],
                    [-1.0, 0.0, 0.0],
                    [0.0, -1.0, 0.0]], dtype=np.float64)

GRIPPER_MAX_M = 0.085          # Robotiq 2F-85 max stroke (m)
GRIPPER_MARGIN_M = 0.010       # clearance margin (m)
UPRIGHT_Z_THR = 0.70           # |e1_z| >= 0.70 (~45 deg) -> upright
TOP_CLEARANCE_M = 0.17         # vertical clearance above object center for top-down grasp
TOP_REACH_MAX_M = 0.65         # max radial XY reach (m) for pure vertical -Z top-down on Kinova Gen3
LONGITUDINAL_COS = 0.866       # cos(30 deg): lying roughly along +/-X allows side pinch
PITCH_TOP_RAD = np.deg2rad(50.0)    # adaptive pitched top-down beyond TOP_REACH_MAX_M (far shelf)
PITCH_SHELF_RAD = np.deg2rad(38.0)  # pitched pinch inside tight lower shelf


def _unit(v):
    n = float(np.linalg.norm(v))
    return np.asarray(v, dtype=np.float64) / n if n > 1e-9 else np.zeros(3, dtype=np.float64)


def estimate_pca_axis(pts):
    """3D PCA on Nx3 foreground object points -> (axis, extents, upright, yaw_rad).

    axis: canonical unit principal axis e1 (e1[2] >= 0 if upright, else e1[0] >= 0 or e1[1] >= 0).
    extents: (L_major, L_mid, L_minor) robust 3rd-97th percentile spans along PCA axes (m).
    """
    pts = np.asarray(pts, dtype=np.float64)
    if pts.ndim != 2 or len(pts) < 6:
        return np.array([0.0, 0.0, 1.0]), np.array([0.10, 0.06, 0.06]), True, 0.0
    mu = pts.mean(axis=0)
    centered = pts - mu
    cov = (centered.T @ centered) / max(len(pts) - 1, 1)
    evals, evecs = np.linalg.eigh(cov)
    # Sort descending by variance
    order = np.argsort(evals)[::-1]
    vecs = evecs[:, order]
    proj = centered @ vecs
    lo = np.percentile(proj, 3, axis=0)
    hi = np.percentile(proj, 97, axis=0)
    extents = np.maximum(hi - lo, 0.0)

    e1 = vecs[:, 0].copy()
    # If nearly isotropic (e.g. partial front patch of short cube/sphere), default upright
    if extents[0] < 1.18 * max(extents[1], 1e-4):
        e1 = np.array([0.0, 0.0, 1.0], dtype=np.float64)
    else:
        e1 = _unit(e1)
        if abs(e1[2]) >= UPRIGHT_Z_THR:
            if e1[2] < 0:
                e1 = -e1
        else:
            if e1[0] < -1e-6 or (abs(e1[0]) <= 1e-6 and e1[1] < 0):
                e1 = -e1
    upright = bool(abs(e1[2]) >= UPRIGHT_Z_THR)
    yaw = float(np.arctan2(e1[1], e1[0])) if not upright else 0.0
    return e1, extents, upright, yaw


def axis_to_quat(axis):
    """Unit quaternion (x, y, z, w) rotating +Z to unit vector `axis` (upright -> identity)."""
    a = _unit(axis)
    if np.linalg.norm(a) < 1e-9:
        return np.array([0.0, 0.0, 0.0, 1.0], dtype=np.float64)
    if a[2] > 1.0 - 1e-9:
        return np.array([0.0, 0.0, 0.0, 1.0], dtype=np.float64)
    if a[2] < -1.0 + 1e-9:
        return np.array([1.0, 0.0, 0.0, 0.0], dtype=np.float64)
    q = np.array([-a[1], a[0], 0.0, 1.0 + a[2]], dtype=np.float64)
    return q / np.linalg.norm(q)


def quat_to_axis(q):
    """Recover object principal axis (local +Z in base frame) from quaternion (x, y, z, w)."""
    qx, qy, qz, qw = [float(v) for v in q]
    n = np.sqrt(qx * qx + qy * qy + qz * qz + qw * qw)
    if n < 1e-9:
        return np.array([0.0, 0.0, 1.0], dtype=np.float64)
    qx, qy, qz, qw = qx / n, qy / n, qz / n, qw / n
    return _unit(np.array([
        2.0 * (qx * qz + qy * qw),
        2.0 * (qy * qz - qx * qw),
        1.0 - 2.0 * (qx * qx + qy * qy),
    ], dtype=np.float64))


def shelf_ceiling_clearance(obj_pos, shelves, shelf_hx=0.10, shelf_hy=0.08, board_thick=0.02):
    """Vertical free space (m) from obj_pos z to the underside of any shelf board directly above it."""
    if shelves is None or len(shelves) == 0:
        return float('inf')
    ox, oy, oz = [float(v) for v in obj_pos]
    clr = float('inf')
    for sh in np.asarray(shelves, dtype=np.float64):
        if sh[2] > oz + 0.02 and abs(sh[0] - ox) < shelf_hx + 0.03 and abs(sh[1] - oy) < shelf_hy + 0.03:
            clr = min(clr, float(sh[2] - board_thick - oz))
    return clr


def select_grasp_pose(obj_pos, obj_axis, shelves=None, extents=None, default_rd=RD_SIDE):
    """Select optimal Robotiq 2F-85 grasp orientation Rd and approach metadata.

    Returns dict:
      mode:       'side_upright' | 'top_down' | 'side_longitudinal' | 'pitched_pinch'
      Rd:         (3, 3) target tool rotation matrix in base_link (SO(3))
      approach:   (3,) unit approach vector (tool +Z in base_link)
      finger_ax:  (3,) unit 2F-85 finger closing axis (tool +X in base_link)
      clearance:  float vertical clearance above object (m)
      feasible:   bool (True if minor span fits 2F-85 stroke)
      pre_offset: (3,) recommended pre-grasp offset from object center (m)
    """
    e1 = _unit(obj_axis) if obj_axis is not None else np.array([0.0, 0.0, 1.0])
    if np.linalg.norm(e1) < 1e-9:
        e1 = np.array([0.0, 0.0, 1.0])
    feasible = True
    if extents is not None:
        ext = np.asarray(extents, dtype=np.float64)
        # Minor cross-section (minimum of mid/minor or 2nd extent) must fit 2F-85 opening
        if len(ext) >= 2 and float(min(ext[1], ext[-1])) > GRIPPER_MAX_M - GRIPPER_MARGIN_M:
            feasible = False

    clr = shelf_ceiling_clearance(obj_pos, shelves)

    # Case 1: Upright object -> horizontal side grasp
    if abs(e1[2]) >= UPRIGHT_Z_THR:
        Rd = np.asarray(default_rd, dtype=np.float64).copy()
        return dict(mode='side_upright', Rd=Rd, approach=Rd[:, 2], finger_ax=Rd[:, 0],
                    clearance=clr, feasible=feasible, pre_offset=np.array([-0.10, 0.0, 0.0]))

    # Lying object: project principal axis onto horizontal plane
    h = _unit(np.array([e1[0], e1[1], 0.0], dtype=np.float64))
    if np.linalg.norm(h) < 1e-9:
        h = np.array([1.0, 0.0, 0.0], dtype=np.float64)

    # Case 2: Open top / top shelf -> pure Top-Down within Kinova Gen3 vertical reach, else 50 deg pitched-top
    r_xy = float(np.hypot(obj_pos[0], obj_pos[1]))
    if clr >= TOP_CLEARANCE_M and r_xy <= TOP_REACH_MAX_M:
        z_tool = np.array([0.0, 0.0, -1.0], dtype=np.float64)
        x_tool = _unit(np.array([-h[1], h[0], 0.0], dtype=np.float64))
        # Choose sign closest to default finger axis (0, -1, 0) to minimize joint-7 wrist twist
        if float(x_tool @ default_rd[:, 0]) < 0.0:
            x_tool = -x_tool
        y_tool = _unit(np.cross(z_tool, x_tool))
        Rd = np.column_stack((x_tool, y_tool, z_tool))
        return dict(mode='top_down', Rd=Rd, approach=z_tool, finger_ax=x_tool,
                    clearance=clr, feasible=feasible, pre_offset=np.array([0.0, 0.0, 0.10]))

    if clr >= TOP_CLEARANCE_M:
        # Far open shelf: 50 deg pitched-top extends Kinova Gen3 reach while fingers stay perp to h
        z_tool = _unit(np.array([np.cos(PITCH_TOP_RAD), 0.0, -np.sin(PITCH_TOP_RAD)], dtype=np.float64))
        x_tool = _unit(np.cross(z_tool, h))
        if float(x_tool @ default_rd[:, 0]) < 0.0:
            x_tool = -x_tool
        y_tool = _unit(np.cross(z_tool, x_tool))
        Rd = np.column_stack((x_tool, y_tool, z_tool))
        return dict(mode='pitched_top', Rd=Rd, approach=z_tool, finger_ax=x_tool,
                    clearance=clr, feasible=feasible, pre_offset=-0.10 * z_tool)

    # Case 3: Inside tight shelf, lying roughly along +/-X -> horizontal side grasp across 60 mm diameter
    if abs(h[0]) >= LONGITUDINAL_COS:
        Rd = np.asarray(default_rd, dtype=np.float64).copy()
        return dict(mode='side_longitudinal', Rd=Rd, approach=Rd[:, 2], finger_ax=Rd[:, 0],
                    clearance=clr, feasible=feasible, pre_offset=np.array([-0.10, 0.0, 0.0]))

    # Case 4: Inside tight shelf, lying transverse/angled -> 38 deg pitched pinch perp to both approach and h
    z_tool = _unit(np.array([np.cos(PITCH_SHELF_RAD), 0.0, -np.sin(PITCH_SHELF_RAD)], dtype=np.float64))
    x_tool = _unit(np.cross(z_tool, h))
    if float(x_tool @ default_rd[:, 0]) < 0.0:
        x_tool = -x_tool
    y_tool = _unit(np.cross(z_tool, x_tool))
    Rd = np.column_stack((x_tool, y_tool, z_tool))
    pre_off = -0.10 * z_tool
    return dict(mode='pitched_pinch', Rd=Rd, approach=z_tool, finger_ax=x_tool,
                clearance=clr, feasible=feasible, pre_offset=pre_off)


def slerp_rot(R_cur, R_tgt, max_rad):
    """Exact SO(3) geodesic step from R_cur toward R_tgt capped at angular step `max_rad` (rad)."""
    w = kin.rot_err(R_cur, R_tgt)
    ang = float(np.linalg.norm(w))
    if ang < 1e-9:
        return np.asarray(R_tgt, dtype=np.float64).copy()
    step = min(ang, float(max_rad))
    axis = w / ang
    K = np.array([[0.0, -axis[2], axis[1]],
                  [axis[2], 0.0, -axis[0]],
                  [-axis[1], axis[0], 0.0]], dtype=np.float64)
    dR = np.eye(3) + np.sin(step) * K + (1.0 - np.cos(step)) * (K @ K)
    return dR @ np.asarray(R_cur, dtype=np.float64)


def run_self_test():
    """Verify PCA accuracy, SO(3) orthogonality, perpendicularity, SLERP, and Kinova Gen3 IK reachability."""
    print('=== Grasp Pose (Upright & Lying PCA + Gen3 IK) Self-Test ===')
    rng = np.random.default_rng(42)
    r, h = 0.03, 0.10
    shelves = np.array([[0.72, 0.0, 0.05], [0.72, 0.0, 0.25], [0.72, 0.25, 0.25]])

    def sample_cylinder(center, axis, n=800):
        a = _unit(axis)
        ref = np.array([1.0, 0.0, 0.0]) if abs(a[0]) < 0.9 else np.array([0.0, 1.0, 0.0])
        u = _unit(np.cross(a, ref))
        v = _unit(np.cross(a, u))
        ang = rng.uniform(0.0, 2.0 * np.pi, n)
        s = rng.uniform(-h / 2, h / 2, n)
        return (center + s[:, None] * a + r * np.cos(ang)[:, None] * u
                + r * np.sin(ang)[:, None] * v + rng.normal(0, 0.0008, (n, 3)))

    cases = [
        ('upright_lower',    np.array([0.72, 0.0, 0.10]),  np.array([0.0, 0.0, 1.0]),  'side_upright'),
        ('lying_table_y',    np.array([0.55, 0.20, 0.15]), np.array([0.0, 1.0, 0.0]),  'top_down'),
        ('lying_table_45',   np.array([0.55, -0.15, 0.15]), np.array([1.0, 1.0, 0.0]), 'top_down'),
        ('lying_farshelf_y', np.array([0.72, 0.25, 0.28]), np.array([0.0, 1.0, 0.0]),  'pitched_top'),
        ('lying_shelf_x',    np.array([0.72, 0.0, 0.08]),  np.array([1.0, 0.0, 0.0]),  'side_longitudinal'),
        ('lying_shelf_y',    np.array([0.72, 0.0, 0.08]),  np.array([0.0, 1.0, 0.0]),  'pitched_pinch'),
        ('lying_shelf_45',   np.array([0.72, 0.0, 0.08]),  np.array([0.6, 0.8, 0.0]),  'pitched_pinch'),
    ]

    q_seed = np.deg2rad([-3, 29, -2, 137, -5, -75, 92])
    for name, pos, true_ax, exp_mode in cases:
        pts = sample_cylinder(pos, true_ax)
        est_ax, ext, upright, yaw = estimate_pca_axis(pts)
        # Round-trip through ROS Pose quaternion
        q_ros = axis_to_quat(est_ax)
        rec_ax = quat_to_axis(q_ros)
        ax_err = np.rad2deg(np.arccos(np.clip(abs(float(rec_ax @ _unit(true_ax))), 0.0, 1.0)))
        assert ax_err < 6.0, f'{name}: PCA/quat axis error {ax_err:.2f} deg'

        g = select_grasp_pose(pos, rec_ax, shelves=shelves, extents=ext)
        Rd = g['Rd']
        assert g['mode'] == exp_mode, f'{name}: expected {exp_mode}, got {g["mode"]}'
        assert g['feasible'], f'{name}: expected feasible'
        assert np.allclose(Rd.T @ Rd, np.eye(3), atol=1e-6) and abs(np.linalg.det(Rd) - 1.0) < 1e-6
        # Finger closing axis (Rd[:, 0]) must be perpendicular to bottle principal axis
        perp_dot = abs(float(Rd[:, 0] @ _unit(true_ax)))
        assert perp_dot < 0.12, f'{name}: finger axis not perpendicular to bottle ({perp_dot:.3f})'

        # Verify Kinova Gen3 7-DoF IK reachability + SLERP smoothness from RD_SIDE
        q_sol = kin.solve(q_seed, pos, Rd, iters=300, posture=True)
        T = kin.fk(q_sol)
        pos_err_mm = float(np.linalg.norm(T[:3, 3] - pos)) * 1000.0
        rot_err_deg = np.rad2deg(float(np.linalg.norm(kin.rot_err(T[:3, :3], Rd))))
        assert pos_err_mm < 2.0 and rot_err_deg < 1.5, f'{name}: IK err {pos_err_mm:.2f} mm, {rot_err_deg:.2f} deg'

        # Check SLERP converges cleanly from RD_SIDE to Rd
        Rc = RD_SIDE.copy()
        for _ in range(30):
            Rc = slerp_rot(Rc, Rd, max_rad=0.12)
        slerp_err = np.rad2deg(float(np.linalg.norm(kin.rot_err(Rc, Rd))))
        assert slerp_err < 0.1, f'{name}: SLERP residual {slerp_err:.2f} deg'
        print(f'  [PASS] {name:16s} -> mode={g["mode"]:17s} | PCA err={ax_err:.2f} deg | '
              f'finger.axis={perp_dot:.3f} | IK={pos_err_mm:.2f} mm, {rot_err_deg:.2f} deg | margin={np.rad2deg(kin.margin(q_sol)):.1f} deg')

    # Verify infeasible oversized object rejection (> 85 mm minor axis)
    g_big = select_grasp_pose(np.array([0.72, 0.25, 0.28]), np.array([0.0, 1.0, 0.0]),
                              shelves=shelves, extents=np.array([0.14, 0.10, 0.095]))
    assert not g_big['feasible'], 'Oversized object should be marked infeasible'
    print('  [PASS] oversized_obj    -> correctly flagged infeasible for Robotiq 2F-85 (85 mm max)')
    print('ALL GRASP POSE SELF-TESTS PASSED!')


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--self-test', action='store_true')
    a = ap.parse_args()
    if a.self_test:
        run_self_test()
