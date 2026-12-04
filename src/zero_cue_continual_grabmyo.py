#!/usr/bin/env python3
"""Multi-Dataset Replication: Zero-Cue Lifetime Continual sEMG (AR-RHCL) on GRABMyo
(43 participants x 3 days spanning 1 month: Day 1 -> Day 8 -> Day 29, 4 channels [0,2,4,6], G7 = 7 classes).

Protocol:
  - Day 1 (Session 1): trials 1..7 used for initial Day-1 calibration (ONLY labeled calibration ever!).
  - Day 8 (Session 2) & Day 29 (Session 3):
      * trials 1..4 = unlabeled assistive task stream (28 trials, ZERO cued labels!)
      * trial 1     = labeled cued pass for Supervised Cue1 Ref
      * trials 5..7 = held-out probe set (balanced accuracy %)
  - Strictly causal online Log-Euclidean SPD + Welford z-score alignment (NO future peeking).
  - Tests e = 0%, 20%, 40% noisy robot hindsight feedback across all 43 participants.

Usage (in rf-emg container):
  python3 -u src/zero_cue_continual_grabmyo.py --grabmyo /grabmyo --jobs 6 --out results/zero_cue_grabmyo_summary.txt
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
import grabmyo_crossday as GM  # noqa: E402
import riemann_grabmyo as RG  # noqa: E402
import zero_cue_continual_db6 as ZC  # noqa: E402
import zero_cue_continual_db6_strict as ZS  # noqa: E402

G7 = list(RG.G7)
K_CLS = len(G7)
CH4 = RG.CH4


def bal_acc(pred, y):
    return 100.0 * float(np.mean([np.mean(pred[y == c] == c) for c in range(K_CLS)]))


def load_participant(root, subj):
    """Returns list of 3 sessions; each session is dict[cls_idx 0..6] -> list of 7 trials (F40, F_log, covs)."""
    sess_list = []
    for s in (1, 2, 3):
        d = os.path.join(root, f'Session{s}', f'session{s}_participant{subj}')
        trials = {c: [] for c in range(K_CLS)}
        for ci, g in enumerate(G7):
            gm = GM.GM[g]
            for t in range(1, 8):
                X, _ = GM.read_wfdb(os.path.join(d, f'session{s}_participant{subj}_gesture{gm}_trial{t}'))
                f40, cv = RG.extract_trial(X[:, CH4])
                f40, cv = f40[:30], cv[:30]
                f_log = f40.copy()
                for sl in (slice(0, 4), slice(4, 8), slice(16, 20)):
                    f_log[:, sl] = np.log(np.maximum(f_log[:, sl], 1e-12))
                trials[ci].append((f40, f_log, cv))
        sess_list.append(trials)
    return sess_list


def stack_gm(trials, t_range):
    f40s, flogs, covs, ys = [], [], [], []
    for c in range(K_CLS):
        for t in t_range:
            f40, flog, cv = trials[c][t]
            f40s.append(f40); flogs.append(flog); covs.append(cv)
            ys.append(np.full(len(f40), c, dtype=int))
    return np.vstack(f40s), np.vstack(flogs), np.vstack(covs), np.concatenate(ys)


def eval_participant(root, subj):
    sess_list = load_participant(root, subj)

    # Day 1 (all 7 trials)
    F0_40, F0_log, C0, y0 = stack_gm(sess_list[0], range(7))
    base_stats = ZC.zscore_fit(F0_40)
    Z0_base = ZC.zscore_apply(F0_40, *base_stats)

    aligner = ZS.CausalOnlineAligner(prior_n=20.0)
    Z0_r20 = aligner.fit_day1(F0_log, C0)

    m_base = ZC.RunningOasLDA(40, n_cls=K_CLS, forget=1.0, anchor_weight=0.0)
    m_base.init_day1(Z0_base, y0)

    m_r20_0 = ZC.RunningOasLDA(50, n_cls=K_CLS, forget=1.0, anchor_weight=0.0)
    m_r20_0.init_day1(Z0_r20, y0)

    models = {
        'r20_0shot': m_r20_0.clone(forget=1.0,   anchor_weight=0.0),
        'naive_st':  m_r20_0.clone(forget=0.985, anchor_weight=0.0),
        'noanc_e0':  m_r20_0.clone(forget=0.985, anchor_weight=0.0),
        'noanc_e20': m_r20_0.clone(forget=0.985, anchor_weight=0.0),
        'noanc_e40': m_r20_0.clone(forget=0.985, anchor_weight=0.0),
        'ar_e0':     m_r20_0.clone(forget=0.985, anchor_weight=0.20),
        'ar_e20':    m_r20_0.clone(forget=0.985, anchor_weight=0.20),
        'ar_e40':    m_r20_0.clone(forget=0.985, anchor_weight=0.20),
        'sup_cue1':  m_r20_0.clone(forget=0.985, anchor_weight=0.20),
    }

    keys = ['base_fixed'] + list(models.keys())
    day_scores = {k: [] for k in keys}  # [Day8, Day29]
    rng = np.random.default_rng(3000 + subj)

    for s_idx in (1, 2):  # Day 8, Day 29
        tr = sess_list[s_idx]
        aligner.start_new_donning()

        # Causal unlabeled stream over trials 0..3 (4 reps x 7 classes = 28 trials)
        order = [(c, t) for t in range(4) for c in range(K_CLS)]
        rng.shuffle(order)

        for true_c, t in order:
            _, f_log, cv = tr[true_c][t]
            aligner.update_unlabeled(f_log, cv)
            X_tr = aligner.transform_batch(f_log, cv)

            # Naive self-training
            p_nv = models['naive_st'].predict(X_tr)
            vals, cnts = np.unique(p_nv, return_counts=True)
            models['naive_st'].update_hard(X_tr, int(vals[cnts.argmax()]), weight=0.5)
            models['naive_st'].fit()

            u = rng.random()
            others = [c for c in range(K_CLS) if c != true_c]
            wrong_c = int(rng.choice(others))

            for e_tag, err_rate in (('e0', 0.0), ('e20', 0.20), ('e40', 0.40)):
                exp_c = wrong_c if u < err_rate else true_c

                # Unanchored
                m_u = models[f'noanc_{e_tag}']
                sc_u = m_u.scores(X_tr).mean(axis=0)
                pr_u = np.full(K_CLS, 0.10 / (K_CLS - 1)); pr_u[exp_c] = 0.90
                lq_u = np.log(pr_u) + 0.15 * (sc_u - sc_u.max())
                q_u = np.exp(lq_u - lq_u.max()); q_u /= q_u.sum()
                m_u.update_soft(X_tr, q_u, weight=0.6)
                m_u.fit()

                # AR-RHCL
                m_a = models[f'ar_{e_tag}']
                sc_a = m_a.scores(X_tr).mean(axis=0)
                top2 = np.sort(sc_a)[-2:]
                margin = float(top2[1] - top2[0])
                pr_a = np.full(K_CLS, 0.10 / (K_CLS - 1)); pr_a[exp_c] = 0.90
                lq_a = np.log(pr_a) + 0.15 * (sc_a - sc_a.max())
                q_a = np.exp(lq_a - lq_a.max()); q_a /= q_a.sum()
                if int(sc_a.argmax()) == exp_c:
                    w_eff = 0.8 if margin >= 0.5 else 0.5
                else:
                    w_eff = 0.30 if q_a[exp_c] > 0.65 else 0.12
                m_a.update_soft(X_tr, q_a, weight=w_eff)
                m_a.fit()

        # Supervised Cue1 Ref (trial 0 of each class)
        _, F1_log, C1, y1 = stack_gm(tr, range(1))
        Z1_cue = aligner.transform_batch(F1_log, C1)
        for c in range(K_CLS):
            models['sup_cue1'].update_hard(Z1_cue[y1 == c], c, weight=1.0)
        models['sup_cue1'].fit()

        # Held-out probe: trials 4..6 (trials 5-7 in 1-indexed)
        Fp_40, Fp_log, Cp, yp = stack_gm(tr, range(4, 7))
        Zp_base = ZC.zscore_apply(Fp_40, *base_stats)
        Zp_r20 = aligner.transform_batch(Fp_log, Cp)

        day_scores['base_fixed'].append(bal_acc(m_base.predict(Zp_base), yp))
        for k, m in models.items():
            day_scores[k].append(bal_acc(m.predict(Zp_r20), yp))

    return dict(subj=subj, day_scores=day_scores)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--grabmyo', default='/grabmyo')
    ap.add_argument('--jobs', type=int, default=6)
    ap.add_argument('--out', default='results/zero_cue_grabmyo_summary.txt')
    a = ap.parse_args()

    t0 = time.time()
    res = Parallel(n_jobs=a.jobs)(delayed(eval_participant)(a.grabmyo, s) for s in range(1, 44))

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
        'sup_cue1':   '6. Supervised Cue1 Ref (2 cues)',
    }

    d8 = {k: np.array([r['day_scores'][k][0] for r in res]) for k in keys}
    d29 = {k: np.array([r['day_scores'][k][1] for r in res]) for k in keys}
    avg = {k: 0.5 * (d8[k] + d29[k]) for k in keys}

    lines = [
        f'GRABMyo 43-PARTICIPANT 1-MONTH REPLICATION (Day 1 -> Day 8 -> Day 29, 4ch, G7, Causal Online)',
        f'{"Method":<34} | {"Day 8":>8} | {"Day 29":>8} | {"Mean(D8,29)":>12}',
        '-' * 72,
    ]
    for k in keys:
        lines.append(f'{names[k]:<34} | {d8[k].mean():7.2f}% | {d29[k].mean():7.2f}% | '
                     f'{avg[k].mean():6.2f}±{avg[k].std(ddof=1):4.1f}%')

    lines.append('')
    lines.append('Paired Comparisons across 43 Participants (95% t-CI, Wilcoxon two-sided p):')
    checks = [
        ('r20_0shot', 'base_fixed', 'R20 Causal 0-Shot vs Base-40D Fixed'),
        ('ar_e0',     'r20_0shot',  'AR-RHCL(e=0%, 0-Cue) vs R20 0-Shot'),
        ('ar_e0',     'sup_cue1',   'AR-RHCL(e=0%, 0-Cue) vs Supervised Cue1'),
        ('ar_e20',    'sup_cue1',   'AR-RHCL(e=20%, 0-Cue) vs Supervised Cue1'),
        ('ar_e40',    'noanc_e40',  'AR-RHCL(e=40%) vs No-Anchor(e=40%) [Stress]'),
        ('ar_e40',    'r20_0shot',  'AR-RHCL(e=40%) vs R20 0-Shot [No Collapse]'),
    ]
    for ak, bk, desc in checks:
        d = avg[ak] - avg[bk]
        md = d.mean()
        ci = sst.t.ppf(0.975, len(d) - 1) * d.std(ddof=1) / np.sqrt(len(d))
        _, pw = sst.wilcoxon(d)
        lines.append(f'  {desc:<44}: {md:+6.2f} [{md-ci:+6.2f},{md+ci:+6.2f}], p={pw:.2e}, {int((d>0).sum())}/43')

    lines.append(f'\nElapsed: {time.time() - t0:.1f} s (43 participants x 2 later days)')
    report = '\n'.join(lines)
    print(report)
    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    with open(a.out, 'w', encoding='utf-8') as f:
        f.write(report + '\n')


if __name__ == '__main__':
    main()
