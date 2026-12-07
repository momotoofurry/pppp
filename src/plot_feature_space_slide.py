#!/usr/bin/env python3
"""Publication-grade 4ch sEMG feature-space distribution figure for NYCU Progress Report slide.
Features:
  - Serif typography matching Times New Roman slide deck
  - Colorblind-friendly palette + 1-sigma covariance ellipses + clean centroid shift arrows
  - Highlighted NYCU-blue border & 'Selected (50-D)' badge on Log40D+TS10
  - Shared top legend with zero overlap on scatter points, clean despine axes, 300 DPI
"""
import os
import sys
import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.patches import Ellipse
from sklearn.decomposition import PCA
from sklearn.metrics import silhouette_score
from scipy.signal import sosfilt

sys.path.insert(0, '/work/src')
import riemann_r20 as R20
import selftest_analysis as SA
import selftest9_analysis as S9

OUT_PNG = '/out/feature_space_slide.png'
CL = list(R20.CL)

# Exact S7 firmware gesture mapping (selftest9_analysis.py)
SHORT_NAMES = {
    0: 'Wrist Ext',
    1: 'Wrist Flex',
    2: 'Radial Dev',
    3: 'Ulnar Dev',
    6: 'Hand Open',
    7: 'Fist',
    8: 'Rest',
}
# Colorblind-safe Okabe-Ito inspired 7-color palette
PALETTE = ['#2F5597', '#E69F00', '#009E73', '#D55E00', '#CC79A7', '#56B4E9', '#6B4C9A']


def load_raw_feats(root, name):
    day = S9.load_day(root, name, 4.0, frozenset(CL))
    folder = S9.day_folder(root, name)
    X8, _, _ = SA.load_emg(os.path.join(folder, f'{name}_emg.csv'))
    X_f = sosfilt(R20.SOS, X8[:, :4].T.astype(np.float64), axis=1)
    nw = (X8.shape[0] - R20.WIN) // R20.STEP + 1
    F40, covs = R20.extract_4ch(X_f, nw)
    cm = np.isin(day['cal_lab'], CL)
    cal_r, cal_y = day['cal_rows'][cm], day['cal_lab'][cm]
    pr, py = [], []
    for items in day['probes']:
        for w, g in items:
            if g in CL:
                pr.append(w); py.append(np.full(len(w), g, dtype=int))
    pr, py = np.concatenate(pr), np.concatenate(py)
    F_log = F40.copy()
    for sl in (slice(0, 4), slice(4, 8), slice(16, 20)):
        F_log[:, sl] = np.log(np.maximum(F_log[:, sl], 1e-12))
    R_ra = R20.riemann_mean(covs[cal_r])
    TS = R20.tangent_feats(covs, R_ra)
    return dict(F40=F40, F_log=F_log, TS=TS, cal_r=cal_r, cal_y=cal_y, pr=pr, py=py)


def draw_cov_ellipse(ax, pts, color, ls='-', alpha_fill=0.08, lw=1.1):
    if len(pts) < 4:
        return
    cov = np.cov(pts.T)
    vals, vecs = np.linalg.eigh(cov)
    vals = np.maximum(vals, 1e-9)
    order = vals.argsort()[::-1]
    vals, vecs = vals[order], vecs[:, order]
    theta = np.degrees(np.arctan2(vecs[1, 0], vecs[0, 0]))
    w, h = 2.0 * 1.5 * np.sqrt(vals)  # 1.5-sigma ellipse
    ell = Ellipse(xy=pts.mean(axis=0), width=w, height=h, angle=theta,
                  facecolor=color if alpha_fill > 0 else 'none',
                  edgecolor=color, alpha=alpha_fill, lw=0, zorder=1)
    if alpha_fill > 0:
        ax.add_patch(ell)
    ell_edge = Ellipse(xy=pts.mean(axis=0), width=w, height=h, angle=theta,
                       facecolor='none', edgecolor=color, ls=ls, lw=lw, alpha=0.65, zorder=2)
    ax.add_patch(ell_edge)


def metrics(X1, y1, X2, y2):
    X = np.vstack([X1, X2])
    y = np.concatenate([y1, y2])
    means = [X[y == c].mean(axis=0) for c in CL]
    inter = float(np.mean([np.linalg.norm(means[i] - means[j])
                           for i in range(len(CL)) for j in range(i + 1, len(CL))]))
    sil = float(silhouette_score(X, y))
    return inter, sil


def main():
    d1 = load_raw_feats('/sd/T00', 'T00_d1_S')
    d2 = load_raw_feats('/sd/T00', 'T00_d2_S')

    mu1 = d1['F40'][d1['cal_r']].mean(axis=0)
    sd1 = np.where(d1['F40'][d1['cal_r']].std(axis=0) > 1e-12, d1['F40'][d1['cal_r']].std(axis=0), 1.0)
    B1 = (d1['F40'][d1['pr']] - mu1) / sd1
    B2 = (d2['F40'][d2['pr']] - mu1) / sd1

    def z(F, r):
        m = F[r].mean(axis=0); s = F[r].std(axis=0)
        return (F - m) / np.where(s > 1e-12, s, 1.0)
    A1 = np.hstack([z(d1['F_log'], d1['cal_r']), z(d1['TS'], d1['cal_r'])])[d1['pr']]
    A2 = np.hstack([z(d2['F_log'], d2['cal_r']), z(d2['TS'], d2['cal_r'])])[d2['pr']]
    T1 = z(d1['TS'], d1['cal_r'])[d1['pr']]
    T2 = z(d2['TS'], d2['cal_r'])[d2['pr']]
    y1, y2 = d1['py'], d2['py']

    panels = [
        ('(a) Before: Base-40D (Day-1 z-score)', B1, B2, False),
        ('(b) After: Log40D + TS10 (Per-Donning AIRM)', A1, A2, True),
        ('(c) Pure Riemannian Tangent Space (TS-10D)', T1, T2, False),
    ]

    plt.rcParams.update({
        'font.family': 'serif',
        'font.serif': ['Times New Roman', 'Liberation Serif', 'DejaVu Serif'],
        'axes.edgecolor': '#CCCCCC',
        'axes.linewidth': 0.9,
    })

    fig, axes = plt.subplots(1, 3, figsize=(12.2, 4.15), dpi=300)
    fig.patch.set_facecolor('white')

    handles = []
    for idx, c in enumerate(CL):
        lbl = SHORT_NAMES.get(c, f'C{c}')
        h = plt.Line2D([0], [0], marker='o', color='w', markerfacecolor=PALETTE[idx],
                       markersize=7.5, label=f'C{c} ({lbl})')
        handles.append(h)
    handles.append(plt.Line2D([0], [0], marker='o', color='w', markerfacecolor='#444444',
                              markeredgecolor='black', markersize=6.5, label='d1 (Donning 1)'))
    handles.append(plt.Line2D([0], [0], marker='^', color='w', markerfacecolor='#444444',
                              markeredgecolor='black', markersize=7.0, label='d2 (Re-Donned)'))

    for ax, (title, X1, X2, highlight) in zip(axes, panels):
        inter, sil = metrics(X1, y1, X2, y2)
        pca = PCA(n_components=2, random_state=0)
        P_all = pca.fit_transform(np.vstack([X1, X2]))
        P1, P2 = P_all[:len(X1)], P_all[len(X1):]
        ev = 100.0 * pca.explained_variance_ratio_

        for idx, c in enumerate(CL):
            col = PALETTE[idx]
            m1, m2 = (y1 == c), (y2 == c)
            p1c, p2c = P1[m1], P2[m2]
            draw_cov_ellipse(ax, np.vstack([p1c, p2c]), col, ls='-', alpha_fill=0.07, lw=1.0)
            ax.scatter(p1c[:, 0], p1c[:, 1], c=col, marker='o', s=14, alpha=0.38, linewidths=0, zorder=3)
            ax.scatter(p2c[:, 0], p2c[:, 1], c=col, marker='^', s=16, alpha=0.52, linewidths=0, zorder=3)
            c1, c2 = p1c.mean(axis=0), p2c.mean(axis=0)
            ax.annotate('', xy=c2, xytext=c1,
                        arrowprops=dict(arrowstyle='->', color='#222222', lw=1.15, alpha=0.85), zorder=4)
            ax.scatter([c1[0]], [c1[1]], c=col, edgecolors='black', linewidths=0.9, s=55, marker='o', zorder=5)
            ax.scatter([c2[0]], [c2[1]], c=col, edgecolors='black', linewidths=0.9, s=62, marker='^', zorder=5)

        ax.spines['top'].set_visible(False)
        ax.spines['right'].set_visible(False)
        ax.grid(True, linestyle='--', alpha=0.22, color='#888888')
        ax.set_xlabel(f'PC1 ({ev[0]:.1f}% var)', fontsize=9.5, color='#333333')
        ax.set_ylabel(f'PC2 ({ev[1]:.1f}% var)', fontsize=9.5, color='#333333')
        ax.tick_params(labelsize=8.5, colors='#444444')

        title_col = '#1F4E79' if highlight else '#222222'
        ax.set_title(title, fontsize=10.5, fontweight='bold', color=title_col, pad=18)

        # Clean metric pill at top-right inside axis
        pill_bg = '#EBF2FA' if highlight else '#F5F5F5'
        pill_ec = '#2F5597' if highlight else '#CCCCCC'
        badge = f'Sil = {sil:.3f}  |  Inter = {inter:.2f}'
        if highlight:
            badge = 'SELECTED (50-D)  |  ' + badge
        ax.text(0.5, 1.01, badge, transform=ax.transAxes, ha='center', va='bottom',
                fontsize=8.3, fontweight='bold' if highlight else 'normal',
                color='#1F4E79' if highlight else '#555555',
                bbox=dict(boxstyle='round,pad=0.26', facecolor=pill_bg, edgecolor=pill_ec, lw=0.9))

        if highlight:
            for sp in ('left', 'bottom'):
                ax.spines[sp].set_color('#2F5597')
                ax.spines[sp].set_linewidth(1.5)
            ax.set_facecolor('#FAFCFF')

    fig.legend(handles=handles, loc='upper center', bbox_to_anchor=(0.5, 1.03),
               ncol=5, frameon=False, fontsize=8.5, handletextpad=0.35, columnspacing=1.1)
    plt.tight_layout(rect=[0, 0, 1, 0.90])
    plt.savefig(OUT_PNG, dpi=300, bbox_inches='tight', facecolor='white')
    print('SAVED:', OUT_PNG)


if __name__ == '__main__':
    main()
