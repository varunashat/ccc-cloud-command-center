"""Opt-in single-scope daily actual cost pilot. No web-triggered writes."""
import datetime as dt
from decimal import Decimal, InvalidOperation
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

ARM = 'https://management.azure.com'
SUBSCRIPTION_API = '2022-12-01'
GUID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
QUERY_API = '2021-10-01'
EA = re.compile(r"ea:(pcn\.[a-z0-9]+):([0-9]{5,15})")
MAX_RESPONSE = 512 * 1024


class Denied(Exception):
    pass


class NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _arm(token, path, payload=None):
    req = Request(ARM + path, data=json.dumps(payload).encode() if payload else None,
                  method='POST' if payload else 'GET',
                  headers={'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json'})
    try:
        with build_opener(NoRedirects()).open(req, timeout=30) as response:
            raw = response.read(MAX_RESPONSE + 1)
            if len(raw) > MAX_RESPONSE:
                raise ValueError('Response above pilot limit')
            return json.loads(raw, parse_float=Decimal) if raw else {}
    except HTTPError as exc:
        if exc.code in (401, 403, 404):
            raise Denied() from None
        raise


def config():
    owner = os.environ.get('CCC_DAILY_SPEND_OWNER', '').strip().lower()
    tenant = os.environ.get('CCC_DAILY_SPEND_TENANT', '').strip().lower()
    subscription = os.environ.get('CCC_DAILY_SPEND_SUBSCRIPTION', '').strip().lower()
    ea = os.environ.get('CCC_DAILY_SPEND_EA', '').strip().lower()
    if ('@' not in owner or not GUID.fullmatch(tenant) or bool(subscription) == bool(ea)
            or (subscription and not GUID.fullmatch(subscription)) or (ea and not EA.fullmatch('ea:' + ea))):
        return None
    return owner, tenant, subscription or 'ea:' + ea


def state_path(root, settings):
    key = hashlib.sha256('|'.join(settings).encode()).hexdigest()
    return root / ('daily-' + key + '.json')


def read_state(root, settings, viewer):
    if settings is None or viewer != settings[0]:
        return None
    try:
        return json.loads(state_path(root, settings).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {'status': 'waiting'}


def _enrollment(call, parent, enrollment):
    prefix = '/providers/Microsoft.Billing/billingAccounts/'
    listings = prefix + parent + '/billingProfiles'
    page_path = listings + '?api-version=2024-08-01-preview'
    identity = listings + '/' + enrollment
    found = None
    for _ in range(5):
        page = call(page_path)
        found = next((p for p in page.get('value', [])
                      if str(p.get('id', '')).lower().rstrip('/') == identity.lower()), None)
        if found is not None or not page.get('nextLink'):
            break
        link = urlsplit(page['nextLink'])
        if (link.scheme, link.netloc, link.path.lower()) != ('https', 'management.azure.com', listings.lower()) or link.fragment:
            raise Denied()
        page_path = listings + '?' + link.query
    if found is None:
        raise Denied()
    scope = prefix + enrollment
    account = call(scope + '?api-version=2024-04-01')
    props = account.get('properties') or {}
    details = props.get('enrollmentDetails') or {}
    status = props.get('accountStatus') or details.get('status')
    if (str(account.get('id', '')).lower().rstrip('/') != scope.lower()
            or str(props.get('agreementType', '')).lower() != 'enterpriseagreement'
            or str(status).lower() != 'active'
            or str(details.get('countryCode', '')).strip().upper() != 'AE'):
        raise Denied()
    return scope, str(props.get('displayName') or enrollment)[:160]


def read_daily(call, tenant, source, today):
    if not GUID.fullmatch(tenant):
        raise Denied()
    ea = EA.fullmatch(source)
    if ea:
        scope, label = _enrollment(call, *ea.groups())
    elif GUID.fullmatch(source):
        scope = '/subscriptions/' + source
        found = call(scope + '?api-version=' + SUBSCRIPTION_API)
        if (str(found.get('id', '')).lower().rstrip('/') != scope
                or str(found.get('tenantId', '')).lower() != tenant
                or found.get('state') != 'Enabled'):
            raise Denied()
        label = str(found.get('displayName') or source)[:160]
    else:
        raise Denied()
    end = today - dt.timedelta(days=1)
    start = end - dt.timedelta(days=30)
    query = {'type': 'ActualCost', 'timeframe': 'Custom',
             'timePeriod': {'from': str(start) + 'T00:00:00Z', 'to': str(end) + 'T23:59:59Z'},
             'dataset': {'granularity': 'Daily', 'aggregation': {'totalCost': {'name': 'Cost', 'function': 'Sum'}}}}
    url = scope + '/providers/Microsoft.CostManagement/query?api-version=' + QUERY_API
    try:
        page = call(url, query)
    except HTTPError as exc:
        if exc.code != 400:
            raise
        query['dataset']['aggregation']['totalCost']['name'] = 'PreTaxCost'
        page = call(url, query)
    result = page.get('properties') or {}
    if result.get('nextLink'):
        raise ValueError('Unexpected pagination for ungrouped 31-day pilot')
    rows = result.get('rows') or []
    if not isinstance(rows, list) or len(rows) > 120:
        raise ValueError('Unexpected cost response')
    cols = [c['name'].lower() for c in result.get('columns') or []]
    costs = {}
    if rows:
        cost = next((cols.index(k) for k in ('cost', 'pretaxcost', 'costinbillingcurrency') if k in cols), None)
        if cost is None:
            raise ValueError('Missing cost column')
        when, currency = cols.index('usagedate'), cols.index('currency')
        for row in rows:
            d = str(row[when])
            date = dt.datetime.strptime(d, '%Y%m%d').date() if re.fullmatch(r'\d{8}', d) else dt.date.fromisoformat(d[:10])
            cur = str(row[currency])
            amount = Decimal(str(row[cost]))
            if not (start <= date <= end and re.fullmatch(r'[A-Z]{3}', cur)
                    and amount.is_finite() and abs(amount) < Decimal('1000000000000')):
                raise ValueError('Invalid cost or currency')
            key = date.isoformat(), cur
            costs[key] = costs.get(key, Decimal(0)) + amount
    return {'profile': label,
            'window_start': str(start), 'window_end': str(end),
            'data_through': max((key[0] for key in costs), default=None),
            'days': [{'date': day, 'currency': cur, 'amount': format(v.quantize(Decimal('0.01')), 'f')}
                     for (day, cur), v in sorted(costs.items(), reverse=True)]}


def run(root, settings, get_token, now=None):
    owner, tenant, source = settings
    checked = (now or dt.datetime.now(dt.timezone.utc))
    last = read_state(root, settings, owner) or {}
    state = {'checked_at': checked.isoformat(), 'status': 'error'}
    try:
        try:
            token = get_token()
        except Exception:
            raise Denied() from None
        if not token:
            raise Denied()
        fresh = read_daily(lambda path, payload=None: _arm(token, path, payload), tenant, source, checked.date())
        state.update(fresh, status='ok' if fresh['days'] else 'no_data')
    except Denied:
        state['status'] = 'access_or_scope'
    except (ValueError, KeyError, IndexError, TypeError, OSError, InvalidOperation):
        state.update({k: v for k, v in last.items() if k not in ('status', 'checked_at')})
    root.mkdir(parents=True, exist_ok=True)
    name = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', dir=root, delete=False, encoding='utf-8') as f:
            name = Path(f.name)
            json.dump(state, f)
        name.replace(state_path(root, settings))
    finally:
        if name is not None:
            name.unlink(missing_ok=True)
    return state['status']


if __name__ == '__main__':
    from cost_growth_cloud import _root
    from server_app import allowed, user_token
    c = config()
    if not c or c[0] not in allowed():
        raise SystemExit('Daily spend pilot is not configured for an allowed owner.')
    verdict = run(_root(), c, lambda: user_token(c[0], c[1]))
    print('Daily spend:', verdict)
    raise SystemExit(0 if verdict in ('ok', 'no_data') else 1)
