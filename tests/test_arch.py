import os, sys, tempfile, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault('CCC_STATE', tempfile.mkdtemp())
import waf_arch as wa
import waf_engine as eng

SUB = '/subscriptions/aaaaaaaa-1111'
def acct(name, **p):
    return {'id': f'{SUB}/resourceGroups/rg/providers/Microsoft.CognitiveServices/accounts/{name}', 'name': name, 'type': 'microsoft.cognitiveservices/accounts', 'kind': 'AIServices',
            'location': 'uaenorth', 'resourceGroup': 'rg', 'subscriptionId': 'aaaaaaaa-1111', 'properties': p, 'sku': {'name': 'S0'}}

class Arch(unittest.TestCase):
    def test_foundry(self):
        inv = [acct('open', publicNetworkAccess='Enabled'), acct('closed', publicNetworkAccess='Disabled', disableLocalAuth=True, restrictOutboundNetworkAccess=True)]
        F = wa.foundry(wa._by(inv), [], {})
        risks = {a['name']: a['risk'] for a in F['accounts']}
        self.assertEqual(risks['open'], 'High')
        self.assertEqual(risks['closed'], 'Low')
        titles = [f[3] for f in wa.foundry_findings(F, None)]
        self.assertTrue(any('whole Internet' in t for t in titles))

    def test_estate_scale(self):
        inv = [{'id': f'{SUB}{i%7}/rg/x/microsoft.storage/storageaccounts/s{i}', 'name': f's{i}', 'type': 'microsoft.storage/storageaccounts', 'location': ['uaenorth', 'westeurope', 'eastus'][i % 3],
                'subscriptionId': f'sub{i%7}', 'properties': {}} for i in range(3000)]
        r = wa.analyze(inv, {}, {})
        self.assertEqual(r['estate']['resources'], 3000)
        self.assertEqual(r['estate']['subscriptions'], 7)
        self.assertEqual(r['node_counts']['public'], 3000)

    def test_engine_includes_architecture(self):
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from insights_sample import EV
        r = eng.analyze(EV)
        self.assertIn('architecture', r)
        self.assertTrue(r['architecture']['diagram']['boxes'])

if __name__ == '__main__':
    unittest.main()
