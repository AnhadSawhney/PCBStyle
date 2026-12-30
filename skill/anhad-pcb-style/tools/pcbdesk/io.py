"""Write the session back to .kicad_pcb text. Only changed objects are touched; everything else stays byte-identical, uuids are kept.
KiCad never writes the file: nets come from the session, KiCad only supplies fill polygons, so a refill can not rename a net."""
import re
from pcbkit.sexpr import num, q, spans, child_uuid
from pcbkit.edit import segment_text, via_text, _net_ref, _replace_net

ZK = ('outline', 'holes', 'prio', 'clr', 'minw', 'connect', 'smooth', 'radius', 'island', 'name')
def zkey(z): return (z.net, z.layers, tuple(str(z.d.get(k)) for k in ZK))


def index(text):
    """uuid -> (head, start, end) of top-level objects"""
    out = {}; st = [m.start() + 1 for m in re.finditer(r'\n\t\((?:segment|arc|via|zone|footprint|gr_\w+|group)\b', text)]
    for s in st:
        s += 1; e = text.find('\n\t)', s); nl = text.find('\n', s)
        if text[nl - 1] == ')' and text.count('(', s, nl) == text.count(')', s, nl): e = nl
        else: e += 3
        n = text[s:e]; h = re.match(r'\((\w+)', n).group(1)
        m = re.search(r'\n\t\t\((?:uuid|tstamp) "?([^")]+)"?\)', n) or re.search(r'\((?:uuid|tstamp) "?([^")]+)"?\)', n)
        if m: out[m.group(1)] = (h, s, e)
    if not out:                                                                # other indentation: slow, exact way
        for h, s, e in spans(text, 1):
            if h in ('segment', 'arc', 'via', 'zone', 'footprint') or h.startswith('gr_'):
                u = child_uuid(text, s, e)
                if u: out[u] = (h, s, e)
    return out


def _sub(n, name, new):
    return re.sub(r'\(%s [^()]*\)' % name, lambda m: '(%s %s)' % (name, new), n, count=1)


def _pts(pts, ind):
    """KiCad's own line breaking (new line once the column passes 99), so an unchanged polygon gives an unchanged diff"""
    L = []; cur = ''; ii = len(ind) + 1
    for x, y in pts:
        t = '(xy %s %s)' % (num(x), num(y))
        if cur and len(cur) + ii >= 99: L.append(cur); cur = t
        else: cur = cur + ' ' + t if cur else t
    return '%s(pts\n%s\n%s)' % (ind, '\n'.join('%s\t%s' % (ind, l) for l in L + [cur]), ind)


def fills_text(z):
    o = ''
    for L, ps in z.d['fills'].items():
        for p in ps:
            if not isinstance(p, (list, tuple)): from .fill import fracture; p = fracture(p)
            o += '\n\t\t(filled_polygon\n\t\t\t(layer %s)\n%s\n\t\t)' % (q(L), _pts(p, '\t\t\t'))
    return o


def zone_text(z, nc):
    d = z.d; lay = '(layer %s)' % q(z.layers[0]) if len(z.layers) == 1 else '(layers %s)' % ' '.join(q(l) for l in z.layers)
    net = _net_ref(z.net, nc) + ('\n\t\t(net_name %s)' % q(z.net) if nc else '')
    con = {'thermal': '', 'yes': ' yes', 'no': ' no'}.get(d['connect'], ' ' + d['connect'])
    s = '(zone\n\t\t%s\n\t\t%s\n\t\t(uuid %s)' % (net, lay, q(z.uuid))
    if d['name']: s += '\n\t\t(name %s)' % q(d['name'])
    s += '\n\t\t(hatch edge 0.5)\n\t\t(priority %d)\n\t\t(connect_pads%s\n\t\t\t(clearance %s)\n\t\t)\n\t\t(min_thickness %s)' % (d['prio'], con, num(d['clr'] or 0), num(d['minw']))
    s += '\n\t\t(fill yes\n\t\t\t(thermal_gap 0.2)\n\t\t\t(thermal_bridge_width 0.2)'
    if d['smooth']: s += '\n\t\t\t(smoothing %s)\n\t\t\t(radius %s)' % (d['smooth'], num(d['radius']))
    s += '\n\t\t\t(island_removal_mode %d)\n\t\t)' % d['island']
    for r in [d['outline']] + list(d.get('holes') or []): s += '\n\t\t(polygon\n%s\n\t\t)' % _pts(r, '\t\t\t')
    return s + fills_text(z) + '\n\t)'


def _drop(n, head):
    """remove every direct child `head` of a zone node"""
    while True:
        m = re.search(r'\n\t\t\(%s\n' % head, n)
        if not m: return n
        e = n.index('\n\t\t)', m.start() + 1) + 4; n = n[:m.start()] + n[e:]


def zone_edit(n, a, b, nc):
    """change only what differs, keep hatch, thermal settings, names and unknown fields"""
    if zkey(a) != zkey(b):
        if a.net != b.net: n = _replace_net(n, b.net, nc); n = _sub(n, 'net_name', q(b.net)) if nc else n
        if a.layers != b.layers: n = re.sub(r'\n\t\t\(layers? [^()]*\)', lambda m: '\n\t\t(layer %s)' % q(b.layers[0]) if len(b.layers) == 1 else '\n\t\t(layers %s)' % ' '.join(map(q, b.layers)), n, count=1)
        for k, name in (('minw', 'min_thickness'), ('prio', 'priority')):
            if a.d[k] != b.d[k]: n = _sub(n, name, num(b.d[k])) if '(%s ' % name in n else n.replace('\n\t\t(connect_pads', '\n\t\t(%s %s)\n\t\t(connect_pads' % (name, num(b.d[k])), 1)
        if a.d['clr'] != b.d['clr'] or a.d['connect'] != b.d['connect']:
            con = {'thermal': '', 'yes': ' yes', 'no': ' no'}.get(b.d['connect'], ' ' + b.d['connect']); i = n.index('\n\t\t(connect_pads'); j = n.index('\n\t\t)', i + 2) + 4
            n = n[:i] + '\n\t\t(connect_pads%s\n\t\t\t(clearance %s)\n\t\t)' % (con, num(b.d['clr'] or 0)) + n[j:]
        if (a.d['smooth'], a.d['radius'], a.d['island']) != (b.d['smooth'], b.d['radius'], b.d['island']):
            i = n.index('\n\t\t(fill'); j = n.index('\n\t\t)', i + 2); f = re.sub(r'\n\t\t\t\((?:smoothing|radius|island_removal_mode) [^()]*\)', '', n[i:j])
            if b.d['smooth']: f += '\n\t\t\t(smoothing %s)\n\t\t\t(radius %s)' % (b.d['smooth'], num(b.d['radius']))
            n = n[:i] + f + '\n\t\t\t(island_removal_mode %d)' % b.d['island'] + n[j:]
        if a.d['name'] != b.d['name']:
            n = re.sub(r'\n\t\t\(name "[^\n]*"\)', '', n, count=1)
            if b.d['name']: n = n.replace('\n\t\t(hatch', '\n\t\t(name %s)\n\t\t(hatch' % q(b.d['name']), 1)
    n = _drop(n, 'filled_polygon')
    if a.d['outline'] != b.d['outline'] or a.d.get('holes') != b.d.get('holes'):
        n = _drop(n, 'polygon'); n = n[:n.rindex('\n\t)')]
        for r in [b.d['outline']] + list(b.d.get('holes') or []): n += '\n\t\t(polygon\n%s\n\t\t)' % _pts(r, '\t\t\t')
        n += '\n\t)'
    k = n.rindex('\n\t)'); return re.sub(r'\n\t\t\(fill\n', '\n\t\t(fill yes\n', n[:k], count=1) + fills_text(b) + n[k:]


def fp_edit(n, a, b):
    at = lambda x, y, r: '(at %s %s%s)' % (num(x), num(y), ' ' + num(r) if r % 360 else '')
    n = re.sub(r'\n\t\t\(at [^()]*\)', lambda m: '\n\t\t' + at(b.x, b.y, b.rot), n, count=1); d = (b.rot - a.rot) % 360
    if d:                                                                     # KiCad stores pad and text angles as absolute
        out = []; last = 0
        for h, s, e in spans(n, 1):
            if h not in ('pad', 'property', 'fp_text'): continue
            m = re.compile(r'\(at ([^\s()]+) ([^\s()]+)(?: ([^\s()]+))?\)').search(n, s, e)
            if m: ang = (float(m.group(3) or 0) + d) % 360; out.append(n[last:m.start()] + '(at %s %s%s)' % (m.group(1), m.group(2), ' ' + num(ang) if ang else '')); last = m.end()
        n = ''.join(out) + n[last:]
    return n


def silk_text(g):
    d = g.d; L = q(g.layers[0])
    if d['gt'] == 'text':
        return ('(gr_text %s\n\t\t(at %s %s %s)\n\t\t(layer %s)\n\t\t(uuid %s)\n\t\t(effects\n\t\t\t(font\n\t\t\t\t(size %s %s)\n\t\t\t\t(thickness %s)\n\t\t\t)%s\n\t\t)\n\t)'
                % (q(d['text']), num(d['at'][0]), num(d['at'][1]), num(d['rot']), L, q(g.uuid), num(d['size']), num(d['size']), num(d['thick']), '\n\t\t\t(justify mirror)' if g.layers[0][0] == 'B' else ''))
    a, b = d['a'], d['b']
    return '(gr_line\n\t\t(start %s %s)\n\t\t(end %s %s)\n\t\t(stroke\n\t\t\t(width %s)\n\t\t\t(type solid)\n\t\t)\n\t\t(layer %s)\n\t\t(uuid %s)\n\t)' % (num(a[0]), num(a[1]), num(b[0]), num(b[1]), num(d['w']), L, q(g.uuid))


def new_text(i, nc):
    if i.k == 'T': return segment_text(i.d['a'], i.d['b'], i.d['w'], i.layers[0], i.net, i.uuid, nc)[1:-1]
    if i.k == 'V': return via_text(i.d['at'], i.d['dia'], i.d['drill'], i.net, i.uuid, ('F.Cu', 'B.Cu'), nc)[1:-1].replace('(layers "F.Cu" "B.Cu")', '(layers "F.Cu" "B.Cu")' + ('\n\t\t(free yes)' if i.d.get('free') else ''))
    if i.k == 'Z': return zone_text(i, nc)
    if i.k == 'G': return silk_text(i)


def freevias(B):
    """A via without a track or pad of its own net is renetted by KiCad to whatever pour it stands in, unless it is marked free. Mark every such via of the nets
    that were edited (KiCad's own stitching vias carry the same mark)."""
    nets = set(); keep = dict(B.tx)
    for i in set(B.text_state) | set(B.items):
        a, b = B.text_state.get(i), B.items.get(i)
        if a is not b and (a or b).k in 'TVP': nets |= {x.net for x in (a, b) if x is not None}
    for n in nets:
        its = B.bynet(n)
        for v in its:
            if v.k == 'V' and not v.d.get('free') and not any(t.k in 'TP' and set(t.layers) & set(v.layers) and t.core.distance(v.core) <= t.r + v.r * .5 for t in its): B.set_(v.id, v.but(free=True))
    B.tx = keep


def build(B):
    """current session state as board text"""
    freevias(B); T = B.text; nc = B.netcode or None; ix = index(T); ed = []; add = []; gone = set(); padnet = {}
    ids = [i for i in set(B.text_state) | set(B.items) if B.text_state.get(i) is not B.items.get(i)]
    for i in sorted(ids):
        a, b = B.text_state.get(i), B.items.get(i)
        if a is None: add.append('\t' + new_text(b, nc) + '\n'); continue
        if a.k == 'P':
            if b is not None and a.net != b.net: padnet.setdefault(B.fps[b.ref].uuid, {})[b.uuid] = b.net
            continue
        if a.ref and a.k in 'ZK': continue                                     # lives inside a footprint
        if a.uuid not in ix: raise RuntimeError('%s (uuid %s) not found in the board text' % (i, a.uuid))
        h, s, e = ix[a.uuid]; n = T[s:e]
        if b is None: ed.append((T.rfind('\n', 0, s) + 1, e + 1, '')); gone.add(a.uuid); continue
        if b.k == 'T': n = _sub(_sub(_sub(_sub(n, 'start', '%s %s' % tuple(map(num, b.d['a']))), 'end', '%s %s' % tuple(map(num, b.d['b']))), 'width', num(b.d['w'])), 'layer', q(b.layers[0])); n = _replace_net(n, b.net, nc) if a.net != b.net else n
        elif b.k == 'V': n = _sub(_sub(_sub(n, 'at', '%s %s' % tuple(map(num, b.d['at']))), 'size', num(b.d['dia'])), 'drill', num(b.d['drill'])); n = re.sub(r'(\n(\t+)\(layers [^()]*\))', r'\1\n\2(free yes)', n, count=1) if b.d.get('free') and '(free yes)' not in n else n; n = _replace_net(n, b.net, nc) if a.net != b.net else n
        elif b.k == 'Z': n = zone_edit(n, a, b, nc)
        elif b.k == 'G': n = silk_text(b)
        ed.append((s, e, n))
    fps = {f.uuid: (r, B.fp_state[r], f) for r, f in B.fps.items() if f is not B.fp_state[r] and (f.x, f.y, f.rot) != (B.fp_state[r].x, B.fp_state[r].y, B.fp_state[r].rot)}
    for u in set(fps) | set(padnet):
        h, s, e = ix[u]; n = T[s:e]
        for pu, net in padnet.get(u, {}).items():
            k = n.index(pu); s0 = n.rindex('\n\t\t(pad ', 0, k); n = n[:s0] + _replace_net(n[s0:k], net, nc) + n[k:]
        if u in fps: n = fp_edit(n, fps[u][1], fps[u][2])
        ed.append((s, e, n))
    if gone:                                                                  # drop deleted members from groups
        for u, (h, s, e) in ix.items():
            if h == 'group' and any(g in T[s:e] for g in gone):
                n = T[s:e]
                for g in gone: n = n.replace('"%s"' % g, '')
                ed.append((s, e, re.sub(r' {2,}', ' ', n)))
    ed.sort(); out = []; last = 0
    for s, e, n in ed: out.append(T[last:s]); out.append(n); last = e
    out.append(T[last:]); T = ''.join(out)
    if add:
        k = T.find('\n\t(embedded_fonts'); k = k + 1 if k > 0 and T.count('\n\t(embedded_fonts') == 1 else T.rstrip().rfind(')')
        T = T[:k] + ''.join(add) + T[k:]
    return T
