# Partner Center refresh for CCC

This prototype extends the existing **Cost & Partner → Partner Center Azure
(EA / CSP)** page. It never signs in through a browser, requests permissions,
creates a Partner Center schedule or runs in the main web process.

## Coverage

| View | Source and status |
|---|---|
| Monthly Azure Consumed Revenue (ACR), customer, subscription, service, and available attribution | Partner Center Insights AzureUsage CSV/TSV. Existing CCC charts and Excel use this import. |
| Month-over-month and year-over-year closed-period comparisons matching the company Power BI app | Exact closed-period calendar and Power BI measure definitions must be validated; the export alone doesn't confirm a match. |
| ACR projections, actuals vs targets, cohort, eligibility, strategic pillar, and internal coverage metrics | Not implemented. Confirm each measure is derivable from official exports and has an approved definition and required fields. Never infer company targets from billed usage. |
| Daily billing, Marketplace, metered customer spend | Separate billing or Cost Management source, not monthly attributed ACR. |

## Enablement gates

1. Obtain approval to land the selected partner organization's all-customer report in CCC, and review CCC viewer access and storage permissions before turning on the feed. Do not broaden the current approved audience. Use a staging inbox for the first validation.
2. A Partner Center administrator must approve a full, unfiltered AzureUsage report with equivalent tenant, partner and column scope to the existing manual import. Incomplete exports must not be used: CCC replaces each represented month rather than merging partial exports. Retain ACR_USD, attribution, and duplicate marker for accurate totals. Confirm the actual export shape and Azure Storage host in staging.
3. Configure organization-approved noninteractive token provision. Microsoft documents an application-plus-user prerequisite for the Insights analytics API. This worker consumes a fresh access token via a protected mounted file and does not implement password grant or create/store user credentials. No personal password, browser cookies, API token, or signed URL belongs in GitHub or chat. App-only CSP billing is not an alternative for attributed EA/CSP ACR.
4. Run one job replica, e.g. Azure Container Apps Job on a daily schedule (05:00 UTC is 09:00 UAE). Override the image command with `python /app/partner_insights_sync.py`. Set `CCC_PARTNER_REPORT_ID`, `CCC_PARTNER_DOWNLOAD_HOST` (one exact Azure Blob hostname), `CCC_PARTNER_TOKEN_FILE`, `CCC_PARTNER_PGA_ID` (approved Partner Global Account ID), and `CCC_PARTNER_REPORT_ROOT` to the existing private CCC **reports/partner-azure** directory on the shared volume. Mount the same volume, with write access limited to the worker and existing CCC importer. Keep the feed disabled until these gates are met.
5. Check job failure monitoring. Confirm the new export is queued, CCC's existing inbox watcher imports it, and the totals match a manual export for the same scope and month. The watcher picks up files every six hours while CCC is running. A daily check does not imply new daily ACR. Compare **last check** with **CCC data through**; they are different.

[Partner Center report execution API](https://learn.microsoft.com/en-us/partner-center/insights/insights-programmatic-access-paradigm) ·
[Insights API prerequisites](https://learn.microsoft.com/en-us/partner-center/insights/insights-programmatic-prerequisites) ·
[Microsoft dataset refresh frequency](https://learn.microsoft.com/en-us/partner-center/insights/insights-data-frequency)
