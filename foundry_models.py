"""List and deploy models on the operator's Azure AI Foundry resource through Azure Resource Manager, so the Studio never has to drive the Foundry portal
(whose sign-in a cloud browser cannot complete). Uses the signed-in user's own Azure token, so it can only do what that person is allowed to do.
Only the one Foundry account's models and deployments paths on management.azure.com are ever called; deploying needs an explicit confirm."""
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
from urllib.error import HTTPError

API = '2024-10-01'
ARM = 'https://management.azure.com'
NAME_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]{1,63}$')
# Used only when the container app has no CCC_FOUNDRY_SUBSCRIPTION / CCC_FOUNDRY_RESOURCE_GROUP settings and the account cannot be looked up.
DEFAULTS = {'subscription': '03a0c620-9c56-4e80-abb4-e91c65b17286', 'resource_group': 'rg-arc-security-copilot-poc'}


def _env(n):
    return (os.environ.get(n) or '').strip()


def account_name():
    for v in (_env('CCC_FOUNDRY_PROJECT_ENDPOINT'), _env('CCC_FOUNDRY_ENDPOINT'), _env('AZURE_OPENAI_ENDPOINT')):
        host = urllib.parse.urlparse(v).hostname or ''
        if host:
            return host.split('.')[0]
    try:
        import ai_assist
        host = urllib.parse.urlparse(ai_assist.settings()[0]).hostname or ''
        return host.split('.')[0]
    except Exception:
        return ''


def _base():
    acct = account_name()
    if not acct:
        raise LookupError('Foundry is not configured on this app (no endpoint).')
    sub = _env('CCC_FOUNDRY_SUBSCRIPTION') or DEFAULTS['subscription']
    rg = _env('CCC_FOUNDRY_RESOURCE_GROUP') or DEFAULTS['resource_group']
    return f'{ARM}/subscriptions/{sub}/resourceGroups/{rg}/providers/Microsoft.CognitiveServices/accounts/{acct}', acct


def _token(user):
    srv = sys.modules.get('__main__')
    f = getattr(srv, 'user_token', None) or getattr(sys.modules.get('server_app'), 'user_token', None)
    if not f:
        raise LookupError('This build has no Azure sign-in.')
    return f(user, _env('CCC_FOUNDRY_TENANT') or None)


def _arm(user, method, url, body=None, token=None, opener=urllib.request.urlopen):
    base, _ = _base()
    if not url.startswith(base + '/') or method not in ('GET', 'PUT'):
        raise ValueError('Refusing a call outside the Foundry account.')
    req = urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None, method=method,
                                 headers={'Authorization': 'Bearer ' + (token or _token(user)), 'Content-Type': 'application/json'})
    try:
        with opener(req, timeout=60) as r:
            return json.load(r)
    except HTTPError as e:
        try:
            msg = json.load(e).get('error', {}).get('message', '')
        except Exception:
            msg = ''
        if e.code in (401, 403):
            raise ValueError('Azure refused this: your account needs the Cognitive Services Contributor (or Owner) role on the Foundry resource. ' + msg[:200])
        raise ValueError(f'Azure returned {e.code}. {msg[:300]}')


def _paged(user, url, **kw):
    out, n = [], 0
    while url and n < 10:
        d = _arm(user, 'GET', url, **kw)
        out += d.get('value') or []
        url = d.get('nextLink')
        n += 1
    return out


def catalog(user, query='', **kw):
    """Models this Foundry resource can deploy (including partner models such as xAI Grok), filtered by a search word."""
    base, acct = _base()
    rows = _paged(user, f'{base}/models?api-version={API}', **kw)
    q = str(query or '').strip().lower()
    out = []
    for r in rows:
        m = r.get('model') or {}
        txt = f"{m.get('format', '')} {m.get('name', '')} {r.get('kind', '')}".lower()
        if q and q not in txt:
            continue
        skus = [{'name': s.get('name'), 'default': (s.get('capacity') or {}).get('default'), 'min': (s.get('capacity') or {}).get('minimum'), 'max': (s.get('capacity') or {}).get('maximum')} for s in m.get('skus') or []]
        out.append({'format': m.get('format'), 'name': m.get('name'), 'version': m.get('version'), 'skus': skus, 'lifecycle': m.get('lifecycleStatus'), 'default': bool(m.get('isDefaultVersion')),
                    'capabilities': sorted((m.get('capabilities') or {}).keys())[:6]})
    out.sort(key=lambda x: (x['name'] or '', not x['default']))
    return {'account': acct, 'query': q, 'models': out[:80], 'total': len(out)}


def deployments(user, **kw):
    base, acct = _base()
    rows = _paged(user, f'{base}/deployments?api-version={API}', **kw)
    return {'account': acct, 'deployments': [{'name': r.get('name'), 'model': (r.get('properties') or {}).get('model', {}).get('name'), 'version': (r.get('properties') or {}).get('model', {}).get('version'),
                                              'format': (r.get('properties') or {}).get('model', {}).get('format'), 'sku': (r.get('sku') or {}).get('name'), 'capacity': (r.get('sku') or {}).get('capacity'),
                                              'state': (r.get('properties') or {}).get('provisioningState')} for r in rows]}


def deploy(user, body, wait=60, sleep=time.sleep, **kw):
    """Create one deployment. body: name, model, format, version, sku, capacity, confirm (must be true)."""
    if body.get('confirm') is not True:
        raise ValueError('Confirm the deployment first. Deploying a model can incur cost.')
    name, model, fmt, ver, sku = (str(body.get(k) or '').strip() for k in ('name', 'model', 'format', 'version', 'sku'))
    if not NAME_RE.match(name):
        raise ValueError('Deployment name: 2 to 64 letters, digits, dot, dash or underscore.')
    try:
        cap = int(body.get('capacity') or 0)
    except (TypeError, ValueError):
        raise ValueError('Capacity must be a number.')
    found = next((m for m in catalog(user, model, **kw)['models'] if m['name'] == model and m['format'] == fmt and m['version'] == ver), None)
    if not found:
        raise ValueError('That model and version is not available on this Foundry resource.')
    s = next((x for x in found['skus'] if x['name'] == sku), None)
    if not s:
        raise ValueError('Choose one of the offered deployment types: ' + ', '.join(x['name'] for x in found['skus']))
    cap = cap or s.get('default') or 1
    if (s.get('max') and cap > s['max']) or (s.get('min') and cap < s['min']):
        raise ValueError(f"Capacity must be between {s.get('min') or 1} and {s.get('max')}.")
    base, acct = _base()
    url = f'{base}/deployments/{urllib.parse.quote(name)}?api-version={API}'
    r = _arm(user, 'PUT', url, {'sku': {'name': sku, 'capacity': cap}, 'properties': {'model': {'format': fmt, 'name': model, 'version': ver}}}, **kw)
    state = (r.get('properties') or {}).get('provisioningState') or 'Accepted'
    t0 = time.time()
    while state in ('Creating', 'Accepted', 'Updating', 'Running') and time.time() - t0 < wait:
        sleep(4)
        state = (_arm(user, 'GET', url, **kw).get('properties') or {}).get('provisioningState') or state
    return {'name': name, 'state': state, 'model': model, 'version': ver, 'sku': sku, 'capacity': cap, 'account': acct,
            'next': 'Deployed. Use the deployment name in your app settings or agents.' if state == 'Succeeded' else 'Still provisioning; check the deployments list in a minute.' if state not in ('Failed', 'Canceled') else 'The deployment failed. Check quota and region availability.'}


MODEL_INTENT = re.compile(r'\b(deploy(ment)?s?|model catalog|catalogue)\b', re.I)
MODEL_NAME = re.compile(r'\b(grok|gpt|o\d|claude|llama|mistral|phi|deepseek|cohere|whisper|embedding|dall-?e|sora)[\w.-]*', re.I)


def intent(task):
    """If a Studio browser task is really 'deploy this model in Foundry', return the model word to search for, else None."""
    t = str(task or '')
    if MODEL_INTENT.search(t) and re.search(r'foundry|model', t, re.I):
        m = MODEL_NAME.search(t)
        return (m.group(1).lower() if m else '') or ' '
    return None
