"""Microsoft 365 assessment service: connection options A/B/C, background collection with cancel and resume, history/drift, tests, remediation, exports and grounded chat.
Read-only: the Graph client refuses anything but GET. Nothing here writes to a customer tenant."""
import base64
import datetime as dt
import io
import json
import os
import secrets
import threading
import time
import traceback
import urllib.parse

import m365_catalog as cat
import m365_collect as col
import m365_rules as rules
import m365_store as st
from m365_graph import Cancelled, Graph, GraphError

JOBS = {}          # rid -> {'cancel': Event, 'thread': Thread}
FLOWS = {}         # state -> {'flow', 'inv', 'exp'}   (server-side only)
AUTHORITY = 'https://login.microsoftonline.com/'
DELEGATED_SCOPES = sorted({s for k in col.COLLECTORS for s in cat.COLLECTOR_SCOPES.get(k[0], [])})


def config():
    return {'client_id': os.environ.get('CCC_M365_CLIENT_ID', ''), 'secret': os.environ.get('CCC_M365_CLIENT_SECRET', ''), 'public_url': os.environ.get('CCC_PUBLIC_URL', '').rstrip('/')}


def setup_steps():
    c = config()
    uri = (c['public_url'] or '<CCC_PUBLIC_URL>') + '/m365/callback'
    return [
        {'for': 'B and C', 'title': 'Create the encryption key', 'detail': 'Run: python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())". Store the result as the secret CCC_M365_KEY. Keep a copy somewhere safe: without it stored customer credentials cannot be read.'},
        {'for': 'B', 'title': 'Register the CCC application (once)', 'detail': 'Entra admin centre > App registrations > New registration. Supported account types: accounts in any organizational directory (multitenant). Redirect URI (Web): ' + uri},
        {'for': 'B', 'title': 'Add read-only delegated permissions', 'detail': 'API permissions > Microsoft Graph > Delegated: ' + ', '.join(DELEGATED_SCOPES) + '. No write permission is needed or requested.'},
        {'for': 'B', 'title': 'Create a client secret', 'detail': 'Certificates & secrets > New client secret. Store the value as CCC_M365_CLIENT_SECRET and the Application (client) ID as CCC_M365_CLIENT_ID.'},
        {'for': 'B', 'title': 'Set the public address', 'detail': 'Set CCC_PUBLIC_URL to https://cloud-command-center.icyhill-ea3b0d83.uaenorth.azurecontainerapps.io (no trailing slash), then restart the app.'},
        {'for': 'C', 'title': 'Ask the customer to register their own application', 'detail': 'In the customer tenant: a new app registration with Microsoft Graph Application permissions (read-only): ' + ', '.join(DELEGATED_SCOPES) + ', then grant admin consent, create a secret with the shortest practical expiry, and share the tenant id, application id, secret and expiry date.'},
        {'for': 'Setting values', 'title': 'Container App settings', 'detail': 'az containerapp secret set -n <app> -g <rg> --secrets m365-key=<key> m365-secret=<value>; then az containerapp update -n <app> -g <rg> --set-env-vars CCC_M365_KEY=secretref:m365-key CCC_M365_CLIENT_SECRET=secretref:m365-secret CCC_M365_CLIENT_ID=<id> CCC_PUBLIC_URL=<url>'}]


def setup_status():
    c = config()
    return {'sealing': st.sealing_ready(), 'option_b': bool(c['client_id'] and c['secret'] and c['public_url'] and st.sealing_ready()), 'client_id_set': bool(c['client_id']), 'secret_set': bool(c['secret']),
            'public_url': c['public_url'], 'redirect_uri': (c['public_url'] + '/m365/callback') if c['public_url'] else '', 'option_c': st.sealing_ready(),
            'needs': [n for n, ok in (('CCC_M365_KEY (Fernet key)', st.sealing_ready()), ('CCC_M365_CLIENT_ID', bool(c['client_id'])), ('CCC_M365_CLIENT_SECRET', bool(c['secret'])), ('CCC_PUBLIC_URL', bool(c['public_url']))) if not ok],
            'scopes': DELEGATED_SCOPES, 'steps': setup_steps()}


# ---- tokens ----------------------------------------------------------------
def jwt_claims(tok):
    try:
        b = tok.split('.')[1]
        return json.loads(base64.urlsafe_b64decode(b + '=' * (-len(b) % 4)))
    except Exception:
        return {}


def readiness(tok):
    cl = jwt_claims(tok)
    have = set((cl.get('scp') or '').split()) | set(cl.get('roles') or [])
    out = []
    for k, _f in col.COLLECTORS:
        need = cat.COLLECTOR_SCOPES.get(k, [])
        out.append({'collector': k, 'needs': need, 'present': all(n in have for n in need) if have else None})
    return {'tenant_id': cl.get('tid'), 'identity': cl.get('upn') or cl.get('preferred_username') or cl.get('appid'), 'granted': sorted(have), 'collectors': out, 'known': bool(have)}


def _msal_app(cache=None, tenant='organizations'):
    import msal
    c = config()
    if not (c['client_id'] and c['secret']):
        raise ValueError('The CCC application registration is not configured (CCC_M365_CLIENT_ID / CCC_M365_CLIENT_SECRET).')
    cch = msal.SerializableTokenCache()
    if cache:
        cch.deserialize(cache)
    return msal.ConfidentialClientApplication(c['client_id'], client_credential=c['secret'], authority=AUTHORITY + tenant, token_cache=cch), cch


def token_fn(cust, user):
    """Returns a callable that yields a fresh access token for the customer's connection option, or raises with a readable reason."""
    opt = cust.get('option')
    if opt == 'A':
        import waf_entra
        if not cust.get('tenant_id'):
            raise ValueError('Enter the customer directory (tenant) id first.')
        return lambda: waf_entra.token(user, cust['tenant_id'])
    if cust.get('status') in ('revoked', 'not_connected') and opt in ('B', 'C'):
        raise ValueError('The connection is ' + cust['status'].replace('_', ' ') + '.')
    if opt == 'B':
        blob = json.loads(st.unseal(cust['sealed']))

        def get():
            app, cch = _msal_app(blob['cache'], cust['tenant_id'])
            a = app.get_accounts()
            r = app.acquire_token_silent(DELEGATED_SCOPES_FQ(), account=a[0]) if a else None
            if not r or 'access_token' not in r:
                raise ValueError('The customer sign-in has expired or consent was withdrawn. Send a new invitation.')
            return r['access_token']
        return get
    if opt == 'C':
        blob = json.loads(st.unseal(cust['sealed']))
        if blob.get('expires') and blob['expires'] < st.now()[:10]:
            raise ValueError('The application credential has expired (' + blob['expires'] + '). Ask the customer for a new one.')
        import msal
        app = msal.ConfidentialClientApplication(blob['client_id'], client_credential=blob['secret'], authority=AUTHORITY + cust['tenant_id'])

        def get():
            r = app.acquire_token_for_client(scopes=['https://graph.microsoft.com/.default'])
            if 'access_token' not in r:
                raise ValueError('Application sign-in refused: ' + str(r.get('error_description', ''))[:160])
            return r['access_token']
        return get
    raise ValueError('Choose a connection option first.')


def DELEGATED_SCOPES_FQ():
    return ['https://graph.microsoft.com/' + s for s in DELEGATED_SCOPES]


# ---- connection options ----------------------------------------------------
def set_option(cid, actor, option, tenant_id=''):
    if option not in ('A', 'B', 'C'):
        raise ValueError('Option must be A, B or C.')
    c = st.get(cid)
    c['option'] = option
    if tenant_id:
        t = tenant_id.strip().lower()
        if not (len(t) == 36 or '.' in t):
            raise ValueError('Enter a tenant id (GUID) or a verified domain.')
        c['tenant_id'] = t
    if option == 'A':
        c['status'] = 'assessor_signin'
    st.put(c)
    st.audit(cid, actor, 'option_set', option=option)
    return st.public(c)


def add_directories(actor, items):
    """Option A: create a customer (option A, tenant bound) for each directory the assessor can access. Existing tenants are not duplicated."""
    import re
    have = {(c.get('tenant_id') or '').lower(): c for c in st.customers()}
    out = []
    for it in items[:200]:
        tid = str(it.get('id', '')).strip().lower()
        if not re.fullmatch(r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}', tid):
            continue
        if tid in have:
            out.append({'id': have[tid]['id'], 'name': have[tid]['name'], 'new': False})
            continue
        c = st.create(str(it.get('name') or tid)[:80], actor, tenant_id=tid)
        set_option(c['id'], actor, 'A')
        st.audit(c['id'], actor, 'directory_added', tenant=tid)
        out.append({'id': c['id'], 'name': c['name'], 'new': True})
    return out


def connect_app(cid, actor, tenant_id, client_id, secret, expires):
    """Option C: customer-approved application. Secret is sealed at once and never returned."""
    if not (tenant_id and client_id and secret and expires):
        raise ValueError('Tenant id, application id, secret and its expiry date are all required.')
    try:
        dt.date.fromisoformat(expires)
    except ValueError:
        raise ValueError('Expiry must be a date like 2027-06-30.')
    c = st.get(cid)
    sealed = st.seal(json.dumps({'client_id': client_id.strip(), 'secret': secret, 'expires': expires}))
    c.update({'option': 'C', 'tenant_id': tenant_id.strip().lower(), 'sealed': sealed, 'status': 'connected_app', 'consent': {'by': actor, 'at': st.now(), 'app_id': client_id.strip(), 'expires': expires, 'permission_type': 'application'}})
    st.put(c)
    st.audit(cid, actor, 'app_connected', app_id=client_id.strip(), expires=expires)
    return st.public(c)


def new_invitation(cid, actor, hours, expected_tenant):
    s = setup_status()
    if not s['option_b']:
        raise ValueError('Option B is not configured yet. Still needed: ' + ', '.join(s['needs']))
    c = st.get(cid)
    c['option'] = 'B'
    c['status'] = 'invited'
    st.put(c)
    tok = st.invite(cid, actor, hours, expected_tenant)
    return {'url': s['public_url'] + '/m365-connect?t=' + urllib.parse.quote(tok), 'expires_hours': hours}


def disclosure(cust):
    return {'customer': cust['name'], 'purpose': 'A read-only review of Microsoft 365 security, governance and audit settings.', 'reads': ['Directory users, guests and licences', 'Authentication method registration (not the methods themselves)', 'Conditional Access policies',
            'Role assignments and access reviews', 'App registrations and consent grants', 'Intune device compliance', 'Tenant sharing and audit availability'], 'does_not': ['Does not read email, file or chat content', 'Does not change anything in your tenant',
            'Never sees your password'], 'permissions': DELEGATED_SCOPES, 'revoke': 'You can end access at any time by deleting the application from Entra ID > Enterprise applications; ask your assessor to delete the collected evidence.'}


def start_connect(tok):
    """Customer opens the invitation and clicks Connect: replay-safe auth code flow with state and PKCE on Microsoft's sign-in page."""
    r, why = st.check_invite(tok)
    if not r:
        raise ValueError(why)
    app, _ = _msal_app()
    flow = app.initiate_auth_code_flow(DELEGATED_SCOPES_FQ(), redirect_uri=config()['public_url'] + '/m365/callback', prompt='consent')
    if 'auth_uri' not in flow:
        raise ValueError('Could not start the Microsoft sign-in.')
    FLOWS[flow['state']] = {'flow': flow, 'inv': tok, 'exp': time.time() + 900}
    for k in [k for k, v in FLOWS.items() if v['exp'] < time.time()]:
        FLOWS.pop(k, None)
    st.audit(r['cid'], 'customer', 'connect_started')
    return flow['auth_uri']


def finish_connect(params):
    """Redirect target. Verifies state, single use, tenant binding; seals the cache; starts collection as the customer-authorised session. Returns (cid, message)."""
    state = params.get('state', '')
    f = FLOWS.pop(state, None)
    if not f or f['exp'] < time.time():
        raise ValueError('This sign-in session is not valid or has expired. Open the invitation link again.')
    r, why = st.check_invite(f['inv'])
    if not r:
        raise ValueError(why)
    cid = r['cid']
    if params.get('error'):
        st.audit(cid, 'customer', 'consent_denied', reason=str(params.get('error'))[:60])
        raise ValueError('Access was not granted (' + str(params.get('error_description') or params.get('error'))[:160] + '). Nothing was collected.')
    app, cch = _msal_app()
    res = app.acquire_token_by_auth_code_flow(f['flow'], params)
    if 'access_token' not in res:
        st.audit(cid, 'customer', 'sign_in_failed')
        raise ValueError('Microsoft sign-in did not complete: ' + str(res.get('error_description', ''))[:160])
    claims = res.get('id_token_claims') or {}
    tid = (claims.get('tid') or '').lower()
    exp = r.get('expected_tenant')
    c = st.get(cid)
    want = exp or c.get('tenant_id')
    if want and want != tid and want not in [d.lower() for d in (claims.get('domain', []) or [])]:
        # a domain cannot be proven from the token alone: compare with the organisation record
        try:
            org = Graph(lambda: res['access_token']).get('/v1.0/organization?$select=id,verifiedDomains')['value'][0]
            ok = want == org['id'].lower() or want in [d['name'].lower() for d in org.get('verifiedDomains') or []]
        except Exception:
            ok = False
        if not ok:
            st.audit(cid, 'customer', 'tenant_mismatch', signed_in_tenant=tid)
            raise ValueError('You signed in to a different Microsoft 365 tenant than the one this invitation was issued for. Nothing was collected.')
    if not st.use_invite(f['inv']):
        raise ValueError('This invitation has already been used.')
    c.update({'option': 'B', 'tenant_id': tid, 'status': 'connected_delegated', 'sealed': st.seal(json.dumps({'cache': cch.serialize()})),
              'consent': {'by': claims.get('preferred_username') or claims.get('upn') or 'customer administrator', 'at': st.now(), 'permission_type': 'delegated', 'scopes': sorted(set((res.get('scope') or '').split()))}})
    st.put(c)
    st.audit(cid, 'customer', 'consent_granted', tenant=tid, signed_in_as=c['consent']['by'])
    start_run(cid, 'customer-initiated')
    return cid, 'Thank you. Microsoft 365 is connected and the review has started. Your assessor will share the results with you.'


# ---- collection ------------------------------------------------------------
def start_run(cid, actor, user=None, resume_of=None):
    cust = st.get(cid)
    get = token_fn(cust, user or actor)
    rid = secrets.token_hex(5)
    prev = None
    if resume_of:
        prev = st.get_run(cid, resume_of)
        rid = resume_of
    run = prev or {'id': rid, 'customer_id': cid, 'started': st.now(), 'option': cust['option'], 'tenant_id': cust.get('tenant_id'), 'tenant_name': '', 'ruleset': rules.RULESET_VERSION, 'facts': {}, 'checks': [], 'summary': {}, 'progress': {'done': 0, 'total': len(col.COLLECTORS)}}
    run.update({'status': 'running', 'error': ''})
    st.save_run(cid, run)
    ev = threading.Event()
    t = threading.Thread(target=_work, args=(cid, rid, get, actor, ev), daemon=True)
    JOBS[rid] = {'cancel': ev, 'thread': t}
    st.audit(cid, actor, 'collection_started' if not resume_of else 'collection_resumed', run=rid)
    t.start()
    return {'id': rid}


def cancel_run(cid, rid, actor):
    j = JOBS.get(rid)
    if j:
        j['cancel'].set()
    st.audit(cid, actor, 'collection_cancel_requested', run=rid)
    return {'ok': True}


def _work(cid, rid, get, actor, ev):
    run = st.get_run(cid, rid)
    try:
        g = Graph(get, cancelled=ev.is_set)
        facts = run['facts']
        g.facts = facts
        for i, (k, fn) in enumerate(col.COLLECTORS):
            if (facts.get(k) or {}).get('status') in ('ok', 'partial'):
                continue                                  # resumable: keep what was already collected
            if ev.is_set():
                raise Cancelled()
            facts[k] = col.run_one(k, fn, g)
            if k == 'org' and facts[k]['status'] == 'ok':
                run['tenant_name'] = facts[k]['data'].get('name')
                tid = facts[k]['data'].get('id', '').lower()
                bound = (st.get(cid).get('tenant_id') or '').lower()
                if bound and '.' not in bound and tid and tid != bound:
                    st.audit(cid, actor, 'tenant_mismatch', run=rid, found=tid)
                    run.update({'status': 'failed', 'error': 'The credential belongs to a different tenant than the one bound to this customer. Collection stopped.', 'facts': {}, 'finished': st.now()})
                    st.save_run(cid, run)
                    return
                if not bound or '.' in bound:
                    c = st.get(cid)
                    c['tenant_id'] = tid
                    st.put(c)
            run['progress'] = {'done': sum(1 for x in col.COLLECTORS if x[0] in facts), 'total': len(col.COLLECTORS), 'current': k}
            st.save_run(cid, run)
        _finish(cid, run)
        st.audit(cid, actor, 'collection_finished', run=rid, summary=run['summary']['total'])
    except Cancelled:
        run.update({'status': 'cancelled', 'finished': st.now()})
        _finish(cid, run, final=False)
        st.audit(cid, actor, 'collection_cancelled', run=rid)
    except Exception as e:
        traceback.print_exc()
        run.update({'status': 'failed', 'error': type(e).__name__ + ': ' + str(e)[:200], 'finished': st.now()})
        st.save_run(cid, run)
    finally:
        JOBS.pop(rid, None)


def _finish(cid, run, final=True):
    cust = st.get(cid)
    run['checks'] = rules.evaluate(run['facts'], tenant=run.get('tenant_id') or '', customer=cust['name'])
    cov = rules.coverage(run['checks'])
    run['summary'] = cov
    run['subsidiaries'] = rules.by_subsidiary(run['facts'])
    run['secure_score'] = (run['facts'].get('securescore') or {}).get('data') if (run['facts'].get('securescore') or {}).get('status') == 'ok' else None
    run['collectors'] = {k: {x: v.get(x) for x in ('status', 'collected_at', 'endpoint', 'http', 'error', 'truncated')} for k, v in run['facts'].items()}
    for c in run['checks']:
        c['evidence_ref'] = f"{run['id']}/{c['evidence_ref']}" if c['evidence_ref'] else ''
    if final:
        run.update({'status': 'completed' if all(v['status'] in ('ok', 'partial') for v in run['facts'].values()) else 'completed_with_gaps', 'finished': st.now()})
    st.save_run(cid, run)


# ---- analysis --------------------------------------------------------------
def drift(cid):
    rs = [r for r in st.runs(cid) if r['status'] in ('completed', 'completed_with_gaps')]
    if len(rs) < 2:
        return {'available': False, 'note': 'Drift needs at least two completed runs.'}
    new, old = st.get_run(cid, rs[0]['id']), st.get_run(cid, rs[1]['id'])
    om = {c['control_id']: c for c in old['checks']}
    ch = [{'control_id': c['control_id'], 'title': c['title'], 'was': om[c['control_id']]['result'], 'now': c['result']} for c in new['checks'] if c['control_id'] in om and om[c['control_id']]['result'] != c['result']]
    return {'available': True, 'current': new['id'], 'previous': old['id'], 'changes': ch}


def plan(run, owners):
    """30/60/90 prioritisation from severity and result only. Owners and due dates are supplied by people, never guessed."""
    order = {'High': 0, 'Medium': 1, 'Low': 2}
    gaps = sorted([c for c in run['checks'] if c['result'] == 'gap'], key=lambda c: (order.get(c['severity'], 3), c['control_id']))
    out = []
    for i, c in enumerate(gaps):
        w = 30 if c['severity'] == 'High' else 60 if c['severity'] == 'Medium' else 90
        o = owners.get(c['control_id'], {})
        out.append({'control_id': c['control_id'], 'title': c['title'], 'severity': c['severity'], 'window_days': w, 'recommendation': c['recommendation'], 'owner': o.get('owner', ''), 'due': o.get('due', ''), 'status': o.get('status', 'open')})
    return out


def set_owner(cid, actor, control_id, owner, due, status):
    if control_id not in cat.BY_ID:
        raise ValueError('Unknown control.')
    if due:
        dt.date.fromisoformat(due)
    o = st.sidecar(cid, 'remediation', {})
    o[control_id] = {'owner': str(owner)[:80], 'due': due, 'status': status if status in ('open', 'in_progress', 'done', 'accepted_risk') else 'open', 'by': actor, 'at': st.now()}
    st.save_sidecar(cid, 'remediation', o)
    st.audit(cid, actor, 'remediation_updated', control=control_id)
    return o[control_id]


TEST_KINDS = {'T1': 'Authorised user on a compliant laptop opens the finance document', 'T2': 'Same user on an unmanaged laptop is blocked or limited', 'T3': 'Subsidiary B user without approved access, and a guest download, are denied or visible in audit'}


def record_test(cid, actor, tid, outcome, evidence, window):
    """Practical validation (domain O). A test is evidence only when a person records what they ran and what they saw, and has authorisation to run it."""
    if tid not in TEST_KINDS:
        raise ValueError('Unknown test.')
    if outcome not in ('as_expected', 'not_as_expected', 'not_run'):
        raise ValueError('Outcome must be as_expected, not_as_expected or not_run.')
    if outcome != 'not_run' and len(str(evidence).strip()) < 10:
        raise ValueError('Describe what was done and observed (at least a sentence); a result without evidence is not recorded.')
    t = st.sidecar(cid, 'tests', {})
    t[tid] = {'title': TEST_KINDS[tid], 'outcome': outcome, 'evidence': str(evidence)[:1500], 'window': str(window)[:80], 'by': actor, 'at': st.now(), 'authorised_by_customer': True}
    st.save_sidecar(cid, 'tests', t)
    st.audit(cid, actor, 'test_recorded', test=tid, outcome=outcome)
    return t[tid]


# ---- exports ---------------------------------------------------------------
def export_xlsx(cid, rid):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment
    cust, run = st.get(cid), st.get_run(cid, rid)
    wb = Workbook()
    H = PatternFill('solid', fgColor='0A408B')

    def sheet(name, head, rows, first=False):
        ws = wb.active if first else wb.create_sheet()
        ws.title = name[:31]
        ws.append(head)
        for c in ws[1]:
            c.font, c.fill = Font(bold=True, color='FFFFFF'), H
        for r in rows:
            ws.append([(json.dumps(x, default=str) if isinstance(x, (list, dict)) else x) for x in r])
        for i, h in enumerate(head, 1):
            ws.column_dimensions[ws.cell(1, i).column_letter].width = min(60, max(12, len(str(h)) + 4))
        ws.freeze_panes = 'A2'
    cov = run['summary']['total']
    sheet('Summary', ['Item', 'Value'], [['Customer', cust['name']], ['Tenant', run.get('tenant_name') or run.get('tenant_id')], ['Run', run['id']], ['Collected', run.get('finished')], ['Rule set', run['ruleset']],
                                          ['Connection option', run['option']], ['Controls', cov['total']], ['Assessed', cov['assessed']], ['Passed', cov['passed']], ['Gaps', cov['gap']], ['Not assessed', cov['not_assessed']],
                                          ['Not applicable', cov['not_applicable']], ['Note', cov['note']],
                                          ['Microsoft Secure Score (Microsoft, separate from the above)', (f"{run['secure_score']['current']} of {run['secure_score']['max']}" if run.get('secure_score') else 'Not collected')]], first=True)
    sheet('Checks', ['Control', 'Domain', 'Title', 'Result', 'Evidence type', 'Severity', 'Observed', 'Numerator', 'Denominator', 'Expected', 'Source endpoint', 'Evidence ref', 'Timestamp', 'Window', 'Rule', 'Rule version', 'Impact', 'Recommendation', 'Limitations'],
          [[c['control_id'], c['domain_name'], c['title'], c['result'], c['evidence_type'], c['severity'], c['observed'], c['numerator'], c['denominator'], c['expected'], c['source_endpoint'], c['evidence_ref'], c['timestamp'], c['collection_window'], c['rule'],
            c['rule_version'], c['impact'], c['recommendation'], c['limitations']] for c in run['checks']])
    sheet('Affected objects', ['Control', 'Object', 'Total affected (list capped)'], [[c['control_id'], x, c['items_total']] for c in run['checks'] for x in c['items']])
    sheet('Subsidiaries', ['Subsidiary (companyName)', 'Users', 'Enabled members', 'Guests', 'MFA registered', 'MFA checked', 'Privileged'], [[s['subsidiary'], s['users'], s['enabled_members'], s['guests'], s['mfa_registered'], s['mfa_checked'], s['privileged']] for s in run['subsidiaries']])
    lic = next((c for c in run['checks'] if c['rule'] == 'lic_unassigned' and c.get('worksheet')), None)
    sheet('Licensing', ['SKU', 'Purchased', 'Consumed', 'Suspended', 'Warning'], [[w['part'], w['purchased'], w['consumed'], w['suspended'], w['warning']] for w in (lic or {}).get('worksheet', [])])
    sheet('Privileged access', ['Principal', 'Type', 'Role', 'Scope'], [[x['name'] or x['id'], x['type'], x['role'], x['scope']] for x in (run['facts'].get('role_assign') or {}).get('data', {}).get('items', []) if x['privileged']])
    sheet('Remediation 30-60-90', ['Control', 'Title', 'Severity', 'Window (days)', 'Recommendation', 'Owner', 'Due', 'Status'], [[p['control_id'], p['title'], p['severity'], p['window_days'], p['recommendation'], p['owner'], p['due'], p['status']] for p in plan(run, st.sidecar(cid, 'remediation', {}))])
    sheet('Collection health', ['Collector', 'Status', 'Endpoint', 'HTTP', 'Collected', 'Truncated', 'Error'], [[k, v['status'], v['endpoint'], v['http'], v['collected_at'], v['truncated'], v['error']] for k, v in run['collectors'].items()])
    sheet('Control catalogue', ['Control', 'Domain', 'Title', 'Status', 'Endpoint', 'Delegated', 'Application', 'Scopes', 'Roles', 'Admin consent', 'Licence', 'Period', 'Limitations', 'Fallback', 'Guidance', 'Guidance version'],
          [[c['id'], c['domain_name'], c['title'], c['status'], c['endpoint'], c['delegated'], c['application'], ', '.join(c['scopes']), ', '.join(c['roles']), c['admin_consent'], c['licence'], c['period'], c['limitations'], c['fallback'], c['guidance'],
            c['guidance_version']] for c in cat.CONTROLS])
    sheet('Practical tests', ['Test', 'Outcome', 'Evidence', 'Window', 'By', 'At'], [[k + ' ' + v['title'], v['outcome'], v['evidence'], v['window'], v['by'], v['at']] for k, v in st.sidecar(cid, 'tests', {}).items()])
    b = io.BytesIO()
    wb.save(b)
    return b.getvalue()


def export_pdf(cid, rid):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    cust, run = st.get(cid), st.get_run(cid, rid)
    ss = getSampleStyleSheet()
    h = ParagraphStyle('h', parent=ss['Heading2'], textColor=colors.HexColor('#0a408b'))
    small = ParagraphStyle('s', parent=ss['BodyText'], fontSize=8, leading=10)
    b = io.BytesIO()
    d = SimpleDocTemplate(b, pagesize=A4, leftMargin=36, rightMargin=36, topMargin=36, bottomMargin=36)
    cov = run['summary']['total']
    E = [Paragraph('Microsoft 365 Security, Governance and Audit Review', ss['Title']), Paragraph(f"{cust['name']} | tenant {run.get('tenant_name') or run.get('tenant_id')} | run {run['id']} | {run.get('finished', '')[:10]}", ss['BodyText']), Spacer(1, 8),
         Paragraph('Coverage and what it means', h), Paragraph(cov['note'] + ' Passed: %d. Gaps: %d. This is configuration evidence from read-only Microsoft Graph collection; it is not a penetration test and does not prove that every file or user is covered.' % (cov['passed'], cov['gap']), ss['BodyText'])]
    if run.get('secure_score'):
        E.append(Paragraph(f"Microsoft Secure Score (reported by Microsoft, not part of this review's coverage): {run['secure_score']['current']} of {run['secure_score']['max']}.", ss['BodyText']))
    rows = [['Domain', 'Controls', 'Passed', 'Gaps', 'Not assessed', 'N/A']] + [[v['name'], v['total'], v['passed'], v['gap'], v['not_assessed'], v['not_applicable']] for v in run['summary']['domains'].values()]
    t = Table(rows, repeatRows=1)
    t.setStyle(TableStyle([('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#0a408b')), ('TEXTCOLOR', (0, 0), (-1, 0), colors.white), ('GRID', (0, 0), (-1, -1), .3, colors.grey), ('FONTSIZE', (0, 0), (-1, -1), 8)]))
    E += [Spacer(1, 6), t, Paragraph('Priority gaps', h)]
    for c in [c for c in run['checks'] if c['result'] == 'gap'][:25]:
        E.append(Paragraph(f"<b>{c['control_id']} {c['title']}</b> ({c['severity']}): {c['observed']} <i>Recommendation:</i> {c['recommendation']}", small))
        E.append(Spacer(1, 3))
    E.append(Paragraph('Not assessed', h))
    na = [c for c in run['checks'] if c['result'] == 'not_assessed']
    E.append(Paragraph('These controls could not be evaluated (missing permission or licence, no collector in this release, or no test recorded). They are not passes: ' + '; '.join(f"{c['control_id']}" for c in na) + '.', small))
    d.build(E)
    return b.getvalue()


# ---- grounded chat ---------------------------------------------------------
def chat(cid, rid, question, history=None):
    """Answers only from this customer's run. Missing evidence is stated, never filled in."""
    cust, run = st.get(cid), st.get_run(cid, rid)
    ctx = {'customer': cust['name'], 'run': run['id'], 'ruleset': run['ruleset'], 'coverage': run['summary']['total'], 'subsidiaries': run['subsidiaries'][:30],
           'checks': [{k: c[k] for k in ('control_id', 'title', 'result', 'evidence_type', 'severity', 'observed', 'numerator', 'denominator', 'recommendation', 'evidence_ref')} for c in run['checks']],
           'collectors': run['collectors']}
    import ai_assist
    sys_p = ('You answer questions about one customer\'s Microsoft 365 assessment using ONLY the JSON below. Cite control ids and evidence_ref for every claim. If the data does not contain the answer, or a check is not_assessed, say what is missing instead of guessing. '
             'Never treat not_assessed as a pass. Do not mention other customers. Do not call this document search or retrieval.\n' + json.dumps(ctx, default=str)[:60000])
    msgs = [{'role': 'system', 'content': sys_p}] + [m for m in (history or [])[-6:] if m.get('role') in ('user', 'assistant')] + [{'role': 'user', 'content': str(question)[:1500]}]
    try:
        a, _ = ai_assist.chat(msgs, max_tokens=900)
    except LookupError:
        raise ValueError('AI Foundry is not configured, so the grounded chat is off. Everything else works.')
    return a
