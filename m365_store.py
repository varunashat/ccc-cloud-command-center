"""Per-customer storage for the Microsoft 365 assessment: isolation, append-only audit trail, sealed secrets, hashed single-use invitations.
Secrets (customer refresh tokens, application secrets) are stored only when CCC_M365_KEY is set (Fernet); without it they are refused. Nothing secret is logged or returned to a browser."""
import base64
import datetime as dt
import hashlib
import json
import os
import re
import secrets
import shutil
import threading
from pathlib import Path

LOCK = threading.RLock()
CID = re.compile(r'[a-f0-9]{12}')
RID = re.compile(r'[a-f0-9]{10}')


def root():
    if os.environ.get('CCC_M365_DIR'):
        p = Path(os.environ['CCC_M365_DIR'])
        p.mkdir(parents=True, exist_ok=True)
        return p
    try:
        import app
        base = Path(app.ROOT)
    except Exception:
        base = Path(os.environ.get('CCC_STATE', '/tmp/ccc'))
    p = base / 'm365'
    p.mkdir(parents=True, exist_ok=True)
    return p


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')


def _load(p, default):
    try:
        return json.loads(Path(p).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return default


def _save(p, obj):
    p = Path(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(str(p) + '.tmp')
    tmp.write_text(json.dumps(obj, default=str), encoding='utf-8')
    tmp.replace(p)


def cdir(cid):
    if not CID.fullmatch(str(cid)):
        raise ValueError('Unknown customer.')
    return root() / cid


# ---- sealing ---------------------------------------------------------------
def sealing_ready():
    k = os.environ.get('CCC_M365_KEY', '')
    try:
        from cryptography.fernet import Fernet
        Fernet(k.encode())
        return True
    except Exception:
        return False


def seal(text):
    if not sealing_ready():
        raise PermissionError('CCC_M365_KEY is not set (a Fernet key). Secrets are not stored without it.')
    from cryptography.fernet import Fernet
    return Fernet(os.environ['CCC_M365_KEY'].encode()).encrypt(text.encode()).decode()


def unseal(blob):
    if not sealing_ready():
        raise PermissionError('CCC_M365_KEY is not set.')
    from cryptography.fernet import Fernet
    return Fernet(os.environ['CCC_M365_KEY'].encode()).decrypt(blob.encode()).decode()


# ---- audit -----------------------------------------------------------------
def audit(cid, actor, event, **detail):
    """Append-only. Details are filtered so a token or secret can never be written."""
    bad = ('token', 'secret', 'password', 'code', 'key')
    d = {k: (v if not any(b in k.lower() for b in bad) else '[redacted]') for k, v in detail.items()}
    line = json.dumps({'at': now(), 'actor': actor, 'event': event, **d}, default=str)
    with LOCK:
        p = cdir(cid) / 'audit.jsonl'
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, 'a', encoding='utf-8') as f:
            f.write(line + '\n')


def audit_log(cid, limit=300):
    p = cdir(cid) / 'audit.jsonl'
    try:
        rows = [json.loads(x) for x in p.read_text(encoding='utf-8').splitlines() if x.strip()]
    except OSError:
        rows = []
    return rows[-limit:][::-1]


# ---- customers -------------------------------------------------------------
def customers():
    out = []
    for p in sorted(root().glob('*/customer.json')):
        c = _load(p, None)
        if c:
            out.append(public(c))
    return out


def public(c):
    """Browser-safe view: never the sealed blobs."""
    return {k: v for k, v in c.items() if k not in ('sealed',)} | {'has_secret': bool(c.get('sealed'))}


def get(cid):
    c = _load(cdir(cid) / 'customer.json', None)
    if not c:
        raise ValueError('Unknown customer.')
    return c


def put(c):
    with LOCK:
        _save(cdir(c['id']) / 'customer.json', c)


def create(name, actor, scope=None, tenant_id=''):
    name = ' '.join(str(name).split())[:80]
    if not name:
        raise ValueError('Enter a customer name.')
    cid = secrets.token_hex(6)
    c = {'id': cid, 'name': name, 'created': now(), 'created_by': actor, 'option': '', 'tenant_id': (tenant_id or '').strip().lower(), 'status': 'not_connected',
         'scope': scope or {'workloads': ['entra', 'intune', 'sharepoint', 'licensing'], 'subsidiaries': 'all'}, 'consent': {}, 'sealed': '', 'evidence_deleted': None}
    put(c)
    audit(cid, actor, 'customer_created', name=name)
    return c


# ---- invitations -----------------------------------------------------------
def _inv_path():
    return root() / 'invitations.json'


def _h(t):
    return hashlib.sha256(t.encode()).hexdigest()


def invite(cid, actor, hours=72, expected_tenant=''):
    hours = max(1, min(int(hours), 24 * 14))
    tok = secrets.token_urlsafe(32)
    with LOCK:
        inv = _load(_inv_path(), {})
        inv[_h(tok)] = {'cid': cid, 'expires': (dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=hours)).isoformat(timespec='seconds'), 'used': None, 'created_by': actor,
                        'expected_tenant': (expected_tenant or '').strip().lower()}
        _save(_inv_path(), inv)
    audit(cid, actor, 'invitation_created', expires_hours=hours)
    return tok


def check_invite(tok):
    """Returns (record, reason). The invitation is a pointer to a pending connection, never an access credential."""
    r = _load(_inv_path(), {}).get(_h(str(tok)))
    if not r:
        return None, 'This invitation link is not valid.'
    if r['used']:
        return None, 'This invitation has already been used.'
    if dt.datetime.fromisoformat(r['expires']) < dt.datetime.now(dt.timezone.utc):
        return None, 'This invitation has expired. Ask your assessor for a new one.'
    return r, ''


def use_invite(tok):
    with LOCK:
        inv = _load(_inv_path(), {})
        r = inv.get(_h(str(tok)))
        if not r or r['used']:
            return False
        r['used'] = now()
        _save(_inv_path(), inv)
        return True


# ---- runs ------------------------------------------------------------------
def save_run(cid, run):
    with LOCK:
        _save(cdir(cid) / 'runs' / (run['id'] + '.json'), run)


def get_run(cid, rid):
    if not RID.fullmatch(str(rid)):
        raise ValueError('Unknown run.')
    r = _load(cdir(cid) / 'runs' / (rid + '.json'), None)
    if not r:
        raise ValueError('Unknown run.')
    return r


def runs(cid):
    out = []
    for p in sorted((cdir(cid) / 'runs').glob('*.json')):
        r = _load(p, None)
        if r:
            out.append({k: r.get(k) for k in ('id', 'started', 'finished', 'status', 'option', 'tenant_id', 'tenant_name', 'ruleset', 'summary', 'progress', 'error')})
    return sorted(out, key=lambda x: x.get('started') or '', reverse=True)


def sidecar(cid, name, default):
    return _load(cdir(cid) / (name + '.json'), default)


def save_sidecar(cid, name, obj):
    with LOCK:
        _save(cdir(cid) / (name + '.json'), obj)


def delete_evidence(cid, actor):
    """Deletes collected evidence and runs. Independent of access revocation; the audit trail and customer record stay."""
    d = cdir(cid)
    with LOCK:
        shutil.rmtree(d / 'runs', ignore_errors=True)
        for n in ('tests', 'remediation'):
            (d / (n + '.json')).unlink(missing_ok=True)
        c = get(cid)
        c['evidence_deleted'] = now()
        put(c)
    audit(cid, actor, 'evidence_deleted')


def revoke_access(cid, actor):
    """Removes stored credentials and marks consent revoked. Independent of evidence deletion. The customer must also remove the enterprise application in Entra to end consent on their side."""
    with LOCK:
        c = get(cid)
        c['sealed'] = ''
        c['status'] = 'revoked'
        c['consent'] = {**(c.get('consent') or {}), 'revoked': now()}
        put(c)
    audit(cid, actor, 'access_revoked')
