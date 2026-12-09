#!/usr/bin/env python3
"""Dual-Rate Semantic-Neuromotor Shared Autonomy (C2) unit tests & Exp 2/3/4 benchmark.

Evaluates the Blueprint's core C2 mechanisms in modes.py:
  1. Confidence-gated conflict-driven LLM prior override (peaked-wrong & ambiguous priors)
  2. Instant Mode-2 abort prior clearing
  3. Frontend sEMG uncertainty-aware glide-in gating & cruise tapering

Usage:
  python3 src/assist/dual_rate_bench.py --unit-test
  python3 src/assist/dual_rate_bench.py --trials 200 --scene crowded
  python3 src/assist/dual_rate_bench.py --unit-test --trials 200 --scene both
"""
import argparse
from concurrent.futures import ProcessPoolExecutor
import os
import sys
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import assist_sim as S  # noqa: E402
import modes as M  # noqa: E402
import modes_sim as MS  # noqa: E402
import scenes as SC  # noqa: E402


def run_unit_tests():
    """Verify all 6 C2 behavioral invariants deterministically."""
    print('=== C2 Dual-Rate Unit Tests ===')
    # T1: Peaked WRONG LLM prior -> fast high-confidence sEMG override (<= 400 ms) & no relax resurrection
    obj, sh = SC.load('3obj')
    ma = M.ModeAssist(obj, sh, rule='mix', ux_v3=True, dual_rate=True)
    ma.set_prior(obj=np.array([0.88, 0.06, 0.06]))
    x = MS.X0.copy()
    for _ in range(5):
        ma.conf = 1.0
        v = ma.step('right', x)  # obj 0 is left (+y), obj 1 is right (-y)
        x = x + v * M.DT
    assert ma.prior_overridden_obj, f'T1 failed: expected override, tau={ma.prior_tau_obj}'
    assert ma.override_latency_obj is not None and ma.override_latency_obj <= 4, f'T1 latency too slow: {ma.override_latency_obj}'
    assert ma.prior_tau_obj == 0.0
    # Relaxing must NOT resurrect the rejected wrong LLM prior
    ma.step(None, x)
    assert ma.prior_overridden_obj and ma.prior_tau_obj == 0.0, 'T1 failed: relax resurrected wrong prior'
    print(f'  [PASS] T1 Peaked wrong LLM prior overridden in {ma.override_latency_obj * 100} ms (latch persists across relax)')

    # T2: Low-confidence cross-donning EMG glitch must NOT destroy a valid LLM prior
    ma = M.ModeAssist(obj, sh, rule='mix', ux_v3=True, dual_rate=True)
    ma.set_prior(obj=np.array([0.88, 0.06, 0.06]))
    x = MS.X0.copy()
    for _ in range(2):
        ma.conf = 0.15  # noisy low-confidence misclassification
        v = ma.step('right', x)
        x = x + v * M.DT
    assert not ma.prior_overridden_obj and ma.prior_tau_obj > 0.70, f'T2 failed: glitch killed valid prior (tau={ma.prior_tau_obj})'
    print(f'  [PASS] T2 Low-conf EMG glitch rejected (valid LLM prior preserved, tau={ma.prior_tau_obj:.2f})')

    # T3: Ambiguous 2-bottle prior on crowded shelf:
    #   3a) Choosing one of the two ambiguous bottles keeps semantic prior alive (suppressing other shelves)
    #   3b) Rejecting BOTH bottles overrides cleanly within <= 400 ms
    obj_c, sh_c = SC.load('crowded')
    # Objects 4 and 5 are side-by-side on lower-left shelf (y=+0.21, +0.29, z=0.10)
    amb_prior = np.array([0.04, 0.04, 0.04, 0.04, 0.42, 0.42])
    ma3a = M.ModeAssist(obj_c, sh_c, rule='mix', ux_v3=True, dual_rate=True)
    ma3a.set_prior(obj=amb_prior)
    x = MS.X0.copy()
    for _ in range(5):
        ma3a.conf = 1.0
        v = ma3a.step('left', x)  # heading toward bottles 4 & 5
        x = x + v * M.DT
    assert not ma3a.prior_overridden_obj and ma3a.prior_tau_obj > 0.9, f'T3a failed: tau={ma3a.prior_tau_obj}'

    ma3b = M.ModeAssist(obj_c, sh_c, rule='mix', ux_v3=True, dual_rate=True)
    ma3b.set_prior(obj=amb_prior)
    x = MS.X0.copy()
    for _ in range(5):
        ma3b.conf = 1.0
        v = ma3b.step('right', x)  # rejecting both left bottles, going to right bottles 0/1
        x = x + v * M.DT
    assert ma3b.prior_overridden_obj and ma3b.override_latency_obj <= 4, f'T3b failed: tau={ma3b.prior_tau_obj}'
    print(f'  [PASS] T3 Ambiguous 2-bottle prior preserved on valid pick (tau={ma3a.prior_tau_obj:.2f}), overridden in {ma3b.override_latency_obj * 100} ms when both rejected')

    # T4: Instant Mode-2 abort override (wrong pick lock cancelled by A/D or S)
    ma4 = M.ModeAssist(obj, sh, rule='mix', ux_v3=True, dual_rate=True)
    ma4.set_prior(obj=np.array([0.88, 0.06, 0.06]))
    x_pre0 = np.array([ma4.x_travel, obj[0, 1], obj[0, 2]])
    ma4.m, ma4.phase, ma4.goal = 2, 'pick', 0
    ma4.conf = 1.0
    ma4.step('right', x_pre0)
    assert ma4.m == 1 and ma4.prior_overridden_obj and ma4.prior_tau_obj == 0.0
    print(f'  [PASS] T4 Instant Mode-2 pick abort cleared wrong LLM prior in {ma4.override_latency_obj * 100} ms')

    # T5: Wrong shelf prior override while carrying
    ma5 = M.ModeAssist(obj, sh, rule='mix', ux_v3=True, dual_rate=True)
    ma5.held = 0
    # Free shelves in 3obj: shelf 3 (lower-right, y=-0.25, z=0.05) and shelf 4 (upper-left, y=+0.25, z=0.25)
    ma5.set_prior(shelf=np.array([0.04, 0.04, 0.04, 0.04, 0.84]))  # LLM says upper-left (4)
    x = np.array([ma5.x_travel, 0.0, 0.25])
    for _ in range(5):
        ma5.conf = 1.0
        v = ma5.step('right', x)  # user wants lower-right (3)
        x = x + v * M.DT
    assert ma5.prior_overridden_shelf and ma5.override_latency_shelf <= 4, f'T5 failed: tau={ma5.prior_tau_shelf}'
    print(f'  [PASS] T5 Wrong shelf prior overridden while carrying in {ma5.override_latency_shelf * 100} ms')

    # T6: Uncertainty-aware ux_v3 glide-in safety gate
    ma6 = M.ModeAssist(obj, sh, rule='mix', ux_v3=True, dual_rate=True)
    ma6.set_prior(obj=np.array([0.88, 0.06, 0.06]))
    ma6.base.s[0] = 2.0
    x_near = np.array([ma6.x_travel, obj[0, 1] - 0.015, obj[0, 2]])
    ma6.conf = 0.25  # low confidence -> must NOT auto-glide into Mode 2
    ma6.step('left', x_near)
    assert ma6.m == 1, 'T6 failed: low-confidence sEMG triggered premature glide-in'
    ma6.conf = 0.90  # high confidence -> glides smoothly into Mode 2 pick
    ma6.step('left', x_near)
    assert ma6.m == 2 and ma6.phase == 'pick' and ma6.goal == 0, 'T6 failed: high-confidence sEMG did not glide in'
    print('  [PASS] T6 Uncertainty-aware glide-in blocked at conf=0.25 and activated smoothly at conf=0.90')

    # T7: IMU relative-zero clutch (deadzone, 360-deg diagonal steering, Midas-touch rejection on rest)
    cl = M.ImuClutch(deadzone_deg=6.0, full_deg=25.0)
    u0, _ = cl.update(False, 30.0, -40.0)   # arm moving while relaxed -> zero motion
    assert np.allclose(u0, 0.0)
    u1, _ = cl.update(True, 10.0, 20.0)     # rising edge snapshots zero (10, 20)
    assert np.allclose(u1, 0.0)
    u2, _ = cl.update(True, 13.0, 23.0)     # delta=(+3,+3), hypot=4.24 <= 6 deg deadzone
    assert np.allclose(u2, 0.0)
    u3, _ = cl.update(True, -8.0, 38.0)     # delta=(-18 deg pitch, +18 deg yaw) -> full diagonal (+y, -z)
    assert u3[1] > 0.65 and u3[2] < -0.65 and abs(np.linalg.norm(u3) - 1.0) < 1e-6
    u4, _ = cl.update(False, -8.0, 38.0)    # relax disconnects immediately
    assert np.allclose(u4, 0.0)
    print('  [PASS] T7 IMU relative-zero clutch (Midas-touch rejection, 6 deg deadzone, 360-deg diagonal vector)')

    # T8: Explicit abort gesture ("WristExt / Stop!") overrides wrong LLM prior in 100 ms & cancels Mode 2
    ma8 = M.ModeAssist(obj, sh, rule='mix', ux_v3=True, dual_rate=True)
    ma8.set_prior(obj=np.array([0.88, 0.06, 0.06]))
    v8 = ma8.step('abort', MS.X0.copy())
    assert np.allclose(v8, 0.0) and ma8.prior_overridden_obj and ma8.prior_tau_obj == 0.0
    print(f'  [PASS] T8 Explicit abort gesture vetoed wrong LLM prior in {ma8.override_latency_obj * 100} ms')
    print('ALL 8 C2 + IMU UNIT TESTS PASSED!\n')


def make_prior(regime, rng, n, target, obj_coords=None, free_idx=None):
    """Generate synthetic LLM prior vector for a benchmark regime.
    Returns (prior_vec, is_wrong, is_ambiguous).
    """
    if regime == 'none':
        return None, False, False
    if regime == 'right':
        p = np.full(n, 0.14 / max(n - 1, 1))
        p[target] = 0.86
        return p, False, False
    if regime == 'wrong':
        pool = [k for k in (free_idx if free_idx is not None else range(n)) if k != target]
        wrong = int(rng.choice(pool))
        p = np.full(n, 0.14 / max(n - 1, 1))
        p[wrong] = 0.86
        return p, True, False
    if regime == 'mixed70':
        if rng.random() < 0.70:
            return make_prior('right', rng, n, target, obj_coords, free_idx)
        return make_prior('wrong', rng, n, target, obj_coords, free_idx)
    if regime == 'ambiguous':
        # Split probability between target and nearest sibling (e.g. twin bottle on same shelf)
        pool = [k for k in (free_idx if free_idx is not None else range(n)) if k != target]
        if obj_coords is not None:
            dists = [np.linalg.norm(obj_coords[k, 1:] - obj_coords[target, 1:]) for k in pool]
            mate = pool[int(np.argmin(dists))]
        else:
            mate = int(rng.choice(pool))
        rem = 0.16 / max(n - 2, 1) if n > 2 else 0.0
        p = np.full(n, rem)
        p[target] = 0.42
        p[mate] = 0.42
        return p / p.sum(), False, True
    raise ValueError(regime)


def sim_conf_for_step(want, cmd, rng):
    """Simulate STM32 LDA margin-derived confidence (AUC ~0.83: right steps high conf, misclassifications low conf)."""
    if cmd == 'rest':
        return 1.0
    if cmd == want:
        return float(np.clip(rng.normal(0.88, 0.12), 0.35, 1.0))
    return float(np.clip(rng.normal(0.32, 0.16), 0.05, 0.85))


def run_trial(objects, shelves, free_sh, rng, prng, err_rate, regime, ux_v3, dual_rate, lock_rule='intent',
              imu_mode=False):
    ma = M.ModeAssist(objects.copy(), shelves.copy(), rule='mix', lock_rule=lock_rule,
                      ux_v2=ux_v3, ux_v3=ux_v3, dual_rate=dual_rate)
    col = M.Collisions(ma)
    t_obj = int(rng.integers(len(objects)))
    t_shelf = int(rng.choice(free_sh))

    po, wrong_o, amb_o = make_prior(regime, prng, len(objects), t_obj, obj_coords=objects)
    ps, wrong_s, amb_s = make_prior(regime, prng, len(shelves), t_shelf, obj_coords=shelves, free_idx=free_sh)
    if po is not None:
        ma.set_prior(obj=po, shelf=ps)

    # 5-class intuitive IMU+sEMG decoder (lower error rate due to 5 vs 7 classes, or matched err_rate for fair A/B)
    imu_classes = ('clutch', 'abort', 'grip_close', 'grip_open', 'rest')
    dec = S.Decoder(imu_classes if imu_mode else S.SET5, err_rate, rng)
    x = np.array([ma.x_travel, 0.0, 0.35])
    hist = [x.copy()] * (S.REACT + 1)
    v_prev = np.zeros(3)
    jerk_sq = []
    emg_active = 0
    wrong_lock_o = wrong_lock_s = 0
    wrong_lock_s_time = 0.0
    last_lock = None
    ov_lat_o = ov_lat_s = None
    ov_flag_o = ov_flag_s = False

    for t in range(MS.T_MAX):
        seen = hist[-1 - S.REACT]
        u_vec = None
        if imu_mode:
            if ma.lowering is not None or ma.wait_release:
                want = 'rest'
            elif ma.m == 2:
                if ma.phase == 'pick':
                    want = 'abort' if ma.goal != t_obj else ('rest' if np.linalg.norm(ma.obj[t_obj] - seen) < M.GRASP_TOL else 'clutch')
                elif ma.phase == 'out':
                    want = 'rest'
                elif ma.phase == 'place':
                    if ma.shelf != t_shelf:
                        want = 'abort'
                    elif '邊緣' in ma.msg or seen[0] < shelves[t_shelf][0] - 0.01:
                        want = 'clutch'
                    else:
                        want = 'rest'
                else:
                    want = 'abort'
            else:
                if ma.held is None:
                    tgt, tol = ma.obj[t_obj], M.LOCK_ALIGN * 0.55
                else:
                    tgt = np.array([0.0, shelves[t_shelf][1], shelves[t_shelf][2] + M.OBJ_H / 2 + 0.04])
                    tol = 0.02
                d = tgt - seen
                d[0] = 0.0
                dn = float(np.linalg.norm(d))
                if dn < tol:
                    want = 'rest'
                else:
                    want = 'clutch'
                    # Continuous 360-deg forearm IMU pointing with realistic +-4 deg angular jitter & proportional taper
                    ang = np.arctan2(d[2], d[1]) + rng.normal(0.0, np.deg2rad(4.0))
                    mag = float(np.clip(dn / 0.12, 0.35, 1.0))
                    u_vec = np.array([0.0, np.cos(ang) * mag, np.sin(ang) * mag], dtype=float)
            cmd = dec(want)
            if cmd != 'rest':
                emg_active += 1
            if cmd != 'clutch':
                u_vec = None
        else:
            if ma.lowering is not None or ma.wait_release:
                want = 'rest'
            elif ma.m == 2:
                if ma.phase == 'pick':
                    want = 'down' if ma.goal != t_obj else ('rest' if np.linalg.norm(ma.obj[t_obj] - seen) < M.GRASP_TOL else 'up')
                elif ma.phase == 'out':
                    want = 'down'
                elif ma.phase == 'place':
                    if ma.shelf != t_shelf:
                        want = 'down'
                    elif '邊緣' in ma.msg or seen[0] < shelves[t_shelf][0] - 0.01:
                        want = 'up'
                    else:
                        want = 'rest'
                else:
                    want = 'down'
            else:
                if ma.held is None:
                    tgt, tol = ma.obj[t_obj], M.LOCK_ALIGN * 0.6
                else:
                    tgt = np.array([0.0, shelves[t_shelf][1], shelves[t_shelf][2] + M.OBJ_H / 2 + 0.04])
                    tol = 0.02
                d = tgt - seen
                d[0] = 0.0
                if np.abs(d[1:]).max() < tol:
                    want = 'rest'
                else:
                    want, idx = MS.axis_toward(d)
                    if abs(d[idx]) < MS.LEAD and dec.est not in (None, 'rest'):
                        want = 'rest'
            cmd = dec(want)
            if cmd != 'rest':
                emg_active += 1
        ma.conf = sim_conf_for_step(want, cmd, rng)
        xp = x.copy()
        h0 = ma.held
        v = ma.step(cmd if cmd != 'rest' else None, x, u_vec=u_vec)
        if t > 0:
            dv = (v - v_prev) / M.DT
            jerk_sq.append(float(np.dot(dv, dv)))
        v_prev = v.copy()
        if ('邊緣' in ma.msg or '太靠近' in ma.msg) and not ma.armed:
            ma.msg = ''
            ma.armed = True

        # Capture override telemetry before grasp/putdown clears priors
        if ma.prior_overridden_obj and not ov_flag_o:
            ov_flag_o = True
            ov_lat_o = ma.override_latency_obj
        if ma.prior_overridden_shelf and not ov_flag_s:
            ov_flag_s = True
            ov_lat_s = ma.override_latency_shelf

        if h0 is None and ma.held is not None:
            ma.base.prior = None
        if h0 is not None and ma.held is None:
            ma.shelf_prior = None

        lock = (ma.phase, ma.goal, ma.shelf) if ma.m == 2 else None
        if lock != last_lock and lock is not None and lock[0] in ('pick', 'place'):
            if lock[0] == 'pick' and lock[1] != t_obj:
                wrong_lock_o += 1
            elif lock[0] == 'place' and lock[2] != t_shelf:
                wrong_lock_s += 1
        if lock is not None and ((lock[0] == 'pick' and lock[1] != t_obj) or (lock[0] == 'place' and lock[2] != t_shelf)):
            wrong_lock_s_time += M.DT
        last_lock = lock

        x = x + v * M.DT
        col.check(x, xp)
        hist.append(x.copy())

        on = (ma.held is None
              and abs(ma.obj[t_obj][2] - (shelves[t_shelf][2] + M.OBJ_H / 2)) < 1e-6
              and abs(ma.obj[t_obj][0] - shelves[t_shelf][0]) <= M.SHELF_HX - M.EDGE + 1e-6
              and abs(ma.obj[t_obj][1] - shelves[t_shelf][1]) <= M.SHELF_HY - M.EDGE + 1e-6)
        if on and ma.m == 1:
            return dict(ok=True, time=(t + 1) * M.DT, col=col.n, jerk=float(np.sqrt(np.mean(jerk_sq))) if jerk_sq else 0.0,
                        emg=emg_active, wl_o=wrong_lock_o, wl_s=wrong_lock_s, wl_t=wrong_lock_s_time,
                        wrong_o=wrong_o, wrong_s=wrong_s, ov_o=ov_flag_o, ov_s=ov_flag_s,
                        lat_o=ov_lat_o, lat_s=ov_lat_s)

    return dict(ok=False, time=MS.T_MAX * M.DT, col=col.n, jerk=float(np.sqrt(np.mean(jerk_sq))) if jerk_sq else 0.0,
                emg=emg_active, wl_o=wrong_lock_o, wl_s=wrong_lock_s, wl_t=wrong_lock_s_time,
                wrong_o=wrong_o, wrong_s=wrong_s, ov_o=ov_flag_o, ov_s=ov_flag_s,
                lat_o=ov_lat_o, lat_s=ov_lat_s)


def _eval_config(args_tuple):
    label, regime, ux3, dr, imu_m, objects, shelves, free_sh, n_trials, err_rate = args_tuple
    rng = np.random.default_rng(2026)
    prng = np.random.default_rng(9026)
    rows = [run_trial(objects, shelves, free_sh, rng, prng, err_rate, regime, ux3, dr, imu_mode=imu_m)
            for _ in range(n_trials)]
    return label, regime, rows


def run_benchmark(scene_name, n_trials, err_rate, compare_imu=False):
    objects, shelves = SC.load(scene_name)
    free_sh = SC.free_shelves(objects, shelves)
    print(f'=== Exp 2/3/4 Dual-Rate Benchmark | scene={scene_name} ({len(objects)} objs, {len(free_sh)} free shelves) | '
          f'N={n_trials} paired trials | EMG window err={err_rate:.2f} ===', flush=True)
    header = (f'{"Condition":34s} {"Succ%":>6s} {"Col":>4s} {"Time(s)":>8s} {"WL(o/s)":>10s} '
              f'{"WL_t(s)":>7s} {"Jerk":>6s} {"EMG_st":>7s} {"Ov%(W/R)":>11s} {"OvLat":>7s}')
    print(header, flush=True)
    print('-' * len(header), flush=True)

    if compare_imu:
        configs = [
            ('Discrete sEMG | Pure (C2)',         'none',      True, True, False),
            ('IMU+sEMG 360  | Pure (C2)',         'none',      True, True, True),
            ('Discrete sEMG | LLM Right (C2)',    'right',     True, True, False),
            ('IMU+sEMG 360  | LLM Right (C2)',    'right',     True, True, True),
            ('Discrete sEMG | LLM Ambig (C2)',    'ambiguous', True, True, False),
            ('IMU+sEMG 360  | LLM Ambig (C2)',    'ambiguous', True, True, True),
            ('Discrete sEMG | LLM Wrong (C2)',    'wrong',     True, True, False),
            ('IMU+sEMG 360  | LLM Wrong (C2)',    'wrong',     True, True, True),
            ('Discrete sEMG | LLM Mix70% (C2)',   'mixed70',   True, True, False),
            ('IMU+sEMG 360  | LLM Mix70% (C2)',   'mixed70',   True, True, True),
        ]
    else:
        configs = [
            ('Pure sEMG (ux_v3, no LLM)',         'none',      True, False, False),
            ('Pure sEMG (ux_v3 + dual_rate)',     'none',      True, True,  False),
            ('LLM Right   | static ux_v3',        'right',     True, False, False),
            ('LLM Right   | dual_rate (C2)',      'right',     True, True,  False),
            ('LLM Ambig   | static ux_v3',        'ambiguous', True, False, False),
            ('LLM Ambig   | dual_rate (C2)',      'ambiguous', True, True,  False),
            ('LLM Wrong   | static ux_v3',        'wrong',     True, False, False),
            ('LLM Wrong   | dual_rate (C2)',      'wrong',     True, True,  False),
            ('LLM Mix70%  | static ux_v3',        'mixed70',   True, False, False),
            ('LLM Mix70%  | dual_rate (C2)',      'mixed70',   True, True,  False),
        ]

    jobs = [(label, regime, ux3, dr, imu_m, objects, shelves, free_sh, n_trials, err_rate)
            for label, regime, ux3, dr, imu_m in configs]
    with ProcessPoolExecutor(max_workers=min(len(jobs), os.cpu_count() or 4)) as ex:
        results = list(ex.map(_eval_config, jobs))

    for label, regime, rows in results:
        succ = 100.0 * np.mean([r['ok'] for r in rows])
        cols = sum(r['col'] for r in rows)
        ok_t = [r['time'] for r in rows if r['ok']]
        t_med = float(np.median(ok_t)) if ok_t else float('nan')
        wlo = float(np.mean([r['wl_o'] for r in rows]))
        wls = float(np.mean([r['wl_s'] for r in rows]))
        wlt = float(np.mean([r['wl_t'] for r in rows]))
        jerk = float(np.mean([r['jerk'] for r in rows]))
        emg = float(np.mean([r['emg'] for r in rows]))

        w_flags = [r['ov_o'] for r in rows if r['wrong_o']] + [r['ov_s'] for r in rows if r['wrong_s']]
        r_flags = [r['ov_o'] for r in rows if not r['wrong_o'] and regime != 'none'] + [r['ov_s'] for r in rows if not r['wrong_s'] and regime != 'none']
        w_lats = [r['lat_o'] * 100 for r in rows if r['wrong_o'] and r['lat_o'] is not None] + [
                  r['lat_s'] * 100 for r in rows if r['wrong_s'] and r['lat_s'] is not None]
        ov_w = f'{100*np.mean(w_flags):4.0f}' if w_flags else '  - '
        ov_r = f'{100*np.mean(r_flags):3.0f}' if r_flags else ' - '
        lat_s = f'{np.median(w_lats):4.0f}ms' if w_lats else '   -  '
        print(f'{label:34s} {succ:6.1f} {cols:4d} {t_med:8.2f} {wlo:4.2f}/{wls:4.2f} '
              f'{wlt:7.2f} {jerk:6.3f} {emg:7.1f} {ov_w}/{ov_r}% {lat_s:>7s}', flush=True)
    print(flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--unit-test', action='store_true')
    ap.add_argument('--compare-imu', action='store_true', help='Compare discrete 4-dir sEMG vs IMU+sEMG 360-deg clutch')
    ap.add_argument('--trials', type=int, default=200)
    ap.add_argument('--scene', default='both', choices=['3obj', 'crowded', 'both'])
    ap.add_argument('--err', type=float, default=0.10, help='Simulated EMG window error rate')
    a = ap.parse_args()
    if a.unit_test:
        run_unit_tests()
    if a.trials > 0:
        scenes = ['3obj', 'crowded'] if a.scene == 'both' else [a.scene]
        for sc in scenes:
            run_benchmark(sc, a.trials, a.err, compare_imu=a.compare_imu)


if __name__ == '__main__':
    main()
