"""Synthetic checks for scoped read-only account configuration and missing evidence."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

import azure_data_posture as posture
import hub_jobs
from tests import test_modern_workspace_http as http_fixture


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
        self.assertEqual(len(queries), 4)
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
        self.assertEqual([source['status'] for source in sources], ['empty', 'unavailable'])
        self.assertIn('not a control pass', gaps[0])
        self.assertIn('configuration is unavailable', gaps[1])
