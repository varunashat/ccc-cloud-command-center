# Daily actual cost pilot

Cost Growth now has an opt-in daily spend panel for **one explicitly approved Azure
billing scope**. It uses read-only Azure Cost Management and owner-only CCC access.
It does not create an export, write to another directory, request roles, add customer
profiles, or connect to Partner Center. The pilot is separate from the existing
monthly Seven Seas portfolio, and must never be labeled as portfolio spend or ACR.

1. Confirm the source tenant and billing scope, authority to process that scope's
   cost in the existing private CCC state, and that the CCC account can already read
   costs there. Set the same `CCC_DAILY_SPEND_OWNER`, `CCC_DAILY_SPEND_TENANT` and
   `CCC_DAILY_SPEND_SUBSCRIPTION` on the approved CCC web app and job. Without all
   settings configured the feature is disabled. For the Seven Seas pilot, use
   `CCC_DAILY_SPEND_EA` (format `pcn.<partner account>:<enrollment number>`)
   instead of the subscription setting. Only select the approved UAE enrollment;
   each run checks its membership in the configured partner account and checks
   Azure's enrollment country. Do not use any account merely because it is visible.
   Indirect EA does not support native cross-tenant SAS exports. Do not send raw
   invoices, usage files, or credentials to the other tenant.
2. Use CCC's existing ARM sign-in and protected state. No personal browser session,
   password or token is copied to a new service. Separately review the deployment
   boundary for any job that needs the same state and approved secret references.
   The job stops if existing silent sign-in is unavailable; it cannot bypass MFA
   or Conditional Access. Only the configured allowed user can retrieve the totals.
3. After deployment review, run one replica of an Azure Container Apps scheduled
   job in the existing approved hosting boundary, at `0 5 * * *` (09:00 UAE).
   Its command is `python /app/cost_daily.py`; use the same protected CCC state
   volume and existing allowed-user and app-secret configuration. Do not run it
   in the web container's request/background loop: it must run while the app is idle.
4. Verify the first run against Azure Cost Analysis for the exact billing scope and
   date range. The report uses a rolling 31-day UTC window ending yesterday and
   retains separate billing currencies. Missing dates are not converted to zero.
   Azure can post late charges; recent dates can change. Job output logs only
   generic statuses. A transient failure retains the previous snapshot; denied
   access or a billing scope mismatch removes it from the view.
5. To disable, unschedule the job and unset the pilot settings. No Azure billing
   export or customer resource is created by the reader.

[Microsoft Cost Management Query](https://learn.microsoft.com/en-us/rest/api/cost-management/query/usage) ·
[Azure Container Apps Jobs](https://learn.microsoft.com/en-us/azure/container-apps/jobs)
