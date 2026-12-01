"""Network virtual appliances (NVAs) such as Fortinet FortiGate, and how traffic is steered through them.
analyze(inv) reads only the Resource Graph inventory: finds appliances (Fortinet, Palo Alto, Check Point, Cisco, Barracuda, F5, Sophos, pfSense ...), their NICs and load balancers, resolves every
route-table next hop of type VirtualAppliance to the appliance behind it, and shows per subnet where Internet, east-west and on-premises traffic goes.
Azure cannot show what a FortiGate itself allows. parse_fortigate(text) reads an exported FortiOS configuration the customer provides (policies, VIPs, routes, IPsec, interfaces, HA) and merge_config()
joins it to the Azure side. Secrets in the export (passwords, pre-shared keys, private keys, encrypted values) are dropped while parsing and the raw text is never stored."""
import ipaddress
import json
import re

VENDORS = [
    ('fortinet', 'Fortinet FortiGate', ('fortinet', 'fortigate', 'fortios')),
    ('paloalto', 'Palo Alto Networks VM-Series', ('paloaltonetworks', 'vmseries', 'vm-series', 'pan-os')),
    ('checkpoint', 'Check Point CloudGuard', ('checkpoint', 'cloudguard')),
    ('cisco', 'Cisco (FTD / CSR / Meraki)', ('cisco', 'csr1000', 'ftdv', 'meraki')),
    ('barracuda', 'Barracuda CloudGen', ('barracuda', 'cloudgen')),
    ('f5', 'F5 BIG-IP', ('f5-networks', 'f5-big', 'big-ip', 'bigip')),
    ('sophos', 'Sophos XG / UTM', ('sophos',)),
    ('netgate', 'pfSense / Netgate', ('netgate', 'pfsense')),
    ('juniper', 'Juniper vSRX', ('juniper', 'vsrx')),
    ('citrix', 'Citrix ADC', ('citrix', 'netscaler')),
]
STD = ('microsoft.network/networkvirtualappliances', 'microsoft.compute/virtualmachines', 'microsoft.compute/virtualmachinescalesets', 'microsoft.solutions/applications')
SPECIAL = ('gatewaysubnet', 'azurefirewallsubnet', 'azurebastionsubnet', 'azurefirewallmanagementsubnet', 'routeserversubnet')


def _l(x):
    return str(x or '').lower()


def _g(d, path, default=None):
    for k in path.split('.'):
        if not isinstance(d, dict):
            return default
        d = d.get(k)
    return default if d is None else d


def _net(x):
    try:
        return ipaddress.ip_network(str(x).strip(), strict=False)
    except ValueError:
        return None


def _vendor(r):
    p = r.get('properties') or {}
    hay = ' '.join([_l(_g(r, 'plan.publisher')), _l(_g(r, 'plan.product')), _l(_g(r, 'plan.name')), _l(_g(p, 'storageProfile.imageReference.publisher')), _l(_g(p, 'storageProfile.imageReference.offer')),
                    _l(_g(p, 'virtualMachineProfile.storageProfile.imageReference.publisher')), _l(_g(p, 'virtualMachineProfile.storageProfile.imageReference.offer')), _l(_g(p, 'nvaSku.vendor')),
                    _l(_g(p, 'nvaSku.bundledScaleUnit')), _l(r.get('name')) if r.get('type', '').lower() != 'microsoft.compute/virtualmachinescalesets' else _l(r.get('name')),
                    ' '.join(_l(v) for v in (r.get('tags') or {}).values() if isinstance(v, str))])
    for key, label, words in VENDORS:
        if any(w in hay for w in words):
            return key, label
    if re.search(r'(^|[-_])(fgt|fw|ngfw|nva)([-_0-9]|$)', _l(r.get('name'))) and _l(r.get('type')) == 'microsoft.compute/virtualmachines' and r.get('plan'):
        return 'other', 'Network appliance (vendor not identified)'
    return None, None


def _licence(r):
    h = ' '.join([_l(_g(r, 'plan.name')), _l(_g(r, 'plan.product')), _l(_g(r.get('properties') or {}, 'storageProfile.imageReference.sku')), _l(_g(r.get('properties') or {}, 'virtualMachineProfile.storageProfile.imageReference.sku'))])
    if 'payg' in h or 'pay-as' in h:
        return 'pay-as-you-go (licence billed through Azure)'
    if 'byol' in h:
        return 'bring your own licence'
    return 'not visible from the plan name'


def analyze(inv):
    by = {}
    for r in inv:
        by.setdefault(_l(r.get('type')), []).append(r)
    nics = {_l(n['id']): n for n in by.get('microsoft.network/networkinterfaces', [])}
    pips = {_l(x['id']): {'name': x.get('name'), 'ip': _g(x, 'properties.ipAddress') or '', 'sku': _l(_g(x, 'sku.name'))} for x in by.get('microsoft.network/publicipaddresses', [])}
    vnets, subnets_by_id = {}, {}
    for v in by.get('microsoft.network/virtualnetworks', []):
        p = v.get('properties') or {}
        vv = {'id': _l(v['id']), 'name': v.get('name'), 'sub': v.get('subscriptionId') or '', 'space': _g(p, 'addressSpace.addressPrefixes', []) or [], 'subnets': {},
              'peers': [{'to': _l(_g(x, 'properties.remoteVirtualNetwork.id')), 'fwd': bool(_g(x, 'properties.allowForwardedTraffic')), 'gwt': bool(_g(x, 'properties.allowGatewayTransit')), 'usegw': bool(_g(x, 'properties.useRemoteGateways')),
                        'state': _g(x, 'properties.peeringState') or ''} for x in p.get('virtualNetworkPeerings') or []]}
        for s in p.get('subnets') or []:
            sp = s.get('properties') or {}
            sn = {'name': s.get('name'), 'prefix': sp.get('addressPrefix') or ','.join(sp.get('addressPrefixes') or []), 'rt': _l(_g(sp, 'routeTable.id')), 'nsg': _l(_g(sp, 'networkSecurityGroup.id'))}
            vv['subnets'][_l(s.get('name'))] = sn
            subnets_by_id[_l(s.get('id') or v['id'] + '/subnets/' + str(s.get('name')))] = (vv['id'], _l(s.get('name')))
        vnets[vv['id']] = vv
    rts = {}
    for r in by.get('microsoft.network/routetables', []):
        p = r.get('properties') or {}
        rts[_l(r['id'])] = {'name': r.get('name'), 'bgp_off': bool(p.get('disableBgpRoutePropagation')), 'routes': [{'name': x.get('name'), 'prefix': _g(x, 'properties.addressPrefix') or '', 'hop': _g(x, 'properties.nextHopType') or '',
                                                                                                                         'ip': _g(x, 'properties.nextHopIpAddress') or ''} for x in p.get('routes') or []]}
    # ---- appliances
    nvas = []
    for t in STD:
        for r in by.get(t, []):
            key, label = _vendor(r)
            if not key:
                continue
            p = r.get('properties') or {}
            nva = {'id': _l(r['id']), 'name': r.get('name'), 'vendor': key, 'vendor_label': label, 'kind': {'microsoft.compute/virtualmachines': 'VM', 'microsoft.compute/virtualmachinescalesets': 'Scale set',
                                                                                                          'microsoft.network/networkvirtualappliances': 'Azure-managed NVA', 'microsoft.solutions/applications': 'Managed application'}[t],
                   'rg': r.get('resourceGroup'), 'sub': r.get('subscriptionId'), 'location': r.get('location'), 'size': _g(p, 'hardwareProfile.vmSize') or (r.get('sku') or {}).get('name') if isinstance(r.get('sku'), dict) else _g(p, 'hardwareProfile.vmSize') or '',
                   'zones': r.get('zones') or [], 'avset': _l(_g(p, 'availabilitySet.id')), 'image': ' / '.join(x for x in (_g(p, 'storageProfile.imageReference.offer') or _g(p, 'virtualMachineProfile.storageProfile.imageReference.offer'),
                                                                                                                      _g(p, 'storageProfile.imageReference.sku') or _g(p, 'virtualMachineProfile.storageProfile.imageReference.sku'), _g(r, 'plan.name')) if x),
                   'licence': _licence(r), 'nics': [], 'ips': [], 'ip_fwd': None, 'public_ips': [], 'subnets': [], 'lbs': [], 'instances': 1}
            if t == 'microsoft.compute/virtualmachines':
                for ni in _g(p, 'networkProfile.networkInterfaces', []) or []:
                    n = nics.get(_l(ni.get('id')))
                    if not n:
                        continue
                    npn = n.get('properties') or {}
                    cfg = npn.get('ipConfigurations') or []
                    ips = [_g(c, 'properties.privateIPAddress') for c in cfg if _g(c, 'properties.privateIPAddress')]
                    sub = [_l(_g(c, 'properties.subnet.id')) for c in cfg]
                    pp = [pips[x] for x in (_l(_g(c, 'properties.publicIPAddress.id')) for c in cfg) if x in pips]
                    nva['nics'].append({'id': _l(n['id']), 'name': n.get('name'), 'ips': ips, 'ip_fwd': bool(npn.get('enableIPForwarding')), 'accel': bool(npn.get('enableAcceleratedNetworking')), 'subnet': [s.split('/subnets/')[-1] for s in sub],
                                        'subnet_ids': sub, 'nsg': bool(_g(npn, 'networkSecurityGroup.id')), 'public': [x['ip'] or x['name'] for x in pp]})
            elif t == 'microsoft.compute/virtualmachinescalesets':
                nva['instances'] = (r.get('sku') or {}).get('capacity') or 1 if isinstance(r.get('sku'), dict) else 1
                for nc in _g(p, 'virtualMachineProfile.networkProfile.networkInterfaceConfigurations', []) or []:
                    npn = nc.get('properties') or {}
                    nva['nics'].append({'id': '', 'name': nc.get('name'), 'ips': [], 'ip_fwd': bool(npn.get('enableIPForwarding')), 'accel': bool(npn.get('enableAcceleratedNetworking')),
                                        'subnet': [_l(_g(c, 'properties.subnet.id')).split('/subnets/')[-1] for c in npn.get('ipConfigurations') or []], 'subnet_ids': [_l(_g(c, 'properties.subnet.id')) for c in npn.get('ipConfigurations') or []],
                                        'nsg': bool(_g(npn, 'networkSecurityGroup.id')), 'public': []})
            nva['ips'] = sorted({i for n in nva['nics'] for i in n['ips']})
            nva['public_ips'] = sorted({i for n in nva['nics'] for i in n['public']})
            nva['subnets'] = sorted({s for n in nva['nics'] for s in n['subnet'] if s})
            nva['ip_fwd'] = all(n['ip_fwd'] for n in nva['nics']) if nva['nics'] else None
            nvas.append(nva)
    # an HA pair is two VMs with the same image; group by vendor + size + resource group + image for the HA view
    # ---- load balancers in front of appliances
    lb_front = {}          # private ip -> {'lb': name, 'nva': [names], 'sku': ..}
    ext_front = []         # public ip -> nva names
    nic_to_nva = {n['id']: v for v in nvas for n in v['nics'] if n['id']}
    for lb in by.get('microsoft.network/loadbalancers', []):
        p = lb.get('properties') or {}
        members = set()
        for bp in p.get('backendAddressPools') or []:
            for bc in _g(bp, 'properties.backendIPConfigurations', []) or []:
                nid = _l(bc.get('id')).split('/ipconfigurations/')[0]
                if nid in nic_to_nva:
                    members.add(nic_to_nva[nid]['name'])
            for la in _g(bp, 'properties.loadBalancerBackendAddresses', []) or []:
                nid = _l(_g(la, 'properties.networkInterfaceIPConfiguration.id')).split('/ipconfigurations/')[0]
                if nid in nic_to_nva:
                    members.add(nic_to_nva[nid]['name'])
        if not members:
            continue
        ha_ports = any(_l(_g(x, 'properties.protocol')) == 'all' or str(_g(x, 'properties.frontendPort')) == '0' for x in p.get('loadBalancingRules') or [])
        for fe in p.get('frontendIPConfigurations') or []:
            fp = fe.get('properties') or {}
            if fp.get('privateIPAddress'):
                lb_front[fp['privateIPAddress']] = {'lb': lb.get('name'), 'nva': sorted(members), 'sku': _l(_g(lb, 'sku.name')), 'ha_ports': ha_ports, 'kind': 'internal'}
            pid = _l(_g(fp, 'publicIPAddress.id'))
            if pid in pips:
                ext_front.append({'lb': lb.get('name'), 'ip': pips[pid]['ip'] or pips[pid]['name'], 'nva': sorted(members), 'sku': _l(_g(lb, 'sku.name'))})
        for v in nvas:
            if v['name'] in members:
                v['lbs'].append(lb.get('name'))
    ip_index = {}
    for v in nvas:
        for i in v['ips']:
            ip_index[i] = {'what': f"{v['vendor_label']} {v['name']} NIC", 'nva': v['name']}
    for ip, d in lb_front.items():
        ip_index[ip] = {'what': f"{d['kind']} load balancer {d['lb']} in front of {', '.join(d['nva'])}", 'nva': d['nva'][0]}
    for f in by.get('microsoft.network/azurefirewalls', []):
        for ic in _g(f, 'properties.ipConfigurations', []) or []:
            if _g(ic, 'properties.privateIPAddress'):
                ip_index[_g(ic, 'properties.privateIPAddress')] = {'what': f"Azure Firewall {f.get('name')}", 'nva': ''}
    for v in nics.values():
        for c in _g(v, 'properties.ipConfigurations', []) or []:
            ip = _g(c, 'properties.privateIPAddress')
            if ip and ip not in ip_index:
                ip_index[ip] = {'what': f"NIC {v.get('name')}", 'nva': ''}

    def hop_target(ip):
        x = ip_index.get(ip)
        if not x:
            return {'kind': 'unknown', 'label': f'{ip} (no resource with this IP in the inventory: another subscription, on-premises, or a deleted appliance)'}
        if x['nva']:
            return {'kind': 'nva', 'label': x['what'] + f' ({ip})', 'nva': x['nva']}
        if 'Azure Firewall' in x['what']:
            return {'kind': 'azfw', 'label': x['what'] + f' ({ip})', 'nva': ''}
        return {'kind': 'nic', 'label': x['what'] + f' ({ip})', 'nva': ''}
    # ---- steering per subnet
    nva_subnets = {s for v in nvas for n in v['nics'] for s in n['subnet_ids']}
    rows, issues = [], []
    spokes_to_nva = {}
    for vid, v in vnets.items():
        for sk, s in v['subnets'].items():
            if sk in SPECIAL and sk != 'gatewaysubnet':
                continue
            sid = vid + '/subnets/' + sk
            rt = rts.get(s['rt'])
            row = {'vnet': v['name'], 'sub': v['sub'], 'subnet': s['name'], 'prefix': s['prefix'], 'route_table': rt['name'] if rt else '', 'nsg': bool(s['nsg']), 'role': 'workload', 'default': 'Internet directly (default outbound access)',
                   'default_kind': 'internet', 'via': '', 'east_west': [], 'to_onprem': '', 'status': ''}
            if sk == 'gatewaysubnet':
                row['role'] = 'gateway'
            if sid in nva_subnets:
                row['role'] = 'appliance interface'
            if rt:
                for r in rt['routes']:
                    if r['hop'] == 'VirtualAppliance':
                        tg = hop_target(r['ip'])
                        if r['prefix'] == '0.0.0.0/0':
                            row['default'] = f"{tg['label']} through {rt['name']}"
                            row['default_kind'] = tg['kind']
                            row['via'] = tg.get('nva', '')
                        else:
                            row['east_west'].append(f"{r['prefix']} -> {tg['label']}")
                            if tg['kind'] == 'nva':
                                spokes_to_nva.setdefault(vid, set()).add(tg.get('nva'))
                        if tg['kind'] == 'unknown':
                            issues.append(('Medium', 'A route points to an appliance address that is not in the inventory', f"{v['name']}/{s['name']} route {r['name']}: {r['prefix']} -> {r['ip']}",
                                           'Select the subscription that holds the appliance, or confirm the address belongs to an appliance outside Azure.'))
                    elif r['prefix'] == '0.0.0.0/0':
                        row['default'] = {'Internet': 'Internet directly (route table sends 0.0.0.0/0 to Internet)', 'VirtualNetworkGateway': 'On-premises gateway (forced tunnelling)', 'None': 'Dropped'}.get(r['hop'], r['hop'])
                        row['default_kind'] = {'Internet': 'internet', 'VirtualNetworkGateway': 'gateway', 'None': 'none'}.get(r['hop'], 'other')
                    elif r['hop'] == 'VirtualNetworkGateway':
                        row['to_onprem'] = 'route table sends ' + r['prefix'] + ' to the gateway'
            row['status'] = ('Inspected by ' + (row['via'] or 'a network appliance')) if row['default_kind'] == 'nva' else 'Not inspected' if row['default_kind'] in ('internet',) else 'Other path'
            rows.append(row)
    wl = [r for r in rows if r['role'] == 'workload']
    # ---- findings
    F = []

    def add(pillar, sev, title, items, fix):
        if items:
            F.append({'pillar': pillar, 'sev': sev, 'title': title, 'items': items[:200], 'fix': fix})
    groups = {}
    for v in nvas:
        groups.setdefault((v['vendor'], v['rg']), []).append(v)
    if nvas:
        add('Reliability', 'High', 'A network appliance has no high-availability partner or load balancer', [f"{v['vendor_label']} {v['name']} ({v['rg']})" for k, g in groups.items() for v in g if len(g) == 1 and not v['lbs'] and v['instances'] < 2 and v['kind'] == 'VM'],
            'Run two appliances in an active-passive or active-active pair behind an Azure load balancer with HA ports, in different zones, and point the route tables at the load balancer frontend address.')
        add('Reliability', 'Medium', 'Appliances are not spread across availability zones or an availability set', [f"{v['name']}" for v in nvas if v['kind'] == 'VM' and not v['zones'] and not v['avset']],
            'Deploy appliance VMs in different availability zones (or at least an availability set) so one failure domain does not stop all traffic.')
        add('Security', 'High', 'Appliance network interface has IP forwarding disabled', [f"{v['name']}: {n['name']}" for v in nvas for n in v['nics'] if not n['ip_fwd'] and v['kind'] != 'Azure-managed NVA'],
            'Enable IP forwarding on every network interface that carries routed traffic. Without it Azure drops packets that are not addressed to the appliance itself.')
        add('Security', 'High', 'Workload subnets send Internet traffic around the network appliance', [f"{r['vnet']}/{r['subnet']}: {r['default']}" for r in wl if r['default_kind'] in ('internet',)],
            'Add a route table with 0.0.0.0/0 to the appliance (or its internal load balancer address) on every workload subnet, and block direct outbound with an NSG.')
        def sub_has_nsg(sid):
            vid, sk = subnets_by_id.get(sid, ('', ''))
            return bool(vnets.get(vid, {}).get('subnets', {}).get(sk, {}).get('nsg'))
        add('Security', 'Medium', 'Appliance network interface subnet has no network security group', [f"{v['name']}: {n['subnet'][k]}" for v in nvas for n in v['nics'] for k, sid in enumerate(n['subnet_ids']) if sid and not n['nsg'] and not sub_has_nsg(sid)],
            'Attach an NSG to the appliance subnets (allow only the traffic the appliance needs); the appliance enforces policy, the NSG protects the appliance itself.')
        # east-west: spoke -> hub peering must allow forwarded traffic for NVA routed traffic
        hubs = {n for n in (v['id'] for v in vnets.values()) for nv in nvas for nic in nv['nics'] for sid in nic['subnet_ids'] if sid.startswith(n + '/subnets/')}
        bad = []
        for vid, tg in spokes_to_nva.items():
            for pr in vnets[vid]['peers']:
                if pr['to'] in hubs and not pr['fwd']:
                    bad.append(f"{vnets[vid]['name']} -> {vnets.get(pr['to'], {}).get('name', pr['to'])}")
        add('Security', 'High', 'Spoke peering to the appliance network does not allow forwarded traffic', bad,
            'Enable "Allow forwarded traffic" on the spoke side of the peering; otherwise traffic that the appliance forwards into the spoke is dropped.')
        gw = [r for r in rows if r['role'] == 'gateway' and not r['east_west']]
        add('Security', 'Medium', 'Traffic from on-premises is not steered through the appliance (no route table on the gateway subnet)', [f"{r['vnet']}/{r['subnet']}" for r in gw],
            'If on-premises to Azure traffic must be inspected, add a route table on the gateway subnet that sends the spoke prefixes to the appliance, and set the matching routes back.')
        add('Security', 'Low', 'Public IP addresses on workloads that bypass the appliance', [f"{x['name']} ({x['ip']})" for x in pips.values() if x['ip'] and x['ip'] not in {i for v in nvas for i in v['public_ips']} and x['ip'] not in {e['ip'] for e in ext_front}][:50],
            'Confirm each public IP is intended. Inbound access should arrive at the appliance (or Application Gateway / Front Door) and be published with a VIP or DNAT rule.')
        add('Operational Excellence', 'Low', 'The appliance policy base was not assessed (Azure cannot see inside it)', [f"{v['vendor_label']} {v['name']}" for v in nvas],
            'Provide the exported configuration (FortiGate: "show full-configuration", secrets are dropped while reading) so firewall policies, VIPs, VPNs and HA can be assessed.')
    for s_, t_, it_, fx_ in issues:
        add('Security', s_, t_, [it_], fx_)
    return {'nvas': nvas, 'vendors': sorted({v['vendor_label'] for v in nvas}), 'steering': rows, 'ext_front': ext_front, 'lb_front': [{'ip': k, **v} for k, v in lb_front.items()], 'findings': F, 'ip_index': {k: v for k, v in list(ip_index.items())[:4000]},
            'has_data': bool(nvas or rows), 'summary': {'appliances': len(nvas), 'subnets': len(wl), 'via_appliance': sum(1 for r in wl if r['default_kind'] == 'nva'), 'direct_internet': sum(1 for r in wl if r['default_kind'] == 'internet'),
                                                         'azure_firewall': len(by.get('microsoft.network/azurefirewalls', []))},
            'not_visible': ['Firewall policies, NAT/VIP rules, VPN tunnels, SD-WAN, security profiles and the running software version of the appliance (needs the exported configuration or FortiManager).', 'Traffic volumes and actual flows (needs NSG flow logs / VNet flow logs and the appliance logs).',
                            'Routes learned by BGP (effective routes need the Network Watcher effective-routes call on each NIC).']}


# ------------------------------------------------------------------------------ FortiOS configuration
SECRET = re.compile(r'(passw|secret|psk|private-key|certificate|ca-cert|\bkey\b|token|community|enc\b|ENC )', re.I)
TOKEN = re.compile(r'"((?:[^"\\]|\\.)*)"|(\S+)')


def parse_fortigate(text, max_bytes=8_000_000):
    """FortiOS 'show full-configuration' / backup text -> {'meta', 'sections'}. Secret-bearing 'set' lines are dropped; the raw text is not kept."""
    text = str(text or '')[:max_bytes]
    meta = {}
    m = re.search(r'#config-version=([A-Za-z0-9_]+)-(\d+\.\d+\.\d+)-FW-build(\d+)', text)
    if m:
        meta = {'model': m.group(1), 'version': m.group(2), 'build': m.group(3)}
    sections, stack = {}, []
    cur_obj = None
    dropped = 0
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith('#'):
            continue
        if line.startswith('config '):
            name = ' '.join(line.split()[1:])
            stack.append(name)
            sections.setdefault(name, {})
            cur_obj = None if len(stack) == 1 else cur_obj
            continue
        if line.startswith('edit '):
            key = line[5:].strip().strip('"')
            if stack:
                cur_obj = sections[stack[-1]].setdefault(key, {})
            continue
        if line == 'next':
            cur_obj = None
            continue
        if line == 'end':
            if stack:
                stack.pop()
            cur_obj = None
            continue
        if line.startswith('set ') and stack:
            parts = line[4:].split(None, 1)
            k = parts[0]
            if SECRET.search(k) or (len(parts) > 1 and parts[1].startswith('ENC ')):
                dropped += 1
                continue
            vals = [a or b for a, b in TOKEN.findall(parts[1])] if len(parts) > 1 else []
            if cur_obj is not None:
                cur_obj[k] = vals
            else:
                sections[stack[-1]].setdefault('_', {})[k] = vals
    meta['secret_lines_dropped'] = dropped
    return {'meta': meta, 'sections': {k: v for k, v in sections.items() if k in WANT or k.startswith('system interface') or k.startswith('vpn ipsec') or k.startswith('router')}}


WANT = {'system interface', 'system global', 'system ha', 'system zone', 'system sdwan', 'system settings', 'system admin', 'firewall address', 'firewall addrgrp', 'firewall service custom', 'firewall service group', 'firewall policy', 'firewall vip', 'firewall vipgrp',
        'firewall ippool', 'router static', 'router bgp', 'router ospf', 'vpn ipsec phase1-interface', 'vpn ipsec phase2-interface', 'vpn ssl settings', 'system dns', 'log setting', 'firewall central-snat-map', 'system sdn-connector'}
WEAK_P = ('des-', '3des', 'md5', 'sha1', 'dh1', 'dh2', 'dh5')


def _v(o, k, d=''):
    x = (o or {}).get(k)
    return ' '.join(x) if x else d


def analyze_config(cfg, nva=None):
    """Assess a parsed FortiGate configuration and cross-check it with the Azure side."""
    S = cfg.get('sections') or {}
    ifs = S.get('system interface', {})
    pol = S.get('firewall policy', {})
    vips = S.get('firewall vip', {})
    ip_index = (nva or {}).get('ip_index') or {}
    interfaces = []
    for n, o in ifs.items():
        if n == '_':
            continue
        ip = _v(o, 'ip').split(' ')[0] if _v(o, 'ip') else ''
        interfaces.append({'name': n, 'ip': ip, 'role': _v(o, 'role'), 'allowaccess': _v(o, 'allowaccess'), 'type': _v(o, 'type'), 'azure': (ip_index.get(ip) or {}).get('what', '')})
    wan = {i['name'] for i in interfaces if i['role'] == 'wan' or 'port1' == i['name']}
    policies, matrix = [], {}
    for pid, o in pol.items():
        if pid == '_':
            continue
        p = {'id': pid, 'name': _v(o, 'name'), 'src': _v(o, 'srcintf'), 'dst': _v(o, 'dstintf'), 'srcaddr': _v(o, 'srcaddr'), 'dstaddr': _v(o, 'dstaddr'), 'service': _v(o, 'service'), 'action': _v(o, 'action', 'deny'), 'nat': _v(o, 'nat') == 'enable',
             'log': _v(o, 'logtraffic', 'utm'), 'utm': _v(o, 'utm-status') == 'enable' or bool(_v(o, 'av-profile') or _v(o, 'ips-sensor') or _v(o, 'webfilter-profile') or _v(o, 'application-list')), 'disabled': _v(o, 'status') == 'disable',
             'schedule': _v(o, 'schedule'), 'comment': _v(o, 'comments')}
        policies.append(p)
        k = (p['src'], p['dst'])
        m = matrix.setdefault(k, {'src': p['src'], 'dst': p['dst'], 'accept': 0, 'deny': 0})
        m['accept' if p['action'] == 'accept' else 'deny'] += 0 if p['disabled'] else 1
    live = [p for p in policies if not p['disabled']]
    acc = [p for p in live if p['action'] == 'accept']
    anyany = [p for p in acc if 'all' in p['srcaddr'].lower().split() and 'all' in p['dstaddr'].lower().split() and 'ALL' in p['service'].split()]
    nolog = [p for p in acc if p['log'] == 'disable']
    toint = [p for p in acc if any(w in p['dst'].split() for w in wan) or 'wan' in p['dst'].lower() or p['dst'] in ('port1',)]
    noutm = [p for p in toint if not p['utm']]
    vlist = []
    for n, o in vips.items():
        if n == '_':
            continue
        mapped = _v(o, 'mappedip')
        mip = mapped.split('-')[0] if mapped else ''
        vlist.append({'name': n, 'extip': _v(o, 'extip'), 'extintf': _v(o, 'extintf'), 'mappedip': mapped, 'portforward': _v(o, 'portforward') == 'enable', 'extport': _v(o, 'extport'), 'mappedport': _v(o, 'mappedport'), 'protocol': _v(o, 'protocol', 'tcp'),
                      'target': (ip_index.get(mip) or {}).get('what', '')})
    routes = [{'id': k, 'dst': (_v(o, 'dst') or '0.0.0.0 0.0.0.0'), 'gateway': _v(o, 'gateway'), 'device': _v(o, 'device'), 'status': _v(o, 'status', 'enable')} for k, o in S.get('router static', {}).items() if k != '_']
    p1 = []
    for n, o in S.get('vpn ipsec phase1-interface', {}).items():
        if n == '_':
            continue
        prop = _v(o, 'proposal')
        p1.append({'name': n, 'remote': _v(o, 'remote-gw'), 'ike': _v(o, 'ike-version', '1'), 'proposal': prop, 'dh': _v(o, 'dhgrp'), 'weak': any(w in (prop + ' ' + _v(o, 'dhgrp')).lower() for w in WEAK_P), 'interface': _v(o, 'interface')})
    adm = [{'name': n, 'profile': _v(o, 'accprofile'), 'trusthost': any(k.startswith('trusthost') for k in o)} for n, o in S.get('system admin', {}).items() if n != '_']
    ha = (S.get('system ha', {}).get('_') or {})
    glob = (S.get('system global', {}).get('_') or {})
    wan_admin = [f"{i['name']} allows {i['allowaccess']}" for i in interfaces if (i['name'] in wan or i['role'] == 'wan') and any(a in i['allowaccess'].split() for a in ('http', 'telnet', 'ssh', 'https', 'snmp'))]
    F = []

    def add(sev, title, items, fix):
        if items:
            F.append({'pillar': 'Security', 'sev': sev, 'title': title, 'items': items[:100], 'fix': fix})
    add('High', 'FortiGate policy allows all sources to all destinations on all services', [f"policy {p['id']} {p['name']} {p['src']} -> {p['dst']}" for p in anyany], 'Replace with named, least-privilege policies per application and service.')
    add('High', 'FortiGate administration is open on an Internet-facing interface', wan_admin, 'Remove management protocols from the WAN interface or restrict them with trusted hosts and a management VPN.')
    add('Medium', 'FortiGate policies that allow traffic to the Internet have no security profiles', [f"policy {p['id']} {p['name']}" for p in noutm][:50], 'Attach antivirus, web filter, application control and IPS profiles to outbound policies.')
    add('Medium', 'FortiGate accept policies do not log traffic', [f"policy {p['id']} {p['name']}" for p in nolog][:50], 'Enable logging of all sessions (or violations at least) and send logs to a central collector.')
    add('Medium', 'FortiGate VIPs publish internal hosts with no port restriction', [f"{v['name']}: {v['extip']} -> {v['mappedip']}" for v in vlist if not v['portforward']], 'Use port forwarding on VIPs so only the required port is published, and protect it with security profiles.')
    add('Medium', 'FortiGate IPsec tunnels use weak or legacy cryptography', [f"{t['name']} ({t['proposal']} {t['dh']})" for t in p1 if t['weak']], 'Use IKEv2 with AES-GCM or AES-256/SHA-256 and DH group 14 or higher.')
    add('Medium', 'FortiGate administrators without trusted-host restriction', [a['name'] for a in adm if not a['trusthost']], 'Set trusted hosts for each administrator and use named accounts with a limited profile.')
    add('Medium', 'FortiGate has disabled policies left in the base', [f"policy {p['id']} {p['name']}" for p in policies if p['disabled']][:50], 'Remove policies that are no longer needed.')
    add('Medium', 'FortiGate high availability is not configured', [] if (ha.get('mode') and ha['mode'][0] != 'standalone') else ['system ha mode: ' + (_v(ha, 'mode') or 'not set')], 'Configure active-passive HA with the Azure SDN connector, or two standalone units behind a load balancer.')
    return {'meta': cfg.get('meta') or {}, 'hostname': _v(glob, 'hostname'), 'interfaces': interfaces, 'policy_count': len(policies), 'accept': len(acc), 'matrix': sorted(matrix.values(), key=lambda m: -m['accept'])[:60], 'policies': policies[:400],
            'any_any': len(anyany), 'no_log': len(nolog), 'no_utm_to_internet': len(noutm), 'vips': vlist, 'routes': routes[:100], 'ipsec': p1, 'admins': adm, 'ha': {k: _v(ha, k) for k in ('mode', 'group-name', 'hbdev', 'session-pickup')}, 'findings': F,
            'secret_note': 'Secrets in the export (passwords, pre-shared keys, certificates, encrypted values) were dropped while reading ' + str(cfg.get('meta', {}).get('secret_lines_dropped', 0)) + ' lines; the file was not stored.'}


def flows_from_config(a):
    """Plain-language traffic flows read from the policy base and VIPs."""
    out = []
    for v in a.get('vips', []):
        out.append({'direction': 'Inbound', 'path': f"Internet -> {v['extip'] or v['extintf']} -> FortiGate VIP {v['name']} -> {v['mappedip']}" + (f" ({v['target']})" if v['target'] else '') + (f" port {v['extport']}->{v['mappedport'] or v['extport']}/{v['protocol']}" if v['portforward'] else ' all ports'),
                    'risk': 'High' if not v['portforward'] else 'Medium'})
    for m in a.get('matrix', [])[:40]:
        out.append({'direction': 'Policy', 'path': f"{m['src']} -> {m['dst']}: {m['accept']} allow, {m['deny']} deny", 'risk': 'Low'})
    for t in a.get('ipsec', []):
        out.append({'direction': 'VPN', 'path': f"IPsec {t['name']} to {t['remote'] or 'dynamic peer'} (IKEv{t['ike']})", 'risk': 'Medium' if t['weak'] else 'Low'})
    return out
