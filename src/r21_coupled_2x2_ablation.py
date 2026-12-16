#!/usr/bin/env python3
"""Mechanistic 2x2 Coupled Ablation + CB-LE-Pseudo Comparison (Phase 2: A2 / B2).

Faithfully models live STM32H753ZI MCU firmware (`src/c/rt_lda.c` range_update() L702-756
and `src/c/ldacal.c` ld_add/ld_fit) with `EIG_FLOOR = 1e-30`, `70-D AIRM-W + MB3-TS30-Iso`,
and exact cumulative hard-range OAS-LDA accumulation (no decay, non-gated active windows only,
never adding Rest to ldacal).

Compares 5 methods on identical held-out evaluation blocks:
  1. (0,0) static          : Frozen Day-1 CB-LE + frozen Day-1 OAS-LDA
  2. (1,0) align_only      : CB-LE-Conf (updates CB-LE prototypes; freezes Day-1 OAS-LDA)
  3. (0,1) clf_only        : OAS-LDA-Conf (freezes Day-1 CB-LE; updates OAS-LDA on confirmed active)
  4. (1,1) coupled_mcu     : Coupled Live-MCU (updates CB-LE AND refits OAS-LDA in whitened frame)
  5.       cb_le_pseudo    : Coupled CB-LE + OAS-LDA driven by high-confidence classifier pseudo-labels
                             (posterior >= 0.80, NO robot confirmation; tests pseudo-label circularity)

Datasets (strictly separated roles; NO confirmatory p-values):
  (a) T00_d1_S -> T00_d2_S (/mnt/d/selftest_data/T00):
      n=1 same-day 25-min re-donning engineering validation, natural 72.3% Rest.
  (b) Kyranou N=8 (/mnt/d/kyranou):
      primary_sym [0,2,4,6] & asym_4ch [0,1,4,5], AllPos + P5->P5, 50 Hz notch, natural 16.7% Rest.
      Explicitly labeled: exploratory post-hoc mechanistic 2x2 decomposition (two-sided t-interval
      95% CIs, df=7, t=2.364624; ZERO confirmatory p-values).

Metrics:
  - Active Balanced Accuracy (%)
  - Frozen S7 FA/min (activity gate + k_act=5 latch + k_rest=2 stop)
  - FA / 1,000 s Rest (= FA/min * 1000 / 60, aligned with IROS 2026 NeuroCommitSSM)

Output JSON: results/tnsre_r21/r21_2x2_ablation_results.json
"""
import json
import os
import sys
import time
import numpy as np
from scipy.stats import chi2

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)

import tnsre_algo_bench as B  # noqa: E402
import r21_t00_eval as T00  # noqa: E402
import r21_kyranou_eval as KYR  # noqa: E402

EIG_FLOOR = 1e-30
PSEUDO_CONF_THR = 0.80
METHODS = (
    'static',
    'align_only',
    'clf_only',
    'coupled_mcu',
    'cb_le_pseudo',
)
METHOD_LABELS = {
    'static': '(0,0) Static',
    'align_only': '(1,0) Align-Only (CB-LE-Conf)',
    'clf_only': '(0,1) Classifier-Only (OAS-LDA-Conf)',
    'coupled_mcu': '(1,1) Coupled Live-MCU (CB-LE+OAS-LDA)',
    'cb_le_pseudo': 'CB-LE-Pseudo (High-Conf, No Robot Conf)',
}


def sym_log_floor(M):
    w, V = np.linalg.eigh(M)
    w = np.maximum(w, EIG_FLOOR)
    return (V * np.log(w)) @ V.T


def py_reg4(C):
    return C + (1e-4 * float(np.trace(C)) + 1e-15) * np.eye(4)


def log_eucl_inv_sqrt(log_mats):
    return B.sym_exp(-0.5 * np.mean(log_mats, axis=0))


def build_70d(segs, Cb3, Rinv, mu, sd, disp):
    Fl = B.log_amp_40(B.extract_f40_only(np.einsum('ij,njt->nit', Rinv[0], segs)))
    inv_sd = np.where(sd > 1e-12, 1.0 / sd, 0.0)
    Zl = (Fl - mu) * inv_sd
    ts = []
    for b in range(3):
        out = np.empty((len(segs), 10), dtype=np.float64)
        Ri = Rinv[1 + b]
        for i, C in enumerate(Cb3[b]):
            L = sym_log_floor(Ri @ py_reg4(C) @ Ri)
            out[i] = L[B.UPPER_I, B.UPPER_J] * B.UPPER_W
        ts.append(out / max(disp[b], 1e-12))
    return np.hstack([Zl] + ts)


def softmax_1d(x):
    z = x - float(np.max(x))
    e = np.exp(np.clip(z, -60.0, 0.0))
    return e / max(float(np.sum(e)), 1e-30)


def fa_per_1000s(fa_min):
    return float(fa_min) * (1000.0 / 60.0)


def fit_day1_source(d1_segs, d1_Cbb, d1_Cb3, d1_y, classes):
    L0_bb = [np.mean([sym_log_floor(py_reg4(C)) for C in d1_Cbb[d1_y == c]], axis=0) for c in classes]
    L0_b3 = [
        [np.mean([sym_log_floor(py_reg4(C)) for C in d1_Cb3[b][d1_y == c]], axis=0) for c in classes]
        for b in range(3)
    ]
    R0 = [log_eucl_inv_sqrt(L0_bb)] + [log_eucl_inv_sqrt(L0_b3[b]) for b in range(3)]

    Fl = B.log_amp_40(B.extract_f40_only(np.einsum('ij,njt->nit', R0[0], d1_segs)))
    c_mus = np.stack([Fl[d1_y == c].mean(0) for c in classes], axis=0)
    mu0, sd0 = c_mus.mean(0), Fl.std(0)
    disp0, ts_all = [], []
    for b in range(3):
        out = np.empty((len(d1_segs), 10), dtype=np.float64)
        Ri = R0[1 + b]
        for i, C in enumerate(d1_Cb3[b]):
            L = sym_log_floor(Ri @ py_reg4(C) @ Ri)
            out[i] = L[B.UPPER_I, B.UPPER_J] * B.UPPER_W
        d_b = float(np.sqrt(np.mean(np.sum(out * out, 1)) / 10.0))
        disp0.append(d_b)
        ts_all.append(out / max(d_b, 1e-12))
    inv_sd = np.where(sd0 > 1e-12, 1.0 / sd0, 0.0)
    X0 = np.hstack([(Fl - mu0) * inv_sd] + ts_all)
    # Exact MCU ldacal.c cumulative hard-range OAS-LDA (decay=1.0 -> pure ld_add + ld_fit)
    mdl0 = B.OnlineOasLDA(70, classes, decay=1.0)
    mdl0.add(X0, d1_y)
    mdl0.fit()
    return mdl0, R0, mu0, sd0, disp0


def run_online_method(
    method,
    stream_items,
    mdl0,
    R0,
    mu0,
    sd0,
    disp0,
    gate_thr,
    classes,
    rest_cls,
    seed=2026,
):
    """Run one of the 5 methods causally over stream_items: [(c_true, segs, Cbb, Cb3, mav), ...].

    Matches live MCU `rt_lda.c` range_update() L702-756 & `ldacal.c` ld_add/ld_fit:
      - Gated Rest segments update CB-LE Rest prototype ONLY (never ld_add).
      - Confirmed active segments update:
          * align_only  : CB-LE prototypes only (frozen Day-1 OAS-LDA)
          * clf_only    : ld_add(non-gated active windows) + ld_fit() only (frozen Day-1 CB-LE)
          * coupled_mcu : ld_add(non-gated active windows) + CB-LE prototype update + ld_fit()
          * cb_le_pseudo: same coupled update, but driven strictly by classifier high-confidence
                          pseudo-label (posterior >= PSEUDO_CONF_THR) with ZERO robot confirmation.
    """
    K = len(classes)
    c2i = {c: i for i, c in enumerate(classes)}
    rest_i = c2i[rest_cls]

    mdl = mdl0.copy()
    Rinv = [R.copy() for R in R0]
    mu = mu0.copy()
    sd = sd0.copy()
    disp = list(disp0)

    if method == 'static':
        return mdl, Rinv, mu, sd, disp, {'act_attempts': 0, 'act_updates': 0, 'fallback_segs': len(stream_items), 'total_segs': len(stream_items)}

    do_align = method in ('align_only', 'coupled_mcu', 'cb_le_pseudo')
    do_clf = method in ('clf_only', 'coupled_mcu', 'cb_le_pseudo')
    is_pseudo = (method == 'cb_le_pseudo')

    rng = np.random.default_rng(seed)
    P_spd = [[None] * K for _ in range(4)]
    P_cnt = np.zeros(K, dtype=np.float64)
    P_mu, P_v = [None] * K, [None] * K
    P_disp = [[None] * K for _ in range(3)]

    act_attempts = 0
    act_updates = 0
    fallback_segs = 0

    for c_true, segs, Cbb_t, Cb3_t, mav_t in stream_items:
        seen_cnt = int(np.sum(P_cnt > 0))
        if do_align and seen_cnt < 3:
            fallback_segs += 1
        if c_true != rest_cls:
            act_attempts += 1

        med_mav = float(np.median(mav_t))
        is_rest_seg = (med_mav < gate_thr)

        if is_rest_seg:
            ci = rest_i
            update_clf_now = False
            update_align_now = do_align
            sel_mask = np.ones(len(segs), dtype=bool)
        else:
            Xt = build_70d(segs, Cb3_t, Rinv, mu, sd, disp)
            sc = mdl.scores(Xt).mean(0)
            pred_i = int(np.argmax(sc))
            if pred_i == rest_i:
                # MNAR: active attempt decoded as Rest -> no robot command, no active confirmation
                ci = rest_i
                update_clf_now = False
                update_align_now = do_align
                sel_mask = np.ones(len(segs), dtype=bool)
            elif is_pseudo:
                probs = softmax_1d(sc)
                if float(probs[pred_i]) >= PSEUDO_CONF_THR:
                    ci = pred_i
                    act_updates += 1
                    sel_mask = (mav_t >= gate_thr)
                    update_clf_now = do_clf and bool(np.any(sel_mask))
                    update_align_now = do_align and bool(np.any(sel_mask))
                else:
                    ci = None
                    update_clf_now = False
                    update_align_now = False
                    sel_mask = None
            else:
                # Robot-confirmed active segment (with 30% confirmation-error / imperfect-hindsight rate
                # on misclassified active commands, matching r21_t00_eval.py & r21_kyranou_eval.py)
                act_updates += 1
                if pred_i == c2i[c_true]:
                    ci = pred_i
                elif rng.random() < 0.30:
                    ci = pred_i
                else:
                    ci = c2i[c_true]
                # Match rt_lda.c L721: if (s_range_cls[e] != LD_CLASSES - 1 && g) continue;
                sel_mask = (mav_t >= gate_thr)
                update_clf_now = do_clf and bool(np.any(sel_mask))
                update_align_now = do_align and bool(np.any(sel_mask))

        # 1) OAS-LDA hard-range accumulation in current whitened frame (matching rt_lda.c L723)
        if update_clf_now and ci is not None and ci != rest_i:
            X_add = Xt[sel_mask]
            y_add = np.full(len(X_add), classes[ci], dtype=int)
            mdl.add(X_add, y_add)

        # 2) CB-LE prototype update (matching rt_lda.c L725-752)
        if update_align_now and ci is not None:
            segs_u = segs[sel_mask]
            Cbb_u = Cbb_t[sel_mask]
            Cb3_u = [Cb3_t[b][sel_mask] for b in range(3)]
            P_cnt[ci] += 1.0
            eta = max(1.0 / P_cnt[ci], 0.15)
            covs_m = [np.mean(Cbb_u, axis=0)] + [np.mean(Cb3_u[b], axis=0) for b in range(3)]
            for m in range(4):
                val = sym_log_floor(py_reg4(covs_m[m]))
                P_spd[m][ci] = val.copy() if P_spd[m][ci] is None else (1.0 - eta) * P_spd[m][ci] + eta * val

            seen = [j for j in range(K) if P_cnt[j] > 0]
            if len(seen) >= K:  # CORRECTION 2026-12-17: all Day-1 classes (was >= 3)
                Rinv = [log_eucl_inv_sqrt([P_spd[m][j] for j in seen]) for m in range(4)]

            Fl_t = B.log_amp_40(B.extract_f40_only(np.einsum('ij,njt->nit', Rinv[0], segs_u)))
            P_mu[ci] = Fl_t.mean(0) if P_mu[ci] is None else (1.0 - eta) * P_mu[ci] + eta * Fl_t.mean(0)
            P_v[ci] = Fl_t.var(0) if P_v[ci] is None else (1.0 - eta) * P_v[ci] + eta * Fl_t.var(0)
            for b in range(3):
                Ri = Rinv[1 + b]
                ts_b = np.array([
                    sym_log_floor(Ri @ py_reg4(C) @ Ri)[B.UPPER_I, B.UPPER_J] * B.UPPER_W
                    for C in Cb3_u[b]
                ])
                db = float(np.sqrt(np.mean(np.sum(ts_b ** 2, 1)) / 10.0))
                P_disp[b][ci] = db if P_disp[b][ci] is None else (1.0 - eta) * P_disp[b][ci] + eta * db
            if len(seen) >= K:  # CORRECTION 2026-12-17: all Day-1 classes (was >= 3)
                mus = np.stack([P_mu[j] for j in seen], axis=0)
                mu = mus.mean(0)
                sd = np.sqrt(np.maximum(np.mean([P_v[j] for j in seen], axis=0) + mus.var(0), 1e-10))
                disp = [float(np.mean([P_disp[b][j] for j in seen])) for b in range(3)]

        # 3) OAS-LDA refit after range_update (matching rt_lda.c L756)
        if update_clf_now and ci is not None and ci != rest_i:
            mdl.fit()

    diag = {
        'act_attempts': act_attempts,
        'act_updates': act_updates,
        'update_rate_pct': round(100.0 * act_updates / max(act_attempts, 1), 1),
        'fallback_segs': fallback_segs,
        'total_segs': len(stream_items),
        'fallback_pct': round(100.0 * fallback_segs / max(len(stream_items), 1), 1),
    }
    return mdl, Rinv, mu, sd, disp, diag


def run_t00_ablation(root='/mnt/d/selftest_data/T00'):
    print('\n=== (a) T00_d1_S -> T00_d2_S (n=1 engineering validation, same-day 25-min re-donning) ===', flush=True)
    Xf1, cal1, _, _ = T00.load_t00_day(root, 'T00_d1_S')
    Xf2, _, probe2, task2 = T00.load_t00_day(root, 'T00_d2_S')

    def segs_of(Xf, wids):
        return np.stack([Xf[:, w * T00.STEP:w * T00.STEP + T00.WIN] for w in wids], axis=0)

    d1_segs = np.concatenate([segs_of(Xf1, w) for _, w in cal1], axis=0)
    d1_y = np.concatenate([np.full(len(w), c, dtype=int) for c, w in cal1])
    F1_raw, Cbb1, _, Cb3_1, _ = B.extract_windows_from_segments(d1_segs)
    mav1 = F1_raw[:, 16:20].sum(axis=1)
    gate_thr1 = 0.5 * float(np.median(mav1[d1_y != T00.REST_CLS]))

    mdl0, R0, mu0, sd0, disp0 = fit_day1_source(d1_segs, Cbb1, Cb3_1, d1_y, T00.CL)

    task_items = []
    n_rest_w, n_tot_w = 0, 0
    for c_true, wids in task2:
        segs = segs_of(Xf2, wids)
        F_t, Cbb_t, _, Cb3_t, _ = B.extract_windows_from_segments(segs)
        mav_t = F_t[:, 16:20].sum(axis=1)
        n_tot_w += len(wids)
        if c_true == T00.REST_CLS:
            n_rest_w += len(wids)
        task_items.append((c_true, segs, Cbb_t, Cb3_t, mav_t))

    probe_items = []
    for c_true, wids in probe2:
        segs = segs_of(Xf2, wids)
        F_p, Cbb_p, _, Cb3_p, _ = B.extract_windows_from_segments(segs)
        mav_p = F_p[:, 16:20].sum(axis=1)
        probe_items.append((c_true, segs, Cb3_p, mav_p, wids))

    nat_rest_pct = round(100.0 * n_rest_w / max(n_tot_w, 1), 1)
    print(f'T00_d2_S natural stream: {len(task_items)} segs, {n_tot_w} windows, Rest={nat_rest_pct:.1f}%', flush=True)

    def score_t00(mdl, Rinv, mu, sd, disp):
        act_block_accs = {c: [] for c in T00.ACT_CL}
        rest_preds, rest_gates, rest_wids = [], [], []
        for c_true, segs, Cb3_p, mav_p, wids in probe_items:
            Xp = build_70d(segs, Cb3_p, Rinv, mu, sd, disp)
            pi = mdl.scores(Xp).argmax(axis=1)
            g = (mav_p < gate_thr1)
            pred_c = np.where(g, T00.REST_CLS, np.array([T00.CL[i] for i in pi]))
            if c_true in T00.ACT_CL:
                act_block_accs[c_true].append(100.0 * float(np.mean(pred_c == c_true)))
            else:
                rest_preds.extend(pi.tolist())
                rest_gates.extend(g.tolist())
                rest_wids.extend(wids.tolist())
        for c_true, segs, _, Cb3_t, mav_t in task_items:
            if c_true == T00.REST_CLS:
                Xt = build_70d(segs, Cb3_t, Rinv, mu, sd, disp)
                pi = mdl.scores(Xt).argmax(axis=1)
                g = (mav_t < gate_thr1)
                rest_preds.extend(pi.tolist())
                rest_gates.extend(g.tolist())
                rest_wids.extend(range(len(mav_t)))
        all_blk = np.array([v for c in T00.ACT_CL for v in act_block_accs[c]], dtype=np.float64)
        act_bal = float(np.mean([np.mean(act_block_accs[c]) for c in T00.ACT_CL]))
        ci_lo, ci_hi = T00.block_bootstrap_ci(all_blk)
        fa_min, fa_n, dur_m = T00.frozen_s7_fa_per_min(rest_preds, rest_gates, rest_wids, k_act=5, k_rest=2)
        p_lo, p_hi = T00.poisson_ci_per_min(fa_n, dur_m)
        return {
            'act_bal_pct': round(act_bal, 2),
            'act_bal_boot95': [round(ci_lo, 2), round(ci_hi, 2)],
            'fa_per_min': round(fa_min, 2),
            'fa_events': int(fa_n),
            'rest_dur_min': round(dur_m, 2),
            'fa_min_poisson95': [round(p_lo, 2), round(p_hi, 2)],
            'fa_per_1000s_rest': round(fa_per_1000s(fa_min), 2),
            'fa_1000s_poisson95': [round(fa_per_1000s(p_lo), 2), round(fa_per_1000s(p_hi), 2)],
            '_blks': all_blk,
        }

    results = {}
    blks = {}
    for m in METHODS:
        mdl, Rinv, mu, sd, disp, diag = run_online_method(
            m, task_items, mdl0, R0, mu0, sd0, disp0, gate_thr1, T00.CL, T00.REST_CLS, seed=2026
        )
        sc = score_t00(mdl, Rinv, mu, sd, disp)
        blks[m] = sc.pop('_blks')
        sc['diag'] = diag
        results[m] = sc

    # Paired diffs vs Static & 2x2 factorial decomposition
    diffs = {}
    for m in METHODS:
        if m == 'static':
            continue
        d_arr = blks[m] - blks['static']
        d_lo, d_hi = T00.block_bootstrap_ci(d_arr)
        diffs[f'{m}_minus_static'] = {
            'diff_pp': round(results[m]['act_bal_pct'] - results['static']['act_bal_pct'], 2),
            'boot95': [round(d_lo, 2), round(d_hi, 2)],
        }
    d_cp_ps = blks['coupled_mcu'] - blks['cb_le_pseudo']
    d_lo, d_hi = T00.block_bootstrap_ci(d_cp_ps)
    diffs['coupled_mcu_minus_cb_le_pseudo'] = {
        'diff_pp': round(results['coupled_mcu']['act_bal_pct'] - results['cb_le_pseudo']['act_bal_pct'], 2),
        'boot95': [round(d_lo, 2), round(d_hi, 2)],
    }
    # 2x2 decomposition:
    # Align main = 0.5*((1,0)-(0,0) + (1,1)-(0,1))
    # Clf   main = 0.5*((0,1)-(0,0) + (1,1)-(1,0))
    # Interaction = ((1,1)-(1,0)) - ((0,1)-(0,0))
    y00 = results['static']['act_bal_pct']
    y10 = results['align_only']['act_bal_pct']
    y01 = results['clf_only']['act_bal_pct']
    y11 = results['coupled_mcu']['act_bal_pct']
    factorial_2x2 = {
        'align_main_pp': round(0.5 * ((y10 - y00) + (y11 - y01)), 2),
        'clf_main_pp': round(0.5 * ((y01 - y00) + (y11 - y10)), 2),
        'interaction_pp': round((y11 - y10) - (y01 - y00), 2),
    }

    print(f'{"Method":<40s} | {"ActBal% (Boot 95% CI)":<23s} | {"S7 FA/min":>9s} | {"FA/1000s":>8s} | {"vs Static":>9s}', flush=True)
    print('-' * 102, flush=True)
    for m in METHODS:
        r = results[m]
        dstr = '   ref   ' if m == 'static' else f'{r["act_bal_pct"] - y00:+6.2f} pp'
        print(
            f'{METHOD_LABELS[m]:<40s} | {r["act_bal_pct"]:5.2f}% [{r["act_bal_boot95"][0]:5.2f},{r["act_bal_boot95"][1]:5.2f}] | '
            f'{r["fa_per_min"]:6.2f}/m  | {r["fa_per_1000s_rest"]:8.2f} | {dstr}',
            flush=True,
        )

    return {
        'role': 'engineering_validation_n1_same_day_redonning',
        'disclosure': 'T00_d1_S -> T00_d2_S (25 min same-day re-donning, n=1, 4 target muscles); descriptive only, NO subject-level p-values.',
        'natural_rest_pct': nat_rest_pct,
        'eig_floor': EIG_FLOOR,
        'pseudo_conf_thr': PSEUDO_CONF_THR,
        'methods': results,
        'paired_diffs': diffs,
        'factorial_2x2': factorial_2x2,
    }


def eval_kyranou_pair(src_items, adapt_items, test_items, seed=2026):
    d1_segs = np.concatenate([x[2] for x in src_items], axis=0)
    d1_Cbb = np.concatenate([x[3] for x in src_items], axis=0)
    d1_Cb3 = [np.concatenate([x[4][b] for x in src_items], axis=0) for b in range(3)]
    d1_mav = np.concatenate([x[5] for x in src_items], axis=0)
    d1_y = np.concatenate([np.full(len(x[2]), x[1], dtype=int) for x in src_items])
    gate_thr = 0.5 * float(np.median(d1_mav[d1_y != KYR.REST_CLS]))

    mdl0, R0, mu0, sd0, disp0 = fit_day1_source(d1_segs, d1_Cbb, d1_Cb3, d1_y, KYR.CL)
    stream_items = [(x[1], x[2], x[3], x[4], x[5]) for x in adapt_items]

    def score_test(mdl, Rinv, mu, sd, disp):
        by_c = {c: [] for c in KYR.ACT_CL}
        fa_events, rest_dur_w = 0, 0
        for _pos, c_true, segs, _cbb, Cb3, mav in test_items:
            Xt = build_70d(segs, Cb3, Rinv, mu, sd, disp)
            pi = mdl.scores(Xt).argmax(axis=1)
            g = (mav < gate_thr)
            pred_c = np.where(g, KYR.REST_CLS, np.array([KYR.CL[i] for i in pi]))
            if c_true in KYR.ACT_CL:
                by_c[c_true].append(100.0 * float(np.mean(pred_c == c_true)))
            else:
                rest_dur_w += len(pred_c)
                latched, rc, rn = KYR.REST_CLS, -1, 0
                for pc in pred_c:
                    pc = int(pc)
                    if pc == rc:
                        rn += 1
                    else:
                        rc, rn = pc, 1
                    need = 2 if pc == KYR.REST_CLS else 5
                    if rn >= need and pc != latched:
                        if pc != KYR.REST_CLS:
                            fa_events += 1
                        latched = pc
        act_bal = float(np.mean([np.mean(by_c[c]) for c in KYR.ACT_CL if by_c[c]]))
        fa_min = fa_events / max(rest_dur_w * (KYR.STEP / KYR.FS) / 60.0, 1e-9)
        return act_bal, fa_min, fa_per_1000s(fa_min)

    out = {}
    for m in METHODS:
        mdl, Rinv, mu, sd, disp, _ = run_online_method(
            m, stream_items, mdl0, R0, mu0, sd0, disp0, gate_thr, KYR.CL, KYR.REST_CLS, seed=seed
        )
        out[m] = score_test(mdl, Rinv, mu, sd, disp)
    return out


def summarize_kyranou_view(acc_by_m, fa_by_m, fa1k_by_m):
    methods_sum = {}
    for m in METHODS:
        am, alo, ahi = KYR.mean_ci95(acc_by_m[m])
        fm, flo, fhi = KYR.mean_ci95(fa_by_m[m])
        f1k, f1lo, f1hi = KYR.mean_ci95(fa1k_by_m[m])
        methods_sum[m] = {
            'act_bal_mean': round(am, 2),
            'act_bal_ci95_t': [round(alo, 2), round(ahi, 2)],
            'fa_per_min_mean': round(fm, 2),
            'fa_per_min_ci95_t': [round(flo, 2), round(fhi, 2)],
            'fa_per_1000s_mean': round(f1k, 2),
            'fa_per_1000s_ci95_t': [round(f1lo, 2), round(f1hi, 2)],
        }
    diffs = {}
    for m in METHODS:
        if m == 'static':
            continue
        d = np.array(acc_by_m[m]) - np.array(acc_by_m['static'])
        dm, dlo, dhi = KYR.mean_ci95(d)
        diffs[f'{m}_minus_static'] = {
            'mean_pp': round(dm, 2),
            'ci95_t': [round(dlo, 2), round(dhi, 2)],
            'wins': f'{int(np.sum(d > 0))}/{len(d)}',
        }
    d_cp_ps = np.array(acc_by_m['coupled_mcu']) - np.array(acc_by_m['cb_le_pseudo'])
    dm, dlo, dhi = KYR.mean_ci95(d_cp_ps)
    diffs['coupled_mcu_minus_cb_le_pseudo'] = {
        'mean_pp': round(dm, 2),
        'ci95_t': [round(dlo, 2), round(dhi, 2)],
        'wins': f'{int(np.sum(d_cp_ps > 0))}/{len(d_cp_ps)}',
    }
    d_cp_al = np.array(acc_by_m['coupled_mcu']) - np.array(acc_by_m['align_only'])
    dm, dlo, dhi = KYR.mean_ci95(d_cp_al)
    diffs['coupled_mcu_minus_align_only'] = {
        'mean_pp': round(dm, 2),
        'ci95_t': [round(dlo, 2), round(dhi, 2)],
        'wins': f'{int(np.sum(d_cp_al > 0))}/{len(d_cp_al)}',
    }
    # 2x2 factorial effects per subject -> two-sided t-interval 95% CI
    a00 = np.array(acc_by_m['static'])
    a10 = np.array(acc_by_m['align_only'])
    a01 = np.array(acc_by_m['clf_only'])
    a11 = np.array(acc_by_m['coupled_mcu'])
    align_main = 0.5 * ((a10 - a00) + (a11 - a01))
    clf_main = 0.5 * ((a01 - a00) + (a11 - a10))
    inter = (a11 - a10) - (a01 - a00)
    am_m, am_lo, am_hi = KYR.mean_ci95(align_main)
    cm_m, cm_lo, cm_hi = KYR.mean_ci95(clf_main)
    in_m, in_lo, in_hi = KYR.mean_ci95(inter)
    factorial = {
        'align_main_pp': round(am_m, 2),
        'align_main_ci95_t': [round(am_lo, 2), round(am_hi, 2)],
        'clf_main_pp': round(cm_m, 2),
        'clf_main_ci95_t': [round(cm_lo, 2), round(cm_hi, 2)],
        'interaction_pp': round(in_m, 2),
        'interaction_ci95_t': [round(in_lo, 2), round(in_hi, 2)],
    }
    return {'methods': methods_sum, 'paired_diffs': diffs, 'factorial_2x2': factorial}


def run_kyranou_subset(data_root, label, channels):
    t0 = time.monotonic()
    print(f'\n=== (b) Kyranou N=8 [{label}] ch={list(channels)} (EXPLORATORY post-hoc mechanistic 2x2) ===', flush=True)
    all_acc = {m: [] for m in METHODS}
    all_fa = {m: [] for m in METHODS}
    all_fa1k = {m: [] for m in METHODS}
    p5_acc = {m: [] for m in METHODS}
    p5_fa = {m: [] for m in METHODS}
    p5_fa1k = {m: [] for m in METHODS}
    rest_fracs = []
    per_subj = {}

    for p in range(1, 9):
        d1_b1 = KYR.load_block(data_root, p, 1, 1, channels)
        d1_b2 = KYR.load_block(data_root, p, 1, 2, channels)
        d2_b1 = KYR.load_block(data_root, p, 2, 1, channels)
        d2_b2 = KYR.load_block(data_root, p, 2, 2, channels)
        d1_all = d1_b1 + d1_b2
        rest_fracs.append(100.0 * sum(1 for x in (d2_b1 + d2_b2) if x[1] == KYR.REST_CLS) / len(d2_b1 + d2_b2))

        r_all = eval_kyranou_pair(d1_all, d2_b1, d2_b2, seed=4026 + p * 10)
        src_p5 = [x for x in d1_all if x[0] == 5]
        adp_p5 = [x for x in d2_b1 if x[0] == 5]
        tst_p5 = [x for x in d2_b2 if x[0] == 5]
        r_p5 = eval_kyranou_pair(src_p5, adp_p5, tst_p5, seed=2026 + p * 10 + 5)

        per_subj[f'P{p}'] = {
            'all_pos_act_bal': {m: round(r_all[m][0], 2) for m in METHODS},
            'all_pos_fa_min': {m: round(r_all[m][1], 2) for m in METHODS},
            'p5_act_bal': {m: round(r_p5[m][0], 2) for m in METHODS},
            'p5_fa_min': {m: round(r_p5[m][1], 2) for m in METHODS},
        }
        for m in METHODS:
            all_acc[m].append(r_all[m][0])
            all_fa[m].append(r_all[m][1])
            all_fa1k[m].append(r_all[m][2])
            p5_acc[m].append(r_p5[m][0])
            p5_fa[m].append(r_p5[m][1])
            p5_fa1k[m].append(r_p5[m][2])

        print(
            f'  [{label}] P{p} AllPos: Static={r_all["static"][0]:.2f}% Align={r_all["align_only"][0]:.2f}% '
            f'Clf={r_all["clf_only"][0]:.2f}% Coupled={r_all["coupled_mcu"][0]:.2f}% '
            f'Pseudo={r_all["cb_le_pseudo"][0]:.2f}% | '
            f'P5: Static={r_p5["static"][0]:.2f}% Coupled={r_p5["coupled_mcu"][0]:.2f}%',
            flush=True,
        )

    all_sum = summarize_kyranou_view(all_acc, all_fa, all_fa1k)
    p5_sum = summarize_kyranou_view(p5_acc, p5_fa, p5_fa1k)

    for vname, vsum in (('AllPos', all_sum), ('P5->P5', p5_sum)):
        print(f'\n  --- [{label}] {vname} Summary (N=8, two-sided t-interval 95% CI, df=7; NO p-values) ---', flush=True)
        for m in METHODS:
            r = vsum['methods'][m]
            d_str = 'ref' if m == 'static' else f'{vsum["paired_diffs"][f"{m}_minus_static"]["mean_pp"]:+.2f} pp {vsum["paired_diffs"][f"{m}_minus_static"]["ci95_t"]} ({vsum["paired_diffs"][f"{m}_minus_static"]["wins"]})'
            print(
                f'    {METHOD_LABELS[m]:<40s} | {r["act_bal_mean"]:5.2f}% {r["act_bal_ci95_t"]} | '
                f'FA={r["fa_per_min_mean"]:.2f}/m ({r["fa_per_1000s_mean"]:.1f}/1000s) | vs Static: {d_str}',
                flush=True,
            )

    return {
        'role': 'exploratory_post_hoc_mechanistic_2x2_decomposition',
        'disclosure': 'Exploratory post-hoc mechanistic 2x2 decomposition on Kyranou N=8 (50 Hz notch, natural 16.7% Rest); two-sided t-interval 95% CIs (df=7, t=2.364624), ZERO confirmatory p-values.',
        'subset': label,
        'channels': list(channels),
        'natural_rest_pct': round(float(np.mean(rest_fracs)), 1),
        'elapsed_s': round(time.monotonic() - t0, 1),
        'all_pos': all_sum,
        'p5_same_pos': p5_sum,
        'per_subject': per_subj,
    }


def main():
    t_start = time.monotonic()
    out = {
        'meta': {
            'script': 'src/r21_coupled_2x2_ablation.py',
            'description': 'Mechanistic 2x2 Coupled Ablation (CB-LE x OAS-LDA) + CB-LE-Pseudo comparison matching live STM32H753ZI MCU range_update()',
            'eig_floor': EIG_FLOOR,
            'pseudo_conf_thr': PSEUDO_CONF_THR,
            'oas_lda_mode': 'exact_mcu_cumulative_hard_range_no_decay_non_gated_active_only',
            'fa_metrics': ['S7 FA/min (gate + k_act=5 + k_rest=2)', 'FA / 1,000 s Rest (= FA/min * 1000/60)'],
            'methods': METHOD_LABELS,
        },
        't00': run_t00_ablation('/mnt/d/selftest_data/T00'),
        'kyranou': {
            'primary_sym': run_kyranou_subset('/mnt/d/kyranou', 'primary_sym', (0, 2, 4, 6)),
            'asym_4ch': run_kyranou_subset('/mnt/d/kyranou', 'asym_4ch', (0, 1, 4, 5)),
        },
    }
    out['meta']['total_elapsed_s'] = round(time.monotonic() - t_start, 1)

    out_path = os.path.join(REPO, 'results', 'tnsre_r21', 'r21_2x2_ablation_results.json')
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, 'w', encoding='utf-8') as f:
        json.dump(out, f, indent=2)
    print(f'\nSaved complete 2x2 ablation JSON to {out_path} ({out["meta"]["total_elapsed_s"]} s)', flush=True)


if __name__ == '__main__':
    main()
