"""Stage S3 Go/No-Go Closed-Loop Real-EMG Verification (s7_4ch_r21_k9 + conf_sm + ModeAssist crowded12).

Zero pandas dependency (runs natively in WSL Python 3.10 + numpy).
Verifies on real 4-muscle recordings (Day-1 enrollment T00_d1_S -> re-donned T00_d2_S):
  1) Exact 2-Phase Day-1 enrollment (RTL_FORGET -> Phase-1 RTL_CBLE_LOCK_W -> Phase-2 RTL_FIT)
     plus Option (b) Day-2 reload fingerprint verification (100% bit-exact).
  2) Live closed-loop crowded12 pick-and-place trials (ModeAssist + lock_rule='intent' + grip_cmds=True)
     driven by real T00_d2_S EMG segments via s7_4ch_r21_k9 C library + ConfStateMachine:
     - Compares Static (labels off) vs CB-LE-Conf (labels on) on identical trial seeds
     - Asserts zero RTL_EV_RANGE == -1 (MCU expired) at nominal load
     - Asserts zero Rest (8) labels ever sent
     - Reports PREREG_R21 Section 2.4 live diagnostics (ConfRate, expired_rate, fallback_duration_pct,
       apply_latency_s_median, MCU confirmed_events_mcu & confirmed_windows_mcu)
  3) Design C Post-Probe counterfactual check on held-out T00_d2_S probe cues:
     end-of-session CB-LE-Conf vs bit-exact Day-1 Static on identical probe EMG.
"""
import argparse
import csv
import ctypes
import json
import os
import struct
import subprocess
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.normpath(os.path.join(HERE, '..', '..'))
SRC_C = os.path.join(REPO, 'src', 'c')
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(REPO, 'src', 'pc'))

import assist_sim as S  # noqa: E402
import conf_sm as CM  # noqa: E402
import day2_reload as DR  # noqa: E402
import modes as M  # noqa: E402
import modes_sim as MS  # noqa: E402
import protocol as PR  # noqa: E402
import scenes as SC  # noqa: E402

FS, WIN, STEP, FPP = 2000.0, 400, 200, PR.FRAMES_PER_PACKET
NAME2C = {n: i for i, n in enumerate(PR.GESTURES9)}
CMD_NAME = {0: 'up', 1: 'down', 2: 'left', 3: 'right', 6: 'grip_open', 7: 'grip_close', 8: 'rest'}
CMD_CLS = {v: k for k, v in CMD_NAME.items()}
DIRS = ('up', 'down', 'left', 'right')
CFILES = ['cb_le.c', 'decision.c', 'features.c', 'ldacal.c', 'protocol.c', 'riemann4.c', 'rt_lda.c']

TX = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_uint32)
NOW = ctypes.CFUNCTYPE(ctypes.c_uint32)


class Config(ctypes.Structure):
    _fields_ = [
        ('tx', TX), ('now_us', NOW),
        ('warmup', ctypes.c_uint16), ('margin_x100', ctypes.c_uint16),
        ('dist2', ctypes.c_uint16), ('k', ctypes.c_uint8),
    ]


def build_r21_so():
    so_path = '/tmp/librtl9_s7_4ch_r21_k9_s3.so'
    src = [os.path.join(SRC_C, f) for f in CFILES]
    deps = src + [s[:-1] + 'h' for s in src]
    if not os.path.exists(so_path) or os.path.getmtime(so_path) < max(os.path.getmtime(s) for s in deps):
        cmd = [
            'gcc', '-O2', '-std=c99', '-Wall', '-Wextra', '-fPIC', '-shared', '-o', so_path,
            '-DFE_CH=4', '-DFE_LOG_AMP=1', '-DFE_RIEMANN=1', '-DFE_MB3=1', '-DRTL_CB_LE=1',
            '-DLD_DIM=70', '-DRTL_HIST=256', '-DRTL_LABEL_MAX=480',
            '-DLD_CLASSES=9', '-DDC_CLASSES=9', '-DCBLE_MAX_CLASSES=9',
        ] + src + ['-lm']
        subprocess.run(cmd, check=True)
    lib = ctypes.CDLL(so_path)
    lib.rtl_init.argtypes = [ctypes.POINTER(Config)]
    lib.rtl_rx.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    lib.rtl_idle.restype = None
    return lib


def _emg_ch1_col(path):
    """bridge EMG CSV is 'unix_ms,frame,ch1_V..ch8_V': ch1 is column 2 (2026-12-17 fix: 1:9 read the frame counter)"""
    with open(path, encoding='utf-8') as f:
        hdr = f.readline().strip().split(',')
    return hdr.index('ch1_V') if 'ch1_V' in hdr else (2 if len(hdr) > 1 and hdr[1] == 'frame' else 1)


def load_day_segments(day_dir, day_name):
    """Load raw int16 EMG and active/rest stretches + held-out probe cues (pure csv + numpy)."""
    emg_path = os.path.join(day_dir, f'{day_name}_emg.csv')
    task_path = os.path.join(day_dir, f'{day_name}_task.csv')
    arr = np.loadtxt(emg_path, delimiter=',', skiprows=1, dtype=np.float64)
    t0 = float(arr[0, 0])
    q8 = np.clip(np.round(arr[:, _emg_ch1_col(emg_path):][:, :8] / PR.LSB_VOLT), -32768, 32767).astype(np.int16)

    # Collect active cue blocks (labelled segs 2..end for live pool + last labelled seg for post-probe)
    # and rest blocks from rest_on..rest_off
    by_seg = {}
    rest_segs = []
    seg_idx = 0
    t_on, cur_c = None, None
    t_rest = None
    with open(task_path, encoding='utf-8') as f:
        for r in csv.DictReader(f):
            seg, ev = r['segment'], r['event']
            t = float(r['unix_ms'])
            if seg == 'labelled':
                if ev == 'seg_start':
                    seg_idx += 1
                    by_seg.setdefault(seg_idx, [])
                elif ev == 'cue_on':
                    t_on = t
                    cur_c = NAME2C.get(r['target'], -1)
                elif ev == 'cue_off' and t_on is not None:
                    if cur_c in PR.S7_CLASSES:
                        s0 = max(0, int(round((t_on - t0 + 300.0) * FS / 1000.0)))
                        s1 = min(len(q8), int(round((t - t0) * FS / 1000.0)))
                        if s1 - s0 >= WIN + 4 * STEP:
                            by_seg[seg_idx].append((cur_c, s0, s1))
                    t_on, cur_c = None, None
            if ev == 'rest_on':
                t_rest = t
            elif ev == 'rest_off' and t_rest is not None:
                s0 = max(0, int(round((t_rest - t0 + 400.0) * FS / 1000.0)))
                s1 = min(len(q8), int(round((t - t0 - 100.0) * FS / 1000.0)))
                if s1 - s0 >= WIN + 4 * STEP:
                    rest_segs.append((s0, s1))
                t_rest = None

    # Split Day-2 cues: seg 1..2 -> closed-loop stream pool; last seg (>=3, else seg 2) -> held-out post-probe
    seg_ids = sorted(by_seg.keys())
    probe_seg = seg_ids[-1]
    pool_segs = [sid for sid in seg_ids if sid != probe_seg] or seg_ids
    pool = {c: [] for c in PR.S7_ACTIVE_CLASSES}
    for sid in pool_segs:
        for c, s0, s1 in by_seg[sid]:
            if c in pool:
                pool[c].append((s0, s1))
    probe = [(c, s0, s1) for (c, s0, s1) in by_seg[probe_seg] if c in PR.S7_CLASSES]
    return {'q8': q8, 'pool': pool, 'rest': rest_segs, 'probe': probe}


class R21Board:
    def __init__(self, lib, d1_dir, d1_name):
        self.lib = lib
        self.enc = PR.Encoder()
        self.dec = PR.Decoder()
        self.preds = []
        self.cmds = []
        self.status = []
        self.est = 'rest'
        self._tx_fn = TX(self._on_tx)
        self._now_fn = NOW(lambda: 0)
        cfg = Config(self._tx_fn, self._now_fn, 9, 0, 0, 3)
        lib.rtl_init(ctypes.byref(cfg))
        d1 = DR.load_day1_enrollment_and_clip(d1_dir, d1_name)
        for b in DR.build_enrollment_packets(self.enc, d1['q8'], d1['p1'], d1['p2']):
            lib.rtl_rx(ctypes.c_char_p(b), len(b))
            lib.rtl_idle()
        assert any(e == PR.RTL_EV_LOCK_W and v > 0 for e, v in self.status)
        assert [v for e, v in self.status if e == PR.RTL_EV_FIT] == [0]
        self.send_ctl(PR.RTL_STREAM_RESET)
        self.preds.clear()
        self.cmds.clear()

    def _on_tx(self, ptr, n):
        for pt, _sq, pl in self.dec.feed(ctypes.string_at(ptr, n)):
            if pt == PR.PRED and len(pl) >= 13:
                w, _t, cls, acc, m100, gt = struct.unpack('<IIBBHB', pl[:13])
                self.preds.append((w, cls, acc, m100, gt))
            elif pt == PR.COMMAND and len(pl) >= 12:
                w, _t, _cmd, cls, _m100 = struct.unpack('<IIBBH', pl[:12])
                self.cmds.append((w, cls))
            elif pt == PR.STATUS and len(pl) >= 8:
                self.status.append(struct.unpack('<B3xi', pl[:8]))

    def send_ctl(self, sub, *args):
        b = self.enc.control(sub, *args)
        self.lib.rtl_rx(ctypes.c_char_p(b), len(b))
        self.lib.rtl_idle()

    def feed_step(self, frames200):
        for i in range(0, len(frames200) - FPP + 1, FPP):
            b = self.enc.packet(PR.SAMPLES, frames200[i:i + FPP].tobytes())
            self.lib.rtl_rx(ctypes.c_char_p(b), len(b))
        self.lib.rtl_idle()

    def send_range(self, w0, w1, cls):
        n0 = len(self.status)
        self.send_ctl(PR.RTL_LABEL_RANGE, w0, w1, cls)
        ev = [v for e, v in self.status[n0:] if e == PR.RTL_EV_RANGE]
        return ev[0] if ev else None


class StreamPlayer:
    def __init__(self, d2, rng):
        self.q8, self.pool, self.rest, self.rng = d2['q8'], d2['pool'], d2['rest'], rng
        self.want, self.seg, self.i = None, None, 0

    def next_step(self, want):
        if want != self.want or self.seg is None or self.i + STEP > self.seg[1]:
            if want == 'rest':
                self.seg = self.rest[int(self.rng.integers(len(self.rest)))]
            else:
                lst = self.pool[CMD_CLS[want]]
                self.seg = lst[int(self.rng.integers(len(lst)))]
            self.want, self.i = want, self.seg[0]
        out = self.q8[self.i:self.i + STEP]
        self.i += STEP
        return out


def eval_post_probe(board, d2):
    """Evaluate Active-class Balanced Accuracy on held-out Day-2 probe cues (zero RTL_LABEL_RANGE)."""
    board.send_ctl(PR.RTL_STREAM_RESET)
    per_cls = {c: [0, 0] for c in PR.S7_ACTIVE_CLASSES}
    for cls, s0, s1 in d2['probe']:
        if cls not in per_cls:
            continue
        p0 = len(board.preds)
        board.send_ctl(PR.RTL_STREAM_RESET)
        # Include 9 warmup windows before cue start
        w_s0 = max(0, s0 - 9 * STEP)
        for i in range(w_s0, s1 - STEP + 1, STEP):
            board.feed_step(d2['q8'][i:i + STEP])
        for _w, p_cls, _acc, _mg, _gt in board.preds[p0:]:
            per_cls[cls][1] += 1
            if p_cls == cls:
                per_cls[cls][0] += 1
    accs = [ok / tot for ok, tot in per_cls.values() if tot > 0]
    return float(100.0 * np.mean(accs)) if accs else 0.0, per_cls


def run_condition(lib, d1_dir, d1_name, d2, n_trials, labels_on, seed=101):
    obj, shelves = SC.load('crowded12')
    MS.OBJ, MS.SHELVES = obj.copy(), shelves.copy()
    rng = np.random.default_rng(seed)
    board = R21Board(lib, d1_dir, d1_name)
    csm = CM.ConfStateMachine()
    player = StreamPlayer(d2, rng)

    succ = 0
    times = []
    ev_expired = 0
    rest_sent = 0
    for ti in range(n_trials):
        ma = M.ModeAssist(obj.copy(), shelves.copy(), rule='mix', grip_cmds=True, lock_rule='intent', level=0.6)
        csm.reset_trial()
        t_obj = int(rng.integers(len(obj)))
        free = SC.free_shelves(obj, shelves)
        t_shelf = int(rng.choice(free))
        x = MS.X0.copy()
        hist = [x.copy()] * (S.REACT + 1)
        prev_m, prev_phase = 1, 'free'
        ok = False
        for step_i in range(900):  # 90 s study trial limit (matches t1_r21.yaml)
            want = MS.user(ma, hist[-1 - S.REACT], t_obj, t_shelf, board.est)
            if want == 'rest' and ma.m == 2 and ma.lowering is None and not ma.wait_release:
                if ma.phase == 'pick' and ma.goal == t_obj and np.linalg.norm(ma.obj[t_obj] - hist[-1 - S.REACT]) < M.GRASP_TOL:
                    want = 'grip_close'
                elif ma.phase == 'place' and ma.shelf == t_shelf and ma.inside(hist[-1 - S.REACT]):
                    want = 'grip_open'
            p0, c0 = len(board.preds), len(board.cmds)
            board.feed_step(player.next_step(want))
            for w_, p_cls, acc_, mg_, gt_ in board.preds[p0:]:
                csm.on_pred(w_, p_cls, acc_, gt_, mg_)
            for w_, cls_ in board.cmds[c0:]:
                board.est = CMD_NAME.get(cls_, 'rest')
                csm.on_command(w_, board.est, cls_)
            w_now = board.preds[-1][0] if board.preds else None
            cmd = board.est if board.est in DIRS or board.est in M.GRIPS else 'rest'
            if ma.m == 2 and ma.phase == 'out':
                csm.set_phase('retract')
            elif ma.held is None:
                csm.set_phase('approach')
            else:
                csm.set_phase('carry')
            h0, low0 = ma.held, ma.lowering
            v = ma.step(cmd if cmd != 'rest' else None, x)
            if low0 is None and ma.lowering is not None:
                csm.on_lowering_start(w_now)

            def _flush(ms):
                nonlocal ev_expired, rest_sent
                emitted = csm.on_milestone(ms, w_now=w_now)
                for rc in emitted:
                    if rc.cls == CM.REST_CLASS:
                        rest_sent += 1
                    if labels_on:
                        r = board.send_range(rc.first_w, rc.last_w, rc.cls)
                        if r == -1:
                            ev_expired += 1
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
                ok = True
                times.append((step_i + 1) * M.DT)
                break
        succ += int(ok)

    post_ba, per_cls = eval_post_probe(board, d2)
    return {
        'labels_on': labels_on,
        'trials': n_trials,
        'success': succ,
        'success_pct': round(100.0 * succ / max(1, n_trials), 1),
        'time_median_s': round(float(np.median(times)), 1) if times else None,
        'ev_range_expired': ev_expired,
        'rest_sent': rest_sent,
        'post_probe_act_ba_pct': round(post_ba, 2),
        'csm_diag': csm.diagnostics(),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--dir', default='/mnt/d/selftest_data/T00')
    ap.add_argument('--cal-day', default='T00_d1_S')
    ap.add_argument('--test-day', default='T00_d2_S')
    ap.add_argument('--trials', type=int, default=12)
    ap.add_argument('--seed', type=int, default=101)
    a = ap.parse_args()

    lib = build_r21_so()
    d1_dir = os.path.join(a.dir, a.cal_day)
    d2_dir = os.path.join(a.dir, a.test_day)

    # 1) Option (b) reload fingerprint verification
    fp = DR.run_ctypes_option_b(d1_dir, a.cal_day)
    print(f'[1/3] Option (b) reload fingerprint PASS: {fp["fingerprint_exact_match"]} (est {fp["option_b_total_est_s"]}s)')

    # 2) Paired closed-loop Static vs CB-LE-Conf on crowded12
    d2 = load_day_segments(d2_dir, a.test_day)
    r_static = run_condition(lib, d1_dir, a.cal_day, d2, a.trials, labels_on=False, seed=a.seed)
    r_conf = run_condition(lib, d1_dir, a.cal_day, d2, a.trials, labels_on=True, seed=a.seed)

    assert r_conf['rest_sent'] == 0, 'Rest class must NEVER be sent'
    assert r_conf['ev_range_expired'] == 0, f'Expected 0 MCU RTL_EV_RANGE=-1, got {r_conf["ev_range_expired"]}'
    assert r_conf['csm_diag']['seen_classes_est'] >= 7, f'CB-LE-Conf never exited Static fallback: {r_conf["csm_diag"]}'

    print('[2/3] Static    :', json.dumps({k: v for k, v in r_static.items() if k != 'csm_diag'}))
    print('[3/3] CB-LE-Conf:', json.dumps({k: v for k, v in r_conf.items() if k != 'csm_diag'}))
    print('      PREREG §2.4 diag:', json.dumps(r_conf['csm_diag']))
    print(f'      Post-Probe Active BA diff (CB-LE-Conf - Static) = {r_conf["post_probe_act_ba_pct"] - r_static["post_probe_act_ba_pct"]:+.2f} pp')
    # CORRECTION 2026-12-17: the pipeline checks above passed while CB-LE-Conf collapsed (0/12, -18 pp); guard the effect
    diff = r_conf['post_probe_act_ba_pct'] - r_static['post_probe_act_ba_pct']
    assert diff >= -5.0, f'CB-LE-Conf harms Post-Probe Active BA by {diff:+.2f} pp (> 5 pp)'
    assert r_conf['success'] >= r_static['success'] - 2, f'CB-LE-Conf success {r_conf["success"]} vs Static {r_static["success"]}'
    print('S3 REAL-EMG CLOSED-LOOP ALL OK')


if __name__ == '__main__':
    main()
