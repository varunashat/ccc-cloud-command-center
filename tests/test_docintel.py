import json
import os
import docintel


class R:
    def __init__(self, body=b'', headers=None):
        self._b, self.headers = body, headers or {}
    def read(self): return self._b
    def __enter__(self): return self
    def __exit__(self, *a): return False


def test_disabled_without_endpoint(monkeypatch):
    monkeypatch.delenv('CCC_DOCINTEL_ENDPOINT', raising=False)
    assert docintel.read(b'x') == ''


def test_reads_markdown(monkeypatch):
    monkeypatch.setenv('CCC_DOCINTEL_ENDPOINT', 'https://x.cognitiveservices.azure.com')
    monkeypatch.setenv('CCC_DOCINTEL_KEY', 'k')
    calls = []
    def opener(req, timeout=0):
        calls.append(req.full_url)
        if len(calls) == 1:
            return R(headers={'Operation-Location': 'https://x/op/1'})
        return R(json.dumps({'status': 'succeeded', 'analyzeResult': {'content': '# Invoice 42'}}).encode())
    assert docintel.read(b'pdf', opener=opener, sleep=lambda s: None) == '# Invoice 42'
    assert 'prebuilt-layout:analyze' in calls[0]
