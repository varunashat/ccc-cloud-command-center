"""Stateless assessment of user-supplied, normalized Microsoft 365 evidence.

Schema v1 accepts tenant_id, captured_at (ISO 8601 with offset), and optional
sections. Each section is {complete: bool, items: [...]}; complete means the
operator asserts that all matching records in the export scope were included.
IDs are required for de-duplication, not returned in the report. This module
never calls Microsoft services or treats the input as verified tenant evidence.

The optional Conditional Access grant_controls object summarizes the export's
known explicit grant controls (AND/OR, MFA, authentication strength, and
whether any other controls exist). Omit it unless all grant alternatives are
known; for a known missing grant object, set both auth flags and other_controls
to false and use a null operator. An authentication strength flag indicates a
requirement of that type, not what methods the strength allows.

The optional user_scope object captures selectors, not resolved identities.
Use all_users for the Graph All sentinel; exclude special values such as None
or GuestsOrExternalUsers from direct user counts. Guest/external selectors are
flags. Count explicit distinct selectors per policy and side; do not resolve
groups into users. Omit user_scope unless all its fields are known. Omitting
an optional object is valid and preserves the original v1 evidence format.
Optional application_scope counts app and suite references, user actions and
authentication contexts; flags indicate an All selector and a dynamic filter.
It does not resolve selectors or retain app IDs or filter rule text.
"""
from collections import Counter
from datetime import datetime
from uuid import UUID


CA = "https://learn.microsoft.com/en-us/graph/api/resources/conditionalaccesspolicy?view=graph-rest-1.0"
CA_GRANTS = "https://learn.microsoft.com/en-us/graph/api/resources/conditionalaccessgrantcontrols?view=graph-rest-1.0"
CA_USERS = "https://learn.microsoft.com/en-us/graph/api/resources/conditionalaccessusers?view=graph-rest-1.0"
CA_APPS = "https://learn.microsoft.com/en-us/graph/api/resources/conditionalaccessapplications?view=graph-rest-1.0"
CA_APP_COUNTS = ("included_suites", "excluded_suites", "included_apps", "excluded_apps", "user_actions", "auth_contexts")
CA_APP_FLAGS = ("all_apps", "dynamic_filter")
CA_STATES = {"enabled", "disabled", "enabledforreportingbutnotenforced"}
CA_SCOPE_COUNTS = ("users", "groups", "roles")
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
            wanted.update(("state", "grant_controls", "user_scope", "application_scope"))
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
        if key == "conditional_access":
            _validate_ca_config(row)
    return complete, rows


def _validate_ca_config(row):
    if "grant_controls" in row:
        grant = row["grant_controls"]
        flags = {"mfa", "authentication_strength", "other_controls"}
        if (
            not isinstance(grant, dict)
            or set(grant) != {"operator", *flags}
            or any(type(grant[key]) is not bool for key in flags)
            or grant["operator"] not in ("AND", "OR", None)
            or (grant["operator"] is None and any(grant[key] for key in flags))
        ):
            raise ValueError("Conditional Access grant_controls requires a valid operator and three boolean flags.")
    if "user_scope" in row:
        scope = row["user_scope"]
        if not isinstance(scope, dict) or set(scope) != {"include", "exclude"}:
            raise ValueError("Conditional Access user_scope requires complete include and exclude selectors.")
        for side in ("include", "exclude"):
            values = scope[side]
            flags = {"guest_or_external"} | ({"all_users"} if side == "include" else set())
            if (
                not isinstance(values, dict)
                or set(values) != {*CA_SCOPE_COUNTS, *flags}
                or any(type(values[key]) is not bool for key in flags)
                or any(type(values[key]) is not int or not 0 <= values[key] <= 1000000
                       for key in CA_SCOPE_COUNTS)
            ):
                raise ValueError("Conditional Access user_scope selectors require booleans and bounded nonnegative counts.")


    if "application_scope" in row:
        apps = row["application_scope"]
        if (
            not isinstance(apps, dict)
            or set(apps) != {*CA_APP_COUNTS, *CA_APP_FLAGS}
            or any(type(apps[key]) is not bool for key in CA_APP_FLAGS)
            or any(type(apps[key]) is not int or not 0 <= apps[key] <= 1000000 for key in CA_APP_COUNTS)
        ):
            raise ValueError("Conditional Access application_scope requires known flags and bounded counts.")


def _ca_app_finding(rows, complete):
    rows = rows or []
    enabled = [r for r in rows if isinstance(r.get("state"), str) and r["state"].strip().casefold() == "enabled"]
    scopes = [r["application_scope"] for r in enabled if "application_scope" in r]
    states = _count_states(rows, "state", CA_STATES)
    status = "observed" if complete and not states["unknown"] and scopes and len(scopes) == len(enabled) else "not_assessed"
    detail = (
        f"{len(scopes)} of {len(enabled)} known enabled policies have application scope evidence. "
        f"{sum(s['all_apps'] for s in scopes)} use the All applications selector. "
        f"{sum(bool(s['included_apps'] or s['included_suites']) for s in scopes)} explicitly include apps or suites; "
        f"{sum(bool(s['excluded_apps'] or s['excluded_suites']) for s in scopes)} explicitly exclude apps or suites. "
        f"{sum(s['dynamic_filter'] for s in scopes)} configure a dynamic application filter. "
        f"{sum(bool(s['user_actions'] or s['auth_contexts']) for s in scopes)} target user actions or authentication contexts. "
        "These are configuration counts, not unique targets or verified coverage. "
        "Specific targets, filter rules, policy overlap and observed sign-ins were not assessed."
    )
    return status, detail


def _ca_config_findings(rows, complete):
    """Determine inventory observations, never effective sign-in coverage."""
    rows = rows or []
    counts = _count_states(rows, "state", CA_STATES)
    enabled = [row for row in rows
               if isinstance(row.get("state"), str) and row["state"].strip().casefold() == "enabled"]
    grant_rows = [row["grant_controls"] for row in enabled if "grant_controls" in row]
    report_only_auth = sum(
        row.get("grant_controls", {}).get("mfa", False)
        or row.get("grant_controls", {}).get("authentication_strength", False)
        for row in rows
        if isinstance(row.get("state"), str)
        and row["state"].strip().casefold() == "enabledforreportingbutnotenforced"
    )
    mfa = sum(g["mfa"] for g in grant_rows)
    strength = sum(g["authentication_strength"] for g in grant_rows)
    optional = sum(
        (g["mfa"] or g["authentication_strength"]) and g["operator"] == "OR" and g["other_controls"]
        for g in grant_rows
    )
    required = sum(bool(g["mfa"] or g["authentication_strength"]) for g in grant_rows) - optional
    grant_detail = (
        f"{len(grant_rows)} of {len(enabled)} known enabled policies have grant details. "
        f"{mfa} specify MFA; {strength} specify authentication strength. "
        f"{required} require at least one of these controls when the policy applies. "
        f"{optional} allow another grant option through OR. "
        f"{report_only_auth} report-only policies show one of these controls and are not counted as enabled. "
    )
    if not complete or counts["unknown"] or not enabled or len(grant_rows) < len(enabled):
        grant_status = "not_assessed"
        grant_detail += "Insufficient enabled-policy evidence for a scope-wide conclusion. "
    elif not required:
        grant_status = "gap"
        grant_detail += "No enabled policy in the supplied scope requires either control. "
    else:
        grant_status = "observed"
    grant_detail += "This is policy configuration, not proof of MFA use or phishing-resistant methods."

    scopes = [row["user_scope"] for row in enabled if "user_scope" in row]
    include_all = sum(scope["include"]["all_users"] for scope in scopes)
    guest_include = sum(scope["include"]["guest_or_external"] for scope in scopes)
    guest_exclude = sum(scope["exclude"]["guest_or_external"] for scope in scopes)
    any_exclude = sum(
        scope["exclude"]["guest_or_external"] or any(scope["exclude"][key] for key in CA_SCOPE_COUNTS)
        for scope in scopes
    )

    def scope_counts(side):
        return ", ".join(f"{sum(scope[side][key] for scope in scopes)} {key}" for key in CA_SCOPE_COUNTS)

    scope_detail = (
        f"{len(scopes)} of {len(enabled)} known enabled policies have identity scope details. "
        f"{include_all} include all users as a selector; {guest_include} include a guest/external selector. "
        f"{any_exclude} configure an identity exclusion; {guest_exclude} exclude a guest/external selector. "
        f"Direct selectors across these policies: included ({scope_counts('include')}); "
        f"excluded ({scope_counts('exclude')}). "
        "Counts are policy references, not unique identities. Specific identities, group membership, "
        "policy overlap and effective sign-in coverage were not assessed."
    )
    scope_status = (
        "observed" if complete and not counts["unknown"] and enabled and len(scopes) == len(enabled)
        else "not_assessed"
    )
    return grant_status, grant_detail, scope_status, scope_detail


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
        counts = _count_states(rows, "state", CA_STATES)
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
            ca_detail += "Effective targeting and sign-in outcomes have not been verified."
    add("ENTRA-CA-01", "Entra ID", "Conditional Access policy states", ca_status, ca_detail, CA)
    add("ENTRA-CA-02", "Entra ID", "Effective Conditional Access coverage", "not_assessed",
        "Need resolved identities, group membership, application/condition targeting, and sign-in evidence.", CA)
    grant_status, grant_detail, scope_status, scope_detail = _ca_config_findings(rows, complete)
    add("ENTRA-CA-03", "Entra ID", "MFA and authentication strength configuration", grant_status, grant_detail, CA_GRANTS)
    add("ENTRA-CA-04", "Entra ID", "Configured identity inclusions and exclusions", scope_status, scope_detail, CA_USERS)

    app_status, app_detail = _ca_app_finding(rows, complete)
    add("ENTRA-CA-05", "Entra ID", "Configured application targeting", app_status, app_detail, CA_APPS)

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
        "conditional_access": {"complete": True, "items": [{
            "id": "policy-1", "state": "enabled",
            "grant_controls": {
                "operator": "AND", "mfa": False, "authentication_strength": True, "other_controls": False,
            },
            "user_scope": {
                "include": {"all_users": True, "users": 0, "groups": 0, "roles": 0, "guest_or_external": False},
                "exclude": {"users": 1, "groups": 0, "roles": 0, "guest_or_external": False},
            },
        }]},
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
