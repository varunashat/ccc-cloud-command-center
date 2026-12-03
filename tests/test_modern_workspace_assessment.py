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
