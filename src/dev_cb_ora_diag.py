#!/usr/bin/env python3
"""DEV-ONLY Diagnostic Suite (Claude Opus 5.5 Round-2 Requirements) on GrabMyo (N=43) & DB6 (N=10).

ZERO touching of Kyranou or T00. Runs all 4 required pre-PREREG diagnostics:
  1. Measured inter-class 4-ch covariance trace ratios (max/min all-classes and active-only).
  2. Fatal A (Naive collapse mechanism): Static vs Naive-Batch(70%) vs Naive-Online(70%),
     plus Rest-fraction sweep {30%, 50%, 70%, 85%} on GrabMyo & DB6.
  3. Fatal B (Geometry ablation): CB-EA vs CB-EA-TraceNorm (C_c / tr(C_c)) vs CB-LogEucl vs CB-ORA.
  4. Fatal C (2x2 Factorial + Zero-Label AR-ORA + Fair Rest-Ref-Z):
     - Strictly matched MNAR confirmed-label simulation: active windows gated as Rest receive NO label;
       executed active predictions receive confirmed label with 30% confirm-leak on wrong predictions.
     - Zero-label closed-form AR-ORA: R_AR = R_Rest #_{(K-1)/K} R_Active (2 SPD prototypes, 0 pseudo-labels!).
     - Gap closure computed vs Static (NOT Naive!).
"""
import multiprocessing as mp
import os
import sys
import time
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tnsre_algo_bench as B

KARCHER_L = 5
ETA_PROTO = 0.15


def karcher_mean(mats, L=KARCHER_L):
    R = np.mean(mats, axis=0)
    for _ in range(L):
        Ri = B.sym_inv_sqrt(R)
        Rh = B.sym_sqrt(R)
        S = np.zeros((4, 4), dtype=np.float64)
        for C in mats:
            S += B.sym_log(Ri @ C @ Ri)
        S /= len(mats)
        R = Rh @ B.sym_exp(S) @ Rh
    return R


def log_eucl_mean(mats):
    S = np.mean([B.sym_log(C) for C in mats], axis=0)
    return B.sym_exp(S)


def trace_norm_eucl_mean(mats):
    normed = [C / max(float(np.trace(C)), 1e-18) for C in mats]
    # Rescale by geometric mean of traces so scale stays well-conditioned
    g_tr = float(np.exp(np.mean([np.log(max(float(np.trace(C)), 1e-18)) for C in mats])))
    return np.mean(normed, axis=0) * g_tr


def geodesic_interp(A, B_mat, alpha):
    """Exact closed-form 2-point AIRM geodesic A #_alpha B."""
    Ai = B.sym_inv_sqrt(A)
    Ah = B.sym_sqrt(A)
    return Ah @ B.sym_exp(alpha * B.sym_log(Ai @ B_mat @ Ai)) @ Ah


def build_feats(segs, Cb3, R_bb, R_b3, mu_l, sd_l, disp_b3):
    W_bb = B.sym_inv_sqrt(R_bb)
    Fl = B.log_amp_40(B.extract_f40_only(np.einsum('ij,njt->nit', W_bb, segs)))
    inv_sd = np.where(sd_l > 1e-12, 1.0 / sd_l, 0.0)
    Zl = (Fl - mu_l) * inv_sd
    ts = [B.tangent_feats(Cb3[b], R_b3[b]) / max(disp_b3[b], 1e-12) for b in range(3)]
    return np.hstack([Zl] + ts)


def run_subject(args):
    ds, subj = args
    if ds == 'grabmyo':
        sessions = B.load_grabmyo_subject(subj)
        classes = B.G7
        rest_cls = 8
        act_classes = [c for c in classes if c != rest_cls]
        skew_counts = [4, 3, 2, 2, 1, 1]  # sum=13
    else:
        sessions = B.load_db6_subject(subj)
        classes = list(range(B.DB6_K))
        rest_cls = B.DB6_REST
        act_classes = [c for c in classes if c != rest_cls]
        skew_counts = [4, 3, 2, 2, 1, 1, 1]  # sum=14
    K = len(classes)
    c2i = {c: i for i, c in enumerate(classes)}
    rest_i = c2i[rest_cls]
    act_idxs = [c2i[c] for c in act_classes]
    alpha_ar = (K - 1.0) / K  # weight of Active vs Rest in AR-ORA

    def eval_m(mdl, X_te, y_te):
        pred_i = mdl.scores(X_te).argmax(axis=1)
        pred = np.array([classes[i] for i in pred_i])
        act_acc = 100.0 * float(np.mean([np.mean(pred[y_te == c] == c) for c in act_classes]))
        rest_fa = 100.0 * float(np.mean(pred[y_te == rest_cls] != rest_cls))
        return act_acc, rest_fa

    # --- Source (Day 1) ---
    s0 = sessions[0]
    if ds == 'grabmyo':
        d1_segs = np.concatenate([s0['cal_segs']] + [seg for _, _, seg in s0['stream_trials']], axis=0)
        d1_y = np.concatenate([s0['cal_y']] + [np.full(len(seg), c, dtype=int) for _, c, seg in s0['stream_trials']])
    else:
        d1_segs, d1_y = s0['cal_segs'], s0['cal_y']
    F0_raw, Cbb0, _, Cb3_0, _ = B.extract_windows_from_segments(d1_segs)
    mav0 = F0_raw[:, 16:20].sum(axis=1)
    gate_thr0 = float(np.sqrt(max(
        float(np.median(mav0[d1_y == rest_cls])) *
        float(min(np.median(mav0[d1_y == c]) for c in act_classes)), 1e-24)))

    # Measure actual inter-class 4-ch covariance trace ratios on Day 1
    tr_by_c = {c: float(np.median(np.trace(Cbb0[d1_y == c], axis1=1, axis2=2))) for c in classes}
    all_tr_ratio = max(tr_by_c.values()) / max(min(tr_by_c.values()), 1e-18)
    act_tr_vals = [tr_by_c[c] for c in act_classes]
    act_tr_ratio = max(act_tr_vals) / max(min(act_tr_vals), 1e-18)

    # Source class prototypes
    P0_bb_r = [B.riemann_mean(Cbb0[d1_y == c]) for c in classes]
    P0_b3_r = [[B.riemann_mean(Cb3_0[b][d1_y == c]) for c in classes] for b in range(3)]
    P0_bb_e = [np.mean(Cbb0[d1_y == c], axis=0) for c in classes]
    P0_b3_e = [[np.mean(Cb3_0[b][d1_y == c], axis=0) for c in classes] for b in range(3)]

    def fit_src(R_bb, R_b3):
        W_bb = B.sym_inv_sqrt(R_bb)
        Fl = B.log_amp_40(B.extract_f40_only(np.einsum('ij,njt->nit', W_bb, d1_segs)))
        c_mus = np.stack([Fl[d1_y == c].mean(0) for c in classes], axis=0)
        mu = c_mus.mean(0)
        sd = Fl.std(0)
        ts = [B.tangent_feats(Cb3_0[b], R_b3[b]) for b in range(3)]
        disp = [float(np.sqrt(np.mean(np.sum(t * t, axis=1)) / 10.0)) for t in ts]
        inv_sd = np.where(sd > 1e-12, 1.0 / sd, 0.0)
        X = np.hstack([(Fl - mu) * inv_sd] + [ts[b] / max(disp[b], 1e-12) for b in range(3)])
        mdl = B.OnlineOasLDA(70, classes, decay=0.985)
        mdl.add(X, d1_y)
        mdl.fit()
        return mdl, mu, sd, disp, R_bb, R_b3

    # Exact matched source models for each geometry family!
    src = {}
    src['airm'] = fit_src(karcher_mean(P0_bb_r, 10), [karcher_mean(P0_b3_r[b], 10) for b in range(3)])
    src['rest'] = fit_src(P0_bb_r[rest_i], [P0_b3_r[b][rest_i] for b in range(3)])
    src['ar'] = fit_src(
        geodesic_interp(P0_bb_r[rest_i], B.riemann_mean(Cbb0[d1_y != rest_cls]), alpha_ar),
        [geodesic_interp(P0_b3_r[b][rest_i], B.riemann_mean(Cb3_0[b][d1_y != rest_cls]), alpha_ar) for b in range(3)],
    )
    src['ea'] = fit_src(np.mean(P0_bb_e, axis=0), [np.mean(P0_b3_e[b], axis=0) for b in range(3)])
    src['ea_tn'] = fit_src(trace_norm_eucl_mean(P0_bb_e), [trace_norm_eucl_mean(P0_b3_e[b]) for b in range(3)])
    src['le'] = fit_src(log_eucl_mean(P0_bb_r), [log_eucl_mean(P0_b3_r[b]) for b in range(3)])

    MAIN_METHODS = [
        'Static', 'Naive-Batch70', 'Naive-Online70', 'Rest-Ref-Z', 'AR-ORA',
        'CB-EA-Pseudo', 'CB-EA-TN-Pseudo', 'CB-LE-Pseudo', 'CB-ORA-Pseudo',
        'CB-EA-Conf', 'CB-EA-TN-Conf', 'CB-LE-Conf', 'CB-ORA-Conf',
        'Oracle-CB-ORA',
    ]
    res = {m: {'act': [], 'fa': []} for m in MAIN_METHODS}
    gate_err_list = []
    # Fatal A Rest-fraction sweep {30, 50, 70, 85}%
    SWEEP_R = (30, 50, 70, 85)
    sweep_res = {r: {'Naive-Batch': [], 'Naive-Online': [], 'AR-ORA': [], 'CB-ORA-Conf': []} for r in SWEEP_R}

    for si, sd in enumerate(sessions[1:]):
        pool = {c: [] for c in classes}
        for c in classes:
            m = (sd['cal_y'] == c)
            if np.any(m):
                pool[c].append(sd['cal_segs'][m])
        for _, c, segs in sd['stream_trials']:
            pool[c].append(segs)

        # Precompute covariances & MAV for each pool item once!
        pool_info = {c: [] for c in classes}
        for c in classes:
            for segs in pool[c]:
                F_p, Cbb_p, _, Cb3_p, _ = B.extract_windows_from_segments(segs)
                mav_p = float(np.median(F_p[:, 16:20].sum(axis=1)))
                pool_info[c].append((segs, Cbb_p, Cb3_p, mav_p, np.mean(Cbb_p, axis=0), [np.mean(Cb3_p[b], axis=0) for b in range(3)]))

        _, Cbb_te, _, Cb3_te, _ = B.extract_windows_from_segments(sd['te_segs'])
        te_segs, y_te = sd['te_segs'], sd['te_y']

        def run_stream_eval(rest_pct, seed, full=True):
            rng = np.random.default_rng(1000 * subj + 100 * si + 10 * rest_pct + seed)
            act_perm = rng.permutation(act_classes)
            n_act_tot = sum(skew_counts)
            n_rest_tot = max(1, int(round(n_act_tot * rest_pct / (100.0 - rest_pct))))
            stream = []
            for c, cnt in zip(act_perm, skew_counts):
                for k in range(cnt):
                    stream.append((int(c), pool_info[int(c)][k % len(pool_info[int(c)])]))
            for k in range(n_rest_tot):
                stream.append((rest_cls, pool_info[rest_cls][k % len(pool_info[rest_cls])]))
            order = rng.permutation(len(stream))
            stream = [stream[i] for i in order]

            # --- Naive-Batch (uses ALL blocks of this exact stream equally in batch!) ---
            mdl_a, mu_a, sd_a, disp_a, R0_bb, R0_b3 = src['airm']
            all_cbb = np.concatenate([it[1][1] for it in stream], axis=0)
            all_cb3 = [np.concatenate([it[1][2][b] for it in stream], axis=0) for b in range(3)]
            all_segs = np.concatenate([it[1][0] for it in stream], axis=0)
            R_nb_bb = B.riemann_mean(all_cbb)
            R_nb_b3 = [B.riemann_mean(all_cb3[b]) for b in range(3)]
            Fl_nb = B.log_amp_40(B.extract_f40_only(np.einsum('ij,njt->nit', B.sym_inv_sqrt(R_nb_bb), all_segs)))
            disp_nb = [float(np.sqrt(np.mean(np.sum(B.tangent_feats(all_cb3[b], R_nb_b3[b]) ** 2, 1)) / 10.0)) for b in range(3)]
            X_te_nb = build_feats(te_segs, Cb3_te, R_nb_bb, R_nb_b3, Fl_nb.mean(0), Fl_nb.std(0), disp_nb)
            nb_act, nb_fa = eval_m(mdl_a, X_te_nb, y_te)

            # --- Naive-Online (unweighted O(1) recursive AIRM) ---
            R_no_bb = R0_bb.copy()
            R_no_b3 = [R.copy() for R in R0_b3]
            mu_no, m2_no, disp_no = mu_a.copy(), sd_a ** 2, list(disp_a)
            n_no = 5.0
            for _, (segs, Cbb_tr, Cb3_tr, _, Cbb_m, Cb3_m) in stream:
                n_no += 1.0
                eta = max(1.0 / n_no, 0.08)
                R_no_bb = B.online_geodesic_airm_step(R_no_bb, Cbb_m, eta)
                for b in range(3):
                    R_no_b3[b] = B.online_geodesic_airm_step(R_no_b3[b], Cb3_m[b], eta)
                Fl_tr = B.log_amp_40(B.extract_f40_only(np.einsum('ij,njt->nit', B.sym_inv_sqrt(R_no_bb), segs)))
                mu_no = (1 - eta) * mu_no + eta * Fl_tr.mean(0)
                m2_no = (1 - eta) * m2_no + eta * (Fl_tr.var(0) + (Fl_tr.mean(0) - mu_no) ** 2)
                for b in range(3):
                    tb = B.tangent_feats(Cb3_tr[b], R_no_b3[b])
                    disp_no[b] = (1 - eta) * disp_no[b] + eta * float(np.sqrt(np.mean(np.sum(tb * tb, 1)) / 10.0))
            X_te_no = build_feats(te_segs, Cb3_te, R_no_bb, R_no_b3, mu_no, np.sqrt(np.maximum(m2_no, 1e-10)), disp_no)
            no_act, no_fa = eval_m(mdl_a, X_te_no, y_te)

            # --- AR-ORA (Zero-pseudo-label 2-state closed-form geodesic midpoint: Rest vs Active!) ---
            mdl_ar, mu_ar0, sd_ar0, disp_ar0, R0_ar_bb, R0_ar_b3 = src['ar']
            R_r_bb, R_a_bb = None, None
            R_r_b3, R_a_b3 = [None] * 3, [None] * 3
            mu_r, mu_a_, v_r, v_a_ = None, None, None, None
            d_r, d_a = [None] * 3, [None] * 3
            n_r, n_a = 0.0, 0.0
            mav_h = []
            g_wrong, g_tot = 0, 0
            R_ar_bb, R_ar_b3 = R0_ar_bb.copy(), [R.copy() for R in R0_ar_b3]
            for c_true, (segs, _, Cb3_tr, mav_tr, Cbb_m, Cb3_m) in stream:
                mav_h.append(mav_tr)
                # Adaptive energy gate threshold from stream distribution (30th pct * 1.45 once >=5 blocks)
                thr = float(np.percentile(mav_h, 30) * 1.45) if len(mav_h) >= 5 else gate_thr0
                is_r = (mav_tr <= thr)
                g_tot += 1
                if is_r != (c_true == rest_cls):
                    g_wrong += 1
                if is_r:
                    n_r += 1.0; er = max(1.0 / n_r, 0.10)
                    R_r_bb = Cbb_m.copy() if R_r_bb is None else B.online_geodesic_airm_step(R_r_bb, Cbb_m, er)
                    for b in range(3):
                        R_r_b3[b] = Cb3_m[b].copy() if R_r_b3[b] is None else B.online_geodesic_airm_step(R_r_b3[b], Cb3_m[b], er)
                else:
                    n_a += 1.0; ea = max(1.0 / n_a, 0.12)
                    R_a_bb = Cbb_m.copy() if R_a_bb is None else B.online_geodesic_airm_step(R_a_bb, Cbb_m, ea)
                    for b in range(3):
                        R_a_b3[b] = Cb3_m[b].copy() if R_a_b3[b] is None else B.online_geodesic_airm_step(R_a_b3[b], Cb3_m[b], ea)
                if R_r_bb is not None and R_a_bb is not None:
                    R_ar_bb = geodesic_interp(R_r_bb, R_a_bb, alpha_ar)
                    R_ar_b3 = [geodesic_interp(R_r_b3[b], R_a_b3[b], alpha_ar) for b in range(3)]
                Fl_tr = B.log_amp_40(B.extract_f40_only(np.einsum('ij,njt->nit', B.sym_inv_sqrt(R_ar_bb), segs)))
                if is_r:
                    er = max(1.0 / n_r, 0.10)
                    mu_r = Fl_tr.mean(0) if mu_r is None else (1 - er) * mu_r + er * Fl_tr.mean(0)
                    v_r = Fl_tr.var(0) if v_r is None else (1 - er) * v_r + er * Fl_tr.var(0)
                    for b in range(3):
                        db = float(np.sqrt(np.mean(np.sum(B.tangent_feats(Cb3_tr[b], R_ar_b3[b]) ** 2, 1)) / 10.0))
                        d_r[b] = db if d_r[b] is None else (1 - er) * d_r[b] + er * db
                else:
                    ea = max(1.0 / n_a, 0.12)
                    mu_a_ = Fl_tr.mean(0) if mu_a_ is None else (1 - ea) * mu_a_ + ea * Fl_tr.mean(0)
                    v_a_ = Fl_tr.var(0) if v_a_ is None else (1 - ea) * v_a_ + ea * Fl_tr.var(0)
                    for b in range(3):
                        db = float(np.sqrt(np.mean(np.sum(B.tangent_feats(Cb3_tr[b], R_ar_b3[b]) ** 2, 1)) / 10.0))
                        d_a[b] = db if d_a[b] is None else (1 - ea) * d_a[b] + ea * db
            if mu_r is not None and mu_a_ is not None:
                mu_ar = (1 - alpha_ar) * mu_r + alpha_ar * mu_a_
                v_ar = (1 - alpha_ar) * v_r + alpha_ar * v_a_ + alpha_ar * (1 - alpha_ar) * ((mu_r - mu_a_) ** 2)
                sd_ar = np.sqrt(np.maximum(v_ar, 1e-10))
                disp_ar = [(1 - alpha_ar) * d_r[b] + alpha_ar * d_a[b] for b in range(3)]
            else:
                mu_ar, sd_ar, disp_ar = mu_ar0, sd_ar0, disp_ar0
            X_te_ar = build_feats(te_segs, Cb3_te, R_ar_bb, R_ar_b3, mu_ar, sd_ar, disp_ar)
            ar_act, ar_fa = eval_m(mdl_ar, X_te_ar, y_te)
            if full:
                gate_err_list.append(100.0 * g_wrong / max(g_tot, 1))

            # --- Generic Class-Balanced Online Engine (2x2 Factorial: Geom x Label) ---
            def run_cb(geom, lab_mode):
                # geom in {'ea', 'ea_tn', 'le', 'airm'}; lab_mode in {'pseudo', 'conf', 'oracle'}
                mdl_u, mu_s, sd_s, disp_s, R0_g_bb, R0_g_b3 = src[geom]
                P_bb = [None] * K
                P_b3 = [[None] * K for _ in range(3)]
                P_cnt = np.zeros(K, dtype=np.float64)
                P_mu, P_v = [None] * K, [None] * K
                P_disp = [[None] * K for _ in range(3)]
                R_cur_bb, R_cur_b3 = R0_g_bb.copy(), [R.copy() for R in R0_g_b3]
                mu_cur, sd_cur, disp_cur = mu_s.copy(), sd_s.copy(), list(disp_s)
                mav_l = []

                for c_true, (segs, _, Cb3_tr, mav_tr, Cbb_m, Cb3_m) in stream:
                    mav_l.append(mav_tr)
                    thr = float(np.percentile(mav_l, 30) * 1.45) if len(mav_l) >= 5 else gate_thr0
                    if lab_mode == 'oracle':
                        ci = c2i[c_true]
                    else:
                        if mav_tr <= thr:
                            # MNAR: active window gated as Rest -> treated as Rest (NO robot confirmed label!)
                            ci = rest_i
                        else:
                            X_blk = build_feats(segs, Cb3_tr, R_cur_bb, R_cur_b3, mu_cur, sd_cur, disp_cur)
                            sc = mdl_u.scores(X_blk).mean(0)
                            # Allow Rest prediction too! If classifier predicts Rest, robot executes NOTHING -> MNAR!
                            pred_all = int(np.argmax(sc))
                            if pred_all == rest_i:
                                ci = rest_i  # MNAR: missed active gesture gets NO robot confirmation!
                            elif lab_mode == 'pseudo':
                                ci = pred_all
                            else:
                                # Strict 35.21 confirm-error on executed active command:
                                if pred_all == c2i[c_true]:
                                    ci = pred_all
                                elif rng.random() < 0.30:
                                    ci = pred_all  # 30% missed undo -> confirmed wrong class
                                else:
                                    # User undoes & retries -> true intended class (if true was active, else skip)
                                    ci = c2i[c_true]

                    P_cnt[ci] += 1.0
                    eta_c = max(1.0 / P_cnt[ci], ETA_PROTO)
                    if P_bb[ci] is None:
                        P_bb[ci] = Cbb_m.copy()
                        for b in range(3):
                            P_b3[b][ci] = Cb3_m[b].copy()
                    elif geom in ('ea', 'ea_tn'):
                        P_bb[ci] = (1 - eta_c) * P_bb[ci] + eta_c * Cbb_m
                        for b in range(3):
                            P_b3[b][ci] = (1 - eta_c) * P_b3[b][ci] + eta_c * Cb3_m[b]
                    else:
                        P_bb[ci] = B.online_geodesic_airm_step(P_bb[ci], Cbb_m, eta_c)
                        for b in range(3):
                            P_b3[b][ci] = B.online_geodesic_airm_step(P_b3[b][ci], Cb3_m[b], eta_c)

                    seen = [j for j in range(K) if P_bb[j] is not None]
                    if len(seen) >= 3:
                        if geom == 'ea':
                            R_cur_bb = np.mean([P_bb[j] for j in seen], axis=0)
                            R_cur_b3 = [np.mean([P_b3[b][j] for j in seen], axis=0) for b in range(3)]
                        elif geom == 'ea_tn':
                            R_cur_bb = trace_norm_eucl_mean([P_bb[j] for j in seen])
                            R_cur_b3 = [trace_norm_eucl_mean([P_b3[b][j] for j in seen]) for b in range(3)]
                        elif geom == 'le':
                            R_cur_bb = log_eucl_mean([P_bb[j] for j in seen])
                            R_cur_b3 = [log_eucl_mean([P_b3[b][j] for j in seen]) for b in range(3)]
                        else:
                            R_cur_bb = karcher_mean([P_bb[j] for j in seen], L=KARCHER_L)
                            R_cur_b3 = [karcher_mean([P_b3[b][j] for j in seen], L=KARCHER_L) for b in range(3)]

                    Fl_tr = B.log_amp_40(B.extract_f40_only(np.einsum('ij,njt->nit', B.sym_inv_sqrt(R_cur_bb), segs)))
                    P_mu[ci] = Fl_tr.mean(0) if P_mu[ci] is None else (1 - eta_c) * P_mu[ci] + eta_c * Fl_tr.mean(0)
                    P_v[ci] = Fl_tr.var(0) if P_v[ci] is None else (1 - eta_c) * P_v[ci] + eta_c * Fl_tr.var(0)
                    for b in range(3):
                        db = float(np.sqrt(np.mean(np.sum(B.tangent_feats(Cb3_tr[b], R_cur_b3[b]) ** 2, 1)) / 10.0))
                        P_disp[b][ci] = db if P_disp[b][ci] is None else (1 - eta_c) * P_disp[b][ci] + eta_c * db
                    if len(seen) >= 3:
                        mus = np.stack([P_mu[j] for j in seen], axis=0)
                        mu_cur = mus.mean(0)
                        sd_cur = np.sqrt(np.maximum(np.mean([P_v[j] for j in seen], axis=0) + mus.var(0), 1e-10))
                        disp_cur = [float(np.mean([P_disp[b][j] for j in seen])) for b in range(3)]

                X_te = build_feats(te_segs, Cb3_te, R_cur_bb, R_cur_b3, mu_cur, sd_cur, disp_cur)
                return eval_m(mdl_u, X_te, y_te)

            cbo_c_act, cbo_c_fa = run_cb('airm', 'conf')
            if not full:
                return (nb_act, nb_fa), (no_act, no_fa), (ar_act, ar_fa), (cbo_c_act, cbo_c_fa)

            # Static
            X_te_st = build_feats(te_segs, Cb3_te, R0_bb, R0_b3, mu_a, sd_a, disp_a)
            st_act, st_fa = eval_m(mdl_a, X_te_st, y_te)
            res['Static']['act'].append(st_act); res['Static']['fa'].append(st_fa)
            res['Naive-Batch70']['act'].append(nb_act); res['Naive-Batch70']['fa'].append(nb_fa)
            res['Naive-Online70']['act'].append(no_act); res['Naive-Online70']['fa'].append(no_fa)
            res['AR-ORA']['act'].append(ar_act); res['AR-ORA']['fa'].append(ar_fa)
            res['CB-ORA-Conf']['act'].append(cbo_c_act); res['CB-ORA-Conf']['fa'].append(cbo_c_fa)

            # Fair Rest-Ref-Z (uses same adaptive 2-bucket z-score + Rest SPD ref!)
            mdl_rr, mu_rr0, sd_rr0, disp_rr0, R0_rr_bb, R0_rr_b3 = src['rest']
            R_rr_bb, R_rr_b3 = R0_rr_bb.copy(), [R.copy() for R in R0_rr_b3]
            n_rr = 5.0
            for _, (_, _, _, mav_tr, Cbb_m, Cb3_m) in stream:
                if mav_tr <= float(np.percentile(mav_h, 30) * 1.45):
                    n_rr += 1.0; er = max(1.0 / n_rr, 0.08)
                    R_rr_bb = B.online_geodesic_airm_step(R_rr_bb, Cbb_m, er)
                    for b in range(3):
                        R_rr_b3[b] = B.online_geodesic_airm_step(R_rr_b3[b], Cb3_m[b], er)
            # Fair balanced 2-bucket z-score on Rest-Ref whitened signal
            W_rr = B.sym_inv_sqrt(R_rr_bb)
            r_fl, a_fl = [], []
            thr_f = float(np.percentile(mav_h, 30) * 1.45)
            for _, (segs, _, _, mav_tr, _, _) in stream:
                fl = B.log_amp_40(B.extract_f40_only(np.einsum('ij,njt->nit', W_rr, segs)))
                (r_fl if mav_tr <= thr_f else a_fl).append(fl)
            if r_fl and a_fl:
                r_all, a_all = np.vstack(r_fl), np.vstack(a_fl)
                mu_rrz = (1 - alpha_ar) * r_all.mean(0) + alpha_ar * a_all.mean(0)
                v_rrz = (1 - alpha_ar) * r_all.var(0) + alpha_ar * a_all.var(0) + alpha_ar * (1 - alpha_ar) * ((r_all.mean(0) - a_all.mean(0)) ** 2)
                sd_rrz = np.sqrt(np.maximum(v_rrz, 1e-10))
            else:
                mu_rrz, sd_rrz = mu_rr0, sd_rr0
            X_te_rrz = build_feats(te_segs, Cb3_te, R_rr_bb, R_rr_b3, mu_rrz, sd_rrz, disp_rr0)
            rrz_act, rrz_fa = eval_m(mdl_rr, X_te_rrz, y_te)
            res['Rest-Ref-Z']['act'].append(rrz_act); res['Rest-Ref-Z']['fa'].append(rrz_fa)

            # Remaining 2x2 factorial cells + Oracle
            for m_name, g_key, l_key in [
                ('CB-EA-Pseudo', 'ea', 'pseudo'),
                ('CB-EA-TN-Pseudo', 'ea_tn', 'pseudo'),
                ('CB-LE-Pseudo', 'le', 'pseudo'),
                ('CB-ORA-Pseudo', 'airm', 'pseudo'),
                ('CB-EA-Conf', 'ea', 'conf'),
                ('CB-EA-TN-Conf', 'ea_tn', 'conf'),
                ('CB-LE-Conf', 'le', 'conf'),
                ('Oracle-CB-ORA', 'airm', 'oracle'),
            ]:
                ac, fa = run_cb(g_key, l_key)
                res[m_name]['act'].append(ac); res[m_name]['fa'].append(fa)

            return (nb_act, nb_fa), (no_act, no_fa), (ar_act, ar_fa), (cbo_c_act, cbo_c_fa)

        # Full 2x2 factorial at 70% Rest (seed 0) + Sweep across 30/50/70/85%
        out70 = run_stream_eval(70, 0, full=True)
        for r_pct in SWEEP_R:
            r_out = out70 if r_pct == 70 else run_stream_eval(r_pct, 0, full=False)
            for k_i, k_name in enumerate(('Naive-Batch', 'Naive-Online', 'AR-ORA', 'CB-ORA-Conf')):
                sweep_res[r_pct][k_name].append(r_out[k_i])

    out_main = {m: (float(np.mean(res[m]['act'])), float(np.mean(res[m]['fa']))) for m in MAIN_METHODS}
    out_sweep = {r: {k: (float(np.mean([x[0] for x in v])), float(np.mean([x[1] for x in v])))
                     for k, v in sweep_res[r].items()} for r in SWEEP_R}
    return subj, (all_tr_ratio, act_tr_ratio, float(np.mean(gate_err_list))), out_main, out_sweep


def main():
    ds_list = sys.argv[1:] if len(sys.argv) > 1 else ['grabmyo', 'db6']
    MAIN_METHODS = [
        'Static', 'Naive-Batch70', 'Naive-Online70', 'Rest-Ref-Z', 'AR-ORA',
        'CB-EA-Pseudo', 'CB-EA-TN-Pseudo', 'CB-LE-Pseudo', 'CB-ORA-Pseudo',
        'CB-EA-Conf', 'CB-EA-TN-Conf', 'CB-LE-Conf', 'CB-ORA-Conf',
        'Oracle-CB-ORA',
    ]
    for ds in ds_list:
        t0 = time.time()
        subjs = list(range(1, 44)) if ds == 'grabmyo' else list(range(1, 11))
        with mp.Pool(processes=min(16, len(subjs))) as pool:
            out = pool.map(run_subject, [(ds, s) for s in subjs])
        out.sort(key=lambda z: z[0])
        dt = time.time() - t0
        all_r = np.array([z[1][0] for z in out])
        act_r = np.array([z[1][1] for z in out])
        g_err = np.array([z[1][2] for z in out])
        print(f'\n=== ROUND-2 DIAGNOSTIC [{ds.upper()} N={len(subjs)}, {dt:.1f}s] ===')
        print(f'Measured 4-ch Trace Ratio (median [IQR]): All-cls={np.median(all_r):.1f}x [{np.percentile(all_r,25):.1f}-{np.percentile(all_r,75):.1f}], '
              f'Active-only={np.median(act_r):.1f}x [{np.percentile(act_r,25):.1f}-{np.percentile(act_r,75):.1f}] | Energy-gate error={g_err.mean():.2f}%')

        st = np.array([z[2]['Static'][0] for z in out])
        ea_c = np.array([z[2]['CB-EA-Conf'][0] for z in out])
        tn_c = np.array([z[2]['CB-EA-TN-Conf'][0] for z in out])
        orac = np.array([z[2]['Oracle-CB-ORA'][0] for z in out])
        print(f'\n{"Method":<17s} | {"ActBal%":>7s} | {"RestFA%":>7s} | {"vs Static (d_z)":>16s} | {"vs CB-EA-C (dz)":>16s} | {"vs TN-Conf (dz)":>15s}')
        print('-' * 94)
        for m in MAIN_METHODS:
            ac = np.array([z[2][m][0] for z in out])
            fa = np.array([z[2][m][1] for z in out])
            ds_ = ac - st; de = ac - ea_c; dt_ = ac - tn_c
            dz_s = ds_.mean() / max(ds_.std(ddof=1), 1e-9)
            dz_e = de.mean() / max(de.std(ddof=1), 1e-9)
            dz_t = dt_.mean() / max(dt_.std(ddof=1), 1e-9)
            print(f'{m:<17s} | {ac.mean():7.2f} | {fa.mean():7.2f} | {ds_.mean():+6.2f} ({dz_s:+5.2f}) | '
                  f'{de.mean():+6.2f} ({dz_e:+5.2f}) | {dt_.mean():+5.2f} ({dz_t:+5.2f})')
        gc_ar = (np.mean([z[2]['AR-ORA'][0] for z in out]) - st.mean()) / max(orac.mean() - st.mean(), 1e-9)
        gc_c = (np.mean([z[2]['CB-ORA-Conf'][0] for z in out]) - st.mean()) / max(orac.mean() - st.mean(), 1e-9)
        print(f'Gap Closure vs Static->Oracle: AR-ORA={gc_ar*100:.1f}% | CB-ORA-Conf={gc_c*100:.1f}%')

        print('\n-- Fatal A Rest-Fraction Sweep (ActBal% / RestFA%) --')
        for r_pct in (30, 50, 70, 85):
            parts = []
            for k in ('Naive-Batch', 'Naive-Online', 'AR-ORA', 'CB-ORA-Conf'):
                ac = np.mean([z[3][r_pct][k][0] for z in out])
                fa = np.mean([z[3][r_pct][k][1] for z in out])
                parts.append(f'{k}={ac:5.2f}%/{fa:5.2f}%')
            print(f'  Rest {r_pct:2d}%: ' + ' | '.join(parts))


if __name__ == '__main__':
    main()
