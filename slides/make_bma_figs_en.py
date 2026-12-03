#!/usr/bin/env python3
"""Generate clean 300 DPI English academic figures matching NYCU BMA Lab palette (#2F5597).
All numbers verified from report.md (up to 35.112, 2026-12-02), strict 1 KB = 1024 B."""
import os
import sys
import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch
from matplotlib import font_manager as fm

FONT_DIR = os.environ.get('WINFONTS', '/winfonts')
for fname in ['times.ttf', 'timesbd.ttf', 'timesi.ttf', 'timesbi.ttf']:
    fpath = os.path.join(FONT_DIR, fname)
    if os.path.exists(fpath):
        fm.fontManager.addfont(fpath)

plt.rcParams['font.family'] = 'serif'
plt.rcParams['font.serif'] = ['Times New Roman', 'DejaVu Serif']
plt.rcParams['axes.unicode_minus'] = False
plt.rcParams['figure.dpi'] = 300
plt.rcParams['savefig.dpi'] = 300

BLUE = '#2F5597'
BLUE_D = '#1F3A68'
BLUE_L = '#5B9BD5'
BLUE_BG = '#DEEBF7'
TEAL = '#2B7A78'
TEAL_BG = '#E6F4F3'
CORAL = '#C55A11'
RED = '#C0392B'
GREY = '#7F7F7F'
GREY_L = '#A6A6A6'
DARK = '#262626'
BORDER = '#D9D9D9'

OUT = sys.argv[1] if len(sys.argv) > 1 else '/tmp/bma_figs_en'
os.makedirs(OUT, exist_ok=True)


def clean_ax(ax, grid='y'):
    ax.spines['top'].set_visible(False)
    ax.spines['right'].set_visible(False)
    ax.spines['left'].set_color('#BFBFBF')
    ax.spines['bottom'].set_color('#BFBFBF')
    ax.tick_params(colors=DARK, labelsize=10.0)
    if grid:
        ax.grid(axis=grid, linestyle='--', alpha=0.45, color='#D9D9D9', zorder=0)
        ax.set_axisbelow(True)


def fig_arch():
    """Slide 10: End-to-end system architecture (English)."""
    fig, ax = plt.subplots(figsize=(11.8, 4.55))
    ax.set_xlim(0, 11.8)
    ax.set_ylim(0, 4.55)
    ax.axis('off')

    def rbox(x, y, w, h, fc, ec, lw=1.4, ls='-', r=0.12, z=2):
        ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle=f'round,pad=0.02,rounding_size={r}',
                                    facecolor=fc, edgecolor=ec, linewidth=lw, linestyle=ls, zorder=z))

    def arr(x1, y1, x2, y2, color=BLUE_D, lw=2.0, z=5):
        ax.add_patch(FancyArrowPatch((x1, y1), (x2, y2),
                                     arrowstyle='-|>,head_length=7.5,head_width=4.5',
                                     color=color, linewidth=lw, zorder=z))

    rbox(2.65, 1.62, 4.55, 2.76, '#F7FAFD', BLUE, lw=1.6, ls='--', r=0.15, z=1)
    ax.text(4.92, 4.16, 'STM32H753 MCU (480 MHz · FreeRTOS · Static Memory Only)',
            ha='center', va='center', fontsize=9.8, fontweight='bold', color=BLUE_D)

    rbox(7.65, 1.62, 3.98, 2.76, '#F4FAF9', TEAL, lw=1.6, ls='--', r=0.15, z=1)
    ax.text(9.64, 4.16, 'PC (ROS 2 Humble · Shared Autonomy & Arm)',
            ha='center', va='center', fontsize=9.8, fontweight='bold', color=TEAL)

    rbox(0.16, 2.12, 2.08, 1.78, '#404040', '#262626', lw=1.1, z=3)
    ax.text(1.20, 3.48, 'sEMG Sensing', ha='center', va='center', fontsize=10.6, fontweight='bold', color='white', zorder=4)
    ax.text(1.20, 2.74, '4 Avanti Sensors (2 kHz)\nForearm Target Muscles\nPC Relays Raw Samples',
            ha='center', va='center', fontsize=8.4, color='#F2F2F2', linespacing=1.42, zorder=4)

    rbox(2.84, 2.75, 2.00, 1.15, BLUE, BLUE_D, lw=1.1, z=3)
    ax.text(3.84, 3.60, 'Features & Alignment', ha='center', va='center', fontsize=9.8, fontweight='bold', color='white', zorder=4)
    ax.text(3.84, 3.09, 'Log-40D + 4x4 Riemann TS-10D\n50-D · NaN/Detach Guard',
            ha='center', va='center', fontsize=7.9, color='#EDF4FC', linespacing=1.38, zorder=4)

    rbox(5.04, 2.75, 1.98, 1.15, BLUE, BLUE_D, lw=1.1, z=3)
    ax.text(6.03, 3.60, 'Shrinkage LDA + Gate', ha='center', va='center', fontsize=9.8, fontweight='bold', color='white', zorder=4)
    ax.text(6.03, 3.09, 'Activity Gate · Start k=5 / Stop k=2\nDouble-Buffered Atomic Read',
            ha='center', va='center', fontsize=7.9, color='#EDF4FC', linespacing=1.38, zorder=4)

    rbox(2.84, 1.78, 4.18, 0.78, BLUE_BG, BLUE, lw=1.1, r=0.08, z=3)
    ax.text(4.93, 2.17, 'Low-Priority Learn Task: 600-Window (60 s) Seqlock Ring\n-> AIRM Geometric Mean Re-Projection + OAS Cholesky Update',
            ha='center', va='center', fontsize=8.0, fontweight='bold', color=BLUE_D, linespacing=1.32, zorder=4)

    rbox(7.84, 2.12, 1.82, 1.78, TEAL, '#1D5B59', lw=1.1, z=3)
    ax.text(8.75, 3.48, 'Shared Autonomy', ha='center', va='center', fontsize=10.0, fontweight='bold', color='white', zorder=4)
    ax.text(8.75, 2.74, 'Intent Lock (P >= 0.8)\nSVD Adaptive-Damped IK\n50 Hz Trapezoidal Smoother',
            ha='center', va='center', fontsize=8.0, color='#E6F4F3', linespacing=1.42, zorder=4)

    rbox(9.84, 2.12, 1.62, 1.78, '#1D5B59', '#133F3E', lw=1.1, z=3)
    ax.text(10.65, 3.48, 'Kinova Gen3', ha='center', va='center', fontsize=10.0, fontweight='bold', color='white', zorder=4)
    ax.text(10.65, 2.74, '7-DoF + 2F-85 Gripper\nTorque Contact-Stop\nEmpty-Grasp & Watchdog',
            ha='center', va='center', fontsize=8.0, color='#E6F4F3', linespacing=1.42, zorder=4)

    rbox(2.65, 0.22, 7.35, 1.02, '#FFF8E7', CORAL, lw=1.6, r=0.12, z=3)
    ax.text(6.32, 0.91, 'Hindsight Task-Confirmed Label Closed Loop', ha='center', va='center', fontsize=10.2, fontweight='bold', color='#8B3A0E', zorder=4)
    ax.text(6.32, 0.50, 'Backtrack after successful placement (discard recovery & transitions) + 60 Hz gate -> MCU 600-win buffer',
            ha='center', va='center', fontsize=8.4, color='#592508', zorder=4)

    arr(2.26, 3.32, 2.82, 3.32, BLUE_D)
    ax.text(2.54, 3.55, 'UART', ha='center', va='bottom', fontsize=8.0, fontweight='bold', color=BLUE_D,
            bbox=dict(boxstyle='round,pad=0.10', fc='white', ec='none'), zorder=6)
    arr(4.86, 3.32, 5.02, 3.32, BLUE_D)
    arr(7.04, 3.32, 7.82, 3.32, TEAL)
    ax.text(7.43, 3.55, 'Cmd/Stop', ha='center', va='bottom', fontsize=7.8, fontweight='bold', color=TEAL,
            bbox=dict(boxstyle='round,pad=0.10', fc='white', ec='none'), zorder=6)
    arr(9.68, 3.00, 9.82, 3.00, TEAL)
    arr(6.03, 2.58, 6.03, 2.73, BLUE_D, lw=1.6)

    ax.plot([10.65, 10.65, 10.02], [2.10, 0.73, 0.73], color=CORAL, lw=2.2, zorder=4)
    arr(10.16, 0.73, 10.02, 0.73, CORAL, lw=2.2)
    ax.text(10.75, 1.40, 'Placement\nConfirmed', ha='left', va='center', fontsize=8.2, fontweight='bold', color=CORAL)
    arr(4.93, 1.26, 4.93, 1.76, CORAL, lw=2.2)

    plt.tight_layout(pad=0.08)
    fig.savefig(os.path.join(OUT, 'fig_arch.png'), facecolor='white')
    plt.close(fig)


def fig_mcu_resources():
    """Slide 17: Native 4-channel STM32H753 RAM + on-board LDA vs MLP speed reference."""
    fig, (ax1, ax2, ax3) = plt.subplots(1, 3, figsize=(11.8, 3.85), gridspec_kw={'width_ratios': [1.28, 1.0, 1.0]})

    vers = ['4-ch Base\n(40-D / 256 win)', '4-ch Log + Riemann\n(50-D / 600 win)']
    ram = [191.15, 305.87]
    pct = [37.3, 59.7]
    bars = ax1.bar(np.arange(2), ram, width=0.45, color=[BLUE_L, BLUE], zorder=3)
    ax1.axhline(512.0, color=RED, ls='--', lw=1.4, zorder=4)
    ax1.text(1.36, 520, 'AXI RAM Limit: 512 KB', ha='right', va='bottom', fontsize=8.5, fontweight='bold', color=RED)
    for b, r, p in zip(bars, ram, pct):
        ax1.text(b.get_x() + b.get_width()/2, r + 10, f'{r:.2f} KB\n({p:.1f}%)',
                 ha='center', va='bottom', fontsize=9.2, fontweight='bold', color=DARK)
    ax1.annotate('206 KB (40.3%) free\n4x4 Riemann + 60s buf',
                 xy=(1.0, 380), xytext=(0.40, 438), ha='center', fontsize=8.0, fontweight='bold', color=TEAL,
                 bbox=dict(boxstyle='round,pad=0.20', fc=TEAL_BG, ec=TEAL, lw=1.0),
                 arrowprops=dict(arrowstyle='->', color=TEAL, lw=1.2))
    ax1.set_xticks(np.arange(2)); ax1.set_xticklabels(vers, fontsize=8.8, fontweight='bold')
    ax1.set_ylabel('Static AXI RAM (KB, 1 KB = 1024 B)', fontsize=9.0, fontweight='bold')
    ax1.set_title('(a) Native 4-ch Static RAM', fontsize=10.4, fontweight='bold', color=BLUE_D, pad=8)
    ax1.set_ylim(0, 600); clean_ax(ax1, 'y')

    b2 = ax2.bar(['Shrinkage\nLDA', 'Compact\nMLP'], [15.2, 140.9], width=0.48, color=[BLUE, GREY_L], zorder=3)
    for b, v in zip(b2, [15.2, 140.9]):
        ax2.text(b.get_x() + b.get_width()/2, v + 4, f'{v:.1f} us', ha='center', va='bottom', fontsize=9.6, fontweight='bold')
    ax2.text(0.5, 0.89, '9.3x faster', transform=ax2.transAxes, ha='center', fontsize=9.4, fontweight='bold', color=TEAL,
             bbox=dict(boxstyle='round,pad=0.20', fc=TEAL_BG, ec=TEAL, lw=1.0))
    ax2.set_ylim(0, 195); ax2.set_ylabel('Single Inference (us)', fontsize=9.0, fontweight='bold')
    ax2.set_title('(b) Inference Time (8-ch ref)', fontsize=10.4, fontweight='bold', color=BLUE_D, pad=8)
    clean_ax(ax2, 'y')

    b3 = ax3.bar(['Shrinkage\nLDA', 'Compact\nMLP'], [9.2, 1053.0], width=0.48, color=[BLUE, GREY_L], zorder=3)
    ax3.set_yscale('log'); ax3.set_ylim(1, 14000)
    for b, v in zip(b3, [9.2, 1053.0]):
        lbl = '1,053 ms' if v >= 1000 else f'{v:.1f} ms'
        ax3.text(b.get_x() + b.get_width()/2, v * 1.25, lbl, ha='center', va='bottom', fontsize=9.6, fontweight='bold')
    ax3.text(0.5, 0.89, '114.5x faster', transform=ax3.transAxes, ha='center', fontsize=9.4, fontweight='bold', color=TEAL,
             bbox=dict(boxstyle='round,pad=0.20', fc=TEAL_BG, ec=TEAL, lw=1.0))
    ax3.set_ylabel('Cue-Pass Update (ms, log)', fontsize=9.0, fontweight='bold')
    ax3.set_title('(c) Update Time (8-ch ref)', fontsize=10.4, fontweight='bold', color=BLUE_D, pad=8)
    clean_ax(ax3, 'y')

    plt.tight_layout(pad=0.5)
    fig.savefig(os.path.join(OUT, 'fig_mcu_resources.png'), facecolor='white')
    plt.close(fig)


def fig_grabmyo_r20():
    """Slide 18: GrabMyo 43-subject 3-regime ablation."""
    regimes = ['Zero-Shot Cross-Day\n(No Calibration)', 'Same-Day Short Cal.\n(Same-Day Cue)', 'Cross-Day Accumulation\n(Days 1+8+29)']
    base = [66.50, 77.36, 80.96]
    log40 = [74.66, 83.59, 86.91]
    ts10 = [78.68, 86.40, 89.19]
    both = [81.55, 88.73, 91.41]
    gains = ['+15.05 pts\n(43/43 better)', '+11.37 pts\n(43/43 better)', '+10.45 pts\n(42/43 better)']

    x = np.arange(len(regimes)); w = 0.19
    fig, ax = plt.subplots(figsize=(11.4, 4.45))
    b1 = ax.bar(x - 1.5*w, base, w, label='Base-40D (Raw Time-Freq)', color='#BFBFBF', zorder=3)
    b2 = ax.bar(x - 0.5*w, log40, w, label='Log-40D (Log Amplitude)', color='#8FAADC', zorder=3)
    b3 = ax.bar(x + 0.5*w, ts10, w, label='TS-10D Only (4x4 Riemann)', color=TEAL, zorder=3)
    b4 = ax.bar(x + 1.5*w, both, w, label='Log-40D + TS-10D (Ours, 50-D)', color=BLUE, zorder=3)

    for bars, col, fw in [(b1, GREY, 'normal'), (b2, BLUE_D, 'normal'), (b3, TEAL, 'bold'), (b4, BLUE_D, 'bold')]:
        for bar in bars:
            h = bar.get_height()
            ax.text(bar.get_x() + bar.get_width()/2, h + 0.65, f'{h:.1f}%',
                    ha='center', va='bottom', fontsize=9.2, fontweight=fw, color=col)
    for i in range(3):
        ax.text(x[i] + 1.5*w, both[i] + 5.2, gains[i], ha='center', va='bottom',
                fontsize=8.8, fontweight='bold', color=BLUE_D,
                bbox=dict(boxstyle='round,pad=0.22', fc=BLUE_BG, ec=BLUE, lw=1.0))

    ax.set_xticks(x); ax.set_xticklabels(regimes, fontsize=10.8, fontweight='bold')
    ax.set_ylabel('7-Class Accuracy (%, 43-Subject Mean)', fontsize=10.5, fontweight='bold')
    ax.set_ylim(55, 106)
    ax.legend(loc='upper left', ncol=2, frameon=True, facecolor='white', edgecolor=BORDER, fontsize=9.2)
    clean_ax(ax, 'y')
    plt.tight_layout(pad=0.3)
    fig.savefig(os.path.join(OUT, 'fig_grabmyo_r20.png'), facecolor='white')
    plt.close(fig)


def fig_grabmyo_hindsight():
    """Slide 19: GrabMyo cross-day strategy + G5 hindsight label rules."""
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11.6, 4.4), gridspec_kw={'width_ratios': [1.05, 1.15]})

    groups = ['9 Classes', '7 Classes', '5 Classes']
    fixed = [-11.7, -11.9, -10.8]
    acc = [3.8, 3.1, 3.4]
    acc_soft = [5.5, 4.1, 4.2]
    x = np.arange(3); w = 0.25

    r1 = ax1.bar(x - w, fixed, w, label='Fixed Day-1 Model', color=RED, zorder=3)
    r2 = ax1.bar(x, acc, w, label='Cross-Day Accum. (acc)', color=BLUE, zorder=3)
    r3 = ax1.bar(x + w, acc_soft, w, label='Accum. + Hindsight Labels', color=TEAL, zorder=3)
    ax1.axhline(0, color=DARK, lw=1.0, zorder=4)
    for bars in [r1, r2, r3]:
        for b in bars:
            h = b.get_height()
            ax1.text(b.get_x() + b.get_width()/2, h + (0.45 if h >= 0 else -0.55), f'{h:+.1f}',
                     ha='center', va='bottom' if h >= 0 else 'top', fontsize=9.2, fontweight='bold')
    ax1.set_xticks(x); ax1.set_xticklabels(groups, fontsize=10.2, fontweight='bold')
    ax1.set_ylabel('Diff vs. Daily Short Cal. (pct pts)', fontsize=9.8, fontweight='bold')
    ax1.set_title('(a) Cross-Day Strategies (Days 8 & 29, n=43)', fontsize=10.6, fontweight='bold', color=BLUE_D, pad=10)
    ax1.set_ylim(-16, 9.5); ax1.legend(loc='lower right', fontsize=8.4)
    clean_ax(ax1, 'y')

    labels = ['Self-Training\n(Pseudo-Label, CI crosses 0)', 'Position-Only Rule\n(~19% label error)',
              'Hindsight Confirmed\n(Hesitant User)', 'Hindsight Confirmed\n(Overshoot User)',
              'Hindsight Confirmed\n(Any Order)', 'Oracle Perfect Labels\n(Upper Bound)']
    vals = [0.52, 4.07, 5.03, 5.23, 5.30, 5.50]
    cols = ['#BFBFBF', CORAL, TEAL, TEAL, TEAL, BLUE]
    y = np.arange(len(labels))
    bars = ax2.barh(y, vals, height=0.56, color=cols, zorder=3)
    for b, v in zip(bars, vals):
        ax2.text(v + 0.12, b.get_y() + b.get_height()/2, f'+{v:.2f}', va='center', ha='left', fontsize=9.6, fontweight='bold')
    ax2.set_yticks(y); ax2.set_yticklabels(labels, fontsize=8.8, fontweight='bold')
    ax2.set_xlabel('Gain Over Cross-Day Accum. Only (pct pts)', fontsize=9.8, fontweight='bold')
    ax2.set_title('(b) Hindsight Task-Label Rules (5 Classes, n=43)', fontsize=10.6, fontweight='bold', color=BLUE_D, pad=10)
    ax2.set_xlim(0, 6.6); clean_ax(ax2, 'x')

    plt.tight_layout(pad=0.6)
    fig.savefig(os.path.join(OUT, 'fig_grabmyo_hindsight.png'), facecolor='white')
    plt.close(fig)


def fig_s9_s7():
    """Slide 20: 9 gestures -> 7 core gestures + activity gate."""
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11.4, 4.2))
    x = np.arange(2); w = 0.34
    lbl = ['Early Donning 1', 'Early Donning 2']

    b1 = ax1.bar(x - w/2, [71.2, 61.3], w, label='Original 9-Class (Board Online)', color='#BFBFBF', zorder=3)
    b2 = ax1.bar(x + w/2, [94.4, 88.9], w, label='Core 7-Class + Gate (Offline Replay)', color=BLUE, zorder=3)
    ax1.axhline(80.0, color=TEAL, ls='--', lw=1.3, label='Target Threshold (80%)')
    for bars in [b1, b2]:
        for b in bars:
            h = b.get_height()
            ax1.text(b.get_x() + b.get_width()/2, h + 1.2, f'{h:.1f}%', ha='center', va='bottom', fontsize=9.6, fontweight='bold')
    ax1.set_xticks(x); ax1.set_xticklabels(lbl, fontsize=10.2, fontweight='bold')
    ax1.set_ylabel('Command Accuracy (%)', fontsize=10.0, fontweight='bold')
    ax1.set_title('(a) Accuracy Jump with Core 7 Gestures', fontsize=10.8, fontweight='bold', color=BLUE_D, pad=10)
    ax1.set_ylim(0, 112); ax1.legend(loc='lower right', fontsize=8.4)
    clean_ax(ax1, 'y')

    c1 = ax2.bar(x - w/2, [34.7, 39.7], w, label='Original 9-Class (No Activity Gate)', color=RED, zorder=3)
    c2 = ax2.bar(x + w/2, [0.63, 1.71], w, label='Core 7-Class + Activity Gate (0.5x)', color=TEAL, zorder=3)
    ax2.axhline(2.0, color=BLUE_D, ls='--', lw=1.3, label='Target Threshold (<= 2.0 /min)')
    for bars in [c1, c2]:
        for b in bars:
            h = b.get_height()
            ax2.text(b.get_x() + b.get_width()/2, h + 0.8, f'{h:.2f}' if h < 5 else f'{h:.1f}',
                     ha='center', va='bottom', fontsize=9.6, fontweight='bold')
    ax2.set_xticks(x); ax2.set_xticklabels(lbl, fontsize=10.2, fontweight='bold')
    ax2.set_ylabel('Rest False-Command Rate (/min)', fontsize=10.0, fontweight='bold')
    ax2.set_title('(b) >95% Reduction in Rest False Triggers', fontsize=10.8, fontweight='bold', color=BLUE_D, pad=10)
    ax2.set_ylim(0, 48); ax2.legend(loc='upper left', fontsize=8.4)
    clean_ax(ax2, 'y')

    plt.tight_layout(pad=0.6)
    fig.savefig(os.path.join(OUT, 'fig_s9_s7.png'), facecolor='white')
    plt.close(fig)


def fig_s7_1202():
    """Slide 22: Unframed re-donning feature ladder + 50-D C firmware PC replay."""
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11.6, 4.35), gridspec_kw={'width_ratios': [1.22, 1.0]})

    cats = ['Base\n(40-D)', 'Log Amp\n(40-D)', 'TS Only\n(10-D)', 'Log+TS\n(50-D Cue)',
            'Log+TS\n(Accum.)', 'Log+TS\n(0-Shot)']
    vals = [85.40, 90.16, 91.35, 91.51, 94.29, 93.02]
    cols = ['#BFBFBF', '#8FAADC', TEAL, BLUE, BLUE_D, '#4472C4']
    x = np.arange(len(cats))
    bars = ax1.bar(x, vals, width=0.55, color=cols, zorder=3)
    for b, v in zip(bars, vals):
        ax1.text(b.get_x() + b.get_width()/2, v + 0.45, f'{v:.2f}%', ha='center', va='bottom', fontsize=9.0, fontweight='bold')
    ax1.set_xticks(x); ax1.set_xticklabels(cats, fontsize=8.8, fontweight='bold')
    ax1.set_ylabel('Window Accuracy (%)', fontsize=10.0, fontweight='bold')
    ax1.set_title('(a) Unframed Re-Donning: Feature Ladder', fontsize=10.6, fontweight='bold', color=BLUE_D, pad=10)
    ax1.set_ylim(78, 101); clean_ax(ax1, 'y')

    labels = ['Donning 1', 'Donning 2', 'Mean']
    probe = [96.3, 100.0, 98.15]
    rest = [0.84, 1.05, 0.94]
    x2 = np.arange(3); w = 0.34
    ax2_r = ax2.twinx()
    b_p = ax2.bar(x2 - w/2, probe, w, label='Probe Command Acc. (%)', color=BLUE, zorder=3)
    b_r = ax2_r.bar(x2 + w/2, rest, w, label='Rest False Cmd (/min)', color=CORAL, zorder=3)
    ax2_r.axhline(2.0, color=RED, ls='--', lw=1.2)
    ax2_r.text(2.44, 2.09, 'Rest Limit <= 2.0', fontsize=8.0, color=RED, fontweight='bold', ha='right',
               bbox=dict(boxstyle='round,pad=0.12', fc='white', ec='none', alpha=0.85))
    for b, v in zip(b_p, probe):
        ax2.text(b.get_x() + b.get_width()/2, v + 1.1, f'{v:.1f}%', ha='center', va='bottom', fontsize=9.2, fontweight='bold', color=BLUE_D)
    for b, v in zip(b_r, rest):
        ax2_r.text(b.get_x() + b.get_width()/2, v + 0.08, f'{v:.2f}', ha='center', va='bottom', fontsize=9.2, fontweight='bold', color=CORAL)
    ax2.set_xticks(x2); ax2.set_xticklabels(labels, fontsize=9.8, fontweight='bold')
    ax2.set_ylabel('Probe Command Accuracy (%)', fontsize=9.8, fontweight='bold', color=BLUE_D)
    ax2_r.set_ylabel('Rest False Rate (/min)', fontsize=9.8, fontweight='bold', color=CORAL)
    ax2.set_ylim(55, 118); ax2_r.set_ylim(0, 3.2)
    ax2.set_title('(b) 50-D C Firmware PC Replay (100% C/Py Match)', fontsize=10.2, fontweight='bold', color=BLUE_D, pad=10)
    ax2.spines['top'].set_visible(False); ax2_r.spines['top'].set_visible(False)
    ax2.grid(axis='y', linestyle='--', alpha=0.35, color='#D9D9D9')
    h1, l1 = ax2.get_legend_handles_labels()
    h2, l2 = ax2_r.get_legend_handles_labels()
    ax2.legend(h1 + h2, l1 + l2, loc='upper center', ncol=2, fontsize=8.0, frameon=True, facecolor='white', edgecolor=BORDER)

    plt.tight_layout(pad=0.6)
    fig.savefig(os.path.join(OUT, 'fig_s7_1202.png'), facecolor='white')
    plt.close(fig)


def fig_closedloop():
    """Slide 23: Real-firmware closed-loop simulation held-out pool B."""
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11.4, 4.35))
    groups = ['Donning 1\n(Strong Baseline)', 'Donning 2\n(Weaker Baseline)']
    x = np.arange(2); w = 0.34

    b1 = ax1.bar(x - w/2, [4.3, 19.6], w, label='No Task Labels', color='#BFBFBF', zorder=3)
    b2 = ax1.bar(x + w/2, [5.1, 6.9], w, label='With Hindsight Labels', color=TEAL, zorder=3)
    for bars in [b1, b2]:
        for b in bars:
            h = b.get_height()
            ax1.text(b.get_x() + b.get_width()/2, h + 0.5, f'{h:.1f}%', ha='center', va='bottom', fontsize=10.0, fontweight='bold')
    ax1.annotate('-12.63 pts', xy=(1 + w/2, 7.8), xytext=(1 + w/2 + 0.12, 16.5),
                 ha='center', fontsize=10.5, fontweight='bold', color=TEAL,
                 arrowprops=dict(arrowstyle='->', color=TEAL, lw=1.8))
    ax1.set_xticks(x); ax1.set_xticklabels(groups, fontsize=10.2, fontweight='bold')
    ax1.set_ylabel('Wrong-Direction Steps (%)', fontsize=10.0, fontweight='bold')
    ax1.set_title('(a) Held-Out Pool B: Wrong-Direction Steps', fontsize=10.8, fontweight='bold', color=BLUE_D, pad=10)
    ax1.set_ylim(0, 24.5); ax1.legend(loc='upper left', fontsize=8.8)
    clean_ax(ax1, 'y')

    c1 = ax2.bar(x - w/2, [38.9, 46.0], w, label='No Task Labels', color='#BFBFBF', zorder=3)
    c2 = ax2.bar(x + w/2, [40.1, 39.3], w, label='With Hindsight Labels', color=BLUE, zorder=3)
    for bars in [c1, c2]:
        for b in bars:
            h = b.get_height()
            ax2.text(b.get_x() + b.get_width()/2, h + 0.8, f'{h:.1f} s', ha='center', va='bottom', fontsize=10.0, fontweight='bold')
    ax2.annotate('-6.5 s', xy=(1 + w/2, 40.5), xytext=(1 + w/2 + 0.14, 48.0),
                 ha='center', fontsize=10.5, fontweight='bold', color=BLUE_D,
                 arrowprops=dict(arrowstyle='->', color=BLUE_D, lw=1.8))
    ax2.set_xticks(x); ax2.set_xticklabels(groups, fontsize=10.2, fontweight='bold')
    ax2.set_ylabel('Median Task Time (s)', fontsize=10.0, fontweight='bold')
    ax2.set_title('(b) Held-Out Pool B: Task Completion Time', fontsize=10.8, fontweight='bold', color=BLUE_D, pad=10)
    ax2.set_ylim(0, 54); ax2.legend(loc='lower right', fontsize=8.8)
    clean_ax(ax2, 'y')

    plt.tight_layout(pad=0.6)
    fig.savefig(os.path.join(OUT, 'fig_closedloop.png'), facecolor='white')
    plt.close(fig)


def fig_manual_cmp():
    """Slide 24: Crowded 6-object scene paired comparison vs fair manual mode-switch baseline."""
    fig, axes = plt.subplots(1, 3, figsize=(11.4, 3.85))
    specs = [
        ('Collision Trials (%)', [0.0, 33.5], 'Zero Collisions', 42, '{:.1f}%', [TEAL, RED]),
        ('Mode-Switch Time (%)', [1.1, 9.9], '9.0x Lower Burden', 13, '{:.1f}%', [BLUE, GREY_L]),
        ('Mean Task Time (s)', [40.8, 46.5], '-5.7 s (90% power @12)', 63, '{:.1f} s', [BLUE, GREY_L]),
    ]
    for ax, (title, vals, badge, ymax, fmt, cols) in zip(axes, specs):
        bars = ax.bar(['Intent-Lock\n(Ours)', 'Manual Switch\n(Baseline)'], vals, width=0.48, color=cols, zorder=3)
        for b, v in zip(bars, vals):
            ax.text(b.get_x() + b.get_width()/2, v + ymax * 0.025, fmt.format(v),
                    ha='center', va='bottom', fontsize=10.6, fontweight='bold', color=DARK)
        ax.text(0.5, 0.87, badge, transform=ax.transAxes, ha='center', va='center',
                fontsize=9.2, fontweight='bold', color=BLUE_D,
                bbox=dict(boxstyle='round,pad=0.24', fc=BLUE_BG, ec=BLUE, lw=1.0))
        ax.set_title(title, fontsize=10.6, fontweight='bold', color=BLUE_D, pad=8)
        ax.set_ylim(0, ymax); clean_ax(ax, 'y')

    plt.tight_layout(pad=0.6)
    fig.savefig(os.path.join(OUT, 'fig_manual_cmp.png'), facecolor='white')
    plt.close(fig)


if __name__ == '__main__':
    for fn_ in [fig_arch, fig_mcu_resources, fig_grabmyo_r20, fig_grabmyo_hindsight,
                fig_s9_s7, fig_s7_1202, fig_closedloop, fig_manual_cmp]:
        fn_()
        print('OK:', fn_.__name__)
