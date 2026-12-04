"""Read-only Azure RBAC assignments at and above selected subscriptions."""
from re import fullmatch
from urllib.parse import urlsplit
from uuid import UUID

API_VERSION = '2022-04-01'
ARM = 'https://management.azure.com'
MAX_PAGES = 10
MAX_RECORDS = 10000


def _guid(value):
    if isinstance(value, str) and len(value) == 36:
        try:
            return str(UUID(value))
        except ValueError:
            pass
    return None


def _records(call, tenant, path, extra=''):
    url = f'{ARM}{path}?api-version={API_VERSION}{extra}'
    seen = set()
    records = []
    for _ in range(MAX_PAGES):
        if not isinstance(url, str):
            raise ValueError('Azure returned an invalid continuation link.')
        target = urlsplit(url)
        if (target.scheme != 'https' or target.netloc.lower() != 'management.azure.com'
                or target.path.lower() != path.lower() or target.fragment or url in seen):
            raise ValueError('Azure returned an out-of-scope continuation link.')
        seen.add(url)
        page = call('GET', url, None, tenant=tenant)
        if not isinstance(page, dict) or not isinstance(page.get('value'), list):
            raise ValueError('Azure returned an incomplete response.')
        records.extend(page['value'])
        if len(records) > MAX_RECORDS:
            raise ValueError('Azure result exceeds the assessment limit.')
        url = page.get('nextLink')
        if url in (None, ''):
            return records
    raise ValueError('Azure result requires more pages than this assessment supports.')


def _props(record):
    return record['properties'] if isinstance(record, dict) and isinstance(record.get('properties'), dict) else {}


def collect(selected, call):
    rows, sources, gaps = [], [], []
    cached = selected['tenant']
    for sub in selected['subscriptions']:
        scope = f'/subscriptions/{sub}'
        root = scope + '/providers/Microsoft.Authorization/'
        try:
            records = _records(call, cached, root + 'roleAssignments', '&%24filter=atScope%28%29')
        except ValueError:
            sources.append({'source': 'Azure RBAC assignments', 'subscription': sub, 'status': 'unavailable'})
            gaps.append(f'Role assignments could not be verified for {sub}. Check Reader permissions or retry.')
            continue
        source = {'source': 'Azure RBAC assignments', 'subscription': sub, 'status': 'available' if records else 'empty'}
        sources.append(source)
        if not records:
            continue
        role_lookup = {}
        try:
            definitions = _records(call, cached, root + 'roleDefinitions')
        except ValueError:
            definitions = []
        for definition in definitions:
            p = _props(definition)
            ident = _guid(str(definition.get('id', '')).rsplit('/', 1)[-1]) if p else None
            if ident and isinstance(p.get('roleName'), str) and p['roleName'].strip():
                role_lookup[ident] = (p['roleName'], p.get('type') or p.get('roleType'))
        unknown_role = unknown_principal = omitted = 0
        seen = set()
        for record in records:
            p = _props(record)
            origin = str(p.get('scope') or '').lower().rstrip('/') or ('/' if p.get('scope') == '/' else '')
            assigned = 'Direct' if origin == scope else 'Inherited' if (
                origin == '/' or fullmatch(r'/providers/microsoft\.management/managementgroups/[^/]+', origin)
            ) else None
            aid = _guid(str(record.get('id', '')).rsplit('/', 1)[-1]) if p else None
            if not assigned or not aid:
                omitted += 1
                continue
            if aid in seen:
                continue
            seen.add(aid)
            rid = _guid(str(p.get('roleDefinitionId') or '').rsplit('/', 1)[-1])
            principal = _guid(p.get('principalId'))
            role, role_type = role_lookup.get(rid, (None, None))
            ptype = p.get('principalType')
            if not role:
                unknown_role += 1
            if not principal or not isinstance(ptype, str) or not ptype.strip() or ptype.lower() == 'unknown':
                unknown_principal += 1
            rows.append({
                'subscription': sub, 'principal_type': ptype if isinstance(ptype, str) and ptype.strip() else 'Unknown',
                'principal_object_id': principal or 'Unavailable', 'role': role or 'Unresolved',
                'role_definition_id': rid or 'Unavailable', 'assignment': assigned,
                'assignment_scope': p['scope'], 'assignment_id': aid,
                'role_type': role_type if isinstance(role_type, str) else 'Unavailable',
                'created_at': p.get('createdOn'), 'updated_at': p.get('updatedOn'),
                'conditional_assignment': bool(p['condition']) if 'condition' in p else None,
                'condition_version': p.get('conditionVersion'),
            })
        if unknown_role or unknown_principal or omitted:
            source['status'] = 'partial'
            gaps.append(f'{sub}: {unknown_role} unresolved role names, {unknown_principal} incomplete '
                        f'principal records, {omitted} assignments omitted outside supported evidence scope.')
    gaps.append('Principal identities are Azure object IDs; display names and group members are not resolved. '
                'This is assignment inventory, not effective access. Resource-group/resource assignments, '
                'PIM eligibility, deny assignments and other access paths are not assessed.')
    statuses = {s['status'] for s in sources}
    status = ('unavailable' if statuses == {'unavailable'} else
              'partial' if statuses & {'unavailable', 'partial'} else 'available' if rows else 'empty')
    return rows, sources, gaps, status
