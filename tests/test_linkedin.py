import json
import time
import pytest
import linkedin as L
import social_ig as S


@pytest.fixture(autouse=True)
def store(tmp_path, monkeypatch):
    monkeypatch.setenv('CCC_SOCIAL_DIR', str(tmp_path))
    vault = {}
    monkeypatch.setattr(S, 'kv_get', lambda name=None: vault.get(name))
    monkeypatch.setattr(S, 'kv_set', lambda c, name=None: vault.__setitem__(name, c))
    monkeypatch.setattr(S, 'vault_url', lambda: 'https://v.vault.azure.net')
    return vault


def test_app_save_validates(store):
    with pytest.raises(ValueError):
        L.save_app({'client_id': 'x', 'client_secret': 'y'})
    L.save_app({'client_id': 'abcdefgh1234', 'client_secret': 'secretsecret'})
    assert store['linkedin-creds']['client_id'] == 'abcdefgh1234'
    assert 'secretsecret' not in json.dumps(L.state('h'))


def test_oauth_state_single_use(store):
    L.save_app({'client_id': 'abcdefgh1234', 'client_secret': 'secretsecret'})
    url = L.auth_url('ccc.example.com')['url']
    assert 'w_member_social' in url and 'ccc.example.com%2Flinkedin%2Fcallback' in url
    with pytest.raises(ValueError):
        L.callback('ccc.example.com', 'code', 'wrong-state')


def test_publish_needs_connection_and_only_drafts(store, monkeypatch):
    with pytest.raises(ValueError):
        L.publish('nope')
    store['linkedin-creds'] = {'token': 't', 'urn': 'urn:li:person:1', 'expires': '2999-01-01'}
    S._save('linkedin_posts.json', [{'id': 'a1', 'text': 'hello', 'image': '', 'status': 'draft', 'topic': 't'}])
    calls = []
    class H(dict):
        pass
    monkeypatch.setattr(L, '_li', lambda m, u, payload=None, raw=None, ctype=None: (calls.append((m, u, payload)) or ({}, {'x-restli-id': 'urn:li:share:9'})))
    L.publish('a1')
    assert calls[0][2]['commentary'] == 'hello' and calls[0][2]['lifecycleState'] == 'PUBLISHED'
    assert S._load('linkedin_posts.json', [])[0]['status'] == 'published'
    with pytest.raises(ValueError):
        L.publish('a1')  # already published


def test_expired_token_refused(store):
    store['linkedin-creds'] = {'token': 't', 'urn': 'u', 'expires': '2000-01-01'}
    with pytest.raises(ValueError):
        L.publish('x')
