"""Noventiq / Seven Seas Technology proposal (Word) built from an assessment: the bundled corporate proposal template with the Scope of Work, cover page and
document-control table filled from the findings. Template styling, introduction, services, payment terms and terms and conditions are left exactly as they are.
The sow-builder skill's rules apply: no invented prices, SLAs or headcounts; out-of-scope and a phases table are always present."""
import datetime as dt
import io
import os
import re
import zipfile

import docx
from sow_xml_helpers import body, bullet, empty_p, heading2, phases_table

TEMPLATE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'assets', 'SSTech_Corporate_Proposal_Template.docx')


def _money(v, cur):
    return f"{'$' if cur == 'USD' else cur + ' '}{float(v or 0):,.0f}"


def _ord(d):
    return 'th' if 10 <= d % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(d % 10, 'th')


def sow_xml(rec):
    res = rec['result']
    sm, cr = res['summary'], res.get('cost_report') or {}
    cs = cr.get('sum') or {}
    cur = sm.get('currency', 'USD')
    cust = rec.get('customer') or 'the Customer'
    has_cost = bool(cr.get('has_cost') and cr.get('ops'))
    A = res.get('architecture') or {}
    nc = A.get('node_counts') or {}
    inv = (res.get('inventory') or {}).get('summary') or {}
    sc = res['scores']
    sec = [f for f in res['findings'] if f['pillar'] == 'Security']
    sec.sort(key=lambda f: ({'High': 0, 'Medium': 1, 'Low': 2}.get(f['severity'], 3), -f['count']))
    P = []
    add = P.append
    add(heading2('Objectives'))
    add(body(f"{cust} asked Seven Seas Technology to review its Microsoft Azure estate against the Azure Well-Architected Framework and to remove avoidable cost. The assessment covered {sm['resources']} resources in {sm['subscriptions']} subscription(s). This Scope of Work sets out the remediation programme that follows from it."))
    for t in ['Reduce Azure spend without re-architecting workloads' if has_cost else 'Improve the Azure estate across the five Well-Architected pillars',
              'Close the high-severity security and exposure gaps found in the assessment',
              'Establish the guardrails, monitoring and backup coverage that keep the estate healthy',
              'Give the business a priced Bill of Quantities (BOQ) for the workloads that run today']:
        add(bullet(t))
    add(heading2('Current state assessment'))
    pts = [f"Spend over the last 30 days: {_money(sm['cost_30d'], cur)} across {sm['resources']} resources." if sm.get('cost_30d') else f"{sm['resources']} resources assessed.",
           f"{sm['findings']} findings, of which {sm['high']} are high severity.",
           'Well-Architected scores: ' + '; '.join(f"{k} {v['score']}/100" for k, v in sc.items()) + '.']
    if nc.get('total'):
        pts.append(f"{nc.get('public', 0)} of {nc['total']} entry-capable resources are reachable from the Internet.")
    if inv.get('total'):
        pts.append(f"{inv['total']} resources were captured with their SKU or size and are listed in the assessment workbook.")
    for t in pts:
        add(bullet(t))
    if has_cost:
        add(body(f"The assessment identified {cs['n_ops']} cost opportunities worth an estimated {_money(cs['net_cons'], cur)} to {_money(cs['net_opt'], cur)} per month ({cs['pct_cons']} to {cs['pct_opt']}% of current spend). These are estimates from list prices and 30 days of usage; they are not a commitment."))
    add(heading2('Proposed solution and approach'))
    add(body('Work is organised in five workstreams, ordered so that low-risk, no-downtime changes come first.'))
    for t in (['Cost optimisation: remove idle and orphaned resources, right-size, and apply reservations, savings plans and Azure Hybrid Benefit after right-sizing.'] if has_cost else []) + [
            'Security hardening: remediate the high-severity findings, restrict public access, and place data services behind private endpoints where appropriate.',
            'Reliability and backup: close backup gaps, agree recovery objectives per workload and fix failing protection jobs.',
            'Governance and operations: policy, tagging, logging, alerting and cost budgets so the gains are kept.',
            'Architecture: move toward a hub-and-spoke network with central egress inspection, as shown in the assessment.']:
        add(bullet(t))
    add(heading2('In-scope services'))
    for t in ['Validation of the assessment findings with the customer technical team',
              'Remediation planning with owners, change windows and rollback steps for every action',
              'Implementation of agreed changes in the Azure subscriptions in scope' + (f" ({', '.join(str(s)[:8] for s in (rec.get('subscriptions') or [])[:4])})" if rec.get('subscriptions') else ''),
              'Pricing of existing workloads in an Azure BOQ and a reservation and savings plan recommendation',
              'Knowledge transfer and handover documentation']:
        add(bullet(t))
    add(heading2('Deliverables'))
    for t in ['Azure Well-Architected and cost optimisation assessment report (PDF)', 'Executive presentation for the customer leadership team',
              'Excel workbook: every affected resource, the resource inventory with SKUs, and the remediation plan', 'Azure BOQ for the existing workloads (Excel and web page)',
              'Remediation plan with change windows, and a closure report after implementation']:
        add(bullet(t))
    add(heading2('Out-of-scope and exclusions'))
    for t in ['Application code changes and re-platforming of line-of-business applications', 'Penetration testing and vulnerability scanning of workloads',
              'Resources outside the subscriptions and tenant named in this proposal', 'Third-party software licences and support contracts',
              'Changes that need an outage the customer has not approved in writing', 'On-premises infrastructure not connected to the Azure estate']:
        add(bullet(t))
    add(heading2('Assumptions and dependencies'))
    for t in ['The customer provides read access for the assessment and the access needed for agreed changes, through Azure RBAC.', 'A customer technical owner and an executive sponsor are named before work starts.',
              'Change windows are agreed within the dates in the plan.', 'Figures in this document are based on Microsoft list prices and 30 days of data; contract discounts and taxes are not applied.']:
        add(bullet(t))
    add(heading2('Project timeline and phases'))
    add(body('The durations below are a proposed starting point derived from the remediation plan. They are to be confirmed with the customer at kick-off.'))
    rows = [('Mobilise and validate', 'Week 1', 'Confirm scope, access and owners; validate the assessment findings with the technical team.'),
            ('Quick wins', 'Weeks 2 to 4', 'Remove idle and orphaned resources, fix configuration and exposure issues that need no downtime.'),
            ('Design and plan', 'Weeks 3 to 5', 'Target architecture, right-sizing and commitment plan, change windows for actions that need downtime.'),
            ('Implement', 'Weeks 5 to 10', 'Right-sizing, backup and security changes, network and governance improvements in agreed windows.'),
            ('Commit and optimise', 'Weeks 8 to 11', 'Apply reservations, savings plans and licence benefits on the right-sized estate.'),
            ('Handover and closure', 'Week 12', 'Closure report, savings tracking, knowledge transfer and handover.')]
    add(phases_table(['Phase', 'Duration', 'Key activities'], [2300, 1500, 5560], rows))
    add(empty_p())
    add(heading2('Roles and responsibilities'))
    for t in ['Seven Seas Technology: engagement lead, Azure architect and delivery engineers; plans, implements and reports.', 'Customer: executive sponsor, technical owner, change approvals and access to subscriptions and application owners.']:
        add(bullet(t))
    return '\n    '.join(P)


def initiate_sow_xml(rec):
    """Scope of Work for kicking off the assessment with a client: what will be examined, what will be delivered and what the client provides. No assessment results needed."""
    cust = rec.get('customer') or 'the Customer'
    P = []
    add = P.append
    add(heading2('Objectives'))
    add(body(f"Seven Seas Technology will run a read-only Microsoft Azure Well-Architected and cost optimisation assessment for {cust}. The assessment shows how the Azure estate performs against the five Well-Architected pillars, where money is being spent without value, where the estate is exposed, and what to do about it, in priority order."))
    for t in ['Give leadership a clear picture of Azure spend, risk and readiness, with a quantified saving range',
              'Find security, reliability and exposure gaps, including Microsoft Entra ID, network paths and AI Foundry where they are in use',
              'Produce a full inventory of every Azure resource with its SKU, and a priced Bill of Quantities (BOQ) for the workloads that run today',
              'Hand over a 90-day remediation roadmap with owners, change windows and expected savings']:
        add(bullet(t))
    add(heading2('Assessment approach'))
    add(body('The assessment is automated, read-only and repeatable. Nothing in the customer environment is changed.'))
    add(phases_table(['Step', 'What happens'], [2200, 7160], [
        ('1. Connect and verify', f"{cust} grants read-only roles to a named Seven Seas Technology account. We verify access to each evidence source before collection starts."),
        ('2. Discover and collect', 'Every resource is read from Azure Resource Graph, with 30 days of cost, Azure Monitor usage metrics, Advisor, Defender for Cloud, backup, policy and RBAC data.'),
        ('3. Analyse', 'Findings are scored against the five Well-Architected pillars. Savings are counted once per resource, with overlaps between commitments, licence benefits and right-sizing removed.'),
        ('4. Validate and report', 'Our architects review the findings with the customer team, remove false positives, and issue the report, presentation, workbook and BOQ.')]))
    add(empty_p())
    add(heading2('In-scope: what will be assessed'))
    add(phases_table(['Area', 'What we examine', 'What you get'], [1800, 4400, 3160], [
        ('Cost and FinOps', 'Spend by service and meter for 30 days, monthly trend, idle and orphaned resources, stopped VMs still billing, right-sizing from CPU and memory use, backup cost.', 'Savings range per opportunity, quick wins, Reserved Instance and Savings Plan comparison, Azure Hybrid Benefit.'),
        ('Security', 'Defender for Cloud, Microsoft Entra ID (MFA, Conditional Access, guests, privileged roles), public exposure, network security groups, storage, Key Vault, RBAC.', 'Findings by severity with affected resources and the fix for each.'),
        ('Reliability and backup', 'Backup coverage and failed jobs, availability zones, redundancy, recovery readiness.', 'Gaps with a recommended recovery objective per workload.'),
        ('Operations and governance', 'Azure Policy, tagging, monitoring, alerting, logging and landing zone design.', 'Guardrail and observability coverage with fixes.'),
        ('Network and architecture', 'Virtual networks, peering, routes, firewalls and private endpoints; every path from clients to data services is traced, and Internet entry points are mapped.', 'Network flow analysis, exposure map and a recommended hub-and-spoke design.'),
        ('AI Foundry', 'Foundry accounts, hubs and projects: connectivity, private access and security settings (where in use).', 'Pass or fail checks per Foundry resource.'),
        ('Inventory and BOQ', 'Every resource with its type, region, SKU or size, tier and cost.', 'Resource inventory workbook and a priced Azure BOQ for existing workloads.')]))
    add(empty_p())
    add(heading2('Deliverables and outputs'))
    add(body('At the end of the assessment the customer receives the following.'))
    add(phases_table(['Deliverable', 'Format', 'What it contains'], [2400, 1500, 5460], [
        ('Assessment report', 'PDF, detailed', 'Executive summary, spend and cost drivers, savings by lever, key findings with remediation, remediation plan with quantified savings, Reserved Instance analysis, backup detail, clean-up list, 90-day roadmap, downtime and change-window plan, proposed architecture, security posture, network flow, AI Foundry and guardrail review, findings register and basis of assessment.'),
        ('Executive presentation', 'PowerPoint, about 12 slides', 'A short deck for the CEO and leadership: the headline saving, three numbers that matter, six priority actions, scorecard, security priorities, 90-day plan and the decisions needed.'),
        ('Findings workbook', 'Excel', 'Every finding with each affected resource, the full resource inventory with SKUs, savings opportunities, roadmap, Reserved Instances, backup, clean-up and Internet-facing endpoints.'),
        ('Azure BOQ', 'Excel and web page', 'A priced Bill of Quantities for the workloads running today (pay-as-you-go, reserved and savings plan options, Hybrid Benefit applied), from Microsoft list prices.'),
        ('Remediation roadmap', 'In the report and deck', 'Actions in three phases (0 to 30, 30 to 60, 60 to 90 days) with owner, effort, downtime and expected monthly saving.'),
        ('Findings walkthrough', 'Online or on site', 'A session with the technical team and leadership to walk through results, agree priorities and answer questions.')]))
    add(empty_p())
    add(heading2('Out-of-scope and exclusions'))
    for t in ['Implementation of the recommended changes (available as a separate proposal)', 'Penetration testing, vulnerability scanning and code review of applications',
              'Subscriptions and tenants not named in this proposal', 'On-premises and non-Microsoft cloud environments',
              'Contract-specific pricing, EA or CSP discounts and taxes: BOQ and savings use Microsoft list prices', 'Changes to the customer environment during the assessment']:
        add(bullet(t))
    add(heading2('Access required from the customer'))
    add(body('All access is read-only and is removed when the assessment is complete.'))
    add(phases_table(['Role', 'Scope', 'Used for'], [2800, 2900, 3660], [
        ('Reader', 'Each subscription in scope', 'Resource inventory, backup, policy and RBAC'),
        ('Cost Management Reader', 'Each subscription in scope', '30-day cost and spend by service'),
        ('Security Reader', 'Each subscription in scope', 'Defender for Cloud assessments and plans'),
        ('Monitoring Reader', 'Each subscription in scope', 'CPU, memory and usage metrics for right-sizing'),
        ('Global Reader (Microsoft Entra ID)', 'Directory', 'MFA, Conditional Access, guests and privileged roles')]))
    add(empty_p())
    add(heading2('Assumptions and dependencies'))
    for t in ['The customer names a technical contact and an executive sponsor at kick-off.', 'Access is granted within two working days of kick-off; findings that need an unavailable source are listed as open evidence.',
              'Findings are based on configuration and 30 days of data; they are not a penetration test.', 'Savings are estimates from list prices and are not a commitment.']:
        add(bullet(t))
    add(heading2('Project timeline and phases'))
    add(body('The durations below are a proposed plan, to be confirmed at kick-off.'))
    add(phases_table(['Phase', 'Duration', 'Key activities'], [2300, 1500, 5560], [
        ('Kick-off and access', 'Days 1 to 2', 'Confirm scope and subscriptions, agree contacts, grant and verify read-only access.'),
        ('Data collection', 'Days 2 to 3', 'Automated read of inventory, cost, usage metrics, security, backup, policy and network data.'),
        ('Analysis and validation', 'Days 3 to 7', 'Score the five pillars, quantify savings, trace network paths, validate findings with the customer team.'),
        ('Reporting', 'Days 7 to 9', 'Prepare the report, executive presentation, workbook and BOQ.'),
        ('Findings walkthrough', 'Day 10', 'Present results, agree the roadmap and next steps.')]))
    add(empty_p())
    add(heading2('Roles and responsibilities'))
    for t in ['Seven Seas Technology: engagement lead, Azure architect and security specialist; runs the assessment, validates findings and presents results.', 'Customer: executive sponsor, technical contact, role assignments for read-only access, and availability for the walkthrough.']:
        add(bullet(t))
    add(heading2('Commercials'))
    add(body('Commercial terms for this engagement are set out in the Payment Terms and the Terms and Conditions of this proposal.'))
    return '\n    '.join(P)


def build_docx(rec):
    zin = zipfile.ZipFile(TEMPLATE)
    x = zin.read('word/document.xml').decode('utf8')
    h = [m.start() for m in re.finditer('SCOPE OF WORK', x)]
    j = x.index('SCOPE OF WORK', h[0] + 10)
    k = x.index('</w:p>', j) + 6
    nxt = x.index('w:val="Heading1"', k)
    pb = x.rfind('<w:p ', k, nxt)  # next heading paragraph
    pb2 = x.rfind('<w:p ', k, pb)  # the page-break paragraph before it stays
    if pb2 < k:
        raise ValueError('The proposal template layout changed.')
    x = x[:k] + (initiate_sow_xml(rec) if rec.get('mode') == 'initiate' or not rec.get('result') else sow_xml(rec)) + x[pb2:]
    buf = io.BytesIO()
    zo = zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED)
    try:
        when0 = dt.datetime.fromisoformat(str(rec.get('time'))[:19])
    except Exception:
        when0 = dt.datetime.now()
    abbr = (re.sub(r'[^A-Za-z]', '', rec.get('customer') or 'CUS') + 'CUS')[:3].upper()
    for it in zin.infolist():
        data = zin.read(it.filename)
        if it.filename == 'word/document.xml':
            data = x.encode('utf8')
        elif it.filename == 'word/footer2.xml':  # stale date and reference left from the last real proposal
            f = data.decode('utf8')
            f = f.replace('>D:19/6<', f'>D:{when0.day}/{when0.month}<').replace('>/24 <', f'>/{when0.strftime("%y")} <').replace('>***<', f'>{abbr}<').replace('>*****<', f'>{str(rec.get("id", ""))[:5].upper()}<')
            data = f.encode('utf8')
        zo.writestr(it, data)
    zo.close()
    d = docx.Document(io.BytesIO(buf.getvalue()))
    cust = rec.get('customer') or 'Customer'
    try:
        when = dt.datetime.fromisoformat(str(rec.get('time'))[:19])
    except Exception:
        when = dt.datetime.now()
    P = d.paragraphs
    P[5].runs[0].text = 'Azure Well-Architected and Cost Optimization'
    P[8].runs[0].text = cust
    P[15].runs[1].text = when.strftime('%d %B %Y').lstrip('0')
    P[16].runs[2].text, P[16].runs[3].text, P[16].runs[4].text = str(when.day), _ord(when.day), when.strftime(' %B %Y')
    P[25].runs[2].text = f'Azure Well-Architected and Cost Optimization Services for {cust}'
    for t in d.tables:
        if t.rows and 'Document History' in t.rows[0].cells[0].text:
            vals = {'Customer': cust, 'Project Name': 'Azure Well-Architected and Cost Optimization', 'Date': when.strftime('%d %B %Y'), 'Expiry Date': (when + dt.timedelta(days=30)).strftime('%d %B %Y'),
                    'Document No.': 'SST-WAF-' + str(rec.get('id', ''))[:8].upper()}
            for r in t.rows:
                lab = r.cells[0].text.strip()
                if lab in vals and not r.cells[1].text.strip():
                    cp = r.cells[1].paragraphs[0]
                    cp.add_run(vals[lab]).font.name = 'Tahoma'
    out = io.BytesIO()
    d.save(out)
    return out.getvalue()
