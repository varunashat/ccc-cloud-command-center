"""End-to-end architecture view for any customer: what exists, how it is exposed, how traffic enters, moves inside and leaves,
how AI Foundry is connected and secured, and which guardrails and observability controls cover it. Pure functions over the read-only inventory,
written to stay fast and readable from a 20 resource estate to many thousands across subscriptions and regions (aggregate first, detail second)."""
import json
import re

SUBNET_RE = re.compile(r'(/subscriptions/[^"\\]+?/virtualnetworks/[^/"\\]+)/subnets/([^/"\\]+)', re.I)

# type -> (layer, label). Layers: edge, compute, data, ai, hybrid
TYPES = {
    'microsoft.cdn/profiles': ('edge', 'Front Door / CDN'), 'microsoft.network/frontdoors': ('edge', 'Front Door / CDN'),
    'microsoft.network/applicationgateways': ('edge', 'Application Gateway'), 'microsoft.apimanagement/service': ('edge', 'API Management'),
    'microsoft.network/loadbalancers': ('edge', 'Load balancer'), 'microsoft.network/azurefirewalls': ('edge', 'Azure Firewall'),
    'microsoft.network/virtualnetworkgateways': ('hybrid', 'VPN / ExpressRoute gateway'), 'microsoft.network/bastionhosts': ('edge', 'Bastion'),
    'microsoft.network/trafficmanagerprofiles': ('edge', 'Traffic Manager'),
    'microsoft.web/sites': ('compute', 'App Service / Functions'), 'microsoft.compute/virtualmachines': ('compute', 'Virtual machines'),
    'microsoft.compute/virtualmachinescalesets': ('compute', 'VM scale sets'), 'microsoft.containerservice/managedclusters': ('compute', 'AKS clusters'),
    'microsoft.app/containerapps': ('compute', 'Container Apps'), 'microsoft.web/staticsites': ('compute', 'Static Web Apps'), 'microsoft.logic/workflows': ('compute', 'Logic Apps'),
    'microsoft.sql/servers': ('data', 'SQL servers'), 'microsoft.sql/managedinstances': ('data', 'SQL managed instances'), 'microsoft.storage/storageaccounts': ('data', 'Storage accounts'),
    'microsoft.keyvault/vaults': ('data', 'Key Vaults'), 'microsoft.documentdb/databaseaccounts': ('data', 'Cosmos DB'), 'microsoft.cache/redis': ('data', 'Redis caches'),
    'microsoft.dbforpostgresql/flexibleservers': ('data', 'PostgreSQL'), 'microsoft.dbformysql/flexibleservers': ('data', 'MySQL'),
    'microsoft.servicebus/namespaces': ('data', 'Service Bus'), 'microsoft.eventhub/namespaces': ('data', 'Event Hubs'), 'microsoft.containerregistry/registries': ('data', 'Container registries'),
    'microsoft.appconfiguration/configurationstores': ('data', 'App Configuration'), 'microsoft.datafactory/factories': ('data', 'Data Factory'),
    'microsoft.cognitiveservices/accounts': ('ai', 'AI Foundry / AI services'), 'microsoft.search/searchservices': ('ai', 'AI Search'), 'microsoft.machinelearningservices/workspaces': ('ai', 'Foundry hubs / ML workspaces'),
}
STATE_ORDER = ['Public', 'Restricted', 'Private', 'Internal']


def _l(x):
    return str(x or '').lower()


def g(d, path, default=None):
    cur = d
    for part in path.split('.'):
        if isinstance(cur, dict):
            cur = cur.get(part)
        else:
            return default
        if cur is None:
            return default
    return cur


def _by(inv):
    by = {}
    for r in inv:
        by.setdefault(_l(r.get('type')), []).append(r)
    return by


def _pe_index(by):
    idx = {}
    for pe in by.get('microsoft.network/privateendpoints', []):
        conns = (g(pe, 'properties.privateLinkServiceConnections', []) or []) + (g(pe, 'properties.manualPrivateLinkServiceConnections', []) or [])
        for c in conns:
            idx.setdefault(_l(g(c, 'properties.privateLinkServiceId')), []).append(pe.get('name'))
    return idx


def _public_ip_owner(by):
    """ids of NICs / load balancers / gateways that hold a public IP."""
    owners = {}
    for p in by.get('microsoft.network/publicipaddresses', []):
        ic = _l(g(p, 'properties.ipConfiguration.id'))
        if ic:
            owners[ic.split('/ipconfigurations/')[0].split('/frontendipconfigurations/')[0]] = p.get('name')
    return owners


def _expose(t, r, ctx):
    """(state, how) for one resource: Public / Restricted / Private / Internal."""
    p = r.get('properties') or {}
    rid = _l(r.get('id'))
    pes = ctx['pes'].get(rid, [])
    pna = _l(p.get('publicNetworkAccess')) or _l(g(p, 'network.publicNetworkAccess'))
    acl = p.get('networkAcls') or p.get('networkRuleSet') or {}
    restricted = _l(acl.get('defaultAction')) == 'deny' or bool(p.get('ipRules')) or bool(p.get('isVirtualNetworkFilterEnabled')) or bool(g(r, 'properties.ipSecurityRestrictions'))
    if t == 'microsoft.compute/virtualmachines':
        for ni in g(p, 'networkProfile.networkInterfaces', []) or []:
            if _l(ni.get('id')) in ctx['owners']:
                return 'Public', f"public IP {ctx['owners'][_l(ni['id'])]} on the network interface"
        return 'Internal', 'private address only'
    if t == 'microsoft.compute/virtualmachinescalesets':
        return 'Internal', 'behind a load balancer or private'
    if t == 'microsoft.containerservice/managedclusters':
        if g(p, 'apiServerAccessProfile.enablePrivateCluster'):
            return 'Private', 'private cluster API'
        return ('Restricted', 'API server limited to authorized IP ranges') if g(p, 'apiServerAccessProfile.authorizedIPRanges') else ('Public', 'API server open to the Internet')
    if t == 'microsoft.network/applicationgateways':
        pub = any(g(f, 'properties.publicIPAddress.id') for f in g(p, 'frontendIPConfigurations', []) or [])
        return ('Public', 'public frontend IP' + (' with WAF' if 'waf' in _l(g(p, 'sku.tier')) or g(p, 'firewallPolicy') else ' without WAF')) if pub else ('Internal', 'private frontend')
    if t == 'microsoft.network/loadbalancers':
        pub = any(g(f, 'properties.publicIPAddress.id') for f in g(p, 'frontendIPConfigurations', []) or [])
        return ('Public', 'public frontend IP') if pub else ('Internal', 'internal load balancer')
    if t in ('microsoft.cdn/profiles', 'microsoft.network/frontdoors', 'microsoft.network/trafficmanagerprofiles'):
        return 'Public', 'Internet-facing by design'
    if t == 'microsoft.apimanagement/service':
        vt = _l(p.get('virtualNetworkType'))
        return ('Internal', 'internal VNet mode') if vt == 'internal' else (('Public', 'public gateway' + (' inside a VNet (external mode)' if vt == 'external' else ', no VNet')))
    if t == 'microsoft.network/azurefirewalls':
        return 'Public', 'holds public IPs for inbound DNAT and outbound SNAT'
    if t == 'microsoft.network/virtualnetworkgateways':
        return 'Public', 'public IP terminates the tunnels'
    if t == 'microsoft.network/bastionhosts':
        return 'Public', 'public IP for browser sessions'
    if t == 'microsoft.web/sites':
        if pna == 'disabled':
            return 'Private', 'public access disabled' + (', private endpoint' if pes else '')
        return ('Restricted', 'public, IP restrictions set') if restricted else ('Public', 'public endpoint ' + (_l(p.get('defaultHostName')) or ''))
    if t == 'microsoft.sql/managedinstances':
        return ('Public', 'public data endpoint on') if p.get('publicDataEndpointEnabled') else ('Private', 'VNet only')
    if t in ('microsoft.dbforpostgresql/flexibleservers', 'microsoft.dbformysql/flexibleservers') and g(p, 'network.delegatedSubnetResourceId'):
        return 'Private', 'VNet injected'
    if t in ('microsoft.app/containerapps', 'microsoft.logic/workflows', 'microsoft.web/staticsites'):
        return 'Public', 'public endpoint'
    if pna == 'disabled':
        return 'Private', 'public access disabled' + (f", {len(pes)} private endpoint(s)" if pes else ' (no private endpoint found)')
    if restricted:
        return 'Restricted', 'public endpoint with firewall rules' + (f", {len(pes)} private endpoint(s)" if pes else '')
    return 'Public', 'public endpoint open to all networks' + (f", {len(pes)} private endpoint(s) also exist" if pes else '')


def build_nodes(inv, by):
    ctx = {'pes': _pe_index(by), 'owners': {}}
    pips = _public_ip_owner(by)
    ctx['owners'] = pips
    nodes = []
    for t, (layer, label) in TYPES.items():
        for r in by.get(t, []):
            state, how = _expose(t, r, ctx)
            if t == 'microsoft.web/sites' and 'functionapp' in _l(r.get('kind')):
                lab = 'Function apps'
            else:
                lab = label
            nodes.append({'id': _l(r.get('id')), 'name': r.get('name'), 'type': lab, 'rt': t, 'layer': layer, 'rg': r.get('resourceGroup') or '', 'sub': str(r.get('subscriptionId') or '')[:8],
                          'region': r.get('location') or '', 'state': state, 'how': how, 'pes': len(ctx['pes'].get(_l(r.get('id')), []))})
    return nodes, ctx


# ----------------------------------------------------------------------------- estate, endpoints, exposure
def estate(inv, by):
    subs, regions, cell = {}, {}, {}
    types = {}
    for r in inv:
        t = _l(r.get('type'))
        if t.count('/') != 1:
            continue
        s, loc = str(r.get('subscriptionId') or '')[:8], _l(r.get('location')) or 'global'
        subs[s] = subs.get(s, 0) + 1
        regions[loc] = regions.get(loc, 0) + 1
        cell[(s, loc)] = cell.get((s, loc), 0) + 1
        types[t] = types.get(t, 0) + 1
    top_regions = [k for k, _ in sorted(regions.items(), key=lambda kv: -kv[1])[:10]]
    top_subs = [k for k, _ in sorted(subs.items(), key=lambda kv: -kv[1])[:30]]
    matrix = [{'sub': s, 'total': subs[s], 'cells': [cell.get((s, rg), 0) for rg in top_regions]} for s in top_subs]
    vnets = {_l(v['id']): v for v in by.get('microsoft.network/virtualnetworks', [])}
    cross = []
    for v in vnets.values():
        for pr in g(v, 'properties.virtualNetworkPeerings', []) or []:
            rv = vnets.get(_l(g(pr, 'properties.remoteVirtualNetwork.id')))
            if rv and _l(rv.get('location')) != _l(v.get('location')):
                cross.append(f"{v.get('name')} ({v.get('location')}) to {rv.get('name')} ({rv.get('location')})")
    by_region = {}
    for v in vnets.values():
        by_region[_l(v.get('location'))] = by_region.get(_l(v.get('location')), 0) + 1
    fw_regions = {_l(f.get('location')) for f in by.get('microsoft.network/azurefirewalls', [])}
    regions_no_fw = [rg for rg in by_region if rg not in fw_regions]
    return {'resources': sum(subs.values()), 'subscriptions': len(subs), 'regions': len(regions), 'region_names': top_regions, 'matrix': matrix,
            'top_types': sorted(types.items(), key=lambda kv: -kv[1])[:15], 'vnets_by_region': sorted(by_region.items(), key=lambda kv: -kv[1]),
            'cross_region_peerings': sorted(set(cross))[:20], 'regions_without_firewall': regions_no_fw}


def endpoints(nodes):
    agg = {}
    for n in nodes:
        a = agg.setdefault(n['type'], {'type': n['type'], 'layer': n['layer'], 'total': 0, 'Public': 0, 'Restricted': 0, 'Private': 0, 'Internal': 0, 'private_endpoints': 0, 'examples': []})
        a['total'] += 1
        a[n['state']] += 1
        a['private_endpoints'] += n['pes']
        if n['state'] == 'Public' and len(a['examples']) < 4:
            a['examples'].append(n['name'])
    order = {'edge': 0, 'hybrid': 1, 'compute': 2, 'data': 3, 'ai': 4}
    return sorted(agg.values(), key=lambda a: (order.get(a['layer'], 9), -a['Public'], -a['total']))


def exposed(nodes, by):
    backend = {}
    for a in by.get('microsoft.network/applicationgateways', []):
        for pool in g(a, 'properties.backendAddressPools', []) or []:
            for b in g(pool, 'properties.backendAddresses', []) or []:
                if b.get('fqdn'):
                    backend[_l(b['fqdn'])] = 'Application Gateway ' + str(a.get('name'))
    for o in by.get('microsoft.cdn/profiles/origingroups/origins', []):
        if g(o, 'properties.hostName'):
            backend[_l(g(o, 'properties.hostName'))] = 'Front Door / CDN'
    host = {_l(r.get('id')): _l(g(r, 'properties.defaultHostName')) for r in by.get('microsoft.web/sites', [])}
    out = []
    for n in nodes:
        if n['state'] in ('Public', 'Restricted') and n['layer'] != 'edge' or (n['layer'] == 'edge' and n['state'] == 'Public' and n['rt'] in ('microsoft.network/applicationgateways', 'microsoft.apimanagement/service')):
            front = backend.get(host.get(n['id'], ''), '') if n['rt'] == 'microsoft.web/sites' else ''
            out.append({'name': n['name'], 'type': n['type'], 'rg': n['rg'], 'sub': n['sub'], 'region': n['region'], 'state': n['state'], 'how': n['how'],
                        'front': front or ('Direct, no edge service in front' if n['layer'] in ('compute', 'data', 'ai') else '-'), 'fronted': bool(front)})
    out.sort(key=lambda x: (x['state'] != 'Public', x['fronted'], x['type']))
    return out


# ----------------------------------------------------------------------------- AI Foundry
def foundry(by, nodes, ev):
    pes = _pe_index(by)
    node_by_id = {n['id']: n for n in nodes}
    plans = (ev or {}).get('defender_plans', {}) or {}
    deps_by = {}
    for d in by.get('microsoft.cognitiveservices/accounts/deployments', []):
        deps_by.setdefault(_l(d['id']).split('/deployments/')[0], []).append(d)
    projects_by = {}
    for pr in by.get('microsoft.cognitiveservices/accounts/projects', []):
        projects_by.setdefault(_l(pr['id']).split('/projects/')[0], []).append(pr.get('name'))
    rai_by = {}
    for rp in by.get('microsoft.cognitiveservices/accounts/raipolicies', []):
        rai_by.setdefault(_l(rp['id']).split('/raipolicies/')[0], []).append(rp.get('name'))
    accounts = []
    for r in by.get('microsoft.cognitiveservices/accounts', []):
        p = r.get('properties') or {}
        rid = _l(r['id'])
        kind = r.get('kind') or ''
        pna = _l(p.get('publicNetworkAccess')) or 'enabled'
        acl_def = _l(g(p, 'networkAcls.defaultAction'))
        n_pe = len(pes.get(rid, []))
        deps = deps_by.get(rid, [])
        glob = [d for d in deps if 'global' in _l(g(d, 'sku.name'))]
        sub_plans = plans.get(r.get('subscriptionId'), {})
        defender_ai = sub_plans.get('AI')
        net_state = 'Disabled' if pna == 'disabled' else ('Selected networks' if acl_def == 'deny' else 'All networks')
        checks = [
            {'name': 'Network access', 'ok': net_state != 'All networks', 'detail': {'Disabled': 'Public access disabled', 'Selected networks': 'Public endpoint limited to selected networks', 'All networks': 'Reachable from the whole Internet'}[net_state]},
            {'name': 'Private endpoint', 'ok': n_pe > 0, 'detail': f'{n_pe} private endpoint(s)' if n_pe else 'None: clients reach it over the public endpoint'},
            {'name': 'Authentication', 'ok': p.get('disableLocalAuth') is True, 'detail': 'Microsoft Entra ID only (keys disabled)' if p.get('disableLocalAuth') is True else 'API keys are enabled: a leaked key gives full access'},
            {'name': 'Managed identity', 'ok': bool(g(r, 'identity.type')) and _l(g(r, 'identity.type')) != 'none', 'detail': str(g(r, 'identity.type') or 'None')},
            {'name': 'Outbound control', 'ok': p.get('restrictOutboundNetworkAccess') is True, 'detail': 'Outbound limited to allowed FQDNs' if p.get('restrictOutboundNetworkAccess') is True else 'Outbound traffic is unrestricted'},
            {'name': 'Agent VNet injection', 'ok': bool(p.get('networkInjections')), 'detail': 'Agents run inside your subnet' if p.get('networkInjections') else 'Agents use Microsoft-managed networking'},
            {'name': 'Encryption keys', 'ok': _l(g(p, 'encryption.keySource')) == 'microsoft.keyvault', 'detail': 'Customer-managed key' if _l(g(p, 'encryption.keySource')) == 'microsoft.keyvault' else 'Microsoft-managed keys'},
            {'name': 'Content filter policy', 'ok': bool(rai_by.get(rid)), 'detail': f"{len(rai_by.get(rid, []))} custom policy(ies)" if rai_by.get(rid) else 'Default policy only, or not readable from inventory'},
        ]
        if defender_ai is not None:
            checks.append({'name': 'Defender for AI', 'ok': defender_ai == 'Standard', 'detail': 'Enabled on the subscription' if defender_ai == 'Standard' else 'Not enabled on the subscription'})
        score_bad = sum(1 for c in checks[:5] if not c['ok'])
        risk = 'High' if (net_state == 'All networks' and p.get('disableLocalAuth') is not True) else ('Medium' if net_state == 'All networks' or p.get('disableLocalAuth') is not True or score_bad >= 3 else 'Low')
        accounts.append({'name': r.get('name'), 'kind': kind, 'label': 'Foundry resource' if kind == 'AIServices' else ('Azure OpenAI' if kind == 'OpenAI' else f'AI service ({kind})'), 'rg': r.get('resourceGroup') or '',
                         'sub': str(r.get('subscriptionId') or '')[:8], 'region': r.get('location') or '', 'sku': g(r, 'sku.name') or '', 'net_state': net_state, 'private_endpoints': n_pe,
                         'local_auth': p.get('disableLocalAuth') is not True, 'checks': checks, 'risk': risk, 'projects': projects_by.get(rid, []),
                         'deployments': [{'name': d.get('name'), 'model': f"{g(d, 'properties.model.name', '')} {g(d, 'properties.model.version', '')}".strip(), 'sku': g(d, 'sku.name') or '', 'capacity': g(d, 'sku.capacity')} for d in deps[:30]],
                         'global_deployments': len(glob), 'id': rid})
    hubs = []
    for r in by.get('microsoft.machinelearningservices/workspaces', []):
        p = r.get('properties') or {}
        kind = r.get('kind') or 'Default'
        rid = _l(r['id'])
        pna = _l(p.get('publicNetworkAccess')) or 'enabled'
        iso = g(p, 'managedNetwork.isolationMode') or 'Disabled'
        links = []
        for key, label in (('storageAccount', 'Storage'), ('keyVault', 'Key Vault'), ('containerRegistry', 'Container registry'), ('applicationInsights', 'Application Insights')):
            lid = _l(p.get(key))
            if lid:
                nd = node_by_id.get(lid)
                links.append({'type': label, 'name': lid.split('/')[-1], 'exposure': nd['state'] if nd else 'Not in scope', 'how': nd['how'] if nd else ''})
        n_pe = len(pes.get(rid, []))
        checks = [{'name': 'Network access', 'ok': pna == 'disabled', 'detail': 'Public access disabled' if pna == 'disabled' else 'Workspace endpoint reachable from the Internet'},
                  {'name': 'Private endpoint', 'ok': n_pe > 0, 'detail': f'{n_pe} private endpoint(s)' if n_pe else 'None'},
                  {'name': 'Managed network isolation', 'ok': iso in ('AllowOnlyApprovedOutbound', 'AllowInternetOutbound'), 'detail': {'AllowOnlyApprovedOutbound': 'Outbound only to approved destinations', 'AllowInternetOutbound': 'Managed network, Internet outbound allowed', 'Disabled': 'No managed network: compute uses your VNet or public Internet'}.get(iso, iso)},
                  {'name': 'Egress locked down', 'ok': iso == 'AllowOnlyApprovedOutbound', 'detail': 'Approved outbound only' if iso == 'AllowOnlyApprovedOutbound' else 'Outbound not restricted to approved destinations'},
                  {'name': 'Storage authentication', 'ok': _l(p.get('systemDatastoresAuthMode')) == 'identity', 'detail': 'Identity based' if _l(p.get('systemDatastoresAuthMode')) == 'identity' else 'Storage account keys are used'},
                  {'name': 'Managed identity', 'ok': bool(g(r, 'identity.type')) and _l(g(r, 'identity.type')) != 'none', 'detail': str(g(r, 'identity.type') or 'None')}]
        exposed_links = [l for l in links if l['exposure'] == 'Public']
        risk = 'High' if pna != 'disabled' and exposed_links else ('Medium' if pna != 'disabled' or exposed_links or iso == 'Disabled' else 'Low')
        hubs.append({'name': r.get('name'), 'kind': kind, 'rg': r.get('resourceGroup') or '', 'sub': str(r.get('subscriptionId') or '')[:8], 'region': r.get('location') or '', 'checks': checks, 'links': links, 'risk': risk, 'private_endpoints': n_pe})
    return {'accounts': accounts, 'hubs': hubs, 'has_data': bool(accounts or hubs)}


def foundry_findings(F, item):
    """[(pillar, area, severity, title, items, recommendation)] for the report's finding list."""
    out = []
    A, H = F['accounts'], F['hubs']

    def acc_items(lst, why):
        return [{'name': a['name'], 'type': a['label'], 'rg': a['rg'], 'sub': a['sub'], 'location': a['region'], 'detail': why(a), 'saving': 0, 'id': a['id']} for a in lst]
    pub = [a for a in A if a['net_state'] == 'All networks']
    out.append(('Security', 'AI Foundry', 'High', 'AI Foundry / Azure OpenAI resources reachable from the whole Internet', acc_items(pub, lambda a: 'Public network access enabled for all networks.'),
                'Set public network access to Disabled or Selected networks, add a private endpoint, and use the Microsoft Entra identity of each app.'))
    keys = [a for a in A if a['local_auth']]
    out.append(('Security', 'AI Foundry', 'Medium', 'AI Foundry resources with API key authentication enabled', acc_items(keys, lambda a: 'Local (key) authentication is on.'),
                'Disable local authentication (disableLocalAuth) and give each app a managed identity with the Cognitive Services User or Azure AI User role.'))
    nope = [a for a in A if not a['private_endpoints']]
    out.append(('Security', 'AI Foundry', 'Medium', 'AI Foundry resources without a private endpoint', acc_items(nope, lambda a: 'No private endpoint: prompts and responses travel over the public endpoint.'),
                'Add a private endpoint and link the privatelink.cognitiveservices, openai and services.ai DNS zones to the client networks.'))
    unr = [a for a in A if any(c['name'] == 'Outbound control' and not c['ok'] for c in a['checks'])]
    out.append(('Security', 'AI Foundry', 'Low', 'AI Foundry resources with unrestricted outbound access', acc_items(unr, lambda a: 'restrictOutboundNetworkAccess is off.'),
                'Restrict outbound access to the FQDNs the models and agents need, so a prompt-injected agent cannot send data anywhere.'))
    nod = [a for a in A if any(c['name'] == 'Defender for AI' and not c['ok'] for c in a['checks'])]
    out.append(('Security', 'AI Foundry', 'Medium', 'Defender for AI services is not enabled', acc_items(nod, lambda a: 'No threat protection for jailbreak, data leakage and credential theft on this AI workload.'),
                'Enable the Defender for Cloud AI services plan on the subscription.'))
    gl = [a for a in A if a['global_deployments']]
    out.append(('Security', 'AI Foundry', 'Low', 'Global model deployments: prompts may be processed outside the data region', acc_items(gl, lambda a: f"{a['global_deployments']} Global deployment(s)."),
                'Use Standard or DataZone deployments when data residency applies (UAE and many regulated customers).'))
    hit = [h for h in H if any(c['name'] == 'Network access' and not c['ok'] for c in h['checks'])]
    out.append(('Security', 'AI Foundry', 'High', 'Foundry hubs and ML workspaces reachable from the Internet', [{'name': h['name'], 'type': 'Foundry hub / ML workspace', 'rg': h['rg'], 'sub': h['sub'], 'location': h['region'],
                'detail': 'Workspace public network access is enabled.' + (' Linked resources open to the Internet: ' + ', '.join(l['type'] for l in h['links'] if l['exposure'] == 'Public') if any(l['exposure'] == 'Public' for l in h['links']) else ''), 'saving': 0, 'id': ''} for h in hit],
                'Disable public access, use a managed network with approved outbound only, and private endpoints for the workspace, storage and Key Vault.'))
    return [o for o in out if o[4]]


# ----------------------------------------------------------------------------- guardrails and observability
def observability(by, ev, nodes, net):
    ev = ev or {}
    c = lambda t: len(by.get(t, []))
    nsgs, vnets = by.get('microsoft.network/networksecuritygroups', []), by.get('microsoft.network/virtualnetworks', [])
    fl_targets = {_l(g(f, 'properties.targetResourceId')) for f in by.get('microsoft.network/networkwatchers/flowlogs', [])}
    covered = sum(1 for x in nsgs + vnets if _l(x.get('id')) in fl_targets)
    rows = []

    def row(check, have, total, detail, fix, weight='Medium'):
        pct = 100 if not total else round(100 * have / total)
        state = 'good' if pct >= 80 else ('warn' if pct >= 40 else 'bad')
        rows.append({'check': check, 'have': have, 'total': total, 'pct': pct, 'state': state, 'detail': detail, 'fix': fix, 'weight': weight})
    row('Central logging (Log Analytics workspaces)', min(1, c('microsoft.operationalinsights/workspaces')), 1, f"{c('microsoft.operationalinsights/workspaces')} workspace(s)", 'Create a central Log Analytics workspace and send platform logs to it.', 'High')
    row('Network traffic logs (NSG / VNet flow logs)', covered, len(nsgs) + len(vnets), f"{covered} of {len(nsgs) + len(vnets)} NSGs and VNets have flow logs", 'Enable VNet flow logs with Traffic Analytics so you can see who talks to whom.', 'High')
    regions = {_l(v.get('location')) for v in vnets}
    nw = {_l(n.get('location')) for n in by.get('microsoft.network/networkwatchers', [])}
    row('Network Watcher in every region with a VNet', len(regions & nw), len(regions), f"{len(regions & nw)} of {len(regions)} regions", 'Enable Network Watcher in each region that holds networks.', 'Low')
    alerts = c('microsoft.insights/metricalerts') + c('microsoft.insights/scheduledqueryrules') + c('microsoft.insights/activitylogalerts')
    row('Alerting (metric, log and activity alert rules)', min(alerts, 10), 10, f"{alerts} alert rule(s), {c('microsoft.insights/actiongroups')} action group(s)", 'Create alerts for availability, CPU/memory, security changes and service health, routed to an action group.', 'High')
    sites = c('microsoft.web/sites')
    row('Application Insights for web apps', min(c('microsoft.insights/components'), sites), sites, f"{c('microsoft.insights/components')} component(s) for {sites} web app(s)", 'Connect each app to Application Insights for latency, failures and dependency maps.', 'Medium')
    vms = c('microsoft.compute/virtualmachines')
    row('Monitoring agent rules for VMs (data collection rules)', min(c('microsoft.insights/datacollectionrules'), max(vms, 1)), max(vms, 1) if vms else 1, f"{c('microsoft.insights/datacollectionrules')} data collection rule(s) for {vms} VM(s)", 'Use Azure Monitor Agent with data collection rules for logs and metrics.', 'Medium')
    sentinel = any(_l(s.get('name')).startswith('securityinsights(') for s in by.get('microsoft.operationsmanagement/solutions', [])) or c('microsoft.securityinsightsarg/sentinelonboardingstates') > 0
    row('Security monitoring (Microsoft Sentinel)', 1 if sentinel else 0, 1, 'Sentinel is on' if sentinel else 'No Sentinel solution found', 'Enable Microsoft Sentinel on the central workspace, or confirm another SIEM receives the logs.', 'Medium')
    plans = ev.get('defender_plans', {}) or {}
    on = sum(1 for p in plans.values() if any(v == 'Standard' for v in (p or {}).values()))
    if plans:
        row('Defender for Cloud plans', on, len(plans), f'{on} of {len(plans)} subscription(s) have paid plans', 'Enable Defender plans for servers, storage, databases, Key Vault, containers and AI.', 'High')
    subs = {r.get('subscriptionId') for r in by.get('microsoft.network/virtualnetworks', []) + by.get('microsoft.compute/virtualmachines', [])}
    pol = {p.get('subscriptionId') for p in ev.get('policy', [])}
    if subs:
        row('Azure Policy guardrails', len(subs & pol), len(subs), f'{len(subs & pol)} of {len(subs)} subscriptions have policy assignments', 'Assign the security benchmark, allowed locations, allowed SKUs and tag policies at management group level.', 'High')
    ddos = c('microsoft.network/ddosprotectionplans')
    pubv = {m.group(1).lower() for p in by.get('microsoft.network/publicipaddresses', []) for m in [SUBNET_RE.search(json.dumps(p.get('properties') or {}))] if m}
    if by.get('microsoft.network/publicipaddresses'):
        row('DDoS protection plan for internet-facing networks', min(ddos, 1), 1, f'{ddos} DDoS protection plan(s); basic platform protection always applies', 'Use DDoS Network or IP Protection for important public endpoints.', 'Low')
    pub_apps = [n for n in nodes if n['rt'] == 'microsoft.web/sites' and n['state'] in ('Public',)]
    behind = [n for n in pub_apps if any(a for a in [n['how']] if False)]
    wafs = c('microsoft.network/applicationgatewaywebapplicationfirewallpolicies') + c('microsoft.network/frontdoorwebapplicationfirewallpolicies')
    row('Web application firewall policies for public web apps', min(wafs, len(pub_apps)), len(pub_apps) or 1, f'{wafs} WAF policy(ies) for {len(pub_apps)} public web app(s)', 'Publish web apps through Front Door or Application Gateway with WAF in prevention mode.', 'High')
    bk = c('microsoft.recoveryservices/vaults')
    row('Backup vaults', min(bk, 1), 1, f'{bk} Recovery Services vault(s); {len(ev.get("backup", []))} protected item(s)', 'Protect VMs, SQL and files with Azure Backup policies.', 'Medium')
    findings = []
    for rw in rows:
        if rw['state'] == 'bad':
            findings.append(('Operational Excellence', 'Observability', 'High' if rw['weight'] == 'High' else 'Medium', 'Observability and guardrail gap: ' + rw['check'], [{'name': rw['check'], 'type': 'coverage', 'rg': '', 'sub': '', 'location': '', 'detail': rw['detail'], 'saving': 0, 'id': ''}], rw['fix']))
    return {'rows': rows, 'findings': findings}


# ----------------------------------------------------------------------------- architecture diagram model
def diagram(nodes, ex, net, obs, ev):
    cnt = {}
    st = {}
    for n in nodes:
        k = n['type']
        cnt[k] = cnt.get(k, 0) + 1
        st.setdefault(k, {'Public': 0, 'Restricted': 0, 'Private': 0, 'Internal': 0})[n['state']] += 1

    def box(i, label, keys, col, kind='workload'):
        total = sum(cnt.get(k, 0) for k in keys)
        if not total:
            return None
        pub = sum(st[k]['Public'] for k in keys if k in st)
        res = sum(st[k]['Restricted'] for k in keys if k in st)
        state = 'bad' if (kind != 'edge' and pub) else ('mid' if (res or (kind == 'edge' and pub)) else 'ok')
        return {'id': i, 'label': label, 'n': total, 'col': col, 'state': state, 'pub': pub, 'res': res}
    B = [b for b in [
        box('fd', 'Front Door / CDN', ['Front Door / CDN'], 1, 'edge'), box('agw', 'Application Gateway', ['Application Gateway'], 1, 'edge'), box('apim', 'API Management', ['API Management'], 1, 'edge'),
        box('lb', 'Load balancers', ['Load balancer'], 1, 'edge'), box('fw', 'Azure Firewall', ['Azure Firewall'], 1, 'edge'), box('gw', 'VPN / ExpressRoute', ['VPN / ExpressRoute gateway'], 1, 'edge'),
        box('web', 'App Service / Functions', ['App Service / Functions', 'Function apps', 'Static Web Apps', 'Logic Apps'], 2), box('vm', 'Virtual machines & scale sets', ['Virtual machines', 'VM scale sets'], 2),
        box('k8s', 'AKS & Container Apps', ['AKS clusters', 'Container Apps'], 2),
        box('sql', 'Databases', ['SQL servers', 'SQL managed instances', 'PostgreSQL', 'MySQL', 'Cosmos DB', 'Redis caches'], 3), box('stor', 'Storage', ['Storage accounts'], 3),
        box('kv', 'Key Vault & secrets', ['Key Vaults', 'App Configuration'], 3), box('msg', 'Messaging & integration', ['Service Bus', 'Event Hubs', 'Data Factory', 'Container registries'], 3),
        box('ai', 'AI Foundry & AI Search', ['AI Foundry / AI services', 'AI Search', 'Foundry hubs / ML workspaces'], 3)] if b]
    ids = {b['id'] for b in B}
    E = []

    def edge(a, b, label, state):
        if a in ids and b in ids or a in ('net', 'onp', 'egr') and b in ids or b in ('egr',) and a in ids:
            E.append({'a': a, 'b': b, 'label': label, 'state': state})
    comp = {'web': 'App Service / Functions', 'vm': 'Virtual machines'}
    pub_direct = [x for x in ex if x['type'] in ('App Service / Functions', 'Function apps', 'Virtual machines', 'AKS clusters', 'Container Apps') and not x['fronted']]
    pub_front = [x for x in ex if x['fronted']]
    for k, lab in (('fd', 'Front Door / CDN'), ('agw', 'Application Gateway'), ('apim', 'API Management'), ('lb', 'Load balancers')):
        b = next((x for x in B if x['id'] == k), None)
        if b and b['pub']:
            edge('net', k, f"{b['pub']} public", 'mid')
    d_web = sum(1 for x in pub_direct if x['type'] in ('App Service / Functions', 'Function apps'))
    d_vm = sum(1 for x in pub_direct if x['type'] == 'Virtual machines')
    d_k8s = sum(1 for x in pub_direct if x['type'] in ('AKS clusters', 'Container Apps'))
    edge('net', 'web', f'{d_web} directly public', 'bad') if d_web else None
    edge('net', 'vm', f'{d_vm} with public IP', 'bad') if d_vm else None
    edge('net', 'k8s', f'{d_k8s} public endpoints', 'bad') if d_k8s else None
    if pub_front:
        for k in ('agw', 'fd'):
            if k in ids:
                edge(k, 'web', f'{len(pub_front)} apps behind an edge service', 'ok')
                break
    for tgt, keys in (('sql', ('Databases',)), ('stor', ('Storage accounts',)), ('kv', ('Key Vaults',)), ('ai', ('AI Foundry / AI services',)), ('msg', ('Service Bus',))):
        pass
    classes = (net or {}).get('classes', [])
    group = {'SQL server': 'sql', 'SQL managed instance': 'sql', 'Cosmos DB': 'sql', 'Redis cache': 'sql', 'PostgreSQL': 'sql', 'MySQL': 'sql', 'Storage account': 'stor', 'Key Vault': 'kv', 'App Configuration': 'kv',
             'AI Foundry / AI services': 'ai', 'AI Search': 'ai', 'Foundry hub / ML workspace': 'ai', 'Service Bus': 'msg', 'Event Hubs': 'msg', 'Container registry': 'msg', 'Data Factory': 'msg'}
    srcgrp = lambda k: 'web' if ('App Service' in k or 'Function' in k or 'Logic' in k) else ('vm' if ('irtual machine' in k or 'scale set' in k.lower() or k.startswith('VM')) else 'k8s')
    agg = {}
    for cl in classes:
        key = (srcgrp(cl['client']), group.get(cl['target'], 'msg'))
        a = agg.setdefault(key, {'private': 0, 'public': 0, 'blocked': 0})
        a['private'] += cl['private']
        a['public'] += cl['public'] + cl['endpoint']
        a['blocked'] += cl['blocked']
    for (s_, t_), a in agg.items():
        if a['private'] + a['public'] + a['blocked'] == 0:
            continue
        edge(s_, t_, f"{a['private']} private, {a['public']} public" + (f", {a['blocked']} blocked" if a['blocked'] else ''), 'bad' if a['public'] else ('warn' if a['blocked'] else 'ok'))
    eg = (net or {}).get('egress', [])
    used = [e for e in eg if e['hosts']]
    insp = sum(1 for e in used if e['inspected'])
    direct = len(used) - insp
    return {'boxes': B, 'edges': E, 'egress': {'inspected': insp, 'direct': direct, 'total': len(used)}, 'onprem': 'gw' in ids}


# ----------------------------------------------------------------------------- entry point
def analyze(inv, ev, net):
    by = _by(inv)
    nodes, ctx = build_nodes(inv, by)
    ex = exposed(nodes, by)
    F = foundry(by, nodes, ev)
    O = observability(by, ev, nodes, net)
    return {'estate': estate(inv, by), 'endpoints': endpoints(nodes), 'exposed': ex[:400], 'exposed_total': len(ex), 'foundry': F, 'observability': O['rows'],
            'diagram': diagram(nodes, ex, net, O, ev), 'findings': foundry_findings(F, None) + O['findings'],
            'node_counts': {'total': len(nodes), 'public': sum(1 for n in nodes if n['state'] == 'Public'), 'restricted': sum(1 for n in nodes if n['state'] == 'Restricted'),
                            'private': sum(1 for n in nodes if n['state'] == 'Private'), 'internal': sum(1 for n in nodes if n['state'] == 'Internal'), 'private_endpoints': len(by.get('microsoft.network/privateendpoints', []))}}
