#!/usr/bin/env python3
"""Build conference-grade Chinese PPTX (18 main slides + 4 Backup slides, 16:9).
Every number is verified from report.md (up to 35.112, 2026-12-02) with strict 1 KB = 1024 B.
Usage (in Docker rf-emg): python3 slides/conference_zh.py <figs_dir> <out.pptx>
"""
import os
import sys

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

# Palette
NAVY = '13293D'
NAVY_L = '1E3A5F'
TEAL = '0E7490'
TEAL_BG = 'E6F4F7'
CORAL = 'C84B31'
CORAL_BG = 'FDECE8'
AMBER = 'D97706'
AMBER_BG = 'FEF3C7'
GREEN = '15803D'
GREEN_BG = 'DCFCE7'
INK = '1E293B'
SLATE = '475569'
MUTE = '64748B'
LIGHT = 'F4F7FA'
BORDER = 'CBD5E1'
WHITE = 'FFFFFF'

FONT = 'Microsoft JhengHei'
FOOT = '每次配戴自我校正的 MCU 肌電介面與共享自主輔助機械臂｜NYCU BMA Lab · 2026/12'
TOTAL_MAIN = 18


def rgb(hex_s):
    hex_s = hex_s.lstrip('#')
    return RGBColor(int(hex_s[0:2], 16), int(hex_s[2:4], 16), int(hex_s[4:6], 16))


def set_cell_border(cell, color=BORDER, width='6350'):
    tcPr = cell._tc.get_or_add_tcPr()
    for edge in ('lnL', 'lnR', 'lnT', 'lnB'):
        old = tcPr.find(qn(f'a:{edge}'))
        if old is not None:
            tcPr.remove(old)
    # Insert lnL..lnB at the start of tcPr (schema order: lnL, lnR, lnT, lnB BEFORE solidFill)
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


def set_cell_margins(cell, l=0.08, r=0.08, t_=0.05, b=0.05):
    cell.margin_left = Inches(l)
    cell.margin_right = Inches(r)
    cell.margin_top = Inches(t_)
    cell.margin_bottom = Inches(b)


def add_rect(slide, x, y, wdt, h, fill=None, line=None, lw=1.0, radius=None):
    shape_type = MSO_SHAPE.ROUNDED_RECTANGLE if radius is not None else MSO_SHAPE.RECTANGLE
    sh = slide.shapes.add_shape(shape_type, Inches(x), Inches(y), Inches(wdt), Inches(h))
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


def add_text(slide, x, y, wdt, h, txt, size=14, bold=False, color=INK,
             align=PP_ALIGN.LEFT, anchor=MSO_ANCHOR.TOP, line_sp=1.18):
    tb = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(wdt), Inches(h))
    tf = tb.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = anchor
    tf.margin_left = Inches(0.03)
    tf.margin_right = Inches(0.03)
    tf.margin_top = Inches(0.02)
    tf.margin_bottom = Inches(0.02)
    lines = txt.split('\n') if isinstance(txt, str) else txt
    for i, ln in enumerate(lines):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = align
        p.line_spacing = line_sp
        if isinstance(ln, tuple):
            # list of (text, bold, color, size_override)
            for seg in ln:
                r = p.add_run()
                r.text = seg[0]
                r.font.name = FONT
                r.font.size = Pt(seg[3] if len(seg) > 3 else size)
                r.font.bold = seg[1]
                r.font.color.rgb = rgb(seg[2])
        else:
            r = p.add_run()
            r.text = ln
            r.font.name = FONT
            r.font.size = Pt(size)
            r.font.bold = bold
            r.font.color.rgb = rgb(color)
    return tb


def add_bullets(slide, x, y, wdt, h, items, size=13.5, color=INK, sp_after=6, line_sp=1.22):
    """items: list of (lead_bold, body_text) or plain strings."""
    tb = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(wdt), Inches(h))
    tf = tb.text_frame
    tf.word_wrap = True
    tf.margin_left = Inches(0.04)
    tf.margin_right = Inches(0.04)
    tf.margin_top = Inches(0.02)
    tf.margin_bottom = Inches(0.02)
    for i, it in enumerate(items):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.space_after = Pt(sp_after)
        p.line_spacing = line_sp
        r_dot = p.add_run()
        r_dot.text = '▪ '
        r_dot.font.name = FONT
        r_dot.font.size = Pt(size)
        r_dot.font.bold = True
        r_dot.font.color.rgb = rgb(TEAL)
        if isinstance(it, tuple):
            r1 = p.add_run()
            r1.text = it[0]
            r1.font.name = FONT
            r1.font.size = Pt(size)
            r1.font.bold = True
            r1.font.color.rgb = rgb(NAVY)
            r2 = p.add_run()
            r2.text = it[1]
            r2.font.name = FONT
            r2.font.size = Pt(size)
            r2.font.color.rgb = rgb(color)
        else:
            r = p.add_run()
            r.text = it
            r.font.name = FONT
            r.font.size = Pt(size)
            r.font.color.rgb = rgb(color)
    return tb


def add_card(slide, x, y, wdt, h, title=None, fill=LIGHT, border=BORDER,
             top_bar=None, title_color=NAVY, title_size=14.5):
    add_rect(slide, x, y, wdt, h, fill=fill, line=border, lw=1.0, radius=0.04)
    if top_bar:
        add_rect(slide, x, y, wdt, 0.08, fill=top_bar, line=None)
    if title:
        add_text(slide, x + 0.16, y + (0.14 if top_bar else 0.10), wdt - 0.32, 0.36,
                 title, size=title_size, bold=True, color=title_color)


def add_kpi(slide, x, y, wdt, h, number, label, subtext='', accent=TEAL, bg=WHITE):
    add_rect(slide, x, y, wdt, h, fill=bg, line=BORDER, lw=1.0, radius=0.05)
    add_rect(slide, x, y, 0.08, h, fill=accent, line=None)
    add_text(slide, x + 0.20, y + 0.10, wdt - 0.28, 0.56, number, size=27, bold=True, color=accent)
    add_text(slide, x + 0.20, y + 0.66, wdt - 0.28, 0.34, label, size=12.5, bold=True, color=NAVY)
    if subtext:
        add_text(slide, x + 0.20, y + 0.98, wdt - 0.28, h - 1.04, subtext, size=10.5, color=SLATE, line_sp=1.15)


def add_table(slide, x, y, wdt, h, headers, rows, col_widths=None, font_size=11.5,
              header_bg=NAVY, highlight_last=False, status_col=None):
    n_r, n_c = len(rows) + 1, len(headers)
    tb_sh = slide.shapes.add_table(n_r, n_c, Inches(x), Inches(y), Inches(wdt), Inches(h))
    tbl = tb_sh.table
    if col_widths:
        for i, cw in enumerate(col_widths):
            tbl.columns[i].width = Inches(cw)

    # Header
    for j, htxt in enumerate(headers):
        c = tbl.cell(0, j)
        c.fill.solid()
        c.fill.fore_color.rgb = rgb(header_bg)
        c.vertical_anchor = MSO_ANCHOR.MIDDLE
        set_cell_margins(c, 0.08, 0.08, 0.06, 0.06)
        set_cell_border(c, color=NAVY_L)
        p = c.text_frame.paragraphs[0]
        p.alignment = PP_ALIGN.CENTER if j > 0 else PP_ALIGN.LEFT
        r = p.add_run()
        r.text = htxt
        r.font.name = FONT
        r.font.size = Pt(font_size)
        r.font.bold = True
        r.font.color.rgb = rgb(WHITE)

    # Body
    for i, row in enumerate(rows):
        is_last = highlight_last and (i == len(rows) - 1)
        bg = TEAL_BG if is_last else (WHITE if i % 2 == 0 else LIGHT)
        for j, val in enumerate(row):
            c = tbl.cell(i + 1, j)
            c.fill.solid()
            cell_bg = bg
            txt_col = NAVY if is_last else INK
            bold = is_last or (j == 0)
            if status_col is not None and j == status_col:
                if val in ('PASS', 'GO', 'ALL OK'):
                    cell_bg = GREEN_BG
                    txt_col = GREEN
                    bold = True
                elif '待' in val:
                    cell_bg = AMBER_BG
                    txt_col = AMBER
                    bold = True
            c.fill.fore_color.rgb = rgb(cell_bg)
            c.vertical_anchor = MSO_ANCHOR.MIDDLE
            set_cell_margins(c, 0.08, 0.08, 0.05, 0.05)
            set_cell_border(c, color=BORDER)
            p = c.text_frame.paragraphs[0]
            p.alignment = PP_ALIGN.CENTER if (j == status_col or (len(val) <= 6 and j > 0)) else PP_ALIGN.LEFT
            p.line_spacing = 1.12
            r = p.add_run()
            r.text = val
            r.font.name = FONT
            r.font.size = Pt(font_size - (0.3 if not is_last else 0))
            r.font.bold = bold
            r.font.color.rgb = rgb(txt_col)
    return tbl


def add_img_fit(slide, path, x, y, max_w, max_h):
    from PIL import Image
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


class ConfDeck:
    def __init__(self, figs_dir):
        self.prs = Presentation()
        self.prs.slide_width = Inches(13.333)
        self.prs.slide_height = Inches(7.5)
        self.figs = figs_dir
        self.main_n = 0
        self.bak_n = 0

    def fig(self, name):
        return os.path.join(self.figs, name)

    def new_slide(self, tag, title, tag_color=TEAL, backup=False, notes=''):
        s = self.prs.slides.add_slide(self.prs.slide_layouts[6])
        bg = s.background.fill
        bg.solid()
        bg.fore_color.rgb = rgb(WHITE)

        if backup:
            self.bak_n += 1
            pg_str = f'Backup B{self.bak_n}'
            pill_col = SLATE
        else:
            self.main_n += 1
            pg_str = f'{self.main_n} / {TOTAL_MAIN}'
            pill_col = tag_color

        # Top category pill
        pill_w = max(1.45, min(2.4, 0.24 * len(tag) + 0.55))
        p_sh = add_rect(s, 0.55, 0.24, pill_w, 0.30, fill=pill_col, line=None, radius=0.45)
        add_text(s, 0.55, 0.24, pill_w, 0.30, tag, size=10.5, bold=True, color=WHITE,
                 align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE)

        # Assertion Title
        add_text(s, 0.55, 0.58, 12.23, 0.62, title, size=20.5, bold=True, color=NAVY,
                 anchor=MSO_ANCHOR.MIDDLE, line_sp=1.08)

        # Header divider line
        add_rect(s, 0.55, 1.24, 12.23, 0.018, fill=BORDER, line=None)
        add_rect(s, 0.55, 1.23, 1.85, 0.042, fill=pill_col, line=None)

        # Footer
        add_rect(s, 0.55, 7.02, 12.23, 0.012, fill=BORDER, line=None)
        add_text(s, 0.55, 7.07, 9.8, 0.28, FOOT, size=9.5, color=MUTE)
        add_text(s, 11.2, 7.07, 1.58, 0.28, pg_str, size=9.5, bold=True, color=SLATE, align=PP_ALIGN.RIGHT)

        if notes:
            s.notes_slide.notes_text_frame.text = notes
        return s

    def build(self):
        self.s01_cover()
        self.s02_motivation()
        self.s03_gap()
        self.s04_arch()
        self.s05_method_features()
        self.s06_method_stats_labels()
        self.s07_method_assist()
        self.s08_exp_design()
        self.s09_res_grabmyo_r20()
        self.s10_res_grabmyo_hindsight()
        self.s11_res_s7_scoreboard()
        self.s12_res_s7_r20_c()
        self.s13_res_mcu_bench()
        self.s14_res_mcu_ram()
        self.s15_res_closed_loop()
        self.s16_res_manual_cmp()
        self.s17_discussion()
        self.s18_conclusion()
        self.b01_lit_summary()
        self.b02_s9_to_s7()
        self.b03_negative_results()
        self.b04_engineering_safety()

    # ------------------------------------------------------------------
    def s01_cover(self):
        s = self.prs.slides.add_slide(self.prs.slide_layouts[6])
        self.main_n += 1
        bg = s.background.fill
        bg.solid()
        bg.fore_color.rgb = rgb(NAVY)

        # Subtle geometric accent bar on right & bottom
        add_rect(s, 0.0, 0.0, 0.22, 7.5, fill=TEAL, line=None)
        add_rect(s, 0.95, 1.25, 2.55, 0.36, fill=TEAL, line=None, radius=0.4)
        add_text(s, 0.95, 1.25, 2.55, 0.36, '碩士論文研究進度報告', size=12, bold=True,
                 color=WHITE, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE)

        add_text(s, 0.95, 1.85, 11.4, 1.65,
                 '每次配戴自我校正的微控制器肌電介面\n與共享自主輔助機械臂',
                 size=36, bold=True, color=WHITE, line_sp=1.22)

        add_text(s, 0.95, 3.68, 11.2, 0.65,
                 '4×4 黎曼切空間對齊  ×  事後任務確認標籤  ×  STM32H753 線上學習',
                 size=18.5, bold=False, color='93C5FD')

        # 4 highlight badges
        badges = [
            ('GrabMyo 43 人', '跨日累積 91.41%\nZero-shot 43/43 全勝'),
            ('12/02 不畫框重配戴', '四大預先登錄全數 PASS\n新韌體 Probe 98.15%'),
            ('STM32H753 即時', '比 MLP 更新快 114.5×\n50 維僅佔 305.87 KB RAM'),
            ('擁擠場景輔助臂', '99.8% 成功 · 0% 碰撞\n切模式負擔降 9 倍'),
        ]
        for i, (k, v) in enumerate(badges):
            bx = 0.95 + i * 2.90
            add_rect(s, bx, 4.55, 2.70, 1.15, fill=NAVY_L, line='2E5077', lw=1.0, radius=0.08)
            add_rect(s, bx, 4.55, 2.70, 0.06, fill=TEAL if i % 2 == 0 else AMBER, line=None)
            add_text(s, bx + 0.14, 4.68, 2.42, 0.32, k, size=12, bold=True, color='7DD3FC')
            add_text(s, bx + 0.14, 5.00, 2.42, 0.62, v, size=11, color='E2E8F0', line_sp=1.25)

        add_rect(s, 0.95, 6.08, 11.4, 0.015, fill='33516E', line=None)
        add_text(s, 0.95, 6.24, 8.0, 0.85,
                 '張凱崴（Kai-Wei Chang）｜指導教授：楊秉祥 博士（Bing-Shiang Yang, Ph.D.）\n'
                 'National Yang Ming Chiao Tung University · BMA Lab · 2026 / 12',
                 size=13, color='CBD5E1', line_sp=1.45)
        add_text(s, 11.0, 6.65, 1.4, 0.3, f'1 / {TOTAL_MAIN}', size=10, color='94A3B8', align=PP_ALIGN.RIGHT)

    # ------------------------------------------------------------------
    def s02_motivation(self):
        s = self.new_slide('研究動機', '重新配戴使肌電解碼大幅衰退，日常使用中的大量互動資料卻被浪費',
                           notes='背景痛點：穿戴式 sEMG 輔助機械臂每天面臨電極重貼偏移；固定模型衰退 11-12%，而傳統重訓花時間且校正後即凍結。')

        # Top pipeline visual (4 connected steps)
        steps = [
            ('1. 手勢意圖', '使用者想移動\n或抓放物體', NAVY),
            ('2. 4 顆 sEMG', '前臂四肌群\n2 kHz 表面肌電', NAVY_L),
            ('3. MCU 解碼器', 'STM32H753\n即時分類與學習', TEAL),
            ('4. 輔助機械臂', 'Kinova Gen3\n共享自主取放', '#0F5A6E'),
        ]
        for i, (h, body, col) in enumerate(steps):
            sx = 0.65 + i * 3.12
            add_rect(s, sx, 1.50, 2.68, 1.25, fill=col, line=None, radius=0.10)
            add_text(s, sx + 0.14, 1.62, 2.40, 0.34, h, size=14.5, bold=True, color=WHITE, align=PP_ALIGN.CENTER)
            add_text(s, sx + 0.14, 2.00, 2.40, 0.65, body, size=12, color='E2E8F0', align=PP_ALIGN.CENTER, line_sp=1.25)
            if i < 3:
                add_text(s, sx + 2.70, 1.88, 0.40, 0.45, '→', size=24, bold=True, color=SLATE, align=PP_ALIGN.CENTER)

        # Left big problem KPI card
        add_rect(s, 0.65, 3.08, 5.85, 3.65, fill=CORAL_BG, line=CORAL, lw=1.4, radius=0.06)
        add_text(s, 0.90, 3.24, 5.35, 0.36, '核心問題：每次重新配戴，模型即失效', size=15.5, bold=True, color=CORAL)
        add_text(s, 0.90, 3.68, 5.35, 1.05, '−11～12 %', size=46, bold=True, color=CORAL)
        add_bullets(s, 0.90, 4.82, 5.35, 1.78, [
            ('跨日衰退（GrabMyo 43 人，第 8、29 天）：', '沿用首日模型比每日短校正低 10.8–11.9 個百分點。'),
            ('傳統解法痛點：', '每天須照提示逐一重訓；校正完模型即凍結，日常使用過程的資訊全被浪費。'),
        ], size=12.8, sp_after=7)

        # Right 3 requirements card
        add_card(s, 6.80, 3.08, 5.90, 3.65, title='日常可用穿戴式系統的三項必要條件', fill=LIGHT, top_bar=TEAL, title_size=15.5)
        reqs = [
            ('01  穿戴即時（On-MCU）', '分類與模型更新皆在微控制器完成，不依賴電腦與 GPU 訓練。'),
            ('02  戴上就能用（Low-Effort）', '消除電極位移／出力差異，大幅降低每次重貼校正負擔。'),
            ('03  越用越準（Task-Confirmed）', '從日常機械臂任務完成結果自動取得可靠標籤，持續適應不毒化。'),
        ]
        for idx, (rt, rb) in enumerate(reqs):
            ry = 3.72 + idx * 0.96
            add_rect(s, 7.04, ry, 5.42, 0.84, fill=WHITE, line=BORDER, lw=0.9, radius=0.06)
            add_text(s, 7.20, ry + 0.08, 5.10, 0.30, rt, size=13.5, bold=True, color=NAVY)
            add_text(s, 7.20, ry + 0.39, 5.10, 0.40, rb, size=11.5, color=SLATE)

    # ------------------------------------------------------------------
    def s03_gap(self):
        s = self.new_slide('文獻與研究缺口', '現有研究尚未整合「免提示任務確認標籤 × MCU 線上更新 × 實體輔助臂」',
                           notes='濃縮原第 4–10 頁文獻回顧為一張對照矩陣；別人論文截圖移至 Backup B1。')

        headers = ['代表性研究', '免提示標籤', '任務完成後確認', '實體機器人', 'MCU 端更新', '主要限制']
        rows = [
            ['Vidovic 2016 (TNSRE)\nDi Domenico 2024', '○', '○', '○', '○', '需每日提示校正（28–60 s）；離線 PC 完成'],
            ['Jiang 2026 (JNE)', '● 偽標籤', '○', '○', '○', '偽標籤易與分類器同錯；離線 PC（78.9 MB→168 KB）'],
            ['Campbell 2024/25 (JNER/TNSRE)\nGagné 2025 (arXiv)', '● 情境', '○', '○', '○', '虛擬游標／VR 環境；每瞬間須已知或猜測目標'],
            ['Strazzulla 2017; Yang 2026\nCirelli 2026 (Adv Intell Syst)', '○', '○', '●', '○', '僅靠提示重訓，或視覺當下蓋掉錯誤、解碼器固定不學'],
            ['Zanghieri 2024 (TBCAS)', '○', '○', '○', '●', 'GAP9 單步 1.49 ms，但依賴提示標籤且未接機器人'],
            ['本研究（2026）', '●', '●', '△ (模擬→實機)', '●', '四項整合：幾何對齊＋事後任務確認＋STM32 線上更新'],
        ]
        add_table(s, 0.55, 1.45, 12.23, 4.15, headers, rows,
                  col_widths=[2.75, 1.25, 1.55, 1.45, 1.25, 3.98], font_size=11.0, highlight_last=True)

        # Bottom 4 Research Questions strip
        rqs = [
            ('RQ1  跨配戴累積與幾何對齊', '4×4 黎曼切空間＋可加統計量，無損累積跨日資料'),
            ('RQ2  事後任務確認標籤', '放下成功後回溯確認，標籤獨立於肌電、逼近完美上限'),
            ('RQ3  MCU 即時學習', 'STM32H753 閉式更新＋雙緩衝，和 PC 逐位元一致'),
            ('RQ4  安全共享自主控制', '意圖鎖定雙模式＋阻尼安全層，容忍解碼誤差零碰撞'),
        ]
        for i, (rq_t, rq_b) in enumerate(rqs):
            rx = 0.55 + i * 3.10
            add_card(s, rx, 5.76, 2.94, 1.12, title=rq_t, fill=LIGHT, top_bar=NAVY if i % 2 == 0 else TEAL, title_size=11.8)
            add_text(s, rx + 0.14, 6.24, 2.66, 0.58, rq_b, size=10.5, color=SLATE, line_sp=1.18)

    # ------------------------------------------------------------------
    def s04_arch(self):
        s = self.new_slide('系統架構', '全部解碼與線上學習在 STM32H753 完成，任務完成事件驅動閉迴路更新',
                           notes='修正原第 12 頁的 80 維／256 窗為最新原生 4 通道 50 維＋600 視窗緩衝＋Phase 1 安全控制層。')
        add_img_fit(s, self.fig('fig_arch.png'), 0.55, 1.38, 12.23, 4.78)

        # Bottom 3 engineering callouts
        notes_bar = [
            ('感測與通訊邊界', '4 顆 Avanti 2 kHz，PC 僅透傳原始訊號；封包維持 8 欄相容現有 TrignoBridge'),
            ('MCU 即時與安全隔離', '高優先 rx task 與低優先 learn task 分離；seqlock + 雙緩衝確保更新不阻塞推論'),
            ('閉迴路防毒化', '僅「放下成功」觸發回溯（排除復原段），並搭配 R19 60 Hz 品質閘門過濾干擾'),
        ]
        for i, (nt, nb) in enumerate(notes_bar):
            nx = 0.55 + i * 4.13
            add_rect(s, nx, 6.22, 3.97, 0.72, fill=LIGHT, line=BORDER, lw=0.8, radius=0.05)
            add_text(s, nx + 0.12, 6.27, 3.73, 0.24, nt, size=11, bold=True, color=NAVY)
            add_text(s, nx + 0.12, 6.51, 3.73, 0.40, nb, size=9.8, color=SLATE, line_sp=1.12)

    # ------------------------------------------------------------------
    def s05_method_features(self):
        s = self.new_slide('核心方法 · 前端特徵', '從訊號乘法結構與 SPD 流形出發：對數振幅＋4×4 黎曼切空間（50 維）',
                           notes='把原第 26 頁「進行中」正式升格為核心方法一，使用原生 OMML 數學公式，消除重複純文字殘留。')

        # Left card: R16 log amplitude
        add_card(s, 0.55, 1.45, 5.95, 4.45, title='① 單通道乘法結構：R16 對數振幅變換（40 維）',
                 fill=LIGHT, top_bar=NAVY, title_size=14.5)
        add_text(s, 0.75, 1.98, 5.55, 0.52,
                 '肌電振幅可分解為「出力大小 F × 手勢空間樣式 g」；取對數後出力僅為共同平移，使各類共變異數趨於一致，契合 LDA 假設：',
                 size=11.8, color=SLATE, line_sp=1.25)
        M.eq_box(s, 0.75, 2.65, 5.55, 1.10, [
            ('eq', cat(sub(w('RMS'), w('ch')), w(' = '), t('F'), w(' · '), sub(t('g'), w('c,ch')),
                       w('   ⇒   '), fn('log', sub(w('RMS'), w('ch'))), w(' = '), fn('log', t('F')), w(' + '), fn('log', sub(t('g'), w('c,ch')))),
             'RMS_ch = F * g_{c,ch} => log RMS_ch = log F + log g_{c,ch}'),
        ], size=16.5, align='ctr', color=NAVY)
        add_bullets(s, 0.75, 3.88, 5.55, 1.85, [
            ('資料佐證（結構收斂）：', '類內偏度中位數 0.56–0.67 → 0.31–0.40；類別標準差倍數差距 11–34× → 3–25×。'),
            ('活動度門檻保護：', 'C 端在取對數前保存原始 MAV 總和（fe_last_activity），不影響靜止／動作閘門。'),
            ('異常防護：', '加入 isfinite() 偵測電極脫落或全零視窗，避免 NaN 擴散。'),
        ], size=11.6, sp_after=5)

        # Right card: R20 4x4 Riemannian TS
        add_card(s, 6.80, 1.45, 5.98, 4.45, title='② 跨肌群空間幾何：R20 4×4 黎曼切空間（+10 維）',
                 fill=LIGHT, top_bar=TEAL, title_size=14.5)
        add_text(s, 7.00, 1.98, 5.58, 0.52,
                 '4 顆電極之 4×4 協方差矩陣落在正定對稱流形上；以該次配戴之 AIRM 幾何平均對齊，消除重貼偏移與阻抗變化後投射至 10 維歐氏切空間：',
                 size=11.8, color=SLATE, line_sp=1.25)
        M.eq_box(s, 7.00, 2.65, 5.58, 1.15, [
            ('eq', cat(M.hat(t('C')), w(' = '), sup(bar(t('R')), w('−½')), w(' '), t('C'), w(' '), sup(bar(t('R')), w('−½')),
                       w(' ,     '), t('t'), w(' = '), fn('upper', par(fn('log', M.hat(t('C'))))), w(' ∈ '), sup(w('ℝ'), w('10'))),
             'C_hat = R_bar^(-1/2) C R_bar^(-1/2), t = upper(log C_hat) in R^10'),
        ], size=16.5, align='ctr', color=TEAL)
        add_bullets(s, 7.00, 3.88, 5.58, 1.85, [
            ('純 C99 雙精度實作（riemann4.c）：', '4×4 Jacobi 特徵分解與 AIRM 幾何平均，無須外部線代函式庫。'),
            ('背景無阻塞重投：', '在 learn task 重算參考點並重投標註視窗，與 LDA 閉式更新無縫銜接。'),
            ('50 維互補效應：', 'Log-40D（時域＋頻譜）＋ TS-10D（跨通道協同）僅增 10 維即大幅突破跨天瓶頸。'),
        ], size=11.6, sp_after=5)

        # Bottom takeaway bar
        add_rect(s, 0.55, 6.08, 12.23, 0.78, fill=TEAL_BG, line=TEAL, lw=1.1, radius=0.06)
        add_text(s, 0.78, 6.18, 11.8, 0.58,
                 '核心原則：所有特徵改良皆由物理與資料結構推導，並先鎖定預先登錄判準（R16、R20）再於新錄音驗證；未符合結構的嘗試（R17）直接淘汰。',
                 size=12.5, bold=True, color=NAVY, anchor=MSO_ANCHOR.MIDDLE)

    # ------------------------------------------------------------------
    def s06_method_stats_labels(self):
        s = self.new_slide('核心方法 · 線上學習', '精確可加充分統計量＋事後任務確認標籤：無須反傳、不隨天數膨脹、不毒化',
                           notes='整併原第 13、14、15 頁為單一高密度方法頁，全部使用 OMML 公式。')

        # Left card: Sufficient stats + OAS LDA
        add_card(s, 0.55, 1.45, 5.95, 5.38, title='① 跨配戴精確累積：充分統計量＋OAS 收縮 LDA',
                 fill=LIGHT, top_bar=NAVY, title_size=14.5)
        M.eq_box(s, 0.75, 1.92, 5.55, 2.55, [
            ('txt', '每次配戴 d 僅存三組累加量，跨配戴直接相加：', True),
            ('eq', cat(sub(t('s'), t('c')), w(' = '), sum_(t('d'), '', subsup(t('s'), t('c'), w('(d)'))),
                       w(' ,    '), t('G'), w(' = '), sum_(t('d'), '', sup(t('G'), w('(d)'))),
                       w(' ,    '), t('S'), w(' = '), frac(w('1'), t('N')), par(cat(t('G'), w(' − '), sum_(t('c'), '', frac(cat(sub(t('s'), t('c')), sup(sub(t('s'), t('c')), w('T'))), sub(t('n'), t('c'))))))),
             's_c = sum s_c^(d), G = sum G^(d)'),
            ('txt', 'OAS 收縮（Chen et al., 2010）＋單次 Cholesky 閉式重解：', True),
            ('eq', cat(t('C'), w(' = (1 − ρ)'), t('S'), w(' + ρμ'), t('I'),
                       w(' ,    '), sub(t('w'), t('c')), w(' = '), sup(t('C'), w('−1')), sub(t('m'), t('c'))),
             'C = (1-rho)S + rho*mu*I, w_c = C^(-1) m_c'),
        ], size=12.8, align='l', color=NAVY)
        add_bullets(s, 0.75, 4.66, 5.55, 2.08, [
            ('精確而非近似：', '累加量重解之權重與「保留所有歷史原始資料重訓」數學完全等價。'),
            ('常數記憶體：', '模型大小固定與配戴天數無關，單次 Cholesky 更新不需迭代或調學習率。'),
            ('小樣本穩定：', '新配戴樣本稀少時 OAS 自動加大收縮率 ρ，保證共變異數矩陣可逆。'),
        ], size=11.4, sp_after=5)

        # Right card: Hindsight task labels + R19 gate
        add_card(s, 6.80, 1.45, 5.98, 5.38, title='② 事後任務確認標籤（agree2_t6）＋ R19 品質閘門',
                 fill=LIGHT, top_bar=AMBER, title_size=14.5)
        M.eq_box(s, 7.00, 1.96, 5.58, 1.95, [
            ('txt', '唯有機械臂「放下成功」時，回溯最近視窗並過濾：', True),
            ('eq', cat(sub(t('y'), t('t')), w(' = '), sub(t('c'), w('cmd')), par(t('t')),
                       w('   若  '), sub(t('c'), w('cmd')), par(t('t')), w(' = '), sub(t('c'), w('pos')), par(t('t')),
                       w(' 且 '), t('t'), w(' ∉ 切換前 6 步')),
             'y_t = c_cmd(t) if c_cmd(t) == c_pos(t) and t not in last 6 steps'),
            ('txt', '確認後直接併入同一組充分統計量：', True),
            ('eq', cat(sub(t('s'), sub(t('y'), t('t'))), w(' ← '), sub(t('s'), sub(t('y'), t('t'))), w(' + '), sub(t('x'), t('t')),
                       w(' ,     '), t('G'), w(' ← '), t('G'), w(' + '), sub(t('x'), t('t')), sup(sub(t('x'), t('t')), w('T'))),
             's_y <- s_y + x_t ; G <- G + x_t x_t^T'),
        ], size=14.5, align='l', color=INK)
        add_bullets(s, 7.00, 4.08, 5.58, 2.65, [
            ('獨立於肌電的真值來源：', '目標物體與架位來自物理場景結果，非模型自猜，避免錯誤自我放大。'),
            ('嚴格丟棄模糊段：', '放回原處（復原段）整段丟棄；指令切換前 6 步過渡區不標，將標籤錯率從 13.5% 降至 0.5–1.6%。'),
            ('雙重緩衝與雜訊防護：', '緩衝擴至 600 視窗（60 s，解決長任務少標 11%）；R19 60 Hz 絕對量閘門擋下工頻污染視窗。'),
        ], size=11.6, sp_after=5)

    # ------------------------------------------------------------------
    def s07_method_assist(self):
        s = self.new_slide('核心方法 · 輔助控制', '雙模式貝氏意圖鎖定與實機安全控制層：容忍解碼誤差、免去頻繁手動切模式',
                           notes='整合原第 16 頁與 Phase 1 實機安全控制升級（SVD 阻尼 IK、50 Hz 平滑器、力矩接觸即停、空抓與斷線保護）。')

        # Left: Bayesian intent locking
        add_card(s, 0.55, 1.45, 6.25, 5.38, title='① 貝氏意圖推論與自適應模式鎖定',
                 fill=LIGHT, top_bar=TEAL, title_size=14.5)
        M.eq_box(s, 0.75, 1.96, 5.85, 2.10, [
            ('txt', '每個候選目標 g 依移動方向 u 與投影向量遞迴計分並正規化：', True),
            ('eq', cat(sub(t('s'), t('g')), w(' ← λ'), sub(t('s'), t('g')), w(' + '),
                       fn('cos', par(cat(t('u'), w(', '), sub(t('P'), w('yz')), par(cat(sub(t('p'), t('g')), w(' − '), t('x')))))),
                       w(' ,  λ = 0.9')),
             's_g <- 0.9 s_g + cos(u, P_yz(p_g - x))'),
            ('eq', cat(fn('P', par(t('g'))), w(' = '), frac(fn('exp', par(cat(w('β'), sub(t('s'), t('g'))))),
                                                            sum_(t('h'), '', fn('exp', par(cat(w('β'), sub(t('s'), t('h'))))))),
                       w(' ,   β = 3')),
             'P(g) = exp(beta s_g) / sum exp(beta s_h)'),
        ], size=13.2, align='l', color=NAVY)
        add_bullets(s, 0.75, 4.18, 5.85, 2.55, [
            ('雙模式低維映射：', '模式 1 控制平面對準（上下左右），鎖定後切至模式 2 僅控前後進退與夾爪，系統自動保持側向對準。'),
            ('信心自適應鎖定：', '停下時若 P(g) ≥ 0.8 立刻鎖定（零額外延遲）；不確定時才要求停留 1 s，大幅減少誤鎖又不拖時間。'),
            ('去彈跳決策濾波：', 'MCU 端連續 k = 5 窗成立指令、僅 k = 2 窗立即煞停，兼顧安全煞車與抗誤觸發。'),
        ], size=11.8, sp_after=6)

        # Right: Phase 1 real-robot safety stack
        add_card(s, 7.05, 1.45, 5.73, 5.38, title='② 實機就緒平滑與安全防護層（Phase 1）',
                 fill=LIGHT, top_bar=NAVY, title_size=14.5)
        layers = [
            ('SVD 選擇性自適應阻尼 IK', '監測最小奇異值 σ_min，逼近機械奇異點時自動平滑阻尼與零空間衰減，避免關節暴衝。', NAVY),
            ('50 Hz 笛卡兒梯形加減速平滑器', '將 10 Hz 肌電指令內插為 50 Hz 限加速度軌跡（a_max = 0.25 m/s², 急停減速 0.60 m/s²），消除頓挫。', TEAL),
            ('物理接觸即停與夾爪空抓偵測', '監控關節力矩（--effort-limit）遇阻即停；2F-85 位置回饋偵測空抓，避免無效後段動作。', AMBER),
            ('通訊斷線即停與視覺擴充接口', '經故障注入驗證（斷線／無預測自動進安全停機）；預留 /assist_world/objects 供 AprilTag 接入。', CORAL),
        ]
        for idx, (lt, lb, col) in enumerate(layers):
            ly = 2.02 + idx * 1.15
            add_rect(s, 7.26, ly, 5.30, 1.02, fill=WHITE, line=BORDER, lw=0.9, radius=0.06)
            add_rect(s, 7.26, ly, 0.09, 1.02, fill=col, line=None)
            add_text(s, 7.46, ly + 0.08, 4.98, 0.28, lt, size=12.5, bold=True, color=NAVY)
            add_text(s, 7.46, ly + 0.37, 4.98, 0.58, lb, size=10.8, color=SLATE, line_sp=1.18)

    # ------------------------------------------------------------------
    def s08_exp_design(self):
        s = self.new_slide('實驗設計與驗證紀律', '四層遞進驗證搭配「預先登錄（Pre-Registration）」：先鎖定判準、再算結果',
                           notes='呈現四層遞進驗證嚴謹度，強調所有門檻皆在收錄新資料前 commit 鎖定，且失敗假設照實報告。')

        headers = ['驗證層級', '資料集／硬體平台', '實驗設計重點', '對應問題']
        rows = [
            ['L1 公開資料跨日泛化', 'GrabMyo（43 人，第 1/8/29 天，4ch）\nNinaPro DB6（10 人）',
             '真實跨週重配戴；Zero-shot / 當日 / 跨日累積；多種操作風格任務模擬', 'RQ1, RQ2'],
            ['L2 個人不畫框重配戴', '作者本人（T00，4 顆 Avanti，12/02）\n電池供電、間隔 25 分拆貼重戴',
             '四項預先登錄一次驗收：S7 真板即時（P1/P2）、R16、R19、R20', 'RQ1, RQ2'],
            ['L3 MCU 硬體在環', 'STM32H753（480 MHz，FreeRTOS）\narm-none-eabi-gcc 14.3.1',
             '2 kHz 真實訊號重播、96.7% 學習滿載搶佔、中斷插入測試與 C/Py 逐視窗比對', 'RQ3'],
            ['L4 閉迴路輔助臂模擬', '真 C 韌體＋真實錄音＋Gazebo\nKinova Gen3（6 物體擁擠場景）',
             '400 試驗閉迴路學習＋200 組配對公平手動切換基線（crowded12）', 'RQ2, RQ4'],
        ]
        add_table(s, 0.55, 1.48, 12.23, 3.65, headers, rows,
                  col_widths=[2.35, 3.35, 5.28, 1.25], font_size=11.5)

        # Pre-registration discipline box
        add_card(s, 0.55, 5.36, 12.23, 1.45, title='科學嚴謹度：預先登錄與負面結果透明原則',
                 fill=AMBER_BG, border=AMBER, top_bar=AMBER, title_color='#92400E', title_size=13.5)
        add_bullets(s, 0.78, 5.84, 11.75, 0.90, [
            ('先鎖判準再收數據：', 'S7（M1≥80%, M2≤2.0/min）、R16（對數振幅）、R19（60 Hz 閘門）、R20（黎曼切空間）皆於 12/02 錄音前寫定並 git commit。'),
            ('照實揭露負面結果：', '未通過之探索假設（R17 三項推導、R18 相對工頻門檻、Schmitt 遲滯雙門檻）全部留存紀錄，絕不事後挑選（詳見 Backup B3）。'),
        ], size=11.8, color='#78350F', sp_after=4)

    # ------------------------------------------------------------------
    def s09_res_grabmyo_r20(self):
        s = self.new_slide('實證結果 · L1 公開資料', '4×4 黎曼切空間＋對數特徵讓 43 人跨日累積達 91.41%，Zero-shot 全員進步',
                           notes='GrabMyo 43 人第 8/29 天 G7 結果：Zero-shot +15.05 (43/43), Same-day +11.37 (43/43), Cross-day acc +10.45 (42/43)。')
        add_img_fit(s, self.fig('fig_grabmyo_r20.png'), 0.55, 1.38, 8.85, 5.45)

        add_kpi(s, 9.58, 1.48, 3.20, 1.62, '+15.05 點', 'Zero-shot 跨天（43/43 全勝）',
                '66.50% → 81.55%\n不校正直接戴上仍勝 Log 6.89 點', accent=TEAL, bg=TEAL_BG)
        add_kpi(s, 9.58, 3.28, 3.20, 1.62, '91.41 %', '跨日累積準確率（42/43 勝）',
                'vs Base +10.45 點 (CI +8.8,+12.1)\nvs Log40D +4.50 點 (42/43 勝)', accent=NAVY, bg=LIGHT)
        add_kpi(s, 9.58, 5.08, 3.20, 1.62, '僅 +10 維', '極致輕量、免深度學習',
                '4×4 協方差切空間即可捕獲跨肌群\n空間不變性，直接相容 MCU LDA', accent=AMBER, bg=AMBER_BG)

    # ------------------------------------------------------------------
    def s10_res_grabmyo_hindsight(self):
        s = self.new_slide('實證結果 · L1 公開資料', '跨天累積搭配事後任務確認標籤（+5.30 點）直逼完美上限，遠勝自我偽標籤',
                           notes='GrabMyo 43 人跨天策略與 G5 事後任務標籤比較：獨立於肌電的任務結果才是自適應有效關鍵。')
        add_img_fit(s, self.fig('fig_grabmyo_hindsight.png'), 0.55, 1.38, 12.23, 4.55)

        add_rect(s, 0.55, 6.02, 12.23, 0.85, fill=LIGHT, line=BORDER, lw=0.9, radius=0.06)
        add_bullets(s, 0.78, 6.10, 11.8, 0.72, [
            ('為何偽標籤無效（+0.52 點，CI 跨 0）：', '模型自標與分類器犯同樣的錯；改以獨立於肌電的物理任務結果確認（agree2_t6），跨三種操作風格皆達 +5.03–5.30 點（完美上限 +5.50）。'),
        ], size=12.0, sp_after=2)

    # ------------------------------------------------------------------
    def s11_res_s7_scoreboard(self):
        s = self.new_slide('實證結果 · L2 個人重配戴', '12/02 不畫框兩次重配戴確認：真板即時 97.6%，四大預先登錄全數 PASS',
                           notes='今日（2026-12-02）T00_d1_S & T00_d2_S 兩次不畫框拆貼重戴（間隔 25 分、電池供電、0 掉包 0 削波、60 Hz 2.5–4.8%）。')

        headers = ['預先登錄規則', '鎖定判準', '12/02 兩次不畫框重配戴實測結果', '判定']
        rows = [
            ['S7 真板即時確認\n（P1 / P2，rtl_task_s7f）', 'M1 ≥ 80 % 且\nM2 ≤ 2.0 次/分',
             'M1 任務成功率 97.6 %（d1 96.4 % / d2 98.8 %）\nM2 休息誤指令 1.39 次/分（1.11 / 1.67）', 'GO'],
            ['離線累積與任務軟標籤\n（Rule 2 / Rule 3）', '任務軟標籤與跨次\n累積皆為正向增益',
             '任務軟標籤平均 +4.52 點（d1 淨增 +8.10 至 91.0%，d2 +0.95）\n跨次累積 d2：88.3 % → 91.0 %（+2.70 點，突破舊版門檻）', 'PASS'],
            ['R16 對數振幅特徵\n（structure_r16.py）', '兩次皆正且平均 > 0',
             '84.8 % → 89.8 %（+5.0 點，d1 +5.9 / d2 +4.1）；\n跨配戴固定模型 +4.3 點至 91.0 %', 'PASS'],
            ['R19 60 Hz 品質閘門\n（hum_gate_r19.py）', 'Rule A 警示正確\nRule B 誤標 ≤ 5 %',
             'Rule A 校正前警示 2/2 正確（真值 1.33 / 1.54 µV）\nRule B 15,256 個乾淨視窗誤標僅 1.9 %', 'PASS'],
            ['R20 4×4 黎曼切空間\n（riemann_r20.py）', 'R20-A 勝 Base\nR20-B 勝 Log-40D',
             'Log40D+TS10 單次 91.51 %（vs Base +6.11 / vs Log +1.35）\n跨次累積 94.29 % · Zero-shot 93.02 %', 'PASS'],
        ]
        add_table(s, 0.55, 1.44, 12.23, 4.55, headers, rows,
                  col_widths=[2.55, 2.05, 6.53, 1.10], font_size=11.0, status_col=3)

        add_rect(s, 0.55, 6.12, 12.23, 0.74, fill=GREEN_BG, line=GREEN, lw=1.1, radius=0.06)
        add_text(s, 0.78, 6.18, 11.8, 0.60,
                 '錄製品質把關（selftest_quality.py）：兩次皆 warnings: none｜掉封包 0｜>200 ms 斷層 0｜>8 mV 削波 0｜60 Hz 僅 2.5–4.8%｜底噪 2.2–4.0 µV。',
                 size=12.0, bold=True, color=GREEN, anchor=MSO_ANCHOR.MIDDLE)

    # ------------------------------------------------------------------
    def s12_res_s7_r20_c(self):
        s = self.new_slide('實證結果 · L2 新版韌體', '50 維 C 韌體 s7_4ch_r20 達 98.15% 指令準確率與 100.000% C/Python 一致',
                           notes='Report 35.112：新版純 C99 4ch+R16+R20 韌體於 12/02 兩次不畫框錄音之 PC 逐視窗與端對端驗證。')
        add_img_fit(s, self.fig('fig_s7_1202.png'), 0.55, 1.36, 12.23, 4.16)

        kpis = [
            ('100.000 %', 'C vs Python 逐視窗一致', '13,775 / 13,775 視窗分類與閘門零差異', TEAL),
            ('98.15 %', '端對端 Probe 指令準確率', 'd1 96.3% (52/54) · d2 100.0% (54/54 零錯漏)', NAVY),
            ('0.94 次/分', '休息時誤指令率', 'd1 0.84 / d2 1.05 次/分（門檻 <= 2.0，舊版 1.39）', GREEN),
        ]
        for i, (num, lb, sub_, col) in enumerate(kpis):
            bx = 0.55 + i * 4.14
            add_rect(s, bx, 5.62, 3.95, 1.24, fill=LIGHT, line=BORDER, lw=0.9, radius=0.06)
            add_rect(s, bx, 5.62, 0.08, 1.24, fill=col, line=None)
            add_text(s, bx + 0.18, 5.68, 3.68, 0.44, num, size=21, bold=True, color=col)
            add_text(s, bx + 0.18, 6.13, 3.68, 0.28, lb, size=11.5, bold=True, color=NAVY)
            add_text(s, bx + 0.18, 6.42, 3.68, 0.36, sub_, size=9.8, color=SLATE)

    # ------------------------------------------------------------------
    def s13_res_mcu_bench(self):
        s = self.new_slide('實證結果 · L3 板上即時效能', 'STM32H753 實測比小型 MLP 更新快 114.5×，學習滿載時分類延遲波動 ≤ 0.02 ms',
                           notes='合併原第 18、19、22 頁，並修正原註解中誤用 ÷1000 的 KB 數值（370,220 B = 361.54 KB；26,056 B = 25.45 KB）。')
        add_img_fit(s, self.fig('fig_mcu_mlp.png'), 0.55, 1.38, 12.23, 3.85)

        # Bottom 2 cards: FreeRTOS preemption stress test + bit-exact replay
        add_card(s, 0.55, 5.32, 6.00, 1.54, title='FreeRTOS 學習滿載搶佔壓力測試（板上實測）',
                 fill=LIGHT, top_bar=NAVY, title_size=12.8)
        add_bullets(s, 0.73, 5.76, 5.65, 1.02, [
            ('即時隔離：', '學習 task 佔 96.74% CPU（idle 0%）時，分類延遲中位數 6.70 ms（P99 7.38 ms），與無學習差 ≤ 0.02 ms。'),
            ('零遺失：', '2,640 視窗 / 228 指令與 PC 全同，掉封包 0；stack 僅用 480 / 540 B（配置 2 KB）。'),
        ], size=10.8, sp_after=3)

        add_card(s, 6.78, 5.32, 6.00, 1.54, title='2 kHz 實速重播逐位元驗證（凍結版 rtl_task_s7e/f）',
                 fill=LIGHT, top_bar=TEAL, title_size=12.8)
        add_bullets(s, 6.96, 5.76, 5.65, 1.02, [
            ('共用 C 核心（src/c/）：', '真實錄音以 2 kHz 送進板子，S7 1,511 視窗之類別、門檻旗標與 21 指令 100% 一致，CRC 錯 0。'),
            ('凍結版資源（÷1024）：', 'Flash 25.45 KB（26,056 B）、AXI RAM 361.54 KB（370,220 B，70.6% / 512 KB）。'),
        ], size=10.8, sp_after=3)

    # ------------------------------------------------------------------
    def s14_res_mcu_ram(self):
        s = self.new_slide('實證結果 · L3 新版韌體資源', '原生 4ch＋50 維黎曼韌體塞進 60 秒緩衝與雙精度 Jacobi，RAM 反省 76.82 KB',
                           notes='arm-none-eabi-gcc 14.3.1 編譯結果（嚴格 1 KB = 1024 B）；註明 s7_4ch_r20 實機推論與 AIRM 耗時待燒錄至 STM32 實測。')
        add_img_fit(s, self.fig('fig_ram_evo.png'), 0.55, 1.44, 6.45, 4.65)

        headers = ['韌體組態', '維度 / 緩衝', 'Flash (KB)', 'AXI RAM (KB)', '狀態']
        rows = [
            ['舊版 8ch\ns7 (含雙緩衝)', '80-D\n256 窗', '25.84\n(1.26%)', '382.69\n(74.74%)', '凍結板上\n迴歸 PASS'],
            ['原生 4ch 基礎\ns7_4ch', '40-D\n256 窗', '25.80\n(1.26%)', '191.15\n(37.33%)', '編譯通過'],
            ['原生 4ch+R16+R20\ns7_4ch_r20', '50-D\n600 窗', '34.05\n(1.66%)', '305.87\n(59.74%)', 'PC 100%\n待燒錄測時'],
        ]
        add_table(s, 7.18, 1.50, 5.60, 2.75, headers, rows,
                  col_widths=[1.48, 0.92, 0.96, 1.12, 1.12], font_size=10.2, highlight_last=True)

        add_card(s, 7.18, 4.42, 5.60, 2.40, title='併發安全與工程升級重點',
                 fill=LIGHT, top_bar=TEAL, title_size=13.0)
        add_bullets(s, 7.35, 4.88, 5.28, 1.85, [
            ('中斷搶佔測試全過：', 'ldacal_preempt_test 驗證 80-D 與 50-D 之雙緩衝＋seqlock 皆 ALL OK；失敗 fit(-2) 不汙染現行模型。'),
            ('60 秒回溯緩衝：', 'RTL_HIST 由 256 擴至 600 視窗，根治長任務少標 11% 問題。'),
            ('尚餘 206 KB RAM 餘裕：', 'DTCMRAM 僅用 1.50 KB（1.17%），保有充裕擴充空間；下一步直接燒錄量測實機微秒／毫秒耗時。'),
        ], size=10.8, sp_after=4)

        add_text(s, 0.55, 6.22, 6.45, 0.62,
                 '註：全篇統一 1 KB = 1024 B；s7_4ch_r20 之 blink.bin 共 34,864 B（md5 3db2b315…），實機耗時依規範於燒錄實測後再行報告。',
                 size=9.8, color=MUTE, line_sp=1.2)

    # ------------------------------------------------------------------
    def s15_res_closed_loop(self):
        s = self.new_slide('實證結果 · L4 閉迴路學習', '真韌體閉迴路邊用邊學：較弱配戴錯向移動大降 12.63 點、快 6.5 秒',
                           notes='closed_loop_fw.py 使用真實 C 韌體＋真實錄音於保留測試 B 組之結果；標籤錯誤率僅 0.5–0.7%。')
        add_img_fit(s, self.fig('fig_closedloop.png'), 0.55, 1.38, 12.23, 4.55)

        add_rect(s, 0.55, 6.02, 12.23, 0.85, fill=TEAL_BG, line=TEAL, lw=1.0, radius=0.06)
        add_bullets(s, 0.78, 6.10, 11.8, 0.72, [
            ('安全且不毒化：', '配戴 2 透過事後範圍標籤（RTL_LABEL_RANGE，錯誤率 0.5–0.7%）將錯向比例從 19.6% 壓到 6.9%；原本已佳的配戴 1 維持穩定不退化。'),
        ], size=12.0, sp_after=2)

    # ------------------------------------------------------------------
    def s16_res_manual_cmp(self):
        s = self.new_slide('實證結果 · L4 輔助控制效益', '擁擠場景達 99.8% 成功與 0% 碰撞，模式切換負擔較手動基線降低 9 倍',
                           notes='結合 400 試驗真韌體結果（99.8% 成功、0% 碰撞）與 crowded12 200 組配對公平手動切換基線（e=0.174）。')
        add_img_fit(s, self.fig('fig_manual_cmp.png'), 0.55, 1.38, 12.23, 4.02)

        # Bottom summary comparison strip
        kpis = [
            ('99.8 %', '400 試驗真韌體成功率', '真韌體＋真實錄音於 6 物體擁擠場景\n全程零碰撞（0.0%）', TEAL),
            ('1.1% vs 9.9%', '模式切換時間佔比', 'crowded12 配對試驗（e=0.174）\n意圖鎖定省下 9 倍切模式負擔', NAVY),
            ('90 % 檢定力', '僅需 12 次真機試驗', '時間優勢 −5.7 s（100% vs 96.5%）\n為即將進行的 Kinova 實機提供設計依據', AMBER),
        ]
        for i, (num, lb, sub_, col) in enumerate(kpis):
            bx = 0.55 + i * 4.14
            add_rect(s, bx, 5.52, 3.95, 1.34, fill=LIGHT, line=BORDER, lw=0.9, radius=0.06)
            add_rect(s, bx, 5.52, 0.08, 1.34, fill=col, line=None)
            add_text(s, bx + 0.18, 5.60, 3.68, 0.42, num, size=20, bold=True, color=col)
            add_text(s, bx + 0.18, 6.02, 3.68, 0.26, lb, size=11.5, bold=True, color=NAVY)
            add_text(s, bx + 0.18, 6.29, 3.68, 0.52, sub_, size=9.8, color=SLATE, line_sp=1.18)

    # ------------------------------------------------------------------
    def s17_discussion(self):
        s = self.new_slide('討論與限制', '三項核心科學啟示，與對研究邊界的誠實揭露',
                           notes='直面國際研討會審稿人最常挑戰的四個問題：單受試者、同日重貼、待燒錄測時、模擬到實機。')

        add_card(s, 0.55, 1.45, 6.00, 5.38, title='三大科學與工程啟示', fill=LIGHT, top_bar=TEAL, title_size=15.0)
        insights = [
            ('1. 標籤必須獨立於肌電才能真正自適應',
             '模型自標（偽標籤）與分類器同錯，在 43 人資料上僅 +0.52 點（CI 跨 0）；唯有來自物理任務結果的事後確認，才能達到 +5.30 點並逼近理論上限。'),
            ('2. 物理結構與流形幾何勝過盲目加深模型',
             '對數變換（消除出力縮放）＋4×4 黎曼切空間（對齊跨通道協方差），只多 10 維就讓 43 人 Zero-shot 大漲 15.05 點，同時保有 MCU 閉式更新優勢。'),
            ('3. 系統容錯設計將 90% 分類器放大為 99.8% 任務表現',
             '結合貝氏意圖鎖定、SVD 阻尼與 50 Hz 平滑控制，即使存在 17.4% 指令誤差仍能實現零碰撞與 9 倍更低的切模式負擔。'),
        ]
        for idx, (it, ib) in enumerate(insights):
            iy = 2.02 + idx * 1.56
            add_rect(s, 0.76, iy, 5.58, 1.42, fill=WHITE, line=BORDER, lw=0.9, radius=0.06)
            add_text(s, 0.94, iy + 0.10, 5.25, 0.32, it, size=12.8, bold=True, color=NAVY)
            add_text(s, 0.94, iy + 0.44, 5.25, 0.92, ib, size=11.0, color=SLATE, line_sp=1.22)

        add_card(s, 6.80, 1.45, 5.98, 5.38, title='研究限制與誠實邊界（Limitations）', fill=CORAL_BG, border=CORAL, top_bar=CORAL, title_color=CORAL, title_size=15.0)
        lims = [
            ('自我測試樣本數與跨日間隔',
             '12/02 S7 確認錄音為單一受試者（作者本人）同日不畫框拆貼重戴（間隔 25 分）；真正隔夜跨日與多人驗證列為 IRB 後實驗。'),
            ('新版 50 維韌體實機計時待測',
             's7_4ch_r20 已完成 PC 100.000% 逐視窗驗證與 ARM 編譯（305.87 KB RAM），但實機微秒推論與 AIRM 重算耗時待接上板子實測。'),
            ('閉迴路目前為模擬環境',
             '400 試驗與手動基線對比於 Gazebo 完成；實體 Kinova Gen3 機械臂閉迴路試驗為緊接而來的驗證重點。'),
            ('感測器無線中繼邊界',
             'Delsys Avanti 原始 sEMG 仍經 PC 透傳至 STM32 UART；「MCU 端」宣稱嚴格限定於特徵提取、解碼推論與線上學習更新。'),
        ]
        for idx, (lt, lb) in enumerate(lims):
            ly = 2.02 + idx * 1.18
            add_rect(s, 7.00, ly, 5.58, 1.06, fill=WHITE, line='F1B8AB', lw=0.9, radius=0.06)
            add_text(s, 7.18, ly + 0.08, 5.25, 0.28, lt, size=12.2, bold=True, color=CORAL)
            add_text(s, 7.18, ly + 0.37, 5.25, 0.64, lb, size=10.6, color=INK, line_sp=1.18)

    # ------------------------------------------------------------------
    def s18_conclusion(self):
        s = self.new_slide('結論與未來工作', '四大核心目標已獲多層實證支持，全面就緒邁向 STM32 新版實測與 Kinova 真機',
                           notes='收尾頁：緊扣 RQ1–RQ4 的量化結論 + 清楚的三階段執行路線圖。')

        concs = [
            ('RQ1 幾何對齊＋累積', '91.41% / 94.29%', 'GrabMyo 43 人跨日 +10.45 點（Zero-shot 43/43 全勝）；12/02 不畫框四項預登錄全過', TEAL),
            ('RQ2 事後任務標籤', '+5.30 點 / −12.63 點', '公開資料逼近完美上限；閉迴路弱配戴錯向步數 19.6→6.9%，標籤錯率 0.5–0.7%', NAVY),
            ('RQ3 MCU 即時學習', '114.5× / 305.87 KB', 'STM32H753 滿載延遲差 ≤0.02 ms；50 維 s7_4ch_r20 逐位元 100.000% 一致', AMBER),
            ('RQ4 安全輔助控制', '99.8% / 0% 碰撞', '擁擠場景模式切換負擔降 9 倍（1.1% vs 9.9%），Phase 1 安全層全數備妥', GREEN),
        ]
        for i, (ct, cnum, cb, col) in enumerate(concs):
            cx = 0.55 + i * 3.10
            add_card(s, cx, 1.48, 2.94, 2.75, title=ct, fill=LIGHT, top_bar=col, title_size=12.5)
            add_text(s, cx + 0.14, 2.02, 2.66, 0.55, cnum, size=18.5, bold=True, color=col)
            add_text(s, cx + 0.14, 2.65, 2.66, 1.45, cb, size=10.8, color=SLATE, line_sp=1.25)

        # Next steps roadmap
        add_card(s, 0.55, 4.46, 12.23, 2.38, title='接下來三階段執行路線圖（Roadmap）',
                 fill=WHITE, border=NAVY, top_bar=NAVY, title_size=14.0)
        steps = [
            ('Step 1｜本週：STM32H753 實機燒錄驗證',
             '備份凍結版 rtl_task_s7f → 燒錄 s7_4ch_r20 → 2 kHz 重播 T00_d1_S 驗證 100% 逐窗一致並實測推論／AIRM 耗時。', TEAL),
            ('Step 2｜近期：Kinova Gen3 真機閉迴路實測',
             '以通過 GO 判準之系統上真機執行擁擠取放（目標成功率 ≥ 80%、任務標籤增益 ≥ +2 點）；空抓、力矩停與故障注入已備妥。', NAVY),
            ('Step 3｜IRB 通過後：多人跨日研究',
             '招募多位受試者進行跨夜重配戴真機取放與主觀負荷評量，完成碩士論文與期刊投稿實證。', AMBER),
        ]
        for i, (st, sb, col) in enumerate(steps):
            sx = 0.78 + i * 3.98
            add_rect(s, sx, 5.02, 3.78, 1.62, fill=LIGHT, line=BORDER, lw=0.9, radius=0.06)
            add_rect(s, sx, 5.02, 3.78, 0.07, fill=col, line=None)
            add_text(s, sx + 0.14, 5.16, 3.50, 0.42, st, size=11.5, bold=True, color=NAVY, line_sp=1.15)
            add_text(s, sx + 0.14, 5.62, 3.50, 0.94, sb, size=10.2, color=SLATE, line_sp=1.22)

    # ------------------------------------------------------------------
    # BACKUP SLIDES (B1 - B4)
    # ------------------------------------------------------------------
    def b01_lit_summary(self):
        s = self.new_slide('Backup B1 · 關鍵文獻對照', '核心參考文獻方法與指標細節（Q&A 備查）', backup=True)
        headers = ['文獻', '期刊 / 發表', '核心做法與代表性數據', '與本研究的關鍵差異']
        rows = [
            ['Vidovic et al., 2016', 'IEEE TNSRE', '已訓練 LDA 以 < 1 分鐘提示資料做 shrinkage 調整；5 天 > 92%（不調整 75%）', '每次須照提示重訓且校正後凍結；本研究加入事後任務學習與 4×4 黎曼對齊'],
            ['Di Domenico et al., 2024', 'arXiv 2412.16271', '每日 28 s 提示資料做增量 RLSC，6 次配戴；首日模型掉 > 10%', '仍靠提示與工作站離線運算；本研究於 STM32H753 線上精確累積'],
            ['Jiang et al., 2026', 'J Neural Eng', '隨機森林預訓練＋one-shot＋偽標籤自我校正（78.9 MB → 168 KB）', '偽標籤易與分類器同錯（我們在 43 人驗證僅 +0.52 點）；本研究採獨立任務確認'],
            ['Campbell et al., 2024 / 2025', 'JNER / IEEE TNSRE', '虛擬游標 CIIL 朝目標＝正、遠離＝負（轉 45° path eff. 66% vs 12%）；ZS-A ~200 s 可用', '虛擬環境且每瞬間已知目標；本研究為真實機械臂、任務完成後才回溯確認'],
            ['Gagné et al., 2025', 'arXiv 2505.06064', 'VR 搬運靠近物體時以可能抓法當軟標籤；完成較多、負荷較低', 'VR 環境靠近即猜測且缺統計檢定；本研究明確排除復原段與切換過渡區'],
            ['Cirelli et al., 2026', 'Adv Intell Syst', 'EMG 臂環＋腕部相機半自主義肢（10 人）；視覺當下蓋掉誤判', '修正不回饋給解碼器；本研究將物理結果回傳 MCU 讓解碼器越用越準'],
            ['Zanghieri et al., 2024', 'IEEE TBCAS', 'GAP9 微控制器上增量學習；每步 1.49 ms、40.4 µJ', '依賴提示標籤且未接機器人；本研究完成端對端共享自主閉迴路'],
        ]
        add_table(s, 0.55, 1.42, 12.23, 5.40, headers, rows,
                  col_widths=[2.15, 1.55, 4.35, 4.18], font_size=10.0)

    def b02_s9_to_s7(self):
        s = self.new_slide('Backup B2 · 歷史演進', '11/23 早期自我測試：由原 9 手勢改版為 S7＋活動度門檻，休息誤觸發降 > 95%', backup=True)
        add_img_fit(s, self.fig('fig_s9_s7_backup.png'), 0.55, 1.42, 12.23, 4.55)
        add_rect(s, 0.55, 6.08, 12.23, 0.78, fill=LIGHT, line=BORDER, lw=0.9, radius=0.06)
        add_text(s, 0.78, 6.18, 11.8, 0.58,
                 '改版脈絡：11/23 發現原 9 手勢在無活動度門檻下休息誤觸發高達 35–40 次/分；導入 S7＋0.5× 活動度門檻後壓至 0.63–1.71 次/分，並促成 12/02 不畫框正式確認（真板 97.6%）。',
                 size=11.5, color=INK, anchor=MSO_ANCHOR.MIDDLE)

    def b03_negative_results(self):
        s = self.new_slide('Backup B3 · 負面結果透明紀錄', '預先登錄與探索中未通過之假設（全部留存紀錄、不放入韌體）', backup=True)
        headers = ['編號 / 探索主題', '原始假設', '實測結果', '決議']
        rows = [
            ['R17（結構推導三項）\nReport 35.98',
             '於對數空間延伸三項正規化／共變異數推導進一步提升 LDA',
             '於保留資料上未達預先登錄通過標準，增益不穩定或為負',
             '全數不採用；僅保留通過驗證之 R16 對數變換'],
            ['R18（相對 60 Hz 門檻）\nReport 35.105',
             '以 60 Hz 功率佔比作為單窗工頻雜訊閘門',
             '放鬆時總功率小導致比例誤膨脹，乾淨視窗誤拒率過高',
             '未通過；改以 60 Hz 絕對量設計 R19，於 12/02 以 1.9% 誤標 PASS'],
            ['Schmitt 雙門檻遲滯閘門\ncommit 75df561',
             '為活動度門檻加入開／關遲滯雙門檻減少抖動',
             '離線掃描顯示無明顯淨益，反增指令切換延遲與調參複雜度',
             '維持單門檻 0.50× 活動度閘門，保持系統簡潔'],
        ]
        add_table(s, 0.55, 1.50, 12.23, 4.45, headers, rows,
                  col_widths=[2.35, 3.05, 3.65, 3.18], font_size=11.2)

    def b04_engineering_safety(self):
        s = self.new_slide('Backup B4 · 工程可靠度', '系統除錯、併發安全與真機前故障注入檢查清單', backup=True)
        items = [
            ('WSL 週期暫停根因診斷（Report 35.109）',
             '原以為每 30 秒卡頓，重播與系統追蹤證實為 WSL2 kernel tick 偏移造成單調時鐘慢 5.3%；已建立 loop_jitter 監測腳本把關控制迴圈。'),
            ('長任務標籤緩衝覆寫競爭修正（Report 35.103 / 35.104）',
             '導入雙緩衝原子索引切換＋seqlock 讀寫保護，並將 RTL_HIST 擴至 600 視窗（60 s），消除 11% 長任務漏標與半更新讀取風險。'),
            ('感測器脫落防護（features.c）',
             '新增 isfinite() 檢查處理電極脫落或全零視窗，於有限訊號維持 100.000% 逐位元一致，異常時輸出有限 0.0 不崩潰。'),
            ('真機前安全演練全數通過（Report 35.101 / 35.107）',
             '完成起始姿勢檢查、Robotiq 2F-85 空抓偵測、關節力矩接觸即停、通訊斷線故障注入（自動進安全停機）與 Gazebo 全流程演練。'),
        ]
        for idx, (t_, b_) in enumerate(items):
            y = 1.50 + idx * 1.32
            add_rect(s, 0.55, y, 12.23, 1.16, fill=LIGHT, line=BORDER, lw=0.9, radius=0.06)
            add_rect(s, 0.55, y, 0.10, 1.16, fill=NAVY if idx % 2 == 0 else TEAL, line=None)
            add_text(s, 0.80, y + 0.12, 11.75, 0.34, t_, size=13.5, bold=True, color=NAVY)
            add_text(s, 0.80, y + 0.48, 11.75, 0.60, b_, size=11.5, color=SLATE, line_sp=1.22)


def main():
    figs_dir = sys.argv[1]
    out_pptx = sys.argv[2]
    d = ConfDeck(figs_dir)
    d.build()
    os.makedirs(os.path.dirname(os.path.abspath(out_pptx)), exist_ok=True)
    d.prs.save(out_pptx)
    print(f'SAVED: {out_pptx} ({len(d.prs.slides)} slides)')


if __name__ == '__main__':
    main()
