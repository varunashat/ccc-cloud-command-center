"""Deterministic, versioned rules. A rule reads only collected facts and returns an observation; it never calls a model and never guesses.
A collector that is not ok/partial makes every control that depends on it NOT ASSESSED with the reason (never a pass). Result and evidence type are kept separate.
Results: passed | gap | not_applicable | not_assessed.  Evidence types: configuration | activity | customer_stated | tested."""
import datetime as dt
import m365_catalog as cat

import re

RULESET_VERSION = '2026.12.1'
STALE_DAYS = 90
GA_MIN, GA_MAX = 2, 5
CAP = 200


def _d(s):
    try:
        return dt.datetime.fromisoformat(str(s).replace('Z', '+00:00'))
    except Exception:
        return None


def _age(s, ref):
    d = _d(s)
    return (ref - d).days if d else None


def _items(f, k):
    return ((f.get(k) or {}).get('data') or {}).get('items') or []


def R(result, observed, ev='configuration', num=None, den=None, items=None, impact='', rec='', extra=None):
    o = {'result': result, 'evidence_type': ev, 'observed': observed, 'numerator': num, 'denominator': den, 'items': (items or [])[:CAP], 'items_total': len(items or []), 'impact': impact, 'recommendation': rec}
    o.update(extra or {})
    return o


def pct(a, b):
    return round(100 * a / b, 1) if b else None


def users_members(f):
    return [u for u in _items(f, 'users') if u['type'] == 'Member' and u['enabled']]


def r_org_attribution(f, ref):
    m = users_members(f)
    n = sum(1 for u in m if u['company'] or u['dept'])
    p = pct(n, len(m))
    un = [u['upn'] for u in m if not (u['company'] or u['dept'])]
    if not m:
        return R('not_applicable', 'No enabled member users returned.')
    return R('passed' if p >= 90 else 'gap', f'{n} of {len(m)} enabled members ({p}%) carry a company name or department.', num=n, den=len(m), items=un,
             impact='Without subsidiary attribution the group view cannot be split by subsidiary.', rec='Populate companyName per user, or supply a subsidiary mapping per group.')


def r_org_facts(f, ref):
    o = f['org']['data']
    return R('passed', f"Tenant {o.get('name')}: {len(o.get('domains') or [])} verified domains. Single tenant observed; multi-tenant status of other subsidiaries must be confirmed by the customer.", ev='configuration',
             extra={'info': o})


def r_mfa_admins(f, ref):
    a = [x for x in _items(f, 'mfa') if x['admin']]
    bad = [x['upn'] for x in a if not x['mfa']]
    if not a:
        return R('not_assessed', 'The registration report returned no administrator rows.')
    return R('passed' if not bad else 'gap', f'{len(a) - len(bad)} of {len(a)} administrators have MFA registered.', num=len(a) - len(bad), den=len(a), items=bad,
             impact='An administrator without MFA is a single-password path to full tenant control.', rec='Register MFA for every administrator and enforce it with Conditional Access.')


def r_mfa_users(f, ref):
    a = [x for x in _items(f, 'mfa') if x['type'] != 'guest']
    bad = [x['upn'] for x in a if not x['mfa']]
    p = pct(len(a) - len(bad), len(a))
    return R('passed' if p is not None and p >= 95 else 'gap', f'{len(a) - len(bad)} of {len(a)} member users ({p}%) have MFA registered. Registration is not enforcement.', num=len(a) - len(bad), den=len(a), items=bad,
             impact='Unregistered users cannot meet an MFA requirement and are the usual exclusion request.', rec='Run a registration campaign; then require MFA via Conditional Access.')


def _on(f):
    return [p for p in _items(f, 'ca') if p['state'] == 'enabled']


def r_legacy_auth(f, ref):
    ok = [p['name'] for p in _on(f) if 'All' in p['inc_users'] and 'block' in p['grant'] and set(p['client_apps']) & {'exchangeActiveSync', 'other'} and not set(p['client_apps']) & {'browser', 'mobileAppsAndDesktopClients'}]
    sd = (f.get('secdef') or {}).get('data', {}).get('isEnabled')
    if ok:
        return R('passed', f'Enabled policy blocks legacy authentication clients for all users: {", ".join(ok)}.', items=ok)
    if sd:
        return R('passed', 'Security defaults are on (they block legacy authentication).')
    return R('gap', 'No enabled policy blocking legacy authentication for all users was found, and security defaults are off.', impact='Legacy protocols bypass MFA.', rec='Create a Conditional Access policy that blocks legacy authentication clients.')


def r_guests_inactive(f, ref):
    u = _items(f, 'users')
    if not (f['users']['data'].get('sign_in_activity')):
        return R('not_assessed', 'Sign-in activity was not returned (needs AuditLog.Read.All and Entra ID P1 or P2).')
    g = [x for x in u if x['type'] == 'Guest']
    old = [x['upn'] for x in g if (_age(x['last_any'], ref) or 9999) > STALE_DAYS]
    return R('passed' if not old else 'gap', f'{len(old)} of {len(g)} guests show no sign-in for {STALE_DAYS} days or have never signed in.', ev='activity', num=len(g) - len(old), den=len(g), items=old,
             impact='Stale guests keep access to shared data without an owner.', rec='Run an access review on guests and remove those without a business owner.')


def r_members_inactive(f, ref):
    if not f['users']['data'].get('sign_in_activity'):
        return R('not_assessed', 'Sign-in activity was not returned (needs AuditLog.Read.All and Entra ID P1 or P2).')
    m = users_members(f)
    old = [x['upn'] for x in m if (_age(x['last_any'], ref) or 9999) > STALE_DAYS and (_age(x['created'], ref) or 0) > STALE_DAYS]
    return R('passed' if len(old) <= 0.02 * max(len(m), 1) else 'gap', f'{len(old)} of {len(m)} enabled members have no sign-in for {STALE_DAYS} days.', ev='activity', num=len(m) - len(old), den=len(m), items=old,
             impact='Leavers and unused accounts are a standing attack surface and wasted licences.', rec='Compare against HR leaver data, disable or remove confirmed leavers.')


def r_baseline(f, ref):
    sd = f['secdef']['data'].get('isEnabled')
    ca = [p for p in _on(f) if 'mfa' in p['grant'] or p['auth_strength']]
    if sd or ca:
        return R('passed', 'Security defaults are on.' if sd else f'{len(ca)} enabled Conditional Access policy requires MFA.')
    return R('gap', 'Security defaults are off and no enabled Conditional Access policy requires MFA.', impact='No baseline identity protection.', rec='Enable security defaults or enforce MFA with Conditional Access.')


def r_risk(f, ref):
    p = [x['name'] for x in _on(f) if x['sign_in_risk'] or x['user_risk']]
    return R('passed' if p else 'gap', f'{len(p)} enabled policies use sign-in or user risk.' if p else 'No enabled policy uses sign-in or user risk (needs Entra ID P2).', items=p,
             impact='Risky sign-ins are not challenged automatically.', rec='Add risk-based policies if licensed.')


def r_tenant(f, ref):
    a = f['authz']['data']
    d = a.get('defaultUserRolePermissions') or {}
    issues = []
    if d.get('allowedToCreateApps'):
        issues.append('Users can register applications.')
    if d.get('allowedToCreateTenants'):
        issues.append('Users can create tenants.')
    if (a.get('allowInvitesFrom') or '') == 'everyone':
        issues.append('Everyone, including guests, can invite guests.')
    if a.get('allowedToUseSSPR') is False:
        pass
    return R('passed' if not issues else 'gap', 'Tenant defaults restrict app registration, tenant creation and invitations.' if not issues else ' '.join(issues), items=issues,
             impact='Open defaults let any user create apps or invite external users.', rec='Restrict app registration and guest invitation to defined roles.')


def r_ca_inventory(f, ref):
    p = _items(f, 'ca')
    on = _on(f)
    rep = [x['name'] for x in p if x['state'] == 'enabledForReportingButNotEnforced']
    off = [x['name'] for x in p if x['state'] == 'disabled']
    obs = f'{len(p)} policies: {len(on)} enabled, {len(rep)} report-only, {len(off)} disabled.'
    return R('passed' if on else 'gap', obs, num=len(on), den=len(p), items=rep + off, impact='Report-only and disabled policies do not protect anything.', rec='Review report-only policies and enforce or remove them.')


def r_ca_mfa_all(f, ref):
    p = [x['name'] for x in _on(f) if 'All' in x['inc_users'] and ('All' in x['inc_apps']) and ('mfa' in x['grant'] or x['auth_strength'])]
    return R('passed' if p else 'gap', f'Enabled policy requiring MFA for all users and apps: {", ".join(p)}.' if p else 'No enabled policy requires MFA for all users on all cloud apps.', items=p,
             impact='MFA is not enforced uniformly.', rec='Require MFA for all users and all apps; document narrow exclusions.')


def r_ca_mfa_admins(f, ref):
    p = [x['name'] for x in _on(f) if (x['inc_roles'] or 'All' in x['inc_users']) and ('mfa' in x['grant'] or x['auth_strength'])]
    return R('passed' if p else 'gap', f'Enabled policy requiring MFA covering administrators: {", ".join(p)}.' if p else 'No enabled policy requiring MFA for administrator roles was found.', items=p,
             impact='Administrator sign-ins are not forced through MFA.', rec='Require phishing-resistant MFA for administrator roles.')


def r_ca_device(f, ref):
    p = [x['name'] for x in _on(f) if 'compliantDevice' in x['grant'] or 'domainJoinedDevice' in x['grant']]
    return R('passed' if p else 'gap', f'Enabled policies requiring a compliant or joined device: {", ".join(p)}.' if p else 'No enabled policy requires a compliant or joined device for access to company data.', items=p,
             impact='An unmanaged or non-compliant laptop can reach company data.', rec='Require a compliant device for Microsoft 365 apps.')


def r_ca_exclusions(f, ref):
    ex = [{'policy': x['name'], 'users': len(x['exc_users']), 'groups': len(x['exc_groups']), 'roles': len(x['exc_roles'])} for x in _on(f) if x['exc_users'] or x['exc_groups'] or x['exc_roles']]
    return R('passed' if not ex else 'gap', f'{len(ex)} enabled policies have exclusions (ownership and expiry per exception are not held in Graph).', items=ex, ev='configuration',
             impact='Each exclusion is an untested path around the control.', rec='Record an owner and an expiry date for every exclusion, and review them.')


def _priv(f):
    return [x for x in _items(f, 'role_assign') if x['privileged']]


def r_ga_count(f, ref):
    ga = {x['id'] for x in _items(f, 'role_assign') if x['template'] == '62e90394-69f5-4237-9190-012177145e10' and x['type'] == 'user'}
    n = len(ga)
    return R('passed' if GA_MIN <= n <= GA_MAX else 'gap', f'{n} users hold Global Administrator directly (target {GA_MIN} to {GA_MAX}).', num=n, den=None, impact='Too many Global Administrators widens the blast radius; fewer than two risks lock-out.',
             rec='Reduce to the smallest number that keeps break-glass cover.')


def r_pim(f, ref):
    perm = _priv(f)
    elig = _items(f, 'role_elig')
    return R('passed' if len(elig) >= len(perm) and elig else 'gap', f'{len(perm)} permanent privileged assignments vs {len(elig)} eligible assignments.', num=len(elig), den=len(elig) + len(perm),
             impact='Permanent standing privilege stays exposed all day.', rec='Move permanent assignments to eligible with approval and time limits (needs Entra ID P2).')


def r_priv_nonusers(f, ref):
    g = [f"{x['name'] or x['id']} ({x['role']})" for x in _priv(f) if x['type'] == 'user' and (x.get('user_type') == 'Guest')]
    sp = [f"{x['name'] or x['id']} ({x['role']})" for x in _priv(f) if x['type'] == 'servicePrincipal']
    return R('passed' if not (g or sp) else 'gap', f'{len(g)} guests and {len(sp)} service principals hold privileged roles.', items=g + sp, impact='External or non-human identities with privileged roles are rarely reviewed.',
             rec='Confirm each is required, owned and reviewed.')


def r_access_reviews(f, ref):
    n = len(_items(f, 'access_reviews'))
    return R('passed' if n else 'gap', f'{n} access review definitions exist.', num=n, impact='No recurring review of who still needs access.', rec='Create reviews for guests, privileged roles and critical groups.')


def r_risky_grants(f, ref):
    g = [x for x in _items(f, 'grants') if x['consent_type'] == 'AllPrincipals' and set(x['scopes']) & HIGH_D]
    return R('passed' if not g else 'gap', f'{len(g)} tenant-wide delegated grants include high-risk scopes.', items=[{'client': x['client'], 'scopes': sorted(set(x['scopes']) & HIGH_D)} for x in g],
             impact='A tenant-wide grant lets one app act as any user for those scopes.', rec='Review each grant and revoke what is not needed.')


def r_app_credentials(f, ref):
    out = []
    for a in _items(f, 'apps'):
        for c in a['secrets']:
            d = _d(c['end'])
            if d and d < ref:
                out.append(f"{a['name']}: secret expired {c['end'][:10]}")
            elif d and (d - ref).days > 730:
                out.append(f"{a['name']}: secret valid more than 2 years")
    return R('passed' if not out else 'gap', f'{len(out)} application credentials are expired or longer than 2 years.', items=out, impact='Expired credentials break integrations; long-lived ones are a standing secret.', rec='Rotate secrets, prefer certificates or federated credentials.')


def r_app_owners(f, ref):
    a = _items(f, 'apps')
    bad = [x['name'] for x in a if not x['owners']]
    return R('passed' if not bad else 'gap', f'{len(bad)} of {len(a)} app registrations have no owner.', num=len(a) - len(bad), den=len(a), items=bad, impact='Nobody accountable for the app.', rec='Assign at least two owners.')


def r_app_risky(f, ref):
    bad = [{'app': x['name'], 'permissions': x['risky_app_perms']} for x in _items(f, 'apps') if x['risky_app_perms']]
    return R('passed' if not bad else 'gap', f'{len(bad)} app registrations request high-risk application permissions (requested, not necessarily consented).', items=bad,
             impact='High-privilege app permissions act without a signed-in user.', rec='Confirm need, scope down, and review consent.')


def r_dev_compliance(f, ref):
    d = _items(f, 'devices')
    if not d:
        return R('not_applicable', 'Intune returned no managed devices.')
    bad = [x['name'] for x in d if x['state'] != 'compliant']
    return R('passed' if not bad else 'gap', f'{len(d) - len(bad)} of {len(d)} managed devices ({pct(len(d) - len(bad), len(d))}%) are compliant. Unmanaged devices are not visible here.', num=len(d) - len(bad), den=len(d), items=bad,
             impact='Non-compliant devices should be blocked from company data.', rec='Fix or block non-compliant devices through Conditional Access.')


def r_dev_enc(f, ref):
    d = [x for x in _items(f, 'devices') if x['os'] and x['os'].lower().startswith('windows')]
    if not d:
        return R('not_applicable', 'No managed Windows devices.')
    bad = [x['name'] for x in d if not x['enc']]
    return R('passed' if not bad else 'gap', f'{len(d) - len(bad)} of {len(d)} Windows devices report disk encryption.', num=len(d) - len(bad), den=len(d), items=bad, impact='A lost laptop exposes data.', rec='Enforce BitLocker through Intune.')


def r_dev_stale(f, ref):
    d = _items(f, 'devices')
    bad = [x['name'] for x in d if (_age(x['sync'], ref) or 9999) > 30]
    return R('passed' if not bad else 'gap', f'{len(bad)} of {len(d)} managed devices have not synced for 30 days.', ev='activity', num=len(d) - len(bad), den=len(d), items=bad, impact='Compliance data on stale devices cannot be trusted.', rec='Retire or re-enrol stale devices.')


def r_dev_policies(f, ref):
    p = _items(f, 'compliance')
    t = sorted({x['type'] for x in p})
    return R('passed' if p else 'gap', f'{len(p)} compliance policies ({", ".join(t) or "none"}).', num=len(p), impact='Without a compliance policy no device can be judged compliant.', rec='Create compliance policies per platform.')


def r_spo(f, ref):
    s = f['spo']['data']
    cap = s.get('sharingCapability')
    bad = cap in ('externalUserAndGuestSharing',)
    return R('gap' if bad else 'passed', f'Tenant SharePoint external sharing capability: {cap}. Site-level sharing links and permissions are not collected in this release.', extra={'sharingCapability': cap},
             impact='Anyone-link style sharing allows access without sign-in.' if bad else '', rec='Limit external sharing to existing guests or specific people; review site overrides.')


def r_hybrid(f, ref):
    o = f['org']['data']
    if not o.get('sync_enabled'):
        return R('not_applicable', 'Directory synchronisation is not enabled.')
    a = _age(o.get('last_sync'), ref)
    return R('passed' if a is not None and a <= 1 else 'gap', f'Directory sync last ran {o.get("last_sync")} ({a} days ago).', ev='activity', impact='Stale sync means leavers and changes do not reach the cloud.', rec='Check the sync service.')


def r_audit(f, ref):
    a = f['audit']['data']
    return R('passed' if a.get('directory_audit') and a.get('sign_ins') else 'gap', f'Directory audit events available: {a.get("directory_audit")}; sign-in logs available: {a.get("sign_ins")}. Purview Audit (file and sharing events) is a separate source and is not tested here.',
             ev='activity', impact='You cannot prove what happened without the logs.', rec='Confirm retention and who receives alerts; test Purview Audit separately.')


def r_lic_unassigned(f, ref):
    s = [x for x in _items(f, 'skus') if x['status'] == 'Enabled' and x['purchased'] > 0]
    sp = [f"{x['part']}: {x['purchased'] - x['consumed']} unassigned of {x['purchased']}" for x in s if (x['purchased'] - x['consumed']) / x['purchased'] > 0.1]
    return R('passed' if not sp else 'gap', f'{len(sp)} of {len(s)} subscriptions have more than 10% unassigned seats.', items=sp, impact='Paid licences not in use.', rec='Reduce at renewal or reassign.', extra={'worksheet': [{k: x[k] for k in ('part', 'purchased', 'consumed', 'suspended', 'warning')} for x in s]})


def r_lic_inactive(f, ref):
    if not f['users']['data'].get('sign_in_activity'):
        return R('not_assessed', 'Sign-in activity was not returned, so licence use cannot be compared with activity.')
    u = [x for x in users_members(f) if x['skus'] and (_age(x['last_any'], ref) or 9999) > STALE_DAYS]
    return R('passed' if not u else 'gap', f'{len(u)} licensed enabled members have no sign-in for {STALE_DAYS} days.', ev='activity', items=[x['upn'] for x in u], impact='Licences held by inactive accounts.', rec='Confirm leavers and reclaim.')


def r_lic_overlap(f, ref):
    sk = {x['sku']: x for x in _items(f, 'skus')}
    out = []
    for u in users_members(f):
        have = [sk[i] for i in set(u['skus']) if i in sk]
        for i in range(len(have)):
            for j in range(i + 1, len(have)):
                shared = set(have[i]['plans']) & set(have[j]['plans'])
                if len(shared) >= 5:
                    out.append({'user': u['upn'], 'skus': [have[i]['part'], have[j]['part']], 'shared_plans': len(shared)})
    n = len(users_members(f))
    return R('passed' if not out else 'gap', f'{len(out)} of {n} enabled members hold two SKUs that share 5 or more service plans (indicative; legitimate add-ons are not modelled).', num=n - len(out), den=n, items=out,
             impact='Paying twice for the same capability.', rec='Check each pair against the Microsoft licensing guide and remove the redundant SKU.')


def r_priv_groups(f, ref):
    gs = _items(f, 'groups')
    if not gs:
        return R('passed', 'No group holds a privileged directory role.')
    err = [g for g in gs if g.get('error')]
    users = {}
    for g in gs:
        for m in g.get('members') or []:
            if m['type'] == 'user':
                users.setdefault(m['upn'] or m['id'], set()).update(g['roles'])
    guests = [u for u, m in [(g2['upn'] or g2['id'], g2) for gg in gs for g2 in (gg.get('members') or []) if g2['type'] == 'user' and g2.get('user_type') == 'Guest']]
    items = [{'user': u, 'roles': sorted(r)} for u, r in users.items()]
    obs = f'{len(gs)} groups hold privileged roles and give {len(users)} users privileged access through membership ({len(guests)} guests).' + (f' {len(err)} groups could not be expanded.' if err else '')
    return R('gap' if guests or len(users) > 15 else 'passed', obs, items=items, impact='Anyone who can edit these groups can grant themselves a privileged role, and members are often missed in role reviews.',
             rec='Use role-assignable groups, review membership and owners, and keep guests out.')


def r_group_sprawl(f, ref):
    g = _items(f, 'groups_inv')
    if not g:
        return R('not_applicable', 'No Microsoft 365 groups were returned.')
    no = [x['name'] for x in g if x['owners'] == 0]
    one = [x['name'] for x in g if x['owners'] == 1]
    pub = [x for x in g if x['visibility'] == 'Public']
    teams = sum(1 for x in g if x['team'])
    return R('passed' if not no else 'gap', f'{len(g)} Microsoft 365 groups ({teams} are Teams): {len(no)} with no owner, {len(one)} with a single owner, {len(pub)} public.', num=len(g) - len(no), den=len(g), items=no,
             impact='Groups without an owner are never reviewed and their content has no accountable person.', rec='Assign two owners to each group or retire it; review public groups.',
             extra={'summary': {'total': len(g), 'teams': teams, 'ownerless': len(no), 'single_owner': len(one), 'public': len(pub)}})


def _dns_items(f):
    return _items(f, 'dns')


def r_email_dns(f, ref):
    d = [x for x in _dns_items(f) if not x.get('error')]
    mail = [x for x in d if x['mx'] or x['spf']]
    bad = []
    for x in mail:
        if not x['spf']:
            bad.append(f"{x['domain']}: no SPF record")
        elif any(t.rstrip().endswith('+all') or t.rstrip().endswith(' ?all') for t in x['spf']):
            bad.append(f"{x['domain']}: SPF is permissive")
        if not x['dmarc']:
            bad.append(f"{x['domain']}: no DMARC record")
        elif not any('p=quarantine' in t.lower().replace(' ', '') or 'p=reject' in t.lower().replace(' ', '') for t in x['dmarc']):
            bad.append(f"{x['domain']}: DMARC policy is p=none")
    if not mail:
        return R('not_applicable', 'No verified domain publishes MX or SPF records.')
    return R('passed' if not bad else 'gap', f'{len(mail)} mail domains checked in public DNS (SPF, DMARC, MX only; DKIM and Microsoft protection policies are not assessed). {len(bad)} issues.', ev='configuration', items=bad,
             impact='Spoofed mail from your domains is accepted by receivers.', rec='Publish a strict SPF record and a DMARC policy of quarantine or reject.')


def r_alert_posture(f, ref):
    a = _items(f, 'alerts')
    if not a:
        return R('not_assessed', 'No alerts were returned. That could mean a quiet tenant or no Defender workload feeding alerts, so it is not treated as a pass. Run the authorised alert test (O).', ev='activity')
    op = [x for x in a if x['status'] in ('new', 'inProgress')]
    old = [x for x in op if (_age(x['created'], ref) or 0) > 7]
    un = [x for x in op if not x['assigned']]
    return R('passed' if not old and len(un) <= len(op) * 0.2 else 'gap', f'{len(a)} recent alerts; {len(op)} open, {len(old)} open for more than 7 days, {len(un)} open with no owner assigned. Notification recipients, SIEM ingestion and retention are not visible here.',
             ev='activity', num=len(op) - len(old), den=len(op) or None, items=[{'title': x['title'], 'sev': x['sev'], 'created': x['created'], 'service': x['service']} for x in old][:CAP],
             impact='Alerts nobody owns are not investigated.', rec='Assign every alert an owner and agree a response time.')


SEC_PLANS = ('AAD_PREMIUM_P2', 'AAD_PREMIUM', 'INTUNE_A', 'WINDEFATP', 'ATP_ENTERPRISE', 'MIP_S_CLP1', 'M365_ADVANCED_AUDIT')


def r_lic_security(f, ref):
    have = sorted({p for s in _items(f, 'skus') if s['status'] == 'Enabled' and s['purchased'] > 0 for p in s['plans'] if p in SEC_PLANS})
    cfg = {'AAD_PREMIUM_P2': any(x['sign_in_risk'] or x['user_risk'] for x in _on(f)) if 'ca' in f and f['ca']['status'] in ('ok', 'partial') else None,
           'INTUNE_A': bool(_items(f, 'compliance')) if 'compliance' in f and f['compliance']['status'] in ('ok', 'partial') else None}
    un = [k for k in have if cfg.get(k) is False]
    return R('passed' if not un else 'gap', f'Security licences held: {", ".join(have) or "none"}. Licensed but not evidenced as configured: {", ".join(un) or "none found"}. Only two plans can be cross-checked.', items=un,
             impact='Paid security features that are not switched on.', rec='Configure or stop paying for them.', extra={'held': have})


def r_tests(f, ref):
    return R('not_assessed', 'No test has been run. Use the Practical validation tab to record an authorised test and its evidence.', ev='tested')


# ---- Copilot, Cowork, data security, governance and licensing (added 2026-11-30)
def _copilot_skus(f):
    return {x['sku']: x for x in _items(f, 'skus') if (x.get('part') or '').lower().startswith('microsoft_365_copilot') and x['status'] == 'Enabled'}


def r_cop_licences(f, ref):
    cs = _copilot_skus(f)
    if not cs:
        return R('not_applicable', 'No Microsoft 365 Copilot subscription was found in this tenant, so Copilot and Cowork are not yet licensed. Cowork requires a Copilot licence.')
    bought = sum(x['purchased'] for x in cs.values())
    held = [u for u in _items(f, 'users') if set(u['skus']) & set(cs)]
    bad = [u['upn'] + (' (disabled)' if not u['enabled'] else ' (guest)' if u['type'] == 'Guest' else ' (no sign-in %d days)' % STALE_DAYS)
           for u in held if (not u['enabled']) or u['type'] == 'Guest' or (u['enabled'] and (_age(u['last_any'], ref) or 9999) > STALE_DAYS)] if f.get('users', {}).get('data', {}).get('sign_in_activity') else \
        [u['upn'] + (' (disabled)' if not u['enabled'] else ' (guest)') for u in held if (not u['enabled']) or u['type'] == 'Guest']
    unassigned = bought - sum(x['consumed'] for x in cs.values())
    gap = bad or (bought and unassigned / bought > 0.1)
    return R('gap' if gap else 'passed', f'{bought} Copilot licences purchased, {bought - unassigned} assigned ({len(held)} users found), {unassigned} unassigned; {len(bad)} licences sit with disabled, guest or inactive accounts.', ev='activity',
             num=bought - unassigned, den=bought, items=bad, impact='Paid Copilot licences not producing value, or held by accounts that should not have them.', rec='Reclaim from leavers and inactive users; assign to the pilot group before buying more.',
             extra={'eligible_cowork_users': len(held)})


def r_cop_mfa(f, ref):
    cs = _copilot_skus(f)
    if not cs:
        return R('not_applicable', 'No Copilot subscription found.')
    mf = {x['id']: x for x in _items(f, 'mfa')}
    held = [u for u in _items(f, 'users') if u['enabled'] and set(u['skus']) & set(cs)]
    un = [u['upn'] for u in held if not (mf.get(u['id']) or {}).get('mfa')]
    return R('passed' if not un else 'gap', f'{len(held) - len(un)} of {len(held)} enabled Copilot-licensed users are registered for MFA.', num=len(held) - len(un), den=len(held), items=un,
             impact='Copilot and Cowork act with the permissions of the signed-in user; an account taken over exposes everything that user can reach, and Cowork can act on it.', rec='Require MFA for these users first (see CA-02).')


def r_cop_labels_licence(f, ref):
    cs = _copilot_skus(f)
    if not cs:
        return R('not_applicable', 'No Copilot subscription found.')
    sk = {x['sku']: x for x in _items(f, 'skus')}
    held = [u for u in _items(f, 'users') if u['enabled'] and set(u['skus']) & set(cs)]
    no = [u['upn'] for u in held if not any(p in ('MIP_S_CLP1', 'MIP_S_CLP2') for i in u['skus'] if i in sk for p in sk[i]['plans'])]
    return R('passed' if not no else 'gap', f'{len(held) - len(no)} of {len(held)} Copilot-licensed users hold a plan that includes sensitivity labels (indicative, by service plan name).', num=len(held) - len(no), den=len(held), items=no,
             impact='Labels are the main control that stops Copilot surfacing sensitive content; users without the entitlement cannot be covered.', rec='Add an information protection capable licence, then publish labels (see DSC-01).')


def r_ediscovery_cases(f, ref):
    it = _items(f, 'ediscovery')
    old = [x['name'] for x in it if (x.get('status') or '').lower() not in ('closed', 'closing') and (_age(x.get('modified') or x.get('created'), ref) or 0) > 180]
    return R('passed' if not old else 'gap', f'{len(it)} eDiscovery cases; {len(old)} open for more than 180 without change.', ev='configuration', items=old, impact='Open cases can keep legal holds that block deletion.', rec='Close finished cases and release holds.')


def r_ss_data(f, ref):
    prof = {x['id']: x for x in _items(f, 'ss_profiles')}
    cs = [c for c in ((f.get('securescore') or {}).get('data') or {}).get('controls') or [] if (c.get('category') or '').lower() == 'data']
    if not cs:
        return R('not_assessed', 'The latest Secure Score returned no per-control scores in the Data category.')
    gaps = []
    for c in cs:
        mx = (prof.get(c['name']) or {}).get('max')
        if mx and c['score'] is not None and c['score'] < mx:
            gaps.append(f"{(prof.get(c['name']) or {}).get('title') or c['name']}: {c['score']} of {mx}")
    return R('passed' if not gaps else 'gap', f'{len(cs) - len(gaps)} of {len(cs)} Data-category Secure Score actions are at full points.', num=len(cs) - len(gaps), den=len(cs), items=gaps,
             impact='Microsoft recommended data protection actions are open.', rec='Work through the actions in the Defender portal, highest rank first. Secure Score stays separate from this assessment.')


def r_ent_pkgs(f, ref):
    n = len(_items(f, 'ent_pkgs'))
    return R('passed' if n else 'gap', f'{n} access packages defined.', items=[x['name'] for x in _items(f, 'ent_pkgs')], impact='Without access packages, access to groups and apps is granted ad hoc with no expiry or approval.', rec='Pilot an access package for one application or external partner group.')


def r_lifecycle(f, ref):
    it = _items(f, 'lifecycle')
    en = {x['category'] for x in it if x['enabled']}
    miss = [c for c in ('joiner', 'mover', 'leaver') if c not in en]
    return R('passed' if not miss else 'gap', f'{len(it)} workflows; enabled categories: {", ".join(sorted(en)) or "none"}. Missing: {", ".join(miss) or "none"}.', items=miss,
             impact='Leavers keep access and joiners wait for access when the process is manual.', rec='Create at least a leaver workflow, then joiner and mover.')


def r_terms_of_use(f, ref):
    n = len(_items(f, 'agreements'))
    return R('passed' if n else 'gap', f'{n} terms of use agreements defined.', items=[x['name'] for x in _items(f, 'agreements')], impact='Guests and users are not asked to accept conditions before access.', rec='Create terms of use for guests and require them in Conditional Access.')


def r_incident_posture(f, ref):
    it = _items(f, 'incidents')
    op = [x for x in it if (x.get('status') or '').lower() in ('active', 'new', 'inprogress', 'redirected')]
    old = [f"{x['name']} ({x['severity']}, {_age(x['created'], ref)} days)" for x in op if (x.get('severity') or '').lower() == 'high' and (_age(x['created'], ref) or 0) > 30]
    return R('passed' if not old else 'gap', f'{len(it)} recent incidents read; {len(op)} open; {len(old)} high-severity open for more than 30 days.', ev='activity', items=old, impact='Severe incidents without an owner or closure.', rec='Assign every open high incident and agree a response time (see QST-06).')


def r_mdi_sensors(f, ref):
    it = _items(f, 'mdi')
    if not it:
        return R('not_applicable', 'No Defender for Identity sensors returned (not deployed, not licensed, or no on-premises Active Directory).')
    bad = [f"{x['name']}: {x['health']}" for x in it if (x.get('health') or '').lower() != 'healthy']
    return R('passed' if not bad else 'gap', f'{len(it) - len(bad)} of {len(it)} sensors report healthy.', num=len(it) - len(bad), den=len(it), items=bad, impact='Unhealthy sensors leave domain controllers unmonitored.', rec='Fix sensor health issues in the Defender portal.')


def r_lic_expiry(f, ref):
    s = [x for x in _items(f, 'skus') if x['suspended'] or x['warning']]
    return R('passed' if not s else 'gap', f'{len(s)} subscriptions have units in warning or suspended state.', items=[f"{x['part']}: {x['warning']} warning, {x['suspended']} suspended" for x in s], impact='Users can lose access when units lapse.', rec='Renew or reassign before the grace period ends.')


def r_lic_disabled(f, ref):
    u = [x['upn'] for x in _items(f, 'users') if not x['enabled'] and x['skus']]
    return R('passed' if not u else 'gap', f'{len(u)} disabled accounts still hold a licence.', items=u, impact='Paying for licences nobody uses.', rec='Reclaim licences from disabled accounts that are not shared mailboxes.')


def r_ss_overall(f, ref):
    d = (f.get('securescore') or {}).get('data') or {}
    cur, mx = d.get('current'), d.get('max')
    if cur is None or not mx:
        return R('not_assessed', 'The Secure Score API returned no score.')
    h = [x for x in d.get('history') or [] if x.get('current') is not None]
    trend = ''
    if len(h) > 1:
        delta = h[0]['current'] - h[-1]['current']
        trend = f" Change since {h[-1]['date']}: {delta:+.1f} points."
    pct_ = round(100 * cur / mx, 1)
    return R('passed' if len(h) < 2 or h[0]['current'] >= h[-1]['current'] else 'gap', f"Secure Score {cur:g} of {mx:g} ({pct_}%) on {(d.get('date') or '')[:10]}.{trend} Microsoft's own score; not combined with this assessment.", num=cur, den=mx,
             items=[f"{x['date']}: {x['current']:g} of {x['max']:g}" for x in h[:30]], impact='A falling score means recommended actions are being undone or new ones appear.', rec='Review the open actions in the Defender portal, highest rank first.')


def r_mdca_signals(f, ref):
    al = [x for x in _items(f, 'alerts') if re.search(r'cloud ?app|mcas', str(x.get('service') or ''), re.I)]
    prof = {x['id']: x for x in _items(f, 'ss_profiles')}
    ids = {k for k, v in prof.items() if re.search(r'mcas|cloud ?app', str(v.get('service') or ''), re.I)}
    sc = [c for c in ((f.get('securescore') or {}).get('data') or {}).get('controls') or [] if c['name'] in ids]
    if not al and not sc:
        return R('not_assessed', 'No alert from Defender for Cloud Apps and no Defender for Cloud Apps Secure Score action was returned. That does not show it is off. Its policies are not readable with Graph; use the portal export.')
    gaps = [f"{(prof.get(c['name']) or {}).get('title') or c['name']}: {c['score']} of {(prof.get(c['name']) or {}).get('max')}" for c in sc if (prof.get(c['name']) or {}).get('max') and c['score'] is not None and c['score'] < prof[c['name']]['max']]
    op = [x for x in al if x['status'] in ('new', 'inProgress')]
    return R('passed' if not gaps and not op else 'gap', f'{len(al)} recent alerts from Defender for Cloud Apps ({len(op)} open). {len(sc) - len(gaps)} of {len(sc)} of its Secure Score actions are at full points.', num=len(sc) - len(gaps), den=len(sc) or None,
             items=gaps + [f"open alert: {x['title']}" for x in op], impact='Cloud app risks and OAuth abuse go unmanaged.', rec='Complete the open actions, and export the Defender for Cloud Apps policies for review.')


def r_app_protection(f, ref):
    it = _items(f, 'app_protection')
    if not it:
        return R('gap', 'No app protection policy exists for iOS or Android. Personal devices can reach company data with no data controls.', impact='Company data can be copied to personal apps.', rec='Create app protection policies (PIN, encryption, block copy to personal apps) for iOS and Android.')
    weak = [f"{x['platform']} {x['name']}: no PIN" for x in it if not x['pin']] + [f"{x['platform']} {x['name']}: backup allowed" for x in it if not x['block_backup']]
    plat = {x['platform'] for x in it}
    miss = [p for p in ('iOS', 'Android') if p not in plat]
    return R('passed' if not weak and not miss else 'gap', f'{len(it)} app protection policies on {", ".join(sorted(plat))}. Missing platforms: {", ".join(miss) or "none"}. Weak settings: {len(weak)}. Assignment to users is not checked here.',
             items=[f'No policy for {p}' for p in miss] + weak, impact='Personal devices are not covered.', rec='Cover both platforms and require a PIN. Confirm each policy is assigned to the right groups in Intune.')


def r_attack_sim(f, ref):
    it = _items(f, 'attack_sim')
    if not it:
        return R('gap', 'No attack simulation has been created.', impact='Staff are not trained or tested against phishing.', rec='Schedule a quarterly phishing simulation with training for those who click.')
    done = [x for x in it if x.get('launched')]
    last = max((x['launched'] for x in done), default='')
    age = _age(last, ref) if last else None
    return R('passed' if age is not None and age <= 120 else 'gap', f"{len(it)} simulations, {len(done)} launched; last launched {last[:10] or 'never'}.", items=[f"{x['name']} ({x['status']})" for x in it[:20]], impact='Training that does not run on a schedule does not change behaviour.', rec='Run simulations at least every quarter.')


def r_retention_labels(f, ref):
    it = _items(f, 'retention_labels')
    return R('passed' if it else 'gap', f'{len(it)} retention labels exist. Retention policies (location based), publication and records settings are not readable with Graph.' if it else 'No retention labels exist. Retention policies that apply without labels are not visible here.',
             items=[f"{x['name']}: {x['days']} days, then {x['action']}" for x in it], impact='Data may be kept too long or deleted too early.', rec='Define labels for the customer\'s retention obligations and confirm retention policies in Purview.')


def r_sens_labels(f, ref):
    it = _items(f, 'sens_labels')
    act = [x for x in it if x.get('active') is not False]
    return R('passed' if act else 'gap', f'{len(act)} sensitivity labels are active. Whether they are published and applied to content is not readable here.' if act else 'No sensitivity labels exist.', items=[x['name'] for x in act],
             impact='Copilot and sharing controls cannot use labels that do not exist.', rec='Publish a small label set (public, internal, confidential, highly confidential) and turn on default labelling.')


def r_copilot_usage(f, ref):
    rows = _items(f, 'copilot_usage')
    if not rows:
        return R('not_assessed', 'The Copilot usage report returned no rows (no Copilot licences, no activity, or the report is not available).')
    act = [x for x in rows if x.get('last_activity') and (_age(x['last_activity'], ref) or 999) <= 30]
    lic = sum(1 for x in rows)
    return R('passed' if lic and len(act) / lic >= 0.5 else 'gap', f'{len(act)} of {lic} Copilot users in the report were active in the last 30 days ({pct(len(act), lic)}%).', num=len(act), den=lic,
             items=[x['upn'] for x in rows if x not in act], impact='Unused Copilot licences cost money.', rec='Reassign licences of inactive users and run adoption training.')


def r_stale_devices(f, ref):
    it = [x for x in _items(f, 'ent_devices') if x.get('enabled')]
    st_ = [x for x in it if (_age(x['last'], ref) or 0) > 90]
    if not it:
        return R('not_applicable', 'No device objects were returned.')
    return R('passed' if not st_ else 'gap', f'{len(st_)} of {len(it)} enabled device objects have not signed in for 90 days.', num=len(st_), den=len(it), items=[f"{x['name']} ({x['os'] or 'unknown'}), last {str(x['last'] or 'never')[:10]}" for x in st_],
             impact='Stale devices widen the attack surface and distort compliance counts.', rec='Review and disable, then delete devices that are no longer used.')


def r_auth_methods(f, ref):
    m = ((f.get('authm') or {}).get('data') or {}).get('methods') or {}
    if not m:
        return R('not_assessed', 'The authentication methods policy returned no methods.')
    on = lambda k: m.get(k) == 'enabled'
    weak = [k for k in ('sms', 'voice') if on(k)]
    strong = [k for k in ('fido2', 'microsoftAuthenticator') if on(k)]
    return R('passed' if not weak and strong else 'gap', f"Enabled: {', '.join(k for k, v in m.items() if v == 'enabled') or 'none'}. Weak methods on: {', '.join(weak) or 'none'}. Phishing-resistant or app-based: {', '.join(strong) or 'none'}.",
             items=[f'{k} is enabled' for k in weak] + ([] if strong else ['Neither FIDO2 nor Microsoft Authenticator is enabled']), impact='SMS and voice codes can be intercepted or phished.', rec='Move users to Microsoft Authenticator or FIDO2, then disable SMS and voice.')


def r_xtenant(f, ref):
    d = (f.get('xtap') or {}).get('data') or {}
    if not d:
        return R('not_assessed', 'The cross-tenant access policy was not returned.')
    open_in = d['b2b_in_users'].get('access') == 'allowed' and 'AllUsers' in (d['b2b_in_users'].get('targets') or [])
    mfa = bool((d.get('trust') or {}).get('isMfaAccepted'))
    return R('passed' if not open_in or mfa else 'gap', f"Inbound B2B collaboration for all users is {'allowed' if open_in else 'restricted'}; inbound MFA claims from partner tenants are {'trusted' if mfa else 'not trusted'}.",
             items=(['Inbound B2B is open to all external users and apps'] if open_in else []) + ([] if mfa else ['Partner MFA claims are not trusted, so partner users are challenged again']),
             impact='Any external tenant can invite or be invited with default settings.', rec='Restrict inbound access to named partner tenants and trust MFA claims only from tenants you vet.')


def r_intune_breadth(f, ref):
    d = (f.get('intune_cfg') or {}).get('data') or {}
    prof = d.get('profiles') or []
    ring = [x for x in prof if 'windowsUpdateForBusiness' in x['type']]
    ap = d.get('autopilot')
    en = d.get('enrolment')
    gaps = []
    if not prof:
        gaps.append('No device configuration profiles exist')
    if not ring:
        gaps.append('No Windows update ring (update for business configuration) exists')
    if ap is not None and not ap:
        gaps.append('No Autopilot deployment profile exists')
    if en is not None and not [x for x in en if 'Restriction' in x['type']]:
        gaps.append('No enrolment restriction exists')
    return R('passed' if not gaps else 'gap', f"{len(prof)} configuration profiles, {len(ring)} update rings, {'n/a' if ap is None else len(ap)} Autopilot profiles, {'n/a' if en is None else len(en)} enrolment configurations. Assignment and settings are not checked.", items=gaps,
             impact='Devices drift from baseline and updates are unmanaged.', rec='Create the missing profiles and assign them to device groups.')


def r_lic_usage(f, ref):
    d = (f.get('usage') or {}).get('data') or {}
    sv = d.get('services') or {}
    if not sv:
        return R('not_assessed', 'The usage report returned no rows.')
    bad = [(k, v) for k, v in sv.items() if v['licensed'] and v['inactive'] / v['licensed'] >= .1]
    return R('passed' if not bad else 'gap', '; '.join(f"{k}: {v['inactive']} of {v['licensed']} licensed users inactive" for k, v in sv.items()) + '. Last 30 days.', num=sum(v['inactive'] for _, v in bad), den=sum(v['licensed'] for _, v in bad) or None,
             items=[f"{k}: {v['inactive']} of {v['licensed']} ({pct(v['inactive'], v['licensed'])}%)" for k, v in bad], impact='Licences paid for but not used.', rec='Confirm with the business, then reassign or remove the licences.')


def r_svc_health(f, ref):
    it = _items(f, 'svc_health')
    inc = [x for x in it if x.get('class') == 'incident']
    return R('passed' if not inc else 'gap', f'{len(inc)} unresolved incidents and {len(it) - len(inc)} advisories at the time of the run.', items=[f"{x['service']}: {x['title']} ({x['status']})" for x in inc], impact='Users may see degraded service.', rec='Track in the Microsoft 365 admin centre service health.')


RULES = {k[2:]: v for k, v in globals().items() if k.startswith('r_') and callable(v)}
RULES.update({'group_sprawl': r_group_sprawl, 'priv_groups': r_priv_groups, 'email_dns': r_email_dns, 'alert_posture': r_alert_posture, 'baseline_protection': r_baseline, 'risk_policies': r_risk, 'tenant_settings': r_tenant, 'pim_usage': r_pim, 'app_risky_perms': r_app_risky, 'dev_encryption': r_dev_enc,
              'spo_sharing': r_spo, 'hybrid_sync': r_hybrid, 'audit_available': r_audit, 'lic_unused_security': r_lic_security})
HIGH_D = {'Directory.ReadWrite.All', 'RoleManagement.ReadWrite.Directory', 'Mail.ReadWrite', 'Mail.Send', 'Files.ReadWrite.All', 'Sites.ReadWrite.All', 'User.ReadWrite.All', 'Application.ReadWrite.All', 'full_access_as_user',
          'MailboxSettings.ReadWrite', 'Contacts.ReadWrite', 'Chat.ReadWrite.All'}
NEEDS = {'lic_overlap': [], 'lic_security': [], 'lic_inactive': [], 'lic_unassigned': [], 'tests': [], 'pim_usage': ['role_assign']}


def evaluate(facts, ref=None, tenant='', customer='', answers=None):
    """Run every control. Returns a list of check records with all required evidence fields."""
    ref = ref or dt.datetime.now(dt.timezone.utc)
    out = []
    for c in cat.CONTROLS:
        base = {'control_id': c['id'], 'domain': c['domain'], 'domain_name': c['domain_name'], 'title': c['title'], 'tenant': tenant, 'customer': customer, 'workload': c['collector'] if c.get('collector') else 'Not collected',
                'expected': c['expected'], 'source_endpoint': c['endpoint'], 'rule': c.get('rule') or '', 'rule_version': RULESET_VERSION, 'severity': c['severity'], 'owner': '', 'prerequisites': c['scopes'], 'limitations': c['limitations'],
                'evidence_ref': '', 'timestamp': '', 'collection_window': c['period'], 'guidance': c['guidance'], 'fallback': c['fallback'],
                'frameworks': c.get('frameworks') or [], 'effort_days': c.get('effort_days', ''), 'user_impact': c.get('user_impact', ''), 'rollback': c.get('rollback', '')}
        name = c.get('rule')
        col = c.get('collector')
        if c['id'] in cat.OUT_OF_SCOPE:
            out.append({**base, 'result': 'not_applicable', 'evidence_type': 'configuration', 'observed': 'Out of scope: Noventiq does not provide end-user lifecycle management (joiners, movers and leavers) in this engagement. Not assessed and not counted as a gap.',
                        'numerator': None, 'denominator': None, 'impact': '', 'recommendation': '', 'evidence_ref': '', 'reason': 'out_of_scope', 'items': [], 'items_total': 0})
            continue
        if col == 'statement':
            a = (answers or {}).get(c['id'])
            ans = (a or {}).get('answer')
            res = {'yes': 'passed', 'partial': 'gap', 'no': 'gap'}.get(ans, 'not_assessed')
            txt = {'yes': 'The customer states this is in place.', 'partial': 'The customer states this is partly in place.', 'no': 'The customer states this is not in place.'}.get(ans, 'No answer has been recorded yet.')
            out.append({**base, 'workload': 'Customer statement', 'result': res, 'evidence_type': 'customer_stated', 'observed': txt + (' Note: ' + a['note'] if a and a.get('note') else ''), 'numerator': None, 'denominator': None, 'items': [], 'items_total': 0,
                        'impact': 'Not verified from the tenant.' if res != 'not_assessed' else '', 'recommendation': 'Provide the document or a walk-through as evidence.' if res != 'not_assessed' else 'Ask the customer to answer and attach evidence.', 'timestamp': (a or {}).get('at', ''),
                        'evidence_ref': 'statement:' + c['id'] if a else '', 'reason': '' if a else 'no_answer'})
            continue
        fn = RULES.get(name) if c['status'] != 'planned' else None
        if not fn:
            out.append({**base, 'result': 'not_assessed', 'evidence_type': 'configuration', 'observed': 'Not collected in this release. ' + c['fallback'], 'numerator': None, 'denominator': None, 'items': [], 'items_total': 0, 'impact': '', 'recommendation': c['fallback'],
                        'reason': 'planned'})
            continue
        deps = [col] if col and col != 'manual' else []
        if name == 'lic_security':
            deps = ['skus']
        if name == 'pim_usage':
            deps = ['role_assign', 'role_elig']
        if name == 'lic_overlap':
            deps = ['users', 'skus']
        if name == 'priv_groups':
            deps = ['role_assign', 'groups']
        if name in ('cop_licences', 'cop_labels_licence'):
            deps = ['skus', 'users']
        if name == 'cop_mfa':
            deps = ['skus', 'users', 'mfa']
        if name == 'mdca_signals':
            deps = ['alerts', 'securescore', 'ss_profiles']
        if name == 'ss_data':
            deps = ['securescore', 'ss_profiles']
        if name == 'lic_disabled':
            deps = ['users']
        if name == 'legacy_auth':
            deps = ['ca', 'secdef']
        bad = [d for d in deps if (facts.get(d) or {}).get('status') not in ('ok', 'partial')]
        if bad:
            fct = facts.get(bad[0]) or {}
            why = {'denied': 'Permission or licence missing', 'unavailable': 'Endpoint unavailable', 'error': 'Collector failed', None: 'Collector did not run'}.get(fct.get('status'), 'Collector did not run')
            out.append({**base, 'result': 'not_assessed', 'evidence_type': 'configuration', 'observed': f"{why}: {fct.get('error') or 'no data'}", 'numerator': None, 'denominator': None, 'items': [], 'items_total': 0, 'impact': '',
                        'recommendation': 'Grant the listed scopes/roles or licence, then re-run: ' + ', '.join(c['scopes']), 'reason': fct.get('status') or 'not_run', 'timestamp': fct.get('collected_at', ''), 'evidence_ref': f"fact:{bad[0]}"})
            continue
        try:
            r = fn(facts, ref)
        except Exception as e:  # a rule fault is never a pass
            r = R('not_assessed', f'Rule error: {type(e).__name__}: {str(e)[:120]}')
        part = (facts.get(col) or {}).get('truncated')
        if part:
            r['observed'] += ' Collection was truncated at the safety limit, so counts are a lower bound.'
        out.append({**base, **r, 'timestamp': (facts.get(col) or {}).get('collected_at', ''), 'evidence_ref': f'fact:{col}' if col else '', 'reason': 'partial' if part else ''})
    return out


def coverage(checks):
    """Own coverage, with denominators. Never blended with Microsoft Secure Score and never a composite score."""
    res = {}
    for c in checks:
        d = res.setdefault(c['domain'], {'name': c['domain_name'], 'total': 0, 'passed': 0, 'gap': 0, 'not_applicable': 0, 'not_assessed': 0})
        d['total'] += 1
        d[c['result']] += 1
    tot = {k: sum(d[k] for d in res.values()) for k in ('total', 'passed', 'gap', 'not_applicable', 'not_assessed')}
    tot['assessed'] = tot['passed'] + tot['gap']
    tot['note'] = f"{tot['assessed']} of {tot['total']} controls were assessed; {tot['not_assessed']} could not be assessed and are not counted as passes; {tot['not_applicable']} not applicable."
    return {'domains': res, 'total': tot}


def by_subsidiary(facts):
    """Per-subsidiary view from the directory attribute companyName only. A device is attributed to the subsidiary of its primary user (userPrincipalName); shared or userless devices are listed separately."""
    users = _items(facts, 'users')
    mfa = {x['id']: x for x in _items(facts, 'mfa')}
    admins = {x['id'] for x in _items(facts, 'role_assign') if x['privileged'] and x['type'] == 'user'}
    out = {}
    comp = {(u['upn'] or '').lower(): (u['company'] or '(unattributed)') for u in users}
    for u in users:
        k = u['company'] or '(unattributed)'
        d = out.setdefault(k, {'subsidiary': k, 'users': 0, 'enabled_members': 0, 'guests': 0, 'mfa_registered': 0, 'mfa_checked': 0, 'privileged': 0, 'devices': 0, 'devices_noncompliant': 0})
        d['users'] += 1
        if u['type'] == 'Guest':
            d['guests'] += 1
        elif u['enabled']:
            d['enabled_members'] += 1
            m = mfa.get(u['id'])
            if m:
                d['mfa_checked'] += 1
                d['mfa_registered'] += 1 if m['mfa'] else 0
        if u['id'] in admins:
            d['privileged'] += 1
    for dv in _items(facts, 'devices'):
        k = comp.get(dv.get('upn') or '', '(no primary user / unattributed)')
        d = out.setdefault(k, {'subsidiary': k, 'users': 0, 'enabled_members': 0, 'guests': 0, 'mfa_registered': 0, 'mfa_checked': 0, 'privileged': 0, 'devices': 0, 'devices_noncompliant': 0})
        d['devices'] += 1
        d['devices_noncompliant'] += 1 if dv['state'] != 'compliant' else 0
    return sorted(out.values(), key=lambda x: -x['users'])
