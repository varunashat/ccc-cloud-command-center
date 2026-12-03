"""Read-only configuration evidence for Azure WAF and separate firewall controls."""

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
    "Diagnostics, Log Analytics ingestion and observed traffic are not assessed in this configuration run.",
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
        if (kind not in TYPES or len(segments) < 9 or segments[1] != "subscriptions"
                or segments[2] != sub or sub not in allowed or segments[5] != "providers"
                or "/".join([segments[6], *segments[7::2]]) != kind):
            skipped = True
            continue
        if kind == FRONT_DOOR_PROFILE and str(record.get("skuName") or "").casefold() not in (
                "standard_azurefrontdoor", "premium_azurefrontdoor"):
            continue
        row = {key: record.get(key) for key in ("id", "name", "location")}
        row.update(subscriptionId=sub, sku=record.get("skuName") or record.get("skuTier") or None)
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
