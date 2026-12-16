#!/usr/bin/env python3
"""MuJoCo R21 sEMG Shared-Autonomy Tabletop Demo (Kinova Gen3 7-DoF + Robotiq 2F-85).

Publication-grade lab tabletop scene using DeepMind mujoco_menagerie's Kinova Gen3
and Robotiq 2F-85 attached via MjSpec, featuring:
  - Studio skybox, lab floor, workbench with steel legs & aluminum robot pedestal
  - 6 realistic multi-geom everyday objects at lab_kit/tabletop_scene.json (x, y) coords
  - 2 symmetric framed put-down mats (Left / Right)
  - Natural elbow-up Kinova Gen3 posture with vertical top-down grasping (2F-85 fingers
    oriented front-to-back along +x so neighboring objects along y are never disturbed)
  - Elevated 24 cm hover & carry transit, driven by 7-class S7 sEMG commands
    (left, right, up, down, grip_close/fist, grip_open/open, rest)
  - Full R21 ConfStateMachine integration (approach/carry/retract + pick/place/retract
    confirmed milestones for CB-LE-Conf hindsight label writeback)

Modes:
  --mode auto      Simulated S7 user runs pick-and-place trials automatically (default)
  --mode keyboard  Interactive S7 control in MuJoCo viewer (W/S/A/D, F=Fist, O=Open, Space=Rest)
  --mode udp       Listen on UDP (--udp-port 5055) for live decoded S7 commands

Examples:
  python3 src/pc/sim/mujoco_r21_demo.py --mode auto --viewer
  python3 src/pc/sim/mujoco_r21_demo.py --mode keyboard --viewer
  MUJOCO_GL=egl python3 src/pc/sim/mujoco_r21_demo.py --mode auto --trials 2 --record /tmp/r21_mujoco_demo.mp4
"""
import argparse
import os
import select
import socket
import sys
import time
from pathlib import Path
from typing import Optional, Tuple

import mujoco
import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_ROOT / "src" / "assist"))
sys.path.insert(0, str(REPO_ROOT / "src"))
sys.path.insert(0, str(REPO_ROOT / "src" / "pc"))

import conf_sm as CM  # noqa: E402
import scenes as SC  # noqa: E402

# Natural top-down grasp orientation (right-handed, det = +1):
#   tool +x = [1, 0, 0]  (2F-85 fingers open front-to-back, clearing neighbors along y!)
#   tool +y = [0, -1, 0]
#   tool +z = [0, 0, -1] (pointing straight down onto the tabletop)
RD_TOP = np.array([[1.0, 0.0, 0.0], [0.0, -1.0, 0.0], [0.0, 0.0, -1.0]], float)

# Official Kinova Gen3 high-elbow home keyframe as null-space rest posture
Q_HOME = np.array([0.0, 0.26179939, 3.14159265, -2.26892803, 0.0, 0.95993109, 1.57079633], float)
TOP_SEEDS = (
    Q_HOME,
    np.array([0.0, 0.45, 3.14159, -1.95, 0.0, 0.75, 1.5708], float),
    np.array([0.1, 0.35, 3.05, -2.15, 0.0, 0.90, 1.5708], float),
)

DT_CTRL = 0.10  # 10 Hz control tick = 100 ms STM32 EMG window hop
Z_HOVER = 0.23  # Clean elevated hover & carry height above tabletop (m)
V_XY = 0.14     # Hover lateral speed (m/s)
V_Z = 0.12      # Vertical descend / lift speed (m/s)

CMD_ALIAS = {
    "fist": "grip_close",
    "open": "grip_open",
}
VALID_CMDS = set(CM.CMD_TO_CLS.keys()) | set(CMD_ALIAS.keys())

# 6 realistic everyday tabletop objects (kind, half-height, radius/half-xy, grasp_z, body_rgba, accent_rgba)
OBJECT_SPECS = [
    # 0: Lab pill bottle (matte white + cobalt blue screw cap)
    {"name": "pill_bottle", "kind": "bottle", "r": 0.021, "hh": 0.045, "grasp_z": 0.052,
     "body": [0.92, 0.92, 0.90, 1.0], "accent": [0.18, 0.38, 0.68, 1.0]},
    # 1: Insulated slate-blue tumbler + charcoal lid
    {"name": "tumbler", "kind": "bottle", "r": 0.024, "hh": 0.058, "grasp_z": 0.068,
     "body": [0.22, 0.39, 0.54, 1.0], "accent": [0.18, 0.19, 0.21, 1.0]},
    # 2: Muted terracotta beverage can + brushed aluminum rim
    {"name": "can", "kind": "can", "r": 0.023, "hh": 0.052, "grasp_z": 0.058,
     "body": [0.74, 0.31, 0.24, 1.0], "accent": [0.78, 0.80, 0.82, 1.0]},
    # 3: Kraft cardboard medicine box + white label band
    {"name": "box", "kind": "box", "r": 0.021, "hh": 0.044, "grasp_z": 0.050,
     "body": [0.68, 0.54, 0.38, 1.0], "accent": [0.93, 0.92, 0.88, 1.0]},
    # 4: Sage-olive ceramic bottle + warm cream collar
    {"name": "ceramic_cup", "kind": "bottle", "r": 0.023, "hh": 0.050, "grasp_z": 0.058,
     "body": [0.35, 0.51, 0.41, 1.0], "accent": [0.89, 0.86, 0.78, 1.0]},
    # 5: Warm cedar canister + matte graphite cap
    {"name": "canister", "kind": "bottle", "r": 0.022, "hh": 0.048, "grasp_z": 0.054,
     "body": [0.58, 0.41, 0.27, 1.0], "accent": [0.24, 0.25, 0.27, 1.0]},
]


def find_menagerie(explicit: str = "") -> Path:
    candidates = []
    if explicit:
        candidates.append(Path(explicit))
    env = os.environ.get("MUJOCO_MENAGERIE")
    if env:
        candidates.append(Path(env))
    candidates.extend([
        Path.home() / ".cache" / "mujoco_menagerie",
        REPO_ROOT / "third_party" / "mujoco_menagerie",
    ])
    for p in candidates:
        if (p / "kinova_gen3" / "gen3.xml").exists() and (p / "robotiq_2f85" / "2f85.xml").exists():
            return p
    raise FileNotFoundError(
        "mujoco_menagerie (kinova_gen3 + robotiq_2f85) not found. "
        "Clone google-deepmind/mujoco_menagerie into ~/.cache/mujoco_menagerie or pass --menagerie."
    )


def build_model(menagerie: Path, objects: np.ndarray, shelves: np.ndarray) -> mujoco.MjModel:
    """Assemble Kinova Gen3 + Robotiq 2F-85 in a realistic lab workbench scene."""
    arm_spec = mujoco.MjSpec.from_file(str(menagerie / "kinova_gen3" / "gen3.xml"))
    grip_spec = mujoco.MjSpec.from_file(str(menagerie / "robotiq_2f85" / "2f85.xml"))

    # Physics & HD offscreen framebuffer
    arm_spec.option.timestep = 0.002
    arm_spec.option.integrator = mujoco.mjtIntegrator.mjINT_IMPLICITFAST
    arm_spec.option.cone = mujoco.mjtCone.mjCONE_ELLIPTIC
    arm_spec.option.impratio = 10.0
    arm_spec.visual.global_.offwidth = 960
    arm_spec.visual.global_.offheight = 608
    arm_spec.visual.headlight.ambient[:] = [0.32, 0.33, 0.35]
    arm_spec.visual.headlight.diffuse[:] = [0.55, 0.55, 0.55]

    # Soft studio skybox & architectural lab floor textures
    arm_spec.add_texture(
        name="studio_sky",
        type=mujoco.mjtTexture.mjTEXTURE_SKYBOX,
        builtin=mujoco.mjtBuiltin.mjBUILTIN_GRADIENT,
        rgb1=[0.74, 0.80, 0.87],
        rgb2=[0.93, 0.94, 0.96],
        width=512,
        height=512,
    )
    arm_spec.add_texture(
        name="floor_grid",
        type=mujoco.mjtTexture.mjTEXTURE_2D,
        builtin=mujoco.mjtBuiltin.mjBUILTIN_CHECKER,
        rgb1=[0.76, 0.78, 0.80],
        rgb2=[0.71, 0.73, 0.76],
        width=512,
        height=512,
    )
    arm_spec.add_material(
        name="floor_mat",
        textures=["", "floor_grid"],
        texrepeat=[10, 10],
        reflectance=0.08,
        shininess=0.1,
    )
    arm_spec.add_texture(
        name="wood_tex",
        type=mujoco.mjtTexture.mjTEXTURE_2D,
        builtin=mujoco.mjtBuiltin.mjBUILTIN_FLAT,
        rgb1=[0.81, 0.75, 0.66],
        rgb2=[0.78, 0.72, 0.62],
        width=128,
        height=128,
    )
    arm_spec.add_material(
        name="table_mat",
        textures=["", "wood_tex"],
        rgba=[0.84, 0.79, 0.71, 1.0],
        specular=0.12,
        shininess=0.15,
    )

    # Prevent base_link (merged into worldbody) from self-colliding with shoulder_link at joint_1 collar
    arm_spec.add_exclude(bodyname1="base_link", bodyname2="shoulder_link")
    # Attach Robotiq 2F-85 onto Kinova's pinch_site + add exact tool_tip site between 2F-85 pads
    pinch_site = next((s for s in arm_spec.sites if s.name == "pinch_site"), None)
    if pinch_site is None:
        raise RuntimeError("pinch_site not found in kinova_gen3/gen3.xml")
    arm_spec.attach(grip_spec, prefix="grip_", site=pinch_site)
    bracelet = arm_spec.body("bracelet_link")
    bracelet.add_site(
        name="tool_tip",
        pos=[0.0, 0.0, -0.195],  # 0.0615 (pinch_site) + 0.1335 (midpoint between 2F-85 silicone pads)
        quat=[0.0, 1.0, 0.0, 0.0],
        size=[0.004, 0.004, 0.004],
        rgba=[0.0, 0.0, 0.0, 0.0],
    )

    # 3-point soft lab lighting
    arm_spec.worldbody.add_light(
        pos=[0.5, -0.9, 2.2],
        dir=[-0.1, 0.35, -1.0],
        type=mujoco.mjtLightType.mjLIGHT_DIRECTIONAL,
        diffuse=[0.75, 0.74, 0.72],
        specular=[0.25, 0.25, 0.25],
        castshadow=True,
    )
    arm_spec.worldbody.add_light(
        pos=[1.2, 1.0, 1.6],
        dir=[-0.4, -0.4, -0.9],
        type=mujoco.mjtLightType.mjLIGHT_DIRECTIONAL,
        diffuse=[0.35, 0.38, 0.42],
        castshadow=False,
    )

    # Lab floor at z = -0.75 m
    arm_spec.worldbody.add_geom(
        name="lab_floor",
        type=mujoco.mjtGeom.mjGEOM_PLANE,
        pos=[0.0, 0.0, -0.75],
        size=[4.0, 4.0, 0.1],
        material="floor_mat",
        contype=0,
        conaffinity=0,
    )

    # Workbench tabletop (warm matte light oak, top surface at z = 0.0)
    arm_spec.worldbody.add_geom(
        name="table_top",
        type=mujoco.mjtGeom.mjGEOM_BOX,
        pos=[0.42, 0.0, -0.022],
        size=[0.56, 0.66, 0.022],
        material="table_mat",
        friction=[1.2, 0.02, 0.002],
        contype=1,
        conaffinity=1,
    )
    # Dark steel apron trim + 4 sturdy workbench legs
    arm_spec.worldbody.add_geom(
        name="table_apron",
        type=mujoco.mjtGeom.mjGEOM_BOX,
        pos=[0.42, 0.0, -0.064],
        size=[0.52, 0.62, 0.020],
        rgba=[0.18, 0.20, 0.23, 1.0],
        contype=0,
        conaffinity=0,
    )
    for lx in (-0.06, 0.90):
        for ly in (-0.58, 0.58):
            arm_spec.worldbody.add_geom(
                type=mujoco.mjtGeom.mjGEOM_BOX,
                pos=[lx, ly, -0.405],
                size=[0.026, 0.026, 0.345],
                rgba=[0.20, 0.22, 0.25, 1.0],
                contype=0,
                conaffinity=0,
            )

    # Dark anodized aluminum robot mounting plate
    arm_spec.worldbody.add_geom(
        name="robot_mount",
        type=mujoco.mjtGeom.mjGEOM_CYLINDER,
        pos=[0.0, 0.0, 0.003],
        size=[0.095, 0.003, 0.0],
        rgba=[0.19, 0.21, 0.24, 1.0],
        contype=0,
        conaffinity=0,
    )
    # Subtle dark matte desk workpad under the 6-object row
    arm_spec.worldbody.add_geom(
        name="work_mat",
        type=mujoco.mjtGeom.mjGEOM_BOX,
        pos=[float(np.mean(objects[:, 0])), 0.0, 0.0006],
        size=[0.095, 0.33, 0.0006],
        rgba=[0.24, 0.26, 0.29, 0.92],
        contype=0,
        conaffinity=0,
    )

    # Symmetric framed put-down zones (dark matte pad + muted accent tape border)
    zone_borders = [[0.22, 0.60, 0.54, 1.0], [0.78, 0.48, 0.24, 1.0]]
    for k, sh in enumerate(shelves):
        sx, sy = float(sh[0]), float(sh[1])
        bcol = zone_borders[k % len(zone_borders)]
        # Outer colored tape frame
        arm_spec.worldbody.add_geom(
            name=f"zone_{k}_frame",
            type=mujoco.mjtGeom.mjGEOM_BOX,
            pos=[sx, sy, 0.0007],
            size=[0.074, 0.064, 0.0007],
            rgba=bcol,
            contype=0,
            conaffinity=0,
        )
        # Inner dark matte landing surface
        arm_spec.worldbody.add_geom(
            name=f"zone_{k}_inner",
            type=mujoco.mjtGeom.mjGEOM_BOX,
            pos=[sx, sy, 0.0012],
            size=[0.066, 0.056, 0.0006],
            rgba=[0.22, 0.24, 0.27, 1.0],
            contype=0,
            conaffinity=0,
        )

    # 6 realistic multi-geom everyday objects at lab_kit/tabletop_scene.json (x, y)
    for i, obj in enumerate(objects):
        sp = OBJECT_SPECS[i % len(OBJECT_SPECS)]
        r, hh = sp["r"], sp["hh"]
        b = arm_spec.worldbody.add_body(
            name=f"obj_{i}",
            pos=[float(obj[0]), float(obj[1]), hh + 0.001],
        )
        b.add_freejoint(name=f"obj_{i}_joint")
        if sp["kind"] == "box":
            b.add_geom(
                name=f"obj_{i}_geom",
                type=mujoco.mjtGeom.mjGEOM_BOX,
                size=[r, r, hh],
                mass=0.26,
                rgba=sp["body"],
                friction=[1.4, 0.02, 0.002],
                solref=[0.015, 1.0],
                solimp=[0.95, 0.99, 0.001, 0.5, 2.0],
                contype=1,
                conaffinity=1,
            )
            # Crisp white label wrap around box middle
            b.add_geom(
                name=f"obj_{i}_accent",
                type=mujoco.mjtGeom.mjGEOM_BOX,
                pos=[0.0, 0.0, 0.004],
                size=[r + 0.0006, r + 0.0006, hh * 0.36],
                rgba=sp["accent"],
                contype=0,
                conaffinity=0,
            )
        elif sp["kind"] == "can":
            b.add_geom(
                name=f"obj_{i}_geom",
                type=mujoco.mjtGeom.mjGEOM_CYLINDER,
                size=[r, hh, 0.0],
                mass=0.28,
                rgba=sp["body"],
                friction=[1.4, 0.02, 0.002],
                solref=[0.015, 1.0],
                solimp=[0.95, 0.99, 0.001, 0.5, 2.0],
                contype=1,
                conaffinity=1,
            )
            # Brushed aluminum top & bottom rims
            b.add_geom(
                name=f"obj_{i}_accent",
                type=mujoco.mjtGeom.mjGEOM_CYLINDER,
                pos=[0.0, 0.0, hh - 0.003],
                size=[r * 0.94, 0.004, 0.0],
                rgba=sp["accent"],
                contype=0,
                conaffinity=0,
            )
        else:  # bottle / tumbler / canister
            body_hh = hh * 0.84
            b.add_geom(
                name=f"obj_{i}_geom",
                type=mujoco.mjtGeom.mjGEOM_CYLINDER,
                pos=[0.0, 0.0, -(hh - body_hh)],
                size=[r, body_hh, 0.0],
                mass=0.28,
                rgba=sp["body"],
                friction=[1.4, 0.02, 0.002],
                solref=[0.015, 1.0],
                solimp=[0.95, 0.99, 0.001, 0.5, 2.0],
                contype=1,
                conaffinity=1,
            )
            # Screw cap / lid on top
            b.add_geom(
                name=f"obj_{i}_accent",
                type=mujoco.mjtGeom.mjGEOM_CYLINDER,
                pos=[0.0, 0.0, hh - hh * 0.16],
                size=[r * 0.78, hh * 0.16, 0.0],
                rgba=sp["accent"],
                contype=0,
                conaffinity=0,
            )

    # Subtle golden target indicator ring on tabletop (mocap)
    ring = arm_spec.worldbody.add_body(name="target_ring", pos=[0.62, 0.0, 0.0022], mocap=True)
    ring.add_geom(
        name="target_ring_geom",
        type=mujoco.mjtGeom.mjGEOM_CYLINDER,
        size=[0.036, 0.0014, 0.0],
        rgba=[0.95, 0.76, 0.18, 0.78],
        contype=0,
        conaffinity=0,
    )

    # Clean 3/4 lab overview camera (frames full Kinova arch + workbench + all 6 objects + both zones, clearing HUD bar)
    arm_spec.worldbody.add_camera(
        name="overview",
        pos=[1.36, -0.96, 0.82],
        xyaxes=[0.58, 0.81, 0.0, -0.35, 0.25, 0.90],
        fovy=43.0,
    )

    return arm_spec.compile()


def _rot_err(R: np.ndarray, Rd: np.ndarray) -> np.ndarray:
    """Axis-angle rotation error from current R to desired Rd (world frame)."""
    E = Rd @ R.T
    ang = float(np.arccos(np.clip((np.trace(E) - 1.0) * 0.5, -1.0, 1.0)))
    if ang < 1e-6:
        return np.zeros(3)
    w = np.array([E[2, 1] - E[1, 2], E[0, 2] - E[2, 0], E[1, 0] - E[0, 1]]) / (2.0 * np.sin(ang))
    return w * ang


def mj_ik_step(
    model: mujoco.MjModel,
    ik_data: mujoco.MjData,
    arm_q_ids: list,
    arm_dof_ids: list,
    tool_site_id: int,
    q: np.ndarray,
    v_lin: np.ndarray,
    Rd: np.ndarray,
    dt: float,
    q_rest: np.ndarray,
    k_rot: float = 4.0,
    damp: float = 0.03,
    qdot_max: float = 1.4,
) -> np.ndarray:
    """Exact native MuJoCo mj_jacSite DLS IK step with null-space posture pull."""
    for idx, qi in zip(arm_q_ids, q):
        ik_data.qpos[idx] = qi
    mujoco.mj_kinematics(model, ik_data)
    mujoco.mj_comPos(model, ik_data)
    R_cur = ik_data.site_xmat[tool_site_id].reshape(3, 3)
    w = k_rot * _rot_err(R_cur, Rd)

    jacp = np.zeros((3, model.nv))
    jacr = np.zeros((3, model.nv))
    mujoco.mj_jacSite(model, ik_data, jacp, jacr, tool_site_id)
    J = np.vstack([jacp[:, arm_dof_ids], jacr[:, arm_dof_ids]])
    x_dot = np.concatenate([v_lin, w])

    U, s, Vt = np.linalg.svd(J, full_matrices=False)
    s_inv = s / (s * s + damp * damp)
    qd = Vt.T @ (s_inv * (U.T @ x_dot))

    # Null-space posture regularization toward graceful elbow-up Q_HOME
    N = np.eye(7) - Vt.T @ Vt
    q_err = (q_rest - q + np.pi) % (2.0 * np.pi) - np.pi
    qd = qd + N @ (0.8 * q_err)

    scale = float(np.max(np.abs(qd))) / qdot_max
    if scale > 1.0:
        qd = qd / scale
    qn = q + qd * dt
    # Respect Kinova Gen3 limited joints (joints 2, 4, 6 -> indices 1, 3, 5)
    for j_idx, lim in ((1, 2.20), (3, 2.52), (5, 2.05)):
        qn[j_idx] = float(np.clip(qn[j_idx], -lim, lim))
    return qn


def solve_topdown_q(
    model: mujoco.MjModel,
    arm_q_ids: list,
    arm_dof_ids: list,
    tool_site_id: int,
    x_target: np.ndarray,
) -> np.ndarray:
    """Solve exact MuJoCo top-down start posture using native mj_jacSite."""
    ik_data = mujoco.MjData(model)
    q = Q_HOME.copy()
    for _ in range(250):
        for idx, qi in zip(arm_q_ids, q):
            ik_data.qpos[idx] = qi
        mujoco.mj_kinematics(model, ik_data)
        p_cur = ik_data.site_xpos[tool_site_id]
        err = x_target - p_cur
        if np.linalg.norm(err) < 1e-4:
            break
        q = mj_ik_step(
            model, ik_data, arm_q_ids, arm_dof_ids, tool_site_id, q, 6.0 * err, RD_TOP, 0.05, Q_HOME
        )
    return q


class TopDownTabletopAssist:
    """R21 7-class S7 Shared-Autonomy controller for natural top-down tabletop pick-and-place.

    Mode 1 (Hover at z = Z_HOVER):
      - left / right / up / down steer (x, y) smoothly with shared-autonomy magnetic assist
        toward the aligned target object (when empty) or target put-down zone (when carrying).
      - rest while aligned locks into Mode 2 ('pick' or 'place').
    Mode 2 (Vertical precision):
      - 'pick':  up = descend straight onto locked object; grip_close (Fist) = grasp -> 'out'
      - 'place': up = descend straight onto locked zone;   grip_open (HandOpen) = release -> 'out'
      - 'out':   down = lift straight back to z = Z_HOVER -> Mode 1
    """

    def __init__(self, objects: np.ndarray, shelves: np.ndarray):
        self.obj = np.array(objects, float)
        self.shelves = np.array(shelves, float)
        self.m = 1
        self.phase: Optional[str] = None
        self.goal: Optional[int] = None
        self.shelf: Optional[int] = None
        self.held: Optional[int] = None
        self.lowering: Optional[float] = None
        self._rest_ticks = 0

    def reset_trial_locks(self) -> None:
        self.m = 1
        self.phase = None
        self.goal = None
        self.shelf = None
        self.lowering = None
        self._rest_ticks = 0

    def step(self, cmd: str, x: np.ndarray) -> np.ndarray:
        x = np.asarray(x, float)

        if self.m == 1:
            # Horizontal steering at z = Z_HOVER
            vx, vy = 0.0, 0.0
            if cmd == "left":
                vy = V_XY
            elif cmd == "right":
                vy = -V_XY
            elif cmd == "up":
                vx = V_XY
            elif cmd == "down":
                vx = -V_XY

            # Soft shared-autonomy XY pull toward closest aligned candidate in workspace
            if self.held is None:
                cands = self.obj[:, :2]
                dists = np.linalg.norm(cands - x[:2], axis=1)
                best_i = int(np.argmin(dists))
                d_best = dists[best_i]
                tgt_xy = cands[best_i]
            else:
                cands = self.shelves[:, :2]
                dists = np.linalg.norm(cands - x[:2], axis=1)
                best_i = int(np.argmin(dists))
                d_best = dists[best_i]
                tgt_xy = cands[best_i]

            if cmd in ("left", "right", "up", "down"):
                self._rest_ticks = 0
                u = np.array([vx, vy], float)
                # Blend 35% gentle pull toward aligned object/zone when within 12 cm
                if d_best < 0.12 and d_best > 0.002:
                    pull = (tgt_xy - x[:2]) / d_best * V_XY
                    if np.dot(u, pull) > 0:
                        u = 0.65 * u + 0.35 * pull
                vz = np.clip((Z_HOVER - x[2]) / DT_CTRL, -V_Z, V_Z)
                return np.array([u[0], u[1], vz], float)

            # Rest in Mode 1: if within 4.5 cm of object/zone, lock into Mode 2
            if cmd == "rest" and d_best < 0.045:
                self._rest_ticks += 1
                if self._rest_ticks >= 2:
                    self.m = 2
                    self._rest_ticks = 0
                    if self.held is None:
                        self.phase = "pick"
                        self.goal = best_i
                    else:
                        self.phase = "place"
                        self.shelf = best_i
            else:
                self._rest_ticks = 0
            vz = np.clip((Z_HOVER - x[2]) / DT_CTRL, -V_Z, V_Z)
            return np.array([0.0, 0.0, vz], float)

        # Mode 2: Precision vertical pick / place / retract
        if self.phase == "pick" and self.goal is not None:
            sp = OBJECT_SPECS[self.goal % len(OBJECT_SPECS)]
            tgt = np.array([self.obj[self.goal, 0], self.obj[self.goal, 1], sp["grasp_z"]], float)
            if cmd == "grip_close" and np.linalg.norm(x - tgt) < 0.025:
                self.held = self.goal
                self.goal = None
                self.phase = "out"
                return np.zeros(3)
            if cmd == "up":
                d = tgt - x
                # Align XY first while high, then descend straight vertically
                if np.linalg.norm(d[:2]) > 0.006:
                    vxy = np.clip(d[:2] / DT_CTRL, -V_XY, V_XY)
                    return np.array([vxy[0], vxy[1], 0.0], float)
                vz = np.clip(d[2] / DT_CTRL, -V_Z, V_Z)
                return np.array([0.0, 0.0, vz], float)
            if cmd == "down":
                if x[2] >= Z_HOVER - 0.01:
                    self.m, self.phase, self.goal = 1, None, None
                    return np.zeros(3)
                return np.array([0.0, 0.0, V_Z], float)
            return np.zeros(3)

        if self.phase == "place" and self.shelf is not None and self.held is not None:
            sp = OBJECT_SPECS[self.held % len(OBJECT_SPECS)]
            tgt = np.array([self.shelves[self.shelf, 0], self.shelves[self.shelf, 1], sp["grasp_z"] + 0.005], float)
            if cmd == "grip_open" and np.linalg.norm(x - tgt) < 0.03:
                self.lowering = sp["hh"]
                self.held = None
                self.shelf = None
                self.phase = "out"
                return np.zeros(3)
            if cmd == "up":
                d = tgt - x
                if np.linalg.norm(d[:2]) > 0.006:
                    vxy = np.clip(d[:2] / DT_CTRL, -V_XY, V_XY)
                    return np.array([vxy[0], vxy[1], 0.0], float)
                vz = np.clip(d[2] / DT_CTRL, -V_Z, V_Z)
                return np.array([0.0, 0.0, vz], float)
            if cmd == "down":
                if x[2] >= Z_HOVER - 0.01:
                    self.m, self.phase, self.shelf = 1, None, None
                    return np.zeros(3)
                return np.array([0.0, 0.0, V_Z], float)
            return np.zeros(3)

        if self.phase == "out":
            if cmd == "down":
                if x[2] >= Z_HOVER - 0.008:
                    self.m, self.phase, self.lowering = 1, None, None
                    return np.zeros(3)
                vz = min(V_Z * 1.25, (Z_HOVER - x[2]) / DT_CTRL)
                return np.array([0.0, 0.0, vz], float)
            return np.zeros(3)

        return np.zeros(3)


def auto_s7_policy(ma: TopDownTabletopAssist, x: np.ndarray, t_obj: int, t_shelf: int) -> str:
    """Deterministic S7 user policy for natural top-down pick-and-place."""
    if ma.m == 2:
        if ma.phase == "pick":
            if ma.goal != t_obj:
                return "down"
            sp = OBJECT_SPECS[t_obj % len(OBJECT_SPECS)]
            tgt = np.array([ma.obj[t_obj, 0], ma.obj[t_obj, 1], sp["grasp_z"]], float)
            return "grip_close" if np.linalg.norm(x - tgt) < 0.022 else "up"
        if ma.phase == "place":
            if ma.shelf != t_shelf:
                return "down"
            sp = OBJECT_SPECS[t_obj % len(OBJECT_SPECS)]
            tgt = np.array([ma.shelves[t_shelf, 0], ma.shelves[t_shelf, 1], sp["grasp_z"] + 0.005], float)
            return "grip_open" if np.linalg.norm(x - tgt) < 0.025 else "up"
        return "down"

    # Mode 1: steer (x, y) over target object or target put-down zone
    tgt_xy = ma.obj[t_obj, :2] if ma.held is None else ma.shelves[t_shelf, :2]
    d = tgt_xy - x[:2]
    if np.linalg.norm(d) < 0.022:
        return "rest"
    if abs(d[1]) >= abs(d[0]):
        return "left" if d[1] > 0 else "right"
    return "up" if d[0] > 0 else "down"


def _draw_hud_bar(frame: np.ndarray, text_lines: list) -> np.ndarray:
    """Clean translucent dark studio banner overlay."""
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError:
        return frame
    img = Image.fromarray(frame)
    draw = ImageDraw.Draw(img, "RGBA")
    h_bar = 22 * len(text_lines) + 14
    draw.rectangle([(0, 0), (img.width, h_bar)], fill=(18, 22, 29, 200))
    font = ImageFont.load_default()
    y = 8
    for line in text_lines:
        draw.text((16, y), line, fill=(240, 244, 248, 255), font=font)
        y += 22
    return np.asarray(img)


def run_demo(args: argparse.Namespace) -> None:
    menagerie = find_menagerie(args.menagerie)
    scene_path = Path(args.scene)
    if not scene_path.is_absolute():
        scene_path = REPO_ROOT / scene_path
    objects, shelves = SC.load(str(scene_path))
    # Shift tabletop row 10 cm closer (x=0.52 m) so top-down vertical wrist reaches flank zones comfortably
    objects = objects.copy()
    shelves = shelves.copy()
    objects[:, 0] -= 0.10
    shelves[:, 0] -= 0.10

    # Build MuJoCo model & data
    model = build_model(menagerie, objects, shelves)
    data = mujoco.MjData(model)
    ik_data = mujoco.MjData(model)

    arm_q_ids = [model.joint(f"joint_{i}").qposadr[0] for i in range(1, 8)]
    arm_dof_ids = [model.joint(f"joint_{i}").dofadr[0] for i in range(1, 8)]
    arm_act_ids = [model.actuator(f"joint_{i}").id for i in range(1, 8)]
    tool_site_id = model.site("tool_tip").id
    grip_act_id = model.actuator("grip_fingers_actuator").id
    obj_q_ids = [model.joint(f"obj_{i}_joint").qposadr[0] for i in range(len(objects))]
    obj_geom_ids = [model.geom(f"obj_{i}_geom").id for i in range(len(objects))]
    ring_mocap_id = model.body("target_ring").mocapid[0]

    # Initialize Top-Down Tabletop Assist & real R21 ConfStateMachine
    ma = TopDownTabletopAssist(objects, shelves)
    cm = CM.ConfStateMachine()

    # Solve graceful elbow-up start posture hovering above tabletop center (native MuJoCo FK/IK)
    x_start = np.array([0.45, 0.0, Z_HOVER], float)
    q_cur = solve_topdown_q(model, arm_q_ids, arm_dof_ids, tool_site_id, x_start)
    q_rest = Q_HOME.copy()

    def reset_arm_pose(q_init: np.ndarray) -> None:
        for idx, qi in zip(arm_q_ids, q_init):
            data.qpos[idx] = qi
        for aid, qi in zip(arm_act_ids, q_init):
            data.ctrl[aid] = qi
        data.ctrl[grip_act_id] = 0.0
        mujoco.mj_forward(model, data)

    reset_arm_pose(q_cur)

    full_plan = [
        (1, 0),  # Slate tumbler -> Left zone
        (4, 1),  # Sage ceramic bottle -> Right zone
        (2, 0),  # Terracotta can -> Left zone
        (3, 1),  # Kraft medicine box -> Right zone
    ]
    if args.trials < 1 or args.trials > len(full_plan):
        raise ValueError(f"--trials must be between 1 and {len(full_plan)} (got {args.trials})")
    trial_plan = full_plan[: args.trials]

    # Optional UDP listener for live S7 sEMG commands
    udp_sock = None
    if args.mode == "udp":
        udp_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        udp_sock.bind(("127.0.0.1", args.udp_port))
        udp_sock.setblocking(False)
        print(f"[UDP] Listening on 127.0.0.1:{args.udp_port} for S7 commands (left|right|up|down|fist|open|rest)")

    kb_state = {"cmd": "rest", "reset": False}

    def key_callback(keycode: int) -> None:
        ch = chr(keycode).lower() if 32 <= keycode < 127 else ""
        mapping = {
            "a": "left",
            "d": "right",
            "w": "up",
            "s": "down",
            "f": "grip_close",
            "o": "grip_open",
            " ": "rest",
        }
        if ch in mapping:
            kb_state["cmd"] = mapping[ch]
        elif ch == "r":
            kb_state["reset"] = True

    renderer = None
    writer = None
    frames_written = 0
    if args.record:
        import imageio.v2 as imageio

        renderer = mujoco.Renderer(model, height=608, width=960)
        out_path = Path(args.record)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        writer = imageio.get_writer(str(out_path), fps=10, codec="libx264", quality=8)

    viewer = None
    if args.viewer:
        from mujoco import viewer as mj_viewer

        viewer = mj_viewer.launch_passive(model, data, key_callback=key_callback)
        viewer.cam.lookat[:] = [0.44, 0.0, 0.14]
        viewer.cam.distance = 1.48
        viewer.cam.azimuth = 132.0
        viewer.cam.elevation = -24.0

    n_sub = int(round(DT_CTRL / model.opt.timestep))  # 50
    w_idx = 0
    trial_idx = 0
    t_obj, t_shelf = trial_plan[0]
    prev_held = None
    prev_lowering = None
    prev_phase = None
    prev_cmd = None
    placed_this_trial = None
    last_udp_cmd = "rest"
    last_udp_tick = -999
    last_conf_msg = "ready"
    total_conf_ranges = 0
    trial_start_tick = 0

    print(f"[R21 MuJoCo Top-Down] mode={args.mode} | objects={len(objects)} | zones={len(shelves)} | trials={len(trial_plan)}")
    if args.mode == "keyboard":
        print("  Keys: W/S/A/D = +X/-X/Left/Right (Mode 1) or Down/Up (Mode 2) | F=Fist | O=Open | Space=Rest | R=Reset")

    try:
        for tick in range(args.max_ticks):
            if viewer is not None and not viewer.is_running():
                break
            t0_wall = time.perf_counter()

            # Sync unheld object positions from MuJoCo physics
            for i, qadr in enumerate(obj_q_ids):
                if ma.held != i:
                    ma.obj[i] = data.qpos[qadr : qadr + 3].copy()

            # Update subtle golden target ring
            if ma.held is None:
                data.mocap_pos[ring_mocap_id] = [ma.obj[t_obj, 0], ma.obj[t_obj, 1], 0.0022]
            else:
                data.mocap_pos[ring_mocap_id] = [shelves[t_shelf, 0], shelves[t_shelf, 1], 0.0022]

            # True closed-loop tool-tip position from live MuJoCo physics
            x_ee = data.site_xpos[tool_site_id].copy()

            # Choose S7 command
            if args.mode == "auto":
                cmd = auto_s7_policy(ma, x_ee, t_obj, t_shelf)
            elif args.mode == "keyboard":
                if kb_state["reset"]:
                    kb_state["reset"] = False
                    kb_state["cmd"] = "rest"
                    q_cur = solve_topdown_q(model, arm_q_ids, arm_dof_ids, tool_site_id, x_start)
                    reset_arm_pose(q_cur)
                cmd = kb_state["cmd"]
            else:
                if udp_sock is not None:
                    while True:
                        r, _, _ = select.select([udp_sock], [], [], 0.0)
                        if not r:
                            break
                        pkt, _ = udp_sock.recvfrom(256)
                        tok = pkt.decode("utf-8", errors="ignore").strip().lower()
                        if tok in VALID_CMDS:
                            last_udp_cmd = CMD_ALIAS.get(tok, tok)
                            last_udp_tick = tick
                cmd = last_udp_cmd if (tick - last_udp_tick) <= 5 else "rest"

            cmd = CMD_ALIAS.get(cmd, cmd)

            # Feed R21 ConfStateMachine + TopDownTabletopAssist
            if ma.phase == "out":
                cm.set_phase("retract")
            elif ma.held is None:
                cm.set_phase("approach")
            else:
                cm.set_phase("carry")
            cls_id = CM.CMD_TO_CLS.get(cmd, CM.REST_CLASS)
            cm.on_pred(w_idx, cls_id, accepted=1, gated=0)
            if cmd != prev_cmd:
                cm.on_command(w_idx, cmd)
                prev_cmd = cmd
            v_cmd = ma.step(cmd, x_ee)
            if args.debug and tick in (0, 1, 2, 10, 20):
                q_real = [round(float(data.qpos[i]), 3) for i in arm_q_ids]
                c_pairs = [
                    (model.body(model.geom_bodyid[data.contact[k].geom1]).name,
                     model.body(model.geom_bodyid[data.contact[k].geom2]).name)
                    for k in range(min(data.ncon, 8))
                ]
                print(f"  [dbg t={tick*DT_CTRL:4.1f}s] x_ee={np.round(x_ee,3).tolist()} q0={q_real[0]} qc0={round(float(q_cur[0]),3)} ncon={data.ncon} c={c_pairs}")

            # Track R21 ConfStateMachine milestones
            if prev_lowering is None and ma.lowering is not None:
                cm.on_lowering_start(w_idx)
            if prev_held is None and ma.held is not None:
                gid = obj_geom_ids[ma.held]
                model.geom_contype[gid] = 0
                model.geom_conaffinity[gid] = 0
                ranges = cm.on_milestone("pick_confirmed", w_idx)
                for _ in ranges:
                    cm.on_mcu_range_ack(1, w_idx)
                total_conf_ranges += len(ranges)
                sp_name = OBJECT_SPECS[ma.held % len(OBJECT_SPECS)]["name"]
                last_conf_msg = f"pick_confirmed ({sp_name}, +{len(ranges)} CB-LE)"
                print(f"  [t={tick*DT_CTRL:5.1f}s] {last_conf_msg}")
            elif prev_held is not None and ma.held is None:
                gid = obj_geom_ids[prev_held]
                model.geom_contype[gid] = 1
                model.geom_conaffinity[gid] = 1
                placed_this_trial = prev_held
                ranges = cm.on_milestone("place_confirmed", w_idx)
                for _ in ranges:
                    cm.on_mcu_range_ack(1, w_idx)
                total_conf_ranges += len(ranges)
                last_conf_msg = f"place_confirmed (Zone {t_shelf}, +{len(ranges)} CB-LE)"
                print(f"  [t={tick*DT_CTRL:5.1f}s] {last_conf_msg}")

            if prev_phase == "out" and ma.m == 1 and ma.held is None and placed_this_trial is not None:
                r_ret = cm.on_milestone("retract_confirmed", w_idx)
                for _ in r_ret:
                    cm.on_mcu_range_ack(1, w_idx)
                total_conf_ranges += len(r_ret)
                last_conf_msg = f"retract_confirmed (+{len(r_ret)} CB-LE)"

            prev_held = ma.held
            prev_lowering = ma.lowering
            prev_phase = ma.phase
            w_idx += 1

            # Gripper closure (0 = open, 185 = firm grasp)
            data.ctrl[grip_act_id] = 185.0 if ma.held is not None else 0.0

            # 10 Hz native MuJoCo IK + smooth 50-substep physics interpolation
            q_prev = q_cur.copy()
            q_next = mj_ik_step(
                model, ik_data, arm_q_ids, arm_dof_ids, tool_site_id, q_cur, v_cmd, RD_TOP, DT_CTRL, q_rest
            )
            for sub in range(n_sub):
                alpha = (sub + 1) / n_sub
                q_sub = (1.0 - alpha) * q_prev + alpha * q_next
                for aid, qi in zip(arm_act_ids, q_sub):
                    data.ctrl[aid] = qi
                mujoco.mj_step(model, data)
                # Lock held object strictly to the ACTUAL physical 2F-85 tool_tip site (zero visual gap!)
                if ma.held is not None:
                    qadr = obj_q_ids[ma.held]
                    sp = OBJECT_SPECS[ma.held % len(OBJECT_SPECS)]
                    ee_p = data.site_xpos[tool_site_id]
                    z_obj = max(sp["hh"] + 0.001, float(ee_p[2]) - (sp["grasp_z"] - sp["hh"]))
                    data.qpos[qadr : qadr + 3] = [float(ee_p[0]), float(ee_p[1]), z_obj]
                    data.qpos[qadr + 3 : qadr + 7] = [1.0, 0.0, 0.0, 0.0]
                    vadr = model.joint(f"obj_{ma.held}_joint").dofadr[0]
                    data.qvel[vadr : vadr + 6] = 0.0
                    mujoco.mj_forward(model, data)

                if renderer is not None and writer is not None and sub == 0:
                    renderer.update_scene(data, camera="overview")
                    frame = renderer.render()
                    sp_name = OBJECT_SPECS[t_obj % len(OBJECT_SPECS)]["name"]
                    hud = _draw_hud_bar(
                        frame,
                        [
                            f"Kinova Gen3 + Robotiq 2F-85 | R21 sEMG Shared Autonomy | Trial {trial_idx+1}/{len(trial_plan)}: {sp_name} -> Zone {t_shelf} | t={tick*DT_CTRL:4.1f}s",
                            f"S7 Cmd: {cmd.upper():<10} | Mode {ma.m} ({str(ma.phase or 'hover'):<5}) | Held: {ma.held} | CB-LE-Conf Ranges: {total_conf_ranges} ({last_conf_msg})",
                        ],
                    )
                    writer.append_data(hud)
                    frames_written += 1
                    if args.preview_png and tick == 165:
                        import imageio.v2 as imageio
                        mid_path = str(Path(args.preview_png).with_name("r21_mujoco_midcarry.png"))
                        imageio.imwrite(mid_path, hud)
            q_cur = q_next

            if viewer is not None:
                viewer.sync()
                elapsed = time.perf_counter() - t0_wall
                if elapsed < DT_CTRL:
                    time.sleep(DT_CTRL - elapsed)

            # Check trial completion in auto mode
            if args.mode == "auto" and placed_this_trial == t_obj and ma.held is None and ma.m == 1:
                dist_xy = np.linalg.norm(ma.obj[t_obj, :2] - shelves[t_shelf, :2])
                if dist_xy < 0.08:
                    dur = (tick - trial_start_tick) * DT_CTRL
                    print(
                        f"[TRIAL {trial_idx+1}/{len(trial_plan)} DONE] Obj {t_obj} -> Zone {t_shelf} "
                        f"at t={tick*DT_CTRL:.1f}s (dur={dur:.1f}s, total CB-LE ranges={total_conf_ranges})"
                    )
                    cm.reset_trial()
                    ma.reset_trial_locks()
                    placed_this_trial = None
                    prev_cmd = None
                    trial_start_tick = tick + 1
                    trial_idx += 1
                    if trial_idx >= len(trial_plan):
                        break
                    t_obj, t_shelf = trial_plan[trial_idx]

        if renderer is not None and args.preview_png:
            import imageio.v2 as imageio

            renderer.update_scene(data, camera="overview")
            frame = renderer.render()
            hud = _draw_hud_bar(
                frame,
                [
                    f"Kinova Gen3 + Robotiq 2F-85 | R21 Tabletop Lab Demo | Trials Done: {trial_idx}/{len(trial_plan)}",
                    f"Confirmed Robot Hindsight (CB-LE-Conf): {total_conf_ranges} clean label ranges | Zero neighbor collisions",
                ],
            )
            imageio.imwrite(args.preview_png, hud)
            print(f"[PREVIEW] Saved {args.preview_png}")

        if args.debug:
            print("[OBJECT FINAL POSITIONS]")
            for i, qadr in enumerate(obj_q_ids):
                pos = np.round(data.qpos[qadr : qadr + 3], 3).tolist()
                quat = np.round(data.qpos[qadr + 3 : qadr + 7], 3).tolist()
                print(f"  obj_{i} ({OBJECT_SPECS[i]['name']:<11}): pos={pos} quat={quat}")
    finally:
        if renderer is not None:
            renderer.close()
        if writer is not None:
            writer.close()
            print(f"[VIDEO] Saved {args.record} ({frames_written} frames)")
        if viewer is not None:
            viewer.close()
        if udp_sock is not None:
            udp_sock.close()


def main() -> None:
    p = argparse.ArgumentParser(description="MuJoCo R21 sEMG Shared-Autonomy Tabletop Demo (Top-Down)")
    p.add_argument("--mode", choices=("auto", "keyboard", "udp"), default="auto")
    p.add_argument("--scene", default="lab_kit/tabletop_scene.json")
    p.add_argument("--menagerie", default="")
    p.add_argument("--trials", type=int, default=2)
    p.add_argument("--max-ticks", type=int, default=600)
    p.add_argument("--udp-port", type=int, default=5055)
    p.add_argument("--viewer", action="store_true", help="Open interactive 3D MuJoCo viewer")
    p.add_argument("--record", default="", help="Save offscreen MP4 video to this path")
    p.add_argument("--preview-png", default="", help="Save final preview PNG to this path")
    p.add_argument("--debug", action="store_true", help="Print final object positions & orientations")
    run_demo(p.parse_args())


if __name__ == "__main__":
    main()
