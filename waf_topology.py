"""Client landscape as a hub-and-spoke architecture diagram, built only from the read-only inventory the assessment already collected.
model(inv) -> dict; shapes(model) -> drawing primitives; svg(shapes) and draw_pdf(shapes, canvas) render the same picture."""
import html
import json
import re

SUBNET_RE = re.compile(r'(/subscriptions/[^"\\]+?/virtualnetworks/[^/"\\]+)/subnets/([^/"\\]+)', re.I)
HUB_SUBNETS = {'azurefirewallsubnet': 'Firewall', 'gatewaysubnet': 'Gateway', 'azurebastionsubnet': 'Bastion', 'azurefirewallmanagementsubnet': 'Firewall'}
KEY = [('microsoft.compute/virtualmachines', 'VM'), ('microsoft.web/sites', 'Web app'), ('microsoft.containerservice/managedclusters', 'AKS'),
       ('microsoft.sql/managedinstances', 'SQL MI'), ('microsoft.network/privateendpoints', 'Private endpoint'), ('microsoft.network/applicationgateways', 'App Gateway'),
       ('microsoft.network/loadbalancers', 'Load balancer'), ('microsoft.compute/virtualmachinescalesets', 'VMSS')]
PAAS = [('microsoft.sql/servers', 'SQL servers'), ('microsoft.sql/servers/databases', 'SQL databases'), ('microsoft.storage/storageaccounts', 'Storage accounts'),
        ('microsoft.keyvault/vaults', 'Key Vaults'), ('microsoft.web/sites', 'App Services'), ('microsoft.documentdb/databaseaccounts', 'Cosmos DB'),
        ('microsoft.cache/redis', 'Redis'), ('microsoft.recoveryservices/vaults', 'Backup vaults'), ('microsoft.operationalinsights/workspaces', 'Log Analytics')]


def _l(x):
    return str(x or '').lower()


def model(inv):
    by = {}
    for r in inv:
        by.setdefault(_l(r.get('type')), []).append(r)
    vnets = {}
    for v in by.get('microsoft.network/virtualnetworks', []):
        p = v.get('properties') or {}
        vnets[_l(v['id'])] = {'id': v['id'], 'name': v.get('name'), 'sub': v.get('subscriptionId') or '', 'location': v.get('location') or '',
                              'space': (p.get('addressSpace') or {}).get('addressPrefixes') or [],
                              'subnets': [{'name': s.get('name'), 'prefix': (s.get('properties') or {}).get('addressPrefix') or ','.join((s.get('properties') or {}).get('addressPrefixes') or []),
                                           'nsg': bool((s.get('properties') or {}).get('networkSecurityGroup')), 'udr': bool((s.get('properties') or {}).get('routeTable'))}
                                          for s in p.get('subnets') or []],
                              'peers': [{'to': _l((x.get('properties') or {}).get('remoteVirtualNetwork', {}).get('id')), 'state': (x.get('properties') or {}).get('peeringState') or '',
                                         'gw_transit': bool((x.get('properties') or {}).get('allowGatewayTransit')), 'use_remote_gw': bool((x.get('properties') or {}).get('useRemoteGateways'))}
                                        for x in p.get('virtualNetworkPeerings') or []],
                              'res': {}, 'roles': set(), 'hubsub': set(), 'items': []}
    nic_vnet = {}
    for n in by.get('microsoft.network/networkinterfaces', []):
        m = SUBNET_RE.search(json.dumps(n.get('properties') or {}))
        if m:
            nic_vnet[_l(n['id'])] = _l(m.group(1))
    for r in inv:
        t = _l(r.get('type'))
        if t in ('microsoft.network/virtualnetworks', 'microsoft.network/networkinterfaces') or '/' in t[t.find('/') + 1:]:
            continue
        found = {_l(m.group(1)) for m in SUBNET_RE.finditer(json.dumps(r.get('properties') or {}))}
        if t == 'microsoft.compute/virtualmachines':
            for ni in ((r.get('properties') or {}).get('networkProfile') or {}).get('networkInterfaces') or []:
                if _l(ni.get('id')) in nic_vnet:
                    found.add(nic_vnet[_l(ni['id'])])
        for vid in found:
            if vid in vnets:
                vnets[vid]['res'][t] = vnets[vid]['res'].get(t, 0) + 1
                if t == 'microsoft.network/azurefirewalls':
                    vnets[vid]['roles'].add('Firewall'); vnets[vid]['items'].append('Azure Firewall ' + str(r.get('name')))
                elif t == 'microsoft.network/virtualnetworkgateways':
                    vnets[vid]['roles'].add('Gateway'); vnets[vid]['items'].append('Gateway ' + str(r.get('name')))
                elif t == 'microsoft.network/bastionhosts':
                    vnets[vid]['roles'].add('Bastion'); vnets[vid]['items'].append('Bastion ' + str(r.get('name')))
    for v in vnets.values():
        for s in v['subnets']:
            role = HUB_SUBNETS.get(_l(s['name']))
            if role:
                v['hubsub'].add(role)
    # hub = the vnet carrying shared network services and the most peerings
    def score(v):
        return len(v['roles'] | v['hubsub']) * 4 + len(v['peers']) + sum(1 for o in vnets.values() for p in o['peers'] if p['to'] == _l(v['id']))
    ranked = sorted(vnets.values(), key=score, reverse=True)
    hub = ranked[0] if ranked and ((ranked[0]['roles'] | ranked[0]['hubsub']) and score(ranked[0]) > len(ranked[0]['roles'] | ranked[0]['hubsub']) * 4) else None
    if hub is None and ranked and len(ranked) > 1 and score(ranked[0]) >= 2:
        hub = ranked[0]
    hid = _l(hub['id']) if hub else None
    spokes, isolated = [], []
    for v in ranked:
        if v is hub:
            continue
        to_hub = [p for p in v['peers'] if p['to'] == hid] or [p for p in (hub['peers'] if hub else []) if p['to'] == _l(v['id'])]
        v['hub_state'] = to_hub[0]['state'] if to_hub else ''
        (spokes if to_hub else isolated).append(v)
    allsub = [s for v in vnets.values() for s in v['subnets'] if _l(s['name']) not in HUB_SUBNETS and _l(s['name']) != 'gatewaysubnet']
    paas = [(label, len(by.get(t, []))) for t, label in PAAS if by.get(t)]
    pips = by.get('microsoft.network/publicipaddresses', [])
    edge = [('Front Door / CDN', len(by.get('microsoft.cdn/profiles', [])) + len(by.get('microsoft.network/frontdoors', [])) + len(by.get('microsoft.network/frontdoorwebapplicationfirewallpolicies', [])) // 2),
            ('Application Gateway', len(by.get('microsoft.network/applicationgateways', []))), ('Public IPs', len(pips))]
    onprem = len(by.get('microsoft.network/virtualnetworkgateways', [])) + len(by.get('microsoft.network/localnetworkgateways', [])) + len(by.get('microsoft.network/expressroutecircuits', []))
    checks = []

    def chk(name, ok, detail=''):
        checks.append({'check': name, 'ok': bool(ok), 'detail': detail})
    chk('A hub virtual network with shared network services exists', hub is not None, hub['name'] if hub else 'No central virtual network found')
    chk('Central firewall (or NVA) in the hub', bool(hub and 'Firewall' in hub['roles']), '' if hub and 'Firewall' in hub['roles'] else 'No Azure Firewall in a hub network')
    chk('VPN or ExpressRoute gateway for on-premises', bool(hub and 'Gateway' in hub['roles']) or onprem > 0, '' if onprem else 'No gateway found')
    chk('Bastion for admin access', any('Bastion' in v['roles'] for v in vnets.values()), '')
    chk('Every spoke is peered to the hub', bool(hub) and not isolated and len(vnets) > 1, f'{len(isolated)} network(s) not peered to the hub' if isolated else '')
    chk('All peerings are Connected', all(p['state'] == 'Connected' for v in vnets.values() for p in v['peers']), '')
    chk('Every workload subnet has an NSG', bool(allsub) and all(s['nsg'] for s in allsub), f"{sum(1 for s in allsub if not s['nsg'])} of {len(allsub)} subnets have none")
    chk('Spoke traffic is routed through the firewall (route tables on subnets)', bool(allsub) and sum(1 for s in allsub if s['udr']) >= len(allsub) / 2, f"{sum(1 for s in allsub if s['udr'])} of {len(allsub)} subnets have a route table")
    chk('Private DNS zones for private endpoints', bool(by.get('microsoft.network/privatednszones')), '')
    spaces = [a for v in vnets.values() for a in v['space']]
    chk('No overlapping address spaces', len(spaces) == len(set(spaces)), '')
    state = 'none'
    if hub and spokes:
        state = 'hub-and-spoke' if all(c['ok'] for c in checks[:5]) else 'partial'
    elif hub:
        state = 'hub-only'
    return {'state': state, 'hub': hub, 'spokes': spokes, 'isolated': isolated, 'vnets': len(vnets), 'paas': paas, 'edge': edge, 'onprem': onprem, 'checks': checks,
            'subs': sorted({v['sub'] for v in vnets.values()})}


def _clean(m):
    """JSON-safe copy (sets to lists) for saving with the result."""
    def v(x):
        x = dict(x)
        x['roles'] = sorted(x['roles']); x['hubsub'] = sorted(x['hubsub'])
        return x
    return {**m, 'hub': v(m['hub']) if m['hub'] else None, 'spokes': [v(x) for x in m['spokes']], 'isolated': [v(x) for x in m['isolated']]}


W, H = 1000, 640
NAVY, BLUE, GREEN, RED, AMB, GREY = '#0b2545', '#1f6fb2', '#1e8449', '#c0392b', '#d68910', '#5b6b7f'


def _vlines(v, sub=True):
    out = [f"{v['name']}", f"{', '.join(v['space'][:2])} · {v['location']}"]
    if sub:
        n = len(v['subnets'])
        ns = sum(1 for s in v['subnets'] if s['nsg'])
        out.append(f'{n} subnets, {ns} with NSG')
        parts = [f'{c} {lbl}' for t, lbl in KEY for c in [v['res'].get(t, 0)] if c]
        out.append(', '.join(parts[:3]) if parts else 'no workload resources')
    return out


def shapes(mm):
    S = []
    rect = lambda x, y, w, h, fill='#ffffff', stroke=NAVY, dash=False, sw=1.2: S.append({'k': 'rect', 'x': x, 'y': y, 'w': w, 'h': h, 'fill': fill, 'stroke': stroke, 'dash': dash, 'sw': sw})
    text = lambda x, y, s, size=10, bold=False, color=NAVY, anchor='start': S.append({'k': 'text', 'x': x, 'y': y, 's': str(s), 'size': size, 'bold': bold, 'color': color, 'anchor': anchor})
    line = lambda x1, y1, x2, y2, color=BLUE, sw=2, dash=False: S.append({'k': 'line', 'x1': x1, 'y1': y1, 'x2': x2, 'y2': y2, 'color': color, 'sw': sw, 'dash': dash})
    hub, spokes, iso = mm['hub'], mm['spokes'], mm['isolated']
    # Internet and edge
    rect(330, 8, 340, 52, '#eaf2fb', BLUE)
    text(500, 26, 'Internet and edge', 11, True, BLUE, 'middle')
    text(500, 46, '   |   '.join(f'{n}: {c}' for n, c in mm['edge']), 9, False, NAVY, 'middle')
    line(500, 60, 500, 112, BLUE, 2, True)
    # On-premises
    rect(10, 150, 150, 110, '#f4f6f9', GREY, mm['onprem'] == 0)
    text(85, 174, 'On-premises', 11, True, NAVY, 'middle')
    text(85, 196, 'VPN / ExpressRoute gateways:' if mm['onprem'] else 'No VPN or ExpressRoute', 8.5, False, GREY, 'middle')
    text(85, 210, str(mm['onprem']) if mm['onprem'] else 'gateway found in Azure', 8.5, False, GREEN if mm['onprem'] else RED, 'middle')
    # Hub
    if hub:
        rect(210, 112, 520, 210, '#e9f6ee', GREEN, False, 2.2)
        text(470, 134, 'HUB  ' + str(hub['name']), 13, True, GREEN, 'middle')
        text(470, 150, f"{', '.join(hub['space'][:2])} · {hub['location']}", 9, False, GREY, 'middle')
        roles = [('Firewall', 'Azure Firewall'), ('Gateway', 'VPN / ExpressRoute gateway'), ('Bastion', 'Azure Bastion')]
        for i, (r, lbl) in enumerate(roles):
            x = 230 + i * 165
            ok = r in hub['roles']
            rect(x, 168, 155, 56, '#ffffff' if ok else '#fdecea', GREEN if ok else RED, not ok)
            text(x + 77, 192, lbl, 9.5, True, NAVY, 'middle')
            text(x + 77, 210, 'present' if ok else 'not in hub', 9, False, GREEN if ok else RED, 'middle')
        text(230, 248, 'Shared services: ' + (', '.join(hub['items'][:3]) or 'none detected'), 9, False, NAVY)
        n = len(hub['subnets'])
        text(230, 266, f"{n} subnets, {sum(1 for s in hub['subnets'] if s['nsg'])} with NSG · route tables on {sum(1 for s in hub['subnets'] if s['udr'])}", 9, False, GREY)
        text(230, 284, 'Resources in hub: ' + (', '.join(f"{c} {l}" for t, l in KEY for c in [hub['res'].get(t, 0)] if c) or 'none'), 9, False, GREY)
        text(230, 302, 'Gateway transit on peerings: ' + ('yes' if any(p['gw_transit'] for p in hub['peers']) else 'not enabled'), 9, False, GREY)
        line(160, 205, 210, 205, GREEN if mm['onprem'] else RED, 2.5, not mm['onprem'])
    else:
        rect(210, 112, 520, 210, '#fdecea', RED, True, 2)
        text(470, 190, 'No hub network detected', 15, True, RED, 'middle')
        text(470, 212, 'No virtual network carries shared firewall, gateway or bastion services', 9.5, False, NAVY, 'middle')
        text(470, 230, 'with peerings to the others. See the target design on the next page.', 9.5, False, NAVY, 'middle')
    # Spokes
    pool = [(v, True) for v in spokes] + [(v, False) for v in iso]
    shown = pool[:6]
    if pool:
        n = len(shown)
        bw = min(190, (760 - (n - 1) * 12) / n)
        total = n * bw + (n - 1) * 12
        x0 = 10 + (760 - total) / 2
        for i, (v, peered) in enumerate(shown):
            x = x0 + i * (bw + 12)
            ok = peered and v.get('hub_state') in ('Connected', '')
            col = GREEN if ok else RED
            rect(x, 372, bw, 120, '#f2f7fd' if peered else '#fdecea', BLUE if peered else RED, not peered, 1.6)
            lines = _vlines(v)
            text(x + bw / 2, 390, 'SPOKE' if peered else 'NOT PEERED TO HUB', 8, True, col, 'middle')
            for j, ln in enumerate(lines):
                text(x + bw / 2, 406 + j * 15, (ln[:34] + '..') if len(ln) > 36 else ln, 8.8 if j else 10.5, j == 0, NAVY if j == 0 else GREY, 'middle')
            line(x + bw / 2, 372, 470 if hub else x + bw / 2, 322 if hub else 322, col if hub else RED, 2, not peered or not hub)
            if hub and peered and v.get('hub_state'):
                text(x + bw / 2, 366, v['hub_state'], 7.5, False, col, 'middle')
        if len(pool) > 6:
            text(500, 508, f'+ {len(pool) - 6} more virtual networks (see the table)', 9.5, True, GREY, 'middle')
    # PaaS strip
    rect(10, 524, 760, 104, '#fff8e8', AMB)
    text(20, 542, 'Platform services outside the virtual networks (reached over public or private endpoints)', 10, True, AMB)
    for i, (lbl, c) in enumerate(mm['paas'][:8]):
        x, y = 20 + (i % 4) * 185, 556 + (i // 4) * 34
        rect(x, y, 175, 28, '#ffffff', AMB)
        text(x + 87, y + 18, f'{lbl}: {c}', 9.5, False, NAVY, 'middle')
    if not mm['paas']:
        text(20, 566, 'None found', 9.5, False, GREY)
    # Verdict and checks
    rect(780, 8, 212, 620, '#f7f9fc', NAVY)
    st = {'hub-and-spoke': ('Hub-and-spoke in place', GREEN), 'partial': ('Hub-and-spoke partly in place', AMB), 'hub-only': ('Hub found, no spokes peered', AMB), 'none': ('No hub-and-spoke design', RED)}[mm['state']]
    text(886, 30, 'Landing zone network', 11, True, NAVY, 'middle')
    text(886, 50, st[0], 10, True, st[1], 'middle')
    y = 74
    for c in mm['checks']:
        text(790, y, 'YES' if c['ok'] else 'NO', 8.5, True, GREEN if c['ok'] else RED)
        words, cur, rows = c['check'].split(), '', []
        for w in words:
            if len(cur) + len(w) > 30:
                rows.append(cur); cur = w
            else:
                cur = (cur + ' ' + w).strip()
        rows.append(cur)
        for k, rw in enumerate(rows):
            text(820, y + k * 11, rw, 8, False, NAVY)
        if c['detail'] and not c['ok']:
            text(820, y + len(rows) * 11, c['detail'][:36], 7.2, False, RED)
            y += 11
        y += len(rows) * 11 + 14
    return S


def target_shapes():
    """The recommended target: a generic hub-and-spoke landing zone, drawn when the customer's network falls short."""
    S = []
    rect = lambda x, y, w, h, fill='#ffffff', stroke=NAVY, dash=False, sw=1.2: S.append({'k': 'rect', 'x': x, 'y': y, 'w': w, 'h': h, 'fill': fill, 'stroke': stroke, 'dash': dash, 'sw': sw})
    text = lambda x, y, s, size=10, bold=False, color=NAVY, anchor='middle': S.append({'k': 'text', 'x': x, 'y': y, 's': s, 'size': size, 'bold': bold, 'color': color, 'anchor': anchor})
    line = lambda x1, y1, x2, y2, color=BLUE, sw=2, dash=False: S.append({'k': 'line', 'x1': x1, 'y1': y1, 'x2': x2, 'y2': y2, 'color': color, 'sw': sw, 'dash': dash})
    rect(380, 8, 240, 44, '#eaf2fb', BLUE); text(500, 26, 'Internet', 11, True, BLUE); text(500, 43, 'Front Door + WAF / Application Gateway', 8.5)
    line(500, 52, 500, 100, BLUE, 2)
    rect(20, 140, 150, 100, '#f4f6f9', GREY); text(95, 170, 'On-premises', 11, True); text(95, 190, 'VPN or ExpressRoute', 8.5, False, GREY)
    rect(200, 100, 600, 190, '#e9f6ee', GREEN, False, 2.2)
    text(500, 124, 'HUB virtual network (connectivity subscription)', 12, True, GREEN)
    for i, (a, b) in enumerate([('Azure Firewall', 'inspect all spoke and Internet traffic'), ('VPN / ExpressRoute gateway', 'on-premises link'), ('Azure Bastion', 'admin access, no public RDP/SSH'), ('Private DNS', 'zones for private endpoints'), ('Monitoring', 'Log Analytics, Defender, policy')]):
        x = 215 + (i % 3) * 195
        y = 142 + (i // 3) * 68
        rect(x, y, 185, 56, '#ffffff', GREEN); text(x + 92, y + 24, a, 9.5, True); text(x + 92, y + 42, b, 7.8, False, GREY)
    line(170, 190, 200, 190, GREEN, 2.5)
    names = [('Production spoke', 'NSG on every subnet, route table to firewall'), ('Non-production spoke', 'cheaper SKUs, auto shutdown'), ('Data spoke', 'private endpoints for SQL, storage'), ('Shared services spoke', 'AD DS, DevOps agents')]
    for i, (a, b) in enumerate(names):
        x = 40 + i * 235
        rect(x, 360, 215, 90, '#f2f7fd', BLUE, False, 1.6); text(x + 107, 382, 'SPOKE', 8, True, BLUE); text(x + 107, 402, a, 10.5, True); text(x + 107, 422, b, 8, False, GREY)
        text(x + 107, 440, 'own subscription + tags + policy', 8, False, GREY)
        line(x + 107, 360, 500, 290, GREEN, 2)
    rect(40, 480, 920, 120, '#fff8e8', AMB)
    text(500, 502, 'Rules that make it work', 11, True, AMB)
    for i, t in enumerate(['Peer every spoke to the hub; spokes never peer to each other', 'Force 0.0.0.0/0 from spoke subnets to the hub firewall (UDR)', 'Non-overlapping address plan, one /16 per spoke', 'Azure Policy at management-group level: tags, regions, SKUs, diagnostics',
                           'Public IPs only on Front Door, Application Gateway and the firewall', 'Backup and diagnostic settings enforced by policy']):
        text(60 + (i % 2) * 460, 530 + (i // 2) * 22, '- ' + t, 9, False, NAVY, 'start')
    return S


def svg(S, w=W, h=H):
    out = [f'<svg viewBox="0 0 {w} {h}" xmlns="http://www.w3.org/2000/svg" style="width:100%;height:auto;background:#fff;border:1px solid #c9d3df;border-radius:6px" font-family="Segoe UI,Arial,sans-serif">']
    for s in S:
        if s['k'] == 'rect':
            out.append(f'<rect x="{s["x"]}" y="{s["y"]}" width="{s["w"]}" height="{s["h"]}" rx="7" fill="{s["fill"]}" stroke="{s["stroke"]}" stroke-width="{s["sw"]}"' + (' stroke-dasharray="6 4"' if s['dash'] else '') + '/>')
        elif s['k'] == 'line':
            out.append(f'<line x1="{s["x1"]}" y1="{s["y1"]}" x2="{s["x2"]}" y2="{s["y2"]}" stroke="{s["color"]}" stroke-width="{s["sw"]}"' + (' stroke-dasharray="6 4"' if s['dash'] else '') + '/>')
        else:
            out.append(f'<text x="{s["x"]}" y="{s["y"]}" font-size="{s["size"]}" fill="{s["color"]}" text-anchor="{s["anchor"]}"' + (' font-weight="700"' if s['bold'] else '') + f'>{html.escape(s["s"])}</text>')
    return ''.join(out) + '</svg>'


def draw_pdf(S, width, w=W, h=H):
    """reportlab Drawing scaled to `width` points."""
    from reportlab.graphics.shapes import Drawing, Line, Rect, String
    from reportlab.lib import colors
    k = width / w
    d = Drawing(width, h * k)
    for s in S:
        if s['k'] == 'rect':
            r = Rect(s['x'] * k, (h - s['y'] - s['h']) * k, s['w'] * k, s['h'] * k, rx=5, ry=5, fillColor=colors.HexColor(s['fill']), strokeColor=colors.HexColor(s['stroke']), strokeWidth=s['sw'] * k)
            if s['dash']:
                r.strokeDashArray = [5, 3]
            d.add(r)
        elif s['k'] == 'line':
            ln = Line(s['x1'] * k, (h - s['y1']) * k, s['x2'] * k, (h - s['y2']) * k, strokeColor=colors.HexColor(s['color']), strokeWidth=s['sw'] * k)
            if s['dash']:
                ln.strokeDashArray = [5, 3]
            d.add(ln)
        else:
            st = String(s['x'] * k, (h - s['y']) * k, s['s'], fontName='Helvetica-Bold' if s['bold'] else 'Helvetica', fontSize=s['size'] * k * 1.0, fillColor=colors.HexColor(s['color']))
            st.textAnchor = s['anchor']
            d.add(st)
    return d
