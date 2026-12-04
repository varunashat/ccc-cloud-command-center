from urllib.parse import urlsplit, parse_qs
from uuid import uuid4
import unittest

import hub_jobs
import subscription_access as rbac


class SubscriptionAccessTests(unittest.TestCase):
    def setUp(self):
        self.tenant, self.sub, self.principal, self.role = [str(uuid4()) for _ in range(4)]
        self.selected = {'tenant': self.tenant, 'subscriptions': [self.sub]}
        self.scope = f'/subscriptions/{self.sub}'
        self.root = f'{self.scope}/providers/Microsoft.Authorization'
        self.calls = []

    def item(self, scope, principal_type='User', condition=None):
        return {'id': f'{scope}/providers/Microsoft.Authorization/roleAssignments/{uuid4()}',
                'properties': {'scope': scope, 'principalId': self.principal, 'principalType': principal_type,
                               'roleDefinitionId': f'{self.root}/roleDefinitions/{self.role}', 'condition': condition}}

    def test_worker_uses_subscription_scope_and_resolves_visible_roles(self):
        direct = self.item(self.scope)
        inherited = self.item('/providers/Microsoft.Management/managementGroups/synthetic', 'Group', 'synthetic rule')
        def call(method, url, body=None, tenant=None):
            self.assertEqual((method, tenant), ('GET', self.tenant))
            self.calls.append(url)
            path = urlsplit(url).path
            if path.endswith('/roleDefinitions'):
                return {'value': [{'id': f'{self.root}/roleDefinitions/{self.role}',
                                   'properties': {'roleName': 'Reader'}}]}
            self.assertEqual(path, self.root + '/roleAssignments')
            if 'skiptoken' in url:
                return {'value': [inherited, direct]}
            self.assertEqual(parse_qs(urlsplit(url).query)['$filter'], ['atScope()'])
            return {'value': [direct], 'nextLink': rbac.ARM + path + '?skiptoken=synthetic'}
        section = hub_jobs.collect('subscription-access', self.selected, call)
        self.assertEqual(section['status'], 'available')
        self.assertEqual([r['assignment'] for r in section['rows']], ['Direct', 'Inherited'])
        self.assertEqual([r['role'] for r in section['rows']], ['Reader', 'Reader'])
        self.assertEqual([r['conditional_assignment'] for r in section['rows']], [False, True])
        self.assertNotIn('synthetic rule', str(section))
        self.assertIn(self.principal, hub_jobs.export_csv(section))
        self.assertEqual(len(self.calls), 3)

    def test_rejects_continuation_to_another_subscription_before_sending_credentials(self):
        def call(method, url, body=None, tenant=None):
            self.calls.append(url)
            return {'value': [self.item(self.scope)], 'nextLink': rbac.ARM + self.root.replace(self.sub, str(uuid4())) + '/roleAssignments'}
        section = hub_jobs.collect('subscription-access', self.selected, call)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(section['status'], 'unavailable')
        self.assertEqual(section['rows'], [])

    def test_missing_role_names_and_unrelated_scope_are_visible_gaps(self):
        def call(method, url, body=None, tenant=None):
            if '/roleDefinitions' in url:
                raise ValueError('403')
            return {'value': [self.item(self.scope), self.item(self.scope + '/resourceGroups/out-of-scope')]}
        section = hub_jobs.collect('subscription-access', self.selected, call)
        self.assertEqual(section['status'], 'partial')
        self.assertEqual(len(section['rows']), 1)
        self.assertEqual(section['rows'][0]['role'], 'Unresolved')
        self.assertEqual(section['rows'][0]['role_definition_id'], self.role)
        self.assertIn('1 assignments omitted', section['gaps'][0])

    def test_waf_preserves_available_inventory_when_access_is_unavailable(self):
        def call(method, url, body=None, tenant=None):
            if 'roleAssignments?' in url:
                raise ValueError('403')
            return {'data': []}
        report = hub_jobs.collect('waf', self.selected, call)
        self.assertEqual(report['status'], 'partial')
        self.assertEqual(report['sources'][0]['status'], 'empty')
        self.assertEqual(report['subscription_access']['status'], 'unavailable')
        self.assertEqual(report['subscription_access']['rows'], [])
