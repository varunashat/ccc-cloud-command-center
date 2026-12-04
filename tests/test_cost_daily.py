import datetime as dt
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import json
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import cost_daily as d
import cost_growth_cloud as ui

TEN = 'aaaaaaaa-0000-0000-0000-000000000001'
SUB = 'bbbbbbbb-0000-0000-0000-000000000002'
OWNER = 'pilot@example.test'
C = (OWNER, TEN, SUB)
NOW = dt.datetime(2026, 12, 4, tzinfo=dt.timezone.utc)


def api(path, payload=None):
    expected = '/subscriptions/' + SUB
    if not payload:
        assert path == expected + '?api-version=' + d.SUBSCRIPTION_API
        return {'id': expected, 'tenantId': TEN, 'displayName': 'Synthetic pilot', 'state': 'Enabled'}
    assert path.startswith(expected + '/providers/Microsoft.CostManagement/query?')
    assert payload['dataset']['granularity'] == 'Daily'
    assert payload['type'] == 'ActualCost'
    return {'properties': {'columns': [{'name': n} for n in ('Cost', 'UsageDate', 'Currency')],
                           'rows': [[5, 20261202, 'USD'], ['2.17', 20261202, 'AED'], ['0.30', 20261203, 'USD']]}}


class Tests(unittest.TestCase):
    def test_rollup(self):
        data = d.read_daily(api, TEN, SUB, NOW.date())
        self.assertEqual(data['data_through'], '2026-12-03')
        self.assertEqual(data['days'][-1], {'date':'2026-12-02','currency':'AED','amount':'2.17'})
        self.assertEqual(len(data['days']), 3)

    def test_wrong_tenant_stops_before_query(self):
        calls = []
        def other(path, payload=None):
            calls.append(path)
            return dict(api(path, payload), tenantId=SUB)
        with self.assertRaises(d.Denied):
            d.read_daily(other, TEN, SUB, NOW.date())
        self.assertEqual(len(calls), 1)

    def test_unauthorized_updates_clear_stale_data(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            with patch.object(d, '_arm', side_effect=lambda token, path, payload: api(path, payload)):
                self.assertEqual(d.run(root, C, lambda:'test-token', NOW),'ok')
            self.assertIsNone(d.read_state(root, C, 'other@example.test'))
            self.assertEqual(d.run(root, C, lambda:None, NOW), 'access_or_scope')
            self.assertNotIn('days', d.read_state(root, C, OWNER))

    def test_entry_point_only_pilot_owner_can_read(self):
        class H(BaseHTTPRequestHandler):
            def do_GET(self): self.send(404, {})
            def do_POST(self): self.send(404, {})
            def _user(self): return self.headers.get('X-Test-User')
            def send(self, status, obj): self.send_raw(status, json.dumps(obj).encode(), 'application/json')
            def send_raw(self, status, data, typ, cache='no-store'):
                self.send_response(status)
                self.send_header('Cache-Control', cache)
                self.send_header('Content-Type', typ)
                self.end_headers()
                self.wfile.write(data)
            def log_message(self,*args): pass

        with TemporaryDirectory() as tmp, ThreadingHTTPServer(('127.0.0.1',0),H) as server:
            root = Path(tmp)
            with patch.object(d,'_arm',side_effect=lambda token, path, payload: api(path,payload)):
                d.run(root,C,lambda:'test-token',NOW)
            with patch.object(ui,'_root',return_value=root), patch.object(d,'config',return_value=C), patch.object(ui.threading,'Thread'):
                ui.install(H)
            with patch.object(ui,'_root',return_value=root), patch.object(d,'config',return_value=C):
                Thread(target=server.serve_forever,daemon=True).start()
                try:
                    host = 'http://127.0.0.1:' + str(server.server_port)
                    endpoint = host + '/ai/cost-growth/daily'
                    with urlopen(Request(endpoint,headers={'X-Test-User':OWNER})) as res:
                        self.assertEqual(res.headers['Cache-Control'],'no-store')
                        self.assertEqual(json.load(res)['status'],'ok')
                    for user, code in (('',401),('other@example.test',404)):
                        with self.assertRaises(HTTPError) as err:
                            urlopen(Request(endpoint,headers={'X-Test-User':user}))
                        self.assertEqual(err.exception.code,code)
                    with urlopen(Request(host+'/cost-growth',headers={'X-Test-User':OWNER})) as res:
                        self.assertIn(b'Daily actual spend',res.read())
                finally:
                    server.shutdown()

    def test_ea_only_queries_approved_uae_enrollment(self):
        parent = '/providers/Microsoft.Billing/billingAccounts/pcn.fake123'
        scope = '/providers/Microsoft.Billing/billingAccounts/1234567'
        path_list = parent + '/billingProfiles'
        calls = []
        def fixture(path, payload=None):
            calls.append((path, payload))
            if path.startswith(path_list + '?'):
                return {'value': [{'id': path_list + '/1234567'}, {'id': path_list + '/2345678'}]}
            if path.startswith(scope + '?'):
                return {'id': scope, 'properties': {'displayName': 'Synthetic UAE pilot',
                        'agreementType': 'EnterpriseAgreement', 'accountStatus': 'Active',
                        'enrollmentDetails': {'countryCode':'AE '}}}
            return api(path.replace(scope, '/subscriptions/' + SUB), payload)
        result = d.read_daily(fixture, TEN, 'ea:pcn.fake123:1234567', NOW.date())
        self.assertTrue(calls[-1][0].startswith(scope + '/providers/Microsoft.CostManagement/query'))
        self.assertEqual(result['profile'], 'Synthetic UAE pilot')
        self.assertEqual(len(calls), 3)
        with self.assertRaises(d.Denied):
            d.read_daily(fixture,TEN,'ea:pcn.fake123:5555555',NOW.date())

    def test_ea_never_queries_non_uae_billing(self):
        root = '/providers/Microsoft.Billing/billingAccounts/'
        calls = []
        def fixture(path, payload=None):
            calls.append(path)
            if len(calls) == 1:
                return {'value':[{'id':root+'pcn.fake123/billingProfiles/1234567'}]}
            return {'id':root+'1234567','properties': {'agreementType':'EnterpriseAgreement',
                    'accountStatus':'Active','enrollmentDetails':{'countryCode':'US'}}}
        with self.assertRaises(d.Denied):
            d.read_daily(fixture,TEN,'ea:pcn.fake123:1234567',NOW.date())
        self.assertEqual(len(calls),2)
