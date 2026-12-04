import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import partner_azure as pa
import partner_insights_sync as sync
from tests.test_partner_azure import CSV as LEGACY_CSV

CSV = b"\n".join(line + (b",PGAMpnId,IsACRDuplicateAtPGALevel" if not i else b",123456,0")
                  for i, line in enumerate(LEGACY_CSV.splitlines())) + b"\n"

RID = 'abcd0000-1234-4321-a124-123400000000'
EID = 'abcd0000-1234-4321-a124-123400000001'
HOST = 'approvedexport.blob.core.windows.net'
DOWNLOAD = 'https://' + HOST + '/container/usage.csv?sig=synthetic'
ENTRY = {'reportId': RID, 'executionId': EID, 'executionStatus': 'Completed', 'format': 'csv',
         'reportAccessSecureLink': DOWNLOAD, 'reportGeneratedTime': '2026-11-05T00:00:00Z'}


class Response:
    def __init__(self, status=200, payload=None, raw=CSV):
        self.status_code, self.payload, self.raw = status, payload, raw

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def json(self):
        return self.payload

    def iter_content(self, size):
        yield self.raw


class SyncTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.calls = []
        self.entry = dict(ENTRY)
        self.raw = CSV

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return (Response(payload={'value': [self.entry]}) if url.startswith(sync.EXECUTIONS)
                else Response(raw=self.raw))

    def pull(self, get=None):
        return sync.sync(self.root, RID, 'test-token', HOST, '123456', get or self.get)

    def test_report_flows_to_dashboard_without_duplicate_download(self):
        self.assertEqual(self.pull()['state'], 'queued')
        self.assertEqual(self.calls[0][1]['headers']['Authorization'], 'Bearer test-token')
        self.assertNotIn('headers', self.calls[1][1])
        self.assertTrue(all(not k['allow_redirects'] for _, k in self.calls))
        (self.root / 'layers').mkdir()
        with patch.object(pa, '_root', return_value=self.root):
            self.assertEqual(pa.scan_inbox(), 1)
            status = pa.public_state()
            self.assertEqual(status['months'], ['2026-09', '2026-10'])
            self.assertEqual(status['sync']['data_through'], '2026-10')
            self.assertEqual(pa.load_data()['by_month']['2026-10'], 1800)
            self.assertEqual(pa.scan_inbox(), 0)
        self.assertEqual(self.pull()['state'], 'unchanged')
        self.assertEqual(len(self.calls), 3)
        saved = (self.root / sync.STATUS_FILE).read_text()
        self.assertNotIn('test-token', saved)
        self.assertNotIn('sig=', saved)
        self.assertIsNotNone(json.loads(saved)['checked_at'])

    def test_wrong_host_or_wrong_report_never_downloaded(self):
        self.entry['reportAccessSecureLink'] = DOWNLOAD.replace(HOST, 'example.org')
        self.assertEqual(self.pull()['state'], 'error')
        self.entry.update(reportAccessSecureLink=DOWNLOAD, reportId=EID)
        self.assertEqual(self.pull()['state'], 'error')
        self.assertEqual(len(self.calls), 2)
        self.assertFalse((self.root / 'inbox').exists())

    def test_pending_and_denied(self):
        self.assertEqual(self.pull(lambda *a, **k: Response(404))['state'], 'waiting')
        self.assertEqual(self.pull(lambda *a, **k: Response(403))['state'], 'error')

    def test_bad_export_leaves_prior_data_queued(self):
        self.assertEqual(self.pull()['state'], 'queued')
        self.entry.update(executionId=RID, reportGeneratedTime='2026-11-06T00:00:00Z')
        self.raw = b'not a report'
        self.assertEqual(self.pull()['state'], 'error')
        self.assertEqual(len(list((self.root / 'inbox').iterdir())), 1)
        self.assertEqual(json.loads((self.root / sync.STATUS_FILE).read_text())['execution'], EID)

    def test_stale_execution_is_not_applied(self):
        self.assertEqual(self.pull()['state'], 'queued')
        self.entry.update(executionId=RID, reportGeneratedTime='2026-11-04T00:00:00Z')
        self.assertEqual(self.pull()['state'], 'error')
        self.assertEqual(len(self.calls), 3)

    def test_other_partner_id_is_not_imported(self):
        self.raw = CSV.replace(b'123456', b'654321', 1)
        self.assertEqual(self.pull()['state'], 'error')
        self.assertFalse((self.root / 'inbox').exists())
