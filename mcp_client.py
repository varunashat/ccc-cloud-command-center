"""MCP client: lets the Environment & Deployment agent use any MCP server the operator connects (remote, Streamable HTTP).

Servers are saved per owner on the share. Their access token / header values are sealed (Fernet, key derived from the app secret) and
never returned to a browser. Only public https servers are allowed (no local or private addresses). Each step the agent sees the
tools of the connected servers; a tool that is not marked read-only is held for the operator's approval before it runs.
"""
import base64
import hashlib
import ipaddress
import json
import logging
import os
import re
import socket
import threading
import urllib.error
import urllib.parse
import urllib.request
import uuid

import hub_jobs as hub
from supervisor import read, save

LOCK = threading.Lock()
PROTOCOL = '2025-06-18'
MAX_SERVERS = 20
TIMEOUT = 60
_SESSIONS = {}


def _fernet():
    from cryptography.fernet import Fernet
    seed = os.environ.get('CCC_SECRET') or os.environ.get('CCC_M365_KEY') or ''
    if not seed:
        raise ValueError('The app has no secret configured, so tokens cannot be stored.')
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(('ccc-mcp|' + seed).encode()).digest()))


def seal(text):
    return _fernet().encrypt(text.encode()).decode()


def unseal(text):
    return _fernet().decrypt(text.encode()).decode()


def check_url(url):
    p = urllib.parse.urlparse(str(url or '').strip())
    host = (p.hostname or '').lower()
    if p.scheme != 'https' or not host or p.username or p.password or p.fragment:
        raise ValueError('Use the https address of the MCP server, without a user name or password in it.')
    if host == 'localhost' or host.endswith(('.local', '.internal', '.localhost')):
        raise ValueError('Local and private addresses are not allowed.')
    try:
        infos = socket.getaddrinfo(host, p.port or 443, proto=socket.IPPROTO_TCP)
    except OSError:
        raise ValueError('That address does not resolve.')
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
            raise ValueError('Local and private addresses are not allowed.')
    return p.geturl()


def _path(owner):
    return hub.folder(owner) / 'mcp-servers.json'


def _load(owner):
    p = _path(owner)
    return read(p) if p.exists() else {'servers': []}


def _name(text):
    return re.sub(r'[^a-z0-9_-]+', '-', str(text or '').lower()).strip('-')[:30]


def list_servers(owner):
    return [{'id': s['id'], 'name': s['name'], 'url': s['url'], 'has_token': bool(s.get('auth')), 'tools': s.get('tools_count', 0), 'checked': s.get('checked', ''), 'error': s.get('error', '')}
            for s in _load(owner)['servers']]


# ------------------------------------------------------------------ JSON-RPC over Streamable HTTP (replaced in tests)
def _post(url, headers, payload, timeout=TIMEOUT):
    req = urllib.request.Request(url, data=json.dumps(payload).encode(), method='POST',
                                 headers={'Content-Type': 'application/json', 'Accept': 'application/json, text/event-stream', **headers})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read(5_000_000).decode('utf-8', 'replace')
            ctype = r.headers.get('Content-Type', '')
            return body, ctype, r.headers.get('Mcp-Session-Id', '')
    except urllib.error.HTTPError as e:
        raise RuntimeError('HTTP %s from the MCP server: %s' % (e.code, e.read()[:200].decode('utf-8', 'replace')))
    except (urllib.error.URLError, OSError) as e:
        raise RuntimeError('Cannot reach the MCP server: %s' % str(e)[:150])


def _parse(body, ctype, want_id):
    if 'text/event-stream' in ctype:
        msgs = []
        for block in body.split('\n\n'):
            data = '\n'.join(l[5:].strip() for l in block.splitlines() if l.startswith('data:'))
            if data:
                try:
                    msgs.append(json.loads(data))
                except ValueError:
                    pass
    else:
        try:
            j = json.loads(body) if body.strip() else {}
        except ValueError:
            raise RuntimeError('The MCP server did not answer in JSON.')
        msgs = j if isinstance(j, list) else [j]
    for m in msgs:
        if isinstance(m, dict) and m.get('id') == want_id:
            if m.get('error'):
                raise RuntimeError('MCP error: %s' % str(m['error'].get('message', m['error']))[:300])
            return m.get('result') or {}
    raise RuntimeError('The MCP server sent no answer.')


def _headers(server):
    h = {}
    if server.get('auth'):
        try:
            h.update(json.loads(unseal(server['auth'])))
        except Exception:
            raise RuntimeError('The saved token cannot be read. Save the server again.')
    return h


def rpc(server, method, params=None, notify=False):
    url = server['url']
    sid = _SESSIONS.get(server['id'])
    headers = _headers(server)
    if sid:
        if sid != 'none':
            headers['Mcp-Session-Id'] = sid
        headers['MCP-Protocol-Version'] = PROTOCOL
    if not sid and method != 'initialize':
        rpc(server, 'initialize', {'protocolVersion': PROTOCOL, 'capabilities': {}, 'clientInfo': {'name': 'cloud-command-center', 'version': '1.0'}})
        return rpc(server, method, params, notify)
    rid = None if notify else uuid.uuid4().hex[:8]
    payload = {'jsonrpc': '2.0', 'method': method}
    if rid:
        payload['id'] = rid
    if params is not None:
        payload['params'] = params
    body, ctype, new_sid = _post(url, headers, payload)
    if method == 'initialize':
        if new_sid:
            _SESSIONS[server['id']] = new_sid
        else:
            _SESSIONS[server['id']] = 'none'
        res = _parse(body, ctype, rid)
        h2 = dict(headers)
        if new_sid:
            h2['Mcp-Session-Id'] = new_sid
        h2['MCP-Protocol-Version'] = PROTOCOL
        try:
            _post(url, h2, {'jsonrpc': '2.0', 'method': 'notifications/initialized'})
        except RuntimeError:
            pass
        return res
    if notify:
        return {}
    return _parse(body, ctype, rid)


def _tools(server):
    out, cursor = [], None
    for _ in range(5):
        res = rpc(server, 'tools/list', {'cursor': cursor} if cursor else {})
        out += res.get('tools') or []
        cursor = res.get('nextCursor')
        if not cursor:
            break
    return out


# ------------------------------------------------------------------ management
def add_server(owner, name, url, token='', header=''):
    name = _name(name)
    if not name:
        raise ValueError('Give the server a short name.')
    url = check_url(url)
    auth = ''
    if token or header:
        hdr = {}
        if header and ':' in header:
            k, v = header.split(':', 1)
            if re.fullmatch(r'[A-Za-z0-9-]{1,40}', k.strip()):
                hdr[k.strip()] = v.strip()[:2000]
        if token:
            hdr['Authorization'] = 'Bearer ' + token.strip()[:4000]
        auth = seal(json.dumps(hdr))
    with LOCK:
        data = _load(owner)
        if len(data['servers']) >= MAX_SERVERS and not any(s['name'] == name for s in data['servers']):
            raise ValueError('At most %d servers.' % MAX_SERVERS)
        data['servers'] = [s for s in data['servers'] if s['name'] != name]
        data['servers'].append({'id': uuid.uuid4().hex[:10], 'name': name, 'url': url, 'auth': auth})
        p = _path(owner)
        p.parent.mkdir(parents=True, exist_ok=True)
        save(p, data)
    return test(owner, name)


def remove_server(owner, name):
    with LOCK:
        data = _load(owner)
        data['servers'] = [s for s in data['servers'] if s['name'] != _name(name)]
        save(_path(owner), data)
    return {'removed': _name(name)}


def _get(owner, name):
    for s in _load(owner)['servers']:
        if s['name'] == _name(name):
            return s
    raise ValueError('Unknown MCP server "%s".' % name)


def test(owner, name):
    from datetime import datetime, timezone
    s = _get(owner, name)
    _SESSIONS.pop(s['id'], None)
    try:
        s_check = check_url(s['url'])
        tools = _tools({**s, 'url': s_check})
        err = ''
    except Exception as e:
        tools, err = [], str(e)[:250]
    with LOCK:
        data = _load(owner)
        for x in data['servers']:
            if x['id'] == s['id']:
                x.update(tools_count=len(tools), error=err, checked=datetime.now(timezone.utc).isoformat(timespec='seconds'),
                         tools=[{'name': t.get('name'), 'description': str(t.get('description', ''))[:300], 'schema': t.get('inputSchema'), 'readonly': bool((t.get('annotations') or {}).get('readOnlyHint'))} for t in tools[:80]])
        save(_path(owner), data)
    return {'name': s['name'], 'ok': not err, 'tools': len(tools), 'error': err, 'tool_names': [t.get('name') for t in tools[:80]]}


def catalog(owner, limit=6000):
    """Text for the model prompt listing every connected tool."""
    lines = []
    for s in _load(owner)['servers']:
        for t in (s.get('tools') or [])[:60]:
            props = ', '.join('%s%s' % (k, '*' if k in ((t.get('schema') or {}).get('required') or []) else '') for k in list(((t.get('schema') or {}).get('properties') or {}))[:10])
            lines.append('%s.%s(%s)%s - %s' % (s['name'], t['name'], props, '' if t.get('readonly') else ' [changes data: needs approval]', (t.get('description') or '')[:140]))
    text = '\n'.join(lines)
    return text[:limit] if text else 'none'


def tool_info(owner, server, tool):
    s = _get(owner, server)
    for t in s.get('tools') or []:
        if t['name'] == tool:
            return s, t
    raise ValueError('Unknown tool %s.%s' % (server, tool))


def call(owner, server, tool, args):
    s, t = tool_info(owner, server, tool)
    s = {**s, 'url': check_url(s['url'])}
    res = rpc(s, 'tools/call', {'name': tool, 'arguments': args if isinstance(args, dict) else {}})
    parts = []
    for c in res.get('content') or []:
        if c.get('type') == 'text':
            parts.append(str(c.get('text', '')))
        else:
            parts.append('[%s content not shown]' % c.get('type', 'binary'))
    if res.get('structuredContent') and not parts:
        parts.append(json.dumps(res['structuredContent'])[:3000])
    text = '\n'.join(parts)[:4000]
    return ('ERROR: ' if res.get('isError') else '') + text


def dispatch(owner, body):
    action = body.get('action')
    if action == 'list':
        return {'servers': list_servers(owner)}
    if action == 'add':
        return add_server(owner, body.get('name'), body.get('url'), str(body.get('token') or ''), str(body.get('header') or ''))
    if action == 'test':
        return test(owner, body.get('name'))
    if action == 'remove':
        return remove_server(owner, body.get('name'))
    raise ValueError('Unknown MCP action.')
