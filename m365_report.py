"""Microsoft 365 Security, Governance and Audit Review: detailed management report in the Noventiq house style (same components as the Azure Well-Architected report).
Built only from the stored run (collected facts and rule results). Nothing is estimated: a control that could not be assessed is listed as such, with the reason and what is needed."""
import datetime as dt
import io

from reportlab.graphics.shapes import Drawing, Rect
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.platypus import BaseDocTemplate, Frame, PageBreak, PageTemplate, Paragraph, Spacer, Table, TableStyle

import m365_catalog as cat
import waf_costreport as R
from waf_costreport import (BAR_DARK, BAR_LIGHT, BLUE, BODY, CELL, F, FB, FW, GREEN, H2, H3, INK, LM, MUTED, NAVY, NOTE, ORANGE, PAGE_H, PAGE_W, RED, RM, RULE, Band, E, bullets, callout, card, g, h1, hbar_chart, st, table, tiles)

GREY = colors.HexColor('#9aa5b5')
RES = {'passed': ('Passed', GREEN), 'gap': ('Gap', RED), 'not_assessed': ('Not assessed', MUTED), 'not_applicable': ('Not applicable', MUTED)}
SEV = {'High': RED, 'Medium': ORANGE, 'Low': MUTED}
QUESTIONS = [
    ('Who can access company information?', 'Microsoft Entra ID', ['IDN-01', 'IDN-02', 'IDN-04', 'IDN-05', 'CA-02', 'CA-03', 'CA-05', 'PRV-01', 'PRV-03', 'PRV-06']),
    ('Is the laptop secure and compliant?', 'Intune, Defender for Endpoint, Conditional Access', ['DEV-01', 'DEV-02', 'DEV-03', 'DEV-04', 'DEV-05', 'CA-04']),
    ('Who accessed or shared a file?', 'SharePoint, OneDrive, Microsoft Purview Audit', ['COL-01', 'COL-02', 'OBS-01']),
    ('Who changed access or security settings?', 'Entra audit logs, Microsoft Purview Audit', ['OBS-01', 'PRV-04']),
    ('Will security know when something happens?', 'Defender XDR, Microsoft Sentinel', ['OBS-02', 'QST-06', 'EML-01']),
]


def pct(a, b):
    return f'{100 * a / b:.0f}%' if b else 'n/a'


class Ctx:
    def __init__(self, cust, run, tests=None, owners=None):
        self.cust, self.run, self.tests, self.owners = cust, run, tests or {}, owners or {}
        self.customer = cust['name']
        self.checks = run['checks']
        self.by = {x['control_id']: x for x in self.checks}
        self.facts = run.get('facts') or {}
        self.cov = run['summary']['total']
        self.subs = run.get('subsidiaries') or []
        try:
            self.when = dt.datetime.fromisoformat(str(run.get('finished') or run.get('started'))[:19]).strftime('%d %B %Y')
        except Exception:
            self.when = dt.datetime.now().strftime('%d %B %Y')
        self.gaps = sorted([x for x in self.checks if x['result'] == 'gap'], key=lambda x: ({'High': 0, 'Medium': 1, 'Low': 2}.get(x['severity'], 3), x['control_id']))
        self.chapters = [('summary', 'Executive Summary', 'What we found and what to do first'), ('method', 'Scope, Method & How to Read This Report', 'What was collected, how results are decided, what a pass means'),
                         ('cover', 'Coverage by Domain', 'How much was assessed, with the denominator'), ('frame', 'Framework Alignment', 'How the controls relate to CIS, CISA SCuBA, Essential Eight, NIS2 and Cyber Essentials'), ('identity', 'Identity & Authentication', 'MFA, guests, inactive accounts and tenant settings'),
                         ('ca', 'Conditional Access', 'The policies that decide who can sign in and from what'),
                         ('idm', 'MFA & Conditional Access Baseline', 'Every expected protection with its state: in place, action or risk'), ('sign', 'Sign-in Intelligence', 'Locations, risky sign-ins, failures, registered devices'),
                         ('wl', 'Workload Security: Exchange, SharePoint, OneDrive, Teams, Purview', 'Measured usage and posture, and settings that need a separate read-only source'), ('priv', 'Privileged Access', 'Who holds administrator roles, directly or through groups'),
                         ('apps', 'Applications & Workload Identities', 'App secrets, ownership, permissions and tenant-wide consent'), ('dev', 'Devices', 'Compliance, encryption and stale devices'),
                         ('data', 'Data, Email & Monitoring', 'Sharing, mail authentication, audit logs and alerts'), ('lic', 'Licensing & Adoption', 'What is paid for, assigned and used'),
                         ('cop', 'Copilot & Cowork Readiness', 'Licences, identity protection, oversharing and governance before and during rollout'), ('dsec', 'Data Security & Governance', 'Purview, Secure Score data actions, identity governance and incidents'),
                         ('subs', 'Subsidiary View', 'The same facts split by subsidiary'), ('gaps', 'Priority Gaps in Detail', 'Every gap with evidence, impact and fix'),
                         ('road', '30 / 60 / 90-Day Remediation Plan', 'Order of work, owners to be assigned'), ('na', 'What Could Not Be Assessed', 'Reasons, what is needed and the fallback'),
                         ('tests', 'Practical Validation', 'The three-check scenario'), ('evid', 'Evidence Pack', 'Answers to common insurer and audit questions, each tied to evidence'), ('reg', 'Control Register', 'All controls with result and evidence type'), ('basis', 'Basis of Assessment & Next Steps', 'Limits and approvals')]
        self.num = {k: i for i, (k, _, _) in enumerate(self.chapters, 1)}

    def n(self, k):
        return self.num[k]

    def items(self, k):
        return ((self.facts.get(k) or {}).get('data') or {}).get('items') or []

    def ok(self, k):
        return (self.facts.get(k) or {}).get('status') in ('ok', 'partial')

    def res(self, cid):
        x = self.by.get(cid)
        return x['result'] if x else 'not_assessed'


def tag(result):
    lab, col = RES[result]
    return g(lab, col)


def stack(rows, w=FW, label_w=150, bar_h=13, gap=7, legend=True):
    """Horizontal stacked bars: rows = [(label, [(value, colour), ...])]; each bar scaled to its own total."""
    h = len(rows) * (bar_h + gap) + (20 if legend else 6)
    d = Drawing(w, h)
    plot = w - label_w - 40
    for i, (lab, segs) in enumerate(rows):
        y = h - 4 - (i + 1) * (bar_h + gap) + gap
        tot = sum(v for v, _ in segs) or 1
        x = label_w
        for v, col in segs:
            bw = plot * v / tot
            if bw > 0:
                d.add(Rect(x, y, bw, bar_h, fillColor=col, strokeColor=colors.white, strokeWidth=.6))
                if bw > 16:
                    R._txt(d, x + bw / 2, y + 3.5, str(v), 7.5, colors.white, 'middle', True)
            x += bw
        R._txt(d, label_w - 6, y + 3.5, str(lab)[:40], 8.5, INK, 'end')
        R._txt(d, label_w + plot + 5, y + 3.5, str(tot), 8, MUTED)
    if legend:
        for k, (lab, col) in enumerate((('Passed', GREEN), ('Gap', RED), ('Not assessed / N/A', GREY))):
            d.add(Rect(label_w + k * 95, 2, 9, 9, fillColor=col, strokeColor=None))
            R._txt(d, label_w + k * 95 + 13, 3.5, lab, 8.5, INK)
    return d


def sample(lst, n=12):
    def one(x):
        if isinstance(x, str):
            return x
        if isinstance(x, dict):
            return ' – '.join(', '.join(map(str, v)) if isinstance(v, list) else str(v) for v in x.values() if v not in (None, '', []))
        return str(x)
    lst = [one(x) for x in lst]
    return ', '.join(E(x) for x in lst[:n]) + (f' and {len(lst) - n} more' if len(lst) > n else '')


def finding_rows(c, ids):
    rows = [['Control', 'Result', 'What was observed']]
    for i in ids:
        x = c.by.get(i)
        if x:
            rows.append([f"<b>{E(i)}</b> {E(x['title'])}", tag(x['result']), E(x['observed'])])
    return table(rows, [FW * .32, FW * .12, FW * .56]) if len(rows) > 1 else None


# ---------------------------------------------------------------- cover and contents
def cover(S, c):
    S.append(Band(FW))
    S.append(Spacer(1, 26 * mm))
    S.append(Paragraph(f'<font name="{FB}" size="9.5" color="{BLUE.hexval()}">{"&nbsp;&nbsp;&nbsp;".join(" ".join(E(w)) for w in c.customer.upper().split())}</font>', st('eb', leading=14)))
    S.append(Spacer(1, 10))
    S.append(Paragraph('Microsoft 365 Security, Governance &amp; Audit Review', st('ct', fontName=FB, fontSize=29, leading=34, textColor=NAVY)))
    r = Table([['']], colWidths=[FW], rowHeights=[3])
    r.setStyle(TableStyle([('LINEABOVE', (0, 0), (-1, 0), 2, colors.HexColor('#25aadd'))]))
    S.append(r)
    S.append(Paragraph('Who can access company information, how well devices are protected, and whether activity can be proven', st('cs', fontSize=12.5, leading=17, textColor=MUTED, spaceBefore=6, spaceAfter=14)))
    t = c.cov
    tiles(S, [(f"{t['assessed']} of {t['total']}", 'controls assessed', 'navy'), (str(t['gap']), 'gaps found', 'navy'), (str(sum(1 for x in c.gaps if x['severity'] == 'High')), 'high-severity gaps', 'navy'),
              (str(t['not_assessed']), 'not assessed (not counted as passes)', 'green')], big=21)
    S.append(Spacer(1, 30 * mm))
    S.append(Paragraph('Scope', st('sc', fontName=FB, fontSize=9.5, textColor=NAVY, spaceAfter=2)))
    users = len(c.items('users'))
    S.append(Paragraph(f"Tenant {E(c.run.get('tenant_name') or c.run.get('tenant_id') or '')} · {users:,} directory users · {len([s for s in c.subs if s['subsidiary'] != '(unattributed)'])} subsidiaries identified", st('sd', fontSize=9, leading=12, textColor=MUTED)))
    S.append(Paragraph('Read-only collection through Microsoft Graph · Evidence as at ' + c.when, st('sd2', fontSize=9, leading=12, textColor=MUTED, spaceAfter=10)))
    S.append(Paragraph(c.when, st('dt', fontName=FB, fontSize=9.5, textColor=NAVY, spaceAfter=1)))
    S.append(Paragraph(f'Confidential – prepared for {E(c.customer)}', st('cf', fontName=R.FI, fontSize=8.5, textColor=MUTED)))
    S.append(PageBreak())


def doc_control(S, c):
    S.append(Paragraph('Document control', R.H1))
    r = Table([['']], colWidths=[FW], rowHeights=[3])
    r.setStyle(TableStyle([('LINEABOVE', (0, 0), (-1, 0), 2, GREEN)]))
    S.append(r)
    S.append(Spacer(1, 8))
    S.append(table([['Item', 'Detail'], ['Reference', 'M365-' + E(c.run['id'])], ['Customer', E(c.customer)], ['Tenant', E(c.run.get('tenant_name') or c.run.get('tenant_id') or '')], ['Version', '1.0 (draft for customer review)'],
                    ['Classification', 'Confidential'], ['Evidence collected', E(str(c.run.get('finished') or c.run.get('started'))[:16].replace('T', ' ')) + ' UTC'], ['Issued', E(c.when)], ['Rule set', E(c.run['ruleset'])],
                    ['Prepared by', 'Noventiq | Seven Seas Technology'], ['Reviewed by', 'To be assigned before issue'], ['Connection used', 'Signed-in assessor (read-only)' if c.run.get('option') == 'A' else 'Customer-approved connection (read-only)']], [FW * .3, FW * .7]))
    S.append(Spacer(1, 10))
    S.append(Paragraph('This report contains configuration and activity metadata read from the customer tenant. It does not contain file, mail or chat content. It is confidential to the customer named above and to Noventiq | Seven Seas Technology and must not be shared further without the customer\'s permission.', NOTE))
    S.append(PageBreak())


def contents(S, c):
    S.append(Paragraph('Contents', R.H1))
    r = Table([['']], colWidths=[FW], rowHeights=[3])
    r.setStyle(TableStyle([('LINEABOVE', (0, 0), (-1, 0), 2, GREEN)]))
    S.append(r)
    S.append(Spacer(1, 10))
    rows = [[Paragraph(f'<font name="{FB}" size="12" color="{NAVY.hexval()}">{i}</font>', st('n')),
             [Paragraph(f'<font name="{FB}" size="12" color="{NAVY.hexval()}">{E(t)}</font>', st('t', leading=15)), Paragraph(f'<font color="{MUTED.hexval()}">{E(s)}</font>', st('s', fontSize=9.5, leading=12))]] for i, (k, t, s) in enumerate(c.chapters, 1)]
    t = Table(rows, colWidths=[30, FW - 30])
    t.setStyle(TableStyle([('VALIGN', (0, 0), (-1, -1), 'TOP'), ('BOTTOMPADDING', (0, 0), (-1, -1), 4), ('LINEBELOW', (0, 0), (-1, -1), .4, RULE)]))
    S.append(t)
    S.append(PageBreak())


# ---------------------------------------------------------------- chapters
def ch_summary(S, c):
    h1(S, c.n('summary'), 'Executive Summary')
    t = c.cov
    hi = [x for x in c.gaps if x['severity'] == 'High']
    top = '; '.join(E(x['title'].lower()) for x in hi[:3]) or 'no high-severity gaps'
    callout(S, f'Bottom line: {E(c.customer)}', f"{t['gap']} of the {t['assessed']} controls that could be assessed show a gap, {len(hi)} of them high severity. The most urgent: {top}. "
            f"A further {t['not_assessed']} controls could not be assessed in this run; they are listed in chapter {c.n('na')} and are not counted as passes.", color=RED if hi else GREEN, bg=colors.HexColor('#fbeaea') if hi else R.TILE_GREEN)
    tiles(S, [(str(t['total']), 'controls in scope', 'navy'), (str(t['passed']), 'passed', 'green'), (str(t['gap']), 'gaps', 'navy'), (str(t['not_assessed']), 'not assessed', 'navy')], big=22)
    S.append(Paragraph('The five questions we were asked', H2))
    S.append(Paragraph('Each question is answered from the controls that bear on it. A question is only marked "answered" when every related control was assessed.', BODY))
    rows = [['Question', 'Where the answer lives', 'What we found']]
    for q, plat, ids in QUESTIONS:
        xs = [c.by[i] for i in ids if i in c.by]
        na = [x for x in xs if x['result'] == 'not_assessed']
        gp = [x for x in xs if x['result'] == 'gap']
        if gp:
            txt = f"{len(gp)} gap(s): " + '; '.join(E(x['title']) for x in gp[:3])
        else:
            txt = 'No gap among the controls assessed.'
        if na:
            txt += f" <font color='{MUTED.hexval()}'>{len(na)} related control(s) not assessed ({', '.join(x['control_id'] for x in na[:5])}).</font>"
        rows.append([f'<b>{E(q)}</b>', E(plat), txt])
    S.append(table(rows, [FW * .26, FW * .22, FW * .52]))
    S.append(Paragraph('What to do first', H2))
    bl = [f"<b>{E(x['control_id'])} {E(x['title'])}:</b> {E(x['recommendation'])}" for x in hi[:5]]
    bullets(S, bl or ['No high-severity gaps were found in the controls assessed.'])
    wk = [x for x in c.checks if x['result'] == 'passed' and x['severity'] in ('High', 'Medium') and x['evidence_type'] != 'customer_stated'][:5]
    if wk:
        S.append(Paragraph('What is working', H2))
        bullets(S, [f"<b>{E(x['control_id'])} {E(x['title'])}:</b> {E(x['observed'])}" for x in wk])
    S.append(Paragraph('Decision requested', H2))
    S.append(Paragraph(f"Nominate an owner for each of the {len(hi)} High-severity gaps so remediation can start within 30 days, and authorise the three practical tests (chapter {c.n('tests')}).", BODY))
    from reportlab.platypus import KeepTogether
    S.append(KeepTogether([Paragraph('Controls by domain', H2), stack([(f"{k} {v['name']}", [(v['passed'], GREEN), (v['gap'], RED), (v['not_assessed'] + v['not_applicable'], GREY)]) for k, v in c.run['summary']['domains'].items()], label_w=195)]))
    S.append(PageBreak())


def ch_method(S, c):
    h1(S, c.n('method'), 'Scope, Method & How to Read This Report')
    S.append(Paragraph('What was done', H2))
    bullets(S, ['The review reads configuration and activity metadata from the Microsoft 365 tenant through Microsoft Graph, with read-only permissions. Nothing was changed in the tenant.',
                'Each control is judged by a fixed, versioned rule (rule set %s). No model decides a result: AI only explains results that the rules have already produced.' % E(c.run['ruleset']),
                'It is not a penetration test, and it does not prove that every user, file or device is covered. Where a source could not be read, the control says so instead of passing.'])
    S.append(Paragraph('How to read a result', H2))
    S.append(table([['Result', 'Meaning'], [g('Passed', GREEN), 'The evidence collected meets the expected control.'], [g('Gap', RED), 'The evidence shows the control is missing or weaker than expected.'],
                    [g('Not assessed', MUTED), 'The evidence could not be collected (permission, licence, endpoint, or not collected in this release). Never counted as a pass.'], [g('Not applicable', MUTED), 'The feature is not in use in this tenant.']], [FW * .18, FW * .82]))
    S.append(Spacer(1, 6))
    S.append(table([['Evidence type', 'Meaning'], ['Configuration reviewed', 'A setting or policy read from the tenant.'], ['Activity observed', 'Sign-in, usage or sync activity read from the tenant.'], ['Customer stated', 'Provided by the customer, not verified.'],
                    ['Control tested', 'A person ran an authorised test and recorded the result (chapter %d).' % c.n('tests')]], [FW * .26, FW * .74]))
    sc = c.run.get('secure_score')
    if sc:
        S.append(Paragraph(f"Microsoft Secure Score is reported by Microsoft and is shown here for reference only: <b>{sc['current']:.0f} of {sc['max']:.0f}</b>. It is a different measure from this review's coverage and is not combined with it.", BODY))
    S.append(Paragraph('Collection health', H2))
    rows = [['Source', 'Status', 'Collected', 'Note']]
    for k, v in c.run['collectors'].items():
        col = GREEN if v['status'] == 'ok' else ORANGE if v['status'] == 'partial' else RED
        rows.append([E(k), g(v['status'], col), E((v.get('collected_at') or '')[:16].replace('T', ' ')), E(v.get('error') or ('Truncated at the safety limit; counts are a lower bound.' if v.get('truncated') else ''))[:140]])
    S.append(table(rows, [FW * .17, FW * .12, FW * .18, FW * .53]))
    S.append(PageBreak())


def ch_cover(S, c):
    h1(S, c.n('cover'), 'Coverage by Domain', 'Coverage is shown as counts with their denominator. There is no combined score.')
    S.append(stack([(f"{k} {v['name']}", [(v['passed'], GREEN), (v['gap'], RED), (v['not_assessed'] + v['not_applicable'], GREY)]) for k, v in c.run['summary']['domains'].items()], label_w=195))
    d = c.run['summary']['domains']
    S.append(table([['Domain', 'Controls', 'Passed', 'Gaps', 'Not assessed', 'N/A']] + [[E(f'{k} {v["name"]}'), str(v['total']), str(v['passed']), str(v['gap']), str(v['not_assessed']), str(v['not_applicable'])] for k, v in d.items()] +
                   [['<b>Total</b>', f"<b>{c.cov['total']}</b>", f"<b>{c.cov['passed']}</b>", f"<b>{c.cov['gap']}</b>", f"<b>{c.cov['not_assessed']}</b>", f"<b>{c.cov['not_applicable']}</b>"]],
                   [FW * .42, FW * .11, FW * .11, FW * .1, FW * .15, FW * .11], align_right=(1, 2, 3, 4, 5)))
    S.append(Paragraph(E(c.cov['note']), NOTE))
    S.append(PageBreak())


def ch_frame(S, c):
    from m365_meta import FRAMEWORKS
    h1(S, c.n('frame'), 'Framework Alignment', 'Which controls in this review relate to the frameworks customers and insurers ask about.')
    callout(S, 'How to read this:', 'The mapping is at area level (for example "MFA for administrators"). It shows which of our controls bear on a framework area; it is not a compliance score or a pass rate for that framework. Control numbers and versions differ between benchmark releases, so confirm them against the version the customer uses.', color=ORANGE, bg=colors.HexColor('#fdf3e3'))
    rows = [['Framework', 'Related controls', 'Passed', 'Gaps', 'Not assessed']]
    detail = {}
    for fw in FRAMEWORKS:
        rel = [x for x in c.checks if any(f['framework'] == fw for f in x.get('frameworks', []))]
        rows.append([E(fw), str(len(rel)), str(sum(1 for x in rel if x['result'] == 'passed')), str(sum(1 for x in rel if x['result'] == 'gap')), str(sum(1 for x in rel if x['result'] == 'not_assessed'))])
        detail[fw] = rel
    S.append(table(rows, [FW * .42, FW * .17, FW * .13, FW * .13, FW * .15], align_right=(1, 2, 3, 4)))
    for fw in FRAMEWORKS:
        areas = {}
        for x in detail[fw]:
            for f in x['frameworks']:
                if f['framework'] == fw:
                    areas.setdefault(f['area'], []).append(x)
        if not areas:
            continue
        S.append(Paragraph(E(fw), H2))
        S.append(table([['Area', 'Controls', 'Result']] + [[E(a), E(', '.join(x['control_id'] for x in xs)), ' '.join(tag(r) for r in sorted({x['result'] for x in xs}, key=['gap', 'not_assessed', 'passed', 'not_applicable'].index))] for a, xs in sorted(areas.items())], [FW * .4, FW * .35, FW * .25]))
    S.append(PageBreak())


EVIDENCE = [('Is multi-factor authentication required for all users?', ['CA-02', 'IDN-02']), ('Is multi-factor authentication required for administrators?', ['CA-03', 'IDN-01']), ('Is legacy authentication blocked?', ['IDN-03']),
            ('Are administrator rights limited and reviewed?', ['PRV-01', 'PRV-03', 'PRV-04']), ('Are company laptops managed and compliant before they reach company data?', ['DEV-01', 'CA-04']), ('Are devices encrypted?', ['DEV-02']),
            ('Is external sharing restricted?', ['COL-01']), ('Is audit logging available?', ['OBS-01']), ('Are security alerts reviewed and owned?', ['OBS-02', 'QST-06']), ('Is email spoofing protection in place?', ['EML-01']),
            ('Are leavers removed promptly?', ['IDN-05', 'QST-03']), ('Is there a tested incident response procedure?', ['QST-01']), ('Are Microsoft 365 backups tested?', ['QST-07'])]


def ch_evid(S, c):
    h1(S, c.n('evid'), 'Evidence Pack', 'Answers to questions insurers, auditors and Cyber Essentials-style questionnaires commonly ask. Each answer points to the control and the source behind it; gaps are stated openly.')
    rows = [['Question', 'Answer', 'Evidence']]
    for q, ids in EVIDENCE:
        xs = [c.by[i] for i in ids if i in c.by]
        if any(x['result'] == 'gap' for x in xs):
            ans = g('No: gap found', RED)
        elif xs and all(x['result'] == 'passed' for x in xs):
            ans = g('Yes: evidenced' + (' (customer stated)' if any(x['evidence_type'] == 'customer_stated' for x in xs) else ''), GREEN)
        else:
            ans = g('Not evidenced', MUTED)
        ev = '; '.join(f"{x['control_id']} {x['result'].replace('_', ' ')} · {x['evidence_type'].replace('_', ' ')}" + (f" · {x['source_endpoint'][:48]}" if x['evidence_type'] != 'customer_stated' else '') for x in xs)
        rows.append([E(q), ans, E(ev)])
    S.append(table(rows, [FW * .36, FW * .17, FW * .47]))
    S.append(Paragraph('"Customer stated" answers come from the customer and are not verified from the tenant. "Not evidenced" means we could not collect the evidence, not that the control is absent.', NOTE))
    S.append(PageBreak())


def ch_identity(S, c):
    h1(S, c.n('identity'), 'Identity & Authentication', 'Who can sign in, how strongly they are authenticated, and which accounts should no longer exist.')
    us = c.items('users')
    mem = [u for u in us if u['type'] == 'Member' and u['enabled']]
    gu = [u for u in us if u['type'] == 'Guest']
    mfa = c.items('mfa')
    adm = [m for m in mfa if m['admin']]
    tiles(S, [(f"{len(mem):,}", 'enabled member users', 'navy'), (f"{len(gu):,}", 'guest accounts', 'navy'), (pct(sum(1 for m in mfa if m['mfa'] and m['type'] != 'guest'), len([m for m in mfa if m['type'] != 'guest'])), 'members registered for MFA', 'green'),
              (f"{sum(1 for m in adm if m['mfa'])} of {len(adm)}", 'administrators with MFA', 'green')], big=20)
    t = finding_rows(c, ['IDN-01', 'IDN-02', 'IDN-03', 'IDN-04', 'IDN-05', 'IDN-06', 'IDN-07', 'IDN-09', 'IDN-08', 'IDN-10', 'IDN-11', 'IDN-12', 'ORG-01'])
    if t:
        S.append(t)
    sub = [s for s in c.subs if s['mfa_checked'] and s['subsidiary'] != '(unattributed)']
    if sub:
        S.append(Paragraph('MFA registration by subsidiary', H2))
        S.append(hbar_chart([(s['subsidiary'], 100 * s['mfa_registered'] / s['mfa_checked']) for s in sorted(sub, key=lambda s: s['mfa_registered'] / s['mfa_checked'])[:12]], fmt=lambda v: f'{v:.0f}%', dark_n=None))
        S.append(Paragraph('Registration shows users are able to use MFA; it does not show it is required. See Conditional Access.', NOTE))
    for i in ('IDN-01', 'IDN-04'):
        x = c.by.get(i)
        if x and x['items']:
            S.append(Paragraph(f"{E(x['title'])}: affected accounts ({x['items_total']})", H3))
            S.append(Paragraph(sample(x['items'], 15), st('smp', fontSize=8.5, leading=11, textColor=MUTED)))
    S.append(PageBreak())


def ch_ca(S, c):
    h1(S, c.n('ca'), 'Conditional Access', 'Conditional Access is where "who, from which device, doing what" is enforced. A policy that is report-only or disabled protects nothing.')
    ps = c.items('ca')
    on = [p for p in ps if p['state'] == 'enabled']
    tiles(S, [(str(len(ps)), 'policies', 'navy'), (str(len(on)), 'enforced', 'green'), (str(sum(1 for p in ps if p['state'] == 'enabledForReportingButNotEnforced')), 'report-only', 'navy'), (str(sum(1 for p in ps if p['state'] == 'disabled')), 'disabled', 'navy')], big=22)
    rows = [['Policy', 'State', 'Applies to', 'Grant', 'Exclusions']]
    for p in sorted(ps, key=lambda p: (p['state'] != 'enabled', p['name'] or ''))[:30]:
        who = 'All users' if 'All' in p['inc_users'] else (f"{len(p['inc_roles'])} role(s)" if p['inc_roles'] else f"{len(p['inc_users'])} user(s), {len(p['inc_groups'])} group(s)")
        ex = f"{len(p['exc_users'])}u/{len(p['exc_groups'])}g/{len(p['exc_roles'])}r" if (p['exc_users'] or p['exc_groups'] or p['exc_roles']) else 'None'
        rows.append([E(p['name']), g(p['state'].replace('enabledForReportingButNotEnforced', 'report-only'), GREEN if p['state'] == 'enabled' else ORANGE), E(who), E(', '.join(p['grant'] + (['auth strength'] if p['auth_strength'] else [])) or 'block/none'), ex])
    if ps:
        S.append(table(rows, [FW * .3, FW * .12, FW * .2, FW * .24, FW * .14]))
    t = finding_rows(c, ['CA-01', 'CA-02', 'CA-03', 'CA-04', 'CA-05'])
    S.append(Paragraph('Findings', H2))
    if t:
        S.append(t)
    S.append(Paragraph('Exclusions are listed as users/groups/roles. Graph does not hold an owner or an expiry for each exclusion; record both for every one.', NOTE))
    S.append(PageBreak())


def ch_priv(S, c):
    h1(S, c.n('priv'), 'Privileged Access', 'Administrator roles are the highest-impact access in the tenant.')
    ra = c.items('role_assign')
    pr = [x for x in ra if x['privileged']]
    el = c.items('role_elig')
    byrole = {}
    for x in pr:
        byrole.setdefault(x['role'], {'user': 0, 'guest': 0, 'sp': 0, 'group': 0})
        k = 'group' if x['type'] == 'group' else 'sp' if x['type'] == 'servicePrincipal' else 'guest' if x.get('user_type') == 'Guest' else 'user'
        byrole[x['role']][k] += 1
    tiles(S, [(str(len(pr)), 'permanent privileged assignments', 'navy'), (str(len(el)), 'eligible (just-in-time) assignments', 'green'), (str(sum(v['guest'] for v in byrole.values())), 'guests with a privileged role', 'navy'),
              (str(sum(v['sp'] for v in byrole.values())), 'service principals with a privileged role', 'navy')], big=22)
    if byrole:
        S.append(Paragraph('Permanent assignments by role', H2))
        S.append(hbar_chart(sorted([(k, sum(v.values())) for k, v in byrole.items()], key=lambda kv: -kv[1])[:12], fmt=lambda v: f'{v:.0f}', dark_n=None))
        S.append(table([['Role', 'Users', 'Guests', 'Service principals', 'Groups']] + [[E(k), str(v['user']), str(v['guest']), str(v['sp']), str(v['group'])] for k, v in sorted(byrole.items(), key=lambda kv: -sum(kv[1].values()))],
                       [FW * .4, FW * .15, FW * .15, FW * .18, FW * .12], align_right=(1, 2, 3, 4)))
    t = finding_rows(c, ['PRV-01', 'PRV-02', 'PRV-03', 'PRV-04', 'PRV-06', 'PRV-05'])
    S.append(Paragraph('Findings', H2))
    if t:
        S.append(t)
    gs = c.items('groups')
    if gs:
        S.append(Paragraph('Groups that hold a privileged role', H2))
        S.append(table([['Group', 'Roles', 'Members']] + [[E(x['group']), E(', '.join(x['roles'])), str(len(x.get('members') or [])) if not x.get('error') else 'not readable'] for x in gs[:20]], [FW * .4, FW * .42, FW * .18]))
    S.append(PageBreak())


def ch_apps(S, c):
    h1(S, c.n('apps'), 'Applications & Workload Identities', 'Applications act without a person present. Their secrets, owners and permissions need the same discipline as user accounts.')
    ap = c.items('apps')
    gr = c.items('grants')
    exp = sum(1 for a in ap if any(s['end'] and s['end'] < dt.datetime.now(dt.timezone.utc).isoformat() for s in a['secrets']))
    tiles(S, [(str(len(ap)), 'app registrations', 'navy'), (str(exp), 'with an expired secret', 'navy'), (str(sum(1 for a in ap if not a['owners'])), 'with no owner', 'navy'), (str(sum(1 for a in ap if a['risky_app_perms'])), 'requesting high-risk app permissions', 'navy')], big=22)
    t = finding_rows(c, ['WLI-01', 'WLI-02', 'WLI-03', 'APP-01', 'APP-02'])
    if t:
        S.append(t)
    risky = [a for a in ap if a['risky_app_perms']]
    if risky:
        S.append(Paragraph('Applications requesting high-risk permissions', H2))
        S.append(table([['Application', 'Permissions requested', 'Owners']] + [[E(a['name']), E(', '.join(a['risky_app_perms'])), str(a['owners'])] for a in risky[:25]], [FW * .35, FW * .55, FW * .1]))
        S.append(Paragraph('These are permissions an application asks for. Whether an administrator has consented to them is a separate check; confirm in Enterprise applications.', NOTE))
    x = c.by.get('APP-01')
    if x and x['items']:
        S.append(Paragraph('Tenant-wide delegated grants with high-risk scopes', H2))
        S.append(table([['Client application (object id)', 'Scopes']] + [[E(i['client']), E(', '.join(i['scopes']))] for i in x['items'][:20]], [FW * .5, FW * .5]))
    S.append(PageBreak())


def ch_dev(S, c):
    h1(S, c.n('dev'), 'Devices', 'Whether the laptop that opens company data is managed, encrypted and compliant. Only devices enrolled in Intune are visible here; unmanaged devices are what Conditional Access must block.')
    dv = c.items('devices')
    comp = sum(1 for d in dv if d['state'] == 'compliant')
    tiles(S, [(f"{len(dv):,}", 'managed devices', 'navy'), (pct(comp, len(dv)), 'compliant', 'green'), (pct(sum(1 for d in dv if d['enc']), len(dv)), 'encrypted', 'green'), (str(sum(1 for d in dv if d['state'] != 'compliant')), 'not compliant', 'navy')], big=22)
    t = finding_rows(c, ['DEV-01', 'DEV-02', 'DEV-03', 'DEV-04', 'DEV-06', 'DEV-07', 'CA-04', 'DEV-05'])
    if t:
        S.append(t)
    sb = [s for s in c.subs if s.get('devices')]
    if sb:
        S.append(Paragraph('Compliance by subsidiary', H2))
        S.append(stack([(s['subsidiary'], [(s['devices'] - s['devices_noncompliant'], GREEN), (s['devices_noncompliant'], RED)]) for s in sb[:14]], legend=False))
        S.append(Paragraph('Green: compliant. Red: not compliant. A device belongs to the subsidiary of its primary user.', NOTE))
    os_ = {}
    for d in dv:
        o = os_.setdefault(d['os'] or 'Unknown', {'n': 0, 'bad': 0})
        o['n'] += 1
        o['bad'] += 1 if d['state'] != 'compliant' else 0
    if os_:
        S.append(table([['Operating system', 'Devices', 'Not compliant']] + [[E(k), str(v['n']), str(v['bad'])] for k, v in sorted(os_.items(), key=lambda kv: -kv[1]['n'])], [FW * .5, FW * .25, FW * .25], align_right=(1, 2)))
    x = c.by.get('DEV-01')
    if x and x['items']:
        S.append(Paragraph(f"Non-compliant devices ({x['items_total']})", H3))
        S.append(Paragraph(sample(x['items'], 20), st('smp', fontSize=8.5, leading=11, textColor=MUTED)))
    S.append(PageBreak())


def ch_data(S, c):
    h1(S, c.n('data'), 'Data, Email & Monitoring', 'Sharing settings, whether your mail domains can be spoofed, and whether security would see an incident.')
    t = finding_rows(c, ['COL-01', 'COL-02', 'EML-01', 'EML-02', 'EML-03', 'OBS-01', 'OBS-02', 'HYB-01', 'IDN-09'])
    if t:
        S.append(t)
    dn = c.items('dns')
    if dn:
        S.append(Paragraph('Mail authentication by domain (public DNS)', H2))
        rows = [['Domain', 'SPF', 'DMARC', 'MX']]
        for d in dn[:30]:
            if d.get('error'):
                rows.append([E(d['domain']), 'lookup failed', '', ''])
                continue
            dm = (d['dmarc'][0] if d['dmarc'] else '')
            pol = 'reject' if 'p=reject' in dm.lower().replace(' ', '') else 'quarantine' if 'p=quarantine' in dm.lower().replace(' ', '') else 'none' if dm else 'missing'
            rows.append([E(d['domain']), g('present', GREEN) if d['spf'] else g('missing', RED), g(pol, GREEN if pol in ('reject', 'quarantine') else RED), 'yes' if d['mx'] else 'no'])
        S.append(table(rows, [FW * .46, FW * .18, FW * .2, FW * .16]))
    al = c.items('alerts')
    if al:
        S.append(Paragraph('Recent security alerts', H2))
        sv = {}
        for a in al:
            sv[a['sev'] or 'unknown'] = sv.get(a['sev'] or 'unknown', 0) + 1
        S.append(hbar_chart(sorted(sv.items(), key=lambda kv: -kv[1]), fmt=lambda v: f'{v:.0f}', dark_n=None))
    callout(S, 'Not assessed here:', 'file and sharing-link activity in Microsoft Purview Audit, sensitivity labels and DLP, Defender for Office 365 policies, and who receives alert notifications. Chapter %d explains what is needed.' % c.n('na'), color=ORANGE, bg=colors.HexColor('#fdf3e3'))
    S.append(PageBreak())


def ch_lic(S, c):
    h1(S, c.n('lic'), 'Licensing & Adoption', 'What the tenant pays for, what is assigned and what is used.')
    sk = [s for s in c.items('skus') if s['status'] == 'Enabled' and s['purchased']]
    if sk:
        rows = [['Subscription (SKU)', 'Purchased', 'Assigned', 'Unassigned', 'Unassigned %']]
        for s in sorted(sk, key=lambda s: -(s['purchased'] - s['consumed']))[:30]:
            un = s['purchased'] - s['consumed']
            rows.append([E(s['part']), f"{s['purchased']:,}", f"{s['consumed']:,}", f'{un:,}', pct(un, s['purchased'])])
        S.append(table(rows, [FW * .4, FW * .15, FW * .15, FW * .15, FW * .15], align_right=(1, 2, 3, 4)))
    S.append(Paragraph('Findings', H2))
    t = finding_rows(c, ['LIC-01', 'LIC-02', 'LIC-03', 'LIC-04', 'LIC-08'])
    if t:
        S.append(t)
    S.append(Paragraph('Overlap is indicative: add-on licences that legitimately stack are not modelled. Confirm each pair against the Microsoft licensing guide before removing a licence.', NOTE))
    S.append(PageBreak())


def ch_cop(S, c):
    h1(S, c.n('cop'), 'Copilot & Cowork Readiness', 'Copilot and Cowork act with the permissions of each signed-in user, so readiness is about who holds the licence, how they sign in and what they can already reach.')
    cs = [s for s in c.items('skus') if (s.get('part') or '').lower().startswith('microsoft_365_copilot')]
    if cs:
        S.append(table([['Copilot subscription', 'Purchased', 'Assigned', 'Unassigned']] + [[E(s['part']), f"{s['purchased']:,}", f"{s['consumed']:,}", f"{s['purchased'] - s['consumed']:,}"] for s in cs], [FW * .46, FW * .18, FW * .18, FW * .18], align_right=(1, 2, 3)))
    else:
        S.append(Paragraph('No Microsoft 365 Copilot subscription was found. The checks below that depend on a Copilot licence show as not applicable until one is purchased; the readiness items still apply to a planned rollout.', BODY))
    S.append(Paragraph('Findings', H2))
    t = finding_rows(c, ['COP-02', 'COP-03', 'COP-04', 'COP-05', 'COP-06', 'COP-07', 'COP-08', 'QST-10', 'QST-11', 'QST-12', 'QST-13', 'COP-01', 'PPL-01'])
    if t:
        S.append(t)
    callout(S, 'How Cowork is governed:', 'Cowork needs a Microsoft 365 Copilot licence and is billed by usage (Copilot Credits) under spending policies set in the Microsoft 365 admin centre by a Global or Billing administrator. Plugins, model families (including preview models) and browser use are admin settings. These settings are not readable with read-only roles, so they are captured as customer statements or screenshots and shown as not assessed until evidence is supplied.', color=BLUE, bg=R.TILE_GREEN)
    S.append(PageBreak())


def secure_score_block(S, c):
    S.append(Paragraph('Microsoft Secure Score and Defender for Cloud Apps', H2))
    d = ((c.facts.get('securescore') or {}).get('data') or {})
    cur, mx = d.get('current'), d.get('max')
    h = [x for x in d.get('history') or [] if x.get('current') is not None]
    q = c.by.get('QST-14')
    st_ = (c.by.get('MDC-01') or {}).get('result', 'not_assessed')
    if cur is not None and mx:
        chg = f"{h[0]['current'] - h[-1]['current']:+.1f}" if len(h) > 1 else 'n/a'
        tiles(S, [(f'{cur:g} of {mx:g}', 'current Secure Score', 'navy'), (f'{100 * cur / mx:.0f}%', 'of the maximum', 'navy'), (chg, f"points since {h[-1]['date']}" if len(h) > 1 else 'trend not available', 'navy'),
                  ({'passed': 'In use', 'gap': 'Actions open', 'not_assessed': 'Not assessed'}.get(st_, 'Not assessed'), 'Defender for Cloud Apps', 'green' if st_ == 'passed' else 'navy')], big=20)
    else:
        tiles(S, [('n/a', 'current Secure Score', 'navy'), ('n/a', 'trend', 'navy'), ({'passed': 'In use', 'gap': 'Actions open'}.get(st_, 'Not assessed'), 'Defender for Cloud Apps', 'navy')], big=20)
        callout(S, 'Secure Score was not read:', 'The Secure Score permission has not been consented for this tenant. Grant SecurityEvents.Read.All and run again, or read the score in the Defender portal (Exposure management > Secure score) and record it with the customer target in control QST-14 below.', color=ORANGE, bg=colors.HexColor('#fdf3e3'))
    t = finding_rows(c, ['OBS-06', 'MDC-01', 'DSC-05', 'QST-14'])
    if t:
        S.append(t)
    if not q or q['result'] == 'not_assessed':
        S.append(Paragraph('The customer expectation is not recorded yet. The work effort for data protection actions is defined from the current score plus the customer target and scope, so record both in QST-14 before an effort estimate is given.', NOTE))
    S.append(Paragraph('Defender for Cloud Apps policies, connected apps, Cloud Discovery and session controls cannot be read with Microsoft Graph. Ask the customer for a Defender portal export of these (Cloud apps > Policies, App connectors, Cloud Discovery), or approve a separate read-only connection to the Defender for Cloud Apps API.', NOTE))


def ch_dsec(S, c):
    h1(S, c.n('dsec'), 'Data Security & Governance', 'What Purview, Secure Score, identity governance and Defender can show with read-only roles, and what needs an export.')
    secure_score_block(S, c)
    S.append(Paragraph('Data security (Purview)', H2))
    t = finding_rows(c, ['DSC-01', 'DSC-02', 'DSC-03', 'DSC-04', 'DSC-05', 'DSC-06', 'DSC-07', 'COL-02', 'QST-04'])
    if t:
        S.append(t)
    S.append(Paragraph('Governance and policy', H2))
    t = finding_rows(c, ['GOV-01', 'GOV-02', 'GOV-03', 'GOV-04', 'GOV-05', 'QST-02', 'QST-03', 'QST-05'])
    if t:
        S.append(t)
    S.append(Paragraph('Detection and response', H2))
    t = finding_rows(c, ['OBS-04', 'OBS-05', 'OBS-02', 'OBS-03', 'OBS-07'])
    if t:
        S.append(t)
    S.append(Paragraph('Licensing hygiene', H2))
    t = finding_rows(c, ['LIC-05', 'LIC-06', 'LIC-07'])
    if t:
        S.append(t)
    S.append(PageBreak())


def ch_subs(S, c):
    h1(S, c.n('subs'), 'Subsidiary View', 'Built from the company name on each user. Nothing is inferred from a name or a domain; users without a company name appear as unattributed.')
    if not c.subs:
        S.append(Paragraph('No user data was collected.', BODY))
    else:
        rows = [['Subsidiary', 'Users', 'Members', 'Guests', 'MFA registered', 'Privileged', 'Devices', 'Not compliant']]
        for s in c.subs[:40]:
            rows.append([E(s['subsidiary']), f"{s['users']:,}", f"{s['enabled_members']:,}", str(s['guests']), f"{s['mfa_registered']} of {s['mfa_checked']}", str(s['privileged']), str(s.get('devices', 0)), str(s.get('devices_noncompliant', 0))])
        S.append(table(rows, [FW * .26, FW * .09, FW * .1, FW * .09, FW * .16, FW * .1, FW * .09, FW * .11], align_right=(1, 2, 3, 5, 6, 7)))
        un = [s for s in c.subs if s['subsidiary'].startswith('(')]
        x = c.by.get('ORG-01')
        if x:
            callout(S, 'Attribution:', E(x['observed']) + ' A subsidiary mapping (a group per subsidiary, or a mapping file with an owner for each) is needed before results can be signed off per subsidiary.', color=ORANGE, bg=colors.HexColor('#fdf3e3'))
    org = (c.facts.get('org') or {}).get('data') or {}
    if org.get('domains'):
        S.append(Paragraph('Tenant and domains', H2))
        S.append(Paragraph(f"One tenant was assessed ({E(org.get('name'))}). Verified domains: {sample(org['domains'], 25)}. Whether the other subsidiaries sit in this tenant or in separate tenants must be confirmed with the customer; each separate tenant needs its own run.", BODY))
    S.append(PageBreak())


def ch_gaps(S, c):
    h1(S, c.n('gaps'), 'Priority Gaps in Detail', 'Every gap, High severity first. Each shows the evidence, the business impact and what to do.')
    for i, x in enumerate(c.gaps[:40], 1):
        lines = [('Observed:', E(x['observed']), NAVY)]
        if x['items']:
            lines.append(('Affected:', sample(x['items'], 8), NAVY))
        conf = {'configuration': 'Verified from the tenant', 'activity': 'Verified from the tenant', 'customer_stated': 'Stated by the customer', 'tested': 'Control tested'}.get(x['evidence_type'], 'Manual review')
        lines += [('Impact:', E(x['impact'] or 'Weaker protection than the expected control.'), RED), ('Fix:', E(x['recommendation']), GREEN)]
        if x.get('effort_days'):
            lines.append(('Effort / confidence:', f"{E(x['effort_days'])} working days (planning range) · {conf}", NAVY))
        if x.get('user_impact'):
            lines.append(('User impact:', E(x['user_impact']), NAVY))
        if x.get('rollback'):
            lines.append(('Rollback:', E(x['rollback']), NAVY))
        if x.get('frameworks'):
            lines.append(('Frameworks:', E('; '.join(f"{f['framework']}: {f['area']}" for f in x['frameworks'][:4])), MUTED))
        lines += [
                  ('Evidence:', f"{E(x['evidence_type'])} · {E(x['source_endpoint'])} · rule {E(x['rule'])} v{E(x['rule_version'])} · {E((x['timestamp'] or '')[:16].replace('T', ' '))}", MUTED)]
        card(S, i, f"{x['control_id']} {x['title']}", f"{x['severity']}", lines)
    if not c.gaps:
        S.append(Paragraph('No gaps were found among the controls assessed.', BODY))
    S.append(PageBreak())


def ch_road(S, c):
    h1(S, c.n('road'), '30 / 60 / 90-Day Remediation Plan', 'Windows follow severity: High within 30 days, Medium within 60, Low within 90. Owners and dates are agreed with the customer.')
    for win, sev in ((30, 'High'), (60, 'Medium'), (90, 'Low')):
        xs = [x for x in c.gaps if x['severity'] == sev]
        S.append(Paragraph(f'Within {win} days ({sev} severity, {len(xs)})', H2))
        if not xs:
            S.append(Paragraph('Nothing in this window.', NOTE))
            continue
        S.append(table([['Control', 'Action', 'Effort (days)', 'Owner', 'Due']] + [[f"<b>{E(x['control_id'])}</b> {E(x['title'])}", E(x['recommendation']), E(x.get('effort_days') or ''), E((c.owners.get(x['control_id']) or {}).get('owner') or 'To be assigned'), E((c.owners.get(x['control_id']) or {}).get('due') or '')] for x in xs],
                       [FW * .27, FW * .4, FW * .1, FW * .13, FW * .1]))
        S.append(Paragraph(f'Success measure: every {sev}-severity control above is re-assessed as passed in a new run. Effort is a planning range, not a quotation.', NOTE))
    S.append(Paragraph('Re-run this review after remediation; the portal compares runs and shows which controls changed.', NOTE))
    S.append(PageBreak())


def ch_na(S, c):
    h1(S, c.n('na'), 'What Could Not Be Assessed', 'These controls are not passes. Each states why it was not assessed and what is needed to close it.')
    na = [x for x in c.checks if x['result'] == 'not_assessed']
    den = [x for x in na if x.get('reason') == 'denied']
    if den:
        need = {}
        for x in den:
            for sc in x['prerequisites']:
                need.setdefault(sc, []).append(x['control_id'])
        S.append(Paragraph('Permissions to grant first', H2))
        S.append(table([['Read-only permission', 'Controls it unlocks']] + [[E(k), E(', '.join(v))] for k, v in sorted(need.items())], [FW * .38, FW * .62]))
        callout(S, 'How to close these:', 'An administrator of the customer tenant grants admin consent to the listed read-only permissions for the assessment application, then the assessment is run again. Nothing is written to the tenant. '
                'Where the response says the tenant is not licensed or not onboarded (for example Defender for Identity), the feature is not in use and no permission will change that.', color=ORANGE, bg=colors.HexColor('#fdf3e3'))
    groups = {}
    for x in na:
        r = x.get('reason') or ''
        k = 'Permission or licence missing' if r == 'denied' else 'Source unavailable or failed' if r in ('unavailable', 'error', 'not_run') else 'Not collected in this release' if r == 'planned' else 'Needs a person to supply evidence'
        groups.setdefault(k, []).append(x)
    for k, xs in groups.items():
        S.append(Paragraph(f'{k} ({len(xs)})', H2))
        S.append(table([['Control', 'Why', 'What is needed']] + [[f"<b>{E(x['control_id'])}</b> {E(x['title'])}", E(x['observed'])[:230], E(x['recommendation'])[:230]] for x in xs], [FW * .28, FW * .36, FW * .36]))
    S.append(PageBreak())


def ch_tests(S, c):
    h1(S, c.n('tests'), 'Practical Validation', 'Settings show intent; tests show behaviour. Each test is run by a person with the customer\'s written authorisation, and the evidence is recorded here.')
    import m365_service as svc
    rows = [['Test', 'Status', 'Evidence']]
    for k, v in svc.TEST_KINDS.items():
        t = c.tests.get(k)
        rows.append([f'<b>{k}</b> {E(v)}', g({'as_expected': 'As expected', 'not_as_expected': 'Not as expected', 'not_run': 'Not run'}[t['outcome']], GREEN if t['outcome'] == 'as_expected' else RED if t['outcome'] == 'not_as_expected' else MUTED) if t else g('Not run', MUTED),
                     E(t['evidence']) + f" <font color='{MUTED.hexval()}'>({E(t['by'])}, {E(t['at'][:10])})</font>" if t else 'No evidence recorded yet.'])
    S.append(table(rows, [FW * .38, FW * .14, FW * .48]))
    S.append(Paragraph('Scenario: a finance document in Subsidiary A is opened by an authorised user on a compliant laptop; by the same user on an unmanaged laptop; and by a Subsidiary B user without approved access, plus a guest download. For each, record what happened and which audit event appeared.', BODY))
    S.append(PageBreak())


def ch_reg(S, c):
    h1(S, c.n('reg'), 'Control Register', 'Every control in the catalogue, with its result and the type of evidence behind it.')
    S.append(table([['ID', 'Control', 'Domain', 'Severity', 'Result', 'Evidence']] + [[E(x['control_id']), E(x['title']), E(x['domain_name']), g(x['severity'], SEV.get(x['severity'], MUTED)), tag(x['result']), E(x['evidence_type'])] for x in c.checks],
                   [FW * .08, FW * .38, FW * .17, FW * .1, FW * .13, FW * .14]))
    S.append(PageBreak())


def ch_basis(S, c):
    h1(S, c.n('basis'), 'Basis of Assessment & Next Steps')
    S.append(Paragraph('Basis', H2))
    bullets(S, [f"Run {E(c.run['id'])}, rule set {E(c.run['ruleset'])}, collected {E(c.when)} using a {'signed-in assessor' if c.run.get('option') == 'A' else 'customer-approved connection'} with read-only permissions.",
                'Microsoft guidance used for each control, its Graph endpoint, permission and licence requirement are in the permissions matrix of the portal and the Excel export.',
                'Counts come from what Microsoft Graph returned at collection time. Where a list was cut at the safety limit the control says so and the count is a lower bound.',
                'Findings are configuration and activity metadata. File, mail and chat content were not read.'])
    S.append(Paragraph('Reference material reviewed', H2))
    bullets(S, ['Microsoft Learn: Microsoft 365 Assessment tool, SharePoint document-processing adoption module (information architecture, content types, retention labels).', 'Inforcer tenant reports and assessments (framework-based checks and category reporting).',
                'Apex Digital, Cambay Solutions and Brocent articles on what a Microsoft 365 assessment and security audit report covers (identity, collaboration, devices, email, governance, evidence packs).',
                'The Microsoft Marketplace assessment offer could not be retrieved; its scope has not been reflected.', 'These were used to check coverage of this review, not copied. Items that cannot be read through Microsoft Graph are listed as not assessed with a fallback.'])
    S.append(Paragraph('Next steps', H2))
    steps = ['Agree owners and dates for every High-severity gap (chapter %d)' % c.n('road'), 'Grant the read-only permissions or provide the exports needed for the controls not assessed (chapter %d)' % c.n('na'),
             'Confirm which subsidiaries share this tenant and supply the subsidiary mapping', 'Run the three practical tests with written authorisation and record the evidence (chapter %d)' % c.n('tests'), 'Re-run the review after remediation and compare']
    S.append(table([['#', 'Action']] + [[str(i), E(t)] for i, t in enumerate(steps, 1)], [FW * .07, FW * .93]))
    callout(S, 'Our ask:', 'Nominate an owner for each High-severity gap so remediation can start this month, and authorise the practical tests.')


FNS = {'summary': ch_summary, 'method': ch_method, 'cover': ch_cover, 'identity': ch_identity, 'ca': ch_ca, 'priv': ch_priv, 'apps': ch_apps, 'dev': ch_dev, 'data': ch_data, 'lic': ch_lic, 'cop': ch_cop, 'dsec': ch_dsec, 'subs': ch_subs, 'gaps': ch_gaps,
       'road': ch_road, 'frame': ch_frame, 'evid': ch_evid, 'na': ch_na, 'tests': ch_tests, 'reg': ch_reg, 'basis': ch_basis}


import m365_report_deep as _deep  # noqa: E402
FNS.update({'idm': _deep.ch_idm, 'sign': _deep.ch_sign, 'wl': _deep.ch_wl})


def build_pdf(cust, run, tests=None, owners=None):
    c = Ctx(cust, run, tests, owners)
    buf = io.BytesIO()
    title = 'Microsoft 365 Security, Governance & Audit Review'

    def hdr_ftr(cv, doc):
        cv.saveState()
        cv.setFont(F, 8.5)
        cv.setFillColor(MUTED)
        cv.drawString(LM, PAGE_H - 12 * mm, f'{c.customer} | {title}' if len(c.customer) < 30 else title)
        cv.drawRightString(PAGE_W - RM, PAGE_H - 12 * mm, c.when)
        cv.setStrokeColor(RULE)
        cv.setLineWidth(.5)
        cv.line(LM, PAGE_H - 14 * mm, PAGE_W - RM, PAGE_H - 14 * mm)
        cv.line(LM, 14 * mm, PAGE_W - RM, 14 * mm)
        cv.drawString(LM, 9.5 * mm, f'Noventiq | Seven Seas Technology  ·  Confidential – prepared for {c.customer}')
        cv.drawRightString(PAGE_W - RM, 9.5 * mm, f'Page {doc.page}')
        cv.restoreState()
    doc = BaseDocTemplate(buf, pagesize=A4, leftMargin=LM, rightMargin=RM, topMargin=22 * mm, bottomMargin=18 * mm, title=title, author='Noventiq | Seven Seas Technology')
    fr = Frame(LM, 18 * mm, FW, PAGE_H - 40 * mm, id='f', leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
    doc.addPageTemplates([PageTemplate(id='cover', frames=[Frame(LM, 15 * mm, FW, PAGE_H - 30 * mm, leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)], onPage=lambda cv, d: None, autoNextPageTemplate='main'),
                          PageTemplate(id='main', frames=[fr], onPage=hdr_ftr)])
    S = []
    cover(S, c)
    doc_control(S, c)
    contents(S, c)
    for k, _, _ in c.chapters:
        try:
            FNS[k](S, c)
        except Exception as exc:
            import traceback
            traceback.print_exc()
            S.append(Paragraph(f'This chapter could not be drawn: {E(str(exc)[:160])}', NOTE))
            S.append(PageBreak())
    while S and isinstance(S[-1], PageBreak):
        S.pop()
    doc.build(S)
    return buf.getvalue()
