import foundry_studio as F, ai_assist

PNG = 'data:image/png;base64,iVBORw0KGgo='

def test_chat_builds_multimodal(monkeypatch):
    seen = {}
    def fake(msgs, mt, dep=None):
        seen['m'], seen['dep'] = msgs, dep
        return 'ok', 'gpt'
    monkeypatch.setattr(ai_assist, 'chat', fake)
    monkeypatch.setenv('CCC_STUDIO_VISION_DEPLOYMENT', 'gpt-4o')
    r = F.chat('u', {'messages': [{'role': 'user', 'text': 'hi'}, {'role': 'assistant', 'text': 'yo'}, {'role': 'user', 'text': 'what is this', 'images': [PNG, 'javascript:alert(1)']}]})
    assert r['answer'] == 'ok' and seen['dep'] == 'gpt-4o'
    last = seen['m'][-1]['content']
    assert last[0]['type'] == 'text' and len(last) == 2 and last[1]['image_url']['url'] == PNG
    assert seen['m'][0]['role'] == 'system'

def test_chat_rejects_empty():
    try:
        F.chat('u', {'messages': []}); assert False
    except ValueError:
        pass

def test_browser_needs_setup_and_authorisation(monkeypatch):
    for k in ('CCC_FOUNDRY_PROJECT_ENDPOINT', 'CCC_BROWSER_CONNECTION_ID'):
        monkeypatch.delenv(k, raising=False)
    try:
        F.browser_start('u', {'task': 'x', 'authorised': True}); assert False
    except LookupError:
        pass
    monkeypatch.setenv('CCC_FOUNDRY_PROJECT_ENDPOINT', 'https://a.services.ai.azure.com/api/projects/p')
    monkeypatch.setenv('CCC_BROWSER_CONNECTION_ID', 'c')
    try:
        F.browser_start('u', {'task': 'x'}); assert False
    except ValueError as e:
        assert 'authorise' in str(e)

def test_state_is_private():
    F.RUNS['r1'] = {'id': 'r1', 'user': 'a', 'task': 't', 'status': 'done', 'steps': [], 'messages': [], 'live_view': '', 'error': '', 'started': 0}
    assert F.browser_state('a', 'r1')['status'] == 'done'
    try:
        F.browser_state('b', 'r1'); assert False
    except ValueError:
        pass

def test_browser_input_carries_session_memory():
    h = [{'role': 'user', 'text': 'find my tenants'}, {'role': 'assistant', 'text': '[Browser run failed. Error: timeout]'}]
    t = F.build_input('retry', h, [])
    assert 'find my tenants' in t and 'timeout' in t and t.endswith('retry')
    assert F.build_input('x', [], []) == 'x'
    r = F.build_input('see', h, [PNG, 'javascript:alert(1)'])
    c = r[0]['content']
    assert len(c) == 2 and c[1]['type'] == 'input_image'

def test_browser_start_stores_history(monkeypatch):
    monkeypatch.setenv('CCC_FOUNDRY_PROJECT_ENDPOINT', 'https://a.services.ai.azure.com/api/projects/p')
    monkeypatch.setenv('CCC_BROWSER_CONNECTION_ID', 'c')
    monkeypatch.setattr(F, '_run_browser', lambda run: None)
    r = F.browser_start('mem-user', {'task': 'go on', 'authorised': True, 'history': [{'role': 'user', 'text': 'earlier ask'}]})
    assert 'earlier ask' in F.RUNS[r['id']]['input']

def test_live_view_taken_from_tool_output_and_old_links_stripped():
    class Ev:
        def model_dump_json(self):
            return '{"item":{"output":"{\\"liveViewUrl\\":\\"https://live.playwright.microsoft.com/#lv=1.H4sIAAA-x_y\\"}"}}'
    assert F.find_live(Ev()) == 'https://live.playwright.microsoft.com/#lv=1.H4sIAAA-x_y'
    t = F.build_input('go', [{'role': 'assistant', 'text': 'open https://live.playwright.microsoft.com/#lv=1.old now'}], [])
    assert 'lv=1.old' not in t and 'expired' in t
