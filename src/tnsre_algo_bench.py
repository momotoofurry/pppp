#!/usr/bin/env python3
"""IEEE TNSRE MCU-Deployable Cross-Day 4-ch sEMG Algorithm Benchmark.

Evaluates closed-form / O(1)-O(d^2) algorithms strictly deployable on STM32H753
(512 KB RAM, Cortex-M7 @ 480 MHz) across two real multi-day human datasets:
  1. GrabMyo (N=43 subjects, Days 1 / 8 / 29, G7 = 7 classes, 4-ch [0,2,4,6])
  2. NinaPro DB6 (N=10 subjects, 5 days x 2 sessions, 8 classes, 4-ch [0,2,4,6])

Experiments:
  --exp A : Multi-dataset geometric representation, alignment & classifier ablation
            (Base-40D, Log-40D, R4 No-RA LogC, EA-Log40D, AIRM-Whiten-Log40D,
             TS-10D, R20 Log40D+TS10, RPA Isotropic Scaling,
             Zero-Filter Multi-Band CSD SPD [2-band / 3-band / Hermitian],
             Joint-Band Spatial O(4) Manifold Procrustes, Tangent Procrustes,
             and OAS-LDA vs Cosine-LDA vs Shrinkage-RDA).
  --exp B : True zero-shot cross-day bootstrapping + Imperfect hindsight
            anti-poisoning benchmark (0%, 5%, 10%, 15%, 20%, 25% label noise),
            comparing Static 0-shot, Online Recursive Geodesic AIRM Mean (O(1) RAM),
            Unsupervised TTA, Naive Hindsight, Soft-Bayesian Hindsight, and
            Dual-Geometry Anti-Poisoning Gate (Riemannian Geodesic + LDA Margin).

Usage (in rf-emg Docker container):
  python3 /work/src/tnsre_algo_bench.py --exp A --jobs 16
  python3 /work/src/tnsre_algo_bench.py --exp B --jobs 16
"""
import argparse
import json
import multiprocessing as mp
import os
import sys
import time

import numpy as np
from scipy import stats as sst
from scipy.linalg import eigh
from scipy.signal import butter, resample_poly, sosfilt

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GRABMYO_ROOT = (
    '/grabmyo' if os.path.isdir('/grabmyo/Session1') else
    '/mnt/d/grabmyo/raw/gesture-recognition-and-biometrics-electromyogram-grabmyo-1.1.0'
)
DB6_ROOT = '/db6' if os.path.isdir('/db6') else '/mnt/d/db6_compact'

# ---- Shared signal-processing constants (exact match to STM32 features.c / riemann_grabmyo.py) ----
FS = 2000.0
SOS = butter(4, (10 * 2 / FS, 500 * 2 / FS), btype='bandpass', output='sos')
CH4 = [0, 2, 4, 6]
GM_MAP = [12, 11, 13, 14, 9, 10, 15, 16, 17]
G7 = [0, 1, 2, 3, 6, 7, 8]
DB6_GRASPS = (1, 3, 4, 6, 9, 10, 11)
DB6_K = 8
DB6_REST = 7
DB6_SESSIONS = [(d, t) for d in range(1, 6) for t in (1, 2)]


def read_wfdb(base):
    """Minimal WFDB reader for format-16 records -> (n, nsig) float64."""
    with open(base + '.hea') as f:
        lines = [x.strip() for x in f if x.strip() and not x.startswith('#')]
    nsig = int(lines[0].split()[1])
    gains, bases = [], []
    for ln in lines[1:1 + nsig]:
        p = ln.split()
        g = p[2].split('/')[0]
        if '(' in g:
            gv, bv = g.split('(')
            gains.append(float(gv))
            bases.append(float(bv.rstrip(')')))
        else:
            gains.append(float(g) if float(g) != 0 else 200.0)
            bases.append(0.0)
    raw = np.fromfile(base + '.dat', dtype='<i2')
    raw = raw[: len(raw) // nsig * nsig].reshape(-1, nsig).astype(np.float64)
    return (raw - np.array(bases)) / np.array(gains)


def oas_cov(E):
    """Exact closed-form Oracle Approximating Shrinkage (Chen et al., IEEE TSP 2010).
    Matches sklearn.covariance.oas(E, assume_centered=True) and STM32 oas_solve."""
    n, p = E.shape
    S = (E.T @ E) / max(n, 1)
    trS = float(np.trace(S))
    trS2 = float(np.sum(S * S))
    mu = trS / p
    num = (1.0 - 2.0 / p) * trS2 + trS * trS
    den = (n + 1.0 - 2.0 / p) * (trS2 - trS * trS / p)
    rho = 1.0 if den <= 1e-18 else float(np.clip(num / den, 0.0, 1.0))
    return (1.0 - rho) * S + (rho * mu + 1e-9) * np.eye(p)

WIN, STEP = 400, 200
UPPER_I, UPPER_J = np.triu_indices(4)
UPPER_W = np.where(UPPER_I == UPPER_J, 1.0, np.sqrt(2.0))
OFF_I, OFF_J = np.triu_indices(4, k=1)
HAMM = 0.54 - 0.46 * np.cos(2.0 * np.pi * np.arange(WIN) / WIN)
DF = FS / 512.0
FREQS = np.arange(257) * DF

# FFT bin masks for zero-extra-filter multi-band Cross-Spectral Density (CSD)
# 512-pt FFT at 2000 Hz -> df = 3.90625 Hz
BANDS_2 = [
    (FREQS >= 10.0) & (FREQS < 120.0),   # Low: 28 bins (11.7 - 117.2 Hz)
    (FREQS >= 120.0) & (FREQS <= 450.0),  # High: 85 bins (121.1 - 449.2 Hz)
]
BANDS_3 = [
    (FREQS >= 10.0) & (FREQS < 90.0),     # Low:  21 bins (11.7 - 89.8 Hz)
    (FREQS >= 90.0) & (FREQS < 200.0),    # Mid:  28 bins (93.8 - 199.2 Hz)
    (FREQS >= 200.0) & (FREQS <= 450.0),  # High: 64 bins (203.1 - 449.2 Hz)
]


# ---- SPD & Riemannian Manifold Primitives (4x4 real & Hermitian) ----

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
    return (V * np.exp(np.clip(w, -40.0, 40.0))) @ V.T


def herm_inv_sqrt(M, eps=1e-12):
    w, V = eigh(M)
    w = np.maximum(w, eps)
    return (V * (1.0 / np.sqrt(w))) @ V.conj().T


def herm_sqrt(M, eps=1e-12):
    w, V = eigh(M)
    w = np.maximum(w, eps)
    return (V * np.sqrt(w)) @ V.conj().T


def herm_log(M, eps=1e-12):
    w, V = eigh(M)
    w = np.maximum(w, eps)
    return (V * np.log(w)) @ V.conj().T


def herm_exp(M):
    w, V = eigh(M)
    return (V * np.exp(np.clip(w, -40.0, 40.0))) @ V.conj().T


def riemann_mean(covs, max_iter=20, tol=1e-5):
    """AIRM Frechet mean on Sym+(4) (or Herm+(4))."""
    is_complex = np.iscomplexobj(covs)
    inv_sq = herm_inv_sqrt if is_complex else sym_inv_sqrt
    sq = herm_sqrt if is_complex else sym_sqrt
    lg = herm_log if is_complex else sym_log
    ex = herm_exp if is_complex else sym_exp
    R = np.mean(covs, axis=0)
    for _ in range(max_iter):
        Ri = inv_sq(R)
        Rh = sq(R)
        S = np.zeros_like(R)
        for C in covs:
            S += lg(Ri @ C @ Ri)
        S /= len(covs)
        R = Rh @ ex(S) @ Rh
        if np.linalg.norm(S, 'fro') < tol:
            break
    return R


def tangent_feats(covs, R_ref, U=None):
    """Map Sym+(4) batch to 10D tangent space at R_ref, optional O(4) rotation U."""
    Ri = sym_inv_sqrt(R_ref)
    if U is not None:
        Ri = U.T @ Ri
    out = np.empty((len(covs), 10), dtype=np.float64)
    for i, C in enumerate(covs):
        L = sym_log(Ri @ C @ Ri.T)
        out[i] = L[UPPER_I, UPPER_J] * UPPER_W
    return out


def tangent_mats(covs, R_ref):
    """Map Sym+(4) batch to 4x4 symmetric tangent matrices at R_ref."""
    Ri = sym_inv_sqrt(R_ref)
    out = np.empty((len(covs), 4, 4), dtype=np.float64)
    for i, C in enumerate(covs):
        out[i] = sym_log(Ri @ C @ Ri)
    return out


def herm_tangent_feats(covs, R_ref):
    """Map Herm+(4) batch to 16D real tangent vector (10 real + 6 sqrt(2)*imag)."""
    Ri = herm_inv_sqrt(R_ref)
    out = np.empty((len(covs), 16), dtype=np.float64)
    for i, C in enumerate(covs):
        L = herm_log(Ri @ C @ Ri)
        out[i, :10] = L.real[UPPER_I, UPPER_J] * UPPER_W
        out[i, 10:] = L.imag[OFF_I, OFF_J] * np.sqrt(2.0)
    return out


def log_euclid_no_ra(covs):
    """R4 ablation: log(C) at identity I_4 (no AIRM congruence re-centering)."""
    out = np.empty((len(covs), 10), dtype=np.float64)
    for i, C in enumerate(covs):
        L = sym_log(C)
        out[i] = L[UPPER_I, UPPER_J] * UPPER_W
    return out


def fit_spatial_o4_procrustes(T_src_list, T_tgt_list, lam=0.5, max_iter=30):
    """Joint multi-band physical electrode rotation U in O(4) (only 6 DoF!).

    Minimizes sum_{b,c} || U^T T_tgt[b,c] U - T_src[b,c] ||_F^2 + lam * ||U - I||_F^2
    over U in O(4), where T_*_list is a list of (K, 4, 4) symmetric class mean tangent mats.
    Uses monotonic Riemannian gradient descent on O(4) with polar retraction.
    """
    def obj(U):
        val = lam * float(np.sum((U - np.eye(4)) ** 2))
        for Ts, Tt in zip(T_src_list, T_tgt_list):
            # diff = U^T Tt U - Ts
            diff = np.einsum('ji,kjl,lm->kim', U, Tt, U) - Ts
            val += float(np.sum(diff * diff))
        return val

    def grad_euc(U):
        # d/dU [ sum ||U^T Tt U - Ts||_F^2 ] = 4 sum (Tt U (U^T Tt U - Ts))
        # Since U^T U = I, tr(U^T Tt U U^T Tt U) = tr(Tt^2) is const!
        # So d/dU [ -2 sum tr(U^T Tt U Ts) + lam ||U - I||^2 ] = -4 sum Tt U Ts - 2 lam I
        G = -2.0 * lam * np.eye(4)
        for Ts, Tt in zip(T_src_list, T_tgt_list):
            G -= 4.0 * np.einsum('kij,jl,klm->im', Tt, U, Ts)
        return G

    def polar(A):
        P, _, Qt = np.linalg.svd(A)
        return P @ Qt

    U = np.eye(4)
    cur = obj(U)
    step = 0.05
    for _ in range(max_iter):
        Ge = grad_euc(U)
        # Riemannian gradient on O(4): Gr = Ge - U sym(U^T Ge)
        UtG = U.T @ Ge
        Gr = Ge - 0.5 * U @ (UtG + UtG.T)
        if np.linalg.norm(Gr, 'fro') < 1e-6:
            break
        accepted = False
        for _ls in range(10):
            U_try = polar(U - step * Gr)
            val = obj(U_try)
            if val < cur - 1e-9:
                U, cur = U_try, val
                step = min(step * 1.3, 0.5)
                accepted = True
                break
            step *= 0.5
        if not accepted:
            break
    return U


def fit_shrunk_procrustes(M_tgt, M_src, lam=2.0):
    """Regularized orthogonal Procrustes Q in O(d): min ||M_tgt Q - M_src||_F^2 + lam ||Q - I||_F^2."""
    d = M_src.shape[1]
    A = M_tgt.T @ M_src + lam * np.eye(d)
    P, _, Qt = np.linalg.svd(A)
    return P @ Qt


# ---- Feature Extraction (40D + Broadband SPD + Multi-Band Real/Hermitian CSD) ----

def extract_windows_from_segments(segs):
    """segs: (nw, 4, WIN) filtered 2 kHz windows -> dict of features and 4x4 SPD matrices."""
    nw = len(segs)
    F = np.empty((nw, 40), dtype=np.float64)
    cov_bb = np.empty((nw, 4, 4), dtype=np.float64)
    cov_b2 = np.empty((2, nw, 4, 4), dtype=np.float64)
    cov_b3 = np.empty((3, nw, 4, 4), dtype=np.float64)
    cov_h2 = np.empty((2, nw, 4, 4), dtype=np.complex128)
    I4 = np.eye(4)
    for w in range(nw):
        seg = segs[w]
        rms = np.sqrt(np.mean(seg * seg, axis=1))
        d = np.diff(seg, axis=1)
        wl = np.sum(np.abs(d), axis=1)
        zc = np.sum((np.signbit(seg[:, :-1]) != np.signbit(seg[:, 1:])) & (np.abs(d) > 0), axis=1)
        ssc = np.sum(
            (np.signbit(d[:, :-1]) != np.signbit(d[:, 1:])) &
            (np.maximum(np.abs(d[:, :-1]), np.abs(d[:, 1:])) > 0), axis=1)
        mav = np.mean(np.abs(seg), axis=1)
        c = seg - seg.mean(axis=1, keepdims=True)
        m2 = np.mean(c * c, axis=1)
        m3 = np.mean(c * c * c, axis=1)
        skw = np.where(m2 > 0, m3 / (m2 * np.sqrt(np.maximum(m2, 1e-30))), 0.0)
        spec = np.fft.rfft(seg * HAMM[None, :], n=512, axis=1)  # (4, 257) complex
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
        F[w, 0:4] = rms
        F[w, 4:8] = wl
        F[w, 8:12] = ssc
        F[w, 12:16] = zc
        F[w, 16:20] = mav
        F[w, 20:24] = skw
        F[w, 24:28] = vcf
        F[w, 28:32] = mdf
        F[w, 32:36] = mnf
        F[w, 36:40] = pkf

        C = (c @ c.T) / WIN
        tr = np.trace(C)
        cov_bb[w] = C + (1e-6 * tr + 1e-15) * I4

        # Zero-extra-filter Cross-Spectral Density from existing 512-pt FFT
        for bi, mask in enumerate(BANDS_2):
            Sb = spec[:, mask]
            H = (Sb @ Sb.conj().T) / mask.sum()
            trh = float(np.trace(H).real)
            reg = (1e-4 * trh + 1e-15) * I4
            cov_b2[bi, w] = H.real + reg
            cov_h2[bi, w] = H + reg
        for bi, mask in enumerate(BANDS_3):
            Sb = spec[:, mask]
            Cr = (Sb.real @ Sb.real.T + Sb.imag @ Sb.imag.T) / mask.sum()
            trr = float(np.trace(Cr))
            cov_b3[bi, w] = Cr + (1e-4 * trr + 1e-15) * I4
    return F, cov_bb, cov_b2, cov_b3, cov_h2


def extract_f40_only(segs):
    """Fast 40D feature extraction (used after Euclidean / AIRM signal whitening)."""
    nw = len(segs)
    F = np.empty((nw, 40), dtype=np.float64)
    for w in range(nw):
        seg = segs[w]
        rms = np.sqrt(np.mean(seg * seg, axis=1))
        d = np.diff(seg, axis=1)
        wl = np.sum(np.abs(d), axis=1)
        zc = np.sum((np.signbit(seg[:, :-1]) != np.signbit(seg[:, 1:])) & (np.abs(d) > 0), axis=1)
        ssc = np.sum(
            (np.signbit(d[:, :-1]) != np.signbit(d[:, 1:])) &
            (np.maximum(np.abs(d[:, :-1]), np.abs(d[:, 1:])) > 0), axis=1)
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
        F[w, 0:4] = rms
        F[w, 4:8] = wl
        F[w, 8:12] = ssc
        F[w, 12:16] = zc
        F[w, 16:20] = mav
        F[w, 20:24] = skw
        F[w, 24:28] = vcf
        F[w, 28:32] = mdf
        F[w, 32:36] = mnf
        F[w, 36:40] = pkf
    return F


def log_amp_40(F):
    Fl = F.copy()
    for sl in (slice(0, 4), slice(4, 8), slice(16, 20)):
        Fl[:, sl] = np.log(np.maximum(Fl[:, sl], 1e-12))
    return Fl


def zscore_pair(X_cal, X_te):
    mu = X_cal.mean(axis=0)
    sd = X_cal.std(axis=0)
    inv = np.where(sd > 1e-12, 1.0 / sd, 0.0)
    return (X_cal - mu) * inv, (X_te - mu) * inv


def iso_scale_pair(X_cal, X_te):
    """RPA Step 2: Isotropic Riemannian dispersion scaling (preserves O(4) geometry!)."""
    # Zero-mean is already satisfied at AIRM Frechet mean, so only scale by scalar dispersion
    disp = np.sqrt(np.mean(np.sum(X_cal * X_cal, axis=1)) / X_cal.shape[1])
    inv = 1.0 / max(disp, 1e-12)
    return X_cal * inv, X_te * inv


# ---- Classifiers (all closed-form, MCU-deployable) ----

def fit_predict_oas_lda(X_tr, y_tr, X_te, y_te, classes, cosine=False):
    if cosine:
        X_tr = X_tr / np.maximum(np.linalg.norm(X_tr, axis=1, keepdims=True), 1e-12)
        X_te = X_te / np.maximum(np.linalg.norm(X_te, axis=1, keepdims=True), 1e-12)
    mu_c, E = {}, []
    for c in classes:
        Xc = X_tr[y_tr == c]
        mu_c[c] = Xc.mean(axis=0)
        E.append(Xc - mu_c[c])
    C = oas_cov(np.vstack(E))
    W = np.array([np.linalg.solve(C, mu_c[c]) for c in classes])
    b = np.array([-0.5 * float(mu_c[c] @ W[i]) for i, c in enumerate(classes)])
    pred = np.array([classes[i] for i in (X_te @ W.T + b[None, :]).argmax(axis=1)])
    return 100.0 * float(np.mean([np.mean(pred[y_te == c] == c) for c in classes]))


def fit_predict_shrink_rda(X_tr, y_tr, X_te, y_te, classes, gamma=0.25):
    """Friedman Regularized QDA: Sigma_c = (1 - gamma) * Sigma_pool_OAS + gamma * Sigma_c_OAS."""
    mu_c, E = {}, []
    for c in classes:
        Xc = X_tr[y_tr == c]
        mu_c[c] = Xc.mean(axis=0)
        E.append(Xc - mu_c[c])
    C_pool = oas_cov(np.vstack(E))
    scores = np.empty((len(X_te), len(classes)), dtype=np.float64)
    for i, c in enumerate(classes):
        Xc = X_tr[y_tr == c]
        Ec = Xc - mu_c[c]
        if len(Xc) > 2:
            Cc = oas_cov(Ec)
        else:
            Cc = C_pool
        S = (1.0 - gamma) * C_pool + gamma * Cc
        sign, logdet = np.linalg.slogdet(S)
        diff = X_te - mu_c[c]
        sol = np.linalg.solve(S, diff.T).T
        scores[:, i] = -0.5 * (np.sum(diff * sol, axis=1) + logdet)
    pred = np.array([classes[i] for i in scores.argmax(axis=1)])
    return 100.0 * float(np.mean([np.mean(pred[y_te == c] == c) for c in classes]))


# ---- Dataset Loaders (returning raw filtered segments per session & trial) ----

def load_grabmyo_subject(subj):
    """Load GrabMyo participant (Sessions 1, 2, 3 = Days 1, 8, 29), 4-ch [0,2,4,6], G7."""
    root = GRABMYO_ROOT
    sessions = []
    for s in (1, 2, 3):
        d = os.path.join(root, f'Session{s}', f'session{s}_participant{subj}')
        # Organize by trial_idx 1..7 and class c in G7
        cal_segs, cal_y = [], []
        stream_trials = []  # trials 2..4 (list of (segs, c))
        te_segs, te_y = [], []
        for c in G7:
            gm = GM_MAP[c]
            for t in range(1, 8):
                X = read_wfdb(os.path.join(d, f'session{s}_participant{subj}_gesture{gm}_trial{t}'))
                Y = (resample_poly(X[:, CH4], 125, 128, axis=0) * 1e-3).T.astype(np.float64)
                Xf = sosfilt(SOS, Y, axis=1)
                nw = (Xf.shape[1] - WIN) // STEP + 1
                segs = np.stack([Xf[:, w * STEP:w * STEP + WIN] for w in range(5, nw)], axis=0)
                if t == 1:
                    segs = segs[:30]
                    cal_segs.append(segs)
                    cal_y.append(np.full(len(segs), c, dtype=int))
                elif t in (2, 3, 4):
                    stream_trials.append((t, c, segs[:30]))
                else:
                    te_segs.append(segs)
                    te_y.append(np.full(len(segs), c, dtype=int))
        sessions.append({
            'cal_segs': np.concatenate(cal_segs, axis=0),
            'cal_y': np.concatenate(cal_y),
            'stream_trials': stream_trials,
            'te_segs': np.concatenate(te_segs, axis=0),
            'te_y': np.concatenate(te_y),
        })
    return sessions


def _db6_mid(idx, nw=10):
    if len(idx) <= nw:
        return idx
    a = (len(idx) - nw) // 2
    return idx[a:a + nw]


def load_db6_subject(subj):
    """Load NinaPro DB6 subject (10 sessions D1T1..D5T2), 4-ch [0,2,4,6], 8 classes."""
    raw_dir = os.path.join(DB6_ROOT, 'raw')
    sessions = []
    for d, t in DB6_SESSIONS:
        z = np.load(os.path.join(raw_dir, f'S{subj}_D{d}_T{t}.npz'))
        emg4 = z['emg8'][:, CH4].T.astype(np.float64)  # (4, n) at 2000 Hz
        rs = z['restimulus']
        rr = z['rerepetition']
        n = emg4.shape[1]
        nw = (n - WIN) // STEP + 1
        seg_id = np.r_[0, np.cumsum(rs[1:] != rs[:-1])].astype(np.int32)
        s0 = np.arange(nw) * STEP
        s1 = s0 + WIN - 1
        pure = seg_id[s0] == seg_id[s1]
        lab = np.where(pure, rs[s0], -1)
        rep = np.where(pure, rr[s0], -1)
        sg = np.where(pure, seg_id[s0], -1)

        tr = []
        incomplete = False
        for g in DB6_GRASPS:
            reps = []
            for r in range(1, 13):
                idx = np.flatnonzero((lab == g) & (rep == r))
                if len(idx) < 3:
                    incomplete = True
                    reps.append(None)
                else:
                    reps.append(_db6_mid(idx, 10))
            tr.append(reps)
        rs_segs = [np.flatnonzero(sg == sid) for sid in np.unique(sg[lab == 0])]
        rs_segs = [i for i in rs_segs if len(i) >= 10]
        if len(rs_segs) < 12:
            incomplete = True
        else:
            pick = np.round(np.linspace(0, len(rs_segs) - 1, 12)).astype(int)
            tr.append([_db6_mid(rs_segs[k], 10) for k in pick])

        if incomplete:
            continue

        Xf = sosfilt(SOS, emg4, axis=1)

        def gather(rep_indices):
            segs_l, y_l = [], []
            for c in range(DB6_K):
                for r_idx in rep_indices:
                    wids = tr[c][r_idx]
                    segs_l.append(np.stack([Xf[:, w * STEP:w * STEP + WIN] for w in wids], axis=0))
                    y_l.append(np.full(len(wids), c, dtype=int))
            return np.concatenate(segs_l, axis=0), np.concatenate(y_l)

        if len(sessions) == 0:
            # Session 0 (D1T1): use all 12 reps for Day-1 model (matches db6_sim.py)
            cal_segs, cal_y = gather(range(12))
            te_segs, te_y = gather(range(6, 12))
            stream_trials = []
        else:
            cal_segs, cal_y = gather([0])
            te_segs, te_y = gather(range(6, 12))
            stream_trials = []
            for r_idx in range(1, 6):
                for c in range(DB6_K):
                    wids = tr[c][r_idx]
                    s_arr = np.stack([Xf[:, w * STEP:w * STEP + WIN] for w in wids], axis=0)
                    stream_trials.append((r_idx, c, s_arr))

        sessions.append({
            'tag': f'D{d}T{t}',
            'cal_segs': cal_segs,
            'cal_y': cal_y,
            'stream_trials': stream_trials,
            'te_segs': te_segs,
            'te_y': te_y,
        })
    return sessions


# ---- Experiment A: Representation, Alignment & Classifier Ablation ----

EXP_A_METHODS = [
    'Base-40D',
    'Log-40D(R16)',
    'Log40D+LogC(R4)',
    'EA-Log40D',
    'AIRM-W-Log40D',
    'TS-10D(AIRM)',
    'R20:Log40+TS10',
    'R20-Iso(RPA2)',
    'AIRM-W+TS10',
    'MB2-TS20(CSD)',
    'MB3-TS30(CSD)',
    'MB3-TS30-Iso',
    'MB2-Herm32',
    'AIRM-W+MB3-Iso',
    'MB3+O4-Proc',
    'MB3+Tan-Proc',
    'MB3-CosLDA',
    'MB3-RDA(0.2)',
]


def prepare_session_features(sess):
    """Compute all feature blocks for one session (unsupervised alignment stats from cal_segs)."""
    Fc, Cbb_c, Cb2_c, Cb3_c, Ch2_c = extract_windows_from_segments(sess['cal_segs'])
    Ft, Cbb_t, Cb2_t, Cb3_t, Ch2_t = extract_windows_from_segments(sess['te_segs'])

    # Broadband Euclidean & AIRM mean
    R_eucl = np.mean(Cbb_c, axis=0)
    R_airm = riemann_mean(Cbb_c)
    R_b2 = [riemann_mean(Cb2_c[b]) for b in range(2)]
    R_b3 = [riemann_mean(Cb3_c[b]) for b in range(3)]
    R_h2 = [riemann_mean(Ch2_c[b]) for b in range(2)]

    # Raw signal whitening (EA and AIRM-Whiten) -> Log40D
    W_ea = sym_inv_sqrt(R_eucl)
    W_airm = sym_inv_sqrt(R_airm)
    ea_cal = log_amp_40(extract_f40_only(np.einsum('ij,njt->nit', W_ea, sess['cal_segs'])))
    ea_te = log_amp_40(extract_f40_only(np.einsum('ij,njt->nit', W_ea, sess['te_segs'])))
    aw_cal = log_amp_40(extract_f40_only(np.einsum('ij,njt->nit', W_airm, sess['cal_segs'])))
    aw_te = log_amp_40(extract_f40_only(np.einsum('ij,njt->nit', W_airm, sess['te_segs'])))

    # Base-40D & Log-40D
    Zc_b, Zt_b = zscore_pair(Fc, Ft)
    Zc_l, Zt_l = zscore_pair(log_amp_40(Fc), log_amp_40(Ft))
    Zc_ea, Zt_ea = zscore_pair(ea_cal, ea_te)
    Zc_aw, Zt_aw = zscore_pair(aw_cal, aw_te)

    # No-RA log(C) (R4)
    Zc_r4, Zt_r4 = zscore_pair(log_euclid_no_ra(Cbb_c), log_euclid_no_ra(Cbb_t))

    # Broadband AIRM TS-10D (z-score vs Isotropic RPA-2)
    TS_c, TS_t = tangent_feats(Cbb_c, R_airm), tangent_feats(Cbb_t, R_airm)
    Zc_ts, Zt_ts = zscore_pair(TS_c, TS_t)
    Ic_ts, It_ts = iso_scale_pair(TS_c, TS_t)

    # 2-Band CSD TS-20D
    b2_c = [tangent_feats(Cb2_c[b], R_b2[b]) for b in range(2)]
    b2_t = [tangent_feats(Cb2_t[b], R_b2[b]) for b in range(2)]
    Zc_b2, Zt_b2 = zscore_pair(np.hstack(b2_c), np.hstack(b2_t))

    # 3-Band CSD TS-30D (z-score vs per-band isotropic)
    b3_c = [tangent_feats(Cb3_c[b], R_b3[b]) for b in range(3)]
    b3_t = [tangent_feats(Cb3_t[b], R_b3[b]) for b in range(3)]
    Zc_b3, Zt_b3 = zscore_pair(np.hstack(b3_c), np.hstack(b3_t))
    iso_b3_c, iso_b3_t = [], []
    for b in range(3):
        ic, it = iso_scale_pair(b3_c[b], b3_t[b])
        iso_b3_c.append(ic)
        iso_b3_t.append(it)
    Ic_b3, It_b3 = np.hstack(iso_b3_c), np.hstack(iso_b3_t)

    # 2-Band Hermitian CSD (32D: real + imag phase lag)
    h2_c = [herm_tangent_feats(Ch2_c[b], R_h2[b]) for b in range(2)]
    h2_t = [herm_tangent_feats(Ch2_t[b], R_h2[b]) for b in range(2)]
    Zc_h2, Zt_h2 = zscore_pair(np.hstack(h2_c), np.hstack(h2_t))

    # Raw 4x4 tangent matrices per 3-band for spatial O(4) Procrustes
    Tm3_c = [tangent_mats(Cb3_c[b], R_b3[b]) for b in range(3)]
    Tm3_t = [tangent_mats(Cb3_t[b], R_b3[b]) for b in range(3)]

    return {
        'y_cal': sess['cal_y'],
        'y_te': sess['te_y'],
        'Zc_l': Zc_l, 'Zt_l': Zt_l,
        'Zc_aw': Zc_aw, 'Zt_aw': Zt_aw,
        'R_b3': R_b3, 'Cb3_c': Cb3_c, 'Cb3_t': Cb3_t,
        'Tm3_c': Tm3_c, 'Tm3_t': Tm3_t,
        'feats': {
            'Base-40D': (Zc_b, Zt_b),
            'Log-40D(R16)': (Zc_l, Zt_l),
            'Log40D+LogC(R4)': (np.hstack([Zc_l, Zc_r4]), np.hstack([Zt_l, Zt_r4])),
            'EA-Log40D': (Zc_ea, Zt_ea),
            'AIRM-W-Log40D': (Zc_aw, Zt_aw),
            'TS-10D(AIRM)': (Zc_ts, Zt_ts),
            'R20:Log40+TS10': (np.hstack([Zc_l, Zc_ts]), np.hstack([Zt_l, Zt_ts])),
            'R20-Iso(RPA2)': (np.hstack([Zc_l, Ic_ts]), np.hstack([Zt_l, It_ts])),
            'AIRM-W+TS10': (np.hstack([Zc_aw, Zc_ts]), np.hstack([Zt_aw, Zt_ts])),
            'MB2-TS20(CSD)': (np.hstack([Zc_l, Zc_b2]), np.hstack([Zt_l, Zt_b2])),
            'MB3-TS30(CSD)': (np.hstack([Zc_l, Zc_b3]), np.hstack([Zt_l, Zt_b3])),
            'MB3-TS30-Iso': (np.hstack([Zc_l, Ic_b3]), np.hstack([Zt_l, It_b3])),
            'MB2-Herm32': (np.hstack([Zc_l, Zc_h2]), np.hstack([Zt_l, Zt_h2])),
            'AIRM-W+MB3-Iso': (np.hstack([Zc_aw, Ic_b3]), np.hstack([Zt_aw, It_b3])),
        },
    }


def eval_subject_exp_a(args):
    dataset, subj = args
    if dataset == 'grabmyo':
        raw_sessions = load_grabmyo_subject(subj)
        classes = G7
    else:
        raw_sessions = load_db6_subject(subj)
        classes = list(range(DB6_K))

    sdata = [prepare_session_features(s) for s in raw_sessions]
    out = {}

    # Standard representation methods (cue / acc / zero-shot)
    base_methods = list(sdata[0]['feats'].keys())
    for m in base_methods:
        cues, accs, zshots = [], [], []
        X_acc, y_acc = [], []
        X1, y1 = sdata[0]['feats'][m][0], sdata[0]['y_cal']
        for i, sd in enumerate(sdata):
            Xc, Xt = sd['feats'][m]
            yc, yt = sd['y_cal'], sd['y_te']
            X_acc.append(Xc)
            y_acc.append(yc)
            if i > 0:
                cues.append(fit_predict_oas_lda(Xc, yc, Xt, yt, classes))
                accs.append(fit_predict_oas_lda(np.vstack(X_acc), np.concatenate(y_acc), Xt, yt, classes))
                zshots.append(fit_predict_oas_lda(X1, y1, Xt, yt, classes))
        out[m] = (float(np.mean(cues)), float(np.mean(accs)), float(np.mean(zshots)))

    # Spatial O(4) Joint Multi-Band Procrustes on MB3-TS30-Iso (uses 1-cue to align rotation U -> Day 1!)
    # Compute Day-1 class mean tangent matrices per band
    y1 = sdata[0]['y_cal']
    T1_means = [np.stack([sdata[0]['Tm3_c'][b][y1 == c].mean(0) for c in classes], axis=0) for b in range(3)]
    X1_mb3_iso = sdata[0]['feats']['MB3-TS30-Iso'][0]
    cues_o4, accs_o4, z_o4 = [], [], []
    X_acc_o4, y_acc_o4 = [X1_mb3_iso], [y1]
    for i, sd in enumerate(sdata[1:], start=1):
        yc, yt = sd['y_cal'], sd['y_te']
        Tt_means = [np.stack([sd['Tm3_c'][b][yc == c].mean(0) for c in classes], axis=0) for b in range(3)]
        U = fit_spatial_o4_procrustes(T1_means, Tt_means, lam=0.5)
        # Rotate each band's tangent matrices: U^T T U -> 10D vector -> per-band isotropic scale
        rc_l, rt_l = [], []
        for b in range(3):
            Tc_rot = np.einsum('ji,njl,lm->nim', U, sd['Tm3_c'][b], U)
            Tt_rot = np.einsum('ji,njl,lm->nim', U, sd['Tm3_t'][b], U)
            vc = Tc_rot[:, UPPER_I, UPPER_J] * UPPER_W
            vt = Tt_rot[:, UPPER_I, UPPER_J] * UPPER_W
            ic, it = iso_scale_pair(vc, vt)
            rc_l.append(ic)
            rt_l.append(it)
        Xc_rot = np.hstack([sd['Zc_l'], np.hstack(rc_l)])
        Xt_rot = np.hstack([sd['Zt_l'], np.hstack(rt_l)])
        X_acc_o4.append(Xc_rot)
        y_acc_o4.append(yc)
        cues_o4.append(fit_predict_oas_lda(Xc_rot, yc, Xt_rot, yt, classes))
        accs_o4.append(fit_predict_oas_lda(np.vstack(X_acc_o4), np.concatenate(y_acc_o4), Xt_rot, yt, classes))
        # Day-1 model applied to O(4)-rotated target (few-shot rotation alignment only, no classifier refit)
        z_o4.append(fit_predict_oas_lda(X1_mb3_iso, y1, Xt_rot, yt, classes))
    out['MB3+O4-Proc'] = (float(np.mean(cues_o4)), float(np.mean(accs_o4)), float(np.mean(z_o4)))

    # Shrunk Tangent-Space Procrustes on MB3-TS30-Iso (30x30 shrunk orthogonal alignment)
    M1_tan = np.stack([X1_mb3_iso[y1 == c, 40:].mean(0) for c in classes], axis=0)
    cues_tp, accs_tp, z_tp = [], [], []
    X_acc_tp, y_acc_tp = [X1_mb3_iso], [y1]
    for i, sd in enumerate(sdata[1:], start=1):
        yc, yt = sd['y_cal'], sd['y_te']
        Xc_m, Xt_m = sd['feats']['MB3-TS30-Iso']
        Mt_tan = np.stack([Xc_m[yc == c, 40:].mean(0) for c in classes], axis=0)
        Q = fit_shrunk_procrustes(Mt_tan, M1_tan, lam=2.0)
        Xc_q = np.hstack([Xc_m[:, :40], Xc_m[:, 40:] @ Q])
        Xt_q = np.hstack([Xt_m[:, :40], Xt_m[:, 40:] @ Q])
        X_acc_tp.append(Xc_q)
        y_acc_tp.append(yc)
        cues_tp.append(fit_predict_oas_lda(Xc_q, yc, Xt_q, yt, classes))
        accs_tp.append(fit_predict_oas_lda(np.vstack(X_acc_tp), np.concatenate(y_acc_tp), Xt_q, yt, classes))
        z_tp.append(fit_predict_oas_lda(X1_mb3_iso, y1, Xt_q, yt, classes))
    out['MB3+Tan-Proc'] = (float(np.mean(cues_tp)), float(np.mean(accs_tp)), float(np.mean(z_tp)))

    # Classifier comparisons on MB3-TS30-Iso: Cosine-LDA & Shrinkage-RDA
    for name, fn in [
        ('MB3-CosLDA', lambda Xtr, ytr, Xte, yte: fit_predict_oas_lda(Xtr, ytr, Xte, yte, classes, cosine=True)),
        ('MB3-RDA(0.2)', lambda Xtr, ytr, Xte, yte: fit_predict_shrink_rda(Xtr, ytr, Xte, yte, classes, gamma=0.2)),
    ]:
        cues_k, accs_k, z_k = [], [], []
        X_acc_k, y_acc_k = [], []
        X1_k = sdata[0]['feats']['MB3-TS30-Iso'][0]
        for i, sd in enumerate(sdata):
            Xc_k, Xt_k = sd['feats']['MB3-TS30-Iso']
            yc, yt = sd['y_cal'], sd['y_te']
            X_acc_k.append(Xc_k)
            y_acc_k.append(yc)
            if i > 0:
                cues_k.append(fn(Xc_k, yc, Xt_k, yt))
                accs_k.append(fn(np.vstack(X_acc_k), np.concatenate(y_acc_k), Xt_k, yt))
                z_k.append(fn(X1_k, y1, Xt_k, yt))
        out[name] = (float(np.mean(cues_k)), float(np.mean(accs_k)), float(np.mean(z_k)))

    return subj, out


# ---- Experiment B: True Zero-Shot Bootstrapping + Imperfect Hindsight Anti-Poisoning ----

class OnlineOasLDA:
    """MCU-exact running-sum OAS-LDA with forgetting & weighted/soft updates."""

    def __init__(self, d, classes, decay=0.97):
        self.d = d
        self.classes = list(classes)
        self.c2i = {c: i for i, c in enumerate(self.classes)}
        self.K = len(self.classes)
        self.decay = decay
        self.G = np.zeros((d, d), dtype=np.float64)
        self.s = np.zeros((self.K, d), dtype=np.float64)
        self.n = np.zeros(self.K, dtype=np.float64)
        self.W = None
        self.b = None
        self.mu = None
        self.S_inv = None

    def add(self, X, y):
        self.G += X.T @ X
        for i, c in enumerate(self.classes):
            m = (y == c)
            if np.any(m):
                self.s[i] += X[m].sum(axis=0)
                self.n[i] += float(m.sum())

    def fit(self):
        N = float(self.n.sum())
        mu = self.s / np.maximum(self.n[:, None], 1e-9)
        S = (self.G - (mu.T * self.n) @ mu) / max(N, 1.0)
        # Closed-form OAS shrinkage (Chen et al. 2010, exact match to STM32 oas_solve)
        p = self.d
        trS = float(np.trace(S))
        trS2 = float(np.sum(S * S))
        mu_tr = trS / p
        num = (1.0 - 2.0 / p) * trS2 + trS * trS
        den = (N + 1.0 - 2.0 / p) * (trS2 - trS * trS / p)
        rho = 1.0 if den <= 1e-18 else float(np.clip(num / den, 0.0, 1.0))
        S_reg = (1.0 - rho) * S + (rho * mu_tr + 1e-6) * np.eye(p)
        self.W = np.linalg.solve(S_reg, mu.T).T
        self.b = -0.5 * np.sum(mu * self.W, axis=1)
        self.mu = mu
        self.S_inv = np.linalg.inv(S_reg)
        return self

    def scores(self, X):
        return X @ self.W.T + self.b[None, :]

    def predict_bal(self, X, y):
        pred_idx = self.scores(X).argmax(axis=1)
        pred = np.array([self.classes[i] for i in pred_idx])
        return 100.0 * float(np.mean([np.mean(pred[y == c] == c) for c in self.classes]))

    def copy(self):
        o = OnlineOasLDA(self.d, self.classes, self.decay)
        o.G, o.s, o.n = self.G.copy(), self.s.copy(), self.n.copy()
        return o.fit()

    def update_hard(self, X, cls_idx, weight=1.0):
        eff_decay = self.decay ** weight
        self.G = eff_decay * self.G + weight * (X.T @ X)
        self.s = eff_decay * self.s
        self.n = eff_decay * self.n
        self.s[cls_idx] += weight * X.sum(axis=0)
        self.n[cls_idx] += weight * len(X)
        self.fit()

    def update_soft(self, X, q_vec, weight=1.0):
        eff_decay = self.decay ** weight
        self.G = eff_decay * self.G + weight * (X.T @ X)
        self.s = eff_decay * self.s + weight * np.outer(q_vec, X.sum(axis=0))
        self.n = eff_decay * self.n + weight * q_vec * len(X)
        self.fit()


def online_geodesic_airm_step(R, C, eta):
    """O(1)-RAM Online Recursive Geodesic AIRM Mean update on Sym+(4)."""
    Ri = sym_inv_sqrt(R)
    Rh = sym_sqrt(R)
    L = sym_log(Ri @ C @ Ri)
    return Rh @ sym_exp(eta * L) @ Rh


def extract_mb3_features_online_stats(segs, mu_l, sd_l, R_b3, disp_b3):
    """Extract MB3-TS30-Iso features using current running online stats (strictly causal!)."""
    F, _, _, Cb3, _ = extract_windows_from_segments(segs)
    Fl = log_amp_40(F)
    inv_sd = np.where(sd_l > 1e-12, 1.0 / sd_l, 0.0)
    Zl = (Fl - mu_l) * inv_sd
    t_list = []
    for b in range(3):
        tb = tangent_feats(Cb3[b], R_b3[b])
        t_list.append(tb / max(disp_b3[b], 1e-12))
    return np.hstack([Zl] + t_list), Fl, Cb3


def eval_subject_exp_b(args):
    """True zero-shot bootstrapping + imperfect hindsight anti-poisoning benchmark.

    Protocol (strictly causal, ZERO new-day calibration cues!):
      - Day 1 (session 0): train initial Day-1 model on Day-1 cal + stream trials (GrabMyo trials 1-4; DB6 D1T1 all 12 reps).
      - Later sessions (Days 8 & 29 for GrabMyo; D1T2..D5T2 for DB6):
        Stream trials (trial 1 + trials 2-4 for GrabMyo; reps 1-6 for DB6) arrive in random order
        with ZERO ground-truth calibration cues.
        Each trial receives an imperfect hindsight label `y_hint` corrupted with probability `noise_p`
        in {0.0, 0.05, 0.10, 0.15, 0.20, 0.25}.
        Also evaluates strictly causal Online Recursive Geodesic AIRM Mean (O(1) RAM) vs batch alignment.
      - Evaluate balanced accuracy on held-out test trials (GrabMyo trials 5-7; DB6 reps 7-12).
    """
    dataset, subj = args
    if dataset == 'grabmyo':
        raw_sessions = load_grabmyo_subject(subj)
        classes = G7
    else:
        raw_sessions = load_db6_subject(subj)
        classes = list(range(DB6_K))
    K = len(classes)
    c2i = {c: i for i, c in enumerate(classes)}

    # --- Build Day-1 training pool (all non-test trials on Day 1) ---
    s0 = raw_sessions[0]
    if dataset == 'grabmyo':
        d1_segs = [s0['cal_segs']] + [seg for _, _, seg in s0['stream_trials']]
        d1_y = [s0['cal_y']] + [np.full(len(seg), c, dtype=int) for _, c, seg in s0['stream_trials']]
        d1_segs = np.concatenate(d1_segs, axis=0)
        d1_y = np.concatenate(d1_y)
    else:
        d1_segs, d1_y = s0['cal_segs'], s0['cal_y']

    _, Cbb_0, _, Cb3_0, _ = extract_windows_from_segments(d1_segs)
    R0_bb = riemann_mean(Cbb_0)
    W0_bb = sym_inv_sqrt(R0_bb)
    Fl0 = log_amp_40(extract_f40_only(np.einsum('ij,njt->nit', W0_bb, d1_segs)))
    mu0, sd0 = Fl0.mean(0), Fl0.std(0)
    R0_b3 = [riemann_mean(Cb3_0[b]) for b in range(3)]
    t0_list = [tangent_feats(Cb3_0[b], R0_b3[b]) for b in range(3)]
    disp0_b3 = [float(np.sqrt(np.mean(np.sum(t * t, axis=1)) / 10.0)) for t in t0_list]
    inv0 = np.where(sd0 > 1e-12, 1.0 / sd0, 0.0)
    X0 = np.hstack([(Fl0 - mu0) * inv0] + [t0_list[b] / max(disp0_b3[b], 1e-12) for b in range(3)])

    base_mdl = OnlineOasLDA(70, classes, decay=0.985)
    base_mdl.add(X0, d1_y)
    base_mdl.fit()

    NOISES = (0.0, 0.05, 0.10, 0.15, 0.20, 0.25)
    MODES = [
        'Static-NoAlign',       # Raw Day-1 stats + Day-1 model (worst baseline)
        'Static-OnlineAIRM',    # Strictly causal O(1) Recursive AIRM-W+MB3 + Day-1 model (0 labels!)
        'Unsup-TTA',            # Online AIRM-W+MB3 + Unsupervised entropy-weighted TTA (0 labels!)
        'Hindsight-Naive',      # Online AIRM-W+MB3 + Naive hard hindsight update
        'Hindsight-SoftBayes',  # Online AIRM-W+MB3 + Bayesian soft hindsight (task_sim2 style)
        'Hindsight-DualGate',   # Online AIRM-W+MB3 + Dual-Geometry Anti-Poisoning Gate (Riemann + Margin + Soft)
        'Hindsight-Oracle',     # Online AIRM-W+MB3 + Clean 0%-noise oracle upper bound
    ]
    res = {p: {m: [] for m in MODES} for p in NOISES}

    # Pre-extract per-session stream trials (raw segs + Cbb + Cb3) and test trials
    later_cache = []
    for sd in raw_sessions[1:]:
        st_trials = []
        for c in classes:
            m = (sd['cal_y'] == c)
            if np.any(m):
                segs_c = sd['cal_segs'][m]
                _, Cbbc, _, Cb3c, _ = extract_windows_from_segments(segs_c)
                st_trials.append((c, segs_c, Cbbc, Cb3c))
        for _, c, segs in sd['stream_trials']:
            _, Cbbc, _, Cb3c, _ = extract_windows_from_segments(segs)
            st_trials.append((c, segs, Cbbc, Cb3c))
        _, Cbbt, _, Cb3t, _ = extract_windows_from_segments(sd['te_segs'])
        later_cache.append((st_trials, sd['te_segs'], Cbbt, Cb3t, sd['te_y']))

    for seed in (0, 1, 2):
        for si, (st_trials, te_segs, Cbb_te, Cb3_te, y_te) in enumerate(later_cache):
            rng_ord = np.random.default_rng(1000 * subj + 100 * si + seed)
            order = rng_ord.permutation(len(st_trials))

            # --- Strictly Causal O(1)-RAM Online Recursive Geodesic AIRM-W + Running Mean/Var ---
            R_bb_cur = R0_bb.copy()
            R_cur = [R.copy() for R in R0_b3]
            mu_cur = mu0.copy()
            m2_cur = sd0 ** 2
            disp_cur = list(disp0_b3)
            n_seen = 8.0

            stream_X = []
            stream_true = []
            for idx in order:
                c_true, segs_tr, Cbb_tr, Cb3_tr = st_trials[idx]
                n_seen += 1.0
                eta_r = max(1.0 / n_seen, 0.10)
                R_bb_cur = online_geodesic_airm_step(R_bb_cur, np.mean(Cbb_tr, axis=0), eta_r)
                W_bb_cur = sym_inv_sqrt(R_bb_cur)
                Fl_tr = log_amp_40(extract_f40_only(np.einsum('ij,njt->nit', W_bb_cur, segs_tr)))
                for b in range(3):
                    R_cur[b] = online_geodesic_airm_step(R_cur[b], np.mean(Cb3_tr[b], axis=0), eta_r)

                tr_mu = Fl_tr.mean(0)
                tr_v = Fl_tr.var(0)
                mu_cur = (1.0 - eta_r) * mu_cur + eta_r * tr_mu
                m2_cur = (1.0 - eta_r) * m2_cur + eta_r * (tr_v + (tr_mu - mu_cur) ** 2)
                sd_cur = np.sqrt(np.maximum(m2_cur, 1e-10))

                t_cur = [tangent_feats(Cb3_tr[b], R_cur[b]) for b in range(3)]
                for b in range(3):
                    d_tr = float(np.sqrt(np.mean(np.sum(t_cur[b] * t_cur[b], axis=1)) / 10.0))
                    disp_cur[b] = (1.0 - eta_r) * disp_cur[b] + eta_r * d_tr
                inv_cur = np.where(sd_cur > 1e-12, 1.0 / sd_cur, 0.0)
                X_tr = np.hstack([(Fl_tr - mu_cur) * inv_cur] + [t_cur[b] / max(disp_cur[b], 1e-12) for b in range(3)])
                stream_X.append(X_tr)
                stream_true.append(c_true)

            Fl_te_0 = log_amp_40(extract_f40_only(np.einsum('ij,njt->nit', W0_bb, te_segs)))
            X_te_noalign = np.hstack(
                [(Fl_te_0 - mu0) * inv0] +
                [tangent_feats(Cb3_te[b], R0_b3[b]) / max(disp0_b3[b], 1e-12) for b in range(3)]
            )
            W_bb_cur = sym_inv_sqrt(R_bb_cur)
            Fl_te_cur = log_amp_40(extract_f40_only(np.einsum('ij,njt->nit', W_bb_cur, te_segs)))
            sd_cur = np.sqrt(np.maximum(m2_cur, 1e-10))
            inv_cur = np.where(sd_cur > 1e-12, 1.0 / sd_cur, 0.0)
            X_te_online = np.hstack(
                [(Fl_te_cur - mu_cur) * inv_cur] +
                [tangent_feats(Cb3_te[b], R_cur[b]) / max(disp_cur[b], 1e-12) for b in range(3)]
            )

            acc_noalign = base_mdl.predict_bal(X_te_noalign, y_te)
            acc_online = base_mdl.predict_bal(X_te_online, y_te)
            # Unsupervised TTA & Oracle are also independent of p_noise
            m_tta = base_mdl.copy()
            m_orac = base_mdl.copy()
            for X_tr, c_true in zip(stream_X, stream_true):
                sc_tta = m_tta.scores(X_tr).mean(0)
                p_tta = np.exp(0.25 * (sc_tta - sc_tta.max()))
                p_tta /= p_tta.sum()
                H = -float(np.sum(p_tta * np.log(np.maximum(p_tta, 1e-12))))
                conf = max(0.0, 1.0 - H / np.log(K))
                if conf > 0.45:
                    m_tta.update_soft(X_tr, p_tta, weight=0.5 * (conf ** 2))
                m_orac.update_hard(X_tr, c2i[c_true], weight=1.0)
            acc_tta = m_tta.predict_bal(X_te_online, y_te)
            acc_orac = m_orac.predict_bal(X_te_online, y_te)

            for p_noise in NOISES:
                rng = np.random.default_rng(1000 * subj + 100 * si + 10 * int(p_noise * 100) + seed)
                res[p_noise]['Static-NoAlign'].append(acc_noalign)
                res[p_noise]['Static-OnlineAIRM'].append(acc_online)
                res[p_noise]['Unsup-TTA'].append(acc_tta)
                res[p_noise]['Hindsight-Oracle'].append(acc_orac)

                m_naive = base_mdl.copy()
                m_soft = base_mdl.copy()
                m_dual = base_mdl.copy()

                for X_tr, c_true in zip(stream_X, stream_true):
                    c_hint = c_true
                    if p_noise > 0.0 and rng.random() < p_noise:
                        c_hint = int(rng.choice([cc for cc in classes if cc != c_true]))
                    i_hint = c2i[c_hint]

                    # 2. Naive hard hindsight
                    m_naive.update_hard(X_tr, i_hint, weight=1.0)

                    # 3. Soft-Bayesian hindsight
                    sc_s = m_soft.scores(X_tr).mean(0)
                    prior = np.full(K, 0.15 / (K - 1))
                    prior[i_hint] = 0.85
                    q_s = prior * np.exp(0.15 * (sc_s - sc_s.max()))
                    q_s /= q_s.sum()
                    m_soft.update_soft(X_tr, q_s, weight=1.0)

                    # 4. Dual-Geometry Anti-Poisoning Gate (Riemannian Tangent Distance + LDA Margin)
                    x_mean = X_tr.mean(0)
                    t_mean = x_mean[40:]
                    d2_riem = np.sum((m_dual.mu[:, 40:] - t_mean[None, :]) ** 2, axis=1)
                    d2_hint = d2_riem[i_hint]
                    d2_best = float(np.min(d2_riem))
                    riem_excess = max(0.0, (d2_hint - d2_best) / max(d2_best, 1e-6))

                    sc_d = m_dual.scores(X_tr).mean(0)
                    s_sort = np.sort(sc_d)
                    top_idx = int(np.argmax(sc_d))
                    margin = float(s_sort[-1] - s_sort[-2])
                    if top_idx == i_hint:
                        w_gate = 1.0
                    else:
                        conflict = max(0.0, margin - 1.5) * (0.5 + 1.5 * riem_excess)
                        w_gate = float(np.exp(-0.25 * conflict))

                    if w_gate > 0.12:
                        prior_d = np.full(K, 0.15 / (K - 1))
                        prior_d[i_hint] = 0.85
                        q_d = prior_d * np.exp(0.18 * (sc_d - sc_d.max()))
                        q_d /= q_d.sum()
                        m_dual.update_soft(X_tr, q_d, weight=w_gate)

                res[p_noise]['Hindsight-Naive'].append(m_naive.predict_bal(X_te_online, y_te))
                res[p_noise]['Hindsight-SoftBayes'].append(m_soft.predict_bal(X_te_online, y_te))
                res[p_noise]['Hindsight-DualGate'].append(m_dual.predict_bal(X_te_online, y_te))

    summary = {str(p): {m: float(np.mean(res[p][m])) for m in MODES} for p in NOISES}
    return subj, summary


# ---- Reporting Helpers ----

def paired_stats(vals, ref):
    d = vals - ref
    n = len(d)
    mean_d = float(d.mean())
    h = float(sst.t.ppf(0.975, n - 1) * d.std(ddof=1) / np.sqrt(n))
    try:
        _, p_wil = sst.wilcoxon(d)
    except ValueError:
        p_wil = 1.0
    wins = int(np.sum(d > 0))
    return mean_d, h, float(p_wil), wins, n


def run_exp_a(datasets, jobs):
    out_dir = os.path.join(REPO_ROOT, 'results', 'tnsre_algo')
    os.makedirs(out_dir, exist_ok=True)
    all_json = {}
    lines = []
    for ds in datasets:
        subjs = list(range(1, 44)) if ds == 'grabmyo' else list(range(1, 11))
        t0 = time.time()
        with mp.Pool(processes=min(jobs, len(subjs))) as pool:
            res = pool.map(eval_subject_exp_a, [(ds, s) for s in subjs])
        res.sort(key=lambda z: z[0])
        dt = time.time() - t0
        header = f'\n=== EXP A [{ds.upper()}] (N={len(subjs)}, 4-ch [0,2,4,6], {dt:.1f}s) ==='
        print(header, flush=True)
        lines.append(header)
        all_json[ds] = {str(s): d for s, d in res}

        for idx, cond in [(0, 'Same-day 1-cue'), (1, 'Cross-day acc (Day1+later)'), (2, 'Zero-shot (Day1 -> later)')]:
            sub_h = f'\n-- {cond} --'
            print(sub_h, flush=True)
            lines.append(sub_h)
            r20 = np.array([r[1]['R20:Log40+TS10'][idx] for r in res])
            log40 = np.array([r[1]['Log-40D(R16)'][idx] for r in res])
            for m in EXP_A_METHODS:
                vals = np.array([r[1][m][idx] for r in res])
                d_r, h_r, p_r, w_r, n = paired_stats(vals, r20)
                d_l, h_l, _, w_l, _ = paired_stats(vals, log40)
                sig = '***' if p_r < 0.001 else ('**' if p_r < 0.01 else ('*' if p_r < 0.05 else ''))
                row = (f'  {m:<16s}: {vals.mean():5.2f}% | vs R20 {d_r:+5.2f} '
                       f'(CI {d_r-h_r:+5.2f},{d_r+h_r:+5.2f}, {w_r:2d}/{n}, p={p_r:.4f}{sig:<3s}) '
                       f'| vs Log40 {d_l:+5.2f} ({w_l:2d}/{n})')
                print(row, flush=True)
                lines.append(row)

    with open(os.path.join(out_dir, 'exp_a_summary.txt'), 'w') as f:
        f.write('\n'.join(lines) + '\n')
    with open(os.path.join(out_dir, 'exp_a_per_subject.json'), 'w') as f:
        json.dump(all_json, f, indent=2)


def run_exp_b(datasets, jobs):
    out_dir = os.path.join(REPO_ROOT, 'results', 'tnsre_algo')
    os.makedirs(out_dir, exist_ok=True)
    all_json = {}
    lines = []
    MODES = [
        'Static-NoAlign', 'Static-OnlineAIRM', 'Unsup-TTA',
        'Hindsight-Naive', 'Hindsight-SoftBayes', 'Hindsight-DualGate', 'Hindsight-Oracle'
    ]
    for ds in datasets:
        subjs = list(range(1, 44)) if ds == 'grabmyo' else list(range(1, 11))
        t0 = time.time()
        with mp.Pool(processes=min(jobs, len(subjs))) as pool:
            res = pool.map(eval_subject_exp_b, [(ds, s) for s in subjs])
        res.sort(key=lambda z: z[0])
        dt = time.time() - t0
        header = f'\n=== EXP B [{ds.upper()}] True 0-Shot Online AIRM + Imperfect Hindsight Anti-Poisoning (N={len(subjs)}, {dt:.1f}s) ==='
        print(header, flush=True)
        lines.append(header)
        all_json[ds] = {str(s): d for s, d in res}

        for p_str in ('0.0', '0.05', '0.1', '0.15', '0.2', '0.25'):
            sub_h = f'\n-- Label noise = {int(float(p_str)*100):2d}% --'
            print(sub_h, flush=True)
            lines.append(sub_h)
            naive = np.array([r[1][p_str]['Hindsight-Naive'] for r in res])
            soft = np.array([r[1][p_str]['Hindsight-SoftBayes'] for r in res])
            for m in MODES:
                vals = np.array([r[1][p_str][m] for r in res])
                d_n, h_n, p_n, w_n, n = paired_stats(vals, naive)
                d_s, _, p_s, w_s, _ = paired_stats(vals, soft)
                row = (f'  {m:<20s}: {vals.mean():5.2f}% | vs Naive {d_n:+5.2f} '
                       f'(CI {d_n-h_n:+5.2f},{d_n+h_n:+5.2f}, {w_n:2d}/{n}, p={p_n:.4f}) '
                       f'| vs Soft {d_s:+5.2f} ({w_s:2d}/{n}, p={p_s:.4f})')
                print(row, flush=True)
                lines.append(row)

    with open(os.path.join(out_dir, 'exp_b_summary.txt'), 'w') as f:
        f.write('\n'.join(lines) + '\n')
    with open(os.path.join(out_dir, 'exp_b_per_subject.json'), 'w') as f:
        json.dump(all_json, f, indent=2)


def eval_subject_exp_c(args):
    """Exp C: (1) Champion combo AIRM-W+MB3-Iso+RDA(0.2) vs R20/MB3-Iso;
    (2) Self-Calibrating Adaptive Dual-Geometry Anti-Poisoning Gate (Hindsight-AdaptGate)."""
    dataset, subj = args
    if dataset == 'grabmyo':
        raw_sessions = load_grabmyo_subject(subj)
        classes = G7
    else:
        raw_sessions = load_db6_subject(subj)
        classes = list(range(DB6_K))
    K = len(classes)
    c2i = {c: i for i, c in enumerate(classes)}

    # --- Part 1: Champion Combo (AIRM-W+MB3-Iso with OAS-LDA vs RDA(0.2) vs R20) ---
    sdata = [prepare_session_features(s) for s in raw_sessions]
    y1 = sdata[0]['y_cal']
    combo_out = {}
    for name, key, fn in [
        ('R20:Log40+TS10', 'R20:Log40+TS10', lambda Xtr, ytr, Xte, yte: fit_predict_oas_lda(Xtr, ytr, Xte, yte, classes)),
        ('AIRM-W+MB3-Iso', 'AIRM-W+MB3-Iso', lambda Xtr, ytr, Xte, yte: fit_predict_oas_lda(Xtr, ytr, Xte, yte, classes)),
        ('AIRM-W+MB3-RDA', 'AIRM-W+MB3-Iso', lambda Xtr, ytr, Xte, yte: fit_predict_shrink_rda(Xtr, ytr, Xte, yte, classes, gamma=0.2)),
    ]:
        cues, accs, zshots = [], [], []
        X_acc, y_acc = [], []
        X1 = sdata[0]['feats'][key][0]
        for i, sd in enumerate(sdata):
            Xc, Xt = sd['feats'][key]
            yc, yt = sd['y_cal'], sd['y_te']
            X_acc.append(Xc)
            y_acc.append(yc)
            if i > 0:
                cues.append(fn(Xc, yc, Xt, yt))
                accs.append(fn(np.vstack(X_acc), np.concatenate(y_acc), Xt, yt))
                zshots.append(fn(X1, y1, Xt, yt))
        combo_out[name] = (float(np.mean(cues)), float(np.mean(accs)), float(np.mean(zshots)))

    # --- Part 2: Self-Calibrating Adaptive Dual-Geometry Gate (0%..25% noise) ---
    s0 = raw_sessions[0]
    if dataset == 'grabmyo':
        d1_segs = np.concatenate([s0['cal_segs']] + [seg for _, _, seg in s0['stream_trials']], axis=0)
        d1_y = np.concatenate([s0['cal_y']] + [np.full(len(seg), c, dtype=int) for _, c, seg in s0['stream_trials']])
    else:
        d1_segs, d1_y = s0['cal_segs'], s0['cal_y']

    _, Cbb_0, _, Cb3_0, _ = extract_windows_from_segments(d1_segs)
    R0_bb = riemann_mean(Cbb_0)
    W0_bb = sym_inv_sqrt(R0_bb)
    Fl0 = log_amp_40(extract_f40_only(np.einsum('ij,njt->nit', W0_bb, d1_segs)))
    mu0, sd0 = Fl0.mean(0), Fl0.std(0)
    R0_b3 = [riemann_mean(Cb3_0[b]) for b in range(3)]
    t0_list = [tangent_feats(Cb3_0[b], R0_b3[b]) for b in range(3)]
    disp0_b3 = [float(np.sqrt(np.mean(np.sum(t * t, axis=1)) / 10.0)) for t in t0_list]
    inv0 = np.where(sd0 > 1e-12, 1.0 / sd0, 0.0)
    X0 = np.hstack([(Fl0 - mu0) * inv0] + [t0_list[b] / max(disp0_b3[b], 1e-12) for b in range(3)])

    base_mdl = OnlineOasLDA(70, classes, decay=0.985)
    base_mdl.add(X0, d1_y)
    base_mdl.fit()

    NOISES = (0.0, 0.05, 0.10, 0.15, 0.20, 0.25)
    MODES = ['Hindsight-Naive', 'Hindsight-SoftBayes', 'Hindsight-DualGate', 'Hindsight-AdaptGate', 'Hindsight-Oracle']
    res = {p: {m: [] for m in MODES} for p in NOISES}

    later_cache = []
    for sd in raw_sessions[1:]:
        st_trials = []
        for c in classes:
            m = (sd['cal_y'] == c)
            if np.any(m):
                segs_c = sd['cal_segs'][m]
                _, Cbbc, _, Cb3c, _ = extract_windows_from_segments(segs_c)
                st_trials.append((c, segs_c, Cbbc, Cb3c))
        for _, c, segs in sd['stream_trials']:
            _, Cbbc, _, Cb3c, _ = extract_windows_from_segments(segs)
            st_trials.append((c, segs, Cbbc, Cb3c))
        _, Cbbt, _, Cb3t, _ = extract_windows_from_segments(sd['te_segs'])
        later_cache.append((st_trials, sd['te_segs'], Cbbt, Cb3t, sd['te_y']))

    for seed in (0, 1, 2):
        for si, (st_trials, te_segs, Cbb_te, Cb3_te, y_te) in enumerate(later_cache):
            rng_ord = np.random.default_rng(1000 * subj + 100 * si + seed)
            order = rng_ord.permutation(len(st_trials))

            R_bb_cur = R0_bb.copy()
            R_cur = [R.copy() for R in R0_b3]
            mu_cur = mu0.copy()
            m2_cur = sd0 ** 2
            disp_cur = list(disp0_b3)
            n_seen = 8.0
            stream_X, stream_true = [], []
            for idx in order:
                c_true, segs_tr, Cbb_tr, Cb3_tr = st_trials[idx]
                n_seen += 1.0
                eta_r = max(1.0 / n_seen, 0.10)
                R_bb_cur = online_geodesic_airm_step(R_bb_cur, np.mean(Cbb_tr, axis=0), eta_r)
                W_bb_cur = sym_inv_sqrt(R_bb_cur)
                Fl_tr = log_amp_40(extract_f40_only(np.einsum('ij,njt->nit', W_bb_cur, segs_tr)))
                for b in range(3):
                    R_cur[b] = online_geodesic_airm_step(R_cur[b], np.mean(Cb3_tr[b], axis=0), eta_r)
                tr_mu, tr_v = Fl_tr.mean(0), Fl_tr.var(0)
                mu_cur = (1.0 - eta_r) * mu_cur + eta_r * tr_mu
                m2_cur = (1.0 - eta_r) * m2_cur + eta_r * (tr_v + (tr_mu - mu_cur) ** 2)
                sd_cur = np.sqrt(np.maximum(m2_cur, 1e-10))
                t_cur = [tangent_feats(Cb3_tr[b], R_cur[b]) for b in range(3)]
                for b in range(3):
                    d_tr = float(np.sqrt(np.mean(np.sum(t_cur[b] * t_cur[b], axis=1)) / 10.0))
                    disp_cur[b] = (1.0 - eta_r) * disp_cur[b] + eta_r * d_tr
                inv_cur = np.where(sd_cur > 1e-12, 1.0 / sd_cur, 0.0)
                X_tr = np.hstack([(Fl_tr - mu_cur) * inv_cur] + [t_cur[b] / max(disp_cur[b], 1e-12) for b in range(3)])
                stream_X.append(X_tr)
                stream_true.append(c_true)

            W_bb_cur = sym_inv_sqrt(R_bb_cur)
            Fl_te_cur = log_amp_40(extract_f40_only(np.einsum('ij,njt->nit', W_bb_cur, te_segs)))
            sd_cur = np.sqrt(np.maximum(m2_cur, 1e-10))
            inv_cur = np.where(sd_cur > 1e-12, 1.0 / sd_cur, 0.0)
            X_te_online = np.hstack(
                [(Fl_te_cur - mu_cur) * inv_cur] +
                [tangent_feats(Cb3_te[b], R_cur[b]) / max(disp_cur[b], 1e-12) for b in range(3)]
            )

            m_orac = base_mdl.copy()
            for X_tr, c_true in zip(stream_X, stream_true):
                m_orac.update_hard(X_tr, c2i[c_true], weight=1.0)
            acc_orac = m_orac.predict_bal(X_te_online, y_te)

            for p_noise in NOISES:
                rng = np.random.default_rng(1000 * subj + 100 * si + 10 * int(p_noise * 100) + seed)
                res[p_noise]['Hindsight-Oracle'].append(acc_orac)
                m_naive = base_mdl.copy()
                m_soft = base_mdl.copy()
                m_dual = base_mdl.copy()
                m_adapt = base_mdl.copy()
                rho_hat = 0.50  # neutral cold-start agreement estimator (1 scalar float!)

                for X_tr, c_true in zip(stream_X, stream_true):
                    c_hint = c_true
                    if p_noise > 0.0 and rng.random() < p_noise:
                        c_hint = int(rng.choice([cc for cc in classes if cc != c_true]))
                    i_hint = c2i[c_hint]

                    m_naive.update_hard(X_tr, i_hint, weight=1.0)

                    sc_s = m_soft.scores(X_tr).mean(0)
                    prior = np.full(K, 0.15 / (K - 1))
                    prior[i_hint] = 0.85
                    q_s = prior * np.exp(0.15 * (sc_s - sc_s.max()))
                    q_s /= q_s.sum()
                    m_soft.update_soft(X_tr, q_s, weight=1.0)

                    # Fixed DualGate
                    t_mean = X_tr.mean(0)[40:]
                    d2_riem = np.sum((m_dual.mu[:, 40:] - t_mean[None, :]) ** 2, axis=1)
                    d2_best = float(np.min(d2_riem))
                    riem_ex = max(0.0, (d2_riem[i_hint] - d2_best) / max(d2_best, 1e-6))
                    sc_d = m_dual.scores(X_tr).mean(0)
                    s_sort = np.sort(sc_d)
                    top_d = int(np.argmax(sc_d))
                    margin_d = float(s_sort[-1] - s_sort[-2])
                    w_d = 1.0 if top_d == i_hint else float(np.exp(-0.25 * max(0.0, margin_d - 1.5) * (0.5 + 1.5 * riem_ex)))
                    if w_d > 0.12:
                        p_d = np.full(K, 0.15 / (K - 1)); p_d[i_hint] = 0.85
                        q_d = p_d * np.exp(0.18 * (sc_d - sc_d.max())); q_d /= q_d.sum()
                        m_dual.update_soft(X_tr, q_d, weight=w_d)

                    # Self-Calibrating Adaptive Dual-Geometry Gate (AdaptGate)
                    sc_a = m_adapt.scores(X_tr).mean(0)
                    top_a = int(np.argmax(sc_a))
                    agree = 1.0 if top_a == i_hint else 0.0
                    # Update causal agreement tracker BEFORE gating? Better: use pre-trial rho_hat, then update!
                    alpha_ready = float(np.clip((rho_hat - 0.50) / 0.30, 0.0, 1.0))
                    d2_a = np.sum((m_adapt.mu[:, 40:] - t_mean[None, :]) ** 2, axis=1)
                    d2_ab = float(np.min(d2_a))
                    riem_ex_a = max(0.0, (d2_a[i_hint] - d2_ab) / max(d2_ab, 1e-6))
                    sa_sort = np.sort(sc_a)
                    margin_a = float(sa_sort[-1] - sa_sort[-2])
                    if top_a == i_hint or alpha_ready <= 0.0:
                        w_a = 1.0
                    else:
                        conflict_a = alpha_ready * max(0.0, margin_a - 1.5) * (0.5 + 1.5 * riem_ex_a)
                        w_a = float(np.exp(-0.30 * conflict_a))
                    if w_a > 0.10:
                        p_hint = 0.98 - 0.13 * alpha_ready
                        p_a = np.full(K, (1.0 - p_hint) / (K - 1)); p_a[i_hint] = p_hint
                        beta_a = 0.18 * alpha_ready
                        q_a = p_a * np.exp(beta_a * (sc_a - sc_a.max())); q_a /= q_a.sum()
                        m_adapt.update_soft(X_tr, q_a, weight=w_a)
                    rho_hat = 0.85 * rho_hat + 0.15 * agree

                res[p_noise]['Hindsight-Naive'].append(m_naive.predict_bal(X_te_online, y_te))
                res[p_noise]['Hindsight-SoftBayes'].append(m_soft.predict_bal(X_te_online, y_te))
                res[p_noise]['Hindsight-DualGate'].append(m_dual.predict_bal(X_te_online, y_te))
                res[p_noise]['Hindsight-AdaptGate'].append(m_adapt.predict_bal(X_te_online, y_te))

    gate_summary = {str(p): {m: float(np.mean(res[p][m])) for m in MODES} for p in NOISES}
    return subj, combo_out, gate_summary


def run_exp_c(datasets, jobs):
    out_dir = os.path.join(REPO_ROOT, 'results', 'tnsre_algo')
    os.makedirs(out_dir, exist_ok=True)
    lines = []
    MODES = ['Hindsight-Naive', 'Hindsight-SoftBayes', 'Hindsight-DualGate', 'Hindsight-AdaptGate', 'Hindsight-Oracle']
    for ds in datasets:
        subjs = list(range(1, 44)) if ds == 'grabmyo' else list(range(1, 11))
        t0 = time.time()
        with mp.Pool(processes=min(jobs, len(subjs))) as pool:
            res = pool.map(eval_subject_exp_c, [(ds, s) for s in subjs])
        res.sort(key=lambda z: z[0])
        dt = time.time() - t0
        h = f'\n=== EXP C [{ds.upper()}] Champion Combo (AIRM-W+MB3-Iso+RDA) & AdaptGate (N={len(subjs)}, {dt:.1f}s) ==='
        print(h, flush=True); lines.append(h)
        for idx, cond in [(0, '1-cue'), (1, 'Cross-day acc'), (2, 'Zero-shot')]:
            r20 = np.array([r[1]['R20:Log40+TS10'][idx] for r in res])
            print(f'  [{cond}]', flush=True); lines.append(f'  [{cond}]')
            for name in ('R20:Log40+TS10', 'AIRM-W+MB3-Iso', 'AIRM-W+MB3-RDA'):
                vals = np.array([r[1][name][idx] for r in res])
                d, hci, pv, w, n = paired_stats(vals, r20)
                row = f'    {name:<16s}: {vals.mean():5.2f}% | vs R20 {d:+5.2f} (CI {d-hci:+5.2f},{d+hci:+5.2f}, {w:2d}/{n}, p={pv:.4f})'
                print(row, flush=True); lines.append(row)
        for p_str in ('0.0', '0.05', '0.1', '0.15', '0.2', '0.25'):
            sh = f'  -- Noise {int(float(p_str)*100):2d}% --'
            print(sh, flush=True); lines.append(sh)
            naive = np.array([r[2][p_str]['Hindsight-Naive'] for r in res])
            soft = np.array([r[2][p_str]['Hindsight-SoftBayes'] for r in res])
            for m in MODES:
                vals = np.array([r[2][p_str][m] for r in res])
                dn, hn, pn, wn, n = paired_stats(vals, naive)
                ds_, _, ps, ws, _ = paired_stats(vals, soft)
                row = f'    {m:<20s}: {vals.mean():5.2f}% | vs Naive {dn:+5.2f} ({wn:2d}/{n}, p={pn:.4f}) | vs Soft {ds_:+5.2f} ({ws:2d}/{n}, p={ps:.4f})'
                print(row, flush=True); lines.append(row)
    with open(os.path.join(out_dir, 'exp_c_summary.txt'), 'w') as f:
        f.write('\n'.join(lines) + '\n')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--exp', choices=['A', 'B', 'C', 'all'], default='A')
    ap.add_argument('--ds', nargs='+', choices=['grabmyo', 'db6'], default=['grabmyo', 'db6'])
    ap.add_argument('--jobs', type=int, default=16)
    args = ap.parse_args()
    if args.exp in ('A', 'all'):
        run_exp_a(args.ds, args.jobs)
    if args.exp in ('B', 'all'):
        run_exp_b(args.ds, args.jobs)
    if args.exp in ('C', 'all'):
        run_exp_c(args.ds, args.jobs)


if __name__ == '__main__':
    main()
