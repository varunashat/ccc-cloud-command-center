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
            if method == "GET" and url.endswith(waf.DIAGNOSTICS_SUFFIX):
                self.assertIsNone(body)
                self.assertIn(f"/subscriptions/{self.sub}/", url)
                return {"value": []}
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
            firewall = next(row for row in section["rows"] if row["control"] == "Azure Firewall")
            self.assertEqual(firewall["diagnosticSettings"]["status"], "not_configured")
            self.assertIn("network-firewall", hub_jobs.export_csv(section))


    def test_diagnostic_coverage_uses_expected_categories_and_keeps_destinations_private(self):
        inventory = [
            resource(self.sub, waf.APPGW, "gateway", skuName="WAF_v2"),
            resource(self.sub, waf.FRONT_DOOR_CLASSIC, "classic"),
            resource(self.sub, waf.FRONT_DOOR_PROFILE, "modern", skuName="Standard_AzureFrontDoor"),
            resource(self.sub, waf.FIREWALL, "network-firewall"),
            resource(self.sub, waf.APPGW, "standard", skuName="Standard_v2"),
        ]
        rows, _, _ = waf.summarize(inventory, [self.sub])
        requests = []
        def response(method, url, body, tenant):
            self.assertEqual((method, body, tenant), ("GET", None, self.tenant))
            self.assertTrue(url.startswith(waf.ARM + f"/subscriptions/{self.sub}/"))
            self.assertTrue(url.endswith(waf.DIAGNOSTICS_SUFFIX))
            resource_name = url.removeprefix(waf.ARM).split("/")[8]
            requests.append(resource_name)
            if resource_name == "gateway":
                logs = [{"category": "ApplicationGatewayFirewallLog", "enabled": True}]
            elif resource_name == "modern":
                logs = [{"category": "FrontDoorWebApplicationFirewallLog", "enabled": False},
                        {"category": "FrontDoorAccessLog", "enabled": True}]
            elif resource_name == "classic":
                logs = [{"categoryGroup": "allLogs", "enabled": True}]
            elif resource_name == "network-firewall":
                logs = [{"category": "AZFWApplicationRule", "enabled": True},
                        {"category": "AZFWNetworkRuleAggregation", "enabled": True}]
            else:
                self.fail("Non-WAF gateway should not use a diagnostic read")
            return {"value": [{"properties": {"logs": logs, "workspaceId": "fixture-private-id"}}]}
        source, findings, gaps = waf.collect_diagnostics(rows, self.scope, response)
        by_name = {row["name"]: row["diagnosticSettings"] for row in rows}
        self.assertEqual(by_name["gateway"]["logFamilies"]["waf"], {
            "status": "configured",
            "enabledCategories": ["ApplicationGatewayFirewallLog"],
            "destinationTypes": ["Log Analytics"],
        })
        self.assertEqual(by_name["modern"]["status"], "disabled")
        self.assertEqual(by_name["classic"]["status"], "configured")
        self.assertEqual(by_name["classic"]["logFamilies"]["waf"]["enabledCategories"], ["allLogs"])
        self.assertEqual(by_name["network-firewall"]["status"], "partially_configured")
        self.assertEqual(by_name["network-firewall"]["logFamilies"]["networkRules"]["status"], "not_configured")
        self.assertEqual(by_name["standard"]["status"], "not_applicable")
        self.assertEqual(source["status"], "available")
        self.assertEqual(source["checked"], 4)
        self.assertEqual(len(requests), 4)
        self.assertEqual(len(findings), 2)
        self.assertEqual(gaps, [])
        self.assertNotIn("fixture-private-id", str(rows))

    def test_throttle_and_invalid_ids_do_not_trigger_extra_calls(self):
        inventory = [resource(self.sub, waf.FIREWALL, name)
                     for name in ("000?api-version=bad", "001", "002", "003")]
        rows, _, _ = waf.summarize(inventory, [self.sub])
        requests = []
        def response(method, url, body, tenant):
            requests.append(url)
            if "/001/" in url:
                raise ValueError("Azure returned HTTP 403. Unsanitized provider text.")
            if "/002/" in url:
                raise ValueError("Azure returned HTTP 429.")
            self.fail("Only validated resources before exhausted throttling may be queried")
        source, findings, gaps = waf.collect_diagnostics(rows, self.scope, response)
        self.assertEqual(len(requests), 2)
        self.assertEqual((source["status"], source["unavailable"], source["notAssessed"]), ("unavailable", 2, 2))
        self.assertEqual(findings, [])
        self.assertTrue(gaps)
        by_name = {row["name"]: row["diagnosticSettings"] for row in rows}
        self.assertIn("diagnosticSettings/read", by_name["001"]["reason"])
        self.assertIn("throttled", by_name["002"]["reason"])
        self.assertIn("Further diagnostic reads were skipped", by_name["003"]["reason"])
        self.assertNotIn("Unsanitized", str(rows))

    def test_read_limit_and_partial_response_never_report_not_configured(self):
        inventory = [resource(self.sub, waf.FIREWALL, name) for name in ("000", "001")]
        rows, _, _ = waf.summarize(inventory, [self.sub])
        reads = []
        def response(method, url, body, tenant):
            reads.append(url)
            return {"value": [], "nextLink": "https://unexpected.invalid/"}
        with patch.object(waf, "MAX_DIAGNOSTIC_READS", 1):
            source, findings, _ = waf.collect_diagnostics(rows, self.scope, response)
        self.assertEqual(len(reads), 1)
        self.assertEqual((source["unavailable"], source["notAssessed"]), (1, 1))
        self.assertEqual(findings, [])
        self.assertEqual(rows[1]["diagnosticSettings"]["status"], "not_assessed")

    def test_unresolved_group_and_missing_destination_are_distinct(self):
        families = {"waf": ("ApplicationGatewayFirewallLog",)}
        def outcome(entry):
            result = {"value": [{"properties": {"logs": [entry]}}]}
            return waf._diagnostic_evidence(result, families)["status"]
        self.assertEqual(outcome({"category": "ApplicationGatewayFirewallLog", "enabled": True}),
                         "missing_destination")
        self.assertEqual(outcome({"categoryGroup": "audit", "enabled": True}), "not_assessed")


if __name__ == "__main__":
    unittest.main()
