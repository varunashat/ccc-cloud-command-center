"""Cost optimisation model for the management report: opportunities grouped into levers, each with a conservative and an optimistic saving,
downtime needed, effort and roadmap phase; net savings after removing overlap between the compute levers; spend by category and month; Reserved Instance and
App Service analysis; clean-up candidates. Pure functions over the engine result, so it works for any customer and any size of estate.

Ranges are rule-based: the engine's estimate is the optimistic value, and each lever carries a conservative factor that reflects how much needs validating."""
import re

# lever key -> (name, short blurb used in the report)
LEVERS = {
    'commit': ('Commitment discounts', 'Reserved Instances and Savings Plans for steady 24x7 workloads'),
    'license': ('Licensing', 'Azure Hybrid Benefit for Windows and SQL Server'),
    'rightsize': ('Rightsizing & scheduling', 'Smaller sizes for idle VMs, shut down dev/test outside working hours'),
    'backup': ('Backup & data protection', 'Redundancy, retention and tiering of backup storage'),
    'cleanup': ('Clean-up & idle resources', 'Orphaned, stopped and unused resources that still bill'),
    'network': ('Network & egress', 'Internet egress, public IPs, gateways'),
    'platform': ('Platform & monitoring', 'App Service plans, databases, Log Analytics, Defender plans'),
}
COMPUTE_LEVERS = {'commit', 'license', 'rightsize'}   # all act on the same VM spend, so their sum is reduced by the overlap
OVERLAP = 0.25

# (regex on title, lever, conservative factor, effort, phase, downtime text, needs_window, area label, what to do)
RULES = [
    (r'steady always-on vms', 'commit', .62, 'Low', 1, 'None', False, 'Reserved Instances / Savings Plan', 'After rightsizing, buy 1 or 3-year Reserved Instances or a Compute Savings Plan at shared scope.'),
    (r'windows vms not using azure hybrid', 'license', .40, 'Low', 0, 'None', False, 'Azure Hybrid Benefit: Windows', 'Enable Azure Hybrid Benefit on Windows VMs covered by Software Assurance. Licence flag only, no downtime.'),
    (r'sql server on vms', 'license', .33, 'Low', 0, 'None for AHB', False, 'SQL Server licensing', 'Apply Azure Hybrid Benefit for SQL with SA licences; use Developer edition for non-production.'),
    (r'under 10% cpu|near idle', 'rightsize', .50, 'Medium', 1, 'Yes: 10-30 min / VM', True, 'Rightsize over-provisioned VMs', 'Downsize VMs with low P95 CPU and memory by one size; deallocate and resize in a change window.'),
    (r'running 24 x 7', 'rightsize', .78, 'Low', 0, 'None (off-hours)', False, 'Schedule non-production VMs', 'Auto start and stop dev, test and UAT VMs for working hours; delete obsolete VMs.'),
    (r'stopped but not deallocated', 'cleanup', .60, 'Low', 0, 'None', False, 'Deallocate stopped VMs', 'Deallocate them, or delete and keep a snapshot if they are not needed.'),
    (r'deallocated vms stopped', 'cleanup', .60, 'Low', 0, 'None', False, 'Stopped VMs, disks still billing', 'Confirm with the owner, snapshot, then delete the VM, its disks and public IP.'),
    (r'unattached managed disks', 'cleanup', .32, 'Low', 0, 'None', False, 'Orphaned and duplicate disks', 'Verify unattached state, take a snapshot if needed, then delete; run a monthly orphan report.'),
    (r'snapshots older', 'cleanup', .60, 'Low', 0, 'None', False, 'Snapshots', 'Delete old manual snapshots; use backup policies for retention.'),
    (r'public ip addresses not attached', 'network', .65, 'Low', 0, 'None', False, 'Unused public IPs', 'Release unassociated IPs; use Bastion or VPN for admin access.'),
    (r'network interfaces not attached|load balancers with no backend', 'cleanup', .60, 'Low', 0, 'None', False, 'Unused network objects', 'Delete unattached NICs and load balancers with no backend.'),
    (r'60 days or more', 'cleanup', .60, 'Low', 0, 'None', False, 'Services with no activity 60+ days', 'Confirm with the owner, back up or export data, then delete.'),
    (r'30 to 59 days', 'cleanup', .35, 'Low', 1, 'None', False, 'Services idle 30 to 59 days', 'Stop or scale to the lowest tier now; delete if no one objects within 30 days.'),
    (r'empty or unused services', 'cleanup', .60, 'Low', 0, 'None', False, 'Empty services', 'Delete empty SQL servers, elastic pools and unused NAT gateways.'),
    (r'storage accounts with no activity', 'cleanup', .50, 'Low', 1, 'None', False, 'Idle storage accounts', 'Archive or delete after owner confirmation.'),
    (r'app service plans with no apps', 'cleanup', .60, 'Low', 0, 'None', False, 'Empty App Service plans', 'Delete the plan, or move apps onto it before deleting another.'),
    (r'app service plans with low', 'platform', .45, 'Medium', 1, 'Yes: 2-5 min', True, 'App Service plan tier and consolidation', 'Scale in or move to a smaller tier; consolidate plans in the same region.'),
    (r'sql databases with low', 'platform', .50, 'Medium', 1, 'Yes: 5-10 min', True, 'SQL databases: scale down', 'Move to a lower tier or serverless; check DTU and vCore peaks first.'),
]
ADVISOR_DEFAULT = ('platform', .50, 'Medium', 1, 'Confirm per item', False, 'Azure Advisor recommendation', 'Follow the Azure Advisor recommendation after validating with the owner.')

# meter-derived levers: (regex on category+meter, lever, conservative %, optimistic %, effort, phase, downtime, area, action)
METER_RULES = [
    (r'backup', 'backup', .21, .43, 'Low', 1, 'None', 'Backup redundancy & retention', 'Keep GRS only for critical data; LRS for the rest; trim retention and use the archive tier.'),
    (r'bandwidth|data transfer|egress', 'network', .20, .50, 'Low', 0, 'None', 'Internet egress (data transfer)', 'Find top egress sources; add CDN or Front Door; set anomaly and budget alerts.'),
    (r'defender|security center|azure defender', 'platform', .10, .25, 'Low', 1, 'None', 'Defender plans', 'Keep Plan 2 for production and internet-facing servers; Plan 1 or off for test and UAT.'),
    (r'log analytics|insight and analytics|azure monitor', 'platform', .10, .20, 'Low', 2, 'None', 'Log Analytics workspaces', 'Consolidate workspaces, set a daily cap and retention, use Basic logs.'),
]

CATS = [('Compute', r'virtual machines|compute'), ('Backup & DR', r'backup|site recovery'), ('Managed Disks', r'disk|managed disks'),
        ('SQL licensing', r'sql server|sql licen'), ('Data transfer (egress)', r'bandwidth|data transfer'), ('Security & identity', r'defender|security|entra|active directory|key vault'),
        ('Databases (PaaS)', r'sql database|mysql|postgres|cosmos|redis|database'), ('App Services', r'app service|web app|functions'), ('Storage', r'storage'),
        ('Networking', r'network|vpn|gateway|firewall|load balancer|ip address|bastion'), ('Monitoring', r'monitor|log analytics|insight'), ('AI & analytics', r'cognitive|openai|machine learning|synapse|databricks|ai ')]


def cat_of(category, meter=''):
    s = f'{category} {meter}'.lower()
    if 'backup' in s:
        return 'Backup & DR'
    if 'disk' in s and 'storage' in s or 'managed disks' in s:
        return 'Managed Disks'
    if 'sql server' in s and ('licen' in s or 'standard' in s or 'enterprise' in s) and 'database' not in s:
        return 'SQL licensing'
    for name, rx in CATS:
        if re.search(rx, s):
            return name
    return 'Other'


def money_(v):
    return f'${v:,.0f}'


def _money(v):
    return f'${v:,.0f}'


def _k(v):
    return f'${v / 1000:,.1f}K' if abs(v) >= 1000 else f'${v:,.0f}'


def _rule(title, source, pillar):
    t = title.lower()
    for rx, lever, cons, effort, phase, dt_, win, area, act in RULES:
        if re.search(rx, t):
            return lever, cons, effort, phase, dt_, win, area, act
    if source == 'Azure Advisor':
        return ADVISOR_DEFAULT
    return None


def opportunities(res, spend):
    ops = []
    for f in res['findings']:
        if f['pillar'] != 'Cost Optimization' or not f.get('saving'):
            continue
        r = _rule(f['title'], f.get('source'), f['pillar'])
        if not r:
            continue
        lever, cons, effort, phase, dt_, win, area, act = r
        ops.append({'lever': lever, 'area': area, 'title': f['title'], 'action': act if f.get('source') != 'Azure Advisor' else (f['recommendation'] or act), 'effort': effort, 'phase': phase, 'downtime': dt_, 'window': win,
                    'opt': round(f['saving'], 2), 'cons': round(f['saving'] * cons, 2), 'count': f['count'], 'basis': f.get('basis') or '', 'items': [i['name'] for i in f['items'][:6]]})
    used = {o['area'] for o in ops}
    for rx, lever, c_, o_, effort, phase, dt_, area, act in METER_RULES:
        base = sum(m['cost'] for m in res['summary'].get('cost_meters', []) if re.search(rx, f"{m['category']} {m['meter']}".lower()))
        if base > max(25, 0.01 * spend):
            ops.append({'lever': lever, 'area': area, 'title': f'{area}: {_money(base)} per 30 days', 'action': act, 'effort': effort, 'phase': phase, 'downtime': dt_, 'window': False,
                        'opt': round(base * o_, 2), 'cons': round(base * c_, 2), 'count': 0, 'basis': f'Saving is {int(c_ * 100)}% to {int(o_ * 100)}% of the {_money(base)} billed on these meters.', 'items': []})
    ops.sort(key=lambda o: -o['opt'])
    for i, o in enumerate(ops, 1):
        o['id'] = f'OPP-{i:02d}'
    return ops


def meter_totals(res):
    return res['summary'].get('cost_meters', [])


def _clamp(ops, spend):
    """No lever combination may exceed what is actually spent."""
    g_c, g_o = sum(o['cons'] for o in ops), sum(o['opt'] for o in ops)
    cap = 0.85 * spend if spend else 0
    if cap and g_o > cap:
        k = cap / g_o
        for o in ops:
            o['cons'], o['opt'] = round(o['cons'] * k, 2), round(o['opt'] * k, 2)
        return True
    return False


def summarise(ops, spend):
    capped = _clamp(ops, spend)
    by = {}
    for o in ops:
        b = by.setdefault(o['lever'], {'cons': 0, 'opt': 0, 'n': 0})
        b['cons'] += o['cons']
        b['opt'] += o['opt']
        b['n'] += 1
    gross_c, gross_o = sum(b['cons'] for b in by.values()), sum(b['opt'] for b in by.values())
    ov_c = OVERLAP * sum(by[k]['cons'] for k in COMPUTE_LEVERS if k in by)
    ov_o = OVERLAP * sum(by[k]['opt'] for k in COMPUTE_LEVERS if k in by)
    net_c, net_o = gross_c - ov_c, gross_o - ov_o
    nodown = [o for o in ops if not o['window']]
    return {'levers': [{'key': k, 'name': LEVERS[k][0], 'blurb': LEVERS[k][1], **{x: round(v, 2) if isinstance(v, float) else v for x, v in by[k].items()}} for k in sorted(by, key=lambda k: -by[k]['opt'])],
            'gross_cons': round(gross_c, 2), 'gross_opt': round(gross_o, 2), 'overlap_cons': round(ov_c, 2), 'overlap_opt': round(ov_o, 2), 'net_cons': round(net_c, 2), 'net_opt': round(net_o, 2),
            'spend': round(spend, 2), 'pct_cons': round(100 * net_c / spend) if spend else 0, 'pct_opt': round(100 * net_o / spend) if spend else 0,
            'opt_spend_cons': round(spend - net_c, 2), 'opt_spend_opt': round(spend - net_o, 2), 'capped': capped,
            'n_ops': len(ops), 'quick': sum(1 for o in ops if o['phase'] == 0), 'nodown_n': len(nodown), 'win_n': len(ops) - len(nodown), 'nodown_opt': round(sum(o['opt'] for o in nodown), 2)}


def phases(ops):
    out = []
    for i, (name, tag) in enumerate((('Quick wins', '0-30 DAYS'), ('Optimise', '30-60 DAYS'), ('Govern', '60-90 DAYS'))):
        rows = [o for o in ops if o['phase'] == i]
        out.append({'tag': tag, 'name': name, 'items': rows, 'cons': round(sum(o['cons'] for o in rows), 2), 'opt': round(sum(o['opt'] for o in rows), 2)})
    return out


def categories(res):
    summ = res['summary']
    meters = summ.get('cost_meters') or []
    cat = {}
    if meters:
        for m in meters:
            c = cat_of(m['category'], m['meter'])
            cat[c] = cat.get(c, 0) + m['cost']
        rest = summ['cost_30d'] - sum(m['cost'] for m in meters)
        if rest > 1:
            cat['Other'] = cat.get('Other', 0) + rest
    else:
        for svc, v in summ.get('cost_by_service', []):
            c = cat_of(svc)
            cat[c] = cat.get(c, 0) + v
    return sorted(((k, round(v, 2)) for k, v in cat.items()), key=lambda kv: -kv[1])


def top_meters(res, n=10):
    spend = res['summary']['cost_30d'] or 1
    return [{'meter': f"{m['meter']} ({m['category']})" if m['meter'] else m['category'], 'category': cat_of(m['category'], m['meter']), 'cost': m['cost'], 'pct': round(100 * m['cost'] / spend, 1)}
            for m in (res['summary'].get('cost_meters') or [])[:n]]


def trend(res):
    t = res['summary'].get('cost_trend') or {}
    items = sorted(t.items())[-4:]
    vals = [v for _, v in items]
    out = []
    for i, (m, v) in enumerate(items):
        others = sorted(vals[:i] + vals[i + 1:])
        base = others[len(others) // 2] if others else v
        out.append({'month': m, 'cost': v, 'spike': bool(base and v > 1.12 * base and len(items) > 2)})
    return out


def reserved(res, inv=None, ev=None):
    """Running VMs priced pay-as-you-go versus 1 and 3-year reservations and savings plans. Per-size discounts come from the public Azure Retail Prices API
    (ev['pricing']); a VM size without a price falls back to a typical flat discount, and the report says how many were priced from real prices."""
    FLAT = {'ri1': .20, 'ri3': .38, 'sp1': .15, 'sp3': .28}
    pricing = (ev or {}).get('pricing') or {}
    where = {}
    for v in inv or []:
        if str(v.get('type', '')).lower() == 'microsoft.compute/virtualmachines':
            where[str(v.get('name', '')).lower()] = (((v.get('properties') or {}).get('hardwareProfile') or {}).get('vmSize'), v.get('location'))
    vms = [u for u in res['utilization'] if str(u.get('power', '')).lower() not in ('plan', 'database') and u.get('cost_30d')]
    running = [u for u in vms if str(u.get('power', '')).lower() in ('running', 'vm running', 'starting')]
    stopped = [u for u in vms if str(u.get('power', '')).lower() in ('deallocated', 'stopped', 'vm deallocated', 'vm stopped')]
    rows, real = [], 0
    for u in running:
        size, loc = where.get(str(u['name']).lower(), (u.get('size'), None))
        p = pricing.get(f'{size}|{loc}')
        d = wp_discounts(p) if p else {}
        priced = bool(p)
        real += priced
        row = {'name': u['name'], 'size': size or u.get('size'), 'power': u['power'], 'payg': u['cost_30d'], 'priced': priced}
        for k in ('ri1', 'ri3', 'sp1', 'sp3'):
            dk = d.get(k) if priced else FLAT[k]
            row[k] = round(u['cost_30d'] * (1 - dk), 2) if dk is not None else None
            row['d_' + k] = dk
        row['ri'], row['save'] = row['ri3'] if row['ri3'] is not None else row['ri1'], round(u['cost_30d'] - (row['ri3'] if row['ri3'] is not None else row['ri1'] or u['cost_30d']), 2)
        rows.append(row)
    rows.sort(key=lambda r: -r['save'])
    payg = sum(r['payg'] for r in rows)
    tot = {k: round(sum((r[k] if r[k] is not None else r['payg']) for r in rows), 2) for k in ('ri1', 'ri3', 'sp1', 'sp3')}
    return {'n': len(vms), 'running': len(running), 'stopped': len(stopped), 'payg': round(sum(u['cost_30d'] for u in vms), 2), 'running_payg': round(payg, 2), 'tot': tot,
            'ri': tot['ri3'], 'save': round(payg - tot['ri3'], 2), 'pct': round(100 * (payg - tot['ri3']) / payg) if payg else 0,
            'save1': round(payg - tot['ri1'], 2), 'save_sp3': round(payg - tot['sp3'], 2), 'running_save': round(payg - tot['ri3'], 2), 'top': rows[:10], 'rows': rows[:60], 'priced': real, 'sp_any': any(r['sp3'] is not None for r in rows),
            'stopped_names': [u['name'] for u in stopped[:6]],
            'basis': (f"Per-size prices from the Azure Retail Prices API for {real} of {len(rows)} running VMs; the rest use typical flat discounts (1-year 20%, 3-year 38%, savings plan 15% / 28%). Confirm in the Azure pricing calculator before purchase." if rows else '')}


def wp_discounts(p):
    import waf_pricing
    return waf_pricing.discounts(p)


def app_services(inv, ev):
    cost = ev.get('cost', {})
    low = lambda x: str(x or '').lower()
    plans = {low(p['id']): p for p in inv if low(p.get('type')) == 'microsoft.web/serverfarms'}
    apps = [a for a in inv if low(a.get('type')) == 'microsoft.web/sites']
    per_plan = {}
    for a in apps:
        per_plan[low((a.get('properties') or {}).get('serverFarmId'))] = per_plan.get(low((a.get('properties') or {}).get('serverFarmId')), 0) + 1
    rows = []
    for a in apps:
        pl = plans.get(low((a.get('properties') or {}).get('serverFarmId'))) or {}
        sku = (pl.get('sku') or {}).get('name') or ''
        c = cost.get(low(pl.get('id')), 0) / max(1, per_plan.get(low(pl.get('id')), 1)) if pl else cost.get(low(a['id']), 0)
        v3 = bool(re.match(r'^P\d?v3$', sku, re.I))
        rows.append({'name': a.get('name'), 'status': (a.get('properties') or {}).get('state') or '', 'region': a.get('location') or '', 'tier': sku or 'n/a', 'cost': round(c, 2),
                     'ri': round(c * .412, 2) if v3 else None, 'save': round(c * .588, 2) if v3 else None, 'plan': pl.get('name') or ''})
    return {'rows': rows[:60], 'n': len(apps), 'regions': len({r['region'] for r in rows}), 'total': round(sum(r['cost'] for r in rows), 2),
            'ri_save': round(sum(r['save'] or 0 for r in rows), 2), 'v3': sum(1 for r in rows if r['ri'] is not None), 'plans': len(plans)}


def cleanup(res):
    groups = {}
    hi = 0
    for f in res['findings']:
        if f['pillar'] != 'Cost Optimization' or f['area'] not in ('Orphaned resources', 'Idle resources'):
            continue
        t = f['title'].lower()
        label = ('Orphaned / unattached disks' if 'disks' in t else 'Snapshots' if 'snapshot' in t else 'Unused public IPs' if 'public ip' in t else 'Unattached network interfaces' if 'network interfaces' in t
                 else 'Load balancers with no backend' if 'load balancers' in t else 'Stopped or deallocated VMs' if 'vm' in t and 'near idle' not in t else 'Services idle 60+ days' if '60 days' in t
                 else 'Services idle 30-59 days' if '30 to 59' in t else 'Empty services and plans' if ('empty' in t or 'no apps' in t) else 'Idle storage accounts' if 'storage' in t else None)
        if not label:
            continue
        g = groups.setdefault(label, {'label': label, 'count': 0, 'saving': 0.0, 'action': f['recommendation'], 'names': []})
        g['count'] += f['count']
        g['saving'] += f['saving']
        g['names'] += [i['name'] for i in f['items'][:4]]
        if label in ('Orphaned / unattached disks', 'Services idle 60+ days', 'Stopped or deallocated VMs', 'Empty services and plans', 'Unused public IPs', 'Unattached network interfaces'):
            hi += f['count']
    rows = sorted(groups.values(), key=lambda g: -g['saving'])
    return {'rows': rows, 'total': sum(g['count'] for g in rows), 'high': hi, 'saving': round(sum(g['saving'] for g in rows), 2)}


def backup_detail(inv, ev):
    """Per Recovery Services vault: what it protects, how its storage is replicated, what it costs, and where redundancy can be reduced.
    Storage redundancy of a vault cannot be changed once items are protected, so the fix is a new locally redundant vault for non-production."""
    low = lambda x: str(x or '').lower()
    cost = ev.get('cost', {})
    items = ev.get('backup_items') or []
    vaults = [v for v in inv if low(v.get('type')) == 'microsoft.recoveryservices/vaults']
    rows = []
    for v in vaults:
        vid = low(v['id'])
        mine = [i for i in items if low(i.get('vault')) == vid]
        red = ((v.get('properties') or {}).get('redundancySettings') or {}).get('standardTierStorageRedundancy') or ''
        by = {}
        for i in mine:
            k = i.get('ds') or i.get('kind') or 'Other'
            by[k] = by.get(k, 0) + 1
        pols = sorted({i.get('policy') for i in mine if i.get('policy')})
        failed = sum(1 for i in mine if low(i.get('status')) not in ('completed', '', 'none') and 'warning' not in low(i.get('status')))
        c = round(cost.get(vid, 0), 2)
        env = low(f"{v.get('name')} {v.get('resourceGroup')} {(v.get('tags') or {}).get('Environment', '')} {(v.get('tags') or {}).get('env', '')}")
        nonprod = bool(re.search(r'dev|test|uat|stag|qa|sandbox|poc|demo', env))
        geo = 'geo' in low(red)
        rec = ''
        sav = (0, 0)
        if not mine and c < 1:
            rec = 'Vault is empty: delete it, or set locally redundant storage before the first backup.'
        elif geo and nonprod:
            rec = 'Non-production data on geo-redundant storage: create a locally redundant vault, re-protect and retire this one (about half the storage price).'
            sav = (round(c * .21, 2), round(c * .43, 2))
        elif geo:
            rec = 'Keep geo-redundant storage for critical data only; review retention and move old points to the archive tier.'
            sav = (round(c * .10, 2), round(c * .25, 2)) if c else (0, 0)
        elif not red:
            rec = 'Redundancy not readable from inventory: check the vault storage setting in the portal.'
        else:
            rec = 'Storage is not geo-redundant. Review retention and the archive tier.'
        rows.append({'name': v.get('name'), 'region': v.get('location'), 'redundancy': red or 'unknown', 'items': len(mine), 'types': ', '.join(f'{n} {k}' for k, n in sorted(by.items(), key=lambda kv: -kv[1])[:4]),
                     'policies': ', '.join(pols[:3]), 'failed': failed, 'cost': c, 'nonprod': nonprod, 'rec': rec, 'cons': sav[0], 'opt': sav[1]})
    prot = len(ev.get('backup') or [])
    vms = [v for v in inv if low(v.get('type')) == 'microsoft.compute/virtualmachines']
    unprot = [v['name'] for v in vms if low(v['id']) not in (ev.get('backup') or set())]
    rows.sort(key=lambda r: -r['cost'])
    return {'rows': rows[:60], 'vaults': len(vaults), 'protected': prot, 'vms': len(vms), 'unprotected_vms': len(unprot), 'unprotected_names': unprot[:8], 'failed': sum(r['failed'] for r in rows),
            'cost': round(sum(r['cost'] for r in rows), 2), 'cons': round(sum(r['cons'] for r in rows), 2), 'opt': round(sum(r['opt'] for r in rows), 2)}


def downtime_plan(ops):
    out = []
    for o in ops:
        if o['window'] or ('Yes' in o['downtime']):
            out.append({'change': o['area'], 'resources': ', '.join(o['items'][:4]) or f"{o['count']} resource(s)", 'why': {'Rightsize over-provisioned VMs': 'VM restart on resize; up to 30 minutes if deallocation is needed.',
                        'App Service plan tier and consolidation': 'Apps restart when the plan or SKU changes.', 'SQL databases: scale down': 'Connections drop briefly when the tier changes.'}.get(o['area'], 'Service restarts or is re-created during the change.'),
                        'down': o['downtime'].replace('Yes: ', '')})
    return out


def build(inv, ev, res):
    spend = res['summary'].get('cost_30d') or 0
    ops = opportunities(res, spend)
    bk = backup_detail(inv, ev)
    if bk['opt'] > 0:
        ops = [o for o in ops if o['lever'] != 'backup']
        ops.append({'lever': 'backup', 'area': 'Backup vault redundancy & retention', 'title': f"{sum(1 for r in bk['rows'] if r['opt'])} vault(s) can reduce backup storage cost", 'effort': 'Low', 'phase': 1, 'downtime': 'None', 'window': False,
                    'action': 'Use locally redundant vaults for non-production, keep geo-redundant only for critical data, trim retention and use the archive tier. Redundancy cannot be changed on a vault with protected items, so create a new vault and re-protect.',
                    'opt': bk['opt'], 'cons': bk['cons'], 'count': sum(1 for r in bk['rows'] if r['opt']), 'basis': f"Vault backup spend is {money_(bk['cost'])} per 30 days.", 'items': [r['name'] for r in bk['rows'] if r['opt']][:6]})
        ops.sort(key=lambda o: -o['opt'])
        for i, o in enumerate(ops, 1):
            o['id'] = f'OPP-{i:02d}'
    S = summarise(ops, spend)
    return {'has_cost': bool(spend), 'ops': ops, 'sum': S, 'phases': phases(ops), 'categories': categories(res), 'top_meters': top_meters(res), 'trend': trend(res), 'reserved': reserved(res, inv, ev), 'backup': backup_detail(inv, ev),
            'apps': app_services(inv, ev), 'cleanup': cleanup(res), 'downtime': downtime_plan(ops), 'currency': res['summary'].get('currency', 'USD')}
