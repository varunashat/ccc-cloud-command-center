"""Stateless, defensive assessment of user-supplied Microsoft 365 evidence."""
import json
import unittest

from modern_workspace_assessment import assess, sample, sample_evidence


def results(report):
    return {item["id"]: item for item in report["findings"]}


class ModernWorkspaceAssessmentTests(unittest.TestCase):
    def setUp(self):
        self.evidence = sample_evidence()

    def run_assessment(self, **sections):
        self.evidence.update(sections)
        return results(assess(self.evidence))

    def test_demo_and_import_are_distinct(self):
        demo = sample()
        imported = assess(self.evidence)
        self.assertEqual(demo["mode"], "synthetic_sample")
        self.assertEqual(imported["mode"], "supplied_evidence")
        self.assertEqual(sum(imported["summary"].values()), len(imported["findings"]))
        self.assertIn("The app did not verify", imported["coverage_note"])

    def test_report_only_is_not_enforcement(self):
        findings = self.run_assessment(conditional_access={
            "complete": True,
            "items": [{"id": "ca", "state": "enabledForReportingButNotEnforced"}],
        })
        self.assertEqual(findings["ENTRA-CA-01"]["status"], "gap")
        self.assertEqual(findings["ENTRA-CA-02"]["status"], "not_assessed")

    def test_empty_partial_and_unknown_are_distinct_from_missing_enabled_policy(self):
        for export in (
            None,
            {"complete": False, "items": []},
            {"complete": True, "items": [{"id": "1", "state": "future"}]},
            {"complete": True, "items": [{"id": "1"}]},
        ):
            with self.subTest(export=export):
                findings = self.run_assessment(conditional_access=export)
                self.assertEqual(findings["ENTRA-CA-01"]["status"], "not_assessed")
        findings = self.run_assessment(conditional_access={"complete": True, "items": []})
        self.assertEqual(findings["ENTRA-CA-01"]["status"], "gap")

    def test_ca_configuration_distinguishes_mfa_strength_and_or_alternatives(self):
        def grants(operator, mfa=False, strength=False, other=False):
            return {"operator": operator, "mfa": mfa, "authentication_strength": strength,
                    "other_controls": other}

        for optional_only in (True, False):
            with self.subTest(optional_only=optional_only):
                rows = [
                    {"id": "or-alternative", "state": "enabled", "grant_controls": grants("OR", mfa=True, other=True)},
                    {"id": "dry-run", "state": "enabledForReportingButNotEnforced", "grant_controls": grants("AND", mfa=True)},
                    {"id": "disabled", "state": "disabled", "grant_controls": grants("OR", mfa=True)},
                    {"id": "session-only", "state": "enabled", "grant_controls": grants(None)},
                ]
                if not optional_only:
                    rows += [
                        {"id": "strength", "state": "enabled", "grant_controls": grants("AND", strength=True, other=True)},
                        {"id": "mfa-only", "state": "enabled", "grant_controls": grants("OR", mfa=True)},
                    ]
                findings = self.run_assessment(conditional_access={"complete": True, "items": rows})
                finding = findings["ENTRA-CA-03"]
                self.assertEqual(finding["status"], "gap" if optional_only else "observed")
                self.assertIn(f"{0 if optional_only else 2} require at least one", finding["detail"])
                self.assertIn("1 allow another grant option through OR", finding["detail"])
                self.assertIn("1 report-only", finding["detail"])
                self.assertEqual(findings["ENTRA-CA-02"]["status"], "not_assessed")

    def test_ca_grants_incomplete_or_unknown_does_not_imply_gap(self):
        for complete, missing in (
            (False, []),
            (True, [{"id": "old-row", "state": "enabled"}]),
            (True, [{"id": "unknown-state", "state": "unrecognized"}]),
        ):
            with self.subTest(complete=complete, missing=missing):
                rows = [{"id": "known", "state": "enabled", "grant_controls": {
                    "operator": None, "mfa": False, "authentication_strength": False, "other_controls": False,
                }}, *missing]
                findings = self.run_assessment(conditional_access={"complete": complete, "items": rows})
                self.assertEqual(findings["ENTRA-CA-03"]["status"], "not_assessed")
                self.assertEqual(findings["ENTRA-CA-04"]["status"], "not_assessed")

    def test_ca_identity_scope_counts_are_not_effective_or_unique_coverage(self):
        identity_scope = {
            "include": {"all_users": True, "guest_or_external": True, "users": 0, "groups": 3, "roles": 1},
            "exclude": {"guest_or_external": True, "users": 1, "groups": 0, "roles": 2},
        }
        rows = [
            {"id": "policy-a", "state": "enabled", "user_scope": identity_scope},
            {"id": "policy-b", "state": "enabled", "user_scope": identity_scope},
            {"id": "report-only-policy", "state": "enabledForReportingButNotEnforced", "user_scope": identity_scope},
        ]
        findings = self.run_assessment(conditional_access={"complete": True, "items": rows})
        finding = findings["ENTRA-CA-04"]
        self.assertEqual(finding["status"], "observed")
        self.assertIn("2 include all users as a selector", finding["detail"])
        self.assertIn("2 include a guest/external selector", finding["detail"])
        self.assertIn("2 exclude a guest/external selector", finding["detail"])
        self.assertIn("included (0 users, 6 groups, 2 roles)", finding["detail"])
        self.assertIn("excluded (2 users, 0 groups, 4 roles)", finding["detail"])
        self.assertIn("not unique identities", finding["detail"])
        self.assertNotIn("policy-a", json.dumps(finding))
        self.assertEqual(findings["ENTRA-CA-02"]["status"], "not_assessed")

    def test_ca_config_rejects_malformed_nested_evidence_without_echoing_it(self):
        grant = dict(self.evidence["conditional_access"]["items"][0]["grant_controls"])
        scope = self.evidence["conditional_access"]["items"][0]["user_scope"]
        for change in (
            {"grant_controls": None},
            {"grant_controls": {**grant, "mfa": 1}},
            {"grant_controls": {**grant, "operator": None}},
            {"grant_controls": {**grant, "operator": "example-sensitive"}},
            {"user_scope": {"include": scope["include"]}},
            {"user_scope": {**scope, "exclude": {**scope["exclude"], "users": -1}}},
            {"user_scope": {**scope, "exclude": {**scope["exclude"], "users": True}}},
            {"user_scope": {**scope, "exclude": {**scope["exclude"], "users": 1000001}}},
            {"user_scope": {**scope, "exclude": {**scope["exclude"], "user_ids": ["example-sensitive"]}}},
        ):
            row = {"id": "private-id", "state": "enabled", **change}
            with self.subTest(change=change), self.assertRaises(ValueError) as error:
                self.run_assessment(conditional_access={"complete": True, "items": [row]})
            self.assertNotIn("example-sensitive", str(error.exception))
            self.assertNotIn("private-id", str(error.exception))

    def test_original_v1_input_and_updated_synthetic_template(self):
        facts = self.run_assessment(conditional_access={"complete": True, "items": [
            {"id": "old-v1", "state": "enabled"},
        ]})
        self.assertEqual(facts["ENTRA-CA-01"]["status"], "observed")
        self.assertEqual(facts["ENTRA-CA-03"]["status"], "not_assessed")
        self.assertEqual(facts["ENTRA-CA-04"]["status"], "not_assessed")
        self.assertEqual(results(sample())["ENTRA-CA-03"]["status"], "observed")
        self.assertEqual(results(sample())["ENTRA-CA-04"]["status"], "observed")

    def test_intune_and_mde_scope_limits(self):
        findings = self.run_assessment(
            intune_compliance_policies={"complete": True, "items": [{"id": "1"}]},
            intune_configuration_profiles={"complete": False, "items": []},
            defender_devices={"complete": True, "items": [{"id": "1", "onboarding_status": "Onboarded"}]},
        )
        self.assertEqual(findings["INTUNE-01"]["status"], "observed")
        self.assertEqual(findings["INTUNE-02"]["status"], "not_assessed")
        self.assertEqual(findings["INTUNE-03"]["status"], "not_assessed")
        self.assertEqual(findings["MDE-01"]["status"], "observed")
        self.assertEqual(findings["MDE-02"]["status"], "not_assessed")
        self.assertEqual(findings["PURVIEW-01"]["status"], "not_assessed")

    def test_mde_detects_observed_onboarding_opportunity_without_a_population_rate(self):
        findings = self.run_assessment(defender_devices={"complete": False, "items": [
            {"id": "1", "onboarding_status": "Onboarded"},
            {"id": "2", "onboarding_status": "CanBeOnboarded"},
        ]})
        self.assertEqual(findings["MDE-01"]["status"], "gap")
        self.assertIn("marked incomplete", findings["MDE-01"]["detail"])
        self.assertEqual(findings["MDE-02"]["status"], "not_assessed")

    def test_rejects_unsupported_fields_duplicates_and_invalid_metadata(self):
        for edit in (
            {"raw_export": {}},
            {"schema_version": True},
            {"tenant_id": "fake"},
            {"captured_at": "2026-01-01T12:00:00"},
            {"intune_compliance_policies": {"complete": "yes", "items": []}},
            {"intune_configuration_profiles": {"complete": True, "items": [
                {"id": "same"}, {"id": "SAME"},
            ]}},
            {"defender_devices": {"complete": True, "items": [{"id": "1", "owner": "private"}]}},
        ):
            with self.subTest(edit=edit), self.assertRaises(ValueError):
                assess({**self.evidence, **edit})

    def test_bounded_rows_no_device_identifiers_or_untrusted_values_in_result(self):
        self.evidence["defender_devices"] = {"complete": True, "items": [
            {"id": "example-company-device-023", "onboarding_status": "<h1>untrusted</h1>"}
        ]}
        result = assess(self.evidence)
        self.assertEqual(results(result)["MDE-01"]["status"], "not_assessed")
        self.assertNotIn("example-company-device-023", json.dumps(result))
        self.assertNotIn("<h1>", json.dumps(result))
        with self.assertRaises(ValueError):
            self.run_assessment(intune_configuration_profiles={"complete": True, "items": [None] * 10001})


if __name__ == "__main__":
    unittest.main()
