"""One-shot pull of an approved, complete AzureUsage report into CCC's inbox."""
import csv
import datetime as dt
import io
import json
import os
import re
import tempfile
from pathlib import Path
from urllib.parse import urlsplit
from uuid import UUID

import requests

from partner_azure import MAX_UPLOAD, parse_file

EXECUTIONS = 'https://api.partnercenter.microsoft.com/insights/v1/mpn/ScheduledReport/execution/'
STORAGE = re.compile(r'[a-z0-9]{3,24}\.blob\.core\.windows\.net')
STATUS_FILE = 'partner-insights-sync.json'


class SyncError(Exception):
    pass


def _id(value):
    try:
        return str(UUID(value))
    except (ValueError, AttributeError, TypeError):
        raise SyncError('Expected a valid report or execution ID.') from None


def _download(url, host, get):
    p = urlsplit(url)
    if not (p.scheme == 'https' and p.netloc == host and STORAGE.fullmatch(host)
            and p.path.count('/') >= 2 and p.query and not p.fragment):
        raise SyncError('Microsoft returned a download link outside the approved storage host.')
    with get(url, stream=True, allow_redirects=False, timeout=(10, 60)) as r:
        if r.status_code != 200:
            raise SyncError('The report download is unavailable or expired.')
        data = bytearray()
        for block in r.iter_content(256 * 1024):
            data.extend(block)
            if len(data) > MAX_UPLOAD:
                raise SyncError('The report exceeds the CCC import size limit.')
    return bytes(data)


def _atomic(path, data):
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix='.partner-sync-', delete=False) as f:
            tmp = Path(f.name)
            f.write(data)
        tmp.replace(path)
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


def _status(root):
    try:
        return json.loads((root / STATUS_FILE).read_text())
    except (ValueError, OSError):
        return {}


def _check_scope(raw, partner):
    if not re.fullmatch(r'[0-9]{1,20}', partner):
        raise SyncError('An approved Partner Global Account ID is required.')
    data = raw.decode('utf-8-sig')
    first_line = data.split('\n', 1)[0]
    rd = csv.DictReader(io.StringIO(data, newline=''),
                        delimiter='\t' if first_line.count('\t') > first_line.count(',') else ',')
    normalize = lambda name: re.sub(r'[^a-z0-9]', '', name.lower())
    f = {normalize(name): name for name in (rd.fieldnames or [])}
    if not {'pgampnid', 'isacrduplicateatpgalevel', 'acrusd'} <= f.keys():
        raise SyncError('Export is missing Partner ID, ACR USD, or attribution deduplication evidence.')
    if any((row.get(f['pgampnid']) or '').strip() != partner for row in rd):
        raise SyncError('The export contains rows outside the approved partner scope.')


def sync(root, report_id, token, host, partner, get=requests.get):
    """Persist only safe status metadata; never store bearer tokens or signed URLs."""
    prior = _status(root)
    current = {k: prior[k] for k in ('execution', 'queued_at', 'data_through', 'report_generated_at') if k in prior}
    current['checked_at'] = dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')
    try:
        rid = _id(report_id)
        if not token or any(c.isspace() for c in token):
            raise SyncError('An approved Partner Insights access token is required.')
        with get(EXECUTIONS + rid, headers={'Authorization': 'Bearer ' + token},
                 params={'executionStatus': 'Completed', 'getLatestExecution': 'true'},
                 allow_redirects=False, timeout=(10, 30)) as r:
            if r.status_code == 404:
                current.update(state='waiting', message='No completed Partner Center report is ready.')
                return current
            if r.status_code in (401, 403):
                raise SyncError('Partner Center authorization failed. Check the approved identity and role.')
            if r.status_code != 200:
                raise SyncError('Partner Center is unavailable or returned an unexpected response.')
            response = r.json()
        rows = response.get('value') if isinstance(response, dict) else None
        if (not isinstance(rows, list) or len(rows) != 1 or not isinstance(rows[0], dict)
                or response.get('dataRedacted') is True):
            raise SyncError('Partner Center did not return one unredacted completed report.')
        row = rows[0]
        if (_id(row.get('reportId')) != rid or row.get('executionStatus') != 'Completed'
                or row.get('format', '').lower() not in ('csv', 'tsv')):
            raise SyncError('The returned report does not match the approved export.')
        execution = _id(row.get('executionId'))
        if execution == prior.get('execution'):
            current.update(state='unchanged', message='No newer completed Partner Center export.')
            return current
        generated = dt.datetime.fromisoformat(row['reportGeneratedTime'].replace('Z', '+00:00'))
        if generated.tzinfo is None:
            raise SyncError('Partner Center did not return a timezone for the report generation time.')
        generated = generated.astimezone(dt.timezone.utc).isoformat()
        if prior.get('report_generated_at') and generated <= prior['report_generated_at']:
            raise SyncError('The returned export is not newer than the last queued report.')
        raw = _download(row.get('reportAccessSecureLink') or '', host, get)
        _check_scope(raw, partner)
        parsed = parse_file(raw)
        if (parsed['kind'] != 'usage' or not parsed['months'] or parsed['skipped']
                or any('ACR_USD column missing' in w for w in parsed['warnings'])
                or any(not re.fullmatch(r'\d{4}-(0[1-9]|1[0-2])', m) for m in parsed['months'])):
            raise SyncError('The export did not pass Azure usage import checks.')
        inbox = root / 'inbox'
        inbox.mkdir(parents=True, exist_ok=True)
        _atomic(inbox / ('Partner-Insights-' + execution + '.' + row['format'].lower()), raw)
        current.update(state='queued', execution=execution, queued_at=current['checked_at'],
                       data_through=max(parsed['months']), report_generated_at=generated, message='New export queued for CCC import.')
    except SyncError as exc:
        current.update(state='error', message=str(exc))
    except (requests.RequestException, ValueError, AttributeError, TypeError, KeyError, OSError):
        current.update(state='error', message='The report could not be read, validated, or queued.')
    finally:
        _atomic(root / STATUS_FILE, json.dumps(current).encode('utf-8'))
    return current


def main():
    root = Path(os.environ['CCC_PARTNER_REPORT_ROOT'])
    root.mkdir(parents=True, exist_ok=True)
    token_file = Path(os.environ['CCC_PARTNER_TOKEN_FILE'])
    try:
        token = token_file.read_text(encoding='utf-8').strip()
    except OSError:
        token = ''
    result = sync(root, os.environ['CCC_PARTNER_REPORT_ID'], token, os.environ['CCC_PARTNER_DOWNLOAD_HOST'], os.environ['CCC_PARTNER_PGA_ID'])
    print(result['message'])
    return int(result['state'] == 'error')


if __name__ == '__main__':
    raise SystemExit(main())
