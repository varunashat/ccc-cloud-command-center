"""Azure subscription migration planner (Well-Architected module 'migrate').
Reads the Resource Graph inventory already collected by the assessment and classifies every resource for a move to another subscription in the SAME Microsoft Entra tenant:
  move     supported by Azure Resource Manager as it is
  prep     supported, but something must be removed, disassociated or reconfigured first (or re-created after)
  rebuild  not supported for a subscription move: re-create in the destination (IaC, backup/restore or redeploy)
  validate type not in the verified table below: run validateMoveResources before planning
Source tag [L] = Microsoft Learn move-support table and move-limitation pages (checked 2026-12-01); [N] = Noventiq practice / reasoning, not a Microsoft statement.
Downtime ranges are PLANNING ESTIMATES (Noventiq heuristics) and must be confirmed in a pilot move. Microsoft states that moving does not itself interrupt running resources and that management operations
on both resource groups are blocked for up to four hours."""
import datetime as dt
import io
import math

LEARN = 'https://learn.microsoft.com/en-us/azure/azure-resource-manager/management/'
SRC_TABLE = LEARN + 'move-support-resources'
SRC_HOWTO = LEARN + 'move-resource-group-and-subscription'
SRC_VM = LEARN + 'move-limitations/virtual-machines-move-limitations'
SRC_NET = LEARN + 'move-limitations/networking-move-limitations'
SRC_APP = LEARN + 'move-limitations/app-service-move-limitations'
SRC_RSV = 'https://learn.microsoft.com/en-us/azure/backup/backup-azure-move-recovery-services-vault'
SRC_MI = 'https://learn.microsoft.com/en-us/entra/identity/managed-identities-azure-resources/known-issues'
CHECKED = '2026-12-01'
FREEZE_H = 4          # [L] management operations blocked for up to four hours
BATCH = 200           # [N] resources per move request; Learn caps a request at 800 and warns that fewer can still time out
CLS = {'move': 'Move as is', 'prep': 'Move after preparation', 'rebuild': 'Rebuild in destination', 'validate': 'Validate first'}
ORDER = {'rebuild': 3, 'prep': 2, 'validate': 1, 'move': 0}
# downtime classes: minutes of workload interruption (low, high) for ONE affected resource. [N] planning estimates.
DT = {'none': (0, 0), 'reconfig': (15, 60), 'ip': (30, 120), 'gateway': (60, 240), 'stateless': (30, 180), 'stateful': (240, 2880), 'identity': (15, 60), 'heavy': (480, 4320)}

# type -> (class, reason, source, downtime class, how to do it)
T = {
    'microsoft.compute/virtualmachines': ('move', 'Supported for resource group and subscription moves. Running VMs are not stopped by the move.', SRC_TABLE, 'none', 'Move together with its disks, NICs and the virtual network it uses.'),
    'microsoft.compute/disks': ('move', 'Supported. Moves with the VM that uses it.', SRC_TABLE, 'none', 'Move in the same request as the VM.'),
    'microsoft.compute/availabilitysets': ('move', 'Supported, but VMs in an availability set cannot be moved individually.', SRC_VM, 'none', 'Move the set together with all its VMs.'),
    'microsoft.compute/images': ('move', 'Supported.', SRC_TABLE, 'none', 'Move with the group.'),
    'microsoft.compute/snapshots': ('move', 'Full snapshots move; incremental snapshots do not.', SRC_TABLE, 'none', 'Check each snapshot is full, not incremental.'),
    'microsoft.compute/virtualmachinescalesets': ('move', 'Supported, except scale sets that use a Standard SKU load balancer or Standard public IP.', SRC_VM, 'none', 'Check the load balancer and public IP SKU.'),
    'microsoft.compute/galleries': ('rebuild', 'Compute galleries cannot be moved.', SRC_TABLE, 'stateless', 'Create a gallery in the destination and replicate or re-publish image versions.'),
    'microsoft.compute/sshpublickeys': ('rebuild', 'SSH public key resources cannot be moved.', SRC_TABLE, 'reconfig', 'Re-create the key resource from the public key.'),
    'microsoft.network/virtualnetworks': ('move', 'Supported. Moves with every resource that depends on it; same-region moves do not interrupt networking.', SRC_NET, 'none', 'Move with all NICs and dependent resources.'),
    'microsoft.network/networkinterfaces': ('move', 'Supported. Moves with the VM and the virtual network.', SRC_NET, 'none', 'Move with the VM.'),
    'microsoft.network/networksecuritygroups': ('move', 'Supported.', SRC_TABLE, 'none', 'Move with the group.'),
    'microsoft.network/applicationsecuritygroups': ('move', 'Supported.', SRC_TABLE, 'none', 'Move with the group.'),
    'microsoft.network/publicipaddresses': ('move', 'Basic SKU public IPs move. Standard SKU public IPs cannot move across subscriptions.', SRC_NET, 'none', 'Check the SKU.'),
    'microsoft.network/publicipprefixes': ('move', 'Supported.', SRC_TABLE, 'none', 'Move with the group.'),
    'microsoft.network/loadbalancers': ('move', 'Basic SKU load balancers move. Standard SKU load balancers cannot move across subscriptions.', SRC_TABLE, 'none', 'Check the SKU.'),
    'microsoft.network/privateendpoints': ('move', 'Supported only when the linked service is one of the supported private-link types; otherwise it cannot move.', SRC_NET, 'none', 'Check the linked service type. Must be in the Succeeded state.'),
    'microsoft.network/privatednszones': ('move', 'Supported (with virtual network links).', SRC_TABLE, 'none', 'Move; re-check the links after the virtual network moves.'),
    'microsoft.network/privatednszones/virtualnetworklinks': ('move', 'Supported.', SRC_TABLE, 'none', 'Moves with the zone.'),
    'microsoft.network/dnszones': ('move', 'Supported.', SRC_TABLE, 'none', 'Move with the group.'),
    'microsoft.network/routetables': ('move', 'Supported. Check that next-hop addresses still exist after the move.', SRC_TABLE, 'none', 'Move with the group.'),
    'microsoft.network/localnetworkgateways': ('move', 'Supported, but it is only useful with a virtual network gateway, which cannot move.', SRC_TABLE, 'none', 'Move or re-create with the gateway.'),
    'microsoft.network/trafficmanagerprofiles': ('move', 'Supported.', SRC_TABLE, 'none', 'Move with the group.'),
    'microsoft.network/connections': ('rebuild', 'A connection depends on a virtual network gateway, and gateways cannot move.', SRC_TABLE, 'gateway', 'Re-create with the gateway in the destination.'),
    'microsoft.network/virtualnetworkgateways': ('rebuild', 'Virtual network gateways cannot be moved.', SRC_TABLE, 'gateway', 'Deploy a new gateway in the destination, re-create connections, update the on-premises device. Expect a new public IP.'),
    'microsoft.network/applicationgateways': ('rebuild', 'Application Gateway cannot be moved.', SRC_TABLE, 'stateless', 'Redeploy from template; re-bind certificates and listeners; update DNS.'),
    'microsoft.network/azurefirewalls': ('rebuild', 'Azure Firewall cannot be moved.', SRC_TABLE, 'stateless', 'Redeploy with the firewall policy; update route-table next hops and any allow-lists that used the old IP.'),
    'microsoft.network/natgateways': ('rebuild', 'NAT gateways cannot be moved.', SRC_TABLE, 'ip', 'Create a new NAT gateway and associate it to the subnets; the outbound IP changes.'),
    'microsoft.network/bastionhosts': ('rebuild', 'Bastion cannot be moved across subscriptions.', SRC_TABLE, 'stateless', 'Redeploy Bastion in the destination virtual network.'),
    'microsoft.network/privatelinkservices': ('rebuild', 'Private link services cannot be moved.', SRC_TABLE, 'reconfig', 'Re-create and re-approve the consumer connections.'),
    'microsoft.network/ddosprotectionplans': ('rebuild', 'DDoS protection plans cannot be moved.', SRC_TABLE, 'stateless', 'Create a plan in the destination and re-link virtual networks.'),
    'microsoft.network/networkwatchers': ('rebuild', 'Network Watcher cannot move across subscriptions; it is created per subscription and region.', SRC_TABLE, 'reconfig', 'Let Azure create it in the destination; re-create flow logs and monitors.'),
    'microsoft.network/frontdoors': ('rebuild', 'Front Door (classic) cannot be moved.', SRC_TABLE, 'stateless', 'Migrate to Front Door Standard/Premium in the destination.'),
    'microsoft.storage/storageaccounts': ('move', 'Supported.', SRC_TABLE, 'none', 'Check network rules and private endpoints.'),
    'microsoft.sql/servers': ('move', 'Supported. A server moves with all its databases; databases must be in the same resource group as the server.', SRC_TABLE, 'none', 'Move the server and databases in one request.'),
    'microsoft.sql/servers/databases': ('move', 'Moves with its server.', SRC_TABLE, 'none', 'Moves with the server.'),
    'microsoft.sql/servers/elasticpools': ('move', 'Moves with its server.', SRC_TABLE, 'none', 'Moves with the server.'),
    'microsoft.sql/managedinstances': ('rebuild', 'SQL managed instances cannot be moved to another subscription.', SRC_TABLE, 'heavy', 'Create a managed instance in the destination and migrate by native backup/restore or the managed instance link; plan a cutover window.'),
    'microsoft.web/sites': ('move', 'Supported with limits: move all App Service resources in the resource group together; the destination group must hold none.', SRC_APP, 'none', 'Move the apps, plans and certificates in one request.'),
    'microsoft.web/serverfarms': ('move', 'Supported with the same App Service limits.', SRC_APP, 'none', 'Move with the apps.'),
    'microsoft.web/certificates': ('prep', 'Uploaded or imported certificates must be deleted and re-uploaded; free managed certificates cannot move.', SRC_APP, 'reconfig', 'Delete, move the app, re-upload or re-create the certificate.'),
    'microsoft.web/hostingenvironments': ('rebuild', 'App Service Environments cannot be moved.', SRC_APP, 'heavy', 'Deploy a new ASE in the destination and re-create the apps there (backup and restore).'),
    'microsoft.keyvault/vaults': ('move', 'Supported, except key vaults that are used to encrypt disks.', SRC_TABLE, 'none', 'Confirm no disk encryption set or ADE VM uses it. Vault access policies stay (same tenant).'),
    'microsoft.recoveryservices/vaults': ('prep', 'Supported for Azure Backup vaults in the same tenant, with limits: only one vault per region can be moved at a time; if the vault holds VM backup data, the protected VMs must move to the same subscription; vaults with cross-subscription protected VMs cannot move; a customer-managed-key encrypted vault is not supported; the region cannot change. Azure Site Recovery vaults are moved manually.', SRC_RSV, 'reconfig',
                                         'Move VMs and vault to the same subscription in one plan, one vault per region at a time. Re-check backup after the move. If the VMs do not move, their existing recovery points stay in the vault until they expire. (Source: Azure Backup move article, read through search results; the page itself could not be opened.)'),
    'microsoft.operationalinsights/workspaces': ('move', 'Supported. Unlink any linked automation account first.', SRC_TABLE, 'none', 'Unlink the automation account, move, re-link.'),
    'microsoft.operationsmanagement/solutions': ('move', 'Supported.', SRC_TABLE, 'none', 'Moves with the workspace.'),
    'microsoft.insights/components': ('move', 'Supported, but the resource ID changes; data sent under the old ID is only reachable through the Log Analytics workspace.', SRC_TABLE, 'none', 'Update instrumentation references if they use the resource ID.'),
    'microsoft.managedidentity/userassignedidentities': ('rebuild', 'User-assigned managed identities cannot be moved.', SRC_TABLE, 'identity', 'Create a new identity in the destination, re-assign it to every resource that uses it, and recreate its role assignments.'),
    'microsoft.containerservice/managedclusters': ('rebuild', 'AKS clusters cannot be moved, and moving the virtual network of a cluster stops the cluster.', SRC_TABLE, 'stateful', 'Create a new cluster in the destination; redeploy workloads (GitOps/Helm); migrate persistent volumes (snapshots or Velero); cut over ingress.'),
    'microsoft.dbformysql/flexibleservers': ('move', 'Supported.', SRC_TABLE, 'none', 'Move with the group.'),
    'microsoft.dbformysql/servers': ('move', 'Supported.', SRC_TABLE, 'none', 'Move with the group.'),
    'microsoft.dbforpostgresql/flexibleservers': ('move', 'Supported.', SRC_TABLE, 'none', 'Move with the group.'),
    'microsoft.dbforpostgresql/servers': ('move', 'Supported.', SRC_TABLE, 'none', 'Move with the group.'),
    'microsoft.cache/redis': ('move', 'Supported, unless the cache is configured with a virtual network.', SRC_TABLE, 'none', 'Check for virtual network injection.'),
    'microsoft.eventhub/namespaces': ('move', 'Supported.', SRC_TABLE, 'none', 'Move with the group.'),
    'microsoft.servicebus/namespaces': ('move', 'Supported.', SRC_TABLE, 'none', 'Move with the group.'),
    'microsoft.cognitiveservices/accounts': ('move', 'Supported.', SRC_TABLE, 'none', 'Move with the group.'),
}
_M = lambda why, how='Move with the group.', d='none': ('move', why, SRC_TABLE, d, how)
_R = lambda why, how, d='stateless': ('rebuild', why, SRC_TABLE, d, how)
T.update({
    'microsoft.automation/automationaccounts': _M('Supported. System- and user-assigned managed identities move automatically with the Automation account. Runbooks must be in the same resource group as the account.', 'Move the account with its runbooks.'),
    'microsoft.cdn/profiles': _M('Supported, including Azure Front Door Standard/Premium profiles, endpoints, routes and WAF policies.'),
    'microsoft.containerregistry/registries': _M('Supported.'),
    'microsoft.datafactory/factories': _M('Supported.'),
    'microsoft.databricks/workspaces': _R('Databricks workspaces cannot be moved.', 'Create a workspace in the destination and migrate notebooks, jobs, clusters and data (export/import or Terraform).', 'stateful'),
    'microsoft.databricks/accessconnectors': _R('Databricks access connectors cannot be moved.', 'Re-create with the workspace and re-grant storage access.', 'reconfig'),
    'microsoft.apimanagement/service': _M('Supported, except an API Management service on the Consumption SKU.', 'Check the SKU; move with the group.'),
    'microsoft.appconfiguration/configurationstores': _M('Supported.'),
    'microsoft.batch/batchaccounts': _M('Supported.'),
    'microsoft.botservice/botservices': _M('Supported.'),
    'microsoft.communication/communicationservices': _M('Supported. A resource with attached phone numbers cannot move to a subscription in a different data location or one that does not support phone numbers.', 'Check phone numbers and data location.'),
    'microsoft.containerinstance/containergroups': _R('Container groups cannot be moved.', 'Redeploy the container group in the destination from its template.', 'stateless'),
    'microsoft.datamigration/services': _R('Database Migration Service resources cannot be moved.', 'Re-create the migration service and projects in the destination.', 'reconfig'),
    'microsoft.datamigration/sqlmigrationservices': _R('SQL migration services cannot be moved.', 'Re-create in the destination.', 'reconfig'),
    'microsoft.desktopvirtualization/hostpools': _M('Supported.'), 'microsoft.desktopvirtualization/workspaces': _M('Supported.'),
    'microsoft.desktopvirtualization/applicationgroups': _M('Supported.'), 'microsoft.desktopvirtualization/scalingplans': _M('Supported.'),
    'microsoft.hdinsight/clusters': ('prep', 'Supported, but the cluster networking resources (NICs, load balancers) cannot move across subscriptions. Move other resources such as the storage account first, then move the cluster on its own.', SRC_TABLE, 'reconfig', 'Move the storage account first, then the cluster alone.'),
    'microsoft.hybridcompute/machines': _M('Supported (Azure Arc-enabled servers).'),
    'microsoft.logic/workflows': _M('Supported.'), 'microsoft.logic/integrationaccounts': _M('Supported.'),
    'microsoft.documentdb/databaseaccounts': _M('Supported for Azure Cosmos DB accounts that use request units. Mongo vCore clusters and Cassandra managed instances are not supported.', 'Check the account type.'),
    'microsoft.documentdb/mongoclusters': _R('Azure DocumentDB (Mongo vCore) clusters cannot be moved.', 'Create a cluster in the destination and migrate the data.', 'stateful'),
    'microsoft.documentdb/cassandraclusters': _R('Managed Instance for Apache Cassandra cannot be moved.', 'Create a cluster in the destination and migrate the data.', 'stateful'),
    'microsoft.insights/actiongroups': _M('Supported.'), 'microsoft.insights/alertrules': _M('Supported.'), 'microsoft.insights/scheduledqueryrules': _M('Supported.'),
    'microsoft.insights/metricalerts': _R('Metric alert rules cannot be moved.', 'Re-create the alert rules in the destination (export and redeploy the template).', 'reconfig'),
    'microsoft.insights/diagnosticsettings': _R('Diagnostic settings cannot be moved.', 'Re-create them on the moved resources, pointing at the workspace or storage in the destination.', 'reconfig'),
    'microsoft.devices/iothubs': _M('Supported.'), 'microsoft.eventgrid/topics': _M('Supported.'), 'microsoft.eventgrid/domains': _M('Supported.'), 'microsoft.eventgrid/systemtopics': _M('Supported.'),
    'microsoft.kusto/clusters': _M('Supported.'), 'microsoft.purview/accounts': _M('Supported.'),
    'microsoft.maintenance/maintenanceconfigurations': _R('Maintenance configurations cannot be moved.', 'Re-create the configuration and re-assign it to the moved resources.', 'reconfig'),
    'microsoft.machinelearningservices/workspaces': _R('Azure Machine Learning workspaces cannot be moved.', 'Create a workspace in the destination and re-register models, datasets and endpoints.', 'stateful'),
    'microsoft.search/searchservices': _M('Supported.'),
    'microsoft.synapse/workspaces': _R('Synapse workspaces cannot be moved.', 'Create a workspace in the destination and redeploy pipelines, pools and data.', 'stateful'),
    'microsoft.sql/instancepools': _R('SQL instance pools cannot be moved.', 'Re-create in the destination.', 'heavy'), 'microsoft.sql/virtualclusters': _R('SQL virtual clusters cannot be moved.', 'Re-create in the destination.', 'heavy'),
    'microsoft.streamanalytics/clusters': _R('Stream Analytics clusters cannot be moved.', 'Re-create in the destination.', 'stateless'),
    'microsoft.streamanalytics/streamingjobs': _M('Supported, but a job cannot be moved while it is running.', 'Stop the job, move, start it again.'),
    'microsoft.signalrservice/signalr': _M('Supported.'), 'microsoft.storagesync/storagesyncservices': _M('Supported.'),
    'microsoft.virtualmachineimages/imagetemplates': _R('Image templates cannot be moved.', 'Re-create the image template in the destination.', 'reconfig'),
    'microsoft.resources/deployments': _R('Deployment records cannot be moved.', 'Nothing to do: deployment history is not needed after the move.', 'none'),
    'microsoft.authorization/locks': _R('Resource locks cannot be moved.', 'Re-create the locks after the move.', 'none'),
    'microsoft.authorization/policyassignments': _R('Policy assignments cannot be moved.', 'Re-apply policy through the destination landing zone.', 'none'),
})
UNKNOWN = ('validate', 'This resource type is not in the verified table used by this tool.', SRC_TABLE, 'none', 'Run validateMoveResources against the destination and read the result before planning.')
PE_OK = {'microsoft.aadiam/privatelinkforazuread', 'microsoft.documentdb/databaseaccounts', 'microsoft.kusto/clusters', 'microsoft.signalrservice/signalr', 'microsoft.signalrservice/webpubsub', 'microsoft.sql/servers',
         'microsoft.storagesync/storagesyncservices', 'microsoft.synapse/workspaces', 'microsoft.synapse/privatelinkhubs', 'microsoft.hybridcompute/privatelinkscopes', 'microsoft.dbformysql/flexibleservers'}
# the private-link types above are verified in SRC_NET; Storage accounts are NOT in that list, so a private endpoint to storage cannot move and must be re-created.


def _low(x):
    return str(x or '').lower()


def _sku(r):
    s = r.get('sku')
    if isinstance(s, dict):
        return _low(s.get('name') or s.get('tier'))
    return _low(s)


def _p(r):
    return r.get('properties') if isinstance(r.get('properties'), dict) else {}


def _res(r, cls, why, src, dt_, how, flags=None):
    return {'cls': cls, 'why': why, 'source': src, 'downtime': dt_, 'how': how, 'flags': flags or []}


def classify(r, ctx):
    t = _low(r.get('type'))
    p = _p(r)
    base = T.get(t)
    child = False
    if not base:
        parent = '/'.join(t.split('/')[:2])
        if parent != t and parent in T:
            base, child = T[parent], True
        else:
            base = UNKNOWN
    cls, why, src, dtc, how = base
    flags = []
    rid = _low(r.get('id'))
    if child:
        return _res(r, cls if cls != 'rebuild' else 'rebuild', 'Child of ' + parent + '; it follows its parent. ' + why, src, dtc if cls == 'rebuild' else 'none', 'Moves or is re-created with its parent.', ['child'])
    if t == 'microsoft.compute/virtualmachines':
        steps = []
        if r.get('plan'):
            return _res(r, 'rebuild', 'The VM uses a Marketplace plan; these VMs cannot move across subscriptions.', SRC_VM, 'stateful',
                        'Clone the OS disk to the destination, accept the Marketplace terms there and re-create the VM from the disk with the same plan.', ['marketplace plan'])
        if _low(p.get('priority')) == 'low':
            return _res(r, 'rebuild', 'Low-priority VMs cannot move across resource groups or subscriptions.', SRC_VM, 'stateful', 'Re-create the VM in the destination.', ['low priority'])
        if rid in ctx['ade']:
            steps.append('Disable Azure Disk Encryption (az vm encryption disable), move, then re-enable it in the destination.')
            flags.append('Azure Disk Encryption')
        if _low(((p.get('osProfile') or {}).get('windowsConfiguration') or {}).get('patchSettings', {}).get('patchMode')) == 'automaticbyplatform' or _low(((p.get('osProfile') or {}).get('linuxConfiguration') or {}).get('patchSettings', {}).get('patchMode')) == 'automaticbyplatform':
            steps.append('Platform-orchestrated patching: scheduled patching configurations cannot move; remove the maintenance assignment first and re-assign it afterwards.')
            flags.append('scheduled patching')
        if rid in ctx['std_pip_vms']:
            steps.append('Disassociate the Standard SKU public IP before moving; the VM gets a new public IP afterwards (update DNS and firewall allow-lists).')
            flags.append('Standard public IP')
        if rid in ctx['backup']:
            steps.append('Backup-protected: stop backup (keep data), delete the VM restore point collection, move the VM, then reconfigure backup.')
            flags.append('Azure Backup')
        if (p.get('availabilitySet') or {}).get('id'):
            flags.append('availability set')
        if steps:
            return _res(r, 'prep', 'Supported, but: ' + ' '.join(steps), SRC_VM, 'reconfig' if 'Azure Disk Encryption' not in flags else 'stateless', ' '.join(steps), flags)
    if t == 'microsoft.compute/snapshots' and p.get('incremental'):
        return _res(r, 'rebuild', 'Incremental snapshots cannot be moved.', SRC_TABLE, 'none', 'Take a new snapshot in the destination or restore from the disk.', ['incremental'])
    if t == 'microsoft.compute/virtualmachinescalesets':
        nic = str(((p.get('virtualMachineProfile') or {}).get('networkProfile') or {}))
        if 'loadBalancerBackendAddressPools' in nic or 'publicIPAddressConfiguration' in nic or _low(p.get('priority')) == 'low':
            return _res(r, 'rebuild', 'The scale set uses a load balancer or public IP configuration; Standard SKU load balancers and public IPs block a subscription move (the SKU is not visible here, so it is treated as blocked). [N]',
                        SRC_VM, 'stateless', 'Redeploy the scale set and its load balancer in the destination from the template.', ['load balancer'])
    if t == 'microsoft.network/publicipaddresses' and _sku(r) == 'standard':
        return _res(r, 'rebuild', 'Standard SKU public IPs cannot move across subscriptions, and neither can resources associated with them.', SRC_NET, 'ip',
                    'Create a new Standard public IP in the destination. The address changes: update DNS and every allow-list that uses it.', ['Standard SKU'])
    if t == 'microsoft.network/loadbalancers' and _sku(r) == 'standard':
        return _res(r, 'rebuild', 'Standard SKU load balancers cannot move across subscriptions.', SRC_TABLE, 'stateless',
                    'Deploy a new Standard load balancer in the destination, re-add backend pools and rules; the frontend IP changes unless re-created from a new public IP and DNS is updated.', ['Standard SKU'])
    if t == 'microsoft.network/networkinterfaces' and rid in ctx['std_pip_nics']:
        return _res(r, 'prep', 'The NIC uses a Standard SKU public IP, which blocks a subscription move.', SRC_NET, 'ip', 'Disassociate the public IP from the NIC before moving.', ['Standard public IP'])
    if t == 'microsoft.network/privateendpoints':
        tgt = ''
        for c in (p.get('privateLinkServiceConnections') or []) + (p.get('manualPrivateLinkServiceConnections') or []):
            sid = _low((c.get('properties') or {}).get('privateLinkServiceId'))
            parts = sid.split('/providers/')
            if len(parts) > 1:
                tgt = '/'.join(parts[1].split('/')[:2])
        if tgt in PE_OK:
            return _res(r, 'prep', f'Private endpoint to {tgt}: this link type supports a move; the endpoint must be in the Succeeded state.', SRC_NET, 'reconfig', 'Check the state, move with the resource, then verify the DNS zone link.', ['private endpoint'])
        return _res(r, 'rebuild', f'Private endpoints to {tgt or "this service"} cannot move (only a short list of private-link types supports it).', SRC_NET, 'reconfig',
                    'Delete and re-create the private endpoint in the destination; re-create the private DNS zone group and approve the connection.', ['private endpoint'])
    if t == 'microsoft.network/virtualnetworks':
        peers = p.get('virtualNetworkPeerings') or []
        nav = any((s.get('properties') or {}).get('resourceNavigationLinks') or (s.get('properties') or {}).get('serviceAssociationLinks') for s in (p.get('subnets') or []))
        if nav:
            return _res(r, 'rebuild', 'A subnet has resource navigation links (for example a delegated service such as Databricks); this blocks a subscription move.', SRC_NET, 'stateful', 'Re-create the virtual network and the delegated service in the destination.', ['navigation links'])
        if peers:
            return _res(r, 'prep', f'{len(peers)} peering(s): disable the peerings, move the virtual network, then re-enable them. Traffic across the peering stops while it is disabled.', SRC_NET, 'reconfig',
                        'Disable peering, move, re-create peering on both sides.', ['peering'])
    if t == 'microsoft.web/sites':
        steps = []
        if p.get('virtualNetworkSubnetId'):
            steps.append('Remove virtual network integration and reconnect it after the move.')
        if p.get('privateEndpointConnections'):
            steps.append('Delete the private endpoints and re-create them after the move.')
        if (p.get('hostingEnvironmentProfile') or {}).get('id'):
            steps.append('The app is on an App Service Environment: it can move, but stays associated with the original environment.')
        if steps:
            return _res(r, 'prep', ' '.join(steps), SRC_APP, 'reconfig', ' '.join(steps), ['App Service networking'])
    if t == 'microsoft.apimanagement/service' and _sku(r) == 'consumption':
        return _res(r, 'rebuild', 'An API Management service on the Consumption SKU cannot be moved.', SRC_TABLE, 'stateless', 'Deploy a new instance in the destination and import the APIs (APIOps or backup and restore).', ['Consumption SKU'])
    if t == 'microsoft.streamanalytics/streamingjobs' and _low(p.get('jobState')) == 'running':
        return _res(r, 'prep', 'The job is running; Stream Analytics jobs cannot be moved while running.', SRC_TABLE, 'reconfig', 'Stop the job, move it, start it again.', ['running job'])
    if t == 'microsoft.recoveryservices/vaults' and (p.get('encryption') or {}).get('keyVaultProperties'):
        return _res(r, 'rebuild', 'The vault is encrypted with a customer-managed key, which blocks a move.', SRC_RSV, 'heavy', 'Create a vault in the destination and re-protect the workloads; keep the old vault until its recovery points expire.', ['CMK'])
    if t == 'microsoft.storage/storageaccounts':
        acl = p.get('networkAcls') or {}
        steps = []
        if acl.get('virtualNetworkRules'):
            steps.append('Firewall rules reference subnets: re-apply them if the virtual network moves or is re-created. [N]')
        if p.get('privateEndpointConnections'):
            steps.append('Private endpoints to storage cannot move: re-create them.')
        if steps:
            return _res(r, 'prep', ' '.join(steps), SRC_NET if p.get('privateEndpointConnections') else SRC_TABLE, 'reconfig', ' '.join(steps), ['network rules'])
    if t == 'microsoft.cache/redis' and p.get('subnetId'):
        return _res(r, 'rebuild', 'The cache is configured with a virtual network; it cannot move to another subscription.', SRC_TABLE, 'stateful', 'Create a new cache in the destination and migrate data (export/import or geo-replication).', ['VNet injected'])
    if t == 'microsoft.operationalinsights/workspaces' and ctx['automation']:
        return _res(r, 'prep', 'Automation accounts exist in the estate; unlink any account linked to this workspace before the move.', SRC_TABLE, 'reconfig', 'Unlink, move, re-link.', ['linked automation'])
    if t == 'microsoft.keyvault/vaults':
        flags = ['RBAC authorisation'] if p.get('enableRbacAuthorization') else []
        if p.get('enableRbacAuthorization'):
            return _res(r, 'move', why + ' The vault uses Azure RBAC for data access: its role assignments do not move and must be recreated.', src, dtc, how, flags)
    uai = list((r.get('identity') or {}).get('userAssignedIdentities') or {}) if isinstance(r.get('identity'), dict) else []
    if uai and cls == 'move' and t != 'microsoft.automation/automationaccounts':
        flags.append('user-assigned identity')
        why += ' It uses a user-assigned managed identity, which cannot move: re-assign a new identity after the move.'
        return _res(r, 'prep', why, src, 'identity', 'Create the replacement identity, re-assign it, recreate role assignments.', flags)
    return _res(r, cls, why, src, dtc, how, flags)


def _context(inv, ev):
    nic_pip, std_pip = {}, set()
    for r in inv:
        t = _low(r.get('type'))
        if t == 'microsoft.network/publicipaddresses' and _sku(r) == 'standard':
            std_pip.add(_low(r.get('id')))
    std_nics = set()
    for r in inv:
        if _low(r.get('type')) == 'microsoft.network/networkinterfaces':
            for c in (_p(r).get('ipConfigurations') or []):
                pid = _low(((c.get('properties') or {}).get('publicIPAddress') or {}).get('id'))
                if pid in std_pip:
                    std_nics.add(_low(r.get('id')))
    vms = set()
    for r in inv:
        if _low(r.get('type')) == 'microsoft.compute/virtualmachines':
            for n in ((_p(r).get('networkProfile') or {}).get('networkInterfaces') or []):
                if _low(n.get('id')) in std_nics:
                    vms.add(_low(r.get('id')))
    ade = set()
    for r in inv:
        if _low(r.get('type')) == 'microsoft.compute/virtualmachines/extensions' and 'azurediskencryption' in _low(r.get('name')):
            ade.add(_low(r.get('id')).split('/extensions/')[0])
    return {'std_pip_nics': std_nics, 'std_pip_vms': vms, 'ade': ade, 'backup': set(ev.get('backup') or []),
            'automation': any(_low(r.get('type')) == 'microsoft.automation/automationaccounts' for r in inv)}


def _fmt(mins):
    if mins <= 0:
        return 'none'
    if mins < 90:
        return f'{int(mins)} min'
    h = mins / 60
    return f'{h:.1f} h' if h < 48 else f'{h / 24:.1f} days'


DIAG_TYPES = ('microsoft.keyvault/vaults', 'microsoft.sql/servers/databases', 'microsoft.sql/servers', 'microsoft.storage/storageaccounts', 'microsoft.web/sites', 'microsoft.network/azurefirewalls', 'microsoft.network/applicationgateways',
              'microsoft.network/loadbalancers', 'microsoft.network/networksecuritygroups', 'microsoft.network/virtualnetworkgateways', 'microsoft.network/publicipaddresses', 'microsoft.containerservice/managedclusters',
              'microsoft.recoveryservices/vaults', 'microsoft.operationalinsights/workspaces', 'microsoft.eventhub/namespaces', 'microsoft.servicebus/namespaces', 'microsoft.cache/redis', 'microsoft.apimanagement/service',
              'microsoft.documentdb/databaseaccounts', 'microsoft.dbformysql/flexibleservers', 'microsoft.dbforpostgresql/flexibleservers', 'microsoft.automation/automationaccounts', 'microsoft.logic/workflows',
              'microsoft.datafactory/factories', 'microsoft.cognitiveservices/accounts', 'microsoft.cdn/profiles', 'microsoft.containerregistry/registries', 'microsoft.network/bastionhosts', 'microsoft.compute/virtualmachines')
DIAG_MAX = 400


def collect_extra(call, tenant, inv, subs, arm, progress=lambda m: None, budget_s=150):
    """Read-only evidence the move decision needs and Resource Graph does not hold: resource locks (per subscription) and diagnostic settings (per resource, bounded). Never raises."""
    import time
    t0 = time.time()
    out = {'locks': [], 'locks_ok': {}, 'diag': [], 'diag_checked': 0, 'diag_candidates': 0, 'diag_note': '', 'errors': []}
    for sub in subs:
        progress('Reading resource locks…')
        url = f'{arm}/subscriptions/{sub}/providers/Microsoft.Authorization/locks?api-version=2016-09-01'
        try:
            pages = 0
            while url and pages < 20:
                d = call('GET', url, None, tenant) or {}
                for x in d.get('value') or []:
                    rid = x.get('id') or ''
                    out['locks'].append({'name': x.get('name'), 'level': (x.get('properties') or {}).get('level'), 'scope': rid.split('/providers/Microsoft.Authorization/locks')[0], 'notes': (x.get('properties') or {}).get('notes') or ''})
                url, pages = d.get('nextLink'), pages + 1
            out['locks_ok'][sub] = True
        except Exception as e:
            out['locks_ok'][sub] = False
            out['errors'].append(f'locks {sub}: {str(e)[:150]}')
    cand = [r for r in inv if _low(r.get('type')) in DIAG_TYPES]
    cand.sort(key=lambda r: DIAG_TYPES.index(_low(r.get('type'))))
    out['diag_candidates'] = len(cand)
    for r in cand[:DIAG_MAX]:
        if time.time() - t0 > budget_s:
            out['diag_note'] = 'Stopped at the time budget.'
            break
        if out['diag_checked'] % 25 == 0:
            progress(f'Reading diagnostic settings ({out["diag_checked"]} of {min(len(cand), DIAG_MAX)})…')
        try:
            d = call('GET', f"{arm}{r.get('id')}/providers/Microsoft.Insights/diagnosticSettings?api-version=2021-05-01-preview", None, tenant) or {}
            out['diag_checked'] += 1
            for x in d.get('value') or []:
                pr = x.get('properties') or {}
                out['diag'].append({'resource': r.get('name'), 'type': r.get('type'), 'rg': r.get('resourceGroup'), 'setting': x.get('name'), 'workspace': (pr.get('workspaceId') or '').split('/')[-1], 'storage': (pr.get('storageAccountId') or '').split('/')[-1],
                                    'eventhub': bool(pr.get('eventHubAuthorizationRuleId'))})
        except Exception as e:
            out['errors'].append(f"diagnostic settings {r.get('name')}: {str(e)[:100]}")
            if len(out['errors']) > 12:
                out['diag_note'] = 'Stopped after repeated errors.'
                break
    if len(cand) > DIAG_MAX and not out['diag_note']:
        out['diag_note'] = f'Checked the {DIAG_MAX} most important of {len(cand)} resources that can have diagnostic settings; the rest must be exported from the portal or by policy.'
    return out


def build(ev, subs, target='', now=None):
    """Plan for moving the selected subscriptions' resources into `target` (a subscription id or name, free text)."""
    inv = ev.get('inventory') or []
    ctx = _context(inv, ev)
    rows, types, rgs = [], {}, {}
    ids_uai = {}
    for r in inv:
        c = classify(r, ctx)
        key = (_low(r.get('subscriptionId')), _low(r.get('resourceGroup')))
        row = {'name': r.get('name'), 'type': r.get('type'), 'rg': r.get('resourceGroup'), 'sub': r.get('subscriptionId'), 'location': r.get('location'), **c}
        if c['cls'] == 'move':
            row = {k: row[k] for k in ('name', 'type', 'rg', 'sub', 'location', 'cls', 'flags')}   # reason and steps come from the type table; keeps the stored result small
        rows.append(row)
        t = types.setdefault(_low(r.get('type')), {'type': r.get('type'), 'count': 0, 'cls': c['cls'], 'why': c['why'], 'source': c['source'], 'how': c['how'], 'downtime': c['downtime'], 'mix': {}})
        t['count'] += 1
        t['mix'][c['cls']] = t['mix'].get(c['cls'], 0) + 1
        if ORDER[c['cls']] > ORDER[t['cls']]:
            t.update(cls=c['cls'], why=c['why'], how=c['how'], downtime=c['downtime'], source=c['source'])
        g = rgs.setdefault(key, {'sub': r.get('subscriptionId'), 'rg': r.get('resourceGroup'), 'count': 0, 'move': 0, 'prep': 0, 'rebuild': 0, 'validate': 0, 'items': [], 'core': False, 'flags': set()})
        g['count'] += 1
        g[c['cls']] += 1
        g['flags'].update(c['flags'])
        if _low(r.get('type')) in ('microsoft.network/azurefirewalls', 'microsoft.network/virtualnetworkgateways', 'microsoft.network/bastionhosts'):
            g['core'] = True
        if c['cls'] in ('prep', 'rebuild', 'validate') and 'child' not in c['flags']:
            g['items'].append(row)
        if isinstance(r.get('identity'), dict):
            for u in (r['identity'].get('userAssignedIdentities') or {}):
                ids_uai[_low(u)] = ids_uai.get(_low(u), 0) + 1
    # virtual-network groups that span resource groups must be consolidated before a subscription move
    vnet_rg = {}
    for r in inv:
        if _low(r.get('type')) == 'microsoft.network/networkinterfaces':
            for c in (_p(r).get('ipConfigurations') or []):
                sid = _low((c.get('properties') or {}).get('subnet', {}).get('id'))
                if sid and '/subnets/' in sid:
                    vnet_rg.setdefault(sid.split('/subnets/')[0], set()).add((_low(r.get('subscriptionId')), _low(r.get('resourceGroup'))))
    span = []
    for vn, s in vnet_rg.items():
        vnr = next((r for r in inv if _low(r.get('id')) == vn), None)
        if vnr:
            s = s | {(_low(vnr.get('subscriptionId')), _low(vnr.get('resourceGroup')))}
        if len(s) > 1:
            span.append({'vnet': vn.split('/')[-1], 'groups': sorted(x[1] for x in s)})
    out_rgs = []
    for key, g in rgs.items():
        wave = 3 if g['rebuild'] else 2 if g['prep'] or g['validate'] else 1
        lo = hi = hv = 0
        for it in g['items']:
            a, b = DT[it['downtime']]
            lo = max(lo, a)
            if it['downtime'] in ('stateful', 'heavy'):
                hv = max(hv, b)          # data-bearing rebuilds run as parallel workstreams: the longest one sets the window
            else:
                hi += b                  # short reconfigurations are done one after another in the window
        hi += hv
        batches = max(1, math.ceil(g['count'] / BATCH))
        out_rgs.append({'sub': g['sub'], 'rg': g['rg'], 'count': g['count'], 'move': g['move'], 'prep': g['prep'], 'rebuild': g['rebuild'], 'validate': g['validate'], 'wave': wave, 'core': g['core'],
                        'batches': batches, 'freeze_h': FREEZE_H, 'downtime_low': lo, 'downtime_high': hi, 'downtime_text': 'none for moved resources' if not hi else f'{_fmt(lo)} to {_fmt(hi)}',
                        'flags': sorted(g['flags']), 'spans_vnet': any(g['rg'] and _low(g['rg']) in [_low(x) for x in s['groups']] for s in span)})
    out_rgs.sort(key=lambda x: (x['wave'], -x['count']))
    tot = {k: sum(1 for r in rows if r['cls'] == k and 'child' not in r['flags']) for k in CLS}
    tot['children'] = sum(1 for r in rows if 'child' in r['flags'])
    tot['resources'] = len(rows)
    rb = [r for r in rows if r['cls'] == 'rebuild' and 'child' not in r['flags']]
    rbg = {}
    for r in rb:
        d = rbg.setdefault(r['type'], {'type': r['type'], 'count': 0, 'how': r['how'], 'why': r['why'], 'downtime': r['downtime'], 'names': []})
        d['count'] += 1
        d['names'].append(f"{r['name']} ({r['rg']})")
    rbl = []
    for d in rbg.values():
        a, b = DT[d['downtime']]
        d['estimate'] = f'{_fmt(a)} to {_fmt(b)} per resource' if b else 'minimal'
        d['names'] = d['names'][:40]
        rbl.append(d)
    rbl.sort(key=lambda d: -DT[d['downtime']][1])
    rbac = ev.get('rbac') or []
    low_scope = [x for x in rbac if '/resourcegroups/' in _low(x.get('scope'))]
    pol = [x for x in (ev.get('policy') or []) if '/resourcegroups/' in _low(x.get('scope'))]
    plans = {s: sorted(k for k, v in (v or {}).items() if _low(v) == 'standard') for s, v in (ev.get('defender_plans') or {}).items()}
    worst_h = max([r['downtime_high'] for r in out_rgs] + [0])
    ex = ev.get('migration_extra')
    locks, diag = [], {}
    sysmi = [r for r in inv if isinstance(r.get('identity'), dict) and 'systemassigned' in _low(r['identity'].get('type'))]
    if ex:
        for l in ex['locks']:
            sc = _low(l['scope'])
            ro = _low(l['level']) == 'readonly'
            kind = 'resource group' if '/resourcegroups/' in sc and '/providers/' not in sc else 'subscription' if '/resourcegroups/' not in sc else 'resource'
            rgn = sc.split('/resourcegroups/')[1].split('/')[0] if '/resourcegroups/' in sc else ''
            locks.append({**l, 'kind': kind, 'rg': rgn, 'blocks': ro, 'sub': sc.split('/subscriptions/')[1].split('/')[0] if '/subscriptions/' in sc else ''})
        for g in out_rgs:
            mine = [l for l in locks if l['blocks'] and (l['kind'] == 'subscription' and l['sub'] == _low(g['sub']) or l['rg'] == _low(g['rg']) and l['sub'] == _low(g['sub']))]
            g['lock_blocker'] = bool(mine)
            g['locks'] = len([l for l in locks if l['rg'] == _low(g['rg']) and l['sub'] == _low(g['sub'])])
            if mine:
                g['flags'] = sorted(set(g['flags']) | {'read-only lock'})
        diag = {'checked': ex['diag_checked'], 'candidates': ex['diag_candidates'], 'settings': ex['diag'][:800], 'note': ex['diag_note'], 'errors': ex['errors'][:10]}
    ident = {'system_assigned_resources': len(sysmi), 'system_assigned_types': sorted({r['type'] for r in sysmi})[:20], 'role_assignments_to_recreate': len(low_scope), 'sample_scopes': sorted({x.get('scope') for x in low_scope})[:20], 'uai_identities_in_use': len(ids_uai),
             'resource_policy_assignments': len(pol), 'defender_plans': plans, 'managed_identity_note': 'Managed identities: Microsoft documents that Automation account identities move with the account, and that role assignments on a moved resource become orphaned. For other services Microsoft does not document what happens to a system-assigned identity in a same-tenant move; Microsoft documents "disable and re-enable" for system-assigned identities only after a directory (tenant) transfer. Test token acquisition for every moved resource that uses an identity, recreate its role assignments, and only if it fails disable and re-enable the identity (a precaution, [N]).'}
    return {'generated': (now or dt.datetime.now(dt.timezone.utc)).isoformat(timespec='seconds'), 'checked_against_learn': CHECKED, 'subscriptions': list(subs), 'target': str(target or '').strip()[:120],
            'locks': locks, 'locks_collected': bool(ex), 'diagnostics': diag, 'diagnostics_collected': bool(ex), 'totals': tot, 'types': sorted(types.values(), key=lambda t: (-ORDER[t['cls']], -t['count'])), 'resource_groups': out_rgs, 'rebuild': rbl, 'prep_items': [r for g in rgs.values() for r in g['items'] if r['cls'] == 'prep'][:600],
            'validate_types': [t['type'] for t in types.values() if t['cls'] == 'validate'], 'span': span, 'identity': ident, 'worst_rg_downtime_text': _fmt(worst_h),
            'totals_note': 'Child resources (extensions, databases, links) are counted separately and follow their parent.', 'rows': rows[:6000], 'phases': phases(tot, out_rgs, rbl, ident, span, target)}


def phases(tot, rgs, rbl, ident, span, target):
    w = {1: [g for g in rgs if g['wave'] == 1], 2: [g for g in rgs if g['wave'] == 2], 3: [g for g in rgs if g['wave'] == 3]}
    tn = target or 'the destination subscription'
    P = [
        ('1', 'Discover and decide', '1-2 weeks', 'Noventiq architect + customer cloud owner', [
            'Confirm both subscriptions are in the same Microsoft Entra tenant (az account show --query tenantId). Cross-tenant moves are not supported by a resource move; a billing transfer or tenant association comes first.',
            'Confirm why the move is needed (billing, CSP/EA transfer, landing zone, ownership) and whether a billing-only subscription transfer would remove the need to move resources at all.',
            f'Agree the target: {tn}; target management group, naming, tagging and policy baseline.',
            'Freeze the in-scope list from this assessment: resources, owners and business windows.']),
        ('2', 'Prepare the destination', '1-2 weeks', 'Platform team', [
            'Register the same resource providers in the destination (az provider register). A missing registration fails the move.',
            'Check quota and region capacity in the destination for every resource you will re-create.',
            'Apply the landing-zone baseline: management group, Azure Policy, budgets, Defender plans (' + (', '.join(sorted({p for v in ident['defender_plans'].values() for p in v})[:8]) or 'none found') + '), diagnostic settings, networking hub.',
            'Create destination resource groups. Remember a move needs the moveResources action on the source group and write on the destination group.',
            'Remove read-only locks on the source group, the destination group and the subscription: they block a move. Locks cannot be moved; re-create them afterwards (see the Locks sheet).',
            f'Export role assignments ({ident["role_assignments_to_recreate"]} at resource-group or resource scope found) and tags; they do not move and must be recreated.']),
        ('3', 'Prepare the resources', '1-3 weeks', 'Workload owners + Noventiq', [
            f'Consolidate dependent resources into one resource group before a subscription move' + (f' ({len(span)} virtual network group(s) span several resource groups).' if span else '.'),
            f'Complete the preparation steps for {tot["prep"]} resource(s) in the "Move after preparation" list (peerings, backup restore points, private endpoints, certificates, Standard public IP association, disk encryption).',
            f'Build the replacements for {tot["rebuild"]} resource(s) that cannot move (templates/IaC first; deploy into the destination ahead of cutover where possible).',
            'Run validateMoveResources for every move set. Fix every error before scheduling. Validation does not move anything.']),
        ('4', 'Pilot', '1 week', 'Noventiq + workload owner', [
            'Move one low-risk resource group (Wave 1) end to end, including post-move checks and the rollback rehearsal.',
            'Measure the real lock time and any interruption; replace the planning estimates in this report with measured values.']),
        ('5', 'Wave execution', f'{max(1, len(rgs))} resource group(s) in 3 waves', 'Noventiq migration lead', [
            f'Wave 1 ({len(w[1])} group(s)): resources that move as they are. Management operations on the groups are blocked for up to four hours during each move; workloads keep running.',
            f'Wave 2 ({len(w[2])} group(s)): groups needing preparation; schedule outside business hours because peering, endpoint and IP changes interrupt traffic.',
            f'Wave 3 ({len(w[3])} group(s)): groups with items to rebuild; run the move for the movable part, then cut over to the rebuilt services in an agreed window.',
            'Move in batches (we use up to 200 resources per request; Microsoft caps a request at 800 and warns that smaller requests can still time out).']),
        ('6', 'Validate and cut over', '1-2 days per wave', 'Workload owner + Noventiq', [
            'Re-create role assignments, tags, locks, policy exemptions, diagnostic settings (they cannot move), metric alert rules and backup configuration. Test token acquisition for every resource that uses a managed identity.',
            'Update everything that uses the old resource IDs: IaC, pipelines, dashboards, monitoring, scripts, cost-management budgets.',
            'Update DNS and allow-lists for any public IP that changed. Re-run smoke tests and the security checks.']),
        ('7', 'Rollback plan', 'Defined before wave 1', 'Noventiq migration lead', [
            'A move can be reversed by moving the resources back, provided the original group still exists and nothing was re-created on top of it. Keep the source resource groups until sign-off.',
            'For rebuilt resources keep the old service running until the new one is validated; roll back by switching DNS or traffic back.',
            'If a move stalls, Resource Manager unlocks both groups after four hours; moved resources stay in the destination and failed ones stay in the source. Check both before retrying.']),
        ('8', 'Decommission and close', '1-2 weeks', 'Customer + Noventiq', [
            'Delete the old rebuilt resources and empty source groups after the agreed hold period.',
            'Confirm cost reporting and showback follow the new subscription; update the asset register; hand over the runbook.',
            'Re-run this assessment against the destination to confirm the baseline.'])]
    return [{'n': a, 'title': b, 'duration': c, 'owner': d, 'tasks': e} for a, b, c, d, e in P]


COMMANDS = [
    ('Check both subscriptions are in the same tenant', 'az account show --subscription <source> --query tenantId\naz account show --subscription <destination> --query tenantId'),
    ('Register a provider in the destination', 'az provider register --namespace Microsoft.Network --subscription <destination>'),
    ('Validate a move (does not move anything)', 'az resource invoke-action --action validateMoveResources --ids "/subscriptions/<source>/resourceGroups/<rg>" --request-body "{ \\"resources\\": [\\"<resource id>\\"], \\"targetResourceGroup\\": \\"/subscriptions/<destination>/resourceGroups/<rg>\\" }"'),
    ('Move resources to another subscription', 'az resource move --destination-group <rg> --destination-subscription-id <destination> --ids <resource id> <resource id>'),
    ('Find the VM restore point collection to delete before moving a backed-up VM', 'az resource list --resource-type Microsoft.Compute/restorePointCollections --query "[?starts_with(name, \'AzureBackup_<vm>\')].id"'),
    ('Disable disk encryption before moving an ADE VM', 'az vm encryption disable --resource-group <rg> --name <vm> --volume-type all')]
CHECKLIST = [
    ('Same tenant', 'Source and destination in the same Microsoft Entra tenant', SRC_HOWTO), ('Active', 'Both subscriptions are enabled', SRC_HOWTO), ('Providers', 'Destination registered for each resource provider', SRC_HOWTO),
    ('Quota', 'Destination has capacity for resources that will be re-created', SRC_HOWTO), ('Permissions', 'moveResources on the source group; resourceGroups/write on the destination group', SRC_HOWTO),
    ('Locks', 'No read-only lock on the groups or subscription', SRC_HOWTO), ('Dependencies', 'Dependent resources are in the same group and move in the same request', SRC_HOWTO), ('Limits', 'No request over 800 resources', SRC_HOWTO),
    ('Role assignments', 'Exported; recreated after the move', SRC_HOWTO), ('Resource IDs', 'Everything that references the old IDs is listed', SRC_HOWTO)]


# ------------------------------------------------------------------------------ Excel
def build_xlsx(plan, customer=''):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    wb = Workbook()
    hd = PatternFill('solid', fgColor='0B2A5B')

    def sheet(title, head, data, widths):
        ws = wb.create_sheet(title)
        ws.append(head)
        for c in ws[1]:
            c.font, c.fill, c.alignment = Font(bold=True, color='FFFFFF'), hd, Alignment(wrap_text=True, vertical='top')
        for r in data:
            ws.append(list(r))
        for i, w in enumerate(widths, 1):
            ws.column_dimensions[chr(64 + i)].width = w
        for row in ws.iter_rows(min_row=2):
            for c in row:
                c.alignment = Alignment(wrap_text=True, vertical='top')
        ws.freeze_panes = 'A2'
        return ws
    tt = {_low(x['type']): x for x in plan['types']}
    ws = wb.active
    ws.title = 'Summary'
    t = plan['totals']
    for r in [['Azure subscription migration plan', customer], ['Generated (UTC)', plan['generated']], ['Target', plan['target'] or 'not specified'], ['Move rules checked against Microsoft Learn', plan['checked_against_learn']], [],
              ['Resources in scope', t['resources']], ['Move as is', t['move']], ['Move after preparation', t['prep']], ['Rebuild in destination', t['rebuild']], ['Validate first (type not in verified table)', t['validate']],
              ['Child resources (follow parent)', t['children']], [], ['Management lock per move', f'up to {FREEZE_H} hours (Microsoft)'], ['Workload downtime', 'Planning estimates only (Noventiq heuristics); confirm in the pilot.']]:
        ws.append(r)
    ws.column_dimensions['A'].width = 48
    ws.column_dimensions['B'].width = 60
    ws['A1'].font = Font(bold=True, size=14)
    sheet('By type', ['Resource type', 'Count', 'Result', 'Why', 'How', 'Source'], [(x['type'], x['count'], CLS[x['cls']], x['why'], x['how'], x['source']) for x in plan['types']], [46, 8, 24, 70, 70, 60])
    sheet('Resource groups', ['Subscription', 'Resource group', 'Wave', 'Resources', 'Move as is', 'Prepare', 'Rebuild', 'Validate', 'Batches', 'Mgmt lock (h)', 'Estimated workload downtime', 'Notes'],
          [(g['sub'], g['rg'], g['wave'], g['count'], g['move'], g['prep'], g['rebuild'], g['validate'], g['batches'], g['freeze_h'], g['downtime_text'],
            ('Network core: recreate rather than move. ' if g['core'] else '') + ', '.join(g['flags'])) for g in plan['resource_groups']], [38, 30, 7, 10, 10, 9, 9, 9, 9, 11, 26, 50])
    sheet('Resources', ['Name', 'Type', 'Resource group', 'Subscription', 'Location', 'Result', 'Why', 'What to do', 'Source'], [(r['name'], r['type'], r['rg'], r['sub'], r['location'], CLS[r['cls']], r.get('why') or tt.get(_low(r['type']), {}).get('why', ''), r.get('how') or tt.get(_low(r['type']), {}).get('how', ''), r.get('source') or tt.get(_low(r['type']), {}).get('source', '')) for r in plan['rows']],
          [32, 44, 28, 38, 14, 22, 70, 70, 50])
    sheet('Rebuild', ['Resource type', 'Count', 'Why', 'Approach', 'Estimated downtime (planning)', 'Resources'], [(d['type'], d['count'], d['why'], d['how'], d['estimate'], '; '.join(d['names'])) for d in plan['rebuild']], [44, 8, 60, 70, 24, 80])
    sheet('Locks', ['Lock', 'Level', 'Kind', 'Scope', 'Blocks a move', 'Notes'], [(l['name'], l['level'], l['kind'], l['scope'], 'yes' if l['blocks'] else 'no', l['notes']) for l in plan.get('locks', [])], [30, 14, 16, 90, 14, 40])
    sheet('Diagnostics', ['Resource', 'Type', 'Resource group', 'Setting', 'Workspace', 'Storage', 'Event hub'], [(x['resource'], x['type'], x['rg'], x['setting'], x['workspace'], x['storage'], 'yes' if x['eventhub'] else '') for x in (plan.get('diagnostics') or {}).get('settings', [])], [30, 44, 28, 26, 30, 30, 10])
    sheet('Plan', ['Phase', 'Title', 'Duration', 'Owner', 'Task'], [(p['n'], p['title'], p['duration'], p['owner'], k) for p in plan['phases'] for k in p['tasks']], [7, 28, 22, 34, 120])
    sheet('Checklist', ['Check', 'Requirement', 'Source', 'Done'], [(a, b, c, '') for a, b, c in CHECKLIST], [20, 80, 70, 10])
    sheet('Commands', ['Purpose', 'Command'], COMMANDS, [50, 140])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ------------------------------------------------------------------------------ PDF
def build_pdf(plan, customer='', when=None):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.platypus import BaseDocTemplate, Frame, PageBreak, PageTemplate, Paragraph, Spacer, Table, TableStyle
    import waf_costreport as R
    from waf_costreport import BLUE, BODY, F, FB, FW, GREEN, H2, LM, MUTED, NAVY, NOTE, ORANGE, PAGE_H, PAGE_W, RED, RM, RULE, Band, E, bullets, callout, g, h1, st, table, tiles
    customer = customer or 'Customer'
    when = when or dt.datetime.now().strftime('%d %B %Y')
    t = plan['totals']
    col = {'move': GREEN, 'prep': ORANGE, 'rebuild': RED, 'validate': MUTED}
    S = [Band(FW), Spacer(1, 26 * mm)]
    S.append(Paragraph(f'<font name="{FB}" size="9.5" color="{BLUE.hexval()}">{"&nbsp;&nbsp;&nbsp;".join(" ".join(E(w)) for w in customer.upper().split())}</font>', st('eb', leading=14)))
    S += [Spacer(1, 10), Paragraph('Azure Subscription Migration Plan', st('ct', fontName=FB, fontSize=29, leading=34, textColor=NAVY))]
    r = Table([['']], colWidths=[FW], rowHeights=[3])
    r.setStyle(TableStyle([('LINEABOVE', (0, 0), (-1, 0), 2, colors.HexColor('#25aadd'))]))
    S += [r, Paragraph('What can move, what must be rebuilt, how long the interruption will be and the steps from discovery to close-out', st('cs', fontSize=12.5, leading=17, textColor=MUTED, spaceBefore=6, spaceAfter=14))]
    tiles(S, [(f"{t['move']:,}", 'move as they are', 'green'), (f"{t['prep']:,}", 'move after preparation', 'navy'), (f"{t['rebuild']:,}", 'must be rebuilt', 'navy'), (f"{t['validate']:,}", 'to validate first', 'navy')], big=21)
    S += [Paragraph(f'Target: {E(plan["target"] or "to be agreed")}  ·  {t["resources"]:,} resources in {len(plan["subscriptions"])} subscription(s)  ·  Issued {E(when)}  ·  Move rules checked against Microsoft Learn on {plan["checked_against_learn"]}', NOTE), PageBreak()]
    # 1 summary
    h1(S, 1, 'Executive Summary', 'The answer in one page.')
    mv = t['move'] + t['prep']
    S.append(Paragraph(f'Of {t["move"] + t["prep"] + t["rebuild"] + t["validate"]:,} top-level resources, <b>{mv:,}</b> can be moved to another subscription in the same Microsoft Entra tenant ({t["move"]:,} as they are, {t["prep"]:,} after preparation) and <b>{t["rebuild"]:,}</b> must be re-created in the destination. '
                       f'{t["validate"]:,} are of a type this tool cannot classify and need a validation run first.', BODY))
    S.append(Paragraph('<b>Downtime.</b> Microsoft states that a move does not interrupt running resources; management operations on both resource groups are blocked while a move runs, for up to four hours. Real interruption comes from preparation steps '
                       '(removing a peering, private endpoint, Standard public IP or disk encryption) and from rebuilds. The estimates in this report for those steps are planning figures, not Microsoft statements, and are replaced by measured values after the pilot.', BODY))
    if plan['rebuild']:
        S.append(Paragraph('Largest rebuild effort: ' + '; '.join(f"{E(d['type'].split('/')[-1])} x{d['count']} ({E(d['estimate'])})" for d in plan['rebuild'][:5]) + '.', BODY))
    callout(S, 'Decision to take first:', 'if the reason for the move is billing ownership (for example an EA or CSP change), a billing transfer of the subscription may remove the need to move any resource. Confirm this before spending effort on the plan below.', color=BLUE, bg=R.TILE_GREEN)
    S.append(PageBreak())
    # 2 by type
    h1(S, 2, 'Resource Classification by Type', 'Each type with the Microsoft rule behind the result.')
    rows = [['Resource type', 'No.', 'Result', 'Why / what to do']]
    for x in plan['types'][:60]:
        rows.append([E(x['type']), f"{x['count']:,}", g(CLS[x['cls']], col[x['cls']]), E(x['why']) + (' <b>Do:</b> ' + E(x['how']) if x['cls'] != 'move' else '')])
    S.append(table(rows, [FW * .27, FW * .07, FW * .16, FW * .5]))
    if len(plan['types']) > 60:
        S.append(Paragraph(f'{len(plan["types"]) - 60} further types are in the Excel workbook.', NOTE))
    if plan['validate_types']:
        S.append(Paragraph('Types to validate first: ' + E(', '.join(plan['validate_types'][:30])) + '. Run validateMoveResources; do not assume they move.', NOTE))
    S.append(PageBreak())
    # 3 rebuild
    h1(S, 3, 'What Must Be Rebuilt', 'These cannot be moved. Each needs a replacement in the destination before cutover.')
    if plan['rebuild']:
        S.append(table([['Resource type', 'No.', 'Approach', 'Planning estimate']] + [[E(d['type']), str(d['count']), E(d['why']) + ' <b>Approach:</b> ' + E(d['how']), E(d['estimate'])] for d in plan['rebuild']], [FW * .24, FW * .06, FW * .52, FW * .18]))
        S.append(Paragraph('Estimates assume the replacement is deployed from template ahead of the window, so the interruption is the cutover only. Stateful services (AKS, SQL managed instance, App Service Environment) depend on data volume and cutover design and are ranges.', NOTE))
    else:
        S.append(Paragraph('No resource in scope needs to be rebuilt.', BODY))
    S.append(PageBreak())
    # 4 prep
    h1(S, 4, 'What Moves After Preparation', 'Supported, but something must be removed, disassociated or re-created around the move.')
    pi = plan['prep_items']
    if pi:
        S.append(table([['Resource', 'Resource group', 'Preparation']] + [[E(x['name']) + '<br/><font color="#6b7684">' + E(str(x['type']).split('/')[-1]) + '</font>', E(x['rg']), E(x['how'])] for x in pi[:80]], [FW * .3, FW * .22, FW * .48]))
        if len(pi) > 80:
            S.append(Paragraph(f'{len(pi) - 80} more are in the Excel workbook.', NOTE))
    else:
        S.append(Paragraph('No resource needs preparation.', BODY))
    S.append(PageBreak())
    # 5 waves
    h1(S, 5, 'Resource Groups, Waves and Downtime', 'Wave 1 moves as is, wave 2 needs preparation, wave 3 contains rebuilds. Ranges are planning estimates.')
    S.append(table([['Resource group', 'Wave', 'Res.', 'Move', 'Prep', 'Rebuild', 'Mgmt lock', 'Est. workload downtime']] + [[E(x['rg']) + ('<br/><font color="#a05a00">network core: recreate</font>' if x['core'] else ''), str(x['wave']), str(x['count']), str(x['move']), str(x['prep']), str(x['rebuild']),
                                                                                                                                     f"up to {x['freeze_h']} h", E(x['downtime_text'])] for x in plan['resource_groups'][:70]], [FW * .26, FW * .06, FW * .07, FW * .07, FW * .07, FW * .09, FW * .1, FW * .28], align_right=(1, 2, 3, 4, 5)))
    if plan['span']:
        S.append(Paragraph('Virtual networks used from several resource groups (consolidate before a subscription move)', H2))
        S.append(table([['Virtual network', 'Resource groups involved']] + [[E(x['vnet']), E(', '.join(x['groups']))] for x in plan['span'][:30]], [FW * .3, FW * .7]))
    S.append(PageBreak())
    # 6 identity and governance
    h1(S, 6, 'Identity, Policy and Governance Impact', 'What does not travel with a resource.')
    i = plan['identity']
    bullets(S, [f"Role assignments at resource-group or resource scope: {i['role_assignments_to_recreate']}. They do not move; recreate them after the move and remove the orphans.",
                f"User-assigned managed identities in use by {i['uai_identities_in_use']} identity reference(s): the identities cannot move and must be re-created and re-assigned.", i['managed_identity_note'],
                'Azure Policy in the destination applies after the move; a policy that denies a setting can block the move (RequestDisallowedByPolicy).',
                'Resource IDs change. Update IaC, pipelines, dashboards, alerts, scripts and cost budgets.', 'Tags, policy and role assignments do not transfer automatically between resource groups; reapply them.'])
    if i.get('system_assigned_resources'):
        S.append(Paragraph(f"{i['system_assigned_resources']} resource(s) use a system-assigned identity ({E(', '.join(x.split('/')[-1] for x in i['system_assigned_types'][:8]))}). After each move, test that the identity can still get a token and reach its targets; recreate its role assignments.", BODY))
        S.append(Paragraph('Source: ' + f'<link href="{SRC_MI}">{SRC_MI}</link>', NOTE))
    S.append(Paragraph('Resource locks', H2))
    if plan.get('locks_collected'):
        lk = plan['locks']
        bl = [x for x in lk if x['blocks']]
        S.append(Paragraph(f"{len(lk)} lock(s) read; {len(bl)} read-only lock(s). Microsoft states that a read-only lock on the source resource group, the destination resource group or the subscription blocks a move; locks themselves cannot be moved and must be re-created.", BODY))
        if lk:
            S.append(table([['Lock', 'Level', 'Scope', 'Effect']] + [[E(x['name']), E(x['level']), E(x['scope'].split('/subscriptions/')[-1][:80]), 'Blocks the move: remove before, re-create after' if x['blocks'] else 'Re-create after the move'] for x in lk[:60]], [FW * .2, FW * .12, FW * .46, FW * .22]))
    else:
        S.append(Paragraph('Locks were not read in this run (older assessment or no permission). Check the groups and subscriptions for read-only locks before scheduling.', NOTE))
    S.append(Paragraph('Diagnostic settings', H2))
    dg = plan.get('diagnostics') or {}
    if plan.get('diagnostics_collected'):
        S.append(Paragraph(f"Checked {dg.get('checked', 0)} of {dg.get('candidates', 0)} resources that can have diagnostic settings; {len(dg.get('settings') or [])} setting(s) found. Diagnostic settings cannot be moved and the resource ID changes, so re-create each setting after the move and point it at the destination workspace or storage account. {E(dg.get('note') or '')}", BODY))
        if dg.get('settings'):
            S.append(table([['Resource', 'Type', 'Setting', 'Sends to']] + [[E(x['resource']), E(str(x['type']).split('/')[-1]), E(x['setting']), E(', '.join(y for y in (('workspace ' + x['workspace']) if x['workspace'] else '', ('storage ' + x['storage']) if x['storage'] else '', 'event hub' if x['eventhub'] else '') if y))] for x in dg['settings'][:60]], [FW * .26, FW * .18, FW * .2, FW * .36]))
    else:
        S.append(Paragraph('Diagnostic settings were not read in this run.', NOTE))
    if i['defender_plans']:
        S.append(table([['Subscription', 'Defender plans on (Standard)']] + [[E(k), E(', '.join(v) or 'none')] for k, v in i['defender_plans'].items()], [FW * .4, FW * .6]))
        S.append(Paragraph('Enable the same Defender plans on the destination subscription; plan settings belong to the subscription, not the resource.', NOTE))
    S.append(PageBreak())
    # 7 plan
    h1(S, 7, 'End-to-End Migration Plan', 'Eight phases, owners and tasks.')
    for p in plan['phases']:
        S.append(Paragraph(f"Phase {p['n']} · {E(p['title'])}  <font color='{MUTED.hexval()}'>({E(p['duration'])}; {E(p['owner'])})</font>", H2))
        bullets(S, [E(k) for k in p['tasks']])
    S.append(PageBreak())
    # 8 checklist
    h1(S, 8, 'Pre-Move Checklist and Commands', 'Verified against Microsoft Learn.')
    S.append(table([['Check', 'Requirement', 'Done']] + [[E(a), E(b), ''] for a, b, c in CHECKLIST], [FW * .2, FW * .68, FW * .12]))
    S.append(Paragraph('Commands', H2))
    for a, b in COMMANDS:
        S.append(Paragraph(f'<b>{E(a)}</b>', BODY))
        S.append(Paragraph(f'<font name="Courier" size="7.5">{E(b).replace(chr(10), "<br/>")}</font>', NOTE))
    S.append(PageBreak())
    h1(S, 9, 'Basis and Limits')
    bullets(S, ['Source of truth for what moves: the Microsoft Learn move-support table (read in full for the services in this tool), the virtual machine, networking and App Service move-limitation pages and the Azure Backup vault move article, checked ' + plan['checked_against_learn'] + '. Items marked [N] are Noventiq practice, not Microsoft statements.',
                'The classification uses the Resource Graph inventory (type, SKU, properties). Resource locks and diagnostic settings are read separately (read-only calls) and shown in chapter 6. Diagnostic settings are read for the most important resource types, up to a limit, and the report says how many were checked.',
                'Moves are within one Microsoft Entra tenant. Cross-tenant moves and CSP or EA transfers follow separate Microsoft processes.',
                'Not covered by this release: data-plane settings inside services (for example database firewall rules, key vault access policies, storage containers and queues), and these resource types, which show as validate first because their rows were not in the part of the Microsoft table retrieved: Microsoft.Relay, Microsoft.NotificationHubs, Microsoft.PowerBIDedicated, Microsoft.Migrate, restore point collections and Microsoft.Monitor.',
                'The Azure Backup vault rules were read through search results because the page itself could not be opened; confirm them on the page before moving a vault.',
                'Managed identities: Microsoft does not document how a system-assigned identity behaves in a same-tenant move for most services (Automation is documented). The report therefore tells you to test every identity after the move; see chapter 6.',
                'This tool only reads. It does not run the Microsoft validation (validateMoveResources) because that needs a destination resource group and the move permission; run it as part of phase 3 for every move set. Downtime figures are planning estimates, replaced by measured values after the pilot.'])
    S.append(Paragraph('Microsoft Learn sources', H2))
    bullets(S, [f'<link href="{u}">{E(u)}</link>' for u in (SRC_TABLE, SRC_HOWTO, SRC_VM, SRC_NET, SRC_APP, SRC_RSV, SRC_MI)])
    buf = io.BytesIO()
    title = 'Azure Subscription Migration Plan'

    def hf(cv, doc):
        cv.saveState()
        cv.setFont(F, 8.5)
        cv.setFillColor(MUTED)
        cv.drawString(LM, PAGE_H - 12 * mm, f'{customer} | {title}')
        cv.drawRightString(PAGE_W - RM, PAGE_H - 12 * mm, when)
        cv.setStrokeColor(RULE)
        cv.setLineWidth(.5)
        cv.line(LM, PAGE_H - 14 * mm, PAGE_W - RM, PAGE_H - 14 * mm)
        cv.line(LM, 14 * mm, PAGE_W - RM, 14 * mm)
        cv.drawString(LM, 9.5 * mm, f'Noventiq | Seven Seas Technology  ·  Confidential – prepared for {customer}')
        cv.drawRightString(PAGE_W - RM, 9.5 * mm, f'Page {doc.page}')
        cv.restoreState()
    doc = BaseDocTemplate(buf, pagesize=A4, leftMargin=LM, rightMargin=RM, topMargin=22 * mm, bottomMargin=18 * mm, title=title, author='Noventiq | Seven Seas Technology')
    fr = Frame(LM, 18 * mm, FW, PAGE_H - 40 * mm, id='f', leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
    doc.addPageTemplates([PageTemplate(id='cover', frames=[Frame(LM, 15 * mm, FW, PAGE_H - 30 * mm, leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)], onPage=lambda cv, d: None, autoNextPageTemplate='main'),
                          PageTemplate(id='main', frames=[fr], onPage=hf)])
    while S and isinstance(S[-1], PageBreak):
        S.pop()
    doc.build(S)
    return buf.getvalue()
