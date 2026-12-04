# Live Modern Workspace onboarding checklist

This is an implementation and acceptance checklist, not a grant of access. The assessor can use the normalized import without any connector. Neither an Azure Portal session nor Azure subscription Reader implies Microsoft 365 tenant access.

## Start with one Microsoft 365 tenant and one collector

1. Record the confirmed tenant ID, permitted workloads, assessment window, customer contacts, retention and export scope. Use representative subsidiaries only when their membership is established and authorized. Do not infer that another subsidiary or tenant is included.
2. Customer Entra administrator reviews a dedicated collector application's intended audience, exact delegated permission, token flow and revoke instructions. For the first live pass, use the Microsoft Graph v1.0 Conditional Access list endpoint with the documented `Policy.Read.All` permission and a supported delegated user's Entra role. Do not reuse the Azure ARM token or ask for write scopes. Confirm tenant binding and scope on the server; never accept a credential from the report-upload form.
3. Read policy state, redacted target/exception counts, target classes, grant controls and authentication strength configuration. Avoid retaining user/group IDs where counts suffice. Normalize without attaching raw policy JSON, tokens or secrets to a report. Verify complete pagination before reporting a complete inventory.
4. Verify the report is clearly labeled configuration only. Proving policy enforcement requires separately authorized, licensed sign-in evidence, where Graph can omit policy application fields if access is insufficient. Counts should not add overlapping groups together or assume exclusions are justified.
5. Exercise pass, partial, unavailable, wrong tenant, revoked consent, missing license, role mismatch and throttled collection cases with synthetic evidence. A timeout or empty response must not be presented as a positive control outcome.
6. After acceptance, scope Intune, Defender, Purview and collaboration endpoints separately. Do not add application/daemon permissions, tenant-wide content scope, or automatic collection from a personal workstation without explicit customer approval and a separately reviewed design. Offer approved exports where a least-privilege API does not exist.

## Offline export option (no connector)

If an authorized Entra administrator already has a Microsoft Graph v1.0 Conditional Access policy export, run the converter on the approved workstation. It takes a JSON object with a `value` array; it does not sign in, obtain a token, follow next links or contact any service. Confirm the source tenant and capture time from the collection record. Keep the raw export in the approved location, never in the repo or in the CCC upload form.

```sh
python tools/normalize_conditional_access.py conditional-access.json \
  --tenant-id 00000000-0000-4000-8000-000000000001 \
  --captured-at 2026-01-01T12:00:00Z > conditional-access-evidence.json
```

The tenant and time in this example are synthetic. Use `--collection-complete` only for an independently verified complete policy list, with all pages collected and combined under `value`. A remaining next link or inconsistent reported count overrides the flag. The converter replaces source policy IDs with local row numbers and keeps only the tenant, time, states, selector counts and grant flags; it omits policy names and object IDs. Unknown or omitted evidence stays unassessed. Review the normalized result before supplying it to the Modern Workspace assessment. The upload still has a 1 MiB request limit. This route proves configuration evidence only, not enforcement, and is not a live Graph integration.

For a first read-only pilot, independently reconcile the directory, timestamp, pagination and enabled/report-only/disabled counts. Treat this as policy configuration inventory. Application targeting reports the selector shape on known enabled policies, not actual applications covered. Identity-selector counts cannot distinguish same-size exclusion sets. Resolve specific targets and overlap only within the approved customer boundary. Report observed policy application separately for an approved sign-in window; if applied-policy details are omitted, mark the evidence unavailable rather than assuming no policy applied.

## Sources

- [Conditional Access policy inventory and delegated roles](https://learn.microsoft.com/en-us/graph/api/conditionalaccessroot-list-policies?view=graph-rest-1.0)
- [Microsoft Graph sign-in logs, licensing and applied policy visibility](https://learn.microsoft.com/en-us/graph/api/signin-list?view=graph-rest-1.0)
- [Intune Graph permissions and prerequisites](https://learn.microsoft.com/en-us/intune/developer/configure-graph-api-access)
- [Microsoft Purview role and permission model](https://learn.microsoft.com/en-us/purview/purview-permissions)
