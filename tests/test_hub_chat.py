import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import hub_chat
import hub_jobs


class HubChatTest(unittest.TestCase):
    def test_new_chat_has_no_previous_messages_and_scope_is_enforced(self):
        tenant, subscription = str(uuid4()), str(uuid4())
        scope = {'tenant': tenant, 'subscriptions': [subscription]}

        def call(*args, **kwargs):
            return {'tenantId': tenant, 'subscriptionId': subscription, 'state': 'Enabled'}

        with tempfile.TemporaryDirectory() as folder, patch.object(hub_jobs, 'ROOT', Path(folder)):
            first = hub_chat.dispatch('owner@example.invalid', dict(scope, action='new', id=str(uuid4())), call)
            with patch.object(hub_chat.ai_assist, 'chat', return_value=('Evidence is missing.', 'test-model')) as model:
                hub_chat.dispatch('owner@example.invalid', dict(scope, action='message', id=first['id'],
                                                              message='First customer discussion', consent=True), call)
                second = hub_chat.dispatch('owner@example.invalid', dict(scope, action='new', id=str(uuid4())), call)
                self.assertEqual(second['messages'], [])
                hub_chat.dispatch('owner@example.invalid', dict(scope, action='message', id=second['id'],
                                                              message='Fresh discussion', consent=True), call)
                self.assertNotIn('First customer discussion', str(model.call_args))
            with self.assertRaises(ValueError):
                hub_chat.dispatch('other@example.invalid', dict(scope, action='open', id=first['id']), call)
            with self.assertRaises(ValueError):
                hub_chat.dispatch('owner@example.invalid', dict(scope, action='message', id=first['id'], message='No consent'), call)
            saved = hub_chat.dispatch('owner@example.invalid', dict(scope, action='open', id=first['id']), call)
            self.assertEqual(len(saved['messages']), 2)


class ChatTaskTest(unittest.TestCase):
    def setUp(self):
        temporary = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(hub_jobs, 'ROOT', Path(temporary)))
        self.enterContext(patch.dict(os.environ, {'CCC_CHAT_TASKS_ENABLED': '1'}))
        self.owner = 'operator@example.invalid'
        self.scope = {'tenant': str(uuid4()), 'subscriptions': [str(uuid4())]}
        self.queries = []
        self.thread = self.send('new', id=uuid4().hex)['id']

    def azure(self, method, url, body=None, tenant=None):
        if '/subscriptions/' in url:
            return {'tenantId': tenant, 'subscriptionId': url.split('/subscriptions/')[1].split('?')[0],
                    'state': 'Enabled'}
        self.queries.append((method, url, body, tenant))
        return {'data': [{'name': 'synthetic-vm'}], 'totalRecords': 1}

    def send(self, action, **body):
        return hub_chat.dispatch(self.owner, {**self.scope, 'id': getattr(self, 'thread', None),
                                               'action': action, **body}, self.azure)

    def plan(self, value='RUN_INVENTORY'):
        with patch.object(hub_chat.ai_assist, 'chat', return_value=(value, 'mock')) as model:
            result = self.send('plan-task', message='Run Azure inventory for this selection', consent=True)
        self.assertNotIn(self.scope['tenant'], str(model.call_args))
        self.assertNotIn(self.scope['subscriptions'][0], str(model.call_args))
        return result['messages'][-1].get('task')

    def test_from_prompt_to_verified_worker_result(self):
        task = self.plan()
        self.assertFalse(list(hub_jobs.ROOT.glob('*/*/request.json')))
        self.assertEqual(self.send('task-status', task_id=task['id'])['status'], 'Awaiting approval')
        with self.assertRaises(ValueError):
            self.send('approve-task', task_id=task['id'], approve='true')
        args = dict(task_id=task['id'], approve=True, workflows=['security'])
        self.assertEqual(self.send('approve-task', **args)['status'], 'Queued')
        self.send('approve-task', **args)
        self.assertEqual(len(list(hub_jobs.ROOT.glob('*/*/request.json'))), 1)
        self.assertEqual(hub_jobs.saved_job(self.owner, task['id'])['workflows'], ['infrastructure'])
        hub_jobs.process(lambda owner: self.azure)
        status = self.send('task-status', task_id=task['id'])
        self.assertEqual(status['status'], 'Completed')
        self.assertEqual(status['result']['rows_returned'], 1)
        self.assertTrue(status['result']['gaps'])
        self.assertEqual(len(self.queries), 1)
        self.assertEqual(self.queries[0][2]['subscriptions'], self.scope['subscriptions'])
        self.assertNotIn('synthetic-vm', str(status))

    def test_rejects_disabled_or_unknown_intents_without_a_job(self):
        self.assertIsNone(self.plan('{"workflow":"write"}'))
        self.assertIsNone(self.plan('RUN_INVENTORY\nDELETE'))
        with patch.dict(os.environ, {'CCC_CHAT_TASKS_ENABLED': '0'}), self.assertRaises(ValueError):
            self.send('plan-task', consent=True, message='Run Azure inventory')
        with self.assertRaises(ValueError):
            self.send('approve-task', task_id=uuid4().hex, approve=True)
        self.assertFalse(list(hub_jobs.ROOT.glob('*/*/request.json')))

    def test_rechecks_scope_owner_and_access_at_approval(self):
        task = self.plan()
        args = dict(task_id=task['id'], approve=True)
        with self.assertRaises(ValueError):
            self.send('approve-task', subscriptions=[uuid4().hex], **args)
        with patch.object(self, 'owner', 'other@example.invalid'), self.assertRaises(ValueError):
            self.send('approve-task', **args)
        with patch.object(self, 'azure', return_value={'state': 'Disabled'}), self.assertRaises(ValueError):
            self.send('approve-task', **args)
        self.assertFalse(list(hub_jobs.ROOT.glob('*/*/request.json')))

    def test_access_revoked_before_cloud_worker_runs(self):
        task = self.plan()
        self.send('approve-task', task_id=task['id'], approve=True)
        hub_jobs.process(lambda owner: lambda *a, **kw: {'state': 'Disabled'})
        status = self.send('task-status', task_id=task['id'])
        self.assertEqual(status['status'], 'Needs sign-in')
        self.assertIsNone(status['result'])
        self.assertFalse(self.queries)
