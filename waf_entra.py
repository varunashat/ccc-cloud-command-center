"""Microsoft Entra ID checks for the assessment, read-only through Microsoft Graph with the signed-in user's own delegated access.
The user needs an Entra role in the customer directory (Global Reader, or Security Reader plus Reports Reader). This module never writes."""
import datetime as dt
import json
import sys
import urllib.request
import urllib.parse

GRAPH = 'https://graph.microsoft.com'
SCOPE = [GRAPH + '/.default']
GA = '62e90394-69f5-4237-9190-012177145e10'
ROLE_HINT = 'Global Reader (or Security Reader + Reports Reader) in Microsoft Entra ID'
CHECKS = [  # key, label, path, role
    ('org', 'Directory basics', '/v1.0/organization?$select=id,displayName', 'Any directory member'),
    ('roles', 'Admin role members', '/v1.0/directoryRoles?$select=id,displayName,roleTemplateId', 'Global Reader or Directory Readers'),
    ('ca', 'Conditional Access policies', '/v1.0/identity/conditionalAccess/policies', 'Security Reader, Global Reader or Conditional Access Administrator'),
    ('secdef', 'Security defaults', '/v1.0/policies/identitySecurityDefaultsEnforcementPolicy', 'Security Reader or Global Reader'),
    ('mfa', 'MFA registration', '/v1.0/reports/authenticationMethods/userRegistrationDetails?$top=999&$select=userPrincipalName,isMfaRegistered,isAdmin,userType', 'Reports Reader, Security Reader or Global Reader'),
    ('guests', 'Guest accounts', "/v1.0/users?$filter=userType eq 'Guest'&$count=true&$top=1&$select=id", 'Global Reader or Directory Readers'),
    ('apps', 'App registrations and secrets', '/v1.0/applications?$select=id,displayName,passwordCredentials&$top=999', 'Global Reader or Application Administrator'),
    ('authz', 'Tenant user and guest settings', '/v1.0/policies/authorizationPolicy', 'Global Reader or Security Reader'),
]


def _srv():
    s = sys.modules.get('__main__')
    return s if hasattr(s, 'msal_app') else sys.modules.get('server_app')


def token(user, tenant):
    srv = _srv()
    a, cache = srv.msal_app(user, tenant or 'organizations')
    accts = [x for x in a.get_accounts() if x.get('username', '').lower() == user.lower()]
    if not accts:
        raise ValueError('Your sign-in has expired. Sign out and sign in again.')
    r = a.acquire_token_silent(SCOPE, account=accts[0])
    srv.save_cache(user, cache)
    if not r or 'access_token' not in r:
        raise ValueError('Microsoft Graph access was refused: ' + str((r or {}).get('error_description', ''))[:200])
    return r['access_token']


def get(tok, path, timeout=25):
    """GET only, Microsoft Graph only, relative paths only."""
    if not path.startswith('/v1.0/') or '..' in path:
        raise ValueError('Path not allowed.')
    req = urllib.request.Request(GRAPH + path, headers={'Authorization': 'Bearer ' + tok, 'ConsistencyLevel': 'eventual', 'Accept': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        body = ''
        try:
            body = json.loads(e.read()).get('error', {}).get('message', '')
        except Exception:
            pass
        raise PermissionError(f'HTTP {e.code}: {body[:140]}')


def pages(tok, path, limit=6):
    out, url = [], path
    for _ in range(limit):
        d = get(tok, url)
        out += d.get('value', [])
        nxt = d.get('@odata.nextLink')
        if not nxt:
            break
        url = nxt.replace(GRAPH, '')
    return out


def verify(user, tenant):
    try:
        tok = token(user, tenant)
    except Exception as e:
        return [{'source': 'Microsoft Entra ID: ' + lbl, 'ok': False, 'detail': str(e)[:140], 'role': role, 'entra': True} for _k, lbl, _p, role in CHECKS]
    out = []
    for _k, lbl, path, role in CHECKS:
        try:
            get(tok, path)
            out.append({'source': 'Microsoft Entra ID: ' + lbl, 'ok': True, 'detail': '', 'role': role, 'entra': True})
        except Exception as e:
            out.append({'source': 'Microsoft Entra ID: ' + lbl, 'ok': False, 'detail': str(e)[:140], 'role': role, 'entra': True})
    return out


def collect(user, tenant):
    """{ok: bool, parts: {key: data}, failed: {key: reason}}"""
    res = {'ok': False, 'parts': {}, 'failed': {}}
    try:
        tok = token(user, tenant)
    except Exception as e:
        res['failed']['token'] = str(e)[:200]
        return res
    def part(key, fn):
        try:
            res['parts'][key] = fn()
        except Exception as e:
            res['failed'][key] = str(e)[:160]
    part('ca', lambda: pages(tok, '/v1.0/identity/conditionalAccess/policies'))
    part('secdef', lambda: get(tok, '/v1.0/policies/identitySecurityDefaultsEnforcementPolicy'))
    part('authz', lambda: get(tok, '/v1.0/policies/authorizationPolicy'))
    part('mfa', lambda: pages(tok, dict((k, p) for k, _l, p, _r in CHECKS)['mfa'], 8))
    part('apps', lambda: pages(tok, dict((k, p) for k, _l, p, _r in CHECKS)['apps'], 4))
    part('guests', lambda: get(tok, dict((k, p) for k, _l, p, _r in CHECKS)['guests']).get('@odata.count', 0))

    def admins():
        roles = {r['roleTemplateId']: r for r in get(tok, '/v1.0/directoryRoles?$select=id,displayName,roleTemplateId').get('value', [])}
        out = {}
        for tid, r in roles.items():
            if r['displayName'] in ('Global Administrator', 'Privileged Role Administrator', 'Security Administrator', 'Exchange Administrator', 'User Administrator', 'Application Administrator', 'Conditional Access Administrator'):
                out[r['displayName']] = get(tok, f"/v1.0/directoryRoles/{r['id']}/members?$select=id,displayName,userPrincipalName,userType").get('value', [])
        return out
    part('admins', admins)
    res['ok'] = bool(res['parts'])
    return res


def findings(R, ent, now=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    P = ent.get('parts', {})
    it = lambda name, typ, detail: {'name': name, 'type': typ, 'rg': '', 'sub': '', 'location': '', 'detail': detail, 'saving': 0, 'id': ''}
    mfa = {str(m.get('userPrincipalName', '')).lower(): m for m in P.get('mfa', [])}
    admins = P.get('admins', {})
    ga = admins.get('Global Administrator', [])
    if 'admins' in P:
        if len(ga) > 5:
            R.add('Security', 'Entra ID', 'High', 'More than 5 Global Administrators', [it(f'{len(ga)} Global Administrators', 'role', ', '.join(str(x.get('userPrincipalName') or x.get('displayName')) for x in ga[:12]))],
                  'Keep 2 to 4 Global Administrators. Use narrower roles and Privileged Identity Management (eligible, time-limited) for the rest.', False, '', None)
        if 0 < len(ga) < 2:
            R.add('Reliability', 'Entra ID', 'Medium', 'Only one Global Administrator (no break-glass account)', [it('Global Administrator', 'role', 'A single admin is a lock-out and takeover risk.')],
                  'Create two cloud-only emergency-access accounts with long passwords, excluded from Conditional Access, monitored for any sign-in.', False, '', None)
        guest_admins = [x for lst in admins.values() for x in lst if _l(x.get('userType')) == 'guest']
        R.add('Security', 'Entra ID', 'High', 'Guest (external) accounts holding admin roles', [it(str(x.get('userPrincipalName') or x.get('displayName')), 'guest admin', 'External account has an administrator role.') for x in guest_admins[:50]],
              'Remove admin roles from guest accounts or replace them with named internal admins.', False, '', None)
        nomfa_admin = []
        for role, lst in admins.items():
            for x in lst:
                m = mfa.get(_l(x.get('userPrincipalName')))
                if m is not None and not m.get('isMfaRegistered'):
                    nomfa_admin.append(it(str(x.get('userPrincipalName')), role, f'{role} has no MFA method registered.'))
        R.add('Security', 'Entra ID', 'High', 'Administrators with no MFA registered', nomfa_admin[:100], 'Require MFA for every admin (Conditional Access) and register phishing-resistant methods (FIDO2 or Authenticator).', False, '', None)
    ca = P.get('ca')
    sec_on = bool((P.get('secdef') or {}).get('isEnabled'))
    if ca is not None:
        enabled = [p for p in ca if _l(p.get('state')) == 'enabled']
        mfa_pol = [p for p in enabled if 'mfa' in [_l(x) for x in ((p.get('grantControls') or {}).get('builtInControls') or [])] or (p.get('grantControls') or {}).get('authenticationStrength')]
        if not enabled and not sec_on:
            R.add('Security', 'Entra ID', 'High', 'No MFA enforcement: no enabled Conditional Access policy and security defaults are off', [it('Tenant', 'Conditional Access', f'{len(ca)} policy(ies) exist, none enabled; security defaults are off.')],
                  'Turn on security defaults, or create Conditional Access policies that require MFA for admins and all users.', False, '', None)
        elif enabled and not mfa_pol:
            R.add('Security', 'Entra ID', 'High', 'Conditional Access exists but no enabled policy requires MFA', [it('Tenant', 'Conditional Access', f'{len(enabled)} enabled policies, none require MFA.')], 'Add a policy that requires MFA for admins and all users.', False, '', None)
        legacy = [p for p in enabled if _l((p.get('grantControls') or {}).get('operator')) != 'x' and 'block' in [_l(x) for x in ((p.get('grantControls') or {}).get('builtInControls') or [])]
                  and {'exchangeactivesync', 'other'} & {_l(x) for x in ((p.get('conditions') or {}).get('clientAppTypes') or [])}]
        if not legacy and not sec_on:
            R.add('Security', 'Entra ID', 'Medium', 'Legacy authentication is not blocked', [it('Tenant', 'Conditional Access', 'No policy blocks legacy protocols (IMAP, POP, SMTP basic auth) that bypass MFA.')], 'Block legacy authentication with a Conditional Access policy.', False, '', None)
        report_only = [p for p in ca if _l(p.get('state')) == 'enabledforreportingbutnotenforced']
        R.add('Security', 'Entra ID', 'Low', 'Conditional Access policies in report-only mode (not enforced)', [it(p.get('displayName') or p.get('id'), 'policy', 'Report-only: logs the effect but does not enforce.') for p in report_only[:30]],
              'Review the report-only results and switch the policy to On when ready.', False, '', len(ca))
    if P.get('mfa'):
        users = [m for m in P['mfa'] if _l(m.get('userType')) != 'guest']
        unreg = [m for m in users if not m.get('isMfaRegistered')]
        if users and len(unreg) / len(users) > 0.1:
            R.add('Security', 'Entra ID', 'Medium', f'Users with no MFA method registered ({len(unreg)} of {len(users)})', [it(str(m.get('userPrincipalName')), 'user', 'No MFA registered.') for m in unreg[:100]],
                  'Run a registration campaign and enforce MFA through Conditional Access.', False, '', len(users))
    g = P.get('guests')
    if isinstance(g, int) and g > 0:
        R.add('Security', 'Entra ID', 'Low', f'Guest accounts in the directory: {g}', [it('Guests', 'user', f'{g} external accounts. Review who still needs access.')], 'Run an access review on guests and remove stale ones.', False, '', None)
    soon, expired, long_ = [], [], []
    for app in P.get('apps', []):
        for c in app.get('passwordCredentials') or []:
            end = c.get('endDateTime')
            if not end:
                continue
            try:
                e = dt.datetime.fromisoformat(end.replace('Z', '+00:00'))
            except Exception:
                continue
            nm = app.get('displayName') or app.get('id')
            if e < now:
                expired.append(it(nm, 'app secret', f"Secret expired {e.date()}."))
            elif e < now + dt.timedelta(days=30):
                soon.append(it(nm, 'app secret', f"Secret expires {e.date()}."))
            elif e > now + dt.timedelta(days=730):
                long_.append(it(nm, 'app secret', f"Secret valid until {e.date()} (over 2 years)."))
    R.add('Reliability', 'Entra ID', 'Medium', 'App secrets expiring in the next 30 days (outage risk)', soon[:100], 'Rotate the secret or move the app to a managed identity or certificate.', False, '', None)
    R.add('Security', 'Entra ID', 'Low', 'Expired app secrets left on app registrations', expired[:100], 'Delete expired secrets and unused app registrations.', False, '', None)
    R.add('Security', 'Entra ID', 'Medium', 'Long-lived app secrets (valid over 2 years)', long_[:100], 'Shorten secret lifetime to 6 to 12 months, or use certificates or managed identities.', False, '', None)
    az = P.get('authz') or {}
    if _l(az.get('allowInvitesFrom')) == 'everyone':
        R.add('Security', 'Entra ID', 'Medium', 'Anyone, including guests, can invite external users', [it('Tenant', 'external collaboration', 'Guest invitations are allowed for everyone.')], 'Limit invitations to admins and the Guest Inviter role.', False, '', None)
    if (az.get('defaultUserRolePermissions') or {}).get('allowedToCreateApps'):
        R.add('Security', 'Entra ID', 'Low', 'Every user can register applications', [it('Tenant', 'user settings', 'Default users can create app registrations.')], 'Turn off user app registration; use an admin or developer role.', False, '', None)
    if any('legacy' in _l(x) for x in az.get('permissionGrantPolicyIdsAssignedToDefaultUserRole') or []):
        R.add('Security', 'Entra ID', 'Medium', 'Users can consent to any app (illicit consent risk)', [it('Tenant', 'user settings', 'Users may grant apps access to company data.')], 'Restrict user consent to verified publishers and low-risk permissions, with an admin consent workflow.', False, '', None)


def _l(x):
    return str(x or '').lower()


def access_request(user, tenant, failed):
    """Plain-text request the operator can send to the customer's admin."""
    lines = [f'Hello, we are running a read-only Azure and Microsoft Entra ID health assessment for your organisation (directory {tenant}).',
             f'Please give this account the roles below. They are read-only; nothing in your tenant is changed.', f'Account: {user}', '']
    seen = set()
    for f in failed:
        if f['role'] not in seen:
            seen.add(f['role']); lines.append(f"- {f['role']}  (needed for: {f['source']})")
    lines += ['', 'Microsoft Entra roles: Entra admin centre > Roles and administrators > Global Reader > Add assignments.',
              'Azure roles: Azure portal > Subscription > Access control (IAM) > Add role assignment (Reader, Security Reader, Cost Management Reader, Monitoring Reader).',
              'Please remove the assignments when the assessment is complete.']
    return '\n'.join(lines)
