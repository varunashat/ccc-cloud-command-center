"""Azure WAF validation uses synthetic configuration and no live network."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import hub_jobs
import waf_assessment as waf


def resource(sub, kind, name, **fields):
    parts = kind.split("/")
    if kind == waf.FRONT_DOOR_ASSOCIATION:
        resource_path = f"{parts[0]}/{parts[1]}/afd1/{parts[2]}/{name}"
    else:
        resource_path = f"{kind}/{name}"
    return dict(id=f"/subscriptions/{sub}/resourceGroups/test/providers/{resource_path}",
                subscriptionId=sub, name=name, type=kind, location="uaenorth", **fields)


class WAFAssessmentTest(unittest.TestCase):
    def setUp(self):
        self.sub = str(uuid4())
        self.tenant = str(uuid4())
        self.scope = dict(tenant=self.tenant, subscriptions=[self.sub])
        self.inventory = [
            resource(self.sub, waf.APPGW_POLICY, "appgw-policy", mode="Detection", policyState="Enabled",
                     gatewayCount=0, listenerCount=1, managedRuleSetCount=2, policyExclusionCount=1),
            resource(self.sub, waf.FRONT_DOOR_POLICY, "afd-policy", mode="Prevention", policyState="Disabled",
                     customRuleCount=0, securityPolicyCount=1),
            resource(self.sub, waf.FRONT_DOOR_POLICY, "unknown-state", mode="Prevention"),
            resource(self.sub, waf.FRONT_DOOR_POLICY, "enabled-policy", mode="Prevention", policyState="Enabled"),
            resource(self.sub, waf.FRONT_DOOR_ASSOCIATION, "security-policy", hasPolicyReference=True),
            resource(self.sub, waf.FIREWALL, "network-firewall", skuTier="Premium"),
            resource(str(uuid4()), waf.FRONT_DOOR_POLICY, "out-of-scope"),
        ]

    def test_policy_mode_state_associations_and_scope(self):
        rows, findings, gaps = waf.summarize(self.inventory, [self.sub])
        by_name = {row["name"]: row for row in rows}
        self.assertEqual(by_name["appgw-policy"]["assessmentStatus"], "review")
        self.assertEqual(by_name["appgw-policy"]["visiblePolicyLinks"], {"gatewayCount": 0, "listenerCount": 1})
        self.assertEqual(by_name["afd-policy"]["assessmentStatus"], "gap_found")
        self.assertEqual(by_name["afd-policy"]["customRuleCount"], 0)
        self.assertEqual(by_name["unknown-state"]["assessmentStatus"], "not_assessed")
        self.assertEqual(by_name["enabled-policy"]["assessmentStatus"], "configured")
        self.assertEqual(by_name["enabled-policy"]["associationStatus"], "not_assessed")
        self.assertEqual(by_name["security-policy"]["associationStatus"], "reference_visible")
        self.assertEqual(by_name["network-firewall"]["assessmentStatus"], "inventory_only")
        self.assertNotIn("out-of-scope", by_name)
        self.assertEqual(len(findings), 2)
        self.assertTrue(any("out-of-scope" in gap for gap in gaps))
        self.assertTrue(any("routing through Azure Firewall" in gap for gap in gaps))

    def test_empty_query_is_not_a_clean_assessment(self):
        def empty(method, url, body, tenant):
            return {"data": []}
        section = hub_jobs.collect("waf", self.scope, empty)
        self.assertEqual(section["status"], "partial")
        self.assertEqual(section["rows"], [])
        self.assertTrue(any("No in-scope" in gap for gap in section["gaps"]))

    def test_graph_permission_failure_is_explicit(self):
        def denied(method, url, body, tenant):
            raise ValueError("Azure returned HTTP 403.")
        section = hub_jobs.collect("waf", self.scope, denied)
        self.assertEqual(section["status"], "unavailable")
        self.assertTrue(any("403" in gap for gap in section["gaps"]))

    def test_uses_existing_authorized_hub_dispatch_worker_status_and_export(self):
        def call(method, url, body=None, tenant=None):
            self.assertEqual(tenant, self.tenant)
            if method == "GET":
                return {"tenantId": self.tenant, "subscriptionId": self.sub, "state": "Enabled"}
            self.assertEqual(method, "POST")
            self.assertIn("Microsoft.ResourceGraph/resources", url)
            self.assertEqual(body["subscriptions"], [self.sub])
            self.assertEqual(body["query"], waf.QUERY)
            return {"data": self.inventory}
        owner = "operator@example.invalid"
        request = dict(self.scope, action="start", workflows=["waf"], id=str(uuid4()))
        with tempfile.TemporaryDirectory() as tmp, patch.object(hub_jobs, "ROOT", Path(tmp)):
            self.assertEqual(hub_jobs.dispatch(owner, request, call)["status"], "Queued")
            hub_jobs.process(lambda _: call)
            job = hub_jobs.dispatch(owner, dict(request, action="status"), call)
            self.assertEqual(job["status"], "Completed with gaps")
            section = job["sections"]["waf"]
            self.assertEqual(len(section["rows"]), 6)
            self.assertIn("network-firewall", hub_jobs.export_csv(section))


if __name__ == "__main__":
    unittest.main()
