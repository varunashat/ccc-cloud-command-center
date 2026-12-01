"""Real read-only collectors for the Microsoft 365 assessment. Each returns a fact record:
{status: ok | partial | denied | unavailable | error, data, collected_at, endpoint, http, error, truncated, window}.
A collector that did not return ok is never treated as a clean result; the rules report it as NOT ASSESSED with the reason."""
import json
import m365_catalog as cat
from m365_graph import Cancelled, Graph, GraphError, now

PRIV_ROLES = {  # built-in role template ids treated as privileged; all 14 checked against Microsoft Learn (Entra built-in roles) on 2026-11-30
    '62e90394-69f5-4237-9190-012177145e10': 'Global Administrator', 'e8611ab8-c189-46e8-94e1-60213ab1f814': 'Privileged Role Administrator', '194ae4cb-b126-40b2-bd5b-6091b380977d': 'Security Administrator',
    '29232cdf-9323-42fd-ade2-1d097af3e4de': 'Exchange Administrator', 'f28a1f50-f6e7-4571-818b-6a12f2af6b6c': 'SharePoint Administrator', 'fe930be7-5e62-47db-91af-98c3a49a38b1': 'User Administrator',
    'b1be1c3e-b65d-4f19-8427-f6fa0d97feb9': 'Conditional Access Administrator', '9b895d92-2cd3-44c7-9d02-a6ac2d5ea5c3': 'Application Administrator', '158c047a-c907-4556-b7ef-446551a6b5f7': 'Cloud Application Administrator',
    'c4e39bd9-1100-46d3-8c65-fb160da0071f': 'Authentication Administrator', '7be44c8a-adaf-4e2a-84d6-ab2649e08a13': 'Privileged Authentication Administrator', '3a2c62db-5318-420d-8d74-23affee5d9d5': 'Intune Administrator',
    '729827e3-9c14-49f7-bb1b-9608f156bbb8': 'Helpdesk Administrator', '8ac3fc64-6eca-42ea-9e69-59f4c7b60eb2': 'Hybrid Identity Administrator'}
HIGH_RISK_APP_ROLES = {  # Microsoft Graph application permission ids that allow broad write or tenant control; all 7 checked against the Graph permissions reference on 2026-11-30
    '19dbc75e-c2e2-444c-a770-ec69d8559fc7': 'Directory.ReadWrite.All', '9e3f62cf-ca93-4989-b6ce-bf83c28f9fe8': 'RoleManagement.ReadWrite.Directory', '741f803b-c850-494e-b5df-cde7c675a1ca': 'User.ReadWrite.All',
    '1bfefb4e-e0b5-418b-a88f-73c46d2cc8e9': 'Application.ReadWrite.All', 'e2a3a72e-5f79-4c64-b1b1-878b674786c9': 'Mail.ReadWrite', '75359482-378d-4052-8f01-80520e7db3cd': 'Files.ReadWrite.All',
    '06b708a9-e830-4db3-a914-8e69da51d44f': 'AppRoleAssignment.ReadWrite.All'}
HIGH_RISK_DELEGATED = {'Directory.ReadWrite.All', 'RoleManagement.ReadWrite.Directory', 'Mail.ReadWrite', 'Mail.Send', 'Files.ReadWrite.All', 'Sites.ReadWrite.All', 'User.ReadWrite.All', 'Application.ReadWrite.All',
                       'full_access_as_user', 'MailboxSettings.ReadWrite', 'Contacts.ReadWrite', 'Chat.ReadWrite.All'}
GRAPH_APP_ID = '00000003-0000-0000-c000-000000000000'


def rec(ep, status='ok', data=None, error='', http=0, truncated=False, window='Current configuration'):
    return {'status': status, 'data': data if data is not None else {}, 'collected_at': now(), 'endpoint': cat.ENDPOINTS.get(ep, {}).get('path', ep), 'http': http, 'error': error, 'truncated': truncated, 'window': window}


def _list(g, ep, path, **kw):
    items, trunc = g.pages(path, **kw)
    return rec(ep, 'partial' if trunc else 'ok', {'items': items}, truncated=trunc)


def c_org(g):
    d = g.get('/v1.0/organization?$select=id,displayName,verifiedDomains,onPremisesSyncEnabled,onPremisesLastSyncDateTime,assignedPlans,countryLetterCode')
    o = (d.get('value') or [{}])[0]
    return rec('org', data={'id': o.get('id'), 'name': o.get('displayName'), 'domains': [x.get('name') for x in o.get('verifiedDomains') or []], 'sync_enabled': o.get('onPremisesSyncEnabled'),
                            'last_sync': o.get('onPremisesLastSyncDateTime'), 'plans': sorted({p.get('service') for p in o.get('assignedPlans') or [] if p.get('capabilityStatus') == 'Enabled' and p.get('service')})})


def c_users(g):
    sel = 'id,displayName,userPrincipalName,accountEnabled,userType,companyName,department,createdDateTime,assignedLicenses,onPremisesSyncEnabled'
    sia = False
    try:
        items, trunc = g.pages(f'/v1.0/users?$select={sel},signInActivity&$top=500')
        sia = True
    except GraphError as e:
        if e.kind not in ('denied', 'unavailable'):
            raise
        items, trunc = g.pages(f'/v1.0/users?$select={sel}&$top=999')
    out = []
    for u in items:
        s = u.get('signInActivity') or {}
        out.append({'id': u.get('id'), 'upn': u.get('userPrincipalName'), 'name': u.get('displayName'), 'enabled': u.get('accountEnabled'), 'type': u.get('userType') or 'Member',
                    'company': (u.get('companyName') or '').strip(), 'dept': (u.get('department') or '').strip(), 'created': u.get('createdDateTime'), 'synced': bool(u.get('onPremisesSyncEnabled')),
                    'skus': [x.get('skuId') for x in u.get('assignedLicenses') or []], 'last_ok': s.get('lastSuccessfulSignInDateTime'), 'last_any': s.get('lastSignInDateTime') or s.get('lastNonInteractiveSignInDateTime')})
    return rec('users', 'partial' if trunc else 'ok', {'items': out, 'sign_in_activity': sia}, truncated=trunc)


def c_mfa(g):
    items, trunc = g.pages('/v1.0/reports/authenticationMethods/userRegistrationDetails?$top=999')
    out = [{'id': x.get('id'), 'upn': x.get('userPrincipalName'), 'mfa': bool(x.get('isMfaRegistered')), 'capable': bool(x.get('isMfaCapable')), 'admin': bool(x.get('isAdmin')), 'type': x.get('userType'),
            'methods': x.get('methodsRegistered') or []} for x in items]
    return rec('mfa', 'partial' if trunc else 'ok', {'items': out}, truncated=trunc)


def c_ca(g):
    items, trunc = g.pages('/v1.0/identity/conditionalAccess/policies')
    out = []
    for p in items:
        c, gc = p.get('conditions') or {}, p.get('grantControls') or {}
        u, a = c.get('users') or {}, c.get('applications') or {}
        out.append({'id': p.get('id'), 'name': p.get('displayName'), 'state': p.get('state'), 'inc_users': u.get('includeUsers') or [], 'exc_users': u.get('excludeUsers') or [], 'inc_groups': u.get('includeGroups') or [],
                    'exc_groups': u.get('excludeGroups') or [], 'inc_roles': u.get('includeRoles') or [], 'exc_roles': u.get('excludeRoles') or [], 'inc_guests': bool(u.get('includeGuestsOrExternalUsers')), 'exc_guests': bool(u.get('excludeGuestsOrExternalUsers')),
                    'inc_locations': (c.get('locations') or {}).get('includeLocations') or [], 'exc_locations': (c.get('locations') or {}).get('excludeLocations') or [], 'inc_apps': a.get('includeApplications') or [],
                    'client_apps': c.get('clientAppTypes') or [], 'platforms': (c.get('platforms') or {}).get('includePlatforms') or [], 'sign_in_risk': c.get('signInRiskLevels') or [], 'user_risk': c.get('userRiskLevels') or [],
                    'grant': gc.get('builtInControls') or [], 'operator': gc.get('operator'), 'auth_strength': bool((gc.get('authenticationStrength') or {}).get('id')), 'session': sorted((p.get('sessionControls') or {}).keys())})
    return rec('ca', 'partial' if trunc else 'ok', {'items': out}, truncated=trunc)


def c_authz(g):
    return rec('authz', data=g.get('/v1.0/policies/authorizationPolicy'))


def c_secdef(g):
    return rec('secdef', data=g.get('/v1.0/policies/identitySecurityDefaultsEnforcementPolicy'))


def _roles(g):
    defs, _ = g.pages('/v1.0/roleManagement/directory/roleDefinitions?$select=id,displayName,templateId,isBuiltIn')
    return {d['id']: {'name': d.get('displayName'), 'template': d.get('templateId') or d['id']} for d in defs}


def _principal(x):
    p = x.get('principal') or {}
    t = (p.get('@odata.type') or '').rsplit('.', 1)[-1]
    return {'id': x.get('principalId'), 'type': t or 'unknown', 'name': p.get('displayName'), 'upn': p.get('userPrincipalName'), 'user_type': p.get('userType')}


def c_role_assign(g):
    roles = _roles(g)
    items, trunc = g.pages('/v1.0/roleManagement/directory/roleAssignments?$expand=principal')
    out = []
    for x in items:
        r = roles.get(x.get('roleDefinitionId')) or {}
        out.append({**_principal(x), 'role': r.get('name') or x.get('roleDefinitionId'), 'template': r.get('template'), 'privileged': (r.get('template') in PRIV_ROLES), 'scope': x.get('directoryScopeId')})
    return rec('role_assign', 'partial' if trunc else 'ok', {'items': out}, truncated=trunc)


def c_role_elig(g):
    roles = _roles(g)
    items, trunc = g.pages('/v1.0/roleManagement/directory/roleEligibilityScheduleInstances?$expand=principal')
    out = [{**_principal(x), 'role': (roles.get(x.get('roleDefinitionId')) or {}).get('name') or x.get('roleDefinitionId'), 'template': (roles.get(x.get('roleDefinitionId')) or {}).get('template')} for x in items]
    return rec('role_elig', 'partial' if trunc else 'ok', {'items': out}, truncated=trunc)


def c_access_reviews(g):
    items, trunc = g.pages('/v1.0/identityGovernance/accessReviews/definitions')
    return rec('access_reviews', 'partial' if trunc else 'ok', {'items': [{'id': x.get('id'), 'name': x.get('displayName'), 'status': x.get('status')} for x in items]}, truncated=trunc)


def c_apps(g):
    items, trunc = g.pages('/v1.0/applications?$select=id,appId,displayName,passwordCredentials,keyCredentials,requiredResourceAccess,createdDateTime,signInAudience&$expand=owners($select=id)&$top=100')
    out = []
    for a in items:
        risky = sorted({HIGH_RISK_APP_ROLES[r['id']] for rr in a.get('requiredResourceAccess') or [] if rr.get('resourceAppId') == GRAPH_APP_ID for r in rr.get('resourceAccess') or []
                        if r.get('type') == 'Role' and r.get('id') in HIGH_RISK_APP_ROLES})
        out.append({'id': a.get('id'), 'app_id': a.get('appId'), 'name': a.get('displayName'), 'created': a.get('createdDateTime'), 'audience': a.get('signInAudience'), 'owners': len(a.get('owners') or []),
                    'secrets': [{'end': c.get('endDateTime'), 'start': c.get('startDateTime')} for c in a.get('passwordCredentials') or []],
                    'certs': [{'end': c.get('endDateTime'), 'start': c.get('startDateTime')} for c in a.get('keyCredentials') or []], 'risky_app_perms': risky})
    return rec('apps', 'partial' if trunc else 'ok', {'items': out}, truncated=trunc)


def c_grants(g):
    items, trunc = g.pages('/v1.0/oauth2PermissionGrants?$top=999')
    out = [{'client': x.get('clientId'), 'resource': x.get('resourceId'), 'consent_type': x.get('consentType'), 'principal': x.get('principalId'), 'scopes': (x.get('scope') or '').split()} for x in items]
    return rec('grants', 'partial' if trunc else 'ok', {'items': out}, truncated=trunc)


def c_devices(g):
    items, trunc = g.pages('/v1.0/deviceManagement/managedDevices?$select=id,deviceName,operatingSystem,osVersion,complianceState,isEncrypted,lastSyncDateTime,managedDeviceOwnerType,managementAgent,userPrincipalName&$top=500')
    out = [{'id': d.get('id'), 'name': d.get('deviceName'), 'os': d.get('operatingSystem'), 'osv': d.get('osVersion'), 'state': d.get('complianceState'), 'enc': d.get('isEncrypted'), 'sync': d.get('lastSyncDateTime'),
            'owner': d.get('managedDeviceOwnerType'), 'upn': (d.get('userPrincipalName') or '').lower()} for d in items]
    return rec('devices', 'partial' if trunc else 'ok', {'items': out}, truncated=trunc)


def c_compliance(g):
    items, trunc = g.pages('/v1.0/deviceManagement/deviceCompliancePolicies')
    return rec('compliance', 'partial' if trunc else 'ok', {'items': [{'name': x.get('displayName'), 'type': (x.get('@odata.type') or '').rsplit('.', 1)[-1]} for x in items]}, truncated=trunc)


def c_skus(g):
    items, _ = g.pages('/v1.0/subscribedSkus')
    out = [{'sku': s.get('skuId'), 'part': s.get('skuPartNumber'), 'purchased': (s.get('prepaidUnits') or {}).get('enabled', 0), 'suspended': (s.get('prepaidUnits') or {}).get('suspended', 0),
            'warning': (s.get('prepaidUnits') or {}).get('warning', 0), 'consumed': s.get('consumedUnits', 0), 'status': s.get('capabilityStatus'),
            'plans': [p.get('servicePlanName') for p in s.get('servicePlans') or []]} for s in items]
    return rec('skus', data={'items': out})


def c_securescore(g):
    d = g.get('/v1.0/security/secureScores?$top=30')
    hist = [{'date': (x.get('createdDateTime') or '')[:10], 'current': x.get('currentScore'), 'max': x.get('maxScore')} for x in d.get('value') or []]
    s = (d.get('value') or [{}])[0]
    return rec('securescore', data={'history': hist, 'average': (s.get('averageComparativeScores') or []), 'current': s.get('currentScore'), 'max': s.get('maxScore'), 'date': s.get('createdDateTime'), 'licensed_users': s.get('licensedUserCount'), 'enabled_services': s.get('enabledServices') or [],
                                         'controls': [{'name': x.get('controlName'), 'category': x.get('controlCategory'), 'score': x.get('score'), 'state': x.get('implementationStatus') or ''} for x in (s.get('controlScores') or [])]})


def c_audit(g):
    out = {'directory_audit': False, 'sign_ins': False, 'notes': []}
    try:
        out['directory_audit'] = bool(g.get('/v1.0/auditLogs/directoryAudits?$top=1').get('value'))
    except GraphError as e:
        out['notes'].append('directoryAudits: ' + e.message)
    try:
        out['sign_ins'] = bool(g.get('/v1.0/auditLogs/signIns?$top=1').get('value'))
    except GraphError as e:
        out['notes'].append('signIns: ' + e.message)
    st = 'ok' if (out['directory_audit'] or out['sign_ins']) else 'unavailable'
    return rec('audit', st, out, error='; '.join(out['notes']) if st != 'ok' else '')


def c_spo(g):
    return rec('spo', data=g.get('/v1.0/admin/sharepoint/settings'))


def c_groups(g):
    """Transitive members of groups that hold a privileged role, so access given through groups is not missed."""
    ra = ((getattr(g, 'facts', {}).get('role_assign') or {}).get('data') or {}).get('items') or []
    gr = {}
    for x in ra:
        if x['type'] == 'group' and x['privileged']:
            gr.setdefault(x['id'], {'name': x['name'], 'roles': set()})['roles'].add(x['role'])
    out, trunc = [], len(gr) > 50
    for gid, info in list(gr.items())[:50]:
        try:
            mem, t2 = g.pages(f'/v1.0/groups/{gid}/transitiveMembers?$select=id,displayName,userPrincipalName,userType&$top=999', max_pages=10)
        except GraphError as e:
            out.append({'group': info['name'], 'group_id': gid, 'roles': sorted(info['roles']), 'error': e.message})
            continue
        out.append({'group': info['name'], 'group_id': gid, 'roles': sorted(info['roles']), 'truncated': t2,
                    'members': [{'id': m.get('id'), 'upn': m.get('userPrincipalName'), 'type': (m.get('@odata.type') or '').rsplit('.', 1)[-1], 'user_type': m.get('userType')} for m in mem]})
    return rec('groups', 'partial' if trunc or any(x.get('truncated') or x.get('error') for x in out) else 'ok', {'items': out, 'groups_total': len(gr)}, truncated=trunc)


def c_groups_inv(g):
    base = "/v1.0/groups?$filter=groupTypes/any(c:c eq 'Unified')&$count=true&$select=id,displayName,visibility,createdDateTime,resourceProvisioningOptions&$expand=owners($select=id)&$top="
    try:
        items, trunc = g.pages(base + '100')
    except GraphError as e:
        if e.kind != 'unavailable':
            raise
        items, trunc = g.pages(base + '20')
    out = [{'id': x.get('id'), 'name': x.get('displayName'), 'visibility': x.get('visibility'), 'created': x.get('createdDateTime'), 'team': 'Team' in (x.get('resourceProvisioningOptions') or []), 'owners': len(x.get('owners') or [])} for x in items]
    return rec('groups_inv', 'partial' if trunc else 'ok', {'items': out}, truncated=trunc)


def c_alerts(g):
    items, trunc = g.pages('/v1.0/security/alerts_v2?$top=100', max_pages=5)
    out = [{'sev': a.get('severity'), 'status': a.get('status'), 'created': a.get('createdDateTime'), 'assigned': bool(a.get('assignedTo')), 'service': a.get('serviceSource'), 'title': (a.get('title') or '')[:80]} for a in items]
    return rec('alerts', 'partial' if trunc else 'ok', {'items': out}, truncated=trunc, window='Most recent 500 alerts')


def _doh(name, typ='TXT'):
    import urllib.parse, urllib.request
    req = urllib.request.Request('https://cloudflare-dns.com/dns-query?name=' + urllib.parse.quote(name) + '&type=' + typ, headers={'Accept': 'application/dns-json'})
    with urllib.request.urlopen(req, timeout=15) as r:
        d = json.loads(r.read())
    return [a.get('data', '').strip('"').replace('" "', '') for a in d.get('Answer') or []], d.get('Status')


def c_dns(g):
    """SPF / DMARC / MX of each verified domain from public DNS (DNS-over-HTTPS). No tenant access is used."""
    doms = [d for d in (((getattr(g, 'facts', {}).get('org') or {}).get('data') or {}).get('domains') or []) if not d.endswith('.onmicrosoft.com')][:40]
    if not doms:
        return rec('dns', 'unavailable', error='No verified domains known (the organisation collector must succeed first).')
    out = []
    for d in doms:
        try:
            txt, _ = _doh(d)
            dm, _ = _doh('_dmarc.' + d)
            mx, _ = _doh(d, 'MX')
        except Exception as e:
            out.append({'domain': d, 'error': type(e).__name__ + ': ' + str(e)[:100]})
            continue
        out.append({'domain': d, 'spf': [t for t in txt if t.lower().startswith('v=spf1')], 'dmarc': [t for t in dm if t.lower().startswith('v=dmarc1')], 'mx': mx})
    bad = [x for x in out if x.get('error')]
    return rec('dns', 'error' if len(bad) == len(out) else ('partial' if bad else 'ok'), {'items': out}, error=bad[0]['error'] if len(bad) == len(out) else '')


def c_ss_profiles(g):
    items, trunc = g.pages('/v1.0/security/secureScoreControlProfiles', max_pages=10)
    out = [{'id': x.get('id'), 'title': x.get('title'), 'category': x.get('controlCategory'), 'service': x.get('service'), 'max': x.get('maxScore'), 'rank': x.get('rank'), 'tier': x.get('tier'),
            'user_impact': x.get('userImpact'), 'cost': x.get('implementationCost'), 'deprecated': bool(x.get('deprecated'))} for x in items]
    return rec('ss_profiles', 'partial' if trunc else 'ok', {'items': out}, truncated=trunc)


def c_incidents(g):
    items, trunc = g.pages('/v1.0/security/incidents?$top=50', max_pages=10)
    out = [{'id': x.get('id'), 'name': x.get('displayName'), 'status': x.get('status'), 'severity': x.get('severity'), 'created': x.get('createdDateTime'), 'updated': x.get('lastUpdateDateTime'),
            'assigned': x.get('assignedTo') or ''} for x in items]
    return rec('incidents', 'partial' if trunc else 'ok', {'items': out}, truncated=trunc)


def c_mdi(g):
    items, trunc = g.pages('/v1.0/security/identities/sensors')
    out = [{'name': x.get('displayName') or x.get('id'), 'health': x.get('healthStatus'), 'type': x.get('sensorType'), 'domain': x.get('domainName'), 'deployment': x.get('deploymentStatus')} for x in items]
    return rec('mdi', 'partial' if trunc else 'ok', {'items': out}, truncated=trunc)


def c_ent_pkgs(g):
    items, trunc = g.pages('/v1.0/identityGovernance/entitlementManagement/accessPackages')
    return rec('ent_pkgs', 'partial' if trunc else 'ok', {'items': [{'id': x.get('id'), 'name': x.get('displayName'), 'hidden': bool(x.get('isHidden')), 'created': x.get('createdDateTime')} for x in items]}, truncated=trunc)


def c_lifecycle(g):
    items, trunc = g.pages('/v1.0/identityGovernance/lifecycleWorkflows/workflows')
    return rec('lifecycle', 'partial' if trunc else 'ok', {'items': [{'id': x.get('id'), 'name': x.get('displayName'), 'category': x.get('category'), 'enabled': bool(x.get('isEnabled')),
                                                                       'scheduled': bool(x.get('isSchedulingEnabled'))} for x in items]}, truncated=trunc)


def c_agreements(g):
    items, trunc = g.pages('/v1.0/identityGovernance/termsOfUse/agreements')
    return rec('agreements', 'partial' if trunc else 'ok', {'items': [{'id': x.get('id'), 'name': x.get('displayName'), 'reaccept': x.get('userReacceptRequiredFrequency'), 'per_device': bool(x.get('isPerDeviceAcceptanceRequired'))} for x in items]}, truncated=trunc)


def c_ediscovery(g):
    items, trunc = g.pages('/v1.0/security/cases/ediscoveryCases')
    return rec('ediscovery', 'partial' if trunc else 'ok', {'items': [{'id': x.get('id'), 'name': x.get('displayName'), 'status': x.get('status'), 'created': x.get('createdDateTime'), 'modified': x.get('lastModifiedDateTime')} for x in items]}, truncated=trunc)


def c_attack_sim(g):
    items, trunc = g.pages('/v1.0/security/attackSimulation/simulations?$top=100', max_pages=5)
    return rec('attack_sim', 'partial' if trunc else 'ok', {'items': [{'name': x.get('displayName'), 'status': x.get('status'), 'technique': x.get('attackTechnique'), 'created': x.get('createdDateTime'), 'launched': x.get('launchDateTime'), 'completed': x.get('completionDateTime')} for x in items]}, truncated=trunc)


def c_retention_labels(g):
    items, trunc = g.pages('/v1.0/security/labels/retentionLabels?$top=100', max_pages=5)
    return rec('retention_labels', 'partial' if trunc else 'ok', {'items': [{'name': x.get('displayName'), 'days': x.get('retentionDuration', {}).get('days') if isinstance(x.get('retentionDuration'), dict) else None, 'action': x.get('actionAfterRetentionPeriod'),
                                                                                 'trigger': x.get('retentionTrigger'), 'record': (x.get('behaviorDuringRetentionPeriod') or '')} for x in items]}, truncated=trunc)


def c_sens_labels(g):
    items, trunc = g.pages('/v1.0/security/dataSecurityAndGovernance/sensitivityLabels', max_pages=5)
    return rec('sens_labels', 'partial' if trunc else 'ok', {'items': [{'name': x.get('name') or x.get('displayName'), 'active': x.get('isActive'), 'parent': bool(x.get('parent')), 'scope': x.get('contentFormats') or x.get('applicableTo') or ''} for x in items]}, truncated=trunc)


def c_app_protection(g):
    out = []
    for kind, path in (('iOS', 'iosManagedAppProtections'), ('Android', 'androidManagedAppProtections')):
        items, _ = g.pages('/v1.0/deviceAppManagement/' + path + '?$top=100', max_pages=3)
        out += [{'platform': kind, 'name': x.get('displayName'), 'pin': bool(x.get('pinRequired')), 'encrypt': x.get('encryptAppData') if kind == 'Android' else None, 'block_backup': bool(x.get('dataBackupBlocked')),
                 'clipboard': x.get('allowedOutboundClipboardSharingLevel'), 'managed_browser': bool(x.get('managedBrowserToOpenLinksRequired')), 'wipe_days': x.get('periodOfflineBeforeWipeIsEnforced')} for x in items]
    return rec('app_protection', data={'items': out})


def c_copilot_usage(g):
    d = g.get("/v1.0/copilot/reports/getMicrosoft365CopilotUsageUserDetail(period='D30')?$format=application/json")
    rows = d.get('value') or []
    return rec('copilot_usage', data={'items': [{'last_activity': x.get('lastActivityDate'), 'upn': x.get('userPrincipalName')} for x in rows[:20000]]}, window='Last 30 days')


def c_ent_devices(g):
    items, trunc = g.pages('/v1.0/devices?$select=id,displayName,accountEnabled,approximateLastSignInDateTime,operatingSystem,trustType,isManaged,isCompliant&$top=999', max_pages=20)
    return rec('ent_devices', 'partial' if trunc else 'ok', {'items': [{'id': x.get('id'), 'name': x.get('displayName'), 'enabled': x.get('accountEnabled'), 'last': x.get('approximateLastSignInDateTime'), 'os': x.get('operatingSystem'),
                                                                        'trust': x.get('trustType'), 'managed': x.get('isManaged')} for x in items]}, truncated=trunc)


def c_authm(g):
    d = g.get('/v1.0/policies/authenticationMethodsPolicy')
    return rec('authm', data={'methods': {x.get('id'): x.get('state') for x in d.get('authenticationMethodConfigurations') or []}, 'registration_campaign': (d.get('registrationEnforcement') or {}).get('authenticationMethodsRegistrationCampaign', {}).get('state')})


def c_xtap(g):
    d = g.get('/v1.0/policies/crossTenantAccessPolicy/default')

    def tgt(x):
        return {'access': (x or {}).get('accessType'), 'targets': [t.get('target') for t in ((x or {}).get('targets') or [])]}
    return rec('xtap', data={'b2b_in_users': tgt((d.get('b2bCollaborationInbound') or {}).get('usersAndGroups')), 'b2b_in_apps': tgt((d.get('b2bCollaborationInbound') or {}).get('applications')),
                             'b2b_out_users': tgt((d.get('b2bCollaborationOutbound') or {}).get('usersAndGroups')), 'trust': d.get('inboundTrust') or {}})


def c_intune_cfg(g):
    cfg, _ = g.pages('/v1.0/deviceManagement/deviceConfigurations?$top=200', max_pages=3)
    out = {'profiles': [{'name': x.get('displayName'), 'type': (x.get('@odata.type') or '').rsplit('.', 1)[-1]} for x in cfg]}
    for key, path in (('autopilot', 'windowsAutopilotDeploymentProfiles'), ('enrolment', 'deviceEnrollmentConfigurations')):
        try:
            items, _ = g.pages('/v1.0/deviceManagement/' + path + '?$top=100', max_pages=2)
            out[key] = [{'name': x.get('displayName'), 'type': (x.get('@odata.type') or '').rsplit('.', 1)[-1]} for x in items]
        except GraphError as e:
            if e.kind not in ('denied', 'unavailable'):
                raise
            out[key] = None
    return rec('intune_cfg', data=out)


def c_usage(g):
    items, trunc = g.pages("/v1.0/reports/getOffice365ActiveUserDetail(period='D30')?$format=application/json", max_pages=40)
    keys = (('Exchange', 'hasExchangeLicense', 'exchangeLastActivityDate'), ('OneDrive', 'hasOneDriveLicense', 'oneDriveLastActivityDate'), ('SharePoint', 'hasSharePointLicense', 'sharePointLastActivityDate'),
            ('Teams', 'hasTeamsLicense', 'teamsLastActivityDate'))
    out = {}
    for name, has, last in keys:
        lic = [x for x in items if x.get(has) and not x.get('isDeleted')]
        out[name] = {'licensed': len(lic), 'inactive': sum(1 for x in lic if not x.get(last))}
    return rec('usage', 'partial' if trunc else 'ok', {'services': out, 'users': len(items)}, truncated=trunc, window='Last 30 days')


def c_svc_health(g):
    items, trunc = g.pages("/v1.0/admin/serviceAnnouncement/issues?$filter=isResolved eq false&$top=100", max_pages=3)
    return rec('svc_health', 'partial' if trunc else 'ok', {'items': [{'id': x.get('id'), 'title': x.get('title'), 'service': x.get('service'), 'class': x.get('classification'), 'status': x.get('status'), 'start': x.get('startDateTime')} for x in items]}, truncated=trunc)


COLLECTORS = [('org', c_org), ('users', c_users), ('mfa', c_mfa), ('ca', c_ca), ('authz', c_authz), ('secdef', c_secdef), ('role_assign', c_role_assign), ('role_elig', c_role_elig), ('access_reviews', c_access_reviews),
              ('apps', c_apps), ('grants', c_grants), ('devices', c_devices), ('compliance', c_compliance), ('skus', c_skus), ('securescore', c_securescore), ('audit', c_audit), ('spo', c_spo), ('groups', c_groups), ('groups_inv', c_groups_inv), ('alerts', c_alerts), ('dns', c_dns),
              ('ss_profiles', c_ss_profiles), ('incidents', c_incidents), ('mdi', c_mdi), ('ent_pkgs', c_ent_pkgs), ('lifecycle', c_lifecycle), ('agreements', c_agreements), ('ediscovery', c_ediscovery), ('attack_sim', c_attack_sim), ('retention_labels', c_retention_labels), ('sens_labels', c_sens_labels), ('app_protection', c_app_protection), ('copilot_usage', c_copilot_usage), ('ent_devices', c_ent_devices), ('authm', c_authm), ('xtap', c_xtap), ('intune_cfg', c_intune_cfg), ('usage', c_usage), ('svc_health', c_svc_health)]


def run_one(key, fn, g):
    """Run one collector. Never raises except on cancellation: failures become a classified record."""
    try:
        return fn(g)
    except Cancelled:
        raise
    except GraphError as e:
        return rec(key, {'denied': 'denied', 'unavailable': 'unavailable'}.get(e.kind, 'error'), error=e.message, http=e.http)
    except Exception as e:  # a bug must show as an error, not as a pass
        return rec(key, 'error', error=type(e).__name__ + ': ' + str(e)[:160])


def register_extra(extra):
    have = {k for k, _ in COLLECTORS}
    COLLECTORS.extend(x for x in extra if x[0] not in have)


try:  # m365_deep registers its collectors; harmless when it is imported first
    import m365_deep as _deep
    register_extra(getattr(_deep, 'DEEP_COLLECTORS', []))
except ImportError:
    pass
