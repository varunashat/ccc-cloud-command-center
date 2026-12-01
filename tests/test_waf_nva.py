import sys
import unittest
sys.path.insert(0, '.')
import waf_nva

SUB = '/subscriptions/s1/resourceGroups/hub'
CFG = '''#config-version=FGVM64AZURE-7.2.8-FW-build1639-240101:opmode=0:vdom=0
config system global
    set hostname "fgt-hub"
    set admin-password ENC abc
end
config system interface
    edit "port1"
        set ip 10.0.1.4 255.255.255.0
        set allowaccess ping https ssh
        set role wan
    next
    edit "port2"
        set ip 10.0.2.4 255.255.255.0
        set role lan
    next
end
config firewall vip
    edit "web"
        set extip 20.1.1.1
        set extintf "port1"
        set mappedip "10.1.0.5"
    next
end
config firewall policy
    edit 1
        set name "any"
        set srcintf "port2"
        set dstintf "port1"
        set srcaddr "all"
        set dstaddr "all"
        set action accept
        set service "ALL"
        set logtraffic disable
        set nat enable
    next
end
config vpn ipsec phase1-interface
    edit "toHQ"
        set remote-gw 1.2.3.4
        set proposal 3des-sha1
        set psksecret ENC secretvalue
    next
end
'''


def inv():
    return [
        {'id': SUB + '/providers/Microsoft.Compute/virtualMachines/fgt1', 'name': 'fgt1', 'type': 'Microsoft.Compute/virtualMachines', 'resourceGroup': 'hub', 'subscriptionId': 's1', 'location': 'uaenorth', 'zones': [],
         'plan': {'publisher': 'fortinet', 'product': 'fortinet_fortigate-vm_v5', 'name': 'fortinet_fg-vm_payg_2023'},
         'properties': {'hardwareProfile': {'vmSize': 'Standard_F4s_v2'}, 'networkProfile': {'networkInterfaces': [{'id': SUB + '/providers/Microsoft.Network/networkInterfaces/nic1'}]}}},
        {'id': SUB + '/providers/Microsoft.Network/networkInterfaces/nic1', 'name': 'nic1', 'type': 'Microsoft.Network/networkInterfaces', 'resourceGroup': 'hub', 'subscriptionId': 's1', 'location': 'uaenorth',
         'properties': {'enableIPForwarding': False, 'ipConfigurations': [{'properties': {'privateIPAddress': '10.0.2.4', 'subnet': {'id': SUB + '/providers/Microsoft.Network/virtualNetworks/hub/subnets/inside'}}}]}},
        {'id': SUB + '/providers/Microsoft.Network/virtualNetworks/hub', 'name': 'hub', 'type': 'Microsoft.Network/virtualNetworks', 'resourceGroup': 'hub', 'subscriptionId': 's1', 'location': 'uaenorth',
         'properties': {'addressSpace': {'addressPrefixes': ['10.0.0.0/16']}, 'subnets': [{'name': 'inside', 'id': SUB + '/providers/Microsoft.Network/virtualNetworks/hub/subnets/inside', 'properties': {'addressPrefix': '10.0.2.0/24'}}]}},
        {'id': '/subscriptions/s1/resourceGroups/spoke/providers/Microsoft.Network/virtualNetworks/spoke', 'name': 'spoke', 'type': 'Microsoft.Network/virtualNetworks', 'resourceGroup': 'spoke', 'subscriptionId': 's1', 'location': 'uaenorth',
         'properties': {'addressSpace': {'addressPrefixes': ['10.1.0.0/16']}, 'subnets': [
             {'name': 'app', 'id': '/subscriptions/s1/resourceGroups/spoke/providers/Microsoft.Network/virtualNetworks/spoke/subnets/app', 'properties': {'addressPrefix': '10.1.0.0/24', 'routeTable': {'id': '/subscriptions/s1/resourceGroups/spoke/providers/Microsoft.Network/routeTables/udr'}}},
             {'name': 'db', 'id': '/subscriptions/s1/resourceGroups/spoke/providers/Microsoft.Network/virtualNetworks/spoke/subnets/db', 'properties': {'addressPrefix': '10.1.1.0/24'}}]}},
        {'id': '/subscriptions/s1/resourceGroups/spoke/providers/Microsoft.Network/routeTables/udr', 'name': 'udr', 'type': 'Microsoft.Network/routeTables', 'resourceGroup': 'spoke', 'subscriptionId': 's1', 'location': 'uaenorth',
         'properties': {'routes': [{'name': 'default', 'properties': {'addressPrefix': '0.0.0.0/0', 'nextHopType': 'VirtualAppliance', 'nextHopIpAddress': '10.0.2.4'}}]}},
    ]


class NvaTests(unittest.TestCase):
    def test_detects_fortigate_and_steering(self):
        r = waf_nva.analyze(inv())
        self.assertEqual(r['vendors'], ['Fortinet FortiGate'])
        self.assertEqual(r['nvas'][0]['licence'], 'pay-as-you-go (licence billed through Azure)')
        by = {x['subnet']: x for x in r['steering']}
        self.assertEqual(by['app']['default_kind'], 'nva')
        self.assertIn('fgt1', by['app']['default'])
        self.assertEqual(by['db']['default_kind'], 'internet')
        titles = [f['title'] for f in r['findings']]
        self.assertTrue(any('IP forwarding' in t for t in titles))
        self.assertTrue(any('around the network appliance' in t for t in titles))
        self.assertTrue(any('no high-availability' in t for t in titles))

    def test_no_appliance_means_no_findings(self):
        r = waf_nva.analyze([x for x in inv() if 'fgt' not in x['name']])
        self.assertEqual(r['nvas'], [])
        self.assertEqual(r['findings'], [])

    def test_config_parse_drops_secrets_and_assesses(self):
        cfg = waf_nva.parse_fortigate(CFG)
        self.assertEqual(cfg['meta']['version'], '7.2.8')
        self.assertGreaterEqual(cfg['meta']['secret_lines_dropped'], 2)
        self.assertNotIn('secretvalue', str(cfg))
        a = waf_nva.analyze_config(cfg, waf_nva.analyze(inv()))
        self.assertEqual(a['hostname'], 'fgt-hub')
        self.assertEqual(a['any_any'], 1)
        t = [f['title'] for f in a['findings']]
        self.assertTrue(any('all sources' in x for x in t))
        self.assertTrue(any('Internet-facing interface' in x for x in t))
        self.assertTrue(any('weak' in x for x in t))
        self.assertEqual(a['interfaces'][1]['azure'], 'Fortinet FortiGate fgt1 NIC')
        self.assertTrue(waf_nva.flows_from_config(a))


if __name__ == '__main__':
    unittest.main()
