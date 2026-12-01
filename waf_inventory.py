"""Full resource inventory with SKUs, and the mapping of existing Azure workloads to Azure BOQ (estimator) line items.
Pure functions over the Resource Graph rows the WAF engine already collects, so it works for any customer and any size of estate."""
import re

MAX_ROWS = 25000
_TYPE_NAMES = {'virtualmachines': 'Virtual machine', 'disks': 'Managed disk', 'storageaccounts': 'Storage account', 'servers/databases': 'SQL database', 'serverfarms': 'App Service plan',
               'sites': 'App Service / Function app', 'publicipaddresses': 'Public IP', 'loadbalancers': 'Load balancer', 'applicationgateways': 'Application Gateway',
               'azurefirewalls': 'Azure Firewall', 'virtualnetworkgateways': 'VPN / ExpressRoute gateway', 'managedclusters': 'AKS cluster', 'managedinstances': 'SQL managed instance'}


def _low(x):
    return str(x or '').lower()


def _g(d, path, default=None):
    cur = d
    for p in path.split('.'):
        if isinstance(cur, dict):
            cur = cur.get(p)
        else:
            return default
    return default if cur is None else cur


def _sku(r):
    """(name, tier, size/capacity) for any resource: top-level sku, else properties.sku."""
    s = r.get('sku') if isinstance(r.get('sku'), dict) else {}
    ps = _g(r, 'properties.sku') if isinstance(_g(r, 'properties.sku'), dict) else {}
    name = s.get('name') or ps.get('name') or ''
    tier = s.get('tier') or ps.get('tier') or ''
    cap = s.get('capacity') if s.get('capacity') is not None else ps.get('capacity')
    return str(name), str(tier), cap, str(s.get('family') or ps.get('family') or ''), str(s.get('size') or ps.get('size') or '')


def short_type(t):
    t = _low(t)
    tail = t.split('/', 1)[1] if '/' in t else t
    return _TYPE_NAMES.get(tail, tail)


def _detail(r, t):
    """One short, type-specific configuration string (what the SKU alone does not say)."""
    p = r.get('properties') or {}
    if t == 'microsoft.compute/virtualmachines':
        os_ = _g(p, 'storageProfile.osDisk.osType') or ''
        lic = _g(p, 'licenseType') or ''
        pw = _low(_g(p, 'extended.instanceView.powerState.code')).replace('powerstate/', '')
        return ', '.join(x for x in (os_, ('licence ' + lic) if lic else '', pw, f"{len(_g(p, 'storageProfile.dataDisks', []) or [])} data disk(s)") if x)
    if t == 'microsoft.compute/disks':
        return f"{_g(p, 'diskSizeGB', '?')} GB, {_g(p, 'diskState', '')}" + (', attached' if r.get('managedBy') else ', not attached')
    if t == 'microsoft.storage/storageaccounts':
        return ', '.join(x for x in (r.get('kind') or '', _g(p, 'accessTier') or '') if x)
    if t == 'microsoft.sql/servers/databases':
        mb = _g(p, 'maxSizeBytes')
        return ', '.join(x for x in (f"{round(mb / 1e9)} GB max" if isinstance(mb, (int, float)) else '', _g(p, 'currentBackupStorageRedundancy') or '', 'zone redundant' if p.get('zoneRedundant') else '') if x)
    if t == 'microsoft.web/serverfarms':
        return ('Linux' if p.get('reserved') or 'linux' in _low(r.get('kind')) else 'Windows') + f", {_g(p, 'numberOfSites', 0)} app(s)"
    if t == 'microsoft.web/sites':
        return r.get('kind') or ''
    if t == 'microsoft.network/publicipaddresses':
        return f"{_g(p, 'publicIPAllocationMethod', '')}" + (', attached' if _g(p, 'ipConfiguration') else ', not attached')
    if t == 'microsoft.containerservice/managedclusters':
        pools = _g(p, 'agentPoolProfiles', []) or []
        return '; '.join(f"{q.get('name')}: {q.get('count')} x {q.get('vmSize')}" for q in pools[:6])
    if t == 'microsoft.compute/virtualmachinescalesets':
        return f"{_g(r, 'sku.capacity', '')} instance(s)"
    return ''


def _s(v):
    if v is None or v == '' or v == []:
        return ''
    if isinstance(v, bool):
        return 'Yes' if v else 'No'
    if isinstance(v, (list, tuple)):
        return ', '.join(str(x) for x in v[:8]) + (' ...' if len(v) > 8 else '')
    return str(v)


def deep(r, t):
    """Service details beyond the SKU: the settings a reviewer asks about for each service type. Empty values are dropped."""
    p = r.get('properties') or {}
    g = lambda path: _g(p, path)
    d = {}
    if t == 'microsoft.compute/virtualmachines':
        d = {'OS': g('storageProfile.osDisk.osType'), 'Image': ' / '.join(x for x in (g('storageProfile.imageReference.publisher'), g('storageProfile.imageReference.offer'), g('storageProfile.imageReference.sku')) if x),
             'Size': g('hardwareProfile.vmSize'), 'Licence': g('licenseType'), 'Power state': _low(g('extended.instanceView.powerState.code')).replace('powerstate/', ''), 'OS disk SKU': g('storageProfile.osDisk.managedDisk.storageAccountType'),
             'OS disk GB': g('storageProfile.osDisk.diskSizeGB'), 'Data disks': len(g('storageProfile.dataDisks') or []), 'NICs': len(g('networkProfile.networkInterfaces') or []), 'Encryption at host': g('securityProfile.encryptionAtHost'),
             'Security type': g('securityProfile.securityType'), 'Availability set': (g('availabilitySet.id') or '').split('/')[-1], 'Boot diagnostics': g('diagnosticsProfile.bootDiagnostics.enabled')}
    elif t == 'microsoft.compute/disks':
        d = {'Size GB': g('diskSizeGB'), 'State': g('diskState'), 'Attached to': (r.get('managedBy') or '').split('/')[-1] or 'not attached', 'Performance tier': g('tier'), 'IOPS': g('diskIOPSReadWrite'), 'MB/s': g('diskMBpsReadWrite'),
             'Encryption': g('encryption.type'), 'OS type': g('osType'), 'Network access': g('networkAccessPolicy'), 'Bursting': g('burstingEnabled')}
    elif t == 'microsoft.storage/storageaccounts':
        d = {'Kind': r.get('kind'), 'Access tier': g('accessTier'), 'HTTPS only': g('supportsHttpsTrafficOnly'), 'Minimum TLS': g('minimumTlsVersion'), 'Public blob access': g('allowBlobPublicAccess'), 'Shared key access': g('allowSharedKeyAccess'),
             'Network default action': g('networkAcls.defaultAction'), 'Hierarchical namespace': g('isHnsEnabled'), 'SFTP': g('isSftpEnabled'), 'Public network access': g('publicNetworkAccess'), 'Private endpoints': len(g('privateEndpointConnections') or [])}
    elif t == 'microsoft.sql/servers/databases':
        mb = g('maxSizeBytes')
        d = {'Tier': _g(r, 'sku.tier'), 'Family': _g(r, 'sku.family'), 'Capacity (vCores/DTU)': _g(r, 'sku.capacity'), 'Max size GB': round(mb / 1e9) if isinstance(mb, (int, float)) else '', 'Zone redundant': g('zoneRedundant'),
             'Backup redundancy': g('currentBackupStorageRedundancy'), 'Licence': g('licenseType'), 'Read scale': g('readScale'), 'Elastic pool': (g('elasticPoolId') or '').split('/')[-1], 'Status': g('status')}
    elif t == 'microsoft.sql/servers':
        d = {'Version': g('version'), 'Public network access': g('publicNetworkAccess'), 'Minimum TLS': g('minimalTlsVersion'), 'Entra-only authentication': g('administrators.azureADOnlyAuthentication'), 'Private endpoints': len(g('privateEndpointConnections') or [])}
    elif t == 'microsoft.web/serverfarms':
        d = {'OS': 'Linux' if p.get('reserved') else 'Windows', 'Workers': _g(r, 'sku.capacity'), 'Apps on plan': g('numberOfSites'), 'Zone redundant': g('zoneRedundant'), 'Max workers': g('maximumElasticWorkerCount'), 'Status': g('status')}
    elif t == 'microsoft.web/sites':
        d = {'Kind': r.get('kind'), 'State': g('state'), 'HTTPS only': g('httpsOnly'), 'Host name': g('defaultHostName'), 'Plan': (g('serverFarmId') or '').split('/')[-1], 'Public network access': g('publicNetworkAccess'),
             'Client certificates': g('clientCertEnabled'), 'Virtual network integration': (g('virtualNetworkSubnetId') or '').split('/')[-1]}
    elif t == 'microsoft.network/publicipaddresses':
        d = {'SKU': _g(r, 'sku.name'), 'Allocation': g('publicIPAllocationMethod'), 'Version': g('publicIPAddressVersion'), 'Address': g('ipAddress'), 'Attached to': ((g('ipConfiguration.id') or '').split('/providers/')[-1])[:80] or 'not attached', 'DDoS protection': g('ddosSettings.protectionMode')}
    elif t == 'microsoft.network/loadbalancers':
        d = {'SKU': _g(r, 'sku.name'), 'Frontends': len(g('frontendIPConfigurations') or []), 'Rules': len(g('loadBalancingRules') or []), 'Backend pools': len(g('backendAddressPools') or []), 'Probes': len(g('probes') or []), 'NAT rules': len(g('inboundNatRules') or [])}
    elif t == 'microsoft.network/applicationgateways':
        d = {'SKU': g('sku.name'), 'Tier': g('sku.tier'), 'Capacity': g('sku.capacity'), 'Autoscale max': g('autoscaleConfiguration.maxCapacity'), 'WAF enabled': g('webApplicationFirewallConfiguration.enabled'), 'WAF mode': g('webApplicationFirewallConfiguration.firewallMode'),
             'WAF policy': (g('firewallPolicy.id') or '').split('/')[-1], 'Listeners': len(g('httpListeners') or []), 'Backend pools': len(g('backendAddressPools') or []), 'HTTP/2': g('enableHttp2')}
    elif t == 'microsoft.network/azurefirewalls':
        d = {'Tier': g('sku.tier'), 'Policy': (g('firewallPolicy.id') or '').split('/')[-1], 'Threat intel mode': g('threatIntelMode'), 'Public IPs': len(g('ipConfigurations') or [])}
    elif t == 'microsoft.network/virtualnetworks':
        d = {'Address space': g('addressSpace.addressPrefixes'), 'Subnets': len(g('subnets') or []), 'Peerings': len(g('virtualNetworkPeerings') or []), 'DNS servers': g('dhcpOptions.dnsServers') or 'Azure default', 'DDoS protection': g('enableDdosProtection')}
    elif t == 'microsoft.network/networksecuritygroups':
        d = {'Custom rules': len(g('securityRules') or []), 'Attached subnets': len(g('subnets') or []), 'Attached NICs': len(g('networkInterfaces') or [])}
    elif t == 'microsoft.network/virtualnetworkgateways':
        d = {'Gateway type': g('gatewayType'), 'VPN type': g('vpnType'), 'SKU': g('sku.name'), 'Active-active': g('activeActive'), 'BGP': g('enableBgp')}
    elif t == 'microsoft.containerservice/managedclusters':
        d = {'Kubernetes version': g('kubernetesVersion'), 'Tier': _g(r, 'sku.tier'), 'Network plugin': g('networkProfile.networkPlugin'), 'Private cluster': g('apiServerAccessProfile.enablePrivateCluster'), 'Entra integration': g('aadProfile.managed'),
             'Local accounts disabled': g('disableLocalAccounts'), 'Node pools': '; '.join(f"{q.get('name')}: {q.get('count')} x {q.get('vmSize')}" for q in (g('agentPoolProfiles') or [])[:8])}
    elif t == 'microsoft.keyvault/vaults':
        d = {'SKU': g('sku.name'), 'Soft delete': g('enableSoftDelete'), 'Purge protection': g('enablePurgeProtection'), 'RBAC authorisation': g('enableRbacAuthorization'), 'Public network access': g('publicNetworkAccess'), 'Network default action': g('networkAcls.defaultAction')}
    elif t == 'microsoft.documentdb/databaseaccounts':
        d = {'Kind': r.get('kind'), 'Consistency': g('consistencyPolicy.defaultConsistencyLevel'), 'Regions': [x.get('locationName') for x in g('locations') or []], 'Multi-region writes': g('enableMultipleWriteLocations'), 'Automatic failover': g('enableAutomaticFailover'),
             'Backup': g('backupPolicy.type'), 'Public network access': g('publicNetworkAccess')}
    elif t == 'microsoft.recoveryservices/vaults':
        d = {'SKU': _g(r, 'sku.name'), 'Public network access': g('publicNetworkAccess')}
    elif t == 'microsoft.operationalinsights/workspaces':
        d = {'SKU': g('sku.name'), 'Retention days': g('retentionInDays'), 'Daily cap GB': g('workspaceCapping.dailyQuotaGb')}
    elif t == 'microsoft.compute/virtualmachinescalesets':
        d = {'Instances': _g(r, 'sku.capacity'), 'Size': _g(r, 'sku.name'), 'Orchestration': g('orchestrationMode'), 'Upgrade policy': g('upgradePolicy.mode'), 'Overprovision': g('overprovision')}
    out = {k: _s(v) for k, v in d.items() if _s(v) != ''}
    for k, v in (('Provisioning state', g('provisioningState')), ('Identity', _g(r, 'identity.type')), ('Marketplace plan', ' / '.join(x for x in (_g(r, 'plan.publisher'), _g(r, 'plan.product')) if x)), ('Tags', len(r.get('tags') or {}) or '')):
        if _s(v) != '':
            out[k] = _s(v)
    return out


def rows(inv, cost):
    out = []
    for r in inv[:MAX_ROWS]:
        t = _low(r.get('type'))
        n, tier, cap, fam, size = _sku(r)
        out.append({'subscription': r.get('subscriptionId', ''), 'rg': r.get('resourceGroup', ''), 'name': r.get('name', ''), 'type': r.get('type', ''), 'kind_label': short_type(t),
                    'kind': r.get('kind') or '', 'location': r.get('location', ''), 'zones': ','.join(str(z) for z in (r.get('zones') or [])),
                    'sku': n or (_g(r, 'properties.hardwareProfile.vmSize') or ''), 'tier': tier, 'capacity': cap if cap is not None else '', 'family': fam, 'size': size,
                    'detail': _detail(r, t), 'deep': deep(r, t), 'tags': len(r.get('tags') or {}), 'cost_30d': round(cost.get(_low(r.get('id')), 0.0), 2), 'id': r.get('id', '')})
    out.sort(key=lambda x: (x['subscription'], x['kind_label'], x['name'].lower()))
    return out


def summary(rs):
    by = {}
    for x in rs:
        k = (x['kind_label'], x['sku'] or '(no SKU)', x['tier'])
        b = by.setdefault(k, {'type': k[0], 'sku': k[1], 'tier': k[2], 'count': 0, 'cost_30d': 0.0})
        b['count'] += 1
        b['cost_30d'] += x['cost_30d']
    sk = sorted(({**v, 'cost_30d': round(v['cost_30d'], 2)} for v in by.values()), key=lambda v: (-v['count'], v['type']))
    types = {}
    for x in rs:
        t = types.setdefault(x['kind_label'], {'type': x['kind_label'], 'count': 0, 'with_sku': 0, 'cost_30d': 0.0})
        t['count'] += 1
        t['with_sku'] += 1 if x['sku'] else 0
        t['cost_30d'] += x['cost_30d']
    return {'by_sku': sk[:400], 'by_type': sorted(({**v, 'cost_30d': round(v['cost_30d'], 2)} for v in types.values()), key=lambda v: -v['count']),
            'total': len(rs), 'with_sku': sum(1 for x in rs if x['sku']), 'subscriptions': len({x['subscription'] for x in rs}), 'regions': sorted({x['location'] for x in rs if x['location']})}


# ----------------------------------------------------------------------------- BOQ mapping
def _region(r):
    loc = _low(r.get('location')).replace(' ', '')
    return loc if re.fullmatch(r'[a-z0-9]{3,40}', loc) and loc not in ('global', 'none') else ''


def _disk_tier(name):
    n = _low(name)
    if n.startswith('premium_'):
        return 'premium'
    if n.startswith('standardssd'):
        return 'standardssd'
    if n.startswith('standard_'):
        return 'standard'
    return ''


def boq_items(inv, cost, currency_ok=True):
    """Estimator line items for what is running now, plus a 'billed last 30 days' custom line for every costed resource the estimator cannot price.
    Returns (items, notes). Deallocated VMs are not priced for compute (Azure does not bill it) but their disks are."""
    items, notes, covered = [], [], set()
    disks = {}
    for r in inv:
        t = _low(r.get('type'))
        reg, p, c = _region(r), r.get('properties') or {}, cost.get(_low(r.get('id')), 0.0)
        nm = r.get('name', '')
        if not reg and t not in ('microsoft.sql/servers/databases',):
            continue
        sub = str(r.get('subscriptionId', ''))[:8]
        src = f'WAF assessment inventory ({sub} / {r.get("resourceGroup", "")})'
        if t == 'microsoft.compute/virtualmachines':
            size = _g(p, 'hardwareProfile.vmSize')
            pw = _low(_g(p, 'extended.instanceView.powerState.code')).replace('powerstate/', '')
            if not size:
                continue
            if pw in ('deallocated', 'deallocating'):
                notes.append(f'{nm}: deallocated, compute not priced.')
                covered.add(_low(r.get('id')))
                continue
            lic = _low(_g(p, 'licenseType'))
            items.append({'type': 'vm', 'name': nm, 'region': reg, 'quantity': 1, 'sku': size, 'os': 'Windows' if _low(_g(p, 'storageProfile.osDisk.osType')) == 'windows' else 'Linux',
                          'ahub': 'Y' if lic.startswith('windows') else 'N', 'notes': 'Current size and licence. ' + (f'Power state: {pw}.' if pw else ''), 'source': src})
            covered.add(_low(r.get('id')))
        elif t == 'microsoft.compute/disks':
            tier = _disk_tier(_g(r, 'sku.name'))
            gb = _g(p, 'diskSizeGB')
            if tier and gb:
                k = (reg, tier, int(gb))
                d = disks.setdefault(k, {'n': 0, 'names': []})
                d['n'] += 1
                if len(d['names']) < 4:
                    d['names'].append(nm)
                covered.add(_low(r.get('id')))
        elif t == 'microsoft.sql/servers/databases':
            tier, fam, cap = _g(r, 'sku.tier', ''), _g(r, 'sku.family', ''), _g(r, 'sku.capacity')
            if _low(nm) == 'master' or not (isinstance(cap, int) and _low(tier) in ('generalpurpose', 'businesscritical') and _low(fam) in ('gen5', '') and not _low(_g(r, 'sku.name', '')).startswith(('gp_s', 'bc_s'))):
                continue
            mb = _g(p, 'maxSizeBytes')
            items.append({'type': 'sql_db', 'name': nm, 'region': reg or _region({'location': r.get('location')}) or 'uaenorth', 'quantity': 1, 'tier': 'bc' if _low(tier) == 'businesscritical' else 'gp', 'vcores': cap,
                          'storage_gb': round(mb / 1e9) if isinstance(mb, (int, float)) and mb else 32, 'ahub': 'Y' if _low(_g(p, 'licenseType')) == 'baseprice' else 'N', 'source': src})
            covered.add(_low(r.get('id')))
        elif t == 'microsoft.sql/managedinstances':
            v = _g(p, 'vCores') or _g(r, 'sku.capacity')
            if isinstance(v, int) and v > 0:
                items.append({'type': 'sql_mi', 'name': nm, 'region': reg, 'quantity': 1, 'tier': 'bc' if 'business' in _low(_g(r, 'sku.tier')) else 'gp', 'vcores': v,
                              'storage_gb': _g(p, 'storageSizeInGB') or 32, 'ahub': 'Y' if _low(_g(p, 'licenseType')) == 'baseprice' else 'N', 'source': src})
                covered.add(_low(r.get('id')))
        elif t == 'microsoft.web/serverfarms':
            name = _g(r, 'sku.name', '')
            if re.fullmatch(r'[BSP]\d(v\d)?|P\d(mv3|v2|v3)', str(name)) or re.fullmatch(r'[BSP]\d+(v\d)?', str(name)):
                items.append({'type': 'app_service', 'name': nm, 'region': reg, 'quantity': int(_g(r, 'sku.capacity', 1) or 1), 'sku': name,
                              'os': 'Linux' if p.get('reserved') or 'linux' in _low(r.get('kind')) else 'Windows', 'source': src})
                covered.add(_low(r.get('id')))
        elif t == 'microsoft.network/azurefirewalls':
            items.append({'type': 'firewall', 'name': nm, 'region': reg, 'quantity': 1, 'tier': _g(r, 'properties.sku.tier') or _g(r, 'sku.tier') or 'Standard', 'gb': 0, 'source': src,
                          'notes': 'Data processed not captured: add GB for a full estimate.'})
            covered.add(_low(r.get('id')))
        elif t == 'microsoft.network/virtualnetworkgateways' and _low(p.get('gatewayType')) == 'vpn':
            name = _g(r, 'properties.sku.name') or _g(r, 'sku.name')
            if re.fullmatch(r'VpnGw\d(AZ)?', str(name)):
                items.append({'type': 'vpn_gateway', 'name': nm, 'region': reg, 'quantity': 1, 'sku': name, 'source': src})
                covered.add(_low(r.get('id')))
        elif t == 'microsoft.containerservice/managedclusters':
            items.append({'type': 'aks', 'name': nm, 'region': reg, 'quantity': 1, 'tier': 'standard' if _low(_g(r, 'sku.tier')) == 'standard' else 'free', 'source': src})
            covered.add(_low(r.get('id')))
        elif t == 'microsoft.network/publicipaddresses' and _low(_g(r, 'sku.name')) == 'standard' and _low(p.get('publicIPAllocationMethod')) == 'static':
            k = ('pip', reg)
            d = disks.setdefault(k, {'n': 0, 'names': []})
            d['n'] += 1
            covered.add(_low(r.get('id')))
    for k, d in sorted(disks.items(), key=lambda kv: str(kv[0])):
        if k[0] == 'pip':
            items.append({'type': 'public_ip', 'name': f"Standard static public IPs ({k[1]})", 'region': k[1], 'quantity': d['n'], 'source': 'WAF assessment inventory'})
        else:
            items.append({'type': 'disk', 'name': f"{k[1]} {k[2]} GB disks ({k[0]})", 'region': k[0], 'quantity': d['n'], 'tier': k[1], 'size_gb': k[2],
                          'notes': 'e.g. ' + ', '.join(d['names']), 'source': 'WAF assessment inventory'})
    if currency_ok:
        left = [(cost.get(_low(r.get('id')), 0.0), r) for r in inv if _low(r.get('id')) not in covered and cost.get(_low(r.get('id')), 0.0) >= 1]
        left.sort(key=lambda x: -x[0])
        for c, r in left[:300]:
            items.append({'type': 'custom', 'name': f"{r.get('name', '')} ({short_type(r.get('type'))})", 'quantity': 1, 'monthly': round(c, 2), 'region': _region(r) or 'uaenorth',
                          'notes': 'Actual billed cost, last 30 days (not priced from the list: no SKU mapping yet).', 'source': 'Cost Management actual'})
        if len(left) > 300:
            notes.append(f'{len(left) - 300} smaller unmapped resources (under the top 300 by cost) are not in the BOQ.')
    return items, notes[:50]


def build(inv, ev):
    cost = ev.get('cost', {}) or {}
    rs = rows(inv, cost)
    cur = ev.get('currency', 'USD')
    items, notes = boq_items(inv, cost, currency_ok=bool(cost))
    return {'summary': summary(rs), 'rows': rs, 'boq_items': items, 'boq_notes': notes, 'currency': cur}


def build_xlsx(iv, customer='', rid=''):
    """Stand-alone 'current Azure resources with SKUs' workbook, laid out so it can be fed to the Azure BOQ calculator."""
    import io
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    wb = Workbook()
    ws = wb.active
    ws.title = 'Summary'
    S = iv.get('summary') or {}
    for a in (['Customer', customer], ['Source', 'Azure Resource Graph inventory read by the Well-Architected assessment ' + rid], ['Resources', S.get('total', len(iv.get('rows', [])))], ['With a SKU / size', S.get('with_sku', '')],
              ['Subscriptions', S.get('subscriptions', '')], ['Regions', ', '.join(S.get('regions', []))], ['Billing currency', iv.get('currency', '')], [],
              ['How to use', 'Sheet "Resources" lists every resource with its SKU. Sheet "BOQ inputs" holds the lines the Azure BOQ estimator can price (same columns the estimator reads).'],
              ['Azure BOQ', ('/ai/waf/boq?id=' + rid + '&f=boq.html') if rid else ''], ['Note', 'Read-only snapshot at assessment time. Resources without a SKU (for example resource groups, extensions) are listed with an empty SKU.']):
        ws.append(a)
    ws.column_dimensions['A'].width = 20
    ws.column_dimensions['B'].width = 110
    priced = {(str(x.get('name') or '')).lower() for x in iv.get('boq_items', [])}
    hf, fl = Font(bold=True, color='FFFFFF'), PatternFill('solid', fgColor='0B408B')

    def sheet(title, head, data, widths):
        s = wb.create_sheet(title)
        s.append(head)
        for c in s[1]:
            c.font, c.fill = hf, fl
        for d in data:
            s.append(d)
        s.freeze_panes = 'A2'
        s.auto_filter.ref = s.dimensions
        for i, w in enumerate(widths):
            s.column_dimensions[chr(65 + i)].width = w
    sheet('Resources', ['Subscription', 'Resource group', 'Name', 'Resource type', 'Service', 'Kind', 'Region', 'Zones', 'SKU / size', 'Tier', 'Capacity', 'Family', 'Detail', 'In BOQ inputs', 'Cost last 30 days', 'Resource ID'],
          [[x['subscription'], x['rg'], x['name'], x['type'], x['kind_label'], x['kind'], x['location'], x['zones'], x['sku'], x['tier'], x['capacity'], x['family'], x['detail'], 'Yes' if x['name'].lower() in priced else '', x['cost_30d'], x['id']] for x in iv.get('rows', [])],
          (38, 26, 34, 44, 24, 14, 14, 8, 24, 14, 10, 10, 40, 12, 14, 60))
    sheet('SKU summary', ['Service', 'SKU / size', 'Tier', 'Count', 'Cost last 30 days'], [[x['type'], x['sku'], x['tier'], x['count'], x['cost_30d']] for x in S.get('by_sku', [])], (34, 30, 16, 10, 16))
    sheet('BOQ inputs', ['Type', 'Name', 'Region', 'Quantity', 'SKU', 'OS', 'AHUB', 'Tier', 'vCores', 'Disk GB', 'Monthly (billed)', 'Notes'],
          [[x.get('type'), x.get('name'), x.get('region'), x.get('quantity'), x.get('sku') or x.get('size_gb') or '', x.get('os', ''), x.get('ahub', ''), x.get('tier', ''), x.get('vcores', ''), x.get('size_gb', ''), x.get('monthly', ''), x.get('notes', '')]
           for x in iv.get('boq_items', [])], (24, 34, 14, 10, 24, 10, 8, 12, 8, 10, 14, 50))
    if iv.get('boq_notes'):
        sheet('Not priced', ['Note'], [[n] for n in iv['boq_notes']], (120,))
    bio = io.BytesIO()
    wb.save(bio)
    return bio.getvalue()


def build_csv(iv):
    import csv
    import io
    o = io.StringIO()
    w = csv.writer(o)
    w.writerow(['Subscription', 'Resource group', 'Name', 'Resource type', 'Service', 'Region', 'SKU / size', 'Tier', 'Capacity', 'Detail', 'Cost last 30 days', 'Resource ID'])
    for x in iv.get('rows', []):
        w.writerow([x['subscription'], x['rg'], x['name'], x['type'], x['kind_label'], x['location'], x['sku'], x['tier'], x['capacity'], x['detail'], x['cost_30d'], x['id']])
    return o.getvalue().encode('utf-8-sig')
