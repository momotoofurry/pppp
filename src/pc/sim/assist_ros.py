"""Assist demo on the simulated Gen3 in RViz (report 35.57): wrist-direction commands + assist.py drive the arm.

Runs in WSL after src/pc/sim/gen3_sim.sh is up (ROS 2 Humble, mock hardware). Every 100 ms: the command (simulated
user through the board-like decoder, or keys) -> assist.step -> tool velocity -> kin.ik_step -> one-point
JointTrajectory on /joint_trajectory_controller/joint_trajectory; the gripper closes through GripperCommand when the
assist grasps. A CSV log (t, wanted, command, state, goal, P, tool x y z) goes to --log.
Markers: the 'scene' mode keeps publishing the shelves, the objects (grey) and their numbers on /assist_scene; demo /
keys publish the objects coloured by the assist on /assist_objects (orange = the demo's target, green = locked goal,
more opaque = higher P). src/pc/sim/assist.rviz (= kortex_description's view_robot.rviz + these two MarkerArray
displays) shows both: rviz2 -d src/pc/sim/assist.rviz

  python3 src/pc/sim/assist_ros.py demo [--target 0] [--error 0.12] [--seed 1] [--log assist_ros.csv]
  python3 src/pc/sim/assist_ros.py keys [--modes 1] [--assist blend|takeover] [--level 0.6]
      --modes 1 (default, 35.63): mode 1 = free (W/S/A/D up/down/left/right in the plane in front of the shelves),
      mode 2 = W in / S out; switches by itself (stop in front of an object / a shelf -> 2, back at the plane -> 1),
      E switches by hand, H (mode 1 only) back to the start. --modes 0: the 35.62 behaviour.
      35.67: --rule mix (default) / lead; the mode shows as a coloured badge and gripper ball in RViz (blue = mode 1,
      orange = mode 2, grey = assist off) and every mode change rings the terminal bell.
                                                   w up, s down, a left, d right, space = rest (relax), q quit
  blend (default, 35.58): you steer all the time; the arm adds depth toward the likely object; once aligned and sure,
  keep the SAME key to go in, the opposite key backs out, another key steers again; at the object press space and
  wait 1 s to grasp; then move freely (w lifts). takeover (35.57): after a short push the system drives.
  python3 src/pc/sim/assist_ros.py board [--listen 127.0.0.1:50560] [--grip stop|toggle-home] [--events board_events.csv]
      (report 35.82) the keys control (two modes) driven by the board instead of the keyboard: TrignoBridge run
      --firmware lda --classes 9 --preset s7 --udp 50555,50556 with 'report 2' (Rest established = command 'none'),
      src/pc/udp_tcp_relay.py on Windows passes the commands here. Hold semantics as the firmware's latch: up / down /
      left / right stay until the next event; none = relax (stop); grip_open / grip_close (S7 HandOpen / Fist):
      --grip stop (default) = stop, toggle-home = Fist switches the mode (E), HandOpen goes back to the start (H).
      No connection / connection lost = stop. Every event goes to --events with its arrival times.
      35.83: every event is acked (the relay measures the round trip), and the hindsight labels of labeler.py go back
      as 'range,<first>,<last>,<class>' (board window numbers: the last event's window + the control steps since it)
      -> udp_tcp_relay.py -> TrignoBridge --task-udp -> RTL_LABEL_RANGE (firmware rtl_task_s7d). --send-labels 0: off.
      35.86: --grip gripper = Fist closes / HandOpen opens the gripper where it means something (modes.py grip_cmds:
      Fist at the locked object grasps, HandOpen inside the shelf puts down; elsewhere a stop). Goal prior from a
      speech / LLM process: a UDP datagram 'prior,obj,<p0>,<p1>,<p2>' or 'prior,shelf,<p0>,...,<p4>' to
      udp_tcp_relay.py's UDP port reaches here like the board's lines; the object prior is cleared at the grasp, the
      shelf prior at the put-down. Only P(g) and the lock rule change, never a velocity.
      35.85 safety: with TrignoBridge --fwd-pred 1 and 'report 3' every 100 ms window arrives as a heartbeat; no
      heartbeat / event for --deadman s (default 0.5) = stop until the next command event; a 'packets lost' status =
      stop; the board's window numbers come from the heartbeat when there is one (no estimate). Every velocity sent
      to the arm (all modes) passes the workspace box WORKSPACE: a component that would leave it is set to 0.
  python3 src/pc/sim/assist_ros.py scene           shelves + objects + numbers, until Ctrl-C
  python3 src/pc/sim/assist_ros.py home            the arm folded back to Kinova's home pose (poses_sim.json 'home'),
                                                   gripper open
  python3 src/pc/sim/assist_ros.py start           to the task start pose in front of the shelves, gripper open
                                                   (keys / demo go there by themselves first)
"""
import argparse
import os
import select
import socket
import sys
import threading
import termios
import time
import tty

import numpy as np
import rclpy
from builtin_interfaces.msg import Duration
from control_msgs.action import GripperCommand
from rclpy.action import ActionClient
from rclpy.node import Node
from sensor_msgs.msg import JointState
from trajectory_msgs.msg import JointTrajectory, JointTrajectoryPoint
from geometry_msgs.msg import Point, PoseArray
from visualization_msgs.msg import Marker, MarkerArray

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', '..', 'assist'))
import assist as A  # noqa: E402
import assist_sim as S  # noqa: E402
import kin  # noqa: E402
import modes as M
import manual as MAN
import smoother as SM
import natural_start as NS
import labeler as LB  # noqa: E402
import conf_sm as CM  # noqa: E402
import profile_guard as PG  # noqa: E402
import scenes as SC  # noqa: E402
import grip_check as GC  # noqa: E402
import grasp_pose as GP  # noqa: E402

JOINTS = [f'joint_{i}' for i in range(1, 8)]
RD = np.array([[0, 0, 1], [-1, 0, 0], [0, -1, 0]], float)      # tool z forward (+x); tool x (the 2F-85 finger axis) horizontal, so the fingers close sideways on an upright object (35.64)
OBJECTS = np.array([[0.75, 0.25, 0.10], [0.70, -0.25, 0.30], [0.77, 0.0, 0.10]])
# shelf tops (centre): one under each object + two empty ones to put things down (35.59)
SHELVES = np.vstack([OBJECTS - [0, 0, 0.05], [[0.72, -0.25, 0.05], [0.72, 0.25, 0.25]]])
# 35.72: the natural posture first (natural_start.py: arm in line from the base to the tool, elbow up, joint 1 ~ 0)
SEEDS = ([-3, 29, -2, 137, -5, -75, 92], [0, 15, 180, 230, 0, 55, 90], [0, 30, 0, 110, 0, 40, 90], [0, 40, 180, 250, 0, -60, 90],
         [30, 70, 280, 120, 0, -100, 70], [30, 70, 280, 120, 0, -100, 160], [0, 40, 180, 250, 0, -60, 180])
# start point of the demo (35.61): at (0.50, 0, 0.30) the horizontal tool needs the elbow 0.5 deg from its limit; here the
# best posture keeps every limited joint >= 17 deg from its limit
X0 = np.array([0.58, 0.0, 0.35])
CONT = (0, 2, 4, 6)          # 35.92: Gen3 joints 1, 3, 5, 7 turn without limits: the start move takes the short way
TRACK_STEPS = 5              # 35.92: steps in a row over --track-max before the tracking hold


def rebase(q, meas):
    """35.92: every target sent to the arm, its continuous joints written within half a turn of the measured angle.
    The Kortex URDF declares joints 1, 3, 5, 7 continuous and its joint_trajectory_controller (Humble 2.54) sets no
    angle wraparound: if the hardware reports wrapped angles while the command model keeps counting past +-pi, the
    controller would interpolate the long way round (a full turn). Rebased, each step is the short move either way
    (Gazebo / mock hardware: no change, their angles are not wrapped and the model follows them)."""
    r = np.array(q, float).copy()
    for i in CONT:
        r[i] = meas[i] + kin.wrap(r[i] - meas[i])
    return r


class Demo(Node):
    def __init__(self):
        super().__init__('assist_demo')
        self.q = {}
        self.eff = {}
        self.world_objs = None
        self.world_axes = None
        self.create_subscription(JointState, '/joint_states', self._on_js, 10)
        self.create_subscription(PoseArray, '/assist_world/objects', self._on_world_objs, 10)
        self.traj = self.create_publisher(JointTrajectory, '/joint_trajectory_controller/joint_trajectory', 10)
        self.mk = self.create_publisher(MarkerArray, '/assist_objects', 10)
        self.sc = self.create_publisher(MarkerArray, '/assist_scene', 10)
        self.grip = ActionClient(self, GripperCommand, '/robotiq_gripper_controller/gripper_cmd')

    def _on_js(self, m):
        self.q.update(dict(zip(m.name, m.position)))
        if m.effort:
            self.eff.update(dict(zip(m.name, m.effort)))

    def _on_world_objs(self, m):
        if m.poses:
            self.world_objs = np.array([[p.position.x, p.position.y, p.position.z] for p in m.poses], float)
            self.world_axes = np.array([
                GP.quat_to_axis((p.orientation.x, p.orientation.y, p.orientation.z, p.orientation.w))
                for p in m.poses
            ], float)

    def max_effort(self):
        return max((abs(self.eff[j]) for j in JOINTS if j in self.eff), default=0.0)

    def joints(self):
        return np.array([self.q[j] for j in JOINTS])

    def send(self, q, dur, qd=None):
        m = JointTrajectory()
        m.joint_names = JOINTS
        p = JointTrajectoryPoint(positions=[float(v) for v in q],
                                 velocities=[0.0] * 7 if qd is None else [float(v) for v in qd])
        p.time_from_start = Duration(sec=int(dur), nanosec=int((dur % 1) * 1e9))
        m.points = [p]
        self.traj.publish(m)

    def gripper(self, closed):
        if self.grip.wait_for_server(timeout_sec=2.0):
            g = GripperCommand.Goal()
            open_pos = getattr(self, 'grip_open_pos', 0.0)
            g.command.position = 0.8 if float(closed) > 0.5 else float(open_pos)
            g.command.max_effort = 45.0
            fut = self.grip.send_goal_async(g)
            fut.add_done_callback(lambda f, c=float(closed): self._grip_goal(f, c))

    # 35.107: the result of every gripper command -> self.grip_result = (commanded 0/1, position, stalled, reached)
    def _grip_goal(self, fut, closed):
        gh = fut.result()
        if gh is None or not gh.accepted:
            self.grip_result = (closed, None, False, False)
            return
        gh.get_result_async().add_done_callback(lambda f, c=closed: self._grip_done(f, c))

    def _grip_done(self, fut, closed):
        r = fut.result().result
        self.grip_result = (closed, float(r.position), bool(r.stalled), bool(r.reached_goal))

    def markers(self, obj, P, sa, tgt, x):
        """objects coloured by the assist phase + an arrow and a key hint (the hint text is also returned)"""
        arr = MarkerArray()
        code, txt, goal = hint(sa, obj, P, x)
        for i, o in enumerate(obj):
            lb = Marker()
            lb.header.frame_id = 'base_link'
            lb.ns, lb.id, lb.type, lb.action = 'labels', i, Marker.TEXT_VIEW_FACING, Marker.ADD
            lb.pose.position.x, lb.pose.position.y, lb.pose.position.z = map(float, o + [0, 0, 0.09])
            lb.pose.orientation.w = 1.0
            lb.scale.z = 0.05
            lb.color.r = lb.color.g = lb.color.b = lb.color.a = 1.0
            lb.text = str(i)
            arr.markers.append(lb)
            m = Marker()
            m.header.frame_id = 'base_link'
            m.ns, m.id, m.type, m.action = 'objects', i, Marker.CYLINDER, Marker.ADD
            m.pose.position.x, m.pose.position.y, m.pose.position.z = map(float, o)
            m.pose.orientation.w = 1.0
            m.scale.x = m.scale.y = 0.066
            m.scale.z = 0.106
            if goal == i and code in ('go', 'grasp', 'lift', 'carry', 'place', 'pick', 'place_in', 'out', 'lower'):
                rgba = (0.1, 0.9, 0.2, 1.0)                       # chosen: bright green
            elif goal == i and code == 'lead':
                rgba = (1.0, 0.85, 0.1, 0.5 + 0.5 * float(P[i]))   # the system's current guess: yellow
            elif i == tgt:
                rgba = (0.9, 0.5, 0.1, 0.6)                       # the demo's target: orange
            else:
                rgba = (0.6, 0.6, 0.6, 0.4 + 0.4 * float(P[i]))
            m.color.r, m.color.g, m.color.b, m.color.a = map(float, rgba)
            arr.markers.append(m)
        # arrow from the tool to where the assist is heading, and the key hint above the goal
        a_ = Marker()
        a_.header.frame_id = 'base_link'
        a_.ns, a_.id, a_.type = 'hint', 0, Marker.ARROW
        t_ = Marker()
        t_.header.frame_id = 'base_link'
        t_.ns, t_.id, t_.type = 'hint', 1, Marker.TEXT_VIEW_FACING
        if goal is None or code == 'none':
            a_.action = t_.action = Marker.DELETE
        else:
            a_.action = t_.action = Marker.ADD
            end = obj[goal] if code in ('go', 'grasp', 'pick') else (obj[goal] + A.PRE if code == 'lead' else x)
            a_.points = [Point(x=float(x[0]), y=float(x[1]), z=float(x[2])),
                         Point(x=float(end[0]), y=float(end[1]), z=float(end[2]))]
            a_.scale.x, a_.scale.y, a_.scale.z = 0.008, 0.02, 0.03
            col = (0.1, 0.9, 0.2) if code in ('go', 'grasp', 'lift', 'pick') else (1.0, 0.85, 0.1)
            a_.color.r, a_.color.g, a_.color.b, a_.color.a = map(float, col + (0.9,))
            if code not in ('go', 'grasp', 'pick', 'lead'):
                a_.action = Marker.DELETE
            t_.pose.position.x, t_.pose.position.y, t_.pose.position.z = map(float, obj[goal] + [0, 0, 0.16])
            t_.pose.orientation.w = 1.0
            t_.scale.z = 0.06
            t_.color.r = t_.color.g = t_.color.b = t_.color.a = 1.0
            t_.text = txt
        arr.markers += [a_, t_]
        if isinstance(sa, M.ModeAssist):
            arr.markers += mode_markers(sa, code, x)
        self.mk.publish(arr)
        return code, goal


# mode colours (35.67): the user must always see which mode is active (JACO users forget it: Herlant et al. 2016)
MODE_RGB = {1: (0.15, 0.55, 1.0), 2: (1.0, 0.55, 0.1), 'off': (0.6, 0.6, 0.6)}
MODE_NAME = {1: 'MODE 1  up / down / left / right', 2: 'MODE 2  W in / S out'}


def mode_markers(sa, code, x):
    """a badge above the scene and a ball on the gripper, coloured by the mode (grey while the assist is off)"""
    col = MODE_RGB['off'] if code == 'off' else MODE_RGB[sa.m]
    b = Marker()
    b.header.frame_id = 'base_link'
    b.ns, b.id, b.type, b.action = 'mode', 0, Marker.TEXT_VIEW_FACING, Marker.ADD
    b.pose.position.x, b.pose.position.y, b.pose.position.z = 0.55, 0.0, 0.62
    b.pose.orientation.w = 1.0
    b.scale.z = 0.07
    b.color.r, b.color.g, b.color.b, b.color.a = map(float, col + (1.0,))
    b.text = MODE_NAME[sa.m] + ('  (assist off)' if code == 'off' else '')
    g = Marker()
    g.header.frame_id = 'base_link'
    g.ns, g.id, g.type, g.action = 'mode', 1, Marker.SPHERE, Marker.ADD
    g.pose.position.x, g.pose.position.y, g.pose.position.z = map(float, x)
    g.pose.orientation.w = 1.0
    g.scale.x = g.scale.y = g.scale.z = 0.035
    g.color.r, g.color.g, g.color.b, g.color.a = map(float, col + (0.8,))
    return [b, g]


KEY = {'up': 'W', 'down': 'S', 'left': 'A', 'right': 'D'}
HINT_ZH = {'free': '自由控制：移到某個物體前方附近，系統才會開始幫忙',
           'carry': '夾著物體 {g}：自由移動；移到空架子前方停下就會鎖定放置位置',
           'inside_carry': '夾著物體 {g}，還在架子裡：先按 S 退出（W 可稍微抬高）',
           'inside': '在架子裡：先按 S 退出',
           'place_lock': '已鎖定放置位置：按 W 放進去，S 退出並取消',
           'place': '到了：按空白鍵放鬆 1 秒放下物體 {g}，之後按 S 退出',
           'lead': '系統猜是物體 {g}：移到它前面停下（空白鍵）就會鎖定',
           'go': '已鎖定物體 {g}：按 W 接近，S 退出並取消，A／D 取消並往那邊走',
           'grasp': '到了物體 {g}：按空白鍵放鬆 1 秒就夾',
           'lift': '夾到物體 {g}：按 W 抬起來'}


def hint(sa, obj, P, x):
    """-> (code, English text for RViz, goal index) for the current assist phase"""
    if isinstance(sa, M.ModeAssist):
        code, en, zh, g = sa.describe(x)
        sa.hint_zh = zh
        return code, en, g
    if sa.state == 'place':
        if sa.place_ok(x):
            return 'place', 'SPACE 1s: put down', sa.goal
        return 'place_lock', 'W: in / S: cancel', sa.goal
    if sa.state == 'grasped':
        if sa.keep:
            if sa.inside(x):
                return 'inside_carry', 'S: back out', sa.goal
            return 'carry', 'carry', sa.goal
        return 'lift', 'W: lift', sa.goal
    if sa.state == 'steer' and sa.inside(x):
        return 'inside', 'S: back out', None
    if sa.state in ('final', 'approach'):
        g = sa.goal
        if np.linalg.norm(obj[g] - x) < 1.5 * A.GRASP_TOL:
            return 'grasp', 'SPACE 1s: grasp', g
        if sa.mode == 'blend':
            return 'go', 'W: in / S: cancel', g
        k = KEY.get(sa.lock_cmd, '?')
        o = KEY.get(A.OPPOSITE.get(sa.lock_cmd, ''), '?')
        return 'go', f'{k}: in / {o}: back', g
    g = int(np.argmax(P))
    if P[g] >= A.P_ON and sa.state == 'steer' and sa.zone(g, x) > 0:
        return 'lead', f'{g}?', g
    return ('free', '', None) if sa.state == 'steer' else ('none', '', None)


def scene_markers(obj):
    arr = MarkerArray()

    def mk(i, kind, pos, scale, rgba, text=''):
        m = Marker()
        m.header.frame_id = 'base_link'
        m.ns, m.id, m.type, m.action = 'scene', i, kind, Marker.ADD
        m.pose.position.x, m.pose.position.y, m.pose.position.z = map(float, pos)
        m.pose.orientation.w = 1.0
        m.scale.x, m.scale.y, m.scale.z = map(float, scale)
        m.color.r, m.color.g, m.color.b, m.color.a = map(float, rgba)
        m.text = text
        arr.markers.append(m)
    for i, sh in enumerate(SHELVES):
        mk(10 + i, Marker.CUBE, (sh[0], sh[1], sh[2] - 0.01), (0.20, 0.16, 0.02), (0.55, 0.42, 0.30, 1.0))
    for i in range(20, 33):
        m = Marker()
        m.header.frame_id = 'base_link'
        m.ns, m.id, m.action = 'scene', i, Marker.DELETE      # objects / numbers of older versions: drawn live now
        arr.markers.append(m)
    return arr


def keyreader():
    """raw key bytes from the terminal (os.read on the file descriptor: no Python text buffering). A key sets the
    command and it stays until another key: w a s d = direction (held), space = relax (stop), h = back to the start
    pose without quitting (returns 'home' once), q = quit"""
    fd = sys.stdin.fileno()
    if not os.isatty(fd):
        raise SystemExit('keys mode needs an interactive terminal (stdin is not a TTY)')
    old = termios.tcgetattr(fd)
    tty.setcbreak(fd)
    state = {'cmd': 'rest'}
    keys = {b'w': 'up', b's': 'down', b'a': 'left', b'd': 'right', b' ': 'rest',
            b'W': 'up', b'S': 'down', b'A': 'left', b'D': 'right',
            b'c': 'grip_close', b'C': 'grip_close', b'o': 'grip_open', b'O': 'grip_open'}

    def poll():
        while select.select([fd], [], [], 0)[0]:
            data = os.read(fd, 64)
            if not data:
                break
            for i in range(len(data)):
                c = data[i:i + 1]
                if c in (b'q', b'Q'):
                    raise KeyboardInterrupt
                if c in (b'h', b'H'):
                    state['home'], state['cmd'] = True, 'rest'
                    continue
                if c in (b'e', b'E'):
                    state['toggle'], state['cmd'] = True, 'rest'
                    continue
                if c in keys and keys[c] != state['cmd']:
                    state['cmd'] = keys[c]
                    print(f'\r  command: {state["cmd"]:6s}', flush=True)
        if state.pop('toggle', False):
            return 'toggle'
        return 'home' if state.pop('home', False) else state['cmd']
    return poll, lambda: termios.tcsetattr(fd, termios.TCSADRAIN, old)


# 35.85 + R21 tabletop: Cartesian workspace of the tool point (base frame, m).
# y widened to [-0.46, 0.46] for symmetric flank tabletop zones; z_min adapts via sync_workspace_for_shelves()
# so flat-tabletop put-down lowering (shelf_z + 0.05) is never clamped above guard().
WORKSPACE = np.array([[0.45, 0.92], [-0.46, 0.46], [0.06, 0.58]])
WORKSPACE_Z_MIN_DEFAULT = 0.06


def sync_workspace_for_shelves(shelves):
    """Adapt WORKSPACE z_min so tabletop put-down lowering (shelf_z + 0.050) is never clamped by guard()."""
    if shelves is not None and len(shelves):
        WORKSPACE[2, 0] = min(WORKSPACE_Z_MIN_DEFAULT, float(np.min(np.asarray(shelves, float)[:, 2])) + 0.030)
    else:
        WORKSPACE[2, 0] = WORKSPACE_Z_MIN_DEFAULT
    return WORKSPACE


def guard(v, x, dt):
    """zero every velocity component that would take the tool point out of WORKSPACE within this step"""
    v = np.array(v, float)
    nxt = np.asarray(x, float) + v * dt
    hit = (nxt < WORKSPACE[:, 0]) & (v < 0) | (nxt > WORKSPACE[:, 1]) & (v > 0)
    v[hit] = 0.0
    return v, bool(hit.any())


def boardreader(listen, grip, events_path, deadman, conf_sm=None, forbid_prior_imu=False):
    # 35.93: heartbeat age / deadman / window estimate on time.monotonic() (a wall-clock step must not fire them)
    """(report 35.82 + R21) the board's commands over TCP from udp_tcp_relay.py: lines '<relay_ms>,<bridge_ms>,command,
    <window>,<t_us>,<gesture>,<command>,...'. Feeds PK_PRED, PK_COMMAND, and RTL_EV_RANGE / RTL_EV_TASK_US into
    conf_sm when provided. Returns poll() like keyreader."""
    host, port = listen.rsplit(':', 1)
    srv = socket.socket()
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind((host, int(port)))
    srv.listen(1)
    state = {'cmd': 'rest', 'n': 0, 'conn': False, 'w': None, 't': None, 'sock': None, 'alive': None, 'hb': False,
             'pw': None, 'dead': 0, 'last_task_us': None, 'forbid_hits': 0}
    lock = threading.RLock()
    ev = open(events_path, 'w', encoding='utf-8')
    ev.write('recv_unix_ms,relay_unix_ms,bridge_unix_ms,window,command,gesture,applied\n')
    G9_MAP = {'WristExt': 0, 'WristFlex': 1, 'RadialDev': 2, 'UlnarDev': 3,
              'Point': 4, 'ThumbUp': 5, 'HandOpen': 6, 'Fist': 7, 'Rest': 8}

    def _parse_cls(tok):
        if tok in G9_MAP:
            return G9_MAP[tok]
        try:
            return int(tok)
        except ValueError:
            return CM.REST_CLASS

    def serve():
        while True:
            c, _ = srv.accept()
            c.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            with lock:
                state['conn'], state['sock'] = True, c
            print('  board connected (udp_tcp_relay.py)', flush=True)
            try:
                for line in c.makefile('r', encoding='ascii', errors='replace'):
                    f = line.strip().split(',')
                    if len(f) >= 5 and f[1] == 'prior' and f[2] in ('obj', 'shelf'):   # 35.86: goal prior (speech / LLM)
                        if forbid_prior_imu:
                            with lock:
                                state['forbid_hits'] += 1
                            print('  !! [t1_r21] ignored forbidden prior datagram', flush=True)
                            continue
                        try:
                            pv = np.array([float(v) for v in f[3:]])
                        except ValueError:
                            continue
                        if len(pv) and (pv >= 0).all() and pv.sum() > 0:
                            with lock:
                                state['prior_' + f[2]] = pv / pv.sum()
                            ev.write(f'{time.time() * 1000:.1f},{f[0]},,,prior {f[2]},{" ".join(f[3:])},\n')
                            ev.flush()
                            print(f'  prior {f[2]}: {np.round(pv / pv.sum(), 2).tolist()}', flush=True)
                        continue
                    if len(f) >= 4 and f[1] == 'imu':                 # forearm IMU stream: <ts>,imu,<pitch_deg>,<yaw_deg>
                        if forbid_prior_imu:
                            with lock:
                                state['forbid_hits'] += 1
                            continue
                        try:
                            pitch_d, yaw_d = float(f[2]), float(f[3])
                        except ValueError:
                            continue
                        with lock:
                            state['imu'] = (pitch_d, yaw_d)
                        continue
                    if len(f) >= 4 and f[2] == 'pred':              # 35.85 heartbeat + R21 PK_PRED feed for conf_sm
                        try:
                            pw = int(f[3])
                        except ValueError:
                            continue
                        with lock:
                            state['alive'], state['hb'], state['pw'] = time.monotonic(), True, pw
                            if conf_sm is not None:
                                p_cls = _parse_cls(f[5]) if len(f) > 5 else CM.REST_CLASS
                                p_acc = int(f[7]) if len(f) > 7 and f[7] != '' else 1
                                p_gt = int(f[9]) if len(f) > 9 and f[9] != '' else 0
                                try:
                                    p_mg = int(round(float(f[8]) * 100.0)) if len(f) > 8 and f[8] != '' else 0
                                except ValueError:
                                    p_mg = 0
                                conf_sm.on_pred(pw, p_cls, p_acc, p_gt, p_mg)
                        continue
                    if len(f) >= 10 and f[2] == 'status':
                        ev_txt = f[10].lower() if len(f) > 10 else ''
                        val_txt = f[11] if len(f) > 11 else ''
                        if 'packets lost' in line.lower():
                            with lock:
                                state['cmd'] = 'rest'                    # 35.85: the board reset its latch
                                if conf_sm is not None:
                                    conf_sm.on_hazard(state['pw'] or state['w'], 'packets_lost')
                            ev.write(f'{time.time() * 1000:.1f},{f[0]},{f[1]},,status,packets lost,rest\n')
                            print('  board: packets lost -> stop', flush=True)
                        elif conf_sm is not None and ('task_us' in ev_txt or 'task update' in ev_txt or ev_txt == '19'):
                            try:
                                with lock:
                                    state['last_task_us'] = int(val_txt)
                            except ValueError:
                                pass
                        elif conf_sm is not None and ('range' in ev_txt or ev_txt == '21'):
                            try:
                                added = int(val_txt)
                                with lock:
                                    conf_sm.on_mcu_range_ack(added, w_ack=state['pw'] or state['w'],
                                                             task_us=state['last_task_us'])
                                    state['last_task_us'] = None
                            except ValueError:
                                pass
                        continue
                    if len(f) < 7 or f[2] != 'command':
                        continue
                    cmd, ges = f[6], f[5]
                    try:
                        c.sendall(f'ack,{f[0]}\n'.encode('ascii'))
                    except OSError:
                        pass
                    if cmd in ('up', 'down', 'left', 'right', 'clutch', 'abort'):
                        applied = cmd
                    elif cmd == 'none':
                        applied = 'rest'
                    elif grip == 'gripper' and cmd in ('grip_close', 'grip_open'):
                        applied = cmd
                    elif grip == 'toggle-home' and cmd == 'grip_close':
                        applied = 'toggle'
                    elif grip == 'toggle-home' and cmd == 'grip_open':
                        applied = 'home'
                    else:
                        applied = 'rest'
                    with lock:
                        if applied in ('toggle', 'home'):
                            state[applied], state['cmd'] = True, 'rest'
                        else:
                            state['cmd'] = applied
                        state['n'] += 1
                        state['w'], state['t'] = int(f[3]), time.monotonic()
                        state['alive'] = time.monotonic()
                        if conf_sm is not None:
                            c_cls = _parse_cls(ges) if ges else CM.CMD_TO_CLS.get(applied, CM.REST_CLASS)
                            conf_sm.on_command(int(f[3]), applied, c_cls)
                    ev.write(f'{time.time() * 1000:.1f},{f[0]},{f[1]},{f[3]},{cmd},{ges},{applied}\n')
                    ev.flush()
                    print(f'\r  board: {cmd:10s} -> {applied}', flush=True)
            except OSError as e:                        # 35.86: a reset ended the thread; now it is a disconnect
                print(f'  board connection error: {e}', flush=True)
            with lock:
                state['conn'], state['cmd'], state['sock'] = False, 'rest', None
            print('  board connection closed: stop', flush=True)
    threading.Thread(target=serve, daemon=True).start()

    def poll():
        with lock:
            if state.pop('toggle', False):
                return 'toggle'
            if state.pop('home', False):
                return 'home'
            if not state['conn']:
                return 'rest'
            # 35.85 deadman: the board / bridge / EMG stream went quiet while a direction was held -> stop and stay
            # stopped until the next command event (a new gesture), never resume on the heartbeat alone
            if state['hb'] and state['cmd'] != 'rest' and time.monotonic() - (state['alive'] or 0) > deadman:
                state['cmd'] = 'rest'
                state['dead'] += 1
                if conf_sm is not None:
                    conf_sm.on_hazard(state['pw'] or state['w'], 'deadman')
                ev.write(f'{time.time() * 1000:.1f},,,,deadman,,rest\n')
                ev.flush()
                print(f'  board: no heartbeat for {deadman:.1f} s -> stop', flush=True)
            return state['cmd']

    def window_now():
        """the board window of now: the last heartbeat's window (35.85), else the last event's window + the 100 ms
        windows since it (WSL clock only)"""
        with lock:
            if state['pw'] is not None:
                return state['pw']
            if state['w'] is None:
                return None
            return state['w'] + int(round((time.monotonic() - state['t']) / A.DT))

    def send(line):
        with lock:
            s_ = state['sock']
        if s_ is None:
            return False
        try:
            s_.sendall((line + '\n').encode('ascii'))
            return True
        except OSError:
            return False
    def take_prior(kind):
        with lock:
            return state.pop('prior_' + kind, None)
    def get_imu():
        with lock:
            return state.get('imu', None)
    poll.window_now, poll.send, poll.take_prior, poll.imu = window_now, send, take_prior, get_imu
    poll.deadman_count = lambda: state['dead']
    poll.forbid_hits = lambda: state['forbid_hits']
    poll.lock = lock
    return poll, ev.close


def main():
    global OBJECTS, SHELVES
    ap = argparse.ArgumentParser()
    ap.add_argument('mode', choices=['demo', 'keys', 'board', 'scene', 'home', 'start'])
    ap.add_argument('--listen', default='127.0.0.1:50560', help='board: TCP address for udp_tcp_relay.py (35.82)')
    ap.add_argument('--grip', choices=['stop', 'toggle-home', 'gripper'], default='stop',
                    help='board: what S7 HandOpen / Fist do (gripper: open / close where it means something, 35.86)')
    ap.add_argument('--events', default='board_events.csv', help='board: every board event with its arrival times')
    ap.add_argument('--send-labels', type=int, default=1, help='board: 1 = hindsight labels back to the board (35.83)')
    ap.add_argument('--deadman', type=float, default=0.5, help='board: s without heartbeat / event -> stop (35.85)')
    ap.add_argument('--lock-rule', default='intent', choices=['none', 'room', 'intent'],
                    help='modes: shelf locking while carrying (35.89): intent = a shelf the carry motion does not point '
                         'at, or one with no free spot, needs a 1 s stop / is refused; none = stop locks (before 35.89)')
    ap.add_argument('--label-classes', choices=['dirs', 'all', 'active'], default='active',
                    help='board: active (R21 default: 6 active S7 classes {0,1,2,3,6,7}, never Rest), dirs, or all')
    ap.add_argument('--labeler', choices=['conf_sm', 'legacy'], default='conf_sm',
                    help='board: conf_sm (R21 segment+milestone state machine) or legacy (agree2 labeler.py)')
    ap.add_argument('--profile', choices=['none', 't1_r21', 'dual_rate_imu'], default='none',
                    help='Hard-isolated study profile: t1_r21 enforces frozen PREREG_R21 YAML + ROS graph audit')
    ap.add_argument('--profile-yaml', default=None, help='Optional override path for t1_r21 YAML')
    ap.add_argument('--allow-dirty', action='store_true',
                    help='Allow dirty git working tree under --profile t1_r21 (rehearsal only, logged in manifest)')
    ap.add_argument('--no-grip-check', action='store_true',
                    help='Rehearsal-only override to disable --grip-check on mock hardware without physical objects')
    ap.add_argument('--manifest', default=None, help='Path to write JSON session manifest & PREREG_R21 diagnostics')
    ap.add_argument('--rejected', default=None,
                    help='conf_sm rejected segments JSONL (PREREG_GATE3 2.2 item 6); default <manifest stem>_rejected_windows.jsonl')
    ap.add_argument('--target', type=int, default=0)
    ap.add_argument('--error', type=float, default=0.12)
    ap.add_argument('--seed', type=int, default=1)
    ap.add_argument('--assist', choices=['blend', 'takeover'], default='blend')
    ap.add_argument('--level', type=float, default=0.6)
    ap.add_argument('--modes', type=int, default=1, help='keys: 1 = two-mode control (35.63), 0 = 35.62')
    ap.add_argument('--labels', default='/tmp/assist_labels.csv',
                    help='keys / demo: hindsight task labels (35.71, rule agree2_t6) written here')
    ap.add_argument('--seg', type=float, default=1.0, help='trajectory segment length in control steps (35.69; 1.5 before)')
    ap.add_argument('--vel', type=int, default=1, help='1: segment end point carries the step joint velocity (35.69; 0 before)')
    ap.add_argument('--rule', default='mix', choices=['mix', 'lead'],
                    help='mode-1 steering: mix (35.67, weighted over the candidates, exits on mismatch) or lead (35.63)')
    ap.add_argument('--zone', type=float, default=0.12, help='m; assist only this close (y-z) to an object; 0 = off')
    ap.add_argument('--log', default='assist_ros.csv')
    ap.add_argument('--start-rate', type=float, default=20.0,
                    help='deg/s: the move to the start pose is slow enough that no joint turns faster (35.92)')
    ap.add_argument('--track-max', type=float, default=0.04,
                    help='m: measured vs commanded tool point; over it for 5 steps -> hold until a relax (35.92)')
    ap.add_argument('--limit', type=float, default=None, help='s (default: demo 60, keys 300)')
    ap.add_argument('--scene', default='3obj', help='35.101: 3obj | crowded | crowded12 | <layout>.json (scenes.py)')
    ap.add_argument('--ux-v3', action='store_true', help='Enable smooth AI-assisted mode switching (predictive glide-in, auto-retract, velocity slew)')
    ap.add_argument('--dual-rate', action='store_true', help='Enable dual-rate LLM conflict override + sEMG uncertainty coupling (implies --ux-v3)')
    ap.add_argument('--auto-grasp-pose', action='store_true', help='Auto-select upright/lying 2F-85 grasp Rd via PCA axis + SLERP')
    ap.add_argument('--imu-clutch', action='store_true', help='Use forearm IMU relative-zero clutch + continuous 360-deg direction vector')
    ap.add_argument('--control', default='assist', choices=['assist', 'manual'],
                    help='assist = ModeAssist (default); manual = ManualControl baseline (E switches mode)')
    ap.add_argument('--grip-open-pos', type=float, default=0.0,
                    help='2F-85 open position (0.0 = full 85 mm; e.g. 0.25 = partial open for crowded shelves)')
    ap.add_argument('--ctrl-hz', type=int, default=50,
                    help='trajectory sub-step rate Hz (50 = 20 ms smooth ramp; 10 = legacy 100 ms steps)')
    ap.add_argument('--acc-max', type=float, default=0.25,
                    help='m/s^2: Cartesian acceleration limit (0 = off)')
    ap.add_argument('--stop-dec', type=float, default=0.60,
                    help='m/s^2: Cartesian deceleration limit when stopping')
    ap.add_argument('--effort-limit', type=float, default=0.0,
                    help='Nm: joint torque contact-stop threshold (0 = off; e.g. 25 on real Kinova)')
    ap.add_argument('--grip-check', action='store_true',
                    help='35.107 (REAL ARM ONLY): a grasp whose gripper closed to the end (on air) is undone')
    ap.add_argument('--trial-port', type=int, default=0,
                    help='35.101: UDP port on 127.0.0.1 for the trial logger (reset,<id>[,force]); 0 = off')
    ap.add_argument('--start-tol-deg', type=float, default=5.0,
                    help='deg: largest joint difference after the start move; over it -> refuse to run (35.107)')
    ap.add_argument('--start-tol', type=float, default=0.03,
                    help='m: measured vs commanded tool point after the start move; over it -> refuse to run (35.107)')
    ap.add_argument('--task-events', default=None,
                    help='35.101: grasp / put-down / lock / reset events for the trial logger')
    a = ap.parse_args()
    prof_cfg, prof_sha, prof_path, git_info = None, None, None, None
    if a.profile == 't1_r21':
        prof_cfg, prof_sha, prof_path = PG.load_profile_yaml(a.profile_yaml)
        git_info = PG.enforce_t1_profile(a, prof_cfg, allow_dirty=a.allow_dirty)
        if a.no_grip_check:
            if not a.allow_dirty:
                raise RuntimeError('--no-grip-check requires --allow-dirty (mock-hardware rehearsal only)')
            a.grip_check = False
        print(f'[profile t1_r21] locked YAML sha256={prof_sha[:12]}... git={git_info.get("commit", "?")[:8]} '
              f'dirty={git_info.get("dirty")} scene={a.scene} grip_check={a.grip_check}', flush=True)
    OBJECTS, SHELVES = SC.load(a.scene)
    sync_workspace_for_shelves(SHELVES)
    rclpy.init()
    n = Demo()
    ros_audit_start = None
    ros_audit_last = None
    ros_audit_count = 0
    if a.profile == 't1_r21':
        ros_audit_start = PG.audit_ros_graph(n, prof_cfg, phase='start')
        ros_audit_last = ros_audit_start
        ros_audit_count = 1
        print(f'[profile t1_r21] ROS 2 start audit PASS (nodes={ros_audit_start["node_count"]})', flush=True)
    n.grip_open_pos = a.grip_open_pos
    if a.mode == 'scene':
        print('publishing the scene on /assist_scene (Ctrl-C to stop)')
        idle = A.Assist(OBJECTS)
        t1 = time.monotonic()
        while time.monotonic() - t1 < 1.0:
            rclpy.spin_once(n, timeout_sec=0.05)
        n.markers(OBJECTS, idle.probs() * 0, idle, -1, X0)   # objects + numbers at the start positions, once
        try:
            while True:
                n.sc.publish(scene_markers(OBJECTS))
                t1 = time.monotonic()
                while time.monotonic() - t1 < 0.5:
                    rclpy.spin_once(n, timeout_sec=0.05)
        except KeyboardInterrupt:
            pass
        rclpy.shutdown()
        return
    t0 = time.monotonic()
    while not all(j in n.q for j in JOINTS) and time.monotonic() - t0 < 10:
        rclpy.spin_once(n, timeout_sec=0.1)
    if not all(j in n.q for j in JOINTS) and a.mode != 'scene':
        print('no /joint_states for all 7 joints within 10 s: not moving (is the driver up?)', flush=True)
        rclpy.shutdown()
        return
    if a.mode == 'home':
        import json
        home = np.radians(json.load(open(os.path.join(HERE, 'poses_sim.json'), encoding='utf-8'))['home'])
        print('moving to the home pose', np.round(np.degrees(home)).tolist(), 'deg (4 s)')
        n.gripper(0.0)
        n.send(home, 4.0)
        t1 = time.monotonic()
        while time.monotonic() - t1 < 4.5:
            rclpy.spin_once(n, timeout_sec=0.05)
        print('at home, joints', np.round(np.degrees(n.joints()), 1).tolist(), 'deg; tool',
              np.round(kin.fk(n.joints())[:3, 3], 3).tolist(), ', gripper open')
        rclpy.shutdown()
        return
    sols = [kin.solve(np.radians(s), X0, RD, iters=1500, posture=pp) for s in SEEDS for pp in (True, False)]   # 35.72: also without the posture pull (it moves the natural seed off its posture)
    good = [qq for qq in sols if np.linalg.norm(kin.fk(qq)[:3, 3] - X0) < 0.002]
    safe = [qq for qq in good if kin.margin(qq) >= np.radians(15)]
    if safe:                                            # 35.72: the most natural of the safe ones
        q = min(safe, key=NS.lateral)
    else:
        q = max(good, key=kin.margin) if good else min(sols, key=lambda qq: np.linalg.norm(kin.fk(qq)[:3, 3] - X0))
    q_now = n.joints()
    for i in CONT:                                      # 35.92: the short way for the continuous joints
        q[i] = q_now[i] + kin.wrap(q[i] - q_now[i])
    t_start = max(4.0, float(np.abs(q - q_now).max()) / np.radians(a.start_rate))
    q_rest = q.copy()                                   # the posture task pulls back toward the start posture
    err0 = np.linalg.norm(kin.fk(q)[:3, 3] - X0)
    print(f'start pose solved: tool error {1000 * err0:.1f} mm, joints >= {np.degrees(kin.margin(q)):.0f} deg from their '
          f'limits, elbow + wrist {100 * NS.lateral(q):.1f} cm off the base-tool plane, joints '
          f'{np.round(np.degrees([kin.wrap(v) for v in q])).astype(int).tolist()} deg; moving there: largest joint '
          f'change {np.degrees(np.abs(q - q_now).max()):.0f} deg in {t_start:.1f} s')
    n.gripper(0.0)
    n.send(q, t_start)
    t1 = time.monotonic()
    while time.monotonic() - t1 < t_start + 0.5:
        rclpy.spin_once(n, timeout_sec=0.05)
    e_start = float(np.linalg.norm(kin.fk(n.joints())[:3, 3] - kin.fk(q)[:3, 3]))
    print(f'at the start pose: measured tool {1000 * e_start:.1f} mm from the commanded one', flush=True)
    q_meas = n.joints()
    dq_start = max(abs(kin.wrap(q_meas[i] - q[i])) if i in CONT else abs(q_meas[i] - q[i]) for i in range(7))
    print(f'at the start pose: largest joint difference {np.degrees(dq_start):.1f} deg', flush=True)
    if dq_start > np.radians(a.start_tol_deg):           # 35.107: joint 7 does not move the tool point
        print(f'!! a joint is {np.degrees(dq_start):.0f} deg from the start pose (limit {a.start_tol_deg:.0f} deg): the start '
              f'move did not complete. NOT taking control; check the driver and run again.', flush=True)
        rclpy.shutdown()
        sys.exit(2)
    if e_start > a.start_tol:                           # 35.107: never take control from an unknown pose
        print(f'!! the arm is {1000 * e_start:.0f} mm from the start pose (limit {1000 * a.start_tol:.0f} mm): the start '
              f'move did not complete (controller inactive? trajectory rejected? fault?). NOT taking control; check the '
              f'driver and run again.', flush=True)
        rclpy.shutdown()
        sys.exit(2)
    if a.mode == 'start':
        print('at the start pose, tool', np.round(kin.fk(n.joints())[:3, 3], 3).tolist(), ', gripper open')
        rclpy.shutdown()
        return
    live = a.mode in ('keys', 'board')                 # 35.82: the board drives the same control as the keys
    if live and a.control == 'manual':
        def make_sa():
            return MAN.ManualControl(OBJECTS.copy(), SHELVES)
        sa = make_sa()
    elif live and a.modes:
        def make_sa():                              # 35.101: a fresh assist (objects back at the start) per trial
            return M.ModeAssist(OBJECTS.copy(), SHELVES, level=a.level, zone=(a.zone if a.zone > 0 else None),
                                rule=a.rule, grip_cmds=(a.grip == 'gripper'),
                                lock_rule=a.lock_rule, ux_v3=(a.ux_v3 or a.dual_rate), dual_rate=a.dual_rate)
        sa = make_sa()
    else:
        sa = A.Assist(OBJECTS, mode=a.assist, level=a.level, keep=(a.mode == 'keys'), shelves=SHELVES,
                      zone=(a.zone if a.zone > 0 else None))
    rng = np.random.default_rng(a.seed)
    dec = S.Decoder(S.SET5, a.error, rng)
    csm = None
    if a.mode == 'board' and a.labeler == 'conf_sm':
        csm_kw = {}
        if prof_cfg and isinstance(prof_cfg.get('conf_sm'), dict):
            csm_kw = {k: v for k, v in prof_cfg['conf_sm'].items() if hasattr(CM.ConfConfig, k)}
        csm = CM.ConfStateMachine(CM.ConfConfig(**csm_kw))
    poll, restore = keyreader() if a.mode == 'keys' else \
        boardreader(a.listen, a.grip, a.events, a.deadman, conf_sm=csm,
                    forbid_prior_imu=(a.profile == 't1_r21')) if a.mode == 'board' else (None, None)
    if a.limit is None:
        a.limit = 300.0 if live else 60.0
    if live:
        print('ready. Click this terminal first (not the RViz window), then: w up, s down, a left, d right,')
        print('space = relax (stop), h = back to the start (keeps control), q = quit. A key keeps moving until another key. Seen from behind the arm: '
              'object 0 left-low, 1 right-high, 2 middle-low.', flush=True)
        if isinstance(sa, M.ModeAssist):
            print('two modes: MODE 1 = free (W/S/A/D up/down/left/right in front of the shelves); stop in front of an '
                  'object or a shelf -> MODE 2 = W in / S out (A/D do nothing inside a shelf); back out with S -> MODE 1. '
                  'At an object / a spot on a shelf: space 1 s = grasp / put down. E = switch mode by hand, '
                  'H = back to the start (mode 1 only).', flush=True)
        elif a.assist == 'blend':
            print(f'blend mode, level {a.level}: you steer; stop (space) in front of an object to lock it (green); '
                  'then W approaches, S backs out and cancels; at the object press space and wait 1 s to grasp; '
                  'then move freely.', flush=True)
    last_state = None
    last_hint = None
    last_mode = 1
    hist = [X0.copy()] * (S.REACT + 1)
    held, gripped = 'rest', False
    log = open(a.log, 'w', encoding='utf-8')
    lab = LB.Labeler(sa) if (isinstance(sa, M.ModeAssist) and csm is None) else None
    labf = None
    if (lab is not None or csm is not None) and a.labels:
        labf = open(a.labels, 'w', encoding='utf-8')
        labf.write('step,t,label,x,y,z\n')
    lab_x = {}
    lab_w = {}                                          # 35.83: labeler step -> board window
    CLS9 = {'up': 0, 'down': 1, 'left': 2, 'right': 3, 'grip_open': 6, 'grip_close': 7, 'rest': 8}
    pending_pick_check = False
    inter_trial_hold = False
    placed_in_trial = False
    prev_m, prev_phase = 1, 'free'
    n_ranges = 0
    n_guard = 0
    n_track, track_n, track_hold, e_max = 0, 0, False, 0.0      # 35.92 tracking check
    smoother = SM.VelocitySmoother(acc_max=a.acc_max, stop_dec=a.stop_dec)
    imu_clutch = M.ImuClutch()
    rd_cur = RD.copy()
    auto_gp = bool(a.auto_grasp_pose or a.dual_rate)
    n_sub = max(1, int(round(A.DT * a.ctrl_hz)))
    sub_dt = A.DT / n_sub
    # 35.89: + shelf; 35.92: + track_err, wall (unix s at the step start: loop stalls show as gaps)
    log.write('t,wanted,command,state,goal,p0,p1,p2,x,y,z,shelf,track_err,wall,mono\n')   # 35.109: + mono
    # 35.101: task events for the trial logger (kinova_trials.py) and its reset channel
    if a.task_events is None:                           # 35.107: next to the log, not in the current folder
        a.task_events = os.path.join(os.path.dirname(os.path.abspath(a.log)), 'task_events.csv')
    tev = open(a.task_events, 'w', encoding='utf-8')
    tev.write('unix_ms,step,event,a,b,detail\n')

    def tevent(step, ev, v1='', v2='', detail=''):
        tev.write(f'{time.time() * 1000:.1f},{step},{ev},{"" if v1 is None else v1},{"" if v2 is None else v2},{detail}\n')
        tev.flush()
    tsock = None
    if a.trial_port and isinstance(sa, M.ModeAssist):
        tsock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        tsock.bind(('127.0.0.1', a.trial_port))
        tsock.setblocking(False)
        print(f'trial channel: UDP 127.0.0.1:{a.trial_port}; events -> {a.task_events}', flush=True)
    tevent(0, 'ready', len(OBJECTS), len(SHELVES), a.scene)
    grasp_from = None
    try:
        for k in range(int(a.limit / A.DT)):
            tk = time.monotonic()
            if a.profile == 't1_r21' and k > 0 and (k % 50 == 0):
                ros_audit_last = PG.audit_ros_graph(n, prof_cfg, phase=f'step_{k}')
                ros_audit_count += 1
            x = kin.fk(q)[:3, 3]
            msg = None
            if tsock is not None:                       # 35.101: the trial logger asks for a new trial
                try:
                    msg = tsock.recv(256).decode('ascii', 'replace').strip().split(',')
                except (BlockingIOError, OSError):
                    msg = None
            if msg and msg[0] == 'hold':
                inter_trial_hold = True
                smoother.reset()
                tevent(k, 'hold_on')
                print('  >> 題間安全鎖定：暫停 EMG 移動，待下題 reset 解鎖', flush=True)
                continue
            if msg and msg[0] == 'reset':
                tid = msg[1] if len(msg) > 1 else ''
                force = len(msg) > 2 and msg[2] == 'force'
                if sa.m != 1 and not force:
                    tevent(k, 'reset_refused', tid, '', 'mode2')
                    print('  >> 新試驗：先用 S 退回前方平面（模式 1），或由協助者確認清空後強制退回', flush=True)
                elif sa.held is not None and not force:
                    tevent(k, 'reset_refused', tid, '', 'holding')
                    print('  >> 新試驗：夾爪還夾著物體，協助者扶住後才能張開', flush=True)
                else:
                    print(f'  >> 新試驗 {tid}：張開夾爪、回到起點（3 秒）', flush=True)
                    was_held = sa.held is not None
                    n.gripper(0.0)
                    gripped = False
                    if sa.m != 1:
                        if was_held:
                            t_rel = time.monotonic()
                            while time.monotonic() - t_rel < 0.5:
                                rclpy.spin_once(n, timeout_sec=0.02)
                        x_cur = kin.fk(q)[:3, 3]
                        dx_out = float(x_cur[0] - sa.x_travel)
                        if dx_out > 0.005:
                            n_w = max(1, int(np.ceil(dx_out / (0.04 * A.DT))))
                            v_w = np.array([-dx_out / (n_w * A.DT), 0.0, 0.0], float)
                            print(f'  >> 模式 2 安全直線退回 {100 * dx_out:.1f} cm 至安全平面...', flush=True)
                            for _ in range(n_w):
                                q_pw = q.copy()
                                q = kin.ik_step(q, v_w, RD, A.DT, posture=True, q_rest=q_rest)
                                qd_w = (q - q_pw) / A.DT if a.vel else None
                                n.send(rebase(q, n.joints()), A.DT * a.seg, qd_w)
                                tw = time.monotonic()
                                while time.monotonic() - tw < A.DT:
                                    rclpy.spin_once(n, timeout_sec=0.01)
                    n.send(rebase(q_rest, n.joints()), 3.0)
                    t2 = time.monotonic()
                    while time.monotonic() - t2 < 3.2:
                        rclpy.spin_once(n, timeout_sec=0.05)
                    q = q_rest.copy()
                    sa = make_sa()
                    if lab is not None:
                        lab = LB.Labeler(sa)
                    if csm is not None:
                        with poll.lock:
                            csm.reset_trial()
                    pending_pick_check = False
                    inter_trial_hold = False
                    placed_in_trial = False
                    prev_m, prev_phase = 1, 'free'
                    lab_x.clear()
                    lab_w.clear()
                    hist = [kin.fk(q)[:3, 3]] * (S.REACT + 1)
                    last_state, last_hint, last_mode = None, None, 1
                    track_n, track_hold = 0, False
                    smoother.reset()
                    tevent(k, 'reset_done', tid)
                    continue
            # Optional dynamic object poses from /assist_world/objects (e.g. AprilTag node)
            if n.world_objs is not None and len(n.world_objs) == len(sa.obj) and getattr(sa, 'mode', 1) == 1:
                held_idx = getattr(sa, 'held', None)
                for oi in range(len(sa.obj)):
                    if oi != held_idx:
                        sa.obj[oi] = n.world_objs[oi]
            if a.mode == 'demo':
                if a.assist == 'blend':
                    want, held = S.user_blend(sa, OBJECTS, a.target, hist[-1 - S.REACT], held, dec.est)
                else:
                    want, held = S.user_assist(sa, OBJECTS, a.target, hist[-1 - S.REACT], held)
                cmd = dec(want)
            else:
                want = cmd = poll()
                if a.mode == 'board' and isinstance(sa, M.ModeAssist):     # 35.86: goal priors from speech / LLM
                    po, ps = poll.take_prior('obj'), poll.take_prior('shelf')
                    if po is not None and len(po) == len(sa.obj):
                        sa.base.prior = po
                    if ps is not None and len(ps) == len(sa.shelves):
                        sa.shelf_prior = ps
                    held0 = sa.held
            if cmd == 'toggle':                         # e: switch the mode by hand
                print('  >> ' + sa.toggle(x), flush=True)
                continue
            if cmd == 'home' and isinstance(sa, M.ModeAssist) and sa.m != 1:
                print('  >> H 只能在模式 1 用：先按 S 退回前方平面', flush=True)
                continue
            if cmd == 'home':                           # h: back to the start pose, control continues
                print('  >> 回到起點（3 秒），之後繼續控制' + ('；物體還夾著' if sa.grip else ''), flush=True)
                n.send(rebase(q_rest, n.joints()), 3.0)
                t2 = time.monotonic()
                while time.monotonic() - t2 < 3.2:
                    rclpy.spin_once(n, timeout_sec=0.05)
                q = q_rest.copy()
                if isinstance(sa, M.ModeAssist):
                    sa.base.s[:] = 0.0
                    sa.rest_n = 0
                else:
                    if sa.state == 'final':
                        sa.state, sa.goal = 'steer', None
                    sa.s[:] = 0.0
                    sa.final_block, sa.approach, sa.rest_n = None, None, 0
                hist = [kin.fk(q)[:3, 3]] * (S.REACT + 1)
                continue
            if lab is not None:
                lab.before(cmd if cmd != 'rest' else 'rest', x)
                lab_x[lab.k] = (k * A.DT, x.copy())
                if a.mode == 'board':
                    lab_w[lab.k] = poll.window_now()
            h0 = getattr(sa, 'held', None)
            low0 = getattr(sa, 'lowering', None)
            obj_before = sa.obj.copy() if isinstance(sa, M.ModeAssist) else None
            u_vec = None
            if a.imu_clutch and a.mode == 'board' and isinstance(sa, M.ModeAssist):
                imu_ang = poll.imu()
                if cmd in ('up', 'clutch'):
                    cmd = 'clutch'
                    if imu_ang is not None:
                        u_vec, _ = imu_clutch.update(True, imu_ang[0], imu_ang[1])
                else:
                    imu_clutch.update(False, 0.0, 0.0)
                    if cmd == 'down':
                        cmd = 'abort'
            if inter_trial_hold:
                smoother.reset()
                v = np.zeros(3)
                h1 = getattr(sa, 'held', None)
            else:
                v = sa.step(cmd if cmd != 'rest' else None, x, u_vec=u_vec) if isinstance(sa, M.ModeAssist) else sa.step(cmd if cmd != 'rest' else None, x)
                if csm is not None and isinstance(sa, M.ModeAssist):
                    with poll.lock:
                        if low0 is None and sa.lowering is not None:
                            csm.on_lowering_start(poll.window_now())
                        if sa.m == 2 and sa.phase == 'out':
                            csm.set_phase('retract')
                        elif sa.held is None:
                            csm.set_phase('approach')
                        else:
                            csm.set_phase('carry')
                        if cmd == 'abort':
                            csm.on_hazard(poll.window_now(), 'abort')
                h1 = getattr(sa, 'held', None)
            def _dispatch_csm(milestone, is_undo=False):
                nonlocal n_ranges
                if csm is None or a.mode != 'board':
                    return
                with poll.lock:
                    emitted = csm.on_milestone(milestone, w_now=poll.window_now(), is_undo=is_undo)
                if not a.send_labels or not emitted:
                    return
                for rc in emitted:
                    if poll.send(f'range,{rc.first_w},{rc.last_w},{rc.cls}'):
                        n_ranges += 1
                    if labf:
                        labf.write(f'{rc.seg_id},{k * A.DT:.1f},{CM.CLS_TO_CMD.get(rc.cls, rc.cls)},'
                                   f'{x[0]:.4f},{x[1]:.4f},{x[2]:.4f}\n')
                if labf:
                    labf.flush()
                print(f'  [Conf→板子:{milestone}] {len(emitted)} 段：'
                      + '、'.join(f'{CM.CLS_TO_CMD.get(rc.cls, rc.cls)} {rc.n_clean_est}w(age {rc.age_win * 0.1:.1f}s)'
                                  for rc in emitted), flush=True)
            if h0 is None and h1 is not None:
                tevent(k, 'grasp', h1)
                grasp_from = (h1, obj_before[h1].copy())        # 35.107: where it stood, for an undo
                if csm is not None:
                    if a.grip_check:
                        pending_pick_check = True
                    else:
                        _dispatch_csm('pick_confirmed')
            if h0 is not None and h1 is None:            # 35.101: put down: on which shelf it stands now
                p_ = sa.obj[h0]
                tevent(k, 'putdown', h0, SC.shelf_of(p_, sa.shelves), f'{p_[0]:.3f} {p_[1]:.3f} {p_[2]:.3f}')
                if csm is not None:
                    is_undo = (grasp_from is not None and grasp_from[0] == h0
                               and float(np.linalg.norm(p_ - grasp_from[1])) < 0.03)
                    _dispatch_csm('place_confirmed', is_undo=is_undo)
                placed_in_trial = True
            if isinstance(sa, M.ModeAssist):
                if prev_m == 2 and prev_phase == 'out' and sa.m == 1:
                    if csm is not None:
                        _dispatch_csm('retract_confirmed')
                    if placed_in_trial:
                        tevent(k, 'retract_done')
                        if tsock is not None:
                            inter_trial_hold = True
                            smoother.reset()
                            print('  >> 已退回安全平面：啟動題間安全鎖定（手臂停機待協助者確認與 reset）', flush=True)
                prev_m, prev_phase = sa.m, sa.phase
            if a.mode == 'board' and isinstance(sa, M.ModeAssist):
                if held0 is None and sa.held is not None:
                    sa.base.prior = None                    # 35.86: the object prior is used up at the grasp
                if held0 is not None and sa.held is None:
                    sa.shelf_prior = None                   # ... and the shelf prior at the put-down
            if lab is not None:
                new = lab.after()
                if a.mode == 'board' and a.send_labels and new:
                    # consecutive labelled steps of one class with consecutive windows -> one range label
                    runs = []
                    for st, lb in sorted(new):
                        w_ = lab_w.get(st)
                        if w_ is None or (a.label_classes == 'dirs' and lb == 'rest'):
                            continue
                        if runs and runs[-1][2] == lb and w_ == runs[-1][1] + 1:
                            runs[-1][1] = w_
                        elif not (runs and runs[-1][2] == lb and w_ == runs[-1][1]):
                            runs.append([w_, w_, lb])
                    for w0_, w1_, lb in runs:
                        if poll.send(f'range,{w0_},{w1_},{CLS9[lb]}'):
                            n_ranges += 1
                    if runs:
                        print(f'  [標籤→板子] {len(runs)} 段：' + '、'.join(f'{lb} {w1_ - w0_ + 1}' for w0_, w1_, lb in runs),
                              flush=True)
                for st, lb in new:
                    t_, xx = lab_x.pop(st, (np.nan, np.full(3, np.nan)))
                    lab_w.pop(st, None)
                    if labf:
                        labf.write(f'{st},{t_:.1f},{lb},{xx[0]:.4f},{xx[1]:.4f},{xx[2]:.4f}\n')
                if labf:
                    labf.flush()
                if new and live:
                    c = {q_: sum(1 for _, l_ in new if l_ == q_) for q_ in ('up', 'down', 'left', 'right', 'rest')}
                    print('  [標籤] ' + f'這次確認 {len(new)} 個視窗：' + '、'.join(f'{q_} {n_}' for q_, n_ in c.items() if n_),
                          flush=True)
                elif lab.last and lab.last.get('why') and live:
                    print(f'  [標籤] 這次不標：{lab.last["why"]}', flush=True)
                    lab.last = None
                for st in [s_ for s_ in lab_x if s_ < lab.k - LB.BUF - 50]:
                    lab_x.pop(st)
                    lab_w.pop(st, None)
            if bool(sa.grip) != gripped:
                n.gripper(float(sa.grip))
                gripped = bool(sa.grip)
            gr = getattr(n, 'grip_result', None)                # 35.107: the gripper's own report
            if gr is not None:
                n.grip_result = None
                g_cmd, g_pos, g_st, g_rg = gr
                tevent(k, 'grip_result', '' if g_pos is None else f'{g_pos:.3f}', int(g_st),
                       f'close={int(g_cmd)} reached={int(g_rg)} outcome={GC.outcome(g_pos, g_st, g_rg) if g_cmd > 0.5 else "-"}')
                if (a.grip_check and g_cmd > 0.5 and isinstance(sa, M.ModeAssist) and sa.held is not None
                        and GC.outcome(g_pos, g_st, g_rg) == 'empty'):
                    ko = sa.held
                    if grasp_from is not None and grasp_from[0] == ko:
                        sa.obj[ko] = grasp_from[1]
                    sa.held = None
                    n.gripper(0.0)
                    gripped = False
                    pending_pick_check = False
                    if lab is not None:                         # nothing from the failed attempt is labelled
                        lab = LB.Labeler(sa)
                        lab_x.clear()
                        lab_w.clear()
                    if csm is not None:
                        with poll.lock:
                            csm.on_hazard(poll.window_now(), 'empty_grasp')
                    tevent(k, 'grip_empty', ko, '', '' if g_pos is None else f'{g_pos:.3f}')
                    print('  !! 空抓：夾爪閉合到底，沒有夾到物體。夾爪已打開；用 S 退出後重新對準', flush=True)
                elif a.grip_check and g_cmd > 0.5 and pending_pick_check:
                    pending_pick_check = False
                    _dispatch_csm('pick_confirmed')
            # 35.92: tracking check: the arm must follow the commands (blocked, faulted or stopped by hand -> hold)
            e_tr = float(np.linalg.norm(kin.fk(n.joints())[:3, 3] - kin.fk(q)[:3, 3]))
            e_max = max(e_max, e_tr)
            track_n = track_n + 1 if e_tr > a.track_max else 0
            if track_n >= TRACK_STEPS and not track_hold:
                track_hold, n_track = True, n_track + 1
                q = n.joints().copy()                   # resync the command model to where the arm really is
                if csm is not None:
                    with poll.lock:
                        csm.on_hazard(poll.window_now(), 'track_hold')
                print(f'  !! the arm is {100 * e_tr:.1f} cm from where it was sent: holding; relax to go on', flush=True)
            # Optional joint-effort contact-stop on real arm
            if a.effort_limit > 0.0 and not track_hold and n.max_effort() > a.effort_limit:
                track_hold, n_track = True, n_track + 1
                smoother.reset()
                q = n.joints().copy()
                if csm is not None:
                    with poll.lock:
                        csm.on_hazard(poll.window_now(), 'effort_limit')
                print(f'  !! 關節力矩達 {n.max_effort():.1f} Nm (上限 {a.effort_limit:.1f})：觸碰保護暫停，放鬆後繼續', flush=True)
            if track_hold:
                if cmd in ('rest', None):
                    track_hold, track_n = False, 0
                smoother.reset()
                v = np.zeros(3)
            # Target grasp orientation Rd (auto upright/lying PCA pose during Mode-2 pick, smooth SLERP back in Mode 1)
            rd_tgt = RD
            if (auto_gp and isinstance(sa, M.ModeAssist) and sa.m == 2 and sa.phase == 'pick'
                    and sa.goal is not None and n.world_axes is not None and sa.goal < len(n.world_axes)):
                gp = GP.select_grasp_pose(sa.obj[sa.goal], n.world_axes[sa.goal], shelves=SHELVES, default_rd=RD)
                if gp['feasible']:
                    rd_tgt = gp['Rd']
            # Sub-stepped smooth velocity ramp (e.g. 50 Hz) -> IK -> JointTrajectory
            for si in range(n_sub):
                vs = smoother.step(v, sub_dt)
                vs, hit = guard(vs, kin.fk(q)[:3, 3], sub_dt)
                if hit and si == 0:
                    n_guard += 1
                q_prev = q.copy()
                rd_cur = GP.slerp_rot(rd_cur, rd_tgt, max_rad=1.2 * sub_dt) if auto_gp else RD
                q = kin.ik_step(q, vs, rd_cur, sub_dt, posture=True, q_rest=q_rest)
                qd = (q - q_prev) / sub_dt if a.vel else None
                n.send(rebase(q, n.joints()), sub_dt * a.seg, qd)
                if si + 1 < n_sub:
                    t_next = tk + (si + 1) * sub_dt
                    while time.monotonic() < t_next:
                        rclpy.spin_once(n, timeout_sec=0.005)
            P = sa.probs()
            code, hg = n.markers(sa.obj, P, sa, a.target if a.mode == 'demo' else -1, kin.fk(q)[:3, 3])
            hist.append(kin.fk(q)[:3, 3])
            log.write(f'{k * A.DT:.1f},{want},{cmd},{sa.state},{sa.goal},{P[0]:.3f},{P[1]:.3f},{P[2]:.3f},'
                      f'{x[0]:.4f},{x[1]:.4f},{x[2]:.4f},{getattr(sa, "shelf", None)},{e_tr:.4f},{time.time():.3f},'
                      f'{tk:.3f}\n')
            log.flush()
            if live and isinstance(sa, M.ModeAssist):
                if (code, hg, sa.hint_zh) != last_hint:
                    last_hint = (code, hg, sa.hint_zh)
                    print('  >> ' + sa.hint_zh, flush=True)
            elif live and (code, hg) != last_hint:
                last_hint = (code, hg)
                if code in HINT_ZH:
                    k = KEY.get(sa.lock_cmd, '?')
                    o = KEY.get(A.OPPOSITE.get(sa.lock_cmd, ''), '?')
                    print('  >> ' + HINT_ZH[code].format(g=hg, k=k, o=o), flush=True)
            if live and isinstance(sa, M.ModeAssist) and sa.m != last_mode:
                last_mode = sa.m
                print('\a' + ('  ===== 模式 2：W 前進、S 後退 =====' if sa.m == 2 else '  ===== 模式 1：上下左右 ====='),
                      flush=True)
            if live and (sa.state, sa.goal) != last_state:
                last_state = (sa.state, sa.goal)
                if isinstance(sa, M.ModeAssist) and sa.m == 2 and sa.phase in ('pick', 'place'):
                    tevent(k, 'lock_obj' if sa.phase == 'pick' else 'lock_shelf',
                           sa.goal if sa.phase == 'pick' else sa.shelf)
                print(f'\r  assist: {sa.state}' + (f', goal object {sa.goal}' if sa.goal is not None else ''), flush=True)
            if sa.state == 'done':
                print(f'done at {k * A.DT:.1f} s: grasped object {sa.goal}' + (f' (target {a.target})' if a.mode == 'demo' else ''))
                break
            while time.monotonic() - tk < A.DT:
                rclpy.spin_once(n, timeout_sec=0.01)
        else:
            print('time limit reached, state', sa.state)
    except KeyboardInterrupt:
        pass
    except Exception:                                   # 35.107: SIGINT shut rclpy down before KeyboardInterrupt
        if rclpy.ok():
            raise
        print('interrupted: ROS was shut down', flush=True)
    finally:
        if restore:
            restore()
        log.close()
        tev.close()
        if labf:
            labf.close()
        ros_audit_end = None
        end_audit_err = None
        if a.profile == 't1_r21':
            if rclpy.ok():
                try:
                    ros_audit_end = PG.audit_ros_graph(n, prof_cfg, phase='end')
                    ros_audit_count += 1
                except RuntimeError as e:
                    end_audit_err = str(e)
                    print(f'  !! {end_audit_err}', flush=True)
            else:
                ros_audit_end = ros_audit_last
        if a.manifest or a.profile == 't1_r21' or csm is not None:
            mpath = a.manifest or (os.path.splitext(os.path.abspath(a.log))[0] + '_manifest.json')
            manifest = {
                'profile': a.profile,
                'profile_yaml': prof_path,
                'profile_sha256': prof_sha,
                'git': git_info or PG.git_repo_info(),
                'rehearsal_overrides': {'allow_dirty': bool(a.allow_dirty), 'no_grip_check': bool(a.no_grip_check)},
                'scene': a.scene,
                'grip': a.grip,
                'grip_check': bool(a.grip_check),
                'send_labels': int(a.send_labels),
                'labeler': a.labeler,
                'ros_audit_start': ros_audit_start,
                'ros_audit_end': ros_audit_end,
                'ros_audit_count': ros_audit_count,
                'ros_audit_end_error': end_audit_err,
                'forbid_datagram_hits': poll.forbid_hits() if a.mode == 'board' else 0,
                'deadman_stops': poll.deadman_count() if a.mode == 'board' else 0,
                'range_labels_sent': n_ranges,
                'conf_sm_diagnostics': csm.diagnostics() if csm is not None else None,
            }
            if csm is not None:
                rpath = a.rejected or CM.default_rejected_path(mpath)
                try:
                    with poll.lock:
                        manifest.update(csm.save_session_outputs(rpath))
                    print(f'rejected windows written: {rpath} ({manifest["rejected_windows_n"]} segments)', flush=True)
                except Exception as e:                 # never lose the manifest because of this file
                    manifest['rejected_windows_error'] = repr(e)
                    print(f'  !! rejected windows not written: {e!r}', flush=True)
            PG.write_manifest(mpath, manifest)
            print(f'manifest written: {mpath}', flush=True)
        if end_audit_err:
            raise RuntimeError(end_audit_err)
    t2 = time.monotonic()
    while rclpy.ok() and time.monotonic() - t2 < 1.0:
        rclpy.spin_once(n, timeout_sec=0.05)
    qs = n.joints()
    print('commanded vs simulator joints, max diff deg:', round(float(np.degrees(np.abs(qs - q)).max()), 2))
    print(f'tracking: largest measured-commanded distance {1000 * e_max:.1f} mm; holds {n_track}', flush=True)
    print(f'workspace box stops: {n_guard} steps' + (f'; deadman stops: {poll.deadman_count()}' if a.mode == 'board' else '')
          + (f'; range labels sent: {n_ranges}' if a.mode == 'board' else ''))
    print('tool now (fk of simulator joints):', np.round(kin.fk(qs)[:3, 3], 3).tolist())
    if rclpy.ok():
        rclpy.shutdown()


if __name__ == '__main__':
    main()
