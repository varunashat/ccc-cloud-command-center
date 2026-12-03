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
