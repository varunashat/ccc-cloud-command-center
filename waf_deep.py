"""Deeper checks for the Well-Architected assessment: SKU appropriateness, hidden or easy entry points, and a per-service register.
checks(R, ctx) adds findings; register(inv, cost, metrics, findings) lists every resource with SKU, cost and a verdict; entry_points(inv) maps what is reachable."""
import re

KNOWN_VM_EXT_PUBLISHERS = ('microsoft.', 'microsoft ', 'canonical', 'redhat', 'suse', 'oracle', 'hashicorp', 'datadog', 'crowdstrike', 'trendmicro', 'qualys', 'rapid7', 'sophos', 'symantec', 'broadcom', 'newrelic', 'dynatrace', 'elastic', 'splunk')


def _l(x):
    return str(x or '').lower()


def g(d, path, default=None):
    for k in path.split('.'):
        if not isinstance(d, dict):
            return default
        d = d.get(k)
    return default if d is None else d


def sku_text(r):
    s = r.get('sku') or {}
    p = r.get('properties') or {}
    t = _l(r.get('type'))
    bits = [s.get('name'), s.get('tier'), s.get('family'), str(s['capacity']) if s.get('capacity') is not None else None]
    if t == 'microsoft.compute/virtualmachines':
        bits = [g(p, 'hardwareProfile.vmSize')]
    elif t == 'microsoft.compute/disks':
        bits = [s.get('name'), f"{p.get('diskSizeGB')} GB" if p.get('diskSizeGB') else None]
    elif t == 'microsoft.network/azurefirewalls':
        bits = [g(p, 'sku.name'), g(p, 'sku.tier')]
    elif t == 'microsoft.storage/storageaccounts':
        bits = [s.get('name'), p.get('accessTier')]
    elif t in ('microsoft.sql/servers/databases', 'microsoft.sql/managedinstances'):
        bits = [s.get('name'), s.get('tier'), f"cap {s['capacity']}" if s.get('capacity') else None]
    elif t == 'microsoft.containerservice/managedclusters':
        bits = [g(r, 'sku.tier'), ', '.join(sorted({str(x.get('vmSize')) for x in p.get('agentPoolProfiles') or []}))]
    return ' / '.join(str(b) for b in bits if b) or r.get('kind') or ''


def entry_points(inv):
    """Every way in from outside: public IPs and what they front, PaaS endpoints reachable from the Internet, and credential-based access."""
    pip_use = {}
    out = []
    for r in inv:
        t = _l(r.get('type'))
        p = r.get('properties') or {}
        if t == 'microsoft.network/publicipaddresses':
            att = g(p, 'ipConfiguration.id') or g(p, 'natGateway.id') or ''
            what = att.split('/providers/')[-1] if att else 'not attached'
            out.append({'kind': 'Public IP', 'name': r.get('name'), 'detail': f"{p.get('ipAddress') or 'dynamic'} -> {what}", 'rg': r.get('resourceGroup'), 'risk': 'Review' if att else 'Unused'})
        elif t in ('microsoft.sql/servers',) and _l(p.get('publicNetworkAccess')) == 'enabled':
            out.append({'kind': 'SQL server', 'name': r.get('name'), 'detail': 'Public network access enabled', 'rg': r.get('resourceGroup'), 'risk': 'High'})
        elif t == 'microsoft.storage/storageaccounts' and _l(g(p, 'networkAcls.defaultAction')) == 'allow':
            out.append({'kind': 'Storage account', 'name': r.get('name'), 'detail': 'Reachable from all networks' + ('; anonymous blobs allowed' if p.get('allowBlobPublicAccess') else ''), 'rg': r.get('resourceGroup'), 'risk': 'High' if p.get('allowBlobPublicAccess') else 'Medium'})
        elif t == 'microsoft.keyvault/vaults' and _l(g(p, 'networkAcls.defaultAction')) in ('allow', ''):
            out.append({'kind': 'Key Vault', 'name': r.get('name'), 'detail': 'Firewall allows all networks', 'rg': r.get('resourceGroup'), 'risk': 'Medium'})
        elif t == 'microsoft.web/sites' and _l(p.get('publicNetworkAccess')) in ('enabled', ''):
            out.append({'kind': 'Web app / Function', 'name': r.get('name'), 'detail': f"{p.get('defaultHostName') or ''} public" + ('' if p.get('httpsOnly') else '; HTTP allowed'), 'rg': r.get('resourceGroup'), 'risk': 'Review'})
        elif t in ('microsoft.containerregistry/registries', 'microsoft.documentdb/databaseaccounts', 'microsoft.cache/redis', 'microsoft.servicebus/namespaces', 'microsoft.eventhub/namespaces') and _l(p.get('publicNetworkAccess')) in ('enabled', ''):
            out.append({'kind': t.split('/')[-1], 'name': r.get('name'), 'detail': 'Public network access enabled', 'rg': r.get('resourceGroup'), 'risk': 'Medium'})
    order = {'High': 0, 'Medium': 1, 'Review': 2, 'Unused': 3}
    return sorted(out, key=lambda x: order.get(x['risk'], 4))[:300]


def checks(R, inv, item, env_of, rbac, own, contrib):
    by = {}
    for r in inv:
        by.setdefault(_l(r.get('type')), []).append(r)
    T = lambda t: by.get(t, [])
    # ---- hidden / easy entry points
    nsg_any = []
    for n in T('microsoft.network/networksecuritygroups'):
        rules = (g(n, 'properties.securityRules', []) or []) + []
        for ru in rules:
            q = ru.get('properties') or {}
            src = [_l(x) for x in ([q.get('sourceAddressPrefix')] + list(q.get('sourceAddressPrefixes') or []))]
            ports = [str(x) for x in ([q.get('destinationPortRange')] + list(q.get('destinationPortRanges') or []))]
            if _l(q.get('access')) == 'allow' and _l(q.get('direction')) == 'inbound' and any(s in ('*', 'internet', '0.0.0.0/0', 'any') for s in src) and '*' in ports:
                nsg_any.append(item(n, f"Rule '{ru.get('name')}' allows ALL ports from the Internet / any source."))
    R.add('Security', 'Network', 'High', 'NSG rules that allow every port from anywhere', nsg_any, 'Delete the rule; allow only the specific ports and source ranges needed.', False, '', len(T('microsoft.network/networksecuritygroups')))
    pw = [item(v, 'Linux VM accepts password sign-in over SSH.') for v in T('microsoft.compute/virtualmachines')
          if g(v, 'properties.osProfile.linuxConfiguration') is not None and g(v, 'properties.osProfile.linuxConfiguration.disablePasswordAuthentication') is False]
    R.add('Security', 'Identity', 'High', 'Linux VMs that allow password SSH (brute-force target)', pw, 'Switch to SSH keys or Entra ID sign-in and set disablePasswordAuthentication to true.', False, '', len(T('microsoft.compute/virtualmachines')))
    odd = []
    for e in T('microsoft.compute/virtualmachines/extensions'):
        pub, typ = _l(g(e, 'properties.publisher')), _l(g(e, 'properties.type'))
        if pub and not pub.startswith(KNOWN_VM_EXT_PUBLISHERS):
            odd.append(item(e, f"Extension '{e.get('name')}' by publisher '{g(e, 'properties.publisher')}' runs code on the VM."))
        elif typ in ('customscript', 'customscriptextension', 'runcommandwindows', 'runcommandlinux'):
            odd.append(item(e, f"Script extension '{e.get('name')}' ({typ}) can run arbitrary commands; confirm who added it and why."))
    R.add('Security', 'Hidden access', 'Medium', 'VM extensions from unknown publishers or running custom scripts (possible persistence)', odd, 'Confirm each extension with the VM owner; remove any that are not part of your build. Review Activity Log for who added them.', False, '', len(T('microsoft.compute/virtualmachines/extensions')))
    code = [item(r, f"{str(r.get('type')).split('/')[-1]} can run code or call services on a schedule or trigger.") for t in ('microsoft.automation/automationaccounts', 'microsoft.logic/workflows') for r in T(t)]
    R.add('Security', 'Hidden access', 'Low', 'Automation accounts and Logic Apps (code that runs unattended)', code, 'Confirm an owner for each, remove unused ones, and check their identities and connections for excess permissions.', False, '', None)
    creds = []
    for r in T('microsoft.containerregistry/registries'):
        w = []
        if g(r, 'properties.adminUserEnabled'):
            w.append('admin user enabled (shared password)')
        if g(r, 'properties.anonymousPullEnabled'):
            w.append('anonymous pull allowed')
        if _l(g(r, 'properties.publicNetworkAccess')) == 'enabled':
            w.append('public network access')
        if w:
            creds.append(item(r, '; '.join(w) + '.'))
    for r in T('microsoft.documentdb/databaseaccounts'):
        w = []
        if g(r, 'properties.disableLocalAuth') is not True:
            w.append('key-based access still allowed')
        if _l(g(r, 'properties.publicNetworkAccess')) == 'enabled':
            w.append('public network access')
        if w:
            creds.append(item(r, '; '.join(w) + '.'))
    for r in T('microsoft.cache/redis'):
        w = []
        if g(r, 'properties.enableNonSslPort'):
            w.append('non-TLS port 6379 open')
        if _l(g(r, 'properties.publicNetworkAccess')) == 'enabled':
            w.append('public network access')
        if w:
            creds.append(item(r, '; '.join(w) + '.'))
    for t in ('microsoft.servicebus/namespaces', 'microsoft.eventhub/namespaces'):
        for r in T(t):
            if g(r, 'properties.disableLocalAuth') is not True:
                creds.append(item(r, 'Shared-key (SAS) access still allowed; use Entra ID.'))
    R.add('Security', 'Identity', 'High', 'Services reachable with shared keys or passwords or open to the Internet (ACR, Cosmos DB, Redis, Service Bus, Event Hubs)', creds, 'Turn off local/key auth and the admin user, use managed identities, and restrict networks or use private endpoints.', False, '', None)
    noid = [item(r, 'No managed identity, so it likely stores secrets or keys in settings.') for r in T('microsoft.web/sites') if not (r.get('identity') or {}).get('type')]
    R.add('Security', 'Identity', 'Low', 'Web apps and Functions with no managed identity', noid, 'Enable a managed identity and use Key Vault / RBAC instead of connection strings.', False, '', len(T('microsoft.web/sites')))
    sqlrules = []
    for r in T('microsoft.sql/servers/firewallrules'):
        a, b = g(r, 'properties.startIpAddress', ''), g(r, 'properties.endIpAddress', '')
        if (a, b) == ('0.0.0.0', '255.255.255.255'):
            sqlrules.append(item(r, f"Rule '{r.get('name')}' opens the SQL server to the entire Internet."))
        elif (a, b) == ('0.0.0.0', '0.0.0.0'):
            sqlrules.append(item(r, "'Allow Azure services' lets any Azure tenant's resources reach this server."))
    R.add('Security', 'Network', 'High', 'SQL server firewall rules that are open to everyone or to all of Azure', sqlrules, 'Remove the rule; use private endpoints or specific client IP ranges.', False, '', len(T('microsoft.sql/servers/firewallrules')) or None)
    spn = [{'name': str(ra.get('principal'))[:8], 'type': 'service principal', 'rg': '', 'sub': str(ra.get('subscriptionId'))[:8], 'location': '', 'detail': 'Service principal / app has Owner or Contributor at subscription scope.', 'saving': 0, 'id': ra.get('principal') or ''}
           for ra in rbac if _l(ra.get('principalType')) == 'serviceprincipal' and (_l(ra.get('role')).endswith(own) or _l(ra.get('role')).endswith(contrib)) and str(ra.get('scope') or '').count('/') <= 2]
    R.add('Security', 'Identity', 'Medium', 'Service principals or apps with Owner or Contributor on a whole subscription', spn[:200], 'Give each automation the narrowest role at the narrowest scope, with secrets in Key Vault and expiry dates; delete unused apps.', False, '', None)
    # ---- SKU appropriateness (non-production on premium tiers)
    prem = []
    for r in inv:
        t, e = _l(r.get('type')), env_of(r)
        s, tier = _l(g(r, 'sku.name')), _l(g(r, 'sku.tier'))
        if not e:
            continue
        if t == 'microsoft.compute/disks' and s.startswith('premium'):
            prem.append(item(r, f"Premium disk ({r.get('sku', {}).get('name')}) in a '{e}' environment. Standard SSD is usually enough."))
        elif t == 'microsoft.web/serverfarms' and tier in ('premiumv2', 'premiumv3', 'isolated', 'isolatedv2'):
            prem.append(item(r, f"{g(r, 'sku.tier')} App Service plan in a '{e}' environment. Basic or Standard tier is usually enough."))
        elif t == 'microsoft.sql/servers/databases' and (tier in ('premium', 'businesscritical') or 'hyperscale' in tier):
            prem.append(item(r, f"{g(r, 'sku.tier')} SQL tier in a '{e}' environment. General Purpose (or serverless) is usually enough."))
        elif t == 'microsoft.storage/storageaccounts' and (s.startswith('premium') or 'grs' in s or 'gzrs' in s):
            prem.append(item(r, f"{g(r, 'sku.name')} storage in a '{e}' environment. Locally redundant standard storage is usually enough."))
        elif t == 'microsoft.cache/redis' and tier == 'premium':
            prem.append(item(r, f"Premium Redis in a '{e}' environment. Standard or Basic is usually enough."))
        elif t == 'microsoft.network/azurefirewalls' and _l(g(r, 'properties.sku.tier')) == 'premium':
            prem.append(item(r, f"Premium Azure Firewall in a '{e}' environment."))
    R.add('Cost Optimization', 'SKU review', 'Medium', 'Premium SKUs running in dev, test or other non-production environments', prem, 'Move to the standard tier for the environment. Check the cost per resource in the service register, then change the SKU in a maintenance window.', True, 'Estimate left blank; compare the SKU price list with the 30-day cost shown per resource.', None)
    fw = [item(r, 'Premium tier: confirm IDPS and TLS inspection are actually switched on and used. If not, Standard costs less.') for r in T('microsoft.network/azurefirewalls') if _l(g(r, 'properties.sku.tier')) == 'premium']
    R.add('Cost Optimization', 'SKU review', 'Low', 'Azure Firewall Premium: is Premium used?', fw, 'Standard tier is cheaper; Premium is only worthwhile with IDPS, TLS inspection or URL categories enabled.', False, '', len(T('microsoft.network/azurefirewalls')))


FIX_WORDS = ('weak', 'open', 'exposed', 'public', 'allow', 'no ', 'without', 'unknown', 'shared key', 'password', 'retired', 'end of support', 'not ')


def register(inv, cost, metrics, findings, util):
    """One row per billable or security-relevant resource: SKU, region, 30-day cost, usage, and a verdict taken from the findings that name it."""
    flag = {}
    for f in findings:
        for it in f['items']:
            rid = _l(it.get('id'))
            if rid:
                flag.setdefault(rid, []).append(f)
    ut = {(_l(u.get('name')), _l(u.get('rg'))): u for u in util}
    rows = []
    for r in inv:
        t = _l(r.get('type'))
        if t.count('/') > 1 or t in ('microsoft.network/networkinterfaces', 'microsoft.compute/virtualmachines/extensions') or 'extensions' in t:
            continue
        rid = _l(r.get('id'))
        c = round(cost.get(rid, 0.0), 2)
        fl = flag.get(rid, [])
        cost_f = [f for f in fl if f['pillar'] == 'Cost Optimization']
        perf_f = [f for f in fl if f['pillar'] == 'Performance Efficiency' and ('pressure' in f['title'].lower() or 'load' in f['title'].lower() or 'limit' in f['title'].lower())]
        sec_f = [f for f in fl if f['pillar'] == 'Security']
        u = ut.get((_l(r.get('name')), _l(r.get('resourceGroup'))))
        use = ''
        if u:
            use = f"CPU avg {u.get('cpu_avg')}% / peak {u.get('cpu_max')}%" + (f", memory ~{u.get('mem_used_avg')}% used" if u.get('mem_used_avg') is not None else '')
        if perf_f:
            verdict, why = 'Upsize / scale out', perf_f[0]['title']
        elif cost_f and any(k in cost_f[0]['title'].lower() for k in ('low', 'stopped', 'unattached', 'no apps', 'no backend', 'not attached', 'not attached to', 'older than', 'idle', 'no activity', 'premium', 'hybrid')):
            verdict, why = 'Downsize or remove', cost_f[0]['title']
        elif cost_f:
            verdict, why = 'Optimise', cost_f[0]['title']
        elif u:
            verdict, why = 'Right-sized', 'Usage is inside a healthy range.'
        if u and u.get('target'):
            why = f"{why} Suggested: {u['target']}."
        if u and u.get('verdict') and verdict in ('Right-sized', 'Not measured') and u['verdict'] not in ('Right-sized', 'No metrics'):
            verdict = {'Oversized': 'Downsize or remove', 'Stopped': 'Downsize or remove'}.get(u['verdict'], verdict)
        else:
            verdict, why = 'Not measured', 'No usage metrics for this type; judge from cost and SKU.'
        if not c and not fl and not u and t not in ('microsoft.network/virtualnetworks', 'microsoft.network/networksecuritygroups', 'microsoft.storage/storageaccounts', 'microsoft.keyvault/vaults', 'microsoft.sql/servers', 'microsoft.web/sites'):
            continue
        rows.append({'name': r.get('name'), 'type': t.split('/')[-1], 'rg': r.get('resourceGroup'), 'sub': str(r.get('subscriptionId', ''))[:8], 'location': r.get('location'), 'sku': sku_text(r),
                     'cost_30d': c, 'usage': use, 'verdict': verdict, 'why': why, 'security_flags': len(sec_f), 'flags': '; '.join(sorted({f['title'] for f in fl}))[:300]})
    rows.sort(key=lambda x: -x['cost_30d'])
    return rows[:1500]
