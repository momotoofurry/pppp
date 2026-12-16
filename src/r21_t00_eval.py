#!/usr/bin/env python3
"""PREREG_R21 Engineering Validation on Real 4-Muscle Continuous Stream: T00_d1_S -> T00_d2_S.

IMPORTANT DISCLOSURE (PREREG_R21 Section 3.1):
  - T00_d1_S / T00_d2_S are SAME-DAY RE-DONNING recordings (25 min apart, n=1, author's 4 target forearm muscles),
    NOT cross-day recordings.
  - Reports descriptive statistics + block-bootstrap 95% CIs + real frozen S7 post-processing FA/min
    (activity gate + k=5 active latch + stop k_rest=2). NO subject-level inferential p-values are reported.
"""
import csv
import os
import sys
import numpy as np
from scipy.signal import sosfilt
from scipy.stats import chi2

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tnsre_algo_bench as B

EIG_FLOOR = 1e-30


def sym_log_floor(M):
    w, V = np.linalg.eigh(M)
    w = np.maximum(w, EIG_FLOOR)
    return (V * np.log(w)) @ V.T


def poisson_ci_per_min(k, dur_min):
    lo = 0.0 if k == 0 else 0.5 * float(chi2.ppf(0.025, 2 * k)) / dur_min
    hi = 0.5 * float(chi2.ppf(0.975, 2 * (k + 1))) / dur_min
    return lo, hi

NAMES_9 = ['WristExt', 'WristFlex', 'RadialDev', 'UlnarDev', 'Point', 'ThumbUp', 'HandOpen', 'Fist', 'Rest']
NAME2C = {n: i for i, n in enumerate(NAMES_9)}
CMD2C = {'up': 0, 'down': 1, 'left': 2, 'right': 3, 'grip_open': 6, 'grip_close': 7}
CL = [0, 1, 2, 3, 6, 7, 8]
REST_CLS = 8
ACT_CL = [0, 1, 2, 3, 6, 7]
K = len(CL)
C2I = {c: i for i, c in enumerate(CL)}
REST_I = C2I[REST_CLS]
WIN, STEP, FS = 400, 200, 2000.0


def _emg_ch1_col(path):
    """bridge EMG CSV is 'unix_ms,frame,ch1_V..ch8_V': ch1 is column 2 (2026-12-17 fix: 1:9 read the frame counter)"""
    with open(path, encoding='utf-8') as f:
        hdr = f.readline().strip().split(',')
    return hdr.index('ch1_V') if 'ch1_V' in hdr else (2 if len(hdr) > 1 and hdr[1] == 'frame' else 1)


def load_t00_day(root, day):
    folder = os.path.join(root, day)
    arr = np.loadtxt(os.path.join(folder, f'{day}_emg.csv'), delimiter=',', skiprows=1, dtype=np.float64)
    t0 = float(arr[0, 0])
    c1 = _emg_ch1_col(os.path.join(folder, f'{day}_emg.csv'))
    X4 = arr[:, c1:c1 + 4].T  # 4 target muscles (ch1..ch4)
    Xf = sosfilt(B.SOS, X4, axis=1)
    nw = (Xf.shape[1] - WIN) // STEP + 1

    cal_blocks, probe_blocks, task_blocks = [], [], []
    labelled_seg_idx = 0
    in_lab = False
    t_on, cur_c = None, None
    t_rest_on, t_tr_on, tr_c = None, None, None
    with open(os.path.join(folder, f'{day}_task.csv'), encoding='utf-8') as f:
        for r in csv.DictReader(f):
            seg, ev = r['segment'], r['event']
            t = float(r['unix_ms'])
            if seg == 'labelled':
                if ev == 'seg_start':
                    in_lab = True
                    labelled_seg_idx += 1
                elif ev == 'seg_end':
                    in_lab = False
                elif ev == 'cue_on':
                    t_on = t
                    cur_c = NAME2C.get(r['target'], -1)
                elif ev == 'cue_off' and t_on is not None:
                    if cur_c in CL:
                        s0 = int(round((t_on - t0 + 500.0) * FS / 1000.0))
                        s1 = int(round((t - t0) * FS / 1000.0))
                        wa = max(0, (s0 + STEP - 1) // STEP)
                        wb = min(nw - 1, (s1 - WIN) // STEP)
                        if wb >= wa:
                            wids = np.arange(wa, min(wb, wa + 29) + 1)
                            if labelled_seg_idx == 1:
                                cal_blocks.append((cur_c, wids))
                            else:
                                probe_blocks.append((cur_c, wids))
                    t_on, cur_c = None, None
            elif seg == 'task':
                if ev == 'rest_on':
                    t_rest_on = t
                elif ev == 'rest_off' and t_rest_on is not None:
                    s0 = int(round((t_rest_on - t0 + 200.0) * FS / 1000.0))
                    s1 = int(round((t - t0 - 100.0) * FS / 1000.0))
                    wa = max(0, (s0 + STEP - 1) // STEP)
                    wb = min(nw - 1, (s1 - WIN) // STEP)
                    if wb >= wa:
                        task_blocks.append((REST_CLS, np.arange(wa, wb + 1)))
                    t_rest_on = None
                elif ev == 'trial_on':
                    t_tr_on = t
                    tr_c = CMD2C.get(r['target'], NAME2C.get(r['target'], -1))
                elif ev == 'trial_off' and t_tr_on is not None:
                    if tr_c in ACT_CL:
                        s0 = int(round((t_tr_on - t0 + 200.0) * FS / 1000.0))
                        s1 = int(round((t - t0) * FS / 1000.0))
                        wa = max(0, (s0 + STEP - 1) // STEP)
                        wb = min(nw - 1, (s1 - WIN) // STEP)
                        if wb >= wa:
                            task_blocks.append((tr_c, np.arange(wa, wb + 1)))
                    t_tr_on, tr_c = None, None
    return Xf, cal_blocks, probe_blocks, task_blocks


def py_reg4(C):
    return C + (1e-4 * float(np.trace(C)) + 1e-15) * np.eye(4)


def log_eucl_inv_sqrt(log_mats):
    L = np.mean(log_mats, axis=0)
    return B.sym_exp(-0.5 * L)


def frozen_s7_fa_per_min(preds_idx, gated_mask, rest_w_indices, k_act=5, k_rest=2):
    """Exact frozen S7 post-processing (gate + k=5 active latch + k_rest=2 stop) FA/min over Rest windows."""
    # Run latch continuously across the sorted rest stream
    latched = REST_I
    run_c, run_n = -1, 0
    fa_events = 0
    for pi, g in zip(preds_idx, gated_mask):
        c = REST_I if g else int(pi)
        if c == run_c:
            run_n += 1
        else:
            run_c, run_n = c, 1
        need = k_rest if c == REST_I else k_act
        if run_n >= need and c != latched:
            if c != REST_I:
                fa_events += 1
            latched = c
    dur_min = len(rest_w_indices) * (STEP / FS) / 60.0
    return fa_events / max(dur_min, 1e-9), fa_events, dur_min


def block_bootstrap_ci(block_accs, n_boot=2000, seed=42):
    rng = np.random.default_rng(seed)
    arr = np.asarray(block_accs, dtype=np.float64)
    means = [float(np.mean(rng.choice(arr, size=len(arr), replace=True))) for _ in range(n_boot)]
    return float(np.percentile(means, 2.5)), float(np.percentile(means, 97.5))


def main():
    root = '/mnt/d/selftest_data/T00'
    Xf1, cal1, _, _ = load_t00_day(root, 'T00_d1_S')
    Xf2, _, probe2, task2 = load_t00_day(root, 'T00_d2_S')

    def segs_of(Xf, wids):
        return np.stack([Xf[:, w * STEP:w * STEP + WIN] for w in wids], axis=0)

    # --- Day 1 (T00_d1_S) source model ---
    d1_segs = np.concatenate([segs_of(Xf1, w) for _, w in cal1], axis=0)
    d1_y = np.concatenate([np.full(len(w), c, dtype=int) for c, w in cal1])
    F1_raw, Cbb1, _, Cb3_1, _ = B.extract_windows_from_segments(d1_segs)
    mav1 = F1_raw[:, 16:20].sum(axis=1)
    # Frozen S7 gate mode 2: 0.5 * median(active MAV)
    gate_thr1 = 0.5 * float(np.median(mav1[d1_y != REST_CLS]))

    # Source class-balanced Log-Euclidean & Euclidean references
    L0_bb = [np.mean([sym_log_floor(py_reg4(C)) for C in Cbb1[d1_y == c]], axis=0) for c in CL]
    L0_b3 = [[np.mean([sym_log_floor(py_reg4(C)) for C in Cb3_1[b][d1_y == c]], axis=0) for c in CL] for b in range(3)]
    R0_le_inv = [log_eucl_inv_sqrt(L0_bb)] + [log_eucl_inv_sqrt(L0_b3[b]) for b in range(3)]

    E0_bb = [np.mean(Cbb1[d1_y == c], axis=0) for c in CL]
    E0_b3 = [[np.mean(Cb3_1[b][d1_y == c], axis=0) for c in CL] for b in range(3)]
    R0_ea_inv = [B.sym_inv_sqrt(py_reg4(np.mean(E0_bb, axis=0)))] + [B.sym_inv_sqrt(py_reg4(np.mean(E0_b3[b], axis=0))) for b in range(3)]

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
        return np.hstack([Zl] + ts), Fl

    def fit_src(Rinv):
        Fl = B.log_amp_40(B.extract_f40_only(np.einsum('ij,njt->nit', Rinv[0], d1_segs)))
        c_mus = np.stack([Fl[d1_y == c].mean(0) for c in CL], axis=0)
        mu, sd = c_mus.mean(0), Fl.std(0)
        disp = []
        ts_all = []
        for b in range(3):
            out = np.empty((len(d1_segs), 10))
            Ri = Rinv[1 + b]
            for i, C in enumerate(Cb3_1[b]):
                L = sym_log_floor(Ri @ py_reg4(C) @ Ri)
                out[i] = L[B.UPPER_I, B.UPPER_J] * B.UPPER_W
            d_b = float(np.sqrt(np.mean(np.sum(out * out, 1)) / 10.0))
            disp.append(d_b); ts_all.append(out / max(d_b, 1e-12))
        inv_sd = np.where(sd > 1e-12, 1.0 / sd, 0.0)
        X = np.hstack([(Fl - mu) * inv_sd] + ts_all)
        mdl = B.OnlineOasLDA(70, CL, decay=0.985)
        mdl.add(X, d1_y); mdl.fit()
        return mdl, mu, sd, disp

    mdl_le, mu_le0, sd_le0, disp_le0 = fit_src(R0_le_inv)
    mdl_ea, mu_ea0, sd_ea0, disp_ea0 = fit_src(R0_ea_inv)

    # --- Pre-extract T00_d2_S natural continuous task stream (preserving exact chronological order!) ---
    task_items = []
    n_rest_w, n_tot_w = 0, 0
    for c_true, wids in task2:
        segs = segs_of(Xf2, wids)
        F_t, Cbb_t, _, Cb3_t, _ = B.extract_windows_from_segments(segs)
        mav_t = F_t[:, 16:20].sum(axis=1)
        n_tot_w += len(wids)
        if c_true == REST_CLS:
            n_rest_w += len(wids)
        task_items.append((c_true, segs, Cbb_t, Cb3_t, mav_t))

    # --- Pre-extract T00_d2_S held-out probe blocks (later labelled segments) & Rest blocks for FA/min ---
    probe_items = []
    for c_true, wids in probe2:
        segs = segs_of(Xf2, wids)
        F_p, Cbb_p, _, Cb3_p, _ = B.extract_windows_from_segments(segs)
        mav_p = F_p[:, 16:20].sum(axis=1)
        probe_items.append((c_true, segs, Cb3_p, mav_p, wids))

    # Measure natural task Rest ratio
    print(f'=== PREREG_R21 ENGINEERING VALIDATION: T00_d1_S -> T00_d2_S (SAME-DAY 25-min re-donning, n=1, 4 target muscles) ===')
    print(f'd2_S natural task stream: {len(task_items)} segments, {n_tot_w} windows, Rest={100*n_rest_w/n_tot_w:.1f}% (NO resampling)')

    # 1. Static (Day-1 LE model, no online adaptation)
    def score_probe_and_fa(mdl, Rinv, mu, sd, disp, gate_thr):
        act_block_accs = {c: [] for c in ACT_CL}
        rest_preds, rest_gates, rest_wids = [], [], []
        for c_true, segs, Cb3_p, mav_p, wids in probe_items:
            Xp, _ = build_70d(segs, Cb3_p, Rinv, mu, sd, disp)
            pi = mdl.scores(Xp).argmax(axis=1)
            g = (mav_p < gate_thr)
            pred_c = np.where(g, REST_CLS, np.array([CL[i] for i in pi]))
            if c_true in ACT_CL:
                act_block_accs[c_true].append(100.0 * float(np.mean(pred_c == c_true)))
            else:
                rest_preds.extend(pi.tolist())
                rest_gates.extend(g.tolist())
                rest_wids.extend(wids.tolist())
        # Also include task Rest segments for longer-duration FA/min measurement
        for c_true, segs, _, Cb3_t, mav_t in task_items:
            if c_true == REST_CLS:
                Xt, _ = build_70d(segs, Cb3_t, Rinv, mu, sd, disp)
                pi = mdl.scores(Xt).argmax(axis=1)
                g = (mav_t < gate_thr)
                rest_preds.extend(pi.tolist())
                rest_gates.extend(g.tolist())
                rest_wids.extend(range(len(mav_t)))
        all_blk = [v for c in ACT_CL for v in act_block_accs[c]]
        act_bal = float(np.mean([np.mean(act_block_accs[c]) for c in ACT_CL]))
        ci_lo, ci_hi = block_bootstrap_ci(all_blk)
        fa_min, fa_n, dur_m = frozen_s7_fa_per_min(rest_preds, rest_gates, rest_wids, k_act=5, k_rest=2)
        p_lo, p_hi = poisson_ci_per_min(fa_n, dur_m)
        return act_bal, ci_lo, ci_hi, fa_min, fa_n, dur_m, p_lo, p_hi, np.array(all_blk)

    # 2. Naive-Online-LE
    L_nv = [np.mean(L0_bb, axis=0)] + [np.mean(L0_b3[b], axis=0) for b in range(3)]
    mu_nv, m2_nv, disp_nv = mu_le0.copy(), sd_le0 ** 2, list(disp_le0)
    n_nv = 5.0
    for _, segs, Cbb_t, Cb3_t, _ in task_items:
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
    Rinv_nv = [B.sym_exp(-0.5 * L_nv[m]) for m in range(4)]

    # 3. Class-Balanced Online (CB-EA-Conf & CB-LE-Conf)
    def run_cb_stream(geom):
        rng = np.random.default_rng(2026)
        is_le = (geom == 'le')
        mdl = mdl_le if is_le else mdl_ea
        Rinv = [R.copy() for R in (R0_le_inv if is_le else R0_ea_inv)]
        mu = (mu_le0 if is_le else mu_ea0).copy()
        sd = (sd_le0 if is_le else sd_ea0).copy()
        disp = list(disp_le0 if is_le else disp_ea0)
        P_spd = [[None] * K for _ in range(4)]
        P_cnt = np.zeros(K)
        P_mu, P_v = [None] * K, [None] * K
        P_disp = [[None] * K for _ in range(3)]
        n_act_att, n_act_conf = 0, 0
        fallback_segs = 0

        for c_true, segs, Cbb_t, Cb3_t, mav_t in task_items:
            seen_cnt = int(np.sum(P_cnt > 0))
            if seen_cnt < 3:
                fallback_segs += 1
            med_mav = float(np.median(mav_t))
            if c_true != REST_CLS:
                n_act_att += 1
            if med_mav < gate_thr1:
                ci = REST_I
            else:
                Xt, _ = build_70d(segs, Cb3_t, Rinv, mu, sd, disp)
                pred_i = int(np.argmax(mdl.scores(Xt).mean(0)))
                if pred_i == REST_I:
                    ci = REST_I
                else:
                    n_act_conf += 1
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
            if len(seen) >= K:  # CORRECTION 2026-12-17: all Day-1 classes (was >= 3)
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
            if len(seen) >= K:  # CORRECTION 2026-12-17: all Day-1 classes (was >= 3)
                mus = np.stack([P_mu[j] for j in seen], axis=0)
                mu = mus.mean(0)
                sd = np.sqrt(np.maximum(np.mean([P_v[j] for j in seen], axis=0) + mus.var(0), 1e-10))
                disp = [float(np.mean([P_disp[b][j] for j in seen])) for b in range(3)]
        return mdl, Rinv, mu, sd, disp, (n_act_conf, n_act_att), (fallback_segs, len(task_items))

    st_res = score_probe_and_fa(mdl_le, R0_le_inv, mu_le0, sd_le0, disp_le0, gate_thr1)
    nv_res = score_probe_and_fa(mdl_le, Rinv_nv, mu_nv, np.sqrt(np.maximum(m2_nv, 1e-10)), disp_nv, gate_thr1)
    m_ea, r_ea, mu_ea, sd_ea, d_ea, cr_ea, fb_ea = run_cb_stream('ea')
    ea_res = score_probe_and_fa(m_ea, r_ea, mu_ea, sd_ea, d_ea, gate_thr1)
    m_le, r_le, mu_le, sd_le, d_le, cr_le, fb_le = run_cb_stream('le')
    le_res = score_probe_and_fa(m_le, r_le, mu_le, sd_le, d_le, gate_thr1)

    diff_lo, diff_hi = block_bootstrap_ci(le_res[8] - st_res[8])
    diff_ea_lo, diff_ea_hi = block_bootstrap_ci(le_res[8] - ea_res[8])

    print(f'\n[EIG_FLOOR = {EIG_FLOOR:.0e}] Re-donning (25 min apart, n=1, 4 target muscles; NOT cross-day)')
    print(f'{"Method":<19s} | {"ActBal% (Block-Boot 95% CI)":<27s} | {"S7 FA/min [Poisson 95% CI]":<30s} | {"ConfRate":>13s} | {"Fallback":>13s}')
    print('-' * 114)
    for name, r, cr, fb in [
        ('Static (d1_S LE)', st_res, 'N/A', '170/170'),
        ('Naive-Online-LE', nv_res, 'N/A', '0/170'),
        ('CB-EA-Conf', ea_res, f'{cr_ea[0]}/{cr_ea[1]} ({100*cr_ea[0]/cr_ea[1]:.1f}%)', f'{fb_ea[0]}/{fb_ea[1]} ({100*fb_ea[0]/fb_ea[1]:.1f}%)'),
        ('CB-LE-Conf (Main)', le_res, f'{cr_le[0]}/{cr_le[1]} ({100*cr_le[0]/cr_le[1]:.1f}%)', f'{fb_le[0]}/{fb_le[1]} ({100*fb_le[0]/fb_le[1]:.1f}%)'),
    ]:
        ab, lo, hi, fam, fan, dur, plo, phi, _ = r
        print(f'{name:<19s} | {ab:5.2f}% [{lo:5.2f}%, {hi:5.2f}%]     | {fam:4.2f}/min ({fan}/{dur:.2f}m) [{plo:.2f},{phi:.2f}] | {cr:>13s} | {fb:>13s}')
    print(f'Paired block-bootstrap diff CI: CB-LE-Conf - Static = {le_res[0]-st_res[0]:+.2f} pp [{diff_lo:+.2f}, {diff_hi:+.2f}] '
          f'| CB-LE-Conf - CB-EA-Conf = {le_res[0]-ea_res[0]:+.2f} pp [{diff_ea_lo:+.2f}, {diff_ea_hi:+.2f}]')


if __name__ == '__main__':
    for fl in (1e-30, 1e-12):
        EIG_FLOOR = fl
        main()
