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

    def test_subscription_access_principals_are_not_sent_to_the_model(self):
        scope = {'tenant': str(uuid4()), 'subscriptions': [str(uuid4())]}
        with tempfile.TemporaryDirectory() as folder, patch.object(hub_jobs, 'ROOT', Path(folder)):
            owner = 'owner@example.invalid'
            def call(*args, **kwargs):
                return {'tenantId': scope['tenant'], 'subscriptionId': scope['subscriptions'][0], 'state': 'Enabled'}
            chat = hub_chat.dispatch(owner, dict(scope, action='new', id=str(uuid4())), call)
            saved = {'jobs': [{'id': 'run', 'created': 'test', 'status': 'Completed', 'pending': None,
                               'workflows': ['subscription-access', 'infrastructure'],
                               'sections': {'subscription-access': {'rows': [{'principal_object_id': 'private-id'}]},
                                            'infrastructure': {'rows': [{'id': 'visible-resource'}]},
                                            'waf': {'rows': [], 'subscription_access': {'rows': [
                                                {'principal_object_id': 'private-waf-id'}]}}}}]}
            with patch.object(hub_jobs, 'dispatch', return_value=saved), \
                    patch.object(hub_chat.ai_assist, 'chat', return_value=('Answer', 'test')) as model:
                hub_chat.dispatch(owner, dict(scope, action='message', id=chat['id'],
                                              message='Summarize', consent=True), call)
            self.assertNotIn('private-id', str(model.call_args))
            self.assertNotIn('private-waf-id', str(model.call_args))
            self.assertIn('visible-resource', str(model.call_args))
