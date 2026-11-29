"""VM reservation and savings-plan pricing from the public Azure Retail Prices API (no sign-in needed). One small query per VM size and region.
Prices are Linux compute list prices in USD; Windows licence is separate, so the percentage discount is applied to the VM's billed cost.
Any failure returns nothing for that size and the report falls back to a typical flat discount, labelled as an estimate."""
import json
import re
import urllib.parse
import urllib.request

API = 'https://prices.azure.com/api/retail/prices'
HOURS = 730


def _get(url, timeout=12):
    with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'ccc-waf'}), timeout=timeout) as r:
        return json.loads(r.read().decode())


def _query(size, region, kind, fetch):
    flt = f"serviceName eq 'Virtual Machines' and armRegionName eq '{region}' and armSkuName eq '{size}' and priceType eq '{kind}'"
    url = API + '?' + urllib.parse.urlencode({'$filter': flt, 'currencyCode': 'USD'}, quote_via=urllib.parse.quote)
    return (fetch(url) or {}).get('Items') or []


def price_one(size, region, fetch=_get):
    """-> {'payg': monthly, 'ri1': monthly, 'ri3': monthly, 'sp1': monthly, 'sp3': monthly} (any key may be missing) or None."""
    out = {}
    try:
        cons = [i for i in _query(size, region, 'Consumption', fetch) if not re.search(r'spot|low priority|windows', f"{i.get('meterName', '')} {i.get('productName', '')}", re.I)]
        if cons:
            it = min(cons, key=lambda i: i.get('retailPrice') or 1e9)
            out['payg'] = round(it['retailPrice'] * HOURS, 2)
            for sp in it.get('savingsPlan') or []:
                term = str(sp.get('term', ''))
                out['sp3' if term.startswith('3') else 'sp1'] = round(sp['retailPrice'] * HOURS, 2)
        for it in _query(size, region, 'Reservation', fetch):
            if re.search(r'windows', it.get('productName', ''), re.I):
                continue
            term = str(it.get('reservationTerm', ''))
            months = 36 if term.startswith('3') else 12
            out['ri3' if months == 36 else 'ri1'] = round(it['retailPrice'] / months, 2)
    except Exception:
        return None
    return out if out.get('payg') and (out.get('ri1') or out.get('ri3')) else None


def price_sizes(pairs, fetch=_get, limit=60):
    """pairs: iterable of (size, region). Returns {'size|region': prices}."""
    res = {}
    for size, region in list(dict.fromkeys(pairs))[:limit]:
        p = price_one(size, region, fetch)
        if p:
            res[f'{size}|{region}'] = p
    return res


def discounts(p):
    """Fractional discounts versus pay-as-you-go for one size."""
    b = p.get('payg') or 0
    return {k: (round(1 - p[k] / b, 4) if p.get(k) and b else None) for k in ('ri1', 'ri3', 'sp1', 'sp3')}
