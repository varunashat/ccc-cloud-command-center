import waf_topology as T, waf_assessment as A, waf_engine as E

def vn(name, space, subnets, peers=(), sub='s1'):
    return {'id': f'/subscriptions/{sub}/resourceGroups/rg/providers/Microsoft.Network/virtualNetworks/{name}', 'name': name, 'type': 'microsoft.network/virtualnetworks', 'subscriptionId': sub, 'location': 'uaenorth',
            'properties': {'addressSpace': {'addressPrefixes': [space]}, 'subnets': [{'name': n, 'properties': {'addressPrefix': space, 'networkSecurityGroup': {'id': 'x'} if nsg else None}} for n, nsg in subnets],
                           'virtualNetworkPeerings': [{'name': 'p', 'properties': {'remoteVirtualNetwork': {'id': r}, 'peeringState': 'Connected'}} for r in peers]}}

def inv():
    hub = vn('hub', '10.0.0.0/16', [('AzureFirewallSubnet', False), ('GatewaySubnet', False)])
    s1 = vn('spoke1', '10.1.0.0/16', [('app', True)], [hub['id'].lower()])
    s2 = vn('lonely', '10.2.0.0/16', [('db', False)])
    hub['properties']['virtualNetworkPeerings'] = [{'name': 'p', 'properties': {'remoteVirtualNetwork': {'id': s1['id']}, 'peeringState': 'Connected'}}]
    fw = {'id': '/subscriptions/s1/resourceGroups/rg/providers/Microsoft.Network/azureFirewalls/fw', 'name': 'fw', 'type': 'microsoft.network/azurefirewalls',
          'properties': {'ipConfigurations': [{'properties': {'subnet': {'id': hub['id'] + '/subnets/AzureFirewallSubnet'}}}]}}
    return [hub, s1, s2, fw]

def test_model_and_render(tmp_path):
    m = T.model(inv())
    assert m['hub']['name'] == 'hub' and [v['name'] for v in m['spokes']] == ['spoke1'] and [v['name'] for v in m['isolated']] == ['lonely']
    assert 'Firewall' in m['hub']['roles'] and m['state'] == 'partial'
    c = T._clean(m)
    s = T.shapes(c)
    assert 'NOT PEERED' in T.svg(s) and T.svg(T.target_shapes()).startswith('<svg')
    d = T.draw_pdf(s, 700); assert d.width == 700

def test_empty_and_flat():
    assert T.model([])['state'] == 'none'
    m = T.model([vn('a', '10.0.0.0/16', [('x', True)]), vn('b', '10.1.0.0/16', [('y', True)])])
    assert m['hub'] is None and m['state'] == 'none'
    T.shapes(T._clean(m))


def test_deep_checks_and_register():
    import copy, test_waf as w
    ev = copy.deepcopy(w.EV)
    extra = [
        {'id': '/subscriptions/s1/resourceGroups/rg-dev/providers/Microsoft.Network/networkSecurityGroups/n1', 'name': 'n1', 'type': 'microsoft.network/networksecuritygroups', 'resourceGroup': 'rg-dev', 'subscriptionId': 's1', 'location': 'uaenorth',
         'properties': {'securityRules': [{'name': 'any', 'properties': {'access': 'Allow', 'direction': 'Inbound', 'sourceAddressPrefix': '*', 'destinationPortRange': '*'}}]}},
        {'id': '/subscriptions/s1/resourceGroups/rg-dev/providers/Microsoft.Compute/disks/d1', 'name': 'd1', 'type': 'microsoft.compute/disks', 'resourceGroup': 'rg-dev', 'subscriptionId': 's1', 'location': 'uaenorth', 'sku': {'name': 'Premium_LRS'}, 'properties': {'diskSizeGB': 128}},
        {'id': '/subscriptions/s1/resourceGroups/rg/providers/Microsoft.ContainerRegistry/registries/acr', 'name': 'acr', 'type': 'microsoft.containerregistry/registries', 'resourceGroup': 'rg', 'subscriptionId': 's1', 'location': 'uaenorth',
         'properties': {'adminUserEnabled': True, 'publicNetworkAccess': 'Enabled'}},
        {'id': '/subscriptions/s1/resourceGroups/rg/providers/Microsoft.Compute/virtualMachines/vx/extensions/evil', 'name': 'evil', 'type': 'microsoft.compute/virtualmachines/extensions', 'resourceGroup': 'rg', 'subscriptionId': 's1', 'location': 'uaenorth',
         'properties': {'publisher': 'Unknown.Corp', 'type': 'agent'}},
    ]
    ev['inventory'] = list(ev['inventory']) + extra
    res = E.analyze(ev)
    titles = {f['title'] for f in res['findings']}
    assert 'NSG rules that allow every port from anywhere' in titles
    assert any(t.startswith('Premium SKUs running in dev') for t in titles)
    assert any('shared keys or passwords' in t for t in titles)
    assert any('unknown publishers' in t for t in titles)
    assert res['register'] and {'name', 'sku', 'cost_30d', 'verdict', 'why'} <= set(res['register'][0])
    assert any(x['kind'] == 'Container registry' or x['kind'] == 'registries' for x in res['entry_points'])
