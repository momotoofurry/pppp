#!/usr/bin/env python3
"""Read-only joint-effort probe for the real Kinova Gen3 (checks the --effort-limit of SOP_Kinova_R21.md step 5).

Why: assist_ros.py stops ("contact stop") when max |effort| over joint_1..7 of /joint_states exceeds --effort-limit,
and the Kortex effort is the measured joint torque, gravity included. A model of Gen3 + 2F-85 (MuJoCo menagerie, same
URDF as src/assist/kin.py) puts joint 2 at about 25-31 Nm in the side put-down zones, i.e. at or over the 25 Nm of
the SOP. This probe measures the real numbers at a few poses so the limit can be set from data.

Safety guarantee:
  - subscribes to /joint_states ONLY; creates no publisher, no service client, no action client, sends nothing to
    the arm, the gripper or the driver (checked by --self-test on this file's own syntax tree).
  - the arm is moved by someone else (assist_ros.py keys / start, or the Kinova joystick); this file only reads.

Usage (WSL, Kortex driver running, ROS 2 sourced):
  python3 tools/effort_probe.py --id lab --out-dir data/lab_effort [--limit 25] [--obj-kg 0]
    then type a label + Enter at each pose (e.g.  start  mid  zone_L  zone_R); a second token is the object mass in kg
    for that pose (e.g.  zone_L_obj 0.45); the next 1.0 s of samples is averaged and printed; q + Enter quits.
  python3 tools/effort_probe.py --self-test        (no ROS needed)

Outputs (in --out-dir; refuses to overwrite without --force):
  <id>_effort_samples.csv   unix_ms, q1..q7 (rad), eff1..eff7 (as reported), tool x y z (m)        about 10 Hz
  <id>_effort_marks.csv     one row per label: means over 1.0 s, model gravity, max |effort|, over the limit
Labels and --id: subject codes or 'lab' only, never names.
"""
import argparse
import ast
import csv
import math
import os
import sys
import tempfile
import threading
import time
from collections import deque
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(REPO, 'src', 'assist'))
import kin  # noqa: E402

JOINTS = [f'joint_{i}' for i in range(1, 8)]
MENAGERIE = os.path.expanduser('~/.cache/mujoco_menagerie/kinova_gen3/gen3.xml')
FLANGE_Z = -0.0615          # bracelet_link -> flange along its z
GRIP_KG, GRIP_COM = 0.925, 0.07   # Robotiq 2F-85 + coupling, centre of mass past the flange (m)
MARK_SEC = 1.0
DECIM_SEC = 0.1
FORBIDDEN = {'create_publisher', 'create_client', 'ActionClient', 'send_goal', 'send_goal_async', 'call_async',
             'JointTrajectory', 'GripperCommand'}


class GravityModel:
    """Static gravity torque of Gen3 + 2F-85 (+ an object at the tool point) from the MuJoCo menagerie model."""

    def __init__(self, path: str = MENAGERIE):
        import mujoco                                   # lazy: the probe still logs without MuJoCo
        self.mj, self.path, self.cache = mujoco, path, {}

    def _model(self, obj_kg: float):
        key = round(float(obj_kg), 3)
        if key not in self.cache:
            sp = self.mj.MjSpec.from_file(self.path)
            br = sp.body('bracelet_link')
            g = br.add_body(name='grip', pos=[0, 0, FLANGE_Z - GRIP_COM])
            g.mass, g.inertia, g.ipos = GRIP_KG, [1e-3, 1e-3, 1e-3], [0, 0, 0]
            if key > 0:
                o = br.add_body(name='obj', pos=[0, 0, FLANGE_Z - kin.TOOL])
                o.mass, o.inertia, o.ipos = key, [1e-4, 1e-4, 1e-4], [0, 0, 0]
            m = sp.compile()
            self.cache[key] = (m, self.mj.MjData(m))
        return self.cache[key]

    def tau(self, q: Any, obj_kg: float = 0.0) -> np.ndarray:
        m, d = self._model(obj_kg)
        d.qpos[:7] = np.asarray(q, float)
        d.qvel[:] = 0.0
        self.mj.mj_forward(m, d)
        return d.qfrc_bias[:7].copy()                   # joint torque that holds the arm still against gravity


def make_model() -> Optional[GravityModel]:
    try:
        if not os.path.exists(MENAGERIE):
            print(f'  (no MuJoCo model at {MENAGERIE}: model columns left empty)')
            return None
        return GravityModel()
    except ImportError:
        print('  (MuJoCo not installed: model columns left empty)')
        return None


class Recorder:
    """thread-safe store of /joint_states samples (monotonic time, unix ms, q[7], effort[7] or None): the last
    RAW_SEC s at full rate for the marks (the driver may publish at 1 kHz), and one sample per DECIM_SEC for the file"""
    RAW_MAX = 20000

    def __init__(self):
        self.lock = threading.Lock()
        self.rows: deque = deque(maxlen=self.RAW_MAX)
        self.dec: list = []
        self.n_msgs = 0
        self.no_effort = 0

    def add(self, names: Sequence[str], pos: Sequence[float], eff: Sequence[float], t_mono: float, unix_ms: float):
        idx = {n: i for i, n in enumerate(names)}
        if not all(j in idx for j in JOINTS):
            return                                      # e.g. a gripper-only message
        q = np.array([pos[idx[j]] for j in JOINTS], float)
        e = np.array([eff[idx[j]] for j in JOINTS], float) if len(eff) == len(names) else None
        with self.lock:
            self.n_msgs += 1
            if e is None:
                self.no_effort += 1
            row = (t_mono, unix_ms, q, e)
            self.rows.append(row)
            if not self.dec or t_mono - self.dec[-1][0] >= DECIM_SEC - 1e-6:
                self.dec.append(row)

    def since(self, t0: float) -> list:
        with self.lock:
            return [r for r in self.rows if r[0] >= t0]

    def decimated(self) -> list:
        with self.lock:
            return list(self.dec)

    def last_time(self) -> Optional[float]:
        with self.lock:
            return self.rows[-1][0] if self.rows else None


def summarize(rows: list, label: str, obj_kg: float, limit: float, model: Optional[GravityModel]) -> Optional[dict]:
    """mean of one mark's samples; max |effort| is the quantity assist_ros.py compares with --effort-limit"""
    rows = [r for r in rows if r[3] is not None]
    if not rows:
        return None
    Q = np.array([r[2] for r in rows])
    E = np.array([r[3] for r in rows])
    q, e = Q.mean(0), E.mean(0)
    g = model.tau(q, obj_kg) if model is not None else None
    peak = float(np.abs(E).max(1).max())                # worst single sample, as assist_ros.py sees it each step
    return {'label': label, 'obj_kg': obj_kg, 'n': len(rows), 'unix_ms': rows[0][1], 'q': q, 'eff': e,
            'eff_sd': E.std(0), 'g': g, 'tool': kin.fk(q)[:3, 3], 'max_abs': float(np.abs(e).max()),
            'peak_abs': peak, 'joint_max': int(np.abs(e).argmax()) + 1, 'over': peak > limit, 'limit': limit}


def sign_fit(marks: List[dict], min_g: float = 2.0) -> Optional[dict]:
    """Kortex may report torque with the opposite sign to the model: compare |eff - g| and |eff + g| over all
    joints / marks where the model torque is not tiny"""
    same, opp, n = 0.0, 0.0, 0
    for mk in marks:
        if mk.get('g') is None:
            continue
        sel = np.abs(mk['g']) >= min_g
        same += float(np.abs(mk['eff'][sel] - mk['g'][sel]).sum())
        opp += float(np.abs(mk['eff'][sel] + mk['g'][sel]).sum())
        n += int(sel.sum())
    if n == 0:
        return None
    sign = 1.0 if same <= opp else -1.0
    resid = [mk['eff'] - sign * mk['g'] for mk in marks if mk.get('g') is not None]
    return {'sign': sign, 'mean_abs_same': same / n, 'mean_abs_opposite': opp / n, 'n': n,
            'max_abs_residual': float(max(np.abs(r).max() for r in resid))}


def print_mark(mk: dict):
    print(f'\n  [{mk["label"]}] {mk["n"]} samples, object {mk["obj_kg"]} kg, tool '
          f'({mk["tool"][0]:.3f}, {mk["tool"][1]:+.3f}, {mk["tool"][2]:.3f}) m')
    print('    joint        ' + ''.join(f'{j:>8d}' for j in range(1, 8)))
    print('    measured Nm  ' + ''.join(f'{v:8.1f}' for v in mk['eff']))
    print('    sd Nm        ' + ''.join(f'{v:8.2f}' for v in mk['eff_sd']))
    if mk['g'] is not None:
        print('    model Nm     ' + ''.join(f'{v:8.1f}' for v in mk['g']))
        print('    meas - model ' + ''.join(f'{v:8.1f}' for v in mk['eff'] - mk['g']))
        print('    meas + model ' + ''.join(f'{v:8.1f}' for v in mk['eff'] + mk['g']))
    flag = 'OVER the limit: assist_ros.py would stop here' if mk['over'] else 'under the limit'
    print(f'    max |effort| {mk["max_abs"]:.1f} Nm (joint {mk["joint_max"]}), worst sample {mk["peak_abs"]:.1f} Nm, '
          f'limit {mk["limit"]:.1f} -> {flag}')


def print_final(marks: List[dict]):
    if not marks:
        print('no marks')
        return
    print('\n===== summary =====')
    for mk in marks:
        print(f'  {mk["label"]:<14s} obj {mk["obj_kg"]:4.2f} kg  max |effort| {mk["max_abs"]:5.1f} Nm (joint '
              f'{mk["joint_max"]})  worst {mk["peak_abs"]:5.1f}  {"OVER" if mk["over"] else "ok"}')
    sf = sign_fit(marks)
    if sf is not None:
        word = 'same sign as the model' if sf['sign'] > 0 else 'OPPOSITE sign to the model'
        print(f'  Kortex effort fits the model with the {word}: mean |eff - g| {sf["mean_abs_same"]:.2f} Nm, '
              f'|eff + g| {sf["mean_abs_opposite"]:.2f} Nm over {sf["n"]} joint values; largest residual after '
              f'removing gravity {sf["max_abs_residual"]:.1f} Nm')
    print('  (data only: the limit / a gravity-compensated check is the student\'s decision, with a dated SOP note)')


MARK_COLS = (['unix_ms', 'label', 'obj_kg', 'n'] + [f'q{j}' for j in range(1, 8)] + [f'eff{j}' for j in range(1, 8)]
             + [f'eff_sd{j}' for j in range(1, 8)] + [f'g{j}' for j in range(1, 8)]
             + ['tool_x', 'tool_y', 'tool_z', 'max_abs_eff', 'worst_sample', 'limit', 'over_limit'])


def mark_row(mk: dict) -> list:
    g = mk['g'] if mk['g'] is not None else [''] * 7
    f = lambda v: v if v == '' else f'{v:.4f}'          # noqa: E731
    return ([f'{mk["unix_ms"]:.1f}', mk['label'], mk['obj_kg'], mk['n']] + [f(v) for v in mk['q']]
            + [f(v) for v in mk['eff']] + [f(v) for v in mk['eff_sd']] + [f(v) for v in g]
            + [f(v) for v in mk['tool']] + [f(mk['max_abs']), f(mk['peak_abs']), mk['limit'], int(mk['over'])])


def write_samples(path: str, rows: list):
    with open(path, 'w', newline='', encoding='utf-8') as fh:
        w = csv.writer(fh)
        w.writerow(['unix_ms'] + [f'q{j}' for j in range(1, 8)] + [f'eff{j}' for j in range(1, 8)]
                   + ['tool_x', 'tool_y', 'tool_z'])
        t_last = -1e9
        for t, ms, q, e in rows:
            if t - t_last < DECIM_SEC - 1e-6:
                continue
            t_last = t
            ee = [''] * 7 if e is None else [f'{v:.4f}' for v in e]
            w.writerow([f'{ms:.1f}'] + [f'{v:.5f}' for v in q] + ee + [f'{v:.4f}' for v in kin.fk(q)[:3, 3]])


def parse_label(line: str, obj_default: float) -> Tuple[Optional[str], float]:
    tok = line.strip().split()
    if not tok:
        return None, obj_default
    obj = obj_default
    if len(tok) > 1:
        obj = float(tok[1])
        if not 0.0 <= obj <= 3.0:
            raise ValueError('object mass must be 0-3 kg')
    return tok[0], obj


def run(a):
    import rclpy                                        # lazy: --self-test runs without ROS
    from rclpy.executors import SingleThreadedExecutor
    from rclpy.node import Node
    from sensor_msgs.msg import JointState

    os.makedirs(a.out_dir, exist_ok=True)
    p_samples = os.path.join(a.out_dir, f'{a.id}_effort_samples.csv')
    p_marks = os.path.join(a.out_dir, f'{a.id}_effort_marks.csv')
    for p in (p_samples, p_marks):
        if os.path.exists(p) and not a.force:
            sys.exit(f'{p} exists (pass --force to overwrite)')
    model = make_model()
    rec = Recorder()

    class Probe(Node):
        def __init__(self):
            super().__init__('effort_probe')
            self.create_subscription(JointState, '/joint_states', self.on_js, 50)

        def on_js(self, m):
            rec.add(m.name, m.position, m.effort, time.monotonic(), time.time() * 1000.0)

    rclpy.init()
    node = Probe()
    ex = SingleThreadedExecutor()
    ex.add_node(node)
    th = threading.Thread(target=ex.spin, daemon=True)
    th.start()
    t0 = time.monotonic()
    while rec.last_time() is None and time.monotonic() - t0 < 5.0:
        time.sleep(0.05)
    if rec.last_time() is None:
        print('no /joint_states with joint_1..7 within 5 s: is the Kortex driver up and ROS 2 sourced?')
    else:
        t1 = time.monotonic()
        time.sleep(1.0)
        n = len(rec.since(t1))
        print(f'/joint_states: about {n / 1.0:.0f} Hz' + ('; WARNING: no effort field' if rec.no_effort else ''))
    print(f'limit {a.limit} Nm; default object {a.obj_kg} kg. Type a label + Enter at each pose '
          f'(e.g. start, mid, zone_L, zone_R; "zone_L_obj 0.45" = holding 0.45 kg). q + Enter = quit.\n'
          f'Keep the arm STILL for {MARK_SEC:.0f} s after Enter.', flush=True)
    marks: List[dict] = []
    fm = open(p_marks, 'w', newline='', encoding='utf-8')
    wm = csv.writer(fm)
    wm.writerow(MARK_COLS)
    try:
        while True:
            try:
                line = input('label> ')
            except EOFError:
                break
            if line.strip().lower() in ('q', 'quit', 'exit'):
                break
            try:
                label, obj = parse_label(line, a.obj_kg)
            except ValueError as e:
                print(f'  {e}')
                continue
            if label is None:
                continue
            tm = time.monotonic()
            time.sleep(MARK_SEC + 0.05)
            rows = [r for r in rec.since(tm) if r[0] <= tm + MARK_SEC]
            mk = summarize(rows, label, obj, a.limit, model)
            if mk is None:
                print(f'  no samples with effort in the last {MARK_SEC:.0f} s: not recorded')
                continue
            if mk['n'] < 5:
                print(f'  only {mk["n"]} samples: is /joint_states still streaming?')
            marks.append(mk)
            print_mark(mk)
            wm.writerow(mark_row(mk))
            fm.flush()
    except KeyboardInterrupt:
        pass
    finally:
        fm.close()
        write_samples(p_samples, rec.decimated())
        print_final(marks)
        print(f'\nwrote {p_marks}\nwrote {p_samples}')
        ex.shutdown()                                   # stops the spin thread before the node goes away
        th.join(timeout=2.0)
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


# ----------------------------------------------------------------------------------------------- self-test
def _start_pose() -> np.ndarray:
    """the task start pose the way assist_ros.py solves it (its RD / X0 / SEEDS read from its source)"""
    src = open(os.path.join(REPO, 'src', 'pc', 'sim', 'assist_ros.py'), encoding='utf-8').read()
    env: Dict[str, Any] = {'np': np}
    for node in ast.parse(src).body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and getattr(node.targets[0], 'id', '') in (
                'RD', 'X0', 'SEEDS'):
            exec(compile(ast.Module([node], []), 'assist_ros.py', 'exec'), env)
    sys.path.insert(0, os.path.join(REPO, 'src', 'assist'))
    import natural_start as NS
    sols = [kin.solve(np.radians(s), env['X0'], env['RD'], iters=1500, posture=pp) for s in env['SEEDS']
            for pp in (True, False)]
    good = [q for q in sols if np.linalg.norm(kin.fk(q)[:3, 3] - env['X0']) < 0.002]
    safe = [q for q in good if kin.margin(q) >= np.radians(15)]
    return min(safe, key=NS.lateral)


def self_test():
    ok = True

    def check(cond, msg):
        nonlocal ok
        print(('PASS ' if cond else 'FAIL ') + msg)
        ok &= bool(cond)

    # 1. read-only by construction: no forbidden name anywhere in this file's code (strings / docstrings excluded)
    tree = ast.parse(open(os.path.abspath(__file__), encoding='utf-8').read())
    used = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Name):
            used.add(n.id)
        elif isinstance(n, ast.Attribute):
            used.add(n.attr)
        elif isinstance(n, (ast.Import, ast.ImportFrom)):
            used |= {al.name.split('.')[-1] for al in n.names}
            if isinstance(n, ast.ImportFrom) and n.module:
                used.add(n.module.split('.')[0])
    bad = (used & FORBIDDEN) | (used & {'trajectory_msgs', 'control_msgs'})
    check(not bad, f'read-only: no publisher / client / action / trajectory names in the code {sorted(bad) or ""}')
    check('rclpy' not in sys.modules, 'rclpy is imported lazily (self-test runs without ROS)')

    # 2. gravity model (only where MuJoCo and the menagerie model are present)
    model = make_model()
    if model is not None:
        q0 = _start_pose()
        g0 = model.tau(q0)
        check(12.0 <= abs(g0[1]) <= 18.0, f'model: joint 2 holds {abs(g0[1]):.1f} Nm at the start pose (expected ~15)')
        g5 = model.tau(q0, 0.5)
        check(abs(g5[1]) > abs(g0[1]) + 1.0, f'model: a 0.5 kg object adds {abs(g5[1]) - abs(g0[1]):.1f} Nm on joint 2')
        check(np.abs(model.tau(np.zeros(7))).max() < 1.0, 'model: arm straight up needs ~0 torque')
    else:
        print('SKIP model checks (no MuJoCo / menagerie)')

    # 3. summary, limit and sign logic on synthetic samples
    class FakeModel:
        def tau(self, q, obj_kg=0.0):
            return np.array([0.0, 20.0 + 10.0 * obj_kg, 0.5, 8.0, 0.2, 3.0, 0.0])
    fm = FakeModel()
    rng = np.random.default_rng(1)
    rec = Recorder()
    names = JOINTS + ['robotiq_85_left_knuckle_joint']
    for i in range(60):                                    # 60 samples over 1.2 s at 50 Hz, opposite sign + noise
        g = fm.tau(None, 0.5)
        e = list(-g + rng.normal(0, 0.2, 7)) + [0.0]
        rec.add(names, [0.1] * 7 + [0.0], e, 100.0 + i * 0.02, 1.7e12 + i * 20)
    rec.add(['robotiq_85_left_knuckle_joint'], [0.0], [0.0], 100.5, 1.7e12)   # gripper-only message is skipped
    rows = [r for r in rec.since(100.0) if r[0] <= 100.0 + MARK_SEC]
    big = Recorder()
    for i in range(30000):                                 # 30 s at 1 kHz
        big.add(JOINTS, [0.0] * 7, [1.0] * 7, i * 0.001, i)
    check(len(big.rows) == Recorder.RAW_MAX and 299 <= len(big.decimated()) <= 301,
          f'memory: raw kept {len(big.rows)} (cap {Recorder.RAW_MAX}), file samples {len(big.decimated())} for 30 s')
    check(len(rows) == 51, f'recorder: {len(rows)} samples in the 1.0 s window (expected 51), gripper-only skipped')
    mk_obj = summarize(rows, 'zone_L_obj', 0.5, 25.0, fm)
    check(mk_obj['over'] and mk_obj['joint_max'] == 2, f'limit: 25 Nm on joint 2 is over ({mk_obj["max_abs"]:.1f})')
    mk_mid = summarize([(t, ms, q, -fm.tau(None, 0.0)) for t, ms, q, e in rows], 'mid', 0.0, 25.0, fm)
    check(not mk_mid['over'], f'limit: 20 Nm is under ({mk_mid["max_abs"]:.1f})')
    sf = sign_fit([mk_obj, mk_mid])
    check(sf['sign'] < 0 and sf['max_abs_residual'] < 1.5, f'sign: opposite-sign effort detected '
          f'(|e-g| {sf["mean_abs_same"]:.1f} vs |e+g| {sf["mean_abs_opposite"]:.1f})')
    mk_same = summarize([(t, ms, q, -e) for t, ms, q, e in rows], 'same', 0.5, 25.0, fm)
    check(sign_fit([mk_same])['sign'] > 0, 'sign: same-sign effort detected')
    check(summarize([(1.0, 1.0, np.zeros(7), None)], 'x', 0.0, 25.0, fm) is None, 'no effort field -> no mark')
    check(parse_label('zone_L_obj 0.45', 0.0) == ('zone_L_obj', 0.45) and parse_label('  ', 0.0)[0] is None,
          'labels: "<label> [kg]" parsed')

    # 4. output files
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, 'T99_effort_samples.csv')
        write_samples(p, rec.decimated())
        n = sum(1 for _ in open(p, encoding='utf-8')) - 1
        check(10 <= n <= 13, f'samples CSV decimated to ~10 Hz ({n} rows for 1.2 s)')
        row = mark_row(mk_obj)
        check(len(row) == len(MARK_COLS), 'marks CSV row matches its header')
        print_mark(mk_obj)
        print_final([mk_obj, mk_mid])
    print('EFFORT_PROBE ALL OK' if ok else 'EFFORT_PROBE FAILED')
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--id', default='lab', help='file prefix: a subject code or "lab", never a name')
    ap.add_argument('--out-dir', default='data/lab_effort')
    ap.add_argument('--limit', type=float, default=25.0, help='Nm: the --effort-limit being checked')
    ap.add_argument('--obj-kg', type=float, default=0.0, help='object mass for marks that give none (kg)')
    ap.add_argument('--force', action='store_true', help='overwrite existing output files')
    ap.add_argument('--self-test', action='store_true')
    a = ap.parse_args()
    if a.self_test:
        sys.exit(self_test())
    run(a)


if __name__ == '__main__':
    main()
