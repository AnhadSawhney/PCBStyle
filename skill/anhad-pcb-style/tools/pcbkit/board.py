"""Board model: pure-Python load of a .kicad_pcb (KiCad 6..10) into plain dicts + shapely helpers.

    B = Board.load(path)
    B.pads      [{ref,num,net,x,y,rot,shape,sx,sy,drill,pth,layers,poly}]  (poly = [[x,y],..] absolute)
    B.tracks    [{layer,a,b,w,net,uuid}]            (arcs are tessellated into tracks with the arc's uuid, arc=True)
    B.vias      [{at,d,drill,net,uuid,layers}]      (layers = every copper layer the via spans)
    B.zones     [{net,layers,priority,outline,keepout,uuid,name,clearance,min_thickness,connect,fills:{layer:[poly..]}}]
    B.edges     [[x1,y1,x2,y2],..] Edge.Cuts incl. footprint cutouts;  B.outline() -> shapely Polygon (with cutout holes)
    B.cu        copper layer names in stack order (F.Cu, In1.Cu.., B.Cu)
    B.nets      set of net names;  B.footprints [{ref,value,lib,x,y,rot,layer,uuid}]
Geometry is in mm, KiCad coordinates (y down)."""
import math, os, re, sys
from . import sexpr

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import kparse  # noqa: E402  (shared low-level parser of the skill)

ARC_SEG = 0.1  # mm chord length used to tessellate arcs/circles


def rot(px, py, deg):
    return kparse.rot(px, py, deg)


def _arc_pts(a, m, b, seg=ARC_SEG):
    """3-point arc -> polyline (includes a and b)."""
    (x1, y1), (x2, y2), (x3, y3) = a, m, b
    d = 2 * (x1 * (y2 - y3) + x2 * (y3 - y1) + x3 * (y1 - y2))
    if abs(d) < 1e-12:
        return [a, b]
    ux = ((x1 * x1 + y1 * y1) * (y2 - y3) + (x2 * x2 + y2 * y2) * (y3 - y1) + (x3 * x3 + y3 * y3) * (y1 - y2)) / d
    uy = ((x1 * x1 + y1 * y1) * (x3 - x2) + (x2 * x2 + y2 * y2) * (x1 - x3) + (x3 * x3 + y3 * y3) * (x2 - x1)) / d
    r = math.hypot(x1 - ux, y1 - uy)
    t1, t2, t3 = (math.atan2(p[1] - uy, p[0] - ux) for p in (a, m, b))
    def norm(t): return t % (2 * math.pi)
    # direction: does going ccw from t1 reach t2 before t3?
    ccw = norm(t2 - t1) < norm(t3 - t1)
    span = norm(t3 - t1) if ccw else -norm(t1 - t3)
    n = max(2, int(abs(span) * r / seg) + 1)
    return [(ux + r * math.cos(t1 + span * k / n), uy + r * math.sin(t1 + span * k / n)) for k in range(n + 1)]


def _circle_pts(c, r, seg=ARC_SEG):
    n = max(12, int(2 * math.pi * r / seg))
    return [(c[0] + r * math.cos(2 * math.pi * k / n), c[1] + r * math.sin(2 * math.pi * k / n)) for k in range(n + 1)]


def pad_polygon(shape, sx, sy, cx, cy, ang, rr=None, seg=ARC_SEG):
    """Pad copper outline as absolute point list. ang = absolute pad angle (deg, KiCad CCW-on-screen)."""
    hx, hy = sx / 2, sy / 2
    if shape == 'circle':
        loc = [(p[0], p[1]) for p in _circle_pts((0, 0), hx, seg)[:-1]]
    elif shape in ('oval',) or (shape == 'roundrect' and rr and rr >= 0.499):
        r = min(hx, hy)
        if hx >= hy:
            c1, c2 = (-(hx - r), 0), (hx - r, 0)
            a1 = [(c2[0] + r * math.cos(t), r * math.sin(t)) for t in [-math.pi / 2 + math.pi * k / 12 for k in range(13)]]
            a2 = [(c1[0] + r * math.cos(t), r * math.sin(t)) for t in [math.pi / 2 + math.pi * k / 12 for k in range(13)]]
        else:
            c1, c2 = (0, -(hy - r)), (0, hy - r)
            a1 = [(r * math.cos(t), c2[1] + r * math.sin(t)) for t in [math.pi * k / 12 for k in range(13)]]
            a2 = [(r * math.cos(t), c1[1] + r * math.sin(t)) for t in [math.pi + math.pi * k / 12 for k in range(13)]]
        loc = a1 + a2
    elif shape == 'roundrect' and rr:
        r = rr * min(sx, sy)
        loc = []
        for (qx, qy, t0) in ((hx - r, hy - r, 0), (-(hx - r), hy - r, 90), (-(hx - r), -(hy - r), 180), (hx - r, -(hy - r), 270)):
            for k in range(5):
                t = math.radians(t0 + 90 * k / 4)
                loc.append((qx + r * math.cos(t), qy + r * math.sin(t)))
    else:  # rect, trapezoid, custom (anchor approx)
        loc = [(-hx, -hy), (hx, -hy), (hx, hy), (-hx, hy)]
    out = []
    for (x, y) in loc:
        dx, dy = rot(x, y, ang)
        out.append([round(cx + dx, 5), round(cy + dy, 5)])
    return out


class Board:
    def __init__(self):
        self.path = None; self.text = ''
        self.pads, self.tracks, self.vias, self.zones, self.edges, self.footprints = [], [], [], [], [], []
        self.cu, self.nets = [], set()
        self.netcode = {}  # old formats: name -> code
        self.raw = None

    # ---------------------------------------------------------------- load
    @classmethod
    def load(cls, path):
        B = cls(); B.path = path
        B.text = open(path, encoding='utf-8').read()
        root = sexpr.parse(B.text); B.raw = root
        kk, kd, val, xy = kparse.kids, kparse.kid, kparse.val, kparse.xy
        L = kd(root, 'layers')
        lays = [(int(l[0]), l[1], l[2]) for l in L[1:] if isinstance(l, list)]
        B.cu = [n for (_, n, t) in lays if n.endswith('.Cu')]
        # stack order: F.Cu, In1..InN, B.Cu
        B.cu.sort(key=lambda n: (0 if n == 'F.Cu' else 2 if n == 'B.Cu' else 1, int(re.sub(r'\D', '', n) or 0)))
        netmap = {}
        for n in kk(root, 'net'):
            if len(n) >= 3: netmap[n[1]] = n[2]; B.netcode[n[2]] = n[1]
        def netname(node):
            k = kd(node, 'net')
            if k is None: return ''
            return k[2] if len(k) >= 3 else netmap.get(k[1], k[1])
        def lay_expand(ls):
            out = []
            for l in ls:
                if l == '*.Cu': out += B.cu
                elif l == 'F&B.Cu': out += ['F.Cu', 'B.Cu']
                elif l.endswith('.Cu') and l in B.cu: out.append(l)
            return list(dict.fromkeys(out))
        B._lay_expand = lay_expand
        # tracks
        for s in kk(root, 'segment'):
            B.tracks.append({'layer': val(s, 'layer'), 'a': xy(s, 'start'), 'b': xy(s, 'end'), 'w': val(s, 'width', cast=float),
                             'net': netname(s), 'uuid': val(s, 'uuid') or val(s, 'tstamp'), 'locked': 'locked' in s or val(s, 'locked') == 'yes'})
        for s in kk(root, 'arc'):
            pts = _arc_pts(xy(s, 'start'), xy(s, 'mid'), xy(s, 'end'))
            for p, q in zip(pts, pts[1:]):
                B.tracks.append({'layer': val(s, 'layer'), 'a': p, 'b': q, 'w': val(s, 'width', cast=float), 'net': netname(s),
                                 'uuid': val(s, 'uuid') or val(s, 'tstamp'), 'arc': True})
        for v in kk(root, 'via'):
            lk = kd(v, 'layers'); ls = [x for x in (lk[1:] if lk else []) if isinstance(x, str)]
            vt = v[1] if len(v) > 1 and isinstance(v[1], str) else 'through'
            if vt in ('blind', 'micro') and len(ls) == 2 and ls[0] in B.cu and ls[1] in B.cu:
                i0, i1 = sorted((B.cu.index(ls[0]), B.cu.index(ls[1]))); span = B.cu[i0:i1 + 1]
            else:
                span = list(B.cu)
            B.vias.append({'at': xy(v, 'at'), 'd': val(v, 'size', cast=float), 'drill': val(v, 'drill', cast=float), 'net': netname(v),
                           'uuid': val(v, 'uuid') or val(v, 'tstamp'), 'layers': span, 'type': vt,
                           'locked': 'locked' in v or val(v, 'locked') == 'yes'})
        # footprints / pads / footprint edge cuts
        for f in kk(root, 'footprint') + kk(root, 'module'):
            at = kd(f, 'at'); fx, fy = float(at[1]), float(at[2])
            frot = float(at[3]) if len(at) > 3 and not isinstance(at[3], list) else 0.0
            ref = ''; value = ''
            for p in kk(f, 'property'):
                if p[1] == 'Reference': ref = p[2]
                if p[1] == 'Value': value = p[2]
            for t in kk(f, 'fp_text'):
                if t[1] == 'reference': ref = t[2]
                if t[1] == 'value': value = t[2]
            B.footprints.append({'ref': ref, 'value': value, 'lib': f[1], 'x': fx, 'y': fy, 'rot': frot, 'layer': val(f, 'layer'),
                                 'uuid': val(f, 'uuid') or val(f, 'tstamp')})
            for p in kk(f, 'pad'):
                pat = kd(p, 'at'); px, py = float(pat[1]), float(pat[2])
                prot = float(pat[3]) if len(pat) > 3 and not isinstance(pat[3], list) else 0.0
                dx, dy = rot(px, py, frot)
                size = kd(p, 'size'); sx, sy = (float(size[1]), float(size[2])) if size else (0, 0)
                drill = kd(p, 'drill'); dval = None
                if drill is not None:
                    nums = [x for x in drill[1:] if isinstance(x, str) and re.match(r'^[0-9.]+$', x)]
                    dval = float(nums[0]) if nums else None
                lk = kd(p, 'layers'); ls = lay_expand([x for x in (lk[1:] if lk else []) if isinstance(x, str)])
                if not ls: continue
                shape = p[3] if len(p) > 3 and isinstance(p[3], str) else 'rect'
                cx, cy = fx + dx, fy + dy
                B.pads.append({'ref': ref, 'num': p[1], 'type': p[2], 'shape': shape, 'x': cx, 'y': cy, 'rot': prot,
                               'sx': sx, 'sy': sy, 'drill': dval, 'net': netname(p), 'layers': ls, 'pth': p[2] == 'thru_hole',
                               'poly': pad_polygon(shape, sx, sy, cx, cy, prot, val(p, 'roundrect_rratio', cast=float)),
                               'fp_rot': frot})
            for g in kk(f, 'fp_line') + kk(f, 'fp_arc') + kk(f, 'fp_circle') + kk(f, 'fp_rect') + kk(f, 'fp_poly'):
                if val(g, 'layer') != 'Edge.Cuts': continue
                T = lambda p: (fx + rot(p[0], p[1], frot)[0], fy + rot(p[0], p[1], frot)[1])
                B._add_edge(g, T)
        for g in [c for c in root[1:] if isinstance(c, list) and c and c[0] in ('gr_line', 'gr_arc', 'gr_circle', 'gr_rect', 'gr_poly')]:
            if val(g, 'layer') == 'Edge.Cuts':
                B._add_edge(g, lambda p: p)
        # zones
        for z in kk(root, 'zone'):
            lay = val(z, 'layer'); lk = kd(z, 'layers')
            layers = lay_expand([x for x in (lk[1:] if lk else ([lay] if lay else [])) if isinstance(x, str)])
            poly = kd(z, 'polygon'); pts = []
            if poly:
                pn = kd(poly, 'pts'); pts = [(float(p[1]), float(p[2])) for p in kk(pn, 'xy')] if pn else []
            fills = {}
            for fp in kk(z, 'filled_polygon'):
                pn = kd(fp, 'pts')
                if pn: fills.setdefault(val(fp, 'layer'), []).append([(float(p[1]), float(p[2])) for p in kk(pn, 'xy')])
            cp = kd(z, 'connect_pads')
            fill = kd(z, 'fill')
            B.zones.append({'net': val(z, 'net_name') or netname(z), 'layers': layers, 'priority': val(z, 'priority', cast=int, default=0),
                            'outline': pts, 'keepout': kd(z, 'keepout') is not None, 'uuid': val(z, 'uuid') or val(z, 'tstamp'),
                            'name': val(z, 'name'), 'clearance': val(cp, 'clearance', cast=float) if cp else None,
                            'min_thickness': val(z, 'min_thickness', cast=float),
                            'connect': (cp[1] if cp and len(cp) > 1 and isinstance(cp[1], str) else 'thermal'),
                            'keepout_rules': {k[0]: k[1] for k in (kd(z, 'keepout') or [])[1:] if isinstance(k, list) and len(k) > 1},
                            'filled': bool(fills), 'fills': fills,
                            'island_removal': val(fill, 'island_removal_mode') if fill else None})
        B.nets = {p['net'] for p in B.pads} | {t['net'] for t in B.tracks} | {v['net'] for v in B.vias} | {z['net'] for z in B.zones}
        B.nets.discard('')
        return B

    def _add_edge(self, g, T):
        kd, xy = kparse.kid, kparse.xy
        h = g[0].split('_', 1)[1]
        if h == 'line':
            a, b = T(xy(g, 'start')), T(xy(g, 'end')); self.edges.append([a[0], a[1], b[0], b[1]])
        elif h == 'arc':
            if kd(g, 'mid') is not None:
                pts = _arc_pts(T(xy(g, 'start')), T(xy(g, 'mid')), T(xy(g, 'end')))
            else:  # legacy: start=centre, end=start point, angle
                c, s0 = xy(g, 'start'), xy(g, 'end'); ang = kparse.val(g, 'angle', cast=float) or 0
                r = math.hypot(s0[0] - c[0], s0[1] - c[1]); t0 = math.atan2(s0[1] - c[1], s0[0] - c[0])
                n = max(4, int(abs(math.radians(ang)) * r / ARC_SEG))
                pts = [T((c[0] + r * math.cos(t0 + math.radians(ang) * k / n), c[1] + r * math.sin(t0 + math.radians(ang) * k / n))) for k in range(n + 1)]
            for p, q in zip(pts, pts[1:]): self.edges.append([p[0], p[1], q[0], q[1]])
        elif h == 'circle':
            c, e = T(xy(g, 'center')), T(xy(g, 'end')); pts = _circle_pts(c, math.hypot(e[0] - c[0], e[1] - c[1]))
            for p, q in zip(pts, pts[1:]): self.edges.append([p[0], p[1], q[0], q[1]])
        elif h == 'rect':
            (x1, y1), (x2, y2) = xy(g, 'start'), xy(g, 'end')
            pts = [T(p) for p in ((x1, y1), (x2, y1), (x2, y2), (x1, y2), (x1, y1))]
            for p, q in zip(pts, pts[1:]): self.edges.append([p[0], p[1], q[0], q[1]])
        elif h == 'poly':
            pn = kd(g, 'pts'); pts = [T((float(p[1]), float(p[2]))) for p in kparse.kids(pn, 'xy')] if pn else []
            pts.append(pts[0]) if pts else None
            for p, q in zip(pts, pts[1:]): self.edges.append([p[0], p[1], q[0], q[1]])

    # ---------------------------------------------------------------- helpers
    def bbox(self):
        xs = [e[0] for e in self.edges] + [e[2] for e in self.edges]
        ys = [e[1] for e in self.edges] + [e[3] for e in self.edges]
        if not xs:
            xs = [p['x'] for p in self.pads]; ys = [p['y'] for p in self.pads]
        return [min(xs), min(ys), max(xs), max(ys)]

    def outline(self):
        """Board area as shapely (Multi)Polygon: largest closed edge loop minus inner loops (cutouts)."""
        from shapely.geometry import LineString
        from shapely.ops import polygonize, unary_union
        snap = lambda v: round(v, 3)
        lines = [LineString([(snap(e[0]), snap(e[1])), (snap(e[2]), snap(e[3]))]) for e in self.edges if (snap(e[0]), snap(e[1])) != (snap(e[2]), snap(e[3]))]
        polys = sorted(polygonize(unary_union(lines)), key=lambda p: -p.area)
        if not polys:
            from shapely.geometry import box
            return box(*self.bbox())
        # faces from polygonize may carry holes; classify every closed ring by how many other rings contain it (even-odd)
        from shapely.geometry import Polygon as _P
        rings = sorted({tuple(p.exterior.coords) for p in polys}, key=lambda r: -_P(r).area)
        rp = [_P(r).buffer(0) for r in rings]
        res = None
        for i, p in enumerate(rp):
            pt = p.representative_point()
            depth = sum(1 for j, q in enumerate(rp) if j != i and q.area > p.area and q.contains(pt))
            if depth % 2 == 0:
                res = p if res is None else res.union(p)
            elif res is not None:
                res = res.difference(p)
        return res.buffer(0)

    def fp(self, ref):
        return [p for p in self.pads if p['ref'] == ref]

    def pad(self, ref, num):
        for p in self.pads:
            if p['ref'] == ref and str(p['num']) == str(num): return p
        return None

    def copper_on(self, layer, nets=None, exclude_nets=(), zones=True):
        """[(shapely geom, net, kind, ref)] of all copper on a layer."""
        from shapely.geometry import LineString, Point, Polygon
        out = []
        ok = lambda n: (nets is None or n in nets) and n not in exclude_nets
        for t in self.tracks:
            if t['layer'] == layer and ok(t['net']):
                out.append((LineString([t['a'], t['b']]).buffer(t['w'] / 2, 8) if t['a'] != t['b'] else Point(t['a']).buffer(t['w'] / 2), t['net'], 'track', t['uuid']))
        for v in self.vias:
            if layer in v['layers'] and ok(v['net']):
                out.append((Point(v['at']).buffer(v['d'] / 2, 12), v['net'], 'via', v['uuid']))
        for p in self.pads:
            if layer in p['layers'] and ok(p['net']):
                out.append((Polygon(p['poly']).buffer(0), p['net'], 'pad', p['ref'] + '.' + str(p['num'])))
        if zones:
            for z in self.zones:
                if z['keepout'] or not ok(z['net']): continue
                for poly in z['fills'].get(layer, []):
                    if len(poly) >= 3: out.append((Polygon(poly).buffer(0), z['net'], 'zone', z['uuid']))
        return out

    def keepouts(self, layer, what='tracks'):
        """shapely polygons of rule areas forbidding `what` (tracks|vias|pads|copperpour|footprints) on layer."""
        from shapely.geometry import Polygon
        out = []
        for z in self.zones:
            if z['keepout'] and layer in z['layers'] and z['keepout_rules'].get(what) == 'not_allowed' and len(z['outline']) >= 3:
                out.append(Polygon(z['outline']).buffer(0))
        return out

    def to_geom_json(self):
        """Legacy scratch 'geom.json' (lists) used by the LEDJacket scratch scripts."""
        return {'tracks': [[t['layer'], t['a'][0], t['a'][1], t['b'][0], t['b'][1], t['w'], t['net'], t['uuid']] for t in self.tracks],
                'vias': [[v['at'][0], v['at'][1], v['d'], v['net'], v['uuid']] for v in self.vias],
                'pads': [[l, p['ref'] + '.' + str(p['num']), p['net'], p['poly'], p['pth']] for p in self.pads for l in p['layers']],
                'zones': [[l, z['net'], z['priority'], poly] for z in self.zones if not z['keepout'] for l, ps in z['fills'].items() for poly in ps],
                'edges': self.edges}


def load(path):
    return Board.load(path)
