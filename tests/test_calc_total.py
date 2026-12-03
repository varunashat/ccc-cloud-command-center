"""The calculator monthly total must be read correctly (the share link showed US$14,301.47 but CCC recorded $0.00)."""
import json, re, shutil, subprocess, pathlib
import pytest

JS = pathlib.Path(__file__).resolve().parent.parent / 'extension' / 'calculator.js'
node = shutil.which('node')

PAGE_BIG = """United Al Saqer Group
$0.00
/
Estimated upfront cost
$14,301
/
Estimated monthly cost
Upfront: US$0.00
Monthly: US$311.00
Monthly: US$432.00
Estimated upfront cost
US$0.00
Estimated monthly cost
US$14,301.47
Estimated annual cost"""
PAGE_HEADER_ONLY = "$0.00\n/\nEstimated upfront cost\n$14,301\n/\nEstimated monthly cost\nMonthly: US$311.00\nMonthly: US$432.00"
PAGE_ZERO = "$0.00\n/\nEstimated upfront cost\n$0.00\n/\nEstimated monthly cost\nMonthly: US$311.00\nMonthly: US$432.00"
PAGE_EMPTY = "$0.00\n/\nEstimated monthly cost\nMonthly: US$0.00"


def read_total(text):
    src = JS.read_text(encoding='utf-8')
    i = src.index('  const readTotal')
    j = src.index('\n  };', i) + 5
    code = src[i:j] + '\nconsole.log(JSON.stringify(readTotal()));'
    script = 'global.document={body:{innerText:%s}};\n%s' % (json.dumps(text), code)
    out = subprocess.run([node, '-e', script], capture_output=True, text=True, check=True).stdout
    return json.loads(out)


@pytest.mark.skipif(not node, reason='node not installed')
def test_footer_total_with_cents_wins():
    assert read_total(PAGE_BIG) == 'US$14,301.47'


@pytest.mark.skipif(not node, reason='node not installed')
def test_header_without_cents_is_read():
    assert read_total(PAGE_HEADER_ONLY) == '$14,301'


@pytest.mark.skipif(not node, reason='node not installed')
def test_zero_header_falls_back_to_sum_of_services():
    assert read_total(PAGE_ZERO) == 'US$743.00'


@pytest.mark.skipif(not node, reason='node not installed')
def test_nothing_priced_returns_empty_not_zero():
    assert read_total(PAGE_EMPTY) == ''


def test_placeholder_items_carry_a_calibration_spec_into_the_calculator_line():
    import importlib.util, sys
    root = pathlib.Path(__file__).resolve().parent.parent
    sys.path.insert(0, str(root)); sys.path.insert(0, str(root / 'discovery'))
    import calculator_direct as cd
    from service_catalog import CALIBRATE
    assert {'virtual-machines', 'mysql', 'active-directory', 'monitor', 'logic-apps', 'storage'} <= set(CALIBRATE)
    for spec in CALIBRATE.values():
        assert spec['probe'] > 0 and spec['field'] and isinstance(spec['pre'], dict)
    item = {'type': 'calc', 'key': ('default', 'mysql', 'Azure Database for MySQL', 'uaecentral'), 'region': 'uaecentral', 'slug': 'mysql', 'check': [],
            'label': 'x', 'set': {'cccZero': True, 'displayName': 'x'}, 'cal': dict(CALIBRATE['mysql'], target=200.68)}

    class E:
        REGIONS = {'uaecentral': 'uae-central'}
    lines, _ = cd.build_lines([item], [], E())
    assert lines and lines[0]['cal']['target'] == 200.68 and lines[0]['cal']['field'] == 'hours'


def _mods():
    import sys
    root = pathlib.Path(__file__).resolve().parent.parent
    sys.path.insert(0, str(root)); sys.path.insert(0, str(root / 'discovery'))
    import calculator_direct as cd
    import azure_discovery as ad
    return cd, ad


def test_sql_edition_is_read_from_the_bill_meters():
    _, ad = _mods()
    m = lambda meter, sub: {'meter': meter, 'meterSubCategory': sub}
    assert ad.sql_from_meters([m('B4ms', 'BS Series Windows - SQL Server Standard'), m('1-4 vCPU VM License', 'SQL Server Standard')]) == 'standard'
    assert ad.sql_from_meters([m('B8ms', 'BS Series Windows - SQL Server Azure Hybrid Benefit')]) == 'ahb'
    assert ad.sql_from_meters([m('B8ms', 'BS Series Windows - SQL Server Express Edition')]) == ''
    assert ad.sql_from_meters([m('D4ls v5', 'Dlsv5 Series Windows')]) == ''


def test_vm_lines_carry_the_sql_licence_and_are_fitted_to_the_bill():
    cd, _ = _mods()

    class E:
        REGIONS = {'uaenorth': 'uae-north'}
        def norm_vm_sku(self, s): return s
        def calc_label(self, s): return s
    vm = {'type': 'vm', 'name': 'a', 'sku': 'B4ms', 'os': 'windows', 'ahub': 'no', 'quantity': 1, 'hours': 720, 'region': 'uaenorth',
          'resource_id': '/x/a', 'sql_bill': 'standard', 'billed': 443.5}
    vm2 = dict(vm, name='b', resource_id='/x/b', billed=443.5)
    plain = dict(vm, name='c', resource_id='/x/c', sql_bill='', billed=155.5)
    lines, _ = cd.build_lines([vm, vm2, plain], [], E())
    sql = [l for l in lines if l['set'].get('type') == 'sql']
    assert len(sql) == 1 and sql[0]['set']['license'] == 'sql-standard' and sql[0]['count'] == 2
    assert sql[0]['cal'] == {'field': 'hours', 'target': 887.0, 'fit': True, 'cap': 744}
    os_only = [l for l in lines if l['set'].get('type') == 'os-only']
    assert os_only[0]['cal']['target'] == 155.5


def test_lines_without_a_billed_amount_are_not_fitted():
    cd, _ = _mods()

    class E:
        REGIONS = {'uaenorth': 'uae-north'}
        def norm_vm_sku(self, s): return s
        def calc_label(self, s): return s
    vm = {'type': 'vm', 'name': 'a', 'sku': 'B4ms', 'os': 'linux', 'ahub': 'no', 'quantity': 1, 'region': 'uaenorth'}
    lines, _ = cd.build_lines([vm], [], E())
    assert 'cal' not in lines[0]


def test_meter_lines_report_what_the_bill_charged_per_line():
    _, ad = _mods()
    rows = [{'resourceId': '/subscriptions/s/resourcegroups/r/providers/microsoft.compute/virtualmachines/v', 'meter': 'Standard Data Transfer Out',
             'meterSubCategory': 'Inter-Region', 'quantity': 100.0, 'cost': 12.0},
            {'resourceId': '/subscriptions/s/resourcegroups/r/providers/microsoft.compute/virtualmachines/v', 'meter': 'Standard Data Transfer Out',
             'meterSubCategory': 'Inter-Region', 'quantity': 50.0, 'cost': 6.0}]
    items, claimed = ad.meter_lines(rows, lambda rid: 'uaenorth', 720)
    bw = [i for i in items if i['slug'] == 'bandwidth']
    assert bw and abs(sum(i['billed'] for i in bw) - 18.0) < 1e-6 and claimed == {0, 1}


def test_bill_to_calculator_end_to_end_sql_vm_bandwidth_and_placeholder():
    import importlib.util
    cd, ad = _mods()
    root = pathlib.Path(__file__).resolve().parent.parent
    spec = importlib.util.spec_from_file_location('est_e2e', root / 'estimator' / 'azure_estimator.py'); e = importlib.util.module_from_spec(spec); spec.loader.exec_module(e)
    rid = '/subscriptions/s/resourcegroups/r/providers/microsoft.compute/virtualmachines/v1'
    inv = [{'id': rid, 'type': 'microsoft.compute/virtualmachines', 'name': 'v1', 'location': 'uaenorth',
            'properties': {'hardwareProfile': {'vmSize': 'Standard_B4ms'}, 'storageProfile': {'osDisk': {'osType': 'Windows'}}}}]
    row = lambda m, sub, cat, q, c, r=rid: {'resourceId': r, 'meter': m, 'meterSubCategory': sub, 'meterCategory': cat, 'quantity': q, 'cost': c, 'currency': 'USD'}
    mc = [row('B4ms', 'BS Series Windows - SQL Server Standard', 'Virtual Machines', 720, 155.5),
          row('1-4 vCPU VM License', 'SQL Server Standard', 'Virtual Machines Licenses', 720, 288),
          row('Standard Data Transfer Out', 'Inter-Region', 'Bandwidth', 100, 12),
          row('vCore', '', 'Azure Database for MySQL', 720, 200, '/subscriptions/s/resourcegroups/r/providers/microsoft.dbformysql/flexibleservers/m')]
    items, _, summary = ad.items_for_month(inv, mc, '2026-11')
    lines, _ = cd.build_lines(items, inv, e)
    by = {l['slug']: l for l in lines}
    assert by['virtual-machines']['set']['license'] == 'sql-standard' and by['virtual-machines']['cal']['target'] == 443.5
    assert by['bandwidth']['cal'] == {'field': 'interRegionUnits', 'target': 12.0, 'fit': True}
    assert by['mysql']['cal']['target'] == 200.0 and 'calibrated' in by['mysql']['set']['displayName']
    assert round(sum(l['cal']['target'] for l in lines if l.get('cal')), 2) == summary['actual_total'] == 655.5
