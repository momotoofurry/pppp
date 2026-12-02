#!/usr/bin/env python3
"""PC bit-exact verification of the next-gen 4ch+R16+R20 firmware (preset s7_4ch_r20:
-DFE_CH=4 -DFE_LOG_AMP=1 -DFE_RIEMANN=1 -DLD_DIM=50 -DRTL_HIST=600 -DRTL_LABEL_MAX=810 -DLD_CLASSES=9 -DDC_CLASSES=9)
against Python reference on T00_d1_S and T00_d2_S.

Usage (container): python src/check_rt_s7_r20.py --dir /sd/T00 --days T00_d1_S T00_d2_S
"""
import argparse
import ctypes
import os
import struct
import subprocess
import sys

import numpy as np
from scipy.linalg import eigh
from scipy.signal import butter, sosfilt
from sklearn.covariance import oas

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'pc'))
import check_rt_lda as R  # noqa: E402
import pandas as pd
import protocol as PR  # noqa: E402
import riemann_r20 as R20  # noqa: E402
import selftest_analysis as SA  # noqa: E402
import selftest9_analysis as S9  # noqa: E402

CL = S9.SETS['S7']
MASK = sum(1 << c for c in CL)
REST = S9.REST
K, K_REST = 5, 2
LSB = np.float32(2.5e-7)
FLAGS = ['-DFE_CH=4', '-DFE_LOG_AMP=1', '-DFE_RIEMANN=1', '-DLD_DIM=50',
         '-DRTL_HIST=600', '-DRTL_LABEL_MAX=810', '-DLD_CLASSES=9', '-DDC_CLASSES=9']


def build_lib():
    out = '/tmp/librtl_s7_4ch_r20.so'
    srcs = [os.path.join(R.CSRC, f) for f in ('decision.c', 'features.c', 'ldacal.c', 'protocol.c', 'riemann4.c', 'rt_lda.c')]
    subprocess.run(['gcc', '-O2', '-std=c99', '-Wall', '-Wextra', '-fPIC', '-shared', '-o', out] + FLAGS + srcs + ['-lm'], check=True)
    lib = ctypes.CDLL(out)
    lib.rtl_init.argtypes = [ctypes.POINTER(R.Config)]
    lib.rtl_rx.argtypes = [ctypes.c_char_p, ctypes.c_uint32]
    lib.rtl_idle.restype = None
    lib.fe_static_bytes.restype = ctypes.c_uint
    lib.ld_static_bytes.restype = ctypes.c_uint
    lib.rtl_static_bytes.restype = ctypes.c_uint
    lib.r4_mean.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p]
    lib.r4_tangent.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
    return lib



def spans(root, name, t0, nw):
    task = pd.read_csv(os.path.join(S9.day_folder(root, name), f'{name}_task.csv'), dtype=str, keep_default_na=False)
    task['t'] = task.unix_ms.astype(float)
    cues, rests, on, last_off = [], [], {}, None
    for r in task.itertuples():
        if r.segment == 'labelled' and r.event == 'cue_on':
            on[('c', r.step)] = r
            if last_off is not None:
                rests.append(SA.inside(t0, nw, last_off + 500, r.t))
                last_off = None
        elif r.segment == 'labelled' and r.event == 'cue_off' and ('c', r.step) in on:
            a = on.pop(('c', r.step))
            g = S9.G[r.target]
            if g == REST:
                rests.append(SA.inside(t0, nw, a.t + 500, r.t))
            elif g in CL:
                cues.append((SA.inside(t0, nw, a.t, r.t + 500), g, a.t))
                last_off = r.t
        elif r.event == 'seg_end':
            last_off = None
        elif r.segment == 'task' and r.event == 'rest_on':
            on[('r', r.step)] = r
        elif r.segment == 'task' and r.event == 'rest_off' and ('r', r.step) in on:
            a = on.pop(('r', r.step))
            rests.append(SA.inside(t0, nw, a.t + 500, r.t))
    return cues, [w for w in rests if len(w)]

def check_day(lib, root, name):
    day = S9.load_day(root, name, 4.0, frozenset(CL))
    folder = S9.day_folder(root, name)
    X8, t0, _ = SA.load_emg(os.path.join(folder, f'{name}_emg.csv'))
    q16_raw = np.clip(np.round(X8.astype(np.float64) / 2.5e-7), -32768, 32767).astype(np.int16)
    n_smp = len(q16_raw)

    # Drive C real-time loop
    dec = PR.Decoder()
    preds_c, cmds_c, status_c = {}, [], []

    def tx(ptr, n):
        for t, _, p in dec.feed(ctypes.string_at(ptr, n)):
            if t == PR.PRED:
                w, _, cls, acc, mg, gt = struct.unpack('<IIBBHB', p[:13])
                preds_c[w - 1] = (cls, gt)
            elif t == PR.COMMAND:
                w, _, cmd, cls, _ = struct.unpack('<IIBBH', p[:12])
                if cmd != 0:
                    cmds_c.append((w - 1, cls))
            else:
                status_c.append(struct.unpack('<B3xi', p[:8]))

    txcb = R.TX(tx)
    cfg = R.Config(txcb, R.NOW(0), 0, 0, 0, K)
    lib.rtl_init(ctypes.byref(cfg))
    enc = PR.Encoder()

    def send(b):
        lib.rtl_rx(ctypes.c_char_p(b), len(b))

    send(R.ctl(enc, 14, bytes([MASK & 0xFF, MASK >> 8]))
         + R.ctl(enc, 13, bytes([50, 0, 2]))
         + R.ctl(enc, R.SET_REJECT, bytes([0, 0, 0, 0, K, K_REST]))
         + R.ctl(enc, R.SET_REPORT, bytes([3]))
         + R.ctl(enc, PR.STREAM_RESET))

    # Build contiguous cued runs (keep only unique sorted rows so repeated cal passes don't overlap)
    rows, lab = day['cal_rows'], day['cal_lab']
    order = np.argsort(rows, kind='stable')
    rows, lab = rows[order], lab[order]
    # Deduplicate overlapping windows if any
    uniq = np.concatenate([[True], rows[1:] != rows[:-1]])
    rows, lab = rows[uniq], lab[uniq]
    runs, s = [], 0
    for i in range(1, len(rows) + 1):
        if i == len(rows) or rows[i] != rows[i - 1] + 1 or lab[i] != lab[i - 1]:
            runs.append((rows[s], rows[i - 1], lab[s]))
            s = i
    FPP = PR.FRAMES_PER_PACKET
    n_pk = len(q16_raw) // FPP
    before = {(a * SA.STEP + SA.WIN) // FPP - 1: g for a, _, g in runs}
    after = {(b * SA.STEP + SA.WIN) // FPP - 1 for _, b, _ in runs}
    fit_pk = max(after)
    for k in range(n_pk):
        if k in before:
            send(R.ctl(enc, R.LABEL_START, bytes([before[k]])))
        send(enc.samples(q16_raw[k * FPP:(k + 1) * FPP]))
        if k in after:
            send(R.ctl(enc, R.LABEL_END))
        if k == fit_pk:
            send(R.ctl(enc, R.FIT))
            lib.rtl_idle()

    fit_res = [v for ev, v in status_c if ev == 1]
    thr_c = [v for ev, v in status_c if ev == 20]

    # Python reference on exact same int16 quantized 4-ch signal
    X_f = sosfilt(R20.SOS, (q16_raw[:, :4].astype(np.float32) * LSB).T.astype(np.float64), axis=1)
    nw = (n_smp - 400) // 200 + 1
    F40, covs = R20.extract_4ch(X_f, nw)

    # Check r4_mean & r4_tangent precision against scipy
    cal_mask = np.isin(lab, CL)
    cal_r, cal_y = rows[cal_mask], lab[cal_mask]
    R_py = R20.riemann_mean(covs[cal_r])
    Ri_py = R20.sym_inv_sqrt(R_py)
    covs_u = np.ascontiguousarray(covs[:, R20.UPPER_I, R20.UPPER_J], dtype=np.float32)
    ref_c = np.zeros(16, dtype=np.float32)
    cal_u = np.ascontiguousarray(covs_u[cal_r], dtype=np.float32)
    lib.r4_mean(cal_u.ctypes.data, len(cal_u), ref_c.ctypes.data)
    ref_err = float(np.max(np.abs(ref_c.reshape(4, 4) - Ri_py)))

    TS_py = R20.tangent_feats(covs, R_py)
    F_log = F40.copy()
    for sl in (slice(0, 4), slice(4, 8), slice(16, 20)):
        F_log[:, sl] = np.log(np.maximum(F_log[:, sl], 1e-12))
    F50 = np.hstack([F_log, TS_py])
    mu = F50[cal_r].mean(axis=0)
    sd = F50[cal_r].std(axis=0)
    inv_sd = np.where(sd > 0, 1.0 / sd, 0.0).astype(np.float32)
    mu32 = mu.astype(np.float32)
    X_cal_q = np.clip(np.rint((F50[cal_r] - mu32) * inv_sd * 1024.0), -32768, 32767).astype(np.int16)
    W_ref, b_ref = R20.fit_oas_lda(X_cal_q.astype(np.float64) / 1024.0, cal_y)

    # Raw MAV sum activity gate (mode 2)
    act = F40[:, 16:20].sum(axis=1).astype(np.float32)
    v = np.sort(act[cal_r[cal_y != REST]])
    m = len(v)
    thr_py = v[m // 2] if m & 1 else np.float32(0.5) * (v[m // 2 - 1] + v[m // 2])
    thr_py_nv = int(float(thr_py) * 1e9 + 0.5)

    run_w = np.array(sorted(preds_c.keys()))
    X_run_q = np.clip(np.rint((F50[run_w] - mu32) * inv_sd * 1024.0), -32768, 32767).astype(np.int16)
    X_run_f = X_run_q.astype(np.float64) / 1024.0
    scores = X_run_f @ W_ref.T + b_ref[None, :]
    pred_py = np.array([CL[i] for i in scores.argmax(axis=1)])
    gated_py = (act[run_w] < np.float32(0.5) * thr_py).astype(int)
    pred_py = np.where(gated_py == 1, REST, pred_py)

    pred_c = np.array([preds_c[i][0] for i in run_w])
    gated_c = np.array([preds_c[i][1] for i in run_w])
    cls_agree = 100.0 * np.mean(pred_c == pred_py)
    gate_agree = 100.0 * np.mean(gated_c == gated_py)

    # Probe commands & rest false commands on C output
    cues, rests = spans(root, name, t0, nw)
    fit_after = int(rows.max())
    probe_cues = [c for c in cues if c[0][0] > fit_after]
    right = wrong = none = 0
    for w_arr, g, _ in probe_cues:
        ws = set(w_arr.tolist())
        hit = [cls for wi, cls in cmds_c if wi in ws]
        if not hit:
            none += 1
        elif hit[0] == g:
            right += 1
        else:
            wrong += 1
    rest_w = set(np.concatenate([r for r in rests if r[0] > fit_after]).tolist())
    rest_cmds = sum(1 for wi, cls in cmds_c if wi in rest_w)
    rest_min = len(rest_w) * 0.1 / 60.0

    print(f'== {name} (s7_4ch_r20, 50-D) ==')
    print(f'  fit={fit_res}  r4_mean max_err={ref_err:.2e}  gate_thr C={thr_c} nV vs Py={thr_py_nv} nV')
    print(f'  run windows {len(run_w)}: class agree {cls_agree:.3f} %, gate agree {gate_agree:.3f} %')
    print(f'  C probe cmds: right {right}/{len(probe_cues)} ({100*right/len(probe_cues):.1f}%), '
          f'wrong {wrong}, none {none} | rest {rest_cmds}/{rest_min:.2f}m = {rest_cmds/rest_min:.2f}/min')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--dir', default='/sd/T00')
    ap.add_argument('--days', nargs='+', default=['T00_d1_S', 'T00_d2_S'])
    a = ap.parse_args()
    lib = build_lib()
    fe_b, ld_b, rtl_b = lib.fe_static_bytes(), lib.ld_static_bytes(), lib.rtl_static_bytes()
    print(f's7_4ch_r20 static RAM: fe={fe_b/1024:.2f} KB, ld={ld_b/1024:.2f} KB, rtl={rtl_b/1024:.2f} KB, '
          f'sum={(fe_b+ld_b+rtl_b)/1024:.2f} KB')
    for d in a.days:
        check_day(lib, a.dir, d)


if __name__ == '__main__':
    main()
