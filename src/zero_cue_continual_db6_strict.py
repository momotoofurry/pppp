#!/usr/bin/env python3
"""Reviewer-Proof Strict Benchmark on NinaPro DB6 (10 subj x 10 sessions, 4ch [0,2,4,6], 8 classes):
  1. Strictly CAUSAL Online Geometric Alignment (Online Log-Euclidean SPD mean + Welford z-score;
     ZERO peeking at future trials within a session!).
  2. Dual Evaluation:
     - Cold-Start (BEFORE session s updates): measures true cross-day memory retention.
     - Post-Stream (AFTER session s zero-cue task stream): measures same-session self-healing.
  3. Severe Noise Stress Test (e = 0%, 20%, 40% wrong robot hindsight feedback) comparing
     Unanchored Hindsight vs AR-RHCL (Anchor-Regularized Margin-Gated Hindsight) vs Supervised Cue1.

Usage (in rf-emg container):
  python3 -u src/zero_cue_continual_db6_strict.py --db6 /db6 --jobs 5 --out results/zero_cue_db6_strict.txt
"""
import argparse
import os
import sys
import time

os.environ.setdefault('OMP_NUM_THREADS', '1')
os.environ.setdefault('OPENBLAS_NUM_THREADS', '1')

import numpy as np
from joblib import Parallel, delayed
from scipy import stats as sst

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import zero_cue_continual_db6 as ZC  # noqa: E402


class CausalOnlineAligner:
    """Strictly causal O(1)-memory MCU-feasible Log-Euclidean SPD + Welford z-score tracker.
    Initialized with a gentle prior from Day-1 (prior_n windows) so frame 1 of a new donning
    works immediately, then adapts causally as each unlabeled trial arrives (no future peeking).
    """
    def __init__(self, prior_n=20.0):
        self.prior_n = float(prior_n)
        self.reset_from_day1_stats = None

    def fit_day1(self, F_log, covs):
        # Day-1 Log-Euclidean mean & z-score stats
        L_mean = np.mean([ZC.sym_log(C) for C in covs], axis=0)
        R_d1 = ZC.sym_exp(L_mean)
        TS = ZC.tangent_feats(covs, R_d1)
        X50 = np.hstack([F_log, TS])
        mu = X50.mean(axis=0)
        var = X50.var(axis=0)
        self.d1 = (L_mean, mu, var)
        self.start_new_donning()
        return self.transform_batch(F_log, covs)

    def start_new_donning(self):
        L0, mu0, var0 = self.d1
        self.n_cov = self.prior_n
        self.L_sum = L0 * self.prior_n
        self.R_cur = ZC.sym_exp(L0)
        self.n_x = self.prior_n
        self.x_sum = mu0 * self.prior_n
        self.x2_sum = (var0 + mu0 * mu0) * self.prior_n

    def update_unlabeled(self, F_log_tr, covs_tr):
        # Update Log-Euclidean SPD mean causally
        for C in covs_tr:
            self.L_sum += ZC.sym_log(C)
            self.n_cov += 1.0
        self.R_cur = ZC.sym_exp(self.L_sum / self.n_cov)
        # Project current trial into updated tangent space and update running z-score
        TS = ZC.tangent_feats(covs_tr, self.R_cur)
        X50 = np.hstack([F_log_tr, TS])
        self.x_sum += X50.sum(axis=0)
        self.x2_sum += (X50 * X50).sum(axis=0)
        self.n_x += float(len(X50))

    def transform_batch(self, F_log, covs):
        TS = ZC.tangent_feats(covs, self.R_cur)
        X50 = np.hstack([F_log, TS])
        mu = self.x_sum / self.n_x
        var = np.maximum(self.x2_sum / self.n_x - mu * mu, 1e-12)
        return (X50 - mu) / np.sqrt(var)


def eval_subject_strict(db6_dir, subj):
    s_list = []
    for d, t in ZC.SESSIONS:
        s = ZC.load_session(db6_dir, subj, d, t)
        if s is not None:
            s_list.append(s)
    if len(s_list) < 2:
        return None

    # Day 1 calibration (ONLY labeled session)
    s0 = s_list[0]
    d1_idx, d1_y = ZC.stack_trials(s0['trials'], slice(0, 12))
    base_stats = ZC.zscore_fit(s0['F40'][d1_idx])
    Z0_base = ZC.zscore_apply(s0['F40'], *base_stats)

    aligner = CausalOnlineAligner(prior_n=16.0)
    Z0_r20 = aligner.fit_day1(s0['F_log'][d1_idx], s0['covs'][d1_idx])

    m_base = ZC.RunningOasLDA(40, forget=1.0, anchor_weight=0.0)
    m_base.init_day1(Z0_base[d1_idx], d1_y)

    m_r20_0 = ZC.RunningOasLDA(50, forget=1.0, anchor_weight=0.0)
    m_r20_0.init_day1(Z0_r20, d1_y)

    # Models: Unanchored vs AR-RHCL (anchor=0.20) across e = 0%, 20%, 40% + Supervised Cue1
    models = {
        'r20_0shot':    m_r20_0.clone(forget=1.0,   anchor_weight=0.0),
        'naive_st':     m_r20_0.clone(forget=0.985, anchor_weight=0.0),
        'noanc_e0':     m_r20_0.clone(forget=0.985, anchor_weight=0.0),
        'noanc_e20':    m_r20_0.clone(forget=0.985, anchor_weight=0.0),
        'noanc_e40':    m_r20_0.clone(forget=0.985, anchor_weight=0.0),
        'ar_e0':        m_r20_0.clone(forget=0.985, anchor_weight=0.20),
        'ar_e20':       m_r20_0.clone(forget=0.985, anchor_weight=0.20),
        'ar_e40':       m_r20_0.clone(forget=0.985, anchor_weight=0.20),
        'sup_cue1':     m_r20_0.clone(forget=0.985, anchor_weight=0.20),
    }

    keys = ['base_fixed'] + list(models.keys())
    cold = {k: [] for k in keys}
    post = {k: [] for k in keys}
    rng = np.random.default_rng(2000 + subj)

    for sess in s_list[1:]:
        pr_idx, pr_y = ZC.stack_trials(sess['trials'], slice(6, 12))
        Zb_pr = ZC.zscore_apply(sess['F40'][pr_idx], *base_stats)

        # Start new donning causally (only Day-1 prior initially -> warm up on first 1 rep = 8 unlabeled trials
        # for Cold-Start geometric alignment, ZERO classifier updates yet!)
        aligner.start_new_donning()
        warm_idx, _ = ZC.stack_trials(sess['trials'], slice(0, 1))
        aligner.update_unlabeled(sess['F_log'][warm_idx], sess['covs'][warm_idx])
        Zr_pr_cold = aligner.transform_batch(sess['F_log'][pr_idx], sess['covs'][pr_idx])

        # 1. COLD-START PROBE (BEFORE any classifier update on this session!)
        cold['base_fixed'].append(100.0 * float(np.mean(m_base.predict(Zb_pr) == pr_y)))
        for k, m in models.items():
            cold[k].append(100.0 * float(np.mean(m.predict(Zr_pr_cold) == pr_y)))

        # 2. CAUSAL ONLINE TASK STREAM over reps 0..5 (48 trials, randomized, strictly causal aligner)
        aligner.start_new_donning()
        order = [(c, r) for r in range(6) for c in range(ZC.K_CLS)]
        rng.shuffle(order)

        for true_c, r in order:
            idx = sess['trials'][true_c][r]
            # Causal unlabeled alignment update on arriving trial
            aligner.update_unlabeled(sess['F_log'][idx], sess['covs'][idx])
            X_tr = aligner.transform_batch(sess['F_log'][idx], sess['covs'][idx])

            # Naive self-training
            p_nv = models['naive_st'].predict(X_tr)
            vals, cnts = np.unique(p_nv, return_counts=True)
            models['naive_st'].update_hard(X_tr, int(vals[cnts.argmax()]), weight=0.5)
            models['naive_st'].fit()

            # Pre-sample noise realizations for fair paired comparison across e=0, 20, 40%
            u = rng.random()
            others = [c for c in range(ZC.K_CLS - 1) if c != true_c]
            wrong_c = int(rng.choice(others)) if true_c != ZC.REST_CLS else ZC.REST_CLS

            for e_tag, err_rate in (('e0', 0.0), ('e20', 0.20), ('e40', 0.40)):
                exp_c = wrong_c if (true_c != ZC.REST_CLS and u < err_rate) else true_c

                # Unanchored soft hindsight
                m_u = models[f'noanc_{e_tag}']
                sc_u = m_u.scores(X_tr).mean(axis=0)
                pr_u = np.full(ZC.K_CLS, 0.10 / (ZC.K_CLS - 1))
                pr_u[exp_c] = 0.90
                lq_u = np.log(pr_u) + 0.15 * (sc_u - sc_u.max())
                q_u = np.exp(lq_u - lq_u.max()); q_u /= q_u.sum()
                m_u.update_soft(X_tr, q_u, weight=0.6)
                m_u.fit()

                # AR-RHCL: Margin-gated agreement-weighted + Day-1 Anchor (0.20)
                m_a = models[f'ar_{e_tag}']
                sc_a = m_a.scores(X_tr).mean(axis=0)
                top2 = np.sort(sc_a)[-2:]
                margin = float(top2[1] - top2[0])
                pr_a = np.full(ZC.K_CLS, 0.10 / (ZC.K_CLS - 1))
                pr_a[exp_c] = 0.90
                lq_a = np.log(pr_a) + 0.15 * (sc_a - sc_a.max())
                q_a = np.exp(lq_a - lq_a.max()); q_a /= q_a.sum()
                if int(sc_a.argmax()) == exp_c:
                    w_eff = 0.8 if margin >= 0.5 else 0.5
                else:
                    w_eff = 0.30 if q_a[exp_c] > 0.65 else 0.12
                m_a.update_soft(X_tr, q_a, weight=w_eff)
                m_a.fit()

        # Supervised Cue1 Ref (labeled rep 0 of every class, transformed with causal aligner)
        cue1_idx, cue1_y = ZC.stack_trials(sess['trials'], slice(0, 1))
        Zr_cue1 = aligner.transform_batch(sess['F_log'][cue1_idx], sess['covs'][cue1_idx])
        for c in range(ZC.K_CLS):
            models['sup_cue1'].update_hard(Zr_cue1[cue1_y == c], c, weight=1.0)
        models['sup_cue1'].fit()

        # 3. POST-STREAM PROBE (AFTER session s causal zero-cue updates)
        Zr_pr_post = aligner.transform_batch(sess['F_log'][pr_idx], sess['covs'][pr_idx])
        post['base_fixed'].append(100.0 * float(np.mean(m_base.predict(Zb_pr) == pr_y)))
        for k, m in models.items():
            post[k].append(100.0 * float(np.mean(m.predict(Zr_pr_post) == pr_y)))

    return dict(subj=subj, n_later=len(s_list) - 1, cold=cold, post=post)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--db6', default='/db6')
    ap.add_argument('--jobs', type=int, default=5)
    ap.add_argument('--out', default='results/zero_cue_db6_strict.txt')
    a = ap.parse_args()

    t0 = time.time()
    res = Parallel(n_jobs=a.jobs)(delayed(eval_subject_strict)(a.db6, s) for s in range(1, 11))
    res = [r for r in res if r is not None]

    keys = ['base_fixed', 'r20_0shot', 'naive_st',
            'noanc_e0', 'noanc_e20', 'noanc_e40',
            'ar_e0', 'ar_e20', 'ar_e40', 'sup_cue1']
    names = {
        'base_fixed': '1. Base-40D Fixed (Day-1)',
        'r20_0shot':  '2. R20 Causal 0-Shot (0-Cue)',
        'naive_st':   '3. Naive Self-Train (0-Cue)',
        'noanc_e0':   '4a. Hindsight No-Anchor (e=0%)',
        'noanc_e20':  '4b. Hindsight No-Anchor (e=20%)',
        'noanc_e40':  '4c. Hindsight No-Anchor (e=40%)',
        'ar_e0':      '5a. AR-RHCL Ours (0-Cue, e=0%)',
        'ar_e20':     '5b. AR-RHCL Ours (0-Cue, e=20%)',
        'ar_e40':     '5c. AR-RHCL Ours (0-Cue, e=40%)',
        'sup_cue1':   '6. Supervised Cue1 Ref (9 cues)',
    }

    c_m = {k: np.array([np.mean(r['cold'][k]) for r in res]) for k in keys}
    p_m = {k: np.array([np.mean(r['post'][k]) for r in res]) for k in keys}

    lines = [
        f'DB6 STRICT CAUSAL + COLD-START + 40% NOISE STRESS (10 subj x 10 sessions, 4ch, 8 cls)',
        f'{"Method":<34} | {"Cold-Start":>12} | {"Post-Stream":>12}',
        '-' * 66,
    ]
    for k in keys:
        lines.append(f'{names[k]:<34} | {c_m[k].mean():6.2f}±{c_m[k].std(ddof=1):4.1f}% | '
                     f'{p_m[k].mean():6.2f}±{p_m[k].std(ddof=1):4.1f}%')

    lines.append('')
    lines.append('Paired Tests across 10 Subjects (Post-Stream & Cold-Start, 95% t-CI, Wilcoxon p):')
    checks = [
        ('Post', p_m, 'ar_e0',  'sup_cue1',  'AR-RHCL(e=0%, 0-Cue) vs Sup Cue1'),
        ('Post', p_m, 'ar_e20', 'sup_cue1',  'AR-RHCL(e=20%, 0-Cue) vs Sup Cue1'),
        ('Post', p_m, 'ar_e40', 'noanc_e40', 'AR-RHCL(e=40%) vs No-Anchor(e=40%) [Stress]'),
        ('Post', p_m, 'ar_e40', 'r20_0shot', 'AR-RHCL(e=40%) vs R20 0-Shot [No Collapse]'),
        ('Cold', c_m, 'ar_e0',  'r20_0shot', 'Cold-Start AR-RHCL(e=0%) vs R20 0-Shot'),
        ('Cold', c_m, 'ar_e20', 'r20_0shot', 'Cold-Start AR-RHCL(e=20%) vs R20 0-Shot'),
        ('Cold', c_m, 'ar_e40', 'noanc_e40', 'Cold-Start AR-RHCL(e=40%) vs No-Anchor(e=40%)'),
    ]
    for tag, arr, ak, bk, desc in checks:
        d = arr[ak] - arr[bk]
        md = d.mean()
        ci = sst.t.ppf(0.975, len(d) - 1) * d.std(ddof=1) / np.sqrt(len(d))
        _, pw = sst.wilcoxon(d)
        lines.append(f'  [{tag}] {desc:<45}: {md:+6.2f} [{md-ci:+6.2f},{md+ci:+6.2f}], p={pw:.4f}, {int((d>0).sum())}/10')

    lines.append(f'\nElapsed: {time.time() - t0:.1f} s')
    report = '\n'.join(lines)
    print(report)
    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    with open(a.out, 'w', encoding='utf-8') as f:
        f.write(report + '\n')


if __name__ == '__main__':
    main()
