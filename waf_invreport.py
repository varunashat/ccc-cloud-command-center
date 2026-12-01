"""Resource inventory deep dive: every resource of every selected subscription with its SKU and the service settings behind it.
Excel: Summary, Subscriptions, one sheet per subscription (all resources), one sheet per service type (typed columns across subscriptions), SKU summary.
PDF: per subscription, a service/SKU summary and the full resource list (capped for size; the Excel file is always complete). Read-only snapshot from Azure Resource Graph."""
import datetime as dt
import io
import re

PDF_ROW_CAP = 6000


def _names(iv):
    return iv.get('sub_names') or {}


def sub_label(iv, sid):
    n = _names(iv).get(sid)
    return f'{n} ({sid[:8]})' if n else sid


def by_sub(iv):
    out = {}
    for x in iv.get('rows', []):
        out.setdefault(x['subscription'], []).append(x)
    return dict(sorted(out.items(), key=lambda kv: sub_label(iv, kv[0]).lower()))


def sub_summary(iv):
    rows = []
    for sid, rs in by_sub(iv).items():
        types = {}
        for x in rs:
            types[x['kind_label']] = types.get(x['kind_label'], 0) + 1
        rows.append({'id': sid, 'name': _names(iv).get(sid, ''), 'resources': len(rs), 'types': len(types), 'with_sku': sum(1 for x in rs if x['sku']), 'regions': len({x['location'] for x in rs if x['location']}),
                     'rgs': len({x['rg'] for x in rs}), 'cost_30d': round(sum(x['cost_30d'] for x in rs), 2), 'top': sorted(types.items(), key=lambda kv: -kv[1])[:5]})
    return rows


def _sheet_name(base, used):
    n = re.sub(r'[\[\]\*\?/\\:]', ' ', str(base)).strip()[:28] or 'Sheet'
    k, cand = 1, n
    while cand.lower() in used:
        k += 1
        cand = f'{n[:25]}~{k}'
    used.add(cand.lower())
    return cand


def build_xlsx(iv, customer='', rid=''):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    wb = Workbook()
    ws = wb.active
    ws.title = 'Summary'
    S = iv.get('summary') or {}
    for a in (['Customer', customer or ''], ['Report', 'Azure resource inventory with SKUs and service deep dive'], ['Assessment', rid], ['Resources', S.get('total', len(iv.get('rows', [])))], ['With a SKU or size', S.get('with_sku', '')],
              ['Subscriptions', S.get('subscriptions', '')], ['Regions', ', '.join(S.get('regions', []))], ['Billing currency', iv.get('currency', '')],
              ['Sheets', 'Subscriptions: one line per subscription. One sheet per subscription lists every resource. "Svc ..." sheets list one service type across all subscriptions with its service settings. "SKU summary" counts each SKU.'],
              ['Basis', 'Read-only snapshot from Azure Resource Graph at assessment time. Settings that Resource Graph does not return (for example data-plane settings, app runtime stacks) are blank, not assumed. Cost is the Cost Management amount for the last 30 days where available.']):
        ws.append(a)
    ws.column_dimensions['A'].width = 22
    ws.column_dimensions['B'].width = 120
    hf, fl = Font(bold=True, color='FFFFFF'), PatternFill('solid', fgColor='0B408B')
    used = {'summary'}

    def sheet(title, head, data, widths):
        s = wb.create_sheet(_sheet_name(title, used))
        s.append(head)
        for c in s[1]:
            c.font, c.fill, c.alignment = hf, fl, Alignment(wrap_text=True, vertical='top')
        for d in data:
            s.append(d)
        s.freeze_panes = 'A2'
        s.auto_filter.ref = s.dimensions
        for i, w in enumerate(widths):
            s.column_dimensions[s.cell(1, i + 1).column_letter].width = w
        return s
    sheet('Subscriptions', ['Subscription', 'Subscription ID', 'Resources', 'Service types', 'With SKU', 'Resource groups', 'Regions', 'Cost last 30 days', 'Largest service types'],
          [[x['name'], x['id'], x['resources'], x['types'], x['with_sku'], x['rgs'], x['regions'], x['cost_30d'], ', '.join(f'{a} ({b})' for a, b in x['top'])] for x in sub_summary(iv)], (36, 40, 11, 12, 10, 12, 10, 14, 70))
    head = ['Resource group', 'Name', 'Service', 'Resource type', 'Region', 'Zones', 'SKU / size', 'Tier', 'Capacity', 'Family', 'Configuration', 'Tags', 'Cost last 30 days', 'Resource ID']
    for sid, rs in by_sub(iv).items():
        sheet(_names(iv).get(sid) or sid[:8], head, [[x['rg'], x['name'], x['kind_label'], x['type'], x['location'], x['zones'], x['sku'], x['tier'], x['capacity'], x['family'],
                                                       x['detail'] or '; '.join(f'{k}: {v}' for k, v in list((x.get('deep') or {}).items())[:4]), x.get('tags', ''), x['cost_30d'], x['id']] for x in rs], (26, 34, 22, 44, 14, 8, 24, 14, 10, 10, 50, 7, 14, 60))
    types = {}
    for x in iv.get('rows', []):
        types.setdefault(x['kind_label'], []).append(x)
    for kind, rs in sorted(types.items(), key=lambda kv: -len(kv[1]))[:60]:
        keys = []
        for x in rs:
            for k in (x.get('deep') or {}):
                if k not in keys:
                    keys.append(k)
        sheet('Svc ' + kind, ['Subscription', 'Resource group', 'Name', 'Region', 'Zones', 'SKU / size', 'Tier', 'Capacity', 'Cost last 30 days'] + keys,
              [[sub_label(iv, x['subscription']), x['rg'], x['name'], x['location'], x['zones'], x['sku'], x['tier'], x['capacity'], x['cost_30d']] + [(x.get('deep') or {}).get(k, '') for k in keys] for x in rs],
              (34, 26, 32, 14, 8, 22, 14, 10, 12) + (22,) * len(keys))
    sheet('SKU summary', ['Service', 'SKU / size', 'Tier', 'Count', 'Cost last 30 days'], [[x['type'], x['sku'], x['tier'], x['count'], x['cost_30d']] for x in S.get('by_sku', [])], (34, 30, 16, 10, 16))
    bio = io.BytesIO()
    wb.save(bio)
    return bio.getvalue()


def build_pdf(iv, customer='', when=None):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.units import mm
    from reportlab.platypus import BaseDocTemplate, Frame, PageBreak, PageTemplate, Paragraph, Spacer, Table, TableStyle
    from waf_costreport import BODY, F, FB, H2, MUTED, NAVY, NOTE, RULE, E, st
    customer = customer or 'Customer'
    when = when or dt.datetime.now().strftime('%d %B %Y')
    PW, PH = landscape(A4)
    LM = RM = 12 * mm
    FW = PW - LM - RM
    S = iv.get('summary') or {}
    title = 'Azure Resource Inventory with SKUs'
    cell = st('cell', fontSize=7, leading=8.6)
    head = st('hd', fontName=FB, fontSize=7.2, leading=8.6, textColor=colors.white)

    def tbl(rows, widths, hdr=True):
        data = [[Paragraph(E(str(c)), head if hdr and i == 0 else cell) for c in r] for i, r in enumerate(rows)]
        t = Table(data, colWidths=widths, repeatRows=1 if hdr else 0)
        t.setStyle(TableStyle([('BACKGROUND', (0, 0), (-1, 0), NAVY), ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor('#f3f6fa')]), ('LINEBELOW', (0, 0), (-1, -1), .25, RULE),
                               ('VALIGN', (0, 0), (-1, -1), 'TOP'), ('TOPPADDING', (0, 0), (-1, -1), 2), ('BOTTOMPADDING', (0, 0), (-1, -1), 2), ('LEFTPADDING', (0, 0), (-1, -1), 3), ('RIGHTPADDING', (0, 0), (-1, -1), 3)]))
        return t
    el = [Spacer(1, 30 * mm), Paragraph(E(customer.upper()), st('eb', fontName=FB, fontSize=11, leading=14, textColor=colors.HexColor('#25aadd'))), Spacer(1, 8),
          Paragraph(title, st('ct', fontName=FB, fontSize=28, leading=34, textColor=NAVY)),
          Paragraph('Every resource in every selected subscription with its SKU and service settings', st('cs', fontSize=13, leading=18, textColor=MUTED, spaceBefore=6)), Spacer(1, 14),
          Paragraph(f"<b>{S.get('total', 0):,}</b> resources in <b>{S.get('subscriptions', 0)}</b> subscription(s), <b>{S.get('with_sku', 0):,}</b> with a SKU or size, in {len(S.get('regions', []))} region(s). Issued {E(when)}.", BODY), Spacer(1, 6),
          Paragraph('Read-only snapshot from Azure Resource Graph. Settings that Resource Graph does not return are left blank, not assumed. The Excel workbook holds the complete list and the full service settings.', NOTE), PageBreak()]
    el += [Paragraph('1. Subscriptions', H2), tbl([['Subscription', 'Resources', 'Service types', 'With SKU', 'Resource groups', 'Regions', 'Cost last 30 days', 'Largest service types']] +
                                                [[sub_label(iv, x['id']), f"{x['resources']:,}", x['types'], f"{x['with_sku']:,}", x['rgs'], x['regions'], f"{x['cost_30d']:,.2f}", ', '.join(f'{a} ({b})' for a, b in x['top'])] for x in sub_summary(iv)],
                                                [FW * .24, FW * .07, FW * .07, FW * .07, FW * .08, FW * .06, FW * .1, FW * .31]), PageBreak()]
    el += [Paragraph('2. SKU summary (all subscriptions)', H2), tbl([['Service', 'SKU / size', 'Tier', 'Count', 'Cost last 30 days']] + [[x['type'], x['sku'], x['tier'], x['count'], f"{x['cost_30d']:,.2f}"] for x in S.get('by_sku', [])[:300]], [FW * .3, FW * .3, FW * .14, FW * .1, FW * .16])]
    if len(S.get('by_sku', [])) >= 300:
        el.append(Paragraph('The remaining SKUs are in the Excel workbook.', NOTE))
    el.append(PageBreak())
    shown, n = 0, 3
    for sid, rs in by_sub(iv).items():
        el.append(Paragraph(f'{n}. {E(sub_label(iv, sid))}: {len(rs):,} resources', H2))
        n += 1
        tc = {}
        for x in rs:
            k = (x['kind_label'], x['sku'] or '(no SKU)', x['tier'])
            tc[k] = tc.get(k, 0) + 1
        el.append(Paragraph('Services and SKUs', st('h3', fontName=FB, fontSize=9, leading=12, textColor=NAVY, spaceBefore=4)))
        el.append(tbl([['Service', 'SKU / size', 'Tier', 'Count']] + [[a, b, c, d] for (a, b, c), d in sorted(tc.items(), key=lambda kv: (kv[0][0], -kv[1]))[:400]], [FW * .35, FW * .35, FW * .15, FW * .1]))
        el.append(Paragraph('All resources', st('h3', fontName=FB, fontSize=9, leading=12, textColor=NAVY, spaceBefore=8)))
        room = max(PDF_ROW_CAP - shown, 0)
        part = rs[:room]
        el.append(tbl([['Resource group', 'Name', 'Service', 'Region', 'SKU / size', 'Tier', 'Qty', 'Configuration and service details']] +
                      [[x['rg'], x['name'], x['kind_label'], x['location'], x['sku'], x['tier'], x['capacity'], '; '.join(f'{k}: {v}' for k, v in list((x.get('deep') or {}).items())[:7]) or x['detail']] for x in part],
                      [FW * .12, FW * .16, FW * .1, FW * .06, FW * .11, FW * .06, FW * .04, FW * .35]))
        shown += len(part)
        if len(part) < len(rs):
            el.append(Paragraph(f'{len(rs) - len(part):,} further resources of this subscription are not printed here to keep the PDF a usable size. They are all in the Excel workbook.', NOTE))
        el.append(PageBreak())
    while el and isinstance(el[-1], PageBreak):
        el.pop()
    buf = io.BytesIO()

    def hf(cv, doc):
        cv.saveState()
        cv.setFont(F, 8)
        cv.setFillColor(MUTED)
        cv.drawString(LM, PH - 10 * mm, f'{customer} | {title}')
        cv.drawRightString(PW - RM, PH - 10 * mm, when)
        cv.drawString(LM, 7 * mm, f'Noventiq | Seven Seas Technology  ·  Confidential – prepared for {customer}')
        cv.drawRightString(PW - RM, 7 * mm, f'Page {doc.page}')
        cv.restoreState()
    doc = BaseDocTemplate(buf, pagesize=(PW, PH), leftMargin=LM, rightMargin=RM, topMargin=16 * mm, bottomMargin=12 * mm, title=title, author='Noventiq | Seven Seas Technology')
    doc.addPageTemplates([PageTemplate(id='m', frames=[Frame(LM, 12 * mm, FW, PH - 28 * mm, leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)], onPage=hf)])
    doc.build(el)
    return buf.getvalue()
