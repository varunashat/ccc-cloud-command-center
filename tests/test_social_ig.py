import base64, datetime as dt, json, random
import pytest
import social_ig as S

PNG = b'\x89PNG\r\n\x1a\n' + b'0' * 20
TOKEN = 'IGAA' + 'x' * 60
REAL_TO_JPEG = S.to_jpeg


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv('CCC_SOCIAL_DIR', str(tmp_path))
    monkeypatch.setenv('CCC_KEYVAULT_URL', 'https://kv-test.vault.azure.net')
    monkeypatch.setenv('CCC_SOCIAL_STORAGE_URL', 'https://acct.blob.core.windows.net')
    monkeypatch.setattr(S, '_mi_token', lambda scope: 'mi-token')
    monkeypatch.setattr(S, 'trends', lambda topic: '')
    monkeypatch.setattr(S, 'to_jpeg', lambda raw: b'\xff\xd8\xff' + raw)
    return tmp_path


def fake_chat(monkeypatch, answer=None):
    import ai_assist
    answer = answer or json.dumps({'caption': 'Hello Dubai', 'hashtags': ['#ai', 'Dubai', '!!'], 'idea': 'drone shot', 'video_prompt': 'a sunrise over Dubai'})
    monkeypatch.setattr(ai_assist, 'chat', lambda m, mt, dep=None: (answer, 'gpt'))


def data_url(raw, mime='image/png'):
    return 'data:%s;base64,%s' % (mime, base64.b64encode(raw).decode())


def test_token_goes_to_key_vault_only_and_never_back(home, monkeypatch):
    calls = []
    def http(method, url, payload=None, headers=None, **k):
        calls.append((method, url, payload))
        return {'username': 'mannukiduniyaa'} if 'graph.facebook.com' in url else {}
    monkeypatch.setattr(S, '_http', http)
    r = S.connect({'user_id': '17841400000000', 'token': TOKEN})
    assert r == {'ok': True, 'account': 'mannukiduniyaa'} and TOKEN not in json.dumps(r)
    put = [c for c in calls if c[0] == 'PUT'][0]
    assert 'kv-test.vault.azure.net/secrets/' in put[1] and TOKEN in put[2]['value']
    for f in home.rglob('*.json'):
        assert TOKEN not in f.read_text()
    assert TOKEN not in json.dumps(S.state())


def test_connect_validates_and_requires_vault(monkeypatch):
    monkeypatch.setattr(S, '_http', lambda *a, **k: {'username': 'u'})
    with pytest.raises(ValueError):
        S.connect({'user_id': 'abc', 'token': TOKEN})
    with pytest.raises(ValueError):
        S.connect({'user_id': '17841400000000', 'token': 'short'})
    monkeypatch.delenv('CCC_KEYVAULT_URL')
    with pytest.raises(ValueError, match='Key Vault'):
        S.connect({'user_id': '17841400000000', 'token': TOKEN})
    monkeypatch.setenv('CCC_KEYVAULT_URL', 'https://evil.example.com')
    assert S.vault_url() == ''


def test_upload_creates_draft_with_ai_copy_and_default_is_approve_mode(monkeypatch):
    fake_chat(monkeypatch)
    p = S.add_media('u', {'data': data_url(PNG), 'instruction': 'nice view'})
    assert p['status'] == 'draft' and p['caption'] == 'Hello Dubai' and p['hashtags'] == ['ai', 'Dubai']
    assert S.settings()['mode'] == 'approve' and p['scheduled_at'] == ''


def test_upload_rejects_fake_and_unsupported_files(monkeypatch):
    fake_chat(monkeypatch)
    with pytest.raises(ValueError):
        S.add_media('u', {'data': data_url(b'not a png')})
    with pytest.raises(ValueError):
        S.add_media('u', {'data': data_url(b'x', 'application/pdf')})
    with pytest.raises(ValueError):
        S.add_media('u', {'data': 'javascript:alert(1)'})


def test_autopilot_approves_with_random_time_in_window(monkeypatch):
    fake_chat(monkeypatch)
    S.save_settings({'mode': 'auto', 'window': '09:00-21:00'})
    p = S.add_media('u', {'data': data_url(PNG)})
    assert p['status'] == 'approved'
    t = dt.datetime.fromisoformat(p['scheduled_at']).astimezone(S._tz('Asia/Dubai'))
    assert 9 <= t.hour < 21 and t > S.now()


def test_pick_time_respects_window_and_daily_limit():
    s = dict(S.DEFAULTS, max_per_day=1)
    base = dt.datetime(2026, 12, 2, 3, 0, tzinfo=dt.timezone.utc)             # 07:00 Dubai
    a = S.pick_time(s, base, random.Random(1))
    la = a.astimezone(S._tz('Asia/Dubai'))
    assert la.date() == dt.date(2026, 12, 2) and 9 <= la.hour < 21
    S._put_posts([{'id': 'a' * 12, 'status': 'approved', 'scheduled_at': S.iso(a)}])
    b = S.pick_time(s, base, random.Random(1)).astimezone(S._tz('Asia/Dubai'))
    assert b.date() == dt.date(2026, 12, 3)                                    # day is full, next day
    late = dt.datetime(2026, 12, 2, 18, 0, tzinfo=dt.timezone.utc)            # 22:00 Dubai, window closed
    assert S.pick_time(dict(S.DEFAULTS), late, random.Random(2)).astimezone(S._tz('Asia/Dubai')).date() == dt.date(2026, 12, 3)


def test_settings_validation():
    with pytest.raises(ValueError):
        S.save_settings({'window': '21:00-09:00'})
    with pytest.raises(ValueError):
        S.save_settings({'mode': 'yolo'})
    assert S.save_settings({'max_per_day': 99})['max_per_day'] == 10


def test_approve_needs_media_and_edit_cleans_tags(monkeypatch):
    p = S._new_post('image', 'generated', {'caption': 'c'}, [], status='draft')
    S._put_posts([p])
    with pytest.raises(ValueError, match='no image'):
        S.approve(p['id'])
    assert S.edit(p['id'], {'caption': 'new', 'hashtags': ['#a b', 'ok']})['hashtags'] == ['ab', 'ok']
    with pytest.raises(ValueError):
        S.approve('../../etc')


def test_publish_flow_reel_and_status_polling(monkeypatch, home):
    (home / 'media').mkdir(exist_ok=True)
    (home / 'media' / 'v1.mp4').write_bytes(b'\0\0\0\x18ftypmp42')
    p = S._new_post('reel', 'generated', {'caption': 'cap', 'hashtags': ['ai']}, ['v1.mp4'], ai_generated=True)
    p['id'], p['status'], p['scheduled_at'] = 'a' * 12, 'approved', S.iso(S.now() - dt.timedelta(minutes=1))
    S._put_posts([p])
    seen = []
    def http(method, url, payload=None, headers=None, **k):
        seen.append((method, url, payload))
        if '/secrets/' in url:
            return {'value': json.dumps({'user_id': '123456', 'token': TOKEN, 'refreshed': S.iso(S.now())})}
        if url.endswith('/media'):
            return {'id': 'cont1'}
        if 'fields=status_code' in url:
            return {'status_code': 'FINISHED'}
        if url.endswith('/media_publish'):
            return {'id': 'media9'}
        raise AssertionError(url)
    monkeypatch.setattr(S, '_http', http)
    monkeypatch.setattr(S, 'blob_publish_url', lambda path, name: 'https://acct.blob.core.windows.net/c/%s?sas' % name)
    monkeypatch.setattr(S, 'blob_delete', lambda name: seen.append(('DEL', name, None)))
    done = S.tick()
    assert done['status'] == 'published' and done['published_id'] == 'media9'
    create = [s for s in seen if s[1].endswith('/media')][0][2]
    assert create['media_type'] == 'REELS' and create['video_url'].startswith('https://acct.blob') and 'AI-generated' not in create['caption'] and create['caption'] == 'cap\n\n#ai'
    assert ('DEL', 'ig/%s.mp4' % ('a' * 12), None) in seen
    assert S.tick() is None


def test_publish_failure_is_recorded_not_raised_by_tick(monkeypatch, home):
    (home / 'media').mkdir(exist_ok=True)
    (home / 'media' / 'i.jpg').write_bytes(b'x')
    p = S._new_post('image', 'upload', {'caption': 'c'}, ['i.jpg'])
    p['id'], p['status'], p['scheduled_at'] = 'b' * 12, 'approved', S.iso(S.now() - dt.timedelta(minutes=1))
    S._put_posts([p])
    def http(method, url, payload=None, headers=None, **k):
        if '/secrets/' in url:
            return {'value': json.dumps({'user_id': '123456', 'token': TOKEN, 'refreshed': S.iso(S.now())})}
        raise RuntimeError('HTTP 400 from graph.instagram.com: bad')
    monkeypatch.setattr(S, '_http', http)
    monkeypatch.setattr(S, 'blob_publish_url', lambda path, name: 'https://x/y')
    monkeypatch.setattr(S, 'blob_delete', lambda name: None)
    assert S.tick() is None
    got = S._find(S.posts(), 'b' * 12)
    assert got['status'] == 'failed' and 'bad' in got['error']


def test_token_refresh_when_old(monkeypatch):
    calls = []
    def http(method, url, payload=None, headers=None, **k):
        calls.append((method, url))
        return {'access_token': 'NEW' * 20} if 'refresh_access_token' in url else {}
    monkeypatch.setattr(S, '_http', http)
    old = {'user_id': '1', 'token': TOKEN, 'refreshed': S.iso(S.now() - dt.timedelta(days=21))}
    assert S.refresh_token_if_due(old)['token'] == 'NEW' * 20
    assert any(m == 'PUT' for m, u in calls)
    calls.clear()
    assert S.refresh_token_if_due(dict(old, refreshed=S.iso(S.now())))['token'] == TOKEN and not calls


def test_studio_video_needs_sora_and_daily_cap(monkeypatch):
    fake_chat(monkeypatch)
    monkeypatch.delenv('CCC_SORA_DEPLOYMENT', raising=False)
    monkeypatch.delenv('CCC_IMAGE_DEPLOYMENT', raising=False)
    with pytest.raises(ValueError, match='AI video needs'):
        S.studio('u', {'instruction': 'x', 'video': True})
    with pytest.raises(ValueError):
        S.studio('u', {'instruction': ' '})
    monkeypatch.setenv('CCC_SORA_DEPLOYMENT', 'sora-2')
    monkeypatch.setattr(S.threading, 'Thread', lambda **k: type('T', (), {'start': lambda self: None})())
    p = S.studio('u', {'instruction': 'trending ai', 'video': True})
    assert p['status'] == 'generating' and p['ai_generated'] is True


def test_video_generation_failure_falls_back_to_draft(monkeypatch):
    fake_chat(monkeypatch)
    monkeypatch.setenv('CCC_SORA_DEPLOYMENT', 'sora-2')
    monkeypatch.setenv('AZURE_OPENAI_ENDPOINT', 'https://r.services.ai.azure.com')
    monkeypatch.setenv('AZURE_OPENAI_DEPLOYMENT', 'gpt')
    monkeypatch.setenv('AZURE_OPENAI_API_KEY', 'k')
    p = S._new_post('reel', 'generated', {'caption': 'c', 'video_prompt': 'p'}, [], True, 'generating')
    S._put_posts([p])
    monkeypatch.setattr(S, '_http', lambda *a, **k: (_ for _ in ()).throw(RuntimeError('quota exceeded')))
    S.generate_video(p['id'])
    got = S._find(S.posts(), p['id'])
    assert got['status'] == 'draft' and 'quota exceeded' in got['error']


def test_video_generation_success_logs_estimated_cost(monkeypatch, home):
    monkeypatch.setenv('CCC_SORA_DEPLOYMENT', 'sora-2')
    monkeypatch.setenv('AZURE_OPENAI_ENDPOINT', 'https://r.services.ai.azure.com')
    monkeypatch.setenv('AZURE_OPENAI_DEPLOYMENT', 'gpt')
    monkeypatch.setenv('AZURE_OPENAI_API_KEY', 'k')
    monkeypatch.setattr(S.time, 'sleep', lambda s: None)
    p = S._new_post('reel', 'generated', {'caption': 'c', 'video_prompt': 'p'}, [], True, 'generating')
    S._put_posts([p])
    def http(method, url, payload=None, headers=None, raw=False, **k):
        if method == 'POST':
            assert payload['size'] == '720x1280' and payload['model'] == 'sora-2'
            return {'id': 'vid1', 'status': 'queued'}
        if url.endswith('/content'):
            return b'\0\0\0\x18ftypmp42'
        return {'id': 'vid1', 'status': 'completed'}
    monkeypatch.setattr(S, '_http', http)
    S.generate_video(p['id'])
    got = S._find(S.posts(), p['id'])
    assert got['status'] == 'draft' and got['media'] == [p['id'] + '.mp4'] and got['cost_usd'] == 1.2
    assert (home / 'media' / got['media'][0]).is_file()


def test_delete_removes_media(home, monkeypatch):
    fake_chat(monkeypatch)
    p = S.add_media('u', {'data': data_url(PNG)})
    f = home / 'media' / p['media'][0]
    assert f.is_file()
    S.delete(p['id'])
    assert not f.exists() and S.posts() == []


def test_parse_json_rejects_garbage():
    with pytest.raises(ValueError):
        S.parse_json('no json here')
    assert S.parse_json('Sure! {"caption":"a","hashtags":["x"]}')['hashtags'] == ['x']


def test_azure_image_video_uses_image_deployment_and_ffmpeg(home, monkeypatch):
    import shutil, subprocess
    if not shutil.which('ffmpeg'):
        pytest.skip('ffmpeg not installed here')
    monkeypatch.setenv('CCC_IMAGE_DEPLOYMENT', 'ccc-image')
    monkeypatch.setenv('CCC_IMAGE_ENDPOINT', 'https://ccc-x.openai.azure.com')
    import ai_assist
    monkeypatch.setattr(ai_assist, '_auth_headers', lambda: {'api-key': 'k'})
    monkeypatch.setattr(ai_assist, 'chat', lambda m, mt, dep=None: (json.dumps({'scenes': ['a', 'b', 'c']}), 'gpt'))
    jpg = home / 'src.jpg'
    subprocess.run(['ffmpeg', '-y', '-loglevel', 'error', '-f', 'lavfi', '-i', 'color=c=red:s=1024x1536', '-frames:v', '1', str(jpg)], check=True)
    calls = []
    def http(method, url, payload=None, headers=None, **k):
        calls.append((url, payload))
        return {'data': [{'b64_json': base64.b64encode(jpg.read_bytes()).decode()}]}
    monkeypatch.setattr(S, '_http', http)
    assert S.video_provider() == 'azure-images'
    post = S._new_post('reel', 'generated', {'video_prompt': 'sunrise'}, [], True, 'generating')
    S._put_posts([post])
    out, cost = S.azure_video(post['id'])
    assert out.stat().st_size > 1000 and len(calls) == 4          # 20 s default / 6 s per scene
    assert calls[0][0] == 'https://ccc-x.openai.azure.com/openai/v1/images/generations' and calls[0][1]['model'] == 'ccc-image'
    assert not list(out.parent.glob(post['id'] + '_s*'))


def test_ai_video_gets_a_voice_over_and_runs_as_long_as_it(home, monkeypatch):
    import shutil, subprocess, base64
    if not shutil.which('ffmpeg'):
        pytest.skip('ffmpeg not installed here')
    monkeypatch.setenv('CCC_IMAGE_DEPLOYMENT', 'ccc-image')
    monkeypatch.setenv('CCC_IMAGE_ENDPOINT', 'https://ccc-x.openai.azure.com')
    monkeypatch.setenv('CCC_TTS_DEPLOYMENT', 'ccc-tts')
    monkeypatch.setattr(S, 'ffmpeg_bin', lambda: shutil.which('ffmpeg'))
    import ai_assist
    monkeypatch.setattr(ai_assist, '_auth_headers', lambda: {'api-key': 'k'})
    monkeypatch.setattr(ai_assist, 'chat', lambda m, mt, dep=None: (json.dumps({'scenes': ['a', 'b', 'c', 'd', 'e']}) if 'scenes' in m[0]['content'] else 'Hello friends, welcome to Mannu Ki Duniya.', 'gpt'))
    jpg, mp3 = home / 'src.jpg', home / 'v.mp3'
    subprocess.run(['ffmpeg', '-y', '-loglevel', 'error', '-f', 'lavfi', '-i', 'color=c=red:s=1024x1536', '-frames:v', '1', str(jpg)], check=True)
    subprocess.run(['ffmpeg', '-y', '-loglevel', 'error', '-f', 'lavfi', '-i', 'sine=frequency=440:duration=25', str(mp3)], check=True)
    calls = []
    def http(method, url, payload=None, headers=None, **k):
        calls.append(url)
        if url.endswith('/audio/speech'):
            assert payload['model'] == 'ccc-tts' and 'AI' not in payload['input']
            return mp3.read_bytes()
        return {'data': [{'b64_json': base64.b64encode(jpg.read_bytes()).decode()}]}
    monkeypatch.setattr(S, '_http', http)
    post = S._new_post('reel', 'generated', {'video_prompt': 'sunrise', 'caption': 'Hi'}, [], True, 'generating')
    S._put_posts([post])
    out, _ = S.azure_video(post['id'])
    r = subprocess.run(['ffmpeg', '-i', str(out)], capture_output=True, text=True)
    assert 'Audio: aac' in r.stderr                         # the video has sound
    assert S.media_seconds(out) >= 25                      # and lasts as long as the voice-over (25 s > 20 s setting)
    assert sum(1 for u in calls if u.endswith('/images/generations')) == 5   # ceil(26 / 6)
    assert S.caption_text({'caption': 'Hi', 'hashtags': ['x'], 'ai_generated': True}) == 'Hi\n\n#x'
    assert S.caption_text({'caption': 'One flag, endless pride! 🇦🇪✨\nHappy day 🤖', 'hashtags': []}) == 'One flag, endless pride! 🇦🇪\nHappy day'


def test_free_zoom_video_from_photo(home, monkeypatch):
    import shutil, subprocess
    if not shutil.which('ffmpeg'):
        pytest.skip('ffmpeg not installed here')
    jpg = home / 'p.jpg'
    subprocess.run(['ffmpeg', '-y', '-loglevel', 'error', '-f', 'lavfi', '-i', 'color=c=blue:s=640x480', '-frames:v', '1', str(jpg)], check=True)
    fake_chat(monkeypatch)
    p = S.add_media('u', {'data': data_url(jpg.read_bytes(), 'image/jpeg'), 'instruction': 'x'})
    S._animate_job(p['id'], S.root() / 'media' / p['media'][0], False)
    q = S._find(S.posts(), p['id'])
    assert q['kind'] == 'reel' and q['media'][0].endswith('_v.mp4') and (S.root() / 'media' / q['media'][0]).stat().st_size > 1000 and q['status'] == 'draft'


def test_png_upload_is_converted_to_jpeg(home, monkeypatch):
    import shutil, subprocess
    if not shutil.which('ffmpeg'):
        pytest.skip('ffmpeg not installed here')
    png = home / 'a.png'
    subprocess.run(['ffmpeg', '-y', '-loglevel', 'error', '-f', 'lavfi', '-i', 'color=c=green:s=320x240', '-frames:v', '1', str(png)], check=True)
    monkeypatch.setattr(S, 'to_jpeg', REAL_TO_JPEG)
    fake_chat(monkeypatch)
    p = S.add_media('u', {'data': data_url(png.read_bytes()), 'instruction': 'x'})
    assert p['media'][0].endswith('.jpg') and (S.root() / 'media' / p['media'][0]).read_bytes()[:3] == b'\xff\xd8\xff'
