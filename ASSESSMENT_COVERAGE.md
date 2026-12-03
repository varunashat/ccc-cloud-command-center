# Assessment coverage

This matrix tracks evidence collected by the application, not certification or verified control effectiveness. “Implemented” below means the behavior is covered by synthetic regression tests; live tenant acceptance remains separate. Azure Resource Graph visibility is scoped to the selected subscriptions and current access. Missing, partial or inaccessible evidence never counts as a pass.

| Assessment | Control or evidence | Batch 1 status | Next step or limitation |
| --- | --- | --- | --- |
| Modern Workspace | Conditional Access enabled, disabled and report-only policy states | Implemented for normalized evidence | Add consented Graph collection, policy assignments, exclusions and sign-in evidence. A configured policy does not prove MFA enforcement. |
| Modern Workspace | Intune compliance and configuration policy inventory | Implemented for normalized evidence | Validate workload roles, assignments, device status and licensing; configuration inventory is not device compliance. |
| Modern Workspace | Defender for Endpoint onboarding states | Implemented for normalized evidence | Add supported read-only API collection and reconcile with in-scope inventory before calculating coverage. |
| Modern Workspace | PIM, privileged roles, guest and application access | Not assessed | Review least-privilege Graph permissions, eligible/active assignments and workload visibility. |
| Modern Workspace | Purview sensitivity labels, classification usage, DLP and audit | Not assessed | Verify workload roles, licensing, evidence retention and supported exports. Do not collect document contents. |
| Modern Workspace | Microsoft 365 licensing and usage | Not assessed | Compare licensed capabilities, assignment and observed usage; separate missing data from no activity. |
| Azure WAF | Front Door and Application Gateway policy inventory, observed state/mode and association evidence | Implemented in independent, read-only Azure Resource Graph workflow | Confirm effective per-route, per-domain, per-listener or per-path policy. Association evidence alone is not proof of request inspection. |
| Azure WAF | Azure Firewall inventory, distinct from WAF | Implemented as separate inventory evidence in WAF report | Validate topology and route evidence before making a traffic-path claim. |
| Azure WAF | Diagnostics, log ingestion and retention | Not assessed | Verify Azure Monitor diagnostic settings, then independently verify actual ingestion if workspace read access exists. |
| Azure WAF | Managed rule versions, override rationale, custom rules, exclusions and public ingress coverage | Partially assessed; verify effective configuration | Inventory evidence is not effective enforcement. Extend policy evidence and assess documented exceptions without active probing. |
| Azure WAF | Application Gateway for Containers, where in scope | Not assessed | Identify supported inventory and policy sources, and report unsupported visibility clearly. |

**Hosted user flows:** Assessment Hub → Azure WAF uses the existing authorized job and export flow. Assessment Hub → Modern Workspace accepts a bounded, normalized, pseudonymized JSON evidence file (or a clearly labeled synthetic example). The Modern Workspace upload route does not forward evidence to an AI service, query a tenant, or persist the input or output.

Microsoft references: [Zero Trust assessment overview](https://learn.microsoft.com/en-us/security/zero-trust/assessment/overview), [Entra role limitations](https://learn.microsoft.com/en-us/entra/identity/role-based-access-control/permissions-reference#global-reader), [Azure WAF security guidance](https://learn.microsoft.com/en-us/azure/web-application-firewall/secure-web-application-firewall), [Front Door WAF logging](https://learn.microsoft.com/en-us/azure/web-application-firewall/afds/waf-front-door-monitor).

Next batch: confirm live WAF inventory with a scoped Azure session, then add diagnostic configuration evidence separately from ingestion evidence. For Modern Workspace, start a permission and licensing feasibility pass for read-only Conditional Access collection before adding unattended collection.

The [Modern Workspace security control catalog](MODERN_WORKSPACE_SECURITY_CATALOG.md) is the detailed implementation and evidence baseline for the Microsoft 365 side of future batches.
