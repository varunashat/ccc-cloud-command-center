import os, sys, tempfile, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('CCC_STATE', tempfile.mkdtemp())
import waf_engine as eng
import waf_cost as wc
import waf_costreport as cr
from insights_sample import EV


def rec(res):
    return {'id': 'x', 'time': '2026-11-29T08:00:00', 'customer': 'Sample customer', 'tenant': 't', 'subscriptions': ['b'], 'user': 'u', 'modules': list(eng.MODULES), 'result': res}


class CostReport(unittest.TestCase):
    def test_model(self):
        r = eng.analyze(EV)
        c = r['cost_report']
        s = c['sum']
        self.assertGreater(s['n_ops'], 0)
        self.assertLessEqual(s['net_cons'], s['net_opt'])
        self.assertLessEqual(s['net_opt'], 0.85 * s['spend'] + 1)
        self.assertTrue(c['trend'][1]['spike'])
        self.assertEqual({o['id'] for o in c['ops']}, {f'OPP-{i:02d}' for i in range(1, s['n_ops'] + 1)})

    def test_overlap_only_on_compute(self):
        ops = [{'lever': 'commit', 'cons': 100, 'opt': 200, 'window': False, 'phase': 1}, {'lever': 'cleanup', 'cons': 50, 'opt': 80, 'window': False, 'phase': 0}]
        s = wc.summarise(ops, 5000)
        self.assertEqual(s['overlap_cons'], 25.0)
        self.assertEqual(s['net_opt'], 280 - 50)

    def test_pdf_builds_with_and_without_cost(self):
        r = eng.analyze(EV)
        pdf = cr.build_pdf(rec(r))
        self.assertTrue(pdf.startswith(b'%PDF'))
        r.pop('cost_report')
        r.pop('architecture')
        self.assertTrue(cr.build_pdf(rec(r)).startswith(b'%PDF'))

if __name__ == '__main__':
    unittest.main()
