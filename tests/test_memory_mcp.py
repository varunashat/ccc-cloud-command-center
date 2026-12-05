import json
import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('CCC_SECRET', 'test-secret')
import hub_jobs
import mcp_client as mc
import memory_store as ms


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        from pathlib import Path
        self.p = mock.patch.object(hub_jobs, 'ROOT', Path(self.tmp.name))
        self.p.start()
        ms._CACHE.clear()

    def tearDown(self):
        self.p.stop()
        self.tmp.cleanup()


class Memory(Base):
    def test_recall_finds_old_message_by_meaning_words(self):
        ms.add('a@x', 'user', 'The Etihad landing zone uses hub VNet 10.20.0.0/16 in UAE North', 'chat', 'c1')
        for i in range(50):
            ms.add('a@x', 'user', 'unrelated chatter number %d about lunch' % i, 'chat', 'c2')
        out = ms.recall('a@x', 'what address range did we use for the Etihad hub network?')
        self.assertIn('10.20.0.0/16', out)
        self.assertEqual(ms.recall('b@x', 'Etihad hub'), 'none')

    def test_files_are_stored_indexed_and_private(self):
        r = ms.save_file('a@x', '../sizing notes.txt', b'Production SQL needs 16 vCPU and 128 GB memory')
        self.assertEqual(r['name'], 'sizing notes.txt')
        self.assertIn('128 GB', ms.recall('a@x', 'how much memory for production sql'))
        self.assertEqual(ms.read_file('a@x', 'sizing notes.txt')[:10], b'Production')
        self.assertEqual(ms.list_files('b@x'), [])
        with self.assertRaises(ValueError):
            ms.save_file('a@x', 'big.bin', b'x' * (ms.MAX_FILE + 1))


class Mcp(Base):
    def fake_post(self, url, headers, payload, timeout=60):
        m, i = payload['method'], payload.get('id')
        self.calls.append((m, dict(headers)))
        if m == 'initialize':
            return json.dumps({'jsonrpc': '2.0', 'id': i, 'result': {'protocolVersion': mc.PROTOCOL}}), 'application/json', 'sess1'
        if m == 'notifications/initialized':
            return '', 'application/json', ''
        if m == 'tools/list':
            return 'event: message\ndata: ' + json.dumps({'jsonrpc': '2.0', 'id': i, 'result': {'tools': [
                {'name': 'list_repos', 'description': 'List repos', 'inputSchema': {'properties': {'org': {}}, 'required': ['org']}, 'annotations': {'readOnlyHint': True}},
                {'name': 'create_issue', 'description': 'Create an issue', 'inputSchema': {'properties': {'title': {}}}}]}}) + '\n\n', 'text/event-stream', ''
        if m == 'tools/call':
            return json.dumps({'jsonrpc': '2.0', 'id': i, 'result': {'content': [{'type': 'text', 'text': 'repo-a, repo-b'}]}}), 'application/json', ''
        raise AssertionError(m)

    def test_connect_call_and_secret_handling(self):
        self.calls = []
        with mock.patch.object(mc, '_post', self.fake_post), mock.patch.object(mc, 'check_url', lambda u: u):
            r = mc.add_server('a@x', 'GitHub', 'https://mcp.example.com/mcp', token='ghp_SECRET')
            self.assertTrue(r['ok'])
            self.assertEqual(r['tools'], 2)
            listing = json.dumps(mc.list_servers('a@x'))
            self.assertNotIn('ghp_SECRET', listing)
            self.assertNotIn('ghp_SECRET', open(mc._path('a@x')).read())
            self.assertIn('github.list_repos(org*)', mc.catalog('a@x'))
            self.assertIn('needs approval', mc.catalog('a@x'))
            self.assertEqual(mc.call('a@x', 'github', 'list_repos', {'org': 'x'}), 'repo-a, repo-b')
            self.assertEqual(self.calls[0][1].get('Authorization'), 'Bearer ghp_SECRET')
            self.assertEqual(self.calls[-1][1].get('Mcp-Session-Id'), 'sess1')

    def test_urls_must_be_public_https(self):
        for bad in ('http://x.com/mcp', 'https://localhost/mcp', 'https://user:pw@x.com/mcp', 'https://127.0.0.1/mcp'):
            with self.assertRaises(ValueError):
                mc.check_url(bad)

    def test_agent_holds_write_tools_until_approved(self):
        import browser_agent as ba
        self.calls = []
        with mock.patch.object(mc, '_post', self.fake_post), mock.patch.object(mc, 'check_url', lambda u: u):
            mc.add_server('a@x', 'github', 'https://mcp.example.com/mcp')
            pending = []
            notes, out = ba.run_mcp('a@x', [{'do': 'mcp', 'server': 'github', 'tool': 'create_issue', 'args': {'title': 't'}},
                                              {'do': 'mcp', 'server': 'github', 'tool': 'list_repos', 'args': {'org': 'o'}}], (), pending)
            self.assertEqual(pending, ['mcp:github.create_issue'])
            self.assertEqual(len(out), 1)
            self.assertIn('repo-a', out[0])


if __name__ == '__main__':
    unittest.main()
