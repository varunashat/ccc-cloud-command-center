"""Synthetic checks for scoped read-only account configuration and missing evidence."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

import azure_data_posture as posture
import hub_jobs
import test_modern_workspace_http as http_fixture


def resource(sub, kind, **fields):
    return {'id': f'/subscriptions/{sub}/resourceGroups/test/providers/{kind}/fixture',
            'subscriptionId': sub, 'type': kind, 'name': 'fixture', **fields}


class DataPostureHttpTest(http_fixture.ModernWorkspaceHttpTest):
    # Reuse the signed-in HTTP fixture without inheriting unrelated tests.
    test_page_to_sample_and_report = None
    test_hosted_waf_report_contains_subscription_access_and_its_own_csv = None
    test_rejects_unauthorized_and_invalid_requests = None

    def test_hosted_worker_keeps_property_evidence_and_gaps_in_export(self):
        directory, sub = [str(uuid4()) for _ in range(2)]
        storage = resource(sub, posture.STORAGE, secureTransfer=True, minimumTls='TLS1_2',
                           anonymousBlobAccessAllowed=False, sharedKeyAccessAllowed=True,
                           publicNetworkAccess='Enabled', firewallDefaultAction='Deny')
        vault = resource(sub, posture.VAULT, purgeProtection=False, softDelete=True,
                         softDeleteRetentionDays=30, azureRbacDataPlane=0,
                         publicNetworkAccess='Disabled', firewallDefaultAction='Deny')
        sql = resource(sub, posture.SQL, minimumTls='1.2', publicNetworkAccess='SecuredByPerimeter',
                       outboundNetworkRestriction='Enabled', administratorLogin='should-not-be-exported')
        registry = resource(sub, posture.REGISTRY, adminAccountEnabled=True, anonymousPullEnabled=False,
                            publicNetworkAccess='Enabled', firewallDefaultAction='Deny',
                            unprojectedMarker='do-not-export-this-marker')
        site = resource(sub, posture.APP_SERVICE, httpsOnly=True, publicNetworkAccess='Disabled',
                        minimumTls='1.1', clientCertificateEnabled=False, appSettings='omit-application-settings')
        cosmos = resource(sub, posture.COSMOS, localAuthenticationDisabled=False, minimumTls='Tls12',
                          publicNetworkAccess='SecuredByPerimeter', documentEndpoint='omit-document-endpoint')
        postgres = resource(sub, posture.POSTGRES, publicNetworkAccess='Disabled', entraAuthentication='Enabled',
                            passwordAuthentication='Enabled', geoRedundantBackup='Disabled',
                            administratorLogin='omit-postgres-login')
        mysql = resource(sub, posture.MYSQL, publicNetworkAccess='Enabled', highAvailabilityMode='SameZone',
                         backupRetentionDays=14, fullyQualifiedDomainName='omit-mysql-fqdn')
        bus = resource(sub, posture.SERVICE_BUS, publicNetworkAccess='Enabled', minimumTls='1.2',
                       localAuthenticationDisabled=True, primaryKey='omit-service-bus-key')
        other = resource(str(uuid4()), posture.VAULT, purgeProtection=True)
        queries = []

        def call(method, url, body=None, tenant=None):
            self.assertEqual(tenant, directory)
            if method == 'GET':
                return {'tenantId': tenant, 'subscriptionId': sub, 'state': 'Enabled'}
            self.assertIn('Microsoft.ResourceGraph/resources', url)
            self.assertEqual(body['subscriptions'], [sub])
            query = body['query']
            queries.append(query)
            if query == posture.query(posture.STORAGE):
                return {'data': [storage]}
            if query == posture.query(posture.VAULT):
                return {'data': [vault, other]}
            if query == posture.query(posture.SQL):
                return {'data': [sql]}
            if query == posture.query(posture.REGISTRY):
                return {'data': [registry]}
            if query == posture.query(posture.APP_SERVICE):
                return {'data': [site]}
            if query == posture.query(posture.COSMOS):
                return {'data': [cosmos]}
            if query == posture.query(posture.POSTGRES):
                return {'data': [postgres]}
            if query == posture.query(posture.MYSQL):
                return {'data': [mysql]}
            if query == posture.query(posture.SERVICE_BUS):
                return {'data': [bus]}
            return {'data': []}

        request = {'channel': 'assessment-hub', 'tenant': directory,
                   'subscriptions': [sub], 'id': str(uuid4()), 'workflows': ['security']}
        with TemporaryDirectory() as folder, patch.object(hub_jobs, 'ROOT', Path(folder)), \
                patch.object(hub_jobs.azure, 'make_caller', return_value=call):
            self.assertEqual(self.request('/api/supervisor', dict(request, action='start'))[0], 200)
            hub_jobs.process(lambda owner: call)
            code, _, raw = self.request('/api/supervisor', dict(request, action='status'))
        self.assertEqual(code, 200)
        section = json.loads(raw)['sections']['security']
        self.assertEqual(section['status'], 'partial')
        rows = {row['type']: row for row in section['rows']}
        self.assertEqual(rows[posture.STORAGE]['controls']['sharedKeyAccessAllowed']['state'], 'review')
        self.assertEqual(rows[posture.VAULT]['controls']['purgeProtection']['value'], False)
        self.assertEqual(rows[posture.VAULT]['controls']['azureRbacDataPlane']['state'], 'not_reported')
        self.assertEqual(rows[posture.VAULT]['controls']['softDeleteRetentionDays']['value'], 30)
        self.assertNotIn(other['id'], raw)
        self.assertIn('softDeleteRetentionDays', section['csv'])
        self.assertEqual(rows[posture.SQL]['controls']['minimumTls']['state'], 'configured')
        self.assertEqual(rows[posture.SQL]['controls']['publicNetworkAccess']['state'], 'review')
        self.assertEqual(rows[posture.SQL]['controls']['outboundNetworkRestriction']['state'], 'configured')
        self.assertIn('outboundNetworkRestriction', section['csv'])
        self.assertNotIn('should-not-be-exported', raw)
        self.assertEqual(rows[posture.REGISTRY]['controls']['adminAccountEnabled']['state'], 'review')
        self.assertEqual(rows[posture.REGISTRY]['controls']['anonymousPullEnabled']['state'], 'configured')
        self.assertIn('adminAccountEnabled', section['csv'])
        self.assertNotIn('do-not-export-this-marker', raw)
        self.assertEqual(rows[posture.APP_SERVICE]['controls']['httpsOnly']['state'], 'configured')
        self.assertEqual(rows[posture.APP_SERVICE]['controls']['minimumTls']['state'], 'review')
        self.assertEqual(rows[posture.APP_SERVICE]['controls']['clientCertificateEnabled'],
                         {'state': 'reported', 'value': False})
        self.assertIn('clientCertificateEnabled', section['csv'])
        self.assertNotIn('omit-application-settings', raw)
        self.assertEqual(rows[posture.COSMOS]['controls']['localAuthenticationDisabled']['state'], 'review')
        self.assertEqual(rows[posture.COSMOS]['controls']['minimumTls']['state'], 'configured')
        self.assertEqual(rows[posture.COSMOS]['controls']['publicNetworkAccess']['state'], 'review')
        self.assertIn('localAuthenticationDisabled', section['csv'])
        self.assertNotIn('omit-document-endpoint', raw)
        controls = rows[posture.POSTGRES]['controls']
        self.assertEqual(controls['publicNetworkAccess']['state'], 'configured')
        self.assertEqual(controls['entraAuthentication']['state'], 'configured')
        self.assertEqual(controls['passwordAuthentication']['state'], 'review')
        self.assertEqual(controls['geoRedundantBackup'], {'value': 'Disabled', 'state': 'reported'})
        self.assertIn('geoRedundantBackup', section['csv'])
        self.assertNotIn('omit-postgres-login', raw)
        mysql_controls = rows[posture.MYSQL]['controls']
        self.assertEqual(mysql_controls['publicNetworkAccess']['state'], 'review')
        self.assertEqual(mysql_controls['highAvailabilityMode'], {'value': 'SameZone', 'state': 'reported'})
        self.assertEqual(mysql_controls['backupRetentionDays'], {'value': 14, 'state': 'reported'})
        self.assertIn('backupRetentionDays', section['csv'])
        self.assertNotIn('omit-mysql-fqdn', raw)
        bus_controls = rows[posture.SERVICE_BUS]['controls']
        self.assertEqual(bus_controls['publicNetworkAccess']['state'], 'review')
        self.assertEqual(bus_controls['minimumTls']['state'], 'configured')
        self.assertEqual(bus_controls['localAuthenticationDisabled'], {'value': True, 'state': 'configured'})
        self.assertIn('localAuthenticationDisabled', section['csv'])
        self.assertNotIn('omit-service-bus-key', raw)
        self.assertEqual(len(queries), 11)
        self.assertIn('properties.minimumTlsVersion', queries[9])
        self.assertNotIn('primaryKey', queries[9])
        self.assertIn('properties.backup.backupRetentionDays', queries[8])
        self.assertNotIn('fullyQualifiedDomainName', queries[8])
        self.assertIn('properties.network.publicNetworkAccess', queries[7])
        self.assertNotIn('administratorLogin', queries[7])
        self.assertIn('properties.disableLocalAuth', queries[6])
        self.assertNotIn('documentEndpoint', queries[6])
        self.assertIn('properties.siteConfig.minTlsVersion', queries[5])
        self.assertNotIn('appSettings', queries[5])
        self.assertIn('properties.networkRuleSet.defaultAction', queries[4])
        self.assertIn('properties.minimalTlsVersion', queries[3])
        self.assertNotIn('administratorLogin', queries[3])
        self.assertIn('properties.minimumTlsVersion', queries[1])
        self.assertIn('properties.enablePurgeProtection', queries[2])

    def test_inaccessible_and_empty_are_distinct(self):
        selected = {'tenant': str(uuid4()), 'subscriptions': [str(uuid4())]}

        def call(method, url, body, tenant):
            if body['query'] == posture.query(posture.VAULT):
                raise ValueError('synthetic 403')
            return {'data': []}

        rows, sources, gaps = posture.collect(selected, call)
        self.assertEqual(rows, [])
        self.assertEqual([source['status'] for source in sources], ['empty', 'unavailable', 'empty', 'empty', 'empty', 'empty', 'empty', 'empty', 'empty'])
        self.assertIn('not a control pass', gaps[0])
        self.assertIn('configuration is unavailable', gaps[1])


    def test_sql_unknown_states_and_invalid_scope_are_not_passes(self):
        sub = str(uuid4())
        selected = {'tenant': str(uuid4()), 'subscriptions': [sub]}
        valid = resource(sub, posture.SQL, minimumTls=1.2, publicNetworkAccess='Disabled',
                         outboundNetworkRestriction=None)
        legacy = resource(sub, posture.SQL, minimumTls='1.1', publicNetworkAccess='Enabled',
                          outboundNetworkRestriction='Disabled')
        legacy['id'] = legacy['id'].rsplit('/', 1)[0] + '/legacy'
        wrong_sub = resource(str(uuid4()), posture.SQL, minimumTls='1.3')
        wrong_type = resource(sub, 'microsoft.sql/managedinstances', minimumTls='1.3')

        def call(method, url, body, tenant):
            return {'data': [valid, legacy, wrong_sub, wrong_type]
                    if body['query'] == posture.query(posture.SQL) else []}

        rows, sources, gaps = posture.collect(selected, call)
        self.assertEqual(len(rows), 2)
        self.assertEqual(next(s['status'] for s in sources if s['source'].startswith('Azure SQL')), 'partial')
        self.assertEqual([item['state'] for item in rows[0]['controls'].values()],
                         ['not_reported', 'configured', 'not_reported'])
        self.assertTrue(all(item['state'] == 'review' for item in rows[1]['controls'].values()))
        self.assertTrue(any('2 invalid' in note for note in gaps))


    def test_registry_missing_and_malformed_flags_are_unknown(self):
        sub = str(uuid4())
        selected = {'tenant': str(uuid4()), 'subscriptions': [sub]}
        registry = resource(sub, posture.REGISTRY, adminAccountEnabled=0, anonymousPullEnabled=True,
                            publicNetworkAccess='Disabled')

        def call(method, url, body, tenant):
            return {'data': [registry] if body['query'] == posture.query(posture.REGISTRY) else []}

        rows, sources, gaps = posture.collect(selected, call)
        self.assertEqual(next(s['status'] for s in sources if s['source'].startswith('Azure Container Registry')), 'partial')
        self.assertEqual([control['state'] for control in rows[0]['controls'].values()],
                         ['not_reported', 'review', 'configured', 'not_reported'])
        self.assertTrue(any('SKU' in gap for gap in gaps))


    def test_app_service_missing_configuration_and_slots_do_not_pass(self):
        sub = str(uuid4())
        selected = {'tenant': str(uuid4()), 'subscriptions': [sub]}
        site = resource(sub, posture.APP_SERVICE, httpsOnly=False, publicNetworkAccess=None)
        slot = dict(site, id=site['id'] + '/slots/test', httpsOnly=True)

        def call(method, url, body, tenant):
            return {'data': [site, slot] if body['query'] == posture.query(posture.APP_SERVICE) else []}

        rows, sources, gaps = posture.collect(selected, call)
        self.assertEqual(len(rows), 1)
        self.assertEqual(next(s['status'] for s in sources if s['source'].startswith('App Service')), 'partial')
        self.assertEqual([control['state'] for control in rows[0]['controls'].values()],
                         ['review', 'not_reported', 'not_reported', 'not_reported'])
        self.assertTrue(any('Deployment slots' in gap for gap in gaps))

    def test_cosmos_unknown_values_and_wrong_scope_are_not_passes(self):
        sub = str(uuid4())
        selected = {'tenant': str(uuid4()), 'subscriptions': [sub]}
        valid = resource(sub, posture.COSMOS, localAuthenticationDisabled=1,
                         minimumTls='Tls11', publicNetworkAccess=None)
        other = resource(str(uuid4()), posture.COSMOS, localAuthenticationDisabled=True)

        def call(method, url, body, tenant):
            self.assertEqual(body['subscriptions'], [sub])
            self.assertEqual(tenant, selected['tenant'])
            return {'data': [valid, other] if body['query'] == posture.query(posture.COSMOS) else []}

        rows, sources, gaps = posture.collect(selected, call)
        self.assertEqual(len(rows), 1)
        self.assertIn({'source': 'Azure Cosmos DB configuration', 'status': 'partial'}, sources)
        self.assertEqual(list(rows[0]['controls'].values()), [
            {'state': 'not_reported', 'value': None},
            {'state': 'review', 'value': 'Tls11'},
            {'state': 'not_reported', 'value': None},
        ])
        self.assertTrue(any('vCore' in gap for gap in gaps))

    def test_postgres_missing_access_and_invalid_enum_are_unknown(self):
        sub = str(uuid4())
        selected = {'tenant': str(uuid4()), 'subscriptions': [sub]}
        server = resource(sub, posture.POSTGRES, entraAuthentication='Disabled',
                          passwordAuthentication=True, geoRedundantBackup='Enabled')
        unrelated = resource(sub, 'microsoft.dbforpostgresql/servers', publicNetworkAccess='Disabled')

        def call(method, url, body, tenant):
            self.assertEqual(body['subscriptions'], [sub])
            self.assertEqual(tenant, selected['tenant'])
            return {'data': [server, unrelated] if body['query'] == posture.query(posture.POSTGRES) else []}

        rows, sources, gaps = posture.collect(selected, call)
        self.assertEqual(len(rows), 1)
        self.assertIn({'source': 'Azure Database for PostgreSQL Flexible Server configuration', 'status': 'partial'},
                      sources)
        self.assertEqual([control['state'] for control in rows[0]['controls'].values()],
                         ['not_reported', 'review', 'not_reported', 'reported'])
        self.assertTrue(any('restore readiness' in gap for gap in gaps))

    def test_mysql_invalid_retention_and_unknown_ha_are_not_passes(self):
        sub = str(uuid4())
        selected = {'tenant': str(uuid4()), 'subscriptions': [sub]}
        malformed = resource(sub, posture.MYSQL, highAvailabilityMode='Unknown', backupRetentionDays=True)
        valid = resource(sub, posture.MYSQL, publicNetworkAccess='Disabled',
                         highAvailabilityMode='ZoneRedundant', backupRetentionDays=35)
        valid['id'] = valid['id'].rsplit('/', 1)[0] + '/z-valid'
        wrong_scope = resource(str(uuid4()), posture.MYSQL, backupRetentionDays=7)

        def call(method, url, body, tenant):
            self.assertEqual(body['subscriptions'], [sub])
            self.assertEqual(tenant, selected['tenant'])
            return {'data': [malformed, valid, wrong_scope] if body['query'] == posture.query(posture.MYSQL) else []}

        rows, sources, gaps = posture.collect(selected, call)
        self.assertEqual(len(rows), 2)
        self.assertTrue(all(c['state'] == 'not_reported' for c in rows[0]['controls'].values()))
        self.assertEqual([c['state'] for c in rows[1]['controls'].values()],
                         ['configured', 'reported', 'reported'])
        self.assertIn({'source': 'Azure Database for MySQL Flexible Server configuration', 'status': 'partial'},
                      sources)
        self.assertTrue(any('not recovery or failover evidence' in gap for gap in gaps))

    def test_service_bus_unknown_tls_and_child_resource_are_not_passes(self):
        sub = str(uuid4())
        selected = {'tenant': str(uuid4()), 'subscriptions': [sub]}
        namespace = resource(sub, posture.SERVICE_BUS, publicNetworkAccess='SecuredByPerimeter',
                             minimumTls=1.2, localAuthenticationDisabled=False)
        child = dict(namespace, id=namespace['id'] + '/queues/synthetic')
        other = resource(str(uuid4()), posture.SERVICE_BUS, publicNetworkAccess='Disabled')

        def call(method, url, body, tenant):
            self.assertEqual(body['subscriptions'], [sub])
            self.assertEqual(tenant, selected['tenant'])
            return {'data': [namespace, child, other] if body['query'] == posture.query(posture.SERVICE_BUS) else []}

        rows, sources, gaps = posture.collect(selected, call)
        self.assertEqual(len(rows), 1)
        self.assertEqual([c['state'] for c in rows[0]['controls'].values()],
                         ['review', 'not_reported', 'review'])
        self.assertIn({'source': 'Azure Service Bus configuration', 'status': 'partial'}, sources)
        self.assertTrue(any('Queue and topic access' in gap for gap in gaps))
