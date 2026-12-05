import datetime as dt
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import patch

import partner_azure as pa


class ScheduledImport(unittest.TestCase):
    def setUp(self):
        self.folder = TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.root = Path(self.folder.name)
        env = patch.dict(os.environ, {
            'CCC_PARTNER_AZURE_ROOT': str(self.root),
            'CCC_PARTNER_AZURE_LOCATION': 'Approved Test Location',
            'CCC_PARTNER_AZURE_NAME': 'Approved Test Partner',
            'CCC_PARTNER_AZURE_USERS': 'analyst@example.test',
        })
        env.start()
        self.addCleanup(env.stop)
        today = dt.datetime.now(dt.timezone.utc).date()
        self.month = (today.replace(day=1) - dt.timedelta(days=1)).strftime('%Y-%m')
        header = ('Month,ServiceLevel1,ServiceLevel2,CustomerName,CustomerTenantId,PartnerLocation,'
                  'PartnerAttributionType,IsACRDuplicateAtPGALevel,ACR_USD,SubscriptionId,PartnerName,'
                  'PGAMpnId,MPNId,UsageUnits,UsageQuantity,CustomerMarket\n')
        details = 'fixture-sub,Approved Test Partner,fixture-pga,fixture-mpn,hours,1,Test Market\n'
        self.csv = (header
                    + f'{self.month},Compute,VM,Sample Client,fixture-id,Approved Test Location,CSP Tier 2,0,123.25,' + details
                    + f'{self.month},Compute,VM,Sample Client,fixture-id,Approved Test Location,PAL,1,123.25,' + details
                    + f'{self.month},Storage,Blob,Sample Client,fixture-id,Approved Test Location,CSP Tier 2,0,11.75,' + details).encode()

    def test_corrected_snapshot_changes_only_expected_month(self):
        before = (dt.date.fromisoformat(self.month + '-01') - dt.timedelta(days=1)).strftime('%Y-%m')
        old = self.csv.replace(self.month.encode(), before.encode())
        pa.add_layer(old, 'prior.csv', verified_location='Approved Test Location',
                     verified_partner='Approved Test Partner', expected_month=before)
        path = self.root / 'inbox' / f'azure-usage-{self.month}.csv'
        path.write_bytes(self.csv)
        self.assertEqual(pa.run_verified_inbox(), ('imported', self.month))
        path.write_bytes(self.csv.replace(b',11.75,', b',21.75,'))
        self.assertEqual(pa.run_verified_inbox(), ('imported', self.month))
        self.assertEqual(pa.run_verified_inbox(), ('already_imported', self.month))
        data = pa.load_data()
        self.assertEqual(data['by_month'], {before: 258.25, self.month: 268.25})
        self.assertEqual(data['unique_by_month'], {before: 135, self.month: 145})
        self.assertEqual(data['customers'][0]['subs']['fixture-sub']['by_month'], data['by_month'])

    def test_file_to_dashboard_and_replay(self):
        self.assertEqual(pa.run_verified_inbox(), ('waiting_for_file', self.month))
        (self.root / 'inbox' / f'azure-usage-{self.month}.csv').write_bytes(self.csv)
        self.assertEqual(pa.run_verified_inbox(), ('imported', self.month))
        self.assertEqual(pa.run_verified_inbox(), ('already_imported', self.month))
        (self.root / 'data.json').unlink()
        self.assertEqual(pa.run_verified_inbox(), ('recovered', self.month))
        payload = pa.load_data()
        self.assertEqual(payload['months'], [self.month])
        self.assertEqual(len(payload['files']), 1)
        self.assertEqual(payload['unique_by_month'][self.month], 135)
        self.assertEqual(payload['by_month'][self.month], 258.25)
        self.assertEqual(payload['customers'][0]['services']['Storage / Blob'][self.month], 11.75)
        self.assertTrue((self.root / 'Partner_Center_Azure_SevenSeas.xlsx').is_file())

        class Handler(BaseHTTPRequestHandler):
            def _user(self):
                return self.headers.get('X-Test-User')

            def send(self, code, data):
                self.send_raw(code, json.dumps(data).encode(), 'application/json')

            def send_raw(self, code, data, mime, cache=None):
                self.send_response(code)
                self.send_header('Content-Type', mime)
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                self.send(404, {})

            do_POST = do_GET

        pa.install(Handler)
        with ThreadingHTTPServer(('127.0.0.1', 0), Handler) as server:
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                def get(path, user=None, method='GET'):
                    c = HTTPConnection(server.server_address[0], server.server_address[1], timeout=5)
                    try:
                        c.request(method, path, headers={'X-Test-User': user} if user else {})
                        response = c.getresponse()
                        return response.status, response.read()
                    finally:
                        c.close()

                self.assertEqual(get('/ai/partner-azure/data')[0], 401)
                self.assertEqual(get('/ai/partner-azure/data', 'other@example.test')[0], 403)
                self.assertEqual(get('/ai/partner-azure/download', 'other@example.test')[0], 403)
                self.assertEqual(get('/ai/partner-azure/upload', 'analyst@example.test', method='POST')[0], 403)
                status, body = get('/ai/partner-azure/data', 'analyst@example.test')
                self.assertEqual(status, 200)
                self.assertEqual(json.loads(body)['by_month'][self.month], 258.25)
            finally:
                server.shutdown()
                worker.join()

    def test_invalid_snapshot_never_promoted(self):
        pa.run_verified_inbox()
        p = self.root / 'inbox' / f'azure-usage-{self.month}.csv'
        for corrupt in (
            self.csv.replace(b'Approved Test Location', b'Unapproved', 1),
            self.csv.replace(b'Approved Test Partner', b'Other Partner', 1),
            self.csv.replace(b'IsACRDuplicateAtPGALevel', b'IsDuplicateAtMpnLevel'),
            self.csv.replace(b'SubscriptionId', b'SubscriptionOmitted'),
            self.csv.replace(b',PAL,1,', b',PAL,unknown,'),
            self.csv.replace(self.month.encode(), b'2020-01', 1),
            self.csv.replace(b',11.75', b',NaN'),
            self.csv.replace(b',11.75', b''),
        ):
            p.write_bytes(corrupt)
            with self.assertRaises(ValueError):
                pa.run_verified_inbox()
            self.assertIsNone(pa.load_data())


if __name__ == '__main__':
    unittest.main()
