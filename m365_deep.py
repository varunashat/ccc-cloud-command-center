"""Deeper read-only M365 evidence: sign-in intelligence, risk, registered devices, workload usage (Exchange, SharePoint, OneDrive, Teams),
and the Conditional Access / MFA baseline checks. Collectors use Microsoft Graph v1.0 GET only and store aggregates, not raw sign-in rows.
Everything here is evaluated from collected facts; if a source was not collected the matrix says so and never reports a pass."""
import datetime as dt

import m365_catalog as cat
from m365_collect import rec
from m365_graph import GraphError

LEARN = cat.LEARN
for _k, _p, _s, _r, _l in (
        ('signin_stats', '/v1.0/auditLogs/signIns', ['AuditLog.Read.All'], ['Reports Reader', 'Security Reader', 'Global Reader'], 'Entra ID P1 or P2 for sign-in logs'),
        ('risky_users', '/v1.0/identityProtection/riskyUsers', ['IdentityRiskyUser.Read.All'], ['Security Reader', 'Global Reader'], 'Entra ID P2'),
        ('risk_detections', '/v1.0/identityProtection/riskDetections', ['IdentityRiskEvent.Read.All'], ['Security Reader', 'Global Reader'], 'Entra ID P2'),
        ('reg_devices', '/v1.0/devices?$expand=registeredOwners', ['Device.Read.All', 'User.Read.All'], ['Global Reader', 'Directory Readers'], 'Entra ID Free'),
        ('mbx_usage', "/v1.0/reports/getMailboxUsageDetail(period='D30')", ['Reports.Read.All'], ['Reports Reader', 'Global Reader'], 'Exchange Online'),
        ('spo_usage', "/v1.0/reports/getSharePointSiteUsageDetail(period='D30')", ['Reports.Read.All'], ['Reports Reader', 'Global Reader'], 'SharePoint Online'),
        ('od_usage', "/v1.0/reports/getOneDriveUsageAccountDetail(period='D30')", ['Reports.Read.All'], ['Reports Reader', 'Global Reader'], 'OneDrive for Business'),
        ('teams_usage', "/v1.0/reports/getTeamsUserActivityUserDetail(period='D30')", ['Reports.Read.All'], ['Reports Reader', 'Global Reader'], 'Microsoft Teams')):
    cat.ENDPOINTS[_k] = dict(path=_p, scopes=_s, roles=_r, consent=True, licence=_l, verified=False, doc=LEARN + 'overview')
cat.COLLECTOR_SCOPES.update({k: cat.ENDPOINTS[k]['scopes'] for k in ('signin_stats', 'risky_users', 'risk_detections', 'reg_devices', 'mbx_usage', 'spo_usage', 'od_usage', 'teams_usage')})

LEGACY_APPS = {'Exchange ActiveSync', 'IMAP4', 'POP3', 'Authenticated SMTP', 'Other clients', 'Exchange Web Services', 'MAPI Over HTTP', 'Offline Address Book', 'Outlook Anywhere (RPC over HTTP)', 'Autodiscover', 'Exchange Online PowerShell', 'Reporting Web Services', 'SMTP', 'AutoDiscover'}
PHISH_RESISTANT = {'fido2SecurityKey', 'windowsHelloForBusiness', 'passKeyDeviceBound', 'passKeyDeviceBoundAuthenticator', 'passKeyDeviceBoundWindowsHello', 'x509Certificate'}
WEAK_ONLY = {'mobilePhone', 'alternateMobilePhone', 'officePhone', 'email', 'securityQuestion'}


def _days_ago(n):
    return (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=n)).strftime('%Y-%m-%dT%H:%M:%SZ')


def _age_days(s):
    try:
        return (dt.datetime.now(dt.timezone.utc) - dt.datetime.fromisoformat(str(s).replace('Z', '+00:00'))).days
    except Exception:
        return None


# ------------------------------------------------------------------ collectors
def c_signin_stats(g):
    since = _days_ago(7)
    items, trunc = g.pages(f'/v1.0/auditLogs/signIns?$filter=createdDateTime ge {since}&$top=999', max_pages=25, max_items=25000)
    n = len(items)
    by_c, users_c, fail_codes, fail_users, ip_fail, legacy, risky, ca_state, devs = {}, {}, {}, {}, {}, {}, [], {}, {'managed': 0, 'unmanaged': 0}
    cities, user_countries = {}, {}
    for x in items:
        upn = (x.get('userPrincipalName') or '').lower()
        loc = x.get('location') or {}
        cc, city = loc.get('countryOrRegion') or 'Unknown', loc.get('city') or ''
        by_c[cc] = by_c.get(cc, 0) + 1
        users_c.setdefault(cc, set()).add(upn)
        if city:
            k = f'{city}, {cc}'
            cities[k] = cities.get(k, 0) + 1
        user_countries.setdefault(upn, {}).setdefault(cc, []).append(x.get('createdDateTime') or '')
        code = (x.get('status') or {}).get('errorCode', 0)
        if code:
            fail_codes[code] = fail_codes.get(code, 0) + 1
            fail_users[upn] = fail_users.get(upn, 0) + 1
            ip_fail.setdefault(x.get('ipAddress') or '?', set()).add(upn)
        app = x.get('clientAppUsed') or ''
        if app in LEGACY_APPS:
            legacy[app] = legacy.get(app, 0) + 1
        rl = x.get('riskLevelDuringSignIn') or 'none'
        ra = x.get('riskLevelAggregated') or 'none'
        if rl not in ('none', 'hidden') or ra not in ('none', 'hidden'):
            risky.append({'upn': upn, 'time': x.get('createdDateTime'), 'country': cc, 'city': city, 'ip': x.get('ipAddress'), 'risk': rl if rl not in ('none', 'hidden') else ra, 'state': x.get('riskState'),
                          'app': x.get('appDisplayName'), 'ok': not code})
        s = x.get('conditionalAccessStatus') or 'unknown'
        ca_state[s] = ca_state.get(s, 0) + 1
        d = x.get('deviceDetail') or {}
        if x.get('isInteractive', True):
            devs['managed' if (d.get('isManaged') or d.get('isCompliant')) else 'unmanaged'] += 1
    multi = []
    for u, cs in user_countries.items():
        if u and len(cs) >= 3:
            multi.append({'upn': u, 'countries': sorted(cs)[:8], 'n': len(cs)})
    spray = [{'ip': ip, 'users': len(us)} for ip, us in ip_fail.items() if len(us) >= 10]
    data = {'window_days': 7, 'total': n,
            'countries': sorted(({'country': k, 'events': v, 'users': len(users_c[k] - {''})} for k, v in by_c.items()), key=lambda r: -r['events'])[:30],
            'cities': sorted(({'place': k, 'events': v} for k, v in cities.items()), key=lambda r: -r['events'])[:20],
            'failures': sum(fail_codes.values()), 'fail_codes': sorted(({'code': k, 'n': v} for k, v in fail_codes.items()), key=lambda r: -r['n'])[:12],
            'fail_users': sorted(({'upn': k, 'n': v} for k, v in fail_users.items()), key=lambda r: -r['n'])[:15],
            'legacy': legacy, 'legacy_total': sum(legacy.values()), 'risky': sorted(risky, key=lambda r: r['time'] or '', reverse=True)[:60], 'risky_total': len(risky),
            'multi_country': sorted(multi, key=lambda r: -r['n'])[:25], 'spray': sorted(spray, key=lambda r: -r['users'])[:10], 'ca': ca_state, 'devices': devs, 'unique_users': len({(x.get('userPrincipalName') or '').lower() for x in items})}
    return rec('signin_stats', 'partial' if trunc else 'ok', data, truncated=trunc, window='Last 7 days')


def c_risky_users(g):
    items, trunc = g.pages('/v1.0/identityProtection/riskyUsers?$top=500', max_pages=6)
    return rec('risky_users', 'partial' if trunc else 'ok', {'items': [{'upn': x.get('userPrincipalName'), 'level': x.get('riskLevel'), 'state': x.get('riskState'), 'detail': x.get('riskDetail'), 'updated': x.get('riskLastUpdatedDateTime')} for x in items]}, truncated=trunc)


def c_risk_detections(g):
    items, trunc = g.pages('/v1.0/identityProtection/riskDetections?$top=500', max_pages=4)
    return rec('risk_detections', 'partial' if trunc else 'ok', {'items': [{'upn': x.get('userPrincipalName'), 'type': x.get('riskEventType'), 'level': x.get('riskLevel'), 'state': x.get('riskState'), 'time': x.get('detectedDateTime'),
                                                                           'country': (x.get('location') or {}).get('countryOrRegion'), 'city': (x.get('location') or {}).get('city'), 'ip': x.get('ipAddress')} for x in items]}, truncated=trunc, window='Retained by Microsoft (up to 90 days)')


def c_reg_devices(g):
    items, trunc = g.pages('/v1.0/devices?$expand=registeredOwners&$top=100', max_pages=150, max_items=20000)
    per_user, os_c, trust = {}, {}, {}
    for d in items:
        os_c[d.get('operatingSystem') or 'Unknown'] = os_c.get(d.get('operatingSystem') or 'Unknown', 0) + 1
        t = {'Workplace': 'Registered (BYOD)', 'AzureAd': 'Entra joined', 'ServerAd': 'Hybrid joined'}.get(d.get('trustType'), d.get('trustType') or 'Not set')
        trust[t] = trust.get(t, 0) + 1
        for o in d.get('registeredOwners') or []:
            u = (o.get('userPrincipalName') or o.get('id') or '').lower()
            if u:
                per_user[u] = per_user.get(u, 0) + 1
    dist = {}
    for v in per_user.values():
        k = '1' if v == 1 else '2' if v == 2 else '3-5' if v <= 5 else '6+'
        dist[k] = dist.get(k, 0) + 1
    data = {'total': len(items), 'os': os_c, 'trust': trust, 'users_with_devices': len(per_user), 'dist': dist,
            'heavy': sorted(({'upn': k, 'n': v} for k, v in per_user.items() if v >= 6), key=lambda r: -r['n'])[:20],
            'unmanaged': sum(1 for d in items if not d.get('isManaged')), 'noncompliant': sum(1 for d in items if d.get('isCompliant') is False)}
    return rec('reg_devices', 'partial' if trunc else 'ok', data, truncated=trunc)


def _report(g, name):
    items, trunc = g.pages(f"/v1.0/reports/{name}(period='D30')?$format=application/json", max_pages=60)
    return items, trunc


def c_mbx_usage(g):
    items, trunc = _report(g, 'getMailboxUsageDetail')
    over, inactive, gb = 0, 0, 0
    for x in items:
        if x.get('isDeleted'):
            continue
        used, q = x.get('storageUsedInBytes') or 0, x.get('prohibitSendReceiveQuotaInBytes') or 0
        gb += used
        if q and used / q >= .9:
            over += 1
        a = _age_days(x.get('lastActivityDate'))
        if a is None or a > 90:
            inactive += 1
    live = [x for x in items if not x.get('isDeleted')]
    return rec('mbx_usage', 'partial' if trunc else 'ok', {'mailboxes': len(live), 'storage_gb': round(gb / 1e9, 1), 'near_quota': over, 'inactive_90d': inactive, 'shared': sum(1 for x in live if (x.get('recipientType') or '') == 'Shared'),
                                                            'archive': sum(1 for x in live if x.get('hasArchive'))}, truncated=trunc, window='Last 30 days')


def c_spo_usage(g):
    items, trunc = _report(g, 'getSharePointSiteUsageDetail')
    live = [x for x in items if not x.get('isDeleted')]
    inactive = [x for x in live if (_age_days(x.get('lastActivityDate')) is None or _age_days(x.get('lastActivityDate')) > 180)]
    return rec('spo_usage', 'partial' if trunc else 'ok', {'sites': len(live), 'storage_gb': round(sum(x.get('storageUsedInBytes') or 0 for x in live) / 1e9, 1), 'inactive_180d': len(inactive), 'files': sum(x.get('fileCount') or 0 for x in live),
                                                            'no_owner': sum(1 for x in live if not x.get('ownerPrincipalName') and not x.get('ownerDisplayName')),
                                                            'largest': sorted(({'url': x.get('siteUrl'), 'gb': round((x.get('storageUsedInBytes') or 0) / 1e9, 1)} for x in live), key=lambda r: -r['gb'])[:10]}, truncated=trunc, window='Last 30 days')


def c_od_usage(g):
    items, trunc = _report(g, 'getOneDriveUsageAccountDetail')
    live = [x for x in items if not x.get('isDeleted')]
    inactive = sum(1 for x in live if (_age_days(x.get('lastActivityDate')) is None or _age_days(x.get('lastActivityDate')) > 90))
    return rec('od_usage', 'partial' if trunc else 'ok', {'accounts': len(live), 'storage_gb': round(sum(x.get('storageUsedInBytes') or 0 for x in live) / 1e9, 1), 'inactive_90d': inactive, 'files': sum(x.get('fileCount') or 0 for x in live)}, truncated=trunc, window='Last 30 days')


def c_teams_usage(g):
    items, trunc = _report(g, 'getTeamsUserActivityUserDetail')
    live = [x for x in items if not x.get('isDeleted')]
    act = [x for x in live if x.get('lastActivityDate')]
    return rec('teams_usage', 'partial' if trunc else 'ok', {'users': len(live), 'active': len(act), 'chat': sum(x.get('teamChatMessageCount') or 0 for x in live) + sum(x.get('privateChatMessageCount') or 0 for x in live),
                                                              'meetings': sum(x.get('meetingCount') or 0 for x in live), 'calls': sum(x.get('callCount') or 0 for x in live), 'guests_active': None}, truncated=trunc, window='Last 30 days')


DEEP_COLLECTORS = [('signin_stats', c_signin_stats), ('risky_users', c_risky_users), ('risk_detections', c_risk_detections), ('reg_devices', c_reg_devices), ('mbx_usage', c_mbx_usage), ('spo_usage', c_spo_usage), ('od_usage', c_od_usage),
                   ('teams_usage', c_teams_usage)]


# ------------------------------------------------------------------ Conditional Access baseline
def _on(p):
    return p['state'] == 'enabled'


def _mfa(p):
    return 'mfa' in p['grant'] or p['auth_strength']


def _all_apps(p):
    return 'All' in p['inc_apps']


def _all_users(p):
    return 'All' in p['inc_users']


def _unrestricted_excl(p):
    return bool(p['exc_users'] or p['exc_groups'])


BASELINE = [
    ('CA-B01', 'MFA required for all users on all apps', 'Stops password-only access to every cloud app.', lambda p: _mfa(p) and _all_users(p) and _all_apps(p) and not p.get('inc_guests_only')),
    ('CA-B02', 'MFA required for administrator roles', 'Administrator accounts are the highest-value target.', lambda p: _mfa(p) and (bool(p['inc_roles']) or (_all_users(p) and _all_apps(p)))),
    ('CA-B03', 'Phishing-resistant MFA (authentication strength) for administrators', 'Passkeys, Windows Hello or certificates resist phishing; push and SMS do not.', lambda p: p['auth_strength'] and (bool(p['inc_roles']) or _all_users(p))),
    ('CA-B04', 'Legacy authentication blocked', 'Basic-auth protocols bypass MFA.', lambda p: 'block' in p['grant'] and bool(set(p['client_apps']) & {'exchangeActiveSync', 'other'}) and not ({'browser', 'mobileAppsAndDesktopClients'} & set(p['client_apps']))),
    ('CA-B05', 'Sign-in risk policy (medium and above)', 'Challenges or blocks sign-ins Microsoft judges risky. Needs Entra ID P2.', lambda p: bool(p['sign_in_risk']) and (_mfa(p) or 'block' in p['grant'])),
    ('CA-B06', 'User risk policy (high)', 'Forces password change or blocks accounts likely compromised. Needs Entra ID P2.', lambda p: bool(p['user_risk']) and (_mfa(p) or 'block' in p['grant'] or 'passwordChange' in p['grant'])),
    ('CA-B07', 'Compliant or managed device required for corporate data', 'Keeps unmanaged devices away from company data.', lambda p: bool({'compliantDevice', 'domainJoinedDevice'} & set(p['grant']))),
    ('CA-B08', 'MFA for Azure management', 'Protects the Azure portal, CLI and ARM.', lambda p: _mfa(p) and '797f4846-ba00-4fd7-ba43-dac1f8f63013' in p['inc_apps']),
    ('CA-B09', 'Guest and external users require MFA', 'External identities are outside your lifecycle control.', lambda p: _mfa(p) and bool(p.get('inc_guests'))),
    ('CA-B10', 'Security-info registration protected', 'An attacker who can register an MFA method owns the account.', lambda p: 'urn:user:registersecurityinfo' in p['inc_apps']),
    ('CA-B11', 'Sign-in frequency or non-persistent sessions for admins and unmanaged devices', 'Limits how long a stolen session token stays useful.', lambda p: 'signInFrequency' in p['session'] or 'persistentBrowser' in p['session']),
    ('CA-B12', 'Location-based restriction (trusted locations or blocked countries)', 'Reduces exposure to sign-ins from countries where you have no users.', lambda p: bool(p.get('inc_locations') or p.get('exc_locations'))),
]


def ca_matrix(policies):
    """Each baseline item: In place / Report-only / Disabled / Missing, with matching policies and the risk of exclusions."""
    out = []
    for cid, title, why, fn in BASELINE:
        on = [p for p in policies if fn(p) and _on(p)]
        ro = [p for p in policies if fn(p) and p['state'] == 'enabledForReportingButNotEnforced']
        off = [p for p in policies if fn(p) and p['state'] == 'disabled']
        if on:
            excl = [p for p in on if _unrestricted_excl(p)]
            status, act = ('In place - review exclusions', 'Review who is excluded and why; record owner and expiry for each exclusion.') if excl and all(_unrestricted_excl(p) for p in on) else ('In place', 'None. Keep under change control.')
            risk = 'Low' if status == 'In place' else 'Medium'
            m = on
        elif ro:
            status, act, risk, m = 'Report-only (not enforced)', 'Review the report-only results, then switch the policy to On.', 'High', ro
        elif off:
            status, act, risk, m = 'Disabled', 'Decide whether to re-enable; a disabled policy protects nothing.', 'High', off
        else:
            status, act, risk, m = 'Missing', 'Create the policy: start in report-only, check impact, then enforce.', 'High', []
        out.append({'id': cid, 'title': title, 'why': why, 'status': status, 'risk': risk, 'action': act, 'policies': [p['name'] for p in m][:4]})
    return out


# ------------------------------------------------------------------ MFA analysis
def mfa_analysis(mfa, authm=None):
    users = [m for m in mfa if m.get('type') != 'guest']
    adm = [m for m in users if m['admin']]
    pr = [m for m in users if set(m['methods']) & PHISH_RESISTANT]
    weak = [m for m in users if m['methods'] and set(m['methods']) <= WEAK_ONLY]
    none_ = [m for m in users if not m['mfa']]
    meth = {}
    for m in users:
        for x in m['methods']:
            meth[x] = meth.get(x, 0) + 1
    return {'users': len(users), 'registered': sum(1 for m in users if m['mfa']), 'capable': sum(1 for m in users if m['capable']), 'admins': len(adm), 'admins_mfa': sum(1 for m in adm if m['mfa']),
            'admins_pr': sum(1 for m in adm if set(m['methods']) & PHISH_RESISTANT), 'phish_resistant': len(pr), 'weak_only': len(weak), 'none': [m['upn'] for m in none_], 'admin_none': [m['upn'] for m in adm if not m['mfa']],
            'methods': sorted(meth.items(), key=lambda kv: -kv[1]), 'tenant_methods': (authm or {}).get('methods') or {}, 'campaign': (authm or {}).get('registration_campaign')}


import m365_collect as _col  # noqa: E402
_col.register_extra(DEEP_COLLECTORS)
