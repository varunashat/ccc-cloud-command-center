"""Charts for the Well-Architected PDF, drawn with reportlab graphics (no image files, vector and crisp when printed).
Colours: validated categorical order for identity, one blue ramp for magnitude, red/amber/grey for severity."""
import math

from reportlab.graphics.shapes import Circle, Drawing, Group, Line, Polygon, Rect, String, Wedge
from reportlab.lib import colors

INK, MUTED, GRID = colors.HexColor('#1f2933'), colors.HexColor('#5b6b7f'), colors.HexColor('#dfe6ee')
CAT = [colors.HexColor(h) for h in ('#257de0', '#f47230', '#00b894', '#f2a600', '#ee7fac', '#008a17', '#6a4ce2', '#ec4647')]
OTHER = colors.HexColor('#9aa7b5')
SEV = {'High': colors.HexColor('#c0392b'), 'Medium': colors.HexColor('#e0a526'), 'Low': colors.HexColor('#8fa3b8')}
RAMP = [colors.HexColor(h) for h in ('#d6e6f8', '#9cc4ee', '#5a9ee6', '#257de0', '#1558a8')]
GOOD, WARN, BAD = colors.HexColor('#1e8449'), colors.HexColor('#d68910'), colors.HexColor('#c0392b')


def _money(v, cur=''):
    return f"{cur + ' ' if cur else ''}{v:,.0f}"


FONT, FONTB = 'Helvetica', 'Helvetica-Bold'


def use_font(regular, bold):
    global FONT, FONTB
    FONT, FONTB = regular, bold


def _s(d, x, y, t, size=7.5, color=INK, anchor='start', bold=False):
    d.add(String(x, y, str(t), fontSize=size, fillColor=color, textAnchor=anchor, fontName=FONTB if bold else FONT))


def _fit(t, n):
    t = str(t)
    return t if len(t) <= n else t[:n - 1] + '…'


def pie(title, data, w=380, h=190, cur='', colors_=None, total_label='Total'):
    """data = [(label, value)], donut with a value legend. Slices keep their colour per label order."""
    d = Drawing(w, h)
    data = [(a, b) for a, b in data if b and b > 0]
    _s(d, 0, h - 10, title, 9.5, INK, bold=True)
    if not data:
        _s(d, 0, h - 40, 'No data', 8, MUTED)
        return d
    tot = sum(b for _, b in data)
    r = min(66, (h - 30) / 2)
    cx, cy = r + 12, (h - 22) / 2
    ang = 90.0
    pal = colors_ or CAT
    for i, (a, b) in enumerate(data):
        sweep = 360.0 * b / tot
        col = pal[i % len(pal)] if i < 8 else OTHER
        if sweep >= 359.9:
            d.add(Circle(cx, cy, r, fillColor=col, strokeColor=colors.white, strokeWidth=1.4))
        elif sweep > 0.05:
            d.add(Wedge(cx, cy, r, ang - sweep, ang, fillColor=col, strokeColor=colors.white, strokeWidth=1.4))
        ang -= sweep
    d.add(Circle(cx, cy, r * 0.56, fillColor=colors.white, strokeColor=colors.white))
    _s(d, cx, cy + 2, _money(tot), 10, INK, 'middle', True)
    _s(d, cx, cy - 9, total_label + (' ' + cur if cur else ''), 6.5, MUTED, 'middle')
    y = h - 32
    for i, (a, b) in enumerate(data[:10]):
        d.add(Rect(r * 2 + 34, y - 1.5, 8, 8, fillColor=pal[i % len(pal)] if i < 8 else OTHER, strokeColor=None))
        _s(d, r * 2 + 47, y, _fit(a, 30), 7.4)
        _s(d, w - 4, y, f"{_money(b)}  ({100 * b / tot:.0f}%)", 7.4, INK, 'end')
        y -= 14.5
    return d


def hbar(title, data, w=380, h=190, cur='', color=None, fmt=None):
    """Horizontal bars, one hue, labelled with the value at the end. data = [(label, value)]."""
    d = Drawing(w, h)
    _s(d, 0, h - 10, title, 9.5, INK, bold=True)
    data = [(a, b) for a, b in data if b is not None][:10]
    if not data:
        _s(d, 0, h - 40, 'No data', 8, MUTED)
        return d
    mx = max(b for _, b in data) or 1
    lab = int(w * 0.56) if w > 300 else 150
    n = len(data)
    bh = min(14, (h - 34) / n - 5)
    y = h - 34
    for a, b in data:
        _s(d, 0, y + 2, _fit(a, int(lab / 3.5)), 7.2)
        bw = max(1.5, (w - lab - 62) * b / mx)
        d.add(Rect(lab, y, bw, bh, fillColor=color or CAT[0], strokeColor=None))
        _s(d, lab + bw + 4, y + 2, fmt(b) if fmt else _money(b), 7.2, INK)
        y -= bh + 5
    return d


def stacked_pillars(sev_by_pillar, scores, w=520, h=170):
    """One row per pillar: score pill, then a stacked bar of High / Medium / Low findings."""
    rows = list(sev_by_pillar.items())
    bh = 13
    h = 34 + (bh + 6) * len(rows) + 16
    d = Drawing(w, h)
    _s(d, 0, h - 10, 'Findings by pillar and severity', 9.5, INK, bold=True)
    mx = max((sum(v.values()) for _, v in rows), default=1) or 1
    y = h - 36
    for p, v in rows:
        sc = scores.get(p)
        _s(d, 0, y + 3, p, 7.8)
        if sc is not None:
            col = GOOD if sc >= 80 else (WARN if sc >= 60 else BAD)
            d.add(Rect(130, y, 38, bh, fillColor=col, strokeColor=None, rx=4, ry=4))
            _s(d, 149, y + 3, f'{sc}/100', 7.2, colors.white, 'middle', True)
        x = 178
        for k in ('High', 'Medium', 'Low'):
            n = v.get(k, 0)
            if n:
                bw = (w - 178 - 70) * n / mx
                d.add(Rect(x, y, max(bw - 1.5, 1), bh, fillColor=SEV[k], strokeColor=None))
                if bw > 16:
                    _s(d, x + bw / 2 - .7, y + 3, n, 7, colors.white if k != 'Medium' else INK, 'middle', True)
                x += bw
        _s(d, x + 5, y + 3, f"{sum(v.values())} total", 7.2, MUTED)
        y -= bh + 6
    lx = 178
    for k in ('High', 'Medium', 'Low'):
        d.add(Rect(lx, 4, 8, 8, fillColor=SEV[k], strokeColor=None))
        _s(d, lx + 12, 5, k, 7.2)
        lx += 52
    return d


def saving_vs_spend(spend, saving, cur='USD', w=520, h=86):
    d = Drawing(w, h)
    _s(d, 0, h - 10, f'Monthly spend and what could be saved ({cur})', 9.5, INK, bold=True)
    if not spend:
        return d
    full = w - 120
    keep = max(0, spend - saving)
    d.add(Rect(0, 22, full * keep / spend, 22, fillColor=CAT[0], strokeColor=None))
    d.add(Rect(full * keep / spend + 1.5, 22, full * saving / spend - 1.5, 22, fillColor=CAT[2], strokeColor=None))
    _s(d, 6, 30, f'Would still spend {_money(keep)}', 8, colors.white, bold=True)
    if full * saving / spend > 120:
        _s(d, full * keep / spend + 8, 30, f'Save {_money(saving)}', 8, colors.white, bold=True)
    else:
        _s(d, full + 6, 30, f'Save {_money(saving)}', 8, INK, bold=True)
    _s(d, 0, 6, f'Current spend {_money(spend)} per 30 days; estimated saving {100 * saving / spend:.0f}% of spend. Savings overlap and are estimates.', 7.2, MUTED)
    return d


def idle_bars(buckets, cur='USD', w=380, h=150):
    d = Drawing(w, h)
    _s(d, 0, h - 10, 'Unused resources by how long they have been idle', 9.5, INK, bold=True)
    mx = max((b['saving'] for b in buckets), default=0) or 1
    y = h - 36
    for i, b in enumerate(buckets):
        _s(d, 0, y + 3, b['name'], 7.4)
        bw = max(1.5, (w - 230) * b['saving'] / mx)
        d.add(Rect(112, y, bw, 15, fillColor=RAMP[min(4, max(0, 4 - i))], strokeColor=None))
        _s(d, 112 + bw + 5, y + 3, f"{b['count']} resources, save {_money(b['saving'])}/month", 7.2, INK)
        y -= 21
    return d


def score_gauges(scores, w=520, h=100):
    d = Drawing(w, h)
    n = max(1, len(scores))
    cw = w / n
    for i, (p, sc) in enumerate(scores.items()):
        cx = i * cw + cw / 2
        col = GOOD if sc >= 80 else (WARN if sc >= 60 else BAD)
        d.add(Wedge(cx, 44, 34, 0, 180, fillColor=GRID, strokeColor=None))
        if sc >= 100:
            d.add(Wedge(cx, 44, 34, 0, 180, fillColor=col, strokeColor=None))
        elif sc > 0:
            d.add(Wedge(cx, 44, 34, 180 - 180 * sc / 100.0, 180, fillColor=col, strokeColor=None))
        d.add(Wedge(cx, 44, 21, 0, 180, fillColor=colors.white, strokeColor=None))
        _s(d, cx, 46, sc, 13, INK, 'middle', True)
        _s(d, cx, 8, _fit({'Operational Excellence': 'Operations', 'Performance Efficiency': 'Performance', 'Cost Optimization': 'Cost'}.get(p, p), 18), 7.8, INK, 'middle')
        _s(d, cx, 80 - 14, '', 6)
    return d


# ----------------------------------------------------------------------------- network flow diagram
HOP = {'client': ('#e8f1fb', '#257de0'), 'subnet': ('#eef2f7', '#5b6b7f'), 'nsg': ('#e3f5ea', '#1e8449'), 'warn': ('#fdecea', '#c0392b'), 'udr': ('#fff4dc', '#d68910'),
       'firewall': ('#e3f5ea', '#1e8449'), 'peering': ('#eef2f7', '#5b6b7f'), 'pe': ('#e3f5ea', '#1e8449'), 'target': ('#e8f1fb', '#1558a8'), 'internet': ('#fdecea', '#c0392b'),
       'nat': ('#fff4dc', '#d68910'), 'svc': ('#fff4dc', '#d68910'), 'public': ('#fdecea', '#c0392b'), 'blocked': ('#fdecea', '#c0392b'), 'dns': ('#eef2f7', '#5b6b7f')}


def _wrap(t, n):
    words, lines, cur = str(t).split(), [], ''
    for w_ in words:
        if len(cur) + len(w_) + 1 > n and cur:
            lines.append(cur)
            cur = w_
        else:
            cur = (cur + ' ' + w_).strip()
    if cur:
        lines.append(cur)
    return lines[:4]


def flow(f, w=760):
    """Left to right path: client, subnet, controls, target. Colour = control (green protective, amber partial, red exposure)."""
    hops = f['hops']
    n = max(1, len(hops))
    gap = 14
    bw = (w - gap * (n - 1)) / n
    h = 92
    d = Drawing(w, h)
    for i, hp in enumerate(hops):
        x = i * (bw + gap)
        fill, line = HOP.get(hp['k'], HOP['subnet'])
        d.add(Rect(x, 12, bw, h - 14, fillColor=colors.HexColor(fill), strokeColor=colors.HexColor(line), strokeWidth=1, rx=5, ry=5))
        cw = max(10, int(bw / 4.1))
        y = h - 12
        for ln in _wrap(hp['t'], cw):
            _s(d, x + 4, y, ln, 6.6, INK, bold=True)
            y -= 8
        for ln in _wrap(hp.get('s', ''), int(bw / 3.4))[:4]:
            _s(d, x + 4, y - 1, ln, 5.8, MUTED)
            y -= 7
        if i < n - 1:
            ax = x + bw
            ay = 12 + (h - 14) / 2
            d.add(Line(ax, ay, ax + gap - 3, ay, strokeColor=MUTED, strokeWidth=1.2))
            d.add(Polygon([ax + gap - 3, ay + 3, ax + gap, ay, ax + gap - 3, ay - 3], fillColor=MUTED, strokeColor=None))
    col = BAD if f['risk'] == 'High' else (WARN if f['risk'] == 'Medium' else GOOD)
    d.add(Rect(0, 0, 8, 8, fillColor=col, strokeColor=None))
    _s(d, 12, 1, f"{f['verdict']}  ·  {f['path']}", 7.4, col, bold=True)
    return d


ST_FILL = {'ok': ('#e3f5ea', '#1e8449'), 'mid': ('#fff4dc', '#d68910'), 'bad': ('#fdecea', '#c0392b')}


def per_ids(per, c):
    return {b['id'] for b in per.get(c, [])}


def architecture(dg, w=760):
    """Layered end-to-end map: Internet / on-premises -> edge -> compute -> data and AI, with egress at the bottom.
    Box colour = exposure (green private, amber partly public or edge, red directly public). Arrow label = traffic and how many are private or public."""
    cols = {1: 'Edge and entry', 2: 'Compute', 3: 'Data, secrets and AI'}
    boxes = dg['boxes']
    per = {c: [b for b in boxes if b['col'] == c] for c in cols}
    rows = max([len(v) for v in per.values()] + [1])
    bh, gy = 26, 8
    top = 48
    h = top + rows * (bh + gy) + 52 + 14
    d = Drawing(w, h)
    cw, bw = w * 0.20, w * 0.20
    xs = {0: 2, 1: w * 0.24, 2: w * 0.50, 3: w * 0.78 - 4}
    pos = {}
    d.add(Rect(xs[0], h - top - 2 * (bh + gy) - 6, w * 0.15, 2 * (bh + gy) + 2, fillColor=colors.HexColor('#eef2f7'), strokeColor=colors.HexColor('#5b6b7f'), rx=6, ry=6))
    _s(d, xs[0] + 6, h - top - 14, 'Internet', 8, INK, bold=True)
    _s(d, xs[0] + 6, h - top - 24, 'users, partners, APIs', 6, MUTED)
    pos['net'] = (xs[0] + w * 0.15, h - top - (bh + gy))
    if dg.get('onprem'):
        d.add(Rect(xs[0], h - top - 5 * (bh + gy), w * 0.15, bh + 4, fillColor=colors.HexColor('#eef2f7'), strokeColor=colors.HexColor('#5b6b7f'), rx=6, ry=6))
        _s(d, xs[0] + 6, h - top - 5 * (bh + gy) + 12, 'On-premises', 8, INK, bold=True)
        pos['onp'] = (xs[0] + w * 0.15, h - top - 5 * (bh + gy) + 14)
    for c, lab in cols.items():
        _s(d, xs[c], h - 14, lab.upper(), 7, MUTED, bold=True)
        for i, b in enumerate(per[c]):
            y = h - top - (i + 1) * (bh + gy) + gy
            fill, line = ST_FILL[b['state']]
            d.add(Rect(xs[c], y, bw, bh, fillColor=colors.HexColor(fill), strokeColor=colors.HexColor(line), strokeWidth=1, rx=4, ry=4))
            _s(d, xs[c] + 5, y + bh - 10, _fit(b['label'], 30), 6.8, INK, bold=True)
            sub = f"{b['n']} total" + (f", {b['pub']} public" if b['pub'] else '') + (f", {b['res']} restricted" if b['res'] else '')
            _s(d, xs[c] + 5, y + 5, sub, 6, MUTED)
            pos[b['id']] = (xs[c], y + bh / 2, xs[c] + bw)
    lanes = {}
    ecol = {'ok': GOOD, 'mid': WARN, 'bad': BAD, 'warn': WARN}
    for e in dg['edges']:
        a, b = pos.get(e['a']), pos.get(e['b'])
        if not a or not b:
            continue
        x1, y1 = (a[0], a[1]) if e['a'] in ('net', 'onp') else (a[2], a[1])
        x2, y2 = b[0], b[1]
        col = ecol.get(e['state'], MUTED)
        if e['a'] in ('net', 'onp') and e['b'] not in per_ids(per, 1):
            lane = h - top + 2 + 5 * lanes.setdefault(e['a'], 0) if e['a'] == 'net' else 40
            lanes[e['a']] += 1
            xm = x2 - 12 - 7 * (lanes[e['a']] - 1)
            for (ax, ay, bx, by_) in ((x1, y1, x1 + 6, y1), (x1 + 6, y1, x1 + 6, lane), (x1 + 6, lane, xm, lane), (xm, lane, xm, y2), (xm, y2, x2, y2)):
                d.add(Line(ax, ay, bx, by_, strokeColor=col, strokeWidth=1.2))
            d.add(Polygon([x2, y2, x2 - 5, y2 + 2.5, x2 - 5, y2 - 2.5], fillColor=col, strokeColor=None))
            _s(d, xm - 4, lane + 2, _fit(e['label'], 28), 5.6, col, anchor='end', bold=True)
            continue
        d.add(Line(x1, y1, x2, y2, strokeColor=col, strokeWidth=1.2))
        d.add(Polygon([x2, y2, x2 - 5, y2 + 2.5, x2 - 5, y2 - 2.5], fillColor=col, strokeColor=None))
        _s(d, (x1 + x2) / 2, (y1 + y2) / 2 + 2, _fit(e['label'], 28), 5.6, col, anchor='middle', bold=True)
    eg = dg['egress']
    y = 20
    d.add(Rect(0, 2, w, 38, fillColor=colors.HexColor('#f6f8fb'), strokeColor=GRID, rx=5, ry=5))
    _s(d, 8, 28, 'OUTBOUND TO THE INTERNET', 7, MUTED, bold=True)
    if eg['total']:
        _s(d, 8, 12, f"{eg['inspected']} of {eg['total']} subnets with workloads go out through a firewall or a controlled path; {eg['direct']} go straight to the Internet with no inspection.", 7, BAD if eg['direct'] else GOOD, bold=True)
    else:
        _s(d, 8, 12, 'No workload subnets found.', 7, MUTED)
    return d
