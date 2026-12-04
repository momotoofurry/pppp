#!/usr/bin/env python3
"""4-channel raw-waveform 1D-CNN (TinyML scale, ~11.2K params) vs s7_4ch_r20 (Log40D+TS10 + AIRM + OAS-LDA)
on unframed same-day re-donning data (T00_d1_S, T00_d2_S, S7, 4ch).

Pure NumPy implementation (zero DL framework dependency, fast vectorized im2col Conv1D + BatchNorm1D/AdaBN + Adam).
Compares:
  1. s7_4ch_r20 (Log40D+TS10 + AIRM + OAS-LDA)  -- exact R20 reference
  2. 1D-CNN (Raw, no target stats)               -- pure zero-shot on d2
  3. 1D-CNN + AdaBN (unsupervised TTA)           -- updates BN stats on unlabeled d2 cal windows
  4. 1D-CNN + Fine-Tune (30 ep on d2 cal)        -- supervised backprop fine-tuning
  5. 1D-CNN + OAS-LDA Head (Hybrid)              -- frozen d1 CNN + AdaBN + closed-form OAS-LDA head
Also reports exact analytic MCU cost (params, Flash FP32/INT8, peak activation RAM, MACs/win, update MACs).

Usage:
  python3 src/cnn1d_compare_4ch.py --dir /mnt/d/selftest_data/T00 --days T00_d1_S T00_d2_S
"""
import argparse
import os
import sys
import time

import numpy as np
from scipy.signal import sosfilt

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import riemann_r20 as R20  # noqa: E402
import selftest_analysis as SA  # noqa: E402
import selftest9_analysis as S9  # noqa: E402

CL = list(R20.CL)
K_CLS = len(CL)
CLS_TO_IDX = {c: i for i, c in enumerate(CL)}
WIN, STEP = R20.WIN, R20.STEP
SEEDS = (0, 1, 2)


def im2col_1d(x, k, s):
    # x: (N, C, L) -> cols: (N, L_out, C*k)
    N, C, L = x.shape
    L_out = (L - k) // s + 1
    str0, str1, str2 = x.strides
    view = np.lib.stride_tricks.as_strided(
        x, shape=(N, C, L_out, k), strides=(str0, str1, str2 * s, str2)
    )
    return view.transpose(0, 2, 1, 3).reshape(N, L_out, C * k)


def col2im_1d(dcols, x_shape, k, s):
    # dcols: (N, L_out, C*k) -> dx: (N, C, L)
    N, C, L = x_shape
    L_out = dcols.shape[1]
    dview = dcols.reshape(N, L_out, C, k).transpose(0, 2, 1, 3)  # (N, C, L_out, k)
    dx = np.zeros((N, C, L), dtype=dcols.dtype)
    for j in range(k):
        dx[:, :, j:j + L_out * s:s] += dview[:, :, :, j]
    return dx


class Conv1D:
    def __init__(self, c_in, c_out, k, s, rng):
        self.c_in, self.c_out, self.k, self.s = c_in, c_out, k, s
        scale = np.sqrt(2.0 / (c_in * k))
        self.W = rng.normal(0.0, scale, (c_in * k, c_out)).astype(np.float32)
        self.b = np.zeros(c_out, dtype=np.float32)
        self.dW = np.zeros_like(self.W)
        self.db = np.zeros_like(self.b)

    def forward(self, x):
        self.x_shape = x.shape
        self.cols = im2col_1d(x, self.k, self.s)  # (N, L_out, C*k)
        out = self.cols @ self.W + self.b  # (N, L_out, C_out)
        return out.transpose(0, 2, 1)  # (N, C_out, L_out)

    def backward(self, dout):
        # dout: (N, C_out, L_out)
        N, C_out, L_out = dout.shape
        dout_2d = dout.transpose(0, 2, 1).reshape(-1, C_out)
        cols_2d = self.cols.reshape(-1, self.c_in * self.k)
        self.dW = (cols_2d.T @ dout_2d).astype(np.float32)
        self.db = dout_2d.sum(axis=0).astype(np.float32)
        dcols = (dout_2d @ self.W.T).reshape(N, L_out, self.c_in * self.k)
        return col2im_1d(dcols, self.x_shape, self.k, self.s)

    def params(self):
        return [(self.W, self.dW), (self.b, self.db)]


class BatchNorm1D:
    def __init__(self, c, eps=1e-5, mom=0.1):
        self.c, self.eps, self.mom = c, eps, mom
        self.gamma = np.ones(c, dtype=np.float32)
        self.beta = np.zeros(c, dtype=np.float32)
        self.dgamma = np.zeros_like(self.gamma)
        self.dbeta = np.zeros_like(self.beta)
        self.rmean = np.zeros(c, dtype=np.float32)
        self.rvar = np.ones(c, dtype=np.float32)

    def forward(self, x, train=True, adabn=False):
        # x: (N, C, L)
        if train or adabn:
            mu = x.mean(axis=(0, 2))
            var = x.var(axis=(0, 2))
            if adabn:
                self.rmean = mu.astype(np.float32)
                self.rvar = var.astype(np.float32)
            else:
                self.rmean = (1.0 - self.mom) * self.rmean + self.mom * mu
                self.rvar = (1.0 - self.mom) * self.rvar + self.mom * var
            std_inv = 1.0 / np.sqrt(var + self.eps)
            xhat = (x - mu[None, :, None]) * std_inv[None, :, None]
            if train:
                self.xhat = xhat
                self.std_inv = std_inv
        else:
            std_inv = 1.0 / np.sqrt(self.rvar + self.eps)
            xhat = (x - self.rmean[None, :, None]) * std_inv[None, :, None]
        return self.gamma[None, :, None] * xhat + self.beta[None, :, None]

    def backward(self, dout):
        N, C, L = dout.shape
        M = float(N * L)
        self.dgamma = (dout * self.xhat).sum(axis=(0, 2)).astype(np.float32)
        self.dbeta = dout.sum(axis=(0, 2)).astype(np.float32)
        dxhat = dout * self.gamma[None, :, None]
        sum_dxhat = dxhat.sum(axis=(0, 2))[None, :, None]
        sum_dxhat_xhat = (dxhat * self.xhat).sum(axis=(0, 2))[None, :, None]
        dx = (self.std_inv[None, :, None] / M) * (M * dxhat - sum_dxhat - self.xhat * sum_dxhat_xhat)
        return dx.astype(np.float32)

    def params(self):
        return [(self.gamma, self.dgamma), (self.beta, self.dbeta)]


class CNN1D:
    def __init__(self, seed=0):
        rng = np.random.default_rng(seed)
        self.c1 = Conv1D(4, 16, 15, 4, rng)   # 400 -> 97
        self.b1 = BatchNorm1D(16)
        self.c2 = Conv1D(16, 32, 9, 3, rng)   # 97 -> 30
        self.b2 = BatchNorm1D(32)
        self.c3 = Conv1D(32, 32, 5, 2, rng)   # 30 -> 13
        self.b3 = BatchNorm1D(32)
        self.Wfc = rng.normal(0.0, np.sqrt(2.0 / 32), (32, K_CLS)).astype(np.float32)
        self.bfc = np.zeros(K_CLS, dtype=np.float32)
        self.dWfc = np.zeros_like(self.Wfc)
        self.dbfc = np.zeros_like(self.bfc)
        self.layers = [self.c1, self.b1, self.c2, self.b2, self.c3, self.b3]
        self._reset_adam()

    def _param_list(self):
        ps = []
        for lyr in self.layers:
            ps.extend(lyr.params())
        ps.append((self.Wfc, self.dWfc))
        ps.append((self.bfc, self.dbfc))
        return ps

    def _reset_adam(self):
        self.t = 0
        self.m = [np.zeros_like(p) for p, _ in self._param_list()]
        self.v = [np.zeros_like(p) for p, _ in self._param_list()]

    def clone(self):
        import copy
        c = copy.deepcopy(self)
        c._reset_adam()
        return c

    def forward_feat(self, x, train=True, adabn=False):
        h = self.b1.forward(self.c1.forward(x), train=train, adabn=adabn)
        self.m1 = h > 0
        h = np.where(self.m1, h, 0.0)
        h = self.b2.forward(self.c2.forward(h), train=train, adabn=adabn)
        self.m2 = h > 0
        h = np.where(self.m2, h, 0.0)
        h = self.b3.forward(self.c3.forward(h), train=train, adabn=adabn)
        self.m3 = h > 0
        h = np.where(self.m3, h, 0.0)
        self.L3 = h.shape[2]
        feat = h.mean(axis=2)  # GAP (N, 32)
        self.feat = feat
        return feat

    def forward(self, x, train=True, adabn=False):
        feat = self.forward_feat(x, train=train, adabn=adabn)
        return feat @ self.Wfc + self.bfc

    def step(self, x, y, lr=2e-3, wd=1e-4):
        logits = self.forward(x, train=True)
        logits_s = logits - logits.max(axis=1, keepdims=True)
        exp = np.exp(logits_s)
        probs = exp / exp.sum(axis=1, keepdims=True)
        N = len(y)
        dlogits = probs.copy()
        dlogits[np.arange(N), y] -= 1.0
        dlogits /= float(N)

        self.dWfc = (self.feat.T @ dlogits + wd * self.Wfc).astype(np.float32)
        self.dbfc = dlogits.sum(axis=0).astype(np.float32)
        dfeat = dlogits @ self.Wfc.T  # (N, 32)

        dh = np.repeat(dfeat[:, :, None] / float(self.L3), self.L3, axis=2)
        dh = np.where(self.m3, dh, 0.0)
        dh = self.c3.backward(self.b3.backward(dh))
        dh = np.where(self.m2, dh, 0.0)
        dh = self.c2.backward(self.b2.backward(dh))
        dh = np.where(self.m1, dh, 0.0)
        self.c1.backward(self.b1.backward(dh))

        self.t += 1
        b1, b2, eps = 0.9, 0.999, 1e-8
        bc1 = 1.0 - b1 ** self.t
        bc2 = 1.0 - b2 ** self.t
        for i, (p, g) in enumerate(self._param_list()):
            if p.ndim >= 2:
                g = g + wd * p
            self.m[i] = b1 * self.m[i] + (1.0 - b1) * g
            self.v[i] = b2 * self.v[i] + (1.0 - b2) * (g * g)
            mhat = self.m[i] / bc1
            vhat = self.v[i] / bc2
            p -= lr * mhat / (np.sqrt(vhat) + eps)

    def fit(self, X, y, epochs=80, bs=32, lr=2e-3, seed=0):
        rng = np.random.default_rng(seed + 100)
        N = len(y)
        for _ in range(epochs):
            idx = rng.permutation(N)
            for s in range(0, N, bs):
                b = idx[s:s + bs]
                if len(b) < 2:
                    continue
                self.step(X[b], y[b], lr=lr)

    def predict(self, X):
        logits = self.forward(X, train=False)
        return logits.argmax(axis=1)


def load_raw_day(root, name):
    d = R20.load_day(root, name)
    folder = S9.day_folder(root, name)
    X8, _, _ = SA.load_emg(os.path.join(folder, f'{name}_emg.csv'))
    X_f = sosfilt(R20.SOS, X8[:, :4].T.astype(np.float64), axis=1).astype(np.float32)
    nw = (X8.shape[0] - WIN) // STEP + 1
    W = np.empty((nw, 4, WIN), dtype=np.float32)
    for w in range(nw):
        W[w] = X_f[:, w * STEP:w * STEP + WIN]
    cal_y_idx = np.array([CLS_TO_IDX[c] for c in d['cal_y']], dtype=np.int64)
    pr_y_idx = np.array([CLS_TO_IDX[c] for c in d['py']], dtype=np.int64)
    d['raw'] = W
    d['cal_yi'] = cal_y_idx
    d['pr_yi'] = pr_y_idx
    return d


def norm_raw(W, cal_rows, scale=None):
    if scale is None:
        scale = W[cal_rows].std(axis=(0, 2), keepdims=True)
        scale = np.where(scale > 1e-12, scale, 1.0)
    return (W / scale).astype(np.float32), scale


def acc_idx(pred, y):
    return 100.0 * float(np.mean(pred == y))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--dir', default='/mnt/d/selftest_data/T00')
    ap.add_argument('--days', nargs=2, default=['T00_d1_S', 'T00_d2_S'])
    ap.add_argument('--epochs', type=int, default=80)
    ap.add_argument('--ft-epochs', type=int, default=30)
    ap.add_argument('--out', default='results/cnn1d_compare_4ch.txt')
    a = ap.parse_args()

    t_start = time.time()
    d1, d2 = [load_raw_day(a.dir, n) for n in a.days]
    print(f'Loaded {a.days[0]} (cal={len(d1["cal_r"])}, probe={len(d1["pr"])}) and '
          f'{a.days[1]} (cal={len(d2["cal_r"])}, probe={len(d2["pr"])})')

    # 1. Reference s7_4ch_r20 (Log40D+TS10 + AIRM + OAS-LDA)
    Z1, Z2 = d1['feats']['Log40D+TS10'], d2['feats']['Log40D+TS10']
    W1, b1 = R20.fit_oas_lda(Z1[d1['cal_r']], d1['cal_y'])
    W2, b2 = R20.fit_oas_lda(Z2[d2['cal_r']], d2['cal_y'])
    W12, b12 = R20.fit_oas_lda(np.vstack([Z1[d1['cal_r']], Z2[d2['cal_r']]]),
                               np.concatenate([d1['cal_y'], d2['cal_y']]))
    r20_res = (
        R20.acc(W1, b1, Z1[d1['pr']], d1['py']),
        R20.acc(W2, b2, Z2[d2['pr']], d2['py']),
        R20.acc(W12, b12, Z2[d2['pr']], d2['py']),
        R20.acc(W1, b1, Z2[d2['pr']], d2['py']),
    )

    # Raw windows normalized
    X1_n, sc1 = norm_raw(d1['raw'], d1['cal_r'])
    X2_d1n, _ = norm_raw(d2['raw'], d2['cal_r'], scale=sc1)  # no target stats
    X2_n, _ = norm_raw(d2['raw'], d2['cal_r'])               # target channel std

    res_raw, res_adabn, res_ft, res_hyb = [], [], [], []
    ft_times = []

    for seed in SEEDS:
        # Train on d1
        m1 = CNN1D(seed=seed)
        m1.fit(X1_n[d1['cal_r']], d1['cal_yi'], epochs=a.epochs, bs=32, lr=2e-3, seed=seed)
        a_d1 = acc_idx(m1.predict(X1_n[d1['pr']]), d1['pr_yi'])
        a_0shot_raw = acc_idx(m1.predict(X2_d1n[d2['pr']]), d2['pr_yi'])

        # Train from scratch on d2 (upper ref for d2 cue)
        m2 = CNN1D(seed=seed + 10)
        m2.fit(X2_n[d2['cal_r']], d2['cal_yi'], epochs=a.epochs, bs=32, lr=2e-3, seed=seed + 10)
        a_d2 = acc_idx(m2.predict(X2_n[d2['pr']]), d2['pr_yi'])

        # AdaBN (unsupervised TTA on unlabeled d2 cal windows)
        m_ada = m1.clone()
        _ = m_ada.forward(X2_n[d2['cal_r']], train=False, adabn=True)
        a_0shot_ada = acc_idx(m_ada.predict(X2_n[d2['pr']]), d2['pr_yi'])

        # Fine-tune on d2 cal (30 epochs)
        m_ft = m_ada.clone()
        t0 = time.perf_counter()
        m_ft.fit(X2_n[d2['cal_r']], d2['cal_yi'], epochs=a.ft_epochs, bs=16, lr=1e-3, seed=seed + 20)
        ft_times.append(time.perf_counter() - t0)
        a_acc_ft = acc_idx(m_ft.predict(X2_n[d2['pr']]), d2['pr_yi'])

        # Hybrid: frozen d1 CNN + AdaBN + closed-form OAS-LDA head
        F1_cal = m1.forward_feat(X1_n[d1['cal_r']], train=False).astype(np.float64)
        F1_pr = m1.forward_feat(X1_n[d1['pr']], train=False).astype(np.float64)
        F2_cal = m_ada.forward_feat(X2_n[d2['cal_r']], train=False).astype(np.float64)
        F2_pr = m_ada.forward_feat(X2_n[d2['pr']], train=False).astype(np.float64)
        Wh1, bh1 = R20.fit_oas_lda(F1_cal, d1['cal_y'])
        Wh2, bh2 = R20.fit_oas_lda(F2_cal, d2['cal_y'])
        Wh12, bh12 = R20.fit_oas_lda(np.vstack([F1_cal, F2_cal]), np.concatenate([d1['cal_y'], d2['cal_y']]))
        res_hyb.append((
            R20.acc(Wh1, bh1, F1_pr, d1['py']),
            R20.acc(Wh2, bh2, F2_pr, d2['py']),
            R20.acc(Wh12, bh12, F2_pr, d2['py']),
            R20.acc(Wh1, bh1, F2_pr, d2['py']),
        ))

        res_raw.append((a_d1, a_d2, np.nan, a_0shot_raw))
        res_adabn.append((a_d1, a_d2, np.nan, a_0shot_ada))
        res_ft.append((a_d1, a_d2, a_acc_ft, a_0shot_ada))
        print(f'  seed={seed}: d1={a_d1:.2f}%, d2={a_d2:.2f}%, 0shot_raw={a_0shot_raw:.2f}%, '
              f'0shot_AdaBN={a_0shot_ada:.2f}%, FT={a_acc_ft:.2f}%, Hyb_0shot={res_hyb[-1][3]:.2f}%, Hyb_acc={res_hyb[-1][2]:.2f}%')

    def fmt(name, arr):
        m = np.nanmean(arr, axis=0)
        d1c, d2c, ac, zs = m
        mc = 0.5 * (d1c + d2c)
        ac_s = f'{ac:7.2f}%' if not np.isnan(ac) else '     -- '
        return f'{name:<28} | {d1c:6.2f}% | {d2c:6.2f}% | {mc:7.2f}% | {ac_s} | {zs:9.2f}%'

    # Analytic MCU cost
    params_cnn = (4 * 15 * 16 + 16) + 32 + (16 * 9 * 32 + 32) + 64 + (32 * 5 * 32 + 32) + 64 + (32 * K_CLS + K_CLS)
    macs_cnn = (16 * 4 * 15 * 97) + (32 * 16 * 9 * 30) + (32 * 32 * 5 * 13) + (32 * K_CLS)
    # Peak activations (input + max double-buffer layer: 16*97 + 32*30 floats)
    act_cnn_B = (4 * 400 + 16 * 97 + 32 * 30) * 4
    ft_macs = 3 * macs_cnn * len(d2['cal_r']) * a.ft_epochs

    lines = [
        f'4ch Raw 1D-CNN vs s7_4ch_r20 (T00_d1_S -> T00_d2_S, S7, 3 seeds)',
        f'{"Method":<28} | {"d1 cue":>7} | {"d2 cue":>7} | {"mean cue":>8} | {"acc->d2":>8} | {"0-shot->d2":>10}',
        '-' * 82,
        fmt('s7_4ch_r20 (AIRM+TS+OAS-LDA)', [r20_res]),
        fmt('1D-CNN (Raw, no adapt)', res_raw),
        fmt('1D-CNN + AdaBN (unsup TTA)', res_adabn),
        fmt('1D-CNN + FineTune (30 ep)', res_ft),
        fmt('1D-CNN + OAS-LDA Head (Hyb)', res_hyb),
        '',
        'Analytic MCU Cost Comparison (1 KB = 1024 B):',
        f'  1D-CNN (4-16-32-32-7): {params_cnn:,} params | Flash FP32={params_cnn*4/1024:.2f} KB, INT8={params_cnn/1024:.2f} KB | '
        f'Act RAM={act_cnn_B/1024:.2f} KB | {macs_cnn:,} MACs/win | FT(30 ep, {len(d2["cal_r"])} win)={ft_macs/1e6:.1f} M MACs',
        f'  s7_4ch_r20 (50-D LDA): 357 classifier params | Total Flash=34.05 KB (measured) | '
        f'350 MACs/win (classifier) | Exact board fit (450 win AIRM+OAS)=378.88 ms, E2E=5.95 ms',
        f'  PC FT wall-time (30 ep): {np.mean(ft_times):.2f} s | Total script time: {time.time() - t_start:.1f} s',
    ]
    report = '\n'.join(lines)
    print('\n' + report)
    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    with open(a.out, 'w', encoding='utf-8') as f:
        f.write(report + '\n')


if __name__ == '__main__':
    main()
