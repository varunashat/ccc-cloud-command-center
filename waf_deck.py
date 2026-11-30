"""Executive presentation for the customer's CEO, built on the Noventiq PPT template 2026 (its layouts, fonts, colours and logo come from the slide master).
Different from the PDF on purpose: one message per slide, few numbers, decisions at the end. Follows the Noventiq PPT guideline: layouts as provided, sentence case,
at most 6 bullets, brand colours only, no empty placeholders, title slide first, logo end slide last."""
import copy
import datetime as dt
import io
import os
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE, XL_LEGEND_POSITION, XL_LABEL_POSITION
from pptx.util import Emu, Pt

TEMPLATE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'assets', 'Noventiq_PPT_template_2026.pptx')
NAVY, DARK, CYAN, LIGHT, GREY = (RGBColor.from_string(h) for h in ('0A408B', '0C2345', '25AADD', 'EEF8FF', 'B7BAC2'))
L = {'title_visual': 1, 'agenda': 2, 'text': 3, 'sub_text': 4, 'three': 5, 'six': 6, 'two': 7, 'light_sub': 9, 'dark_sub': 10, 'divider': 12, 'thanks': 15, 'logo': 16}


def money(v, cur):
    v = float(v or 0)
    s = f'{v / 1000:,.1f}K' if abs(v) >= 10000 else f'{v:,.0f}'
    return f"{'$' if cur == 'USD' else cur + ' '}{s}"


def _words(t, n):
    t = ' '.join(str(t or '').split())
    return t if len(t) <= n else t[:n - 1].rsplit(' ', 1)[0].rstrip(',;:.') + '...'


class Deck:
    def __init__(self):
        self.p = Presentation(TEMPLATE)
        ids = self.p.slides._sldIdLst
        for sid in list(ids):  # the template ships with sample slides: drop them
            self.p.part.drop_rel(sid.rId)
            ids.remove(sid)

    def slide(self, layout, fill, number=True):
        s = self.p.slides.add_slide(self.p.slide_layouts[L[layout]])
        for ph in list(s.placeholders):
            idx = ph.placeholder_format.idx
            if idx in fill:
                v = fill[idx]
                tf = ph.text_frame
                lines = v if isinstance(v, (list, tuple)) else [v]
                tf.text = str(lines[0])
                for t in lines[1:]:
                    tf.add_paragraph().text = str(t)
                if layout in ('sub_text', 'light_sub', 'text') and idx == 2:
                    for pp in tf.paragraphs:
                        for rr in pp.runs:
                            rr.font.size = Pt(14)
            else:
                ph._element.getparent().remove(ph._element)  # guideline: delete placeholders you do not use
        if number:
            self._number(s)
        return s

    def _number(self, s):
        for ph in s.slide_layout.placeholders:
            if ph.placeholder_format.type is not None and 'SLIDE_NUMBER' in str(ph.placeholder_format.type):
                el = copy.deepcopy(ph._element)
                for ch in list(el):
                    if ch.tag.endswith('spPr'):
                        for g in list(ch):
                            ch.remove(g)
                tx = el.find('{http://schemas.openxmlformats.org/presentationml/2006/main}txBody')
                if tx is not None:
                    for pp in tx.findall('{http://schemas.openxmlformats.org/drawingml/2006/main}p'):
                        tx.remove(pp)
                    from lxml import etree
                    ns = 'http://schemas.openxmlformats.org/drawingml/2006/main'
                    p = etree.SubElement(tx, f'{{{ns}}}p')
                    f = etree.SubElement(p, f'{{{ns}}}fld', id='{B6F15528-21DE-4FAA-801E-634DDDAF4B2B}', type='slidenum')
                    etree.SubElement(f, f'{{{ns}}}rPr', lang='en-US')
                    etree.SubElement(f, f'{{{ns}}}t').text = '‹#›'
                s.shapes._spTree.append(el)
                return

    def chart(self, s, kind, cats, series, box, colors=None, fmt='#,##0', legend=False, labels=True, size=12):
        cd = CategoryChartData()
        cd.categories = cats
        for n, vals in series:
            cd.add_series(n, vals)
        gf = s.shapes.add_chart(kind, *(Emu(x) for x in box), cd)
        ch = gf.chart
        ch.font.size, ch.font.name = Pt(size), 'Tahoma'
        ch.has_legend = legend
        if legend:
            ch.legend.position, ch.legend.include_in_layout = XL_LEGEND_POSITION.BOTTOM, False
            ch.legend.font.size = Pt(size)
        ch.has_title = False
        pl = ch.plots[0]
        if labels:
            pl.has_data_labels = True
            pl.data_labels.number_format, pl.data_labels.number_format_is_linked, pl.data_labels.font.size = fmt, False, Pt(size)
        cols = colors or [NAVY, CYAN, DARK, GREY]
        if kind in (XL_CHART_TYPE.PIE, XL_CHART_TYPE.DOUGHNUT):
            for i, pt in enumerate(pl.series[0].points):
                pt.format.fill.solid()
                pt.format.fill.fore_color.rgb = cols[i % len(cols)]
        else:
            for i, se in enumerate(pl.series):
                se.format.fill.solid()
                se.format.fill.fore_color.rgb = cols[i % len(cols)]
            ch.value_axis.visible = False
            ch.value_axis.has_major_gridlines = False
            ch.category_axis.format.line.color.rgb = GREY
            ch.category_axis.tick_labels.font.size = Pt(size)
            pl.gap_width = 60
        return ch

    def cards(self, s, items, left=6300000, top=2000000, w=5550000, h=1250000, gap=170000):
        from pptx.enum.shapes import MSO_SHAPE
        for i, (num, label) in enumerate(items):
            sh = s.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Emu(left), Emu(top + i * (h + gap)), Emu(w), Emu(h))
            sh.adjustments[0] = 0.08
            sh.fill.solid()
            sh.fill.fore_color.rgb = LIGHT
            sh.line.color.rgb = GREY
            sh.shadow.inherit = False
            tf = sh.text_frame
            tf.word_wrap = True
            tf.margin_left = tf.margin_right = Emu(230000)
            tf.text = num
            r = tf.paragraphs[0].runs[0]
            r.font.name, r.font.size, r.font.bold, r.font.color.rgb = 'Montserrat', Pt(30), True, CYAN
            tf.paragraphs[0].alignment = 1
            q = tf.add_paragraph()
            q.text = label
            q.alignment = 1
            q.runs[0].font.name, q.runs[0].font.size, q.runs[0].font.color.rgb = 'Tahoma', Pt(13), RGBColor(0, 0, 0)

    def save(self):
        b = io.BytesIO()
        self.p.save(b)
        return b.getvalue()


def build_pptx(rec):
    res = rec['result']
    sm, cr = res['summary'], res.get('cost_report') or {}
    cs = cr.get('sum') or {}
    cur = sm.get('currency', 'USD')
    cust = rec.get('customer') or 'Customer'
    try:
        when = dt.datetime.fromisoformat(str(rec.get('time'))[:19]).strftime('%B %Y')
    except Exception:
        when = dt.datetime.now().strftime('%B %Y')
    has_cost = bool(cr.get('has_cost') and cr.get('ops'))
    A = res.get('architecture') or {}
    nc = A.get('node_counts') or {}
    inv = (res.get('inventory') or {}).get('summary') or {}
    sec = [f for f in res['findings'] if f['pillar'] == 'Security']
    sec.sort(key=lambda f: ({'High': 0, 'Medium': 1, 'Low': 2}.get(f['severity'], 3), -f['count']))
    D = Deck()
    W, H = D.p.slide_width, D.p.slide_height

    # 1. title
    D.slide('title_visual', {0: 'Azure review for the executive team', 1: f'{cust}: where the cloud estate stands, what it costs and what to do next', 12: 'Noventiq | Seven Seas Technology', 14: 'Azure Well-Architected and cost assessment', 16: when[-4:]}, number=False)

    # 2. the answer
    if has_cost:
        head = f"Save {money(cs['net_cons'], cur)} to {money(cs['net_opt'], cur)} a month on Azure"
        sub = f"That is {cs['pct_cons']} to {cs['pct_opt']}% of the monthly bill, with security fixed too"
    else:
        head = f"{sm['findings']} findings, {sm['high']} urgent"
        sub = f"{sm['resources']} resources in {sm['subscriptions']} subscription(s) assessed"
    pts = [f"Spend: {money(sm['cost_30d'], cur)} over the last 30 days across {sm['resources']} resources"]
    if has_cost:
        pts.append(f"Savings: {cs['n_ops']} actions identified; {cs['quick']} of them are quick wins with no downtime" if cs.get('quick') is not None else f"Savings: {cs['n_ops']} actions identified")
    pts.append(f"Security: {sum(1 for f in sec if f['severity'] == 'High')} high-severity gaps, {nc.get('public', 0)} Internet-facing services")
    if inv.get('total'):
        pts.append(f"Inventory: {inv['total']} resources captured with their SKUs; a BOQ is ready for today's workloads")
    pts.append('Decision needed: approve the 90-day plan and a named owner on each side')
    s2 = D.slide('sub_text', {0: _words(head, 40), 1: _words(sub, 75), 2: pts[:6]})
    D.cards(s2, ([(money(cs['net_opt'], cur), 'best-case monthly saving'), (money(sm['cost_30d'], cur), 'spend, last 30 days')] if has_cost else [(str(sm['findings']), 'findings')]) + [(str(sm['high']), 'high-severity findings')])

    # 3. three numbers
    sc = res['scores']
    weak = sorted(sc.items(), key=lambda kv: kv[1]['score'])[0]
    s3 = D.slide('three', {0: 'The three numbers that matter', 1: 'Cost, risk and readiness',
                           22: 'Cost', 2: [f"{money(sm['cost_30d'], cur)} per month today", (f"{money(cs['net_cons'], cur)} to {money(cs['net_opt'], cur)} can be saved" if has_cost else 'Savings need billing access'), 'Counted once per resource, overlaps removed'],
                           23: 'Risk', 26: [f"{sm['high']} high-severity findings", f"{nc.get('public', 0)} of {nc.get('total', 0)} entry points are public", f"Weakest pillar: {weak[0]} ({weak[1]['score']}/100)"],
                           25: 'Readiness', 27: [(f"{sm['metrics_read']} of {sm['metrics_planned']} resources have usage data" if sm.get('metrics_planned') else 'Usage data was not available'), f"{inv.get('total', sm['resources'])} resources inventoried", 'Read-only access: nothing was changed']})

    # 4. six actions
    if has_cost:
        ops = sorted(cr['ops'], key=lambda o: -o['opt'])[:6]
        f = {0: 'Six actions, most of the saving', 1: 'Ranked by monthly value'}
        for k, o in enumerate(ops):
            f[(11, 13, 15, 17, 19, 21)[k]] = str(k + 1)
            f[(2, 12, 14, 16, 18, 20)[k]] = [_words(o['title'], 70), f"{money(o['cons'], cur)} to {money(o['opt'], cur)} per month"]
        D.slide('six', f)

        # 5. chart: current vs optimised and by lever
        s5 = D.slide('sub_text', {0: 'Where the saving comes from', 1: 'Best-case monthly saving by lever',
                                  2: [f"Today: {money(cs['spend'], cur)} per month", f"After optimisation: {money(cs['opt_spend_opt'], cur)} to {money(cs['opt_spend_cons'], cur)}", 'Commitments, licence benefits and right-sizing overlap, so the plan counts that overlap once']})
        lv = sorted(cs['levers'], key=lambda x: -x['opt'])[:6]
        D.chart(s5, XL_CHART_TYPE.BAR_CLUSTERED, [_words(x['name'], 28) for x in reversed(lv)], [('Optimistic', [round(x['opt']) for x in reversed(lv)])], (6300000, 2000000, 5550000, 4200000), fmt='#,##0')

    # 6. pillar scores
    s6 = D.slide('sub_text', {0: 'Well-Architected scorecard', 1: 'Five pillars, scored out of 100',
                              2: [f"{k}: {v['score']} ({v['rating'].lower()})" for k, v in sc.items()]})
    D.chart(s6, XL_CHART_TYPE.BAR_CLUSTERED, list(reversed(list(sc.keys()))), [('Score', [sc[k]['score'] for k in reversed(list(sc.keys()))])], (6300000, 2000000, 5550000, 4200000), fmt='0')

    # 7. security: two lists
    top = sec[:6]
    gaps = [o for o in (A.get('observability') or []) if o.get('state') == 'bad'][:6]
    f = {0: 'Security: what to fix first', 1: 'From configuration, not a penetration test', 22: 'Highest-risk findings', 35: 'Missing guardrails'}
    for k in range(6):
        nI, tI = ((10, 12, 14, 16, 18, 20)[k], (2, 11, 13, 15, 17, 19)[k])
        nR, tR = ((24, 26, 28, 30, 37, 39)[k], (23, 25, 27, 29, 36, 38)[k])
        if k < len(top):
            f[nI], f[tI] = str(k + 1), _words(f"{top[k]['title']} ({top[k]['count']})", 70)
        if k < len(gaps):
            f[nR], f[tR] = str(k + 1), _words(f"{gaps[k]['check']}: {gaps[k]['pct']}% covered", 70)
    D.slide('two', f)

    # 8. roadmap: three columns
    if has_cost:
        ph = cr['phases']
        f = {0: '90-day plan', 1: 'Quick wins first, structural change later'}
        for (hk, bk), p in zip(((22, 2), (23, 26), (25, 27)), ph[:3]):
            f[hk] = f"{p['tag'].title()}: {p['name'].lower()}"
            f[bk] = [_words(i['title'], 62) for i in p['items'][:5]] or ['No actions in this phase']
        D.slide('three', f)

    # 9. inventory and BOQ
    if inv.get('total'):
        bs = {}
        try:
            import waf_assessment
            bs = waf_assessment.boq_status(rec['id'])
        except Exception:
            pass
        pts = [f"{inv['total']} resources in {inv['subscriptions']} subscription(s), {len(inv.get('regions', []))} region(s)", f"{inv['with_sku']} carry a SKU or size; the full list is in the Excel workbook"]
        if bs.get('status') == 'done':
            bc = '$' if bs['currency'] == 'USD' else bs['currency'] + ' '
            pts += [f"BOQ for today's workloads: {bs['lines']} priced lines", f"{bc}{bs['monthly_payg']:,.0f} per month pay-as-you-go; {bc}{bs['monthly_rec']:,.0f} with commitments", 'List prices; contract discounts and tax not applied']
        else:
            pts.append('The BOQ for these workloads is built from this inventory')
        s9 = D.slide('sub_text', {0: 'What is running today', 1: 'Every resource captured with its SKU', 2: pts[:6]})
        bt = inv['by_type'][:7]
        D.chart(s9, XL_CHART_TYPE.BAR_CLUSTERED, [_words(x['type'], 26) for x in reversed(bt)], [('Resources', [x['count'] for x in reversed(bt)])], (6300000, 2000000, 5550000, 4200000))

    # 10. decisions
    dec = ['Approve the quick wins in the first 30 days', 'Name one executive sponsor and one technical owner', 'Agree change windows for actions that need downtime', 'Authorise the security fixes alongside the savings work', 'Approve commitments (reservations, licence benefits) after right-sizing', 'Review progress at 30, 60 and 90 days']
    f = {0: 'Decisions we ask for today', 1: 'Six approvals start the programme'}
    for k, t in enumerate(dec):
        f[(11, 13, 15, 17, 19, 21)[k]], f[(2, 12, 14, 16, 18, 20)[k]] = str(k + 1), t
    D.slide('six', f)
    D.slide('thanks', {0: 'Thank you', 12: 'Noventiq | Seven Seas Technology', 14: f'Prepared for {cust}', 16: when[-4:]}, number=False)
    D.slide('logo', {}, number=False)
    return D.save()
