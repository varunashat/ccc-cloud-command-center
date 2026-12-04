"""Exercise the hosted dashboard and evidence endpoint without a tenant."""
import json
import os
import threading
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4
import unittest
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from unittest.mock import patch

import app
import server_app


class ModernWorkspaceHttpTest(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {
            "CCC_SECRET": "synthetic-http-test-secret-never-for-production",
            "CCC_ALLOWED_USERS": "assessment-test@example.invalid",
        })
        env.start()
        self.addCleanup(env.stop)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), server_app.Handler)
        self.addCleanup(self.server.server_close)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.shutdown)
        self.cookie = "ccc_session=" + server_app.make_session("assessment-test@example.invalid")

    def request(self, path, payload=None, authenticated=True, **headers):
        client = HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        try:
            if authenticated:
                headers.setdefault("Cookie", self.cookie)
                headers.setdefault("X-Local-Token", app.TOKEN)
            data = None if payload is None else json.dumps(payload)
            if data is not None:
                headers["Content-Type"] = "application/json"
            client.request("POST" if data is not None else "GET", path, data, headers)
            response = client.getresponse()
            return response.status, dict(response.getheaders()), response.read().decode()
        finally:
            client.close()

    def test_page_to_sample_and_report(self):
        code, _, page = self.request("/")
        self.assertEqual(code, 200)
        self.assertIn("#hub-modern-workspace", page)
        self.assertIn("#hub-waf", page)
        endpoint = "/api/modern-workspace-assessment"
        code, headers, body = self.request(endpoint, {"sample": True})
        self.assertEqual(code, 200)
        self.assertEqual(headers["Cache-Control"], "no-store")
        sample = json.loads(body)
        self.assertEqual(sample["report"]["mode"], "synthetic_sample")
        template_policy = sample["template"]["conditional_access"]["items"][0]
        self.assertIn("grant_controls", template_policy)
        self.assertIn("user_scope", template_policy)
        code, _, body = self.request(endpoint, {"evidence": sample["template"]})
        self.assertEqual(code, 200)
        report = json.loads(body)["report"]
        self.assertTrue(report["findings"])
        self.assertEqual(report["mode"], "supplied_evidence")
        checks = {finding["id"]: finding for finding in report["findings"]}
        for control in ("ENTRA-CA-03", "ENTRA-CA-04"):
            self.assertIn(control, checks)
            self.assertNotEqual(checks[control]["status"], "not_assessed")
        self.assertEqual(checks["ENTRA-CA-02"]["status"], "not_assessed")

    def test_hosted_waf_report_contains_subscription_access_and_its_own_csv(self):
        tenant, sub, principal, role, assignment = [str(uuid4()) for _ in range(5)]
        scope_path = f'/subscriptions/{sub}'
        roles = scope_path + '/providers/Microsoft.Authorization/'
        def call(method, url, body=None, tenant=None):
            if 'roleAssignments?' in url:
                return {'value': [{'id': roles + 'roleAssignments/' + assignment,
                                   'properties': {'scope': scope_path, 'principalId': principal,
                                                  'principalType': 'User', 'condition': None,
                                                  'createdOn': '2026-01-01T08:00:00Z',
                                                  'roleDefinitionId': roles + 'roleDefinitions/' + role}}]}
            if 'roleDefinitions?' in url:
                return {'value': [{'id': roles + 'roleDefinitions/' + role,
                                   'properties': {'roleName': 'Reader', 'type': 'BuiltInRole'}}]}
            if method == 'POST':
                return {'data': []}
            return {'tenantId': tenant, 'subscriptionId': sub, 'state': 'Enabled'}
        request = {'channel': 'assessment-hub', 'tenant': tenant, 'subscriptions': [sub],
                   'id': str(uuid4()), 'action': 'start', 'workflows': ['waf']}
        with TemporaryDirectory() as folder, patch.object(server_app.hub_jobs, 'ROOT', Path(folder)), \
                patch.object(server_app.hub_jobs.azure, 'make_caller', return_value=call):
            self.assertEqual(self.request('/api/supervisor', request)[0], 200)
            server_app.hub_jobs.process(lambda owner: call)
            code, _, body = self.request('/api/supervisor', dict(request, action='status'))
        self.assertEqual(code, 200)
        section = json.loads(body)['sections']['waf']
        access = section['subscription_access']
        self.assertEqual(access['status'], 'available')
        self.assertEqual(access['rows'][0]['role_type'], 'BuiltInRole')
        self.assertEqual(access['rows'][0]['created_at'], '2026-01-01T08:00:00Z')
        self.assertIn(principal, access['csv'])
        self.assertNotIn(principal, section['csv'])

    def test_rejects_unauthorized_and_invalid_requests(self):
        endpoint = "/api/modern-workspace-assessment"
        self.assertEqual(self.request(endpoint, {"sample": True}, authenticated=False)[0], 401)
        self.assertEqual(self.request(endpoint, {"sample": True}, **{"X-Local-Token": "bad"})[0], 403)
        self.assertEqual(self.request(endpoint, {"sample": True}, Origin="https://other.invalid")[0], 403)
        self.assertEqual(self.request(endpoint, {"sample": True, "evidence": {}})[0], 400)
        self.assertEqual(self.request(endpoint, {}, **{"Content-Length": str(1024 * 1024 + 1)})[0], 413)


if __name__ == "__main__":
    unittest.main()
