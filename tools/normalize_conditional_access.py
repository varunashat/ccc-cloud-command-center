"""Offline Graph Conditional Access normalizer. No network calls or token input."""
import argparse
from datetime import datetime
import json
from pathlib import Path
import sys
from uuid import UUID

MAX_BYTES = 16 * 1024 * 1024
MAX_POLICIES = 10_000
STATES = {"enabled", "disabled", "enabledforreportingbutnotenforced"}
CONTROLS = {"block", "mfa", "compliantdevice", "domainjoineddevice", "approvedapplication",
            "compliantapplication", "passwordchange", "riskremediation"}
SENTINELS = {"all", "none", "guestsorexternalusers"}


def _items(value):
    if not isinstance(value, list) or any(not isinstance(x, str) or not x.strip() for x in value):
        raise ValueError
    return {x.strip().casefold() for x in value}


def _uuid(value):
    if not isinstance(value, str) or len(value) != 36:
        raise ValueError
    return str(UUID(value))


def _scope(conditions):
    if not isinstance(conditions, dict) or not isinstance(conditions.get("users"), dict):
        return None
    users = conditions["users"]
    scope = {}
    try:
        for side in ("include", "exclude"):
            refs = _items(users.get(side + "Users"))
            sentinels = refs & SENTINELS
            if (side == "exclude" and sentinels & {"all", "none"}) or (
                    "none" in sentinels and len(refs) != 1):
                return None
            external = users.get(side + "GuestsOrExternalUsers")
            if external is not None and (
                    not isinstance(external, dict) or
                    not isinstance(external.get("guestOrExternalUserTypes"), str) or
                    not external["guestOrExternalUserTypes"].strip()):
                return None
            row = {
                "users": len({_uuid(x) for x in refs - SENTINELS}),
                "groups": len({_uuid(x) for x in _items(users.get(side + "Groups"))}),
                "roles": len({_uuid(x) for x in _items(users.get(side + "Roles"))}),
                "guest_or_external": "guestsorexternalusers" in sentinels or external is not None,
            }
            if side == "include":
                row["all_users"] = "all" in sentinels
            scope[side] = row
    except ValueError:
        return None
    return scope


def _application_scope(conditions):
    apps = conditions.get("applications") if isinstance(conditions, dict) else None
    if not isinstance(apps, dict):
        return None
    suites = {"office365", "microsoftadminportals"}
    try:
        included = _items(apps["includeApplications"])
        excluded = _items(apps["excludeApplications"])
        actions = _items(apps["includeUserActions"])
        contexts = _items(apps["includeAuthenticationContextClassReferences"])
        app_filter = apps["applicationFilter"]
        if app_filter is not None and (
                not isinstance(app_filter, dict)
                or app_filter.get("mode") not in ("include", "exclude")
                or not isinstance(app_filter.get("rule"), str)
                or not app_filter["rule"].strip()):
            return None
        return {
            "all_apps": "all" in included,
            "included_suites": len(included & suites),
            "excluded_suites": len(excluded & suites),
            "included_apps": len({_uuid(x) for x in included - suites - {"all"}}),
            "excluded_apps": len({_uuid(x) for x in excluded - suites}),
            "user_actions": len(actions),
            "auth_contexts": len(contexts),
            "dynamic_filter": app_filter is not None,
        }
    except (KeyError, ValueError):
        return None


def _grants(value):
    if value is None:
        return dict(operator=None, mfa=False, authentication_strength=False, other_controls=False)
    if not isinstance(value, dict) or value.get("operator") not in ("AND", "OR"):
        return None
    try:
        builtins = _items(value["builtInControls"])
        custom = _items(value["customAuthenticationFactors"])
        terms = _items(value["termsOfUse"])
        strength = value["authenticationStrength"]
        if strength is not None:
            if not isinstance(strength, dict):
                return None
            _uuid(strength.get("id"))
    except (KeyError, ValueError):
        return None
    if builtins - CONTROLS:
        return None
    return dict(operator=value["operator"], mfa="mfa" in builtins,
                authentication_strength=strength is not None,
                other_controls=bool(builtins - {"mfa"} or custom or terms))


def normalize(payload, tenant_id, captured_at, *, collection_complete=False):
    """Convert an authorized Graph response to normalized v1 configuration evidence."""
    try:
        tenant = _uuid(tenant_id)
        if not isinstance(captured_at, str) or len(captured_at) > 40 or "T" not in captured_at:
            raise ValueError
        captured = datetime.fromisoformat(captured_at.replace("Z", "+00:00"))
        if captured.utcoffset() is None:
            raise ValueError
    except ValueError:
        raise ValueError("Provide a confirmed tenant UUID and a timezone-aware capture timestamp.") from None
    if not isinstance(payload, dict) or "error" in payload or not isinstance(payload.get("value"), list):
        raise ValueError("Expected a successful Microsoft Graph object with a value array.")
    records = payload["value"]
    if len(records) > MAX_POLICIES or type(collection_complete) is not bool:
        raise ValueError("Unsupported collection size or completeness flag.")
    converted, seen = [], set()
    for index, raw in enumerate(records, 1):
        try:
            if not isinstance(raw, dict):
                raise ValueError
            policy_id = _uuid(raw.get("id"))
            if policy_id in seen:
                raise ValueError
            seen.add(policy_id)
        except ValueError:
            raise ValueError("Export contains a missing, invalid or duplicate policy ID.") from None
        raw_state = raw.get("state")
        state = raw_state.strip().casefold() if isinstance(raw_state, str) else None
        row = {"id": f"policy-{index}"}
        if state in STATES:
            row["state"] = state
        if "grantControls" in raw:
            grants = _grants(raw["grantControls"])
            if grants is not None:
                row["grant_controls"] = grants
        scope = _scope(raw.get("conditions"))
        if scope is not None:
            row["user_scope"] = scope
        apps = _application_scope(raw.get("conditions"))
        if apps is not None:
            row["application_scope"] = apps
        converted.append(row)
    count = payload.get("@odata.count", len(records))
    complete = (collection_complete and "@odata.nextLink" not in payload and
                type(count) is int and count == len(records))
    return {"schema_version": 1, "tenant_id": tenant, "captured_at": captured.isoformat(),
            "conditional_access": {"complete": complete, "items": converted}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("graph_json", type=Path, help="Authorized local Graph response file.")
    parser.add_argument("--tenant-id", required=True, help="Confirmed source tenant UUID.")
    parser.add_argument("--captured-at", required=True, help="Source capture time in ISO 8601 with timezone.")
    parser.add_argument("--collection-complete", action="store_true",
                        help="Attest that the entire authorized policy inventory, including all pages, is present.")
    args = parser.parse_args()
    try:
        with args.graph_json.open("rb") as src:
            payload = src.read(MAX_BYTES + 1)
        if len(payload) > MAX_BYTES:
            raise ValueError("Graph response exceeds 16 MiB.")
        try:
            raw = json.loads(payload)
        except (ValueError, RecursionError):
            raise ValueError("Graph response is not valid JSON.") from None
        normalized = normalize(raw, args.tenant_id, args.captured_at,
                               collection_complete=args.collection_complete)
    except OSError:
        parser.exit(2, "Unable to read the input file.\n")
    except ValueError as exc:
        parser.exit(2, str(exc) + "\n")
    json.dump(normalized, sys.stdout, indent=2)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
