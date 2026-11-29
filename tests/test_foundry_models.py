import io, json, os, unittest
from unittest import mock
import foundry_models as fm

class R(io.BytesIO):
    def __enter__(self): return self
    def __exit__(self, *a): pass

def opener(calls, models=None, state='Succeeded'):
    def f(req, timeout=0):
        calls.append((req.get_method(), req.full_url))
        if '/models' in req.full_url:
            return R(json.dumps({'value': models or []}).encode())
        return R(json.dumps({'properties': {'provisioningState': state}}).encode())
    return f

M = [{'model': {'format': 'xAI', 'name': 'grok-3', 'version': '1', 'isDefaultVersion': True, 'skus': [{'name': 'GlobalStandard', 'capacity': {'default': 50, 'minimum': 1, 'maximum': 100}}]}},
     {'model': {'format': 'OpenAI', 'name': 'gpt-4o', 'version': '2', 'skus': []}}]

class T(unittest.TestCase):
    def setUp(self):
        os.environ['CCC_FOUNDRY_PROJECT_ENDPOINT'] = 'https://acct1.services.ai.azure.com/api/projects/p'
        self.c = []
        self.kw = {'token': 't', 'opener': opener(self.c, M)}
    def test_catalog_filters(self):
        r = fm.catalog('u', 'grok', **self.kw)
        self.assertEqual([m['name'] for m in r['models']], ['grok-3'])
        self.assertEqual(r['account'], 'acct1')
    def test_deploy_needs_confirm(self):
        with self.assertRaises(ValueError): fm.deploy('u', {'name': 'g3'}, **self.kw)
    def test_deploy_ok_and_validation(self):
        b = {'name': 'grok-3', 'model': 'grok-3', 'format': 'xAI', 'version': '1', 'sku': 'GlobalStandard', 'capacity': 10, 'confirm': True}
        r = fm.deploy('u', b, sleep=lambda s: None, **self.kw)
        self.assertEqual(r['state'], 'Succeeded')
        self.assertIn('PUT', [c[0] for c in self.c])
        with self.assertRaises(ValueError): fm.deploy('u', dict(b, capacity=500), **self.kw)
        with self.assertRaises(ValueError): fm.deploy('u', dict(b, version='9'), **self.kw)
        with self.assertRaises(ValueError): fm.deploy('u', dict(b, name='bad name!'), **self.kw)
    def test_refuses_foreign_url(self):
        with self.assertRaises(ValueError): fm._arm('u', 'GET', 'https://management.azure.com/subscriptions/x', token='t')
    def test_intent(self):
        self.assertEqual(fm.intent('deploy Grok in Foundry model catalog'), 'grok')
        self.assertIsNone(fm.intent('price a D4s v5 VM'))
