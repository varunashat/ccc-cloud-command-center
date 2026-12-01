"""Azure Well-Architected assessment: routes, background run, saved results, PDF and Excel reports."""
import datetime as dt
import io
import json
import logging
import re
import threading
import traceback
import urllib.parse
import uuid
from pathlib import Path

import waf_engine as eng

LOCK = threading.Lock()
STATE = {}
PILLAR_BLURB = {
    'Cost Optimization': 'Spend only for what the workload needs: right-size, remove waste, use commitments and licence benefits.',
    'Reliability': 'Recover from failures and keep serving: redundancy, backup, zones, and no retired SKUs.',
    'Security': 'Protect data and identities: network exposure, encryption, patching, Defender coverage.',
    'Operational Excellence': 'Run and improve the estate: landing zone, governance, tagging, monitoring and modernisation.',
    'Performance Efficiency': 'Meet demand efficiently: sizing from real metrics, hardware generation, disk and network features.',
}


def _root():
    try:
        import app
        base = Path(app.ROOT)
    except Exception:
        import os
        base = Path(os.environ.get('CCC_STATE', '/tmp/ccc'))
    p = base / 'reports' / 'waf'
    (p / 'runs').mkdir(parents=True, exist_ok=True)
    return p


def _jload(p, default):
    try:
        return json.loads(Path(p).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return default


def _jsave(p, obj):
    tmp = Path(str(p) + '.tmp')
    tmp.write_text(json.dumps(obj, default=str), encoding='utf-8')
    tmp.replace(p)


def history():
    return _jload(_root() / 'history.json', [])


def narrative(res, chat=None):
    s = res['summary']
    sc = res['scores']
    worst = sorted(sc.items(), key=lambda kv: kv[1]['score'])[:2]
    top = [f for f in res['findings'] if f['severity'] == 'High'][:6]
    base = (f"{s['resources']} resources in {s['subscriptions']} subscription(s) were assessed against the five Well-Architected pillars, with {s['metrics_read']} resources checked against 30 days of usage metrics. "
            f"{s['findings']} findings were raised, {s['high']} of them high severity. The weakest pillars are {worst[0][0]} ({worst[0][1]['score']}/100) and {worst[1][0]} ({worst[1][1]['score']}/100). "
            f"Estimated saving from the cost findings (overlaps counted once) is about {s['currency']} {s['estimated_saving_30d']:,.0f} per month, against {s['currency']} {s['cost_30d']:,.0f} spent in the last 30 days.")
    if not chat:
        return base
    try:
        facts = json.dumps({'summary': base, 'scores': sc, 'top_high_findings': [{'pillar': f['pillar'], 'title': f['title'], 'count': f['count'], 'saving': f['saving']} for f in top],
                            'landing_zone_gaps': [l['check'] for l in res['landing_zone'] if not l['ok']]})[:9000]
        a, _m = chat([{'role': 'system', 'content': 'You write the executive summary of an Azure Well-Architected assessment for a customer IT manager. Use ONLY the facts given, never invent numbers. 5 to 7 short sentences: overall health, the main risks, the biggest savings opportunity, landing zone maturity, and the first three actions in priority order. Plain text, no bullets, no markdown.'},
                      {'role': 'user', 'content': facts}], 700)
        return a.strip() if a and len(a) > 60 else base
    except Exception:
        return base


def run(rid, user, tenant, subs, customer, modules=None, target='', fgt=''):
    import boq_compliance
    st = STATE[rid]

    def progress(m):
        st['msg'] = m
    try:
        call = boq_compliance._call(user, tenant)
        sources = set()
        for m in modules:
            sources |= eng.MODULE_SOURCES[m]
        ev = eng.collect(call, tenant, subs, progress, sources=sources)
        if fgt:
            ev['fgt_config'] = fgt
        if 'entra' in sources:
            progress('Reading Microsoft Entra ID (admins, MFA, Conditional Access, apps)…')
            import waf_entra
            ent = waf_entra.collect(user, tenant)
            ev['entra'] = ent
            ev['source_status']['entra'] = 'ok' if ent['ok'] else 'failed'
            for k, why in ent['failed'].items():
                ev['warnings'].append(f'Entra ID ({k}): {why}')
        progress('Analysing against the five pillars…')
        res = eng.analyze(ev, modules)
        if 'migrate' in (modules or []):
            progress('Classifying resources for the subscription migration plan…')
            try:
                import waf_migrate
                try:
                    ev['migration_extra'] = waf_migrate.collect_extra(call, tenant, ev.get('inventory') or [], subs, eng.az.ARM, progress)
                except Exception:
                    logging.warning('waf migration extra evidence failed: %s', traceback.format_exc()[-300:])
                res['migration'] = waf_migrate.build(ev, subs, target)
            except Exception:
                logging.warning('waf migration plan failed: %s', traceback.format_exc()[-500:])
                res['migration'] = {'error': 'The migration plan could not be built from this run.'}
        try:
            if (res.get('inventory') or {}).get('rows'):
                from discovery.azure_discovery import list_subscriptions
                res['inventory']['sub_names'] = {x['id']: x['name'] for x in list_subscriptions(call, tenant) if x.get('id')}
        except Exception:
            logging.warning('subscription names not read', exc_info=True)
        try:
            import ai_assist
            progress('Writing the executive summary…')
            res['executive_summary'] = narrative(res, ai_assist.chat)
        except Exception:
            res['executive_summary'] = narrative(res, None)
        rec = {'id': rid, 'time': dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds'), 'customer': customer, 'tenant': tenant, 'subscriptions': subs, 'user': user, 'modules': modules, 'result': res}
        _jsave(_root() / 'runs' / (rid + '.json'), rec)
        with LOCK:
            h = history()
            h.insert(0, {'id': rid, 'time': rec['time'], 'customer': customer, 'tenant': tenant, 'subscriptions': len(subs), 'scores': {k: v['score'] for k, v in res['scores'].items()},
                         'findings': res['summary']['findings'], 'saving': res['summary']['estimated_saving_30d'], 'modules': modules})
            _jsave(_root() / 'history.json', h[:200])
        STATE[rid] = {'status': 'done', 'id': rid}
        try:
            make_boq(rid, rec)
        except Exception:
            logging.warning('waf boq auto-build failed')
    except Exception as e:
        logging.warning('waf run failed: %s', traceback.format_exc()[-600:])
        STATE[rid] = {'status': 'failed', 'error': str(e)[:300]}


def start(user, tenant, subs, customer, modules=None, target='', fgt=''):
    from discovery.azure_discovery import check_subscriptions, check_tenant
    tenant, subs = check_tenant(tenant), check_subscriptions(subs)
    if any(s.get('status') == 'running' and s.get('user') == user for s in STATE.values()):
        raise ValueError('An assessment is already running for you. Wait for it to finish.')
    modules = [m for m in (modules or list(eng.MODULES)) if m in eng.MODULES] or list(eng.MODULES)
    rid = uuid.uuid4().hex[:10]
    STATE[rid] = {'status': 'running', 'msg': 'Starting…', 'user': user}
    threading.Thread(target=run, args=(rid, user, tenant, subs, str(customer or '')[:120], modules, str(target or '')[:120], str(fgt or '')[:8_000_000]), daemon=True).start()
    return rid



# ----------------------------------------------------------------------------- Azure BOQ for the existing workloads
BOQ_FILES = ('boq.xlsx', 'boq.html', 'boq.json')


def _boq_dir(rid):
    d = _root() / 'boq' / rid
    d.mkdir(parents=True, exist_ok=True)
    return d


def _estimator():
    import sys
    try:
        import app
        return app.est()
    except Exception:
        p = str(Path(__file__).parent / 'estimator')
        if p not in sys.path:
            sys.path.insert(0, p)
        import azure_estimator
        return azure_estimator


def boq_status(rid):
    d = _root() / 'boq' / rid
    st = _jload(d / 'status.json', None)
    if st and st.get('status') == 'running' and STATE.get('boq-' + rid, {}).get('status') != 'running':
        st = {'status': 'failed', 'message': 'Stopped (app restarted). Build it again.'}
    if st and st.get('status') == 'done':
        st['links'] = {f: f'/ai/waf/boq?id={rid}&f={f}' for f in BOQ_FILES if (d / f).is_file()}
    return st or {'status': 'none'}


def make_boq(rid, rec, currency=None):
    """Price every mappable existing resource from the public Azure Retail Prices API and write boq.xlsx / boq.html / boq.json."""
    d = _boq_dir(rid)
    st = {'status': 'running', 'message': 'Mapping resources to BOQ lines...'}
    STATE['boq-' + rid] = st
    _jsave(d / 'status.json', st)
    try:
        inv = (rec['result'] or {}).get('inventory') or {}
        items, notes = inv.get('boq_items') or [], inv.get('boq_notes') or []
        if not items:
            raise ValueError('No priceable resources were found in this assessment.')
        e = _estimator()
        cur = currency or (inv.get('currency') if inv.get('currency') in e.CURRENCIES else 'USD')
        defaults = {'region': 'uaenorth', 'hours': float(e.HOURS), 'ahub': False, 'disk_tier': 'premium', 'include_off': False, 'currency': cur}
        norm, warns = [], list(notes)
        for it in items:
            try:
                norm.append(e.normalize_item(it, defaults))
            except Exception as ex:
                warns.append(f"{it.get('type')} {it.get('name')}: {ex}")
        if cur != inv.get('currency'):
            norm = [n for n in norm if n['type'] != 'custom']
            warns.append(f"Billed-cost lines were left out because the billing currency {inv.get('currency')} is not available for list prices.")

        def log(m):
            st['message'] = m
        res = e.estimate(norm, rec.get('customer') or 'Customer', cur, cache_dir=_root() / 'price-cache', log=log, project='Existing Azure workloads (from WAF assessment ' + rid + ')')
        res['input'] = {'file': 'WAF assessment ' + rid, 'format': 'Resource Graph inventory', 'warnings': warns}
        e.write_outputs(res, d)
        st = {'status': 'done', 'message': 'BOQ ready.', 'lines': len(res['lines']), 'errors': res['errors'][:50], 'warnings': warns[:50], 'currency': cur,
              'monthly_payg': res['summary']['payg']['monthly'], 'monthly_rec': res['summary']['rec']['monthly'], 'by_type': res['by_type'],
              'time': dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')}
    except Exception as ex:
        logging.warning('waf boq failed: %s', traceback.format_exc()[-600:])
        st = {'status': 'failed', 'message': (str(ex) if isinstance(ex, ValueError) else type(ex).__name__ + ': could not build the BOQ. Check access to prices.azure.com.')[:400]}
    STATE['boq-' + rid] = st
    _jsave(d / 'status.json', st)
    return st


def start_boq(rid, rec):
    if STATE.get('boq-' + rid, {}).get('status') == 'running':
        return boq_status(rid)
    STATE['boq-' + rid] = {'status': 'running', 'message': 'Starting...'}
    threading.Thread(target=make_boq, args=(rid, rec), daemon=True).start()
    return {'status': 'running', 'message': 'Starting...'}


# ----------------------------------------------------------------------------- reports
import waf_cost as wc_


def export_xlsx(rec, path):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment
    res = rec['result']
    wb = Workbook()
    hdr = lambda ws: [setattr(c, 'font', Font(bold=True, color='FFFFFF')) or setattr(c, 'fill', PatternFill('solid', fgColor='0F4C81')) for c in ws[1]]
    ws = wb.active
    ws.title = 'Summary'
    s = res['summary']
    ws.append(['Customer', rec.get('customer', '')]); ws.append(['Directory', rec['tenant']]); ws.append(['Assessed (UTC)', rec['time']])
    ws.append(['Resources', s['resources']]); ws.append(['Spend last 30 days', f"{s['currency']} {s['cost_30d']:,.2f}"])
    ws.append(['Estimated monthly saving', f"{s['currency']} {s['estimated_saving_30d']:,.2f}"]); ws.append([])
    iv = res.get('inventory')
    if iv:
        wi_ = wb.create_sheet('Resource inventory')
        wi_.append(['Subscription', 'Resource group', 'Name', 'Resource type', 'Service', 'Kind', 'Region', 'Zones', 'SKU / size', 'Tier', 'Capacity', 'Family', 'Detail', 'Cost last 30 days', 'Resource ID']); hdr(wi_)
        for x in iv['rows']:
            wi_.append([x['subscription'], x['rg'], x['name'], x['type'], x['kind_label'], x['kind'], x['location'], x['zones'], x['sku'], x['tier'], x['capacity'], x['family'], x['detail'], x['cost_30d'], x['id']])
        wi_.freeze_panes = 'A2'; wi_.auto_filter.ref = wi_.dimensions
        for col, w in zip('ABCDEFGHIJKLMNO', (38, 26, 34, 44, 24, 14, 14, 8, 24, 14, 10, 10, 40, 14, 60)):
            wi_.column_dimensions[col].width = w
        wk = wb.create_sheet('SKU summary')
        wk.append(['Service', 'SKU / size', 'Tier', 'Count', 'Cost last 30 days']); hdr(wk)
        for x in iv['summary']['by_sku']:
            wk.append([x['type'], x['sku'], x['tier'], x['count'], x['cost_30d']])
        wt_ = wb.create_sheet('Services')
        wt_.append(['Service', 'Resources', 'With a SKU', 'Cost last 30 days']); hdr(wt_)
        for x in iv['summary']['by_type']:
            wt_.append([x['type'], x['count'], x['with_sku'], x['cost_30d']])
        wb_ = wb.create_sheet('BOQ inputs')
        wb_.append(['Type', 'Name', 'Region', 'Quantity', 'SKU', 'OS', 'AHUB', 'Tier', 'vCores', 'Disk GB', 'Monthly (billed)', 'Notes']); hdr(wb_)
        for x in iv.get('boq_items', []):
            wb_.append([x.get('type'), x.get('name'), x.get('region'), x.get('quantity'), x.get('sku') or x.get('size_gb') or '', x.get('os', ''), x.get('ahub', ''), x.get('tier', ''), x.get('vcores', ''),
                        x.get('size_gb', ''), x.get('monthly', ''), x.get('notes', '')])
        bs = boq_status(rec['id'])
        if bs.get('status') == 'done':
            wsb = wb.create_sheet('Azure BOQ')
            wsb.append(['Item', 'Value']); hdr(wsb)
            wsb.append(['Priced lines', bs['lines']]); wsb.append(['Monthly, pay-as-you-go', f"{bs['currency']} {bs['monthly_payg']:,.2f}"]); wsb.append(['Monthly, recommended mix', f"{bs['currency']} {bs['monthly_rec']:,.2f}"])
            wsb.append(['Full BOQ workbook', f"/ai/waf/boq?id={rec['id']}&f=boq.xlsx"]); wsb.append(['BOQ web page', f"/ai/waf/boq?id={rec['id']}&f=boq.html"])
    nv = res.get('nva')
    if nv and (nv.get('nvas') or nv.get('steering')):
        wn = wb.create_sheet('Network appliances')
        wn.append(['Vendor', 'Name', 'Type', 'Resource group', 'Region', 'Size', 'Zones', 'IP forwarding', 'Private IPs', 'Public IPs', 'Subnets', 'Load balancers', 'Licence', 'Image']); hdr(wn)
        for v in nv['nvas']:
            wn.append([v['vendor_label'], v['name'], v['kind'], v['rg'], v['location'], v['size'], ','.join(map(str, v['zones'])), {True: 'yes', False: 'no', None: ''}[v['ip_fwd']], ', '.join(v['ips']), ', '.join(v['public_ips']), ', '.join(v['subnets']), ', '.join(v['lbs']), v['licence'], v['image']])
        wf = wb.create_sheet('Traffic steering')
        wf.append(['VNet', 'Subnet', 'Prefix', 'Role', 'Route table', 'NSG', 'Internet / default path', 'Status', 'East-west routes via appliances', 'On-premises']); hdr(wf)
        for r in nv['steering']:
            wf.append([r['vnet'], r['subnet'], r['prefix'], r['role'], r['route_table'], 'yes' if r['nsg'] else 'no', r['default'], r['status'], '; '.join(r['east_west']), r['to_onprem']])
        cf = nv.get('config')
        if cf:
            wp = wb.create_sheet('FortiGate policies')
            wp.append(['ID', 'Name', 'From', 'To', 'Source', 'Destination', 'Service', 'Action', 'NAT', 'Log', 'Security profiles', 'Disabled']); hdr(wp)
            for x in cf['policies']:
                wp.append([x['id'], x['name'], x['src'], x['dst'], x['srcaddr'], x['dstaddr'], x['service'], x['action'], 'yes' if x['nat'] else '', x['log'], 'yes' if x['utm'] else 'no', 'yes' if x['disabled'] else ''])
            wv = wb.create_sheet('FortiGate VIPs and VPN')
            wv.append(['Kind', 'Name', 'External', 'Maps to', 'Azure resource', 'Detail']); hdr(wv)
            for v in cf['vips']:
                wv.append(['VIP', v['name'], v['extip'], v['mappedip'], v['target'], f"{v['extport']}->{v['mappedport']} {v['protocol']}" if v['portforward'] else 'all ports'])
            for t in cf['ipsec']:
                wv.append(['IPsec', t['name'], t['remote'], '', '', f"IKEv{t['ike']} {t['proposal']} {t['dh']}"])
    tp = res.get('topology')
    if tp:
        wt = wb.create_sheet('Network topology')
        wt.append(['Virtual network', 'Role', 'Address space', 'Region', 'Subscription', 'Subnets', 'Subnets with NSG', 'Peered to hub', 'Workloads inside']); hdr(wt)
        import waf_topology
        for role, vs in (('Hub', [tp['hub']] if tp['hub'] else []), ('Spoke', tp['spokes']), ('Not peered', tp['isolated'])):
            for v in vs:
                wt.append([v['name'], role, ', '.join(v['space']), v['location'], v['sub'], len(v['subnets']), sum(1 for s in v['subnets'] if s['nsg']), v.get('hub_state') or '',
                           ', '.join(f"{c} {l}" for t, l in waf_topology.KEY for c in [v['res'].get(t, 0)] if c)])
        wt.append([]); wt.append(['Hub-and-spoke check', 'Result', 'Detail'])
        for c in tp['checks']:
            wt.append([c['check'], 'Yes' if c['ok'] else 'No', c['detail']])
    if res.get('register'):
        wr = wb.create_sheet('Service register')
        wr.append(['Service', 'Type', 'Resource group', 'Subscription', 'Region', 'SKU / size', f"Cost 30d ({s['currency']})", 'Usage (30 days)', 'Verdict', 'Why / suggestion', 'Security flags', 'Findings']); hdr(wr)
        for x in res['register']:
            wr.append([x['name'], x['type'], x['rg'], x['sub'], x['location'], x['sku'], x['cost_30d'], x['usage'], x['verdict'], x['why'], x['security_flags'], x['flags']])
    if res.get('entry_points'):
        we = wb.create_sheet('Exposure map')
        we.append(['Kind', 'Name', 'Detail', 'Resource group', 'Risk']); hdr(we)
        for x in res['entry_points']:
            we.append([x['kind'], x['name'], x['detail'], x.get('rg') or '', x['risk']])
    ws.append(['Pillar', 'Score /100', 'Rating', 'Findings', 'High severity'])
    for p, v in res['scores'].items():
        ws.append([p, v['score'], v['rating'], v['findings'], v['high']])
    ws.append([]); ws.append(['Executive summary']); ws.append([res.get('executive_summary', '')])
    ws.column_dimensions['A'].width = 34; ws.column_dimensions['B'].width = 28
    ws2 = wb.create_sheet('Findings')
    ws2.append(['Module', 'Pillar', 'Area', 'Severity', 'Finding', 'Affected', 'Of', 'Est. saving / 30d', 'Estimate basis', 'Recommendation', 'Source'])
    hdr(ws2)
    for f in res['findings']:
        ws2.append([eng.MODULES.get(f.get('module'), ''), f['pillar'], f['area'], f['severity'], f['title'], f['count'], f.get('population') or '', f['saving'] or '', f.get('basis', ''), f['recommendation'], f.get('source', '')])
    for col, w in zip('ABCDEFGHIJK', (30, 22, 18, 10, 60, 9, 7, 16, 40, 70, 16)):
        ws2.column_dimensions[col].width = w
    ws2.freeze_panes = 'A2'
    ws3 = wb.create_sheet('Affected resources')
    ws3.append(['Pillar', 'Finding', 'Severity', 'Resource', 'Type', 'Resource group', 'Subscription', 'Region', 'Detail', 'Est. saving / 30d'])
    hdr(ws3)
    for f in res['findings']:
        for i in f['items']:
            ws3.append([f['pillar'], f['title'], f['severity'], i['name'], i['type'], i['rg'], i['sub'], i['location'], i['detail'], i['saving'] or ''])
    for col, w in zip('ABCDEFGHIJ', (22, 50, 10, 30, 18, 24, 12, 14, 70, 14)):
        ws3.column_dimensions[col].width = w
    ws3.freeze_panes = 'A2'
    ws4 = wb.create_sheet('Utilisation')
    ws4.append(['Resource', 'Resource group', 'Size / tier', 'vCPU', 'Memory GB', 'State', 'CPU avg %', 'CPU peak %', 'CPU p95 of daily peaks %', 'Memory used avg %', 'Cost 30d', 'Verdict', 'Suggested size'])
    hdr(ws4)
    for u in res['utilization']:
        ws4.append([u.get('name'), u.get('rg'), u.get('size'), u.get('vcpu'), u.get('memory_gb'), u.get('power'), u.get('cpu_avg'), u.get('cpu_max'), u.get('cpu_p95'), u.get('mem_used_avg'), u.get('cost_30d'), u.get('verdict'), u.get('target')])
    for col, w in zip('ABCDEFGHIJKLM', (30, 24, 22, 7, 10, 12, 10, 11, 14, 14, 10, 16, 20)):
        ws4.column_dimensions[col].width = w
    ws4.freeze_panes = 'A2'
    ws5 = wb.create_sheet('Landing zone')
    ws5.append(['Check', 'Result', 'Evidence', 'What to do'])
    hdr(ws5)
    for l in res['landing_zone']:
        ws5.append([l['check'], 'In place' if l['ok'] else 'Gap', l['evidence'], l['fix']])
    for col, w in zip('ABCD', (58, 10, 60, 80)):
        ws5.column_dimensions[col].width = w
    ws6 = wb.create_sheet('Verified and gaps')
    ws6.append(['Evidence source', 'Status', 'Role needed'])
    hdr(ws6)
    for v in res.get('verified', []):
        ws6.append([v['source'], v['status'], v['role']])
    ws6.append([]); ws6.append(['Still needs evidence', 'Module'])
    for n in res.get('needs_evidence', []):
        ws6.append([n['item'], n['module']])
    ws6.column_dimensions['A'].width = 80; ws6.column_dimensions['B'].width = 22; ws6.column_dimensions['C'].width = 40
    ws7 = wb.create_sheet('WAF coverage map')
    ws7.append(['Web app', 'Kind', 'Default hostname', 'Public', 'Front end in front', 'Resource group'])
    hdr(ws7)
    for w in res.get('waf_map', []):
        ws7.append([w['app'], w['kind'], w['host'], 'yes' if w['public'] else 'no', w['front'], w['rg']])
    for col, w in zip('ABCDEF', (30, 14, 50, 8, 40, 24)):
        ws7.column_dimensions[col].width = w
    # deep-dive sheets
    def sheet(title, header, rows, widths):
        w_ = wb.create_sheet(title)
        w_.append(header)
        hdr(w_)
        for r_ in rows:
            w_.append(r_)
        for i, wd in enumerate(widths):
            w_.column_dimensions[chr(65 + i)].width = wd
        for row in w_.iter_rows(min_row=2):
            for c_ in row:
                c_.alignment = Alignment(wrap_text=True, vertical='top')
    idle = res.get('idle') or {}
    if idle.get('rows'):
        sheet('Idle and unused', ['Resource', 'Type', 'Resource group', 'Subscription', 'State', 'Idle days', 'Age bucket', 'Evidence', 'Cost 30d', 'Action', 'Saving / month', 'Confidence'],
              [[x['name'], x['type'], x['rg'], x['sub'], x['state'], x['idle_days'], x['bucket'], x['evidence'], x['cost_30d'], x['action'], x['saving_30d'], x['confidence']] for x in idle['rows']],
              [26, 16, 22, 12, 24, 10, 20, 60, 11, 34, 14, 12])
    an = res.get('analytics') or {}
    if an:
        sheet('Savings analysis', ['Saving category', 'Estimated saving / month'], [[a_, b_] for a_, b_ in an.get('saving_by_category', [])] + [[], ['Spend by service', 'Cost 30d']] + [[a_, b_] for a_, b_ in an.get('spend_by_service', [])], [46, 24])
    net = res.get('network') or {}
    if net.get('has_data'):
        sheet('Network flows', ['Client', 'Network / subnet', 'Data service', 'Path', 'Verdict', 'Risk', 'Likely pair', 'Hops', 'Explanation'],
              [[f['client'], f"{f['vnet']} / {f['subnet']}", f['target'], f['path'], f['verdict'], f['risk'], 'yes' if f['likely'] else '', ' -> '.join(h['t'] for h in f['hops']), f['explain']] for f in net['flows']],
              [40, 28, 30, 36, 34, 8, 10, 70, 90])
        sheet('Internet egress', ['Virtual network', 'Subnet', 'Range', 'NSG', 'Route table', 'How Internet-bound traffic leaves', 'Inspected', 'Risk', 'Hosts', 'Service endpoints'],
              [[e['vnet'], e['subnet'], e['prefix'], e['nsg'], e['route_table'], e['egress'], 'yes' if e['inspected'] else 'no', e['risk'], e['hosts'], e['service_endpoints']] for e in net['egress']],
              [22, 18, 18, 18, 18, 70, 10, 8, 28, 22])
        sheet('VNet to VNet', ['From \\ To'] + net.get('vnet_names', []), [[r_['vnet']] + [c_['text'] for c_ in r_['cells']] for r_ in net['vnet_matrix']], [24] + [26] * len(net.get('vnet_names', [])))
        sheet('Route tables', ['Route table', 'Routes', 'Attached to subnets', 'BGP propagation off'], [[t['name'], '; '.join(t['routes']), ', '.join(t['subnets']), 'yes' if t['bgp_off'] else 'no'] for t in net['route_tables']], [26, 70, 50, 14])
    K = res.get('cost_report')
    if K and K.get('has_cost') and K.get('ops'):
        S_ = K['sum']
        sheet('Cost summary', ['Item', 'Conservative', 'Optimistic'], [['Current monthly spend (30 days)', S_['spend'], S_['spend']], ['Gross saving per month', S_['gross_cons'], S_['gross_opt']], ['Less overlap on compute levers', -S_['overlap_cons'], -S_['overlap_opt']],
              ['Net saving per month', S_['net_cons'], S_['net_opt']], ['Net saving per year', round(12 * S_['net_cons'], 2), round(12 * S_['net_opt'], 2)], ['Net saving over 3 years', round(36 * S_['net_cons'], 2), round(36 * S_['net_opt'], 2)],
              ['Optimised monthly spend', S_['opt_spend_cons'], S_['opt_spend_opt']], ['Reduction in monthly bill %', S_['pct_cons'], S_['pct_opt']], [], ['Lever', 'Conservative', 'Optimistic', 'Opportunities']] +
             [[lv['name'], lv['cons'], lv['opt'], lv['n']] for lv in S_['levers']], [44, 16, 16, 14])
        sheet('Opportunities', ['ID', 'Lever', 'Area', 'Remediation', 'Effort', 'Phase', 'Downtime', 'Saved / month (cons.)', 'Saved / month (opt.)', 'Saved / year (opt.)', 'Affected', 'Basis', 'Examples'],
              [[o['id'], wc_.LEVERS[o['lever']][0], o['area'], o['action'], o['effort'], ('0-30 days', '30-60 days', '60-90 days')[o['phase']], o['downtime'], o['cons'], o['opt'], round(12 * o['opt'], 2), o['count'], o['basis'], ', '.join(o['items'])] for o in K['ops']],
              [9, 24, 32, 70, 9, 11, 20, 14, 14, 14, 9, 50, 40])
        sheet('Roadmap', ['Phase', 'Window', 'ID', 'Area', 'Saved / month (cons.)', 'Saved / month (opt.)'], [[p_['name'], p_['tag'], o['id'], o['area'], o['cons'], o['opt']] for p_ in K['phases'] for o in p_['items']], [14, 12, 9, 44, 16, 16])
        sheet('Downtime plan', ['Change', 'Impacted resources', 'Why', 'Estimated downtime'], [[d_['change'], d_['resources'], d_['why'], d_['down']] for d_ in K['downtime']], [36, 40, 60, 20])
        sheet('Spend by category', ['Category', 'Cost / 30 days'], [[k_, v_] for k_, v_ in K['categories']], [34, 16])
        sheet('Top meters', ['Meter', 'Category', 'Cost / 30 days', '% of spend'], [[m['meter'], m['category'], m['cost'], m['pct']] for m in K['top_meters']], [60, 22, 16, 12])
        sheet('Monthly trend', ['Month', 'Cost', 'Spike'], [[t['month'], t['cost'], 'yes' if t['spike'] else ''] for t in K['trend']], [12, 14, 8])
        R_ = K['reserved']
        if R_['rows']:
            sheet('Reserved instances', ['VM', 'Size', 'PAYG / month', '1-yr RI', '3-yr RI', '1-yr Savings Plan', '3-yr Savings Plan', 'Saved / month (3-yr RI)', 'Price source'],
                  [[x['name'], x['size'], x['payg'], x['ri1'], x['ri3'], x['sp1'], x['sp3'], x['save'], 'Retail Prices API' if x['priced'] else 'flat estimate'] for x in R_['rows']], [26, 22, 14, 12, 12, 16, 16, 20, 18])
        if K['apps']['rows']:
            sheet('App Services', ['App', 'Status', 'Region', 'Plan', 'Tier', 'Cost / month', '3-yr RI / month', 'Saved / month'], [[x['name'], x['status'], x['region'], x['plan'], x['tier'], x['cost'], x['ri'], x['save']] for x in K['apps']['rows']], [30, 12, 14, 26, 10, 14, 16, 14])
        if K['cleanup']['rows']:
            sheet('Clean-up', ['Category', 'Count', 'Saved / month (up to)', 'Action', 'Examples'], [[x['label'], x['count'], round(x['saving'], 2), x['action'], ', '.join(x['names'][:6])] for x in K['cleanup']['rows']], [34, 8, 18, 70, 50])
        if K['backup']['rows']:
            sheet('Backup vaults', ['Vault', 'Region', 'Storage redundancy', 'Protected items', 'Types', 'Policies', 'Failed backups', 'Cost / 30 days', 'Saved / month (cons.)', 'Saved / month (opt.)', 'Recommendation'],
                  [[x['name'], x['region'], x['redundancy'], x['items'], x['types'], x['policies'], x['failed'], x['cost'], x['cons'], x['opt'], x['rec']] for x in K['backup']['rows']], [26, 12, 18, 12, 30, 24, 10, 12, 14, 14, 70])
    A = res.get('architecture')
    if A:
        sheet('Endpoints by service', ['Service', 'Layer', 'Total', 'Public', 'Restricted', 'Private', 'Internal', 'Private endpoints', 'Public examples'],
              [[e['type'], e['layer'], e['total'], e['Public'], e['Restricted'], e['Private'], e['Internal'], e['private_endpoints'], ', '.join(e['examples'])] for e in A['endpoints']], [28, 10, 8, 8, 10, 8, 8, 14, 50])
        sheet('Internet-facing', ['Resource', 'Type', 'Subscription', 'Resource group', 'Region', 'Exposure', 'How', 'In front of it'],
              [[x['name'], x['type'], x['sub'], x['rg'], x['region'], x['state'], x['how'], x['front']] for x in A['exposed']], [28, 22, 12, 22, 14, 11, 40, 30])
        sheet('Guardrails and observability', ['Control', 'Coverage %', 'Detail', 'How to close the gap'], [[r_['check'], r_['pct'], r_['detail'], r_['fix']] for r_ in A['observability']], [44, 12, 44, 70])
        fr = [[a['name'], 'Foundry / AI service', a['region'], a['risk'], k['name'], 'Pass' if k['ok'] else 'Fail', k['detail']] for a in A['foundry']['accounts'] for k in a['checks']]
        fr += [[h['name'], 'Foundry hub / ML workspace', h['region'], h['risk'], k['name'], 'Pass' if k['ok'] else 'Fail', k['detail']] for h in A['foundry']['hubs'] for k in h['checks']]
        if fr:
            sheet('AI Foundry security', ['Resource', 'Kind', 'Region', 'Risk', 'Check', 'Result', 'Detail'], fr, [26, 24, 12, 8, 24, 8, 70])
        sheet('Estate', ['Subscription', 'Resources'] + A['estate']['region_names'], [[m['sub'], m['total']] + m['cells'] for m in A['estate']['matrix']], [16, 10] + [12] * len(A['estate']['region_names']))
    wb.save(path)


def build_pdf_legacy(rec):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    NAVY, GREY = colors.HexColor('#0b2545'), colors.HexColor('#5b6b7f')
    SEVC = {'High': colors.HexColor('#c0392b'), 'Medium': colors.HexColor('#d68910'), 'Low': colors.HexColor('#5b6b7f')}
    SS = getSampleStyleSheet()
    H1 = ParagraphStyle('h1', parent=SS['Heading1'], textColor=NAVY, fontSize=16, spaceAfter=6)
    H2 = ParagraphStyle('h2', parent=SS['Heading2'], textColor=NAVY, fontSize=11.5, spaceBefore=8, spaceAfter=3)
    P = ParagraphStyle('p', parent=SS['BodyText'], fontSize=8.5, leading=11)
    SM = ParagraphStyle('sm', parent=P, fontSize=7.2, leading=9)
    NOTE = ParagraphStyle('n', parent=P, textColor=GREY, fontSize=7.3)
    E = lambda s: str(s if s is not None else '').replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
    p = lambda s, st=SM: Paragraph(E(s), st)
    res = rec['result']
    s = res['summary']
    cur = s['currency']
    buf = io.BytesIO()
    W = landscape(A4)
    doc = SimpleDocTemplate(buf, pagesize=W, leftMargin=14 * mm, rightMargin=14 * mm, topMargin=13 * mm, bottomMargin=13 * mm, title='Azure Well-Architected assessment')
    fw = W[0] - 28 * mm
    TS = lambda extra=(): TableStyle([('BACKGROUND', (0, 0), (-1, 0), NAVY), ('TEXTCOLOR', (0, 0), (-1, 0), colors.white), ('FONTSIZE', (0, 0), (-1, -1), 7.2), ('GRID', (0, 0), (-1, -1), .25, colors.HexColor('#c9d3df')),
                                      ('VALIGN', (0, 0), (-1, -1), 'TOP'), ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor('#f7f9fc')])] + list(extra))
    import waf_report_ext as ext
    ctx = {'fw': fw, 'P': P, 'SM': SM, 'NOTE': NOTE, 'H1': H1, 'H2': H2, 'E': E, 'p': p, 'TS': TS}
    S = [Paragraph('Azure Well-Architected assessment', ParagraphStyle('t', parent=H1, fontSize=22)), Paragraph(E(rec.get('customer') or rec['tenant']), H2)]
    meta = [[p('Assessed (UTC)'), p(rec['time'].replace('T', ' ')), p('Directory'), p(rec['tenant'])],
            [p('Subscriptions'), p(', '.join(x[:8] for x in rec['subscriptions'])), p('Resources assessed'), p(f"{s['resources']} (usage metrics read for {s['metrics_read']})")],
            [p('Spend, last 30 days'), p(f"{cur} {s['cost_30d']:,.0f}"), p('Estimated saving / month'), p(f"{cur} {s['estimated_saving_30d']:,.0f} (estimate)")]]
    t = Table(meta, colWidths=[fw * .16, fw * .34, fw * .16, fw * .34])
    t.setStyle(TableStyle([('GRID', (0, 0), (-1, -1), .3, colors.HexColor('#c9d3df')), ('BACKGROUND', (0, 0), (0, -1), colors.HexColor('#eef2f7')), ('BACKGROUND', (2, 0), (2, -1), colors.HexColor('#eef2f7'))]))
    S += [t, Spacer(1, 6), Paragraph('Well-Architected scorecard (indicative)', H2)]
    rows = [['Pillar', 'Score', 'Rating', 'Findings', 'High', 'What it covers']]
    extra = []
    for i, (pil, v) in enumerate(res['scores'].items(), 1):
        rows.append([p(pil), p(f"{v['score']}/100"), p(v['rating']), p(str(v['findings'])), p(str(v['high'])), p(PILLAR_BLURB[pil])])
        extra.append(('TEXTCOLOR', (2, i), (2, i), colors.HexColor('#1e8449') if v['rating'] == 'Good' else (colors.HexColor('#d68910') if v['rating'] == 'Fair' else colors.HexColor('#c0392b'))))
    t = Table(rows, colWidths=[fw * .17, fw * .08, fw * .12, fw * .08, fw * .06, fw * .49])
    t.setStyle(TS(extra))
    S += [t, Paragraph('Executive summary', H2), Paragraph(E(res.get('executive_summary', '')), P),
          Paragraph('Scores start at 100 and lose points per finding by severity and by the share of resources affected. They are a guide to prioritise work, not a Microsoft rating.', NOTE), PageBreak()]
    ext.dashboard(S, res, ctx)
    S.append(PageBreak())
    # top actions, modules, verified and gaps
    tp = res.get('topology')
    if tp:
        import waf_topology
        S.append(Paragraph('Client landscape: network architecture (hub and spoke)', H1))
        S.append(Paragraph(E({'hub-and-spoke': 'A hub-and-spoke design is in place.', 'partial': 'A hub-and-spoke design is partly in place; gaps are marked in red.', 'hub-only': 'A hub network was found but no spoke is peered to it.',
                              'none': 'No hub-and-spoke design was found.'}[tp['state']] + f" {tp['vnets']} virtual network(s) across {len(tp['subs'])} subscription(s). Green is connected and compliant, red is missing or broken. Built from the read-only inventory; it shows configured networks and peerings, not observed traffic."), NOTE))
        S.append(waf_topology.draw_pdf(waf_topology.shapes(tp), min(fw * 0.99, 212 * mm)))
        S.append(PageBreak())
        vrows = [['Virtual network', 'Role', 'Address space', 'Region', 'Subnets (NSG)', 'Peered to hub', 'Workloads inside']]
        for role, vs in (('Hub', [tp['hub']] if tp['hub'] else []), ('Spoke', tp['spokes']), ('Not peered', tp['isolated'])):
            for v in vs:
                vrows.append([p(v['name']), p(role), p(', '.join(v['space'])), p(v['location']), p(f"{len(v['subnets'])} ({sum(1 for s in v['subnets'] if s['nsg'])})"), p(v.get('hub_state') or ('n/a' if role == 'Hub' else 'No')),
                              p(', '.join(f"{c} {l}" for t, l in waf_topology.KEY for c in [v['res'].get(t, 0)] if c) or 'none')])
        t = Table(vrows, colWidths=[fw * w for w in (.2, .08, .17, .09, .1, .1, .26)], repeatRows=1)
        t.setStyle(TS())
        S += [Paragraph('Virtual networks in the landscape', H2), t, Paragraph('Hub-and-spoke readiness', H2)]
        t = Table([['Check', 'Result', 'Detail']] + [[p(c['check']), p('Yes' if c['ok'] else 'No'), p(c['detail'])] for c in tp['checks']], colWidths=[fw * .5, fw * .08, fw * .42], repeatRows=1)
        t.setStyle(TS())
        S.append(t)
        if tp['state'] != 'hub-and-spoke':
            S += [PageBreak(), Paragraph('Recommended target: hub-and-spoke landing zone', H1), waf_topology.draw_pdf(waf_topology.target_shapes(), min(fw * 0.99, 212 * mm))]
        S.append(PageBreak())
    ext.network_section(S, res, ctx)
    try:
        ext.architecture_section(S, res, ctx)
    except Exception as exc:
        S.append(Paragraph('Architecture section could not be drawn: ' + str(exc)[:120], ctx['NOTE']))
    S.append(PageBreak())
    S.append(Paragraph('Highest-value actions', H1))
    rows = [['#', 'Module', 'Action', 'Sev.', 'Affected', f'Est. {cur}/month', 'What to do']]
    for i, a in enumerate(res.get('top_actions', []), 1):
        rows.append([p(str(i)), p(a['module']), p(a['title']), p(a['severity']), p(str(a['count'])), p(f"{a['saving']:,.0f}" if a['saving'] else ''), p(a['recommendation'])])
    t = Table(rows, colWidths=[fw * w for w in (.03, .13, .25, .06, .07, .09, .37)], repeatRows=1)
    t.setStyle(TS())
    S.append(t)
    S.append(PageBreak())
    ep = res.get('entry_points') or []
    S.append(Paragraph('Exposure review: every way in from outside', H1))
    S.append(Paragraph(E('Lists public IPs and the service each one fronts, PaaS endpoints reachable from the Internet, and the risky settings found by the deep checks (open NSG rules, password or key access, unknown VM extensions, privileged service principals). Hidden persistence cannot be ruled out from configuration alone: Entra ID sign-in logs, guest users and MFA need the Entra and log evidence listed under data still needed.'), NOTE))
    rows = [['Kind', 'Name', 'Detail', 'Resource group', 'Risk']] + [[p(x['kind']), p(x['name']), p(x['detail']), p(x.get('rg') or ''), p(x['risk'])] for x in ep[:60]]
    if len(rows) == 1:
        rows.append([p('None'), p('No Internet entry points found in the inventory'), p(''), p(''), p('')])
    t = Table(rows, colWidths=[fw * w for w in (.14, .22, .38, .16, .10)], repeatRows=1)
    t.setStyle(TS())
    S.append(t)
    sec = [f for f in res['findings'] if f['module'] in ('security', 'waf') and f['area'] in ('Hidden access', 'Network', 'Identity', 'Data protection')][:25]
    if sec:
        S.append(Paragraph('Security configuration findings behind these entry points', H2))
        rows = [['Sev.', 'Finding', 'Affected', 'Examples', 'Fix']] + [[p(f['severity']), p(f['title']), p(str(f['count'])), p('; '.join(i['name'] for i in f['items'][:4])), p(f['recommendation'])] for f in sec]
        t = Table(rows, colWidths=[fw * w for w in (.06, .27, .07, .22, .38)], repeatRows=1)
        t.setStyle(TS())
        S.append(t)
    reg = res.get('register') or []
    if reg:
        S += [PageBreak(), Paragraph('Service register: SKU, cost and verdict for every service', H1),
              Paragraph(E(f'{len(reg)} services. Cost is the actual 30-day charge. Verdict: Right-sized = usage within healthy range; Downsize or remove = low use, idle, orphaned or premium SKU in non-production; Upsize = under pressure; Not measured = no usage metric for this type, judge from SKU and cost. Largest cost first.'), NOTE)]
        rows = [['Service', 'Type', 'Resource group', 'Region', 'SKU / size', f'{cur} 30d', 'Usage (30 days)', 'Verdict', 'Why / suggestion']]
        for x in reg[:400]:
            rows.append([p(x['name']), p(x['type']), p(x['rg']), p(x['location']), p(x['sku']), p(f"{x['cost_30d']:,.0f}"), p(x['usage']), p(x['verdict']), p(x['why'])])
        t = Table(rows, colWidths=[fw * w for w in (.14, .09, .1, .06, .12, .05, .14, .09, .21)], repeatRows=1)
        t.setStyle(TS())
        S.append(t)
        if len(reg) > 400:
            S.append(Paragraph(E(f'Showing the 400 highest-cost services of {len(reg)}. The Excel file lists all of them.'), NOTE))
    S.append(PageBreak())
    S.append(Paragraph('Modules assessed', H2))
    rows = [['Module', 'Findings', 'High', f'Est. saving {cur}/month']] + [[p(m['name']), p(str(m['findings'])), p(str(m['high'])), p(f"{m['saving']:,.0f}" if m['saving'] else '')] for m in res.get('modules', {}).values() if m['selected']]
    t = Table(rows, colWidths=[fw * .45, fw * .1, fw * .1, fw * .2])
    t.setStyle(TS())
    S.append(t)
    S.append(Paragraph('What was verified, and what still needs evidence', H2))
    rows = [['Evidence source', 'Status', 'Role needed']] + [[p(v['source']), p({'ok': 'Read', 'failed': 'Could not read', 'skipped': 'Not requested'}.get(v['status'], v['status'])), p(v['role'])] for v in res.get('verified', [])]
    t = Table(rows, colWidths=[fw * .4, fw * .15, fw * .3])
    t.setStyle(TS())
    S += [t, Spacer(1, 4)] + [Paragraph('• ' + E(n['item']) + ' <font color="#5b6b7f">(' + E(n['module']) + ')</font>', P) for n in res.get('needs_evidence', [])]
    S.append(PageBreak())
    if res.get('idle') and res['idle'].get('rows'):
        ext.idle_section(S, res, ctx)
        S.append(PageBreak())
    # cost
    S.append(Paragraph('Cost and utilisation', H1))
    if s['cost_by_service']:
        rows = [['Azure service', f'Cost, last 30 days ({cur})']] + [[p(a), p(f'{b:,.0f}')] for a, b in s['cost_by_service'][:12]]
        t = Table(rows, colWidths=[fw * .4, fw * .2])
        t.setStyle(TS())
        S.append(t)
    sav = [f for f in res['findings'] if f['pillar'] == 'Cost Optimization' and f['saving']]
    if sav:
        rows = [['Saving opportunity', 'Affected', f'Est. {cur}/month', 'Basis']] + [[p(f['title']), p(str(f['count'])), p(f"{f['saving']:,.0f}"), p(f.get('basis', ''))] for f in sav]
        S += [Paragraph('Where the savings are', H2)]
        t = Table(rows, colWidths=[fw * .42, fw * .08, fw * .12, fw * .38], repeatRows=1)
        t.setStyle(TS())
        S += [t, Paragraph('Savings overlap (for example a VM that is both right-sized and covered by a reservation), so do not add them up blindly. All are estimates for the last 30 days of actual cost.', NOTE)]
    S.append(Paragraph('Resource utilisation and right-sizing (30-day Azure Monitor metrics)', H2))
    rows = [['Resource', 'Size / tier', 'State', 'CPU avg %', 'CPU peak %', 'Memory used %', f'Cost 30d', 'Verdict', 'Suggested']]
    vc = []
    for u in [u for u in res['utilization'] if u.get('verdict') not in ('No metrics',)][:60]:
        rows.append([p(u.get('name')), p(u.get('size')), p(u.get('power')), p(u.get('cpu_avg')), p(u.get('cpu_max')), p(u.get('mem_used_avg')), p(u.get('cost_30d')), p(u.get('verdict')), p(u.get('target')) if u.get('target') else ''])
        if u.get('verdict') == 'Scale down':
            vc.append(('TEXTCOLOR', (7, len(rows) - 1), (7, len(rows) - 1), colors.HexColor('#d68910')))
        elif u.get('verdict') == 'Scale up / out':
            vc.append(('TEXTCOLOR', (7, len(rows) - 1), (7, len(rows) - 1), colors.HexColor('#c0392b')))
    if len(rows) > 1:
        t = Table(rows, colWidths=[fw * w for w in (.2, .14, .08, .07, .07, .09, .08, .13, .14)], repeatRows=1)
        t.setStyle(TS(vc))
        S.append(t)
    else:
        S.append(Paragraph('No usage metrics could be read (check that your account has Monitoring Reader or Reader on the subscription).', P))
    S.append(PageBreak())
    # findings per pillar
    for pil in eng.PILLARS:
        fl = [f for f in res['findings'] if f['pillar'] == pil]
        S.append(Paragraph(f"{pil} · {res['scores'][pil]['score']}/100 · {res['scores'][pil]['rating']}", H1))
        S.append(Paragraph(PILLAR_BLURB[pil], P))
        if not fl:
            S += [Paragraph('No findings from the checks that could be run.', P), PageBreak()]
            continue
        rows = [['Sev.', 'Area', 'Finding', 'Affected', 'Est. saving', 'What to do', 'Examples']]
        ex = []
        for f in fl:
            names = ', '.join(i['name'] for i in f['items'][:5]) + (' …' if f['count'] > 5 else '')
            rows.append([p(f['severity']), p(f['area']), p(f['title']), p(f"{f['count']}" + (f" of {f['population']}" if f.get('population') else '')), p(f"{f['saving']:,.0f}" if f['saving'] else ''), p(f['recommendation']), p(names)])
            ex.append(('TEXTCOLOR', (0, len(rows) - 1), (0, len(rows) - 1), SEVC.get(f['severity'], GREY)))
        t = Table(rows, colWidths=[fw * w for w in (.05, .09, .21, .07, .07, .31, .20)], repeatRows=1)
        t.setStyle(TS(ex))
        S += [t, PageBreak()]
    # landing zone
    S.append(Paragraph('Landing zone and network design', H1))
    rows = [['Check', 'Result', 'Evidence', 'What to do']] + [[p(l['check']), p('In place' if l['ok'] else 'GAP'), p(l['evidence']), p('' if l['ok'] else l['fix'])] for l in res['landing_zone']]
    t = Table(rows, colWidths=[fw * .32, fw * .08, fw * .28, fw * .32], repeatRows=1)
    t.setStyle(TS([('TEXTCOLOR', (1, i), (1, i), colors.HexColor('#1e8449') if l['ok'] else colors.HexColor('#c0392b')) for i, l in enumerate(res['landing_zone'], 1)]))
    S.append(t)
    if res.get('modernization'):
        S.append(Paragraph('Modernisation candidates', H2))
        rows = [['Workload type', 'VMs', 'Option', 'Examples']] + [[p(m['category']), p(str(m['count'])), p(m['advice']), p(', '.join(m['examples']))] for m in res['modernization']]
        t = Table(rows, colWidths=[fw * .18, fw * .06, fw * .50, fw * .26], repeatRows=1)
        t.setStyle(TS())
        S.append(t)
    S.append(Paragraph('Limits of this assessment', H2))
    lim = ['Read-only: it reads Resource Graph, Advisor, Defender for Cloud, Cost Management and Azure Monitor. Nothing was changed.',
           'Findings come from configuration and 30-day platform metrics. Memory metrics only exist where the VM reports them; application behaviour, licensing entitlement and business criticality need a customer conversation.',
           'Modernisation candidates are based on image and OS only. Run Azure Migrate application discovery before committing to PaaS or containers.',
           'Savings are estimates. Confirm with the Azure Pricing Calculator before quoting them.'] + res.get('warnings', [])[:8]
    S += [Paragraph('• ' + E(x), P) for x in lim]

    def foot(c, d):
        c.saveState(); c.setFont('Helvetica', 7); c.setFillColor(GREY)
        c.drawString(14 * mm, 7 * mm, 'Cloud Command Center · Azure Well-Architected assessment · ' + (rec.get('customer') or ''))
        c.drawRightString(W[0] - 14 * mm, 7 * mm, 'Page %d' % d.page); c.restoreState()
    doc.build(S, onFirstPage=foot, onLaterPages=foot)
    return buf.getvalue()


# ----------------------------------------------------------------------------- routes
def install(handler_cls):
    if getattr(handler_cls, '_waf_installed', False):
        return
    real_get, real_post = handler_cls.do_GET, handler_cls.do_POST
    G = ('/ai/waf/diag', '/waf-assessment', '/ai/waf/tenants', '/ai/waf/subs', '/ai/waf/state', '/ai/waf/result', '/ai/waf/history', '/ai/waf/pdf', '/ai/waf/xlsx', '/ai/waf/topology', '/ai/waf/boq', '/ai/waf/pptx', '/ai/waf/proposal', '/ai/waf/migration', '/ai/waf/resources', '/ai/waf/inventory')

    def do_GET(self):
        path, _, qs = self.path.partition('?')
        if path not in G:
            return real_get(self)
        user = self._user()
        if not user:
            if path == '/waf-assessment':
                self.send_response(302); self.send_header('Location', '/'); self.send_header('Content-Length', '0'); self.end_headers(); return
            return self.send(401, {'error': 'Sign in first.'})
        q = urllib.parse.parse_qs(qs)
        a = lambda k: (q.get(k) or [''])[0]
        try:
            import boq_compliance
            from discovery.azure_discovery import check_tenant, list_subscriptions, list_tenants
            if path == '/ai/waf/proposal' and a('mode') == 'initiate':
                import waf_proposal
                cust = ' '.join(a('customer').split())[:80] or 'the Customer'
                data = waf_proposal.build_docx({'mode': 'initiate', 'customer': cust, 'id': dt.datetime.now().strftime('%y%m%d%H%M'), 'time': dt.datetime.now().isoformat(timespec='seconds')})
                self.send_response(200)
                self.send_header('Content-Type', 'application/vnd.openxmlformats-officedocument.wordprocessingml.document')
                self.send_header('Content-Disposition', 'attachment; filename="Noventiq_assessment_proposal.docx"')
                self.send_header('Content-Length', str(len(data))); self.end_headers(); self.wfile.write(data)
                return
            if path == '/waf-assessment':
                from waf_page import PAGE
                try:
                    from partner_azure import NAV
                except Exception:
                    NAV = ''
                return self.send_raw(200, PAGE.replace('__CGNAV__', NAV).encode('utf-8'), 'text/html; charset=utf-8', 'no-store')
            if path == '/ai/waf/diag':
                import os, sys
                srv = sys.modules.get('__main__') if hasattr(sys.modules.get('__main__'), 'msal_app') else sys.modules.get('server_app')
                d = {'user': user, 'replica': os.environ.get('CONTAINER_APP_REPLICA_NAME', ''), 'revision': os.environ.get('CONTAINER_APP_REVISION', '')}
                try:
                    p = srv.cache_path(user)
                    d['cache_file'] = p.is_file()
                    ap, _c = srv.msal_app(user)
                    d['accounts'] = [x.get('username') for x in ap.get_accounts()]
                except Exception as e:
                    d['cache_error'] = type(e).__name__ + ': ' + str(e)[:150]
                try:
                    d['directories'] = len(list_tenants(boq_compliance._call(user, None)))
                except Exception as e:
                    d['directories_error'] = str(e)[:300]
                return self.send(200, d)
            if path == '/ai/waf/tenants':
                return self.send(200, {'tenants': list_tenants(boq_compliance._call(user, None))})
            if path == '/ai/waf/subs':
                t = check_tenant(a('tenant'))
                return self.send(200, {'subscriptions': list_subscriptions(boq_compliance._call(user, t), t)})
            if path == '/ai/waf/history':
                return self.send(200, {'history': history()})
            if path == '/ai/waf/state':
                return self.send(200, {k: v for k, v in STATE.get(a('id'), {'status': 'unknown'}).items() if k != 'user'})
            rid = a('id')
            if not re.fullmatch(r'[a-f0-9]{10}', rid):
                return self.send(400, {'error': 'Unknown assessment.'})
            rec = _jload(_root() / 'runs' / (rid + '.json'), None)
            if not rec:
                return self.send(404, {'error': 'Unknown assessment.'})
            if path == '/ai/waf/result':
                return self.send(200, rec)
            if path == '/ai/waf/boq':
                f = a('f')
                if not f:
                    return self.send(200, boq_status(rid))
                if f not in BOQ_FILES or not (_root() / 'boq' / rid / f).is_file():
                    return self.send(404, {'error': 'The BOQ is not built yet. Build it first.'})
                data = (_root() / 'boq' / rid / f).read_bytes()
                ctype = {'boq.xlsx': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', 'boq.html': 'text/html; charset=utf-8', 'boq.json': 'application/json'}[f]
                self.send_response(200)
                self.send_header('Content-Type', ctype)
                self.send_header('Content-Disposition', f'{"inline" if f == "boq.html" else "attachment"}; filename="Azure_BOQ_{rid}.{f.split(".")[1]}"')
                self.send_header('Content-Length', str(len(data))); self.end_headers(); self.wfile.write(data)
                return
            if path == '/ai/waf/topology':
                import waf_topology
                tp = (rec['result'] or {}).get('topology')
                if not tp:
                    return self.send(404, {'error': 'No network topology in this assessment.'})
                svg = waf_topology.svg(waf_topology.target_shapes() if a('target') else waf_topology.shapes(tp))
                return self.send_raw(200, svg.encode(), 'image/svg+xml', 'no-store')
            if path == '/ai/waf/inventory':
                import waf_invreport
                iv = (rec.get('result') or {}).get('inventory')
                if not iv or not iv.get('rows'):
                    return self.send(404, {'error': 'This assessment has no resource inventory.'})
                if a('fmt') == 'pdf':
                    data, ctype, name = waf_invreport.build_pdf(iv, rec.get('customer') or ''), 'application/pdf', f'Azure_resource_inventory_{rid}.pdf'
                else:
                    data, ctype, name = waf_invreport.build_xlsx(iv, rec.get('customer') or '', rid), 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', f'Azure_resource_inventory_{rid}.xlsx'
            elif path == '/ai/waf/resources':
                import waf_inventory
                iv = (rec.get('result') or {}).get('inventory')
                if not iv or not iv.get('rows'):
                    return self.send(404, {'error': 'This assessment has no resource inventory.'})
                if a('fmt') == 'csv':
                    data, ctype, name = waf_inventory.build_csv(iv), 'text/csv; charset=utf-8', f'Azure_resources_with_SKUs_{rid}.csv'
                else:
                    data, ctype, name = waf_inventory.build_xlsx(iv, rec.get('customer') or '', rid), 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', f'Azure_resources_with_SKUs_{rid}.xlsx'
            elif path == '/ai/waf/migration':
                import waf_migrate
                mg = (rec.get('result') or {}).get('migration')
                if not mg or mg.get('error'):
                    return self.send(404, {'error': 'This assessment did not include the Subscription Migration Planner module.'})
                if a('fmt') == 'xlsx':
                    data, ctype, name = waf_migrate.build_xlsx(mg, rec.get('customer') or ''), 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', f'Subscription_migration_plan_{rid}.xlsx'
                else:
                    data, ctype, name = waf_migrate.build_pdf(mg, rec.get('customer') or ''), 'application/pdf', f'Subscription_migration_plan_{rid}.pdf'
            elif path == '/ai/waf/pdf':
                data, ctype, name = build_pdf(rec), 'application/pdf', f'WAF_assessment_{rid}.pdf'
            elif path == '/ai/waf/pptx':
                import waf_deck
                data, ctype, name = waf_deck.build_pptx(rec), 'application/vnd.openxmlformats-officedocument.presentationml.presentation', f'WAF_executive_presentation_{rid}.pptx'
            elif path == '/ai/waf/proposal':
                import waf_proposal
                data, ctype, name = waf_proposal.build_docx(rec), 'application/vnd.openxmlformats-officedocument.wordprocessingml.document', f'Noventiq_proposal_{rid}.docx'
            else:
                tmp = _root() / ('x-' + rid + '.xlsx')
                export_xlsx(rec, tmp)
                data = tmp.read_bytes(); tmp.unlink()
                ctype, name = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', f'WAF_assessment_{rid}.xlsx'
            self.send_response(200)
            self.send_header('Content-Type', ctype)
            self.send_header('Content-Disposition', f'attachment; filename="{name}"')
            self.send_header('Content-Length', str(len(data))); self.end_headers(); self.wfile.write(data)
        except Exception as e:
            return self.send(400, {'error': str(e)[:300]})

    def do_POST(self):
        path = self.path.split('?', 1)[0]
        if path not in ('/ai/waf/start', '/ai/waf/verify', '/ai/waf/boqrun'):
            return real_post(self)
        o = self.headers.get('Origin')
        if o is not None and urllib.parse.urlparse(o).netloc != self.headers.get('Host'):
            return self.send(403, {'error': 'Invalid origin'})
        user = self._user()
        if not user:
            return self.send(401, {'error': 'Sign in first.'})
        try:
            size = int(self.headers.get('Content-Length', '0') or 0)
            p = json.loads(self.rfile.read(size) or b'{}') if 0 < size < 9_000_000 else {}
            if path == '/ai/waf/boqrun':
                rid = str(p.get('id', ''))
                rec = _jload(_root() / 'runs' / (rid + '.json'), None) if re.fullmatch(r'[a-f0-9]{10}', rid) else None
                if not rec:
                    return self.send(404, {'error': 'Unknown assessment.'})
                return self.send(200, start_boq(rid, rec))
            subs = [str(x) for x in (p.get('subscriptions') or [])][:50]
            if not subs:
                return self.send(400, {'error': 'Tick at least one subscription.'})
            if path == '/ai/waf/verify':
                import boq_compliance
                from discovery.azure_discovery import check_subscriptions, check_tenant
                t, ss = check_tenant(str(p.get('tenant', ''))), check_subscriptions(subs)
                checks = eng.verify(boq_compliance._call(user, t), t, ss)
                import waf_entra
                checks += waf_entra.verify(user, t)
                bad = [c for c in checks if not c['ok']]
                return self.send(200, {'checks': checks, 'user': user, 'request_text': waf_entra.access_request(user, t, bad) if bad else ''})
            return self.send(200, {'task': start(user, str(p.get('tenant', '')), subs, p.get('customer'), p.get('modules'), p.get('target'), p.get('fortigate'))})
        except Exception as e:
            return self.send(400, {'error': str(e)[:300]})

    handler_cls.do_GET = do_GET
    handler_cls.do_POST = do_POST
    handler_cls._waf_installed = True


def build_pdf(rec):
    """Management report in the UASG house style (waf_costreport). The earlier layout stays available as build_pdf_legacy."""
    try:
        import waf_costreport
        return waf_costreport.build_pdf(rec)
    except Exception as exc:
        import traceback
        traceback.print_exc()
        return build_pdf_legacy(rec)
