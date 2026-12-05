"""Long-term memory for the Environment & Deployment chats (and files the operator wants kept).

Every message of every chat mode is appended to a per-owner log on the Azure Files share (/state), so nothing is forgotten
between turns, hours or days. Before each model call `recall()` searches ALL of it (BM25 word scoring with a small recency bonus)
and hands the model the few most relevant snippets. Files the operator saves are stored on the share and, when a storage account
is configured (CCC_MEMORY_STORAGE_URL, or the Instagram one CCC_SOCIAL_STORAGE_URL), mirrored to a private Blob container, so
capacity is the storage account's, not the container's. Text of saved files is indexed too, so "find my sizing file" works.
Stored per owner; nothing is shared across users.
"""
import base64
import hashlib
import json
import logging
import math
import os
import re
import threading
import time
import urllib.parse
import uuid
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import hub_jobs as hub

LOCK = threading.Lock()
MAX_TEXT = 6000
MAX_FILE = 25_000_000
CHUNK = 1500
TEXT_EXT = ('.txt', '.md', '.csv', '.json', '.log', '.yaml', '.yml', '.xml', '.html', '.htm', '.py', '.ps1', '.sh', '.bicep', '.tf', '.sql')
_CACHE = {}
STOP = set('the a an and or of to in on for with is are was were be it this that as at by from i you we my your our me do does did can could should would not no yes please'.split())


def now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def _dir(owner):
    d = hub.folder(owner) / 'memory'
    (d / 'files').mkdir(parents=True, exist_ok=True)
    return d


def tokens(text):
    return [w for w in re.findall(r'[a-z0-9][a-z0-9._-]{1,}', str(text).lower()) if w not in STOP]


def _log_files(owner):
    return sorted(_dir(owner).glob('log-*.jsonl'))


def _load(owner):
    files = _log_files(owner)
    sig = tuple((f.name, f.stat().st_size) for f in files)
    hit = _CACHE.get(owner)
    if hit and hit[0] == sig:
        return hit[1]
    rows = []
    for f in files:
        for line in f.read_text(encoding='utf-8', errors='replace').splitlines():
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if isinstance(r, dict) and r.get('text'):
                r['_t'] = Counter(tokens(r['text']))
                rows.append(r)
    _CACHE[owner] = (sig, rows)
    return rows


def add(owner, role, text, source='chat', ref=''):
    """Append one memory record. Never raises: memory must not break a chat."""
    try:
        text = re.sub(r'[ \t]+', ' ', str(text or '')).strip()[:MAX_TEXT]
        if not text:
            return False
        rec = {'id': uuid.uuid4().hex[:12], 'at': now(), 'role': 'user' if role == 'user' else 'assistant', 'source': str(source)[:20], 'ref': str(ref)[:120], 'text': text}
        line = json.dumps(rec, ensure_ascii=False) + '\n'
        name = 'log-%s.jsonl' % rec['at'][:7].replace('-', '')
        with LOCK:
            with open(_dir(owner) / name, 'a', encoding='utf-8') as fh:
                fh.write(line)
        _mirror_async(owner, name, line)
        return True
    except Exception:
        logging.warning('memory add failed', exc_info=True)
        return False


def search(owner, query, k=8, exclude_ref=''):
    rows = _load(owner)
    q = [w for w in tokens(query)]
    if not rows or not q:
        return []
    n = len(rows)
    df = Counter()
    for r in rows:
        for w in set(q):
            if w in r['_t']:
                df[w] += 1
    avg = sum(sum(r['_t'].values()) for r in rows) / n or 1
    scored = []
    newest = rows[-1]['at']
    for i, r in enumerate(rows):
        if exclude_ref and r.get('ref') == exclude_ref:
            continue
        ln = sum(r['_t'].values()) or 1
        s = 0.0
        for w in set(q):
            f = r['_t'].get(w, 0)
            if f:
                idf = math.log(1 + (n - df[w] + 0.5) / (df[w] + 0.5))
                s += idf * (f * 2.2) / (f + 1.2 * (0.25 + 0.75 * ln / avg))
        if s > 0:
            scored.append((s + 0.3 * (i / n), r))
    scored.sort(key=lambda x: x[0], reverse=True)
    return [r for _, r in scored[:k]]


def recall(owner, query, exclude_ref='', k=6, limit=2600):
    """Text block for the model prompt: the most relevant earlier messages, notes and file excerpts."""
    try:
        hits = search(owner, query, k, exclude_ref)
    except Exception:
        logging.warning('memory search failed', exc_info=True)
        return 'none'
    out, size = [], 0
    for r in sorted(hits, key=lambda r: r['at']):
        line = '[%s %s%s] %s' % (r['at'][:16].replace('T', ' '), r['source'] if r['source'] != 'chat' else r['role'], (' ' + r['ref']) if r['source'] == 'file' else '', r['text'][:600])
        if size + len(line) > limit:
            break
        out.append(line)
        size += len(line)
    return '\n'.join(out) or 'none'


def stats(owner):
    d = _dir(owner)
    files = [p for p in (d / 'files').glob('*') if p.is_file()]
    logs = _log_files(owner)
    return {'messages': len(_load(owner)), 'files': len(files), 'bytes': sum(p.stat().st_size for p in files) + sum(p.stat().st_size for p in logs),
            'blob_backup': bool(_blob_account())}


# ------------------------------------------------------------------ files
def _safe(name):
    name = re.sub(r'[^\w. -]', '_', Path(str(name or 'file')).name).strip(' .')[:120]
    return name or 'file'


def _text_of(name, raw):
    low = name.lower()
    if low.endswith(TEXT_EXT):
        return raw.decode('utf-8', 'replace')
    if low.endswith('.pdf'):
        try:
            import io
            from pypdf import PdfReader
            text = '\n'.join((p.extract_text() or '') for p in PdfReader(io.BytesIO(raw)).pages[:80])
        except Exception:
            text = ''
        if len(text.strip()) < 200:  # scanned PDF: let Azure Document Intelligence read it, if it is set up
            import docintel
            text = docintel.read(raw) or text
        return text
    if low.endswith(('.png', '.jpg', '.jpeg', '.tif', '.tiff', '.bmp', '.heif')):
        import docintel
        return docintel.read(raw)
    if low.endswith('.docx'):
        try:
            import io
            from docx import Document
            return '\n'.join(p.text for p in Document(io.BytesIO(raw)).paragraphs)
        except Exception:
            return ''
    if low.endswith('.xlsx'):
        try:
            import io
            from openpyxl import load_workbook
            wb = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
            lines = []
            for ws in wb.worksheets[:6]:
                for row in ws.iter_rows(max_row=400, values_only=True):
                    lines.append(' | '.join(str(c) for c in row if c is not None))
            return '\n'.join(lines)
        except Exception:
            return ''
    return ''


def save_file(owner, name, raw, note=''):
    if len(raw) > MAX_FILE:
        raise ValueError('Keep each file under 25 MB.')
    name = _safe(name)
    path = _dir(owner) / 'files' / name
    path.write_bytes(raw)
    _blob_put_async(owner, name, raw)
    text = _text_of(name, raw)
    chunks = [text[i:i + CHUNK] for i in range(0, min(len(text), 60000), CHUNK)] or []
    for c in chunks:
        add(owner, 'user', c, 'file', name)
    add(owner, 'user', 'Saved file %s%s%s' % (name, (' - ' + note) if note else '', '' if chunks else ' (no readable text, kept as a file)'), 'file', name)
    return {'name': name, 'bytes': len(raw), 'indexed_chunks': len(chunks)}


def list_files(owner):
    out = []
    for p in sorted((_dir(owner) / 'files').glob('*'), key=lambda p: p.stat().st_mtime, reverse=True):
        if p.is_file():
            out.append({'name': p.name, 'bytes': p.stat().st_size, 'at': datetime.fromtimestamp(p.stat().st_mtime, timezone.utc).isoformat(timespec='seconds')})
    return out


def read_file(owner, name):
    p = _dir(owner) / 'files' / _safe(name)
    if not p.is_file():
        raise ValueError('File not found.')
    return p.read_bytes()


def delete_file(owner, name):
    p = _dir(owner) / 'files' / _safe(name)
    if p.is_file():
        p.unlink()
    return {'deleted': p.name}


# ------------------------------------------------------------------ optional Blob mirror (best effort, never blocks a chat)
def _blob_account():
    u = (os.environ.get('CCC_MEMORY_STORAGE_URL') or os.environ.get('CCC_SOCIAL_STORAGE_URL') or '').strip().rstrip('/')
    p = urllib.parse.urlparse(u)
    return u if p.scheme == 'https' and (p.hostname or '').endswith('.blob.core.windows.net') else ''


def _blob_client():
    from azure.identity import ManagedIdentityCredential
    from azure.storage.blob import BlobServiceClient
    svc = BlobServiceClient(_blob_account(), credential=ManagedIdentityCredential())
    cont = os.environ.get('CCC_MEMORY_CONTAINER') or 'ccc-memory'
    try:
        svc.create_container(cont)
    except Exception:
        pass
    return svc, cont


def _prefix(owner):
    return hashlib.sha256(owner.lower().encode()).hexdigest()[:24]


def _mirror_async(owner, name, line):
    if _blob_account():
        threading.Thread(target=_mirror_line, args=(owner, name, line), daemon=True).start()


def _mirror_line(owner, name, line):
    try:
        svc, cont = _blob_client()
        b = svc.get_blob_client(cont, '%s/%s' % (_prefix(owner), name))
        try:
            b.create_append_blob()
        except Exception:
            pass
        b.append_block(line.encode('utf-8'))
    except Exception:
        logging.warning('memory blob mirror failed', exc_info=True)


def _blob_put_async(owner, name, raw):
    if _blob_account():
        def go():
            try:
                svc, cont = _blob_client()
                svc.get_blob_client(cont, '%s/files/%s' % (_prefix(owner), name)).upload_blob(raw, overwrite=True)
            except Exception:
                logging.warning('memory file mirror failed', exc_info=True)
        threading.Thread(target=go, daemon=True).start()


# ------------------------------------------------------------------ API
def dispatch(owner, body):
    action = body.get('action')
    if action == 'stats':
        return stats(owner)
    if action == 'search':
        q = str(body.get('query') or '')[:300]
        return {'results': [{k: v for k, v in r.items() if k != '_t'} for r in search(owner, q, 12)]}
    if action == 'remember':
        text = str(body.get('text') or '').strip()
        if not text:
            raise ValueError('Write what to remember.')
        add(owner, 'user', 'REMEMBER: ' + text, 'note')
        return {'ok': True}
    if action == 'files':
        return {'files_list': list_files(owner), **stats(owner)}
    if action == 'save-file':
        data = str(body.get('data') or '')
        raw = base64.b64decode(data.split(',', 1)[-1], validate=False)
        return save_file(owner, body.get('name'), raw, str(body.get('note') or '')[:200])
    if action == 'get-file':
        raw = read_file(owner, body.get('name'))
        if len(raw) > 4_500_000:
            raise ValueError('That file is too large to download here (over 4.5 MB); it is in the storage account.')
        return {'name': _safe(body.get('name')), 'data': base64.b64encode(raw).decode()}
    if action == 'delete-file':
        return delete_file(owner, body.get('name'))
    raise ValueError('Unknown memory action.')
