"""Deep-dive analysis for the Well-Architected assessment. Pure functions over the read-only inventory and evidence.

network_flows(inv)       how workloads reach data services: VNet to VNet, UDR / firewall, private endpoint, DNS, Internet egress
idle_analysis(inv, ev)   resources unused or stopped for 30 / 60 / 90+ days, with the action (delete, shut down) and the saving
analytics(res, ev)       chart-ready numbers for management: savings split, spend split, risk heat map, top savings
"""
import datetime as dt
import ipaddress
import json
import re

SUBNET_RE = re.compile(r'(/subscriptions/[^"\\]+?/virtualnetworks/[^/"\\]+)/subnets/([^/"\\]+)', re.I)
SPECIAL_SUBNETS = {'gatewaysubnet', 'azurefirewallsubnet', 'azurefirewallmanagementsubnet', 'azurebastionsubnet', 'routeserversubnet'}
TARGET_TYPES = [('microsoft.sql/servers', 'SQL server', ('privatelink.database.windows.net',)),
                ('microsoft.sql/managedinstances', 'SQL managed instance', ('privatelink.database.windows.net',)),
                ('microsoft.storage/storageaccounts', 'Storage account', ('privatelink.blob.core.windows.net', 'privatelink.file.core.windows.net', 'privatelink.dfs.core.windows.net')),
                ('microsoft.keyvault/vaults', 'Key Vault', ('privatelink.vaultcore.azure.net',)),
                ('microsoft.documentdb/databaseaccounts', 'Cosmos DB', ('privatelink.documents.azure.com', 'privatelink.mongo.cosmos.azure.com')),
                ('microsoft.cache/redis', 'Redis cache', ('privatelink.redis.cache.windows.net',)),
                ('microsoft.dbforpostgresql/flexibleservers', 'PostgreSQL', ('privatelink.postgres.database.azure.com',)),
                ('microsoft.dbformysql/flexibleservers', 'MySQL', ('privatelink.mysql.database.azure.com',)),
                ('microsoft.servicebus/namespaces', 'Service Bus', ('privatelink.servicebus.windows.net',)),
                ('microsoft.eventhub/namespaces', 'Event Hubs', ('privatelink.servicebus.windows.net',)),
                ('microsoft.containerregistry/registries', 'Container registry', ('privatelink.azurecr.io',)),
                ('microsoft.appconfiguration/configurationstores', 'App Configuration', ('privatelink.azconfig.io',)),
                ('microsoft.search/searchservices', 'AI Search', ('privatelink.search.windows.net',)),
                ('microsoft.cognitiveservices/accounts', 'AI Foundry / AI services', ('privatelink.cognitiveservices.azure.com', 'privatelink.openai.azure.com', 'privatelink.services.ai.azure.com')),
                ('microsoft.machinelearningservices/workspaces', 'Foundry hub / ML workspace', ('privatelink.api.azureml.ms', 'privatelink.notebooks.azure.net')),
                ('microsoft.datafactory/factories', 'Data Factory', ('privatelink.datafactory.azure.net',)),
                ('microsoft.apimanagement/service', 'API Management', ('privatelink.azure-api.net',))]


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


def _by_type(inv):
    by = {}
    for r in inv:
        by.setdefault(_l(r.get('type')), []).append(r)
    return by


def _net(x):
    try:
        return ipaddress.ip_network(str(x).strip(), strict=False)
    except ValueError:
        return None


def _covers(route_prefix, space):
    a, b = _net(route_prefix), _net(space)
    return bool(a and b and a.version == b.version and (a == b or a.supernet_of(b)))


def _tail(rid):
    return str(rid or '').rstrip('/').split('/')[-1]


# ----------------------------------------------------------------------------- network model
def _model(inv):
    by = _by_type(inv)
    vnets = {}
    for v in by.get('microsoft.network/virtualnetworks', []):
        p = v.get('properties') or {}
        subs = {}
        for s in p.get('subnets') or []:
            sp = s.get('properties') or {}
            subs[_l(s.get('name'))] = {'name': s.get('name'), 'prefix': sp.get('addressPrefix') or ','.join(sp.get('addressPrefixes') or []),
                                       'nsg': _l(g(sp, 'networkSecurityGroup.id')), 'rt': _l(g(sp, 'routeTable.id')), 'nat': _l(g(sp, 'natGateway.id')),
                                       'svc': [x.get('service') for x in sp.get('serviceEndpoints') or []],
                                       'deleg': [g(x, 'properties.serviceName') for x in sp.get('delegations') or []],
                                       'private_subnet': sp.get('defaultOutboundAccess') is False}
        vnets[_l(v['id'])] = {'id': _l(v['id']), 'name': v.get('name'), 'location': v.get('location') or '', 'sub': v.get('subscriptionId') or '',
                              'space': g(p, 'addressSpace.addressPrefixes', []) or [], 'subnets': subs, 'dns_custom': g(p, 'dhcpOptions.dnsServers', []) or [],
                              'peers': [{'to': _l(g(x, 'properties.remoteVirtualNetwork.id')), 'state': g(x, 'properties.peeringState') or '',
                                         'fwd': bool(g(x, 'properties.allowForwardedTraffic')), 'gwt': bool(g(x, 'properties.allowGatewayTransit')),
                                         'usegw': bool(g(x, 'properties.useRemoteGateways'))} for x in p.get('virtualNetworkPeerings') or []]}
    rts = {}
    for r in by.get('microsoft.network/routetables', []):
        p = r.get('properties') or {}
        rts[_l(r['id'])] = {'name': r.get('name'), 'bgp_off': bool(p.get('disableBgpRoutePropagation')),
                            'routes': [{'name': x.get('name'), 'prefix': g(x, 'properties.addressPrefix') or '', 'hop': g(x, 'properties.nextHopType') or '',
                                        'ip': g(x, 'properties.nextHopIpAddress') or ''} for x in p.get('routes') or []]}
    nsgs = {}
    for n in by.get('microsoft.network/networksecuritygroups', []):
        rules = [x.get('properties') or {} for x in g(n, 'properties.securityRules', []) or []]
        deny_out = any(_l(x.get('direction')) == 'outbound' and _l(x.get('access')) == 'deny' and _l(x.get('destinationAddressPrefix')) in ('internet', '*', '0.0.0.0/0') for x in rules)
        nsgs[_l(n['id'])] = {'name': n.get('name'), 'deny_internet_out': deny_out, 'rules': len(rules)}
    fws = []
    for f in by.get('microsoft.network/azurefirewalls', []):
        txt = json.dumps(f.get('properties') or {})
        ips = [g(ic, 'properties.privateIPAddress') for ic in g(f, 'properties.ipConfigurations', []) or []]
        hub_ip = g(f, 'properties.hubIPAddresses.privateIPAddress')
        m = SUBNET_RE.search(txt)
        fws.append({'name': f.get('name'), 'ips': [i for i in ips + [hub_ip] if i], 'vnet': _l(m.group(1)) if m else '', 'tier': g(f, 'properties.sku.tier') or g(f, 'sku.tier') or ''})
    links = {}
    for lk in by.get('microsoft.network/privatednszones/virtualnetworklinks', []):
        zone = _l(lk['id']).split('/privatednszones/')[-1].split('/')[0]
        links.setdefault(zone, set()).add(_l(g(lk, 'properties.virtualNetwork.id')))
    zones = {_l(z.get('name')) for z in by.get('microsoft.network/privatednszones', [])}
    nics = {_l(n['id']): n for n in by.get('microsoft.network/networkinterfaces', [])}
    return {'by': by, 'vnets': vnets, 'rts': rts, 'nsgs': nsgs, 'fws': fws, 'links': links, 'zones': zones, 'nics': nics,
            'nats': {_l(n['id']): n.get('name') for n in by.get('microsoft.network/natgateways', [])}}


def _egress(M, vid, sname):
    """What happens to Internet-bound traffic leaving this subnet."""
    vn = M['vnets'].get(vid)
    sn = (vn or {}).get('subnets', {}).get(_l(sname))
    if not sn:
        return {'kind': 'unknown', 'label': 'Subnet not found in the inventory', 'inspected': False, 'rt': '', 'risk': 'Medium'}
    rt = M['rts'].get(sn['rt'])
    if sn['rt'] and rt:
        d = [r for r in rt['routes'] if r['prefix'] == '0.0.0.0/0']
        if d:
            r = d[0]
            if r['hop'] == 'VirtualAppliance':
                fw = next((f for f in M['fws'] if r['ip'] in f['ips']), None)
                if fw:
                    return {'kind': 'firewall', 'label': f"Azure Firewall {fw['name']} ({r['ip']}) through route table {rt['name']}", 'inspected': True, 'rt': rt['name'], 'risk': 'Low'}
                return {'kind': 'nva', 'label': f"network appliance {r['ip']} through route table {rt['name']}", 'inspected': True, 'rt': rt['name'], 'risk': 'Low'}
            if r['hop'] == 'Internet':
                return {'kind': 'internet', 'label': f"Internet directly: route table {rt['name']} sends 0.0.0.0/0 to Internet, so no firewall inspects it", 'inspected': False, 'rt': rt['name'], 'risk': 'High'}
            if r['hop'] == 'VirtualNetworkGateway':
                return {'kind': 'gateway', 'label': f"on-premises gateway (forced tunnelling) through route table {rt['name']}", 'inspected': True, 'rt': rt['name'], 'risk': 'Low'}
            if r['hop'] == 'None':
                return {'kind': 'none', 'label': f"blocked: route table {rt['name']} drops 0.0.0.0/0", 'inspected': True, 'rt': rt['name'], 'risk': 'Low'}
        if sn['nat']:
            return {'kind': 'nat', 'label': f"NAT gateway {M['nats'].get(sn['nat'], '')} (route table {rt['name']} has no default route)", 'inspected': False, 'rt': rt['name'], 'risk': 'Medium'}
        return {'kind': 'default', 'label': f"Internet directly: route table {rt['name']} has no 0.0.0.0/0 route", 'inspected': False, 'rt': rt['name'], 'risk': 'High'}
    if sn['nat']:
        return {'kind': 'nat', 'label': f"NAT gateway {M['nats'].get(sn['nat'], '')} with a fixed outbound IP, no firewall inspection", 'inspected': False, 'rt': '', 'risk': 'Medium'}
    if sn['private_subnet']:
        return {'kind': 'none', 'label': 'no default outbound access (private subnet)', 'inspected': True, 'rt': '', 'risk': 'Low'}
    return {'kind': 'default', 'label': 'Internet directly through Azure default outbound access (no route table, no firewall, shared outbound IP)', 'inspected': False, 'rt': '', 'risk': 'High'}


def _locations(M):
    by, vnets = M['by'], M['vnets']
    locs = {}

    def put(key, kind, vid, sname, name, rg, extra=None):
        L = locs.setdefault(key, {'key': key, 'kind': kind, 'vnet': vid, 'subnet': sname, 'members': [], 'rgs': set(), 'route_all': None, 'ips': ''})
        L['members'].append(name)
        L['rgs'].add(_l(rg))
        if extra:
            L.update({k: v for k, v in extra.items() if v not in (None, '')})
    for w in by.get('microsoft.web/sites', []):
        sid = g(w, 'properties.virtualNetworkSubnetId')
        ra = g(w, 'properties.vnetRouteAllEnabled')
        if ra is None:
            ra = g(w, 'properties.siteConfig.vnetRouteAllEnabled')
        m = SUBNET_RE.search(str(sid or ''))
        fn = 'Function app' if 'functionapp' in _l(w.get('kind')) else 'App Service'
        if m and _l(m.group(1)) in vnets:
            put(('app', _l(m.group(1)), _l(m.group(2))), fn + ' (VNet integrated)', _l(m.group(1)), m.group(2), w.get('name'), w.get('resourceGroup'), {'route_all': ra})
        else:
            put(('app-open',), fn + ' (no VNet integration)', None, None, w.get('name'), w.get('resourceGroup'), {'ips': g(w, 'properties.outboundIpAddresses') or ''})
    for v in by.get('microsoft.compute/virtualmachines', []):
        for ni in g(v, 'properties.networkProfile.networkInterfaces', []) or []:
            n = M['nics'].get(_l(ni.get('id')))
            m = SUBNET_RE.search(json.dumps((n or {}).get('properties') or {})) if n else None
            if m and _l(m.group(1)) in vnets:
                put(('vm', _l(m.group(1)), _l(m.group(2))), 'Virtual machine', _l(m.group(1)), m.group(2), v.get('name'), v.get('resourceGroup'))
                break
    for k in by.get('microsoft.containerservice/managedclusters', []):
        for pool in g(k, 'properties.agentPoolProfiles', []) or []:
            m = SUBNET_RE.search(str(pool.get('vnetSubnetID') or ''))
            if m and _l(m.group(1)) in vnets:
                put(('aks', _l(m.group(1)), _l(m.group(2))), 'AKS nodes', _l(m.group(1)), m.group(2), k.get('name'), k.get('resourceGroup'))
                break
    for v in by.get('microsoft.compute/virtualmachinescalesets', []):
        m = SUBNET_RE.search(json.dumps(g(v, 'properties.virtualMachineProfile.networkProfile', {}) or {}))
        if m and _l(m.group(1)) in vnets:
            put(('vmss', _l(m.group(1)), _l(m.group(2))), 'VM scale set', _l(m.group(1)), m.group(2), v.get('name'), v.get('resourceGroup'))
    for e in by.get('microsoft.app/managedenvironments', []):
        m = SUBNET_RE.search(str(g(e, 'properties.vnetConfiguration.infrastructureSubnetId') or ''))
        if m and _l(m.group(1)) in vnets:
            put(('aca', _l(m.group(1)), _l(m.group(2))), 'Container Apps environment', _l(m.group(1)), m.group(2), e.get('name'), e.get('resourceGroup'))
    for a_ in by.get('microsoft.apimanagement/service', []):
        m = SUBNET_RE.search(str(g(a_, 'properties.virtualNetworkConfiguration.subnetResourceId') or ''))
        if m and _l(m.group(1)) in vnets:
            put(('apim', _l(m.group(1)), _l(m.group(2))), 'API Management gateway', _l(m.group(1)), m.group(2), a_.get('name'), a_.get('resourceGroup'))
    for f in by.get('microsoft.cognitiveservices/accounts', []):
        for ni in g(f, 'properties.networkInjections', []) or []:
            m = SUBNET_RE.search(str(ni.get('subnetArmId') or ''))
            if m and _l(m.group(1)) in vnets:
                put(('foundry', _l(m.group(1)), _l(m.group(2))), 'Foundry agent runtime (VNet injected)', _l(m.group(1)), m.group(2), f.get('name'), f.get('resourceGroup'))
    for pe in by.get('microsoft.network/privateendpoints', []):
        pass
    return list(locs.values())


def _targets(M):
    by = M['by']
    pes = by.get('microsoft.network/privateendpoints', [])
    out = []
    for t, label, zone in TARGET_TYPES:
        if len(out) >= 2500:
            break
        for r in by.get(t, []):
            p = r.get('properties') or {}
            rid = _l(r['id'])
            my_pes = []
            for pe in pes:
                conns = (g(pe, 'properties.privateLinkServiceConnections', []) or []) + (g(pe, 'properties.manualPrivateLinkServiceConnections', []) or [])
                if any(_l(g(c, 'properties.privateLinkServiceId')) == rid for c in conns):
                    m = SUBNET_RE.search(json.dumps(pe.get('properties') or {}))
                    my_pes.append({'name': pe.get('name'), 'vnet': _l(m.group(1)) if m else '', 'subnet': m.group(2) if m else ''})
            pna = _l(p.get('publicNetworkAccess')) or _l(g(p, 'network.publicNetworkAccess')) or 'enabled'
            if t == 'microsoft.sql/managedinstances':
                pna = 'enabled' if p.get('publicDataEndpointEnabled') else 'disabled'
            if t in ('microsoft.dbforpostgresql/flexibleservers', 'microsoft.dbformysql/flexibleservers') and g(p, 'network.delegatedSubnetResourceId'):
                pna = 'disabled'
            if t == 'microsoft.documentdb/databaseaccounts' and not p.get('publicNetworkAccess'):
                pna = 'enabled'
            open_all, ips, subnets, azure = False, [], set(), False
            if t == 'microsoft.sql/servers':
                for f in by.get('microsoft.sql/servers/firewallrules', []):
                    if _l(f['id']).split('/firewallrules/')[0] != rid:
                        continue
                    a_, b_ = g(f, 'properties.startIpAddress'), g(f, 'properties.endIpAddress')
                    if a_ == '0.0.0.0' and b_ == '0.0.0.0':
                        azure = True
                    elif a_ == '0.0.0.0' and b_ == '255.255.255.255':
                        open_all = True
                    else:
                        ips.append(f'{a_}-{b_}')
                for v in by.get('microsoft.sql/servers/virtualnetworkrules', []):
                    if _l(v['id']).split('/virtualnetworkrules/')[0] == rid:
                        subnets.add(_l(g(v, 'properties.virtualNetworkSubnetId')))
            else:
                acl = p.get('networkAcls') or p.get('networkRuleSet') or {}
                dflt = _l(acl.get('defaultAction'))
                if t == 'microsoft.documentdb/databaseaccounts':
                    dflt = 'deny' if (p.get('isVirtualNetworkFilterEnabled') or p.get('ipRules')) else 'allow'
                    ips = [x.get('ipAddressOrRange') for x in p.get('ipRules') or []]
                    subnets = {_l(x.get('id')) for x in p.get('virtualNetworkRules') or []}
                else:
                    ips = [x.get('value') or x.get('ipMask') for x in acl.get('ipRules') or []]
                    subnets = {_l(x.get('id')) for x in acl.get('virtualNetworkRules') or []}
                open_all = (dflt or 'allow') == 'allow' and not ips
                if (dflt or 'allow') == 'allow' and ips:
                    open_all = True
                azure = 'azureservices' in _l(acl.get('bypass'))
            out.append({'id': rid, 'name': r.get('name'), 'type': label, 'rg': r.get('resourceGroup') or '', 'zones': zone, 'pes': my_pes, 'public': pna != 'disabled',
                        'open_all': open_all, 'ips': ips, 'subnets': subnets, 'azure_services': azure, 'rt': t})
    return out


def _private_reach(M, L, T):
    """Can this location reach a private endpoint of the target, and how?"""
    vnets = M['vnets']
    best = None
    vc = L['vnet']
    if not vc:
        return None
    sn = vnets[vc]['subnets'].get(_l(L['subnet'])) or {}
    rt = M['rts'].get(sn.get('rt') or '')
    for pe in T['pes']:
        vp = pe['vnet']
        if vp not in vnets:
            continue
        pe_space = vnets[vp]['space']
        # the route table can force this traffic through a firewall
        forced = None
        if rt:
            for r in rt['routes']:
                if r['hop'] == 'VirtualAppliance' and (r['prefix'] == '0.0.0.0/0' or any(_covers(r['prefix'], s) for s in pe_space)):
                    fw = next((f for f in M['fws'] if r['ip'] in f['ips']), None)
                    forced = (fw['name'] if fw else 'network appliance ' + r['ip'], rt['name'], r['prefix'])
                    break
        dns_ok = any(vc in M['links'].get(z, set()) for z in T['zones']) or bool(vnets[vc].get('dns_custom'))
        if vc == vp:
            cand = {'reach': 'same', 'via': 'same virtual network', 'peer': None}
        else:
            direct = next((p for p in vnets[vc]['peers'] if p['to'] == vp), None) or next((p for p in vnets[vp]['peers'] if p['to'] == vc), None)
            if direct and direct['state'] == 'Connected':
                cand = {'reach': 'peering', 'via': f"VNet peering {vnets[vc]['name']} to {vnets[vp]['name']}", 'peer': direct}
            else:
                hub = next((h for h in vnets if h not in (vc, vp) and any(p['to'] == h and p['state'] == 'Connected' for p in vnets[vc]['peers'] + vnets[vp]['peers'])
                            and any(p['to'] == vc for p in vnets[h]['peers']) and any(p['to'] == vp for p in vnets[h]['peers'])), None)
                if hub and forced:
                    cand = {'reach': 'hub', 'via': f"hub {vnets[hub]['name']} (transit, routed by {forced[1]})", 'peer': None}
                elif hub:
                    cand = {'reach': 'blocked', 'via': f"both networks peer to hub {vnets[hub]['name']}, but peering is not transitive and no route sends traffic through a firewall", 'peer': None}
                else:
                    cand = {'reach': 'none', 'via': f"no peering, hub or gateway connects {vnets[vc]['name']} to {vnets[vp]['name']}", 'peer': None}
        cand.update({'pe': pe, 'dns': dns_ok, 'forced': forced})
        rank = {'same': 0, 'peering': 1, 'hub': 2, 'blocked': 3, 'none': 4}[cand['reach']]
        if best is None or rank < best[0]:
            best = (rank, cand)
    return best[1] if best else None


def network_flows(inv):
    M = _model(inv)
    vnets = M['vnets']
    if not vnets:
        return {'flows': [], 'vnet_matrix': [], 'egress': [], 'route_tables': [], 'stats': {}, 'issues': [], 'has_data': False}
    locs, targets = _locations(M), _targets(M)
    flows, issues = [], []
    classes, issue_acc = {}, {}
    big = len(locs) * len(targets) > 40000

    def add_issue(sev, title, item, detail, fix):
        a_ = issue_acc.setdefault(title, {'sev': sev, 'title': title, 'items': [], 'detail': detail, 'fix': fix})
        if item not in a_['items']:
            a_['items'].append(item)
    for L in locs[:400]:
        for T in targets[:2500]:
            if big and not (L['rgs'] & {_l(T['rg'])}):
                continue
            ctx = {'client': f"{L['kind']}: {', '.join(L['members'][:4])}{' +%d more' % (len(L['members']) - 4) if len(L['members']) > 4 else ''}",
                   'target': f"{T['type']} {T['name']}", 'likely': bool(L['rgs'] & {_l(T['rg'])}) and bool(T['rg'])}
            hops = [{'k': 'client', 't': ctx['client']}]
            vn = vnets.get(L['vnet']) if L['vnet'] else None
            sn = vn['subnets'].get(_l(L['subnet'])) if vn else None
            eg = None
            if vn and sn:
                nsg = M['nsgs'].get(sn['nsg'])
                hops.append({'k': 'subnet', 't': f"{vn['name']} / {sn['name']}", 's': f"{sn['prefix']} in {', '.join(vn['space'][:1])}"})
                hops.append({'k': 'nsg' if nsg else 'warn', 't': f"NSG {nsg['name']}" if nsg else 'No NSG on subnet', 's': ('blocks outbound Internet' if nsg and nsg['deny_internet_out'] else '')})
                eg = _egress(M, L['vnet'], L['subnet'])
            private = _private_reach(M, L, T)
            path, risk, why, verdict = '', 'Medium', '', ''
            routed_all = L.get('route_all')
            if private and private['reach'] in ('same', 'peering', 'hub') and private['dns']:
                path = {'same': 'Private endpoint in the same VNet', 'peering': 'Private endpoint over VNet peering', 'hub': 'Private endpoint through the hub firewall'}[private['reach']]
                f = private['forced']
                if f:
                    hops.append({'k': 'udr', 't': f"UDR {f[1]}: {f[2]} to {f[0]}", 's': 'traffic is inspected'})
                    hops.append({'k': 'firewall', 't': f[0], 's': 'inspects the flow'})
                if private['peer'] is not None or private['reach'] == 'hub':
                    hops.append({'k': 'peering', 't': private['via'], 's': 'Microsoft backbone, not the Internet'})
                hops.append({'k': 'pe', 't': f"Private endpoint {private['pe']['name']}", 's': f"{vnets[private['pe']['vnet']]['name']} / {private['pe']['subnet']}"})
                hops.append({'k': 'target', 't': T['name'], 's': T['type']})
                risk = 'Low' if (f or private['reach'] == 'same') else 'Low'
                verdict = 'Private' + (' and inspected' if f else ', not inspected')
                why = (f"Traffic stays on the Azure backbone through {private['via']}" + (f", is steered by route table {f[1]} to {f[0]}" if f else ", no route table sends it through a firewall, so it is filtered by NSGs only")
                       + f". The private DNS zone {T['zones'][0]} is linked to {vn['name']}, so the name resolves to the private address.")
                if T['public']:
                    risk = 'Medium'
                    verdict += ', but the public endpoint is still open'
                    why += f" However {T['name']} still accepts connections on its public endpoint; disable public network access so only this private path works."
            else:
                if private and private['reach'] in ('same', 'peering', 'hub') and not private['dns']:
                    add_issue('High', 'Private endpoint exists but the client network does not resolve it', f"{ctx['client']} to {ctx['target']}",
                              'The private DNS zone is not linked to the client virtual network, so the name resolves to the public address and traffic leaves over the Internet path.',
                              'Link the privatelink DNS zone to the client virtual network (or use a DNS forwarder in the hub).')
                    why = f"A private endpoint exists and is reachable, but the DNS zone {T['zones'][0]} is not linked to {vn['name']}: the name resolves to the PUBLIC address, so traffic goes out over the Internet path. "
                elif private and private['reach'] in ('blocked', 'none'):
                    why = f"A private endpoint exists but cannot be reached: {private['via']}. "
                if not T['public']:
                    path, risk, verdict = 'No working path', 'High', 'Blocked'
                    why += f"{T['name']} has public network access disabled and there is no working private path, so this client cannot connect."
                    hops.append({'k': 'blocked', 't': 'No route to the private endpoint', 's': ''})
                    hops.append({'k': 'target', 't': T['name'], 's': T['type']})
                else:
                    allowed = ''
                    if sn and (L['vnet'] + '/subnets/' + _l(L['subnet'])) in T['subnets']:
                        allowed = 'service endpoint'
                    if L['kind'].endswith('(no VNet integration)'):
                        path = 'Public endpoint from App Service shared outbound IPs'
                        hops.append({'k': 'internet', 't': 'App Service platform outbound IPs', 's': 'shared, outside your VNet, no UDR or firewall applies'})
                        risk, verdict = 'High' if (T['open_all'] or T['azure_services']) else 'Medium', 'Public Internet path, not inspected'
                        why += "The app is not integrated with a virtual network, so it connects to the data service over the public endpoint from Microsoft shared outbound addresses; none of your NSGs, route tables or firewall can see or control this traffic."
                    elif allowed == 'service endpoint':
                        path, risk, verdict = 'Service endpoint', 'Medium', 'Backbone via service endpoint, public endpoint remains'
                        hops.append({'k': 'svc', 't': 'Service endpoint on the subnet', 's': 'Microsoft backbone, source subnet identity'})
                        why += f"The subnet has a service endpoint and {T['name']} has a VNet rule for it, so traffic stays on the Microsoft backbone but still lands on the public endpoint."
                    else:
                        if eg and L['kind'].startswith('App Service (VNet integrated)') and routed_all is False:
                            path, risk, verdict = 'Public endpoint, bypasses the VNet', 'High' if (T['open_all'] or T['azure_services']) else 'Medium', 'Public Internet path, not inspected'
                            hops.append({'k': 'internet', 't': 'App Service platform outbound IPs', 's': 'Route All is off: public destinations skip the VNet and its route table'})
                            why += f"The app is VNet integrated but Route All is off, so only private-range traffic enters {vn['name']}; calls to {T['name']}'s public address leave directly from the platform and bypass the route table and firewall."
                        elif eg:
                            hops.append({'k': 'udr' if eg['rt'] else 'warn', 't': (f"UDR {eg['rt']}" if eg['rt'] else 'No UDR (system routes)'), 's': eg['label']})
                            if eg['kind'] in ('firewall', 'nva'):
                                hops.append({'k': 'firewall', 't': 'Firewall / appliance', 's': 'inspects and logs the flow'})
                                path, risk, verdict = 'Public endpoint through the firewall', 'Medium', 'Public path, inspected'
                            elif eg['kind'] == 'nat':
                                hops.append({'k': 'nat', 't': 'NAT gateway', 's': 'fixed public IP'})
                                path, risk, verdict = 'Public endpoint through NAT gateway', 'Medium', 'Public path, not inspected'
                            elif eg['kind'] in ('none',):
                                path, risk, verdict = 'No outbound path', 'High', 'Blocked'
                            else:
                                hops.append({'k': 'internet', 't': 'Internet', 's': 'direct, no inspection'})
                                path, risk, verdict = 'Public endpoint directly over the Internet', 'High' if (T['open_all'] or T['azure_services']) else 'Medium', 'Public Internet path, not inspected'
                            why += f"Outbound traffic leaves via {eg['label']}, then reaches the public endpoint of {T['name']}."
                        else:
                            path, risk, verdict = 'Public endpoint', 'Medium', 'Public path'
                    hops.append({'k': 'public', 't': f"Public endpoint of {T['name']}", 's': ('open to all networks' if T['open_all'] else ('allows Azure services (any Azure customer)' if T['azure_services'] else ('IP allow-list: ' + ', '.join(T['ips'][:3]) if T['ips'] else 'firewall rules not read')))})
                    hops.append({'k': 'target', 't': T['name'], 's': T['type']})
                    if T['open_all']:
                        why += ' The data service accepts connections from any network.'
                    elif T['azure_services']:
                        why += " The data service allows 'Azure services', which includes resources owned by other Azure customers."
            fl = ({'client': ctx['client'], 'client_kind': L['kind'], 'vnet': (vn or {}).get('name') or 'none', 'subnet': (sn or {}).get('name') or '', 'target': ctx['target'],
                          'path': path, 'verdict': verdict, 'risk': risk, 'explain': why.strip(), 'hops': hops, 'likely': ctx['likely']})
            ck = (L['kind'], T['type'])
            cs = classes.setdefault(ck, {'client': L['kind'], 'target': T['type'], 'private': 0, 'public': 0, 'endpoint': 0, 'blocked': 0, 'pairs': 0, 'high': 0, 'examples': []})
            cs['pairs'] += 1
            vd = fl['verdict']
            if vd.startswith('Private'):
                cs['private'] += 1
            elif vd == 'Blocked':
                cs['blocked'] += 1
            elif fl['path'].startswith('Service'):
                cs['endpoint'] += 1
            else:
                cs['public'] += 1
            cs['high'] += 1 if fl['risk'] == 'High' else 0
            if (fl['likely'] or fl['risk'] == 'High') and len(flows) < 80:
                flows.append(fl)
            if len(cs['examples']) < 3 and fl['risk'] != 'Low':
                cs['examples'].append(f"{fl['client'][:40]} to {fl['target']}")
    order = {'High': 0, 'Medium': 1, 'Low': 2}
    flows.sort(key=lambda f: (not f['likely'], order.get(f['risk'], 3)))
    # VNet to VNet matrix
    names = sorted(vnets.values(), key=lambda v: v['name'] or '')[:10]
    matrix = []
    for a in names:
        row = {'vnet': a['name'], 'cells': []}
        for b in names:
            if a is b:
                row['cells'].append({'to': b['name'], 'rel': 'self', 'text': 'this network'})
                continue
            direct = next((p for p in a['peers'] if p['to'] == b['id']), None) or next((p for p in b['peers'] if p['to'] == a['id']), None)
            if direct:
                row['cells'].append({'to': b['name'], 'rel': 'peering' if direct['state'] == 'Connected' else 'broken',
                                     'text': f"Peering {direct['state']}" + ('' if direct['fwd'] else ', forwarded traffic blocked')})
                continue
            hub = next((h for h in vnets.values() if h is not a and h is not b and any(p['to'] == h['id'] for p in a['peers']) and any(p['to'] == h['id'] for p in b['peers'])), None)
            overlap = any(_net(x) and _net(y) and _net(x).overlaps(_net(y)) for x in a['space'] for y in b['space'])
            if hub:
                row['cells'].append({'to': b['name'], 'rel': 'hub', 'text': f"Via hub {hub['name']} (needs firewall + UDR)"})
            else:
                row['cells'].append({'to': b['name'], 'rel': 'none', 'text': 'Not connected' + (' (address overlap)' if overlap else '')})
        matrix.append(row)
    # egress per workload subnet
    used = {(L['vnet'], _l(L['subnet'])): L for L in locs if L['vnet']}
    egress = []
    for v in sorted(vnets.values(), key=lambda v: v['name'] or ''):
        for sk, s in v['subnets'].items():
            if sk in SPECIAL_SUBNETS:
                continue
            e = _egress(M, v['id'], s['name'])
            nsg = M['nsgs'].get(s['nsg'])
            egress.append({'vnet': v['name'], 'subnet': s['name'], 'prefix': s['prefix'], 'nsg': nsg['name'] if nsg else 'None', 'route_table': e['rt'] or 'None', 'egress': e['label'], 'kind': e['kind'],
                           'inspected': e['inspected'], 'risk': e['risk'], 'hosts': ', '.join(used[(v['id'], sk)]['members'][:4]) if (v['id'], sk) in used else '', 'service_endpoints': ', '.join(s['svc'])})
    rts = [{'name': r['name'], 'routes': [f"{x['prefix']} to {x['hop']}{(' ' + x['ip']) if x['ip'] else ''}" for x in r['routes']],
            'subnets': [f"{v['name']}/{s['name']}" for v in vnets.values() for s in v['subnets'].values() if s['rt'] == rid], 'bgp_off': r['bgp_off']} for rid, r in M['rts'].items()]
    no_ins = [e for e in egress if e['hosts'] and not e['inspected']]
    stats = {'vnets': len(vnets), 'subnets': len(egress), 'route_tables': len(rts), 'firewalls': len(M['fws']), 'private_endpoints': len(M['by'].get('microsoft.network/privateendpoints', [])),
             'flows': sum(c_['pairs'] for c_ in classes.values()), 'private_flows': sum(c_['private'] for c_ in classes.values()), 'public_flows': sum(c_['public'] + c_['endpoint'] for c_ in classes.values()),
             'blocked_flows': sum(c_['blocked'] for c_ in classes.values()), 'detailed_flows': len(flows), 'subnets_without_inspection': len(no_ins), 'targets': len(targets), 'locations': len(locs)}
    if no_ins:
        issues.append({'sev': 'High' if any(e['risk'] == 'High' for e in no_ins) else 'Medium', 'title': 'Workload subnets send Internet traffic straight out (no firewall, no route table)',
                       'item': ', '.join(f"{e['vnet']}/{e['subnet']}" for e in no_ins[:6]), 'detail': 'Outbound traffic from these subnets is not inspected or logged by a firewall, so data exfiltration and command-and-control traffic cannot be seen or blocked.',
                       'fix': 'Add a route table with 0.0.0.0/0 to the hub Azure Firewall (or an NVA), or at least a NAT gateway and an NSG that restricts outbound.'})
    bad_app = [L for L in locs if L['kind'].startswith(('App Service (VNet', 'Function app (VNet')) and L.get('route_all') is False]
    if bad_app:
        issues.append({'sev': 'Medium', 'title': 'App Service VNet integration with Route All off', 'item': ', '.join(m for L in bad_app for m in L['members'][:3]),
                       'detail': 'Only private-range traffic goes through the VNet. Calls to public addresses (including public SQL or storage endpoints) skip the route table and firewall.',
                       'fix': 'Enable Route All (vnetRouteAllEnabled) so all outbound traffic follows the subnet route table, then use private endpoints for data services.'})
    pe_any = any(t['pes'] for t in targets)
    openapps = [L for L in locs if L['kind'].endswith('(no VNet integration)')]
    if openapps and (pe_any or targets):
        issues.append({'sev': 'Medium', 'title': 'Apps without VNet integration connect to data services over the public Internet', 'item': ', '.join(m for L in openapps for m in L['members'][:6]),
                       'detail': 'These apps cannot use private endpoints. Their traffic leaves from shared Microsoft outbound addresses and relies on the data service firewall alone.',
                       'fix': 'Integrate the apps with a VNet subnet (Premium or Standard plans), enable Route All, and add private endpoints for SQL, storage and Key Vault.'})
    blocked = [f for f in flows if f['verdict'] == 'Blocked' and f['likely']]
    if blocked:
        issues.append({'sev': 'High', 'title': 'Data service has public access disabled and no private path from its likely clients', 'item': '; '.join(f"{f['client']} to {f['target']}" for f in blocked[:4]),
                       'detail': 'Connections will fail until a private path exists.', 'fix': 'Peer the networks or add a private endpoint in a connected VNet and link the private DNS zone.'})
    for a_ in issue_acc.values():
        its = a_['items']
        issues.append({'sev': a_['sev'], 'title': a_['title'] + (f' ({len(its)})' if len(its) > 1 else ''), 'item': '; '.join(its[:5]) + (f' and {len(its) - 5} more' if len(its) > 5 else ''), 'detail': a_['detail'], 'fix': a_['fix']})
    issues.sort(key=lambda i: {'High': 0, 'Medium': 1}.get(i['sev'], 2))
    return {'has_data': True, 'classes': sorted(classes.values(), key=lambda c_: (-c_['high'], -c_['public'])), 'flows': flows, 'vnet_matrix': matrix, 'vnet_names': [v['name'] for v in names], 'egress': egress, 'route_tables': rts, 'stats': stats, 'issues': issues,
            'note': 'Built from configuration (VNets, peerings, route tables, NSGs, private endpoints, DNS links, firewall rules). It shows the path traffic WOULD take; observed traffic needs NSG flow logs or Azure Firewall logs. '
                    'Which app talks to which database is inferred (same resource group is marked as likely); app connection strings are not readable.'}


# ----------------------------------------------------------------------------- idle and unused resources
def _days_since(ts, now):
    try:
        t = dt.datetime.fromisoformat(str(ts).replace('Z', '+00:00'))
        return max(0, (now - t).days)
    except (ValueError, TypeError):
        return None


def idle_analysis(inv, ev, now=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    cost = ev.get('cost', {})
    act = ev.get('activity', {}) or {}
    metrics = ev.get('metrics', {}) or {}
    stopped = ev.get('stopped_since', {}) or {}
    by = _by_type(inv)
    c = lambda r: round(float(cost.get(_l(r.get('id')), 0.0)), 2)
    rows = []

    def add(r, state, idle_days, evidence, action, saving, conf='High', note=''):
        rows.append({'name': r.get('name'), 'type': str(r.get('type', '')).split('/')[-1], 'rg': r.get('resourceGroup') or '', 'sub': str(r.get('subscriptionId', ''))[:8], 'location': r.get('location') or '',
                     'state': state, 'idle_days': idle_days, 'evidence': evidence, 'cost_30d': c(r), 'action': action, 'saving_30d': round(max(0.0, saving), 2), 'confidence': conf, 'id': r.get('id', ''), 'note': note})
    disk_cost_by_vm = {}
    for d in by.get('microsoft.compute/disks', []):
        mb = _l(d.get('managedBy'))
        if mb:
            disk_cost_by_vm[mb] = disk_cost_by_vm.get(mb, 0.0) + c(d)
    # VMs
    for v in by.get('microsoft.compute/virtualmachines', []):
        rid = _l(v['id'])
        power = _l(g(v, 'properties.extended.instanceView.powerState.code', '')).replace('powerstate/', '')
        since = stopped.get(rid)
        days = _days_since(since, now) if since else None
        dcost = disk_cost_by_vm.get(rid, 0.0)
        if power == 'deallocated':
            age = f'{days} days' if days is not None else 'more than 90 days (older than the activity log)'
            d = days if days is not None else 91
            action = 'Delete (snapshot the disks first)' if d >= 60 else ('Delete or keep: review with owner' if d >= 30 else 'Leave for now, recently stopped')
            add(v, 'Deallocated', d, f'Stopped {age} ago. No compute charge, but its disks and IPs still bill.', action, dcost if d >= 30 else 0.0, 'High' if days is not None else 'Medium', f'Attached disks cost {dcost:,.0f} per 30 days.')
        elif power == 'stopped':
            add(v, 'Stopped, not deallocated', days, 'Operating system shut down from inside, so Azure still bills the full compute price.', 'Deallocate now (or delete)', c(v), 'High')
        else:
            m = metrics.get(rid, {}).get('cpu')
            if m and m['avg'] < 3 and (m['max'] or 0) < 10 and (m.get('days') or 0) >= 25:
                add(v, 'Running, near idle', m.get('days'), f"CPU averaged {m['avg']}% and peaked at {m['max']}% over {m.get('days')} days.", 'Shut down or delete after owner check', c(v) * 0.9, 'Medium', 'Memory, disk and network use were not checked for this VM.')
    # disks
    for d in by.get('microsoft.compute/disks', []):
        if _l(g(d, 'properties.diskState')) == 'unattached' and not d.get('managedBy'):
            days = _days_since(g(d, 'properties.lastOwnershipUpdateTime') or g(d, 'properties.timeCreated'), now)
            add(d, 'Unattached disk', days, f"{g(d, 'properties.diskSizeGB', '?')} GB {g(d, 'sku.name', '')}, not attached to any VM" + (f' for {days} days.' if days is not None else '.'), 'Delete (snapshot if unsure)', c(d), 'High' if days is not None and days >= 30 else 'Medium')
    for s in by.get('microsoft.compute/snapshots', []):
        days = _days_since(g(s, 'properties.timeCreated'), now)
        if days is not None and days > 90:
            add(s, 'Old snapshot', days, f"{days} days old, {g(s, 'properties.diskSizeGB', '?')} GB.", 'Delete if covered by Azure Backup', c(s), 'Medium')
    for p in by.get('microsoft.network/publicipaddresses', []):
        if not g(p, 'properties.ipConfiguration') and not g(p, 'properties.natGateway') and not g(p, 'properties.linkedPublicIPAddress'):
            add(p, 'Unassociated public IP', None, 'Reserved public IP not attached to anything.', 'Release', c(p))
    for n in by.get('microsoft.network/networkinterfaces', []):
        if not g(n, 'properties.virtualMachine.id') and not g(n, 'properties.privateEndpoint.id'):
            add(n, 'Orphaned NIC', None, 'Network interface attached to nothing.', 'Delete', c(n))
    for lb in by.get('microsoft.network/loadbalancers', []):
        if not any(g(p, 'properties.backendIPConfigurations') or g(p, 'properties.loadBalancerBackendAddresses') for p in (g(lb, 'properties.backendAddressPools', []) or [])):
            add(lb, 'Empty load balancer', None, 'No backend members.', 'Delete', c(lb))
    for n in by.get('microsoft.network/natgateways', []):
        if not g(n, 'properties.subnets'):
            add(n, 'Unused NAT gateway', None, 'Not attached to any subnet.', 'Delete', c(n))
    # app service
    sites_by_plan = {}
    for s in by.get('microsoft.web/sites', []):
        sites_by_plan.setdefault(_l(g(s, 'properties.serverFarmId')), []).append(s)
    for s in by.get('microsoft.web/sites', []):
        st = _l(g(s, 'properties.state'))
        a = act.get(_l(s['id']), {}).get('req')
        if st == 'stopped':
            sd = _days_since(stopped.get(_l(s['id'])), now)
            add(s, 'App stopped', sd, 'The app is stopped; its App Service plan still bills.', 'Delete the app, or the whole plan if every app on it is stopped', 0.0, 'High')
        elif a and a.get('idle_days') is not None and a['idle_days'] >= 30:
            add(s, 'App idle', a['idle_days'], f"No requests for {a['idle_days']} days.", 'Stop or delete after owner check', 0.0, 'Medium')
    for p in by.get('microsoft.web/serverfarms', []):
        sites = sites_by_plan.get(_l(p['id']), [])
        tier = g(p, 'sku.tier', '')
        if tier in ('Free', 'Shared', 'Dynamic', 'ElasticPremium'):
            continue
        if not sites:
            add(p, 'Empty App Service plan', None, f'{tier} plan with no apps on it.', 'Delete', c(p))
            continue
        quiet = []
        for s in sites:
            a = act.get(_l(s['id']), {}).get('req')
            quiet.append(_l(g(s, 'properties.state')) == 'stopped' or bool(a and a.get('idle_days') is not None and a['idle_days'] >= 30))
        if all(quiet):
            d = min([act.get(_l(s['id']), {}).get('req', {}).get('idle_days') or 30 for s in sites])
            add(p, 'Plan hosts only idle or stopped apps', d, f'All {len(sites)} app(s) on this {tier} plan are stopped or got no requests for 30+ days.', 'Delete the plan (or scale to Free/Basic)', c(p), 'Medium')
    # sql
    dbs = [d for d in by.get('microsoft.sql/servers/databases', []) if _l(d.get('name')) != 'master']
    dbs_by_server = {}
    for d in dbs:
        dbs_by_server.setdefault(_l(d['id']).split('/databases/')[0], []).append(d)
        a = act.get(_l(d['id']), {}).get('conn')
        if _l(g(d, 'properties.status')) == 'paused':
            add(d, 'Paused database', None, 'Serverless database paused; only storage bills.', 'Keep, or export and delete if unused', 0.0, 'Medium')
        elif a and a.get('idle_days') is not None and a['idle_days'] >= 30:
            add(d, 'Database idle', a['idle_days'], f"No successful connections for {a['idle_days']} days.", 'Export a BACPAC, then delete', c(d), 'Medium')
    for s in by.get('microsoft.sql/servers', []):
        if not dbs_by_server.get(_l(s['id'])):
            add(s, 'Empty SQL server', None, 'Logical server with no user databases.', 'Delete', c(s), 'Medium')
    for ep in by.get('microsoft.sql/servers/elasticpools', []):
        if not any(_l(g(d, 'properties.elasticPoolId')) == _l(ep['id']) for d in dbs):
            add(ep, 'Empty elastic pool', None, 'Elastic pool with no databases.', 'Delete', c(ep))
    # activity based idle: storage, gateways, firewalls, gateways, caches, messaging
    LABEL = {'microsoft.storage/storageaccounts': ('Storage account idle', 'tx', 'transactions'), 'microsoft.network/applicationgateways': ('Application Gateway idle', 'req', 'requests'),
             'microsoft.network/azurefirewalls': ('Firewall idle', 'thr', 'traffic'), 'microsoft.network/virtualnetworkgateways': ('VPN gateway idle', 'bytes', 'tunnel traffic'),
             'microsoft.cache/redis': ('Redis idle', 'conn', 'client connections'), 'microsoft.keyvault/vaults': ('Key Vault idle', 'hits', 'API calls'),
             'microsoft.documentdb/databaseaccounts': ('Cosmos DB idle', 'req', 'requests'), 'microsoft.servicebus/namespaces': ('Service Bus idle', 'msg', 'messages'),
             'microsoft.eventhub/namespaces': ('Event Hubs idle', 'msg', 'messages'), 'microsoft.containerregistry/registries': ('Container registry idle', 'pull', 'image pulls'),
             'microsoft.apimanagement/service': ('API Management idle', 'req', 'requests'), 'microsoft.network/loadbalancers': ('Load balancer idle', 'bytes', 'traffic')}
    for t, (state, key, what) in LABEL.items():
        for r in by.get(t, []):
            a = act.get(_l(r['id']), {}).get(key)
            if a and a.get('idle_days') is not None and a['idle_days'] >= 30:
                if any(x['id'] == r.get('id') for x in rows):
                    continue
                add(r, state, a['idle_days'], f"No {what} for {a['idle_days']} days" + (' (the whole metric history).' if a.get('all_zero') else '.'),
                    'Delete after owner check' if c(r) > 0 else 'Review with owner', c(r), 'High' if a['idle_days'] >= 60 else 'Medium')
    # buckets
    def bucket(x):
        d = x['idle_days']
        if d is None:
            return 'Orphaned or unused now'
        return '90+ days' if d >= 90 else ('60 to 89 days' if d >= 60 else ('30 to 59 days' if d >= 30 else 'Under 30 days'))
    for x in rows:
        x['bucket'] = bucket(x)
    rows.sort(key=lambda x: (-x['saving_30d'], -(x['idle_days'] or 0)))
    order = ['Orphaned or unused now', '90+ days', '60 to 89 days', '30 to 59 days', 'Under 30 days']
    buckets = [{'name': b, 'count': sum(1 for x in rows if x['bucket'] == b), 'saving': round(sum(x['saving_30d'] for x in rows if x['bucket'] == b), 2)} for b in order]
    act_sav = {}
    for x in rows:
        k = 'Delete' if x['action'].lower().startswith(('delete', 'release', 'export')) else ('Shut down / deallocate' if x['action'].lower().startswith(('deallocate', 'shut', 'stop')) else 'Review')
        act_sav[k] = round(act_sav.get(k, 0) + x['saving_30d'], 2)
    return {'rows': rows[:500], 'buckets': buckets, 'by_action': act_sav, 'total_saving': round(sum(x['saving_30d'] for x in rows), 2), 'count': len(rows),
            'stopped_vms': sum(1 for x in rows if x['state'] in ('Deallocated', 'Stopped, not deallocated')),
            'metrics_basis': 'Idle days come from Azure Monitor daily metrics (up to 90 days) and the Activity Log (stop time). A resource younger than its history is shown idle for all the days it has existed.'}


# ----------------------------------------------------------------------------- management analytics
CATEGORY_OF_AREA = {'Orphaned resources': 'Delete unused and orphaned', 'Idle resources': 'Delete or shut down idle', 'Right-sizing': 'Right-size', 'Commitments': 'Reservations and savings plans',
                    'Licensing': 'Licence benefit (Hybrid Benefit)', 'Scheduling': 'Auto-shutdown schedules'}


def analytics(res, ev=None):
    f = res.get('findings', [])
    s = res.get('summary', {})
    cur = s.get('currency', 'USD')
    spend = float(s.get('cost_30d') or 0)
    per = {}
    for x in f:
        if x['pillar'] != 'Cost Optimization':
            continue
        cat = 'Azure Advisor (list-price estimate)' if x.get('source') == 'Azure Advisor' else CATEGORY_OF_AREA.get(x['area'], 'Other cost saving')
        for i in x['items']:
            if i.get('saving'):
                k = i.get('id') or i.get('name')
                if k not in per or i['saving'] > per[k][0]:
                    per[k] = (i['saving'], cat)
    cats = {}
    for sv, cat in per.values():
        cats[cat] = cats.get(cat, 0) + sv
    adv = sum(x['saving'] for x in f if x['pillar'] == 'Cost Optimization' and x.get('source') == 'Azure Advisor' and not any(i.get('saving') for i in x['items']))
    if adv:
        cats['Azure Advisor (list-price estimate)'] = cats.get('Azure Advisor (list-price estimate)', 0) + adv
    raw_total = sum(cats.values())
    total = float(s.get('estimated_saving_30d') or raw_total)
    if raw_total > 0 and abs(raw_total - total) > 1:
        k = total / raw_total
        cats = {a: b * k for a, b in cats.items()}
    savings = sorted(((a, round(b, 2)) for a, b in cats.items() if b > 0.5), key=lambda kv: -kv[1])
    svc = list(s.get('cost_by_service') or [])
    top, other = svc[:7], sum(v for _, v in svc[7:])
    if other > 0:
        top.append(('Other services', round(other, 2)))
    if spend and sum(v for _, v in top) < spend * 0.98:
        top.append(('Other / unallocated', round(spend - sum(v for _, v in top), 2)))
    sev = {p: {'High': 0, 'Medium': 0, 'Low': 0} for p in res.get('scores', {})}
    for x in f:
        sev.setdefault(x['pillar'], {'High': 0, 'Medium': 0, 'Low': 0})[x['severity'] if x['severity'] in ('High', 'Medium', 'Low') else 'Low'] += 1
    mods = {}
    for x in f:
        m = mods.setdefault(x.get('module'), {'High': 0, 'Medium': 0, 'Low': 0})
        m[x['severity'] if x['severity'] in m else 'Low'] += 1
    names = {k: v['name'] for k, v in (res.get('modules') or {}).items()}
    heat = [{'module': names.get(k, k), 'High': v['High'], 'Medium': v['Medium'], 'Low': v['Low']} for k, v in mods.items()]
    topsav = [{'title': x['title'], 'saving': x['saving'], 'count': x['count']} for x in sorted((y for y in f if y['pillar'] == 'Cost Optimization' and y['saving']), key=lambda y: -y['saving'])[:8]]
    ide = res.get('idle') or {}
    return {'currency': cur, 'spend': round(spend, 2), 'saving': round(total, 2), 'saving_pct': round(100 * total / spend, 1) if spend else 0, 'after': round(max(0.0, spend - total), 2),
            'saving_by_category': savings, 'spend_by_service': [(a, round(b, 2)) for a, b in top], 'severity_by_pillar': sev, 'heat': heat, 'top_savings': topsav,
            'idle_buckets': ide.get('buckets', []), 'idle_by_action': ide.get('by_action', {}), 'idle_total': ide.get('total_saving', 0),
            'scores': {k: v['score'] for k, v in (res.get('scores') or {}).items()}}
