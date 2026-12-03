#!/usr/bin/env python3
"""Build 25-slide Algorithm + STM32 On-Board Focused English NYCU BMA Lab deck (Times New Roman).
- Robotic arm section keeps ONLY the algorithmic part (Bayesian intent locking + closed-loop validation)
- Physical arm hardware/safety stack (SVD IK, 50 Hz smoother, torque stop, wrist RGB-D AprilTag) moved to Future Work
- Zero empty placeholders, all 2026-12-03 real STM32H753 measured timings, Traditional Chinese speaker notes included
"""
import os
import sys
from xml.sax.saxutils import escape
from lxml import etree

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bma_progress_en as B  # noqa: E402
from bma_progress_en import (BLUE, BLUE_BG, BLUE_D, BLUE_SOFT, DARK, GREY, LINE_C, MUTE, TEAL,
                             add_box, add_bullets, add_img_fit, add_line, add_table, add_text,
                             strip_empty_placeholders)
import omml as M  # noqa: E402
from omml import cat, fn, frac, par, sub, sum_, t, w  # noqa: E402

NS_SP = (
    '<p:sp xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
    'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
    '<p:nvSpPr><p:cNvPr id="3" name="Notes Placeholder 2"/>'
    '<p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr>'
    '<p:nvPr><p:ph type="body" idx="1"/></p:nvPr></p:nvSpPr>'
    '<p:spPr/><p:txBody><a:bodyPr/><a:lstStyle/>'
    '<a:p><a:r><a:rPr lang="zh-TW" sz="1200"><a:ea typeface="Microsoft JhengHei"/></a:rPr>'
    '<a:t>{txt}</a:t></a:r></a:p></p:txBody></p:sp>'
)


class AlgoMCUDeck(B.BMADeckEN):
    def build(self):
        self.s01_cover()
        self.s02_motivation()
        self.s03_problem()
        self.s04_lit1_table()
        self.s05_lit1_figs()
        self.s06_lit2_table()
        self.s07_lit2_figs()
        self.s08_lit3_combined()
        self.s09_gap_and_goal()
        self.s10_arch()
        self.s11_sensors_and_gestures()
        self.s12_method_features()
        self.s13_method_lda_acc()
        self.s14_method_hindsight()
        self.s15_method_assist_algo_only()
        self.s16_embedded_arch()
        self.s17_mcu_resources()
        self.s18_res_grabmyo_r20()
        self.s19_res_grabmyo_hindsight()
        self.s20_res_s9_to_s7()
        self.s21_res_redonning_summary()
        self.s22_res_new_fw_50d()
        self.s23_res_closed_loop_combined()
        self.s24_discussion_focused()
        self.s25_conclusion_future()

    def s15_method_assist_algo_only(self):
        s = self.content_slide('Method (IV): Dual-Mode Recursive Intent-Locking Algorithm', 'Methods')
        add_line(s, 0.60, 1.52, 6.00, color=BLUE, pt=2.5)
        add_text(s, 0.60, 1.65, 6.00, 0.40, 'Recursive Intent Probability Inference', size=15.5, bold=True, color=BLUE_D)
        M.eq_box(s, 0.60, 2.15, 6.00, 1.95, [
            ('eq', cat(sub(t('s'), t('g')), w(' ← 0.9 '), sub(t('s'), t('g')), w(' + '),
                       fn('cos', par(cat(t('u'), w(', '), sub(t('P'), w('yz')), par(cat(sub(t('p'), t('g')), w(' − '), t('x'))))))),
             's_g <- 0.9 s_g + cos(u, P_yz(p_g - x))'),
            ('eq', cat(fn('P', par(t('g'))), w(' = '), frac(fn('exp', par(cat(w('3'), sub(t('s'), t('g'))))),
                                                            sum_(t('h'), '', fn('exp', par(cat(w('3'), sub(t('s'), t('h')))))))),
             'P(g) = exp(3 s_g) / sum exp(3 s_h)'),
        ], size=14.2, align='l', color=BLUE_D)
        add_text(s, 0.60, 4.30, 6.00, 2.15,
                 'At each control step, the cosine alignment between the decoded wrist direction u and the projected vector toward each candidate goal g updates its recursive score s_g. Softmax normalization (beta = 3) yields the posterior intent probability P(g) without needing a learned policy.',
                 size=13.2, color=DARK, line_sp=1.34)

        add_line(s, 6.95, 1.52, 5.75, color=TEAL, pt=2.5)
        add_text(s, 6.95, 1.65, 5.75, 0.40, 'Confidence-Adaptive Dual-Mode Policy', size=15.5, bold=True, color=TEAL)
        add_bullets(s, 6.95, 2.22, 5.75, 4.25, [
            ('Low-Dimensional Mode Decomposition: ', 'Mode 1 steers in the vertical plane (4 wrist directions); locking switches to Mode 2 (depth + Fist/HandOpen gripper) with automatic lateral alignment.'),
            ('Confidence-Adaptive Locking: ', 'Stopping with P(g) >= 0.8 locks immediately (zero dwell overhead); uncertain stops require a 1 s dwell to prevent wrong-goal locks.'),
            ('Asymmetric Debounce Filter: ', 'MCU requires k = 5 consecutive windows to initiate motion but only k = 2 windows to stop immediately on Rest.'),
            ('Fault Tolerance for sEMG Decoding: ', 'Eliminates manual mode-switching gestures and absorbs ~17% per-step decoding errors without causing collisions.'),
        ], size=12.8, sp_after=10)

    def s23_res_closed_loop_combined(self):
        s = self.content_slide('Result (VI): Closed-Loop Algorithm Validation in Crowded Scene', 'Results')
        add_img_fit(s, self.fig('fig_closedloop.png'), 0.55, 1.40, 12.20, 3.72)

        headers = ['Closed-Loop Simulation Benchmark (6-Object Crowded Scene)', 'Baseline / Off', 'Ours (50-D / Intent-Lock)', 'Gain']
        rows = [
            ['50-D Real Firmware on 12/02 Unframed Data (800 trials, grip cmds)', '8-ch s7: 99.3% ok, 1.93 wrong locks', '50-D: 100.0% (800/800), 0.34 locks', 'Zero failures, 5.7x fewer locks'],
            ['Hindsight Range Labels on Held-Out Pool B (50-D, 12/02)', 'd1 14.0% / d2 10.9% wrong dir.', 'd1 10.9% / d2 10.2% wrong dir.', 'd1 -3.14 pts / d2 -0.66 pts'],
            ['Intent-Lock vs. Fair Manual Mode-Switch (200 paired, e = 17.4%)', 'Manual: 33.5% col., 9.9% switch time', 'Ours: 0.0% col., 1.1% switch time', '0% col., 9x lower switch burden'],
        ]
        add_table(s, 0.55, 5.22, 12.20, 1.62, headers, rows,
                  col_widths=[4.65, 2.75, 2.75, 2.05], font_size=10.1)

    def s24_discussion_focused(self):
        s = self.content_slide('Discussion & Current Limitations', 'Discussion & Limitations')
        add_line(s, 0.60, 1.54, 5.80, color=BLUE, pt=2.5)
        add_text(s, 0.60, 1.68, 5.80, 0.42, 'Algorithmic & Embedded Takeaways', size=16.5, bold=True, color=BLUE_D)
        add_bullets(s, 0.60, 2.25, 5.80, 4.30, [
            ('Label Independence Drives Adaptation: ', 'Pseudo-label self-training fails (+0.52 pts, CI crosses 0) because errors co-vary with the classifier; physical task-confirmed labels reach +5.30 pts.'),
            ('Geometric Priors Beat Model Depth: ', 'Log amplitude + 4x4 Riemannian tangent space (+10 dims) boosts 43-subject zero-shot by +15.05 pts while preserving closed-form MCU updates.'),
            ('Faster On-Board Despite Richer Features: ', 'Native 4-ch 50-D runs at 5.95 ms E2E on STM32H753—faster than 8-ch 80-D (6.70 ms)—with 100.000% bit-exact agreement.'),
        ], size=13.0, sp_after=11)

        add_line(s, 6.90, 1.54, 5.80, color=GREY, pt=2.5)
        add_text(s, 6.90, 1.68, 5.80, 0.42, 'Current Limitations', size=16.5, bold=True, color=GREY)
        add_bullets(s, 6.90, 2.25, 5.80, 4.30, [
            ('Single Subject & Same-Day Re-Donning: ', 'Unframed self-test is n=1 same-day (25 min gap); overnight cross-day and multi-participant trials await IRB approval.'),
            ('MCU Stack Margin: ', 'Peak stack reached 1,884 / 2,048 B during 4x4 AIRM fit (safe, zero overflow; widening learn_task stack to 4 KB is straightforward).'),
            ('Simulation-Only Arm Validation So Far: ', 'Closed-loop arm validation is currently in simulation with known object poses; physical Kinova Gen3 + vision integration is next.'),
        ], size=13.0, sp_after=11)

    def s25_conclusion_future(self):
        s = self.content_slide('Conclusion & Future Work (Physical Arm & Vision)', 'Conclusion & Future Work')
        concs = [
            ('1. 50-D Geometric Front-End', 'Log-40D + 4x4 Riemann TS reaches 91.41% cross-day on GrabMyo (43/43 zero-shot wins) and 94.29% accumulated on unframed re-donning.'),
            ('2. Hindsight Task Labels', '+5.30 pts on GrabMyo (near oracle +5.50); consistently reduces closed-loop wrong-direction steps without model poisoning.'),
            ('3. Proven On STM32H753', '100.000% on-board 2 kHz replay match (1,000/1,000 win, 57/57 cmds), 5.95 ms E2E (P99 6.76 ms), 378.9 ms fit, 34.05 KB Flash & 305.87 KB RAM.'),
            ('4. Closed-Loop Efficacy', '50-D real firmware reaches 100.0% success (800/800 crowded trials), 0% collisions, and 9x lower mode-switch burden vs. manual switching.'),
        ]
        for idx, (ct, cb) in enumerate(concs):
            y = 1.48 + idx * 0.86
            add_text(s, 0.60, y, 3.45, 0.70, ct, size=13.5, bold=True, color=BLUE_D)
            add_text(s, 4.15, y, 8.55, 0.74, cb, size=12.5, color=DARK, line_sp=1.18)
            add_line(s, 0.60, y + 0.78, 12.10, color=LINE_C, pt=0.6)

        add_text(s, 0.60, 5.04, 12.10, 0.36, 'Future Work: Physical Robotic Arm & Dynamic Perception', size=15.0, bold=True, color=BLUE)
        nexts = [
            ('1. Physical Kinova Gen3 Safety Stack', 'Deploy prepared SVD adaptive-damped IK, 50 Hz trapezoidal smoother, joint-torque contact-stop, 2F-85 empty-grasp check & watchdog on real arm.'),
            ('2. Wrist RGB-D Vision (Eye-in-Hand)', 'Integrate wrist camera AprilTag + depth -> /assist_world/objects (update in Mode 1, freeze on Mode 2 lock) for unfixed dynamic object placement.'),
            ('3. Multi-Subject Overnight Study', 'Widen MCU learn_task stack to 4 KB, then run IRB-approved overnight cross-day physical Kinova trials with NASA-TLX evaluation.'),
        ]
        for i, (st, sb) in enumerate(nexts):
            sx = 0.60 + i * 4.15
            add_box(s, sx, 5.48, 3.85, 1.28, fill=BLUE_SOFT, line=BLUE, lw=0.7)
            add_text(s, sx + 0.12, 5.56, 3.60, 0.30, st, size=12.0, bold=True, color=BLUE_D)
            add_text(s, sx + 0.12, 5.88, 3.60, 0.82, sb, size=10.5, color=DARK, line_sp=1.18)


def inject_notes(prs, notes_src):
    import add_zh_notes as N
    # Reuse slides 1..14, 16..22 from N.NOTES, customize 15, 23, 24, 25
    notes = list(N.NOTES[:14])
    notes.append(
        "第四個演算法核心是雙模式遞迴貝氏意圖鎖定。左邊公式根據肌電解碼出的移動方向與各候選目標向量夾角，遞迴累積分數並用 Softmax 算出意圖機率 P(g)。右邊是配套決策策略：模式 1 只控平面對準、鎖定後進模式 2 控深度與夾爪；停下時若 P(g) 大於等於 0.8 立刻鎖定，不確定時才停留 1 秒防誤鎖，並搭配 MCU 慢啟 5 窗、快停 2 窗濾波。至於實體機械臂的阻尼與力矩保護層，我們放在最後未來工作一併說明。"
    )
    notes.extend(N.NOTES[15:22])  # slides 16..22
    notes.append(
        "最後看演算法在 6 物體擁擠場景的閉迴路模擬驗證。圖中呈現保留測試組邊用邊學的效果，原本較弱的配戴錯向步數大幅下降 12.63 個百分點、快 6.5 秒。底下總表彙整三組關鍵結果：第一，今天用新版 50 維真韌體跑 12/02 不畫框錄音 800 次試驗達到 100.0% 零失敗、誤鎖比舊版少 5.7 倍；第二，開啟事後標籤後兩次配戴錯向步數分別再降 3.14 與 0.66 點；第三，與公平手動切換基線配對比較，碰撞率從 33.5% 降到 0.0%，模式切換時間負擔大降 9 倍（1.1% 對 9.9%）。"
    )
    notes.append(
        "總結三點演算法與嵌入式啟示：第一，標籤獨立於肌電才能真正自適應；第二，對數變換加 4x4 黎曼切空間只多 10 維就勝過盲目加深模型，且在 STM32H753 上實測反而比舊版 8 通道更快（5.95 毫秒）並維持 100% 逐位元一致。限制部分也誠實揭露：個人不畫框目前為單受試者同日重貼、背景學習任務 stack 峰值 1,884 bytes 建議調寬到 4 KB，以及機械臂驗證目前在模擬完成、實體上機列為下一階段。"
    )
    notes.append(
        "結論與未來工作。目前演算法與 STM32H753 實機驗證四大目標皆已達成。接下來把實體機械臂整合列為未來工作三步推進：第一，將已備妥的 SVD 自適應阻尼 IK、50 Hz 平滑器、力矩接觸即停與空抓偵測部署到實體 Kinova Gen3；第二，接入腕部 RGB-D 相機 AprilTag 視覺定位到 /assist_world/objects（模式 1 更新、鎖定進模式 2 凍結座標），擺脫固定擺位限制；第三，調寬 MCU stack 至 4 KB 後，待 IRB 通過進行多位受試者的跨夜真機實驗。以上報告完畢，謝謝老師與各位！"
    )
    assert len(notes) == len(prs.slides), f"{len(notes)} vs {len(prs.slides)}"
    for slide, note in zip(prs.slides, notes):
        ns = slide.notes_slide
        if ns.notes_text_frame is None:
            ns.shapes._spTree.append(etree.fromstring(NS_SP.format(txt=escape(note))))
        else:
            ns.notes_text_frame.text = note


def main():
    template_pptx, figs_dir, orig_imgs_dir, out_pptx = sys.argv[1:5]
    d = AlgoMCUDeck(template_pptx, figs_dir, orig_imgs_dir)
    d.build()
    inject_notes(d.prs, None)
    os.makedirs(os.path.dirname(os.path.abspath(out_pptx)), exist_ok=True)
    d.prs.save(out_pptx)
    print(f'SAVED: {out_pptx} ({len(d.prs.slides)} slides, placeholders={sum(len(s.placeholders) for s in d.prs.slides)})')


if __name__ == '__main__':
    main()
