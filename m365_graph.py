"""Read-only Microsoft Graph client for the Microsoft 365 assessment: GET only, graph.microsoft.com v1.0 only, pagination, throttling with back-off, cancellation, per-call timestamps.
Errors are classified so a missing permission, a missing licence and a failure are never confused with a clean result."""
import datetime as dt
import json
import re
import time
import urllib.error
import urllib.request

GRAPH = 'https://graph.microsoft.com'
PATH_RE = re.compile(r'^/v1\.0/[A-Za-z0-9_./$(),=\'&?%:@ -]+$')


class Cancelled(Exception):
    pass


class GraphError(Exception):
    """kind: denied (401/403), unavailable (400/404/ feature or licence missing), throttled, error."""
    def __init__(self, kind, http, message):
        super().__init__(message)
        self.kind, self.http, self.message = kind, http, message


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')


class Graph:
    def __init__(self, get_token, opener=urllib.request.urlopen, sleep=time.sleep, cancelled=lambda: False, max_retries=5):
        self.get_token, self.opener, self.sleep, self.cancelled, self.max_retries = get_token, opener, sleep, cancelled, max_retries
        self.calls = 0
        self.throttled = 0

    def get(self, path, timeout=40):
        if not PATH_RE.match(path) or '..' in path:
            raise ValueError('Path not allowed.')
        url = GRAPH + path.replace(' ', '%20')
        for attempt in range(self.max_retries + 1):
            if self.cancelled():
                raise Cancelled()
            req = urllib.request.Request(url, headers={'Authorization': 'Bearer ' + self.get_token(), 'ConsistencyLevel': 'eventual', 'Accept': 'application/json'})
            self.calls += 1
            try:
                with self.opener(req, timeout=timeout) as r:
                    return json.loads(r.read() or b'{}')
            except urllib.error.HTTPError as e:
                code, msg = e.code, ''
                try:
                    msg = (json.loads(e.read()).get('error') or {}).get('message', '')
                except Exception:
                    pass
                if code in (429, 502, 503, 504) and attempt < self.max_retries:
                    self.throttled += 1
                    try:
                        wait = float(e.headers.get('Retry-After') or 0)
                    except Exception:
                        wait = 0
                    self.sleep(min(60, wait or (2 ** attempt)))
                    continue
                if code in (401, 403):
                    raise GraphError('denied', code, msg[:200] or 'Permission or role missing')
                if code in (400, 404):
                    raise GraphError('unavailable', code, msg[:200] or 'Not available (feature or licence)')
                raise GraphError('throttled' if code == 429 else 'error', code, msg[:200] or f'HTTP {code}')
            except (urllib.error.URLError, TimeoutError, OSError) as e:
                if attempt < self.max_retries:
                    self.sleep(min(30, 2 ** attempt))
                    continue
                raise GraphError('error', 0, str(e)[:200])
        raise GraphError('error', 0, 'Too many retries')

    def pages(self, path, max_pages=60, max_items=60000):
        """Follow @odata.nextLink. Returns (items, truncated)."""
        items, truncated, n = [], False, 0
        while path:
            d = self.get(path)
            items += d.get('value') or []
            n += 1
            nxt = d.get('@odata.nextLink')
            path = nxt[len(GRAPH):] if nxt and nxt.startswith(GRAPH + '/v1.0/') else None
            if path and (n >= max_pages or len(items) >= max_items):
                truncated = True
                break
        return items, truncated
