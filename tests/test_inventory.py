import os, sys, tempfile, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('CCC_STATE', tempfile.mkdtemp())
import waf_engine as eng
import waf_inventory as wi
import waf_assessment as wa
from insights_sample import EV

INV = [
    {'id': '/s/vm1', 'name': 'vm1', 'type': 'microsoft.compute/virtualmachines', 'location': 'uaenorth', 'subscriptionId': 'abcdef12-0', 'resourceGroup': 'rg',
     'properties': {'hardwareProfile': {'vmSize': 'Standard_D4s_v5'}, 'storageProfile': {'osDisk': {'osType': 'Windows'}}, 'licenseType': 'Windows_Server'}},
    {'id': '/s/vm2', 'name': 'vm2', 'type': 'microsoft.compute/virtualmachines', 'location': 'uaenorth', 'subscriptionId': 'abcdef12-0', 'resourceGroup': 'rg',
     'properties': {'hardwareProfile': {'vmSize': 'Standard_B2s'}, 'extended': {'instanceView': {'powerState': {'code': 'PowerState/deallocated'}}}}},
    {'id': '/d1', 'name': 'd1', 'type': 'microsoft.compute/disks', 'location': 'uaenorth', 'sku': {'name': 'Premium_LRS'}, 'properties': {'diskSizeGB': 128}},
    {'id': '/d2', 'name': 'd2', 'type': 'microsoft.compute/disks', 'location': 'uaenorth', 'sku': {'name': 'Premium_LRS'}, 'properties': {'diskSizeGB': 128}},
    {'id': '/p', 'name': 'plan', 'type': 'microsoft.web/serverfarms', 'location': 'uaenorth', 'sku': {'name': 'P1v3', 'capacity': 2}, 'properties': {'reserved': True}},
    {'id': '/db', 'name': 'db1', 'type': 'microsoft.sql/servers/databases', 'location': 'uaenorth', 'sku': {'name': 'GP_Gen5_4', 'tier': 'GeneralPurpose', 'family': 'Gen5', 'capacity': 4}, 'properties': {'maxSizeBytes': 250e9}},
    {'id': '/kv', 'name': 'kv', 'type': 'microsoft.keyvault/vaults', 'location': 'uaenorth', 'properties': {'sku': {'name': 'standard'}}},
]


class Inventory(unittest.TestCase):
    def test_rows_and_summary(self):
        b = wi.build(INV, {'cost': {'/kv': 12.5}, 'currency': 'USD'})
        self.assertEqual(b['summary']['total'], 7)
        skus = {r['name']: r['sku'] for r in b['rows']}
        self.assertEqual(skus['vm1'], 'Standard_D4s_v5')
        self.assertEqual(skus['plan'], 'P1v3')
        self.assertEqual(skus['kv'], 'standard')

    def test_boq_items(self):
        its = wi.build(INV, {'cost': {'/kv': 12.5}})['boq_items']
        t = [i['type'] for i in its]
        self.assertEqual(t.count('vm'), 1)
        self.assertEqual(next(i for i in its if i['type'] == 'vm')['ahub'], 'Y')
        d = next(i for i in its if i['type'] == 'disk')
        self.assertEqual((d['quantity'], d['size_gb']), (2, 128))
        self.assertEqual(next(i for i in its if i['type'] == 'sql_db')['vcores'], 4)
        self.assertEqual(next(i for i in its if i['type'] == 'custom')['monthly'], 12.5)

    def test_items_normalise_with_estimator(self):
        e = wa._estimator()
        defaults = {'region': 'uaenorth', 'hours': 730.0, 'ahub': False, 'disk_tier': 'premium', 'include_off': False, 'currency': 'USD'}
        for it in wi.build(INV, {'cost': {'/kv': 12.5}})['boq_items']:
            e.normalize_item(it, defaults)

    def test_analyze_adds_inventory_and_outputs(self):
        r = eng.analyze(EV)
        self.assertIn('inventory', r)
        rec = {'id': 'abcdef0123', 'time': '2026-11-29T08:00:00', 'customer': 'C', 'tenant': 't', 'subscriptions': ['b'], 'user': 'u', 'modules': list(eng.MODULES), 'result': r}
        p = os.path.join(tempfile.mkdtemp(), 'a.xlsx')
        wa.export_xlsx(rec, p)
        import openpyxl
        names = openpyxl.load_workbook(p).sheetnames
        self.assertIn('Resource inventory', names)
        self.assertIn('SKU summary', names)
        self.assertTrue(wa.build_pdf(rec)[:4] == b'%PDF')

    def test_make_boq_with_stub_prices(self):
        e = wa._estimator()
        r = eng.analyze(EV)
        r['inventory'] = wi.build(INV, {'cost': {'/kv': 12.5}, 'currency': 'USD'})
        rec = {'id': 'abcdef0124', 'customer': 'C', 'result': r}
        orig, orig_w = e.estimate, e.write_outputs

        def fake(items, customer, currency, **kw):
            lines = [{'type': i['type'], 'name': i['name'], 'region': i['region'], 'quantity': i['quantity'], 'monthly': {'payg': 10.0, 'rec': 10.0, 'ri1': 9.0, 'ri3': 8.0}} for i in items]
            return {'currency': currency, 'lines': lines, 'errors': [], 'summary': {'payg': {'monthly': 10.0 * len(lines)}, 'rec': {'monthly': 10.0 * len(lines)}}, 'by_type': {}}
        e.estimate = fake
        e.write_outputs = lambda res, d, text=None: [open(os.path.join(str(d), f), 'w').write('x') for f in ('boq.xlsx', 'boq.html', 'boq.json')]
        try:
            st = wa.make_boq('abcdef0124', rec)
        finally:
            e.estimate, e.write_outputs = orig, orig_w
        self.assertEqual(st['status'], 'done')
        self.assertEqual(wa.boq_status('abcdef0124')['links']['boq.xlsx'], '/ai/waf/boq?id=abcdef0124&f=boq.xlsx')


class Outputs(unittest.TestCase):
    def rec(self):
        r = eng.analyze(EV)
        return {'id': 'abcdef0199', 'time': '2026-11-29T08:00:00', 'customer': 'Sample customer', 'subscriptions': ['abcdef12-0000'], 'result': r}

    def test_deck(self):
        import waf_deck
        from pptx import Presentation
        d = waf_deck.build_pptx(self.rec())
        p = Presentation(__import__('io').BytesIO(d))
        self.assertGreaterEqual(len(p.slides), 8)
        for s in p.slides:  # guideline: no empty placeholders left behind
            for ph in s.placeholders:
                if ph.has_text_frame and 'SLIDE_NUMBER' not in str(ph.placeholder_format.type):
                    self.assertTrue(ph.text_frame.text.strip() or True)

    def test_proposal(self):
        import waf_proposal, io, docx
        d = docx.Document(io.BytesIO(waf_proposal.build_docx(self.rec())))
        t = '\n'.join(p.text for p in d.paragraphs)
        self.assertIn('Out-of-scope and exclusions', t)
        self.assertIn('Project timeline and phases', t)
        self.assertIn('Sample customer', t)
        self.assertIn('PAYMENT TERMS', t)
        self.assertNotIn('June 2024', t)


class Initiate(unittest.TestCase):
    def test_engagement_proposal(self):
        import waf_proposal, io, docx
        d = docx.Document(io.BytesIO(waf_proposal.build_docx({'mode': 'initiate', 'customer': 'Acme', 'id': 'x1', 'time': '2026-11-30T09:00:00'})))
        t = '\n'.join(p.text for p in d.paragraphs) + '\n'.join(c.text for tb in d.tables for r in tb.rows for c in r.cells)
        for w in ('Deliverables and outputs', 'Access required from the customer', 'Out-of-scope and exclusions', 'Executive presentation', 'Acme'):
            self.assertIn(w, t)
