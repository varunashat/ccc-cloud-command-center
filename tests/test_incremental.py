"""Incremental growth for every billing profile: Etihad method (baseline = average of the 3 months before)."""
import json, sys, pathlib
import openpyxl

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / 'tools'))
import incremental_cloud as I
import cost_growth_report as C

ACC = '/providers/Microsoft.Billing/billingAccounts/pcn.8372436B'
SUB = '11111111-2222-3333-4444-555555555555'
MONTH_COST = {'2026-08': 100.0, '2026-09': 110.0, '2026-10': 120.0, '2026-11': 200.0}
SEEN = []


def fake(method, url, body):
    if url.endswith('billingProfiles?api-version=2024-08-01-preview'):
        return {'value': [{'id': ACC + '/billingProfiles/5151240', 'name': '5151240', 'properties': {'displayName': 'Etihad Airways', 'status': 'Active'}},
                          {'id': ACC + '/billingProfiles/7', 'name': '7', 'properties': {'displayName': 'Quiet Co', 'status': 'Active'}}]}
    if '/query?' in url:
        SEEN.append(json.loads(json.dumps(body)))
        grp = [g['name'] for g in body['dataset']['grouping']]
        quiet = '/7/' in url + '/' or url.split('/providers/Microsoft.CostManagement')[0].endswith('/7')
        usage_only = (body['dataset'].get('filter') or {}).get('dimensions', {}).get('values') == ['Usage']
        cols = [{'name': 'Cost'}, {'name': 'CostUSD'}, {'name': 'BillingMonth'}] + [{'name': g} for g in grp] + [{'name': 'Currency'}]
        rows = []
        for m, v in MONTH_COST.items():
            if quiet:
                continue
            vals = {'SubscriptionId': SUB, 'SubscriptionName': 'AI Hub - PPE', 'ResourceGroupName': 'RG-AICS', 'ServiceName': 'SaaS',
                    'ResourceId': f'/subscriptions/{SUB}/resourcegroups/rg-aics/providers/microsoft.cognitiveservices/accounts/ai-foundry-conv-svc',
                    'ChargeType': 'Usage'}
            rows.append([v, v, m.replace('-', '') + '01'] + [vals.get(g, '') for g in grp] + ['USD'])
            if m == '2026-10' and not usage_only:                 # the one-off purchase (Etihad Databricks case)
                p = dict(vals, ChargeType='Purchase', ResourceId='', ResourceGroupName='', ServiceName='Azure Databricks')
                rows.append([1000.0, 1000.0, '20261001'] + [p.get(g, '') for g in grp] + ['USD'])
        return {'properties': {'columns': cols, 'rows': rows}}
    if 'usage' in url.lower() or 'charges' in url.lower():
        return {'value': []}
    return {'value': []}


def test_months():
    assert I.baseline_months('2026-11') == ['2026-08', '2026-09', '2026-10']
    assert I.baseline_months('2026-02', 3) == ['2025-11', '2025-12', '2026-01']


def test_all_customers_etihad_method(tmp_path):
    C.PACE = 0
    az = C.Azure(fake=fake)
    base = I.baseline_months('2026-11')
    logs = []
    p = I.run_all(C, az, 'pcn.8372436B', base + ['2026-11'], base, '2026-11', tmp_path, '', False, True, logs.append)
    s = json.loads(p.read_text())
    by = {c['code']: c for c in s['customers']}
    e = by['5151240']
    assert e['status'] == 'ok' and abs(e['baseline'] - 110.0) < 1e-9 and abs(e['incr'] - 90.0) < 1e-9
    assert abs(e['one_off'] - 1000.0) < 1e-9          # the purchase is listed, not counted as baseline
    assert by['7']['status'] == 'no_cost'
    assert any(q['dataset'].get('filter') == I.USAGE_ONLY for q in SEEN)
    wb = openpyxl.load_workbook(tmp_path / e['file'])
    assert wb.sheetnames == ['Calculation', 'By Subscription', 'By Resource Group', 'By Service', 'By Resource', 'One-off charges']
    ws = wb['By Subscription']
    assert ws['A4'].value == 'AI Hub - PPE' and ws['E4'].value == '=AVERAGE(B4:D4)' and ws['G4'].value == '=F4-E4'
    assert ws['H4'].value == '=IF(E4>0,G4/E4,"new")' and ws['A5'].value == 'TOTAL'
    r = wb['By Resource']
    assert r['C4'].value == 'ai-foundry-conv-svc' and r['B4'].value == 'rg-aics' and r['A4'].value == 'AI Hub - PPE'
    assert wb['One-off charges']['B4'].value == 'Purchase'
    d = json.loads((tmp_path / 'detail' / '5151240.json').read_text())          # behind the on-page customer dashboard
    assert d['name'] == 'Etihad Airways' and abs(d['total']['baseline'] - 110.0) < 1e-9 and abs(d['total']['incr'] - 90.0) < 1e-9
    assert d['subs'][0]['name'] == 'AI Hub - PPE' and abs(d['subs'][0]['incr'] - 90.0) < 1e-9
    assert d['svcs'][0]['name'] == 'SaaS' and d['res'][0]['name'].startswith('ai-foundry-conv-svc') and d['file'] == e['file']
    assert abs(sum(d['one_off'].values()) - 1000.0) < 1e-9
    sm = openpyxl.load_workbook(tmp_path / s['summary_file'])
    assert sm.sheetnames == ['All customers', 'By Subscription (all)'] and sm['All customers']['A4'].value == 'Etihad Airways'


def test_huge_customer_skips_resource_sheet_and_crash_customer_is_skipped(tmp_path, monkeypatch):
    C.PACE = 0
    monkeypatch.setattr(I, 'MAX_QUERY_ROWS', 2)          # anything over 2 rows counts as 'too big'
    az = C.Azure(fake=fake)
    base = I.baseline_months('2026-11')
    p = I.run_all(C, az, 'pcn.8372436B', base + ['2026-11'], base, '2026-11', tmp_path, '', False, True, lambda *a: None, None, skip=['7'])
    s = json.loads(p.read_text())
    by = {c['code']: c for c in s['customers']}
    e = by['5151240']
    assert e['status'] == 'ok' and abs(e['incr'] - 90.0) < 1e-9 and any('By Resource sheet is left out' in n for n in e['notes'])
    assert 'By Resource' not in openpyxl.load_workbook(tmp_path / e['file']).sheetnames
    assert by['7']['status'] == 'failed' and 'Skipped' in by['7']['status_text']


def test_report_assistant_uses_tools_and_saved_data(tmp_path, monkeypatch):
    C.PACE = 0
    az = C.Azure(fake=fake)
    base = I.baseline_months('2026-11')
    I.run_all(C, az, 'pcn.8372436B', base + ['2026-11'], base, '2026-11', tmp_path, '', False, True, lambda m: None)
    monkeypatch.setattr(I, '_root', lambda: tmp_path.parent)
    (tmp_path.parent / '2026-11').mkdir(exist_ok=True)
    import shutil
    shutil.copytree(tmp_path, tmp_path.parent / '2026-11', dirs_exist_ok=True)
    seen = []

    def chat(msgs, n):
        last = msgs[-1]['content']
        seen.append(last)
        if not last.startswith('TOOL RESULT'):
            return json.dumps({'tool': 'customer_table', 'args': {'code': '5151240', 'kind': 'svcs'}}), 'x'
        return json.dumps({'final': 'SaaS grew by ' + str(json.loads(last.split('\n', 1)[1])['rows'][0]['incremental'])}), 'x'
    out = I.ask('2026-11', '5151240', 'why did it grow?', [], chat=chat)
    assert out['answer'] == 'SaaS grew by 90.0' and out['steps'][0]['tool'] == 'customer_table'
    assert I.t_search('2026-11', {'text': 'ai-foundry'})['matches'][0]['customer'] == 'Etihad Airways'
    assert 'error' in I.t_overview('2026-11', {'code': 'nope'})
