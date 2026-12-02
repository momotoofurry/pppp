#!/usr/bin/env python3
"""Build 24-slide NYCU BMA Lab research progress deck (conference-grade, Traditional Chinese)
using the exact NYCU BMA Lab Slide Master from the user's original deck.
- Clean white academic styling (matching original #2F5597 / #DEEBF7 / #404040 / #7F7F7F)
- Full literature review with original paper figures + meaningful gap comparison table
- Dedicated MCU resource utilization & real-time benchmark slide
- Audience-facing language (no internal IDs like R16/R19/R20/T00_d1_S/git commit)
- Integrates all 2026-12-02 unframed re-donning & 4ch 50-D Riemannian firmware results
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

# Original NYCU BMA Lab clean palette
BLUE = '2F5597'
BLUE_D = '1F3A68'
BLUE_BG = 'DEEBF7'
BLUE_SOFT = 'F2F6FC'
TEAL = '2B7A78'
CORAL = 'C55A11'
RED = 'C0392B'
GREEN = '1E7E34'
BLACK = '000000'
DARK = '262626'
GREY = '404040'
MUTE = '7F7F7F'
LINE_C = 'D9D9D9'
WHITE = 'FFFFFF'

FONT = 'Microsoft JhengHei'


def rgb(hex_s):
    hex_s = hex_s.lstrip('#')
    return RGBColor(int(hex_s[0:2], 16), int(hex_s[2:4], 16), int(hex_s[4:6], 16))


def clear_slides(prs):
    sldIdLst = prs.slides._sldIdLst
    for sldId in list(sldIdLst):
        rId = sldId.rId
        prs.part.drop_rel(rId)
        sldIdLst.remove(sldId)


def set_cell_border(cell, color=LINE_C, width='6350'):
    tcPr = cell._tc.get_or_add_tcPr()
    for edge in ('lnL', 'lnR', 'lnT', 'lnB'):
        old = tcPr.find(qn(f'a:{edge}'))
        if old is not None:
            tcPr.remove(old)
    for idx, edge in enumerate(('lnL', 'lnR', 'lnT', 'lnB')):
        ln = OxmlElement(f'a:{edge}')
        ln.set('w', width)
        ln.set('cap', 'flat')
        ln.set('cmpd', 'sng')
        ln.set('algn', 'ctr')
        sf = OxmlElement('a:solidFill')
        sc = OxmlElement('a:srgbClr')
        sc.set('val', color)
        sf.append(sc)
        ln.append(sf)
        tcPr.insert(idx, ln)


def add_line(slide, x, y, wdt, color=LINE_C, pt=1.0):
    sh = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(x), Inches(y), Inches(wdt), Inches(pt / 72.0))
    sh.fill.solid()
    sh.fill.fore_color.rgb = rgb(color)
    sh.line.fill.background()
    return sh


def add_box(slide, x, y, wdt, h, fill=BLUE_BG, line=None, lw=1.0, radius=None):
    stype = MSO_SHAPE.ROUNDED_RECTANGLE if radius is not None else MSO_SHAPE.RECTANGLE
    sh = slide.shapes.add_shape(stype, Inches(x), Inches(y), Inches(wdt), Inches(h))
    if radius is not None:
        sh.adjustments[0] = radius
    if fill:
        sh.fill.solid()
        sh.fill.fore_color.rgb = rgb(fill)
    else:
        sh.fill.background()
    if line:
        sh.line.color.rgb = rgb(line)
        sh.line.width = Pt(lw)
    else:
        sh.line.fill.background()
    return sh


def add_text(slide, x, y, wdt, h, txt, size=15, bold=False, color=BLACK,
             align=PP_ALIGN.LEFT, anchor=MSO_ANCHOR.TOP, line_sp=1.2):
    tb = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(wdt), Inches(h))
    tf = tb.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = anchor
    tf.margin_left = Inches(0.02)
    tf.margin_right = Inches(0.02)
    tf.margin_top = Inches(0.02)
    tf.margin_bottom = Inches(0.02)
    lines = txt.split('\n') if isinstance(txt, str) else txt
    for i, ln in enumerate(lines):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = align
        p.line_spacing = line_sp
        r = p.add_run()
        r.text = ln
        r.font.name = FONT
        r.font.size = Pt(size)
        r.font.bold = bold
        r.font.color.rgb = rgb(color)
    return tb


def add_bullets(slide, x, y, wdt, h, items, size=14.5, color=DARK, sp_after=7, line_sp=1.24):
    tb = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(wdt), Inches(h))
    tf = tb.text_frame
    tf.word_wrap = True
    tf.margin_left = Inches(0.02)
    tf.margin_right = Inches(0.02)
    tf.margin_top = Inches(0.02)
    tf.margin_bottom = Inches(0.02)
    for i, it in enumerate(items):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.space_after = Pt(sp_after)
        p.line_spacing = line_sp
        r0 = p.add_run()
        r0.text = '•  '
        r0.font.name = FONT
        r0.font.size = Pt(size)
        r0.font.bold = True
        r0.font.color.rgb = rgb(BLUE)
        if isinstance(it, tuple):
            r1 = p.add_run()
            r1.text = it[0]
            r1.font.name = FONT
            r1.font.size = Pt(size)
            r1.font.bold = True
            r1.font.color.rgb = rgb(BLACK)
            r2 = p.add_run()
            r2.text = it[1]
            r2.font.name = FONT
            r2.font.size = Pt(size)
            r2.font.color.rgb = rgb(color)
        else:
            r1 = p.add_run()
            r1.text = it
            r1.font.name = FONT
            r1.font.size = Pt(size)
            r1.font.color.rgb = rgb(color)
    return tb


def add_img_fit(slide, path, x, y, max_w, max_h):
    with Image.open(path) as im:
        iw, ih = im.size
    ratio = iw / ih
    wdt, h = max_w, max_w / ratio
    if h > max_h:
        h = max_h
        wdt = max_h * ratio
    cx = x + (max_w - wdt) / 2
    cy = y + (max_h - h) / 2
    slide.shapes.add_picture(path, Inches(cx), Inches(cy), width=Inches(wdt), height=Inches(h))


def add_table(slide, x, y, wdt, h, headers, rows, col_widths, font_size=12.5,
              highlight_last=False, center_cols=()):
    tb_sh = slide.shapes.add_table(len(rows) + 1, len(headers), Inches(x), Inches(y), Inches(wdt), Inches(h))
    tbl = tb_sh.table
    for j, cw in enumerate(col_widths):
        tbl.columns[j].width = Inches(cw)
    for j, htxt in enumerate(headers):
        c = tbl.cell(0, j)
        set_cell_border(c, color=BLUE)
        c.fill.solid()
        c.fill.fore_color.rgb = rgb(BLUE)
        c.vertical_anchor = MSO_ANCHOR.MIDDLE
        c.margin_left = c.margin_right = Inches(0.08)
        c.margin_top = c.margin_bottom = Inches(0.05)
        p = c.text_frame.paragraphs[0]
        p.alignment = PP_ALIGN.CENTER if j in center_cols else PP_ALIGN.LEFT
        r = p.add_run()
        r.text = htxt
        r.font.name = FONT
        r.font.size = Pt(font_size)
        r.font.bold = True
        r.font.color.rgb = rgb(WHITE)
    for i, row in enumerate(rows):
        is_last = highlight_last and (i == len(rows) - 1)
        bg = BLUE_BG if is_last else (WHITE if i % 2 == 0 else BLUE_SOFT)
        for j, val in enumerate(row):
            c = tbl.cell(i + 1, j)
            set_cell_border(c, color=LINE_C)
            c.fill.solid()
            c.fill.fore_color.rgb = rgb(bg)
            c.vertical_anchor = MSO_ANCHOR.MIDDLE
            c.margin_left = c.margin_right = Inches(0.08)
            c.margin_top = c.margin_bottom = Inches(0.05)
            p = c.text_frame.paragraphs[0]
            p.alignment = PP_ALIGN.CENTER if j in center_cols else PP_ALIGN.LEFT
            p.line_spacing = 1.15
            r = p.add_run()
            r.text = val
            r.font.name = FONT
            r.font.size = Pt(font_size - 0.3)
            r.font.bold = is_last or (j == 0)
            col = BLUE_D if (is_last or val == '●') else (MUTE if val == '○' else DARK)
            if val in ('PASS', 'GO'):
                col = GREEN
                r.font.bold = True
            r.font.color.rgb = rgb(col)
    return tbl


def add_lit_rows(slide, lead_q, items, takeaway):
    """Exact clean horizontal-rule literature table matching the user's original slides 4, 6, 8."""
    add_text(slide, 0.60, 1.44, 12.10, 0.42, lead_q, size=16.5, color=GREY)
    add_text(slide, 0.60, 2.00, 3.30, 0.34, '研究', size=13, bold=True, color=MUTE)
    add_text(slide, 4.10, 2.00, 5.10, 0.34, '做法與結果', size=13, bold=True, color=MUTE)
    add_text(slide, 9.40, 2.00, 3.30, 0.34, '限制', size=13, bold=True, color=MUTE)
    add_line(slide, 0.60, 2.38, 12.10, color=BLUE, pt=1.5)

    n = len(items)
    row_h = 1.05 if n <= 3 else 0.90
    for idx, (ref, venue, method, lim) in enumerate(items):
        ry = 2.50 + idx * (row_h + 0.14)
        add_text(slide, 0.60, ry, 3.30, row_h, f'{ref}\n{venue}', size=14.0, bold=True, color=BLUE, line_sp=1.22)
        add_text(slide, 4.10, ry, 5.10, row_h, method, size=14.0, color=BLACK, line_sp=1.22)
        add_text(slide, 9.40, ry, 3.30, row_h, lim, size=14.0, color=GREY, line_sp=1.22)
        add_line(slide, 0.60, ry + row_h + 0.04, 12.10, color=LINE_C, pt=0.8)

    add_text(slide, 0.60, 6.20, 12.10, 0.48, takeaway, size=15.5, bold=True, color=BLUE)


class BMADeck:
    def __init__(self, template_pptx, figs_dir, orig_imgs_dir):
        self.prs = Presentation(template_pptx)
        clear_slides(self.prs)
        self.lay_content = self.prs.slide_layouts[1]  # CONTENT
        self.lay_cover = self.prs.slide_layouts[2]    # COVER
        self.figs = figs_dir
        self.orig = orig_imgs_dir
        self.n = 0

    def fig(self, name):
        return os.path.join(self.figs, name)

    def orig_img(self, name):
        return os.path.join(self.orig, name)

    def content_slide(self, title, section, notes=''):
        s = self.prs.slides.add_slide(self.lay_content)
        self.n += 1
        # Exact coordinates matching user's original NYCU BMA Lab CONTENT slides
        add_text(s, 0.85, 0.34, 9.85, 0.72, title, size=27.5, bold=True, color=BLACK, anchor=MSO_ANCHOR.MIDDLE)
        add_text(s, 0.60, 1.06, 9.50, 0.30, section, size=12.0, color=MUTE)
        add_text(s, 12.05, 6.94, 0.95, 0.40, str(self.n), size=14.0, color=BLUE, align=PP_ALIGN.RIGHT)
        if notes:
            s.notes_slide.notes_text_frame.text = notes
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

    # ------------------------------------------------------------------
    def s01_cover(self):
        s = self.prs.slides.add_slide(self.lay_cover)
        self.n += 1
        add_text(s, 0.70, 2.05, 11.93, 1.65,
                 '每次配戴自我校正的 MCU 肌電介面\n與共享自主輔助機械臂',
                 size=36, bold=True, color=BLACK, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE, line_sp=1.22)
        add_line(s, 0.70, 3.92, 11.93, color=BLUE, pt=1.8)
        add_text(s, 1.20, 4.18, 10.93, 2.40,
                 '碩士論文研究進度報告\n'
                 'STM32H753 · 4×4 黎曼切空間 · 收縮 LDA · 事後任務確認標籤 · Kinova Gen3\n\n'
                 'National Yang Ming Chiao Tung University · BMA Lab · Lab Meeting 2026/12\n'
                 'Student：Kai-Wei Chang　　Director：Bing-Shiang Yang, Ph.D.',
                 size=17.5, color=GREY, align=PP_ALIGN.CENTER, line_sp=1.45)

    def s02_motivation(self):
        s = self.content_slide('研究動機：肌電控制的輔助機械臂', '研究動機')
        steps = [
            ('手勢意圖', '例如手腕往上'),
            ('肌肉收縮', '前臂四肌群'),
            ('表面肌電', '4 顆無線電極'),
            ('MCU 解碼器', '即時判斷手勢'),
            ('輔助機械臂', '拿取與放置'),
        ]
        for i, (h, b) in enumerate(steps):
            sx = 0.60 + i * 2.50
            add_box(s, sx, 1.85, 2.15, 1.48, fill=BLUE_BG, line=BLUE, lw=0.8)
            add_text(s, sx + 0.10, 2.02, 1.95, 0.45, h, size=17.5, bold=True, color=BLUE_D, align=PP_ALIGN.CENTER)
            add_text(s, sx + 0.10, 2.58, 1.95, 0.55, b, size=14.5, color=DARK, align=PP_ALIGN.CENTER)
            if i < 4:
                add_text(s, sx + 2.15, 2.34, 0.35, 0.45, '→', size=22, bold=True, color=BLUE, align=PP_ALIGN.CENTER)

        add_line(s, 0.60, 3.78, 12.10, color=LINE_C, pt=1.0)
        add_text(s, 0.60, 4.02, 12.10, 0.45, '每天實際使用的三項條件', size=18.5, bold=True, color=BLUE_D)
        cols = [
            ('穿戴式即時', '運算放在微控制器（MCU）上，不依賴電腦與 GPU 訓練。'),
            ('戴上就能用', '不能每天花長時間重訓，須抵抗重新配戴與電極偏移。'),
            ('越用越準', '在使用機械臂的過程中自動適應，而不是校正後永遠固定。'),
        ]
        for i, (ct, cb) in enumerate(cols):
            cx = 0.60 + i * 4.15
            add_text(s, cx, 4.65, 3.85, 0.42, ct, size=17.5, bold=True, color=BLUE)
            add_text(s, cx, 5.15, 3.85, 1.20, cb, size=15.0, color=DARK, line_sp=1.35)

    def s03_problem(self):
        s = self.content_slide('問題：每次重新配戴，準確率就大幅下降', '研究動機')
        add_text(s, 0.60, 1.60, 12.10, 1.15, '−11 ～ 12 %', size=52, bold=True, color=BLUE)
        add_text(s, 0.60, 2.82, 12.10, 0.72,
                 'GrabMyo 公開跨日資料（43 人，第 8、29 天）：直接沿用第 1 天的模型，比每天短校正低 10.8–11.9 個百分點。',
                 size=17.0, color=GREY)
        add_line(s, 0.60, 3.78, 12.10, color=LINE_C, pt=1.0)
        add_text(s, 0.60, 4.08, 12.10, 0.48, '一般做法的兩大痛點', size=18.5, bold=True, color=BLACK)
        add_bullets(s, 0.60, 4.70, 12.10, 1.80, [
            ('每日重訓耗時：', '每次重新配戴都得照螢幕提示逐一做手勢校正，打斷日常使用。'),
            ('使用資料被浪費：', '校正完成後模型即固定不變，日常操控機械臂產生的大量訊號完全未被利用。'),
        ], size=16.5, sp_after=12)

    def s04_lit1_table(self):
        s = self.content_slide('文獻回顧（一）：短時間校正與跨天累積', '文獻回顧')
        add_lit_rows(
            s, '怎麼用最少的資料讓模型適應新的一次配戴？',
            [
                ('Vidovic et al., 2016', 'IEEE TNSRE',
                 '已訓練的 LDA 用 < 1 分鐘新資料做 shrinkage 調整；5 天維持 > 92%（不調整掉至 75%）。',
                 '每次仍須照提示校正；校正完模型固定。'),
                ('Di Domenico et al., 2024', 'arXiv 2412.16271',
                 '每天 28 秒提示資料做增量 RLSC，連續 6 次配戴維持穩定；固定模型幾天後掉 > 10%。',
                 '仍仰賴提示標籤；離線工作站運算。'),
                ('Jiang et al., 2026', 'J Neural Eng',
                 '隨機森林預訓練＋one-shot 微調＋偽標籤自我校正；模型壓縮 78.9 MB → 168 KB。',
                 '離線電腦執行；模型自標（偽標籤）增益有限。'),
            ],
            '小結：短校正與跨天累積有效，但現有做法的標籤仍來自提示或模型自猜，且皆在電腦上離線完成。'
        )

    def s05_lit1_figs(self):
        s = self.content_slide('文獻回顧（一）：代表性結果', '文獻回顧')
        add_img_fit(s, self.orig_img('s05_img1.png'), 0.60, 1.50, 5.85, 2.75)
        add_text(s, 0.60, 4.32, 5.85, 0.34, 'Jiang et al., 2026, J Neural Eng, Fig. 4（CC BY 4.0）', size=11.0, color=MUTE)
        add_text(s, 0.60, 4.68, 5.85, 1.05, '隨機森林：他人資料預訓練 → one-shot 微調 → 以模型自身預測（偽標籤）做自我校正。', size=14.5, color=DARK, line_sp=1.28)

        add_img_fit(s, self.orig_img('s05_img2.png'), 6.85, 1.50, 5.85, 2.75)
        add_text(s, 6.85, 4.32, 5.85, 0.34, 'Di Domenico et al., 2024, arXiv 2412.16271, Fig. 7', size=11.0, color=MUTE)
        add_text(s, 6.85, 4.68, 5.85, 1.05, '藍：只用第 1 天模型逐天衰退；紅：每日加入提示資料之增量模型維持高準確率。', size=14.5, color=DARK, line_sp=1.28)

        add_line(s, 0.60, 5.95, 12.10, color=LINE_C, pt=0.9)
        add_text(s, 0.60, 6.08, 12.10, 0.55,
                 '對本研究的意義：跨天累積確實有效，但兩者皆依賴提示或偽標籤；本研究改用「任務完成後確認」的獨立標籤。',
                 size=15.5, bold=True, color=BLUE)

    def s06_lit2_table(self):
        s = self.content_slide('文獻回顧（二）：用任務情境產生標籤', '文獻回顧')
        add_lit_rows(
            s, '能不能不照提示，直接從任務使用過程本身取得標籤？',
            [
                ('Campbell et al., 2024', 'J NeuroEng Rehabil (CIIL)',
                 '游標朝目標移動＝預測正確、遠離＝改為正確方向；電極轉 45° 後 path efficiency 達 66%（高信心法 12%）。',
                 '虛擬 2D 游標環境；每個視窗皆已知完美目標。'),
                ('Campbell et al., 2025', 'IEEE TNSRE (ZS-A)',
                 '從零開始，於遊戲中利用逐視窗情境產生標籤，約 200 秒可達可用水準。',
                 '單次 session，未測試重新配戴或電極位移。'),
                ('Gagné et al., 2025', 'arXiv 2505.06064',
                 'VR 搬運任務：手靠近物體時以可能抓法當軟標籤；完成件數較多、主觀負荷較低。',
                 'VR 虛擬環境；靠近即猜測目標，缺乏統計檢定。'),
            ],
            '小結：任務情境確實能提供標籤，但現有研究皆在虛擬環境，且仰賴每一瞬間都知道（或猜測）目標。'
        )

    def s07_lit2_figs(self):
        s = self.content_slide('文獻回顧（二）：任務情境怎麼產生標籤', '文獻回顧')
        add_img_fit(s, self.orig_img('s07_img1.png'), 0.60, 1.50, 5.85, 2.75)
        add_text(s, 0.60, 4.32, 5.85, 0.34, 'Campbell et al., 2024, J NeuroEng Rehabil, Fig. 3（CC BY 4.0）', size=11.0, color=MUTE)
        add_text(s, 0.60, 4.68, 5.85, 1.05, '虛擬游標每一步：朝目標為正樣本（沿用預測），遠離目標則改為正確方向（負樣本修正）。', size=14.5, color=DARK, line_sp=1.28)

        add_img_fit(s, self.orig_img('s07_img2.png'), 6.85, 1.45, 5.85, 2.80)
        add_text(s, 6.85, 4.32, 5.85, 0.34, 'Gagné et al., 2025, arXiv 2505.06064, Fig. 3', size=11.0, color=MUTE)
        add_text(s, 6.85, 4.68, 5.85, 1.05, 'VR 桌面搬運任務：手部接近物體當下即以候選抓法作為軟標籤更新解碼器。', size=14.5, color=DARK, line_sp=1.28)

        add_line(s, 0.60, 5.95, 12.10, color=LINE_C, pt=0.9)
        add_text(s, 0.60, 6.08, 12.10, 0.55,
                 '對本研究的意義：真實機械臂在移動中途並不知道目標；本研究改為「任務成功放下後」再回溯確認標籤。',
                 size=15.5, bold=True, color=BLUE)

    def s08_lit3_combined(self):
        s = self.content_slide('文獻回顧（三）：實體機器人與微控制器上學習', '文獻回顧')
        # Left: compact structured literature summary
        items = [
            ('Strazzulla 2017 (TNSRE)；Yang 2026', '實體機器人手／行動機器人，居家 12 天覺得不準時仍須照提示重新訓練。'),
            ('Cirelli et al., 2026 (Adv Intell Syst)', 'EMG 臂環＋腕部相機半自主義肢（10 人）；相機當下蓋掉誤判以降低時間與負荷，但解碼器固定不學。'),
            ('Zanghieri et al., 2024 (IEEE TBCAS)', 'GAP9 微控制器上增量學習（每步 1.49 ms、40.4 µJ）；但仍依賴提示標籤且未接機器人。'),
        ]
        for idx, (ref, desc) in enumerate(items):
            ry = 1.55 + idx * 1.38
            add_text(s, 0.60, ry, 6.20, 0.36, ref, size=14.5, bold=True, color=BLUE)
            add_text(s, 0.60, ry + 0.38, 6.20, 0.85, desc, size=13.5, color=DARK, line_sp=1.24)
            add_line(s, 0.60, ry + 1.26, 6.20, color=LINE_C, pt=0.8)

        # Right: Cirelli 2026 figure
        add_img_fit(s, self.orig_img('s09_img1.png'), 7.10, 1.50, 5.60, 3.80)
        add_text(s, 7.10, 5.36, 5.60, 0.45, 'Cirelli et al., 2026, Adv Intell Syst, Fig. 3（CC BY）\n視覺輔助僅當下修正抓法，不回饋更新 EMG 解碼器。',
                 size=11.5, color=MUTE, line_sp=1.22)

        add_text(s, 0.60, 6.10, 12.10, 0.55,
                 '小結：實機系統多半「只當下修正不學習」，微控制器學習則未接上實體機器人與免提示任務標籤。',
                 size=15.5, bold=True, color=BLUE)

    def s09_gap_and_goal(self):
        s = self.content_slide('研究缺口與本論文目標', '研究缺口')
        # EVERY SINGLE ROW now has at least one filled ● showing its real contribution!
        headers = ['代表性研究', '跨天 / 短校正', '免提示標籤', '任務完成後確認', '實體機器人', 'MCU 線上更新']
        rows = [
            ['Vidovic 2016；Di Domenico 2024', '●', '○', '○', '○', '○'],
            ['Jiang et al., 2026', '●', '●（偽標籤）', '○', '○', '○'],
            ['Campbell 2024/25；Gagné 2025', '○', '●（虛擬情境）', '○', '○', '○'],
            ['Strazzulla 2017；Cirelli 2026', '○', '○', '○', '●', '○'],
            ['Zanghieri et al., 2024', '●', '○', '○', '○', '●'],
            ['本研究（2026）', '●', '●', '●', '△（模擬→實機）', '●'],
        ]
        add_table(s, 0.60, 1.50, 12.10, 3.55, headers, rows,
                  col_widths=[3.60, 1.55, 1.85, 1.75, 1.75, 1.60], font_size=12.5,
                  highlight_last=True, center_cols=(1, 2, 3, 4, 5))

        add_line(s, 0.60, 5.30, 12.10, color=LINE_C, pt=1.0)
        add_text(s, 0.60, 5.45, 12.10, 0.40,
                 '核心目標：以機械臂「任務成功放下」的結果作為可靠訓練標籤，在單顆 MCU 上實現每次配戴自我校正與持續精進。',
                 size=16.0, bold=True, color=BLUE_D)
        add_text(s, 0.60, 5.95, 12.10, 0.72,
                 '四大驗證主軸：① 跨配戴幾何對齊與累積　② 事後任務確認標籤　③ STM32H753 即時學習與資源可控　④ 安全共享自主控制',
                 size=14.0, color=GREY)

    def s10_arch(self):
        s = self.content_slide('系統架構：解碼與更新全在 MCU，任務完成閉迴路回饋', '系統與方法')
        add_img_fit(s, self.fig('fig_arch.png'), 0.60, 1.44, 12.10, 4.70)
        add_text(s, 0.60, 6.24, 12.10, 0.50,
                 '全部特徵提取、分類決策與模型更新均在 STM32H753 執行；PC 僅透傳原始肌電與執行機械臂共享自主控制，成功放下後回傳標籤區間。',
                 size=14.5, color=DARK)

    def s11_sensors_and_gestures(self):
        s = self.content_slide('感測配置與核心 7 手勢設計（4 通道前臂肌群）', '系統與方法')
        # Top compact 4-channel strip
        add_text(s, 0.60, 1.44, 12.10, 0.34,
                 '感測規格：4 通道 Delsys Trigno Avanti 無線表面肌電（2,000 Hz · 4 階 Butterworth 10–500 Hz · 200 ms 視窗 / 100 ms 步長）',
                 size=13.2, bold=True, color=BLUE_D)
        chs = [
            ('CH1 · EDC（伸指肌）', '手腕上抬、張手'),
            ('CH2 · FDS（指淺屈肌）', '手腕下壓、握拳'),
            ('CH3 · FCR/FPL（橈側）', '橈側偏移（往左）'),
            ('CH4 · FCU（尺側屈腕肌）', '尺側偏移（往右）'),
        ]
        for i, (ch_t, ch_b) in enumerate(chs):
            cx = 0.60 + i * 3.08
            add_box(s, cx, 1.84, 2.90, 0.78, fill=BLUE_SOFT, line=BLUE, lw=0.7)
            add_text(s, cx + 0.10, 1.90, 2.70, 0.32, ch_t, size=12.0, bold=True, color=BLUE_D)
            add_text(s, cx + 0.10, 2.24, 2.70, 0.30, ch_b, size=11.0, color=GREY)

        # Core 7-gesture table
        headers = ['核心手勢（共 7 類）', '模式 1（平面對準）', '模式 2（鎖定目標後深度取放）', '成立條件']
        rows = [
            ['1. 手腕上抬（WristExt）', '往上移動', '往前靠近物體／送入架位', '連續 5 窗 (0.5 s)'],
            ['2. 手腕下壓（WristFlex）', '往下移動', '往後退出至安全平面', '連續 5 窗 (0.5 s)'],
            ['3. 橈側偏移（RadialDev）', '往左移動', '架內忽略；退出即回模式 1', '連續 5 窗 (0.5 s)'],
            ['4. 尺側偏移（UlnarDev）', '往右移動', '架內忽略；退出即回模式 1', '連續 5 窗 (0.5 s)'],
            ['5. 握拳（Fist）', '停止', '於鎖定物體處「閉合夾爪抓取」', '連續 5 窗 (0.5 s)'],
            ['6. 張手（HandOpen）', '停止', '於合法空位「張開夾爪放下」', '連續 5 窗 (0.5 s)'],
            ['7. 放鬆（Rest）', '立即煞停', '立即煞停', '僅需 2 窗 (0.2 s)'],
        ]
        add_table(s, 0.60, 2.78, 12.10, 3.88, headers, rows,
                  col_widths=[2.85, 2.15, 4.75, 2.35], font_size=11.4, center_cols=(1, 3))

    def s12_method_features(self):
        s = self.content_slide('方法（一）：4 通道 50 維特徵（對數＋黎曼）', '系統與方法')
        # Left: Log amplitude (clean white + subtle blue top rule)
        add_line(s, 0.60, 1.52, 5.80, color=BLUE, pt=2.5)
        add_text(s, 0.60, 1.65, 5.80, 0.40, '1. 單通道 10 特徵 × 4 通道：對數振幅（40 維）', size=15.5, bold=True, color=BLUE_D)
        add_text(s, 0.60, 2.08, 5.80, 0.72,
                 '每通道萃取時域 6 種（RMS、MAV、WL、ZC、SSC、偏度）與頻域 4 種（MNF、MDF、PKF、VCF）；針對振幅特徵（RMS/MAV/WL）取對數消除出力倍數差異：',
                 size=12.6, color=GREY, line_sp=1.24)
        M.eq_box(s, 0.60, 2.90, 5.80, 1.00, [
            ('eq', cat(sub(w('RMS'), w('ch')), w(' = '), t('F'), w(' · '), sub(t('g'), w('c,ch')),
                       w('   ⇒   '), fn('log', sub(w('RMS'), w('ch'))), w(' = '), fn('log', t('F')), w(' + '), fn('log', sub(t('g'), w('c,ch')))),
             'log RMS = log F + log g'),
        ], size=15.8, align='ctr', color=BLUE_D)
        add_bullets(s, 0.60, 4.10, 5.80, 2.40, [
            ('分布收斂佐證：', '類內偏度 0.56–0.67 → 0.31–0.40；類別標準差倍數差距 11–34× → 3–25×。'),
            ('保留原始活動度：', '取對數前保存原始 MAV 總和供靜止／動作門檻使用，避免破壞閘門。'),
            ('感測異常防護：', '加入有限值檢查，電極脫落或全零視窗不產生 NaN 崩潰。'),
        ], size=13.0, sp_after=7)

        # Right: 4x4 Riemannian TS
        add_line(s, 6.90, 1.52, 5.80, color=TEAL, pt=2.5)
        add_text(s, 6.90, 1.65, 5.80, 0.40, '2. 跨肌群空間幾何：4×4 黎曼切空間（+10 維）', size=15.5, bold=True, color=TEAL)
        add_text(s, 6.90, 2.08, 5.80, 0.72,
                 '4 顆電極的 4×4 樣本協方差矩陣落在正定對稱流形上；以該次配戴之幾何平均對齊後投射至 10 維歐氏切空間：',
                 size=12.6, color=GREY, line_sp=1.24)
        M.eq_box(s, 6.90, 2.90, 5.80, 1.00, [
            ('eq', cat(M.hat(t('C')), w(' = '), sup(bar(t('R')), w('−½')), w(' '), t('C'), w(' '), sup(bar(t('R')), w('−½')),
                       w(' ,    '), t('t'), w(' = '), fn('upper', par(fn('log', M.hat(t('C'))))), w(' ∈ '), sup(w('ℝ'), w('10'))),
             'C_hat = R_bar^(-1/2) C R_bar^(-1/2), t = upper(log C_hat)'),
        ], size=15.8, align='ctr', color=TEAL)
        add_bullets(s, 6.90, 4.10, 5.80, 2.40, [
            ('對抗重貼偏移：', '白化對齊有效吸收電極旋轉、微位移與接觸阻抗變化。'),
            ('純 C99 雙精度實作：', '4×4 Jacobi 特徵分解即可完成，無需外部函式庫、可直接部署於 MCU。'),
            ('50 維互補融合：', '對數 40 維（單通道時頻）＋黎曼 10 維（跨通道協同）兼顧精準與輕量。'),
        ], size=13.0, sp_after=7)

    def s13_method_lda_acc(self):
        s = self.content_slide('方法（二）：可加充分統計量與 OAS 收縮 LDA', '系統與方法')
        M.eq_box(s, 0.60, 1.55, 12.10, 2.55, [
            ('txt', '1. 每次配戴 d 僅儲存三組累加量，跨配戴直接相加（記憶體固定，與天數無關）：', True),
            ('eq', cat(sub(t('n'), t('c')), w(' = '), sum_(t('d'), '', subsup(t('n'), t('c'), w('(d)'))),
                       w(' ,     '), sub(t('s'), t('c')), w(' = '), sum_(t('d'), '', subsup(t('s'), t('c'), w('(d)'))),
                       w(' ,     '), t('G'), w(' = '), sum_(t('d'), '', sup(t('G'), w('(d)'))),
                       w(' ,     '), t('S'), w(' = '), frac(w('1'), t('N')), par(cat(t('G'), w(' − '), sum_(t('c'), '', frac(cat(sub(t('s'), t('c')), sup(sub(t('s'), t('c')), w('T'))), sub(t('n'), t('c'))))))),
             'n_c, s_c, G sum across donnings'),
            ('txt', '2. OAS 收縮估計（Chen et al., 2010）＋ 單次 Cholesky 閉式重解：', True),
            ('eq', cat(t('C'), w(' = (1 − ρ)'), t('S'), w(' + ρμ'), t('I'),
                       w(' ,     '), sub(t('w'), t('c')), w(' = '), sup(t('C'), w('−1')), sub(t('m'), t('c')),
                       w(' ,     '), t('y'), w(' = '), lim_low('argmax', t('c'), par(cat(sup(t('x'), w('T')), sub(t('w'), t('c')), w(' + '), sub(t('b'), t('c')))))),
             'C = (1-rho)S + rho*mu*I, w_c = C^(-1) m_c'),
        ], size=15.0, align='l', color=BLUE_D)

        add_line(s, 0.60, 4.35, 12.10, color=LINE_C, pt=1.0)
        cols = [
            ('數學完全精確', '累加量重解出的權重，與「保留所有歷史原始資料重新訓練」完全等價，並非近似。'),
            ('免迭代、無反傳', '每次更新只需一次 Cholesky 分解，不需調整學習率、不會忘記舊配戴。'),
            ('小樣本自動穩定', '每類樣本極少時，OAS 收縮係數 ρ 自動加大，確保共變異數矩陣可逆不發散。'),
        ]
        for i, (ct, cb) in enumerate(cols):
            cx = 0.60 + i * 4.15
            add_text(s, cx, 4.60, 3.85, 0.40, ct, size=16.5, bold=True, color=BLUE)
            add_text(s, cx, 5.08, 3.85, 1.35, cb, size=14.0, color=DARK, line_sp=1.32)

    def s14_method_hindsight(self):
        s = self.content_slide('方法（三）：事後任務確認標籤與 60 Hz 品質閘門', '系統與方法')
        M.eq_box(s, 0.60, 1.55, 12.10, 2.20, [
            ('txt', '機械臂成功放下物體後，回溯該次取放之歷史視窗（最多 60 秒 / 600 視窗），僅保留高確定片段：', True),
            ('eq', cat(sub(t('y'), t('t')), w(' = '), sub(t('c'), w('cmd')), par(t('t')),
                       w('    若   '), sub(t('c'), w('cmd')), par(t('t')), w(' = '), sub(t('c'), w('pos')), par(t('t')),
                       w('   且   '), t('t'), w(' ∉ 指令切換前 6 步')),
             'y_t = c_cmd(t) if c_cmd(t) == c_pos(t) and t not in last 6 steps'),
            ('txt', '通過確認之視窗直接加入同一組充分統計量（放回原處之復原段整段丟棄）：', True),
            ('eq', cat(sub(t('s'), sub(t('y'), t('t'))), w(' ← '), sub(t('s'), sub(t('y'), t('t'))), w(' + '), sub(t('x'), t('t')),
                       w(' ,       '), t('G'), w(' ← '), t('G'), w(' + '), sub(t('x'), t('t')), sup(sub(t('x'), t('t')), w('T'))),
             's_y <- s_y + x_t ; G <- G + x_t x_t^T'),
        ], size=15.0, align='l', color=BLUE_D)

        add_line(s, 0.60, 4.02, 12.10, color=LINE_C, pt=1.0)
        add_bullets(s, 0.60, 4.28, 12.10, 2.30, [
            ('標籤來源獨立於肌電：', '目標物體與架位由物理放下結果確認，避免偽標籤與分類器同步犯錯。'),
            ('大幅壓低標籤雜訊：', '剔除復原段與切換前 6 步過渡區後，標籤錯誤率由 13.5% 降至 0.5–1.6%。'),
            ('60 Hz 工頻品質閘門：', '校正前自動偵測電源干擾，運行中以絕對工頻能量濾除受污染視窗（乾淨視窗誤標僅 1.9%），防止模型被雜訊毒化。'),
        ], size=14.8, sp_after=10)

    def s15_method_assist(self):
        s = self.content_slide('方法（四）：雙模式意圖鎖定共享自主與安全控制層', '系統與方法')
        # Left: Bayesian intent locking
        add_line(s, 0.60, 1.52, 6.00, color=BLUE, pt=2.5)
        add_text(s, 0.60, 1.65, 6.00, 0.40, '貝氏意圖推論與自適應模式鎖定', size=16.0, bold=True, color=BLUE_D)
        M.eq_box(s, 0.60, 2.12, 6.00, 1.85, [
            ('eq', cat(sub(t('s'), t('g')), w(' ← 0.9 '), sub(t('s'), t('g')), w(' + '),
                       fn('cos', par(cat(t('u'), w(', '), sub(t('P'), w('yz')), par(cat(sub(t('p'), t('g')), w(' − '), t('x'))))))),
             's_g <- 0.9 s_g + cos(u, P_yz(p_g - x))'),
            ('eq', cat(fn('P', par(t('g'))), w(' = '), frac(fn('exp', par(cat(w('3'), sub(t('s'), t('g'))))),
                                                            sum_(t('h'), '', fn('exp', par(cat(w('3'), sub(t('s'), t('h')))))))),
             'P(g) = exp(3 s_g) / sum exp(3 s_h)'),
        ], size=14.0, align='l', color=BLUE_D)
        add_bullets(s, 0.60, 4.18, 6.00, 2.40, [
            ('雙模式操作：', '模式 1 控平面對準，鎖定目標後進模式 2 僅控前後進退與夾爪，側向對準由系統自動維持。'),
            ('高信心即時鎖定：', '停下時若 P(g) ≥ 0.8 立刻鎖定；不確定時才停留 1 秒確認，兼顧速度與防誤鎖。'),
            ('快停慢啟濾波：', 'MCU 連續 5 窗成立移動指令、僅 2 窗立即煞停，降低誤觸發並確保煞車靈敏。'),
        ], size=13.2, sp_after=7)

        # Right: Safety stack
        add_line(s, 6.95, 1.52, 5.75, color=TEAL, pt=2.5)
        add_text(s, 6.95, 1.65, 5.75, 0.40, '實機就緒之平滑與安全防護層', size=16.0, bold=True, color=TEAL)
        add_bullets(s, 6.95, 2.22, 5.75, 4.30, [
            ('SVD 自適應阻尼 IK：', '即時監測最小奇異值，逼近機械臂奇異點時自動平滑阻尼，防止關節暴衝。'),
            ('50 Hz 梯形加減速平滑：', '將 10 Hz 肌電離散指令內插為 50 Hz 限加速度軌跡（急停減速 0.60 m/s²），消除頓挫。'),
            ('力矩接觸即停與空抓偵測：', '監測關節力矩遇阻即停；結合夾爪位置回饋偵測空抓，避免無效後段動作。'),
            ('通訊斷線自動停機：', '已通過故障注入測試（斷線或無預測訊號立即安全停機），並預留視覺物件定位接口。'),
        ], size=13.6, sp_after=11)

    def s16_embedded_arch(self):
        s = self.content_slide('嵌入式實作：STM32H753 即時雙任務架構', '嵌入式實作')
        add_text(s, 0.60, 1.46, 12.10, 0.38,
                 'STM32H753（Arm Cortex-M7 · 480 MHz · FreeRTOS · 全靜態記憶體配置、無動態 malloc）',
                 size=15.0, color=GREY)

        # Row 1: rx task
        add_text(s, 0.60, 1.98, 12.10, 0.36, 'rx task（高優先）：即時推論路徑，每 100 ms 輸出一筆決策', size=15.0, bold=True, color=BLUE)
        rx_steps = [
            ('UART 921600', '2 kHz 原始樣本\n＋ CRC 校驗'),
            ('數位濾波', 'Butterworth\n10–500 Hz'),
            ('50 維特徵', '對數 40 維\n＋ 4×4 黎曼 10 維'),
            ('收縮 LDA', '雙緩衝原子讀取\nxᵀw_c + b_c'),
            ('決策閘門', '活動度門檻\n起 k=5 / 停 k=2'),
        ]
        for i, (h, b) in enumerate(rx_steps):
            sx = 0.60 + i * 2.48
            add_box(s, sx, 2.42, 2.20, 1.32, fill=BLUE_BG, line=BLUE, lw=0.8)
            add_text(s, sx + 0.08, 2.52, 2.04, 0.36, h, size=14.5, bold=True, color=BLUE_D, align=PP_ALIGN.CENTER)
            add_text(s, sx + 0.08, 2.94, 2.04, 0.70, b, size=12.5, color=DARK, align=PP_ALIGN.CENTER, line_sp=1.22)
            if i < 4:
                add_text(s, sx + 2.20, 2.84, 0.28, 0.40, '→', size=18, bold=True, color=BLUE, align=PP_ALIGN.CENTER)

        # Row 2: learn task
        add_text(s, 0.60, 4.08, 12.10, 0.36, 'learn task（低優先）：背景學習路徑，不阻塞即時分類', size=15.0, bold=True, color=TEAL)
        ln_steps = [
            ('600 視窗緩衝', '60 秒歷史環形緩衝\nseqlock 防讀寫競爭'),
            ('更新充分統計量', '累加 n_c、s_c、G\n與 4×4 協方差'),
            ('黎曼＋OAS 重解', '幾何平均重算重投\nCholesky 閉式求解'),
            ('雙緩衝原子發布', '寫入備用模型槽\n原子切換讀取索引'),
        ]
        for i, (h, b) in enumerate(ln_steps):
            sx = 0.60 + i * 3.10
            add_box(s, sx, 4.52, 2.78, 1.32, fill='E6F4F3', line=TEAL, lw=0.8)
            add_text(s, sx + 0.08, 4.62, 2.62, 0.36, h, size=14.5, bold=True, color=TEAL, align=PP_ALIGN.CENTER)
            add_text(s, sx + 0.08, 5.04, 2.62, 0.70, b, size=12.5, color=DARK, align=PP_ALIGN.CENTER, line_sp=1.22)
            if i < 3:
                add_text(s, sx + 2.78, 4.94, 0.32, 0.40, '→', size=18, bold=True, color=TEAL, align=PP_ALIGN.CENTER)

        add_text(s, 0.60, 6.12, 12.10, 0.55,
                 '併發安全驗證：雙緩衝與 seqlock 皆已通過中斷搶佔插入測試（失敗更新不汙染現行模型）；學習滿載（CPU 96.74%）下，高優先分類延遲波動 ≤ 0.02 ms。',
                 size=13.8, color=DARK)

    def s17_mcu_resources(self):
        s = self.content_slide('MCU 原生 4 通道硬體資源與即時效能總覽', '嵌入式實作')
        add_img_fit(s, self.fig('fig_mcu_resources.png'), 0.55, 1.42, 12.20, 3.65)

        headers = ['硬體資源 / 效能指標', 'STM32H753 容量 / 對照', '4 通道基礎版（40 維）', '4 通道對數＋黎曼版（50 維）']
        rows = [
            ['程式空間（Flash）', '2,048 KB（2 MB）', '25.80 KB（1.26 %）', '34.05 KB（1.66 %）'],
            ['靜態主記憶體（AXI RAM）', '512 KB', '191.15 KB（37.33 %，256 窗）', '305.87 KB（59.74 %，600 窗）'],
            ['高速記憶體 / Stack', 'DTCM 128 KB / 各配 2 KB', 'DTCM 1.50 KB（1.17 %）', 'DTCM 1.50 KB · rx 480 B / learn 540 B'],
            ['推論與更新耗時（板上實測）', '小型 MLP：140.9 µs / 1,053 ms', '推論 15.2 µs / 更新 9.2 ms', '延遲 6.70 ms（滿載波動 ≤ 0.02 ms；50 維待燒錄測時）'],
        ]
        add_table(s, 0.55, 5.16, 12.20, 1.68, headers, rows,
                  col_widths=[2.65, 2.55, 3.15, 3.85], font_size=10.3)

    def s18_res_grabmyo_r20(self):
        s = self.content_slide('結果（一）：4×4 黎曼切空間讓 43 人跨日達 91.4%', '研究進度與結果')
        add_img_fit(s, self.fig('fig_grabmyo_r20.png'), 0.60, 1.42, 12.10, 4.65)
        add_text(s, 0.60, 6.18, 12.10, 0.55,
                 'GrabMyo（43 人、4 顆電極、第 8／29 天平均）：對數 40 維＋黎曼 10 維於 Zero-shot 提升 15.05 點（43/43 人全勝）、跨日累積達 91.41%（42/43 人勝過原始與對數特徵）。',
                 size=13.8, color=DARK)

    def s19_res_grabmyo_hindsight(self):
        s = self.content_slide('結果（二）：跨天累積＋事後任務確認標籤逼近完美上限', '研究進度與結果')
        add_img_fit(s, self.fig('fig_grabmyo_hindsight.png'), 0.60, 1.44, 12.10, 4.55)
        add_text(s, 0.60, 6.14, 12.10, 0.55,
                 '(a) 首日固定模型掉 11–12 點；跨天累積回升 3–4 點；加入事後軟標籤達 +4.1～5.5 點。(b) 事後確認達 +5.03–5.30 點（完美上限 +5.50），遠勝偽標籤（+0.52，CI 跨 0）。',
                 size=13.8, color=DARK)

    def s20_res_s9_to_s7(self):
        s = self.content_slide('結果（三）：7 類手勢＋門檻，誤觸發降 > 95%', '研究進度與結果')
        add_img_fit(s, self.fig('fig_s9_s7.png'), 0.60, 1.44, 12.10, 4.50)
        add_text(s, 0.60, 6.10, 12.10, 0.60,
                 '早期 4 通道測試 9 類手勢（含單指手勢）且無活動度門檻時，休息誤觸發高達 34.7–39.7 次/分；收斂為 7 類核心手勢並加入活動度門檻後，誤觸發驟降至 0.63–1.71 次/分、正確率升至 89–94%。',
                 size=13.6, color=DARK, line_sp=1.24)

    def s21_res_redonning_summary(self):
        s = self.content_slide('結果（四）：不畫框兩次重配戴實測全數通過', '研究進度與結果')
        add_text(s, 0.60, 1.44, 12.10, 0.42,
                 '實驗條件：4 顆無線電極貼前臂四肌群、電池供電、不畫記號拆掉擦淨後憑觸診重貼（兩次間隔 25 分鐘；0 掉包、0 削波、60 Hz 僅 2.5–4.8%）。',
                 size=13.8, color=GREY)

        headers = ['驗證項目', '事前鎖定通過門檻', '不畫框兩次重配戴實測結果', '結果']
        rows = [
            ['凍結版真板即時任務表現', '任務成功率 ≥ 80 % 且\n休息誤指令 ≤ 2.0 次/分',
             '任務成功率平均 97.6 %（配戴 1：96.4 %／配戴 2：98.8 %）\n休息誤指令平均 1.39 次/分（1.11／1.67 次/分）', 'GO'],
            ['離線跨次累積與任務軟標籤', '跨次累積與軟標籤皆為正',
             '任務軟標籤平均 +4.52 點（配戴 1 淨增 +8.10 點至 91.0 %）\n跨次累積使配戴 2 從 88.3 % 升至 91.0 %（+2.70 點）', 'PASS'],
            ['對數振幅特徵變換', '兩次配戴皆正且平均 > 0',
             '兩次平均 84.8 % → 89.8 %（+5.0 點；跨配戴固定模型 +4.3 點至 91.0 %）', 'PASS'],
            ['60 Hz 工頻品質閘門', '校正前警示正確且\n乾淨視窗誤標 ≤ 5 %',
             '校正前雜訊檢查 2/2 正確（真值 1.33 / 1.54 µV）\n15,256 個乾淨視窗誤標率僅 1.9 %', 'PASS'],
            ['4×4 黎曼切空間（50 維）', '同時勝過原始與對數特徵',
             '單次平均 91.51 %（勝原始 +6.11 點、勝對數 +1.35 點）\n跨次累積達 94.29 % · Zero-shot 跨次達 93.02 %', 'PASS'],
        ]
        add_table(s, 0.60, 2.00, 12.10, 4.45, headers, rows,
                  col_widths=[2.55, 2.25, 6.30, 1.00], font_size=11.5, center_cols=(3,))

    def s22_res_new_fw_50d(self):
        s = self.content_slide('結果（五）：新版 4ch 50 維韌體達 98.15%', '研究進度與結果')
        add_img_fit(s, self.fig('fig_s7_1202.png'), 0.60, 1.42, 12.10, 4.50)
        add_text(s, 0.60, 6.08, 12.10, 0.62,
                 '逐視窗驗證：兩次錄音共 13,775 個執行視窗，C 韌體與 Python 分類及活動閘門 100.000% 完全一致；端對端指令準確率平均 98.15%（配戴 2 達 100% 零錯漏），休息誤觸發降至 0.94 次/分。',
                 size=13.8, color=DARK, line_sp=1.25)

    def s23_res_closed_loop(self):
        s = self.content_slide('結果（六）：閉迴路邊用邊學，錯向降 12.63 點', '研究進度與結果')
        add_img_fit(s, self.fig('fig_closedloop.png'), 0.60, 1.44, 12.10, 4.55)
        add_text(s, 0.60, 6.14, 12.10, 0.55,
                 '以真實 C 韌體與真實錄音於 Gazebo 進行閉迴路取放（標籤錯誤率僅 0.5–0.7%）：原本較弱的配戴 2 錯向比例由 19.6% 降至 6.9%、快 6.5 秒；原本已佳的配戴 1 維持穩定不毒化。',
                 size=13.8, color=DARK)

    def s24_res_manual_cmp(self):
        s = self.content_slide('結果（七）：擁擠場景零碰撞、切模式負擔降 9 倍', '研究進度與結果')
        add_img_fit(s, self.fig('fig_manual_cmp.png'), 0.60, 1.44, 12.10, 4.05)
        add_line(s, 0.60, 5.62, 12.10, color=LINE_C, pt=0.9)
        add_bullets(s, 0.60, 5.76, 12.10, 1.08, [
            ('400 試驗真韌體模擬（6 物體擁擠場景）：', '任務成功率 99.8%、碰撞試驗比例 0.0%。'),
            ('200 組配對公平手動切換基線（實測錯誤率 17.4%）：', '意圖鎖定雙模式達 100% 成功（手動 96.5%）、0% 碰撞（手動 33.5%）、模式切換時間僅佔 1.1%（手動 9.9%），快 5.7 秒。'),
        ], size=13.2, sp_after=4)

    def s25_discussion(self):
        s = self.content_slide('討論與目前研究限制', '討論與限制')
        add_line(s, 0.60, 1.54, 5.80, color=BLUE, pt=2.5)
        add_text(s, 0.60, 1.68, 5.80, 0.42, '核心討論', size=17.5, bold=True, color=BLUE_D)
        add_bullets(s, 0.60, 2.25, 5.80, 4.30, [
            ('標籤必須獨立於肌電：', '模型自標（偽標籤）與分類器同步犯錯，43 人資料僅 +0.52 點；由物理放下結果確認的事後標籤才能達 +5.30 點。'),
            ('結構與幾何先驗勝過盲目加深模型：', '對數變換＋4×4 黎曼切空間僅增 10 維，就能把 43 人跨天 Zero-shot 拉升 15.05 點，同時保有 MCU 閉式更新優勢。'),
            ('系統容錯放大解碼器表現：', '結合貝氏意圖鎖定與安全阻尼控制，可將約九成準的解碼器轉化為 99.8% 任務成功與零碰撞。'),
        ], size=14.0, sp_after=12)

        add_line(s, 6.90, 1.54, 5.80, color=GREY, pt=2.5)
        add_text(s, 6.90, 1.68, 5.80, 0.42, '現有研究限制', size=17.5, bold=True, color=GREY)
        add_bullets(s, 6.90, 2.25, 5.80, 4.30, [
            ('單受試者與同日重貼：', '個人不畫框實測目前為單一受試者同日拆貼重戴；真正隔夜跨日與多位受試者實驗排於 IRB 核准後執行。'),
            ('新版韌體實機計時待測：', '50 維黎曼韌體已完成 PC 逐位元驗證與 ARM 編譯（305.87 KB RAM），實機推論與幾何平均耗時待燒錄後量測。'),
            ('閉迴路與訊號轉送邊界：', '目前閉迴路於模擬環境完成，Kinova 真機實驗為下一階段；肌電原始訊號仍經 PC 透傳至 MCU。'),
        ], size=14.0, sp_after=12)

    def s26_conclusion(self):
        s = self.content_slide('結論與下一步工作', '結論與未來工作')
        concs = [
            ('1. 幾何對齊＋跨天累積有效', '4×4 黎曼切空間＋對數特徵讓 GrabMyo 43 人跨日達 91.41%（Zero-shot 43/43 全勝），個人不畫框跨次累積達 94.29%。'),
            ('2. 事後任務確認標籤有效', '公開資料增益 +5.30 點（直逼完美上限）；閉迴路弱配戴錯向比例由 19.6% 降至 6.9%，標籤錯誤率僅 0.5–0.7%。'),
            ('3. STM32H753 即時學習可行', '比小型 MLP 更新快 114.5×、滿載延遲波動 ≤ 0.02 ms；新版 4ch 50 維韌體僅佔 34.05 KB Flash（1.66%）與 305.87 KB RAM（59.74%）。'),
            ('4. 共享自主控制安全省力', '擁擠場景達 99.8% 成功、0% 碰撞，模式切換時間僅 1.1%（手動切換 9.9%），真機安全防護層皆已就緒。'),
        ]
        for idx, (ct, cb) in enumerate(concs):
            y = 1.48 + idx * 0.88
            add_text(s, 0.60, y, 3.55, 0.72, ct, size=14.5, bold=True, color=BLUE_D)
            add_text(s, 4.25, y, 8.45, 0.76, cb, size=13.5, color=DARK, line_sp=1.22)
            add_line(s, 0.60, y + 0.80, 12.10, color=LINE_C, pt=0.6)

        add_text(s, 0.60, 5.15, 12.10, 0.38, '近期執行順序', size=16.0, bold=True, color=BLUE)
        nexts = [
            ('Step 1（本週）', '備份凍結版後燒錄新版 50 維韌體至 STM32H753，實測板上推論／黎曼重算耗時與 2 kHz 重播一致率。'),
            ('Step 2（近期）', 'Kinova Gen3 真機閉迴路取放實測（目標成功率 ≥ 80%、驗證真機事後任務標籤增益）。'),
            ('Step 3（IRB 後）', '招募多位受試者進行跨夜重配戴真機實驗與主觀負荷評估。'),
        ]
        for i, (st, sb) in enumerate(nexts):
            sx = 0.60 + i * 4.15
            add_box(s, sx, 5.60, 3.85, 1.15, fill=BLUE_SOFT, line=BLUE, lw=0.7)
            add_text(s, sx + 0.12, 5.68, 3.60, 0.32, st, size=13.0, bold=True, color=BLUE_D)
            add_text(s, sx + 0.12, 6.02, 3.60, 0.68, sb, size=11.5, color=DARK, line_sp=1.2)


def main():
    template_pptx, figs_dir, orig_imgs_dir, out_pptx = sys.argv[1:5]
    d = BMADeck(template_pptx, figs_dir, orig_imgs_dir)
    d.build()
    os.makedirs(os.path.dirname(os.path.abspath(out_pptx)), exist_ok=True)
    d.prs.save(out_pptx)
    print(f'SAVED: {out_pptx} ({len(d.prs.slides)} slides)')


if __name__ == '__main__':
    main()
