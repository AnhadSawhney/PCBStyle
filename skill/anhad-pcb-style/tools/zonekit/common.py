"""Shared by the zonekit commands: board IO (pcbdesk model), KiCad refill + DRC on a copy, copper measures, pictures."""
import colorsys, json, math, os, re, shutil, subprocess, sys, tempfile, uuid
from collections import Counter, defaultdict
import numpy as np, shapely
from shapely.geometry import LineString, MultiPolygon, Point, Polygon, box
from shapely.ops import linemerge, unary_union
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pcbdesk import io as bio, model                                           # noqa: E402
from pcbdesk.kicad import find                                                 # noqa: E402


def load_spec(a):
    """JSON file, JSON text or dict"""
    if isinstance(a, dict): return dict(a)
    if not a: return {}
    if a.lstrip().startswith('{'): return json.loads(a)
    s = json.load(open(a)); s['_dir'] = os.path.dirname(os.path.abspath(a)); return s


def spath(spec, p): return p if os.path.isabs(p) or not spec.get('_dir') else os.path.join(spec['_dir'], p)
def parts(g): return [] if g is None or g.is_empty else [p for p in (g.geoms if hasattr(g, 'geoms') else [g]) if p.geom_type == 'Polygon' and p.area > 1e-9]
def layername(B, l): return l if l in B.cu else l + '.Cu'
def at(p): return '(%.2f, %.2f)' % (p[0], p[1])
def match(pats, s): return any(re.search(p, s) for p in ([pats] if isinstance(pats, str) else pats or []))


def keepouts(B, layer, what):
    """rule areas on a layer that forbid `what` (copperpour, vias, ...)"""
    return unary_union([k.core for k in B.of('K') if layer in k.layers and k.d['rules'].get(what) == 'not_allowed'] or [Polygon()])


def corners(it, layer):
    """(corner points, radius) whose discs have the copper shape as hull"""
    g, r = it.shape(layer)
    if g.geom_type == 'Point': return [g.coords[0]], r
    if g.geom_type == 'LineString': return [tuple(c) for c in g.coords], r
    h = g.convex_hull; return [tuple(c) for c in h.exterior.coords[:-1]], r


def remove_zones(B, layer, spec, prefix):
    """zones this tool made before, plus those the spec names"""
    n = 0
    for z in B.of('Z'):
        if layer in z.layers and (z.d['name'].startswith(prefix) or ('remove' in spec and match(spec['remove'], z.d['name']))): B.set_(z.id, None); n += 1
    return n


def group(prefix, layer): return '%s tracks %s' % (prefix.strip(), layer)


def remove_group(B, name):
    """tracks this tool made before: members of the KiCad group `name`"""
    n = 0; B.groups = getattr(B, 'groups', []) + [name]
    for m in re.finditer(r'\n\t\(group "%s"\n.*?\n\t\)' % re.escape(name), B.text, re.S):
        u = set(re.findall(r'"([0-9a-f-]{36})"', m.group(0)))
        for t in B.of('T'):
            if t.uuid in u: B.set_(t.id, None); n += 1
    return n


def remove_tracks(B, layer, nets):
    t = [t for t in B.of('T') if layer in t.layers and t.net in nets]; [B.set_(x.id, None) for x in t]; return len(t)


def add_tracks(B, name, layer, width, tracks):
    """tracks [(net, points)], two points = straight, three = arc (start, middle, end), written as one KiCad group"""
    f = lambda p: '%s %s' % tuple(bio.num(round(float(v), 6)) for v in p); ids = []; o = ''; nc = B.netcode or None
    for net, p in tracks:
        u = str(uuid.uuid4()); ids.append(u); k = 'arc' if len(p) == 3 else 'segment'
        o += '\t(%s\n\t\t(start %s)\n%s\t\t(end %s)\n\t\t(width %s)\n\t\t(layer "%s")\n\t\t%s\n\t\t(uuid "%s")\n\t)\n' % (k, f(p[0]), '\t\t(mid %s)\n' % f(p[1]) if k == 'arc' else '', f(p[-1]), bio.num(width), layer, bio._net_ref(net, nc), u)
    if ids: B.extra = getattr(B, 'extra', '') + o + '\t(group "%s"\n\t\t(uuid "%s")\n\t\t(members %s)\n\t)\n' % (name, uuid.uuid4(), ' '.join('"%s"' % i for i in ids))


def points(v):
    """report line: outline vertices per zone, most first"""
    v = sorted(v, key=lambda t: (-t[0], t[1])); return '%d outline vertices, per zone: %s' % (sum(a for a, _ in v), ', '.join('%s %d' % (n.split('/')[-1], a) for a, n in v))


def write(B, out):
    t = bio.build(B)
    for n in getattr(B, 'groups', []): t = re.sub(r'\n\t\(group "%s"\n.*?\n\t\)(?=\n)' % re.escape(n), '', t, flags=re.S)
    if getattr(B, 'extra', ''): k = t.find('\n\t(embedded_fonts'); k = k + 1 if k > 0 and t.count('\n\t(embedded_fonts') == 1 else t.rstrip().rfind(')'); t = t[:k] + B.extra + t[k:]
    open(out, 'w', encoding='utf-8', newline='').write(t)
    for e in ('.kicad_pro', '.kicad_dru'):
        a, b = os.path.splitext(B.path)[0] + e, os.path.splitext(out)[0] + e
        if os.path.exists(a) and os.path.realpath(a) != os.path.realpath(b): shutil.copy(a, b)
    return out


def refill(path, timeout=200):
    """KiCad refill and DRC of the file itself (it must be a copy); returns the report"""
    cli = find('cli')
    if not cli: raise RuntimeError('kicad-cli not found (PCBKIT_KICAD_CLI)')
    path = os.path.abspath(path); d = tempfile.mkdtemp(prefix='zk_', dir=os.environ.get('TMPDIR') or tempfile.gettempdir()); b = os.path.join(d, os.path.basename(path)); rep = os.path.join(d, 'r.json')
    for e in ('.kicad_pcb', '.kicad_pro', '.kicad_dru'):
        q = os.path.splitext(path)[0] + e
        if os.path.exists(q): shutil.copy(q, d)
    r = subprocess.run([cli, 'pcb', 'drc', '--refill-zones', '--save-board', '--severity-all', '--format', 'json', '-o', rep, b], capture_output=True, text=True, timeout=timeout, cwd=d)
    if not os.path.exists(rep): raise RuntimeError('DRC failed: ' + (r.stderr or r.stdout)[-400:])
    j = json.load(open(rep)); shutil.copy(b, path); shutil.rmtree(d, ignore_errors=True); return j


SKIP = ('lib_footprint_issues', 'lib_footprint_mismatch', 'silk_edge_clearance', 'silk_overlap', 'silk_over_copper', 'text_height', 'text_thickness')
def drc_lines(j, n=12):
    v = [x for x in j['violations'] if x['type'] not in SKIP]; u = j['unconnected_items']
    L = ['DRC: %d violations %s, %d open' % (len(v), dict(Counter(x['type'] for x in v)) or '', len(u))]
    for x in (v + u)[:n]: L.append('  %s: %s' % (x['type'], ' <-> '.join('%s @%.2f,%.2f' % (i['description'][:60], i['pos']['x'], i['pos']['y']) for i in x['items'][:2])))
    return L


def fills(B, layer, pred=lambda z: True):
    """net -> filled copper of the zones on a layer"""
    d = defaultdict(list)
    for z in B.of('Z'):
        if layer in z.layers and pred(z):
            for p in z.d['fills'].get(layer, []):
                if len(p) > 2: d[z.net].append(Polygon(p).buffer(0))
    return {n: unary_union(g) for n, g in d.items()}


def copper(B, layer, skip='Z'):
    """net -> all copper on a layer: fills, pads, vias, tracks"""
    d = defaultdict(list)
    for n, g in fills(B, layer).items(): d[n].append(g)
    for i in B.of('TVP'):
        if layer in i.layers: d[i.net].append(i.geom(layer))
    return {n: unary_union(g) for n, g in d.items()}


def neck(g, anchors, lo=0.02, hi=2.0, tol=0.002):
    """widest disc that can travel through copper g from every anchor to every other (narrowest copper on the best path): (width, where it breaks)"""
    an = [a for a in anchors]
    if len(an) < 2: return None, None
    def split(w):
        q = parts(g.buffer(-w / 2, 8)); q = q + [a.buffer(1e-3) for a in an]; u = parts(unary_union([x.buffer(w / 2 + 1e-4, 8) for x in parts(g.buffer(-w / 2, 8))] + [a.buffer(1e-3) for a in an]))
        return sum(1 for p in u if any(p.intersects(a) for a in an)), u
    if split(lo)[0] > 1: return 0.0, None
    b = hi; a = lo
    while b - a > tol:
        m = (a + b) / 2
        if split(m)[0] > 1: b = m
        else: a = m
    u = [p for p in split(b)[1] if any(p.intersects(x) for x in an)]
    if len(u) < 2: return a, None
    from shapely.ops import nearest_points
    best = min(((u[i].distance(u[j]), i, j) for i in range(len(u)) for j in range(i)), default=None); q = nearest_points(u[best[1]], u[best[2]])
    return a, ((q[0].x + q[1].x) / 2, (q[0].y + q[1].y) / 2)


def voids(domain, cop, clr, minw, min_r=0.12):
    """places in the copper domain that nothing fills: where a disc of radius min_r still fits with clearance to all copper"""
    free = domain.difference(unary_union(list(cop)).buffer(clr + min_r * 0.5)); out = []
    for p in parts(free.buffer(-min_r * .5)):
        c = p.representative_point(); out.append((p.buffer(min_r * .5).area, (c.x, c.y)))
    return sorted(out, reverse=True)


PAL = [(.13, .35, .85), (.95, .62, .05), (.25, .65, .15), (.80, .15, .30), (.50, .25, .75), (.05, .60, .65), (.85, .35, .70), (.45, .45, .10), (.35, .50, .85), (.70, .40, .15)]
def color(i): return PAL[i % len(PAL)]


def picture(B, layer, out, region=None, colors=None, lines=(), marks=(), pxmm=None, labels=True, outlines=False, other=()):
    """zones and pads of one layer. lines [(pts, rgb, width mm)], marks [(x, y, text, rgb)]"""
    import cairocffi as C
    x0, y0, x1, y1 = region or B.outline.buffer(.4).bounds; k = pxmm or min(250 if region else 60, (1100 if region else 2600) / max(x1 - x0, y1 - y0))
    s = C.ImageSurface(C.FORMAT_RGB24, int((x1 - x0) * k), int((y1 - y0) * k)); c = C.Context(s); c.set_source_rgb(.10, .11, .13); c.paint(); c.scale(k, k); c.translate(-x0, -y0)
    cop = fills(B, layer); ns = sorted(cop); col = lambda n: (colors or {}).get(n) or color(ns.index(n) if n in ns else 0)
    def path(g):
        for p in parts(g):
            for r in [p.exterior] + list(p.interiors):
                q = list(r.coords); c.move_to(*q[0]); [c.line_to(*v) for v in q[1:]]; c.close_path()
    c.set_fill_rule(C.FILL_RULE_EVEN_ODD)
    path(B.outline); c.set_source_rgb(.19, .20, .23); c.fill()
    for n, g in cop.items(): path(g); c.set_source_rgb(*[v * .75 for v in col(n)]); c.fill()
    for i in B.of('TPV'):
        if layer in i.layers:
            path(i.geom(layer)); f = col(i.net) if i.net in cop or i.net in (colors or {}) else (.55, .55, .58)
            c.set_source_rgb(*[min(1, v * 1.15 + .12) for v in f]); c.fill()
            if i.k == 'V': c.arc(*i.d['at'], i.d['drill'] / 2, 0, 7); c.set_source_rgb(.05, .05, .05); c.fill()
    for l in other:
        for i in B.of('PV'):
            if l in i.layers and layer not in i.layers: path(i.geom(l)); c.set_source_rgba(1, 1, 1, .5); c.set_line_width(.02); c.stroke()
    if outlines:
        for z in B.of('Z'):
            if layer in z.layers:
                path(Polygon(z.d['outline'])); c.set_source_rgb(*[min(1, v * .5 + .6) for v in col(z.net)]); c.set_line_width(.012); c.stroke()
    for p, f, w in lines:
        c.move_to(*p[0]); [c.line_to(*v) for v in p[1:]]; c.set_source_rgb(*f); c.set_line_width(w); c.stroke()
    def text(x, y, t, h, f):
        c.set_font_size(h); e = c.text_extents(t); c.move_to(x - e[2] / 2, y + h * .36); c.set_source_rgb(*f); c.show_text(t)
    if labels and k >= 35:
        for i in B.of('PV'):
            if layer in i.layers and x0 < i.at[0] < x1 and y0 < i.at[1] < y1:
                t = i.net.split('/')[-1].split('_')[-1] or '-'; b = i.geom(layer).bounds; text(*i.at, t, min(.2, 1.5 * (b[2] - b[0]) / max(3, len(t))), (1, 1, 1))
    for m in marks:
        c.new_path(); c.arc(m[0], m[1], .2, 0, 7); c.set_source_rgb(*(m[3] if len(m) > 3 else (1, 0, 0))); c.set_line_width(.05); c.stroke(); text(m[0], m[1] - .34, str(m[2]), .28, (1, 1, 1))
    s.write_to_png(out); return out
