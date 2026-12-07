import json
import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0, '.')
import rag_agent as R
import waf_assessment


class RagTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.o1, self.o2 = R._root, waf_assessment._root
        R._root = lambda: (self.tmp / 'rag' / 'docs').mkdir(parents=True, exist_ok=True) or self.tmp / 'rag'
        waf_assessment._root = lambda: (self.tmp / 'waf' / 'runs').mkdir(parents=True, exist_ok=True) or self.tmp / 'waf'
        rec = {'id': 'abcdef0123', 'time': '2026-12-01T10:00:00', 'customer': 'Acme', 'modules': [], 'result': {
            'summary': {'resources': 5, 'subscriptions': 1, 'cost_30d': 10, 'currency': 'USD', 'estimated_saving_30d': 1}, 'scores': {}, 'executive_summary': 'ok',
            'findings': [{'pillar': 'Security', 'severity': 'High', 'title': 'Workload subnets send Internet traffic around the network appliance', 'area': 'Network appliance', 'count': 1, 'recommendation': 'Add a UDR to the FortiGate', 'items': [{'name': 'spoke/db'}]}],
            'nva': {'nvas': [{'vendor_label': 'Fortinet FortiGate', 'name': 'fgt1', 'kind': 'VM', 'rg': 'hub', 'location': 'uaenorth', 'size': 'F4s', 'zones': [], 'ip_fwd': False, 'ips': ['10.0.2.4'], 'public_ips': [], 'subnets': ['inside'], 'lbs': [], 'licence': 'x'}],
                    'steering': [], 'summary': {}, 'not_visible': []}}}
        (self.tmp / 'waf' / 'runs').mkdir(parents=True, exist_ok=True)
        (self.tmp / 'waf' / 'runs' / 'abcdef0123.json').write_text(json.dumps(rec))
        R.CACHE.update({'sig': None, 'idx': None})

    def tearDown(self):
        R._root, waf_assessment._root = self.o1, self.o2

    def test_search_finds_finding_and_doc(self):
        R.add_doc('u', 'Hub design', 'The hub FortiGate pair runs active passive with the Azure SDN connector for failover of the internal load balancer.')
        h = R.index().search('FortiGate bypass internet subnets', k=3)
        self.assertEqual(h[0]['kind'], 'finding')
        self.assertTrue(any(c['kind'] == 'document' for c in R.index().search('SDN connector failover')))

    def test_agent_loop_uses_tool_then_answers(self):
        calls = []

        def fake(msgs, mt):
            calls.append(msgs[-1]['content'])
            if len(calls) == 1:
                return json.dumps({'tool': 'get_network', 'args': {'run_id': 'abcdef0123'}}), 'm'
            self.assertIn('TOOL RESULT', msgs[-1]['content'])
            self.assertIn('fgt1', msgs[-1]['content'])
            return json.dumps({'final': 'fgt1 has IP forwarding off.', 'sources': ['assessment:abcdef0123']}), 'm'
        out = R.ask('Which appliance has a problem?', chat=fake)
        self.assertEqual(out['steps'][0]['tool'], 'get_network')
        self.assertEqual(out['sources'], ['assessment:abcdef0123'])

    def test_bad_run_id_and_unknown_tool_are_errors_not_crashes(self):
        n = []

        def fake(msgs, mt):
            n.append(1)
            if len(n) == 1:
                return json.dumps({'tool': 'get_findings', 'args': {'run_id': '../../etc/passwd'}}), 'm'
            if len(n) == 2:
                return json.dumps({'tool': 'delete_everything', 'args': {}}), 'm'
            return json.dumps({'final': 'done'}), 'm'
        out = R.ask('anything here', chat=fake)
        self.assertEqual([s['ok'] for s in out['steps']], [False, False])

    def test_retrieval_only_without_model(self):
        import ai_assist
        old = ai_assist.configured
        ai_assist.configured = lambda: False
        try:
            self.assertEqual(R.ask('FortiGate internet traffic')['mode'], 'retrieval-only')
        finally:
            ai_assist.configured = old


if __name__ == '__main__':
    unittest.main()


class TamKeepsOriginalLookTests(unittest.TestCase):
    def test_enterprise_layer_skips_tam_paths(self):
        import ui_enterprise as U
        self.assertTrue(U._is_tam('/tam'))
        self.assertTrue(U._is_tam('/tam/services-forecast-dashboard.html?x=1'))
        self.assertFalse(U._is_tam('/waf-assessment'))
        self.assertFalse(U._is_tam('/tamper'))


class TamOnlyTwoPagesTests(unittest.TestCase):
    def test_menu_has_only_the_two_pages(self):
        import tam_proxy as P
        self.assertEqual([f for f, _ in P.PAGES], ['ammp-claims-dashboard.html', 'services-forecast-dashboard.html'])
        s = P.shell('x@y.z')
        self.assertIn('src="/tam/ammp-claims-dashboard.html"', s)
        for gone in ('index.html', 'tam360', 'ammp-opportunities', 'powerbi-azure-details', 'azure-acr', 'TAM Home'):
            self.assertNotIn(gone, s)

    def test_removed_pages_cannot_be_opened_but_kept_ones_and_assets_can(self):
        import tam_proxy as P
        for gone in ('/tam/index.html', '/tam/tam360-dashboard.html', '/tam/ammp-opportunities.html', '/tam/powerbi-azure-details.html',
                     '/tam/azure-acr.html', '/tam/INDEX.HTML?x=1'):
            self.assertIsNone(P.clean(gone), gone)
        for ok in ('/tam/ammp-claims-dashboard.html', '/tam/services-forecast-dashboard.html?x=1', '/tam/workbook.html',
                   '/tam/data/ammp_opportunities.json', '/tam/password-gate.js', '/tam/api/ask'):
            self.assertIsNotNone(P.clean(ok), ok)
        self.assertEqual(P.clean('/tam/'), 'ammp-claims-dashboard.html')
