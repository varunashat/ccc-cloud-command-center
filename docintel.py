"""Azure AI Document Intelligence (prebuilt-layout): reads scanned PDFs and pictures of invoices, bills and price lists into markdown text.
Billed to the operator's own Azure subscription. Set CCC_DOCINTEL_ENDPOINT (and CCC_DOCINTEL_KEY, or give the managed identity
the 'Cognitive Services User' role on the resource)."""
import base64
import json
import os
import time
import urllib.request

API = '2024-11-30'
IMAGE_EXT = ('.png', '.jpg', '.jpeg', '.tif', '.tiff', '.bmp', '.heif')


def enabled():
    return bool(os.environ.get('CCC_DOCINTEL_ENDPOINT'))


def _headers():
    key = os.environ.get('CCC_DOCINTEL_KEY')
    if key:
        return {'Ocp-Apim-Subscription-Key': key}
    from azure.identity import ManagedIdentityCredential
    return {'Authorization': 'Bearer ' + ManagedIdentityCredential().get_token('https://cognitiveservices.azure.com/.default').token}


def read(raw, timeout=120, opener=urllib.request.urlopen, sleep=time.sleep):
    """Return the document as markdown text ('' if the service is not configured or fails)."""
    if not enabled() or not raw:
        return ''
    base = os.environ['CCC_DOCINTEL_ENDPOINT'].rstrip('/')
    try:
        body = json.dumps({'base64Source': base64.b64encode(raw).decode()}).encode()
        req = urllib.request.Request(base + '/documentintelligence/documentModels/prebuilt-layout:analyze?api-version=' + API + '&outputContentFormat=markdown',
                                     data=body, headers={**_headers(), 'Content-Type': 'application/json'}, method='POST')
        with opener(req, timeout=30) as response:
            poll = response.headers.get('Operation-Location')
        deadline = time.time() + timeout
        while poll and time.time() < deadline:
            sleep(2)
            with opener(urllib.request.Request(poll, headers=_headers()), timeout=30) as response:
                data = json.loads(response.read())
            if data.get('status') == 'succeeded':
                return str((data.get('analyzeResult') or {}).get('content') or '')
            if data.get('status') == 'failed':
                return ''
    except Exception:
        return ''
    return ''
