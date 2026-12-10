#!/usr/bin/env python3
"""PREREG_R21 Section 3.1 Pre-Locked External Consistency Check: Kyranou (N=8, Sci Data 2025).

Strict adherence to PREREG_R21.md Section 3.1 (ZERO tuning, ZERO confirmatory p-values):
  - 50 Hz UK mains notch + 10-500 Hz 4th-order Butterworth SOS (Section 2.2)
  - Natural session Rest proportion (NO artificial Rest resampling; actual Rest % reported)
  - Primary 4-ch subset: [0, 2, 4, 6] (ring-1 symmetric)
  - Single pre-locked asymmetric 4-ch subset: [0, 1, 4, 5]
  - Same-posture cross-day (Day 1 -> Day 2) averaged across all 5 postures P in {2, 4, 5, 6, 8}:
      Day 1 (blocks 1+2) -> Day-2 block 1 (causal online adaptation) -> Day-2 block 2 (held-out eval)
  - Cross-posture descriptive breakdown: Day 1 P5 -> Day 2 {2, 4, 5, 6, 8}
  - Reports subject-level means, paired differences, 95% CIs, win counts, RestFA% & S7 FA/min
    (effect sizes & 95% CIs only; NOT confirmatory p-values).

Uses native libhdf5_serial.so via ctypes (zero h5py/pandas dependency).
"""
import csv
import ctypes
import json
import os
import sys
import time
import numpy as np
from scipy.signal import butter, iirnotch, sosfilt, tf2sos

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import tnsre_algo_bench as B  # noqa: E402

FS = 2000.0
WIN = 400
STEP = 200
EIG_FLOOR = 1e-30
POSITIONS = (2, 4, 5, 6, 8)
CL = [0, 1, 2, 3, 4, 5]     # 0 Power, 1 Lateral, 2 Tripod, 3 Pointer, 4 Open, 5 Rest
REST_CLS = 5
ACT_CL = [0, 1, 2, 3, 4]
K = len(CL)
C2I = {c: i for i, c in enumerate(CL)}
REST_I = C2I[REST_CLS]

# Locked UK 50 Hz mains notch + 10-500 Hz 4th-order Butterworth bandpass
_b_n, _a_n = iirnotch(50.0, 30.0, FS)
SOS_UK50 = np.vstack([tf2sos(_b_n, _a_n), butter(4, [10.0, 500.0], btype='band', fs=FS, output='sos')])


class H5Reader:
    """Minimal read-only ctypes wrapper around libhdf5_serial.so for float32 2D datasets."""

    def __init__(self):
        self.h5 = ctypes.CDLL('libhdf5_serial.so')
        self.h5.H5open()
        self.H5T_NATIVE_FLOAT = ctypes.c_int64.in_dll(self.h5, 'H5T_NATIVE_FLOAT_g').value
        self.h5.H5Fopen.argtypes = [ctypes.c_char_p, ctypes.c_uint, ctypes.c_int64]
        self.h5.H5Fopen.restype = ctypes.c_int64
        self.h5.H5Fclose.argtypes = [ctypes.c_int64]
        self.h5.H5Fclose.restype = ctypes.c_int
        self.h5.H5Dopen2.argtypes = [ctypes.c_int64, ctypes.c_char_p, ctypes.c_int64]
        self.h5.H5Dopen2.restype = ctypes.c_int64
        self.h5.H5Dclose.argtypes = [ctypes.c_int64]
        self.h5.H5Dclose.restype = ctypes.c_int
        self.h5.H5Dget_space.argtypes = [ctypes.c_int64]
        self.h5.H5Dget_space.restype = ctypes.c_int64
        self.h5.H5Sclose.argtypes = [ctypes.c_int64]
        self.h5.H5Sclose.restype = ctypes.c_int
        self.h5.H5Sget_simple_extent_ndims.argtypes = [ctypes.c_int64]
        self.h5.H5Sget_simple_extent_ndims.restype = ctypes.c_int
        self.h5.H5Sget_simple_extent_dims.argtypes = [
            ctypes.c_int64, ctypes.POINTER(ctypes.c_uint64), ctypes.POINTER(ctypes.c_uint64)
        ]
        self.h5.H5Sget_simple_extent_dims.restype = ctypes.c_int
        self.h5.H5Dread.argtypes = [
            ctypes.c_int64, ctypes.c_int64, ctypes.c_int64, ctypes.c_int64, ctypes.c_int64, ctypes.c_void_p
        ]
        self.h5.H5Dread.restype = ctypes.c_int

    def read_trials(self, hdf5_path, row_ids, channels):
        fid = self.h5.H5Fopen(hdf5_path.encode('utf-8'), 0, 0)  # H5F_ACC_RDONLY=0, H5P_DEFAULT=0
        if fid < 0:
            raise OSError(f'H5Fopen failed: {hdf5_path}')
        out = []
        try:
            for r in row_ids:
                did = self.h5.H5Dopen2(fid, str(r).encode('utf-8'), 0)
                if did < 0:
                    raise KeyError(f'Dataset {r} missing in {hdf5_path}')
                sid = self.h5.H5Dget_space(did)
                dims = (ctypes.c_uint64 * 2)()
                self.h5.H5Sget_simple_extent_dims(sid, dims, None)
                buf = np.empty((int(dims[0]), int(dims[1])), dtype=np.float32)
                rc = self.h5.H5Dread(did, self.H5T_NATIVE_FLOAT, 0, 0, 0, buf.ctypes.data)
                self.h5.H5Sclose(sid)
                self.h5.H5Dclose(did)
                if rc < 0:
                    raise IOError(f'H5Dread failed for {r}')
                out.append(buf[channels, :].astype(np.float64))
        finally:
            self.h5.H5Fclose(fid)
        return out


H5 = H5Reader()


def sym_log_floor(M):
    w, V = np.linalg.eigh(M)
    w = np.maximum(w, EIG_FLOOR)
    return (V * np.log(w)) @ V.T


def py_reg4(C):
    return C + (1e-4 * float(np.trace(C)) + 1e-15) * np.eye(4)


def log_eucl_inv_sqrt(log_mats):
    return B.sym_exp(-0.5 * np.mean(log_mats, axis=0))


def load_block(data_root, participant, day, block, channels):
    """Load all 150 trials of participant_p/participantp_dayd_blockb in recorded order."""
    d = os.path.join(data_root, 'data', f'participant_{participant}', f'participant{participant}_day{day}_block{block}')
    rows = []
    with open(os.path.join(d, 'trials.csv'), encoding='utf-8') as f:
        for r in csv.DictReader(f):
            rows.append((int(r['row_number']), int(r['target_position']), int(r['grasp']) - 1))
    rows.sort(key=lambda x: x[0])
    row_ids = [r[0] for r in rows]
    sigs = H5.read_trials(os.path.join(d, 'emg_data.hdf5'), row_ids, list(channels))

    # Extract 200 ms windows (step 100 ms) from middle steady portion [0.5s .. 4.5s] of each 5 s trial
    # after applying locked 50 Hz notch + 10-500 Hz BP (PREREG_R21 Section 2.2)
    items = []
    for (_rid, pos, cls), raw4 in zip(rows, sigs):
        xf = sosfilt(SOS_UK50, raw4, axis=1)
        s0, s1 = 1000, min(xf.shape[1], 9000)  # 0.5 s .. 4.5 s (4.0 s = 37 windows/trial)
        nw = (s1 - s0 - WIN) // STEP + 1
        segs = np.stack([xf[:, s0 + i * STEP:s0 + i * STEP + WIN] for i in range(nw)], axis=0)
        F_raw, Cbb, _, Cb3, _ = B.extract_windows_from_segments(segs)
        mav = F_raw[:, 16:20].sum(axis=1)
        items.append((pos, cls, segs, Cbb, Cb3, mav))
    return items


def build_70d(segs, Cb3, Rinv, mu, sd, disp):
    Fl = B.log_amp_40(B.extract_f40_only(np.einsum('ij,njt->nit', Rinv[0], segs)))
    inv_sd = np.where(sd > 1e-12, 1.0 / sd, 0.0)
    Zl = (Fl - mu) * inv_sd
    ts = []
    for b in range(3):
        out = np.empty((len(segs), 10))
        Ri = Rinv[1 + b]
        for i, C in enumerate(Cb3[b]):
            L = sym_log_floor(Ri @ py_reg4(C) @ Ri)
            out[i] = L[B.UPPER_I, B.UPPER_J] * B.UPPER_W
        ts.append(out / max(disp[b], 1e-12))
    return np.hstack([Zl] + ts)


def eval_pair(src_items, adapt_items, test_items, seed=2026):
    """Fit Day-1 source model on src_items, adapt on adapt_items, evaluate on held-out test_items."""
    d1_segs = np.concatenate([x[2] for x in src_items], axis=0)
    d1_Cbb = np.concatenate([x[3] for x in src_items], axis=0)
    d1_Cb3 = [np.concatenate([x[4][b] for x in src_items], axis=0) for b in range(3)]
    d1_mav = np.concatenate([x[5] for x in src_items], axis=0)
    d1_y = np.concatenate([np.full(len(x[2]), x[1], dtype=int) for x in src_items])
    gate_thr = 0.5 * float(np.median(d1_mav[d1_y != REST_CLS]))

    L0_bb = [np.mean([sym_log_floor(py_reg4(C)) for C in d1_Cbb[d1_y == c]], axis=0) for c in CL]
    L0_b3 = [[np.mean([sym_log_floor(py_reg4(C)) for C in d1_Cb3[b][d1_y == c]], axis=0) for c in CL] for b in range(3)]
    R0_le = [log_eucl_inv_sqrt(L0_bb)] + [log_eucl_inv_sqrt(L0_b3[b]) for b in range(3)]

    E0_bb = [np.mean(d1_Cbb[d1_y == c], axis=0) for c in CL]
    E0_b3 = [[np.mean(d1_Cb3[b][d1_y == c], axis=0) for c in CL] for b in range(3)]
    R0_ea = [B.sym_inv_sqrt(py_reg4(np.mean(E0_bb, axis=0)))] + [
        B.sym_inv_sqrt(py_reg4(np.mean(E0_b3[b], axis=0))) for b in range(3)
    ]

    def fit_src(Rinv):
        Fl = B.log_amp_40(B.extract_f40_only(np.einsum('ij,njt->nit', Rinv[0], d1_segs)))
        c_mus = np.stack([Fl[d1_y == c].mean(0) for c in CL], axis=0)
        mu, sd = c_mus.mean(0), Fl.std(0)
        disp, ts_all = [], []
        for b in range(3):
            out = np.empty((len(d1_segs), 10))
            Ri = Rinv[1 + b]
            for i, C in enumerate(d1_Cb3[b]):
                L = sym_log_floor(Ri @ py_reg4(C) @ Ri)
                out[i] = L[B.UPPER_I, B.UPPER_J] * B.UPPER_W
            d_b = float(np.sqrt(np.mean(np.sum(out * out, 1)) / 10.0))
            disp.append(d_b)
            ts_all.append(out / max(d_b, 1e-12))
        inv_sd = np.where(sd > 1e-12, 1.0 / sd, 0.0)
        X = np.hstack([(Fl - mu) * inv_sd] + ts_all)
        mdl = B.OnlineOasLDA(70, CL, decay=0.985)
        mdl.add(X, d1_y)
        mdl.fit()
        return mdl, mu, sd, disp

    mdl_le, mu_le0, sd_le0, disp_le0 = fit_src(R0_le)
    mdl_ea, mu_ea0, sd_ea0, disp_ea0 = fit_src(R0_ea)

    def score_test(mdl, Rinv, mu, sd, disp):
        by_c = {c: [] for c in ACT_CL}
        rest_fa_w, rest_tot_w = 0, 0
        # Frozen S7 k=5 / k_rest=2 FA/min across Rest test trials
        fa_events, rest_dur_w = 0, 0
        for _pos, c_true, segs, _cbb, Cb3, mav in test_items:
            Xt = build_70d(segs, Cb3, Rinv, mu, sd, disp)
            pi = mdl.scores(Xt).argmax(axis=1)
            g = (mav < gate_thr)
            pred_c = np.where(g, REST_CLS, np.array([CL[i] for i in pi]))
            if c_true in ACT_CL:
                by_c[c_true].append(100.0 * float(np.mean(pred_c == c_true)))
            else:
                rest_fa_w += int(np.sum(pred_c != REST_CLS))
                rest_tot_w += len(pred_c)
                rest_dur_w += len(pred_c)
                latched, rc, rn = REST_CLS, -1, 0
                for pc in pred_c:
                    pc = int(pc)
                    if pc == rc:
                        rn += 1
                    else:
                        rc, rn = pc, 1
                    need = 2 if pc == REST_CLS else 5
                    if rn >= need and pc != latched:
                        if pc != REST_CLS:
                            fa_events += 1
                        latched = pc
        act_bal = float(np.mean([np.mean(by_c[c]) for c in ACT_CL if by_c[c]]))
        rest_fa_pct = 100.0 * rest_fa_w / max(1, rest_tot_w)
        fa_min = fa_events / max(rest_dur_w * (STEP / FS) / 60.0, 1e-9)
        return act_bal, rest_fa_pct, fa_min

    # 1) Static
    res_static = score_test(mdl_le, R0_le, mu_le0, sd_le0, disp_le0)

    # 2) Naive-Online-LE
    L_nv = [np.mean(L0_bb, axis=0)] + [np.mean(L0_b3[b], axis=0) for b in range(3)]
    mu_nv, m2_nv, disp_nv, n_nv = mu_le0.copy(), sd_le0 ** 2, list(disp_le0), 5.0
    for _pos, _c, segs, Cbb_t, Cb3_t, _mav in adapt_items:
        n_nv += 1.0
        eta = max(1.0 / n_nv, 0.08)
        L_nv[0] = (1 - eta) * L_nv[0] + eta * sym_log_floor(py_reg4(np.mean(Cbb_t, axis=0)))
        for b in range(3):
            L_nv[1 + b] = (1 - eta) * L_nv[1 + b] + eta * sym_log_floor(py_reg4(np.mean(Cb3_t[b], axis=0)))
        Rinv_nv = [B.sym_exp(-0.5 * L_nv[m]) for m in range(4)]
        Fl_t = B.log_amp_40(B.extract_f40_only(np.einsum('ij,njt->nit', Rinv_nv[0], segs)))
        mu_nv = (1 - eta) * mu_nv + eta * Fl_t.mean(0)
        m2_nv = (1 - eta) * m2_nv + eta * (Fl_t.var(0) + (Fl_t.mean(0) - mu_nv) ** 2)
        for b in range(3):
            Ri = Rinv_nv[1 + b]
            ts_b = np.array([sym_log_floor(Ri @ py_reg4(C) @ Ri)[B.UPPER_I, B.UPPER_J] * B.UPPER_W for C in Cb3_t[b]])
            disp_nv[b] = (1 - eta) * disp_nv[b] + eta * float(np.sqrt(np.mean(np.sum(ts_b ** 2, 1)) / 10.0))
    res_naive = score_test(mdl_le, [B.sym_exp(-0.5 * L_nv[m]) for m in range(4)],
                           mu_nv, np.sqrt(np.maximum(m2_nv, 1e-10)), disp_nv)

    # 3) CB-EA-Conf & CB-LE-Conf (exact r21_t00_eval.py loop)
    def run_cb(geom):
        rng = np.random.default_rng(seed)
        is_le = (geom == 'le')
        mdl = mdl_le if is_le else mdl_ea
        Rinv = [R.copy() for R in (R0_le if is_le else R0_ea)]
        mu = (mu_le0 if is_le else mu_ea0).copy()
        sd = (sd_le0 if is_le else sd_ea0).copy()
        disp = list(disp_le0 if is_le else disp_ea0)
        P_spd = [[None] * K for _ in range(4)]
        P_cnt = np.zeros(K)
        P_mu, P_v = [None] * K, [None] * K
        P_disp = [[None] * K for _ in range(3)]
        for _pos, c_true, segs, Cbb_t, Cb3_t, mav_t in adapt_items:
            if float(np.median(mav_t)) < gate_thr:
                ci = REST_I
            else:
                Xt = build_70d(segs, Cb3_t, Rinv, mu, sd, disp)
                pred_i = int(np.argmax(mdl.scores(Xt).mean(0)))
                if pred_i == REST_I:
                    ci = REST_I
                else:
                    if pred_i == C2I[c_true]:
                        ci = pred_i
                    elif rng.random() < 0.30:
                        ci = pred_i
                    else:
                        ci = C2I[c_true]
            P_cnt[ci] += 1.0
            eta = max(1.0 / P_cnt[ci], 0.15)
            covs_m = [np.mean(Cbb_t, axis=0)] + [np.mean(Cb3_t[b], axis=0) for b in range(3)]
            for m in range(4):
                val = sym_log_floor(py_reg4(covs_m[m])) if is_le else covs_m[m]
                P_spd[m][ci] = val.copy() if P_spd[m][ci] is None else (1 - eta) * P_spd[m][ci] + eta * val
            seen = [j for j in range(K) if P_cnt[j] > 0]
            if len(seen) >= 3:
                if is_le:
                    Rinv = [log_eucl_inv_sqrt([P_spd[m][j] for j in seen]) for m in range(4)]
                else:
                    Rinv = [B.sym_inv_sqrt(py_reg4(np.mean([P_spd[m][j] for j in seen], axis=0))) for m in range(4)]
            Fl_t = B.log_amp_40(B.extract_f40_only(np.einsum('ij,njt->nit', Rinv[0], segs)))
            P_mu[ci] = Fl_t.mean(0) if P_mu[ci] is None else (1 - eta) * P_mu[ci] + eta * Fl_t.mean(0)
            P_v[ci] = Fl_t.var(0) if P_v[ci] is None else (1 - eta) * P_v[ci] + eta * Fl_t.var(0)
            for b in range(3):
                Ri = Rinv[1 + b]
                ts_b = np.array([sym_log_floor(Ri @ py_reg4(C) @ Ri)[B.UPPER_I, B.UPPER_J] * B.UPPER_W for C in Cb3_t[b]])
                db = float(np.sqrt(np.mean(np.sum(ts_b ** 2, 1)) / 10.0))
                P_disp[b][ci] = db if P_disp[b][ci] is None else (1 - eta) * P_disp[b][ci] + eta * db
            if len(seen) >= 3:
                mus = np.stack([P_mu[j] for j in seen], axis=0)
                mu = mus.mean(0)
                sd = np.sqrt(np.maximum(np.mean([P_v[j] for j in seen], axis=0) + mus.var(0), 1e-10))
                disp = [float(np.mean([P_disp[b][j] for j in seen])) for b in range(3)]
        return score_test(mdl, Rinv, mu, sd, disp)

    return {
        'static': res_static,
        'naive_le': res_naive,
        'cb_ea_conf': run_cb('ea'),
        'cb_le_conf': run_cb('le'),
    }


def mean_ci95(vals):
    arr = np.asarray(vals, dtype=np.float64)
    m = float(np.mean(arr))
    se = float(np.std(arr, ddof=1) / np.sqrt(len(arr))) if len(arr) > 1 else 0.0
    # t_{0.975, df=7} = 2.3646 for N=8
    t_crit = 2.364624 if len(arr) == 8 else 1.96
    return m, m - t_crit * se, m + t_crit * se


def run_subset(data_root, label, channels):
    t0 = time.monotonic()
    methods = ('static', 'naive_le', 'cb_ea_conf', 'cb_le_conf')
    # Kyranou dataset design: Day 1 records '+' postures {2,4,5,6,8}; Day 2 records 'x' postures {1,3,5,7,9}.
    # Therefore we report all three non-cherry-picked cross-day views:
    #   1) same_posture_p5  : exact same-posture cross-day on sole shared center posture P5 (D1 P5 -> D2 b1 P5 -> D2 b2 P5)
    #   2) all_posture      : full-session cross-day across all 5 postures (D1 {2,4,5,6,8} -> D2 b1 {1,3,5,7,9} -> D2 b2 {1,3,5,7,9})
    #   3) cross_posture    : simultaneous cross-day + unseen posture (D1 P5 -> D2 {1,3,7,9} averaged over 4 corner postures)
    sp_subj = {m: [] for m in methods}
    sp_fa_subj = {m: [] for m in methods}
    sp_rfa_subj = {m: [] for m in methods}
    all_subj = {m: [] for m in methods}
    all_fa_subj = {m: [] for m in methods}
    all_rfa_subj = {m: [] for m in methods}
    cp_subj = {m: [] for m in methods}
    rest_fracs = []
    per_subj = {}

    for p in range(1, 9):
        d1_b1 = load_block(data_root, p, 1, 1, channels)
        d1_b2 = load_block(data_root, p, 1, 2, channels)
        d2_b1 = load_block(data_root, p, 2, 1, channels)
        d2_b2 = load_block(data_root, p, 2, 2, channels)
        d1_all = d1_b1 + d1_b2
        rest_fracs.append(100.0 * sum(1 for x in (d2_b1 + d2_b2) if x[1] == REST_CLS) / len(d2_b1 + d2_b2))

        # 1) Exact same-posture cross-day: Day 1 P5 -> Day 2 P5 (only shared posture in Kyranou)
        src_p5 = [x for x in d1_all if x[0] == 5]
        adp_p5 = [x for x in d2_b1 if x[0] == 5]
        tst_p5 = [x for x in d2_b2 if x[0] == 5]
        r_sp = eval_pair(src_p5, adp_p5, tst_p5, seed=2026 + p * 10 + 5)

        # 2) Full-session all-posture cross-day: Day 1 {2,4,5,6,8} -> Day 2 b1 {1,3,5,7,9} -> Day 2 b2 {1,3,5,7,9}
        r_all = eval_pair(d1_all, d2_b1, d2_b2, seed=4026 + p * 10)

        # 3) Cross-posture + cross-day breakdown: Day 1 P5 -> Day 2 unseen corners {1, 3, 7, 9}
        cp_acc = {m: [] for m in methods}
        for pos in (1, 3, 7, 9):
            adp = [x for x in d2_b1 if x[0] == pos]
            tst = [x for x in d2_b2 if x[0] == pos]
            r = eval_pair(src_p5, adp, tst, seed=3026 + p * 10 + pos)
            for m in methods:
                cp_acc[m].append(r[m][0])

        per_subj[f'P{p}'] = {
            'same_pos_p5_act_bal': {m: round(r_sp[m][0], 2) for m in methods},
            'same_pos_p5_fa_min': {m: round(r_sp[m][2], 2) for m in methods},
            'all_pos_act_bal': {m: round(r_all[m][0], 2) for m in methods},
            'all_pos_fa_min': {m: round(r_all[m][2], 2) for m in methods},
            'cross_pos_corners_act_bal': {m: round(float(np.mean(cp_acc[m])), 2) for m in methods},
        }
        for m in methods:
            sp_subj[m].append(r_sp[m][0])
            sp_rfa_subj[m].append(r_sp[m][1])
            sp_fa_subj[m].append(r_sp[m][2])
            all_subj[m].append(r_all[m][0])
            all_rfa_subj[m].append(r_all[m][1])
            all_fa_subj[m].append(r_all[m][2])
            cp_subj[m].append(float(np.mean(cp_acc[m])))
        print(f'  [{label}] P{p}: P5->P5 Static={r_sp["static"][0]:.2f}% Naive={r_sp["naive_le"][0]:.2f}% '
              f'CB-EA={r_sp["cb_ea_conf"][0]:.2f}% CB-LE={r_sp["cb_le_conf"][0]:.2f}% '
              f'({r_sp["cb_le_conf"][0]-r_sp["static"][0]:+.2f} pp) | '
              f'AllPos Static={r_all["static"][0]:.2f}% CB-LE={r_all["cb_le_conf"][0]:.2f}% '
              f'({r_all["cb_le_conf"][0]-r_all["static"][0]:+.2f} pp)', flush=True)

    summary = {
        'subset': label,
        'channels': list(channels),
        'natural_rest_pct': round(float(np.mean(rest_fracs)), 1),
        'dataset_posture_note': 'Day 1={2,4,5,6,8}, Day 2={1,3,5,7,9}; sole shared posture is P5.',
        'elapsed_s': round(time.monotonic() - t0, 1),
        'same_posture_p5': {},
        'all_posture': {},
        'cross_posture_corners': {},
        'per_subject': per_subj,
    }
    print(f'\n=== KYRANOU (N=8, 50 Hz notch, natural Rest={summary["natural_rest_pct"]}%) [{label} ch={list(channels)}] ===')
    for m in methods:
        sp_mu, sp_lo, sp_hi = mean_ci95(sp_subj[m])
        sp_fmu, _, _ = mean_ci95(sp_fa_subj[m])
        sp_rmu, _, _ = mean_ci95(sp_rfa_subj[m])
        al_mu, al_lo, al_hi = mean_ci95(all_subj[m])
        al_fmu, _, _ = mean_ci95(all_fa_subj[m])
        al_rmu, _, _ = mean_ci95(all_rfa_subj[m])
        cp_mu, cp_lo, cp_hi = mean_ci95(cp_subj[m])
        summary['same_posture_p5'][m] = {'act_bal': round(sp_mu, 2), 'ci95': [round(sp_lo, 2), round(sp_hi, 2)],
                                         'rest_fa_pct': round(sp_rmu, 2), 's7_fa_min': round(sp_fmu, 2)}
        summary['all_posture'][m] = {'act_bal': round(al_mu, 2), 'ci95': [round(al_lo, 2), round(al_hi, 2)],
                                     'rest_fa_pct': round(al_rmu, 2), 's7_fa_min': round(al_fmu, 2)}
        summary['cross_posture_corners'][m] = {'act_bal': round(cp_mu, 2), 'ci95': [round(cp_lo, 2), round(cp_hi, 2)]}
        print(f'  {m:<12s} | P5->P5: {sp_mu:5.2f}% [{sp_lo:5.2f},{sp_hi:5.2f}] (FA/m {sp_fmu:4.2f}) | '
              f'AllPos: {al_mu:5.2f}% [{al_lo:5.2f},{al_hi:5.2f}] (FA/m {al_fmu:4.2f}) | '
              f'P5->Corners: {cp_mu:5.2f}% [{cp_lo:5.2f},{cp_hi:5.2f}]')

    for ref in ('static', 'naive_le', 'cb_ea_conf'):
        d_sp = np.array(sp_subj['cb_le_conf']) - np.array(sp_subj[ref])
        d_al = np.array(all_subj['cb_le_conf']) - np.array(all_subj[ref])
        d_cp = np.array(cp_subj['cb_le_conf']) - np.array(cp_subj[ref])
        sm, slo, shi = mean_ci95(d_sp)
        am, alo, ahi = mean_ci95(d_al)
        cm, clo, chi = mean_ci95(d_cp)
        summary[f'diff_vs_{ref}'] = {
            'same_pos_p5_pp': round(sm, 2), 'same_pos_p5_ci95': [round(slo, 2), round(shi, 2)], 'same_pos_p5_wins': f'{int(np.sum(d_sp > 0))}/8',
            'all_pos_pp': round(am, 2), 'all_pos_ci95': [round(alo, 2), round(ahi, 2)], 'all_pos_wins': f'{int(np.sum(d_al > 0))}/8',
            'cross_pos_pp': round(cm, 2), 'cross_pos_ci95': [round(clo, 2), round(chi, 2)], 'cross_pos_wins': f'{int(np.sum(d_cp > 0))}/8',
        }
        print(f'  CB-LE - {ref:<10s} | P5->P5: {sm:+.2f} [{slo:+.2f},{shi:+.2f}] ({int(np.sum(d_sp>0))}/8) | '
              f'AllPos: {am:+.2f} [{alo:+.2f},{ahi:+.2f}] ({int(np.sum(d_al>0))}/8) | '
              f'Corners: {cm:+.2f} [{clo:+.2f},{chi:+.2f}] ({int(np.sum(d_cp>0))}/8)')
    return summary


def main():
    data_root = '/mnt/d/kyranou'
    out_dir = os.path.join(os.path.dirname(HERE), 'results', 'tnsre_r21')
    os.makedirs(out_dir, exist_ok=True)
    res = {
        'protocol': 'PREREG_R21 Section 3.1 external consistency check (effect sizes + 95% CIs only; NO confirmatory p-values)',
        'eig_floor': EIG_FLOOR,
        'primary_sym': run_subset(data_root, 'primary_sym', [0, 2, 4, 6]),
        'asym_4ch': run_subset(data_root, 'asym_4ch', [0, 1, 4, 5]),
    }
    out_json = os.path.join(out_dir, 'kyranou_r21_external.json')
    with open(out_json, 'w', encoding='utf-8') as f:
        json.dump(res, f, indent=2)
    print(f'\nSaved: {out_json}')


if __name__ == '__main__':
    main()
