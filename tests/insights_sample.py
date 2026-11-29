"""Synthetic estate used by tests and to render a sample report. Mirrors a small customer: hub with firewall, spokes, apps, SQL, idle and stopped resources."""
S = 'bbbbbbbb-0000-0000-0000-000000000002'


def rid(t, n, rg='rg-prod'):
    return f'/subscriptions/{S}/resourceGroups/{rg}/providers/{t}/{n}'


def res(t, n, typ, props=None, rg='rg-prod', **kw):
    d = {'id': rid(t, n, rg), 'name': n.split('/')[-1], 'type': typ, 'location': 'uaenorth', 'resourceGroup': rg, 'subscriptionId': S, 'tags': kw.pop('tags', {}), 'properties': props or {}}
    d.update(kw)
    return d


def child(ptype, parent, kind, name, typ, props=None, rg='rg-prod', **kw):
    d = {'id': rid(ptype, parent, rg) + f'/{kind}/{name}', 'name': name, 'type': typ, 'location': 'uaenorth', 'resourceGroup': rg, 'subscriptionId': S, 'tags': {}, 'properties': props or {}}
    d.update(kw)
    return d


V = lambda n: rid('Microsoft.Network/virtualNetworks', n)
SUB = lambda v, s: V(v) + '/subnets/' + s
HUB, DATA, APP, STG, D365 = 'HUB-Vnet', 'spoke-data', 'App_Hub_Vnet', 'App_stg_Vnet', 'd365-dev'


def peer(a, b):
    return {'name': f'{a}-to-{b}', 'properties': {'remoteVirtualNetwork': {'id': V(b)}, 'peeringState': 'Connected', 'allowForwardedTraffic': True}}


def vnet(n, space, subnets, peers=()):
    return res('Microsoft.Network/virtualNetworks', n, 'microsoft.network/virtualnetworks',
               {'addressSpace': {'addressPrefixes': [space]}, 'subnets': subnets, 'virtualNetworkPeerings': [peer(n, p) for p in peers]})


def sn(name, prefix, nsg=None, rt=None, **kw):
    p = {'addressPrefix': prefix}
    if nsg:
        p['networkSecurityGroup'] = {'id': rid('Microsoft.Network/networkSecurityGroups', nsg)}
    if rt:
        p['routeTable'] = {'id': rid('Microsoft.Network/routeTables', rt)}
    p.update(kw)
    return {'name': name, 'properties': p}


INV = [
    vnet(HUB, '10.0.0.0/16', [sn('AzureFirewallSubnet', '10.0.1.0/26'), sn('GatewaySubnet', '10.0.2.0/27'), sn('shared', '10.0.3.0/24')], [DATA, APP]),
    vnet(DATA, '10.2.0.0/16', [sn('pe-subnet', '10.2.1.0/24', 'nsg-pe')], [HUB]),
    vnet(APP, '192.168.1.0/24', [sn('integ', '192.168.1.0/26', 'nsg-app', 'rt-app', delegations=[{'properties': {'serviceName': 'Microsoft.Web/serverFarms'}}])], [HUB]),
    vnet(STG, '192.168.1.0/24', [sn('stg', '192.168.1.0/26')]),
    vnet(D365, '10.1.0.0/16', [sn('vm', '10.1.1.0/24', 'nsg-vm')]),
    res('Microsoft.Network/azureFirewalls', 'AzureFW-HUB', 'microsoft.network/azurefirewalls', {'ipConfigurations': [{'properties': {'privateIPAddress': '10.0.1.4', 'subnet': {'id': SUB(HUB, 'AzureFirewallSubnet')}}}], 'sku': {'tier': 'Standard'}}),
    res('Microsoft.Network/routeTables', 'rt-app', 'microsoft.network/routetables', {'routes': [
        {'name': 'default', 'properties': {'addressPrefix': '0.0.0.0/0', 'nextHopType': 'VirtualAppliance', 'nextHopIpAddress': '10.0.1.4'}},
        {'name': 'to-data', 'properties': {'addressPrefix': '10.2.0.0/16', 'nextHopType': 'VirtualAppliance', 'nextHopIpAddress': '10.0.1.4'}}]}),
    res('Microsoft.Network/networkSecurityGroups', 'nsg-app', 'microsoft.network/networksecuritygroups', {'securityRules': []}),
    res('Microsoft.Network/networkSecurityGroups', 'nsg-pe', 'microsoft.network/networksecuritygroups', {'securityRules': []}),
    res('Microsoft.Network/networkSecurityGroups', 'nsg-vm', 'microsoft.network/networksecuritygroups', {'securityRules': [{'name': 'rdp', 'properties': {'direction': 'Inbound', 'access': 'Allow', 'sourceAddressPrefix': '*', 'destinationPortRange': '3389'}}]}),
    # data
    res('Microsoft.Sql/servers', 'sql-prod', 'microsoft.sql/servers', {'publicNetworkAccess': 'Enabled'}),
    res('Microsoft.Sql/servers', 'sql-stg', 'microsoft.sql/servers', {'publicNetworkAccess': 'Enabled'}, rg='rg-stg'),
    res('Microsoft.Sql/servers', 'sql-empty', 'microsoft.sql/servers', {'publicNetworkAccess': 'Enabled'}, rg='rg-old'),
    child('Microsoft.Sql/servers', 'sql-stg', 'firewallRules', 'AllowAllWindowsAzureIps', 'microsoft.sql/servers/firewallrules', {'startIpAddress': '0.0.0.0', 'endIpAddress': '0.0.0.0'}, rg='rg-stg'),
    child('Microsoft.Sql/servers', 'sql-prod', 'databases', 'orders', 'microsoft.sql/servers/databases', sku={'name': 'S3', 'tier': 'Standard'}),
    child('Microsoft.Sql/servers', 'sql-prod', 'databases', 'archive', 'microsoft.sql/servers/databases', sku={'name': 'S2', 'tier': 'Standard'}),
    child('Microsoft.Sql/servers', 'sql-stg', 'databases', 'orders-stg', 'microsoft.sql/servers/databases', sku={'name': 'S1', 'tier': 'Standard'}, rg='rg-stg'),
    res('Microsoft.Network/privateEndpoints', 'pe-sqlprod', 'microsoft.network/privateendpoints', {'subnet': {'id': SUB(DATA, 'pe-subnet')},
        'privateLinkServiceConnections': [{'properties': {'privateLinkServiceId': rid('Microsoft.Sql/servers', 'sql-prod')}}]}),
    res('Microsoft.Network/privateDnsZones', 'privatelink.database.windows.net', 'microsoft.network/privatednszones'),
    {'id': rid('Microsoft.Network/privateDnsZones', 'privatelink.database.windows.net') + '/virtualNetworkLinks/l1', 'name': 'l1', 'type': 'microsoft.network/privatednszones/virtualnetworklinks', 'location': 'global',
     'resourceGroup': 'rg-prod', 'subscriptionId': S, 'properties': {'virtualNetwork': {'id': V(APP)}}},
    res('Microsoft.Storage/storageAccounts', 'stidle', 'microsoft.storage/storageaccounts', {'networkAcls': {'defaultAction': 'Allow'}}, sku={'name': 'Standard_LRS'}, rg='rg-old'),
    # apps
    res('Microsoft.Web/serverFarms', 'plan-prod', 'microsoft.web/serverfarms', sku={'name': 'P1v3', 'tier': 'PremiumV3', 'capacity': 2}),
    res('Microsoft.Web/serverFarms', 'plan-empty', 'microsoft.web/serverfarms', sku={'name': 'S1', 'tier': 'Standard', 'capacity': 1}, rg='rg-old'),
    res('Microsoft.Web/sites', 'web-prod', 'microsoft.web/sites', {'virtualNetworkSubnetId': SUB(APP, 'integ'), 'vnetRouteAllEnabled': True, 'serverFarmId': rid('Microsoft.Web/serverfarms', 'plan-prod'), 'state': 'Running', 'httpsOnly': True}, kind='app'),
    res('Microsoft.Web/sites', 'web-stg', 'microsoft.web/sites', {'virtualNetworkSubnetId': SUB(STG, 'stg'), 'vnetRouteAllEnabled': False, 'serverFarmId': rid('Microsoft.Web/serverfarms', 'plan-prod'), 'state': 'Running'}, kind='app', rg='rg-stg'),
    res('Microsoft.Web/sites', 'web-legacy', 'microsoft.web/sites', {'serverFarmId': rid('Microsoft.Web/serverfarms', 'plan-prod'), 'state': 'Running', 'outboundIpAddresses': '20.1.1.1,20.1.1.2'}, kind='app'),
    # vms and disks
    res('Microsoft.Compute/virtualMachines', 'vm-old', 'microsoft.compute/virtualmachines', {'hardwareProfile': {'vmSize': 'Standard_D4s_v3'}, 'storageProfile': {'osDisk': {'osType': 'Windows'}},
        'extended': {'instanceView': {'powerState': {'code': 'PowerState/deallocated'}}}}, rg='rg-old'),
    res('Microsoft.Compute/disks', 'vm-old-os', 'microsoft.compute/disks', {'diskState': 'Reserved', 'diskSizeGB': 128}, managedBy=rid('Microsoft.Compute/virtualMachines', 'vm-old', 'rg-old'), rg='rg-old', sku={'name': 'Premium_LRS'}),
    res('Microsoft.Compute/disks', 'orphan-data', 'microsoft.compute/disks', {'diskState': 'Unattached', 'diskSizeGB': 512, 'lastOwnershipUpdateTime': '2026-08-01T00:00:00Z'}, rg='rg-old', sku={'name': 'Premium_LRS'}),
]
L = lambda t, n, rg='rg-prod': rid(t, n, rg).lower()
EV = {'now': '2026-11-29T00:00:00+00:00', 'inventory': INV, 'advisor': [], 'defender': [], 'backup': set(), 'policy': [], 'defender_plans': {}, 'mgmt_groups': [], 'rbac': [],
      'cost': {L('Microsoft.Web/serverFarms', 'plan-prod'): 330.0, L('Microsoft.Web/serverFarms', 'plan-empty', 'rg-old'): 75.0, L('Microsoft.Sql/servers', 'sql-prod') + '/databases/orders': 150.0,
               L('Microsoft.Sql/servers', 'sql-prod') + '/databases/archive': 75.0, L('Microsoft.Sql/servers', 'sql-stg', 'rg-stg') + '/databases/orders-stg': 30.0,
               L('Microsoft.Compute/disks', 'vm-old-os', 'rg-old'): 20.0, L('Microsoft.Compute/disks', 'orphan-data', 'rg-old'): 70.0, L('Microsoft.Network/azureFirewalls', 'AzureFW-HUB'): 900.0},
      'cost_total': 1650.0, 'cost_trend': {'2026-08': 1580.0, '2026-09': 2310.0, '2026-10': 1610.0, '2026-11': 1650.0}, 'cost_meters': [{'category': 'Azure Firewall', 'meter': 'Standard Deployment', 'cost': 900.0}, {'category': 'Azure App Service', 'meter': 'P1 v3 App', 'cost': 405.0}, {'category': 'SQL Database', 'meter': 'vCore', 'cost': 255.0}, {'category': 'Backup', 'meter': 'Standard GRS Data Stored', 'cost': 60.0}, {'category': 'Bandwidth', 'meter': 'Data Transfer Out', 'cost': 30.0}], 'cost_by_service': {'Azure App Service': 405.0, 'SQL Database': 255.0, 'Azure Firewall': 900.0, 'Storage': 90.0}, 'currency': 'USD', 'vm_sizes': {}, 'warnings': [], 'metrics_planned': 0,
      'source_status': {'inventory': 'ok', 'cost': 'ok', 'metrics': 'ok'}, 'metrics': {},
      'activity': {L('Microsoft.Web/sites', 'web-legacy'): {'req': {'sum': 0, 'days': 90, 'last_active': '2026-09-15T00:00:00Z', 'idle_days': 75, 'all_zero': False}},
                   L('Microsoft.Sql/servers', 'sql-prod') + '/databases/archive': {'conn': {'sum': 0, 'days': 90, 'last_active': '2026-10-12T00:00:00Z', 'idle_days': 48, 'all_zero': False}},
                   L('Microsoft.Storage/storageAccounts', 'stidle', 'rg-old'): {'tx': {'sum': 0, 'days': 90, 'last_active': None, 'idle_days': 90, 'all_zero': True}}},
      'stopped_since': {L('Microsoft.Compute/virtualMachines', 'vm-old', 'rg-old'): '2026-09-10T00:00:00Z'}}
