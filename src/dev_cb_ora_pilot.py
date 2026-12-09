#!/usr/bin/env python3
"""DEV-ONLY Exploratory Pilot on GrabMyo (N=43, Days 1/8/29, 4-ch [0,2,4,6], G7).

Purpose: Before drafting PREREG_R21 (and WITHOUT touching Kyranou or T00), test whether
Class-Balanced Online Geodesic AIRM (CB-ORA) beats ALL mandatory baselines raised in
Claude Opus 5.5 Round-1 review under a T00-matched skewed synthetic stream (70% Rest +
non-uniform active gesture frequencies 4:3:2:2:1:1):
  1. Static-NoAlign        (Day-1 reference kept fixed)
  2. Naive-Online-AIRM     (unweighted O(1) recursive geodesic AIRM; drifts toward Rest)
  3. Rest-Ref (Zanini'18)  (align both source & target to Rest SPD mean via activity gate)
  4. CB-EA                 (Class-Balanced Euclidean Alignment: arithmetic mean of class means)
  5. CB-ORA (Pseudo)       (O(1) class prototypes + L=5 Karcher mean; cold-start from Rest-Ref)
  6. CB-ORA (Confirmed)    (CB-ORA updated via confirmed robot hindsight w/ 35.21 confirm noise)
  7. Oracle CB-ORA         (upper bound: true class labels update prototypes)

STRICT FAIRNESS GUARANTEES:
  - Both Day-1 (source) and Day-8/29 (target) use the EXACT SAME reference definition per method.
  - All online methods observe the EXACT SAME new-day unlabeled stream (trials 1..4 resampled to
    70% Rest + skewed active counts); held-out test = trials 5..7.
  - Primary metrics: Active-class Balanced Accuracy (6 active gestures), Rest False-Alarm Rate (%),
    Gap Closure = (CB-ORA - Naive)/(Oracle - Naive), geodesic drift delta_R, and Cohen's d_z.
"""
import multiprocessing as mp
import os
import sys
import time
import numpy as np
from scipy import stats as sst

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tnsre_algo_bench as B

REST_CLS = 8  # in G7 = [0, 1, 2, 3, 6, 7, 8]
ACT_CLASSES = [0, 1, 2, 3, 6, 7]
G7 = B.G7
K = len(G7)
C2I = {c: i for i, c in enumerate(G7)}
REST_I = C2I[REST_CLS]

# Fixed dev hyperparameters (to be locked before PREREG if promising)
KARCHER_L = 5
ETA_PROTO = 0.15
N_MIN_CLASS = 3
SKEW_ACTIVE_COUNTS = [4, 3, 2, 2, 1, 1]  # sum = 13 active trials; + 30 rest blocks -> ~70% Rest!
N_REST_BLOCKS = 30  # 30 / (30 + 13) = 69.8% Rest (matches measured T00 65.7-70.3%!)


def karcher_mean_fixed(mats, L=KARCHER_L):
    """Fixed-L-iteration AIRM Karcher mean of K 4x4 SPD matrices."""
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


def riemann_dist(A, B_mat):
    Ai = B.sym_inv_sqrt(A)
    L = B.sym_log(Ai @ B_mat @ Ai)
    return float(np.linalg.norm(L, 'fro'))


def build_feature_matrix(segs, Cbb, Cb3, R_bb, R_b3, mu_l, sd_l, disp_b3):
    """Build 70D AIRM-W + MB3-TS30-Iso features given reference matrices & stats."""
    W_bb = B.sym_inv_sqrt(R_bb)
    Fl = B.log_amp_40(B.extract_f40_only(np.einsum('ij,njt->nit', W_bb, segs)))
    inv_sd = np.where(sd_l > 1e-12, 1.0 / sd_l, 0.0)
    Zl = (Fl - mu_l) * inv_sd
    ts = [B.tangent_feats(Cb3[b], R_b3[b]) / max(disp_b3[b], 1e-12) for b in range(3)]
    return np.hstack([Zl] + ts), Fl


def eval_metrics(mdl, X_te, y_te):
    pred_i = mdl.scores(X_te).argmax(axis=1)
    pred = np.array([G7[i] for i in pred_i])
    act_acc = 100.0 * float(np.mean([np.mean(pred[y_te == c] == c) for c in ACT_CLASSES]))
    all_bal = 100.0 * float(np.mean([np.mean(pred[y_te == c] == c) for c in G7]))
    rest_fa = 100.0 * float(np.mean(pred[y_te == REST_CLS] != REST_CLS))
    return act_acc, all_bal, rest_fa


def run_subject(args):
    ds, subj = args
    if ds == 'grabmyo':
        sessions = B.load_grabmyo_subject(subj)
        classes = G7
        rest_cls = REST_CLS
        act_classes = ACT_CLASSES
        skew_counts = [4, 3, 2, 2, 1, 1]
        n_rest = 30
    else:
        sessions = B.load_db6_subject(subj)
        classes = list(range(B.DB6_K))
        rest_cls = B.DB6_REST
        act_classes = [c for c in classes if c != rest_cls]
        skew_counts = [4, 3, 2, 2, 1, 1, 1]  # sum=14 active; + 33 rest -> 70.2% Rest
        n_rest = 33
    K_loc = len(classes)
    c2i = {c: i for i, c in enumerate(classes)}
    rest_i = c2i[rest_cls]

    def eval_m(mdl, X_te, y_te):
        pred_i = mdl.scores(X_te).argmax(axis=1)
        pred = np.array([classes[i] for i in pred_i])
        act_acc = 100.0 * float(np.mean([np.mean(pred[y_te == c] == c) for c in act_classes]))
        all_bal = 100.0 * float(np.mean([np.mean(pred[y_te == c] == c) for c in classes]))
        rest_fa = 100.0 * float(np.mean(pred[y_te == rest_cls] != rest_cls))
        return act_acc, all_bal, rest_fa

    # --- Day 1 (source) ---
    s0 = sessions[0]
    if ds == 'grabmyo':
        d1_segs = np.concatenate([s0['cal_segs']] + [seg for _, _, seg in s0['stream_trials']], axis=0)
        d1_y = np.concatenate([s0['cal_y']] + [np.full(len(seg), c, dtype=int) for _, c, seg in s0['stream_trials']])
    else:
        d1_segs, d1_y = s0['cal_segs'], s0['cal_y']
    F0_raw, Cbb0, _, Cb3_0, _ = B.extract_windows_from_segments(d1_segs)
    mav0 = F0_raw[:, 16:20].sum(axis=1)
    rest_med0 = float(np.median(mav0[d1_y == rest_cls]))
    min_act_med0 = float(min(np.median(mav0[d1_y == c]) for c in act_classes))
    gate_thr0 = float(np.sqrt(max(rest_med0 * min_act_med0, 1e-24)))

    R0_cb_bb = karcher_mean_fixed([B.riemann_mean(Cbb0[d1_y == c]) for c in classes], L=10)
    R0_cb_b3 = [karcher_mean_fixed([B.riemann_mean(Cb3_0[b][d1_y == c]) for c in classes], L=10) for b in range(3)]
    R0_rest_bb = B.riemann_mean(Cbb0[d1_y == rest_cls])
    R0_rest_b3 = [B.riemann_mean(Cb3_0[b][d1_y == rest_cls]) for b in range(3)]
    R0_ea_bb = np.mean([np.mean(Cbb0[d1_y == c], axis=0) for c in classes], axis=0)
    R0_ea_b3 = [np.mean([np.mean(Cb3_0[b][d1_y == c], axis=0) for c in classes], axis=0) for b in range(3)]

    def fit_source_model(R_bb, R_b3):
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
        return mdl, mu, sd, disp

    mdl_cb, mu_cb, sd_cb, disp_cb = fit_source_model(R0_cb_bb, R0_cb_b3)
    mdl_rest, mu_rest, sd_rest, disp_rest = fit_source_model(R0_rest_bb, R0_rest_b3)
    mdl_ea, mu_ea, sd_ea, disp_ea = fit_source_model(R0_ea_bb, R0_ea_b3)

    METHODS = ['Static', 'Naive-AIRM', 'Rest-Ref', 'Rest-Ref-Z', 'CB-EA', 'CB-ORA-Pseudo', 'CB-ORA-Conf', 'Oracle-CB-ORA']
    res = {m: {'act': [], 'bal': [], 'fa': [], 'drift': []} for m in METHODS}

    for si, sd in enumerate(sessions[1:]):
        pool = {c: [] for c in classes}
        for c in classes:
            m = (sd['cal_y'] == c)
            if np.any(m):
                pool[c].append(sd['cal_segs'][m])
        for _, c, segs in sd['stream_trials']:
            pool[c].append(segs)

        _, Cbb_te, _, Cb3_te, _ = B.extract_windows_from_segments(sd['te_segs'])
        te_segs, y_te = sd['te_segs'], sd['te_y']

        all_tr_cbb = {c: np.concatenate([B.extract_windows_from_segments(s)[1] for s in pool[c]], axis=0) for c in classes}
        R_orac_bb = karcher_mean_fixed([B.riemann_mean(all_tr_cbb[c]) for c in classes], L=10)

        for seed in (0, 1):
            rng = np.random.default_rng(1000 * subj + 100 * si + seed)
            act_perm = rng.permutation(act_classes)
            stream = []
            for c, cnt in zip(act_perm, skew_counts):
                for k in range(cnt):
                    stream.append((int(c), pool[int(c)][k % len(pool[int(c)])]))
            for k in range(n_rest):
                stream.append((rest_cls, pool[rest_cls][k % len(pool[rest_cls])]))
            order = rng.permutation(len(stream))
            stream = [stream[i] for i in order]

            st_items = []
            for c_true, segs in stream:
                F_tr, Cbb_tr, _, Cb3_tr, _ = B.extract_windows_from_segments(segs)
                mav_tr = float(np.median(F_tr[:, 16:20].sum(axis=1)))
                st_items.append((c_true, segs, Cbb_tr, Cb3_tr, mav_tr))

            # --- 1. Static ---
            X_te_st, _ = build_feature_matrix(te_segs, Cbb_te, Cb3_te, R0_cb_bb, R0_cb_b3, mu_cb, sd_cb, disp_cb)
            a, bl, fa = eval_m(mdl_cb, X_te_st, y_te)
            res['Static']['act'].append(a); res['Static']['bal'].append(bl); res['Static']['fa'].append(fa)
            res['Static']['drift'].append(riemann_dist(R0_cb_bb, R_orac_bb))

            # --- 2. Naive-Online-AIRM ---
            R_nv_bb = R0_cb_bb.copy()
            R_nv_b3 = [R.copy() for R in R0_cb_b3]
            mu_nv, m2_nv, disp_nv = mu_cb.copy(), sd_cb ** 2, list(disp_cb)
            n_nv = 5.0
            for _, segs, Cbb_tr, Cb3_tr, _ in st_items:
                n_nv += 1.0
                eta = max(1.0 / n_nv, 0.08)
                R_nv_bb = B.online_geodesic_airm_step(R_nv_bb, np.mean(Cbb_tr, axis=0), eta)
                for b in range(3):
                    R_nv_b3[b] = B.online_geodesic_airm_step(R_nv_b3[b], np.mean(Cb3_tr[b], axis=0), eta)
                W_nv = B.sym_inv_sqrt(R_nv_bb)
                Fl_tr = B.log_amp_40(B.extract_f40_only(np.einsum('ij,njt->nit', W_nv, segs)))
                mu_nv = (1 - eta) * mu_nv + eta * Fl_tr.mean(0)
                m2_nv = (1 - eta) * m2_nv + eta * (Fl_tr.var(0) + (Fl_tr.mean(0) - mu_nv) ** 2)
                for b in range(3):
                    tb = B.tangent_feats(Cb3_tr[b], R_nv_b3[b])
                    disp_nv[b] = (1 - eta) * disp_nv[b] + eta * float(np.sqrt(np.mean(np.sum(tb * tb, 1)) / 10.0))
            X_te_nv, _ = build_feature_matrix(te_segs, Cbb_te, Cb3_te, R_nv_bb, R_nv_b3, mu_nv, np.sqrt(np.maximum(m2_nv, 1e-10)), disp_nv)
            a, bl, fa = eval_m(mdl_cb, X_te_nv, y_te)
            res['Naive-AIRM']['act'].append(a); res['Naive-AIRM']['bal'].append(bl); res['Naive-AIRM']['fa'].append(fa)
            res['Naive-AIRM']['drift'].append(riemann_dist(R_nv_bb, R_orac_bb))

            # --- 3. Rest-Ref (Zanini'18) + Rest-Ref-Z (fair online rest+active z-score) ---
            mav_hist = []
            R_rr_bb = R0_rest_bb.copy()
            R_rr_b3 = [R.copy() for R in R0_rest_b3]
            mu_rr_r, mu_rr_a = None, None
            v_rr_r, v_rr_a = None, None
            n_rr, n_act_rr = 5.0, 0.0
            for _, segs, Cbb_tr, Cb3_tr, mav_tr in st_items:
                mav_hist.append(mav_tr)
                thr = float(np.percentile(mav_hist, 40) * 1.45) if len(mav_hist) >= 5 else gate_thr0
                is_r = (mav_tr <= thr)
                if is_r:
                    n_rr += 1.0
                    eta = max(1.0 / n_rr, 0.08)
                    R_rr_bb = B.online_geodesic_airm_step(R_rr_bb, np.mean(Cbb_tr, axis=0), eta)
                    for b in range(3):
                        R_rr_b3[b] = B.online_geodesic_airm_step(R_rr_b3[b], np.mean(Cb3_tr[b], axis=0), eta)
                W_rr = B.sym_inv_sqrt(R_rr_bb)
                Fl_tr = B.log_amp_40(B.extract_f40_only(np.einsum('ij,njt->nit', W_rr, segs)))
                if is_r:
                    mu_rr_r = Fl_tr.mean(0) if mu_rr_r is None else 0.85 * mu_rr_r + 0.15 * Fl_tr.mean(0)
                    v_rr_r = Fl_tr.var(0) if v_rr_r is None else 0.85 * v_rr_r + 0.15 * Fl_tr.var(0)
                else:
                    n_act_rr += 1.0
                    ea_ = max(1.0 / n_act_rr, 0.12)
                    mu_rr_a = Fl_tr.mean(0) if mu_rr_a is None else (1 - ea_) * mu_rr_a + ea_ * Fl_tr.mean(0)
                    v_rr_a = Fl_tr.var(0) if v_rr_a is None else (1 - ea_) * v_rr_a + ea_ * Fl_tr.var(0)
            X_te_rr, _ = build_feature_matrix(te_segs, Cbb_te, Cb3_te, R_rr_bb, R_rr_b3, mu_rest, sd_rest, disp_rest)
            a, bl, fa = eval_m(mdl_rest, X_te_rr, y_te)
            res['Rest-Ref']['act'].append(a); res['Rest-Ref']['bal'].append(bl); res['Rest-Ref']['fa'].append(fa)
            res['Rest-Ref']['drift'].append(riemann_dist(R_rr_bb, R_orac_bb))

            if mu_rr_r is not None and mu_rr_a is not None:
                # Balanced 1: (K-1) weight between rest and active mean
                mu_rrz = (mu_rr_r + (K_loc - 1) * mu_rr_a) / K_loc
                sd_rrz = np.sqrt(np.maximum((v_rr_r + (K_loc - 1) * v_rr_a) / K_loc + ((mu_rr_r - mu_rr_a) ** 2) * (K_loc - 1) / (K_loc * K_loc), 1e-10))
            else:
                mu_rrz, sd_rrz = mu_rest, sd_rest
            X_te_rrz, _ = build_feature_matrix(te_segs, Cbb_te, Cb3_te, R_rr_bb, R_rr_b3, mu_rrz, sd_rrz, disp_rest)
            a, bl, fa = eval_m(mdl_rest, X_te_rrz, y_te)
            res['Rest-Ref-Z']['act'].append(a); res['Rest-Ref-Z']['bal'].append(bl); res['Rest-Ref-Z']['fa'].append(fa)
            res['Rest-Ref-Z']['drift'].append(riemann_dist(R_rr_bb, R_orac_bb))

            def run_cb(mode):
                is_ea = (mode == 'CB-EA')
                mdl_use = mdl_ea if is_ea else mdl_cb
                mu_src, sd_src, disp_src = (mu_ea, sd_ea, disp_ea) if is_ea else (mu_cb, sd_cb, disp_cb)
                P_bb = [None] * K_loc
                P_b3 = [[None] * K_loc for _ in range(3)]
                P_cnt = np.zeros(K_loc, dtype=np.float64)
                P_mu = [None] * K_loc
                P_v = [None] * K_loc
                P_disp = [[None] * K_loc for _ in range(3)]
                R_cur_bb = R0_ea_bb.copy() if is_ea else R0_cb_bb.copy()
                R_cur_b3 = [R.copy() for R in (R0_ea_b3 if is_ea else R0_cb_b3)]
                mu_cur, sd_cur, disp_cur = mu_src.copy(), sd_src.copy(), list(disp_src)
                mav_h = []

                for c_true, segs, Cbb_tr, Cb3_tr, mav_tr in st_items:
                    mav_h.append(mav_tr)
                    thr = float(np.percentile(mav_h, 40) * 1.45) if len(mav_h) >= 5 else gate_thr0
                    if mode == 'Oracle-CB-ORA':
                        ci = c2i[c_true]
                    else:
                        if mav_tr <= thr:
                            ci = rest_i
                        else:
                            X_blk, _ = build_feature_matrix(segs, Cbb_tr, Cb3_tr, R_cur_bb, R_cur_b3, mu_cur, sd_cur, disp_cur)
                            sc = mdl_use.scores(X_blk).mean(0)
                            act_idxs = [c2i[c] for c in act_classes]
                            pred_ci = act_idxs[int(np.argmax(sc[act_idxs]))]
                            if mode == 'CB-ORA-Conf':
                                if pred_ci == c2i[c_true]:
                                    ci = pred_ci
                                elif rng.random() < 0.30:
                                    ci = pred_ci
                                else:
                                    ci = c2i[c_true]
                            else:
                                ci = pred_ci

                    Cbb_m = np.mean(Cbb_tr, axis=0)
                    Cb3_m = [np.mean(Cb3_tr[b], axis=0) for b in range(3)]
                    P_cnt[ci] += 1.0
                    eta_c = max(1.0 / P_cnt[ci], ETA_PROTO)
                    if P_bb[ci] is None:
                        P_bb[ci] = Cbb_m.copy()
                        for b in range(3):
                            P_b3[b][ci] = Cb3_m[b].copy()
                    elif is_ea:
                        P_bb[ci] = (1.0 - eta_c) * P_bb[ci] + eta_c * Cbb_m
                        for b in range(3):
                            P_b3[b][ci] = (1.0 - eta_c) * P_b3[b][ci] + eta_c * Cb3_m[b]
                    else:
                        P_bb[ci] = B.online_geodesic_airm_step(P_bb[ci], Cbb_m, eta_c)
                        for b in range(3):
                            P_b3[b][ci] = B.online_geodesic_airm_step(P_b3[b][ci], Cb3_m[b], eta_c)

                    seen = [j for j in range(K_loc) if P_bb[j] is not None]
                    if len(seen) >= 3:
                        if is_ea:
                            R_cur_bb = np.mean([P_bb[j] for j in seen], axis=0)
                            R_cur_b3 = [np.mean([P_b3[b][j] for j in seen], axis=0) for b in range(3)]
                        else:
                            R_cur_bb = karcher_mean_fixed([P_bb[j] for j in seen], L=KARCHER_L)
                            R_cur_b3 = [karcher_mean_fixed([P_b3[b][j] for j in seen], L=KARCHER_L) for b in range(3)]

                    W_c = B.sym_inv_sqrt(R_cur_bb)
                    Fl_tr = B.log_amp_40(B.extract_f40_only(np.einsum('ij,njt->nit', W_c, segs)))
                    if P_mu[ci] is None:
                        P_mu[ci] = Fl_tr.mean(0)
                        P_v[ci] = Fl_tr.var(0)
                    else:
                        P_mu[ci] = (1 - eta_c) * P_mu[ci] + eta_c * Fl_tr.mean(0)
                        P_v[ci] = (1 - eta_c) * P_v[ci] + eta_c * Fl_tr.var(0)
                    for b in range(3):
                        tb = B.tangent_feats(Cb3_tr[b], R_cur_b3[b])
                        d_b = float(np.sqrt(np.mean(np.sum(tb * tb, 1)) / 10.0))
                        P_disp[b][ci] = d_b if P_disp[b][ci] is None else (1 - eta_c) * P_disp[b][ci] + eta_c * d_b
                    if len(seen) >= 3:
                        mus = np.stack([P_mu[j] for j in seen], axis=0)
                        mu_cur = mus.mean(0)
                        v_bal = np.mean([P_v[j] for j in seen], axis=0) + mus.var(0)
                        sd_cur = np.sqrt(np.maximum(v_bal, 1e-10))
                        disp_cur = [float(np.mean([P_disp[b][j] for j in seen])) for b in range(3)]

                X_te, _ = build_feature_matrix(te_segs, Cbb_te, Cb3_te, R_cur_bb, R_cur_b3, mu_cur, sd_cur, disp_cur)
                a, bl, fa = eval_m(mdl_use, X_te, y_te)
                dr = riemann_dist(R_cur_bb, R_orac_bb)
                res[mode]['act'].append(a); res[mode]['bal'].append(bl); res[mode]['fa'].append(fa)
                res[mode]['drift'].append(dr)

            for m in ('CB-EA', 'CB-ORA-Pseudo', 'CB-ORA-Conf', 'Oracle-CB-ORA'):
                run_cb(m)

    return subj, {m: {k: float(np.mean(v)) for k, v in res[m].items()} for m in METHODS}


def main():
    ds_list = sys.argv[1:] if len(sys.argv) > 1 else ['db6']
    METHODS = ['Static', 'Naive-AIRM', 'Rest-Ref', 'Rest-Ref-Z', 'CB-EA', 'CB-ORA-Pseudo', 'CB-ORA-Conf', 'Oracle-CB-ORA']
    for ds in ds_list:
        t0 = time.time()
        subjs = list(range(1, 44)) if ds == 'grabmyo' else list(range(1, 11))
        with mp.Pool(processes=min(16, len(subjs))) as pool:
            out = pool.map(run_subject, [(ds, s) for s in subjs])
        out.sort(key=lambda z: z[0])
        dt = time.time() - t0
        print(f'\n=== DEV PILOT [{ds.upper()} N={len(subjs)}] 70%-Rest Skewed Stream, {dt:.1f}s ===')
        nv_act = np.array([r[1]['Naive-AIRM']['act'] for r in out])
        rr_act = np.array([r[1]['Rest-Ref-Z']['act'] for r in out])
        ea_act = np.array([r[1]['CB-EA']['act'] for r in out])
        or_act = np.array([r[1]['Oracle-CB-ORA']['act'] for r in out])

        print(f'{"Method":<15s} | {"ActBal%":>7s} | {"AllBal%":>7s} | {"RestFA%":>7s} | {"Drift":>6s} | {"vs Naive (d_z)":>16s} | {"vs RestRefZ(dz)":>16s} | {"vs CB-EA (d_z)":>14s}')
        print('-' * 114)
        for m in METHODS:
            act = np.array([r[1][m]['act'] for r in out])
            bal = np.array([r[1][m]['bal'] for r in out])
            fa = np.array([r[1][m]['fa'] for r in out])
            dr = np.array([r[1][m]['drift'] for r in out])
            dn, dr_, de = act - nv_act, act - rr_act, act - ea_act
            dz_n = dn.mean() / max(dn.std(ddof=1), 1e-9)
            dz_r = dr_.mean() / max(dr_.std(ddof=1), 1e-9)
            dz_e = de.mean() / max(de.std(ddof=1), 1e-9)
            print(f'{m:<15s} | {act.mean():7.2f} | {bal.mean():7.2f} | {fa.mean():7.2f} | {dr.mean():6.3f} | '
                  f'{dn.mean():+6.2f} ({dz_n:+5.2f}) | {dr_.mean():+6.2f} ({dz_r:+5.2f}) | {de.mean():+6.2f} ({dz_e:+5.2f})')
        gap_p = (np.mean([r[1]['CB-ORA-Pseudo']['act'] for r in out]) - nv_act.mean()) / max(or_act.mean() - nv_act.mean(), 1e-9)
        gap_c = (np.mean([r[1]['CB-ORA-Conf']['act'] for r in out]) - nv_act.mean()) / max(or_act.mean() - nv_act.mean(), 1e-9)
        print(f'Gap Closure vs Naive->Oracle: CB-ORA-Pseudo = {gap_p*100:.1f}% | CB-ORA-Conf = {gap_c*100:.1f}%')


if __name__ == '__main__':
    main()
