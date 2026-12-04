"""Regression checks for scope enforcement and persisted worker checkpoints."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import hub_jobs as hub


class HubJobsTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = patch.object(hub, 'ROOT', Path(self.temp.name))
        self.root.start()
        self.addCleanup(self.root.stop)
        self.tenant, self.sub = str(uuid4()), str(uuid4())
        self.body = {'tenant': self.tenant, 'subscriptions': [self.sub], 'action': 'start',
                     'workflows': ['infrastructure', 'security'], 'id': str(uuid4())}
        self.queries = []

    def call(self, method, url, body=None, tenant=None):
        if method == 'GET':
            return {'tenantId': self.tenant, 'subscriptionId': self.sub, 'state': 'Enabled'}
        self.queries.append(body['query'])
        return {'data': []}

    def test_scope_and_plan_reuse_are_checked(self):
        job = hub.dispatch('one@example.invalid', self.body, self.call)
        self.assertEqual(job['id'], hub.dispatch('one@example.invalid', self.body, self.call)['id'])
        with self.assertRaises(ValueError):
            hub.dispatch('one@example.invalid', dict(self.body, workflows=['cost']), self.call)
        with self.assertRaises(ValueError):
            hub.dispatch('one@example.invalid', dict(self.body, tenant=str(uuid4())), self.call)
        self.assertEqual(hub.dispatch('two@example.invalid', dict(self.body, action='list'), self.call), {'jobs': []})

    def test_pause_restart_empty_results_and_checkpoint_reuse(self):
        owner = 'one@example.invalid'
        hub.dispatch(owner, self.body, self.call)
        hub.dispatch(owner, dict(self.body, action='pause'), self.call)
        hub.process(lambda owner: self.call)
        self.assertEqual(self.queries, [])
        hub.dispatch(owner, dict(self.body, action='resume'), self.call)
        hub.process(lambda owner: self.call)
        job = hub.dispatch(owner, dict(self.body, action='status'), self.call)
        self.assertEqual(job['status'], 'Completed')
        self.assertEqual(job['sections']['infrastructure']['status'], 'empty')
        count = len(self.queries)
        hub.process(lambda owner: self.call)
        self.assertEqual(len(self.queries), count)

    def test_revoked_access_stops_queued_job(self):
        owner = 'one@example.invalid'
        hub.dispatch(owner, self.body, self.call)
        def denied(owner):
            raise ValueError('Sign-in required')
        hub.process(denied)
        job = hub.dispatch(owner, dict(self.body, action='status'), self.call)
        self.assertEqual(job['status'], 'Needs sign-in')
        self.assertEqual(job['sections'], {})

    def test_failed_security_does_not_block_independent_work(self):
        hub.dispatch('one@example.invalid', self.body, self.call)
        def partial(method, url, body=None, tenant=None):
            if body and 'securityRules' in body['query']:
                raise ValueError('Azure returned HTTP 403.')
            return self.call(method, url, body, tenant)
        hub.process(lambda owner: partial)
        job = hub.dispatch('one@example.invalid', dict(self.body, action='status'), self.call)
        self.assertEqual(job['sections']['security']['status'], 'unavailable')
        self.assertEqual(job['sections']['infrastructure']['status'], 'empty')
        self.assertEqual(job['status'], 'Completed with gaps')

    def test_backup_inventory_is_reported_in_the_infrastructure_checkpoint(self):
        hub.dispatch('one@example.invalid', self.body, self.call)
        def backup_fixture(method, url, body=None, tenant=None):
            if method == 'GET':
                return self.call(method, url, body, tenant)
            self.assertEqual(tenant, self.tenant)
            self.assertEqual(body['subscriptions'], [self.sub])
            prefix = f'/subscriptions/{self.sub}/resourceGroups/synthetic/providers/'
            if body['query'] == hub.BACKUP_QUERY:
                records = [{'id': prefix + kind + '/sample',
                            'type': kind, 'subscriptionId': self.sub} for kind in hub.BACKUP_ITEM_TYPES]
                return {'data': records + records}
            if body['query'] == hub.QUERIES['infrastructure']:
                return {'data': [{'id': prefix + kind + '/sample',
                                  'type': kind, 'subscriptionId': self.sub} for kind in hub.BACKUP_VAULT_TYPES]}
            return self.call(method, url, body, tenant)
        hub.process(lambda owner: backup_fixture)
        saved = hub.dispatch('one@example.invalid', dict(self.body, action='status'), self.call)
        section = saved['sections']['infrastructure']
        self.assertEqual(section['findings'][0]['evidence'], [{
            'subscription': self.sub, 'recovery_services_vaults': 1, 'backup_vaults': 1,
            'recovery_services_protected_items': 1, 'backup_instances': 1,
        }])
        self.assertIn('not proof', ' '.join(section['gaps']))

    def test_unavailable_backup_evidence_is_not_reported_as_zero(self):
        def unavailable(method, url, body=None, tenant=None):
            if body and body.get('query') == hub.BACKUP_QUERY:
                raise ValueError('HTTP 403')
            return self.call(method, url, body, tenant)
        section = hub.collect('infrastructure', {'tenant': self.tenant, 'subscriptions': [self.sub]}, unavailable)
        self.assertEqual(section['status'], 'partial')
        self.assertEqual(section['findings'], [])
        self.assertEqual(section['sources'][-1]['status'], 'unavailable')

    def test_out_of_scope_backup_item_is_rejected(self):
        with self.assertRaises(ValueError):
            hub.backup_summary([], [{'id': '/subscriptions/wrong/backup',
                                     'type': next(iter(hub.BACKUP_ITEM_TYPES)),
                                     'subscriptionId': self.sub}], [self.sub])

    def test_csv_formula_is_escaped(self):
        section = {'scope': {'tenant': self.tenant, 'subscriptions': [self.sub]},
                   'captured_at': 'test', 'rows': [{'name': '=HYPERLINK("malicious")'}]}
        self.assertIn("'=HYPERLINK", hub.export_csv(section))


if __name__ == '__main__':
    unittest.main()
