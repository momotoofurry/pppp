#!/usr/bin/env python3
"""Build 26-slide English NYCU BMA Lab research progress deck using the exact NYCU BMA Lab Slide Master.
- Strips empty layout placeholders on every slide so "Click to add title" NEVER appears in Edit Mode!
- Clean white academic styling matching the original NYCU BMA Lab deck
- All 2026-12-02 results, native 4-channel MCU resources, 4-ch muscles + core 7 gestures, honest qualifiers
"""
import os
import sys

from PIL import Image
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.oxml.xmlchemy import OxmlElement
from pptx.util import Inches, Pt

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import omml as M  # noqa: E402
from omml import bar, cat, fn, frac, lim_low, par, sub, subsup, sum_, sup, t, w  # noqa: E402

BLUE = '2F5597'
BLUE_D = '1F3A68'
BLUE_BG = 'DEEBF7'
BLUE_SOFT = 'F2F6FC'
TEAL = '2B7A78'
RED = 'C0392B'
GREEN = '1E7E34'
BLACK = '000000'
DARK = '262626'
GREY = '404040'
MUTE = '7F7F7F'
LINE_C = 'D9D9D9'
WHITE = 'FFFFFF'

FONT = 'Times New Roman'


def rgb(hex_s):
    hex_s = hex_s.lstrip('#')
    return RGBColor(int(hex_s[0:2], 16), int(hex_s[2:4], 16), int(hex_s[4:6], 16))


def clear_slides(prs):
    sldIdLst = prs.slides._sldIdLst
    for sldId in list(sldIdLst):
        rId = sldId.rId
        prs.part.drop_rel(rId)
        sldIdLst.remove(sldId)


def strip_empty_placeholders(slide):
    """Remove all inherited layout placeholders (e.g. 'Click to add title') so Edit Mode is spotless."""
    for ph in list(slide.placeholders):
        el = ph._element
        el.getparent().remove(el)


def set_cell_border(cell, color=LINE_C, width='6350'):
    tcPr = cell._tc.get_or_add_tcPr()
    for edge in ('lnL', 'lnR', 'lnT', 'lnB'):
        old = tcPr.find(qn(f'a:{edge}'))
        if old is not None:
            tcPr.remove(old)
    for idx, edge in enumerate(('lnL', 'lnR', 'lnT', 'lnB')):
        ln = OxmlElement(f'a:{edge}')
        ln.set('w', width); ln.set('cap', 'flat'); ln.set('cmpd', 'sng'); ln.set('algn', 'ctr')
        sf = OxmlElement('a:solidFill')
        sc = OxmlElement('a:srgbClr'); sc.set('val', color)
        sf.append(sc); ln.append(sf)
        tcPr.insert(idx, ln)


def add_line(slide, x, y, wdt, color=LINE_C, pt=1.0):
    sh = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(x), Inches(y), Inches(wdt), Inches(pt / 72.0))
    sh.fill.solid(); sh.fill.fore_color.rgb = rgb(color)
    sh.line.fill.background()
    return sh


def add_box(slide, x, y, wdt, h, fill=BLUE_BG, line=None, lw=1.0):
    sh = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(x), Inches(y), Inches(wdt), Inches(h))
    if fill:
        sh.fill.solid(); sh.fill.fore_color.rgb = rgb(fill)
    else:
        sh.fill.background()
    if line:
        sh.line.color.rgb = rgb(line); sh.line.width = Pt(lw)
    else:
        sh.line.fill.background()
    return sh


def add_text(slide, x, y, wdt, h, txt, size=14.5, bold=False, color=BLACK,
             align=PP_ALIGN.LEFT, anchor=MSO_ANCHOR.TOP, line_sp=1.18):
    tb = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(wdt), Inches(h))
    tf = tb.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = anchor
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = Inches(0.02)
    lines = txt.split('\n') if isinstance(txt, str) else txt
    for i, ln in enumerate(lines):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = align; p.line_spacing = line_sp
        r = p.add_run(); r.text = ln
        r.font.name = FONT; r.font.size = Pt(size); r.font.bold = bold; r.font.color.rgb = rgb(color)
    return tb


def add_bullets(slide, x, y, wdt, h, items, size=13.5, color=DARK, sp_after=7, line_sp=1.22):
    tb = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(wdt), Inches(h))
    tf = tb.text_frame; tf.word_wrap = True
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = Inches(0.02)
    for i, it in enumerate(items):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.space_after = Pt(sp_after); p.line_spacing = line_sp
        r0 = p.add_run(); r0.text = '•  '
        r0.font.name = FONT; r0.font.size = Pt(size); r0.font.bold = True; r0.font.color.rgb = rgb(BLUE)
        if isinstance(it, tuple):
            r1 = p.add_run(); r1.text = it[0]
            r1.font.name = FONT; r1.font.size = Pt(size); r1.font.bold = True; r1.font.color.rgb = rgb(BLACK)
            r2 = p.add_run(); r2.text = it[1]
            r2.font.name = FONT; r2.font.size = Pt(size); r2.font.color.rgb = rgb(color)
        else:
            r1 = p.add_run(); r1.text = it
            r1.font.name = FONT; r1.font.size = Pt(size); r1.font.color.rgb = rgb(color)
    return tb


def add_img_fit(slide, path, x, y, max_w, max_h):
    with Image.open(path) as im:
        iw, ih = im.size
    ratio = iw / ih
    wdt, h = max_w, max_w / ratio
    if h > max_h:
        h = max_h; wdt = max_h * ratio
    slide.shapes.add_picture(path, Inches(x + (max_w - wdt) / 2), Inches(y + (max_h - h) / 2),
                             width=Inches(wdt), height=Inches(h))


def add_table(slide, x, y, wdt, h, headers, rows, col_widths, font_size=11.5,
              highlight_last=False, center_cols=()):
    tb_sh = slide.shapes.add_table(len(rows) + 1, len(headers), Inches(x), Inches(y), Inches(wdt), Inches(h))
    tbl = tb_sh.table
    for j, cw in enumerate(col_widths):
        tbl.columns[j].width = Inches(cw)
    for j, htxt in enumerate(headers):
        c = tbl.cell(0, j); set_cell_border(c, color=BLUE)
        c.fill.solid(); c.fill.fore_color.rgb = rgb(BLUE)
        c.vertical_anchor = MSO_ANCHOR.MIDDLE
        c.margin_left = c.margin_right = Inches(0.08); c.margin_top = c.margin_bottom = Inches(0.05)
        p = c.text_frame.paragraphs[0]
        p.alignment = PP_ALIGN.CENTER if j in center_cols else PP_ALIGN.LEFT
        r = p.add_run(); r.text = htxt
        r.font.name = FONT; r.font.size = Pt(font_size); r.font.bold = True; r.font.color.rgb = rgb(WHITE)
    for i, row in enumerate(rows):
        is_last = highlight_last and (i == len(rows) - 1)
        bg = BLUE_BG if is_last else (WHITE if i % 2 == 0 else BLUE_SOFT)
        for j, val in enumerate(row):
            c = tbl.cell(i + 1, j); set_cell_border(c, color=LINE_C)
            c.fill.solid(); c.fill.fore_color.rgb = rgb(bg)
            c.vertical_anchor = MSO_ANCHOR.MIDDLE
            c.margin_left = c.margin_right = Inches(0.08); c.margin_top = c.margin_bottom = Inches(0.05)
            p = c.text_frame.paragraphs[0]
            p.alignment = PP_ALIGN.CENTER if j in center_cols else PP_ALIGN.LEFT
            p.line_spacing = 1.14
            r = p.add_run(); r.text = val
            r.font.name = FONT; r.font.size = Pt(font_size - 0.3)
            r.font.bold = is_last or (j == 0)
            col = BLUE_D if (is_last or val == '●') else (MUTE if val == '○' else DARK)
            if val in ('PASS', 'GO'):
                col = GREEN; r.font.bold = True
            r.font.color.rgb = rgb(col)
    return tbl


def add_lit_rows(slide, lead_q, items, takeaway):
    add_text(slide, 0.60, 1.44, 12.10, 0.40, lead_q, size=15.5, color=GREY)
    add_text(slide, 0.60, 1.98, 3.20, 0.34, 'Study', size=12.5, bold=True, color=MUTE)
    add_text(slide, 4.00, 1.98, 5.20, 0.34, 'Approach & Key Result', size=12.5, bold=True, color=MUTE)
    add_text(slide, 9.40, 1.98, 3.30, 0.34, 'Limitation', size=12.5, bold=True, color=MUTE)
    add_line(slide, 0.60, 2.36, 12.10, color=BLUE, pt=1.5)
    row_h = 1.05
    for idx, (ref, venue, method, lim) in enumerate(items):
        ry = 2.48 + idx * (row_h + 0.14)
        add_text(slide, 0.60, ry, 3.20, row_h, f'{ref}\n{venue}', size=13.2, bold=True, color=BLUE, line_sp=1.22)
        add_text(slide, 4.00, ry, 5.20, row_h, method, size=13.0, color=BLACK, line_sp=1.22)
        add_text(slide, 9.40, ry, 3.30, row_h, lim, size=13.0, color=GREY, line_sp=1.22)
        add_line(slide, 0.60, ry + row_h + 0.04, 12.10, color=LINE_C, pt=0.8)
    add_text(slide, 0.60, 6.20, 12.10, 0.50, takeaway, size=14.2, bold=True, color=BLUE)


class BMADeckEN:
    def __init__(self, template_pptx, figs_dir, orig_imgs_dir):
        self.prs = Presentation(template_pptx)
        clear_slides(self.prs)
        self.lay_content = self.prs.slide_layouts[1]
        self.lay_cover = self.prs.slide_layouts[2]
        self.figs = figs_dir
        self.orig = orig_imgs_dir
        self.n = 0

    def fig(self, name):
        return os.path.join(self.figs, name)

    def orig_img(self, name):
        return os.path.join(self.orig, name)

    def content_slide(self, title, section):
        s = self.prs.slides.add_slide(self.lay_content)
        strip_empty_placeholders(s)
        self.n += 1
        sz = 25.0 if len(title) <= 52 else 22.5
        add_text(s, 0.85, 0.34, 9.85, 0.72, title, size=sz, bold=True, color=BLACK, anchor=MSO_ANCHOR.MIDDLE)
        add_text(s, 0.60, 1.06, 9.50, 0.30, section, size=11.5, color=MUTE)
        add_text(s, 12.05, 6.94, 0.95, 0.40, str(self.n), size=14.0, color=BLUE, align=PP_ALIGN.RIGHT)
        return s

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
        self.s15_method_assist()
        self.s16_embedded_arch()
        self.s17_mcu_resources()
        self.s18_res_grabmyo_r20()
        self.s19_res_grabmyo_hindsight()
        self.s20_res_s9_to_s7()
        self.s21_res_redonning_summary()
        self.s22_res_new_fw_50d()
        self.s23_res_closed_loop()
        self.s24_res_manual_cmp()
        self.s25_discussion()
        self.s26_conclusion()

    def s01_cover(self):
        s = self.prs.slides.add_slide(self.lay_cover)
        strip_empty_placeholders(s)
        self.n += 1
        add_text(s, 0.70, 2.00, 11.93, 1.70,
                 'Per-Donning Self-Calibrating MCU sEMG Interface\nfor Shared-Autonomy Assistive Manipulation',
                 size=33, bold=True, color=BLACK, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE, line_sp=1.22)
        add_line(s, 0.70, 3.92, 11.93, color=BLUE, pt=1.8)
        add_text(s, 1.00, 4.18, 11.33, 2.40,
                 'Master Thesis Research Progress Report\n'
                 'STM32H753 · 4x4 Riemannian Tangent Space · Shrinkage LDA · Hindsight Task Labels · Kinova Gen3\n\n'
                 'National Yang Ming Chiao Tung University · BMA Lab · Lab Meeting 2026/12\n'
                 'Student: Kai-Wei Chang     Advisor: Bing-Shiang Yang, Ph.D.',
                 size=16.0, color=GREY, align=PP_ALIGN.CENTER, line_sp=1.45)

    def s02_motivation(self):
        s = self.content_slide('Motivation: sEMG-Controlled Assistive Robotic Arm', 'Motivation')
        steps = [
            ('Gesture Intent', 'e.g., Wrist Extension'),
            ('Muscle Activation', '4 Forearm Muscles'),
            ('Surface EMG', '4 Wireless Sensors'),
            ('MCU Decoder', 'Real-Time Inference'),
            ('Assistive Arm', 'Pick & Place'),
        ]
        for i, (h, b) in enumerate(steps):
            sx = 0.60 + i * 2.50
            add_box(s, sx, 1.85, 2.15, 1.48, fill=BLUE_BG, line=BLUE, lw=0.8)
            add_text(s, sx + 0.08, 2.02, 1.99, 0.45, h, size=15.0, bold=True, color=BLUE_D, align=PP_ALIGN.CENTER)
            add_text(s, sx + 0.08, 2.58, 1.99, 0.55, b, size=13.0, color=DARK, align=PP_ALIGN.CENTER)
            if i < 4:
                add_text(s, sx + 2.15, 2.34, 0.35, 0.45, '→', size=22, bold=True, color=BLUE, align=PP_ALIGN.CENTER)
        add_line(s, 0.60, 3.62, 12.10, color=LINE_C, pt=1.0)
        add_text(s, 0.60, 3.82, 12.10, 0.42, 'Why Decoding & Adaptation Must Run on an MCU (Not Laptop / Cloud)', size=16.5, bold=True, color=BLUE_D)
        cols = [
            ('Wearable Power & Form Factor', 'All-day battery operation (<0.5 W Cortex-M7 vs. 10–65 W Jetson/laptop); no bulky tether or cooling fan on a wearable armband.'),
            ('Deterministic Real-Time Safety', 'Guaranteed ms-level latency (5.95 ms E2E, <=0.02 ms jitter) without OS scheduling stalls or wireless/cloud dropouts.'),
            ('Privacy, Autonomy & Low Cost', 'Raw biosignals stay local on an off-the-shelf ~$10 MCU; plugs directly into prostheses or assistive arms and improves with use.'),
        ]
        for i, (ct, cb) in enumerate(cols):
            cx = 0.60 + i * 4.15
            add_text(s, cx, 4.38, 3.85, 0.40, ct, size=15.0, bold=True, color=BLUE)
            add_text(s, cx, 4.86, 3.85, 1.65, cb, size=13.2, color=DARK, line_sp=1.30)

    def s03_problem(self):
        s = self.content_slide('Problem: Accuracy Drops Sharply Across Re-Donnings', 'Motivation')
        add_text(s, 0.60, 1.58, 12.10, 1.10, '−11 to 12 pct pts', size=46, bold=True, color=BLUE)
        add_text(s, 0.60, 2.75, 12.10, 0.70,
                 'GrabMyo cross-day dataset (43 subjects, Days 8 & 29): reusing Day-1 model drops 10.8–11.9 pct pts below daily short calibration.',
                 size=15.5, color=GREY)
        add_line(s, 0.60, 3.68, 12.10, color=LINE_C, pt=1.0)
        add_text(s, 0.60, 3.98, 12.10, 0.45, 'Limitations of Conventional Daily Recalibration', size=17.5, bold=True, color=BLACK)
        add_bullets(s, 0.60, 4.58, 12.10, 1.95, [
            ('Interruptive Cued Training: ', 'Users must repeatedly perform cued gestures on every re-donning.'),
            ('Wasted Operational Data: ', 'Once calibrated, the decoder is frozen; rich sEMG signals generated during daily manipulation are discarded.'),
            ('Our Approach: ', 'Brief per-donning calibration + automatic on-MCU learning confirmed by physical task completion.'),
        ], size=15.0, sp_after=10)

    def s04_lit1_table(self):
        s = self.content_slide('Literature (I): Short Calibration & Cross-Day Accumulation', 'Literature Review')
        add_lit_rows(
            s, 'How can a decoder adapt to a new donning with minimal labeled data?',
            [
                ('Vidovic et al., 2016', 'IEEE TNSRE',
                 'Shrinkage adaptation of a trained LDA using <1 min new cued data; >92% over 5 days (75% unadapted).',
                 'Requires cued prompts every session; frozen afterward.'),
                ('Di Domenico et al., 2024', 'arXiv 2412.16271',
                 'Incremental RLSC with 28 s/day cued data across 6 donnings; fixed model drops >10% over days.',
                 'Still relies on cued labels; offline workstation.'),
                ('Jiang et al., 2026', 'J Neural Eng',
                 'Pretrained Random Forest + one-shot fine-tuning + pseudo-label self-calibration (78.9 MB -> 168 KB).',
                 'Offline PC execution; pseudo-label gain limited.'),
            ],
            'Gap: Short calibration and accumulation work, but labels still rely on cues or self-predictions and run offline on PC.'
        )

    def s05_lit1_figs(self):
        s = self.content_slide('Literature (I): Representative Prior Results', 'Literature Review')
        add_img_fit(s, self.orig_img('s05_img1.png'), 0.60, 1.50, 5.85, 2.75)
        add_text(s, 0.60, 4.32, 5.85, 0.34, 'Jiang et al., 2026, J Neural Eng, Fig. 4 (CC BY 4.0)', size=10.5, color=MUTE)
        add_text(s, 0.60, 4.68, 5.85, 1.05, 'Random Forest: cross-subject pretraining -> one-shot fine-tuning -> self-calibration via model pseudo-labels.', size=13.2, color=DARK, line_sp=1.25)

        add_img_fit(s, self.orig_img('s05_img2.png'), 6.85, 1.50, 5.85, 2.75)
        add_text(s, 6.85, 4.32, 5.85, 0.34, 'Di Domenico et al., 2024, arXiv 2412.16271, Fig. 7', size=10.5, color=MUTE)
        add_text(s, 6.85, 4.68, 5.85, 1.05, 'Blue: Day-1 batch model decays over days; Red: incremental updates with daily cued data maintain high accuracy.', size=13.2, color=DARK, line_sp=1.25)

        add_line(s, 0.60, 5.95, 12.10, color=LINE_C, pt=0.9)
        add_text(s, 0.60, 6.08, 12.10, 0.55,
                 'Implication: Cross-day accumulation is effective, but both rely on cues or pseudo-labels; we use independent task-confirmed labels.',
                 size=14.2, bold=True, color=BLUE)

    def s06_lit2_table(self):
        s = self.content_slide('Literature (II): Context-Derived Labels From Tasks', 'Literature Review')
        add_lit_rows(
            s, 'Can training labels be extracted directly from task execution without explicit cues?',
            [
                ('Campbell et al., 2024', 'J NeuroEng Rehabil (CIIL)',
                 'Cursor moving toward target = positive, away = relabeled; 66% path efficiency under 45 deg shift (vs. 12% UHC).',
                 'Virtual 2D cursor; target known at every window.'),
                ('Campbell et al., 2025', 'IEEE TNSRE (ZS-A)',
                 'Zero-shot adaptation from scratch using per-window game context; usable within ~200 s.',
                 'Single session; no electrode shift or re-donning.'),
                ('Gagne et al., 2025', 'arXiv 2505.06064',
                 'VR pick-and-place: candidate grasps near an object serve as soft labels; higher throughput, lower load.',
                 'VR environment; guesses goal on approach; no stats.'),
            ],
            'Gap: Task context provides useful labels, but prior work stays in virtual environments where the goal is known/guessed online.'
        )

    def s07_lit2_figs(self):
        s = self.content_slide('Literature (II): How Context Generates Labels', 'Literature Review')
        add_img_fit(s, self.orig_img('s07_img1.png'), 0.60, 1.50, 5.85, 2.75)
        add_text(s, 0.60, 4.32, 5.85, 0.34, 'Campbell et al., 2024, J NeuroEng Rehabil, Fig. 3 (CC BY 4.0)', size=10.5, color=MUTE)
        add_text(s, 0.60, 4.68, 5.85, 1.05, 'Virtual cursor step-by-step: toward target = positive (keep prediction); away = negative (relabel to correct direction).', size=13.2, color=DARK, line_sp=1.25)

        add_img_fit(s, self.orig_img('s07_img2.png'), 6.85, 1.45, 5.85, 2.80)
        add_text(s, 6.85, 4.32, 5.85, 0.34, 'Gagne et al., 2025, arXiv 2505.06064, Fig. 3', size=10.5, color=MUTE)
        add_text(s, 6.85, 4.68, 5.85, 1.05, 'VR tabletop transport: proximity to an object assigns plausible grasp types as soft labels during approach.', size=13.2, color=DARK, line_sp=1.25)

        add_line(s, 0.60, 5.95, 12.10, color=LINE_C, pt=0.9)
        add_text(s, 0.60, 6.08, 12.10, 0.55,
                 'Implication: A real robotic arm does not know the goal mid-motion; we confirm labels in hindsight only after successful placement.',
                 size=14.2, bold=True, color=BLUE)

    def s08_lit3_combined(self):
        s = self.content_slide('Literature (III): Physical Robots & On-MCU Learning', 'Literature Review')
        items = [
            ('Strazzulla 2017 (TNSRE); Yang 2026', 'Physical robotic hand / mobile robot; 12-day home use still relies on cued retraining whenever accuracy degrades.'),
            ('Cirelli et al., 2026 (Adv Intell Syst)', 'sEMG armband + wrist camera semi-autonomous prosthesis (n=10); vision overrides errors online, but the decoder stays frozen.'),
            ('Zanghieri et al., 2024 (IEEE TBCAS)', 'Incremental learning on GAP9 MCU (1.49 ms, 40.4 uJ/step); relies on cued labels and is not closed-loop with a robot.'),
        ]
        for idx, (ref, desc) in enumerate(items):
            ry = 1.55 + idx * 1.38
            add_text(s, 0.60, ry, 6.20, 0.36, ref, size=13.8, bold=True, color=BLUE)
            add_text(s, 0.60, ry + 0.38, 6.20, 0.85, desc, size=12.8, color=DARK, line_sp=1.24)
            add_line(s, 0.60, ry + 1.26, 6.20, color=LINE_C, pt=0.8)

        add_img_fit(s, self.orig_img('s09_img1.png'), 7.10, 1.50, 5.60, 3.80)
        add_text(s, 7.10, 5.36, 5.60, 0.48, 'Cirelli et al., 2026, Adv Intell Syst, Fig. 3 (CC BY)\nVision corrects grasps online but does not feed back to retrain sEMG.',
                 size=10.8, color=MUTE, line_sp=1.22)
        add_text(s, 0.60, 6.10, 12.10, 0.55,
                 'Gap: Physical systems either override errors without learning or require cues; on-MCU learning has not been closed-loop with a robot.',
                 size=14.2, bold=True, color=BLUE)

    def s09_gap_and_goal(self):
        s = self.content_slide('Research Gap & Thesis Objective', 'Research Gap')
        headers = ['Representative Work', 'Cross-Day / Short Cal.', 'Cue-Free Labels', 'Post-Task Confirmed', 'Physical Robot', 'On-MCU Update']
        rows = [
            ['Vidovic 2016; Di Domenico 2024', '●', '○', '○', '○', '○'],
            ['Jiang et al., 2026', '●', '● (pseudo)', '○', '○', '○'],
            ['Campbell 2024/25; Gagne 2025', '○', '● (virtual)', '○', '○', '○'],
            ['Strazzulla 2017; Cirelli 2026', '○', '○', '○', '●', '○'],
            ['Zanghieri et al., 2024', '●', '○', '○', '○', '●'],
            ['This Thesis (2026)', '●', '●', '●', '△ (sim->real)', '●'],
        ]
        add_table(s, 0.60, 1.50, 12.10, 3.55, headers, rows,
                  col_widths=[3.45, 1.75, 1.75, 1.85, 1.70, 1.60], font_size=11.5,
                  highlight_last=True, center_cols=(1, 2, 3, 4, 5))
        add_line(s, 0.60, 5.30, 12.10, color=LINE_C, pt=1.0)
        add_text(s, 0.60, 5.45, 12.10, 0.45,
                 'Objective: Use physical pick-and-place completion outcomes as reliable training labels for real-time on-MCU self-calibration.',
                 size=14.8, bold=True, color=BLUE_D)
        add_text(s, 0.60, 5.98, 12.10, 0.70,
                 'Four Pillars: (1) Cross-donning alignment & accumulation  (2) Hindsight task-confirmed labels  (3) Real-time STM32H753 learning  (4) Safe shared autonomy',
                 size=12.8, color=GREY)

    def s10_arch(self):
        s = self.content_slide('System Architecture: On-MCU Decoding & Hindsight Loop', 'Methods')
        add_img_fit(s, self.fig('fig_arch.png'), 0.60, 1.44, 12.10, 4.70)
        add_text(s, 0.60, 6.24, 12.10, 0.50,
                 'Feature extraction, classification, and model updates all run on STM32H753; PC only relays raw sEMG and executes shared-autonomy control.',
                 size=13.5, color=DARK)

    def s11_sensors_and_gestures(self):
        s = self.content_slide('4-Channel Forearm Setup & Core 7-Gesture Mapping', 'Methods')
        add_text(s, 0.60, 1.44, 12.10, 0.34,
                 'Sensing: 4-ch Delsys Trigno Avanti (2,000 Hz · 4th-order Butterworth 10–500 Hz · 200 ms window / 100 ms step)',
                 size=12.8, bold=True, color=BLUE_D)
        chs = [
            ('CH1 · EDC', 'Wrist Extension, Hand Open'),
            ('CH2 · FDS', 'Wrist Flexion, Fist'),
            ('CH3 · FCR / FPL', 'Radial Deviation (Left)'),
            ('CH4 · FCU', 'Ulnar Deviation (Right)'),
        ]
        for i, (ch_t, ch_b) in enumerate(chs):
            cx = 0.60 + i * 3.08
            add_box(s, cx, 1.84, 2.90, 0.78, fill=BLUE_SOFT, line=BLUE, lw=0.7)
            add_text(s, cx + 0.10, 1.90, 2.70, 0.32, ch_t, size=12.0, bold=True, color=BLUE_D)
            add_text(s, cx + 0.10, 2.24, 2.70, 0.30, ch_b, size=10.8, color=GREY)

        headers = ['Core Gesture (7 Classes)', 'Mode 1 (Planar Align)', 'Mode 2 (Locked Depth & Grasp)', 'Confirmation']
        rows = [
            ['1. Wrist Extension (WristExt)', 'Move Up', 'Approach Object / Insert Into Shelf', '5 windows (0.5 s)'],
            ['2. Wrist Flexion (WristFlex)', 'Move Down', 'Retract to Travel Plane', '5 windows (0.5 s)'],
            ['3. Radial Deviation (RadialDev)', 'Move Left', 'Ignored inside shelf; exit -> Mode 1', '5 windows (0.5 s)'],
            ['4. Ulnar Deviation (UlnarDev)', 'Move Right', 'Ignored inside shelf; exit -> Mode 1', '5 windows (0.5 s)'],
            ['5. Fist', 'Stop', 'Close Gripper (Grasp Locked Object)', '5 windows (0.5 s)'],
            ['6. Hand Open', 'Stop', 'Open Gripper (Place at Valid Spot)', '5 windows (0.5 s)'],
            ['7. Rest', 'Immediate Stop', 'Immediate Stop', '2 windows (0.2 s)'],
        ]
        add_table(s, 0.60, 2.78, 12.10, 3.88, headers, rows,
                  col_widths=[3.15, 2.05, 4.70, 2.20], font_size=11.0, center_cols=(1, 3))

    def s12_method_features(self):
        s = self.content_slide('Method (I): 4-Channel 50-D Features (Log + Riemann TS)', 'Methods')
        add_line(s, 0.60, 1.52, 5.80, color=BLUE, pt=2.5)
        add_text(s, 0.60, 1.65, 5.80, 0.40, '1. Log-Amplitude Time-Freq Features (10 x 4 = 40-D)', size=14.2, bold=True, color=BLUE_D)
        add_text(s, 0.60, 2.08, 5.80, 0.72,
                 '6 time-domain (RMS, MAV, WL, ZC, SSC, Skewness) + 4 freq-domain (MNF, MDF, PKF, VCF) per channel; log transform converts effort scaling into a shift:',
                 size=12.0, color=GREY, line_sp=1.22)
        M.eq_box(s, 0.60, 2.90, 5.80, 1.00, [
            ('eq', cat(sub(w('RMS'), w('ch')), w(' = '), t('F'), w(' · '), sub(t('g'), w('c,ch')),
                       w('   ⇒   '), fn('log', sub(w('RMS'), w('ch'))), w(' = '), fn('log', t('F')), w(' + '), fn('log', sub(t('g'), w('c,ch')))),
             'log RMS = log F + log g'),
        ], size=15.0, align='ctr', color=BLUE_D)
        add_bullets(s, 0.60, 4.10, 5.80, 2.40, [
            ('Distribution Evidence: ', 'Within-class skewness drops 0.56–0.67 -> 0.31–0.40; class SD ratio shrinks 11–34x -> 3–25x.'),
            ('Raw Activity Preserved: ', 'Sum of raw MAV is saved before log for the rest/motion activity gate.'),
            ('Detach Protection: ', 'isfinite() guard prevents NaN propagation on detached/zero channels.'),
        ], size=12.2, sp_after=7)

        add_line(s, 6.90, 1.52, 5.80, color=TEAL, pt=2.5)
        add_text(s, 6.90, 1.65, 5.80, 0.40, '2. Cross-Channel 4x4 Riemannian Tangent Space (+10-D)', size=14.2, bold=True, color=TEAL)
        add_text(s, 6.90, 2.08, 5.80, 0.72,
                 '4x4 channel covariance matrices lie on the SPD manifold; whitening by the session AIRM geometric mean maps them to a 10-D Euclidean tangent vector:',
                 size=12.0, color=GREY, line_sp=1.22)
        M.eq_box(s, 6.90, 2.90, 5.80, 1.00, [
            ('eq', cat(M.hat(t('C')), w(' = '), sup(bar(t('R')), w('−½')), w(' '), t('C'), w(' '), sup(bar(t('R')), w('−½')),
                       w(' ,    '), t('t'), w(' = '), fn('upper', par(fn('log', M.hat(t('C'))))), w(' ∈ '), sup(w('ℝ'), w('10'))),
             'C_hat = R_bar^(-1/2) C R_bar^(-1/2), t = upper(log C_hat)'),
        ], size=15.0, align='ctr', color=TEAL)
        add_bullets(s, 6.90, 4.10, 5.80, 2.40, [
            ('Shift & Impedance Invariance: ', 'Whitening aligns cross-muscle covariance across re-donnings.'),
            ('Pure C99 Double-Precision: ', '4x4 Jacobi eigendecomposition runs natively on MCU with zero external libraries.'),
            ('50-D Synergy: ', 'Log-40D (per-channel) + TS-10D (inter-channel) maximizes cross-day robustness.'),
        ], size=12.2, sp_after=7)

    def s13_method_lda_acc(self):
        s = self.content_slide('Method (II): Additive Sufficient Statistics & OAS Shrinkage LDA', 'Methods')
        M.eq_box(s, 0.60, 1.55, 12.10, 2.55, [
            ('txt', '1. Store only three additive statistics per donning d (constant memory independent of days):', True),
            ('eq', cat(sub(t('n'), t('c')), w(' = '), sum_(t('d'), '', subsup(t('n'), t('c'), w('(d)'))),
                       w(' ,     '), sub(t('s'), t('c')), w(' = '), sum_(t('d'), '', subsup(t('s'), t('c'), w('(d)'))),
                       w(' ,     '), t('G'), w(' = '), sum_(t('d'), '', sup(t('G'), w('(d)'))),
                       w(' ,     '), t('S'), w(' = '), frac(w('1'), t('N')), par(cat(t('G'), w(' − '), sum_(t('c'), '', frac(cat(sub(t('s'), t('c')), sup(sub(t('s'), t('c')), w('T'))), sub(t('n'), t('c'))))))),
             'n_c, s_c, G sum across donnings'),
            ('txt', '2. OAS Shrinkage (Chen et al., 2010) + Single Closed-Form Cholesky Solve:', True),
            ('eq', cat(t('C'), w(' = (1 − ρ)'), t('S'), w(' + ρμ'), t('I'),
                       w(' ,     '), sub(t('w'), t('c')), w(' = '), sup(t('C'), w('−1')), sub(t('m'), t('c')),
                       w(' ,     '), t('y'), w(' = '), lim_low('argmax', t('c'), par(cat(sup(t('x'), w('T')), sub(t('w'), t('c')), w(' + '), sub(t('b'), t('c')))))),
             'C = (1-rho)S + rho*mu*I, w_c = C^(-1) m_c'),
        ], size=14.2, align='l', color=BLUE_D)
        add_line(s, 0.60, 4.35, 12.10, color=LINE_C, pt=1.0)
        cols = [
            ('Exact Equivalence', 'Summing sufficient statistics yields the exact same weights as retraining on all historical raw data.'),
            ('No Backpropagation', 'A single Cholesky solve updates the classifier—no learning-rate tuning or catastrophic forgetting.'),
            ('Small-Sample Stability', 'OAS automatically increases shrinkage rho when per-class samples are scarce, keeping C well-conditioned.'),
        ]
        for i, (ct, cb) in enumerate(cols):
            cx = 0.60 + i * 4.15
            add_text(s, cx, 4.60, 3.85, 0.40, ct, size=15.5, bold=True, color=BLUE)
            add_text(s, cx, 5.08, 3.85, 1.35, cb, size=13.2, color=DARK, line_sp=1.30)

    def s14_method_hindsight(self):
        s = self.content_slide('Method (III): Hindsight Task Labels & 60 Hz Quality Gate', 'Methods')
        M.eq_box(s, 0.60, 1.55, 12.10, 2.20, [
            ('txt', 'Triggered only upon successful placement; backtracks up to 60 s (600 windows) and keeps high-certainty steps:', True),
            ('eq', cat(sub(t('y'), t('t')), w(' = '), sub(t('c'), w('cmd')), par(t('t')),
                       w('    if   '), sub(t('c'), w('cmd')), par(t('t')), w(' = '), sub(t('c'), w('pos')), par(t('t')),
                       w('   and   '), t('t'), w(' ∉ last 6 steps before switch')),
             'y_t = c_cmd(t) if c_cmd(t) == c_pos(t) and t not in last 6 steps'),
            ('txt', 'Confirmed windows update the same sufficient statistics (recovery segments returning to origin are discarded):', True),
            ('eq', cat(sub(t('s'), sub(t('y'), t('t'))), w(' ← '), sub(t('s'), sub(t('y'), t('t'))), w(' + '), sub(t('x'), t('t')),
                       w(' ,       '), t('G'), w(' ← '), t('G'), w(' + '), sub(t('x'), t('t')), sup(sub(t('x'), t('t')), w('T'))),
             's_y <- s_y + x_t ; G <- G + x_t x_t^T'),
        ], size=14.2, align='l', color=BLUE_D)
        add_line(s, 0.60, 4.02, 12.10, color=LINE_C, pt=1.0)
        add_bullets(s, 0.60, 4.28, 12.10, 2.30, [
            ('Independent of sEMG: ', 'True object and shelf targets come from physical placement outcomes, avoiding self-reinforcing pseudo-label errors.'),
            ('Low Label Noise: ', 'Discarding recovery segments and 6-step transition zones cuts label error from 13.5% down to 0.5–1.6%.'),
            ('60 Hz Powerline Quality Gate: ', 'Checks hum before calibration and filters contaminated windows online via absolute 60 Hz energy (1.9% false-flag rate on clean windows).'),
        ], size=13.8, sp_after=10)

    def s15_method_assist(self):
        s = self.content_slide('Method (IV): Dual-Mode Intent Lock & Real-Arm Safety Stack', 'Methods')
        add_line(s, 0.60, 1.52, 6.00, color=BLUE, pt=2.5)
        add_text(s, 0.60, 1.65, 6.00, 0.40, 'Recursive Intent Inference & Adaptive Lock', size=15.0, bold=True, color=BLUE_D)
        M.eq_box(s, 0.60, 2.12, 6.00, 1.85, [
            ('eq', cat(sub(t('s'), t('g')), w(' ← 0.9 '), sub(t('s'), t('g')), w(' + '),
                       fn('cos', par(cat(t('u'), w(', '), sub(t('P'), w('yz')), par(cat(sub(t('p'), t('g')), w(' − '), t('x'))))))),
             's_g <- 0.9 s_g + cos(u, P_yz(p_g - x))'),
            ('eq', cat(fn('P', par(t('g'))), w(' = '), frac(fn('exp', par(cat(w('3'), sub(t('s'), t('g'))))),
                                                            sum_(t('h'), '', fn('exp', par(cat(w('3'), sub(t('s'), t('h')))))))),
             'P(g) = exp(3 s_g) / sum exp(3 s_h)'),
        ], size=13.8, align='l', color=BLUE_D)
        add_bullets(s, 0.60, 4.18, 6.00, 2.40, [
            ('Dual-Mode Mapping: ', 'Mode 1 aligns in the vertical plane; locking switches to Mode 2 (depth + gripper) with automatic lateral alignment.'),
            ('Confidence-Adaptive Lock: ', 'Locks immediately when P(g) >= 0.8 on stop; otherwise requires a 1 s dwell to prevent wrong locks.'),
            ('Asymmetric Debounce: ', 'MCU requires k=5 windows to start motion but only k=2 windows to stop safely.'),
        ], size=12.4, sp_after=7)

        add_line(s, 6.95, 1.52, 5.75, color=TEAL, pt=2.5)
        add_text(s, 6.95, 1.65, 5.75, 0.40, 'Real-Robot Smoothness & Safety Layer', size=15.0, bold=True, color=TEAL)
        add_bullets(s, 6.95, 2.22, 5.75, 4.30, [
            ('SVD Selective Adaptive-Damped IK: ', 'Monitors minimum singular value to attenuate null-space velocity smoothly near singularities.'),
            ('50 Hz Cartesian Trapezoidal Smoother: ', 'Interpolates 10 Hz discrete sEMG commands into 50 Hz acceleration-limited trajectories (0.60 m/s² stop decel).'),
            ('Torque Contact-Stop & Empty-Grasp Check: ', 'Halts upon excessive joint torque and uses 2F-85 finger feedback to detect missed grasps.'),
            ('Disconnect Watchdog & Vision Topic: ', 'Fault-injection verified (immediate stop on link loss) with ROS 2 /assist_world/objects interface ready.'),
        ], size=12.6, sp_after=10)

    def s16_embedded_arch(self):
        s = self.content_slide('Embedded Design: STM32H753 Dual-Task RTOS Architecture', 'Embedded Implementation')
        add_text(s, 0.60, 1.46, 12.10, 0.38,
                 'STM32H753 (Arm Cortex-M7 · 480 MHz · FreeRTOS · 100% Static Allocation, No malloc)',
                 size=14.2, color=GREY)

        add_text(s, 0.60, 1.98, 12.10, 0.36, 'rx task (High Priority): Real-Time Inference Path (100 ms Step)', size=14.5, bold=True, color=BLUE)
        rx_steps = [
            ('UART 921600', '2 kHz Raw Samples\n+ CRC Check'),
            ('Bandpass Filter', '4th-Order Butter.\n10–500 Hz'),
            ('50-D Features', 'Log-40D + 4x4\nRiemann TS-10D'),
            ('Shrinkage LDA', 'Atomic Double-Buf\nx^T w_c + b_c'),
            ('Decision Gate', 'Activity Gate\nStart k=5 / Stop k=2'),
        ]
        for i, (h, b) in enumerate(rx_steps):
            sx = 0.60 + i * 2.48
            add_box(s, sx, 2.42, 2.20, 1.32, fill=BLUE_BG, line=BLUE, lw=0.8)
            add_text(s, sx + 0.06, 2.52, 2.08, 0.36, h, size=13.0, bold=True, color=BLUE_D, align=PP_ALIGN.CENTER)
            add_text(s, sx + 0.06, 2.94, 2.08, 0.70, b, size=11.2, color=DARK, align=PP_ALIGN.CENTER, line_sp=1.22)
            if i < 4:
                add_text(s, sx + 2.20, 2.84, 0.28, 0.40, '→', size=18, bold=True, color=BLUE, align=PP_ALIGN.CENTER)

        add_text(s, 0.60, 4.08, 12.10, 0.36, 'learn task (Low Priority): Non-Blocking Background Learning', size=14.5, bold=True, color=TEAL)
        ln_steps = [
            ('600-Win Ring', '60 s History Buffer\nSeqlock Protected'),
            ('Accumulate Stats', 'Update n_c, s_c, G\n& 4x4 Covariances'),
            ('AIRM + OAS Solve', 'Geometric Mean\n+ Cholesky Solve'),
            ('Atomic Publish', 'Write Shadow Slot\nSwap Active Index'),
        ]
        for i, (h, b) in enumerate(ln_steps):
            sx = 0.60 + i * 3.10
            add_box(s, sx, 4.52, 2.78, 1.32, fill='E6F4F3', line=TEAL, lw=0.8)
            add_text(s, sx + 0.08, 4.62, 2.62, 0.36, h, size=13.2, bold=True, color=TEAL, align=PP_ALIGN.CENTER)
            add_text(s, sx + 0.08, 5.04, 2.62, 0.70, b, size=11.5, color=DARK, align=PP_ALIGN.CENTER, line_sp=1.22)
            if i < 3:
                add_text(s, sx + 2.78, 4.94, 0.32, 0.40, '→', size=18, bold=True, color=TEAL, align=PP_ALIGN.CENTER)

        add_text(s, 0.60, 6.12, 12.10, 0.55,
                 'Concurrency Verification: Preemption-injection tests pass for both 80-D and 50-D builds (failed fit leaves active model untouched); under 96.74% learn-task CPU load, classification latency jitter is <= 0.02 ms.',
                 size=12.8, color=DARK)

    def s17_mcu_resources(self):
        s = self.content_slide('STM32H753 Native 4-Channel Resources & On-Board Timing', 'Embedded Implementation')
        add_img_fit(s, self.fig('fig_mcu_resources.png'), 0.55, 1.42, 12.20, 3.65)

        headers = ['Resource / Metric', 'STM32H753 Capacity / Ref.', '4-ch Base (40-D)', '4-ch Log + Riemann (50-D, On-Board)']
        rows = [
            ['Flash Footprint', '2,048 KB (2 MB)', '25.80 KB (1.26 %)', '34.05 KB (1.66 %)'],
            ['Static AXI RAM', '512 KB', '191.15 KB (37.33 %, 256 win)', '305.87 KB (59.74 %, 600 win)'],
            ['DTCMRAM / Stack', '128 KB / 2 KB per task', 'DTCM 1.50 KB (1.17 %)', 'DTCM 1.50 KB · peak stack 1,884 B'],
            ['Measured On-Board Timing', 'Compact MLP: 140.9 us / 1,053 ms', 'LDA 8-ch ref: 15.2 us / 9.2 ms', '50-D E2E 5.95 ms (P99 6.76 ms); 450-win fit 378.9 ms'],
        ]
        add_table(s, 0.55, 5.16, 12.20, 1.68, headers, rows,
                  col_widths=[2.55, 2.65, 2.85, 4.15], font_size=10.2)

    def s18_res_grabmyo_r20(self):
        s = self.content_slide('Result (I): 4x4 Riemann TS Reaches 91.4% Across 43 Subjects', 'Results')
        add_img_fit(s, self.fig('fig_grabmyo_r20.png'), 0.60, 1.42, 12.10, 4.65)
        add_text(s, 0.60, 6.18, 12.10, 0.55,
                 'GrabMyo (43 subjects, 4 ch, Days 8 & 29): Log-40D + TS-10D boosts zero-shot transfer by +15.05 pts (43/43 better) and cross-day accumulation to 91.41% (42/43 better than both Base and Log-40D).',
                 size=13.0, color=DARK)

    def s19_res_grabmyo_hindsight(self):
        s = self.content_slide('Result (II): Hindsight Task Labels Approach Oracle Bound', 'Results')
        add_img_fit(s, self.fig('fig_grabmyo_hindsight.png'), 0.60, 1.44, 12.10, 4.55)
        add_text(s, 0.60, 6.14, 12.10, 0.55,
                 '(a) Fixed Day-1 drops 11–12 pts; accumulation recovers +3–4 pts; hindsight labels add +4.1–5.5 pts. (b) Confirmed labels gain +5.03–5.30 pts (oracle +5.50), far above pseudo-label self-training (+0.52, CI crosses 0).',
                 size=12.8, color=DARK)

    def s20_res_s9_to_s7(self):
        s = self.content_slide('Result (III): Core 7 Gestures + Gate Cut False Triggers >95%', 'Results')
        add_img_fit(s, self.fig('fig_s9_s7.png'), 0.60, 1.44, 12.10, 4.50)
        add_text(s, 0.60, 6.10, 12.10, 0.60,
                 'Early 9-class set without activity gating yielded 34.7–39.7 false commands/min at rest; converging to 7 core gestures + 0.5x activity gate reduced rest false triggers to 0.63–1.71/min (Note: 9-class online vs. 7-class offline replay).',
                 size=12.6, color=DARK, line_sp=1.22)

    def s21_res_redonning_summary(self):
        s = self.content_slide('Result (IV): Same-Day Unframed Re-Donning Passes All Criteria', 'Results')
        add_text(s, 0.60, 1.44, 12.10, 0.48,
                 'Setup: Author (n=1), frozen board firmware; unframed removal & re-application by palpation 25 min apart (deviation from cross-day SOP; overnight study pending). 0 lost packets, 0 clips, 60 Hz 2.5–4.8%.',
                 size=12.4, color=GREY, line_sp=1.2)
        headers = ['Pre-Registered Criterion', 'Locked Threshold', 'Unframed 2-Donning Measured Result', 'Status']
        rows = [
            ['Frozen Board Online Task', 'Success >= 80% &\nRest False <= 2.0 /min',
             'Mean task success 97.6% (Donning 1: 96.4% / Donning 2: 98.8%)\nMean rest false rate 1.39 /min (1.11 / 1.67 /min)', 'GO'],
            ['Offline Accum. & Soft Labels', 'Positive gain on both',
             'Task soft labels +4.52 pts mean (Donning 1: +8.10 pts to 91.0%)\nCross-donning accumulation lifts Donning 2: 88.3% -> 91.0% (+2.70 pts)', 'PASS'],
            ['Log-Amplitude Transform', 'Both donnings > 0',
             'Mean 84.8% -> 89.8% (+5.0 pts; cross-donning fixed +4.3 pts to 91.0%)', 'PASS'],
            ['60 Hz Hum Quality Gate', 'Cal. warn OK &\nClean false-flag <= 5%',
             'Pre-calibration hum check 2/2 correct (1.33 / 1.54 uV)\n1.9% false flags across 15,256 clean windows', 'PASS'],
            ['4x4 Riemannian TS (50-D)', 'Beat Base & Log-40D',
             'Single-donning 91.51% (+6.11 vs. Base, +1.35 vs. Log)\nAccumulated 94.29% · Zero-shot cross-donning 93.02%', 'PASS'],
        ]
        add_table(s, 0.60, 2.04, 12.10, 4.42, headers, rows,
                  col_widths=[2.65, 2.25, 6.20, 1.00], font_size=11.0, center_cols=(3,))

    def s22_res_new_fw_50d(self):
        s = self.content_slide('Result (V): 50-D Firmware Verified 100% On-Board STM32H753', 'Results')
        add_img_fit(s, self.fig('fig_s7_1202.png'), 0.60, 1.42, 12.10, 4.50)
        add_text(s, 0.60, 6.08, 12.10, 0.65,
                 'PC replay: 100.000% C/Python match across 13,775 windows (98.15% probe acc., 0.94 rest/min). On-board STM32H753 2 kHz replay: 100.000% match (1,000/1,000 win, 57/57 cmds, 0 CRC/lost), E2E 5.95 ms (P99 6.76 ms), 450-win AIRM+OAS fit 378.88 ms.',
                 size=12.4, color=DARK, line_sp=1.22)

    def s23_res_closed_loop(self):
        s = self.content_slide('Result (VI): Closed-Loop Learning Cuts Wrong Steps by 12.63 pts', 'Results')
        add_img_fit(s, self.fig('fig_closedloop.png'), 0.60, 1.44, 12.10, 4.55)
        add_text(s, 0.60, 6.14, 12.10, 0.55,
                 'Real C firmware + recorded EMG in Gazebo closed-loop pick-and-place (hindsight label error 0.5–0.7%): weaker Donning 2 cuts wrong-direction steps from 19.6% to 6.9% (-6.5 s); strong Donning 1 stays stable without poisoning.',
                 size=12.8, color=DARK)

    def s24_res_manual_cmp(self):
        s = self.content_slide('Result (VII): Zero Collisions & 9x Lower Mode-Switch Burden', 'Results')
        add_img_fit(s, self.fig('fig_manual_cmp.png'), 0.60, 1.44, 12.10, 4.05)
        add_line(s, 0.60, 5.62, 12.10, color=LINE_C, pt=0.9)
        add_bullets(s, 0.60, 5.76, 12.10, 1.08, [
            ('400-Trial Real-Firmware Crowded Scene: ', '99.8% task success rate with 0.0% collision trials.'),
            ('200 Paired Trials vs. Fair Manual Mode-Switch (17.4% error): ', '100% vs. 96.5% success, 0.0% vs. 33.5% collisions, 1.1% vs. 9.9% mode-switch time (-5.7 s, 90% power at 12 trials).'),
        ], size=12.4, sp_after=4)

    def s25_discussion(self):
        s = self.content_slide('Discussion & Current Limitations', 'Discussion & Limitations')
        add_line(s, 0.60, 1.54, 5.80, color=BLUE, pt=2.5)
        add_text(s, 0.60, 1.68, 5.80, 0.42, 'Key Takeaways', size=16.5, bold=True, color=BLUE_D)
        add_bullets(s, 0.60, 2.25, 5.80, 4.30, [
            ('Label Independence Is Essential: ', 'Self-training pseudo-labels fail (+0.52 pts, CI crosses 0) because errors co-vary with the classifier; physical placement outcomes yield +5.30 pts.'),
            ('Geometric Priors Beat Model Depth: ', 'Log transform + 4x4 Riemannian tangent space (+10 dims) lifts 43-subject zero-shot accuracy by +15.05 pts while preserving closed-form MCU updates.'),
            ('System-Level Fault Tolerance: ', 'Intent-probability locking and damped control turn an ~83%-accurate decoder (17.4% error) into 99.8% task success and zero collisions.'),
        ], size=13.0, sp_after=11)

        add_line(s, 6.90, 1.54, 5.80, color=GREY, pt=2.5)
        add_text(s, 6.90, 1.68, 5.80, 0.42, 'Current Limitations', size=16.5, bold=True, color=GREY)
        add_bullets(s, 6.90, 2.25, 5.80, 4.30, [
            ('Single Subject & Same-Day Re-Donning: ', 'Unframed self-test is n=1 same-day (25 min gap); multi-day overnight and multi-participant trials await IRB approval.'),
            ('Stack Headroom & Calibration Scope: ', 'On-board peak stack reached 1,884 / 2,048 B during 4x4 AIRM fit (safe, zero overflow; will widen learn_task stack to 4 KB before real-arm runs).'),
            ('Simulation & Relay Scope: ', 'Closed-loop arm validation is currently in Gazebo (real Kinova next); raw sEMG is relayed via PC to STM32 UART.'),
        ], size=13.0, sp_after=11)

    def s26_conclusion(self):
        s = self.content_slide('Conclusion & Next Steps', 'Conclusion')
        concs = [
            ('1. Geometric Alignment Works', 'Log-40D + 4x4 Riemann TS reaches 91.41% cross-day on GrabMyo (43/43 zero-shot wins) and 94.29% accumulated on unframed re-donning.'),
            ('2. Hindsight Labels Work', '+5.30 pts on GrabMyo (near oracle +5.50); cuts closed-loop wrong-direction steps from 19.6% to 6.9% with only 0.5–0.7% label error.'),
            ('3. On-MCU Learning Is Proven', 'STM32H753 50-D firmware runs at 5.95 ms E2E (P99 6.76 ms), 378.9 ms full AIRM+OAS fit, 100.000% on-board match, 34.05 KB Flash & 305.87 KB RAM.'),
            ('4. Shared Autonomy Is Safe', '50-D crowded closed-loop achieves 100.0% success (800/800), 0% collisions, 9x lower mode-switch burden (1.1% vs. 9.9%); full safety stack verified.'),
        ]
        for idx, (ct, cb) in enumerate(concs):
            y = 1.48 + idx * 0.88
            add_text(s, 0.60, y, 3.65, 0.72, ct, size=13.5, bold=True, color=BLUE_D)
            add_text(s, 4.35, y, 8.35, 0.76, cb, size=12.6, color=DARK, line_sp=1.20)
            add_line(s, 0.60, y + 0.80, 12.10, color=LINE_C, pt=0.6)

        add_text(s, 0.60, 5.15, 12.10, 0.38, 'Immediate Roadmap', size=15.0, bold=True, color=BLUE)
        nexts = [
            ('Step 1 (Immediate)', 'Widen learn_task stack to 4 KB, integrate wrist RGB-D AprilTag -> /assist_world/objects, and run live STM32 + Gazebo rehearsal.'),
            ('Step 2 (Next)', 'Physical Kinova Gen3 closed-loop pick-and-place with live STM32H753 (target >=80% success, +2 pts hindsight label gain).'),
            ('Step 3 (Post-IRB)', 'Multi-participant overnight cross-day study with physical Kinova Gen3 and NASA-TLX workload evaluation.'),
        ]
        for i, (st, sb) in enumerate(nexts):
            sx = 0.60 + i * 4.15
            add_box(s, sx, 5.60, 3.85, 1.15, fill=BLUE_SOFT, line=BLUE, lw=0.7)
            add_text(s, sx + 0.12, 5.68, 3.60, 0.30, st, size=12.5, bold=True, color=BLUE_D)
            add_text(s, sx + 0.12, 6.00, 3.60, 0.68, sb, size=10.8, color=DARK, line_sp=1.18)


def main():
    template_pptx, figs_dir, orig_imgs_dir, out_pptx = sys.argv[1:5]
    d = BMADeckEN(template_pptx, figs_dir, orig_imgs_dir)
    d.build()
    os.makedirs(os.path.dirname(os.path.abspath(out_pptx)), exist_ok=True)
    d.prs.save(out_pptx)
    print(f'SAVED: {out_pptx} ({len(d.prs.slides)} slides)')


if __name__ == '__main__':
    main()
