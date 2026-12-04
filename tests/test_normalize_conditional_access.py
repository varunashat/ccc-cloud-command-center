import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from modern_workspace_assessment import assess
from tools.normalize_conditional_access import normalize

TENANT = "00000000-0000-4000-8000-000000000001"
POLICY = "00000000-0000-4000-8000-000000000002"
GROUP = "00000000-0000-4000-8000-000000000003"
STRENGTH = "00000000-0000-4000-8000-000000000004"
CAPTURED = "2026-01-01T12:00:00Z"


def graph_policy():
    return {
        "id": POLICY, "displayName": "Synthetic private policy name", "state": "enabled",
        "grantControls": {"operator": "OR", "builtInControls": ["mfa"],
                          "customAuthenticationFactors": [], "termsOfUse": [],
                          "authenticationStrength": {"id": STRENGTH, "displayName": "Synthetic secret label"}},
        "conditions": {"users": {"includeUsers": ["All"], "excludeUsers": [],
                                 "includeGroups": [], "excludeGroups": [GROUP, GROUP],
                                 "includeRoles": [], "excludeRoles": [],
                                 "includeGuestsOrExternalUsers": {"guestOrExternalUserTypes": "b2bCollaborationGuest"}}}
    }


class NormalizeTest(unittest.TestCase):
    def test_aggregate_only_output_used_by_evaluator(self):
        out = normalize({"value": [graph_policy()]}, TENANT, CAPTURED, collection_complete=True)
        row = out["conditional_access"]["items"][0]
        self.assertEqual(row["id"], "policy-1")
        self.assertTrue(row["user_scope"]["include"]["all_users"])
        self.assertTrue(row["user_scope"]["include"]["guest_or_external"])
        self.assertEqual(row["user_scope"]["exclude"]["groups"], 1)
        self.assertTrue(row["grant_controls"]["mfa"])
        self.assertTrue(row["grant_controls"]["authentication_strength"])
        encoded = json.dumps(out)
        for forbidden in (POLICY, GROUP, STRENGTH, "Synthetic"):
            self.assertNotIn(forbidden, encoded)
        findings = {f["id"]: f["status"] for f in assess(out)["findings"]}
        self.assertEqual(findings["ENTRA-CA-02"], "not_assessed")
        self.assertEqual(findings["ENTRA-CA-03"], "observed")
        self.assertEqual(findings["ENTRA-CA-04"], "observed")

    def test_application_target_shape_distinguishes_all_and_one_app(self):
        policy = graph_policy()
        apps = {"includeApplications": ["All"], "excludeApplications": ["Office365"],
                "includeUserActions": [], "includeAuthenticationContextClassReferences": [],
                "applicationFilter": {"mode": "exclude", "rule": "Synthetic private app filter"}}
        policy["conditions"]["applications"] = apps

        def evidence():
            return normalize({"value": [policy]}, TENANT, CAPTURED, collection_complete=True)

        all_apps = evidence()
        apps["includeApplications"] = [STRENGTH]
        one_app = evidence()
        self.assertNotEqual(all_apps, one_app)
        for payload, label in ((all_apps, "1 use the All"), (one_app, "0 use the All")):
            with self.subTest(label=label):
                self.assertNotIn(STRENGTH, json.dumps(payload))
                self.assertNotIn("private app filter", json.dumps(payload))
                findings = {f["id"]: f for f in assess(payload)["findings"]}
                self.assertEqual(findings["ENTRA-CA-02"]["status"], "not_assessed")
                self.assertEqual(findings["ENTRA-CA-05"]["status"], "observed")
                self.assertIn(label, findings["ENTRA-CA-05"]["detail"])
        apps["includeApplications"] = ["unknownFutureValue"]
        unknown = evidence()
        self.assertNotIn("application_scope", unknown["conditional_access"]["items"][0])
        findings = {f["id"]: f["status"] for f in assess(unknown)["findings"]}
        self.assertEqual(findings["ENTRA-CA-05"], "not_assessed")

    def test_same_count_exclusions_do_not_imply_overlap(self):
        policy = graph_policy()
        def evidence():
            return normalize({"value": [policy]}, TENANT, CAPTURED, collection_complete=True)
        before = evidence()
        policy["conditions"]["users"]["excludeGroups"] = [STRENGTH]
        self.assertEqual(before, evidence())
        findings = {f["id"]: f for f in assess(before)["findings"]}
        self.assertIn("policy overlap", findings["ENTRA-CA-04"]["detail"])
        self.assertEqual(findings["ENTRA-CA-02"]["status"], "not_assessed")

    def test_incomplete_by_default_and_never_follows_pagination(self):
        for metadata, attested in (({}, False), ({"@odata.nextLink": "https://example.invalid/next"}, True),
                                   ({"@odata.count": 2}, True), ({"@odata.count": True}, True)):
            with self.subTest(metadata=metadata, attested=attested):
                out = normalize({"value": [graph_policy()], **metadata}, TENANT, CAPTURED,
                                collection_complete=attested)
                self.assertFalse(out["conditional_access"]["complete"])
                findings = {f["id"]: f["status"] for f in assess(out)["findings"]}
                self.assertEqual(findings["ENTRA-CA-03"], "not_assessed")
                self.assertEqual(findings["ENTRA-CA-04"], "not_assessed")

    def test_missing_or_unknown_properties_do_not_imply_no_controls(self):
        policy = graph_policy()
        policy["grantControls"]["builtInControls"].append("unknownFutureValue")
        del policy["conditions"]["users"]["excludeRoles"]
        policy["state"] = "unrecognized-state"
        item = normalize({"value": [policy]}, TENANT, CAPTURED)["conditional_access"]["items"][0]
        self.assertEqual(item, {"id": "policy-1"})

    def test_null_grant_and_special_selectors(self):
        policy = graph_policy()
        policy["grantControls"] = None
        policy["conditions"]["users"]["includeUsers"] = ["None"]
        policy["conditions"]["users"]["excludeUsers"] = ["GuestsOrExternalUsers"]
        item = normalize({"value": [policy]}, TENANT, CAPTURED)["conditional_access"]["items"][0]
        self.assertIsNone(item["grant_controls"]["operator"])
        self.assertEqual(item["user_scope"]["include"]["users"], 0)
        self.assertFalse(item["user_scope"]["include"]["all_users"])
        self.assertTrue(item["user_scope"]["exclude"]["guest_or_external"])

    def test_rejects_duplicate_or_failed_exports_and_bad_capture_time(self):
        for response in ({"value": [graph_policy(), graph_policy()]},
                         {"error": {"message": "Sensitive test value"}, "value": []}, {"value": {}}):
            with self.assertRaises(ValueError) as caught:
                normalize(response, TENANT, CAPTURED)
            self.assertNotIn("Sensitive", str(caught.exception))
        with self.assertRaises(ValueError):
            normalize({"value": []}, TENANT, "2026-01-01T10:00:00")

    def test_cli_output_consumed_by_assessment(self):
        with tempfile.TemporaryDirectory() as path:
            fixture = Path(path, "graph.json")
            fixture.write_text(json.dumps({"value": [graph_policy()]}))
            result = subprocess.run(
                [sys.executable, "tools/normalize_conditional_access.py", str(fixture),
                 "--tenant-id", TENANT, "--captured-at", CAPTURED, "--collection-complete"],
                capture_output=True, text=True, check=True)
        out = json.loads(result.stdout)
        self.assertTrue(out["conditional_access"]["complete"])
        self.assertEqual(assess(out)["mode"], "supplied_evidence")


if __name__ == "__main__":
    unittest.main()
