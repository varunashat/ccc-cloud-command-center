"""Customer-scoped, resumable Azure assessment jobs stored on the mounted share."""
import csv
import hashlib
import io
import json
import logging
import os
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path

from discovery import azure_discovery as azure
from supervisor import save, read
import waf_assessment
import subscription_access
import azure_data_posture

ROOT = Path(os.environ.get('CCC_STATE', '/state')) / 'assessment-hub-v1'
WORKFLOWS = ('infrastructure', 'security', 'cost', 'modernization', 'waf', 'subscription-access')
_LOCK = threading.Lock()


def now():
    return datetime.now(timezone.utc).isoformat()


def scope(body):
    tenant = str(uuid.UUID(str(body.get('tenant'))))
    subscriptions = sorted(azure.check_subscriptions(body.get('subscriptions')))
    return {'tenant': tenant, 'subscriptions': subscriptions}


def authorized(selected, call):
    for sub in selected['subscriptions']:
        account = call('GET', f'{azure.ARM}/subscriptions/{sub}?api-version=2022-12-01', tenant=selected['tenant'])
        if (str(account.get('tenantId', '')).lower() != selected['tenant']
                or str(account.get('subscriptionId', '')).lower() != sub
                or account.get('state') != 'Enabled'):
            raise ValueError('The selected subscription is unavailable in this directory.')


def folder(owner):
    return ROOT / hashlib.sha256(owner.lower().encode()).hexdigest()


def result(path):
    job = read(path / 'request.json')
    sections = {}
    for workflow in job['workflows']:
        checkpoint = path / (workflow + '.json')
        if checkpoint.exists():
            sections[workflow] = read(checkpoint)
    state = 'Queued'
    if (path / 'cancelled').exists():
        state = 'Cancelled'
    elif (path / 'paused').exists():
        state = 'Paused'
    elif (path / 'blocked.json').exists():
        state = 'Needs sign-in'
    elif len(sections) == len(job['workflows']):
        state = 'Completed with gaps' if any(s['status'] not in ('available', 'empty') for s in sections.values()) else 'Completed'
    elif sections:
        state = 'In progress'
    return {**{key: value for key, value in job.items() if key != 'owner'}, 'id': path.name,
            'status': state, 'sections': sections,
            'pending': read(path / 'blocked.json') if (path / 'blocked.json').exists() else None}


def dispatch(owner, body, call):
    selected = scope(body)
    authorized(selected, call)
    action = body.get('action')
    if action == 'list':
        jobs = []
        for request in folder(owner).glob('*/request.json'):
            saved = read(request)
            if saved['scope'] == selected:
                jobs.append(result(request.parent))
        return {'jobs': sorted(jobs, key=lambda job: job['created'], reverse=True)}
    path = folder(owner) / uuid.UUID(str(body.get('id'))).hex
    with _LOCK:
        if action == 'start':
            workflows = body.get('workflows')
            if not isinstance(workflows, list) or not workflows or any(w not in WORKFLOWS for w in workflows):
                raise ValueError('Choose a supported assessment.')
            workflows = list(dict.fromkeys(workflows))
            if (path / 'request.json').exists():
                old = read(path / 'request.json')
                if old['scope'] != selected or old['workflows'] != workflows:
                    raise ValueError('This job ID already has a different scope or plan.')
            else:
                path.mkdir(parents=True, exist_ok=True)
                customer = str(body.get('customer') or selected['tenant'])[:160]
                save(path / 'request.json', {'owner': owner, 'customer': customer, 'scope': selected,
                                           'created': now(), 'workflows': workflows})
        else:
            if not (path / 'request.json').exists() or read(path / 'request.json')['scope'] != selected:
                raise ValueError('Run unavailable in the selected scope.')
            if action == 'pause':
                (path / 'paused').touch()
            elif action == 'cancel':
                (path / 'cancelled').touch()
            elif action == 'resume':
                (path / 'paused').unlink(missing_ok=True)
                (path / 'blocked.json').unlink(missing_ok=True)
            elif action != 'status':
                raise ValueError('Unknown run action.')
        return result(path)


QUERIES = {
    'infrastructure': "Resources | project id,name,type,location,resourceGroup,subscriptionId,kind,sku,properties=bag_pack('vmSize',properties.hardwareProfile.vmSize,'availabilityZones',zones,'availabilitySet',properties.availabilitySet.id,'subnet',properties.ipConfigurations[0].properties.subnet.id,'nics',properties.networkProfile.networkInterfaces)",
    'security': "Resources | where type in~ ('microsoft.network/publicipaddresses','microsoft.network/networksecuritygroups','microsoft.network/routetables','microsoft.network/azurefirewalls','microsoft.network/applicationgateways') | project id,name,type,location,resourceGroup,subscriptionId,properties=bag_pack('ipAddress',properties.ipAddress,'securityRules',properties.securityRules,'routes',properties.routes,'waf',properties.webApplicationFirewallConfiguration)",
    'modernization': "Resources | where type in~ ('microsoft.compute/virtualmachines','microsoft.hybridcompute/machines') | project id,name,type,location,subscriptionId,resourceGroup,properties=bag_pack('vmSize',properties.hardwareProfile.vmSize,'osType',properties.storageProfile.osDisk.osType,'image',properties.storageProfile.imageReference,'osName',properties.osName)",
}


# Top-level vaults are already in the infrastructure inventory. The child
# records below live in a separate Azure Resource Graph table.
BACKUP_VAULT_TYPES = {
    'microsoft.recoveryservices/vaults': 'recovery_services_vaults',
    'microsoft.dataprotection/backupvaults': 'backup_vaults',
}
BACKUP_ITEM_TYPES = {
    'microsoft.recoveryservices/vaults/backupfabrics/protectioncontainers/protecteditems':
        'recovery_services_protected_items',
    'microsoft.dataprotection/backupvaults/backupinstances': 'backup_instances',
}
BACKUP_QUERY = (
    "RecoveryServicesResources | where type in~ ("
    + ", ".join("'" + kind + "'" for kind in BACKUP_ITEM_TYPES)
    + ") | project id,type,subscriptionId"
)


def backup_summary(vault_inventory, items, subscriptions):
    """Count distinct visible vault and backup records, not protected workloads."""
    kinds = {**BACKUP_VAULT_TYPES, **BACKUP_ITEM_TYPES}
    totals = {sub: dict.fromkeys(kinds.values(), 0) for sub in subscriptions}
    seen = set()
    for records, allowed, strict in (
        (vault_inventory, BACKUP_VAULT_TYPES, False),
        (items, BACKUP_ITEM_TYPES, True),
    ):
        for row in records:
            kind = str(row.get('type', '')).lower()
            if kind not in allowed and not strict:
                continue
            record_id = str(row.get('id') or '').lower()
            sub = str(row.get('subscriptionId') or '').lower()
            if kind not in allowed or sub not in totals or not record_id.startswith(f'/subscriptions/{sub}/'):
                raise ValueError('Backup evidence does not match the selected subscription scope.')
            if record_id not in seen:
                seen.add(record_id)
                totals[sub][allowed[kind]] += 1
    return [{'subscription': sub, **totals[sub]} for sub in subscriptions]


def collect(workflow, selected, call):
    tenant, subs = selected['tenant'], selected['subscriptions']
    findings, gaps, rows, sources = [], [], [], []
    access = None
    if workflow == 'subscription-access':
        rows, sources, gaps, status = subscription_access.collect(selected, call)
    elif workflow == 'cost':
        advisor_query = "AdvisorResources | where type =~ 'microsoft.advisor/recommendations' | project id,subscriptionId,properties"
        try:
            recommendations = azure.rg_query(call, subs, advisor_query, tenant)
            findings.append({'title': 'Azure Advisor recommendations', 'evidence': recommendations})
            sources.append({'source': 'Azure Advisor', 'status': 'available' if recommendations else 'empty'})
        except ValueError as error:
            gaps.append(str(error))
            sources.append({'source': 'Azure Advisor', 'status': 'unavailable'})
        for sub in subs:
            try:
                rows.extend(azure.cost_query(call, sub, 30, tenant))
                sources.append({'source': 'Azure Cost Management', 'subscription': sub, 'status': 'available'})
            except ValueError as error:
                gaps.append(str(error))
                sources.append({'source': 'Azure Cost Management', 'subscription': sub, 'status': 'unavailable'})
        gaps.append('Utilization metrics, reservation and Savings Plan eligibility require further evidence before savings can be calculated.')
    elif workflow == 'waf':
        try:
            inventory = azure.rg_query(call, subs, waf_assessment.QUERY, tenant)
        except ValueError as error:
            gaps.extend([str(error), 'Azure WAF and Firewall configuration could not be collected.'])
            sources.append({'source': 'Azure Resource Graph', 'status': 'unavailable'})
        else:
            rows, findings, gaps = waf_assessment.summarize(inventory, subs)
            sources.append({'source': 'Azure Resource Graph', 'status': 'available' if rows else 'empty'})
            diagnostics, diagnostic_findings, diagnostic_gaps = waf_assessment.collect_diagnostics(rows, selected, call)
            findings.extend(diagnostic_findings)
            gaps.extend(diagnostic_gaps)
            sources.extend([
                diagnostics,
                {'source': 'Log Analytics WAF and Firewall telemetry', 'status': 'not_assessed'},
            ])
        assignments, assignment_sources, assignment_gaps, assignment_status = subscription_access.collect(selected, call)
        access = {'workflow': 'subscription-access', 'captured_at': now(), 'scope': selected,
                  'status': assignment_status, 'rows': assignments, 'sources': assignment_sources,
                  'gaps': assignment_gaps}

    else:
        rows = azure.rg_query(call, subs, QUERIES[workflow], tenant)
        sources.append({'source': 'Azure Resource Graph', 'status': 'empty' if not rows else 'available'})
        if workflow == 'infrastructure':
            try:
                backup_items = azure.rg_query(call, subs, BACKUP_QUERY, tenant)
                summary = backup_summary(rows, backup_items, subs)
            except ValueError:
                sources.append({'source': 'Azure Backup Resource Graph', 'status': 'unavailable'})
                gaps.append('Azure Backup protected-item evidence is unavailable for this scope; '
                            'check permissions and retry with a smaller scope.')
            else:
                findings.append({'title': 'Azure Backup vaults and protected-item inventory', 'evidence': summary})
                sources.append({'source': 'Azure Backup Resource Graph',
                                'status': 'available' if backup_items else 'empty'})
            gaps.extend(['Azure Backup counts are visible configuration records, not proof of workload coverage, '
                         'backup health, successful restores or RPO/RTO. Azure Site Recovery was not assessed.',
                         'Availability and dependency checks require workload objectives and application dependencies.'])
        elif workflow == 'security':
            gaps.append('Configured rules describe possible traffic paths. Observed traffic requires flow or firewall logs.')
            posture, posture_sources, posture_gaps = azure_data_posture.collect(selected, call)
            rows.extend(posture)
            sources.extend(posture_sources)
            gaps.extend(posture_gaps)
            try:
                defender = azure.rg_query(call, subs, "SecurityResources | where type =~ 'microsoft.security/assessments' | project id,subscriptionId,displayName=properties.displayName,status=properties.status.code", tenant)
                findings.append({'title': 'Defender assessments', 'evidence': defender})
            except ValueError as error:
                gaps.append(str(error))
        else:
            gaps.append('Application runtime, installed software, inbound dependencies, data persistence and licensing need discovery before container or PaaS readiness can be determined.')
    if workflow != 'subscription-access':
        status = 'partial' if any(s['status'] in ('unavailable', 'partial') for s in sources) else ('available' if rows else 'empty')
    if workflow == 'waf':
        status = 'unavailable' if sources[0]['status'] == 'unavailable' else 'partial'
    return {'workflow': workflow, 'captured_at': now(), 'scope': selected, 'status': status,
            'rows': rows, 'findings': findings, 'gaps': gaps, 'sources': sources,
            'estimated_savings': None, 'period_days': 30 if workflow == 'cost' else None,
            **({'subscription_access': access} if access is not None else {})}


def process(caller_for):
    for request in ROOT.glob('*/*/request.json'):
        path = request.parent
        job = read(request)
        if any((path / flag).exists() for flag in ('cancelled', 'paused', 'blocked.json')):
            continue
        for workflow in job['workflows']:
            output = path / (workflow + '.json')
            if output.exists():
                continue
            if any((path / flag).exists() for flag in ('cancelled', 'paused')):
                break
            try:
                call = caller_for(job['owner'])
                authorized(job['scope'], call)
            except Exception:
                save(path / 'blocked.json', {'message': 'Refresh your Microsoft sign-in, then resume this run.', 'at': now()})
                break
            try:
                section = collect(workflow, job['scope'], call)
            except Exception as error:
                logging.warning('Assessment collection failed: %s', type(error).__name__)
                section = {'workflow': workflow, 'scope': job['scope'], 'captured_at': now(),
                           'status': 'unavailable', 'rows': [], 'findings': [], 'sources': [],
                           'gaps': [str(error)[:500]], 'estimated_savings': None}
            save(output, section)


def export_csv(section):
    stream = io.StringIO(newline='')
    fields = sorted({key for row in section['rows'] for key in row})
    writer = csv.writer(stream)
    writer.writerow(['Tenant', 'Subscriptions', 'Captured at', *fields])
    for row in section['rows']:
        values = [section['scope']['tenant'], ', '.join(section['scope']['subscriptions']), section['captured_at']]
        values.extend(json.dumps(row.get(key), ensure_ascii=False) if isinstance(row.get(key), (dict, list)) else str(row.get(key, '')) for key in fields)
        writer.writerow(["'" + value if value.lstrip().startswith(('=', '+', '-', '@')) or value.startswith(('\t', '\r', '\n')) else value for value in values])
    return stream.getvalue()
