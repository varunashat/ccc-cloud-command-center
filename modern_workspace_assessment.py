"""Stateless assessment of user-supplied, normalized Microsoft 365 evidence.

Schema v1 accepts tenant_id, captured_at (ISO 8601 with offset), and optional
sections. Each section is {complete: bool, items: [...]}; complete means the
operator asserts that all matching records in the export scope were included.
IDs are required for de-duplication, not returned in the report. This module
never calls Microsoft services or treats the input as verified tenant evidence.
"""
from collections import Counter
from datetime import datetime
from uuid import UUID


CA = "https://learn.microsoft.com/en-us/graph/api/resources/conditionalaccesspolicy?view=graph-rest-1.0"
INTUNE = "https://learn.microsoft.com/en-us/intune/device-management/reports/ref-graph-available-reports"
MDE = "https://learn.microsoft.com/en-us/defender-endpoint/api/get-machines"
MAX_ITEMS = 10000
SECTION_KEYS = (
    "conditional_access",
    "intune_compliance_policies",
    "intune_configuration_profiles",
    "defender_devices",
)
SCHEMA_KEYS = {"schema_version", "tenant_id", "captured_at", *SECTION_KEYS}
COVERAGE_NOTE = (
    "Read-only review of supplied evidence. The app did not verify the tenant, "
    "permissions, export scope or freshness. Observed means present in this "
    "evidence, not that a control is effective or the environment is compliant."
)


def _section(evidence, key):
    section = evidence.get(key)
    if section is None:
        return False, None
    if not isinstance(section, dict) or set(section) != {"complete", "items"}:
        raise ValueError(f"{key} must contain complete and items.")
    complete, rows = section["complete"], section["items"]
    if type(complete) is not bool or not isinstance(rows, list) or len(rows) > MAX_ITEMS:
        raise ValueError(f"{key} requires a boolean complete flag and at most {MAX_ITEMS} items.")
    ids = set()
    for row in rows:
        wanted = {"id"}
        if key == "conditional_access":
            wanted.add("state")
        elif key == "defender_devices":
            wanted.add("onboarding_status")
        if not isinstance(row, dict) or "id" not in row or row.keys() - wanted:
            raise ValueError(f"{key} contains an invalid record; use only normalized fields.")
        identity = row["id"]
        if not isinstance(identity, str) or not identity or len(identity) > 128 or identity != identity.strip():
            raise ValueError(f"{key} has a missing or invalid record ID.")
        if identity.casefold() in ids:
            raise ValueError(f"{key} contains duplicate record IDs.")
        ids.add(identity.casefold())
    return complete, rows


def _base(evidence):
    if not isinstance(evidence, dict) or type(evidence.get("schema_version")) is not int or evidence["schema_version"] != 1:
        raise ValueError("Provide a Modern Workspace evidence object with schema_version 1.")
    if evidence.keys() - SCHEMA_KEYS:
        raise ValueError("Evidence contains unsupported fields; use the normalized v1 schema.")
    tenant, captured = evidence.get("tenant_id"), evidence.get("captured_at")
    try:
        if not isinstance(tenant, str) or len(tenant) != 36:
            raise ValueError
        tenant = str(UUID(tenant))
        if not isinstance(captured, str) or len(captured) > 40 or "T" not in captured:
            raise ValueError
        captured = datetime.fromisoformat(captured.replace("Z", "+00:00"))
        if captured.utcoffset() is None:
            raise ValueError
    except ValueError:
        raise ValueError("Provide a tenant_id UUID and an ISO 8601 captured_at timestamp with timezone.") from None
    return tenant, captured.isoformat()


def _count_states(rows, field, accepted):
    counts = Counter()
    for row in rows:
        state = row.get(field)
        state = state.strip().casefold() if isinstance(state, str) else None
        counts[state if state in accepted else "unknown"] += 1
    return counts


def _assess(evidence, *, synthetic):
    tenant, captured_at = _base(evidence)
    findings = []

    def add(id, workload, title, status, detail, reference):
        findings.append(dict(id=id, workload=workload, title=title, status=status,
                             detail=detail, reference=reference))

    complete, rows = _section(evidence, "conditional_access")
    if rows is None:
        ca_status, ca_detail = "not_assessed", "No Conditional Access inventory supplied."
    else:
        counts = _count_states(rows, "state", {"enabled", "disabled", "enabledforreportingbutnotenforced"})
        ca_detail = (
            f"{counts['enabled']} enabled, {counts['enabledforreportingbutnotenforced']} report-only, "
            f"{counts['disabled']} disabled, {counts['unknown']} unknown in supplied scope. "
        )
        if not complete or counts["unknown"]:
            ca_status = "not_assessed"
            ca_detail += "Incomplete inventory or policy states prevent a scope-wide conclusion."
        elif not counts["enabled"]:
            ca_status = "gap"
            ca_detail += "No enabled Conditional Access policy was found in this complete export scope."
        else:
            ca_status = "observed"
            ca_detail += "Policy targeting, exclusions, and sign-in outcomes have not been verified."
    add("ENTRA-CA-01", "Entra ID", "Conditional Access policy states", ca_status, ca_detail, CA)
    add("ENTRA-CA-02", "Entra ID", "Effective Conditional Access coverage", "not_assessed",
        "Need policy targeting, exclusions, identities, and sign-in evidence to assess coverage.", CA)

    for key, control, label in (
        ("intune_compliance_policies", "INTUNE-01", "Intune compliance policies"),
        ("intune_configuration_profiles", "INTUNE-02", "Intune configuration profiles"),
    ):
        complete, rows = _section(evidence, key)
        if rows is None:
            status, detail = "not_assessed", "No inventory supplied."
        elif not complete:
            status, detail = "not_assessed", f"{len(rows)} entries supplied; inventory is marked incomplete."
        elif not rows:
            status, detail = "gap", "No entries in the complete export scope. Confirm intended coverage."
        else:
            status, detail = "observed", f"{len(rows)} entries in the export scope. Assignment and enforcement are not verified."
        add(control, "Intune", label, status, detail, INTUNE)
    add("INTUNE-03", "Intune", "Policy assignment and device compliance", "not_assessed",
        "Need assignment, targeting and per-device compliance evidence.", INTUNE)

    complete, rows = _section(evidence, "defender_devices")
    if not rows:
        status, detail = "not_assessed", "No device evidence supplied or returned in this scope."
    else:
        counts = _count_states(rows, "onboarding_status",
                              {"onboarded", "canbeonboarded", "unsupported", "insufficientinfo"})
        detail = (
            f"{counts['onboarded']} onboarded; {counts['canbeonboarded']} can be onboarded; "
            f"{counts['unsupported']} unsupported; "
            f"{counts['insufficientinfo'] + counts['unknown']} unclear. "
        )
        if counts["canbeonboarded"]:
            status = "gap"
            detail += "Review devices that can be onboarded. Confirm which are in scope."
        elif not complete or counts["unknown"] or counts["insufficientinfo"] or not counts["onboarded"]:
            status = "not_assessed"
            detail += "The export does not establish onboarding coverage."
        else:
            status = "observed"
            detail += "Onboarding was observed, not protection health."
        if not complete:
            detail += " Export is marked incomplete."
    add("MDE-01", "Defender for Endpoint", "Device onboarding by reported state", status, detail, MDE)
    add("MDE-02", "Defender for Endpoint", "Coverage of expected endpoints", "not_assessed",
        "Need authoritative in-scope device inventory and reconciliation with Defender; the export is not a denominator.", MDE)

    for control, workload, title, detail, ref in (
        ("ENTRA-01", "Entra ID", "Privileged access and PIM", "Need active and eligible role assignments, PIM rules, and activation evidence.",
         "https://learn.microsoft.com/en-us/entra/id-governance/privileged-identity-management/pim-configure"),
        ("ENTRA-02", "Entra ID", "Guests and enterprise application access", "Need guest, application, consent, and assignment evidence.",
         "https://learn.microsoft.com/en-us/entra/identity/enterprise-apps/what-is-application-management"),
        ("PURVIEW-01", "Purview", "Sensitivity labels, classification, and DLP", "Need scoped policy and classification-use evidence. No document contents are required.",
         "https://learn.microsoft.com/en-us/purview/purview-permissions"),
        ("PURVIEW-02", "Purview", "Microsoft 365 audit visibility and retention", "Need audit availability, role scope, retention, and an agreed time window.",
         "https://learn.microsoft.com/en-us/purview/audit-solutions-overview"),
        ("M365-01", "Microsoft 365", "Licensing and entitlement", "Need SKU, assignment, and service entitlement evidence.",
         "https://learn.microsoft.com/en-us/graph/api/subscribedsku-list?view=graph-rest-1.0"),
    ):
        add(control, workload, title, "not_assessed", detail, ref)

    totals = Counter(item["status"] for item in findings)
    return {
        "mode": "synthetic_sample" if synthetic else "supplied_evidence",
        "tenant_id": tenant, "captured_at": captured_at, "findings": findings,
        "summary": {key: totals[key] for key in ("observed", "gap", "not_assessed")},
        "coverage_note": ("Synthetic sample only. " if synthetic else "") + COVERAGE_NOTE,
    }


def assess(evidence):
    """Evaluate a normalized operator export; contains no persistence or network calls."""
    return _assess(evidence, synthetic=False)


def sample_evidence():
    """Return the v1 input shape with explicitly fictional evidence."""
    return {
        "schema_version": 1,
        "tenant_id": "00000000-0000-4000-8000-000000000001",
        "captured_at": "2026-01-01T00:00:00Z",
        "conditional_access": {"complete": True, "items": [{"id": "policy-1", "state": "enabled"}]},
        "intune_compliance_policies": {"complete": True, "items": [{"id": "compliance-1"}]},
        "intune_configuration_profiles": {"complete": True, "items": [{"id": "profile-1"}]},
        "defender_devices": {
            "complete": False,
            "items": [
                {"id": "device-1", "onboarding_status": "Onboarded"},
                {"id": "device-2", "onboarding_status": "CanBeOnboarded"},
            ],
        },
    }


def sample():
    """Return a report explicitly marked synthetic (do not reuse as real evidence)."""
    return _assess(sample_evidence(), synthetic=True)
