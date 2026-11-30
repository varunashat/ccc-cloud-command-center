"""Management report in the house style of the UASG Azure Cost Optimization Assessment: A4 portrait, Calibri-metric fonts (Carlito), numbered chapters with a green rule,
navy KPI tiles, lever cards with a savings badge, quantified remediation tables, 90-day roadmap, downtime plan, proposed architecture, basis and next steps.
Cost chapters come first (1-13); security, network, AI Foundry and observability chapters follow in the same style. Sections without data are left out."""
import datetime as dt
import html
import os

from reportlab.graphics.shapes import Drawing, Line, Rect, String
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Flowable, BaseDocTemplate, Frame, KeepTogether, PageBreak, PageTemplate, Paragraph, Spacer, Table, TableStyle

import waf_charts as ch
import waf_cost as wc

# ---------------------------------------------------------------- fonts and palette
FD = '/usr/share/fonts/truetype/crosextra/'
try:
    for nm, fn in (('Cal', 'Carlito-Regular.ttf'), ('Cal-B', 'Carlito-Bold.ttf'), ('Cal-I', 'Carlito-Italic.ttf'), ('Cal-BI', 'Carlito-BoldItalic.ttf')):
        pdfmetrics.registerFont(TTFont(nm, FD + fn))
    pdfmetrics.registerFontFamily('Cal', normal='Cal', bold='Cal-B', italic='Cal-I', boldItalic='Cal-BI')
    F, FB, FI = 'Cal', 'Cal-B', 'Cal-I'
except Exception:
    F, FB, FI = 'Helvetica', 'Helvetica-Bold', 'Helvetica-Oblique'
ch.use_font(F, FB)

NAVY, BLUE, GREEN, ORANGE, RED = (colors.HexColor(h) for h in ('#0a408b', '#1b87c4', '#1a7a1a', '#d97a00', '#c0392b'))
INK, MUTED, RULE = colors.HexColor('#262626'), colors.HexColor('#5f6b7a'), colors.HexColor('#d5dbe3')
TILE_BLUE, TILE_GREEN, ROW_ALT, CARD_BG = colors.HexColor('#eef8ff'), colors.HexColor('#e5f1e5'), colors.HexColor('#f5fafe'), colors.HexColor('#f4f5f7')
BAR_DARK, BAR_LIGHT, BAR_GREEN, BAR_GREEN_L = colors.HexColor('#0a408b'), colors.HexColor('#9ed8f1'), colors.HexColor('#188038'), colors.HexColor('#8ec18e')
PAGE_W, PAGE_H = A4
LM = RM = 18 * mm
FW = PAGE_W - LM - RM


def st(name, **kw):
    base = dict(fontName=F, fontSize=10.5, leading=15, textColor=INK, alignment=TA_LEFT)
    base.update(kw)
    return ParagraphStyle(name, **base)


BODY = st('body', spaceAfter=6)
H1 = st('h1', fontName=FB, fontSize=23, leading=28, textColor=NAVY, spaceAfter=0)
H2 = st('h2', fontName=FB, fontSize=14, leading=18, textColor=BLUE, spaceBefore=10, spaceAfter=5)
H3 = st('h3', fontName=FB, fontSize=10, leading=13, textColor=NAVY, spaceBefore=8, spaceAfter=3)
SUB = st('sub', fontSize=10.5, textColor=INK, spaceBefore=4, spaceAfter=8)
NOTE = st('note', fontName=FI, fontSize=8.5, leading=11, textColor=MUTED, spaceBefore=3, spaceAfter=4)
BUL = st('bul', leftIndent=14, bulletIndent=2, spaceAfter=3)
CELL = st('cell', fontSize=8.5, leading=10.5)
CELLB = st('cellb', fontName=FB, fontSize=8.5, leading=10.5)
HEAD = st('head', fontName=FB, fontSize=8.5, leading=10.5, textColor=colors.white)


def E(x):
    return html.escape(str(x if x is not None else ''))


def para(t, style=BODY):
    return Paragraph(t, style)


def money(v, cur='$'):
    return f'{cur}{v:,.0f}'


def kmoney(v, cur='$'):
    return f'{cur}{v / 1000:,.1f}K' if abs(v) >= 1000 else f'{cur}{v:,.0f}'


def rng(a, b, cur='$'):
    return money(a, cur) if round(a) == round(b) else f'{money(a, cur)} – {money(b, cur)}'


# ---------------------------------------------------------------- components
def h1(S, num, title, sub=None):
    S.append(Paragraph(f'{num}.&nbsp;&nbsp;{E(title)}', H1))
    r = Table([['']], colWidths=[FW], rowHeights=[3])
    r.setStyle(TableStyle([('LINEABOVE', (0, 0), (-1, 0), 2, colors.HexColor('#25aadd')), ('TOPPADDING', (0, 0), (-1, -1), 0), ('BOTTOMPADDING', (0, 0), (-1, -1), 0)]))
    S.append(Spacer(1, 3))
    S.append(r)
    if sub:
        S.append(Paragraph(sub, SUB))


def callout(S, label, text, color=GREEN, bg=TILE_GREEN):
    t = Table([[Paragraph(f'<font name="{FB}" color="{color.hexval()}">{E(label)}</font> {text}', st('co', fontSize=10.5, leading=15))]], colWidths=[FW])
    t.setStyle(TableStyle([('BACKGROUND', (0, 0), (-1, -1), bg), ('LINEBEFORE', (0, 0), (0, -1), 3.2, color), ('LEFTPADDING', (0, 0), (-1, -1), 10), ('RIGHTPADDING', (0, 0), (-1, -1), 8),
                           ('TOPPADDING', (0, 0), (-1, -1), 7), ('BOTTOMPADDING', (0, 0), (-1, -1), 8)]))
    S.append(Spacer(1, 6))
    S.append(t)
    S.append(Spacer(1, 6))


def tiles(S, items, widths=None, big=22):
    """items: (value, label, kind) kind in navy|green|blue. One row of KPI tiles with a coloured top rule."""
    n = len(items)
    widths = widths or [FW / n] * n
    cells = []
    for v, lab, k in items:
        col = {'green': GREEN, 'navy': NAVY, 'blue': NAVY}[k]
        cells.append([Paragraph(f'<font name="{FB}" size="{big}" color="{col.hexval()}">{v}</font>', st('kv', fontSize=big, leading=big + 4)),
                      Paragraph(lab, st('kl', fontSize=8.5, leading=10.5, textColor=MUTED))])
    t = Table([cells], colWidths=widths)
    cmds = [('VALIGN', (0, 0), (-1, -1), 'TOP'), ('LEFTPADDING', (0, 0), (-1, -1), 8), ('RIGHTPADDING', (0, 0), (-1, -1), 6), ('TOPPADDING', (0, 0), (-1, -1), 8), ('BOTTOMPADDING', (0, 0), (-1, -1), 8)]
    for i, (v, lab, k) in enumerate(items):
        cmds += [('BACKGROUND', (i, 0), (i, 0), TILE_GREEN if k == 'green' else TILE_BLUE), ('LINEABOVE', (i, 0), (i, 0), 2, GREEN if k == 'green' else NAVY)]
        if i:
            cmds.append(('LINEBEFORE', (i, 0), (i, 0), 3, colors.white))
    t.setStyle(TableStyle(cmds))
    S.append(t)
    S.append(Spacer(1, 8))


def table(rows, widths, head=True, extra=None, align_right=()):
    data = []
    for ri, r in enumerate(rows):
        data.append([c if not isinstance(c, str) else Paragraph(c, HEAD if (head and ri == 0) else CELL) for c in r])
    t = Table(data, colWidths=widths, repeatRows=1 if head else 0)
    cmds = [('VALIGN', (0, 0), (-1, -1), 'MIDDLE'), ('TOPPADDING', (0, 0), (-1, -1), 4), ('BOTTOMPADDING', (0, 0), (-1, -1), 4), ('LEFTPADDING', (0, 0), (-1, -1), 5), ('RIGHTPADDING', (0, 0), (-1, -1), 5)]
    if head:
        cmds += [('BACKGROUND', (0, 0), (-1, 0), NAVY)]
    for i in range(1 if head else 0, len(rows)):
        if (i % 2 == 0) == bool(head):
            cmds.append(('BACKGROUND', (0, i), (-1, i), ROW_ALT))
    for c in align_right:
        cmds.append(('ALIGN', (c, 0), (c, -1), 'RIGHT'))
    t.setStyle(TableStyle(cmds + (extra or [])))
    return t


def g(t, color=GREEN):
    return f'<font name="{FB}" color="{color.hexval()}">{E(t)}</font>'


def downtime_cell(txt):
    low = txt.lower()
    return g(txt, GREEN) if low.startswith('none') and 'test' not in low else g(txt, ORANGE)


def card(S, num, title, badge, lines):
    """Lever card: navy bar with a badge on the right, three coloured label lines underneath."""
    head = Table([[Paragraph(f'<font name="{FB}" color="white" size="11">{num}. {E(title)}</font>', st('ch', leading=14)),
                   Paragraph(f'<font name="{FB}" color="white" size="9.5">{E(badge)}</font>', st('cb', alignment=2, leading=14))]], colWidths=[FW * .68, FW * .32])
    head.setStyle(TableStyle([('BACKGROUND', (0, 0), (0, 0), NAVY), ('BACKGROUND', (1, 0), (1, 0), NAVY), ('LEFTPADDING', (0, 0), (-1, -1), 8), ('RIGHTPADDING', (0, 0), (-1, -1), 8),
                              ('TOPPADDING', (0, 0), (-1, -1), 4), ('BOTTOMPADDING', (0, 0), (-1, -1), 5), ('VALIGN', (0, 0), (-1, -1), 'MIDDLE')]))
    rows = [[Paragraph(f'<font name="{FB}" color="{c.hexval()}">{E(lab)}</font> {txt}', st('cl', fontSize=9.5, leading=12.5))] for lab, txt, c in lines]
    body = Table(rows, colWidths=[FW])
    body.setStyle(TableStyle([('BACKGROUND', (0, 0), (-1, -1), CARD_BG), ('LEFTPADDING', (0, 0), (-1, -1), 8), ('RIGHTPADDING', (0, 0), (-1, -1), 8), ('TOPPADDING', (0, 0), (-1, -1), 2.5),
                              ('BOTTOMPADDING', (0, 0), (-1, -1), 2.5), ('BOX', (0, 0), (-1, -1), .5, RULE)]))
    S.append(KeepTogether([head, body, Spacer(1, 12)]))


def bullets(S, items):
    for t in items:
        S.append(Paragraph(t, BUL, bulletText='•'))


# ---------------------------------------------------------------- charts (reportlab vector, Carlito)
def _txt(d, x, y, t, size=8, color=INK, anchor='start', bold=False):
    d.add(String(x, y, str(t), fontName=FB if bold else F, fontSize=size, fillColor=color, textAnchor=anchor))


def hbar_chart(data, w=FW, fmt=lambda v: money(v), dark_n=None, bar_h=15, gap=7, label_w=150):
    """Horizontal bars, label left, value at the bar end. The first `dark_n` bars are dark blue, the rest light blue."""
    n = len(data)
    h = n * (bar_h + gap) + 24
    d = Drawing(w, h)
    mx = max([v for _, v in data] + [1])
    plot = w - label_w - 52
    for i in range(0, 6):
        x = label_w + plot * i / 5
        d.add(Line(x, 14, x, h - 4, strokeColor=colors.HexColor('#e3e8ee'), strokeWidth=.5))
        _txt(d, x, 3, fmt(mx * i / 5), 7, MUTED, 'middle')
    for i, (lab, v) in enumerate(data):
        y = h - 6 - (i + 1) * (bar_h + gap) + gap
        bw = max(1, plot * v / mx)
        d.add(Rect(label_w, y, bw, bar_h, fillColor=BAR_DARK if (dark_n is None or i < dark_n) else BAR_LIGHT, strokeColor=None))
        _txt(d, label_w - 6, y + 4.5, ch._fit(lab, 30), 8.5, INK, 'end')
        _txt(d, label_w + bw + 4, y + 4.5, fmt(v), 8, INK)
    return d


def col_chart(data, w=FW, h=190, fmt=lambda v: kmoney(v), colors_=None, label_h=22, legend=None):
    """Vertical bars; data = [(label, value, colour)] or grouped [(label, [(value, colour), ...])]."""
    d = Drawing(w, h)
    flat = [x for _, v, _c in data for x in ([v] if not isinstance(v, list) else [a for a, _ in v])]
    mx = max(flat + [1])
    top = 1.18 * mx
    x0, y0, ph = 44, label_h + 6, h - label_h - 24
    for i in range(0, 6):
        v = top * i / 5
        y = y0 + ph * i / 5
        d.add(Line(x0, y, w - 6, y, strokeColor=colors.HexColor('#e3e8ee'), strokeWidth=.5))
        _txt(d, x0 - 5, y - 2.5, fmt(v), 7.5, MUTED, 'end')
    slot = (w - x0 - 10) / len(data)
    for i, (lab, v, col) in enumerate(data):
        cx = x0 + slot * i + slot / 2
        vals = v if isinstance(v, list) else [(v, col)]
        bw = min(54, slot * .6 / len(vals))
        for j, (val, c) in enumerate(vals):
            bh = ph * val / top
            bx = cx - bw * len(vals) / 2 + j * bw
            d.add(Rect(bx, y0, bw - (2 if len(vals) > 1 else 0), bh, fillColor=c, strokeColor=None))
            _txt(d, bx + (bw - 2) / 2, y0 + bh + 3, fmt(val), 7.5, INK, 'middle', True)
        for k, ln in enumerate(str(lab).split('\n')):
            _txt(d, cx, y0 - 12 - 9 * k, ln, 8.5, INK, 'middle')
    if legend:
        lx = x0
        for lab, c in legend:
            d.add(Rect(lx, h - 11, 9, 9, fillColor=c, strokeColor=None))
            _txt(d, lx + 13, h - 9, lab, 8.5, INK)
            lx += 90
    return d


def grouped_hbar(data, w=FW, fmt=lambda v: money(v), legend=('Conservative', 'Optimistic'), label_w=150):
    """Per lever: a light green (conservative) and a dark green (optimistic) bar."""
    n = len(data)
    bh, gp = 9, 9
    h = n * (2 * bh + gp) + 34
    d = Drawing(w, h)
    mx = max([b for _, a, b in data] + [1])
    plot = w - label_w - 56
    for i in range(0, 6):
        x = label_w + plot * i / 5
        d.add(Line(x, 14, x, h - 20, strokeColor=colors.HexColor('#e3e8ee'), strokeWidth=.5))
        _txt(d, x, 3, fmt(mx * i / 5), 7, MUTED, 'middle')
    for i, (lab, a, b) in enumerate(data):
        y = h - 26 - (i + 1) * (2 * bh + gp) + gp
        d.add(Rect(label_w, y + bh, max(1, plot * a / mx), bh, fillColor=BAR_GREEN_L, strokeColor=None))
        d.add(Rect(label_w, y, max(1, plot * b / mx), bh, fillColor=BAR_GREEN, strokeColor=None))
        _txt(d, label_w - 6, y + bh - 2, ch._fit(lab, 30), 8.5, INK, 'end')
        _txt(d, label_w + plot * a / mx + 4, y + bh + 2, fmt(a), 7.5, INK)
        _txt(d, label_w + plot * b / mx + 4, y + 2, fmt(b), 7.5, INK, bold=True)
    for k, (lab, c) in enumerate(zip(legend, (BAR_GREEN_L, BAR_GREEN))):
        d.add(Rect(label_w + k * 90, h - 12, 9, 9, fillColor=c, strokeColor=None))
        _txt(d, label_w + k * 90 + 13, h - 10, lab, 8.5, INK)
    return d


# ---------------------------------------------------------------- chapters
class Ctx:
    def __init__(self, rec):
        self.rec, self.res = rec, rec['result']
        self.cost = self.res.get('cost_report') or {}
        self.sum = self.cost.get('sum') or {}
        cur = self.res['summary'].get('currency', 'USD')
        self.cur = '$' if cur == 'USD' else f'{cur} '
        self.customer = rec.get('customer') or 'the customer'
        try:
            self.when = dt.datetime.fromisoformat(str(rec.get('time'))[:19]).strftime('%B %Y')
        except Exception:
            self.when = dt.datetime.now().strftime('%B %Y')
        self.has_cost = bool(self.cost.get('has_cost') and self.cost.get('ops'))
        self.A = self.res.get('architecture') or {}
        sec = [f for f in self.res['findings'] if f['pillar'] == 'Security']
        self.sec = sorted(sec, key=lambda f: ({'High': 0, 'Medium': 1, 'Low': 2}.get(f['severity'], 3), -f['count']))
        self.chapters = []
        add = self.chapters.append
        add(('summary', 'Executive Summary', 'The size of the prize and the recommended approach'))
        if self.has_cost:
            add(('glance', 'Cost Saved at a Glance', 'Current vs optimised spend over 1 and 3 years'))
            add(('spend', 'Current Spend & Top Cost Drivers', 'Where the money goes and what drives it'))
            add(('levers', 'Savings Opportunities by Lever', f"{self.sum['n_ops']} opportunities across {len(self.sum['levers'])} levers"))
            add(('findings', 'Key Findings & Remediation', 'The biggest levers in detail'))
            add(('plan', 'Remediation Plan with Quantified Savings', f"All {self.sum['n_ops']} opportunities, monthly and annual saving"))
            if self.cost['reserved']['n']:
                add(('ri', 'Reserved Instance Analysis', f"{self.cost['reserved']['n']} VMs: pay-as-you-go vs 3-year reservation"))
            if self.cost['backup']['vaults'] or self.cost['backup']['unprotected_vms']:
                add(('backup', 'Backup & Data Protection Detail', 'Vaults, redundancy, cost and unprotected VMs'))
            if self.cost['apps']['n']:
                add(('apps', 'App Services: Consolidation & Reservations', f"{self.cost['apps']['n']} web apps across {self.cost['apps']['regions']} regions"))
            if self.cost['cleanup']['total']:
                add(('clean', 'Clean-up & Waste Removal', f"{self.cost['cleanup']['total']} candidates with no clear use"))
            add(('road', 'Implementation Roadmap', '90-day plan: quick wins first'))
            if self.cost['downtime']:
                add(('down', 'Downtime & Change-Window Plan', 'When downtime is needed, how long, and when to schedule it'))
        add(('arch', 'Proposed Architecture', 'Hub-and-spoke network design for the optimised estate'))
        add(('sec', 'Security Posture & Risk', 'Where the estate is exposed and what to fix first'))
        if (self.res.get('network') or {}).get('has_data') or self.A:
            add(('net', 'Network Flow & End-to-End Architecture', 'How traffic enters, moves inside and leaves, with every path traced'))
        if (self.A.get('foundry') or {}).get('has_data'):
            add(('foundry', 'AI Foundry: Connectivity & Security', 'How Foundry is connected and whether it is locked down'))
        if self.A.get('observability'):
            add(('obs', 'Guardrails & Observability', 'Logging, alerting, policy and protection coverage'))
        if (self.res.get('inventory') or {}).get('summary', {}).get('total'):
            add(('inv', 'Resource Inventory & Azure BOQ', 'Every resource with its SKU, and the BOQ for what runs today'))
        add(('reg', 'Findings Register', 'Every finding by pillar with the affected count'))
        add(('basis', 'Basis of Assessment & Next Steps', 'Assumptions, validation and approvals'))
        self.num = {k: i for i, (k, _, _) in enumerate(self.chapters, 1)}

    def n(self, k):
        return self.num[k]


class Band(Flowable):
    """Dark navy brand band with the Noventiq logo, drawn on the cover."""
    def __init__(self, w, h=34 * mm):
        super().__init__()
        self.width, self.height = w, h

    def wrap(self, aw, ah):
        return self.width, self.height

    def draw(self):
        cv = self.canv
        cv.setFillColor(colors.HexColor('#0c2345'))
        cv.rect(0, 0, self.width, self.height, stroke=0, fill=1)
        cv.setFillColor(colors.HexColor('#25aadd'))
        cv.rect(0, 0, self.width, 1.6 * mm, stroke=0, fill=1)
        try:
            lp = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'assets', 'noventiq_logo_white.png')
            cv.drawImage(lp, 8 * mm, self.height / 2 - 6.5 * mm + 1 * mm, height=13 * mm, width=13 * mm * 408 / 80, mask='auto')
        except Exception:
            cv.setFillColor(colors.white)
            cv.setFont(FB, 16)
            cv.drawString(8 * mm, self.height / 2 - 3, 'NOVENTIQ')


def cover(S, c):
    S.append(Band(FW))
    S.append(Spacer(1, 28 * mm))
    S.append(Paragraph(f'<font name="{FB}" size="9.5" color="{BLUE.hexval()}">{"&nbsp;&nbsp;&nbsp;".join(" ".join(E(w)) for w in c.customer.upper().split())}</font>', st('eb', leading=14)))
    S.append(Spacer(1, 10))
    S.append(Paragraph('Azure Well-Architected &amp; Cost Optimization Assessment' if c.has_cost else 'Azure Well-Architected Assessment', st('ct', fontName=FB, fontSize=29, leading=34, textColor=NAVY)))
    r = Table([['']], colWidths=[FW], rowHeights=[3])
    r.setStyle(TableStyle([('LINEABOVE', (0, 0), (-1, 0), 2, colors.HexColor('#25aadd'))]))
    S.append(r)
    s = c.sum
    if c.has_cost:
        S.append(Paragraph(f"Identifying and capturing {s['pct_cons']}–{s['pct_opt']}% savings on the Azure bill, and closing the security and architecture gaps, without re-architecting workloads", st('cs', fontSize=12.5, leading=17, textColor=MUTED, spaceBefore=6, spaceAfter=12)))
        tiles(S, [(kmoney(s['spend'], c.cur), 'current monthly Azure spend (last 30 days)', 'navy'), (f"{kmoney(s['net_cons'], c.cur)} – {kmoney(s['net_opt'], c.cur)}", 'net cost saved per month', 'green'),
                  (f"{kmoney(12 * s['net_cons'], c.cur)} – {kmoney(12 * s['net_opt'], c.cur)}", 'net cost saved per year', 'green')], big=21)
    else:
        S.append(Paragraph('Findings across reliability, security, cost, operations and performance, with the network traced end to end', st('cs', fontSize=12.5, leading=17, textColor=MUTED, spaceBefore=6, spaceAfter=12)))
        sm = c.res['summary']
        tiles(S, [(str(sm['findings']), 'findings', 'navy'), (str(sm['high']), 'high severity', 'navy'), (str(sm['resources']), 'resources analysed', 'green')], big=21)
    S.append(Spacer(1, 36 * mm))
    sm = c.res['summary']
    regions = (c.A.get('estate') or {}).get('regions')
    S.append(Paragraph('Scope', st('sc', fontName=FB, fontSize=9.5, textColor=NAVY, spaceAfter=2)))
    S.append(Paragraph(f"{sm['subscriptions']} subscription(s) · {sm['resources']} resources" + (f" · {regions} regions" if regions else ''), st('sd', fontSize=9, leading=12, textColor=MUTED)))
    S.append(Paragraph(f"Billing period: last 30 days · All figures in {sm.get('currency', 'USD')}" if c.has_cost else 'Read-only discovery through Azure Resource Graph, Advisor, Defender and Azure Monitor', st('sd', fontSize=9, leading=12, textColor=MUTED, spaceAfter=6)))
    S.append(Paragraph(c.when, st('dt', fontName=FB, fontSize=9.5, textColor=NAVY, spaceAfter=1)))
    S.append(Paragraph(f'Confidential – prepared for {E(c.customer)}', st('cf', fontName=FI, fontSize=8.5, textColor=MUTED)))
    S.append(PageBreak())


def contents(S, c):
    S.append(Paragraph('Contents', H1))
    r = Table([['']], colWidths=[FW], rowHeights=[3])
    r.setStyle(TableStyle([('LINEABOVE', (0, 0), (-1, 0), 2, GREEN)]))
    S.append(r)
    S.append(Spacer(1, 10))
    rows = []
    for i, (k, t, sub) in enumerate(c.chapters, 1):
        rows.append([Paragraph(f'<font name="{FB}" size="12" color="{NAVY.hexval()}">{i}</font>', st('n')), [Paragraph(f'<font name="{FB}" size="12" color="{NAVY.hexval()}">{E(t)}</font>', st('t', leading=14)),
                     Paragraph(f'<font color="{MUTED.hexval()}">{E(sub)}</font>', st('s', fontSize=9.5, leading=12))]])
    t = Table(rows, colWidths=[30, FW - 30])
    t.setStyle(TableStyle([('VALIGN', (0, 0), (-1, -1), 'TOP'), ('BOTTOMPADDING', (0, 0), (-1, -1), 6), ('LINEBELOW', (0, 0), (-1, -1), .4, RULE)]))
    S.append(t)
    S.append(PageBreak())


def ch_summary(S, c):
    h1(S, c.n('summary'), 'Executive Summary')
    s, res = c.sum, c.res
    sm = res['summary']
    hi = sm['high']
    if c.has_cost:
        top = [lv['name'].lower() for lv in s['levers'][:3]]
        callout(S, f'Bottom line: {c.customer}', f"can cut its Azure bill by {s['pct_cons']}–{s['pct_opt']}% through {', '.join(top[:-1])} and {top[-1]}, without re-architecting workloads. We identified {s['n_ops']} savings opportunities; {s['quick']} can be delivered in the first 30 days with low effort and low risk. The review also found {sm['findings']} Well-Architected findings, {hi} of them high severity.")
        tiles(S, [(f"{kmoney(s['net_cons'], c.cur)} – {kmoney(s['net_opt'], c.cur)}", 'net cost saved per month', 'green'), (f"{kmoney(12 * s['net_cons'], c.cur)} – {kmoney(12 * s['net_opt'], c.cur)}", 'net cost saved per year', 'green'),
                  (f"{s['pct_cons']}–{s['pct_opt']}%", 'reduction in the monthly bill (conservative – optimistic)', 'green')], widths=[FW * .31, FW * .33, FW * .36], big=21)
        tiles(S, [(money(s['spend'], c.cur), 'current monthly spend (last 30 days)', 'blue'), (kmoney(12 * s['spend'], c.cur), 'annual run-rate at current spend', 'blue'), (money(s['opt_spend_opt'], c.cur), f"optimised monthly spend (optimistic), down from {money(s['spend'], c.cur)}", 'blue'),
                  (str(sm['resources']), f"resources analysed across {sm['subscriptions']} subscription(s)", 'blue')], big=20)
        S.append(Paragraph('Recommended remediation approach', H2))
        q = [o['area'] for o in c.cost['ops'] if o['phase'] == 0][:4]
        bl = [f"<b>Quick wins first:</b> {E(', '.join(q))}."] if q else []
        if any(o['lever'] == 'commit' for o in c.cost['ops']):
            bl.append('<b>Then commit</b> to move steady-state VMs to Reserved Instances or a Compute Savings Plan after rightsizing.')
        if any(o['lever'] == 'backup' for o in c.cost['ops']):
            bl.append('<b>Re-tier backup:</b> change backup redundancy and retention; backup is one of the largest meters on the bill.')
        bl.append('<b>Close the security gaps in parallel:</b> the high-severity findings in chapter %d need owners and dates, not budget.' % c.n('sec'))
        S.append(Paragraph('Start with low-risk quick wins, then commit steady-state workloads once they are rightsized, and fix the high-severity security findings alongside:', BODY))
        bullets(S, bl)
        S.append(Spacer(1, 6))
        S.append(Paragraph(f"Net savings are shown after removing a {int(wc.OVERLAP * 100)}% overlap between the compute levers (Reservations, Hybrid Benefit and rightsizing all act on the same VM spend), so the headline numbers are not double counted." + (' Savings are also capped at 85% of spend.' if s.get('capped') else ''), BODY))
        S.append(Paragraph(f"Downtime: {s['nodown_n']} of the {s['n_ops']} actions need no downtime and account for up to {kmoney(s['nodown_opt'], c.cur)} of the monthly saving. " + (f"The other {s['win_n']} fit short, planned change windows (see chapter {c.n('down')})." if s['win_n'] and 'down' in c.num else 'No change windows are needed.'), BODY))
    else:
        callout(S, 'Bottom line:', f"{sm['findings']} findings across the five pillars, {hi} of them high severity. Cost data was not available for this run, so savings are not quantified.")
        tiles(S, [(str(sm['findings']), 'findings', 'navy'), (str(hi), 'high severity', 'navy'), (str(sm['resources']), 'resources', 'green'), (str(sm['subscriptions']), 'subscriptions', 'blue')])
    sc = res['scores']
    S.append(Paragraph('Well-Architected scorecard', H2))
    S.append(table([['Pillar', 'Score', 'Rating', 'Findings', 'High']] + [[k, f"{v['score']}", v['rating'], str(v['findings']), str(v['high'])] for k, v in sc.items()], [FW * .34, FW * .12, FW * .22, FW * .16, FW * .16],
                   extra=[('TEXTCOLOR', (0, 0), (-1, -1), INK)]))
    S.append(PageBreak())


def ch_glance(S, c):
    s = c.sum
    h1(S, c.n('glance'), 'Cost Saved at a Glance', f"The same workloads can run for <b>{money(s['opt_spend_opt'], c.cur)} – {money(s['opt_spend_cons'], c.cur)}</b> per month instead of {money(s['spend'], c.cur)}.")
    S.append(Paragraph('Monthly spend current vs optimised', H3))
    S.append(col_chart([('Current', s['spend'], BAR_DARK), ('Optimised\n(conservative)', s['opt_spend_cons'], BAR_GREEN_L), ('Optimised\n(optimistic)', s['opt_spend_opt'], BAR_GREEN)], fmt=lambda v: money(v, c.cur), h=210))
    S.append(Paragraph(f"Net = gross savings of all {s['n_ops']} opportunities less {int(wc.OVERLAP * 100)}% overlap on compute levers.", NOTE))
    rows = [['Cost saved', 'Conservative', 'Optimistic'], ['Per month (net)', money(s['net_cons'], c.cur), money(s['net_opt'], c.cur)], ['Per year', money(12 * s['net_cons'], c.cur), money(12 * s['net_opt'], c.cur)],
            ['Over 3 years', kmoney(36 * s['net_cons'], c.cur), kmoney(36 * s['net_opt'], c.cur)], ['Reduction in the monthly bill', f"{s['pct_cons']}%", f"{s['pct_opt']}%"],
            ['Optimised monthly spend', money(s['opt_spend_cons'], c.cur), money(s['opt_spend_opt'], c.cur)]]
    S.append(table(rows, [FW * .5, FW * .25, FW * .25], align_right=(1, 2)))
    S.append(Paragraph('3-year view = monthly saving × 36 on the current 30-day baseline.', NOTE))
    S.append(PageBreak())


def ch_spend(S, c):
    k = c.cost
    h1(S, c.n('spend'), 'Current Spend & Top Cost Drivers', 'Where the money goes: spend by category over the last 30 days, and the monthly trend.')
    cats = k['categories'][:9]
    S.append(Paragraph('Spend by category (per 30 days)', H3))
    S.append(hbar_chart(cats, fmt=lambda v: money(v, c.cur), dark_n=5))
    tr = k['trend']
    if len(tr) >= 2:
        S.append(Paragraph('Total monthly spend', H3))
        mn = {'01': 'Jan', '02': 'Feb', '03': 'Mar', '04': 'Apr', '05': 'May', '06': 'Jun', '07': 'Jul', '08': 'Aug', '09': 'Sep', '10': 'Oct', '11': 'Nov', '12': 'Dec'}
        S.append(col_chart([(mn.get(t['month'][5:7], t['month']) + ('\nspike' if t['spike'] else ''), t['cost'], colors.HexColor('#e08a00') if t['spike'] else BAR_DARK) for t in tr], fmt=lambda v: kmoney(v, c.cur), h=170))
    tot = sum(v for _, v in k['categories']) or 1
    top5 = sum(v for _, v in cats[:5])
    callout(S, 'Insight:', f"The top five categories ({', '.join(n for n, _ in cats[:5])}) make up {round(100 * top5 / tot)}% of the bill, so that is where optimisation starts.", BLUE, colors.HexColor('#eef8ff'))
    tb = []
    if len(tr) >= 2:
        sp = [t for t in tr if t['spike']]
        if sp:
            tb.append(f"<b>Spend spiked in {sp[0]['month']} to {money(sp[0]['cost'], c.cur)}</b>, well above the other months: an anomaly to investigate.")
        tb.append(f"Spend moved from {money(tr[0]['cost'], c.cur)} in {tr[0]['month']} to {money(tr[-1]['cost'], c.cur)} in {tr[-1]['month']} ({round(100 * (tr[-1]['cost'] - tr[0]['cost']) / max(1, tr[0]['cost'])):+d}%).")
    if cats:
        tb.insert(0, f"<b>{E(cats[0][0])}</b> is the largest category at {round(100 * cats[0][1] / tot)}% of spend.")
    if tb:
        S.append(Paragraph('Key trends', H2))
        bullets(S, tb)
    S.append(PageBreak())
    tm = k['top_meters']
    if tm:
        S.append(Paragraph('Top 10 cost drivers', H2))
        S.append(Paragraph('Ranked by charge over the last 30 days; each driver is linked to the remediation that unlocks its saving.', BODY))
        rows = [['#', 'Service / meter', 'Category', 'Cost', '% of spend']] + [[str(i), E(m['meter']), E(m['category']), money(m['cost'], c.cur), f"{m['pct']}%"] for i, m in enumerate(tm, 1)]
        S.append(table(rows, [FW * .06, FW * .5, FW * .18, FW * .12, FW * .14], align_right=(3, 4)))
        tot10 = sum(m['cost'] for m in tm)
        callout(S, 'Takeaway:', f"These {len(tm)} meters cost {money(tot10, c.cur)} in 30 days, {round(100 * tot10 / max(1, c.sum['spend']))}% of the total bill. A small number of meters drives most of the cost, so a focused plan delivers most of the savings quickly.", BLUE, colors.HexColor('#eef8ff'))
    S.append(PageBreak())


def ch_levers(S, c):
    s = c.sum
    top2 = s['levers'][:2]
    h1(S, c.n('levers'), 'Savings Opportunities by Lever', f"The {s['n_ops']} opportunities group into {len(s['levers'])} savings levers." + (f" {top2[0]['name']} and {top2[1]['name']} are the two largest, together worth up to {money(top2[0]['opt'] + top2[1]['opt'], c.cur)} per month." if len(top2) > 1 else ''))
    S.append(Paragraph('Monthly cost saved by lever (conservative vs optimistic)', H3))
    S.append(grouped_hbar([(lv['name'], lv['cons'], lv['opt']) for lv in s['levers']], fmt=lambda v: money(v, c.cur)))
    S.append(Paragraph('Cost saved summary', H3))
    rows = [['', 'Conservative', 'Optimistic'], ['Gross saving', money(s['gross_cons'], c.cur), money(s['gross_opt'], c.cur)], ['Less: overlap*', f"–{money(s['overlap_cons'], c.cur)}", f"–{money(s['overlap_opt'], c.cur)}"],
            ['<b>Net saved / month</b>', f"<b>{money(s['net_cons'], c.cur)}</b>", f"<b>{money(s['net_opt'], c.cur)}</b>"], ['Net saved / year', money(12 * s['net_cons'], c.cur), money(12 * s['net_opt'], c.cur)]]
    S.append(table(rows, [FW * .5, FW * .25, FW * .25], align_right=(1, 2)))
    S.append(Paragraph(f"* Reserved Instances, Hybrid Benefit and rightsizing act on the same VM spend, so the net total is reduced by {int(wc.OVERLAP * 100)}% of those levers to avoid double counting.", NOTE))
    S.append(PageBreak())


def ch_findings(S, c):
    h1(S, c.n('findings'), 'Key Findings & Remediation', 'What we found, what we recommend, the cost saved and the downtime needed for the biggest levers.')
    ops = c.cost['ops']
    tot_c = tot_o = 0
    shown = c.sum['levers'][:6]
    for i, lv in enumerate(shown, 1):
        mine = [o for o in ops if o['lever'] == lv['key']]
        top = mine[0]
        find = '; '.join(f"{E(o['title'])}" + (f" ({o['count']})" if o['count'] else '') for o in mine[:2])
        det = f" {E(top['basis'])}" if top['basis'] else ''
        dts = sorted({o['downtime'] for o in mine})
        none = all(d.lower().startswith('none') for d in dts)
        card(S, i, lv['name'], f"Saves {rng(lv['cons'], lv['opt'], c.cur)} / mo", [('Finding:', find + '.' + det, NAVY), ('Remediation:', E(top['action']), GREEN),
                                                                                  ('Downtime:', g('None — ' + ('billing, licence or clean-up changes' if lv['key'] in ('commit', 'license', 'cleanup', 'backup', 'network') else 'no service interruption') if none else '; '.join(dts), GREEN if none else ORANGE), BLUE)])
        tot_c += lv['cons']
        tot_o += lv['opt']
    callout(S, 'Impact:', f"These {len(shown)} levers alone save {money(tot_c, c.cur)} – {money(tot_o, c.cur)} per month (gross, before overlap adjustment).")
    S.append(PageBreak())


def ch_plan(S, c):
    ops = c.cost['ops']
    h1(S, c.n('plan'), 'Remediation Plan with Quantified Savings', f"All {len(ops)} opportunities, with the recommended remediation, the downtime required, and the monthly and annual saving. Ranges run from conservative to optimistic on the last 30 days of cost.")
    total_o = sum(o['opt'] for o in ops) or 1
    chunks = [ops[i:i + 11] for i in range(0, len(ops), 11)]
    for pi, ch_ in enumerate(chunks, 1):
        S.append(Paragraph(f"Part {pi}: " + (f"the {len(ch_)} largest opportunities" if pi == 1 else f"the remaining {len(ch_)} opportunities"), H2))
        rows = [['Area', 'Remediation (recommended action)', 'Downtime', 'Saved / month', 'Saved / year']]
        for o in ch_:
            rows.append([f"<b>{E(o['id'])}</b> {E(o['area'])}", E(o['action']), downtime_cell(o['downtime']), g(rng(o['cons'], o['opt'], c.cur)), g(f"up to {money(12 * o['opt'], c.cur)}")])
        S.append(table(rows, [FW * .19, FW * .37, FW * .14, FW * .15, FW * .15], align_right=(3, 4)))
        sc, so = sum(o['cons'] for o in ch_), sum(o['opt'] for o in ch_)
        if pi == 1 and len(chunks) > 1:
            callout(S, 'Impact:', f"These {len(ch_)} items save {money(sc, c.cur)} – {money(so, c.cur)} per month (gross), {round(100 * so / total_o)}% of all identified savings.")
            S.append(PageBreak())
    s = c.sum
    callout(S, f"Total cost saved (all {s['n_ops']}, net):", f"{money(s['net_cons'], c.cur)} – {money(s['net_opt'], c.cur)} per month · {money(12 * s['net_cons'], c.cur)} – {money(12 * s['net_opt'], c.cur)} per year (gross {money(s['gross_cons'], c.cur)} – {money(s['gross_opt'], c.cur)} less overlap on compute levers).")
    S.append(PageBreak())


def ch_ri(S, c):
    r = c.cost['reserved']
    h1(S, c.n('ri'), 'Reserved Instance Analysis: Virtual Machines', f"{r['running']} running VMs priced pay-as-you-go versus 1-year and 3-year Reserved Instances and Savings Plans.")
    tiles(S, [(money(r['running_payg'], c.cur), f"current monthly cost (PAYG) of {r['running']} running VMs", 'blue'), (money(r['tot']['ri3'], c.cur), 'projected monthly cost on 3-year RI', 'blue'), (money(r['save'], c.cur), f"saved per month on 3-year RI ({money(12 * r['save'], c.cur)} per year)", 'green'), (f"{r['pct']}%", 'average saving vs pay-as-you-go', 'green')], big=19)
    S.append(table([['Option', 'Monthly cost', 'Saved / month', 'Saved / year'],
                    ['Pay-as-you-go (today)', money(r['running_payg'], c.cur), '-', '-'],
                    ['1-year Reserved Instance', money(r['tot']['ri1'], c.cur), g(money(r['running_payg'] - r['tot']['ri1'], c.cur)), g(money(12 * (r['running_payg'] - r['tot']['ri1']), c.cur))],
                    ['3-year Reserved Instance', money(r['tot']['ri3'], c.cur), g(money(r['save'], c.cur)), g(money(12 * r['save'], c.cur))],
                    ] + ([['1-year Savings Plan', money(r['tot']['sp1'], c.cur), g(money(r['running_payg'] - r['tot']['sp1'], c.cur)), g(money(12 * (r['running_payg'] - r['tot']['sp1']), c.cur))],
                          ['3-year Savings Plan', money(r['tot']['sp3'], c.cur), g(money(r['save_sp3'], c.cur)), g(money(12 * r['save_sp3'], c.cur))]] if r.get('sp_any') else []), [FW * .4, FW * .2, FW * .2, FW * .2], align_right=(1, 2, 3)))
    S.append(Paragraph('Reservations give the deepest discount for a fixed size and region; a Savings Plan is more flexible if sizes or regions will change.', NOTE))
    if r['top']:
        S.append(Paragraph('Top VMs by monthly saving: PAYG vs 3-year RI', H3))
        S.append(col_chart([(x['name'][:12], [(x['payg'], BAR_DARK), (x['ri'], BAR_GREEN)], None) for x in r['top']], fmt=lambda v: money(v, c.cur), h=210, legend=[('PAYG', BAR_DARK), ('3-yr RI', BAR_GREEN)]))
        S.append(table([['VM', 'Size', 'PAYG / mo', '1-yr RI', '3-yr RI', '3-yr SP', 'Saved / mo (3-yr)']] + [[E(x['name']), E(x['size'] or ''), money(x['payg'], c.cur), money(x['ri1'] or 0, c.cur), money(x['ri3'] or 0, c.cur), (money(x['sp3'], c.cur) if x['sp3'] is not None else 'n/a'), g(money(x['save'], c.cur)) + ('' if x['priced'] else '*')] for x in r['rows'][:20]],
                       [FW * .22, FW * .2, FW * .12, FW * .1, FW * .1, FW * .1, FW * .16], align_right=(2, 3, 4, 5, 6)))
        S.append(Paragraph('* estimated with a flat discount because no list price was found for this size and region.', NOTE))
    S.append(Paragraph('Remediation', H2))
    bl = [f"Reserve only running 24x7 VMs: {r['running']} running VMs save {money(r['save'], c.cur)} per month ({money(12 * r['save'], c.cur)} per year) on 3-year reservations."]
    if r['stopped']:
        bl.append(f"Hold the {r['stopped']} stopped VMs (e.g. {E(', '.join(r['stopped_names'][:3]))}): decommission or confirm before committing.")
    bl.append('Rightsize first, then purchase at shared scope across subscriptions so the discount follows the VMs.')
    bullets(S, bl)
    callout(S, 'Note:', f"These savings overlap with the Commitment discounts lever and are not additive to the totals in this report. {E(r['basis'])}", BLUE, colors.HexColor('#eef8ff'))
    S.append(PageBreak())


def ch_backup(S, c):
    b = c.cost['backup']
    h1(S, c.n('backup'), 'Backup & Data Protection Detail', f"{b['vaults']} Recovery Services vault(s), {b['protected']} protected items, {b['unprotected_vms']} of {b['vms']} VMs without backup.")
    tiles(S, [(str(b['vaults']), 'Recovery Services vaults', 'blue'), (money(b['cost'], c.cur), 'vault cost per 30 days', 'blue'), (str(b['unprotected_vms']), 'VMs with no backup', 'blue'), (rng(b['cons'], b['opt'], c.cur) if b['opt'] else '-', 'potential saving per month', 'green')], big=19)
    if b['rows']:
        S.append(table([['Vault', 'Region', 'Storage', 'Protected', 'Cost / mo', 'Recommendation']] + [[E(r['name']), E(r['region']), E(r['redundancy']), E(f"{r['items']}" + (f" ({r['types']})" if r['types'] else '')), money(r['cost'], c.cur), E(r['rec'])] for r in b['rows'][:25]],
                       [FW * .16, FW * .1, FW * .12, FW * .17, FW * .1, FW * .35], align_right=(4,)))
    bl = []
    if b['unprotected_vms']:
        bl.append(f"<b>{b['unprotected_vms']} VMs have no backup</b>, e.g. {E(', '.join(b['unprotected_names'][:4]))}. Protect production first with an Azure Backup policy.")
    if b['failed']:
        bl.append(f"<b>{b['failed']} protected items report a failed or warning backup.</b> Fix these before relying on them for recovery.")
    bl.append('Storage redundancy cannot be changed on a vault that already protects items: create a new locally redundant vault, re-protect, then retire the old one once retention allows.')
    bl.append('Agree an RPO and retention matrix per workload; move long-term points to the archive tier.')
    S.append(Paragraph('Remediation', H2))
    bullets(S, bl)
    S.append(PageBreak())


def ch_apps(S, c):
    a = c.cost['apps']
    h1(S, c.n('apps'), 'App Services: Consolidation & Reservations', f"{a['n']} web apps across {a['regions']} regions, on {a['plans']} plan(s).")
    rows = [['App', 'Status', 'Region', 'Tier', 'Monthly', '3-yr RI / mo', 'Saved / mo']] + [[E(r['name']), E(r['status']), E(r['region']), E(r['tier']), money(r['cost'], c.cur), 'NA' if r['ri'] is None else money(r['ri'], c.cur), 'NA' if r['save'] is None else money(r['save'], c.cur)] for r in a['rows']]
    rows.append([g('Total', NAVY), '', '', '', g(money(a['total'], c.cur), NAVY), '', g(money(a['ri_save'], c.cur), NAVY)])
    S.append(table(rows, [FW * .22, FW * .12, FW * .14, FW * .12, FW * .13, FW * .14, FW * .13], align_right=(4, 5, 6)))
    if a['v3']:
        tiles(S, [(money(12 * a['ri_save'], c.cur), f"cost saved per year from 3-yr reservations on {a['v3']} Premium v3 apps", 'green')], widths=[FW * .5])
    S.append(Paragraph('Remediation', H2))
    bullets(S, [f"Consolidate the {a['n']} apps into fewer App Service plans, subject to compatibility and utilisation.", 'Right-tier: CPU analysis may show that Premium SKUs are not required.', 'Remove stopped apps if no longer needed.'])
    callout(S, 'Takeaway:', f"Reservations save {money(a['ri_save'], c.cur)} per month; consolidating plans first lowers hosting cost further.", BLUE, colors.HexColor('#eef8ff'))
    S.append(PageBreak())


def ch_clean(S, c):
    cl = c.cost['cleanup']
    h1(S, c.n('clean'), 'Clean-up & Waste Removal', 'Resources with no clear use. Validate with owners, then delete.')
    tiles(S, [(str(cl['total']), 'clean-up candidates identified', 'blue'), (str(cl['high']), 'high-confidence candidates (no evidence of use)', 'blue'), (money(cl['saving'], c.cur), f"up to this much saved per month ({money(12 * cl['saving'], c.cur)} per year)", 'green')])
    S.append(Paragraph('Clean-up candidates by category (count)', H3))
    S.append(hbar_chart([(r['label'], r['count']) for r in cl['rows']], fmt=lambda v: f'{v:,.0f}', dark_n=None))
    S.append(Paragraph('Remediation and cost saved', H2))
    S.append(table([['Candidates', 'Action', 'Cost saved']] + [[f"{r['count']} {E(r['label'].lower())}", E(r['action']), g(f"up to {money(r['saving'], c.cur)} / mo")] for r in cl['rows']], [FW * .3, FW * .5, FW * .2], align_right=(2,)))
    callout(S, 'Cost saved:', f"Clean-up saves up to {money(cl['saving'], c.cur)} per month ({money(12 * cl['saving'], c.cur)} per year). Confirm state in the portal and with the owner before deleting.")
    S.append(PageBreak())


def ch_road(S, c):
    ph = c.cost['phases']
    h1(S, c.n('road'), 'Implementation Roadmap', 'A 90-day plan: quick wins first, then optimisation, then governance.')
    S.append(Paragraph('Gross monthly cost saved per phase', H3))
    S.append(col_chart([(f"{p['tag'].replace('-', '–').lower().replace('days', ' days')}\n{p['name']}", [(p['cons'], BAR_GREEN_L), (p['opt'], BAR_GREEN)], None) for p in ph], fmt=lambda v: money(v, c.cur), h=190, legend=[('Conservative', BAR_GREEN_L), ('Optimistic', BAR_GREEN)]))
    cells = []
    for p, colr in zip(ph, (BAR_GREEN, BLUE, NAVY)):
        items = [Paragraph(f'<font name="{FB}" size="8" color="{BLUE.hexval()}">{"&nbsp;&nbsp;".join(" ".join(w) for w in p["tag"].replace("-", " - ").split())}</font>', st('pt', leading=11)), Paragraph(f'<font name="{FB}" size="13" color="{NAVY.hexval()}">{p["name"]}</font>', st('pn', leading=17))]
        for o in p['items'][:6]:
            items.append(Paragraph(f"{E(o['id'])} {E(o['area'])}", st('pb', fontSize=8.5, leading=11, leftIndent=9, bulletIndent=0), bulletText='•'))
        if len(p['items']) > 6:
            items.append(Paragraph(f"+ {len(p['items']) - 6} more items", st('pm', fontSize=8.5, leading=11, leftIndent=9, textColor=MUTED), bulletText='•'))
        if p['name'] == 'Govern':
            for t in ('Tagging and naming policy (Owner / Env / CostCentre)', 'Budgets and anomaly alerts on spend', 'Monthly FinOps review; re-baseline after 30 days'):
                items.append(Paragraph(t, st('pb', fontSize=8.5, leading=11, leftIndent=9, bulletIndent=0), bulletText='•'))
        items.append(Spacer(1, 4))
        items.append(Paragraph(f'<font name="{FB}" size="13" color="{GREEN.hexval()}">{rng(p["cons"], p["opt"], c.cur) if p["opt"] else "Sustained cost avoidance"}</font>', st('ps', leading=16)))
        items.append(Paragraph('gross monthly cost saved (cons. – opt.)', st('pl', fontSize=8, leading=10, textColor=MUTED)))
        cells.append(items)
    t = Table([cells], colWidths=[FW / 3] * 3)
    t.setStyle(TableStyle([('VALIGN', (0, 0), (-1, -1), 'TOP'), ('BOX', (0, 0), (0, 0), .6, RULE), ('BOX', (1, 0), (1, 0), .6, RULE), ('BOX', (2, 0), (2, 0), .6, RULE), ('LINEABOVE', (0, 0), (0, 0), 2, GREEN), ('LINEABOVE', (1, 0), (1, 0), 2, BLUE), ('LINEABOVE', (2, 0), (2, 0), 2, NAVY),
                           ('LEFTPADDING', (0, 0), (-1, -1), 8), ('RIGHTPADDING', (0, 0), (-1, -1), 8), ('TOPPADDING', (0, 0), (-1, -1), 8), ('BOTTOMPADDING', (0, 0), (-1, -1), 8)]))
    S.append(t)
    callout(S, 'Momentum:', f"Phase 1 alone can save up to {money(ph[0]['opt'], c.cur)} per month within 30 days, mostly with low effort and low risk.")
    S.append(PageBreak())


def ch_down(S, c):
    d, s = c.cost['downtime'], c.sum
    h1(S, c.n('down'), 'Downtime & Change-Window Plan', 'Where downtime is needed, how long it takes, and when to schedule it. Durations are estimated per resource.')
    tiles(S, [(f"{s['nodown_n']} of {s['n_ops']}", 'actions need no downtime', 'blue'), (f"up to {kmoney(s['nodown_opt'], c.cur)}", 'monthly saving from zero-downtime actions', 'green'), (str(s['win_n']), 'actions need a planned window', 'blue')])
    S.append(table([['Change', 'Impacted resources', 'Why downtime is needed', 'Est. downtime']] + [[E(r['change']), E(r['resources']), E(r['why']), g(r['down'], ORANGE)] for r in d], [FW * .22, FW * .28, FW * .32, FW * .18]))
    callout(S, 'Approach:', 'Run all downtime changes in off-business hours or weekend windows, with a backup or snapshot taken first and a rollback plan agreed.', BLUE, colors.HexColor('#eef8ff'))
    S.append(PageBreak())


def ch_arch(S, c):
    import waf_topology
    tp = c.res.get('topology') or {}
    h1(S, c.n('arch'), 'Proposed Architecture', 'The diagram shows the recommended hub-and-spoke network topology. Shared connectivity and security services sit in a central hub, and each workload tier runs in its own peered spoke.')
    state = tp.get('state')
    if state:
        S.append(Paragraph(f"<b>Current state:</b> {E(state)}" + (f" ({tp.get('vnets', 0)} virtual networks)" if tp.get('vnets') is not None else '') + '.', BODY))
    S.append(Paragraph('Azure hub-and-spoke network topology', H3))
    S.append(waf_topology.draw_pdf(waf_topology.target_shapes(), FW))
    S.append(Paragraph('Recommended hub-and-spoke topology: shared services in the hub, workloads in peered spokes.', NOTE))
    S.append(Paragraph('Key design points', H2))
    bullets(S, ['<b>Hub VNet (Connectivity):</b> Application Gateway with WAF handles inbound HTTPS from the Internet, and Azure Firewall inspects traffic centrally, including outbound traffic to the Internet.',
                '<b>Spoke VNets:</b> one spoke per workload tier (application, compute, data); each spoke is peered to the hub and can sit in its own subscription.',
                '<b>Controlled routing:</b> user-defined routes send spoke traffic to the Azure Firewall, and an NSG protects each subnet.',
                '<b>Private PaaS access:</b> private endpoints and Private Link connect workloads to storage, databases and AI services without public exposure.',
                '<b>Resilience and governance in every spoke:</b> Recovery Services Vault backup, Key Vault, Azure Monitor and Log Analytics, Defender for Cloud and Azure Policy.'])
    ck = tp.get('checks') or []
    if ck:
        S.append(Paragraph('Hub-and-spoke readiness of the current network', H2))
        S.append(table([['Check', 'Result', 'Detail']] + [[E(x['check']), g('Yes', GREEN) if x['ok'] else g('No', RED), E(x['detail'])] for x in ck], [FW * .45, FW * .1, FW * .45]))
    S.append(PageBreak())


def sev_tag(sv):
    return {'High': RED, 'Medium': ORANGE, 'Low': MUTED}.get(sv, MUTED)


def ch_sec(S, c):
    res, sm = c.res, c.res['summary']
    h1(S, c.n('sec'), 'Security Posture & Risk', 'Where the estate is exposed and what to fix first.')
    sec = c.sec
    n_hi = sum(1 for f in sec if f['severity'] == 'High')
    nd = c.A.get('node_counts') or {}
    tiles(S, [(str(res['scores'].get('Security', {}).get('score', '-')), 'security score (0-100)', 'navy'), (str(len(sec)), 'security findings', 'blue'), (str(n_hi), 'high severity', 'blue'), (str(nd.get('public', '-')), 'resources reachable from the Internet', 'blue')], big=22)
    pil = {}
    for f in res['findings']:
        p = pil.setdefault(f['pillar'], {'High': 0, 'Medium': 0, 'Low': 0})
        p[f['severity']] = p.get(f['severity'], 0) + 1
    S.append(ch.stacked_pillars(pil, {k: v['score'] for k, v in res['scores'].items()}, FW, 150))
    S.append(Paragraph('Highest-risk security findings', H2))
    for i, f in enumerate(sec[:8], 1):
        its = f['items'][:3]
        det = '; '.join(E(x['name']) for x in its) + (f" and {f['count'] - len(its)} more" if f['count'] > len(its) else '')
        card(S, i, f['title'], f"{f['severity']} · {f['count']} affected", [('Finding:', f"{E(det)}. " + E(its[0]['detail'] if its and its[0].get('detail') else ''), NAVY), ('Remediation:', E(f['recommendation']), GREEN), ('Source:', E(f.get('source') or 'Rule'), BLUE)])
    rest = sec[8:30]
    if rest:
        S.append(Paragraph('Other security findings', H2))
        S.append(table([['Finding', 'Severity', 'Affected', 'Recommendation']] + [[E(f['title']), g(f['severity'], sev_tag(f['severity'])), str(f['count']), E(f['recommendation'][:150])] for f in rest], [FW * .34, FW * .1, FW * .09, FW * .47]))
    S.append(PageBreak())


def ch_net(S, c):
    net, A = c.res.get('network') or {}, c.A
    h1(S, c.n('net'), 'Network Flow & End-to-End Architecture', 'How traffic enters, moves inside and leaves the estate, with the path of each workload traced to its data service.')
    nd = A.get('node_counts')
    if nd:
        S.append(Paragraph(f"{nd['total']} entry-capable resources were mapped. <b>{nd['public']}</b> are reachable from the Internet, {nd['restricted']} are public but restricted by firewall rules, {nd['private']} are private (public access off) and {nd['internal']} are internal only. {nd['private_endpoints']} private endpoints connect services over the Microsoft backbone.", BODY))
        S.append(ch.architecture(A['diagram'], FW))
        S.append(Paragraph('Red: directly reachable from the Internet. Amber: partly public, or an edge service that is public by design. Green: private. Arrow labels show how many connections from a group to a data service are private or public, from private endpoints, DNS links, routes and firewall rules.', NOTE))
    st_ = net.get('stats') or {}
    if st_:
        tiles(S, [(str(st_.get('vnets', 0)), 'virtual networks', 'blue'), (str(st_.get('private_flows', 0)), 'paths over private endpoints', 'green'), (str(st_.get('public_flows', 0)), 'paths over a public endpoint', 'blue'), (str(st_.get('subnets_without_inspection', 0)), 'subnets leaving without inspection', 'blue')], big=20)
        if net.get('note'):
            S.append(Paragraph(E(net['note']), NOTE))
    iss = net.get('issues') or []
    if iss:
        S.append(Paragraph('Network issues', H2))
        S.append(table([['Severity', 'Issue', 'Where', 'Fix']] + [[g(i['sev'], sev_tag(i['sev'])), E(i['title']), E(i['item'][:120]), E(i['fix'])] for i in iss[:20]], [FW * .1, FW * .3, FW * .25, FW * .35]))
    fl = [f for f in (net.get('flows') or [])]
    if fl:
        for fi, f in enumerate(fl[:4]):
            S.append(KeepTogether(([Paragraph('Traced paths: who talks to whom, and through what', H2)] if fi == 0 else []) + [Paragraph(f"<b>{E(f['client'])}</b> to <b>{E(f['target'])}</b>: {E(f['verdict'])} (risk {E(f['risk'])})", st('fh', fontSize=9.5, leading=12, spaceBefore=6)), ch.flow(f, FW)]))
        if len(fl) > 4:
            S.append(Paragraph('Other traced paths', H3))
            S.append(table([['Client', 'Target', 'Verdict', 'Risk']] + [[E(f['client'][:60]), E(f['target']), E(f['verdict']), g(f['risk'], sev_tag(f['risk']))] for f in fl[4:40]], [FW * .32, FW * .22, FW * .36, FW * .1]))
    eg = net.get('egress') or []
    if eg:
        S.append(Paragraph('How each subnet reaches the Internet', H2))
        S.append(table([['VNet / subnet', 'NSG', 'Route table', 'Outbound path', 'Inspected']] + [[E(f"{e['vnet']} / {e['subnet']}"), E(e['nsg']), E(e['route_table']), E(e['egress'][:110]), g('Yes', GREEN) if e['inspected'] else g('No', RED)] for e in eg[:40]], [FW * .22, FW * .12, FW * .13, FW * .43, FW * .1]))
    rts = net.get('route_tables') or []
    if rts:
        S.append(Paragraph('User-defined routes (UDR)', H2))
        S.append(table([['Route table', 'Routes', 'Attached to']] + [[E(r['name']), E('; '.join(r['routes'])[:160]), E(', '.join(r['subnets'])[:120] or 'none')] for r in rts[:20]], [FW * .22, FW * .45, FW * .33]))
    if A.get('endpoints'):
        S.append(Paragraph('Endpoint inventory by service', H2))
        S.append(table([['Service', 'Total', 'Public', 'Restricted', 'Private', 'Private endpoints']] + [[E(e['type']), str(e['total']), g(str(e['Public']), RED) if e['Public'] else '0', str(e['Restricted']), str(e['Private']), str(e['private_endpoints'])] for e in A['endpoints'][:40]], [FW * .34, FW * .1, FW * .1, FW * .14, FW * .1, FW * .22]))
    es = A.get('estate')
    if es and es.get('matrix') and es['subscriptions'] > 0:
        S.append(Paragraph(f"Estate: {es['resources']} resources, {es['subscriptions']} subscription(s), {es['regions']} region(s)", H2))
        regs = es['region_names'][:6]
        S.append(table([['Subscription', 'Resources'] + regs] + [[E(m['sub']), str(m['total'])] + [str(x or '') for x in m['cells'][:6]] for m in es['matrix'][:25]], [FW * .18, FW * .12] + [FW * .70 / max(1, len(regs))] * len(regs), align_right=tuple(range(1, 2 + len(regs)))))
        if es['cross_region_peerings']:
            S.append(Paragraph('Cross-region VNet peerings: ' + E('; '.join(es['cross_region_peerings'][:6])), NOTE))
    S.append(PageBreak())


def ch_foundry(S, c):
    F_ = c.A['foundry']
    h1(S, c.n('foundry'), 'AI Foundry: Connectivity & Security', 'How Foundry is connected, whether the data path is private, and whether it is locked down.')
    hi = sum(1 for x in F_['accounts'] + F_['hubs'] if x['risk'] == 'High')
    tiles(S, [(str(len(F_['accounts'])), 'Foundry / AI service resources', 'blue'), (str(len(F_['hubs'])), 'Foundry hubs / ML workspaces', 'blue'), (str(hi), 'at high risk', 'blue')])
    for x in F_['accounts'] + F_['hubs']:
        lbl = x.get('label') or 'Foundry hub / ML workspace'
        S.append(Paragraph(f"{E(x['name'])} <font name='{F}' size='9' color='{MUTED.hexval()}'>({E(lbl)}, {E(x['region'])}) risk </font><font name='{FB}' size='9' color='{sev_tag('High' if x['risk'] == 'High' else 'Medium' if x['risk'] == 'Medium' else 'Low').hexval()}'>{x['risk']}</font>", H3))
        rows = [['Check', 'Result', 'Detail']] + [[E(k['name']), g('Pass', GREEN) if k['ok'] else g('Fail', RED), E(k['detail'])] for k in x['checks']]
        rows += [[E('Linked ' + l['type']), E(l['exposure']), E(l['name'] + (': ' + l['how'] if l['how'] else ''))] for l in x.get('links', [])]
        S.append(table(rows, [FW * .28, FW * .12, FW * .6]))
        if x.get('projects') or x.get('deployments'):
            S.append(Paragraph('Projects: ' + E(', '.join(x['projects']) or 'none') + '. Model deployments: ' + E(', '.join(f"{d['name']} ({d['model']})" for d in x['deployments'][:8]) or 'none') + '.', NOTE))
    S.append(PageBreak())


def ch_obs(S, c):
    ob = c.A['observability']
    h1(S, c.n('obs'), 'Guardrails & Observability', 'Whether the estate can be seen, alerted on and governed: logging, flow logs, alerts, policy and protection coverage.')
    S.append(Paragraph('Coverage by control', H3))
    S.append(hbar_chart([(r['check'].split(' (')[0], r['pct']) for r in ob], fmt=lambda v: f'{v:.0f}%', dark_n=None, label_w=190))
    rows = [['Control', 'Coverage', 'Detail', 'How to close the gap']]
    ex = []
    for i, r in enumerate(ob, 1):
        rows.append([E(r['check']), g(f"{r['pct']}%", {'good': GREEN, 'warn': ORANGE, 'bad': RED}[r['state']]), E(r['detail']), E(r['fix'])])
    S.append(table(rows, [FW * .27, FW * .1, FW * .25, FW * .38]))
    S.append(PageBreak())


def ch_inv(S, c):
    import os
    iv = c.res['inventory']
    sm = iv['summary']
    h1(S, c.n('inv'), 'Resource Inventory & Azure BOQ', f"{sm['total']} resources in {sm['subscriptions']} subscription(s) and {len(sm['regions'])} region(s); {sm['with_sku']} carry a SKU or size.")
    tiles(S, [(str(sm['total']), 'resources captured', 'blue'), (str(sm['with_sku']), 'with a SKU / size', 'blue'), (str(len(sm['by_type'])), 'service types', 'blue'), (str(sm['subscriptions']), 'subscriptions', 'blue')], big=19)
    S.append(Paragraph('Resources by service', H2))
    S.append(table([['Service', 'Resources', 'With SKU', 'Cost / 30 days']] + [[E(x['type']), str(x['count']), str(x['with_sku']), money(x['cost_30d'], c.cur)] for x in sm['by_type'][:20]], [FW * .46, FW * .16, FW * .16, FW * .22], align_right=(1, 2, 3)))
    S.append(Paragraph('Most common SKUs and sizes', H2))
    S.append(table([['Service', 'SKU / size', 'Tier', 'Count', 'Cost / 30 days']] + [[E(x['type']), E(x['sku']), E(x['tier']), str(x['count']), money(x['cost_30d'], c.cur)] for x in sm['by_sku'][:30]], [FW * .26, FW * .3, FW * .14, FW * .1, FW * .2], align_right=(3, 4)))
    bs = {}
    try:
        import waf_assessment
        bs = waf_assessment.boq_status(c.rec['id'])
    except Exception:
        pass
    S.append(Paragraph('Azure BOQ for the existing workloads', H2))
    base = (os.environ.get('CCC_PUBLIC_URL') or 'https://cloud-command-center.icyhill-ea3b0d83.uaenorth.azurecontainerapps.io').rstrip('/')
    if bs.get('status') == 'done':
        cur = '$' if bs['currency'] == 'USD' else bs['currency'] + ' '
        tiles(S, [(str(bs['lines']), 'priced BOQ lines', 'blue'), (money(bs['monthly_payg'], cur), 'per month, pay-as-you-go', 'blue'), (money(bs['monthly_rec'], cur), 'per month, recommended mix', 'green')], big=19)
        link = f"{base}/ai/waf/boq?id={c.rec['id']}&amp;f="
        bullets(S, [f'<a href="{link}boq.xlsx" color="#0a408b">Download the BOQ workbook (Excel)</a> and <a href="{link}boq.html" color="#0a408b">open the BOQ page</a>. Sign in to Cloud Command Center first.',
                    'Prices are Microsoft public list prices from the Azure Retail Prices API. EA, CSP and negotiated discounts and taxes are not applied.',
                    'Resources with no list-price mapping are carried at their actual billed cost for the last 30 days, so the BOQ total ties back to real spend.'])
    else:
        bullets(S, [f"The BOQ for these workloads is built from the Resource inventory sheet. Open the assessment in Cloud Command Center and press <b>Build Azure BOQ</b>: {base}/waf-assessment"])
    S.append(PageBreak())


def ch_reg(S, c):
    h1(S, c.n('reg'), 'Findings Register', 'Every finding by pillar with the number of affected resources. The Excel file lists each affected resource.')
    for pil in ('Reliability', 'Security', 'Cost Optimization', 'Operational Excellence', 'Performance Efficiency'):
        fs = [f for f in c.res['findings'] if f['pillar'] == pil]
        if not fs:
            continue
        S.append(Paragraph(f"{pil} ({len(fs)})", H2))
        S.append(table([['Finding', 'Area', 'Severity', 'Affected', 'Est. saving / mo']] + [[E(f['title']), E(f['area']), g(f['severity'], sev_tag(f['severity'])), str(f['count']), money(f['saving'], c.cur) if f['saving'] else ''] for f in fs[:60]], [FW * .46, FW * .17, FW * .1, FW * .09, FW * .18], align_right=(3, 4)))
    S.append(PageBreak())


def ch_basis(S, c):
    sm = c.res['summary']
    h1(S, c.n('basis'), 'Basis of Assessment & Next Steps', 'Savings and findings are indicative, based on read-only discovery, and are to be validated with the customer before implementation.')
    S.append(Paragraph('Basis of assessment', H2))
    bl = [f"Scope: {sm['subscriptions']} subscription(s), {sm['resources']} resources; read-only access (Reader, Security Reader, Cost Management Reader).",
          f"Cost basis: billed charges for the last 30 days{', trend over recent months' if (c.cost.get('trend') or []) else ''}; {sm.get('currency', 'USD')}.",
          'Ranges: each opportunity carries a conservative and an optimistic value; the conservative figure reflects items that still need validation.',
          f"Overlap: net savings exclude a {int(wc.OVERLAP * 100)}% overlap between the compute levers (Reserved Instances, Hybrid Benefit, rightsizing)." if c.has_cost else 'Cost data was not part of this run.',
          f"Reserved Instance and App Service reservation figures use typical 3-year discounts; confirm with Azure pricing before purchase." if c.has_cost else '',
          f"Idle and unused resources are judged from {sm.get('metrics_read', 0)} resources' Azure Monitor metrics (up to 90 days), the Activity Log and disk ownership dates.",
          'Network paths are inferred from the configuration: private endpoints, DNS links, peerings, routes and firewall rules. Observed traffic needs flow logs.',
          'Resource findings are rule-based on the inventory; confirm state in the portal before deletion.']
    bullets(S, [E(x) for x in bl if x])
    for w in (c.res.get('warnings') or [])[:8]:
        S.append(Paragraph('Note: ' + E(w), NOTE))
    S.append(Paragraph('Next steps', H2))
    steps = []
    if c.has_cost:
        if any(o['lever'] == 'license' for o in c.cost['ops']):
            steps.append('Confirm Windows Server and SQL licence entitlements (Software Assurance) for Hybrid Benefit')
        if any(o['lever'] == 'backup' for o in c.cost['ops']):
            steps.append('Agree the backup RPO and retention matrix and vault redundancy per workload')
        steps += ['Validate VM utilisation and classify production versus non-production', 'Owner sign-off on the clean-up list; execute the 0–30 day quick wins']
        if any(o['lever'] == 'commit' for o in c.cost['ops']):
            steps.append('Purchase Reserved Instances or a Savings Plan after rightsizing')
    steps += ['Assign owners and dates to every high-severity security finding', 'Enable flow logs, alerting and Defender plans where coverage is below target']
    S.append(table([['#', 'Action']] + [[str(i), E(t)] for i, t in enumerate(steps, 1)], [FW * .07, FW * .93]))
    if c.has_cost:
        callout(S, 'Our ask:', 'Approve the 30-day quick-win plan and nominate owners so savings start in the next billing cycle. Re-baseline after 30 days using Azure Cost Management.')


# ---------------------------------------------------------------- document
def build_pdf(rec):
    import io
    c = Ctx(rec)
    buf = io.BytesIO()

    def hdr_ftr(cv, doc):
        cv.saveState()
        cv.setFont(F, 8.5)
        cv.setFillColor(MUTED)
        cv.drawString(LM, PAGE_H - 12 * mm, f"{c.customer} | Azure Well-Architected & Cost Optimization Assessment" if len(c.customer) < 30 else 'Azure Well-Architected & Cost Optimization Assessment')
        cv.drawRightString(PAGE_W - RM, PAGE_H - 12 * mm, c.when)
        cv.setStrokeColor(RULE)
        cv.setLineWidth(.5)
        cv.line(LM, PAGE_H - 14 * mm, PAGE_W - RM, PAGE_H - 14 * mm)
        cv.line(LM, 14 * mm, PAGE_W - RM, 14 * mm)
        cv.drawString(LM, 9.5 * mm, f'Noventiq | Seven Seas Technology  ·  Confidential – prepared for {c.customer}')
        cv.drawRightString(PAGE_W - RM, 9.5 * mm, f'Page {doc.page}')
        cv.restoreState()

    doc = BaseDocTemplate(buf, pagesize=A4, leftMargin=LM, rightMargin=RM, topMargin=22 * mm, bottomMargin=18 * mm, title='Azure Well-Architected & Cost Optimization Assessment', author='Cloud Command Center')
    fr = Frame(LM, 18 * mm, FW, PAGE_H - 40 * mm, id='f', leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
    doc.addPageTemplates([PageTemplate(id='cover', frames=[Frame(LM, 15 * mm, FW, PAGE_H - 30 * mm, leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)], onPage=lambda cv, d: None, autoNextPageTemplate='main'),
                          PageTemplate(id='main', frames=[fr], onPage=hdr_ftr)])
    S = []
    cover(S, c)
    contents(S, c)
    fns = {'summary': ch_summary, 'glance': ch_glance, 'spend': ch_spend, 'levers': ch_levers, 'findings': ch_findings, 'plan': ch_plan, 'ri': ch_ri, 'backup': ch_backup, 'apps': ch_apps, 'clean': ch_clean, 'road': ch_road, 'down': ch_down,
           'arch': ch_arch, 'sec': ch_sec, 'net': ch_net, 'foundry': ch_foundry, 'obs': ch_obs, 'inv': ch_inv, 'reg': ch_reg, 'basis': ch_basis}
    for k, _, _ in c.chapters:
        try:
            fns[k](S, c)
        except Exception as exc:
            S.append(Paragraph(f'This chapter could not be drawn: {E(str(exc)[:160])}', NOTE))
            S.append(PageBreak())
    while S and isinstance(S[-1], PageBreak):
        S.pop()
    doc.build(S)
    return buf.getvalue()
