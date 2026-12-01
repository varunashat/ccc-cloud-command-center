"""Microsoft 365 assessment: domains, control catalogue and the permission / feasibility matrix.
Every control states how it is collected, the least-privileged Graph scopes and Entra roles, whether admin consent and a licence are needed, the data period, the limits and
the fallback. 'verified' says whether the scope names were confirmed against the current Microsoft Learn page on VERIFIED_ON; the rest must be re-checked before relying on them.
status: 'implemented' (a real collector and rule exist), 'partial' (some of it is collected), 'planned' (not collected in this release: reported as NOT ASSESSED, never as a pass)."""
VERIFIED_ON = '2026-11-30'
LEARN = 'https://learn.microsoft.com/en-us/graph/api/'
ZT = 'https://learn.microsoft.com/en-us/security/zero-trust/assessment/overview'
SS = 'https://learn.microsoft.com/en-us/defender-xdr/microsoft-secure-score'
MDO = 'https://learn.microsoft.com/en-us/defender-office-365/configuration-analyzer-for-security-policies'

DOMAINS = {
    'A': 'Organisation', 'B': 'Identity', 'C': 'Conditional Access', 'D': 'Privileges and lifecycle', 'E': 'Enterprise applications and effective access',
    'F': 'Workload identities', 'G': 'Devices', 'H': 'Email', 'I': 'Collaboration and data', 'J': 'Hybrid identity', 'K': 'Power Platform and AI',
    'L': 'Observability and SecOps', 'M': 'Resilience', 'N': 'Licensing and adoption', 'O': 'Practical validation',
    'P': 'Copilot and Cowork', 'Q': 'Data security and Purview', 'R': 'Governance and policy'}

# Graph endpoints used by collectors, with their documented least-privileged scopes. verified=True means checked on the Learn page named in `doc`.
ENDPOINTS = {
    'org': dict(path='/v1.0/organization', scopes=['Organization.Read.All'], roles=['Directory Readers', 'Global Reader'], consent=True, licence='None', verified=False, doc=LEARN + 'organization-list'),
    'domains': dict(path='/v1.0/domains', scopes=['Domain.Read.All'], roles=['Directory Readers', 'Global Reader'], consent=True, licence='None', verified=False, doc=LEARN + 'domain-list'),
    'users': dict(path='/v1.0/users?$select=...,signInActivity', scopes=['User.Read.All', 'AuditLog.Read.All'], roles=['Global Reader', 'Reports Reader'], consent=True,
                  licence='Entra ID P1 or P2 for signInActivity', verified=True, doc=LEARN + 'user-list'),
    'mfa': dict(path='/v1.0/reports/authenticationMethods/userRegistrationDetails', scopes=['AuditLog.Read.All'], roles=['Reports Reader', 'Security Reader', 'Security Administrator', 'Global Reader'],
                consent=True, licence='None stated', verified=True, doc=LEARN + 'authenticationmethodsroot-list-userregistrationdetails'),
    'ca': dict(path='/v1.0/identity/conditionalAccess/policies', scopes=['Policy.Read.All'], roles=['Security Reader', 'Global Reader', 'Conditional Access Administrator', 'Security Administrator'],
               consent=True, licence='Entra ID P1 to use Conditional Access; API itself states none', verified=True, doc=LEARN + 'conditionalaccessroot-list-policies'),
    'authz': dict(path='/v1.0/policies/authorizationPolicy', scopes=['Policy.Read.All'], roles=['Security Reader', 'Global Reader'], consent=True, licence='None', verified=False, doc=LEARN + 'authorizationpolicy-get'),
    'secdef': dict(path='/v1.0/policies/identitySecurityDefaultsEnforcementPolicy', scopes=['Policy.Read.All'], roles=['Security Reader', 'Global Reader'], consent=True, licence='None', verified=False, doc=LEARN + 'identitysecuritydefaultsenforcementpolicy-get'),
    'role_assign': dict(path='/v1.0/roleManagement/directory/roleAssignments', scopes=['RoleManagement.Read.Directory'], roles=['Directory Readers', 'Global Reader', 'Privileged Role Administrator'],
                        consent=True, licence='None stated', verified=True, doc=LEARN + 'rbacapplication-list-roleassignments'),
    'role_elig': dict(path='/v1.0/roleManagement/directory/roleEligibilityScheduleInstances', scopes=['RoleEligibilitySchedule.Read.Directory'], roles=['Global Reader', 'Security Reader', 'Security Operator', 'Security Administrator', 'Privileged Role Administrator'],
                      consent=True, licence='Entra ID P2 (PIM); not stated on the API page', verified=True, doc=LEARN + 'rbacapplication-list-roleeligibilityscheduleinstances'),
    'access_reviews': dict(path='/v1.0/identityGovernance/accessReviews/definitions', scopes=['AccessReview.Read.All'], roles=['Global Reader', 'Security Reader', 'Identity Governance Administrator'],
                           consent=True, licence='Entra ID Governance or P2 for access reviews (not stated on the API page)', verified=True, doc=LEARN + 'accessreviewset-list-definitions'),
    'apps': dict(path='/v1.0/applications?$expand=owners', scopes=['Application.Read.All'], roles=['Global Reader', 'Directory Readers', 'Application Administrator'], consent=True, licence='None', verified=True, doc=LEARN + 'application-list'),
    'grants': dict(path='/v1.0/oauth2PermissionGrants', scopes=['Directory.Read.All'], roles=['Global Reader', 'Directory Readers', 'Cloud Application Administrator', 'Application Administrator'],
                   consent=True, licence='None', verified=True, doc=LEARN + 'serviceprincipal-list-oauth2permissiongrants'),
    'devices': dict(path='/v1.0/deviceManagement/managedDevices', scopes=['DeviceManagementManagedDevices.Read.All'], roles=['Intune Administrator (read)', 'Global Reader'], consent=True, licence='Intune', verified=True, doc=LEARN + 'intune-devices-manageddevice-list'),
    'compliance': dict(path='/v1.0/deviceManagement/deviceCompliancePolicies', scopes=['DeviceManagementConfiguration.Read.All'], roles=['Intune Administrator (read)', 'Global Reader'], consent=True, licence='Intune', verified=True, doc=LEARN + 'intune-deviceconfig-devicecompliancepolicy-list'),
    'skus': dict(path='/v1.0/subscribedSkus', scopes=['LicenseAssignment.Read.All'], roles=['Global Reader', 'Directory Readers'], consent=True, licence='None', verified=True, doc=LEARN + 'subscribedsku-list'),
    'securescore': dict(path='/v1.0/security/secureScores?$top=1', scopes=['SecurityEvents.Read.All'], roles=['Security Reader', 'Global Reader'], consent=True, licence='None', verified=True, doc=LEARN + 'security-list-securescores'),
    'audit': dict(path='/v1.0/auditLogs/directoryAudits?$top=1', scopes=['AuditLog.Read.All'], roles=['Reports Reader', 'Security Reader', 'Security Administrator'], consent=True, licence='None stated', verified=True, doc=LEARN + 'directoryaudit-list'),
    'signins': dict(path='/v1.0/auditLogs/signIns?$top=1', scopes=['AuditLog.Read.All'], roles=['Reports Reader', 'Security Reader', 'Security Administrator'], consent=True, licence='Entra ID P1 or P2 for sign-in logs', verified=False, doc=LEARN + 'signin-list'),
    'groups_inv': dict(path='/v1.0/groups?$filter=groupTypes/any(c:c eq \'Unified\')&$expand=owners', scopes=['Group.Read.All'], roles=['Global Reader', 'Directory Readers'], consent=True, licence='None', verified=True, doc=LEARN + 'group-list'),
    'spo': dict(path='/v1.0/admin/sharepoint/settings', scopes=['SharePointTenantSettings.Read.All'], roles=['SharePoint Administrator', 'Global Reader'], consent=True, licence='SharePoint Online',
                verified=False, doc=LEARN + 'sharepointsettings-get'),
    'alerts': dict(path='/v1.0/security/alerts_v2?$top=100', scopes=['SecurityAlert.Read.All'], roles=['Security Reader', 'Security Administrator', 'Global Reader'], consent=True, licence='Defender XDR or Defender for Office 365 / Endpoint / Identity / Cloud Apps for alerts to exist',
                   verified=True, doc=LEARN + 'security-list-alerts_v2'),
    'groups': dict(path='/v1.0/groups/{id}/transitiveMembers', scopes=['GroupMember.Read.All'], roles=['Directory Readers', 'Global Reader'], consent=True, licence='None', verified=True, doc=LEARN + 'group-list-transitivemembers'),
    'ss_profiles': dict(path='/v1.0/security/secureScoreControlProfiles', scopes=['SecurityEvents.Read.All'], roles=['Security Reader', 'Global Reader (the API page lists no Entra role; permission only)'], consent=True, licence='None', verified=True, doc=LEARN + 'security-list-securescorecontrolprofiles'),
    'incidents': dict(path='/v1.0/security/incidents', scopes=['SecurityIncident.Read.All'], roles=['Security Reader', 'Global Reader'], consent=True, licence='Defender XDR workloads for incidents to exist', verified=False, doc=LEARN + 'security-list-incidents'),
    'mdi': dict(path='/v1.0/security/identities/sensors', scopes=['SecurityIdentitiesSensors.Read.All'], roles=['Security Reader (assumed; the API page lists no Entra role)'], consent=True, licence='Defender for Identity', verified=True, doc=LEARN + 'security-identitycontainer-list-sensors'),
    'ent_pkgs': dict(path='/v1.0/identityGovernance/entitlementManagement/accessPackages', scopes=['EntitlementManagement.Read.All'], roles=['Security Reader', 'Global Reader', 'Catalog reader'], consent=True, licence='Entra ID Governance (not stated on the API page)', verified=True, doc=LEARN + 'entitlementmanagement-list-accesspackages'),
    'lifecycle': dict(path='/v1.0/identityGovernance/lifecycleWorkflows/workflows', scopes=['LifecycleWorkflows-Workflow.ReadBasic.All'], roles=['Global Reader', 'Lifecycle Workflows Administrator'], consent=True, licence='Entra ID Governance', verified=True, doc=LEARN + 'identitygovernance-lifecycleworkflowscontainer-list-workflows'),
    'agreements': dict(path='/v1.0/identityGovernance/termsOfUse/agreements', scopes=['Agreement.Read.All'], roles=['Security Reader', 'Global Reader'], consent=True, licence='Entra ID P1', verified=False, doc=LEARN + 'termsofusecontainer-list-agreements'),
    'ediscovery': dict(path='/v1.0/security/cases/ediscoveryCases', scopes=['eDiscovery.Read.All'], roles=['eDiscovery Administrator', 'Compliance Administrator (Global Reader and Security Reader are not listed on the API page and may be denied)'], consent=True, licence='Purview eDiscovery', verified=True, doc=LEARN + 'security-casesroot-list-ediscoverycases'),
    'attack_sim': dict(path='/v1.0/security/attackSimulation/simulations', scopes=['AttackSimulation.Read.All'], roles=['Security Reader', 'Global Reader (confirm in the pilot)'], consent=True, licence='Defender for Office 365 Plan 2', verified=False, doc=LEARN + 'attacksimulationroot-list-simulations'),
    'retention_labels': dict(path='/v1.0/security/labels/retentionLabels', scopes=['RecordsManagement.Read.All'], roles=['Records Management / Compliance roles (confirm in the pilot)'], consent=True, licence='Microsoft Purview (E3/E5 compliance)', verified=False, doc=LEARN + 'security-labelsroot-list-retentionlabels'),
    'sens_labels': dict(path='/v1.0/security/dataSecurityAndGovernance/sensitivityLabels', scopes=['SensitivityLabel.Read.All'], roles=['Compliance roles (confirm in the pilot)'], consent=True, licence='Microsoft Purview Information Protection', verified=False, doc=LEARN + 'security-datasecurityandgovernance-list-sensitivitylabels'),
    'app_protection': dict(path='/v1.0/deviceAppManagement/iosManagedAppProtections and androidManagedAppProtections', scopes=['DeviceManagementApps.Read.All'], roles=['Intune Administrator read-only / Global Reader'], consent=True, licence='Intune', verified=False, doc=LEARN + 'intune-mam-iosmanagedappprotection-list'),
    'copilot_usage': dict(path="/v1.0/copilot/reports/getMicrosoft365CopilotUsageUserDetail(period='D30')?$format=application/json", scopes=['Reports.Read.All'], roles=['Reports Reader', 'Global Reader'], consent=True, licence='Microsoft 365 Copilot', verified=False, doc=LEARN + 'reportroot-getmicrosoft365copilotusageuserdetail'),
    'ent_devices': dict(path='/v1.0/devices', scopes=['Device.Read.All'], roles=['Global Reader', 'Security Reader', 'Directory Readers'], consent=True, licence='Entra ID Free', verified=True, doc=LEARN + 'device-list'),
    'authm': dict(path='/v1.0/policies/authenticationMethodsPolicy', scopes=['Policy.Read.All'], roles=['Global Reader', 'Security Reader'], consent=True, licence='Entra ID Free', verified=True, doc=LEARN + 'authenticationmethodspolicy-get'),
    'xtap': dict(path='/v1.0/policies/crossTenantAccessPolicy/default', scopes=['Policy.Read.All'], roles=['Global Reader', 'Security Reader'], consent=True, licence='Entra ID Free', verified=True, doc=LEARN + 'crosstenantaccesspolicyconfigurationdefault-get'),
    'intune_cfg': dict(path='/v1.0/deviceManagement/deviceConfigurations, windowsAutopilotDeploymentProfiles, deviceEnrollmentConfigurations', scopes=['DeviceManagementConfiguration.Read.All', 'DeviceManagementServiceConfig.Read.All'], roles=['Global Reader', 'Intune read-only roles'], consent=True, licence='Intune', verified=True, doc=LEARN + 'intune-deviceconfig-deviceconfiguration-list'),
    'usage': dict(path="/v1.0/reports/getOffice365ActiveUserDetail(period='D30')?$format=application/json", scopes=['Reports.Read.All'], roles=['Reports Reader', 'Global Reader'], consent=True, licence='Microsoft 365', verified=True, doc=LEARN + 'reportroot-getoffice365activeuserdetail'),
    'svc_health': dict(path='/v1.0/admin/serviceAnnouncement/issues', scopes=['ServiceHealth.Read.All'], roles=['Service Support Admin or Global Reader'], consent=True, licence='Microsoft 365', verified=True, doc=LEARN + 'serviceannouncement-list-issues'),
    'dns': dict(path='DNS-over-HTTPS TXT lookup of each verified domain (public data, no tenant access)', scopes=[], roles=[], consent=False, licence='None', verified=True, doc='https://learn.microsoft.com/en-us/defender-office-365/email-authentication-about'),
}

_NA = 'Not collected in this release'


def _c(cid, dom, title, expected, ep, status, rule=None, guidance=ZT, limits='', fallback='', sev='Medium', period='Current configuration', delegated=True, app=True, licence=None, extra_scopes=None, extra_roles=None, collector=None):
    e = ENDPOINTS.get(ep) or {}
    return {'id': cid, 'domain': dom, 'domain_name': DOMAINS[dom], 'title': title, 'expected': expected, 'guidance': guidance, 'guidance_version': 'Microsoft Learn, checked ' + VERIFIED_ON,
            'endpoint': e.get('path', ep or _NA), 'delegated': delegated, 'application': app, 'scopes': (e.get('scopes') or []) + (extra_scopes or []), 'roles': (e.get('roles') or []) + (extra_roles or []),
            'admin_consent': e.get('consent', True), 'licence': licence or e.get('licence', ''), 'period': period, 'limitations': limits, 'fallback': fallback, 'status': status, 'rule': rule or '',
            'severity': sev, 'verified': bool(e.get('verified')), 'doc': e.get('doc', ''), 'collector': collector or ep}


CONTROLS = [
    # A organisation
    _c('ORG-01', 'A', 'Users can be attributed to a subsidiary', 'At least 90% of enabled member users carry a company name or department; unclassified objects are listed separately', 'users', 'implemented', 'org_attribution',
       limits='Only reliable directory attributes (companyName, department) are used. Nothing is guessed from the domain or the name.', fallback='Customer supplies a subsidiary mapping file or group per subsidiary.'),
    _c('ORG-02', 'A', 'Tenants, verified domains and delegated partner access', 'Tenant, domains and enabled workloads are recorded', 'org', 'partial', 'org_facts',
       limits='Partner (GDAP) relationships and cross-tenant settings are not read in this release.', fallback='Customer confirms the number of tenants and any partner delegations.'),
    # B identity
    _c('IDN-01', 'B', 'Administrators are registered for multi-factor authentication', 'Every enabled administrator is registered for MFA', 'mfa', 'implemented', 'mfa_admins', sev='High',
       limits='Registration is not enforcement. See CA-02.', fallback='Entra portal authentication methods activity report.'),
    _c('IDN-02', 'B', 'Users are registered for multi-factor authentication', 'At least 95% of enabled member users are registered for MFA', 'mfa', 'implemented', 'mfa_users', sev='High',
       limits='Registration is not enforcement. See CA-02.'),
    _c('IDN-03', 'B', 'Legacy authentication is blocked', 'An enabled Conditional Access policy blocks legacy clients for all users', 'ca', 'implemented', 'legacy_auth', sev='High',
       limits='Policy presence is shown. Actual legacy sign-ins need the sign-in logs (P1) and are collected separately.', fallback='Sign-in log review.'),
    _c('IDN-04', 'B', 'Guest accounts are reviewed', 'No guest accounts are inactive for more than 90 days', 'users', 'implemented', 'guests_inactive', sev='Medium',
       limits='Needs signInActivity (Entra ID P1/P2). Inactivity is a review candidate, not proof an account is unused.'),
    _c('IDN-05', 'B', 'Inactive member accounts are reviewed', 'Enabled member accounts inactive for more than 90 days are reviewed', 'users', 'implemented', 'members_inactive', sev='Medium',
       limits='Needs signInActivity (Entra ID P1/P2). lastSuccessfulSignInDateTime is not back-filled before 2023-12-01.'),
    _c('IDN-06', 'B', 'Baseline sign-in protection exists', 'Security defaults are on, or at least one Conditional Access policy is enabled', 'secdef', 'implemented', 'baseline_protection', sev='High'),
    _c('IDN-07', 'B', 'Risk-based sign-in and user policies', 'An enabled policy responds to sign-in risk or user risk', 'ca', 'implemented', 'risk_policies', sev='Medium', licence='Entra ID P2 (Identity Protection)',
       limits='Not applicable when the tenant has no Entra ID P2 entitlement.'),
    _c('IDN-08', 'B', 'Emergency (break-glass) account arrangements', 'Two cloud-only emergency accounts, excluded from policies, monitored and tested', 'users', 'planned', None,
       limits='Cannot be proven from configuration alone. Needs customer statement and a test.', fallback='Customer states the accounts; an authorised test records the evidence.'),
    _c('IDN-09', 'B', 'Tenant user and guest settings', 'Guest invitations are restricted and users cannot consent to apps without review', 'authz', 'implemented', 'tenant_settings', sev='Medium'),
    # C conditional access
    _c('CA-01', 'C', 'Conditional Access is in use', 'At least one enabled policy; report-only and disabled policies are reviewed', 'ca', 'implemented', 'ca_inventory', sev='High'),
    _c('CA-02', 'C', 'MFA is enforced for all users', 'An enabled policy requires MFA (or an authentication strength) for All users on All cloud apps', 'ca', 'implemented', 'ca_mfa_all', sev='High',
       limits='Coverage is computed from policy targeting and exclusions. Excluded group membership is not expanded.'),
    _c('CA-03', 'C', 'MFA is enforced for administrators', 'An enabled policy requires MFA for directory roles', 'ca', 'implemented', 'ca_mfa_admins', sev='High'),
    _c('CA-04', 'C', 'Device state is part of access decisions', 'An enabled policy requires a compliant or hybrid-joined device for company data', 'ca', 'implemented', 'ca_device', sev='High', licence='Entra ID P1 and Intune'),
    _c('CA-05', 'C', 'Policy exclusions are controlled', 'No enabled policy excludes individual users; exclusions have an owner and expiry', 'ca', 'implemented', 'ca_exclusions', sev='Medium',
       limits='The owner and expiry of an exclusion are customer-stated.'),
    # D privileges
    _c('PRV-01', 'D', 'Number of permanent Global Administrators', 'Between 2 and 5 permanent Global Administrators', 'role_assign', 'implemented', 'ga_count', sev='High'),
    _c('PRV-02', 'D', 'Privileged access is just-in-time', 'Privileged roles are mostly eligible (PIM), not permanent', 'role_elig', 'implemented', 'pim_usage', sev='High', licence='Entra ID P2'),
    _c('PRV-03', 'D', 'Guests and workload identities in privileged roles', 'No guest or service principal holds a privileged directory role without a documented reason', 'role_assign', 'implemented', 'priv_nonusers', sev='High'),
    _c('PRV-04', 'D', 'Access reviews exist', 'Access reviews cover privileged roles and guests', 'access_reviews', 'implemented', 'access_reviews', sev='Medium', licence='Entra ID Governance or P2'),
    _c('PRV-05', 'D', 'Onboarding, mover and leaver controls', 'Leaver accounts are disabled promptly; privileges are removed on role change', 'users', 'planned', None, limits='Needs HR feed evidence and business-owner input.', fallback='Customer provides the leaver process and a sample.'),
    _c('PRV-06', 'D', 'Privileged roles held through groups', 'Role-assignable groups are known; members of groups holding privileged roles are reviewed', 'groups', 'implemented', 'priv_groups', sev='High', collector='groups',
       limits='Expands transitive members of groups that hold privileged roles (first 50 groups). Group-based access to SharePoint sites, Teams and apps is not expanded.', fallback='Customer exports group membership for privileged and site-owner groups.'),
    # E enterprise apps
    _c('APP-01', 'E', 'High-risk delegated consent grants', 'No tenant-wide grant of a high-risk delegated scope to an unreviewed application', 'grants', 'implemented', 'risky_grants', sev='High'),
    _c('APP-02', 'E', 'User-to-application assignments and effective access', 'Assignments are known and reviewed', 'apps', 'planned', None,
       limits='Ability to sign in is not authorisation inside the app. SAP, Salesforce and other native permissions need their own connectors; they are unverified.', fallback='Per-application export from the application owner.'),
    # F workload identities
    _c('WLI-01', 'F', 'Application secrets and certificates', 'No expired credentials; none expiring within 30 days; none valid for more than two years', 'apps', 'implemented', 'app_credentials', sev='Medium'),
    _c('WLI-02', 'F', 'Application registrations have owners', 'Every application registration has at least one owner', 'apps', 'implemented', 'app_owners', sev='Medium',
       limits='Ownership is not user access to the application.'),
    _c('WLI-03', 'F', 'Over-privileged application permissions', 'No application requests high-risk application permissions without review', 'apps', 'implemented', 'app_risky_perms', sev='High',
       limits='Requested permissions are shown, not whether they were granted. Managed identities are not listed in this release.'),
    # G devices
    _c('DEV-01', 'G', 'Managed devices are compliant', 'At least 90% of managed devices report compliant', 'devices', 'implemented', 'dev_compliance', sev='High'),
    _c('DEV-02', 'G', 'Disk encryption', 'At least 95% of managed Windows devices are encrypted', 'devices', 'implemented', 'dev_encryption', sev='High', limits='BitLocker detail beyond the encrypted flag, and Secure Boot, are not read in this release.'),
    _c('DEV-03', 'G', 'Devices check in', 'No more than 5% of managed devices have not synced in 30 days', 'devices', 'implemented', 'dev_stale', sev='Medium'),
    _c('DEV-04', 'G', 'Compliance policies exist', 'At least one compliance policy exists per platform in use', 'compliance', 'implemented', 'dev_policies', sev='High'),
    _c('DEV-05', 'G', 'Defender for Endpoint coverage and endpoint vulnerabilities', 'Managed devices are onboarded and healthy', 'devices', 'planned', None,
       limits='Needs the Defender for Endpoint API (separate resource and permissions).', fallback='Defender portal export.'),
    # H email
    _c('EML-01', 'H', 'Mail protection policies, forwarding, delegation, transport rules, SPF/DKIM/DMARC', 'SPF, DMARC and MX are published for every verified domain; policy settings match Microsoft protection guidance', 'dns', 'partial', 'email_dns', guidance=MDO, sev='High',
       limits='Only public DNS records (SPF, DMARC, MX) are checked. DKIM selectors, anti-phishing, Safe Links/Attachments, forwarding, delegation and transport rules are not exposed by Graph v1.0 and are NOT assessed.', fallback='Customer exports Configuration Analyzer results and the Exchange transport rule / forwarding report.'),
    # I collaboration
    _c('COL-01', 'I', 'External sharing level in SharePoint', 'Anyone (anonymous) links are not enabled tenant-wide', 'spo', 'implemented', 'spo_sharing', sev='High', limits='Per-site overrides are not read in this release.'),
    _c('COL-02', 'I', 'Sensitivity labels, DLP, retention, records and eDiscovery readiness', 'Configured and in use', None, 'planned', None, limits='No complete Graph surface for DLP. Document and mail content is not collected by default.', fallback='Purview compliance portal export; separately approved content inspection.'),
    # J hybrid
    _c('HYB-01', 'J', 'Directory synchronisation is healthy', 'Last sync within 3 hours when sync is enabled', 'org', 'implemented', 'hybrid_sync', sev='Medium',
       limits='Cloud evidence only. Active Directory security posture and Defender for Identity coverage need additional collectors.'),
    # K power platform / AI
    _c('PPL-01', 'K', 'Power Platform and Copilot governance', 'Environments, DLP, connectors, agents and knowledge sources are governed', None, 'planned', None, limits='Power Platform admin and Copilot APIs are separate; not collected in this release.', fallback='Power Platform admin centre export.'),
    # L observability
    _c('OBS-01', 'L', 'Directory audit and sign-in logs are available', 'Audit and sign-in records can be read', 'audit', 'implemented', 'audit_available', sev='High', limits='Retention length cannot be read from Graph. Configured monitoring is separate from proof of ingestion and alerting.'),
    _c('OBS-02', 'L', 'Alerts, ingestion and investigation ownership', 'Alerts reach a named owner; logs reach a SIEM; retention meets policy', 'alerts', 'partial', 'alert_posture', sev='High', limits='Reads Defender XDR alerts: volume, severity, unresolved age and whether an owner is assigned. Who receives notifications, SIEM ingestion and retention are not visible in Graph and are NOT assessed.', fallback='Authorised alert test (see O) and a customer statement of recipients and retention.'),
    # M resilience
    _c('RES-01', 'M', 'Microsoft 365 backup and recovery', 'Backup coverage, retention versus recovery objectives and restore-test evidence', None, 'planned', None, limits='Recycle bins and retention are not a backup strategy. Needs customer evidence and a restore test.', fallback='Restore-test evidence workflow.'),
    # N licensing
    _c('LIC-01', 'N', 'Purchased, assigned and available licences', 'Unassigned units are minimised', 'skus', 'implemented', 'lic_unassigned', sev='Medium'),
    _c('LIC-02', 'N', 'Licensed users who have been inactive', 'Licensed accounts inactive for more than 90 days are reviewed', 'users', 'implemented', 'lic_inactive', sev='Medium', limits='Review candidates only. Never remove a licence automatically.'),
    _c('LIC-03', 'N', 'Overlapping licence bundles', 'No user holds two overlapping Microsoft 365 suites', 'users', 'implemented', 'lic_overlap', sev='Low', collector='skus', limits='Indicative: flags users holding two SKUs that share several service plans. Entitlement rules (add-ons that legitimately stack) are not modelled, so confirm each against the Microsoft licensing guide.', fallback='Customer licence assignment export.'),
    _c('LIC-04', 'N', 'Purchased security capability that is not used', 'Entra ID P2 capability is in use when licensed', 'skus', 'implemented', 'lic_unused_security', sev='Medium', limits='Only Entra ID P2 is checked in this release.'),
    _c('COL-03', 'I', 'Microsoft 365 groups and Teams: sprawl, ownership and visibility', 'Every Microsoft 365 group has two owners; public groups are known; old groups are reviewed', 'groups_inv', 'implemented', 'group_sprawl', collector='groups_inv', sev='Medium',
       limits='Counts groups, owners and visibility from the directory. Teams-specific settings, channel membership, and site content are not read.', fallback='Teams admin centre export and a SharePoint site inventory.'),
    _c('COL-04', 'I', 'SharePoint information architecture and document-processing readiness', 'Libraries, content types, retention labels and library size are inventoried', None, 'planned', None,
       limits='Library-level content types, columns and retention labels need site-by-site reads that Graph v1.0 does not provide cheaply at tenant scale. Microsoft publishes the Microsoft 365 Assessment tool (PnP) with a SharePoint document-processing adoption module for this.', fallback='Run the Microsoft 365 Assessment tool (PnP) adoption module and import its Power BI export.'),
    _c('EML-02', 'H', 'External mailbox forwarding, SMTP AUTH and external sender tagging', 'Automatic forwarding to external recipients is blocked; SMTP AUTH is off where not needed; external senders are tagged', None, 'planned', None, guidance=MDO,
       limits='Exchange Online settings are not exposed by Graph v1.0.', fallback='Exchange Online PowerShell export (Get-TransportRule, Get-HostedOutboundSpamFilterPolicy, Get-TransportConfig) supplied by the customer.', sev='High'),
    _c('EML-03', 'H', 'Anti-phishing, impersonation protection, Safe Links and Safe Attachments', 'Policies cover all users, including impersonation protection for executives', None, 'planned', None, guidance=MDO,
       limits='Defender for Office 365 policy settings are not exposed by Graph v1.0.', fallback='Configuration Analyzer export from the Defender portal.', sev='High'),
    _c('OBS-03', 'L', 'Unified audit log ingestion and retention', 'Auditing is on and retained for the period the customer needs', None, 'planned', None,
       limits='Whether the unified audit log is on is an Exchange Online setting; retention is a Purview policy. Neither is readable through Graph v1.0 read-only. Querying audit events needs a search job to be created, which is a write and is excluded.', fallback='Purview audit search export, or an authorised search run by the customer.', sev='High'),
    _c('DEV-06', 'G', 'Personal device controls and app protection policies', 'Personal devices reach company data only through app protection policies', None, 'planned', None,
       limits='App protection and app configuration policies are separate Intune endpoints not collected in this release.', fallback='Intune app protection policy export.'),
    _c('AZR-01', 'B', 'Azure security configuration for the same customer', 'Azure resource security, network and monitoring follow the Well-Architected security pillar', None, 'planned', None,
       limits='Covered by the Azure Well-Architected assessment in this portal; it is not repeated here.', fallback='Run the Azure Well-Architected assessment for the customer.'),
    _c('COP-01', 'K', 'Copilot readiness: oversharing, labels and licences', 'Sensitive content is labelled and not overshared before Copilot is licensed', None, 'planned', None,
       limits='Needs the SharePoint oversharing and sensitivity-label data that is not collected in this release.', fallback='SharePoint Advanced Management oversharing report and the Copilot readiness assessment.'),
    _c('QST-01', 'O', 'Incident response procedure exists and has been tested', 'A documented incident response procedure with named roles, tested in the last 12 months', None, 'implemented', 'statement', collector='statement', sev='Medium', guidance=ZT,
       limits='Customer-stated: the answer is recorded by a person and is not verified from the tenant. It is shown with evidence type customer stated.', fallback='Provide the document or a walk-through as evidence.'),
    _c('QST-02', 'O', 'Security policies are documented and reviewed periodically', 'Security, acceptable-use and access policies are documented and reviewed at least yearly', None, 'implemented', 'statement', collector='statement', sev='Medium', guidance=ZT,
       limits='Customer-stated: the answer is recorded by a person and is not verified from the tenant. It is shown with evidence type customer stated.', fallback='Provide the document or a walk-through as evidence.'),
    _c('QST-03', 'D', 'Leaver process removes access and transfers ownership', 'Leavers are disabled on their last day, access removed, and files and groups reassigned', None, 'implemented', 'statement', collector='statement', sev='Medium', guidance=ZT,
       limits='Customer-stated: the answer is recorded by a person and is not verified from the tenant. It is shown with evidence type customer stated.', fallback='Provide the document or a walk-through as evidence.'),
    _c('QST-04', 'I', 'Data classification scheme and sensitive data locations are known', 'Sensitive data is classified and its locations and owners are known', None, 'implemented', 'statement', collector='statement', sev='Medium', guidance=ZT,
       limits='Customer-stated: the answer is recorded by a person and is not verified from the tenant. It is shown with evidence type customer stated.', fallback='Provide the document or a walk-through as evidence.'),
    _c('QST-05', 'O', 'Regulatory, retention and incident-reporting obligations are identified', 'Applicable regulation, retention periods and reporting duties are listed and mapped to settings', None, 'implemented', 'statement', collector='statement', sev='Medium', guidance=ZT,
       limits='Customer-stated: the answer is recorded by a person and is not verified from the tenant. It is shown with evidence type customer stated.', fallback='Provide the document or a walk-through as evidence.'),
    _c('QST-06', 'L', 'Named people receive security alerts and respond within agreed times', 'Alert recipients, on-call cover and response times are defined', None, 'implemented', 'statement', collector='statement', sev='Medium', guidance=ZT,
       limits='Customer-stated: the answer is recorded by a person and is not verified from the tenant. It is shown with evidence type customer stated.', fallback='Provide the document or a walk-through as evidence.'),
    _c('QST-07', 'M', 'Microsoft 365 data is backed up and a restore has been tested', 'A backup outside the tenant, with retention that meets recovery objectives and a tested restore', None, 'implemented', 'statement', collector='statement', sev='Medium', guidance=ZT,
       limits='Customer-stated: the answer is recorded by a person and is not verified from the tenant. It is shown with evidence type customer stated.', fallback='Provide the document or a walk-through as evidence.'),
    _c('QST-08', 'E', 'Third-party and application access inventory is maintained', 'Vendors and applications with access to company data are listed with an owner and review date', None, 'implemented', 'statement', collector='statement', sev='Medium', guidance=ZT,
       limits='Customer-stated: the answer is recorded by a person and is not verified from the tenant. It is shown with evidence type customer stated.', fallback='Provide the document or a walk-through as evidence.'),
    _c('QST-09', 'B', 'Emergency (break-glass) accounts exist, are excluded from policies and monitored', 'Two cloud-only emergency accounts, excluded from blocking policies, with alerting on use', None, 'implemented', 'statement', collector='statement', sev='Medium', guidance=ZT,
       limits='Customer-stated: the answer is recorded by a person and is not verified from the tenant. It is shown with evidence type customer stated.', fallback='Provide the document or a walk-through as evidence.'),
    # O practical validation
    _c('VAL-01', 'O', 'Authorised practical tests (MFA, unmanaged device, data protection, alert, recovery)', 'Test plan agreed, executed under authorisation, evidence stored, retested', None, 'implemented', 'tests',
       limits='Tests are run by people. Nothing is exploited and nothing is changed automatically. A read-only scan is not a penetration test.', fallback='Specialist findings are accepted in a separate evidence workflow.', sev='Medium', collector='manual'),
]

def _q(cid, dom, title, expected):
    return _c(cid, dom, title, expected, None, 'implemented', 'statement', collector='statement', sev='Medium', guidance=ZT, limits=CS, fallback='Provide the document, a screenshot of the admin centre setting, or a walk-through as evidence.')


CS = 'Customer-stated: the answer is recorded by a person and is not verified from the tenant. It is shown with evidence type customer stated.'
CPL = 'https://learn.microsoft.com/en-us/microsoft-365/copilot/cowork/cowork-admin-governance'
OVS = 'https://learn.microsoft.com/en-us/copilot/microsoft-365/microsoft-365-copilot-blueprint-oversharing'
_PL = 'Not readable through Microsoft Graph v1.0 with read-only roles; shown as not assessed.'
CONTROLS += [
    # P Copilot and Cowork
    _c('COP-02', 'P', 'Copilot licences: assignment, utilisation and hygiene', 'Licences are assigned to enabled member users who sign in; unassigned and orphaned licences are minimal', 'skus', 'implemented', 'cop_licences', guidance=CPL, collector='skus', sev='Medium',
       limits='The Copilot SKU is recognised by part number (Microsoft_365_Copilot...). Cowork needs a Copilot licence (Microsoft) so this is also the Cowork eligibility count. Prompt-level usage needs the usage reports, see COP-08.', fallback='Microsoft 365 admin centre Copilot usage report.'),
    _c('COP-03', 'P', 'Copilot-licensed users are protected by multi-factor authentication', 'Every enabled Copilot-licensed user is registered for MFA', 'skus', 'implemented', 'cop_mfa', guidance=CPL, collector='skus', sev='High', licence='Entra ID',
       limits='Registration, not enforcement. Copilot and Cowork act with the signed-in user\'s permissions, so a compromised account exposes everything that user can reach.', fallback='Authentication methods activity report.'),
    _c('COP-04', 'P', 'Copilot-licensed users hold a sensitivity-label capable licence', 'Copilot users are covered by a licence that includes information protection (labels)', 'skus', 'implemented', 'cop_labels_licence', guidance=OVS, collector='skus', sev='Medium',
       limits='Indicative from service plan names only (MIP_S_CLP1, MIP_S_CLP2). It shows entitlement, not that labels are published or applied (see DSC-01).', fallback='Purview portal: sensitivity labels and label policies.'),
    _c('COP-05', 'P', 'SharePoint oversharing and site access governance (SharePoint Advanced Management)', 'Overshared, ownerless and inactive sites are found and remediated before Copilot is widely licensed', None, 'planned', None, guidance=OVS,
       limits=_PL + ' The data lives in the SharePoint admin centre (data access governance reports) and is included with a Copilot licence.', fallback='SharePoint admin centre: Reports > Data access governance; export the site permission state report.', sev='High'),
    _c('COP-06', 'P', 'Purview DSPM for AI data risk assessment', 'A data risk assessment has been run and open oversharing findings are tracked', None, 'planned', None, guidance=OVS,
       limits=_PL, fallback='Purview portal: Data Security Posture Management for AI > Data risk assessments; export the result.', sev='High'),
    _c('COP-07', 'P', 'Copilot Cowork tenant settings: plugins, models, browser use and spending policy', 'Plugins are admin-approved, models and browser use are decided, a Copilot Credits spending policy exists', None, 'planned', None, guidance=CPL,
       limits='These are Microsoft 365 admin centre settings (Copilot settings, Copilot Credits spending policies); no read API is used in this release. Customer statements QST-10 and QST-11 capture the answers.', fallback='Admin centre screenshots of Copilot settings, Cowork plugin list and spending policy.', sev='Medium'),
    _c('COP-08', 'P', 'Copilot and Cowork adoption and usage', 'Active use is measured against licences held', None, 'planned', None, guidance=CPL,
       limits='The Copilot usage report endpoints are not in the v1.0 API in this tool, which is restricted to v1.0 and read-only.', fallback='Admin centre Copilot usage report or the Copilot Dashboard in Viva Insights.', sev='Low'),
    _q('QST-10', 'P', 'Copilot Credits spending policy and budget owner are defined for Cowork', 'A default spending policy is active, with a named owner reviewing usage and spend'),
    _q('QST-11', 'P', 'Cowork plugins, connectors, model families and browser use are decided by an administrator', 'Plugins are deployed or restricted by group, the model families and preview models are decided, and browser use is decided'),
    _q('QST-12', 'P', 'Oversharing remediation has been done before Copilot rollout', 'Site access reviews, restricted access and a data risk assessment have been run and findings tracked'),
    _q('QST-14', 'L', 'Customer expectation for Microsoft Secure Score is agreed', 'The customer has stated a target Secure Score and which actions (for example data protection) are in scope, so the work effort can be sized. Put the current score and the target in the note'),
    _q('QST-13', 'P', 'Copilot interactions are audited and retained, and Copilot data loss prevention is in place', 'Audit and retention policies cover Copilot interactions; DLP for Copilot protects labelled content'),
    # Q data security
    _c('DSC-01', 'Q', 'Sensitivity labels published and applied', 'Labels exist, are published to users and applied (manual and automatic) to sensitive content', None, 'planned', None, guidance=OVS, limits=_PL, fallback='Purview portal: Information Protection > Sensitivity labels and label policies; export.', sev='High'),
    _c('DSC-02', 'Q', 'Data loss prevention policies and Copilot DLP', 'DLP policies cover Exchange, SharePoint, OneDrive, Teams, endpoints and Copilot', None, 'planned', None, guidance=OVS, limits=_PL, fallback='Purview portal: Data loss prevention > Policies; export or Security and Compliance PowerShell report.', sev='High'),
    _c('DSC-03', 'Q', 'Retention labels, retention policies and records management', 'Retention meets the customer obligations and covers Copilot and Teams data', None, 'planned', None, guidance=OVS, limits='Retention label endpoints exist under the security API but were not confirmed on Learn in this release.', fallback='Purview portal: Data lifecycle management and Records management; export.', sev='Medium'),
    _c('DSC-04', 'Q', 'eDiscovery cases and legal holds', 'Cases are owned, current and closed when finished so holds are released', 'ediscovery', 'implemented', 'ediscovery_cases', guidance=ZT, sev='Low',
       limits='Needs Purview eDiscovery roles. Global Reader and Security Reader are not listed on the API page, so this may be denied; it is then shown as not assessed.', fallback='Purview portal: eDiscovery > Cases.'),
    _c('DSC-05', 'Q', 'Microsoft Secure Score: data protection actions', 'Data-category improvement actions are completed or accepted', 'securescore', 'implemented', 'ss_data', guidance=SS, collector='securescore', sev='Medium',
       limits='Uses the per-tenant control scores of the latest Secure Score joined with the control profiles. Secure Score is shown separately and is not blended with this assessment.', fallback='Defender portal: Secure Score > Recommended actions, filter category Data.'),
    _c('DSC-06', 'Q', 'Insider risk, communication compliance and information barriers', 'Policies match the customer risk model', None, 'planned', None, guidance=ZT, limits=_PL, fallback='Purview portal export of policies.', sev='Low'),
    _c('DSC-07', 'Q', 'Purview audit: Copilot, file, sharing and mailbox events', 'Auditing is on, retained for the needed period, and Copilot interactions are captured', None, 'planned', None, guidance=ZT, limits='Audit log query is an asynchronous search job (a write) and is excluded in this read-only release.', fallback='Purview portal audit search export.', sev='Medium'),
    # R governance and policy
    _c('GOV-01', 'R', 'Entitlement management: access packages for governed access', 'Access to groups, apps and sites is requested through access packages with approval and expiry', 'ent_pkgs', 'implemented', 'ent_pkgs', guidance=ZT, sev='Medium',
       limits='Shows whether access packages exist, not whether each is well designed.', fallback='Entra admin centre: Identity governance > Entitlement management.'),
    _c('GOV-02', 'R', 'Lifecycle workflows for joiners, movers and leavers', 'Joiner, mover and leaver workflows exist and are enabled', 'lifecycle', 'implemented', 'lifecycle', guidance=ZT, sev='Medium',
       limits='Workflow presence only; execution results are not read.', fallback='Entra admin centre: Identity governance > Lifecycle workflows. Customer statement QST-03 covers the process.'),
    _c('GOV-03', 'R', 'Terms of use agreements', 'Terms of use exist and are enforced by Conditional Access for guests and sensitive apps', 'agreements', 'implemented', 'terms_of_use', guidance=ZT, sev='Low',
       limits='Agreement presence only. Whether Conditional Access requires them is judged from the CA policies where available.', fallback='Entra admin centre: Conditional Access > Terms of use.'),
    _c('GOV-04', 'R', 'Attack simulation and security awareness training', 'Phishing simulations and training run on a schedule', None, 'planned', None, guidance=MDO, limits='Attack simulation endpoints were not confirmed on Learn in this release.', fallback='Defender portal: Email and collaboration > Attack simulation training.', sev='Low'),
    _c('GOV-05', 'R', 'Policy documents: acceptable use, AI use, data handling', 'An AI acceptable-use policy and data handling policy exist and users have accepted them', None, 'planned', None, guidance=ZT, limits='Documents are not in the tenant APIs.', fallback='Customer statement QST-02 and QST-13.', sev='Low'),
    # L / N additions
    _c('OBS-04', 'L', 'Defender incidents: open, severe and ageing', 'No high-severity incident is left open for more than 30 days', 'incidents', 'implemented', 'incident_posture', guidance=ZT, sev='High',
       limits='Reads up to 500 recent incidents. Needs Defender XDR to be in use.', fallback='Defender portal: Incidents and alerts.'),
    _c('OBS-05', 'L', 'Defender for Identity sensors are healthy', 'Every Defender for Identity sensor reports healthy', 'mdi', 'implemented', 'mdi_sensors', guidance=ZT, sev='Medium',
       limits='Applies to tenants with on-premises Active Directory. No sensors returned means not deployed or not licensed.', fallback='Defender portal: Settings > Identities > Sensors.'),
    _c('LIC-05', 'N', 'Subscriptions in warning or suspended state', 'No subscription has units in warning or suspended state', 'skus', 'implemented', 'lic_expiry', guidance=ZT, sev='Medium',
       limits='Shows units in warning or suspended state only. Renewal dates are not exposed by this API.', fallback='Microsoft 365 admin centre: Billing > Your products.'),
    _c('LIC-06', 'N', 'Licences held by disabled accounts', 'Disabled accounts hold no licences', 'users', 'implemented', 'lic_disabled', guidance=ZT, sev='Medium',
       limits='A disabled account can be a legitimate shared mailbox on a licence; review each.', fallback='Entra admin centre licence report.'),
    _c('LIC-07', 'N', 'Licence assignment method and cost allocation by subsidiary', 'Licences are group-assigned and cost can be split by subsidiary', None, 'planned', None, guidance=ZT,
       limits='Group-based assignment state and per-subsidiary cost need data not collected in this release. Prices are not in the API.', fallback='Customer supplies the price list and group-to-subsidiary mapping.', sev='Low'),
]
import m365_meta as _meta
for _c_ in CONTROLS:
    _m = _meta.META.get(_c_['id'])
    _c_['frameworks'] = [{'framework': f, 'area': a} for f, a in (_m[0] if _m else [])]
    _c_['effort_days'] = _m[1] if _m else ''
    _c_['user_impact'] = _m[2] if _m else ''
    _c_['rollback'] = _m[3] if _m else ''

CONTROLS += [
    _c('IDN-10', 'B', 'Stale device objects are reviewed', 'Enabled device objects that have not signed in for 90 days are reviewed and removed', 'ent_devices', 'implemented', 'stale_devices', guidance=ZT, sev='Low', collector='ent_devices',
       limits='Based on the approximate last sign-in time Entra ID keeps for each device, which can lag by about two weeks.', fallback='Entra admin centre > Devices > All devices, filter by activity.'),
    _c('IDN-11', 'B', 'Authentication methods policy favours phishing-resistant methods', 'SMS and voice are not enabled as sign-in methods, and FIDO2 or Microsoft Authenticator is enabled', 'authm', 'implemented', 'auth_methods', guidance=ZT, sev='Medium', collector='authm',
       limits='Reads the tenant policy. Which users are targeted by each method is not assessed.', fallback='Entra admin centre > Protection > Authentication methods > Policies.'),
    _c('IDN-12', 'B', 'Cross-tenant access defaults for guests and partners', 'Inbound B2B access is restricted or inbound MFA trust is configured', 'xtap', 'implemented', 'xtenant', guidance=ZT, sev='Medium', collector='xtap',
       limits='Reads the default policy only. Partner-specific overrides are not assessed.', fallback='Entra admin centre > External Identities > Cross-tenant access settings.'),
    _c('DEV-07', 'G', 'Intune configuration breadth: profiles, update rings, Autopilot, enrolment restrictions', 'Configuration profiles, a Windows update ring, an Autopilot profile and enrolment restrictions exist', 'intune_cfg', 'implemented', 'intune_breadth', guidance=ZT, sev='Medium', collector='intune_cfg',
       limits='Checks that the objects exist, not that they are assigned to the right groups or that the settings are correct.', fallback='Intune admin centre > Devices > Configuration, Windows 10 and later updates, Enrollment.'),
    _c('LIC-08', 'N', 'Licensed users with no activity in the service they are licensed for', 'Fewer than 10 percent of licensed users have no activity in 30 days in each service', 'usage', 'implemented', 'lic_usage', guidance=ZT, sev='Low', collector='usage',
       limits='From the Microsoft 365 usage report (30 days). If the tenant conceals user names in reports, users appear as hashes.', fallback='Microsoft 365 admin centre > Reports > Usage.'),
    _c('OBS-07', 'L', 'Open Microsoft 365 service health incidents', 'No unresolved service incident affects the tenant', 'svc_health', 'implemented', 'svc_health', guidance=ZT, sev='Low', collector='svc_health',
       limits='Shows issues Microsoft has published for this tenant at the time of the run.', fallback='Microsoft 365 admin centre > Health > Service health.'),
]

_EXP = {'DSC-01': 'Sensitivity labels exist and are active (publication to users and application to content cannot be read with Graph and are not claimed)',
        'DSC-03': 'Retention labels exist (location-based retention policies and records settings cannot be read with Graph and are not claimed)',
        'COP-08': 'Active use of Copilot is measured against licences held'}
_UP = {'DEV-06': ('app_protection', 'app_protection', 'partial'), 'GOV-04': ('attack_sim', 'attack_sim', 'implemented'), 'DSC-03': ('retention_labels', 'retention_labels', 'partial'),
       'DSC-01': ('sens_labels', 'sens_labels', 'partial'), 'COP-08': ('copilot_usage', 'copilot_usage', 'partial')}
for _c_ in CONTROLS:
    if _c_['id'] in _UP:
        _k, _r, _st = _UP[_c_['id']]
        _e = ENDPOINTS[_k]
        _c_.update({'endpoint': _e['path'], 'scopes': _e['scopes'], 'roles': _e['roles'], 'admin_consent': _e['consent'], 'licence': _e['licence'], 'verified': False, 'doc': _e['doc'], 'collector': _k, 'rule': _r, 'status': _st,
                    'expected': _EXP.get(_c_['id'], _c_['expected']),
                    'limitations': (_c_['limitations'] + ' ' if _c_['limitations'] else '') + 'Read from Microsoft Graph. If the endpoint or permission is not available for the tenant, the control is shown as not assessed, never as a pass.'})
CONTROLS += [
    _c('OBS-06', 'L', 'Microsoft Secure Score: current score and trend', 'The current Secure Score is known and not falling', 'securescore', 'implemented', 'ss_overall', guidance=SS, sev='Medium', collector='securescore',
       limits='Shows Microsoft\'s own score and the last 30 days. It is kept separate from this assessment and is not combined into any composite score.', fallback='Defender portal: Exposure management > Secure score.'),
    _c('MDC-01', 'L', 'Defender for Cloud Apps: alerts and Secure Score actions', 'Defender for Cloud Apps is in use and its recommended Secure Score actions are completed', 'alerts', 'partial', 'mdca_signals', guidance=SS, sev='Medium', collector='alerts',
       limits='Graph shows alerts raised by Defender for Cloud Apps and its Secure Score actions only. Its policies, connected apps, Cloud Discovery and session controls are not readable with Graph and need the Defender for Cloud Apps API or a portal export.',
       fallback='Defender portal: Cloud apps > Policies, App connectors, Cloud Discovery; export.'),
]
for _c_ in CONTROLS:
    if _c_['id'] in ('OBS-06', 'MDC-01', 'IDN-10', 'IDN-11', 'IDN-12', 'DEV-07', 'LIC-08', 'OBS-07'):
        _m = _meta.META.get(_c_['id'])
        _c_['frameworks'] = [{'framework': f, 'area': a} for f, a in (_m[0] if _m else [])]
        _c_['effort_days'] = _m[1] if _m else ''
        _c_['user_impact'] = _m[2] if _m else ''
        _c_['rollback'] = _m[3] if _m else ''
# Not part of this engagement: Noventiq does not provide end-user lifecycle management (joiners, movers and leavers).
OUT_OF_SCOPE = {'GOV-02': 'Lifecycle workflows for joiners, movers and leavers', 'QST-03': 'Leaver process'}
CONTROLS.sort(key=lambda c: (c['domain'], c['id']))
BY_ID = {c['id']: c for c in CONTROLS}

# scopes a collection needs, by collector (used to tell the assessor what is missing before the run)
COLLECTOR_SCOPES = {k: v['scopes'] for k, v in ENDPOINTS.items()}


def matrix():
    """The control-by-control feasibility matrix, one row per control."""
    return [{'Control ID': c['id'], 'Domain': c['domain'] + ' ' + c['domain_name'], 'Title': c['title'], 'Expected control': c['expected'], 'Microsoft guidance': c['guidance'], 'Guidance version': c['guidance_version'],
             'API / endpoint': c['endpoint'], 'Delegated': 'Yes' if c['delegated'] and c['endpoint'] != _NA else 'n/a', 'Application': 'Yes' if c['application'] and c['endpoint'] != _NA else 'n/a',
             'Least-privileged scopes': ', '.join(c['scopes']) or _NA, 'Roles (delegated)': ', '.join(c['roles']) or '', 'Admin consent': 'Required' if c['scopes'] and c['admin_consent'] else '', 'Licensing': c['licence'],
             'Data period': c['period'], 'Limitations': c['limitations'], 'Fallback': c['fallback'], 'Status in this release': c['status'], 'Scope names verified on Learn': (VERIFIED_ON if c['verified'] else 'Not yet verified'),
             'Doc': c['doc']} for c in CONTROLS]


def required_scopes(collectors=None):
    s = set()
    for k, v in ENDPOINTS.items():
        if collectors is None or k in collectors:
            s.update(v['scopes'])
    return sorted(s)
