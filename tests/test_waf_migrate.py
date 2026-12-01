"""Subscription migration planner: classification follows the Microsoft Learn move rules; every output builds."""
import io
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import waf_migrate as wm

S = '11111111-1111-1111-1111-111111111111'


def r(t, name, rg='rg1', **kw):
    return {'id': f'/subscriptions/{S}/resourceGroups/{rg}/providers/{t}/{name}', 'name': name, 'type': t, 'resourceGroup': rg, 'subscriptionId': S, 'location': 'uaenorth', **kw}


def inv():
    pip = r('Microsoft.Network/publicIPAddresses', 'pip-std', sku={'name': 'Standard'})
    nic = r('Microsoft.Network/networkInterfaces', 'nic1', properties={'ipConfigurations': [{'properties': {'publicIPAddress': {'id': pip['id']}, 'subnet': {'id': f'/subscriptions/{S}/resourceGroups/rg1/providers/Microsoft.Network/virtualNetworks/vnet1/subnets/s1'}}}]})
    return [
        r('Microsoft.Compute/virtualMachines', 'vm-plain', properties={'networkProfile': {'networkInterfaces': []}}),
        r('Microsoft.Compute/virtualMachines', 'vm-market', plan={'name': 'x', 'publisher': 'y', 'product': 'z'}),
        r('Microsoft.Compute/virtualMachines', 'vm-pip', properties={'networkProfile': {'networkInterfaces': [{'id': nic['id']}]}}),
        r('Microsoft.Compute/virtualMachines', 'vm-ade'), {**r('Microsoft.Compute/virtualMachines/extensions', 'AzureDiskEncryption'), 'id': f'/subscriptions/{S}/resourceGroups/rg1/providers/Microsoft.Compute/virtualMachines/vm-ade/extensions/AzureDiskEncryption'},
        pip, nic,
        r('Microsoft.Network/virtualNetworks', 'vnet1', properties={'virtualNetworkPeerings': [{}]}),
        r('Microsoft.Network/azureFirewalls', 'fw'), r('Microsoft.Network/virtualNetworkGateways', 'vng'), r('Microsoft.Network/loadBalancers', 'lb-std', sku={'name': 'Standard'}), r('Microsoft.Network/loadBalancers', 'lb-basic', sku={'name': 'Basic'}),
        r('Microsoft.Network/privateEndpoints', 'pe-storage', properties={'privateLinkServiceConnections': [{'properties': {'privateLinkServiceId': '/subscriptions/x/resourceGroups/a/providers/Microsoft.Storage/storageAccounts/st1'}}]}),
        r('Microsoft.Network/privateEndpoints', 'pe-sql', properties={'privateLinkServiceConnections': [{'properties': {'privateLinkServiceId': '/subscriptions/x/resourceGroups/a/providers/Microsoft.Sql/servers/sql1'}}]}),
        r('Microsoft.ContainerService/managedClusters', 'aks'), r('Microsoft.ManagedIdentity/userAssignedIdentities', 'uami'), r('Microsoft.Sql/managedInstances', 'mi'),
        r('Microsoft.Storage/storageAccounts', 'st1', rg='rg2', properties={}), r('Microsoft.Sql/servers', 'sql1', rg='rg2'), r('Microsoft.Sql/servers/databases', 'sql1/db', rg='rg2'),
        r('Microsoft.Web/sites', 'app1', rg='rg2', properties={'virtualNetworkSubnetId': '/x'}), r('Microsoft.Web/hostingEnvironments', 'ase', rg='rg2'),
        r('Microsoft.KeyVault/vaults', 'kv', rg='rg2'), r('Microsoft.Cache/redis', 'redis-vnet', rg='rg2', properties={'subnetId': '/x'}), r('Microsoft.Foo/bars', 'unk', rg='rg2'),
        r('Microsoft.Compute/disks', 'disk1', rg='rg3'), r('Microsoft.Storage/storageAccounts', 'st2', rg='rg3', properties={})]


class Migrate(unittest.TestCase):
    def setUp(self):
        self.plan = wm.build({'inventory': inv(), 'backup': set(), 'rbac': [{'scope': f'/subscriptions/{S}/resourceGroups/rg1', 'subscriptionId': S}], 'policy': [], 'defender_plans': {S: {'VirtualMachines': 'Standard'}}}, [S], 'Target-Sub')
        self.by = {x['name']: x for x in self.plan['rows']}

    def cls(self, n):
        return self.by[n]['cls']

    def test_learn_rules(self):
        self.assertEqual(self.cls('vm-plain'), 'move')
        self.assertEqual(self.cls('vm-market'), 'rebuild')           # Marketplace plan cannot move across subscriptions
        self.assertEqual(self.cls('vm-pip'), 'prep')                 # Standard public IP must be disassociated
        self.assertEqual(self.cls('vm-ade'), 'prep')                 # disk encryption disabled first
        self.assertEqual(self.cls('pip-std'), 'rebuild')
        self.assertEqual(self.cls('vnet1'), 'prep')                  # peering disabled first
        for n in ('fw', 'vng', 'lb-std', 'aks', 'uami', 'mi', 'ase', 'redis-vnet', 'pe-storage'):
            self.assertEqual(self.cls(n), 'rebuild', n)
        self.assertEqual(self.cls('lb-basic'), 'move')
        self.assertEqual(self.cls('pe-sql'), 'prep')
        self.assertEqual(self.cls('app1'), 'prep')                   # VNet integration removed first
        self.assertEqual(self.cls('unk'), 'validate')                # unknown type is never assumed movable
        self.assertEqual(self.cls('sql1/db'), 'move')
        self.assertIn('child', self.by['AzureDiskEncryption']['flags'])

    def test_totals_waves_and_downtime(self):
        t = self.plan['totals']
        self.assertEqual(t['resources'], len(inv()))
        rg = {g['rg']: g for g in self.plan['resource_groups']}
        self.assertEqual(rg['rg3']['wave'], 1)
        self.assertEqual(rg['rg3']['downtime_high'], 0)
        self.assertEqual(rg['rg1']['wave'], 3)
        self.assertTrue(rg['rg1']['core'])
        self.assertGreater(rg['rg1']['downtime_high'], 0)
        self.assertEqual(rg['rg1']['freeze_h'], 4)
        self.assertEqual(self.plan['identity']['role_assignments_to_recreate'], 1)
        self.assertEqual(len(self.plan['phases']), 8)

    def test_exports(self):
        from openpyxl import load_workbook
        wb = load_workbook(io.BytesIO(wm.build_xlsx(self.plan, 'Fixture')))
        self.assertEqual(wb['Summary']['B6'].value, len(inv()))
        self.assertEqual(sum(1 for _ in wb['Resources'].iter_rows(min_row=2)), len(inv()))
        self.assertTrue(all(c.value for c in wb['Resources']['G'][1:]))      # every row states a reason, including moved ones
        self.assertTrue(wm.build_pdf(self.plan, 'Fixture').startswith(b'%PDF'))


class Extended(unittest.TestCase):
    def test_added_rules_locks_and_diagnostics(self):
        i = [r('Microsoft.Databricks/workspaces', 'dbx'), r('Microsoft.ApiManagement/service', 'apim-c', sku={'name': 'Consumption'}), r('Microsoft.ApiManagement/service', 'apim-d', sku={'name': 'Developer'}),
             r('Microsoft.Automation/automationAccounts', 'auto', identity={'type': 'SystemAssigned', 'userAssignedIdentities': {'/x': {}}}), r('Microsoft.DocumentDB/mongoClusters', 'mongo'), r('Microsoft.Insights/metricAlerts', 'ma'),
             r('Microsoft.StreamAnalytics/streamingjobs', 'asa', properties={'jobState': 'Running'}), r('Microsoft.RecoveryServices/vaults', 'rsv-cmk', properties={'encryption': {'keyVaultProperties': {'keyUri': 'x'}}}),
             r('Microsoft.RecoveryServices/vaults', 'rsv'), r('Microsoft.HDInsight/clusters', 'hdi'), r('Microsoft.Relay/namespaces', 'relay'), r('Microsoft.KeyVault/vaults', 'kv', identity={'type': 'SystemAssigned'})]

        def call(m, url, body, tenant):
            if '/locks' in url:
                return {'value': [{'name': 'ro', 'id': f'/subscriptions/{S}/resourceGroups/rg1/providers/Microsoft.Authorization/locks/ro', 'properties': {'level': 'ReadOnly'}},
                                  {'name': 'cd', 'id': f'/subscriptions/{S}/providers/Microsoft.Authorization/locks/cd', 'properties': {'level': 'CanNotDelete'}}]}
            return {'value': [{'name': 'diag1', 'properties': {'workspaceId': '/subscriptions/x/resourceGroups/a/providers/Microsoft.OperationalInsights/workspaces/law1'}}]}
        ex = wm.collect_extra(call, 't', i, [S], 'https://management.azure.com')
        self.assertEqual(len(ex['locks']), 2)
        self.assertEqual(ex['diag_checked'], 6)          # key vault, 2 vaults, 2 API Management, automation
        plan = wm.build({'inventory': i, 'backup': set(), 'rbac': [], 'policy': [], 'defender_plans': {}, 'migration_extra': ex}, [S], 'T')
        by = {x['name']: x for x in plan['rows']}
        for n in ('dbx', 'apim-c', 'mongo', 'ma', 'rsv-cmk'):
            self.assertEqual(by[n]['cls'], 'rebuild', n)
        for n in ('asa', 'hdi'):
            self.assertEqual(by[n]['cls'], 'prep', n)
        for n in ('apim-d', 'auto', 'rsv'):
            self.assertIn(by[n]['cls'], ('move', 'prep'))
        self.assertEqual(by['auto']['cls'], 'move')       # identities move with an Automation account
        self.assertEqual(by['rsv']['cls'], 'prep')
        self.assertEqual(by['relay']['cls'], 'validate')   # still not in the retrieved part of the table
        g = plan['resource_groups'][0]
        self.assertTrue(g['lock_blocker'])                 # read-only lock on the group
        self.assertEqual(plan['identity']['system_assigned_resources'], 2)
        self.assertEqual(plan['diagnostics']['checked'], 6)
        self.assertTrue(wm.build_pdf(plan, 'X').startswith(b'%PDF'))
        from openpyxl import load_workbook
        wb = load_workbook(io.BytesIO(wm.build_xlsx(plan, 'X')))
        self.assertEqual(sum(1 for _ in wb['Locks'].iter_rows(min_row=2)), 2)

    def test_collect_extra_never_raises(self):
        def bad(*a):
            raise RuntimeError('denied')
        ex = wm.collect_extra(bad, 't', [r('Microsoft.KeyVault/vaults', 'kv')], [S], 'https://management.azure.com')
        self.assertFalse(ex['locks_ok'][S])
        self.assertTrue(ex['errors'])


if __name__ == '__main__':
    unittest.main()


class ResourceListTests(unittest.TestCase):
    def test_resource_list_workbook_and_csv(self):
        import io
        import waf_inventory
        from openpyxl import load_workbook
        inv = [{'id': '/subscriptions/s1/vm1', 'name': 'vm1', 'type': 'Microsoft.Compute/virtualMachines', 'location': 'uaenorth', 'subscriptionId': 's1', 'resourceGroup': 'rg',
                'properties': {'hardwareProfile': {'vmSize': 'Standard_D2s_v5'}}}]
        iv = waf_inventory.build(inv, {'cost': {}})
        wb = load_workbook(io.BytesIO(waf_inventory.build_xlsx(iv, 'Acme', 'r1')))
        self.assertEqual(wb.sheetnames[:2], ['Summary', 'Resources'])
        self.assertEqual(wb['Resources']['I2'].value, 'Standard_D2s_v5')
        self.assertIn(b'Standard_D2s_v5', waf_inventory.build_csv(iv))


class InventoryDeepDiveTests(unittest.TestCase):
    def _iv(self):
        import waf_inventory
        inv = [{'id': '/subscriptions/s1/vm1', 'name': 'vm1', 'type': 'Microsoft.Compute/virtualMachines', 'location': 'uaenorth', 'subscriptionId': 's1', 'resourceGroup': 'rg1', 'tags': {'a': 'b'},
                'properties': {'hardwareProfile': {'vmSize': 'Standard_D2s_v5'}, 'storageProfile': {'osDisk': {'osType': 'Windows', 'managedDisk': {'storageAccountType': 'Premium_LRS'}}, 'dataDisks': [{}]}, 'licenseType': 'Windows_Server'}},
               {'id': '/subscriptions/s2/st1', 'name': 'st1', 'type': 'Microsoft.Storage/storageAccounts', 'location': 'uaenorth', 'subscriptionId': 's2', 'resourceGroup': 'rg2', 'kind': 'StorageV2', 'sku': {'name': 'Standard_GRS'},
                'properties': {'minimumTlsVersion': 'TLS1_0', 'allowBlobPublicAccess': True}}]
        iv = waf_inventory.build(inv, {'cost': {}})
        iv['sub_names'] = {'s1': 'Prod', 's2': 'Dev'}
        return iv

    def test_deep_properties_and_workbook_layout(self):
        import io
        import waf_invreport
        from openpyxl import load_workbook
        iv = self._iv()
        vm = [x for x in iv['rows'] if x['name'] == 'vm1'][0]
        self.assertEqual(vm['deep']['OS disk SKU'], 'Premium_LRS')
        self.assertEqual(vm['deep']['Data disks'], '1')
        wb = load_workbook(io.BytesIO(waf_invreport.build_xlsx(iv, 'Acme', 'r1')))
        self.assertIn('Prod', wb.sheetnames)
        self.assertIn('Dev', wb.sheetnames)
        self.assertTrue(any(n.startswith('Svc ') for n in wb.sheetnames))
        hdr = [c.value for c in wb['Svc Storage account'][1]]
        self.assertIn('Minimum TLS', hdr)

    def test_pdf_builds(self):
        import waf_invreport
        self.assertTrue(waf_invreport.build_pdf(self._iv(), 'Acme').startswith(b'%PDF'))
