"""Real read-only collectors for the Microsoft 365 assessment. Each returns a fact record:
{status: ok | partial | denied | unavailable | error, data, collected_at, endpoint, http, error, truncated, window}.
A collector that did not return ok is never treated as a clean result; the rules report it as NOT ASSESSED with the reason."""
import m365_catalog as cat
from m365_graph import Cancelled, Graph, GraphError, now

PRIV_ROLES = {  # built-in role template ids treated as privileged
    '62e90394-69f5-4237-9190-012177145e10': 'Global Administrator', 'e8611ab8-c189-46e8-94e1-60213ab1f814': 'Privileged Role Administrator', '194ae4cb-b126-40b2-bd5b-6091b380977d': 'Security Administrator',
    '29232cdf-9323-42fd-ade2-1d097af3e4de': 'Exchange Administrator', 'f28a1f50-f6e7-4571-818b-6a12f2af6b6c': 'SharePoint Administrator', 'fe930be7-5e62-47db-91af-98c3a49a38b1': 'User Administrator',
    'b1be1c3e-b65d-4f19-8427-f6fa0d97feb9': 'Conditional Access Administrator', '9b895d92-2cd3-44c7-9d02-a6ac2d5ea5c3': 'Application Administrator', '158c047a-c907-4556-b7ef-446551a6b5f7': 'Cloud Application Administrator',
    'c4e39bd9-1100-46d3-8c65-fb160da0071f': 'Authentication Administrator', '7be44c8a-adaf-4e2a-84d6-ab2649e08a13': 'Privileged Authentication Administrator', '3a2c62db-5318-420d-8d74-23affee5d9d5': 'Intune Administrator',
    '729827e3-9c14-49f7-bb1b-9608f156bbb8': 'Helpdesk Administrator', '8ac3fc64-6eca-42ea-9e69-59f4c7b60eb2': 'Hybrid Identity Administrator'}
HIGH_RISK_APP_ROLES = {  # Microsoft Graph application permission ids that allow broad write or tenant control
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
                    'exc_groups': u.get('excludeGroups') or [], 'inc_roles': u.get('includeRoles') or [], 'exc_roles': u.get('excludeRoles') or [], 'inc_apps': a.get('includeApplications') or [],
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
    items, trunc = g.pages('/v1.0/deviceManagement/managedDevices?$select=id,deviceName,operatingSystem,osVersion,complianceState,isEncrypted,lastSyncDateTime,managedDeviceOwnerType,managementAgent&$top=500')
    out = [{'id': d.get('id'), 'name': d.get('deviceName'), 'os': d.get('operatingSystem'), 'osv': d.get('osVersion'), 'state': d.get('complianceState'), 'enc': d.get('isEncrypted'), 'sync': d.get('lastSyncDateTime'),
            'owner': d.get('managedDeviceOwnerType')} for d in items]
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
    d = g.get('/v1.0/security/secureScores?$top=1')
    s = (d.get('value') or [{}])[0]
    return rec('securescore', data={'current': s.get('currentScore'), 'max': s.get('maxScore'), 'date': s.get('createdDateTime'), 'licensed_users': s.get('licensedUserCount'), 'enabled_services': s.get('enabledServices') or []})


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


COLLECTORS = [('org', c_org), ('users', c_users), ('mfa', c_mfa), ('ca', c_ca), ('authz', c_authz), ('secdef', c_secdef), ('role_assign', c_role_assign), ('role_elig', c_role_elig), ('access_reviews', c_access_reviews),
              ('apps', c_apps), ('grants', c_grants), ('devices', c_devices), ('compliance', c_compliance), ('skus', c_skus), ('securescore', c_securescore), ('audit', c_audit), ('spo', c_spo)]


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
