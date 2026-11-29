"""Management-level pages for the Well-Architected PDF: executive dashboard, network flow analysis, idle and unused resources.
Each function appends reportlab flowables to the story S. `c` is the style context built in waf_assessment.build_pdf."""
from reportlab.lib import colors
from reportlab.lib.units import mm
from reportlab.platypus import KeepTogether, PageBreak, Paragraph, Spacer, Table, TableStyle

import waf_charts as ch

REL = {'self': '#eef2f7', 'peering': '#d9f0e1', 'hub': '#fff1cf', 'broken': '#fbd9d5', 'none': '#fbd9d5'}


def _kpi(c, items):
    P, E = c['P'], c['E']
    cells = [[Paragraph(f'<font size="17" color="{col}"><b>{E(v)}</b></font><br/><font size="7.2" color="#5b6b7f">{E(lbl)}</font>', P) for v, lbl, col in items]]
    t = Table(cells, colWidths=[c['fw'] / len(items)] * len(items))
    t.setStyle(TableStyle([('BOX', (0, 0), (-1, -1), .4, colors.HexColor('#c9d3df')), ('INNERGRID', (0, 0), (-1, -1), .4, colors.HexColor('#e3e9f0')),
                           ('BACKGROUND', (0, 0), (-1, -1), colors.HexColor('#f7f9fc')), ('TOPPADDING', (0, 0), (-1, -1), 7), ('BOTTOMPADDING', (0, 0), (-1, -1), 7)]))
    return t


def dashboard(S, res, c):
    a = res.get('analytics')
    if not a:
        return
    s, cur, fw = res['summary'], res['summary']['currency'], c['fw']
    idle = res.get('idle') or {}
    net = (res.get('network') or {}).get('stats') or {}
    S.append(Paragraph('Executive dashboard', c['H1']))
    S.append(_kpi(c, [(f"{cur} {a['spend']:,.0f}", 'spend, last 30 days', '#0b2545'),
                      (f"{cur} {a['saving']:,.0f}", f"estimated saving per month ({a['saving_pct']:.0f}% of spend)", '#1e8449'),
                      (str(s['high']), f"high-severity findings of {s['findings']}", '#c0392b'),
                      (str(idle.get('count', 0)), f"unused or stopped resources, {cur} {idle.get('total_saving', 0):,.0f} per month", '#d68910'),
                      (str(net.get('subnets_without_inspection', 0)), 'workload subnets with Internet traffic not inspected', '#c0392b' if net.get('subnets_without_inspection') else '#1e8449')]))
    S.append(Spacer(1, 6))
    S.append(Spacer(1, 8))
    S.append(ch.score_gauges(a['scores'], fw, 70))
    S.append(Spacer(1, 4))
    left = ch.pie('Where the saving comes from', a['saving_by_category'], 370, 135, cur, total_label='per month')
    right = ch.pie('Where the money is spent today', a['spend_by_service'], 370, 135, cur, total_label='per 30 days')
    t = Table([[left, right]], colWidths=[fw / 2, fw / 2])
    t.setStyle(TableStyle([('VALIGN', (0, 0), (-1, -1), 'TOP'), ('LEFTPADDING', (0, 0), (-1, -1), 0)]))
    S.append(t)
    S.append(ch.saving_vs_spend(a['spend'], a['saving'], cur, fw, 66))
    S.append(PageBreak())
    left = ch.stacked_pillars(a['severity_by_pillar'], a['scores'], fw * .55, 140)
    right = ch.hbar('Biggest saving opportunities', [(x['title'], x['saving']) for x in a['top_savings']][:8], fw * .44, 140, cur)
    t = Table([[left, right]], colWidths=[fw * .56, fw * .44])
    t.setStyle(TableStyle([('VALIGN', (0, 0), (-1, -1), 'TOP'), ('LEFTPADDING', (0, 0), (-1, -1), 0)]))
    S.append(t)
    if s.get('saving_capped'):
        S.append(Paragraph(c['E'](f"The sum of all savings ({cur} {s['estimated_saving_uncapped']:,.0f}) exceeded what was spent, which cannot be real: Azure Advisor prices at list rates and several opportunities overlap. "
                                 f"The headline is limited to 85% of spend ({cur} {s['estimated_saving_30d']:,.0f}). Treat reservation estimates as upside to validate in the Azure pricing calculator."), c['NOTE']))
    S.append(Spacer(1, 8))
    # risk heat map by module
    S.append(Paragraph('Where the gaps are: findings by module and severity', c['H2']))
    rows = [['Module', 'High', 'Medium', 'Low']] + [[c['p'](h['module']), c['p'](str(h['High'])), c['p'](str(h['Medium'])), c['p'](str(h['Low']))] for h in sorted(a['heat'], key=lambda h: -(h['High'] * 100 + h['Medium'] * 10 + h['Low']))]
    ex = []
    for i, h in enumerate(sorted(a['heat'], key=lambda h: -(h['High'] * 100 + h['Medium'] * 10 + h['Low'])), 1):
        for j, k, col in ((1, 'High', '#f5b7b1'), (2, 'Medium', '#fde3a7'), (3, 'Low', '#dfe6ee')):
            if h[k]:
                ex.append(('BACKGROUND', (j, i), (j, i), colors.HexColor(col)))
    t = Table(rows, colWidths=[fw * .46, fw * .12, fw * .12, fw * .12], repeatRows=1)
    t.setStyle(c['TS'](ex))
    S.append(t)
    S.append(Spacer(1, 6))


def network_section(S, res, c):
    n = res.get('network')
    if not n or not n.get('has_data'):
        return
    fw, p, P, H1, H2, NOTE = c['fw'], c['p'], c['P'], c['H1'], c['H2'], c['NOTE']
    st = n['stats']
    S.append(Paragraph('Network flow analysis: how workloads reach data and the Internet', H1))
    S.append(Paragraph(c['E'](f"{st['vnets']} virtual networks, {st['subnets']} workload subnets, {st['route_tables']} route table(s), {st['firewalls']} firewall(s), {st['private_endpoints']} private endpoint(s). "
                              f"{st['flows']} client-to-data paths were traced: {st['private_flows']} private, {st['public_flows']} over a public endpoint, {st['blocked_flows']} blocked. {n['note']}"), P))
    S.append(Spacer(1, 4))
    if n['issues']:
        S.append(Paragraph('What the flows reveal', H2))
        rows = [['Sev.', 'Finding', 'Where', 'Why it matters', 'Fix']] + [[p(i['sev']), p(i['title']), p(i['item'][:200]), p(i['detail']), p(i['fix'])] for i in n['issues']]
        t = Table(rows, colWidths=[fw * w for w in (.06, .2, .2, .27, .27)], repeatRows=1)
        t.setStyle(c['TS']([('TEXTCOLOR', (0, k), (0, k), colors.HexColor('#c0392b') if i['sev'] == 'High' else colors.HexColor('#d68910')) for k, i in enumerate(n['issues'], 1)]))
        S.append(t)
    # VNet to VNet matrix
    names = n.get('vnet_names') or []
    if len(names) > 1:
        S.append(Paragraph('Virtual network to virtual network connectivity', H2))
        from reportlab.lib.styles import ParagraphStyle
        wh = ParagraphStyle('wh', parent=c['SM'], textColor=colors.white)
        hdr = [''] + [Paragraph(c['E'](x), wh) for x in names]
        rows = [hdr]
        ex = []
        for i, r in enumerate(n['vnet_matrix'], 1):
            row = [c['p'](r['vnet'])]
            for j, cell in enumerate(r['cells'], 1):
                row.append(c['p'](cell['text']))
                ex.append(('BACKGROUND', (j, i), (j, i), colors.HexColor(REL.get(cell['rel'], '#ffffff'))))
            rows.append(row)
        cw = [fw * .16] + [fw * .84 / len(names)] * len(names)
        t = Table(rows, colWidths=cw, repeatRows=1)
        t.setStyle(c['TS'](ex))
        S.append(t)
        S.append(Paragraph('Green = connected by peering. Amber = only through a hub (traffic is routed only if a firewall and route tables send it there). Red = not connected, or the peering is broken.', NOTE))
    # egress per subnet
    S.append(Paragraph('Internet egress per subnet: which route, firewall or NAT each subnet uses', H2))
    rows = [['Virtual network / subnet', 'Address range', 'NSG', 'Route table', 'How Internet-bound traffic leaves', 'Inspected', 'Hosts']]
    ex = []
    for e in n['egress'][:60]:
        rows.append([p(f"{e['vnet']} / {e['subnet']}"), p(e['prefix']), p(e['nsg']), p(e['route_table']), p(e['egress']), p('Yes' if e['inspected'] else 'No'), p(e['hosts'])])
        ex.append(('TEXTCOLOR', (5, len(rows) - 1), (5, len(rows) - 1), colors.HexColor('#1e8449') if e['inspected'] else colors.HexColor('#c0392b')))
        if e['nsg'] == 'None':
            ex.append(('TEXTCOLOR', (2, len(rows) - 1), (2, len(rows) - 1), colors.HexColor('#c0392b')))
    t = Table(rows, colWidths=[fw * w for w in (.17, .1, .1, .1, .31, .07, .15)], repeatRows=1)
    t.setStyle(c['TS'](ex))
    S.append(t)
    if n['route_tables']:
        S.append(Paragraph('Route tables (user-defined routes)', H2))
        rows = [['Route table', 'Routes', 'Attached to subnets']] + [[p(r['name']), p('; '.join(r['routes']) or 'no routes'), p(', '.join(r['subnets']) or 'not attached to any subnet')] for r in n['route_tables']]
        t = Table(rows, colWidths=[fw * .2, fw * .5, fw * .3], repeatRows=1)
        t.setStyle(c['TS']())
        S.append(t)
    else:
        S.append(Paragraph('No route tables exist: no subnet has a user-defined route, so nothing forces traffic through a firewall.', P))
    # flow diagrams
    flows = n['flows']
    if flows:
        S.append(PageBreak())
        S.append(Paragraph('Traced paths: client to data service', H1))
        S.append(Paragraph('Each row shows the path in order, from the client on the left to the data service on the right. Green boxes are protective controls, amber is partial, red is exposure. Paths marked "likely pair" share a resource group with the data service.', NOTE))
        for f in flows[:12]:
            S.append(KeepTogether([Spacer(1, 5), Paragraph(c['E'](f"{f['client']}  to  {f['target']}" + ('   [likely pair]' if f['likely'] else '')), c['SM']), ch.flow(f, fw), Paragraph(c['E'](f['explain']), c['SM'])]))
        if len(flows) > 12:
            rows = [['Client', 'Data service', 'Path', 'Verdict', 'Risk']] + [[p(f['client']), p(f['target']), p(f['path']), p(f['verdict']), p(f['risk'])] for f in flows[12:60]]
            S += [Paragraph('Other paths', H2)]
            t = Table(rows, colWidths=[fw * w for w in (.28, .22, .22, .20, .08)], repeatRows=1)
            t.setStyle(c['TS']())
            S.append(t)


def idle_section(S, res, c):
    idle = res.get('idle')
    if not idle or not idle.get('rows'):
        return
    fw, p, P, H1, H2, NOTE = c['fw'], c['p'], c['P'], c['H1'], c['H2'], c['NOTE']
    cur = res['summary']['currency']
    S.append(Paragraph('Unused, idle and stopped resources', H1))
    S.append(Paragraph(c['E'](f"{idle['count']} resources are unused, stopped or idle. Acting on them would save about {cur} {idle['total_saving']:,.0f} per month. {idle['metrics_basis']}"), P))
    a = res.get('analytics') or {}
    left = ch.idle_bars(idle['buckets'], cur, fw * .5, 130)
    right = ch.pie('Saving by action', [(k, v) for k, v in idle['by_action'].items()], fw * .48, 130, cur, total_label='per month')
    t = Table([[left, right]], colWidths=[fw * .52, fw * .48])
    t.setStyle(TableStyle([('VALIGN', (0, 0), (-1, -1), 'TOP'), ('LEFTPADDING', (0, 0), (-1, -1), 0)]))
    S.append(t)
    rows = [['Resource', 'Type', 'Resource group', 'State', 'Idle for', 'Evidence', f'Cost 30d', 'Action', f'Saving {cur}/month']]
    ex = []
    for x in idle['rows'][:90]:
        days = '' if x['idle_days'] is None else f"{x['idle_days']} days"
        rows.append([p(x['name']), p(x['type']), p(x['rg']), p(x['state']), p(days or 'now'), p(x['evidence']), p(f"{x['cost_30d']:,.0f}"), p(x['action']), p(f"{x['saving_30d']:,.0f}" if x['saving_30d'] else '')])
        if (x['idle_days'] or 0) >= 60:
            ex.append(('TEXTCOLOR', (4, len(rows) - 1), (4, len(rows) - 1), colors.HexColor('#c0392b')))
    t = Table(rows, colWidths=[fw * w for w in (.13, .1, .09, .1, .06, .22, .06, .15, .09)], repeatRows=1)
    t.setStyle(c['TS'](ex))
    S.append(Paragraph('Every resource, ranked by saving', H2))
    S.append(t)
    if len(idle['rows']) > 90:
        S.append(Paragraph(f"Showing 90 of {len(idle['rows'])}. The Excel file lists all of them.", NOTE))
    S.append(Paragraph('Delete means the resource is unused now or has been idle 60+ days. Always confirm with the owner and keep a snapshot or backup first. Resources shown as idle for 30 to 59 days are shutdown candidates, not delete candidates.', NOTE))


def architecture_section(S, res, c):
    A = res.get('architecture')
    if not A or not A['node_counts']['total']:
        return
    fw, p, P, H1, H2, NOTE = c['fw'], c['p'], c['P'], c['H1'], c['H2'], c['NOTE']
    n = A['node_counts']
    S.append(PageBreak())
    S.append(Paragraph('End-to-end architecture: how traffic enters, moves and leaves', H1))
    S.append(Paragraph(c['E'](f"{n['total']} entry-capable resources were mapped. {n['public']} are reachable from the Internet, {n['restricted']} are public but restricted by firewall rules, {n['private']} are private (public access off) and {n['internal']} are internal only. {n['private_endpoints']} private endpoints connect services over the Microsoft backbone."), P))
    S.append(ch.architecture(A['diagram'], fw))
    S.append(Paragraph('Red box: directly reachable from the Internet. Amber: partly public, or an edge service that is public by design. Green: private. Arrows show how many connections from that group to that data service are private or public, taken from private endpoints, DNS links, routes and firewall rules in the inventory.', NOTE))
    S.append(Paragraph('Endpoint inventory by service', H2))
    rows = [['Service', 'Total', 'Public', 'Restricted', 'Private', 'Internal', 'Private endpoints', 'Public examples']]
    for e in A['endpoints'][:40]:
        rows.append([p(e['type']), p(str(e['total'])), p(str(e['Public'])), p(str(e['Restricted'])), p(str(e['Private'])), p(str(e['Internal'])), p(str(e['private_endpoints'])), p(', '.join(e['examples']))])
    t = Table(rows, colWidths=[fw * w for w in (.2, .07, .07, .09, .07, .08, .12, .3)], repeatRows=1)
    t.setStyle(c['TS']([]))
    S.append(t)
    ex = A['exposed']
    if ex:
        S.append(Paragraph(f"Internet-facing resources ({A['exposed_total']})", H2))
        rows = [['Resource', 'Type', 'Region', 'Exposure', 'What is in front of it']]
        for x in ex[:60]:
            rows.append([p(x['name']), p(x['type']), p(x['region']), p(x['state'] + ': ' + x['how']), p(x['front'])])
        t = Table(rows, colWidths=[fw * w for w in (.2, .16, .1, .32, .22)], repeatRows=1)
        t.setStyle(c['TS']([]))
        S.append(t)
        if A['exposed_total'] > 60:
            S.append(Paragraph(f"Showing 60 of {A['exposed_total']}. The Excel file lists the rest.", NOTE))
    es = A['estate']
    S.append(Paragraph(f"Estate: {es['resources']} resources, {es['subscriptions']} subscription(s), {es['regions']} region(s)", H2))
    if es['matrix']:
        regs = es['region_names']
        rows = [['Subscription', 'Resources'] + [r for r in regs]] + [[p(m['sub']), p(str(m['total']))] + [p(str(x or '')) for x in m['cells']] for m in es['matrix']]
        cw = [fw * .14, fw * .1] + [fw * .76 / max(1, len(regs))] * len(regs)
        t = Table(rows, colWidths=cw, repeatRows=1)
        t.setStyle(c['TS']([]))
        S.append(t)
    if es['cross_region_peerings']:
        S.append(Paragraph('Cross-region VNet peerings: ' + '; '.join(es['cross_region_peerings'][:8]), NOTE))
    if es['regions_without_firewall'] and es['vnets_by_region']:
        S.append(Paragraph('Regions with virtual networks but no Azure Firewall: ' + ', '.join(es['regions_without_firewall']), NOTE))
    ob = A['observability']
    S.append(Paragraph('Guardrails and observability coverage', H2))
    rows = [['Control', 'Coverage', 'Detail', 'How to close the gap']]
    ex2 = []
    for r in ob:
        rows.append([p(r['check']), p(f"{r['pct']}%"), p(r['detail']), p(r['fix'])])
        col = {'good': '#1e8449', 'warn': '#d68910', 'bad': '#c0392b'}[r['state']]
        ex2.append(('TEXTCOLOR', (1, len(rows) - 1), (1, len(rows) - 1), colors.HexColor(col)))
    t = Table(rows, colWidths=[fw * w for w in (.27, .09, .27, .37)], repeatRows=1)
    t.setStyle(c['TS'](ex2))
    S.append(t)
    F = A['foundry']
    if F['has_data']:
        S.append(PageBreak())
        S.append(Paragraph('AI Foundry: connectivity and security', H1))
        for a in F['accounts']:
            S.append(Paragraph(c['E'](f"{a['name']}  ({a['label']}, {a['region']}, risk {a['risk']})"), H2))
            rows = [['Check', 'Result', 'Detail']] + [[p(k['name']), p('Pass' if k['ok'] else 'Fail'), p(k['detail'])] for k in a['checks']]
            ex3 = [('TEXTCOLOR', (1, i), (1, i), colors.HexColor('#1e8449' if k['ok'] else '#c0392b')) for i, k in enumerate(a['checks'], 1)]
            t = Table(rows, colWidths=[fw * .25, fw * .1, fw * .65], repeatRows=1)
            t.setStyle(c['TS'](ex3))
            S.append(t)
            if a['projects'] or a['deployments']:
                S.append(Paragraph(c['E']('Projects: ' + (', '.join(a['projects']) or 'none') + '. Model deployments: ' + (', '.join(f"{d['name']} ({d['model']})" for d in a['deployments'][:10]) or 'none') + '.'), NOTE))
        for h in F['hubs']:
            S.append(Paragraph(c['E'](f"{h['name']}  (Foundry hub / ML workspace, {h['region']}, risk {h['risk']})"), H2))
            rows = [['Check', 'Result', 'Detail']] + [[p(k['name']), p('Pass' if k['ok'] else 'Fail'), p(k['detail'])] for k in h['checks']]
            rows += [[p('Linked ' + l['type']), p(l['exposure']), p(l['name'] + (': ' + l['how'] if l['how'] else ''))] for l in h['links']]
            t = Table(rows, colWidths=[fw * .25, fw * .1, fw * .65], repeatRows=1)
            t.setStyle(c['TS']([]))
            S.append(t)
