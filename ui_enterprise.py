"""One enterprise look for every page: serves /ui/enterprise.css and /ui/enterprise.js (public, static) and adds them to every HTML page.
Also gives module pages the signed-in user and a /ui/signout link."""
import json
from pathlib import Path

DIR = Path(__file__).resolve().parent / 'ui'
TAGS = '<link rel="stylesheet" href="/ui/enterprise.css?v=5">'
SCRIPT = '<script src="/ui/enterprise.js?v=5" defer></script>'


def decorate(body, user=None):
    """Insert the stylesheet and script into an HTML document (idempotent)."""
    if b'/ui/enterprise.css' in body:
        return body
    try:
        s = body.decode('utf-8')
    except UnicodeDecodeError:
        return body
    who = '<script>window.CCC_USER=' + json.dumps(user or '').replace('<', '\\u003c') + ';</script>' if user else ''
    tail = TAGS + who + SCRIPT      # last in the document so it wins over each page's own styles
    s = s.replace('</body>', tail + '</body>', 1) if '</body>' in s else s + tail
    return s.encode('utf-8')


def _is_tam(path):
    """The TAM dashboards keep their original look: the enterprise layer is never added to /tam pages."""
    p = str(path or '').split('?', 1)[0]
    return p == '/tam' or p.startswith('/tam/')


def install(handler_cls):
    if getattr(handler_cls, '_ui_installed', False):
        return
    real_get, real_send_raw = handler_cls.do_GET, handler_cls.send_raw

    def send_raw(self, code, body, ctype='application/octet-stream', cache='no-store', *a, **k):
        if str(ctype).startswith('text/html') and isinstance(body, (bytes, bytearray)) and not _is_tam(getattr(self, 'path', '')):
            user = None
            try:
                user = self._user()
            except Exception:
                pass
            body = decorate(bytes(body), user)
        return real_send_raw(self, code, body, ctype, cache, *a, **k)

    def do_GET(self):
        path = self.path.split('?', 1)[0]
        if path in ('/ui/enterprise.css', '/ui/enterprise.js'):
            ctype = 'text/css; charset=utf-8' if path.endswith('.css') else 'application/javascript; charset=utf-8'
            return real_send_raw(self, 200, (DIR / path.rsplit('/', 1)[1]).read_bytes(), ctype, 'public, max-age=300')
        if path == '/ui/signout':
            self.send_response(302)
            self.send_header('Set-Cookie', 'ccc_session=; Path=/; Max-Age=0; HttpOnly; SameSite=Lax')
            self.send_header('Location', '/'); self.send_header('Content-Length', '0'); self.end_headers()
            return
        return real_get(self)
    real_send = handler_cls.send

    def send(self, code, body, ctype='application/json'):
        if ctype == 'text/html' and isinstance(body, str) and not _is_tam(getattr(self, 'path', '')):
            try:
                user = self._user()
            except Exception:
                user = None
            body = decorate(body.encode('utf-8'), user).decode('utf-8')
        return real_send(self, code, body, ctype)
    handler_cls.send = send
    handler_cls.send_raw = send_raw
    handler_cls.do_GET = do_GET
    handler_cls._ui_installed = True
