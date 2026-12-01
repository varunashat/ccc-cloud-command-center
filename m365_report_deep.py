"""Report chapters for the deeper M365 evidence: MFA and Conditional Access baseline, sign-in intelligence, and workload coverage
(Exchange Online, SharePoint, OneDrive, Teams, Purview, Defender). Drawn only from collected facts; a missing source is shown as not assessed."""
from reportlab.lib import colors
from reportlab.platypus import PageBreak, Paragraph

import m365_deep as D
from m365_report import FW, GREEN, H2, H3, MUTED, NOTE, ORANGE, RED, E, callout, finding_rows, g, h1, pct, sample, st, table, tiles

SM = st('smx', fontSize=8.5, leading=11, textColor=MUTED)
ST_COL = {'In place': GREEN, 'In place - review exclusions': ORANGE, 'Report-only (not enforced)': RED, 'Disabled': RED, 'Missing': RED}
RISK_COL = {'Low': GREEN, 'Medium': ORANGE, 'High': RED}


def _fact(c, k):
    f = c.facts.get(k) or {}
    return f.get('status'), f.get('data') or {}, f.get('error') or ''


def _na(S, c, k, what):
    stt, _, err = _fact(c, k)
    S.append(Paragraph(f'{what}: <b>not assessed</b> ({E(stt or "not collected")}). {E(err[:200])}', NOTE))


def ch_idm(S, c):
    h1(S, c.n('idm'), 'MFA & Conditional Access Baseline', 'Every expected protection is listed with its state: in place, needs action, or a risk. A policy that is report-only or disabled counts as not protecting.')
    stt, _, err = _fact(c, 'ca')
    if c.ok('ca'):
        rows = D.ca_matrix(c.items('ca'))
        inpl = sum(1 for r in rows if r['status'].startswith('In place'))
        tiles(S, [(f'{inpl} of {len(rows)}', 'baseline protections in place', 'green'), (str(sum(1 for r in rows if r['status'] == 'Missing')), 'missing', 'navy'), (str(sum(1 for r in rows if r['status'] in ('Report-only (not enforced)', 'Disabled'))), 'not enforced', 'navy'),
                  (str(sum(1 for r in rows if r['risk'] == 'High')), 'high risk', 'navy')], big=20)
        S.append(table([['Protection', 'State', 'Risk', 'Matched policy', 'What to do']] + [[f"<b>{E(r['id'])}</b> {E(r['title'])}", g(r['status'], ST_COL[r['status']]), g(r['risk'], RISK_COL[r['risk']]), E(', '.join(r['policies']) or 'None'), E(r['action'])] for r in rows],
                       [FW * .26, FW * .15, FW * .09, FW * .18, FW * .32]))
        S.append(Paragraph('The matrix is matched on what each policy enforces (users, apps, client types, grant and session controls), not on its name. A policy that excludes users or groups is reported as needing review.', NOTE))
    else:
        S.append(Paragraph(f'Conditional Access could not be read ({E(stt or "not collected")}: {E(err[:200])}). The baseline is therefore <b>not assessed</b>; it is not a pass.', NOTE))
    ps = c.items('ca')
    if ps:
        S.append(Paragraph(f'All Conditional Access policies ({len(ps)})', H2))
        rows = [['Policy', 'State', 'Users', 'Apps', 'Conditions', 'Grant / session']]
        for p in sorted(ps, key=lambda p: (p['state'] != 'enabled', p['name'] or '')):
            who = 'All users' if 'All' in p['inc_users'] else ', '.join(x for x in (f"{len(p['inc_roles'])} role(s)" if p['inc_roles'] else '', f"{len(p['inc_groups'])} group(s)" if p['inc_groups'] else '', f"{len(p['inc_users'])} user(s)" if p['inc_users'] else '', 'guests' if p.get('inc_guests') else '') if x)
            exc = ' / except ' + ', '.join(x for x in (f"{len(p['exc_users'])}u" if p['exc_users'] else '', f"{len(p['exc_groups'])}g" if p['exc_groups'] else '', f"{len(p['exc_roles'])}r" if p['exc_roles'] else '') if x) if (p['exc_users'] or p['exc_groups'] or p['exc_roles']) else ''
            cond = ', '.join(x for x in ((f"sign-in risk {'/'.join(p['sign_in_risk'])}" if p['sign_in_risk'] else ''), (f"user risk {'/'.join(p['user_risk'])}" if p['user_risk'] else ''), ('+'.join(p['client_apps']) if p['client_apps'] and 'all' not in p['client_apps'] else ''),
                                       ('locations' if p.get('inc_locations') or p.get('exc_locations') else ''), (f"{len(p['platforms'])} platform(s)" if p['platforms'] else '')) if x) or 'None'
            rows.append([E(p['name']), g({'enabled': 'On', 'disabled': 'Off', 'enabledForReportingButNotEnforced': 'Report-only'}.get(p['state'], p['state']), GREEN if p['state'] == 'enabled' else ORANGE), E(who + exc),
                         'All' if 'All' in p['inc_apps'] else f"{len(p['inc_apps'])} app(s)", E(cond), E(', '.join(p['grant'] + (['auth strength'] if p['auth_strength'] else []) + p['session']) or 'block/none')])
        S.append(table(rows, [FW * .22, FW * .09, FW * .2, FW * .08, FW * .21, FW * .2]))
    S.append(Paragraph('Multi-factor authentication', H2))
    if c.ok('mfa'):
        a = D.mfa_analysis(c.items('mfa'), (c.facts.get('authm') or {}).get('data'))
        tiles(S, [(pct(a['registered'], a['users']), 'members registered for MFA', 'green'), (f"{a['admins_mfa']} of {a['admins']}", 'administrators with MFA', 'green'), (f"{a['admins_pr']} of {a['admins']}", 'administrators with a phishing-resistant method', 'navy'),
                  (str(a['weak_only']), 'users with only SMS, voice or email', 'navy')], big=20)
        rows = [['Check', 'State', 'Detail'],
                ['All members registered for MFA', g('In place' if a['registered'] == a['users'] else 'Action', GREEN if a['registered'] == a['users'] else RED), E(f"{a['registered']:,} of {a['users']:,} registered; {len(a['none']):,} not registered")],
                ['All administrators registered', g('In place' if not a['admin_none'] else 'Risk', GREEN if not a['admin_none'] else RED), E(f"{len(a['admin_none'])} administrator(s) without MFA" + (': ' + sample(a['admin_none'], 8) if a['admin_none'] else ''))],
                ['Administrators use phishing-resistant methods', g('In place' if a['admins'] and a['admins_pr'] == a['admins'] else 'Action', GREEN if a['admins'] and a['admins_pr'] == a['admins'] else ORANGE), E(f"{a['admins_pr']} of {a['admins']}")],
                ['Users relying only on SMS, voice or email', g('In place' if not a['weak_only'] else 'Action', GREEN if not a['weak_only'] else ORANGE), E(f"{a['weak_only']:,} user(s); move to Authenticator or passkeys")],
                ['Registration campaign enabled', g('In place' if a['campaign'] == 'enabled' else 'Action', GREEN if a['campaign'] == 'enabled' else ORANGE), E(f"State: {a['campaign'] or 'unknown'}")]]
        S.append(table(rows, [FW * .34, FW * .12, FW * .54]))
        if a['methods']:
            S.append(Paragraph('Registered methods (users)', H3))
            S.append(Paragraph(E(', '.join(f'{k}: {v:,}' for k, v in a['methods'][:14])), SM))
        if a['tenant_methods']:
            S.append(Paragraph('Methods allowed by the tenant policy', H3))
            S.append(Paragraph(E(', '.join(f'{k}: {v}' for k, v in sorted(a['tenant_methods'].items()))), SM))
        if a['none']:
            S.append(Paragraph(f"Members not registered for MFA ({len(a['none']):,})", H3))
            S.append(Paragraph(sample(a['none'], 40), SM))
        S.append(Paragraph('Registration shows a user can use MFA. Only an enforcing Conditional Access policy (above) or Security Defaults requires it.', NOTE))
    else:
        _na(S, c, 'mfa', 'MFA registration')
    t = finding_rows(c, ['IDN-01', 'IDN-02', 'IDN-03', 'IDN-06', 'IDN-07', 'IDN-11', 'CA-02', 'CA-03', 'CA-05'])
    if t:
        S.append(Paragraph('Related controls', H2))
        S.append(t)
    S.append(PageBreak())


def ch_sign(S, c):
    h1(S, c.n('sign'), 'Sign-in Intelligence', 'Where people sign in from, which sign-ins were risky or failed, and how many devices are registered. Last 7 days of sign-in logs; aggregates only, no raw log is stored.')
    stt, d, err = _fact(c, 'signin_stats')
    if c.ok('signin_stats'):
        tiles(S, [(f"{d['total']:,}", 'sign-ins in 7 days' + (' (sample cap reached)' if stt == 'partial' else ''), 'navy'), (f"{d['unique_users']:,}", 'distinct users', 'navy'), (f"{d['failures']:,}", 'failed sign-ins', 'navy'), (f"{d['risky_total']:,}", 'sign-ins flagged risky', 'green')], big=20)
        S.append(Paragraph('Where users sign in from', H2))
        S.append(table([['Country or region', 'Sign-ins', 'Distinct users']] + [[E(r['country']), f"{r['events']:,}", f"{r['users']:,}"] for r in d['countries']], [FW * .5, FW * .25, FW * .25]))
        if d['cities']:
            S.append(Paragraph('Top locations: ' + E(', '.join(f"{r['place']} ({r['events']:,})" for r in d['cities'][:12])), SM))
        S.append(Paragraph('Review countries where the organisation has no staff or travel; either block them with a Conditional Access location policy or confirm the activity.', NOTE))
        S.append(Paragraph('Suspicious or risky sign-ins', H2))
        if d['risky']:
            S.append(table([['User', 'When (UTC)', 'Location', 'IP', 'Risk', 'Result']] + [[E(r['upn']), E((r['time'] or '')[:16].replace('T', ' ')), E(', '.join(x for x in (r['city'], r['country']) if x)), E(r['ip'] or ''), g(r['risk'], RED if r['risk'] == 'high' else ORANGE), 'Success' if r['ok'] else 'Failed'] for r in d['risky'][:30]],
                           [FW * .26, FW * .15, FW * .2, FW * .15, FW * .1, FW * .14]))
        else:
            S.append(Paragraph('No sign-in in the period carried a risk level in the sign-in log. This depends on Entra ID P2 risk detection being licensed and active.', NOTE))
        if d['multi_country']:
            S.append(Paragraph('Users seen in three or more countries in 7 days', H3))
            S.append(table([['User', 'Countries']] + [[E(r['upn']), E(', '.join(r['countries']))] for r in d['multi_country'][:15]], [FW * .4, FW * .6]))
            S.append(Paragraph('This is an indicator for review, not proof of compromise: VPNs, mobile networks and travel produce the same pattern.', NOTE))
        if d['spray']:
            S.append(Paragraph('Addresses with failed sign-ins for 10 or more different users (possible password spray)', H3))
            S.append(table([['IP address', 'Users targeted']] + [[E(r['ip']), str(r['users'])] for r in d['spray']], [FW * .5, FW * .5]))
        S.append(Paragraph('Failures and legacy protocols', H2))
        S.append(table([['Check', 'State', 'Detail'],
                        ['Legacy authentication sign-ins', g('In place' if not d['legacy_total'] else 'Risk', GREEN if not d['legacy_total'] else RED), E(f"{d['legacy_total']:,} sign-in(s)" + (': ' + ', '.join(f'{k} {v}' for k, v in d['legacy'].items()) if d['legacy'] else ''))],
                        ['Sign-ins not covered by any Conditional Access policy', g('Review', ORANGE), E(', '.join(f'{k}: {v:,}' for k, v in sorted(d['ca'].items(), key=lambda kv: -kv[1])))],
                        ['Interactive sign-ins from unmanaged devices', g('Review', ORANGE), E(f"{d['devices']['unmanaged']:,} unmanaged or unknown vs {d['devices']['managed']:,} managed or compliant")]], [FW * .38, FW * .12, FW * .5]))
        if d['fail_users']:
            S.append(Paragraph('Most failed sign-ins by user: ' + E(', '.join(f"{r['upn']} ({r['n']})" for r in d['fail_users'][:10])), SM))
    else:
        S.append(Paragraph(f'Sign-in logs could not be read ({E(stt or "not collected")}: {E(err[:200])}). Sign-in locations and suspicious sign-ins are <b>not assessed</b>. Sign-in logs need Entra ID P1 or P2 and the AuditLog.Read.All permission.', NOTE))
    S.append(Paragraph('Identity Protection', H2))
    st1, _, e1 = _fact(c, 'risky_users')
    if c.ok('risky_users'):
        ru = c.items('risky_users')
        act = [u for u in ru if u['state'] in ('atRisk', 'confirmedCompromised')]
        tiles(S, [(str(len(ru)), 'users in the risk list', 'navy'), (str(len(act)), 'currently at risk or confirmed compromised', 'green'), (str(sum(1 for u in act if u['level'] == 'high')), 'high-risk users', 'navy')], big=20)
        if act:
            S.append(table([['User', 'Risk level', 'State', 'Last updated']] + [[E(u['upn']), g(u['level'] or '', RED if u['level'] == 'high' else ORANGE), E(u['state']), E((u['updated'] or '')[:10])] for u in sorted(act, key=lambda u: (u['level'] != 'high', u['upn'] or ''))[:25]], [FW * .4, FW * .15, FW * .25, FW * .2]))
    else:
        S.append(Paragraph(f'Risky users: <b>not assessed</b> ({E(st1 or "not collected")}). Identity Protection needs Entra ID P2 and the IdentityRiskyUser.Read.All permission. {E(e1[:160])}', NOTE))
    if c.ok('risk_detections'):
        rd = c.items('risk_detections')
        kinds = {}
        for r in rd:
            kinds[r['type']] = kinds.get(r['type'], 0) + 1
        S.append(Paragraph(f'Risk detections in the retained period: {len(rd):,}. ' + E(', '.join(f'{k}: {v}' for k, v in sorted(kinds.items(), key=lambda kv: -kv[1])[:10])), SM))
    S.append(Paragraph('Registered devices', H2))
    stt, d, err = _fact(c, 'reg_devices')
    if c.ok('reg_devices'):
        tiles(S, [(f"{d['total']:,}", 'device objects in Entra ID', 'navy'), (f"{d['users_with_devices']:,}", 'users with a registered or joined device', 'navy'), (f"{d['unmanaged']:,}", 'not managed', 'navy'), (f"{len(d['heavy'])}", 'users with 6 or more devices', 'green')], big=20)
        S.append(table([['Join type', 'Devices']] + [[E(k), f'{v:,}'] for k, v in sorted(d['trust'].items(), key=lambda kv: -kv[1])] + [['Operating system', 'Devices']] + [[E(k), f'{v:,}'] for k, v in sorted(d['os'].items(), key=lambda kv: -kv[1])[:8]], [FW * .6, FW * .4]))
        S.append(Paragraph('Devices per user: ' + E(', '.join(f'{k}: {v:,} user(s)' for k, v in sorted(d['dist'].items()))), SM))
        if d['heavy']:
            S.append(Paragraph('Users with many registered devices (review for stale or shared registrations): ' + E(', '.join(f"{r['upn']} ({r['n']})" for r in d['heavy'][:12])), SM))
    else:
        S.append(Paragraph(f'Registered devices: <b>not assessed</b> ({E(stt or "not collected")}: {E(err[:200])}).', NOTE))
    S.append(PageBreak())


# Settings that Microsoft Graph v1.0 does not expose. Each row names the read-only source so it can be collected or evidenced.
BEYOND = {
    'Exchange Online': [('Anti-phishing and impersonation protection', 'Get-AntiPhishPolicy', 'EML-03'), ('Safe Links and Safe Attachments policies', 'Get-SafeLinksPolicy, Get-SafeAttachmentPolicy', 'EML-03'),
                        ('Anti-spam and outbound spam (auto-forward) policy', 'Get-HostedOutboundSpamFilterPolicy', 'EML-02'), ('Transport rules and connectors', 'Get-TransportRule, Get-InboundConnector, Get-OutboundConnector', 'EML-01'),
                        ('SMTP AUTH disabled tenant-wide', 'Get-TransportConfig (SmtpClientAuthenticationDisabled)', 'EML-02'), ('Mailbox auditing on by default', 'Get-OrganizationConfig (AuditDisabled)', 'OBS-03'),
                        ('Mailbox forwarding and delegation', 'Get-Mailbox | ForwardingSmtpAddress; Get-MailboxPermission', 'EML-01'), ('Shared mailbox sign-in blocked', 'Get-Mailbox -RecipientTypeDetails SharedMailbox', 'EML-01'),
                        ('DKIM signing and DMARC', 'Get-DkimSigningConfig; DNS TXT records', 'EML-01')],
    'SharePoint Online and OneDrive': [('Tenant sharing level and default link type', 'Get-SPOTenant (SharingCapability, DefaultSharingLinkType)', 'COL-01'), ('Anonymous link expiry and permissions', 'Get-SPOTenant (RequireAnonymousLinksExpireInDays)', 'COL-01'),
                                       ('Unmanaged device access restriction', 'Get-SPOTenant (ConditionalAccessPolicy)', 'COL-01'), ('Site sensitivity labels and site-level sharing', 'Get-SPOSite -Limit All', 'COP-05'),
                                       ('OneDrive retention for deleted users and sync restrictions', 'Get-SPOTenant (OrphanedPersonalSitesRetentionPeriod)', 'COL-01'), ('SharePoint Advanced Management oversharing reports', 'SharePoint admin centre', 'COP-05')],
    'Microsoft Teams': [('External access and guest access', 'Get-CsTenantFederationConfiguration, Get-CsTeamsClientConfiguration', 'COL-03'), ('Meeting policies: lobby, who can present, recording', 'Get-CsTeamsMeetingPolicy', 'COL-03'),
                        ('App permission and setup policies', 'Get-CsTeamsAppPermissionPolicy', 'COL-03'), ('Messaging and file-sharing policies', 'Get-CsTeamsMessagingPolicy', 'COL-03'), ('Teams naming, expiry and creation restrictions', 'Entra group settings (Graph) and Teams admin centre', 'COL-03')],
    'Microsoft Purview': [('Data loss prevention policies', 'Get-DlpCompliancePolicy', 'DSC-02'), ('Retention policies and labels', 'Get-RetentionCompliancePolicy', 'DSC-03'), ('Unified audit log ingestion enabled and audit retention', 'Get-AdminAuditLogConfig (UnifiedAuditLogIngestionEnabled)', 'OBS-03'),
                          ('Insider risk, communication compliance, information barriers', 'Purview portal; Get-InsiderRiskPolicy', 'DSC-06'), ('Sensitivity label policies and auto-labelling', 'Get-LabelPolicy, Get-AutoSensitivityLabelPolicy', 'DSC-01'),
                          ('eDiscovery cases and holds', 'Get-ComplianceCase, Get-CaseHoldPolicy', 'DSC-04'), ('DSPM for AI and Copilot DLP', 'Purview portal', 'COP-06')],
    'Defender': [('Defender for Office 365 preset security policies', 'Get-EOPProtectionPolicyRule, Get-ATPProtectionPolicyRule', 'EML-03'), ('Defender for Endpoint onboarding and exposure score', 'Defender XDR API (separate token)', 'DEV-05'),
                 ('Defender for Cloud Apps policies, connected apps, Cloud Discovery', 'Defender for Cloud Apps API (separate token)', 'MDC-01')],
}


def ch_wl(S, c):
    h1(S, c.n('wl'), 'Workload Security: Exchange, SharePoint, OneDrive, Teams, Purview', 'What was measured through Microsoft Graph, and which settings still need a separate read-only source.')
    S.append(Paragraph('Exchange Online', H2))
    _, d, _ = _fact(c, 'mbx_usage')
    if c.ok('mbx_usage'):
        tiles(S, [(f"{d['mailboxes']:,}", 'mailboxes', 'navy'), (f"{d['storage_gb']:,.0f} GB", 'mailbox storage', 'navy'), (str(d['inactive_90d']), 'mailboxes inactive 90 days', 'navy'), (str(d['near_quota']), 'mailboxes over 90% of quota', 'green')], big=18)
    else:
        _na(S, c, 'mbx_usage', 'Mailbox usage')
    t = finding_rows(c, ['EML-01', 'EML-02', 'EML-03', 'OBS-03'])
    if t:
        S.append(t)
    S.append(Paragraph('SharePoint Online and OneDrive', H2))
    _, d, _ = _fact(c, 'spo_usage')
    if c.ok('spo_usage'):
        tiles(S, [(f"{d['sites']:,}", 'SharePoint sites', 'navy'), (f"{d['storage_gb']:,.0f} GB", 'SharePoint storage', 'navy'), (str(d['inactive_180d']), 'sites inactive 180 days', 'navy'), (str(d['no_owner']), 'sites with no owner shown', 'green')], big=18)
    else:
        _na(S, c, 'spo_usage', 'SharePoint site usage')
    _, d, _ = _fact(c, 'od_usage')
    if c.ok('od_usage'):
        S.append(Paragraph(f"OneDrive: {d['accounts']:,} accounts, {d['storage_gb']:,.0f} GB used, {d['inactive_90d']:,} inactive for 90 days. Inactive accounts of leavers hold data that should be retained or removed by policy.", SM))
    else:
        _na(S, c, 'od_usage', 'OneDrive usage')
    t = finding_rows(c, ['COL-01', 'COL-04', 'COP-05', 'COP-04'])
    if t:
        S.append(t)
    S.append(Paragraph('Microsoft Teams', H2))
    _, d, _ = _fact(c, 'teams_usage')
    if c.ok('teams_usage'):
        tiles(S, [(f"{d['active']:,}", 'users active in 30 days', 'navy'), (f"{d['chat']:,}", 'chat messages', 'navy'), (f"{d['meetings']:,}", 'meetings attended', 'navy'), (f"{d['calls']:,}", 'calls', 'green')], big=18)
    else:
        _na(S, c, 'teams_usage', 'Teams activity')
    t = finding_rows(c, ['COL-03', 'PPL-01'])
    if t:
        S.append(t)
    S.append(Paragraph('Microsoft Purview and security', H2))
    t = finding_rows(c, ['DSC-01', 'DSC-02', 'DSC-03', 'DSC-04', 'DSC-05', 'DSC-06', 'DSC-07', 'OBS-01', 'OBS-02', 'OBS-04', 'OBS-06', 'MDC-01'])
    if t:
        S.append(t)
    S.append(Paragraph('Settings Microsoft Graph cannot read', H2))
    callout(S, 'Why these are listed, not graded:', 'These settings are held by the Exchange Online, Security and Compliance, Teams and SharePoint admin endpoints, which are separate from Microsoft Graph v1.0 and need their own read-only sign-in. '
            'Until each is collected they are <b>not assessed</b> and are never counted as passes. The read-only command that returns each one is shown so it can be collected or evidenced.', color=ORANGE, bg=colors.HexColor('#fdf3e3'))
    for wl, rows in BEYOND.items():
        S.append(Paragraph(wl, H3))
        S.append(table([['Setting to confirm', 'Read-only source', 'Related control', 'State']] + [[E(a), E(b), E(cid), g('Not assessed', MUTED)] for a, b, cid in rows], [FW * .34, FW * .36, FW * .1, FW * .2]))
    S.append(PageBreak())
