#!/usr/bin/env python3
"""Generate clean 300 DPI academic figures matching NYCU BMA Lab template palette (#2F5597).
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
for fname in ['msjh.ttc', 'msjhbd.ttc', 'msjhl.ttc']:
    fpath = os.path.join(FONT_DIR, fname)
    if os.path.exists(fpath):
        fm.fontManager.addfont(fpath)

plt.rcParams['font.sans-serif'] = ['Microsoft JhengHei', 'DejaVu Sans']
plt.rcParams['axes.unicode_minus'] = False
plt.rcParams['figure.dpi'] = 300
plt.rcParams['savefig.dpi'] = 300

# Clean NYCU BMA Lab palette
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

OUT = sys.argv[1] if len(sys.argv) > 1 else '/tmp/bma_figs'
os.makedirs(OUT, exist_ok=True)


def clean_ax(ax, grid='y'):
    ax.spines['top'].set_visible(False)
    ax.spines['right'].set_visible(False)
    ax.spines['left'].set_color('#BFBFBF')
    ax.spines['bottom'].set_color('#BFBFBF')
    ax.tick_params(colors=DARK, labelsize=10.5)
    if grid:
        ax.grid(axis=grid, linestyle='--', alpha=0.45, color='#D9D9D9', zorder=0)
        ax.set_axisbelow(True)


def fig_arch():
    """Clean NYCU-style end-to-end architecture diagram (4ch 50-D + 600-win + safety)."""
    fig, ax = plt.subplots(figsize=(11.8, 4.55))
    ax.set_xlim(0, 11.8)
    ax.set_ylim(0, 4.55)
    ax.axis('off')

    def rbox(x, y, w, h, fc, ec, lw=1.4, ls='-', r=0.12, z=2):
        p = FancyBboxPatch((x, y), w, h, boxstyle=f'round,pad=0.02,rounding_size={r}',
                           facecolor=fc, edgecolor=ec, linewidth=lw, linestyle=ls, zorder=z)
        ax.add_patch(p)

    def arr(x1, y1, x2, y2, color=BLUE_D, lw=2.0, z=5):
        ax.add_patch(FancyArrowPatch((x1, y1), (x2, y2),
                                     arrowstyle='-|>,head_length=7.5,head_width=4.5',
                                     color=color, linewidth=lw, zorder=z))

    # Containers
    rbox(2.65, 1.62, 4.55, 2.76, '#F7FAFD', BLUE, lw=1.6, ls='--', r=0.15, z=1)
    ax.text(4.92, 4.16, 'STM32H753 MCU（480 MHz · FreeRTOS · 全靜態記憶體）',
            ha='center', va='center', fontsize=10.2, fontweight='bold', color=BLUE_D)

    rbox(7.65, 1.62, 3.98, 2.76, '#F4FAF9', TEAL, lw=1.6, ls='--', r=0.15, z=1)
    ax.text(9.64, 4.16, 'PC（ROS 2 Humble · 共享自主與機械臂）',
            ha='center', va='center', fontsize=10.2, fontweight='bold', color=TEAL)

    # Sensing
    rbox(0.16, 2.12, 2.08, 1.78, '#404040', '#262626', lw=1.1, z=3)
    ax.text(1.20, 3.48, 'sEMG 感測與透傳', ha='center', va='center', fontsize=11.0, fontweight='bold', color='white', zorder=4)
    ax.text(1.20, 2.76, '4 顆電極（2 kHz）\n前臂四肌群\nPC 僅轉送原始樣本',
            ha='center', va='center', fontsize=9.0, color='#F2F2F2', linespacing=1.45, zorder=4)

    # MCU top row
    rbox(2.84, 2.75, 2.00, 1.15, BLUE, BLUE_D, lw=1.1, z=3)
    ax.text(3.84, 3.60, '特徵與流形對齊', ha='center', va='center', fontsize=10.2, fontweight='bold', color='white', zorder=4)
    ax.text(3.84, 3.09, '對數 40 維 + 4×4 黎曼 10 維\n共 50 維 · 異常值防護',
            ha='center', va='center', fontsize=8.4, color='#EDF4FC', linespacing=1.38, zorder=4)

    rbox(5.04, 2.75, 1.98, 1.15, BLUE, BLUE_D, lw=1.1, z=3)
    ax.text(6.03, 3.60, '收縮 LDA ＋ 決策', ha='center', va='center', fontsize=10.2, fontweight='bold', color='white', zorder=4)
    ax.text(6.03, 3.09, '活動度門檻 · 起 k=5 / 停 k=2\n雙緩衝原子切換讀取',
            ha='center', va='center', fontsize=8.4, color='#EDF4FC', linespacing=1.38, zorder=4)

    # MCU learn row
    rbox(2.84, 1.78, 4.18, 0.78, BLUE_BG, BLUE, lw=1.1, r=0.08, z=3)
    ax.text(4.93, 2.17, '低優先學習任務：600 視窗 (60 s) seqlock 緩衝\n→ 黎曼幾何平均重算 ＋ OAS Cholesky 閉式更新',
            ha='center', va='center', fontsize=8.3, fontweight='bold', color=BLUE_D, linespacing=1.32, zorder=4)

    # PC blocks
    rbox(7.84, 2.12, 1.82, 1.78, TEAL, '#1D5B59', lw=1.1, z=3)
    ax.text(8.75, 3.48, '雙模式共享自主', ha='center', va='center', fontsize=10.4, fontweight='bold', color='white', zorder=4)
    ax.text(8.75, 2.76, '意圖鎖定 (P >= 0.8)\nSVD 自適應阻尼 IK\n50 Hz 軌跡平滑',
            ha='center', va='center', fontsize=8.5, color='#E6F4F3', linespacing=1.42, zorder=4)

    rbox(9.84, 2.12, 1.62, 1.78, '#1D5B59', '#133F3E', lw=1.1, z=3)
    ax.text(10.65, 3.48, 'Kinova Gen3', ha='center', va='center', fontsize=10.4, fontweight='bold', color='white', zorder=4)
    ax.text(10.65, 2.76, '7-DoF + 2F-85 夾爪\n力矩接觸即停\n空抓與斷線保護',
            ha='center', va='center', fontsize=8.5, color='#E6F4F3', linespacing=1.42, zorder=4)

    # Hindsight loop
    rbox(2.65, 0.22, 7.35, 1.02, '#FFF8E7', CORAL, lw=1.6, r=0.12, z=3)
    ax.text(6.32, 0.91, '事後任務確認標籤閉迴路', ha='center', va='center', fontsize=10.6, fontweight='bold', color='#8B3A0E', zorder=4)
    ax.text(6.32, 0.50, '成功放下後回溯（丟棄復原段與過渡區）＋ 60 Hz 品質閘門 → 送回 MCU 600 視窗緩衝區更新 LDA',
            ha='center', va='center', fontsize=8.9, color='#592508', zorder=4)

    # Arrows
    arr(2.26, 3.32, 2.82, 3.32, BLUE_D)
    ax.text(2.54, 3.55, 'UART', ha='center', va='bottom', fontsize=8.2, fontweight='bold', color=BLUE_D,
            bbox=dict(boxstyle='round,pad=0.10', fc='white', ec='none'), zorder=6)
    arr(4.86, 3.32, 5.02, 3.32, BLUE_D)
    arr(7.04, 3.32, 7.82, 3.32, TEAL)
    ax.text(7.43, 3.55, '指令/停', ha='center', va='bottom', fontsize=8.2, fontweight='bold', color=TEAL,
            bbox=dict(boxstyle='round,pad=0.10', fc='white', ec='none'), zorder=6)
    arr(9.68, 3.00, 9.82, 3.00, TEAL)
    arr(6.03, 2.58, 6.03, 2.73, BLUE_D, lw=1.6)

    ax.plot([10.65, 10.65, 10.02], [2.10, 0.73, 0.73], color=CORAL, lw=2.2, zorder=4)
    arr(10.16, 0.73, 10.02, 0.73, CORAL, lw=2.2)
    ax.text(10.76, 1.40, '放下成功\n確認事件', ha='left', va='center', fontsize=8.5, fontweight='bold', color=CORAL)
    arr(4.93, 1.26, 4.93, 1.76, CORAL, lw=2.2)

    plt.tight_layout(pad=0.08)
    fig.savefig(os.path.join(OUT, 'fig_arch.png'), facecolor='white')
    plt.close(fig)


def fig_mcu_resources():
    """Slide 16: Dedicated STM32H753 resource utilization + LDA vs MLP benchmark."""
    fig = plt.figure(figsize=(11.8, 4.55))
    gs = fig.add_gridspec(1, 3, width_ratios=[1.25, 1.0, 1.0], wspace=0.34)

    # Panel 1: Native 4-channel STM32H753 AXI RAM utilization ONLY
    ax1 = fig.add_subplot(gs[0, 0])
    vers = ['4 通道基礎版\n(40 維 / 256 窗)', '4 通道對數＋黎曼版\n(50 維 / 600 窗)']
    ram = [191.15, 305.87]
    pct = [37.3, 59.7]
    cols = [BLUE_L, BLUE]
    x = np.arange(len(vers))
    bars = ax1.bar(x, ram, width=0.46, color=cols, zorder=3)
    ax1.axhline(512.0, color=RED, ls='--', lw=1.4, zorder=4)
    ax1.text(1.36, 520, 'AXI RAM 上限 512 KB', ha='right', va='bottom', fontsize=8.8, fontweight='bold', color=RED)
    for b, r, p in zip(bars, ram, pct):
        ax1.text(b.get_x() + b.get_width()/2, r + 10, f'{r:.2f} KB\n({p:.1f}%)',
                 ha='center', va='bottom', fontsize=9.6, fontweight='bold', color=DARK)
    ax1.annotate('尚餘 206 KB (40.3%)\n含 4×4 黎曼＋60s 緩衝',
                 xy=(1.0, 378), xytext=(0.42, 435), ha='center', fontsize=8.4, fontweight='bold', color=TEAL,
                 bbox=dict(boxstyle='round,pad=0.22', fc=TEAL_BG, ec=TEAL, lw=1.0),
                 arrowprops=dict(arrowstyle='->', color=TEAL, lw=1.2))
    ax1.set_xticks(x)
    ax1.set_xticklabels(vers, fontsize=9.2, fontweight='bold')
    ax1.set_ylabel('靜態 AXI RAM（KB，1 KB = 1024 B）', fontsize=9.5, fontweight='bold')
    ax1.set_title('(a) 原生 4 通道靜態 RAM 佔用', fontsize=10.8, fontweight='bold', color=BLUE_D, pad=10)
    ax1.set_ylim(0, 595)
    clean_ax(ax1, 'y')

    # Panel 2: Inference time & Update time vs MLP (2 grouped subplots or side-by-side)
    ax2 = fig.add_subplot(gs[0, 1])
    b2 = ax2.bar(['收縮 LDA', '小型 MLP'], [15.2, 140.9], width=0.48, color=[BLUE, GREY_L], zorder=3)
    for b, v in zip(b2, [15.2, 140.9]):
        ax2.text(b.get_x() + b.get_width()/2, v + 4, f'{v:.1f} µs', ha='center', va='bottom', fontsize=10.0, fontweight='bold')
    ax2.text(0.5, 0.89, '推論快 9.3×', transform=ax2.transAxes, ha='center', fontsize=9.8, fontweight='bold', color=TEAL,
             bbox=dict(boxstyle='round,pad=0.22', fc=TEAL_BG, ec=TEAL, lw=1.0))
    ax2.set_ylim(0, 195)
    ax2.set_ylabel('單次推論時間（µs）', fontsize=9.5, fontweight='bold')
    ax2.set_title('(b) 板上單次推論耗時', fontsize=10.8, fontweight='bold', color=BLUE_D, pad=10)
    clean_ax(ax2, 'y')

    ax3 = fig.add_subplot(gs[0, 2])
    b3 = ax3.bar(['收縮 LDA', '小型 MLP'], [9.2, 1053.0], width=0.48, color=[BLUE, GREY_L], zorder=3)
    ax3.set_yscale('log')
    ax3.set_ylim(1, 14000)
    for b, v in zip(b3, [9.2, 1053.0]):
        lbl = '1,053 ms' if v >= 1000 else f'{v:.1f} ms'
        ax3.text(b.get_x() + b.get_width()/2, v * 1.25, lbl, ha='center', va='bottom', fontsize=10.0, fontweight='bold')
    ax3.text(0.5, 0.89, '更新快 114.5×', transform=ax3.transAxes, ha='center', fontsize=9.8, fontweight='bold', color=TEAL,
             bbox=dict(boxstyle='round,pad=0.22', fc=TEAL_BG, ec=TEAL, lw=1.0))
    ax3.set_ylabel('單輪提示更新時間（ms，對數尺度）', fontsize=9.5, fontweight='bold')
    ax3.set_title('(c) 板上模型更新耗時', fontsize=10.8, fontweight='bold', color=BLUE_D, pad=10)
    clean_ax(ax3, 'y')

    plt.tight_layout(pad=0.4)
    fig.savefig(os.path.join(OUT, 'fig_mcu_resources.png'), facecolor='white')
    plt.close(fig)


def fig_grabmyo_r20():
    """Slide 17: GrabMyo 43-subject 3-regime feature ablation."""
    regimes = ['Zero-shot 跨天\n（完全不校正）', '當日短校正\n（Same-day）', '跨日累積\n（Day 1+8+29）']
    base = [66.50, 77.36, 80.96]
    log40 = [74.66, 83.59, 86.91]
    ts10 = [78.68, 86.40, 89.19]
    both = [81.55, 88.73, 91.41]
    gains = ['+15.05\n(43/43 人勝)', '+11.37\n(43/43 人勝)', '+10.45\n(42/43 人勝)']

    x = np.arange(len(regimes))
    w = 0.19
    fig, ax = plt.subplots(figsize=(11.4, 4.5))
    b1 = ax.bar(x - 1.5*w, base, w, label='原始時域特徵（40 維）', color='#BFBFBF', zorder=3)
    b2 = ax.bar(x - 0.5*w, log40, w, label='對數振幅特徵（40 維）', color='#8FAADC', zorder=3)
    b3 = ax.bar(x + 0.5*w, ts10, w, label='僅 4×4 黎曼切空間（10 維）', color=TEAL, zorder=3)
    b4 = ax.bar(x + 1.5*w, both, w, label='對數 40 維 + 黎曼 10 維（本方法，50 維）', color=BLUE, zorder=3)

    for bars, col, fw in [(b1, GREY, 'normal'), (b2, BLUE_D, 'normal'), (b3, TEAL, 'bold'), (b4, BLUE_D, 'bold')]:
        for bar in bars:
            h = bar.get_height()
            ax.text(bar.get_x() + bar.get_width()/2, h + 0.65, f'{h:.1f}%',
                    ha='center', va='bottom', fontsize=9.5, fontweight=fw, color=col)

    for i in range(len(regimes)):
        ax.text(x[i] + 1.5*w, both[i] + 5.2, gains[i], ha='center', va='bottom',
                fontsize=9.3, fontweight='bold', color=BLUE_D,
                bbox=dict(boxstyle='round,pad=0.22', fc=BLUE_BG, ec=BLUE, lw=1.0))

    ax.set_xticks(x)
    ax.set_xticklabels(regimes, fontsize=11.5, fontweight='bold')
    ax.set_ylabel('7 類分類準確率（%，43 人平均）', fontsize=11.0, fontweight='bold')
    ax.set_ylim(55, 105)
    ax.legend(loc='upper left', ncol=2, frameon=True, facecolor='white', edgecolor=BORDER, fontsize=9.6)
    clean_ax(ax, 'y')
    plt.tight_layout(pad=0.3)
    fig.savefig(os.path.join(OUT, 'fig_grabmyo_r20.png'), facecolor='white')
    plt.close(fig)


def fig_grabmyo_hindsight():
    """Slide 18: GrabMyo 43-subject cross-day strategy & G5 hindsight rules."""
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11.6, 4.45), gridspec_kw={'width_ratios': [1.05, 1.15]})

    groups = ['9 類手勢', '7 類手勢', '5 類手勢']
    fixed = [-11.7, -11.9, -10.8]
    acc = [3.8, 3.1, 3.4]
    acc_soft = [5.5, 4.1, 4.2]
    x = np.arange(len(groups))
    w = 0.25

    r1 = ax1.bar(x - w, fixed, w, label='沿用第 1 天固定模型', color=RED, zorder=3)
    r2 = ax1.bar(x, acc, w, label='跨天累積充分統計量', color=BLUE, zorder=3)
    r3 = ax1.bar(x + w, acc_soft, w, label='跨天累積＋事後任務軟標籤', color=TEAL, zorder=3)
    ax1.axhline(0, color=DARK, lw=1.0, zorder=4)
    for bars in [r1, r2, r3]:
        for b in bars:
            h = b.get_height()
            ax1.text(b.get_x() + b.get_width()/2, h + (0.45 if h >= 0 else -0.55), f'{h:+.1f}',
                     ha='center', va='bottom' if h >= 0 else 'top', fontsize=9.5, fontweight='bold')
    ax1.set_xticks(x); ax1.set_xticklabels(groups, fontsize=10.5, fontweight='bold')
    ax1.set_ylabel('相對於每日短校正之差異（百分點）', fontsize=10.0, fontweight='bold')
    ax1.set_title('(a) 跨天策略比較（第 8、29 天平均，43 人）', fontsize=11.0, fontweight='bold', color=BLUE_D, pad=10)
    ax1.set_ylim(-16, 9.5)
    ax1.legend(loc='lower right', fontsize=8.8, frameon=True, facecolor='white', edgecolor=BORDER)
    clean_ax(ax1, 'y')

    labels = ['逐視窗自我訓練\n（偽標籤，CI 跨 0）', '只看位置規則\n（錯率 ~19%）',
              '事後確認標籤\n（猶豫型操作）', '事後確認標籤\n（超過型操作）',
              '事後確認標籤\n（任意順序）', '完美標籤\n（理論上限）']
    vals = [0.52, 4.07, 5.03, 5.23, 5.30, 5.50]
    cols = ['#BFBFBF', CORAL, TEAL, TEAL, TEAL, BLUE]
    y = np.arange(len(labels))
    bars = ax2.barh(y, vals, height=0.56, color=cols, zorder=3)
    for b, v in zip(bars, vals):
        ax2.text(v + 0.12, b.get_y() + b.get_height()/2, f'+{v:.2f}', va='center', ha='left', fontsize=10.0, fontweight='bold')
    ax2.set_yticks(y); ax2.set_yticklabels(labels, fontsize=9.4, fontweight='bold')
    ax2.set_xlabel('相對於僅跨天累積之增益（百分點）', fontsize=10.0, fontweight='bold')
    ax2.set_title('(b) 事後任務標籤規則比較（5 類，43 人）', fontsize=11.0, fontweight='bold', color=BLUE_D, pad=10)
    ax2.set_xlim(0, 6.6)
    clean_ax(ax2, 'x')

    plt.tight_layout(pad=0.6)
    fig.savefig(os.path.join(OUT, 'fig_grabmyo_hindsight.png'), facecolor='white')
    plt.close(fig)


def fig_s7_1202():
    """Slide 20: Unframed re-donning feature progression + new 4ch 50-D C firmware end-to-end."""
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11.6, 4.35), gridspec_kw={'width_ratios': [1.22, 1.0]})

    cats = ['原始特徵\n(40 維)', '對數振幅\n(40 維)', '僅黎曼切空間\n(10 維)', '對數＋黎曼\n(單次 50 維)',
            '對數＋黎曼\n(跨次累積)', '對數＋黎曼\n(Zero-shot)']
    vals = [85.40, 90.16, 91.35, 91.51, 94.29, 93.02]
    cols = ['#BFBFBF', '#8FAADC', TEAL, BLUE, BLUE_D, '#4472C4']
    x = np.arange(len(cats))
    bars = ax1.bar(x, vals, width=0.55, color=cols, zorder=3)
    for b, v in zip(bars, vals):
        ax1.text(b.get_x() + b.get_width()/2, v + 0.45, f'{v:.2f}%', ha='center', va='bottom', fontsize=9.2, fontweight='bold')
    ax1.set_xticks(x); ax1.set_xticklabels(cats, fontsize=8.8, fontweight='bold')
    ax1.set_ylabel('單窗分類準確率（%）', fontsize=10.2, fontweight='bold')
    ax1.set_title('(a) 不畫框兩次重配戴：特徵升級階梯', fontsize=11.0, fontweight='bold', color=BLUE_D, pad=10)
    ax1.set_ylim(78, 101)
    clean_ax(ax1, 'y')

    labels = ['配戴 1', '配戴 2', '兩次平均']
    probe = [96.3, 100.0, 98.15]
    rest = [0.84, 1.05, 0.94]
    x2 = np.arange(len(labels))
    w = 0.34
    ax2_r = ax2.twinx()
    b_p = ax2.bar(x2 - w/2, probe, w, label='指令正確率（%）', color=BLUE, zorder=3)
    b_r = ax2_r.bar(x2 + w/2, rest, w, label='休息誤觸發（次/分）', color=CORAL, zorder=3)
    ax2_r.axhline(2.0, color=RED, ls='--', lw=1.2)
    ax2_r.text(2.44, 2.09, '休息門檻 <= 2.0', fontsize=8.3, color=RED, fontweight='bold', ha='right',
               bbox=dict(boxstyle='round,pad=0.12', fc='white', ec='none', alpha=0.85))
    for b, v in zip(b_p, probe):
        ax2.text(b.get_x() + b.get_width()/2, v + 1.1, f'{v:.1f}%', ha='center', va='bottom', fontsize=9.4, fontweight='bold', color=BLUE_D)
    for b, v in zip(b_r, rest):
        ax2_r.text(b.get_x() + b.get_width()/2, v + 0.08, f'{v:.2f}', ha='center', va='bottom', fontsize=9.4, fontweight='bold', color=CORAL)
    ax2.set_xticks(x2); ax2.set_xticklabels(labels, fontsize=10.0, fontweight='bold')
    ax2.set_ylabel('指令正確率（%）', fontsize=10.0, fontweight='bold', color=BLUE_D)
    ax2_r.set_ylabel('休息誤觸發率（次/分）', fontsize=10.0, fontweight='bold', color=CORAL)
    ax2.set_ylim(55, 118); ax2_r.set_ylim(0, 3.2)
    ax2.set_title('(b) 新版 50 維 C 韌體端對端實測（C/Py 100% 一致）', fontsize=10.5, fontweight='bold', color=BLUE_D, pad=10)
    ax2.spines['top'].set_visible(False); ax2_r.spines['top'].set_visible(False)
    ax2.grid(axis='y', linestyle='--', alpha=0.35, color='#D9D9D9')
    h1, l1 = ax2.get_legend_handles_labels()
    h2, l2 = ax2_r.get_legend_handles_labels()
    ax2.legend(h1 + h2, l1 + l2, loc='upper center', ncol=2, fontsize=8.4, frameon=True, facecolor='white', edgecolor=BORDER)

    plt.tight_layout(pad=0.6)
    fig.savefig(os.path.join(OUT, 'fig_s7_1202.png'), facecolor='white')
    plt.close(fig)


def fig_closedloop():
    """Slide 21: Real-firmware closed-loop simulation held-out pool B."""
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11.4, 4.35))
    groups = ['配戴 1\n（原本表現已佳）', '配戴 2\n（原本表現較弱）']
    x = np.arange(2); w = 0.34

    b1 = ax1.bar(x - w/2, [4.3, 19.6], w, label='無任務標籤', color='#BFBFBF', zorder=3)
    b2 = ax1.bar(x + w/2, [5.1, 6.9], w, label='有事後確認標籤', color=TEAL, zorder=3)
    for bars in [b1, b2]:
        for b in bars:
            h = b.get_height()
            ax1.text(b.get_x() + b.get_width()/2, h + 0.5, f'{h:.1f}%', ha='center', va='bottom', fontsize=10.5, fontweight='bold')
    ax1.annotate('-12.63 點', xy=(1 + w/2, 7.8), xytext=(1 + w/2 + 0.12, 16.5),
                 ha='center', fontsize=11.0, fontweight='bold', color=TEAL,
                 arrowprops=dict(arrowstyle='->', color=TEAL, lw=1.8))
    ax1.set_xticks(x); ax1.set_xticklabels(groups, fontsize=10.5, fontweight='bold')
    ax1.set_ylabel('往錯方向移動比例（%）', fontsize=10.5, fontweight='bold')
    ax1.set_title('(a) 保留測試組：往錯方向移動比例', fontsize=11.2, fontweight='bold', color=BLUE_D, pad=10)
    ax1.set_ylim(0, 24.5); ax1.legend(loc='upper left', fontsize=9.2)
    clean_ax(ax1, 'y')

    c1 = ax2.bar(x - w/2, [38.9, 46.0], w, label='無任務標籤', color='#BFBFBF', zorder=3)
    c2 = ax2.bar(x + w/2, [40.1, 39.3], w, label='有事後確認標籤', color=BLUE, zorder=3)
    for bars in [c1, c2]:
        for b in bars:
            h = b.get_height()
            ax2.text(b.get_x() + b.get_width()/2, h + 0.8, f'{h:.1f} s', ha='center', va='bottom', fontsize=10.5, fontweight='bold')
    ax2.annotate('-6.5 s', xy=(1 + w/2, 40.5), xytext=(1 + w/2 + 0.14, 48.0),
                 ha='center', fontsize=11.0, fontweight='bold', color=BLUE_D,
                 arrowprops=dict(arrowstyle='->', color=BLUE_D, lw=1.8))
    ax2.set_xticks(x); ax2.set_xticklabels(groups, fontsize=10.5, fontweight='bold')
    ax2.set_ylabel('任務完成時間中位數（秒）', fontsize=10.5, fontweight='bold')
    ax2.set_title('(b) 保留測試組：任務完成時間', fontsize=11.2, fontweight='bold', color=BLUE_D, pad=10)
    ax2.set_ylim(0, 54); ax2.legend(loc='lower right', fontsize=9.2)
    clean_ax(ax2, 'y')

    plt.tight_layout(pad=0.6)
    fig.savefig(os.path.join(OUT, 'fig_closedloop.png'), facecolor='white')
    plt.close(fig)


def fig_manual_cmp():
    """Slide 22: Crowded 6-object scene paired comparison vs fair manual mode-switch baseline."""
    fig, axes = plt.subplots(1, 3, figsize=(11.4, 3.85))
    specs = [
        ('碰撞試驗比例（%）', [0.0, 33.5], '零碰撞', 42, '{:.1f}%', [TEAL, RED]),
        ('模式切換時間佔比（%）', [1.1, 9.9], '負擔降 9.0×', 13, '{:.1f}%', [BLUE, GREY_L]),
        ('平均任務時間（秒）', [40.8, 46.5], '快 5.7 s (12 試驗檢定力 90%)', 63, '{:.1f} s', [BLUE, GREY_L]),
    ]
    for ax, (title, vals, badge, ymax, fmt, cols) in zip(axes, specs):
        bars = ax.bar(['意圖鎖定雙模式\n（本方法）', '傳統手動切換\n（對照組）'], vals, width=0.48, color=cols, zorder=3)
        for b, v in zip(bars, vals):
            ax.text(b.get_x() + b.get_width()/2, v + ymax * 0.025, fmt.format(v),
                    ha='center', va='bottom', fontsize=11.0, fontweight='bold', color=DARK)
        ax.text(0.5, 0.87, badge, transform=ax.transAxes, ha='center', va='center',
                fontsize=9.4, fontweight='bold', color=BLUE_D,
                bbox=dict(boxstyle='round,pad=0.25', fc=BLUE_BG, ec=BLUE, lw=1.0))
        ax.set_title(title, fontsize=10.8, fontweight='bold', color=BLUE_D, pad=8)
        ax.set_ylim(0, ymax)
        clean_ax(ax, 'y')

    plt.tight_layout(pad=0.6)
    fig.savefig(os.path.join(OUT, 'fig_manual_cmp.png'), facecolor='white')
    plt.close(fig)


def fig_s9_s7():
    """Slide 20: 9 gestures -> 7 core gestures + activity gate (>95% false-trigger drop)."""
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11.4, 4.25))
    x = np.arange(2); w = 0.34
    lbl = ['早期配戴 1', '早期配戴 2']

    b1 = ax1.bar(x - w/2, [71.2, 61.3], w, label='原 9 手勢（無活動度門檻）', color='#BFBFBF', zorder=3)
    b2 = ax1.bar(x + w/2, [94.4, 88.9], w, label='核心 7 手勢＋活動度門檻', color=BLUE, zorder=3)
    ax1.axhline(80.0, color=TEAL, ls='--', lw=1.3, label='目標門檻 (80%)')
    for bars in [b1, b2]:
        for b in bars:
            h = b.get_height()
            ax1.text(b.get_x() + b.get_width()/2, h + 1.2, f'{h:.1f}%', ha='center', va='bottom', fontsize=10.0, fontweight='bold')
    ax1.set_xticks(x); ax1.set_xticklabels(lbl, fontsize=10.5, fontweight='bold')
    ax1.set_ylabel('指令正確率（%）', fontsize=10.5, fontweight='bold')
    ax1.set_title('(a) 收斂為 7 手勢後正確率大幅提升', fontsize=11.2, fontweight='bold', color=BLUE_D, pad=10)
    ax1.set_ylim(0, 112); ax1.legend(loc='lower right', fontsize=8.8)
    clean_ax(ax1, 'y')

    c1 = ax2.bar(x - w/2, [34.7, 39.7], w, label='原 9 手勢（無活動度門檻）', color=RED, zorder=3)
    c2 = ax2.bar(x + w/2, [0.63, 1.71], w, label='核心 7 手勢＋活動度門檻', color=TEAL, zorder=3)
    ax2.axhline(2.0, color=BLUE_D, ls='--', lw=1.3, label='目標門檻 (<= 2.0 次/分)')
    for bars in [c1, c2]:
        for b in bars:
            h = b.get_height()
            ax2.text(b.get_x() + b.get_width()/2, h + 0.8, f'{h:.2f}' if h < 5 else f'{h:.1f}',
                     ha='center', va='bottom', fontsize=10.0, fontweight='bold')
    ax2.set_xticks(x); ax2.set_xticklabels(lbl, fontsize=10.5, fontweight='bold')
    ax2.set_ylabel('休息誤觸發率（次/分）', fontsize=10.5, fontweight='bold')
    ax2.set_title('(b) 休息時誤觸發降低 > 95%', fontsize=11.2, fontweight='bold', color=BLUE_D, pad=10)
    ax2.set_ylim(0, 48); ax2.legend(loc='upper left', fontsize=8.8)
    clean_ax(ax2, 'y')

    plt.tight_layout(pad=0.6)
    fig.savefig(os.path.join(OUT, 'fig_s9_s7.png'), facecolor='white')
    plt.close(fig)


if __name__ == '__main__':
    for fn_ in [fig_arch, fig_mcu_resources, fig_grabmyo_r20, fig_grabmyo_hindsight,
                fig_s9_s7, fig_s7_1202, fig_closedloop, fig_manual_cmp]:
        fn_()
        print('OK:', fn_.__name__)
