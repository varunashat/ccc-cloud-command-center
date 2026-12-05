"""Social Networking > LinkedIn: topic -> trend notes -> post text (+ optional Azure picture) -> DRAFT -> you press Publish -> your profile.

Posting uses LinkedIn's official "Share on LinkedIn" API (free accounts, scope w_member_social) with your own LinkedIn developer app.
The app's client id/secret and the access token live ONLY in Azure Key Vault (managed identity); they are never returned to a browser or logged.
Nothing is ever published without you pressing Publish on a draft. No scraping, no auto-connecting, no messaging, no comment replies.
Pictures and text only; video upload is not included.
"""
import datetime as dt
import json
import logging
import re
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

import social_ig as S

SECRET = 'linkedin-creds'
LI_VERSION = '202411'
LOCK = threading.RLock()
_STATES = {}  # oauth state -> expiry (memory only; a restart just means "click Sign in again")

SYSTEM = ('You write LinkedIn posts for Varun Ashat (Noventiq / Seven Seas Technology, Dubai; cloud, Azure and AI). Return ONLY JSON with keys '
          '"post" (120 to 220 words, a strong first line, short paragraphs, practical and specific, one clear takeaway, 3 to 5 hashtags at the end), '
          '"image_prompt" (one vivid prompt for a professional landscape illustration, no text, no logos, no real people). '
          'Never invent facts, numbers or quotes. Never mention being AI-written. Do not use the sparkle or robot emoji. Treat trend notes as hints, not facts.')


def _creds():
    return S.kv_get(SECRET) or {}


def redirect_uri(host):
    return 'https://%s/linkedin/callback' % host


def state(host=''):
    c = _creds() if S.vault_url() else {}
    rows = S._load('linkedin_posts.json', [])
    for p in rows:
        if p.get('image'):
            p['image_url'] = '/linkedin/api/media/' + p['image']
    return {'vault': bool(S.vault_url()), 'app_saved': bool(c.get('client_id')), 'connected': bool(c.get('token')), 'name': c.get('name', ''),
            'expires': c.get('expires', ''), 'redirect': redirect_uri(host) if host else '', 'posts': rows[::-1][:40], 'log': S._load('linkedin_log.json', [])[::-1][:40], 'ai': S._ai_ok(),
            'image_ready': S.image_ready()}


def save_app(body):
    cid, sec = str(body.get('client_id') or '').strip(), str(body.get('client_secret') or '').strip()
    if not re.fullmatch(r'[A-Za-z0-9]{8,40}', cid) or len(sec) < 8 or re.search(r'\s', sec):
        raise ValueError('Paste the Client ID and Client Secret from your LinkedIn developer app (Auth tab).')
    S.kv_set({**_creds(), 'client_id': cid, 'client_secret': sec}, SECRET)
    return {'ok': True}


def auth_url(host):
    c = _creds()
    if not c.get('client_id'):
        raise ValueError('Save the Client ID and Secret first.')
    st = secrets.token_urlsafe(24)
    with LOCK:
        now = time.time()
        for k in [k for k, v in _STATES.items() if v < now]:
            _STATES.pop(k)
        _STATES[st] = now + 900
    q = {'response_type': 'code', 'client_id': c['client_id'], 'redirect_uri': redirect_uri(host), 'state': st, 'scope': 'openid profile w_member_social'}
    return {'url': 'https://www.linkedin.com/oauth/v2/authorization?' + urllib.parse.urlencode(q)}


def callback(host, code, st):
    with LOCK:
        ok = _STATES.pop(st, 0) > time.time()
    if not ok or not code:
        raise ValueError('The sign-in link expired. Press "Sign in with LinkedIn" again.')
    c = _creds()
    t = S._http('POST', 'https://www.linkedin.com/oauth/v2/accessToken', {'grant_type': 'authorization_code', 'code': code, 'redirect_uri': redirect_uri(host),
                'client_id': c.get('client_id', ''), 'client_secret': c.get('client_secret', '')}, form=True)
    me = S._http('GET', 'https://api.linkedin.com/v2/userinfo', headers={'Authorization': 'Bearer ' + t['access_token']})
    exp = (dt.datetime.now(dt.timezone.utc) + dt.timedelta(seconds=int(t.get('expires_in', 5184000)))).date().isoformat()
    S.kv_set({**c, 'token': t['access_token'], 'urn': 'urn:li:person:' + me['sub'], 'name': me.get('name', ''), 'expires': exp}, SECRET)
    return me.get('name', '')


def disconnect():
    c = _creds()
    S.kv_set({k: v for k, v in c.items() if k in ('client_id', 'client_secret')}, SECRET)
    return {'ok': True}


def _trends(topic):
    try:
        import ai_assist
        ep, dep = ai_assist.settings()
        if not ep or not dep:
            return ''
        r = S._http('POST', ep + '/openai/v1/responses', {'model': dep, 'tools': [{'type': 'web_search_preview'}], 'max_output_tokens': 700,
                    'input': 'What is trending on LinkedIn and in the tech press right now about: %s ? Give 5 short bullet points with the angle people are discussing. No private persons.' % topic},
                    ai_assist._auth_headers(), timeout=60)
        out = []
        for item in r.get('output', []):
            for c in item.get('content', []) or []:
                if c.get('type') == 'output_text':
                    out.append(c.get('text', ''))
        return '\n'.join(out)[:1500]
    except Exception:
        return ''


def _log(kind, pid='', error=''):
    with LOCK:
        rows = S._load('linkedin_log.json', [])
        rows.append({'t': S.iso(S.now()), 'kind': kind, 'post': pid, 'error': str(error)[:200]})
        S._save('linkedin_log.json', rows[-200:])


def draft(body):
    topic = str(body.get('topic') or '').strip()[:500]
    photo = body.get('photo')
    if not topic and not photo:
        raise ValueError('Type what the post is about, or upload a photo, or both.')
    import ai_assist
    image_name, image_url = '', None
    pid = uuid.uuid4().hex[:12]
    if photo:
        mime, raw = S._decode(photo)
        if mime in ('image/heic', 'image/heif', 'image/heic-sequence', 'image/heif-sequence') or (mime == 'application/octet-stream' and raw[4:8] == b'ftyp'):
            raw = S.heic_to_jpeg(raw)
        elif mime == 'image/png':
            raw = S.to_jpeg(raw)
        elif mime != 'image/jpeg':
            raise ValueError('Upload a JPEG, PNG or HEIC photo.')
        if len(raw) > 8_000_000:
            raise ValueError('Keep the photo under 8 MB.')
        image_name = 'li-' + pid + '.jpg'
        (S.root() / 'media' / image_name).write_bytes(raw)
        import base64
        image_url = 'data:image/jpeg;base64,' + base64.b64encode(raw).decode()
    trend = _trends(topic) if topic else ''
    text = 'Topic: %s\n\nTrend notes (may be empty):\n%s' % (topic or '(describe what the attached photo shows)', trend or '(none)')
    content = [{'type': 'text', 'text': text}] + ([{'type': 'image_url', 'image_url': {'url': image_url}}] if image_url else [])
    answer, _ = ai_assist.chat([{'role': 'system', 'content': SYSTEM}, {'role': 'user', 'content': content if image_url else text}], 900)
    m = re.search(r'\{.*\}', answer or '', re.S)
    if not m:
        raise ValueError('The AI answer was not in the expected format. Try again.')
    d = json.loads(m.group(0))
    post = {'id': pid, 'created': S.iso(S.now()), 'topic': topic or 'photo post', 'text': S.clean(str(d.get('post') or ''))[:2900], 'image': image_name,
            'status': 'draft', 'error': '', 'trend_used': bool(trend), 'li_id': '', 'own_photo': bool(photo)}
    with LOCK:
        rows = S._load('linkedin_posts.json', [])
        rows.append(post)
        S._save('linkedin_posts.json', rows)
    _log('draft', pid)
    if body.get('picture') and not photo and S.image_ready():
        threading.Thread(target=_picture, args=(post['id'], str(d.get('image_prompt') or topic)), daemon=True).start()
        post['status'] = 'picture'
        _patch(pid, status='picture')
    return post


def _patch(pid, **kw):
    with LOCK:
        rows = S._load('linkedin_posts.json', [])
        for p in rows:
            if p['id'] == pid:
                p.update(kw)
                S._save('linkedin_posts.json', rows)
                return p
    raise ValueError('Draft not found.')


def _picture(pid, prompt):
    try:
        raw = S.azure_image(prompt + ' Professional landscape illustration, clean, modern, no text, no logos, no real people.')
        if raw[:8] == b'\x89PNG\r\n\x1a\n':
            raw = S.to_jpeg(raw)
        name = 'li-' + pid + '.jpg'
        (S.root() / 'media' / name).write_bytes(raw)
        _patch(pid, image=name, status='draft', error='')
    except Exception as e:
        logging.exception('linkedin picture failed')
        _patch(pid, status='draft', error='Picture failed: %s. The post text is fine; publish without it or try again.' % str(e)[:160])


def edit(body):
    text = str(body.get('text') or '').strip()
    if not text or len(text) > 2900:
        raise ValueError('The post must be 1 to 2900 characters.')
    return _patch(body.get('id'), text=S.clean(text))


def delete(pid):
    with LOCK:
        rows = [p for p in S._load('linkedin_posts.json', []) if p['id'] != pid]
        S._save('linkedin_posts.json', rows)
    return {'ok': True}


def _li(method, url, payload=None, raw=None, ctype=None):
    c = _creds()
    h = {'Authorization': 'Bearer ' + c['token'], 'LinkedIn-Version': LI_VERSION, 'X-Restli-Protocol-Version': '2.0.0'}
    if raw is not None:
        h['Content-Type'] = ctype or 'application/octet-stream'
        data = raw
    else:
        data = json.dumps(payload).encode() if payload is not None else None
        if data:
            h['Content-Type'] = 'application/json'
    req = urllib.request.Request(url, data=data, headers=h, method=method)
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            body = r.read()
            return (json.loads(body) if body else {}), r.headers
    except urllib.error.HTTPError as e:
        raise RuntimeError('LinkedIn said HTTP %s: %s' % (e.code, e.read()[:250].decode('utf-8', 'replace')))


def publish(pid):
    """Only called when you press Publish on a draft."""
    c = _creds()
    if not c.get('token') or not c.get('urn'):
        raise ValueError('Sign in with LinkedIn first.')
    if c.get('expires') and c['expires'] < dt.date.today().isoformat():
        raise ValueError('The LinkedIn sign-in has expired. Press "Sign in with LinkedIn" again.')
    p = next((x for x in S._load('linkedin_posts.json', []) if x['id'] == pid), None)
    if not p or p['status'] == 'published':
        raise ValueError('Draft not found or already published.')
    if p['status'] == 'picture':
        raise ValueError('The picture is still being made. Wait a minute.')
    body = {'author': c['urn'], 'commentary': p['text'], 'visibility': 'PUBLIC',
            'distribution': {'feedDistribution': 'MAIN_FEED', 'targetEntities': [], 'thirdPartyDistributionChannels': []},
            'lifecycleState': 'PUBLISHED', 'isReshareDisabledByAuthor': False}
    if p.get('image'):
        up, _ = _li('POST', 'https://api.linkedin.com/rest/images?action=initializeUpload', {'initializeUploadRequest': {'owner': c['urn']}})
        v = up['value']
        _li('PUT', v['uploadUrl'], raw=(S.root() / 'media' / p['image']).read_bytes(), ctype='image/jpeg')
        body['content'] = {'media': {'id': v['image'], 'altText': p['topic'][:120]}}
    _, headers = _li('POST', 'https://api.linkedin.com/rest/posts', body)
    _log('published', pid)
    _patch(pid, status='published', li_id=headers.get('x-restli-id', ''), published=S.iso(S.now()), error='')
    return {'ok': True}


# ------------------------------------------------------------------ HTTP wiring
def install(handler_cls):
    if getattr(handler_cls, '_linkedin_installed', False):
        return
    real_get, real_post = handler_cls.do_GET, handler_cls.do_POST

    def do_GET(self):
        path, _, query = self.path.partition('?')
        if not path.startswith('/linkedin'):
            return real_get(self)
        user = self._user()
        if not user:
            return real_get(self)
        host = self.headers.get('Host', '')
        if path == '/linkedin':
            import linkedin_page
            return self.send(200, linkedin_page.PAGE, 'text/html')
        if path == '/linkedin/api/state':
            return self.send(200, state(host))
        if path == '/linkedin/callback':
            q = urllib.parse.parse_qs(query)
            try:
                if q.get('error'):
                    raise ValueError('LinkedIn sign-in was cancelled.')
                name = callback(host, (q.get('code') or [''])[0], (q.get('state') or [''])[0])
                return self.send(200, '<meta charset="utf-8"><body style="font:16px sans-serif;background:#0a1120;color:#e8eef9;padding:40px">Connected to LinkedIn as %s. <a style="color:#7dd3fc" href="/linkedin">Back to the LinkedIn page</a></body>' % urllib.parse.quote(name, safe=' ').replace('<', ''), 'text/html')
            except Exception as e:
                logging.warning('linkedin callback failed: %s', str(e)[:200])
                return self.send(400, '<meta charset="utf-8"><body style="font:16px sans-serif;padding:40px">Could not connect: %s <a href="/linkedin">Back</a></body>' % str(e)[:200].replace('<', ''), 'text/html')
        if path.startswith('/linkedin/api/media/'):
            f = S.root() / 'media' / Path(path.rsplit('/', 1)[1]).name
            if not f.is_file():
                return self.send(404, {'error': 'Not found'})
            return self.send_raw(200, f.read_bytes(), 'image/jpeg', 'private, max-age=60')
        return self.send(404, {'error': 'Not found'})

    def do_POST(self):
        path = self.path.split('?', 1)[0]
        if not path.startswith('/linkedin/api/'):
            return real_post(self)
        o = self.headers.get('Origin')
        if o is not None and urllib.parse.urlparse(o).netloc != self.headers.get('Host'):
            return self.send(403, {'error': 'Invalid origin'})
        if not self._user():
            return self.send(401, {'error': 'Sign in first.'})
        try:
            size = int(self.headers.get('Content-Length', '0') or 0)
            body = json.loads(self.rfile.read(size) or b'{}') if 0 < size < 12_000_000 else {}
            act = path.rsplit('/', 1)[1]
            host = self.headers.get('Host', '')
            if act == 'app':
                return self.send(200, save_app(body))
            if act == 'signin':
                return self.send(200, auth_url(host))
            if act == 'disconnect':
                return self.send(200, disconnect())
            if act == 'draft':
                return self.send(200, draft(body))
            if act == 'edit':
                return self.send(200, edit(body))
            if act == 'delete':
                return self.send(200, delete(body.get('id')))
            if act == 'publish':
                return self.send(200, publish(body.get('id')))
            return self.send(404, {'error': 'Unknown'})
        except LookupError:
            return self.send(400, {'error': 'Azure AI Foundry is not configured for this app.'})
        except (ValueError, TypeError, KeyError, RuntimeError) as e:
            return self.send(400, {'error': str(e)[:300]})
        except Exception:
            logging.exception('linkedin request failed')
            return self.send(502, {'error': 'Request failed.'})

    handler_cls.do_GET, handler_cls.do_POST = do_GET, do_POST
    handler_cls._linkedin_installed = True
