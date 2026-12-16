"""Claude Review Audits #7 & #9:
  1) Day-1 T00_d1_S & T00_d1_G survival margin across min_core in {2, 3, 4, 5} (zero Day-2 leakage).
  2) S3 HandOpen (class 6) 5/37 mislabel confusion breakdown (what true user intent was on those 5 windows).
"""
import csv
import ctypes
import os
import struct
import subprocess
import sys
from collections import Counter
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.normpath(os.path.join(HERE, '..', '..'))
SRC_C = os.path.join(REPO, 'src', 'c')
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(REPO, 'src', 'pc'))

import assist_sim as S  # noqa: E402
import conf_sm as CM  # noqa: E402
import modes as M  # noqa: E402
import modes_sim as MS  # noqa: E402
import protocol as PR  # noqa: E402
import scenes as SC  # noqa: E402
import verify_r21_closed_loop as V  # noqa: E402

NAMES = PR.GESTURES9
NAME2C = {n: i for i, n in enumerate(NAMES)}
FS, WIN, STEP, FPP = 2000.0, 400, 200, PR.FRAMES_PER_PACKET


def _emg_ch1_col(path):
    """bridge EMG CSV is 'unix_ms,frame,ch1_V..ch8_V': ch1 is column 2 (2026-12-17 fix: 1:9 read the frame counter)"""
    with open(path, encoding='utf-8') as f:
        hdr = f.readline().strip().split(',')
    return hdr.index('ch1_V') if 'ch1_V' in hdr else (2 if len(hdr) > 1 and hdr[1] == 'frame' else 1)


def audit_day1_min_core(lib):
    print('=== AUDIT #9: Day-1 T00_d1_S & T00_d1_G min_core survival (ZERO Day-2 data) ===')
    for day in ('T00_d1_S', 'T00_d1_G'):
        d_dir = os.path.join('/mnt/d/selftest_data/T00', day)
        arr = np.loadtxt(os.path.join(d_dir, f'{day}_emg.csv'), delimiter=',', skiprows=1, dtype=np.float64)
        t0 = float(arr[0, 0])
        q8 = np.clip(np.round(arr[:, _emg_ch1_col(os.path.join(d_dir, f'{day}_emg.csv')):][:, :8] / PR.LSB_VOLT), -32768, 32767).astype(np.int16)
        seg_idx, first_lab_end = 0, 0
        with open(os.path.join(d_dir, f'{day}_task.csv'), encoding='utf-8') as f:
            for r in csv.DictReader(f):
                if r['segment'] == 'labelled':
                    if r['event'] == 'seg_start':
                        seg_idx += 1
                    elif r['event'] == 'seg_end' and seg_idx == 1:
                        first_lab_end = int(round((float(r['unix_ms']) - t0) * FS / 1000.0))
        board = V.R21Board(lib, d_dir, day)
        for i in range(first_lab_end, len(q8) - STEP + 1, STEP):
            board.feed_step(q8[i:i + STEP])
        pred_map = {w: (cls, acc, gt) for (w, cls, acc, _mg, gt) in board.preds}
        cores_by_c = {c: [] for c in PR.S7_ACTIVE_CLASSES}
        for idx, (w_on, cls) in enumerate(board.cmds):
            if cls not in cores_by_c:
                continue
            w_s = w_on - 4
            if idx + 1 < len(board.cmds):
                wn, c2 = board.cmds[idx + 1]
                w_e = (wn - 2) if c2 == 8 else (wn - 5)
            else:
                w_e = board.preds[-1][0]
            w_e = max(w_s, w_e)
            h, t = (1, 1) if cls in (6, 7) else (2, 2)
            core = [w for w in range(w_s + h, w_e - t + 1)
                    if w in pred_map and pred_map[w][2] == 0 and (pred_map[w][0] == cls or pred_map[w][1] == 0)]
            cores_by_c[cls].append(len(core))
        print(f'-- {day} --')
        for c in PR.S7_ACTIVE_CLASSES:
            cs = cores_by_c[c]
            n = len(cs)
            s_str = '  '.join(f'>={k}:{sum(x >= k for x in cs)}/{n}({100*sum(x >= k for x in cs)/max(1,n):.0f}%)' for k in (2, 3, 4, 5))
            print(f'  {NAMES[c]:10s} (n={n:2d}): {s_str}')


def audit_s3_handopen_purity(lib):
    print('\n=== AUDIT #7: S3 HandOpen (class 6) mislabeled window breakdown (T00_d1_S -> T00_d2_S, 90s) ===')
    d1_dir, d2_dir = '/mnt/d/selftest_data/T00/T00_d1_S', '/mnt/d/selftest_data/T00/T00_d2_S'
    d2 = V.load_day_segments(d2_dir, 'T00_d2_S')
    obj, shelves = SC.load('crowded12')
    MS.OBJ, MS.SHELVES = obj.copy(), shelves.copy()
    rng = np.random.default_rng(101)
    board = V.R21Board(lib, d1_dir, 'T00_d1_S')
    csm = CM.ConfStateMachine()
    player = V.StreamPlayer(d2, rng)
    conf_mat = {c: Counter() for c in CM.ACTIVE_CLASSES}
    for _ in range(12):
        ma = M.ModeAssist(obj.copy(), shelves.copy(), rule='mix', grip_cmds=True, lock_rule='intent', level=0.6)
        csm.reset_trial()
        t_obj = int(rng.integers(len(obj)))
        t_shelf = int(rng.choice(SC.free_shelves(obj, shelves)))
        x = MS.X0.copy()
        hist = [x.copy()] * (S.REACT + 1)
        prev_m, prev_phase = 1, 'free'
        win_want = {}
        for _step in range(900):
            want = MS.user(ma, hist[-1 - S.REACT], t_obj, t_shelf, board.est)
            if want == 'rest' and ma.m == 2 and ma.lowering is None and not ma.wait_release:
                if ma.phase == 'pick' and ma.goal == t_obj and np.linalg.norm(ma.obj[t_obj] - hist[-1 - S.REACT]) < M.GRASP_TOL:
                    want = 'grip_close'
                elif ma.phase == 'place' and ma.shelf == t_shelf and ma.inside(hist[-1 - S.REACT]):
                    want = 'grip_open'
            p0, c0 = len(board.preds), len(board.cmds)
            board.feed_step(player.next_step(want))
            for w_, p_cls, acc_, mg_, gt_ in board.preds[p0:]:
                win_want[w_] = want
                csm.on_pred(w_, p_cls, acc_, gt_, mg_)
            for w_, cls_ in board.cmds[c0:]:
                board.est = V.CMD_NAME.get(cls_, 'rest')
                csm.on_command(w_, board.est, cls_)
            w_now = board.preds[-1][0] if board.preds else None
            cmd = board.est if board.est in V.DIRS or board.est in M.GRIPS else 'rest'
            csm.set_phase('retract' if (ma.m == 2 and ma.phase == 'out') else ('approach' if ma.held is None else 'carry'))
            h0, low0 = ma.held, ma.lowering
            v = ma.step(cmd if cmd != 'rest' else None, x)
            if low0 is None and ma.lowering is not None:
                csm.on_lowering_start(w_now)

            def _flush(ms):
                for rc in csm.on_milestone(ms, w_now=w_now):
                    for ww in range(rc.first_w, rc.last_w + 1):
                        if ww in win_want:
                            conf_mat[rc.cls][win_want[ww]] += 1
                    r = board.send_range(rc.first_w, rc.last_w, rc.cls)
                    csm.on_mcu_range_ack(r if r is not None else -2, w_ack=w_now)

            if h0 is None and ma.held is not None:
                _flush('pick_confirmed')
            if h0 is not None and ma.held is None:
                _flush('place_confirmed')
            if prev_m == 2 and prev_phase == 'out' and ma.m == 1:
                _flush('retract_confirmed')
            prev_m, prev_phase = ma.m, ma.phase
            x = x + v * M.DT
            hist.append(x.copy())
            on = (ma.held is None and abs(ma.obj[t_obj][2] - (shelves[t_shelf][2] + M.OBJ_H / 2)) < 1e-6
                  and abs(ma.obj[t_obj][0] - shelves[t_shelf][0]) <= M.SHELF_HX - M.EDGE + 1e-6
                  and abs(ma.obj[t_obj][1] - shelves[t_shelf][1]) <= M.SHELF_HY - M.EDGE + 1e-6)
            if on and ma.m == 1:
                break
    for c in CM.ACTIVE_CLASSES:
        tot = sum(conf_mat[c].values())
        ok = conf_mat[c][V.CMD_NAME[c]]
        print(f'  labeled={NAMES[c]:10s} ({V.CMD_NAME[c]:10s}): {ok}/{tot} ({100*ok/max(1,tot):.1f}%) | true want breakdown: {dict(conf_mat[c])}')


if __name__ == '__main__':
    lib = V.build_r21_so()
    audit_day1_min_core(lib)
    audit_s3_handopen_purity(lib)
