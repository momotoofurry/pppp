#!/usr/bin/env python3
"""10x Research Experiment: Zero-Cue Lifetime On-Device Self-Healing sEMG Interface
(Anchor-Regularized Riemannian Hindsight Continual Learning, AR-RHCL) on NinaPro DB6
(10 subjects x 5 days x 2 sessions = 10 real re-donning sessions, 4 channels [0,2,4,6], 8 classes).

Calibrate ONCE on Day 1 morning (D1T1). Across the remaining 9 re-donnings (D1T2 .. D5T2),
ZERO labeled calibration cues are ever requested from the user.

Compares (100% MCU-feasible O(d^3) closed-form updates):
  1. Base-40D Fixed          : Day-1 4ch features & Day-1 z-score, never updated
  2. R20 Zero-Shot (0-Cue)   : Unsupervised per-donning AIRM + Log40D+TS10 + z-score, frozen Day-1 OAS-LDA
  3. Naive Self-Train (0-Cue): Unsupervised R20 + naive pseudo-label updates (confirmation-bias test)
  4. Hindsight-NoAnchor (0-C): Unsupervised R20 + soft hindsight task feedback, no Day-1 anchor (e=0, 0.2)
  5. AR-RHCL (Ours, 0-Cue)   : Unsupervised R20 + margin-gated soft hindsight + Day-1 Anchor Regularization (e=0, 0.2)
  6. Supervised Cue1 (Ref)   : R20 + labeled rep-1 cued pass on EVERY session (9x user calibration burden)

Usage (in rf-emg container):
  python3 src/zero_cue_continual_db6.py --db6 /db6 --jobs 5 --out results/zero_cue_db6_summary.txt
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
from scipy.linalg import eigh
from scipy.signal import butter, sosfilt
from sklearn.covariance import oas

CH4 = [0, 2, 4, 6]
GRASPS = [1, 3, 4, 6, 9, 10, 11]  # 7 grasps -> class indices 0..6; rest (0) -> class 7
REST_CLS = 7
K_CLS = 8
WIN, STEP = 400, 200
SOS = butter(4, (10 * 2 / 2000, 500 * 2 / 2000), btype='bandpass', output='sos')
UPPER_I, UPPER_J = np.triu_indices(4)
UPPER_W = np.where(UPPER_I == UPPER_J, 1.0, np.sqrt(2.0))
HAMM = 0.54 - 0.46 * np.cos(2.0 * np.pi * np.arange(WIN) / WIN)
DF = 2000.0 / 512.0
FREQS = np.arange(257) * DF
SESSIONS = [(d, t) for d in range(1, 6) for t in (1, 2)]


def sym_inv_sqrt(M, eps=1e-12):
    w, V = eigh(M)
    w = np.maximum(w, eps)
    return (V * (1.0 / np.sqrt(w))) @ V.T


def sym_sqrt(M, eps=1e-12):
    w, V = eigh(M)
    w = np.maximum(w, eps)
    return (V * np.sqrt(w)) @ V.T


def sym_log(M, eps=1e-12):
    w, V = eigh(M)
    w = np.maximum(w, eps)
    return (V * np.log(w)) @ V.T


def sym_exp(M):
    w, V = eigh(M)
    return (V * np.exp(w)) @ V.T


def riemann_mean(covs, max_iter=20, tol=1e-5):
    R = np.mean(covs, axis=0)
    for _ in range(max_iter):
        Ri = sym_inv_sqrt(R)
        Rh = sym_sqrt(R)
        S = np.zeros_like(R)
        for C in covs:
            S += sym_log(Ri @ C @ Ri)
        S /= len(covs)
        R = Rh @ sym_exp(S) @ Rh
        if np.linalg.norm(S, 'fro') < tol:
            break
    return R


def tangent_feats(covs, R_ref):
    Ri = sym_inv_sqrt(R_ref)
    out = np.empty((len(covs), 10), dtype=np.float64)
    for i, C in enumerate(covs):
        L = sym_log(Ri @ C @ Ri)
        out[i] = L[UPPER_I, UPPER_J] * UPPER_W
    return out


def extract_4ch_windows(emg4, win_indices):
    """Extract Base-40D, Log-40D, and 4x4 SPD covariances ONLY for needed window indices (fast)."""
    X_f = sosfilt(SOS, emg4.T.astype(np.float64), axis=1)
    n = len(win_indices)
    F = np.empty((n, 40), dtype=np.float64)
    covs = np.empty((n, 4, 4), dtype=np.float64)
    for i, w in enumerate(win_indices):
        seg = X_f[:, w * STEP:w * STEP + WIN]
        rms = np.sqrt(np.mean(seg * seg, axis=1))
        d = np.diff(seg, axis=1)
        wl = np.sum(np.abs(d), axis=1)
        zc = np.sum((np.signbit(seg[:, :-1]) != np.signbit(seg[:, 1:])) & (np.abs(d) > 0), axis=1)
        ssc = np.sum((np.signbit(d[:, :-1]) != np.signbit(d[:, 1:]))
                     & (np.maximum(np.abs(d[:, :-1]), np.abs(d[:, 1:])) > 0), axis=1)
        mav = np.mean(np.abs(seg), axis=1)
        c = seg - seg.mean(axis=1, keepdims=True)
        m2 = np.mean(c * c, axis=1)
        m3 = np.mean(c * c * c, axis=1)
        skw = np.where(m2 > 0, m3 / (m2 * np.sqrt(np.maximum(m2, 1e-30))), 0.0)
        spec = np.fft.rfft(seg * HAMM[None, :], n=512, axis=1)
        psd = spec.real ** 2 + spec.imag ** 2
        psd[:, 1:-1] *= 2.0
        sm0 = np.sum(psd, axis=1)
        sm1 = psd @ FREQS
        sm2 = psd @ (FREQS * FREQS)
        mnf = np.where(sm0 > 0, sm1 / np.maximum(sm0, 1e-30), 0.0)
        vcf = np.where(sm0 > 0, sm2 / np.maximum(sm0, 1e-30) - mnf * mnf, 0.0)
        cum = np.cumsum(psd, axis=1)
        mdf = np.argmin(np.abs(cum - 0.5 * sm0[:, None]), axis=1) * DF
        pkf = np.argmax(psd, axis=1) * DF
        F[i, 0:4] = rms
        F[i, 4:8] = wl
        F[i, 8:12] = ssc
        F[i, 12:16] = zc
        F[i, 16:20] = mav
        F[i, 20:24] = skw
        F[i, 24:28] = vcf
        F[i, 28:32] = mdf
        F[i, 32:36] = mnf
        F[i, 36:40] = pkf
        C = (c @ c.T) / WIN
        tr = np.trace(C)
        covs[i] = C + (1e-6 * tr + 1e-15) * np.eye(4)
    F_log = F.copy()
    for sl in (slice(0, 4), slice(4, 8), slice(16, 20)):
        F_log[:, sl] = np.log(np.maximum(F_log[:, sl], 1e-12))
    return F, F_log, covs


def load_session(db6_dir, subj, d, t):
    name = f'S{subj}_D{d}_T{t}'
    f_feat = os.path.join(db6_dir, 'features', f'{name}.npz')
    f_raw = os.path.join(db6_dir, 'raw', f'{name}.npz')
    if not (os.path.exists(f_feat) and os.path.exists(f_raw)):
        return None
    meta = np.load(f_feat)
    lab = meta['lab']
    rep = meta['rep']
    seg = meta['seg']

    # Build 12 trials per class (10 central windows per trial), matching db6_sim.py exactly
    trials = {c: [] for c in range(K_CLS)}
    for ci, g in enumerate(GRASPS):
        for r in range(1, 13):
            idx = np.where((lab == g) & (rep == r))[0]
            if len(idx) < 3:
                return None  # Incomplete session (same exclusion rule as db6_sim.py)
            if len(idx) > 10:
                s0 = (len(idx) - 10) // 2
                idx = idx[s0:s0 + 10]
            trials[ci].append(idx)

    # Rest: 12 evenly spaced rest segments with >= 10 windows
    rest_segs = []
    for sg in np.unique(seg[lab == 0]):
        idx = np.where((lab == 0) & (seg == sg))[0]
        if len(idx) >= 10:
            s0 = (len(idx) - 10) // 2
            rest_segs.append(idx[s0:s0 + 10])
    if len(rest_segs) < 12:
        return None
    pick = np.linspace(0, len(rest_segs) - 1, 12).round().astype(int)
    trials[REST_CLS] = [rest_segs[i] for i in pick]

    # Collect unique window indices and extract 4ch features + covariances once
    all_w = np.unique(np.concatenate([w for c in range(K_CLS) for w in trials[c]]))
    w_to_pos = {int(w): i for i, w in enumerate(all_w)}
    raw = np.load(f_raw)
    emg4 = raw['emg8'][:, CH4]
    F40, F_log, covs = extract_4ch_windows(emg4, all_w)

    # Remap trial indices to local positions 0..len(all_w)-1
    local_trials = {c: [np.array([w_to_pos[int(w)] for w in tr], dtype=int) for tr in trials[c]]
                    for c in range(K_CLS)}
    return dict(name=name, F40=F40, F_log=F_log, covs=covs, trials=local_trials)


class RunningOasLDA:
    """MCU-exact running-sum OAS-shrunk LDA with optional Day-1 Anchor Regularization."""
    def __init__(self, dim, n_cls=K_CLS, forget=0.985, anchor_weight=0.0):
        self.dim = dim
        self.n_cls = n_cls
        self.forget = forget
        self.anchor_weight = anchor_weight
        self.n = np.zeros(n_cls, dtype=np.float64)
        self.sx = np.zeros((n_cls, dim), dtype=np.float64)
        self.sxx = np.zeros((dim, dim), dtype=np.float64)
        self.anchor = None
        self.W = None
        self.b = None

    def init_day1(self, X, y):
        self.n[:] = 0.0
        self.sx[:] = 0.0
        self.sxx[:] = 0.0
        for c in range(self.n_cls):
            Xc = X[y == c]
            self.n[c] = float(len(Xc))
            self.sx[c] = Xc.sum(axis=0)
            self.sxx += Xc.T @ Xc
        self.anchor = (self.n.copy(), self.sx.copy(), self.sxx.copy())
        self.fit()

    def clone(self, forget=None, anchor_weight=None):
        c = RunningOasLDA(
            self.dim, self.n_cls,
            forget=self.forget if forget is None else forget,
            anchor_weight=self.anchor_weight if anchor_weight is None else anchor_weight,
        )
        c.n = self.n.copy()
        c.sx = self.sx.copy()
        c.sxx = self.sxx.copy()
        c.anchor = (self.anchor[0].copy(), self.anchor[1].copy(), self.anchor[2].copy())
        c.W = self.W.copy()
        c.b = self.b.copy()
        return c

    def update_hard(self, X, cls_idx, weight=1.0):
        if len(X) == 0:
            return
        self.n *= self.forget
        self.sx *= self.forget
        self.sxx *= self.forget
        self.n[cls_idx] += weight * float(len(X))
        self.sx[cls_idx] += weight * X.sum(axis=0)
        self.sxx += weight * (X.T @ X)

    def update_soft(self, X, q_vec, weight=1.0):
        if len(X) == 0:
            return
        self.n *= self.forget
        self.sx *= self.forget
        self.sxx *= self.forget
        n_w = float(len(X)) * weight
        sum_x = X.sum(axis=0) * weight
        for c in range(self.n_cls):
            if q_vec[c] > 1e-6:
                self.n[c] += q_vec[c] * n_w
                self.sx[c] += q_vec[c] * sum_x
        self.sxx += weight * (X.T @ X)

    def fit(self):
        if self.anchor is not None and self.anchor_weight > 0.0:
            # Blend running sufficient statistics with immutable Day-1 Riemannian anchor
            na, sxa, sxxa = self.anchor
            tot_cur = max(self.n.sum(), 1.0)
            tot_anc = max(na.sum(), 1.0)
            # Scale anchor so its effective sample share is anchor_weight of total
            lam = self.anchor_weight * (tot_cur / tot_anc)
            n_eff = self.n + lam * na
            sx_eff = self.sx + lam * sxa
            sxx_eff = self.sxx + lam * sxxa
        else:
            n_eff, sx_eff, sxx_eff = self.n, self.sx, self.sxx

        N_tot = max(float(n_eff.sum()), 1.0)
        mu = sx_eff / np.maximum(n_eff[:, None], 1e-6)
        # Pooled within-class scatter from sufficient statistics (exact O(d^2))
        Sw = sxx_eff.copy()
        for c in range(self.n_cls):
            if n_eff[c] > 1e-6:
                Sw -= n_eff[c] * np.outer(mu[c], mu[c])
        S = Sw / N_tot
        S = 0.5 * (S + S.T)
        # Closed-form OAS shrinkage (Chen et al. 2010 — exact same math as ldacal.c!)
        p = float(self.dim)
        trS = float(np.trace(S))
        trS2 = float(np.sum(S * S))
        mu_tr = trS / p
        num = (1.0 - 2.0 / p) * trS2 + trS * trS
        den = (N_tot + 1.0 - 2.0 / p) * (trS2 - (trS * trS) / p)
        rho = 1.0 if den <= 1e-18 else float(np.clip(num / den, 0.0, 1.0))
        C = (1.0 - rho) * S + rho * mu_tr * np.eye(self.dim) + 1e-6 * np.eye(self.dim)
        self.W = np.linalg.solve(C, mu.T).T  # (K_CLS, dim)
        self.b = -0.5 * np.sum(mu * self.W, axis=1)

    def scores(self, X):
        return X @ self.W.T + self.b[None, :]

    def predict(self, X):
        return self.scores(X).argmax(axis=1)


def zscore_fit(X):
    mu = X.mean(axis=0)
    sd = X.std(axis=0)
    inv = np.where(sd > 1e-12, 1.0 / sd, 0.0)
    return mu, inv


def zscore_apply(X, mu, inv):
    return (X - mu) * inv


def stack_trials(trials, rep_slice):
    xs, ys = [], []
    for c in range(K_CLS):
        for tr in trials[c][rep_slice]:
            xs.append(tr)
            ys.append(np.full(len(tr), c, dtype=int))
    return np.concatenate(xs), np.concatenate(ys)


def build_session_feats(sess, unsup_idx, base_stats=None):
    """Build Base-40D (Day-1 z-score) and R20 Log40D+TS10 (unsupervised per-donning AIRM + z-score)."""
    if base_stats is None:
        base_stats = zscore_fit(sess['F40'][unsup_idx])
    Z_base = zscore_apply(sess['F40'], *base_stats)

    # Unsupervised per-donning AIRM mean + tangent space + z-score (ZERO labels used!)
    R_ra = riemann_mean(sess['covs'][unsup_idx])
    TS = tangent_feats(sess['covs'], R_ra)
    mu_l, inv_l = zscore_fit(sess['F_log'][unsup_idx])
    mu_t, inv_t = zscore_fit(TS[unsup_idx])
    Z_r20 = np.hstack([zscore_apply(sess['F_log'], mu_l, inv_l),
                       zscore_apply(TS, mu_t, inv_t)])
    return Z_base, Z_r20, base_stats


def run_task_stream(model, Z, sess, mode, err_rate=0.0, rng=None,
                    margin_gate=0.5, eps_prior=0.10, beta=0.15):
    """Simulate realistic assistive-arm task stream over reps 1..6 (indices 0..5) with ZERO cued labels."""
    # Randomize trial order across reps 0..5 (6 reps x 8 classes = 48 trials)
    order = [(c, r) for r in range(6) for c in range(K_CLS)]
    rng.shuffle(order)

    for true_c, r in order:
        idx = sess['trials'][true_c][r]
        X_tr = Z[idx]
        sc = model.scores(X_tr)
        preds = sc.argmax(axis=1)

        if mode == 'naive':
            # Naive self-training: learn predicted majority class unconditionally
            vals, cnts = np.unique(preds, return_counts=True)
            pred_c = int(vals[cnts.argmax()])
            model.update_hard(X_tr, pred_c, weight=0.5)
            model.fit()
            continue

        # Closed-loop robot hindsight feedback:
        # For rest trials, rest is passively confirmed when robot stays idle;
        # For grasp trials, robot's expected target matches true_c with prob (1 - err_rate),
        # else wrong target with prob err_rate.
        if true_c == REST_CLS:
            exp_c = REST_CLS
        else:
            if rng.random() < err_rate:
                others = [c for c in range(K_CLS - 1) if c != true_c]
                exp_c = int(rng.choice(others))
            else:
                exp_c = true_c

        # Compute mean score and confidence margin between top-1 and top-2
        mean_sc = sc.mean(axis=0)
        top2 = np.sort(mean_sc)[-2:]
        margin = float(top2[1] - top2[0])

        if mode == 'hindsight_noanchor':
            # Soft hindsight posterior without margin gate or anchor
            prior = np.full(K_CLS, eps_prior / (K_CLS - 1), dtype=np.float64)
            prior[exp_c] = 1.0 - eps_prior
            log_q = np.log(np.maximum(prior, 1e-12)) + beta * (mean_sc - mean_sc.max())
            q = np.exp(log_q - log_q.max())
            q /= q.sum()
            model.update_soft(X_tr, q, weight=0.6)
            model.fit()
        elif mode == 'ar_rhcl':
            # Margin-gated + agreement-weighted soft hindsight (anti-confirmation-bias)
            # Only trust ambiguous trials weakly; trust high-agreement / high-margin trials strongly
            prior = np.full(K_CLS, eps_prior / (K_CLS - 1), dtype=np.float64)
            prior[exp_c] = 1.0 - eps_prior
            log_q = np.log(np.maximum(prior, 1e-12)) + beta * (mean_sc - mean_sc.max())
            q = np.exp(log_q - log_q.max())
            q /= q.sum()
            # Gate: if classifier strongly disagrees with noisy robot assumption, down-weight update
            pred_top = int(mean_sc.argmax())
            if pred_top == exp_c:
                w_eff = 0.8 if margin >= margin_gate else 0.5
            else:
                # Possible user drift OR robot noise (err_rate): cautious soft update
                w_eff = 0.35 if q[exp_c] > 0.65 else 0.15
            model.update_soft(X_tr, q, weight=w_eff)
            model.fit()


def eval_subject(db6_dir, subj):
    # Load all available complete sessions in chronological order
    s_list = []
    for d, t in SESSIONS:
        s = load_session(db6_dir, subj, d, t)
        if s is not None:
            s_list.append(s)
    if len(s_list) < 2:
        return None

    # Day 1 (s_list[0]): all 12 reps used to train initial model (ONLY labeled calibration ever!)
    s0 = s_list[0]
    d1_idx, d1_y = stack_trials(s0['trials'], slice(0, 12))
    Z0_base, Z0_r20, base_stats = build_session_feats(s0, d1_idx, base_stats=None)

    m_base = RunningOasLDA(40, forget=1.0, anchor_weight=0.0)
    m_base.init_day1(Z0_base[d1_idx], d1_y)

    m_r20_0 = RunningOasLDA(50, forget=1.0, anchor_weight=0.0)
    m_r20_0.init_day1(Z0_r20[d1_idx], d1_y)

    # Clone per method
    m_naive = m_r20_0.clone(forget=0.985, anchor_weight=0.0)
    m_h0 = m_r20_0.clone(forget=0.985, anchor_weight=0.0)
    m_h20 = m_r20_0.clone(forget=0.985, anchor_weight=0.0)
    m_ar0 = m_r20_0.clone(forget=0.985, anchor_weight=0.35)
    m_ar20 = m_r20_0.clone(forget=0.985, anchor_weight=0.35)
    m_cue1 = m_r20_0.clone(forget=0.985, anchor_weight=0.25)

    rng = np.random.default_rng(1000 + subj)
    keys = ['base_fixed', 'r20_0shot', 'naive_st', 'hind_noanc_e0', 'hind_noanc_e20',
            'ar_rhcl_e0', 'ar_rhcl_e20', 'sup_cue1_ref']
    per_sess = {k: [] for k in keys}

    for sess in s_list[1:]:
        # Unlabeled stream = reps 0..5 (6 reps), held-out probe = reps 6..11 (6 reps, 480 windows)
        stream_idx, _ = stack_trials(sess['trials'], slice(0, 6))
        cue1_idx, cue1_y = stack_trials(sess['trials'], slice(0, 1))
        pr_idx, pr_y = stack_trials(sess['trials'], slice(6, 12))

        Zb, Zr, _ = build_session_feats(sess, stream_idx, base_stats=base_stats)

        # Zero-cue continual updates on reps 0..5
        run_task_stream(m_naive, Zr, sess, 'naive', 0.0, rng)
        run_task_stream(m_h0, Zr, sess, 'hindsight_noanchor', 0.0, rng)
        run_task_stream(m_h20, Zr, sess, 'hindsight_noanchor', 0.20, rng)
        run_task_stream(m_ar0, Zr, sess, 'ar_rhcl', 0.0, rng)
        run_task_stream(m_ar20, Zr, sess, 'ar_rhcl', 0.20, rng)

        # Supervised reference: labeled rep 0 of every class on every session
        for c in range(K_CLS):
            m_cue1.update_hard(Zr[cue1_idx[cue1_y == c]], c, weight=1.0)
        m_cue1.fit()

        # Score ALL methods on exact same held-out probe (reps 6..11)
        def acc(m, Z):
            return 100.0 * float(np.mean(m.predict(Z[pr_idx]) == pr_y))

        per_sess['base_fixed'].append(acc(m_base, Zb))
        per_sess['r20_0shot'].append(acc(m_r20_0, Zr))
        per_sess['naive_st'].append(acc(m_naive, Zr))
        per_sess['hind_noanc_e0'].append(acc(m_h0, Zr))
        per_sess['hind_noanc_e20'].append(acc(m_h20, Zr))
        per_sess['ar_rhcl_e0'].append(acc(m_ar0, Zr))
        per_sess['ar_rhcl_e20'].append(acc(m_ar20, Zr))
        per_sess['sup_cue1_ref'].append(acc(m_cue1, Zr))

    return dict(subj=subj, n_later=len(s_list) - 1, per_sess=per_sess)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--db6', default='/db6')
    ap.add_argument('--jobs', type=int, default=5)
    ap.add_argument('--out', default='results/zero_cue_db6_summary.txt')
    a = ap.parse_args()

    t0 = time.time()
    res = Parallel(n_jobs=a.jobs)(delayed(eval_subject)(a.db6, s) for s in range(1, 11))
    res = [r for r in res if r is not None]

    keys = ['base_fixed', 'r20_0shot', 'naive_st', 'hind_noanc_e0', 'hind_noanc_e20',
            'ar_rhcl_e0', 'ar_rhcl_e20', 'sup_cue1_ref']
    labels = {
        'base_fixed':     '1. Base-40D Fixed (Day-1)',
        'r20_0shot':      '2. R20 Zero-Shot (AIRM, 0-Cue)',
        'naive_st':       '3. Naive Self-Train (0-Cue)',
        'hind_noanc_e0':  '4a. Hindsight No-Anchor (e=0)',
        'hind_noanc_e20': '4b. Hindsight No-Anchor (e=20%)',
        'ar_rhcl_e0':     '5a. AR-RHCL Ours (0-Cue, e=0)',
        'ar_rhcl_e20':    '5b. AR-RHCL Ours (0-Cue, e=20%)',
        'sup_cue1_ref':   '6. Supervised Cue1 Ref (9 cues)',
    }

    subj_means = {k: np.array([np.mean(r['per_sess'][k]) for r in res]) for k in keys}
    # Early (sessions 2-4) vs Late (sessions 8-10) trajectory to test multi-day stability
    early_means = {k: np.array([np.mean(r['per_sess'][k][:3]) for r in res]) for k in keys}
    late_means = {k: np.array([np.mean(r['per_sess'][k][-3:]) for r in res]) for k in keys}

    lines = [
        f'10x Research Benchmark: Zero-Cue Lifetime Continual sEMG on NinaPro DB6 (10 subj x 10 sessions, 4ch, 8 cls)',
        f'{"Method":<34} | {"All 9 Sess":>10} | {"Early(2-4)":>10} | {"Late(8-10)":>10} | {"Drift(L-E)":>10}',
        '-' * 86,
    ]
    for k in keys:
        m_all = subj_means[k].mean()
        sd_all = subj_means[k].std(ddof=1)
        m_e = early_means[k].mean()
        m_l = late_means[k].mean()
        lines.append(f'{labels[k]:<34} | {m_all:6.2f}±{sd_all:4.1f} | {m_e:9.2f}% | {m_l:9.2f}% | {m_l - m_e:+9.2f}%')

    lines.append('')
    lines.append('Paired Comparisons across 10 Subjects (95% t-CI, Wilcoxon two-sided p):')
    pairs = [
        ('r20_0shot',   'base_fixed',    'R20 0-Shot vs Base-40D Fixed'),
        ('ar_rhcl_e0',  'r20_0shot',     'AR-RHCL(e=0) vs R20 0-Shot'),
        ('ar_rhcl_e0',  'naive_st',      'AR-RHCL(e=0) vs Naive Self-Train'),
        ('ar_rhcl_e0',  'sup_cue1_ref',  'AR-RHCL(e=0, 0-Cue) vs Supervised Cue1'),
        ('ar_rhcl_e20', 'r20_0shot',     'AR-RHCL(e=20%) vs R20 0-Shot'),
        ('ar_rhcl_e20', 'hind_noanc_e20','AR-RHCL(e=20%) vs Hindsight No-Anchor(e=20%)'),
        ('ar_rhcl_e20', 'sup_cue1_ref',  'AR-RHCL(e=20%, 0-Cue) vs Supervised Cue1'),
    ]
    for a_k, b_k, desc in pairs:
        diff = subj_means[a_k] - subj_means[b_k]
        md = diff.mean()
        se = diff.std(ddof=1) / np.sqrt(len(diff))
        ci = sst.t.ppf(0.975, len(diff) - 1) * se
        _, p_w = sst.wilcoxon(diff)
        n_pos = int(np.sum(diff > 0))
        lines.append(f'  {desc:<44}: {md:+6.2f} pts (95% CI [{md-ci:+6.2f}, {md+ci:+6.2f}]), p={p_w:.4f}, {n_pos}/10 higher')

    lines.append(f'\nElapsed: {time.time() - t0:.1f} s ({sum(r["n_later"] for r in res)} later re-donning sessions evaluated)')
    report = '\n'.join(lines)
    print(report)
    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    with open(a.out, 'w', encoding='utf-8') as f:
        f.write(report + '\n')


if __name__ == '__main__':
    main()
