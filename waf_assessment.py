"""Read-only configuration evidence for Azure WAF and separate firewall controls."""

import re
from urllib.parse import quote


ARM = "https://management.azure.com"
DIAGNOSTICS_SUFFIX = "/providers/Microsoft.Insights/diagnosticSettings?api-version=2021-05-01-preview"
MAX_DIAGNOSTIC_READS = 12
_GUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.I)
_ARM_NAME = re.compile(r"[a-z0-9_.()-]{1,128}", re.I | re.ASCII)

APPGW_POLICY = "microsoft.network/applicationgatewaywebapplicationfirewallpolicies"
FRONT_DOOR_POLICY = "microsoft.network/frontdoorwebapplicationfirewallpolicies"
APPGW = "microsoft.network/applicationgateways"
FRONT_DOOR_CLASSIC = "microsoft.network/frontdoors"
FRONT_DOOR_PROFILE = "microsoft.cdn/profiles"
FRONT_DOOR_ASSOCIATION = "microsoft.cdn/profiles/securitypolicies"
FIREWALL = "microsoft.network/azurefirewalls"
TYPES = (
    APPGW_POLICY, FRONT_DOOR_POLICY, APPGW, FRONT_DOOR_CLASSIC,
    FRONT_DOOR_PROFILE, FRONT_DOOR_ASSOCIATION, FIREWALL,
)

# Restrict which properties are retained. Do not store rule match values, header
# contents, IP addresses, WAF payloads, or the entire ARM resource.
def _query():
    resource_types = ", ".join("'" + kind + "'" for kind in TYPES)
    return (
        f"Resources | where type in~ ({resource_types}) "
        "| where type !~ 'microsoft.cdn/profiles' or sku.name in~ "
        "('Standard_AzureFrontDoor', 'Premium_AzureFrontDoor') "
        "| project id, name, type, subscriptionId, location, "
        "skuName=coalesce(tostring(sku.name), tostring(properties.sku.name)), "
        "skuTier=tostring(properties.sku.tier), "
        "mode=tostring(properties.policySettings.mode), "
        "policyState=coalesce(tostring(properties.policySettings.state), "
        "tostring(properties.policySettings.enabledState)), "
        "legacyMode=tostring(properties.webApplicationFirewallConfiguration.firewallMode), "
        "legacyEnabled=properties.webApplicationFirewallConfiguration.enabled, "
        "bodyInspection=properties.policySettings.requestBodyCheck, "
        "gatewayCount=array_length(properties.applicationGateways), "
        "listenerCount=array_length(properties.httpListeners), "
        "pathRuleCount=array_length(properties.pathBasedRules), "
        "classicEndpointCount=array_length(properties.frontendEndpointLinks), "
        "securityPolicyCount=array_length(properties.securityPolicyLinks), "
        "managedRuleSetCount=array_length(properties.managedRules.managedRuleSets), "
        "customRuleCount=coalesce(array_length(properties.customRules.rules), "
        "array_length(properties.customRules)), "
        "policyExclusionCount=array_length(properties.managedRules.exclusions), "
        "hasPolicyReference=isnotempty(coalesce(tostring(properties.firewallPolicy.id), "
        "tostring(properties.parameters.wafPolicy.id)))"
    )


QUERY = _query()
BASELINE_GAPS = (
    "Log Analytics ingestion, observed traffic and diagnostic destination health are not assessed.",
    "Per-domain, listener and path coverage, origin restrictions and routing through Azure Firewall are not verified.",
    "Managed rule versions, rule overrides and scoped exclusions need further evidence.",
    "Resource Graph visibility depends on the selected subscriptions and caller permissions. No visible record is not proof that no resource exists.",
    "Application Gateway for Containers is not assessed in this run.",
)


def _classified_policy(record):
    mode = str(record.get("mode") or "").casefold()
    state = str(record.get("policyState") or "").casefold()
    if state == "disabled":
        return "gap_found", "Policy is disabled in the captured configuration."
    if mode == "detection":
        return "review", "Detection mode logs matches but does not block. Confirm the intended tuning phase."
    if mode == "prevention" and state == "enabled":
        return "configured", "Enabled in Prevention mode. Effective traffic coverage is not verified."
    return "not_assessed", "Policy enabled state or mode is missing from the visible configuration."


def _count(record, key):
    value = record.get(key)
    return value if type(value) is int and value >= 0 else None


def summarize(records, subscriptions):
    """Normalize only selected-scope resources. Missing evidence is never a pass."""
    allowed = set(subscriptions)
    rows = []
    gaps = list(BASELINE_GAPS)
    skipped = False
    for record in records:
        kind = str(record.get("type") or "").lower()
        ident = str(record.get("id") or "")
        segments = ident.lower().split("/")
        sub = str(record.get("subscriptionId") or "").lower()
        if (kind not in TYPES or len(segments) < 9 or segments[0] or segments[1] != "subscriptions"
                or segments[2] != sub or sub not in allowed or segments[3] != "resourcegroups"
                or segments[5] != "providers" or len(segments) % 2 != 1
                or "/".join([segments[6], *segments[7::2]]) != kind):
            skipped = True
            continue
        if kind == FRONT_DOOR_PROFILE and str(record.get("skuName") or "").casefold() not in (
                "standard_azurefrontdoor", "premium_azurefrontdoor"):
            continue
        row = {key: record.get(key) for key in ("id", "name", "location")}
        row.update(subscriptionId=sub, resourceType=kind, sku=record.get("skuName") or record.get("skuTier") or None)
        if kind in (APPGW_POLICY, FRONT_DOOR_POLICY):
            row["control"] = "Application Gateway WAF policy" if kind == APPGW_POLICY else "Front Door WAF policy"
            row["mode"] = record.get("mode") or None
            row["policyState"] = record.get("policyState") or None
            row["requestBodyInspection"] = record.get("bodyInspection")
            row["managedRuleSetCount"] = _count(record, "managedRuleSetCount")
            row["customRuleCount"] = _count(record, "customRuleCount")
            row["policyLevelExclusionCount"] = _count(record, "policyExclusionCount")
            links = {name: count for name in (
                "gatewayCount", "listenerCount", "pathRuleCount", "classicEndpointCount", "securityPolicyCount",
            ) if (count := _count(record, name)) is not None}
            row["visiblePolicyLinks"] = links
            row["associationStatus"] = "references_visible" if any(links.values()) else "not_assessed"
            row["assessmentStatus"], row["evidenceNote"] = _classified_policy(record)
        elif kind == FIREWALL:
            row.update(control="Azure Firewall", assessmentStatus="inventory_only",
                       evidenceNote="Separate network firewall; its presence does not establish WAF coverage or traffic routing.")
        else:
            names = {APPGW: "Application Gateway", FRONT_DOOR_PROFILE: "Front Door profile",
                     FRONT_DOOR_CLASSIC: "Front Door Classic", FRONT_DOOR_ASSOCIATION: "Front Door security policy"}
            row.update(control=names[kind], assessmentStatus="not_assessed",
                       evidenceNote="Resource visible. Effective domain, listener or path protection was not verified.")
            if record.get("hasPolicyReference") is True:
                row["associationStatus"] = "reference_visible"
            if kind == APPGW and type(record.get("legacyEnabled")) is bool:
                row["legacyWafEnabled"] = record["legacyEnabled"]
                row["legacyWafMode"] = record.get("legacyMode") or None
        rows.append(row)
    if skipped:
        gaps.append("One or more malformed or out-of-scope inventory rows were excluded.")
    if not rows:
        gaps.insert(0, "No in-scope WAF or Azure Firewall resources were visible to this query.")
    findings = [
        {"title": f"{row['control']}: {row['name']}", "evidence": row}
        for row in rows if row["assessmentStatus"] in ("gap_found", "review")
    ]
    return rows, findings, gaps


# Official Azure Monitor supported-log category names for these resource types.
# Firewall app/network records are separate from WAF; aggregate and extra
# categories do not replace application and network rule logs.
_LOG_FAMILIES = {
    APPGW: {"waf": ("ApplicationGatewayFirewallLog",)},
    FRONT_DOOR_CLASSIC: {"waf": ("FrontdoorWebApplicationFirewallLog",)},
    FRONT_DOOR_PROFILE: {"waf": ("FrontDoorWebApplicationFirewallLog",)},
    FIREWALL: {
        "applicationRules": ("AZFWApplicationRule", "AzureFirewallApplicationRule"),
        "networkRules": ("AZFWNetworkRule", "AzureFirewallNetworkRule"),
    },
}
_DESTINATIONS = {
    "workspaceId": "Log Analytics",
    "storageAccountId": "Storage account",
    "eventHubAuthorizationRuleId": "Event Hubs",
    "serviceBusRuleId": "Service Bus",
    "marketplacePartnerId": "Partner integration",
}


def _diagnostic_url(row, allowed):
    """Revalidate scope and type before constructing a provider GET; never follow a nextLink."""
    parts = row["id"].split("/")
    if (len(parts) != 9 or parts[0]
            or [parts[i].lower() for i in (1, 3, 5)] != ["subscriptions", "resourcegroups", "providers"]
            or not _GUID.fullmatch(parts[2]) or parts[2].lower() not in allowed
            or parts[2].lower() != row["subscriptionId"]
            or "/".join(parts[6:8]).lower() != row["resourceType"]
            or any(not _ARM_NAME.fullmatch(parts[i]) or parts[i] in (".", "..") for i in (4, 8))):
        return None
    return ARM + "/".join(quote(part, safe="") for part in parts) + DIAGNOSTICS_SUFFIX


def _diagnostic_evidence(result, families):
    if (not isinstance(result, dict) or result.get("nextLink")
            or not isinstance(result.get("value"), list)):
        return {"status": "unavailable", "reason": "Unexpected settings response; coverage could not be confirmed."}

    enabled_types = {family: set() for family in families}
    destinations = {family: set() for family in families}
    explicit_off, unresolved_groups, undelivered = set(), False, set()
    for setting in result["value"]:
        props = setting.get("properties") if isinstance(setting, dict) else None
        if not isinstance(props, dict) or not isinstance(props.get("logs", []), list):
            return {"status": "unavailable", "reason": "Unexpected settings format; coverage could not be confirmed."}
        target_types = {label for key, label in _DESTINATIONS.items()
                        if isinstance(props.get(key), str) and props[key].strip()}
        for entry in props.get("logs", []):
            if not isinstance(entry, dict) or type(entry.get("enabled")) is not bool:
                return {"status": "unavailable", "reason": "Unexpected log configuration; coverage could not be confirmed."}
            category = str(entry.get("category") or "").casefold()
            group = str(entry.get("categoryGroup") or "").casefold()
            if entry["enabled"] and group and group != "alllogs":
                unresolved_groups = True
            for family, names in families.items():
                named = [name for name in names if category == name.casefold()]
                if not named and group != "alllogs":
                    continue
                if entry["enabled"] and target_types:
                    enabled_types[family].update(named or ["allLogs"])
                    destinations[family].update(target_types)
                elif entry["enabled"]:
                    undelivered.add(family)
                elif named:
                    explicit_off.add(family)
    evidence = {}
    for family in families:
        if enabled_types[family]:
            status = "configured"
        elif unresolved_groups:
            status = "not_assessed"
        elif family in undelivered:
            status = "missing_destination"
        elif family in explicit_off:
            status = "disabled"
        else:
            status = "not_configured"
        evidence[family] = {
            "status": status,
            "enabledCategories": sorted(enabled_types[family]),
            "destinationTypes": sorted(destinations[family]),
        }
    states = {family["status"] for family in evidence.values()}
    if len(states) == 1:
        status = next(iter(states))
    elif "configured" in states:
        status = "partially_configured"
    elif "not_assessed" in states:
        status = "not_assessed"
    else:
        status = "not_configured"
    return {"status": status, "logFamilies": evidence}


def collect_diagnostics(rows, selected, call):
    """Collect a bounded configuration snapshot; no write, traffic, or workspace calls."""
    settings = {"source": "Azure Monitor diagnostic settings", "status": "not_assessed",
                "total": 0, "checked": 0, "unavailable": 0, "notAssessed": 0}
    findings, gaps = [], []
    allowed = set(selected["subscriptions"])
    candidates = sorted((r for r in rows if r["resourceType"] in _LOG_FAMILIES),
                        key=lambda r: r["id"].casefold())
    prior, requests, stop = {}, 0, None
    for row in candidates:
        ident = row["id"].casefold()
        if ident in prior:
            row["diagnosticSettings"] = prior[ident]
            continue
        settings["total"] += 1
        kind = row["resourceType"]
        url = _diagnostic_url(row, allowed)
        if kind == APPGW and str(row.get("sku") or "").casefold() in (
                "standard_small", "standard_medium", "standard_large", "standard_v2", "basic"):
            outcome = {"status": "not_applicable", "reason": "Visible gateway SKU does not include WAF."}
        elif not url:
            outcome = {"status": "not_assessed", "reason": "Resource ID could not be safely verified."}
        elif stop:
            outcome = {"status": "not_assessed", "reason": stop}
        elif requests >= MAX_DIAGNOSTIC_READS:
            outcome = {"status": "not_assessed", "reason": "Per-run diagnostic read limit reached."}
        else:
            requests += 1
            try:
                outcome = _diagnostic_evidence(call("GET", url, None, selected["tenant"]), _LOG_FAMILIES[kind])
            except ValueError as error:
                code = re.search(r"\bHTTP (401|403|404|429|5[0-9][0-9])\b", str(error))
                code = code.group(1) if code else None
                note = {
                    "401": "Azure authentication expired or the tenant was unavailable.",
                    "403": "Access to Microsoft.Insights/diagnosticSettings/read was denied.",
                    "404": "Resource or diagnostic settings provider was not found.",
                    "429": "Azure throttled the diagnostic settings read.",
                }.get(code, "Azure did not return diagnostic settings.")
                outcome = {"status": "unavailable", "reason": note}
                if code in ("401", "429"):
                    stop = note + " Further diagnostic reads were skipped."
        row["diagnosticSettings"] = prior[ident] = outcome
        state = outcome["status"]
        if state == "unavailable":
            settings["unavailable"] += 1
        elif state in ("not_assessed", "not_applicable"):
            if state == "not_assessed":
                settings["notAssessed"] += 1
        else:
            settings["checked"] += 1
            if state != "configured":
                findings.append({"title": f"{row['control']} diagnostics: {row['name']}", "evidence": outcome})
    checked, failed, skipped = settings["checked"], settings["unavailable"], settings["notAssessed"]
    if checked:
        settings["status"] = "partial" if failed or skipped else "available"
    elif failed:
        settings["status"] = "unavailable"
    if failed or skipped:
        gaps.append(f"Diagnostic settings: {failed} resource reads unavailable and {skipped} not assessed. See the resource evidence.")
    return settings, findings, gaps
