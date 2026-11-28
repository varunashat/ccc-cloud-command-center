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
