"""Board model for pcbdesk: every copper object is an Item with an exact core shape + radius, per-layer spatial index,
and undoable edits. Loads KiCad 6..10 .kicad_pcb text; the text is kept so io.py can write back only what changed.

Item.k   T track | V via | P pad | Z zone | K keepout | G silk/board graphic
Item.id  short id that is the same in every session: t/v/z/k/g + first hex digits of the uuid; pads are REF.NUM"""
import copy, math, os, re, sys, uuid as _uuid
import numpy as np, shapely
from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import polygonize, unary_union
from .geo import rot, rnd, dist
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.dirname(HERE))
from pcbkit import sexpr                                                      # noqa: E402
from pcbkit.board import _arc_pts, _circle_pts                                # noqa: E402

DEF_SEG = 0.05


def kids(n, *names): return [c for c in n[1:] if isinstance(c, list) and c and c[0] in names]
def kid(n, name):
    for c in n[1:]:
        if isinstance(c, list) and c and c[0] == name: return c
def val(n, name, cast=None, default=None):
    c = kid(n, name)
    if c is None or len(c) < 2 or isinstance(c[1], list): return default
    return cast(c[1]) if cast else c[1]
def xy(n, name):
    c = kid(n, name); return (float(c[1]), float(c[2])) if c else None
def flag(n, name): return name in n or val(n, name) == 'yes'
def pts_of(n):
    out = []
    pn = kid(n, 'pts')
    for p in (pn[1:] if pn else []):
        if p[0] == 'xy': out.append((float(p[1]), float(p[2])))
        elif p[0] == 'arc': out += _arc_pts(xy(p, 'start'), xy(p, 'mid'), xy(p, 'end'), DEF_SEG)
    return out


class Item:
    __slots__ = ('id', 'k', 'uuid', 'net', 'layers', 'core', 'r', 'ref', 'd', '_cache')

    def __init__(s, k, id, uuid, net, layers, core=None, r=0.0, ref='', **d):
        s.k, s.id, s.uuid, s.net, s.layers, s.core, s.r, s.ref, s.d = k, id, uuid, net, tuple(layers), core, r, ref, d
        s._cache = None

    def shape(s, layer=None):
        """(core geometry, radius) on a layer"""
        c = s.d.get('per_layer')
        if c and layer in c: return c[layer]
        return s.core, s.r

    def geom(s, layer=None):
        g, r = s.shape(layer)
        return g.buffer(r, 16) if r > 0 else g

    def but(s, **kw):
        n = copy.copy(s); n.d = dict(s.d); n._cache = None
        for a, v in kw.items():
            if a in Item.__slots__: setattr(n, a, v)
            else: n.d[a] = v
        if n.k in 'TV' : n._shape()
        return n

    def _shape(s):
        if s.k == 'T':
            a, b = s.d['a'], s.d['b']; s.core = LineString([a, b]) if a != b else Point(a); s.r = s.d['w'] / 2
        elif s.k == 'V': s.core = Point(s.d['at']); s.r = s.d['dia'] / 2

    @property
    def at(s):
        if s.k == 'T': return ((s.d['a'][0] + s.d['b'][0]) / 2, (s.d['a'][1] + s.d['b'][1]) / 2)
        if s.k in 'VPF': return s.d['at']
        if s.k == 'Z' or s.k == 'K': c = Polygon(s.d['outline']).representative_point(); return (c.x, c.y)
        return s.d.get('at') or tuple(s.core.centroid.coords[0])

    def __repr__(s): return s.id


def track(id, uuid, net, layer, a, b, w, **d):
    t = Item('T', id, uuid, net, (layer,), a=rnd(a), b=rnd(b), w=w, **d); t._shape(); return t


def via(id, uuid, net, layers, at, dia, drill, **d):
    v = Item('V', id, uuid, net, layers, at=rnd(at), dia=dia, drill=drill, **d); v._shape(); return v


def _shape_local(shape, sx, sy, rr, chamf, corners, delta, prims, anchor):
    """pad copper in pad-local coordinates -> (core, radius)"""
    hx, hy = sx / 2, sy / 2
    if shape == 'circle': return Point(0, 0), hx
    if shape == 'oval':
        r = min(hx, hy)
        if abs(hx - hy) < 1e-9: return Point(0, 0), r
        return (LineString([(-(hx - r), 0), (hx - r, 0)]) if hx > hy else LineString([(0, -(hy - r)), (0, hy - r)])), r
    if shape == 'roundrect' and not (chamf and corners):
        r = (rr if rr is not None else 0.25) * min(sx, sy)
        if r > 1e-6:
            ax, ay = hx - r, hy - r
            if ax < 1e-6 and ay < 1e-6: return Point(0, 0), r
            if ax < 1e-6: return LineString([(0, -ay), (0, ay)]), r
            if ay < 1e-6: return LineString([(-ax, 0), (ax, 0)]), r
            return box(-ax, -ay, ax, ay), r
    if chamf and corners:
        c = chamf * min(sx, sy); P = []
        P += [(-hx, -hy + c), (-hx + c, -hy)] if 'top_left' in corners else [(-hx, -hy)]
        P += [(hx - c, -hy), (hx, -hy + c)] if 'top_right' in corners else [(hx, -hy)]
        P += [(hx, hy - c), (hx - c, hy)] if 'bottom_right' in corners else [(hx, hy)]
        P += [(-hx + c, hy), (-hx, hy - c)] if 'bottom_left' in corners else [(-hx, hy)]
        return Polygon(P), 0.0
    if shape == 'trapezoid' and delta:
        dx, dy = delta[0] / 2, delta[1] / 2                                   # KiCad (rect_delta h w)
        return Polygon([(-hx - dx, hy + dy), (-hx + dx, -hy - dy), (hx - dx, -hy + dy), (hx + dx, hy - dy)]), 0.0
    if shape == 'custom':
        g = [Point(0, 0).buffer(hx, 32) if anchor == 'circle' else box(-hx, -hy, hx, hy)]
        for p in prims or []:
            w = val(p, 'width', float, 0.0) or 0.0
            if p[0] == 'gr_poly':
                q = Polygon(pts_of(p)).buffer(0); g.append(q.buffer(w / 2) if w else q)
            elif p[0] == 'gr_line': g.append(LineString([xy(p, 'start'), xy(p, 'end')]).buffer(w / 2))
            elif p[0] == 'gr_arc': g.append(LineString(_arc_pts(xy(p, 'start'), xy(p, 'mid'), xy(p, 'end'), DEF_SEG)).buffer(w / 2))
            elif p[0] == 'gr_circle':
                c, e = xy(p, 'center'), xy(p, 'end'); R = dist(c, e)
                q = Point(c).buffer(R + w / 2, 32)
                g.append(q if val(p, 'fill') in ('yes', 'solid') else q.difference(Point(c).buffer(R - w / 2, 32)))
            elif p[0] == 'gr_rect':
                a, b = xy(p, 'start'), xy(p, 'end'); g.append(box(min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1])).buffer(w / 2))
        return unary_union(g), 0.0
    return box(-hx, -hy, hx, hy), 0.0


def xform(g, x, y, deg):
    """rotate (KiCad degrees) about the origin, then translate"""
    a = math.radians(deg); c, s = math.cos(a), math.sin(a)
    return shapely.transform(g, lambda P: np.column_stack([P[:, 0] * c + P[:, 1] * s + x, -P[:, 0] * s + P[:, 1] * c + y]))


class FP:
    """footprint: position plus the pad ids, courtyards and silk that move with it"""
    k = 'F'
    def __init__(s, **kw): s.__dict__.update(kw)
    def but(s, **kw): n = copy.copy(s); n.__dict__.update(kw); return n


class Board:
    def __init__(B, path):
        B.path = path; B.text = open(path, encoding='utf-8').read()
        root = sexpr.parse(B.text); L = kid(root, 'layers')
        B.cu = [l[1] for l in L[1:] if l[1].endswith('.Cu')]
        B.cu.sort(key=lambda n: (0 if n == 'F.Cu' else 2 if n == 'B.Cu' else 1, int(re.sub(r'\D', '', n) or 0)))
        B.netcode = {}; nm = {}
        for n in kids(root, 'net'):
            if len(n) >= 3: nm[n[1]] = n[2]; B.netcode[n[2]] = n[1]
        def net(n):
            c = kid(n, 'net'); return '' if c is None else c[2] if len(c) > 2 else nm.get(c[1], c[1])
        B.items = {}; B.fps = {}; B._ids = {}; B._edges = []; B.warn = []; B.tx = {}; B._idx = {}; B._hole = None; B._netidx = None
        B.text_state = {}                                                      # id -> Item as it is in B.text (io diff base)
        for s in kids(root, 'segment'):
            B._put(track(None, val(s, 'uuid') or val(s, 'tstamp'), net(s), val(s, 'layer'), xy(s, 'start'), xy(s, 'end'), val(s, 'width', float), locked=flag(s, 'locked')), 't')
        for s in kids(root, 'arc'):
            t = Item('T', None, val(s, 'uuid') or val(s, 'tstamp'), net(s), (val(s, 'layer'),), a=xy(s, 'start'), b=xy(s, 'end'), w=val(s, 'width', float), locked=True, arc=True)
            t.core = LineString(_arc_pts(xy(s, 'start'), xy(s, 'mid'), xy(s, 'end'), DEF_SEG)); t.r = t.d['w'] / 2; B._put(t, 't')
        for v in kids(root, 'via'):
            lk = [x for x in kid(v, 'layers')[1:] if x in B.cu]; ty = v[1] if isinstance(v[1], str) else 'through'
            span = B.cu if ty not in ('blind', 'micro', 'buried') else B.cu[min(map(B.cu.index, lk)):max(map(B.cu.index, lk)) + 1]
            B._put(via(None, val(v, 'uuid') or val(v, 'tstamp'), net(v), span, xy(v, 'at'), val(v, 'size', float), val(v, 'drill', float), locked=flag(v, 'locked'), vtype=ty, free=flag(v, 'free')), 'v')
        for f in kids(root, 'footprint', 'module'): B._load_fp(f, net)
        for z in kids(root, 'zone'): B._load_zone(z, net)
        for g in root[1:]:
            if isinstance(g, list) and g and str(g[0]).startswith('gr_'): B._load_gr(g)
        B._outline()
        B.nets = {i.net for i in B.items.values() if i.net} | set(B.netcode)
        B.text_state = dict(B.items); B.fp_state = dict(B.fps); B.tx = {}
        B.human = set(B.items)                                                 # copper that existed when the session opened

    # ------------------------------------------------------------ loading
    def exp(B, ls):
        out = []
        for l in ls:
            if l == '*.Cu': out += B.cu
            elif l == 'F&B.Cu': out += ['F.Cu', 'B.Cu']
            elif l in B.cu: out.append(l)
        return tuple(dict.fromkeys(out))

    def newid(B, pre, uid):
        h = (uid or '').replace('-', '')
        for n in range(4, 33):
            i = pre + h[:n]
            if i not in B._ids or B._ids[i] == uid: B._ids[i] = uid; return i

    def _put(B, it, pre=None):
        if it.id is None: it.id = B.newid(pre, it.uuid)
        while it.id in B.items: it.id += "'"                                   # several pads with one number
        B.items[it.id] = it; return it

    def _load_fp(B, f, net):
        at = kid(f, 'at'); x, y = float(at[1]), float(at[2]); a = float(at[3]) if len(at) > 3 else 0.0
        ref = value = ''
        for p in kids(f, 'property'):
            if p[1] == 'Reference': ref = p[2]
            if p[1] == 'Value': value = p[2]
        for t in kids(f, 'fp_text'):
            if t[1] == 'reference': ref = t[2]
            if t[1] == 'value': value = t[2]
        uid = val(f, 'uuid') or val(f, 'tstamp')
        key = ref if ref and ref not in B.fps else '%s~%s' % (ref, uid[:4])
        F = FP(ref=key, lib=f[1], value=value, x=x, y=y, rot=a, layer=val(f, 'layer'), uuid=uid, pads=[], crt={}, silk=[], clr=val(f, 'clearance', float), locked=flag(f, 'locked'), dnp='dnp' in (kid(f, 'attr') or []))
        lines = {'F.CrtYd': [], 'B.CrtYd': []}
        for g in f[1:]:
            if not (isinstance(g, list) and g): continue
            if g[0] in ('fp_line', 'fp_arc', 'fp_circle', 'fp_rect', 'fp_poly'):
                lay = val(g, 'layer') or ''; geo, w = B._gr_geom(g, 'fp_')
                if geo is None: continue
                G = xform(geo, x, y, a)
                if lay == 'Edge.Cuts': B._edges.append(G)
                elif lay in lines: lines[lay].append(shapely.set_precision(G, 1e-4))
                elif lay.endswith('.SilkS'): F.silk.append((lay, G, w))
            elif g[0] == 'pad': B._load_pad(F, g, net)
            elif g[0] == 'zone': B._load_zone(g, net, ref=key)
            elif g[0] in ('property', 'fp_text') and not flag(g, 'hide') and (val(g, 'layer') or '').endswith('.SilkS'):
                s = g[2]; s = ref if s == '${REFERENCE}' else s
                ga = kid(g, 'at'); ft = kid(kid(g, 'effects') or ['x'], 'font') or ['x']; sz = kid(ft, 'size')
                h = float(sz[1]) if sz else 1.0; tw = len(s) * h * 0.9
                p = rot(float(ga[1]), float(ga[2]), a); ga3 = float(ga[3]) if len(ga) > 3 and not isinstance(ga[3], list) else 0
                F.silk.append((val(g, 'layer'), xform(box(-tw / 2, -h / 2, tw / 2, h / 2), x + p[0], y + p[1], ga3), 0.0))
        for l, gs in lines.items():
            if gs:
                po = [q for q in polygonize(unary_union(gs))]
                if po: F.crt[l[0]] = unary_union(po)
        B.fps[key] = F

    def _gr_geom(B, g, pre):
        h = g[0][len(pre):]; st = kid(g, 'stroke'); w = (val(st, 'width', float) if st else val(g, 'width', float)) or 0.0
        if h == 'line': a, b = xy(g, 'start'), xy(g, 'end'); return (LineString([a, b]) if a != b else Point(a)), w
        if h == 'arc' and kid(g, 'mid'): return LineString(_arc_pts(xy(g, 'start'), xy(g, 'mid'), xy(g, 'end'), DEF_SEG)), w
        if h == 'circle': c, e = xy(g, 'center'), xy(g, 'end'); q = _circle_pts(c, dist(c, e), DEF_SEG); return (Polygon(q) if val(g, 'fill') in ('yes', 'solid') else LineString(q)), w
        if h == 'rect': (x1, y1), (x2, y2) = xy(g, 'start'), xy(g, 'end'); q = [(x1, y1), (x2, y1), (x2, y2), (x1, y2), (x1, y1)]; return (Polygon(q) if val(g, 'fill') in ('yes', 'solid') else LineString(q)), w
        if h == 'poly':
            p = pts_of(g)
            if len(p) < 3: return None, w
            return (Polygon(p) if val(g, 'fill') in ('yes', 'solid') else LineString(p + [p[0]])), w
        return None, w

    def _load_pad(B, F, p, net):
        at = kid(p, 'at'); dx, dy = rot(float(at[1]), float(at[2]), F.rot); x, y = F.x + dx, F.y + dy
        ang = float(at[3]) if len(at) > 3 else 0.0; ls = [l for l in kid(p, 'layers')[1:]]
        sz = kid(p, 'size'); sx, sy = float(sz[1]), float(sz[2]); dr = kid(p, 'drill'); hole = None; off = (0.0, 0.0)
        if dr:
            nums = [float(v) for v in dr[1:] if isinstance(v, str) and re.match(r'^[0-9.]+$', v)]
            o = kid(dr, 'offset'); off = (float(o[1]), float(o[2])) if o else off
            if nums:
                hx, hy = nums[0] / 2, (nums[1] if len(nums) > 1 else nums[0]) / 2; r = min(hx, hy)
                c = Point(0, 0) if abs(hx - hy) < 1e-9 else LineString([(-(hx - r), 0), (hx - r, 0)] if hx > hy else [(0, -(hy - r)), (0, hy - r)])
                hole = (xform(c, x, y, ang), r)
        cu = B.exp(ls); mask = tuple(l for l in ('F.Mask', 'B.Mask') if l in ls or '*.Mask' in ls)
        def mk(n, shape):
            s = kid(n, 'size'); s = (float(s[1]), float(s[2])) if s else (sx, sy); o = kid(n, 'chamfer'); rd = kid(n, 'rect_delta')
            pr = kid(n, 'primitives'); op = kid(n, 'options')
            g, r = _shape_local(shape, s[0], s[1], val(n, 'roundrect_rratio', float), val(n, 'chamfer_ratio', float), o[1:] if o else None,
                                (float(rd[1]), float(rd[2])) if rd else None, pr[1:] if pr else None, val(op, 'anchor') if op else 'rect')
            if off != (0.0, 0.0): g = shapely.transform(g, lambda P: P + np.array(off))
            return xform(g, x, y, ang), r
        shape = p[3]; core, r = mk(p, shape); per = {}
        ps = kid(p, 'padstack')
        if ps:
            for q in kids(ps, 'layer'):
                g = mk(q, val(q, 'shape') or shape)
                for l in (B.cu[1:-1] if q[1] == 'Inner' else [q[1]]): per[l] = g
        if not cu and not hole and not mask: return
        plated = p[2] == 'thru_hole'
        it = Item('P', '%s.%s' % (F.ref, p[1]), val(p, 'uuid') or val(p, 'tstamp'), net(p), cu, core, r, F.ref, at=(round(x, 6), round(y, 6)), num=p[1], ptype=p[2], shape=shape,
                  size=(sx, sy), rot=ang, hole=hole, plated=plated, clr=val(p, 'clearance', float), unused=flag(p, 'remove_unused_layers'), mask=mask, mm=val(p, 'solder_mask_margin', float), zc=val(p, 'zone_connect', int))
        if per: it.d['per_layer'] = per
        B._put(it); F.pads.append(it.id)

    def _load_zone(B, z, net, ref=''):
        lk = kid(z, 'layers'); ls = B.exp(lk[1:] if lk else [val(z, 'layer')])
        po = kid(z, 'polygon'); out = pts_of(po) if po else []; holes = [pts_of(q) for q in kids(z, 'polygon')[1:]]
        ko = kid(z, 'keepout'); uid = val(z, 'uuid') or val(z, 'tstamp')
        if not uid: B._nou = getattr(B, '_nou', 0) + 1; uid = 'ee%04d' % B._nou        # KiCad writes teardrops without uuid: read-only here
        if len(out) < 3: return
        if ko:
            rules = {c[0]: c[1] for c in ko[1:] if isinstance(c, list)}
            B._put(Item('K', None, uid, '', ls, Polygon(out).buffer(0), 0, ref, outline=out, rules=rules, name=val(z, 'name') or ''), 'k'); return
        fills = {}
        for q in kids(z, 'filled_polygon'): fills.setdefault(val(q, 'layer'), []).append(pts_of(q))
        cp = kid(z, 'connect_pads'); fl = kid(z, 'fill')
        B._put(Item('Z', None, uid, val(z, 'net_name') or net(z), ls, None, 0, ref, outline=out, holes=holes, fills=fills, prio=val(z, 'priority', int, 0) or 0, name=val(z, 'name') or '',
                    clr=val(cp, 'clearance', float, 0.0) if cp else 0.0, minw=val(z, 'min_thickness', float, 0.25), connect=(cp[1] if cp and len(cp) > 1 and isinstance(cp[1], str) else 'thermal'),
                    smooth=val(fl, 'smoothing') if fl else None, radius=(val(fl, 'radius', float, 0.0) if fl else 0.0) or 0.0, island=(val(fl, 'island_removal_mode', int, 0) if fl else 0) or 0,
                    locked=flag(z, 'locked'), teardrop=kid(z, 'attr') is not None or uid.startswith('ee0') and '-' not in uid), 'z')

    def _load_gr(B, g):
        lay = val(g, 'layer') or ''; uid = val(g, 'uuid') or val(g, 'tstamp')
        if g[0] == 'gr_text':
            if not lay.endswith('.SilkS'): return
            at = kid(g, 'at'); ft = kid(kid(g, 'effects') or ['x'], 'font') or ['x']; sz = kid(ft, 'size'); h = float(sz[1]) if sz else 1.0; ang = float(at[3]) if len(at) > 3 else 0
            just = kid(kid(g, 'effects'), 'justify') or []
            n = max(len(s) for s in g[1].split('\n')); w = n * h * 0.9; H = h * (1 + 1.6 * g[1].count('\n')); x0 = 0 if 'left' in just else -w if 'right' in just else -w / 2
            B._put(Item('G', None, uid, '', (lay,), xform(box(x0, -H / 2, x0 + w, H / 2), float(at[1]), float(at[2]), ang), 0, '', gt='text', text=g[1], at=(float(at[1]), float(at[2])), size=h, rot=ang, thick=val(ft, 'thickness', float, 0.15)), 'g'); return
        geo, w = B._gr_geom(g, 'gr_')
        if geo is None: return
        if lay == 'Edge.Cuts': B._edges.append(geo)
        elif lay.endswith('.SilkS'): B._put(Item('G', None, uid, '', (lay,), geo, w / 2, '', gt=g[0][3:], w=w), 'g')
        elif lay in B.cu: B._put(Item('G', None, uid, val(g, 'net') or '', (lay,), geo, w / 2, '', gt=g[0][3:], w=w, cu=True), 'g')

    def _outline(B):
        L = unary_union([shapely.set_precision(e, 1e-3) for e in B._edges]) if B._edges else None
        rings = sorted((Polygon(p.exterior) for p in polygonize(L)), key=lambda p: -p.area) if L is not None else []
        if rings:
            res = rings[0]
            for i, p in enumerate(rings[1:], 1):
                q = p.representative_point(); depth = sum(1 for r in rings if r is not p and r.area > p.area and r.contains(q))
                res = res.difference(p) if depth % 2 else res.union(p)
            B.outline = res.buffer(0)
        else:
            b = shapely.total_bounds([i.core for i in B.items.values() if i.k == 'P']); B.outline = box(b[0] - 2, b[1] - 2, b[2] + 2, b[3] + 2); B.warn.append('no closed Edge.Cuts outline: using pad bounds')
        B.edge = B.outline.boundary

    # ------------------------------------------------------------ edits (all go through set_ so that undo works)
    def set_(B, id, new):
        old = B.items.get(id)
        if id not in B.tx: B.tx[id] = old
        if new is None: B.items.pop(id, None)
        else: B.items[id] = new
        for it in (old, new):
            if it is not None:
                for l in it.layers: B._idx.pop(l, None)
                if it.k in 'VP': B._hole = None
        B._netidx = None

    def setfp(B, ref, new):
        if '@' + ref not in B.tx: B.tx['@' + ref] = B.fps[ref]
        B.fps[ref] = new

    def add(B, it, pre): it.id = B.newid(pre, it.uuid); B.set_(it.id, it); return it
    def add_track(B, net, layer, a, b, w): return B.add(track(None, str(_uuid.uuid4()), net, layer, a, b, w), 't')
    def add_via(B, net, at, dia=0.6, drill=0.3): return B.add(via(None, str(_uuid.uuid4()), net, B.cu, at, dia, drill, vtype='through', free=False), 'v')

    def add_zone(B, net, layers, pts, holes=(), prio=1, clr=0.15, minw=0.25, connect='yes', radius=0.35, island=0, name=''):
        return B.add(Item('Z', None, str(_uuid.uuid4()), net, layers, None, 0, '', outline=[rnd(p) for p in pts], holes=[list(h) for h in holes], fills={}, prio=prio, name=name, clr=clr, minw=minw,
                          connect=connect, smooth='fillet' if radius else None, radius=radius, island=island, locked=False, teardrop=False), 'z')

    def commit(B):
        tx = {}
        for k, old in B.tx.items():
            new = B.fps.get(k[1:]) if k[0] == '@' else B.items.get(k)
            if new is not old: tx[k] = (old, new)
        B.tx = {}; return tx

    def revert(B, tx=None):
        """undo a committed transaction, or the running one"""
        for k, o in list((tx if tx is not None else B.tx).items()):
            old = o[0] if tx is not None else o
            if k[0] == '@': B.setfp(k[1:], old) if tx is not None else B.fps.__setitem__(k[1:], old)
            else: B.set_(k, old)
        if tx is None: B.tx = {}

    # ------------------------------------------------------------ index
    def idx(B, layer):
        """arrays of the copper on one layer (no fills): items, cores, radii, STRtree over full extents"""
        c = B._idx.get(layer)
        if c is None:
            its = [i for i in B.items.values() if layer in i.layers and (i.k in 'TVP' or (i.k == 'G' and i.d.get('cu')))]
            sh = [i.shape(layer) for i in its]; cores = np.array([s[0] for s in sh], dtype=object); rad = np.array([s[1] for s in sh], float)
            b = shapely.bounds(cores).reshape(-1, 4) if its else np.zeros((0, 4))
            bx = shapely.box(b[:, 0] - rad, b[:, 1] - rad, b[:, 2] + rad, b[:, 3] + rad) if its else []
            c = B._idx[layer] = (its, cores, rad, shapely.STRtree(bx))
        return c

    def holes(B):
        if B._hole is None:
            H = []
            for i in B.items.values():
                if i.k == 'V': H.append((i, i.core, i.d['drill'] / 2))
                elif i.k == 'P' and i.d['hole']: H.append((i, i.d['hole'][0], i.d['hole'][1]))
            g = np.array([h[1] for h in H], dtype=object); r = np.array([h[2] for h in H], float)
            B._hole = ([h[0] for h in H], g, r, shapely.STRtree(shapely.buffer(g, r) if H else []))
        return B._hole

    def bynet(B, net):
        if B._netidx is None:
            d = {}
            for i in B.items.values(): d.setdefault(i.net, []).append(i)
            B._netidx = d
        return B._netidx.get(net, [])

    def of(B, kinds): return [i for i in B.items.values() if i.k in kinds]
