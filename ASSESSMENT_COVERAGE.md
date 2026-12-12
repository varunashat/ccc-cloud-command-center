# Assessment coverage

This matrix tracks evidence collected by the application, not certification or verified control effectiveness. “Implemented” below means the behavior is covered by synthetic regression tests; live tenant acceptance remains separate. Azure Resource Graph visibility is scoped to the selected subscriptions and current access. Missing, partial or inaccessible evidence never counts as a pass.

| Assessment | Control or evidence | Batch 1 status | Next step or limitation |
| --- | --- | --- | --- |
| Modern Workspace | Conditional Access states, MFA/authentication strength grant controls and identity selector/exclusion counts | Implemented for normalized evidence | Add consented Graph collection and separately authorized sign-in evidence. Selector references are not unique users, and configuration does not prove enforcement. |
| Modern Workspace | Intune compliance and configuration policy inventory | Implemented for normalized evidence | Validate workload roles, assignments, device status and licensing; configuration inventory is not device compliance. |
| Modern Workspace | Defender for Endpoint onboarding states | Implemented for normalized evidence | Add supported read-only API collection and reconcile with in-scope inventory before calculating coverage. |
| Modern Workspace | PIM, privileged roles, guest and application access | Not assessed | Review least-privilege Graph permissions, eligible/active assignments and workload visibility. |
| Modern Workspace | Purview sensitivity labels, classification usage, DLP and audit | Not assessed | Verify workload roles, licensing, evidence retention and supported exports. Do not collect document contents. |
| Modern Workspace | Microsoft 365 licensing and usage | Not assessed | Compare licensed capabilities, assignment and observed usage; separate missing data from no activity. |
| Azure infrastructure | Azure Backup: Recovery Services vaults, Backup vaults, protected items and backup instances | Implemented in the Azure Infrastructure assessment using Azure Resource Graph | Counts are scoped to visible records. Validate workload mapping, job health, restore evidence, RPO/RTO and Azure Site Recovery separately. |
| Azure security | Storage accounts: HTTPS-only, minimum TLS, anonymous blob eligibility, Shared Key, public network and firewall defaults | Implemented in the Azure Security assessment from projected Resource Graph fields | No data-plane testing; anonymous eligibility does not prove a container is public. Missing fields are not reported, never assumed. |
| Azure security | Key Vault: purge protection, soft delete and retention, data-plane authorization mode, public network and firewall defaults | Implemented in the Azure Security assessment from projected Resource Graph fields | Secret/key contents, expiry, role assignments, effective reachability and restore behavior are not assessed. |
| Azure security | Azure SQL Database logical server: public network access, minimum TLS, and outbound restriction | Implemented from explicitly projected Resource Graph fields | SQL Managed Instance, actual reachability, firewall rules, authentication, auditing, database encryption, and observed traffic are not assessed. Unreported fields are not assumed. |
| Azure security | Azure Container Registry: built-in admin account, anonymous pull, public network access and firewall default | Implemented from explicitly projected Resource Graph fields | Unreported fields may vary by SKU and are not assumed. Does not collect credentials, inspect images, or establish actual access. |
| Azure security | App Service and Function Apps: HTTPS-only, public network access, minimum TLS, and client certificate flag | Implemented from explicitly projected Resource Graph fields | Top-level sites only. Missing values are not assumed; client certificate flag is inventory, not an enforcement verdict. Deployment slots, SCM, actual reachability, and app authentication are not assessed. |
| Azure security | Azure Cosmos DB database accounts: local authentication flag, minimum TLS, and public network access | Implemented from explicitly projected Resource Graph fields | ARM database account settings only. API-specific defaults are not inferred. vCore resources, firewall and perimeter rules, effective reachability, keys, and data-plane access are not assessed. |
| Azure security | Azure Database for PostgreSQL Flexible Server: public access, Microsoft Entra and password authentication, geo-redundant backup | Implemented from explicitly projected [ARM fields](https://learn.microsoft.com/en-us/azure/templates/microsoft.dbforpostgresql/2024-08-01/flexibleservers) through Resource Graph | Configuration only. Missing values (including public access on VNet-integrated servers) are not defaults or passes. Backup flag is inventory only; firewall rules, TLS settings, sign-in evidence, and actual restoration were not assessed. |
| Azure security | Azure Database for MySQL Flexible Server: public network access, high availability mode, backup retention | Implemented from explicitly projected [ARM fields](https://learn.microsoft.com/en-us/azure/templates/microsoft.dbformysql/2024-12-30/flexibleservers) through Resource Graph | Flexible Server only. Retention and HA are inventory, not restore or failover verdicts. Firewall rules, effective reachability, backups and regional recovery were not tested. |
| Azure security | Azure Service Bus namespaces: public access, minimum TLS, and local SAS authentication flag | Implemented from explicitly projected [ARM fields](https://learn.microsoft.com/en-us/azure/templates/microsoft.servicebus/2024-01-01/namespaces) through Resource Graph | Namespace configuration only. Missing values are not inferred; perimeter settings need review. No SAS keys, queue or topic access, actual TLS, or private reachability was inspected. |
| Azure access | Subscription RBAC assignments and role names | Implemented in Assessment Hub → Subscription Access using Azure Resource Manager | Direct and visible inherited assignments; directory object IDs (not names), no nested group expansion, resource-level/PIM/deny/effective-access assessment. |
| Azure WAF | Front Door and Application Gateway policy inventory, observed state/mode and association evidence | Implemented in independent, read-only Azure Resource Graph workflow | Confirm effective per-route, per-domain, per-listener or per-path policy. Association evidence alone is not proof of request inspection. |
| Azure WAF | Subscription Access appendix | Implemented for new WAF runs with the same authorized scope, separate evidence status, and a dedicated CSV; combined JSON also includes the appendix. | Object IDs and role/scope metadata, not effective access; earlier saved runs require a rerun. Appendix rows are not sent to assessment chat. |
| Azure WAF | Azure Firewall inventory, distinct from WAF | Implemented as separate inventory evidence in WAF report | Validate topology and route evidence before making a traffic-path claim. |
| Azure WAF | Azure Monitor diagnostic settings and configured destinations | Implemented for supported resources, with a per-run read limit | Configuration is distinct from ingestion. Verify actual logs, retention and destination health separately if scoped workspace access exists. |
| Azure WAF | Managed rule versions, override rationale, custom rules, exclusions and public ingress coverage | Partially assessed; verify effective configuration | Inventory evidence is not effective enforcement. Extend policy evidence and assess documented exceptions without active probing. |
| Azure WAF | Application Gateway for Containers, where in scope | Not assessed | Identify supported inventory and policy sources, and report unsupported visibility clearly. |

**Hosted user flows:** Assessment Hub → Azure WAF uses the existing authorized job and export flow. Assessment Hub → Modern Workspace accepts a bounded, normalized, pseudonymized JSON evidence file (or a clearly labeled synthetic example). The Modern Workspace upload route does not forward evidence to an AI service, query a tenant, or persist the input or output.

Microsoft references: [Zero Trust assessment overview](https://learn.microsoft.com/en-us/security/zero-trust/assessment/overview), [Entra role limitations](https://learn.microsoft.com/en-us/entra/identity/role-based-access-control/permissions-reference#global-reader), [Azure WAF security guidance](https://learn.microsoft.com/en-us/azure/web-application-firewall/secure-web-application-firewall), [Front Door WAF logging](https://learn.microsoft.com/en-us/azure/web-application-firewall/afds/waf-front-door-monitor).

The deployed WAF report already includes overlapping Storage and Key Vault properties. These review-branch checks add that evidence to the separate Azure Security assessment and explicitly mark unreported fields.

Next Azure step: validate configuration against one authorized test subscription, then verify log ingestion separately. Modern Workspace is paused.

The [Modern Workspace security control catalog](MODERN_WORKSPACE_SECURITY_CATALOG.md) is the detailed implementation and evidence baseline for the Microsoft 365 side of future batches.

[Azure Backup Resource Graph inventory and permissions](https://learn.microsoft.com/en-us/azure/backup/query-backups-using-azure-resource-graph).

[Azure RBAC assignment listing and required permissions](https://learn.microsoft.com/en-us/rest/api/authorization/role-assignments/list-for-subscription).

[Azure Storage account properties](https://learn.microsoft.com/en-us/azure/templates/microsoft.storage/storageaccounts) · [Azure Key Vault properties](https://learn.microsoft.com/en-us/azure/templates/microsoft.keyvault/2026-05-15/vaults).

[Azure SQL logical server property reference](https://learn.microsoft.com/en-us/azure/templates/microsoft.sql/2025-01-01/servers).

[Azure Container Registry property reference](https://learn.microsoft.com/en-us/azure/templates/microsoft.containerregistry/2025-11-01/registries).

[App Service site configuration reference](https://learn.microsoft.com/en-us/azure/templates/microsoft.web/2025-03-01/sites).
