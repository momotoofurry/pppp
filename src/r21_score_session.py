#!/usr/bin/env python3
"""PREREG_GATE3 T1 scoring of ONE subject: Day-1 + Day-2 lab files -> the per-subject T1 record (Static vs Coupled).

  python3 src/r21_score_session.py --id T01                      # writes data/T01/T01_t1_score.json
  python3 src/r21_score_session.py --id T01 --cond T             # Day-1 enrollment re-recorded as _d1_T

What it computes (PREREG_GATE3_DRAFT section 3, both arms on the SAME Day-2 EMG):
  Coupled = the live board: per-window PK_PRED and PK_COMMAND rows of <ID>_d2_mcu.csv (report 3, set by day2_reload).
  Static  = the Day-1 model held frozen: day2_reload's exact 2-phase enrollment rebuilt in the firmware C library
            (FMA-matched build, PREREG_GATE3 section 4 Tier 1), then the whole Day-2 EMG streamed with rtl_idle()
            never called, so no Rest-prototype, range or refit update can run.
  Efficacy: Post-Probe Active-class Balanced Accuracy (mean over the 6 active classes of the mean per-cue window
            accuracy; a window counts as its class, or as Rest when the activity gate fired).
  Safety  : FA = activation commands (PK_COMMAND other than 'none', i.e. after the gate + k_act 5 latch + k_rest 2
            stop of the firmware) inside the pure tabletop rest; pooled Pre 2 min + Post 3 min (the locked rule), with
            Post-only and Pre-only also reported.
Locked window rules (the same as day2_reload.py / r21_t00_eval.py): a cue uses windows lying entirely inside
[cue_on + 500 ms, cue_off], at most 30; a rest uses windows inside [rest_on + 200 ms, rest_off - 100 ms].

Checks printed before any number is trusted (FAIL = exit 1, the record is still written with "valid": false):
  - the rebuilt Static model equals the board's Day-1 model: lock_w and gate_thr equal <ID>_d1_enroll.json (FAIL),
    10 s fingerprint SHA equal (WARN: Tier-1 FMA parity);
  - live predictions exist and their time placement is consistent (window counter vs EMG clock);
  - Pre-Probe: the live board vs the same C library run like the board (rtl_idle after every packet, no labels yet):
    window class agreement (WARN below 99.9 %, PREREG_GATE3 section 4 Tier 1);
  - the cue and rest times come from the Windows clock (the EMG clock): probe files found only on the WSL side are
    flagged, and the EMG energy in the cues vs the rest must show the cues where the gestures are.
The record's "gate3_record" has the keys r21_gate3_stats.py --input reads (one dict per subject)."""
import argparse
import csv
import ctypes
import json
import os
import struct
import subprocess
import sys
from typing import Dict, List, Optional, Tuple

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.normpath(os.path.join(HERE, '..'))
sys.path.insert(0, os.path.join(HERE, 'pc'))
import protocol as PR  # noqa: E402
import day2_reload as DR  # noqa: E402

FS = 2000.0
WIN = 400
STEP = 200
FPP = PR.FRAMES_PER_PACKET
REST = PR.REST9
ACTIVE = list(PR.S7_ACTIVE_CLASSES)
NAME2C = {n: i for i, n in enumerate(PR.GESTURES9)}
CUE_SKIP_MS = 500.0
CUE_MAX_WIN = 30
REST_SKIP_ON_MS = 200.0
REST_SKIP_OFF_MS = 100.0
E2E_MS = 6.3                 # median live latency (2 kHz board replay 2026-12-17): places a live PRED in EMG time
NOT_FA = {'none', 'stop', '', '0'}
DEFINES = ['-DFE_CH=4', '-DFE_LOG_AMP=1', '-DFE_RIEMANN=1', '-DFE_MB3=1', '-DRTL_CB_LE=1', '-DLD_DIM=70',
           '-DRTL_HIST=256', '-DRTL_LABEL_MAX=480', '-DLD_CLASSES=9', '-DDC_CLASSES=9', '-DCBLE_MAX_CLASSES=9']
FMA_FLAGS = ['-Os', '-mfma', '-ffp-contract=fast']          # PREREG_GATE3 section 4 Tier 1


class Checks:
    def __init__(self):
        self.items = []

    def __call__(self, level, name, detail=''):
        self.items.append({'level': level, 'check': name, 'detail': detail})
        print(f'{level:<4} {name}' + (f'  ({detail})' if detail else ''), flush=True)

    def n(self, level):
        return sum(1 for x in self.items if x['level'] == level)


# ----------------------------------------------------------------------------------------------- files and clocks
def read_emg(path: str) -> Tuple[np.ndarray, np.ndarray]:
    """<x>_emg.csv -> (unix_ms per frame, int16 frames x 8) quantised exactly like day2_reload / the bridge."""
    ts, qs = [], []
    c1 = DR.emg_ch1_col(path)
    with open(path, 'rb') as f:
        ncol = len(f.readline().split(b','))
        while True:
            lines = f.readlines(32 << 20)                     # ~32 MB of text at a time
            if not lines:
                break
            good = [ln.strip() for ln in lines if ln.count(b',') == ncol - 1]   # drops a cut last line
            v = np.fromstring(b','.join(good), sep=',').reshape(-1, ncol)
            ts.append(v[:, 0])
            qs.append(np.clip(np.round(v[:, c1:c1 + 8] / PR.LSB_VOLT), -32768, 32767).astype(np.int16))
    return np.concatenate(ts), np.concatenate(qs)


class Clock:
    """EMG frames arrive in batches stamped with the receive time: a straight line frame -> Windows unix ms."""

    def __init__(self, t_ms: np.ndarray):
        n = np.arange(len(t_ms), dtype=np.float64)
        self.b, self.a = np.polyfit(n, t_ms, 1)
        resid = t_ms - (self.a + self.b * n)
        self.a += float(np.median(resid))
        resid = t_ms - (self.a + self.b * n)
        self.rate_hz = 1000.0 / self.b
        self.resid_p99_ms = float(np.percentile(np.abs(resid), 99))
        self.t0, self.t1, self.n = float(t_ms[0]), float(t_ms[-1]), len(t_ms)

    def sample(self, t_ms: float) -> float:
        return (t_ms - self.a) / self.b

    def ms(self, sample: float) -> float:
        return self.a + self.b * sample


def read_rows(path: str) -> List[Dict[str, str]]:
    with open(path, encoding='utf-8') as f:
        return list(csv.DictReader(f))


def probe_events(path: str) -> Tuple[List[Tuple[int, float, float]], List[Tuple[float, float, bool]]]:
    """probe *_task.csv -> active cues [(class, on_ms, off_ms)], pure rests [(on_ms, off_ms, aborted)]"""
    cues, rests = [], []
    c_on = r_on = None
    cls = -1
    for r in read_rows(path):
        seg, ev, t = r.get('segment', ''), r.get('event', ''), float(r['unix_ms'])
        if seg == 'labelled' and ev == 'cue_on':
            c_on, cls = t, NAME2C.get(r.get('target', ''), -1)
        elif seg == 'labelled' and ev == 'cue_off' and c_on is not None:
            if cls in ACTIVE:
                cues.append((cls, c_on, t))
            c_on = None
        elif seg == 'task' and ev == 'rest_on':
            r_on = t
        elif seg == 'task' and ev == 'rest_off' and r_on is not None:
            rests.append((r_on, t, 'aborted' in r.get('target', '')))
            r_on = None
    return cues, rests


def find(dirs: List[str], name: str) -> Optional[str]:
    for d in dirs:
        p = os.path.join(d, name)
        if os.path.exists(p):
            return p
    return None


# ------------------------------------------------------------------------------------------ the firmware C library
def build_lib() -> str:
    so = '/tmp/librtl_s7_4ch_r21_k9_score_fma.so'
    src = [os.path.join(DR.SRC_C, f) for f in DR.CFILES]
    deps = src + [s[:-1] + 'h' for s in src]
    if not os.path.exists(so) or os.path.getmtime(so) < max(os.path.getmtime(s) for s in deps):
        subprocess.run(['gcc', '-std=c99', '-fPIC', '-shared', '-o', so] + FMA_FLAGS + DEFINES + src + ['-lm'],
                       check=True)
    return so


class Board:
    """The firmware C library driven like the board: packets in, PK_PRED / PK_COMMAND / PK_STATUS out."""

    def __init__(self, so: str):
        self.lib = ctypes.CDLL(so)
        self.TX = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_uint32)
        self.NOW = ctypes.CFUNCTYPE(ctypes.c_uint32)

        class Config(ctypes.Structure):
            _fields_ = [('tx', self.TX), ('now_us', self.NOW), ('warmup', ctypes.c_uint16),
                        ('margin_x100', ctypes.c_uint16), ('dist2', ctypes.c_uint16), ('k', ctypes.c_uint8)]
        self.Config = Config
        self.lib.rtl_init.argtypes = [ctypes.POINTER(Config)]
        self.lib.rtl_rx.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        self.lib.rtl_idle.restype = None

    def reset(self):
        self.dec = PR.Decoder()
        self.enc = PR.Encoder()
        self.fed = 0                      # Day-2 samples streamed so far
        self.preds: Dict[int, Tuple[int, int, int, int, int]] = {}   # sample_end -> (cls_eff, cls, acc, m100, gated)
        self.cmds: List[Tuple[int, str]] = []                        # (sample_end, command)
        self.fp: List[Tuple[int, int, int, int]] = []
        self.status: Dict[int, List[int]] = {}
        self.streaming = False
        self._tx = self.TX(self._on_tx)
        self._now = self.NOW(lambda: 0)
        self._cfg = self.Config(self._tx, self._now, 9, 0, 0, 3)
        self.lib.rtl_init(ctypes.byref(self._cfg))

    def _on_tx(self, ptr, n):
        for pt, _sq, pl in self.dec.feed(ctypes.string_at(ptr, n)):
            if pt == PR.STATUS and len(pl) >= 8:
                ev, val = struct.unpack('<B3xi', pl[:8])
                self.status.setdefault(ev, []).append(val)
            elif pt == PR.PRED and len(pl) >= 13:
                _w, _t, cls, acc, m100, gt = struct.unpack('<IIBBHB', pl[:13])
                self.fp.append((cls, acc, m100, gt))
                if self.streaming:
                    self.preds[self.fed] = (REST if gt else cls, cls, acc, m100, gt)
            elif pt == PR.COMMAND and len(pl) >= 12 and self.streaming:
                _w, _t, cmd, _cls, _r = struct.unpack('<IIBBH', pl[:12])
                self.cmds.append((self.fed, PR.COMMANDS9.get(cmd, str(cmd))))

    def send(self, pkts: List[bytes], idle: bool = True):
        for b in pkts:
            self.lib.rtl_rx(ctypes.c_char_p(b), len(b))
            if idle:
                self.lib.rtl_idle()

    def stream(self, q8: np.ndarray, s_end: int, idle: bool):
        """Day-2 frames 0 .. s_end from a stream reset; with idle=False no update of any kind can run."""
        self.send([self.enc.control(PR.RTL_STREAM_RESET)], idle)
        self.streaming = True
        for i in range(0, min(s_end, len(q8)) - FPP + 1, FPP):
            b = self.enc.packet(PR.SAMPLES, q8[i:i + FPP].tobytes())
            self.fed = i + FPP
            self.lib.rtl_rx(ctypes.c_char_p(b), len(b))
            if idle:
                self.lib.rtl_idle()
        self.streaming = False


def enroll(board: Board, d1: Dict[str, object], clip: bool) -> Dict[str, object]:
    board.reset()
    board.send(DR.build_enrollment_packets(board.enc, d1['q8'], d1['p1'], d1['p2']))
    out = {'lock_w': (board.status.get(PR.RTL_EV_LOCK_W) or [None])[-1],
           'gate_thr_nV': (board.status.get(PR.RTL_EV_GATE_THR) or [None])[-1],
           'fit': board.status.get(PR.RTL_EV_FIT)}
    if clip:
        board.fp.clear()
        board.send(DR.build_clip_packets(board.enc, d1['q8'], d1['clip'][0], d1['clip'][1]))
        out['fingerprint_windows'] = len(board.fp)
        out['fingerprint_sha256'] = DR.fingerprint_digest(board.fp)
    return out


# ------------------------------------------------------------------------------------------------ live board rows
def live_board(mcu_csv: str, clock: Clock, chk: Checks):
    """<ID>_d2_mcu.csv -> live preds {sample_end: (...)} and commands [(sample_end, cmd)] in EMG frame numbers.
    The board's window counter is tied to EMG frames by its time: frame_end ~ clock(t_rx - E2E); the integer offset
    between counter and frame / STEP is taken per run of rows where it stays put (a bridge restart starts a new run)."""
    rows = [r for r in read_rows(mcu_csv) if r.get('kind') in ('pred', 'command') and r.get('window')]
    if not rows:
        return None, None, None
    w = np.array([int(r['window']) for r in rows], dtype=np.int64)
    est = np.array([clock.sample(float(r['unix_ms']) - E2E_MS) for r in rows]) / STEP
    d = np.round(est - w).astype(np.int64)
    off = np.empty_like(d)
    start = 0
    for i in range(1, len(d) + 1):
        if i == len(d) or abs(d[i] - d[i - 1]) > 2:
            off[start:i] = int(np.median(d[start:i]))
            start = i
    n_runs = int(np.sum(np.abs(np.diff(d)) > 2)) + 1
    frame_end = (w + off) * STEP
    resid_ms = np.abs(est * STEP - frame_end) / FS * 1000.0
    preds, cmds = {}, []
    for r, fe in zip(rows, frame_end):
        if r['kind'] == 'pred':
            cls = NAME2C.get(r['gesture'], int(r['gesture']) if r['gesture'].isdigit() else -1)
            gated = int(r.get('pushed') or 0)
            preds[int(fe)] = (REST if gated else cls, cls, int(r.get('accepted') or 0),
                              int(round(float(r.get('ratio') or 0) * 1000)), gated)
        else:
            cmds.append((int(fe), r.get('command', '')))
    info = {'pred_rows': len(preds), 'command_rows': len(cmds), 'counter_runs': n_runs,
            'placement_resid_ms_p95': round(float(np.percentile(resid_ms, 95)), 1)}
    lvl = 'PASS' if info['placement_resid_ms_p95'] < 50 and n_runs == 1 else 'WARN'
    chk(lvl, f'live rows placed on the EMG clock: {len(preds)} predictions, {len(cmds)} commands',
        f'window-counter runs {n_runs}, P95 placement residual {info["placement_resid_ms_p95"]} ms')
    return preds, cmds, info


# ------------------------------------------------------------------------------------------------------ scoring
def cue_windows(clock: Clock, on_ms: float, off_ms: float) -> List[int]:
    s0, s1 = clock.sample(on_ms + CUE_SKIP_MS), clock.sample(off_ms)
    first = int(np.ceil((s0 + WIN) / STEP)) * STEP
    return [fe for fe in range(first, int(s1) + 1, STEP)][:CUE_MAX_WIN]


def rest_span(clock: Clock, on_ms: float, off_ms: float) -> Tuple[float, float]:
    return clock.sample(on_ms + REST_SKIP_ON_MS), clock.sample(off_ms - REST_SKIP_OFF_MS)


def score_cues(preds: Dict[int, tuple], cues_w: List[Tuple[int, List[int]]]) -> Dict[str, object]:
    per_cue, by_cls = [], {c: [] for c in ACTIVE}
    for cls, wins in cues_w:
        got = [preds[fe][0] for fe in wins if fe in preds]
        acc = 100.0 * float(np.mean([g == cls for g in got])) if got else float('nan')
        per_cue.append({'cls': PR.GESTURES9[cls], 'windows': len(got), 'acc_pct': round(acc, 2)})
        if got:
            by_cls[cls].append(acc)
    cls_acc = {PR.GESTURES9[c]: round(float(np.mean(v)), 2) for c, v in by_cls.items() if v}
    bal = float(np.mean(list(cls_acc.values()))) if len(cls_acc) == len(ACTIVE) else float('nan')
    return {'act_bal_pct': round(bal, 2), 'per_class_pct': cls_acc, 'per_cue': per_cue,
            'missing_windows': sum(len(w) for _, w in cues_w) - sum(x['windows'] for x in per_cue)}


def count_fa(cmds: List[Tuple[int, str]], spans: List[Tuple[float, float]]) -> Tuple[int, float]:
    n = sum(1 for fe, c in cmds if c not in NOT_FA and any(s0 <= fe - WIN and fe <= s1 for s0, s1 in spans))
    minutes = sum(max(0.0, s1 - s0) for s0, s1 in spans) / FS / 60.0
    return n, minutes


def fa_block(cmds, spans_pre, spans_post) -> Dict[str, object]:
    out = {}
    for name, sp in (('pooled', spans_pre + spans_post), ('post', spans_post), ('pre', spans_pre)):
        n, m = count_fa(cmds, sp)
        out[name] = {'fa': n, 'rest_min': round(m, 3), 'fa_per_min': round(n / m, 3) if m > 0 else None,
                     'fa_per_1000s': round(n / m * 1000 / 60, 2) if m > 0 else None}
    return out


def dmav(q8: np.ndarray, s0: float, s1: float) -> np.ndarray:
    """per-channel mean |first difference| of ch1-4: EMG energy without the baseline / slow drift of the raw signal"""
    a, b = max(0, int(s0)), min(len(q8), int(s1))
    if b - a < 2:
        return np.full(4, np.nan)
    return np.mean(np.abs(np.diff(q8[a:b, :4].astype(np.float64), axis=0)), axis=0)


# ------------------------------------------------------------------------------------------------------------ main
def score(a) -> Tuple[Dict[str, object], Checks]:
    chk = Checks()
    win = a.win_dir or f'/mnt/d/r21_data/{a.id}'
    wsl = a.wsl_dir or os.path.join(REPO, 'data', a.id)
    dirs = [win, wsl]
    rec: Dict[str, object] = {'subject_id': a.id, 'valid': False,
                              'rules': {'cue_skip_ms': CUE_SKIP_MS, 'cue_max_windows': CUE_MAX_WIN,
                                        'rest_skip_on_ms': REST_SKIP_ON_MS, 'rest_skip_off_ms': REST_SKIP_OFF_MS,
                                        'e2e_ms': E2E_MS, 'static_build': ' '.join(FMA_FLAGS)}}
    d1_name = f'{a.id}_d1_{a.cond}'
    need = {'d1_emg': f'{d1_name}_emg.csv', 'd1_task': f'{d1_name}_task.csv', 'd2_emg': f'{a.id}_d2_emg.csv',
            'd2_mcu': f'{a.id}_d2_mcu.csv', 'pre': f'{a.id}_d2_pre_task.csv', 'post': f'{a.id}_d2_post_task.csv'}
    paths = {k: find(dirs, v) for k, v in need.items()}
    missing = [need[k] for k, p in paths.items() if not p]
    if missing:
        chk('FAIL', 'files missing', ', '.join(missing))
        return rec, chk
    for k in ('pre', 'post'):
        if not os.path.abspath(str(paths[k])).startswith(os.path.abspath(win) + os.sep):
            chk('WARN', f'{need[k]} is on the WSL side: its cue times use the WSL clock, the EMG the Windows clock',
                'run run_probe_cues.py on Windows (SOP 3.4 / 3.6); see the cue-energy check below')
    rec['files'] = paths

    # Day-1 model, rebuilt exactly like day2_reload
    print('     rebuilding the Day-1 model in the firmware C library (FMA build) ...', flush=True)
    d1_dir = os.path.dirname(paths['d1_emg'])
    d1 = DR.load_day1_enrollment_and_clip(d1_dir, d1_name)
    board = Board(build_lib())
    ref = enroll(board, d1, clip=True)
    rec['static_model'] = ref
    if ref['fit'] != [0]:
        chk('FAIL', f'Day-1 model did not fit in the C library: FIT {ref["fit"]}')
        return rec, chk
    ej = find(dirs, f'{a.id}_d1_enroll.json')
    if not ej:
        chk('FAIL', f'{a.id}_d1_enroll.json missing: cannot prove Static is the board\'s Day-1 model')
        return rec, chk
    live1 = json.load(open(ej, encoding='utf-8'))
    same = ref['lock_w'] == live1.get('live_lock_w') and ref['gate_thr_nV'] == live1.get('live_gate_thr_nV')
    chk('PASS' if same else 'FAIL', f'Static = board Day-1 model: lock_w {ref["lock_w"]} / {live1.get("live_lock_w")}, '
        f'gate {ref["gate_thr_nV"]} / {live1.get("live_gate_thr_nV")} nV')
    fp_same = ref['fingerprint_sha256'] == live1.get('live_fingerprint_sha256')
    chk('PASS' if fp_same else 'WARN', 'Day-1 fingerprint: FMA build vs board ' + ('identical' if fp_same else 'differ'),
        '' if fp_same else 'Tier-1 parity not shown; compare the window agreement below')
    if not same:
        return rec, chk

    # Day-2 EMG and events
    print(f'     reading {paths["d2_emg"]} ...', flush=True)
    t_ms, q8 = read_emg(paths['d2_emg'])
    clock = Clock(t_ms)
    rec['emg'] = {'frames': clock.n, 'minutes': round(clock.n / FS / 60, 2), 'rate_hz': round(clock.rate_hz, 3),
                  'batch_resid_ms_p99': round(clock.resid_p99_ms, 1)}
    chk('PASS' if abs(clock.rate_hz - FS) / FS < 0.002 else 'FAIL', f'Day-2 EMG {clock.n:,} frames at {clock.rate_hz:.2f} Hz')
    cues_pre, rest_pre = probe_events(paths['pre'])
    cues_post, rest_post = probe_events(paths['post'])
    for name, cues, rests, n_cue in (('Pre', cues_pre, rest_pre, 6), ('Post', cues_post, rest_post, 18)):
        ok = len(cues) == n_cue and rests and clock.t0 <= min(c[1] for c in cues) and max(r[1] for r in rests) <= clock.t1
        chk('PASS' if ok else 'FAIL', f'{name}-Probe: {len(cues)} active cues, {len(rests)} rest block(s) inside the EMG',
            '' if ok else f'expected {n_cue} cues inside {clock.t0:.0f}..{clock.t1:.0f} ms')
        if any(r[2] for r in rests):
            chk('WARN', f'{name}-Probe rest was aborted early: only the part before the abort is scored')
    if not (cues_post and rest_post and rest_pre):
        return rec, chk
    sp_pre = [rest_span(clock, r[0], r[1]) for r in rest_pre]
    sp_post = [rest_span(clock, r[0], r[1]) for r in rest_post]
    cw_post = [(c, cue_windows(clock, on, off)) for c, on, off in cues_post]
    cw_pre = [(c, cue_windows(clock, on, off)) for c, on, off in cues_pre]

    rest_e = np.maximum(np.median([dmav(q8, s0, s1) for s0, s1 in sp_pre + sp_post], axis=0), 1e-9)
    cue_ratio = [float(np.max(dmav(q8, w[0] - WIN, w[-1]) / rest_e)) for _, w in cw_pre + cw_post if w]
    r_med = float(np.median(cue_ratio)) if cue_ratio else 0.0
    rec['cue_energy_ratio_median'] = round(r_med, 2)
    chk('PASS' if r_med >= 2.0 else 'WARN', f'EMG in the cues is {r_med:.1f} x the rest (strongest channel, median over cues)',
        '' if r_med >= 2.0 else 'cue times may not line up with the EMG (clock offset?) or the gestures were faint')

    # Coupled = live board
    live_p, live_c, info = live_board(paths['d2_mcu'], clock, chk)
    if not live_p:
        chk('FAIL', 'no live predictions in the Day-2 MCU CSV (needs report 3, which day2_reload sets)')
        return rec, chk
    rec['live'] = info
    last_ms = max([r[1] for r in rest_pre + rest_post] + [c[2] for c in cues_pre + cues_post])
    end_frame = int(min(clock.n, clock.sample(last_ms) + STEP))

    # Static = frozen Day-1 model on the same EMG
    print('     Static: streaming the Day-2 EMG through the frozen Day-1 model ...', flush=True)
    enroll(board, d1, clip=False)
    board.stream(q8, end_frame, idle=False)
    st_p, st_c = dict(board.preds), list(board.cmds)

    # Pre-Probe parity: the C library run like the board (idle on, no labels exist before the Pre-Probe ends)
    pre_end = int(min(clock.n, clock.sample(max([r[1] for r in rest_pre] + [c[2] for c in cues_pre])) + STEP))
    print('     parity: the board-like run up to the end of the Pre-Probe ...', flush=True)
    enroll(board, d1, clip=False)
    board.stream(q8, pre_end, idle=True)
    pre_frames = [fe for _, w in cw_pre for fe in w] + [fe for s0, s1 in sp_pre for fe in range(
        int(np.ceil((s0 + WIN) / STEP)) * STEP, int(s1) + 1, STEP)]
    both = [fe for fe in pre_frames if fe in live_p and fe in board.preds]
    agree = 100.0 * float(np.mean([live_p[fe][1] == board.preds[fe][1] and live_p[fe][4] == board.preds[fe][4]
                                   for fe in both])) if both else float('nan')
    rec['pre_probe_parity'] = {'windows': len(both), 'class_agreement_pct': round(agree, 3)}
    chk('PASS' if agree >= 99.9 else 'WARN', f'Pre-Probe live board vs board-like C run: {agree:.2f} % of {len(both)} windows',
        '' if agree >= 99.9 else 'below Tier 1 (99.9 %): placement, FMA or firmware difference; check before trusting T1')

    # T1
    st_cue, cp_cue = score_cues(st_p, cw_post), score_cues(live_p, cw_post)
    st_fa, cp_fa = fa_block(st_c, sp_pre, sp_post), fa_block(live_c, sp_pre, sp_post)
    for name, s in (('Static', st_cue), ('Coupled', cp_cue)):
        if s['missing_windows']:
            chk('WARN', f'{name}: {s["missing_windows"]} Post-Probe cue windows without a prediction')
    rec['t1'] = {
        'static': {'post_probe': st_cue, 'fa': st_fa},
        'coupled': {'post_probe': cp_cue, 'fa': cp_fa},
        'delta_act_bal_pp': round(cp_cue['act_bal_pct'] - st_cue['act_bal_pct'], 2),
        'pre_probe_act_bal_pct': {'static': score_cues(st_p, cw_pre)['act_bal_pct'],
                                  'coupled': score_cues(live_p, cw_pre)['act_bal_pct']},
    }
    g3 = {'subject_id': a.id, 'static_ba_pp': st_cue['act_bal_pct'], 'coupled_ba_pp': cp_cue['act_bal_pct'],
          'pure_rest_min': st_fa['pooled']['rest_min'], 'fa_static_count': st_fa['pooled']['fa'],
          'fa_coupled_count': cp_fa['pooled']['fa']}
    mp = find(dirs, f'{a.id}_d2_manifest.json')
    if mp:
        d = (json.load(open(mp, encoding='utf-8')).get('conf_sm_diagnostics') or {})
        g3.update({'confirmed_segments': d.get('confirmed_segments_mcu', 0),
                   'rejected_segments': sum((d.get('rejected_counts') or {}).values()),
                   'confirmed_windows_total': sum((d.get('confirmed_windows_mcu') or {}).values())})
    else:
        chk('WARN', f'{a.id}_d2_manifest.json not found: confirmed / rejected counts left out')
    rec['gate3_record'] = g3
    rec['valid'] = chk.n('FAIL') == 0
    return rec, chk


def main():
    ap = argparse.ArgumentParser(description='PREREG_GATE3 T1 scoring of one subject (Static vs Coupled)')
    ap.add_argument('--id', required=True)
    ap.add_argument('--cond', default='S', help='Day-1 enrollment condition letter (S, or T after a re-record)')
    ap.add_argument('--win-dir', default=None, help='Windows folder, default /mnt/d/r21_data/<ID>')
    ap.add_argument('--wsl-dir', default=None, help='WSL folder, default data/<ID>')
    ap.add_argument('--out', default=None, help='default <wsl-dir>/<ID>_t1_score.json')
    a = ap.parse_args()
    print(f'=== R21 T1 scoring  id={a.id}', flush=True)
    rec, chk = score(a)
    rec['checks'] = chk.items
    out = a.out or os.path.join(a.wsl_dir or os.path.join(REPO, 'data', a.id), f'{a.id}_t1_score.json')
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    with open(out, 'w', encoding='utf-8') as f:
        json.dump(rec, f, indent=1, ensure_ascii=False)
    t1 = rec.get('t1')
    if t1:
        s, c = t1['static'], t1['coupled']
        print(f'\n  Post-Probe ActBal   Static {s["post_probe"]["act_bal_pct"]:6.2f} %   Coupled {c["post_probe"]["act_bal_pct"]:6.2f} %'
              f'   delta {t1["delta_act_bal_pp"]:+.2f} pp')
        for k in ('pooled', 'post', 'pre'):
            print(f'  FA/min {k:<7}      Static {s["fa"][k]["fa_per_min"]!s:>6} ({s["fa"][k]["fa"]})   '
                  f'Coupled {c["fa"][k]["fa_per_min"]!s:>6} ({c["fa"][k]["fa"]})   over {s["fa"][k]["rest_min"]} min')
    print(f'=== {"VALID" if rec["valid"] else "NOT VALID"}: {chk.n("FAIL")} FAIL, {chk.n("WARN")} WARN -> {out}', flush=True)
    return 0 if rec['valid'] else 1


if __name__ == '__main__':
    sys.exit(main())
