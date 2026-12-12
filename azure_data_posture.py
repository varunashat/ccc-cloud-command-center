"""Read-only Azure service configuration from Azure Resource Graph."""

from discovery import azure_discovery as azure

STORAGE = 'microsoft.storage/storageaccounts'
VAULT = 'microsoft.keyvault/vaults'
SQL = 'microsoft.sql/servers'
REGISTRY = 'microsoft.containerregistry/registries'
APP_SERVICE = 'microsoft.web/sites'
COSMOS = 'microsoft.documentdb/databaseaccounts'
POSTGRES = 'microsoft.dbforpostgresql/flexibleservers'
MYSQL = 'microsoft.dbformysql/flexibleservers'
SERVICE_BUS = 'microsoft.servicebus/namespaces'
SPECS = {
    SERVICE_BUS: {
        'localAuthenticationDisabled': ('disableLocalAuth', {True: 'configured', False: 'review'}),
        'minimumTls': ('minimumTlsVersion', {'1.0': 'review', '1.1': 'review', '1.2': 'configured'}),
        'publicNetworkAccess': ('publicNetworkAccess', {'Disabled': 'configured', 'Enabled': 'review',
                                                        'SecuredByPerimeter': 'review'}),
    },
    MYSQL: {
        'publicNetworkAccess': ('network.publicNetworkAccess', {'Disabled': 'configured', 'Enabled': 'review'}),
        'highAvailabilityMode': ('highAvailability.mode', {'Disabled': 'reported', 'SameZone': 'reported',
                                                            'ZoneRedundant': 'reported'}),
    },
    POSTGRES: {
        'publicNetworkAccess': ('network.publicNetworkAccess', {'Disabled': 'configured', 'Enabled': 'review'}),
        'entraAuthentication': ('authConfig.activeDirectoryAuth', {'Enabled': 'configured', 'Disabled': 'review'}),
        'passwordAuthentication': ('authConfig.passwordAuth', {'Enabled': 'review', 'Disabled': 'configured'}),
        'geoRedundantBackup': ('backup.geoRedundantBackup', {'Enabled': 'reported', 'Disabled': 'reported'}),
    },
    COSMOS: {
        'localAuthenticationDisabled': ('disableLocalAuth', {True: 'configured', False: 'review'}),
        'minimumTls': ('minimalTlsVersion', {'Tls': 'review', 'Tls11': 'review',
                                             'Tls12': 'configured', 'Tls13': 'configured'}),
        'publicNetworkAccess': ('publicNetworkAccess', {'Disabled': 'configured', 'Enabled': 'review',
                                                        'SecuredByPerimeter': 'review'}),
    },
    APP_SERVICE: {
        'httpsOnly': ('httpsOnly', {True: 'configured', False: 'review'}),
        'publicNetworkAccess': ('publicNetworkAccess', {'Disabled': 'configured', 'Enabled': 'review'}),
        'minimumTls': ('siteConfig.minTlsVersion', {'1.0': 'review', '1.1': 'review',
                                                    '1.2': 'configured', '1.3': 'configured'}),
        'clientCertificateEnabled': ('clientCertEnabled', {True: 'reported', False: 'reported'}),
    },
    REGISTRY: {
        'adminAccountEnabled': ('adminUserEnabled', {True: 'review', False: 'configured'}),
        'anonymousPullEnabled': ('anonymousPullEnabled', {True: 'review', False: 'configured'}),
        'publicNetworkAccess': ('publicNetworkAccess', {'Disabled': 'configured', 'Enabled': 'review'}),
        'firewallDefaultAction': ('networkRuleSet.defaultAction', {'Deny': 'configured', 'Allow': 'review'}),
    },
    SQL: {
        'minimumTls': ('minimalTlsVersion', {'None': 'review', '1.0': 'review', '1.1': 'review',
                                             '1.2': 'configured', '1.3': 'configured'}),
        'publicNetworkAccess': ('publicNetworkAccess', {'Disabled': 'configured', 'Enabled': 'review',
                                                        'SecuredByPerimeter': 'review'}),
        'outboundNetworkRestriction': ('restrictOutboundNetworkAccess', {'Enabled': 'configured',
                                                                         'Disabled': 'review'}),
    },
    STORAGE: {
        'secureTransfer': ('supportsHttpsTrafficOnly', {True: 'configured', False: 'review'}),
        'minimumTls': ('minimumTlsVersion', {'TLS1_0': 'review', 'TLS1_1': 'review',
                                             'TLS1_2': 'configured', 'TLS1_3': 'configured'}),
        'anonymousBlobAccessAllowed': ('allowBlobPublicAccess', {True: 'review', False: 'configured'}),
        'sharedKeyAccessAllowed': ('allowSharedKeyAccess', {True: 'review', False: 'configured'}),
        'publicNetworkAccess': ('publicNetworkAccess', {'Disabled': 'configured', 'Enabled': 'review',
                                                         'SecuredByPerimeter': 'review'}),
        'firewallDefaultAction': ('networkAcls.defaultAction', {'Deny': 'configured', 'Allow': 'review'}),
    },
    VAULT: {
        'purgeProtection': ('enablePurgeProtection', {True: 'configured', False: 'review'}),
        'softDelete': ('enableSoftDelete', {True: 'configured', False: 'review'}),
        'azureRbacDataPlane': ('enableRbacAuthorization', {True: 'configured', False: 'review'}),
        'publicNetworkAccess': ('publicNetworkAccess', {'Disabled': 'configured', 'Enabled': 'review',
                                                         'SecuredByPerimeter': 'review'}),
        'firewallDefaultAction': ('networkAcls.defaultAction', {'Deny': 'configured', 'Allow': 'review'}),
    },
}


def query(kind):
    fields = [f'{label}=properties.{prop}' for label, (prop, _) in SPECS[kind].items()]
    if kind == VAULT:
        fields.append('softDeleteRetentionDays=properties.softDeleteRetentionInDays')
    if kind == MYSQL:
        fields.append('backupRetentionDays=properties.backup.backupRetentionDays')
    return f"Resources | where type =~ '{kind}' | project id,name,type,subscriptionId,location," + ','.join(fields)


def collect(selected, call):
    rows, sources, gaps = [], [], []
    subs, tenant = selected['subscriptions'], selected['tenant']
    for kind, label in ((STORAGE, 'Azure Storage'), (VAULT, 'Azure Key Vault'),
                        (SQL, 'Azure SQL logical server'), (REGISTRY, 'Azure Container Registry'),
                        (APP_SERVICE, 'App Service and Function Apps'), (COSMOS, 'Azure Cosmos DB'),
                        (POSTGRES, 'Azure Database for PostgreSQL Flexible Server'),
                        (MYSQL, 'Azure Database for MySQL Flexible Server'),
                        (SERVICE_BUS, 'Azure Service Bus')):
        try:
            evidence = azure.rg_query(call, subs, query(kind), tenant)
        except ValueError:
            sources.append({'source': label + ' configuration', 'status': 'unavailable'})
            gaps.append(label + ' configuration is unavailable in the selected scope.')
            continue
        observed = {}
        omitted = 0
        for item in evidence:
            if not isinstance(item, dict):
                omitted += 1
                continue
            record = str(item.get('id') or '')
            parts = record.lower().split('/')
            sub = str(item.get('subscriptionId') or '').lower()
            if (str(item.get('type') or '').lower() != kind or sub not in subs
                    or len(parts) != 9 or parts[:3] != ['', 'subscriptions', sub]
                    or parts[3] != 'resourcegroups' or not parts[4] or parts[5] != 'providers'
                    or '/'.join(parts[6:8]) != kind or not parts[8]):
                omitted += 1
                continue
            if record.lower() in observed:
                # Conflicting inventory should not count twice or become a second finding.
                omitted += 1
                continue
            controls = {}
            for field, (_, outcomes) in SPECS[kind].items():
                value = item.get(field)
                # JSON booleans are distinct from numbers, including Python's 0 == False.
                state = next((state for allowed, state in outcomes.items()
                              if type(value) is type(allowed) and value == allowed), 'not_reported')
                controls[field] = {'value': value if state != 'not_reported' else None, 'state': state}
            if kind == VAULT:
                retention = item.get('softDeleteRetentionDays')
                valid = type(retention) is int and 7 <= retention <= 90
                controls['softDeleteRetentionDays'] = {'value': retention if valid else None,
                                                       'state': 'reported' if valid else 'not_reported'}
            if kind == MYSQL:
                retention = item.get('backupRetentionDays')
                valid = type(retention) is int and 1 <= retention <= 35
                controls['backupRetentionDays'] = {'value': retention if valid else None,
                                                   'state': 'reported' if valid else 'not_reported'}
            observed[record.lower()] = {'id': record, 'name': str(item.get('name') or parts[8]),
                                       'type': kind, 'subscriptionId': sub, 'location': str(item.get('location') or ''),
                                       'controls': controls}
        incomplete = sum(any(v['state'] == 'not_reported' for v in row['controls'].values())
                         for row in observed.values())
        state = ('partial' if omitted or incomplete else ('available' if observed else 'empty'))
        sources.append({'source': label + ' configuration', 'status': state})
        if omitted:
            gaps.append(f'{label}: {omitted} invalid, out-of-scope or duplicate records omitted.')
        if incomplete:
            gaps.append(f'{label}: {incomplete} resources have controls that Azure Resource Graph did not report; defaults were not inferred.')
        if not evidence:
            gaps.append(label + ': no matching resources were visible; this is not a control pass.')
        rows.extend(observed[key] for key in sorted(observed))
    gaps.append('Storage and Key Vault evidence is account or vault configuration only. '
                'Container access and retention, key or secret contents and expiry, effective network reachability, '
                'and use of any authentication method were not assessed.')
    gaps.append('Azure SQL evidence covers logical server settings only. SQL Managed Instance, '
                'firewall rules, private endpoint connectivity, authentication, auditing, database '
                'encryption and observed traffic were not assessed by these checks.')
    gaps.append('Azure Container Registry evidence reflects reported registry settings, not actual '
                'reachability or use. Unreported controls may be unavailable for the SKU. Credentials, '
                'repository permissions, image contents, vulnerabilities and private endpoint traffic were not collected.')
    gaps.append('App Service and Function App evidence covers top-level site resources only. '
                'Deployment slots, SCM settings, application authentication, actual reachability, and certificate '
                'requirements or enforcement were not assessed. No app settings or secrets were read.')
    gaps.append('Azure Cosmos DB evidence is limited to ARM database account settings, not vCore resources. '
                'Interpret authentication and TLS flags with the account API; defaults, effective reachability, '
                'network rules, credentials, data-plane roles and actual authentication were not assessed.')
    gaps.append('PostgreSQL evidence is limited to Flexible Server configuration. VNet-integrated servers '
                'may not report public access. Authentication modes do not verify actual sign-ins. '
                'Geo-redundant backup is inventory only, not a recovery verdict; firewall rules, '
                'private reachability, TLS settings and restore readiness were not assessed.')
    gaps.append('MySQL evidence is limited to Flexible Server configuration. Backup retention and high '
                'availability mode are reported settings, not recovery or failover evidence. '
                'Actual reachability, firewall rules, successful backups, restore tests and regional DR '
                'were not assessed. Missing values were not assumed.')
    gaps.append('Service Bus evidence covers namespace settings only. Queue and topic access, SAS keys, '
                'role assignments, network rules, private connectivity and actual client TLS were not assessed.')
    return rows, sources, gaps
