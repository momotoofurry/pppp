#!/usr/bin/env python3
"""Generate 300 DPI publication-grade figures (Traditional Chinese, Microsoft JhengHei)
for the conference-grade thesis presentation (2026-12-02).
Every number comes directly from verified report.md / results/ outputs (1 KB = 1024 B)."""
import os
import sys
import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch
from matplotlib import font_manager as fm

# Load Microsoft JhengHei from mounted Windows Fonts directory
FONT_DIR = os.environ.get('WINFONTS', '/winfonts')
for fname in ['msjh.ttc', 'msjhbd.ttc', 'msjhl.ttc']:
    fpath = os.path.join(FONT_DIR, fname)
    if os.path.exists(fpath):
        fm.fontManager.addfont(fpath)

plt.rcParams['font.sans-serif'] = ['Microsoft JhengHei', 'DejaVu Sans']
plt.rcParams['axes.unicode_minus'] = False
plt.rcParams['figure.dpi'] = 300
plt.rcParams['savefig.dpi'] = 300

# Academic conference palette (ICRA / IEEE TNSRE inspired)
NAVY = '#13293D'
TEAL = '#0E7490'
TEAL_L = '#22A6B3'
TEAL_BG = '#E6F4F7'
CORAL = '#C84B31'
CORAL_L = '#E87A5D'
AMBER = '#D97706'
AMBER_BG = '#FEF3C7'
SLATE = '#475569'
MUTED = '#94A3B8'
LIGHT = '#F1F5F9'
BORDER = '#CBD5E1'
GREEN = '#15803D'
DARK = '#1E293B'

OUT = sys.argv[1] if len(sys.argv) > 1 else '/tmp/conf_figs_zh'
os.makedirs(OUT, exist_ok=True)


def clean_ax(ax, grid='y'):
    ax.spines['top'].set_visible(False)
    ax.spines['right'].set_visible(False)
    ax.spines['left'].set_color(BORDER)
    ax.spines['bottom'].set_color(BORDER)
    ax.tick_params(colors=DARK, labelsize=10.5)
    if grid:
        ax.grid(axis=grid, linestyle='--', alpha=0.45, color='#CBD5E1', zorder=0)
        ax.set_axisbelow(True)


def fig_arch():
    """Fig 1 (Slide 4): End-to-end system architecture (4ch 50-D + 600-win + Phase 1 safety)."""
    fig, ax = plt.subplots(figsize=(12.2, 4.9))
    ax.set_xlim(0, 12.2)
    ax.set_ylim(0, 4.9)
    ax.axis('off')

    def rbox(x, y, w, h, fc, ec, lw=1.6, ls='-', r=0.14, z=2):
        p = FancyBboxPatch((x, y), w, h, boxstyle=f'round,pad=0.02,rounding_size={r}',
                           facecolor=fc, edgecolor=ec, linewidth=lw, linestyle=ls, zorder=z)
        ax.add_patch(p)
        return p

    def arr(x1, y1, x2, y2, color=NAVY, lw=2.2, rad=0.0, z=5):
        a = FancyArrowPatch((x1, y1), (x2, y2),
                            connectionstyle=f'arc3,rad={rad}',
                            arrowstyle='-|>,head_length=8,head_width=5',
                            color=color, linewidth=lw, zorder=z)
        ax.add_patch(a)

    # Outer containers
    rbox(2.75, 1.75, 4.65, 2.95, '#F0F6FA', NAVY, lw=1.8, ls='--', r=0.18, z=1)
    ax.text(5.07, 4.46, 'STM32H753 MCU（480 MHz · FreeRTOS · 全靜態記憶體）',
            ha='center', va='center', fontsize=10.8, fontweight='bold', color=NAVY, zorder=4)

    rbox(7.85, 1.75, 4.15, 2.95, '#EDF7F5', TEAL, lw=1.8, ls='--', r=0.18, z=1)
    ax.text(9.92, 4.46, 'PC（ROS 2 Humble · 共享自主與實機安全層）',
            ha='center', va='center', fontsize=10.8, fontweight='bold', color=TEAL, zorder=4)

    # Sensing block
    rbox(0.18, 2.25, 2.15, 1.85, '#334155', '#1E293B', lw=1.2, r=0.14, z=3)
    ax.text(1.25, 3.65, 'sEMG 感測與透傳', ha='center', va='center', fontsize=11.5, fontweight='bold', color='white', zorder=4)
    ax.text(1.25, 2.90, '4 顆 Avanti（2 kHz）\nEDC / FDS / FCR / FCU\nPC 僅轉送原始樣本',
            ha='center', va='center', fontsize=9.2, color='#E2E8F0', linespacing=1.45, zorder=4)

    # MCU top row: rx task
    rbox(2.95, 2.92, 2.05, 1.25, NAVY, NAVY, lw=1.2, r=0.12, z=3)
    ax.text(3.97, 3.84, '特徵與流形對齊', ha='center', va='center', fontsize=10.5, fontweight='bold', color='white', zorder=4)
    ax.text(3.97, 3.30, 'Log-40D + 4×4 黎曼 TS-10D\n50 維 · isfinite 脫落防護',
            ha='center', va='center', fontsize=8.6, color='#DBEAFE', linespacing=1.4, zorder=4)

    rbox(5.20, 2.92, 2.00, 1.25, NAVY, NAVY, lw=1.2, r=0.12, z=3)
    ax.text(6.20, 3.84, '收縮 LDA ＋ 決策', ha='center', va='center', fontsize=10.5, fontweight='bold', color='white', zorder=4)
    ax.text(6.20, 3.30, '活動度門檻 · 起 k=5 / 停 k=2\n雙緩衝原子切換讀取',
            ha='center', va='center', fontsize=8.6, color='#DBEAFE', linespacing=1.4, zorder=4)

    # MCU bottom row: learn task
    rbox(2.95, 1.88, 4.25, 0.88, '#E2E8F0', NAVY, lw=1.2, r=0.10, z=3)
    ax.text(5.07, 2.32, '低優先 learn task：600 視窗 (60 s) seqlock 緩衝\n→ AIRM 幾何平均重算 ＋ OAS Cholesky 閉式更新',
            ha='center', va='center', fontsize=8.3, fontweight='bold', color=NAVY, linespacing=1.35, zorder=4)

    # PC blocks
    rbox(8.05, 2.25, 1.90, 1.85, TEAL, '#0F5A6E', lw=1.2, r=0.12, z=3)
    ax.text(9.00, 3.68, '雙模式共享自主', ha='center', va='center', fontsize=10.8, fontweight='bold', color='white', zorder=4)
    ax.text(9.00, 2.90, '貝氏意圖鎖定 (P >= 0.8)\nSVD 自適應阻尼 IK\n50 Hz 梯形平滑器',
            ha='center', va='center', fontsize=8.7, color='#E0F2FE', linespacing=1.45, zorder=4)

    rbox(10.15, 2.25, 1.68, 1.85, '#0F5A6E', '#0B4352', lw=1.2, r=0.12, z=3)
    ax.text(10.99, 3.68, 'Kinova Gen3', ha='center', va='center', fontsize=10.8, fontweight='bold', color='white', zorder=4)
    ax.text(10.99, 2.90, '7-DoF + 2F-85 夾爪\n力矩接觸即停\n空抓與斷線保護',
            ha='center', va='center', fontsize=8.7, color='#E0F2FE', linespacing=1.45, zorder=4)

    # Hindsight loop box (bottom)
    rbox(2.75, 0.25, 7.60, 1.10, AMBER_BG, AMBER, lw=2.0, r=0.14, z=3)
    ax.text(6.55, 1.00, '事後任務確認標籤閉迴路（agree2_t6 → RTL_LABEL_RANGE）',
            ha='center', va='center', fontsize=11.0, fontweight='bold', color='#92400E', zorder=4)
    ax.text(6.55, 0.56, '成功放下後回溯（丟棄復原段）＋ R19 60 Hz 品質閘門 → 送回 MCU 600 視窗緩衝區 → 累加充分統計量',
            ha='center', va='center', fontsize=9.1, color='#78350F', zorder=4)

    # Arrows
    arr(2.35, 3.55, 2.93, 3.55, NAVY)
    ax.text(2.60, 3.82, 'UART', ha='center', va='bottom', fontsize=8.2, fontweight='bold', color=NAVY,
            bbox=dict(boxstyle='round,pad=0.12', fc='white', ec='none'), zorder=6)
    arr(5.02, 3.55, 5.18, 3.55, NAVY)
    arr(7.22, 3.55, 8.03, 3.55, TEAL)
    ax.text(7.62, 3.82, '指令/停', ha='center', va='bottom', fontsize=8.2, fontweight='bold', color=TEAL,
            bbox=dict(boxstyle='round,pad=0.12', fc='white', ec='none'), zorder=6)
    arr(9.97, 3.18, 10.13, 3.18, TEAL)

    # Internal MCU learn -> rx publish arrow
    arr(6.20, 2.74, 6.20, 2.90, NAVY, lw=1.8)

    # Feedback arrow from Kinova -> Hindsight -> MCU learn task
    ax.plot([10.99, 10.99, 10.37], [2.23, 0.80, 0.80], color=AMBER, lw=2.4, zorder=4)
    arr(10.50, 0.80, 10.37, 0.80, AMBER, lw=2.4)
    ax.text(11.12, 1.48, '放下成功\n確認事件', ha='left', va='center', fontsize=8.6, fontweight='bold', color='#B45309')

    arr(5.07, 1.37, 5.07, 1.90, AMBER, lw=2.4)

    plt.tight_layout(pad=0.1)
    fig.savefig(os.path.join(OUT, 'fig_arch.png'), facecolor='white')
    plt.close(fig)


def fig_grabmyo_r20():
    """Fig 2 (Slide 9): GrabMyo 43-subject 3-regime feature ablation (Base -> Log -> TS -> Log+TS)."""
    regimes = ['Zero-shot 跨天\n（完全不校正）', '當日短校正\n（Same-day cue）', '跨日累積\n（Day 1+8+29 acc）']
    base = [66.50, 77.36, 80.96]
    log40 = [74.66, 83.59, 86.91]
    ts10 = [78.68, 86.40, 89.19]
    both = [81.55, 88.73, 91.41]
    gains = [('+15.05\n(43/43)', '+11.37\n(43/43)', '+10.45\n(42/43)')][0]

    x = np.arange(len(regimes))
    w = 0.19

    fig, ax = plt.subplots(figsize=(10.5, 4.6))
    b1 = ax.bar(x - 1.5*w, base, w, label='Base-40D（原始時域特徵）', color='#94A3B8', zorder=3)
    b2 = ax.bar(x - 0.5*w, log40, w, label='Log-40D（R16 對數振幅）', color='#64748B', zorder=3)
    b3 = ax.bar(x + 0.5*w, ts10, w, label='TS-10D（僅 4×4 黎曼切空間 10 維）', color=TEAL_L, zorder=3)
    b4 = ax.bar(x + 1.5*w, both, w, label='Log40D + TS10（本方法，50 維）', color=NAVY, zorder=3)

    for bars, col, fw in [(b1, SLATE, 'normal'), (b2, SLATE, 'normal'), (b3, '#0E7490', 'bold'), (b4, NAVY, 'bold')]:
        for bar in bars:
            h = bar.get_height()
            ax.text(bar.get_x() + bar.get_width()/2, h + 0.65, f'{h:.1f}%',
                    ha='center', va='bottom', fontsize=9.3, fontweight=fw, color=col)

    # Highlight delta brackets from Base to Log40D+TS10
    for i in range(len(regimes)):
        y_top = both[i] + 5.0
        ax.annotate(gains[i], xy=(x[i] + 1.5*w, both[i] + 3.2), xytext=(x[i] + 1.5*w, y_top + 2.8),
                    ha='center', va='bottom', fontsize=9.8, fontweight='bold', color=TEAL,
                    bbox=dict(boxstyle='round,pad=0.25', facecolor=TEAL_BG, edgecolor=TEAL, lw=1.2))

    ax.set_xticks(x)
    ax.set_xticklabels(regimes, fontsize=11.5, fontweight='bold', color=DARK)
    ax.set_ylabel('7 類分類準確率（%，43 人平均）', fontsize=11.5, fontweight='bold', color=DARK)
    ax.set_ylim(55, 105)
    ax.legend(loc='upper left', ncol=2, frameon=True, facecolor='white', edgecolor=BORDER, fontsize=9.8)
    clean_ax(ax, 'y')
    plt.tight_layout(pad=0.3)
    fig.savefig(os.path.join(OUT, 'fig_grabmyo_r20.png'), facecolor='white')
    plt.close(fig)


def fig_grabmyo_hindsight():
    """Fig 3 (Slide 10): GrabMyo 43-subject cross-day strategy & G5 hindsight rules."""
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11.6, 4.4), gridspec_kw={'width_ratios': [1.05, 1.15]})

    # Left: fixed vs acc vs acc_soft
    groups = ['G9（9 類）', 'G7（7 類）', 'G5（5 類）']
    fixed = [-11.7, -11.9, -10.8]
    acc = [3.8, 3.1, 3.4]
    acc_soft = [5.5, 4.1, 4.2]
    x = np.arange(len(groups))
    w = 0.25

    r1 = ax1.bar(x - w, fixed, w, label='fixed（沿用第 1 天固定）', color=CORAL, zorder=3)
    r2 = ax1.bar(x, acc, w, label='acc（跨天累積統計量）', color=NAVY, zorder=3)
    r3 = ax1.bar(x + w, acc_soft, w, label='acc_soft（累積＋事後軟標籤）', color=TEAL, zorder=3)
    ax1.axhline(0, color=DARK, lw=1.0, zorder=4)

    for bars in [r1, r2, r3]:
        for b in bars:
            h = b.get_height()
            va = 'bottom' if h >= 0 else 'top'
            off = 0.45 if h >= 0 else -0.55
            ax1.text(b.get_x() + b.get_width()/2, h + off, f'{h:+.1f}',
                     ha='center', va=va, fontsize=9.5, fontweight='bold', color=DARK)

    ax1.set_xticks(x)
    ax1.set_xticklabels(groups, fontsize=10.8, fontweight='bold')
    ax1.set_ylabel('相對於每日短校正 cue 之差異（百分點）', fontsize=10.2, fontweight='bold')
    ax1.set_title('(a) 跨天策略比較（第 8、29 天平均，43 人）', fontsize=11.5, fontweight='bold', color=NAVY, pad=10)
    ax1.set_ylim(-16, 9.5)
    ax1.legend(loc='lower right', fontsize=8.8, frameon=True, facecolor='white', edgecolor=BORDER)
    clean_ax(ax1, 'y')

    # Right: G5 hindsight rules
    labels = ['逐視窗自我訓練\n（偽標籤，CI 跨 0）', '只看位置規則\n（標籤錯率 ~19%）',
              'agree2_t6\n（猶豫型操作）', 'agree2_t6\n（超過型操作）',
              'agree2_t6\n（任意順序）', '完美標籤\n（理論上限）']
    vals = [0.52, 4.07, 5.03, 5.23, 5.30, 5.50]
    cols = [MUTED, AMBER, TEAL, TEAL, TEAL, NAVY]
    y = np.arange(len(labels))

    bars = ax2.barh(y, vals, height=0.58, color=cols, zorder=3)
    for b, v in zip(bars, vals):
        ax2.text(v + 0.12, b.get_y() + b.get_height()/2, f'+{v:.2f}',
                 va='center', ha='left', fontsize=10.0, fontweight='bold', color=DARK)

    ax2.set_yticks(y)
    ax2.set_yticklabels(labels, fontsize=9.5, fontweight='bold')
    ax2.set_xlabel('相對於僅跨天累積 acc 之增益（百分點）', fontsize=10.2, fontweight='bold')
    ax2.set_title('(b) G5 事後任務標籤規則比較（43 人）', fontsize=11.5, fontweight='bold', color=NAVY, pad=10)
    ax2.set_xlim(0, 6.6)
    clean_ax(ax2, 'x')

    plt.tight_layout(pad=0.6)
    fig.savefig(os.path.join(OUT, 'fig_grabmyo_hindsight.png'), facecolor='white')
    plt.close(fig)


def fig_s7_1202():
    """Fig 4 (Slide 12): 2026-12-02 unframed re-donning R20 ladder + s7_4ch_r20 C end-to-end."""
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11.6, 4.4), gridspec_kw={'width_ratios': [1.22, 1.0]})

    # Left: R20 progression on T00_d1_S & T00_d2_S
    cats = ['Base-40D\n（原始）', 'Log-40D\n（R16）', 'TS-10D\n（僅 10 維）', 'Log+TS\n（單次 50D）',
            'Log+TS\n（跨次累積）', 'Log+TS\n（Zero-shot）']
    vals = [85.40, 90.16, 91.35, 91.51, 94.29, 93.02]
    cols = ['#94A3B8', '#64748B', TEAL_L, TEAL, NAVY, '#1D4ED8']
    x = np.arange(len(cats))
    bars = ax1.bar(x, vals, width=0.56, color=cols, zorder=3)
    for b, v in zip(bars, vals):
        ax1.text(b.get_x() + b.get_width()/2, v + 0.45, f'{v:.2f}%',
                 ha='center', va='bottom', fontsize=9.2, fontweight='bold', color=DARK)

    ax1.annotate('R20-A +6.11 PASS\nR20-B +1.35 PASS',
                 xy=(3, 93.3), xytext=(2.0, 98.0),
                 ha='center', fontsize=8.8, fontweight='bold', color=TEAL,
                 bbox=dict(boxstyle='round,pad=0.25', facecolor=TEAL_BG, edgecolor=TEAL, lw=1.1),
                 arrowprops=dict(arrowstyle='->', color=TEAL, lw=1.3))

    ax1.set_xticks(x)
    ax1.set_xticklabels(cats, fontsize=8.8, fontweight='bold')
    ax1.set_ylabel('單窗分類準確率（%）', fontsize=10.5, fontweight='bold')
    ax1.set_title('(a) 12/02 不畫框兩次重配戴：特徵升級階梯', fontsize=11.2, fontweight='bold', color=NAVY, pad=10)
    ax1.set_ylim(78, 103)
    clean_ax(ax1, 'y')

    # Right: s7_4ch_r20 C end-to-end probe & rest rate vs frozen S7
    labels = ['配戴 1\n(T00_d1_S)', '配戴 2\n(T00_d2_S)', '兩次平均']
    probe = [96.3, 100.0, 98.15]
    rest = [0.84, 1.05, 0.94]
    x2 = np.arange(len(labels))
    w = 0.34

    ax2_r = ax2.twinx()
    b_p = ax2.bar(x2 - w/2, probe, w, label='Probe 指令準確率（%）', color=NAVY, zorder=3)
    b_r = ax2_r.bar(x2 + w/2, rest, w, label='休息誤指令（次/分）', color=CORAL_L, zorder=3)

    ax2.axhline(80.0, color=NAVY, ls='--', lw=1.0, alpha=0.45)
    ax2_r.axhline(2.0, color=CORAL, ls='--', lw=1.2, alpha=0.85)
    ax2_r.text(2.44, 2.09, '休息門檻 <= 2.0', fontsize=8.2, color=CORAL, fontweight='bold', ha='right',
               bbox=dict(boxstyle='round,pad=0.12', fc='white', ec='none', alpha=0.85))

    for b, v in zip(b_p, probe):
        ax2.text(b.get_x() + b.get_width()/2, v + 1.1, f'{v:.1f}%', ha='center', va='bottom',
                 fontsize=9.2, fontweight='bold', color=NAVY)
    for b, v in zip(b_r, rest):
        ax2_r.text(b.get_x() + b.get_width()/2, v + 0.08, f'{v:.2f}', ha='center', va='bottom',
                   fontsize=9.2, fontweight='bold', color=CORAL)

    ax2.set_xticks(x2)
    ax2.set_xticklabels(labels, fontsize=9.8, fontweight='bold')
    ax2.set_ylabel('Probe 指令準確率（%）', fontsize=10.2, fontweight='bold', color=NAVY)
    ax2_r.set_ylabel('休息誤指令率（次/分）', fontsize=10.2, fontweight='bold', color=CORAL)
    ax2.set_ylim(55, 118)
    ax2_r.set_ylim(0, 3.2)
    ax2.set_title('(b) 新版 50 維 C 韌體端對端實測（C/Py 100.000% 一致）', fontsize=10.8, fontweight='bold', color=NAVY, pad=10)
    ax2.spines['top'].set_visible(False)
    ax2_r.spines['top'].set_visible(False)
    ax2.grid(axis='y', linestyle='--', alpha=0.35, color='#CBD5E1')

    h1, l1 = ax2.get_legend_handles_labels()
    h2, l2 = ax2_r.get_legend_handles_labels()
    ax2.legend(h1 + h2, l1 + l2, loc='upper center', ncol=2, fontsize=8.3, frameon=True, facecolor='white', edgecolor=BORDER)

    plt.tight_layout(pad=0.6)
    fig.savefig(os.path.join(OUT, 'fig_s7_1202.png'), facecolor='white')
    plt.close(fig)


def fig_mcu_mlp():
    """Fig 5 (Slide 13): STM32H753 on-board Shrinkage LDA vs compact MLP (strict ÷1024 KB)."""
    fig, axes = plt.subplots(1, 3, figsize=(11.4, 3.65))
    specs = [
        ('單次推論時間（µs）', [15.2, 140.9], 'LDA 快 9.3×', False, 175, '{:.1f}'),
        ('提示輪更新時間（ms）', [9.2, 1053.0], 'LDA 快 114.5×', True, 3500, '{:.1f}'),
        ('模型 RAM 佔用（KB）', [30.7, 118.7], 'LDA 省 3.9×', False, 150, '{:.1f}'),
    ]
    for ax, (title, vals, badge, logy, ymax, fmt) in zip(axes, specs):
        bars = ax.bar(['收縮 LDA', '小型 MLP'], vals, width=0.48, color=[NAVY, '#94A3B8'], zorder=3)
        if logy:
            ax.set_yscale('log')
            ax.set_ylim(1, ymax)
        else:
            ax.set_ylim(0, ymax)
        for b, v in zip(bars, vals):
            y_txt = v * 1.25 if logy else v + ymax * 0.03
            lbl = f'{int(v):,}' if v >= 1000 else fmt.format(v)
            ax.text(b.get_x() + b.get_width()/2, y_txt, lbl, ha='center', va='bottom',
                    fontsize=11.0, fontweight='bold', color=DARK)
        ax.text(0.5, 0.88, badge, transform=ax.transAxes, ha='center', va='center',
                fontsize=10.5, fontweight='bold', color=TEAL,
                bbox=dict(boxstyle='round,pad=0.28', facecolor=TEAL_BG, edgecolor=TEAL, lw=1.2))
        ax.set_title(title, fontsize=11.2, fontweight='bold', color=NAVY, pad=8)
        clean_ax(ax, 'y')

    plt.tight_layout(pad=0.6)
    fig.savefig(os.path.join(OUT, 'fig_mcu_mlp.png'), facecolor='white')
    plt.close(fig)


def fig_ram_evo():
    """Fig 6 (Slide 14): STM32H753 AXI RAM evolution (1 KB = 1024 B)."""
    fig, ax = plt.subplots(figsize=(6.4, 4.35))
    versions = ['舊版 8ch 相容\ns7（80 維 / 256 窗）', '原生 4ch 基礎\ns7_4ch（40 維 / 256 窗）',
                '原生 4ch＋R16＋R20\ns7_4ch_r20（50 維 / 600 窗）']
    ram_kb = [382.69, 191.15, 305.87]
    pct = [74.74, 37.33, 59.74]
    cols = ['#94A3B8', TEAL_L, NAVY]
    x = np.arange(len(versions))

    bars = ax.bar(x, ram_kb, width=0.50, color=cols, zorder=3)
    ax.axhline(512.0, color=CORAL, ls='--', lw=1.6, zorder=4)
    ax.text(2.35, 520, 'STM32H753 AXI RAM 上限：512 KB', ha='right', va='bottom',
            fontsize=9.5, fontweight='bold', color=CORAL)

    for b, kb, p in zip(bars, ram_kb, pct):
        ax.text(b.get_x() + b.get_width()/2, kb + 10, f'{kb:.2f} KB\n({p:.1f}%)',
                ha='center', va='bottom', fontsize=10.0, fontweight='bold', color=DARK)

    ax.annotate('比 8ch 省 76.82 KB\n卻多 4×4 黎曼＋2.3× 緩衝',
                xy=(2.0, 372), xytext=(1.22, 448),
                ha='center', fontsize=9.0, fontweight='bold', color=TEAL,
                bbox=dict(boxstyle='round,pad=0.26', facecolor=TEAL_BG, edgecolor=TEAL, lw=1.2),
                arrowprops=dict(arrowstyle='->', color=TEAL, lw=1.4))

    ax.set_xticks(x)
    ax.set_xticklabels(versions, fontsize=9.2, fontweight='bold')
    ax.set_ylabel('靜態 AXI RAM 佔用（KB，1 KB = 1024 B）', fontsize=10.2, fontweight='bold')
    ax.set_ylim(0, 565)
    clean_ax(ax, 'y')
    plt.tight_layout(pad=0.4)
    fig.savefig(os.path.join(OUT, 'fig_ram_evo.png'), facecolor='white')
    plt.close(fig)


def fig_closedloop():
    """Fig 7 (Slide 15): Real-firmware closed-loop simulation held-out pool B."""
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11.4, 4.35))
    groups = ['配戴 1\n（原本表現已佳）', '配戴 2\n（原本表現較弱）']
    x = np.arange(2)
    w = 0.34

    # Left: wrong-direction steps
    b1 = ax1.bar(x - w/2, [4.3, 19.6], w, label='無任務標籤', color='#94A3B8', zorder=3)
    b2 = ax1.bar(x + w/2, [5.1, 6.9], w, label='有事後範圍標籤（RTL_LABEL_RANGE）', color=TEAL, zorder=3)
    for bars in [b1, b2]:
        for b in bars:
            h = b.get_height()
            ax1.text(b.get_x() + b.get_width()/2, h + 0.5, f'{h:.1f}%',
                     ha='center', va='bottom', fontsize=10.5, fontweight='bold', color=DARK)
    ax1.annotate('-12.63 點', xy=(1 + w/2, 7.6), xytext=(1 + w/2 + 0.12, 16.5),
                 ha='center', fontsize=11.0, fontweight='bold', color=TEAL,
                 arrowprops=dict(arrowstyle='->', color=TEAL, lw=1.8))
    ax1.set_xticks(x)
    ax1.set_xticklabels(groups, fontsize=10.5, fontweight='bold')
    ax1.set_ylabel('往錯方向移動比例（%）', fontsize=10.5, fontweight='bold')
    ax1.set_title('(a) 保留測試 B 組：往錯方向移動比例', fontsize=11.5, fontweight='bold', color=NAVY, pad=10)
    ax1.set_ylim(0, 24.5)
    ax1.legend(loc='upper left', fontsize=9.2, frameon=True, facecolor='white', edgecolor=BORDER)
    clean_ax(ax1, 'y')

    # Right: task completion time
    c1 = ax2.bar(x - w/2, [38.9, 46.0], w, label='無任務標籤', color='#94A3B8', zorder=3)
    c2 = ax2.bar(x + w/2, [40.1, 39.3], w, label='有事後範圍標籤（RTL_LABEL_RANGE）', color=NAVY, zorder=3)
    for bars in [c1, c2]:
        for b in bars:
            h = b.get_height()
            ax2.text(b.get_x() + b.get_width()/2, h + 0.8, f'{h:.1f} s',
                     ha='center', va='bottom', fontsize=10.5, fontweight='bold', color=DARK)
    ax2.annotate('-6.5 s', xy=(1 + w/2, 40.3), xytext=(1 + w/2 + 0.14, 48.0),
                 ha='center', fontsize=11.0, fontweight='bold', color=NAVY,
                 arrowprops=dict(arrowstyle='->', color=NAVY, lw=1.8))
    ax2.set_xticks(x)
    ax2.set_xticklabels(groups, fontsize=10.5, fontweight='bold')
    ax2.set_ylabel('任務完成時間中位數（秒）', fontsize=10.5, fontweight='bold')
    ax2.set_title('(b) 保留測試 B 組：任務完成時間', fontsize=11.5, fontweight='bold', color=NAVY, pad=10)
    ax2.set_ylim(0, 54)
    ax2.legend(loc='lower right', fontsize=9.2, frameon=True, facecolor='white', edgecolor=BORDER)
    clean_ax(ax2, 'y')

    plt.tight_layout(pad=0.6)
    fig.savefig(os.path.join(OUT, 'fig_closedloop.png'), facecolor='white')
    plt.close(fig)


def fig_manual_cmp():
    """Fig 8 (Slide 16): crowded12 200 paired trials at e=0.174 (ModeAssist vs fair Manual)."""
    fig, axes = plt.subplots(1, 3, figsize=(11.4, 3.8))
    specs = [
        ('碰撞試驗比例（%）', [0.0, 33.5], '零碰撞！', 42, '{:.1f}%', [TEAL, CORAL]),
        ('模式切換時間佔比（%）', [1.1, 9.9], '負擔降 9.0×', 13, '{:.1f}%', [NAVY, '#94A3B8']),
        ('平均任務時間（秒）', [40.8, 46.5], '快 5.7 s (檢定力 90%@12)', 63, '{:.1f} s', [NAVY, '#94A3B8']),
    ]
    for ax, (title, vals, badge, ymax, fmt, cols) in zip(axes, specs):
        bars = ax.bar(['意圖鎖定雙模式\n(ModeAssist)', '傳統手動切換\n(Manual)'], vals, width=0.50, color=cols, zorder=3)
        for b, v in zip(bars, vals):
            ax.text(b.get_x() + b.get_width()/2, v + ymax * 0.025, fmt.format(v),
                    ha='center', va='bottom', fontsize=11.2, fontweight='bold', color=DARK)
        ax.text(0.5, 0.87, badge, transform=ax.transAxes, ha='center', va='center',
                fontsize=9.8, fontweight='bold', color=TEAL,
                bbox=dict(boxstyle='round,pad=0.28', facecolor=TEAL_BG, edgecolor=TEAL, lw=1.2))
        ax.set_title(title, fontsize=11.0, fontweight='bold', color=NAVY, pad=8)
        ax.set_ylim(0, ymax)
        clean_ax(ax, 'y')

    plt.tight_layout(pad=0.6)
    fig.savefig(os.path.join(OUT, 'fig_manual_cmp.png'), facecolor='white')
    plt.close(fig)


def fig_s9_s7_backup():
    """Fig 9 (Backup B2): 11/23 S9 -> S7 rest false-trigger reduction >95%."""
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11.2, 4.1))
    x = np.arange(2)
    w = 0.34
    lbl = ['配戴 1 (11/23)', '配戴 2 (11/23)']

    b1 = ax1.bar(x - w/2, [71.2, 61.3], w, label='原 9 手勢（板上即時）', color='#94A3B8', zorder=3)
    b2 = ax1.bar(x + w/2, [94.4, 88.9], w, label='新 S7＋活動度門檻 (0.5×)', color=NAVY, zorder=3)
    ax1.axhline(80.0, color=GREEN, ls='--', lw=1.4, label='S7 預登錄門檻 (80%)')
    for bars in [b1, b2]:
        for b in bars:
            h = b.get_height()
            ax1.text(b.get_x() + b.get_width()/2, h + 1.2, f'{h:.1f}%', ha='center', va='bottom', fontsize=10, fontweight='bold')
    ax1.set_xticks(x); ax1.set_xticklabels(lbl, fontsize=10.5, fontweight='bold')
    ax1.set_ylabel('正確率 / 成功率（%）', fontsize=10.5, fontweight='bold')
    ax1.set_title('(a) 指令正確率大幅提升', fontsize=11.5, fontweight='bold', color=NAVY)
    ax1.set_ylim(0, 112)
    ax1.legend(loc='lower right', fontsize=8.8)
    clean_ax(ax1, 'y')

    c1 = ax2.bar(x - w/2, [34.7, 39.7], w, label='原 9 手勢（無活動度門檻）', color=CORAL, zorder=3)
    c2 = ax2.bar(x + w/2, [0.63, 1.71], w, label='新 S7＋活動度門檻 (0.5×)', color=TEAL, zorder=3)
    ax2.axhline(2.0, color=GREEN, ls='--', lw=1.4, label='S7 預登錄門檻 (<= 2.0 次/分)')
    for bars in [c1, c2]:
        for b in bars:
            h = b.get_height()
            ax2.text(b.get_x() + b.get_width()/2, h + 0.8, f'{h:.2f}' if h < 5 else f'{h:.1f}',
                     ha='center', va='bottom', fontsize=10, fontweight='bold')
    ax2.set_xticks(x); ax2.set_xticklabels(lbl, fontsize=10.5, fontweight='bold')
    ax2.set_ylabel('休息誤觸發率（次/分）', fontsize=10.5, fontweight='bold')
    ax2.set_title('(b) 休息誤觸發降低 > 95%', fontsize=11.5, fontweight='bold', color=NAVY)
    ax2.set_ylim(0, 48)
    ax2.legend(loc='upper left', fontsize=8.8)
    clean_ax(ax2, 'y')

    plt.tight_layout(pad=0.6)
    fig.savefig(os.path.join(OUT, 'fig_s9_s7_backup.png'), facecolor='white')
    plt.close(fig)


if __name__ == '__main__':
    for fn_ in [fig_arch, fig_grabmyo_r20, fig_grabmyo_hindsight, fig_s7_1202,
                fig_mcu_mlp, fig_ram_evo, fig_closedloop, fig_manual_cmp, fig_s9_s7_backup]:
        fn_()
        print('OK:', fn_.__name__)
