"""Negotiated-congestion (PathFinder) octilinear router, built for Anhad's style. No freerouting.

Each connection = ONE constant-width track (R14) on ONE layer when possible; a layer change costs `via_cost`
(0 = no new vias at all; vias only at sites where a 0.6/0.3 via clears every layer). Connections are routed
together: overlaps are allowed during negotiation with rising present/history costs until none remain.

    from pcbkit import board, connect, route
    B = board.load(p); conns = connect.ratsnest(B, regex='^/DI_')
    res = route.route(B, conns, layers={'In4.Cu':1.0,'In1.Cu':1.2}, width=0.25, via_cost=0)
    res['spec'] -> edit spec (paths+vias, tag), res['report'] -> per-connection status

Terminals: pad / via / free track end. Elongated pads are left along their long axis only (R3 straight stub).
Grid default 0.05 mm (coordinates land on the 0.05 grid; ends snap exactly onto pad/via centres).
Config knobs: turn (bend penalty, cells), layers {name: cost multiplier}, keepout {layer: [[x0,y0,x1,y1]..]},
zone_cost {net: mult} (discourage running through pours of these nets, e.g. {'GND':1.5} to avoid fencing planes),
region [x0,y0,x1,y1] (default bbox of connections + margin)."""
import json, math, time
import numpy as np
from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import unary_union
try:
    import cairocffi as cairo
except Exception:  # pragma: no cover
    import cairo
from . import kernels as K

DX, DY = K.DX, K.DY


class Grid:
    def __init__(self, region, g):
        x0, y0, x1, y1 = region
        self.g = g
        self.x0 = math.floor(x0 / g) * g; self.y0 = math.floor(y0 / g) * g
        self.NX = int(math.ceil((x1 - self.x0) / g)) + 1; self.NY = int(math.ceil((y1 - self.y0) / g)) + 1

    def ij(self, p): return int(round((p[0] - self.x0) / self.g)), int(round((p[1] - self.y0) / self.g))
    def xy(self, i, j): return (round(self.x0 + i * self.g, 4), round(self.y0 + j * self.g, 4))

    def surface(self):
        s = cairo.ImageSurface(cairo.FORMAT_A8, self.NX, self.NY); c = cairo.Context(s)
        c.scale(1 / self.g, 1 / self.g); c.translate(-self.x0 + self.g / 2, -self.y0 + self.g / 2)
        c.set_line_cap(cairo.LINE_CAP_ROUND); c.set_line_join(cairo.LINE_JOIN_ROUND)
        return s, c

    def arr(self, s):
        s.flush(); st = s.get_stride()
        return np.frombuffer(s.get_data(), np.uint8).reshape(self.NY, st)[:, :self.NX] > 0

    def raster_geom(self, geoms):
        """shapely polygons -> bool mask of cells whose centre is inside."""
        s, c = self.surface()
        for g in geoms:
            for p in getattr(g, 'geoms', [g]):
                if p.is_empty or p.geom_type != 'Polygon': continue
                for ring in [p.exterior] + list(p.interiors):
                    pts = list(ring.coords); c.move_to(*pts[0])
                    for q in pts[1:]: c.line_to(*q)
                    c.close_path()
                c.set_fill_rule(cairo.FILL_RULE_EVEN_ODD); c.fill()
        return self.arr(s)


def _poly(c, pts):
    c.move_to(*pts[0])
    for p in pts[1:]: c.line_to(*p)
    c.close_path()


def obstacle_map(B, Gd, layer, infl, nets_skip=(), edge=0.5, w=0.25, keepouts=(), zone_block=(), skip_uuids=()):
    """bool[NY,NX]: True where a track CENTRELINE of half-width w/2 may not go (other copper + infl, edge, keepouts)."""
    s, c = Gd.surface()
    g = Gd.g
    # outside the board
    c.rectangle(Gd.x0 - 5, Gd.y0 - 5, Gd.NX * g + 10, Gd.NY * g + 10); c.fill()
    c.set_operator(cairo.OPERATOR_CLEAR)
    ol = B.outline()
    for p in getattr(ol, 'geoms', [ol]):
        _poly(c, list(p.exterior.coords)); c.fill()
    c.set_operator(cairo.OPERATOR_OVER)
    for p in getattr(ol, 'geoms', [ol]):
        for h in p.interiors:
            _poly(c, list(h.coords)); c.fill()
    c.set_line_width(2 * (edge + w / 2))
    for e in B.edges: c.move_to(e[0], e[1]); c.line_to(e[2], e[3]); c.stroke()
    for t in B.tracks:
        if t['layer'] == layer and t['net'] not in nets_skip and t['uuid'] not in skip_uuids:
            c.set_line_width(t['w'] + 2 * infl); c.move_to(*t['a']); c.line_to(*t['b']); c.stroke()
    for v in B.vias:
        if layer in v['layers'] and v['net'] not in nets_skip and v['uuid'] not in skip_uuids:
            c.arc(v['at'][0], v['at'][1], v['d'] / 2 + infl, 0, 2 * math.pi); c.fill()
    c.set_line_width(2 * infl)
    for p in B.pads:
        if layer in p['layers'] and p['net'] not in nets_skip:
            _poly(c, p['poly']); c.fill_preserve(); c.stroke()
    for z in B.zones:
        if z['keepout'] and layer in z['layers'] and z['keepout_rules'].get('tracks') == 'not_allowed' and len(z['outline']) >= 3:
            _poly(c, z['outline']); c.fill_preserve(); c.stroke()
        elif not z['keepout'] and z['net'] in zone_block:
            for poly in z['fills'].get(layer, []):
                _poly(c, poly); c.fill_preserve(); c.stroke()
    for k in keepouts:
        c.rectangle(k[0], k[1], k[2] - k[0], k[3] - k[1]); c.fill()
    return Gd.arr(s)


def _disk(r):
    rr = int(math.ceil(r))
    return np.array([(a, b) for a in range(-rr, rr + 1) for b in range(-rr, rr + 1) if a * a + b * b < r * r - 1e-6] or [(0, 0)], np.int64)


def _pad_axis(p):
    """unit vectors of the pad long axis (both directions) for elongated pads, else None."""
    if p['shape'] == 'circle' or abs(p['sx'] - p['sy']) < 0.05 * max(p['sx'], p['sy']) or min(p['sx'], p['sy']) <= 0: return None
    a = math.radians(p['rot']) + (0 if p['sx'] > p['sy'] else math.pi / 2)
    ux, uy = math.cos(a), -math.sin(a)
    return (ux, uy)


class Terminal:
    """A connection end: exact centre, layers, the free cells (per layer) where the route may start/end, start dirs."""
    def __init__(self, anchor, B, Gd, layers, infl, w, others_geom, own_geom=None):
        self.a = anchor; self.at = tuple(anchor['at']); self.kind = anchor['kind']
        self.layers = [l for l in anchor['layers'] if l in layers]
        self.cells = {}  # layer -> list of (i,j)
        p = anchor.get('pad')
        if self.kind == 'pad' and p is not None:
            shape = Polygon(p['poly']).buffer(0)
            ax = _pad_axis(p)
            if ax is not None:
                L = max(p['sx'], p['sy']) / 2 + 0.6
                corr = LineString([(self.at[0] - ax[0] * L, self.at[1] - ax[1] * L), (self.at[0] + ax[0] * L, self.at[1] + ax[1] * L)]).buffer(min(w, min(p['sx'], p['sy'])) / 2 + Gd.g * 0.75, cap_style=2)
                zone = corr
            else:
                zone = shape.buffer(infl)
            self.width = min(p['sx'], p['sy'])
        elif self.kind == 'via':
            zone = Point(self.at).buffer(anchor.get('d', 0.6) / 2 + infl if 'd' in anchor else 0.3 + infl); self.width = None
        else:
            zone = Point(self.at).buffer(max(infl, Gd.g * 2)); self.width = anchor.get('w')
        self.zone = zone
        for l in self.layers:
            z = zone
            if self.kind == 'track_end' and own_geom and own_geom.get(l) is not None:
                # the track's own halo surrounds its end: open it locally so the route can leave (same net, no clearance issue)
                z = z.union(own_geom[l].intersection(Point(self.at).buffer(1.0)))
            z = z.difference(others_geom.get(l)) if others_geom.get(l) is not None else z
            m = Gd.raster_geom([z])
            jj, ii = np.nonzero(m)
            self.cells[l] = list(zip(ii.tolist(), jj.tolist()))
        self.ci = Gd.ij(self.at)


def _octi_join(a, b):
    """two-segment octilinear connection a->b: diagonal first then straight."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    if abs(dx) < 1e-6 or abs(dy) < 1e-6 or abs(abs(dx) - abs(dy)) < 1e-6: return [a, b]
    m = min(abs(dx), abs(dy))
    mid = (a[0] + math.copysign(m, dx), a[1] + math.copysign(m, dy))
    return [a, mid, b]


def _line_isect(p, d, q, e):
    den = d[0] * e[1] - d[1] * e[0]
    if abs(den) < 1e-12: return None
    t = ((q[0] - p[0]) * e[1] - (q[1] - p[1]) * e[0]) / den
    return (p[0] + d[0] * t, p[1] + d[1] * t)


def simplify(pts):
    out = [pts[0]]
    for k in range(1, len(pts) - 1):
        a, b, c = out[-1], pts[k], pts[k + 1]
        d1 = (b[0] - a[0], b[1] - a[1]); d2 = (c[0] - b[0], c[1] - b[1])
        if abs(d1[0] * d2[1] - d1[1] * d2[0]) < 1e-9 and d1[0] * d2[0] + d1[1] * d2[1] >= 0: continue
        out.append(b)
    out.append(pts[-1])
    return [p for i, p in enumerate(out) if i == 0 or math.hypot(p[0] - out[i - 1][0], p[1] - out[i - 1][1]) > 1e-6]


def snap_end(pts, C):
    """Make pts start exactly at C while keeping every segment octilinear: slide the first run parallel to itself."""
    pts = list(pts)
    if math.hypot(pts[0][0] - C[0], pts[0][1] - C[1]) < 1e-6: return pts
    if len(pts) >= 3:
        d1 = (pts[1][0] - pts[0][0], pts[1][1] - pts[0][1]); d2 = (pts[2][0] - pts[1][0], pts[2][1] - pts[1][1])
        X = _line_isect(C, d1, pts[1], d2)
        if X is not None and math.hypot(X[0] - pts[1][0], X[1] - pts[1][1]) < 0.2:
            # moved vertex must stay on the same side (not reverse first run)
            if (X[0] - C[0]) * d1[0] + (X[1] - C[1]) * d1[1] > 1e-6:
                return [tuple(C), (round(X[0], 5), round(X[1], 5))] + pts[2:]
    return simplify(_octi_join(tuple(C), pts[0]) + pts[1:])


def _cells_to_runs(path, Gd, LAY):
    """kernel path (k,4: l,i,j,d) -> list of (layer, [xy..]) runs and via cells"""
    runs, vias = [], []
    cur = []; lcur = int(path[0, 0])
    for (l, i, j, d) in path:
        l = int(l)
        if l != lcur:
            runs.append((lcur, cur)); vias.append((int(i), int(j))); cur = [Gd.xy(int(i), int(j))]; lcur = l
        else:
            cur.append(Gd.xy(int(i), int(j)))
    runs.append((lcur, cur))
    return runs, vias


def _as_list(x):
    """an end spec -> list of anchor specs ([x,y] point, 'REF.PAD', anchor dict, or a list of those)"""
    if isinstance(x, (list, tuple)) and len(x) == 2 and all(isinstance(v, (int, float)) for v in x): return [x]
    if isinstance(x, (list, tuple)): return list(x)
    return [x]


def route(B, conns, layers, width=0.25, clear=0.15, edge=0.5, grid=0.05, turn=4.0, via_cost=0.0, via=(0.6, 0.3),
          iters=40, budget=600, region=None, margin=4.0, keepout=None, via_keepout=(), zone_cost=None, zone_block=(),
          pres0=0.5, pres_cap=30.0, hfac=0.3, geodesic=True, turn90=None, maxexp=6_000_000, tag='route', verbose=True, hug=0.0,
          pools=None, bridge=False, follow=None, follow_nets=(), polish=0, polish_turn=None, polish_hug=0.0, polish_keep_src=True,
          protect=()):
    """Route `conns` together. Per connection (dict) keys:
      net; a, b: end spec(s) — anchor dict | [x,y] | 'REF.PAD' | list of them (multi-seed: any one of them may be used);
      pool: name in `pools` instead of `a` (pin/output swap: each pool anchor feeds at most one connection; the route takes
            the chosen source's net and the destination island is renamed to it, see spec setnet/padnet);
      layers: allowed layers (subset of `layers`); via_cost: per-connection override; bridge: per-connection override;
      group + follow=[k, D_mm(, pitch_mm)] (+ follow_nets): cost rises (to +k at D away) with the distance from the target
            centre-to-centre pitch to the group's other lanes (default pitch = width+clear = tight bundle; give the pad pitch
            for a pitch-preserving bus) -> parallel lanes.
    bridge=True: when no single layer joins the ends (or a via saves > via_cost), plan ONE via at the cheapest all-layer-clear
      site (geodesic distance from both ends), then route both legs single-layer. polish=N: rounds of rip-up/re-route with
      every other route fixed (straighter, fewer bends; polish_hug>0 pulls lanes against neighbours = bundling)."""
    T0 = time.time()
    turn90 = 4.0 * turn if turn90 is None else turn90
    log = (lambda *a: print(*a, flush=True)) if verbose else (lambda *a: None)
    from . import connect
    LAY = list(layers.keys()); lmul = np.array([float(layers[k]) for k in LAY], np.float32)
    if region is None:  # whole board: a cropped window silently cuts lanes along the board edge
        bb = B.bbox(); region = [bb[0] - 0.5, bb[1] - 0.5, bb[2] + 0.5, bb[3] + 0.5]
    Gd = Grid(region, grid); NX, NY = Gd.NX, Gd.NY; L_ = len(LAY)
    infl = clear + width / 2
    log('grid %dx%d x %d layers @%.3f, region %s' % (NX, NY, L_, grid, [round(v, 2) for v in region]))
    keepout = keepout or {}
    li_of = {l: i for i, l in enumerate(LAY)}
    # ---- normalise connections: resolve ends, pools
    pools = pools or {}
    pool_anchors = {name: [connect.anchor_at(B, s) for s in lst] for name, lst in pools.items()}
    conns = [dict(c) for c in conns]
    for c in conns:
        if c.get('pool'):
            if c['pool'] not in pool_anchors: raise ValueError('unknown pool %s' % c['pool'])
            c['_A'] = [dict(a, _key=(c['pool'], q)) for q, a in enumerate(pool_anchors[c['pool']])]
        else:
            c['_A'] = [connect.anchor_at(B, s) for s in _as_list(c['a'])]
        c['_B'] = [connect.anchor_at(B, s) for s in _as_list(c['b'])]
        c.setdefault('net', c['_B'][0].get('net') if c.get('pool') else c['_A'][0].get('net'))
        if 'dist' not in c:
            c['dist'] = min(math.hypot(a['at'][0] - b['at'][0], a['at'][1] - b['at'][1]) for a in c['_A'] for b in c['_B'])
    vcost_of = lambda c: float(c.get('via_cost', via_cost))
    t = time.time()
    blk = np.stack([obstacle_map(B, Gd, l, infl, edge=edge, w=width, keepouts=keepout.get(l, []), zone_block=zone_block) for l in LAY]).astype(np.uint8)
    log('obstacles %.1fs' % (time.time() - t))
    base = np.ones((L_, NY, NX), np.float32)
    if zone_cost:
        for li, l in enumerate(LAY):
            for z in B.zones:
                if z['keepout'] or z['net'] not in zone_cost: continue
                polys = [Polygon(p).buffer(0) for p in z['fills'].get(l, []) if len(p) >= 3]
                if polys:
                    m = Gd.raster_geom(polys); base[li][m] = np.maximum(base[li][m], float(zone_cost[z['net']]))
    from scipy.ndimage import binary_dilation, distance_transform_edt, label as _label
    if hug:
        for li in range(L_):
            ring = binary_dilation(blk[li] > 0, iterations=max(1, int(round(0.5 * width / grid)))) & ~(blk[li] > 0)
            base[li][ring] *= (1.0 - hug)
    # via sites (any connection may add vias)
    VR = via[0] / 2
    vsite = np.zeros((NY, NX), np.uint8)
    if any(vcost_of(c) > 0 for c in conns):
        vsite[:] = 1
        for l in B.cu:
            vm = obstacle_map(B, Gd, l, clear + VR, edge=edge, w=via[0], keepouts=keepout.get(l, []), zone_block=zone_block)
            vsite &= (~vm).astype(np.uint8)
        for k in via_keepout:
            a0, b0 = Gd.ij(k[:2]); a1, b1 = Gd.ij(k[2:]); vsite[max(0, b0):b1 + 1, max(0, a0):a1 + 1] = 0
        log('via sites', int(vsite.sum()))
    from .check import Ctx
    ctx = Ctx(B)

    def mkterm(end, net):
        near, own = {}, {}
        for l in LAY:
            if l not in end['layers']: continue
            its = ctx.near(l, Point(end['at']), 3.0)
            obs = [g.buffer(infl) for (g, n, k_, r) in its if n != net and n != end.get('net')]
            near[l] = unary_union(obs) if obs else None
            mine = [g.buffer(infl) for (g, n, k_, r) in its if n == net or n == end.get('net')]
            own[l] = unary_union(mine) if mine else None
        T = Terminal(end, B, Gd, LAY, infl, width, near, own); T.key = end.get('_key'); T.net = end.get('net') or net
        return T

    def allowed(c):
        return [l for l in LAY if l in (c.get('layers') or LAY)]

    terms = []
    for c in conns:
        al = allowed(c)
        TA = [mkterm(a, c['net']) for a in c['_A']]; TB = [mkterm(b, c['net']) for b in c['_B']]
        for T in TA + TB: T.cells = {l: v for l, v in T.cells.items() if l in al}
        terms.append((TA, TB))
    comp = None; reach = []

    def components():
        nonlocal comp, reach
        free = blk == 0
        for TA, TB in terms:
            for T in TA + TB:
                for l, cells in T.cells.items():
                    li = li_of[l]
                    for (i, j) in cells:
                        if 0 <= i < NX and 0 <= j < NY: free[li, j, i] = True
        comp = [(_label(free[li])[0]) for li in range(L_)]  # 4-connected: diagonal moves need both orthogonal neighbours free

        def cc(li, T):
            i, j = T.ci
            return comp[li][j, i] if 0 <= i < NX and 0 <= j < NY else 0
        reach = []
        for k, (TA, TB) in enumerate(terms):
            ok = []
            for l in LAY:
                li = li_of[l]
                ca = {cc(li, T) for T in TA if l in T.cells} - {0}; cb = {cc(li, T) for T in TB if l in T.cells} - {0}
                if ca & cb: ok.append(l)
            reach.append(ok)
    components()
    log('single-layer reachable: %d/%d connections' % (sum(1 for r in reach if r), len(conns)))
    fields = {}

    def field(seeds, vc=0.0, lset=None):
        """geodesic distance (cells) to `seeds` [(li,i,j)] on each layer's free space (FMM), inf outside the seeds' components.
        vc>0: a layer may also be reached through one via (min over layers + vc); still-unreachable cells get octile+vc."""
        lset = tuple(range(L_)) if lset is None else tuple(lset)
        key = (tuple(sorted(seeds)), round(vc, 3), lset)
        if key in fields: return fields[key]
        hf = np.full((L_, NY, NX), np.float32(1e30), np.float32)
        if geodesic:
            import skfmm
            for li in lset:
                gc = [(i, j) for (l, i, j) in seeds if l == li and 0 <= i < NX and 0 <= j < NY]
                labs = {int(comp[li][j, i]) for (i, j) in gc} - {0}
                if not labs: continue
                m = np.isin(comp[li], list(labs))
                phi = np.ones((NY, NX))
                for (i, j) in gc: phi[j, i] = -1
                d = skfmm.distance(np.ma.MaskedArray(phi, ~m), dx=1.0)
                dd = np.ma.filled(d, 1e30).astype(np.float32); dd[~m] = 1e30
                hf[li] = np.maximum(dd - 1.0, 0)  # admissible: fmm distance is from the zero contour
        if vc > 0 or not geodesic:
            jj, ii = np.mgrid[0:NY, 0:NX]
            octl = np.full((NY, NX), np.float32(1e30), np.float32)
            for (i, j) in {(i, j) for (l, i, j) in seeds}:
                dx = np.abs(ii - i); dy = np.abs(jj - j)
                octl = np.minimum(octl, (np.maximum(dx, dy) + 0.41421356 * np.minimum(dx, dy)).astype(np.float32))
            if not geodesic:
                for li in lset: hf[li] = octl
            else:
                hm = hf[list(lset)].min(axis=0) + np.float32(vc)
                for li in lset: hf[li] = np.minimum(hf[li], hm); hf[li] = np.where(hf[li] > 1e29, octl + np.float32(vc), hf[li])
        if len(fields) > 160: fields.clear()
        with np.errstate(over='ignore'): fields[key] = hf.astype(np.float16)  # halves memory; inf stays inf (pruned)
        return fields[key]

    # ---- bridge planning: one via per connection at the cheapest all-layer-clear site
    planned = []  # {'at','net_of': k, 'layers':(La,Lb)}
    if any(vcost_of(c) > 0 and c.get('bridge', bridge) for c in conns):
        vs = vsite.astype(bool).copy()
        rv_sp = (via[0] + clear) / grid; dk_sp = _disk(rv_sp)
        rv_bl = (VR + infl) / grid; dk_bl = _disk(rv_bl)
        newc, newt = [], []
        for k, c in enumerate(conns):
            vc = vcost_of(c)
            if not (vc > 0 and c.get('bridge', bridge)):
                newc.append(c); newt.append(terms[k]); continue
            TA, TB = terms[k]; al = [li_of[l] for l in allowed(c)]
            sa = [(li_of[l], T.ci[0], T.ci[1]) for T in TA for l in T.cells]; sb = [(li_of[l], T.ci[0], T.ci[1]) for T in TB for l in T.cells]
            DS = field(sa, 0.0, al).astype(np.float32); DD = field(sb, 0.0, al).astype(np.float32)
            direct = min([float(DS[l, j, i]) for (l, i, j) in sb if l in al] or [1e30])
            best = None
            for La in al:
                for Lb in al:
                    if La == Lb: continue
                    tot = np.where(vs, DS[La] + DD[Lb], np.float32(1e30)); q = int(np.argmin(tot))
                    if tot.flat[q] < 1e29 and (best is None or tot.flat[q] < best[0]): best = (float(tot.flat[q]), La, Lb, (q % NX, q // NX))
            if best is None or (direct < 1e29 and direct <= best[0] + vc):
                if direct >= 1e29: log('  bridge: no via site joins %s' % c['net'])
                newc.append(c); newt.append(terms[k]); continue
            est, La, Lb, (vi, vj) = best
            at = Gd.xy(vi, vj)
            for (a_, b_) in dk_sp:
                if 0 <= vi + a_ < NX and 0 <= vj + b_ < NY: vs[vj + b_, vi + a_] = False
            for (a_, b_) in dk_bl:
                if 0 <= vi + a_ < NX and 0 <= vj + b_ < NY: blk[:, vj + b_, vi + a_] = 1
            V = {'at': at, 'kind': 'via', 'd': via[0], 'ref': None, 'net': c['net']}
            pid = len(planned); planned.append({'at': list(at), 'parent': k, 'layers': (LAY[La], LAY[Lb]), 'net': c['net']})
            log('  bridge %s via %s -> %s at %s (est %.1f mm, direct %s)' % (c['net'], LAY[La], LAY[Lb], at, est * grid, 'none' if direct >= 1e29 else '%.1f mm' % (direct * grid)))
            c1 = dict(c, via_cost=0.0, bridge=False, layers=[LAY[La]], _leg=(pid, 1), _B=[dict(V, layers=[LAY[La]])])
            c2 = dict(c, via_cost=0.0, bridge=False, layers=[LAY[Lb]], _leg=(pid, 2), _A=[dict(V, layers=[LAY[Lb]])], pool=None, _pooled=bool(c.get('pool')))
            for cn, ends in ((c1, None), (c2, None)):
                TA2 = [mkterm(a, c['net']) for a in cn['_A']]; TB2 = [mkterm(b, c['net']) for b in cn['_B']]
                for T in TA2 + TB2: T.cells = {l: v for l, v in T.cells.items() if l in cn['layers']}
                newc.append(cn); newt.append((TA2, TB2))
        conns, terms = newc, newt
        if planned:
            fields.clear(); components()
            log('bridges planned %d; single-layer reachable now %d/%d' % (len(planned), sum(1 for r in reach if r), len(conns)))
    NC = len(conns)
    offs = _disk((width + clear) / grid)
    voffs_st = _disk((VR + clear + width / 2) / grid)
    rc = max(VR + clear + width / 2 - (width + clear), 0) / grid
    voffs_chk = np.array([(a, b) for a in range(-3, 4) for b in range(-3, 4) if a * a + b * b <= rc * rc + 1e-6] or [(0, 0)], np.int64)
    occ = np.zeros((L_, NY, NX), np.float32); hist = np.zeros((L_, NY, NX), np.float32)
    Gbuf = np.full(L_ * NY * NX * 8, 1e30, np.float32); Pbuf = np.full(L_ * NY * NX * 8, -1, np.int64)
    touched = np.zeros(min(40_000_000, L_ * NY * NX * 8), np.int64)
    gdir = np.zeros((L_, NY, NX), np.uint8)
    # pool anchors' clearance zones count as occupied (another net's copper) so a pool search cannot graze unchosen sources
    pzone = {}
    for k, (TA, TB) in enumerate(terms):
        for T in TA:
            if T.key is not None and T.key not in pzone:
                pzone[T.key] = np.array([(li_of[l], i, j) for l, cells in T.cells.items() for (i, j) in cells if 0 <= i < NX and 0 <= j < NY] or np.zeros((0, 3)), np.int64).reshape(-1, 3)
    for z in pzone.values(): occ[z[:, 0], z[:, 2], z[:, 1]] += 1.0
    routes = {}  # k -> (cells (n,3), vias (m,2), cost, path, src_term_idx, goal_term_idx)
    used = {}; srch = {}
    # follow: existing tracks of follow_nets as lane references
    fol_cache = {}

    def follow_ref(nets):
        key = tuple(sorted(nets))
        if key not in fol_cache:
            m = np.zeros((L_, NY, NX), bool)
            for li, l in enumerate(LAY):
                gs = [LineString([t['a'], t['b']]).buffer(max(t['w'] / 2, grid * 0.75)) for t in B.tracks if t['layer'] == l and t['net'] in key and t['a'] != t['b']]
                if gs: m[li] = Gd.raster_geom(gs)
            fol_cache[key] = m
        return fol_cache[key]

    def base_for(k):
        c = conns[k]; b = base + hist
        fo = c.get('follow', follow)
        if fo and (c.get('group') is not None or c.get('follow_nets') or follow_nets):
            kf, D = float(fo[0]), float(fo[1]); pitch = float(fo[2]) if len(fo) > 2 else width + clear
            ref = np.zeros((L_, NY, NX), bool)
            fn = c.get('follow_nets') or follow_nets
            if fn: ref |= follow_ref(fn)
            for q, r in routes.items():
                if q != k and c.get('group') is not None and conns[q].get('group') == c.get('group'):
                    ref[r[0][:, 0], r[0][:, 2], r[0][:, 1]] = True
            if ref.any():
                TA, TB = terms[k]; pts = [T.ci for T in TA + TB]
                mg = int((D + 6.0) / grid)
                i0 = max(0, min(p[0] for p in pts) - mg); i1 = min(NX, max(p[0] for p in pts) + mg + 1)
                j0 = max(0, min(p[1] for p in pts) - mg); j1 = min(NY, max(p[1] for p in pts) + mg + 1)
                pen = np.full((L_, NY, NX), np.float32(kf), np.float32)
                for li in range(L_):
                    w_ = ref[li, j0:j1, i0:i1]
                    if not w_.any(): continue
                    d = distance_transform_edt(~w_) * grid
                    pen[li, j0:j1, i0:i1] = (kf * np.minimum(np.abs(d - pitch), D) / D).astype(np.float32)  # 0 at the target pitch
                b = b + pen
        return b

    dummy_hf = np.zeros((1, 1, 1), np.float32)

    def search_one(k, pres, hwmul=1.0, mexp=maxexp, turn_=None, base_=None, only_src=None):
        TA, TB = terms[k]; c = conns[k]
        vc = vcost_of(c); al = [li_of[l] for l in allowed(c)]
        lm = lmul.copy()
        for li in range(L_):
            if li not in al: lm[li] = 1e6
        if vc <= 0 and not reach[k]: return None
        use = set(reach[k]) if vc <= 0 else set(allowed(c))
        srcs, scost, sterm = [], [], []
        for q, T in enumerate(TA):
            if only_src is not None and q != only_src: continue
            sc = 0.0
            if T.key is not None:
                sc = srch.get(T.key, 0.0) + (pres * 200.0 * len(used[T.key] - {k}) if used.get(T.key) else 0.0)
            for l in T.cells:
                if l in use and 0 <= T.ci[0] < NX and 0 <= T.ci[1] < NY:
                    for d in range(8): srcs.append((li_of[l], T.ci[0], T.ci[1], d)); scost.append(sc); sterm.append(q)
        goals = []
        for T in TB:
            for l in T.cells:
                if l in use and 0 <= T.ci[0] < NX and 0 <= T.ci[1] < NY: goals.append((li_of[l], T.ci[0], T.ci[1]))
        if not srcs or not goals: return None
        for (l, i, j) in goals: gdir[l, j, i] = 255
        saved = []
        for T in TA + TB:
            for l, cells in T.cells.items():
                li = li_of[l]
                for (i, j) in cells:
                    if 0 <= i < NX and 0 <= j < NY and blk[li, j, i]: saved.append((li, j, i)); blk[li, j, i] = 0
        s_arr = np.array(srcs, np.int64); sc_arr = np.array(scost, np.float64)
        gi, gj = TB[0].ci
        hf = field(goals, vc, al).astype(np.float32)
        b_ = base_for(k) if base_ is None else base_
        path, cost, si, n = K.search(blk, b_, occ, np.float32(pres), lm, s_arr, sc_arr, gdir, gi, gj, float(turn if turn_ is None else turn_), mexp,
                                     Gbuf, Pbuf, touched, 1.0 * hwmul, vsite, float(vc), voffs_chk, hf, True,
                                     float(turn90 if turn_ is None else 4.0 * turn_))
        for (li, j, i) in saved: blk[li, j, i] = 1
        for (l, i, j) in goals: gdir[l, j, i] = 0
        if len(path) == 0:
            if verbose == 2: log('  fail k=%d exp=%d srcs=%d goals=%d' % (k, n, len(s_arr), len(goals)))
            return None
        cells = np.ascontiguousarray(path[:, 0:3])
        vl = [(int(path[q, 1]), int(path[q, 2])) for q in range(1, len(path)) if path[q, 0] != path[q - 1, 0]]
        st = sterm[si] if 0 <= si < len(sterm) else 0
        le, ie, je = int(path[-1, 0]), int(path[-1, 1]), int(path[-1, 2])
        gt = next((q for q, T in enumerate(TB) if T.ci == (ie, je) and LAY[le] in T.cells), 0)
        return cells, np.array(vl, np.int64).reshape(-1, 2), float(cost), path, st, gt

    def put(k, r, s=1.0):
        K.stampL(occ, r[0], offs, s); K.stampV(occ, r[1], voffs_st, s)
        key = terms[k][0][r[4]].key
        if key is not None:
            if s > 0: used.setdefault(key, set()).add(k)
            else: used.get(key, set()).discard(k)

    def overlaps(k, r):
        put(k, r, -1.0)
        key = terms[k][0][r[4]].key
        if key is not None: z = pzone[key]; occ[z[:, 0], z[:, 2], z[:, 1]] -= 1.0
        cells, vias = r[0], r[1]
        bad = bool((occ[cells[:, 0], cells[:, 2], cells[:, 1]] > 0).any())
        for (vi, vj) in vias:
            for o in voffs_chk:
                if 0 <= vj + o[1] < NY and 0 <= vi + o[0] < NX and (occ[:, vj + o[1], vi + o[0]] > 0).any(): bad = True
        if key is not None: occ[z[:, 0], z[:, 2], z[:, 1]] += 1.0
        put(k, r, 1.0)
        return bad

    def conflicts():
        bad = {k for k, r in routes.items() if overlaps(k, r)}
        for key, s in used.items():
            if len(s) > 1: bad |= s
        return bad

    order = sorted(range(NC), key=lambda k: -conns[k].get('dist', 0))
    todo = order; failed = set(); it = 0
    for it in range(iters):
        pres = min(pres0 * (1.6 ** it), pres_cap)
        failed = set()
        for k in todo:
            if vcost_of(conns[k]) <= 0 and not reach[k]: failed.add(k); continue
            old = routes.pop(k, None)
            if old is not None: put(k, old, -1.0)
            r = search_one(k, pres)
            if r is None: r = search_one(k, min(pres, 1.0), 2.0, 2 * maxexp)
            if r is None: r = old  # keep the previous (conflicting) route in negotiation rather than dropping it
            if r is None: failed.add(k); continue
            routes[k] = r; put(k, r, 1.0)
            if time.time() - T0 > budget: break
        bad = conflicts()
        for k in bad:
            cells = routes[k][0]; sel = occ[cells[:, 0], cells[:, 2], cells[:, 1]] > 1
            hist[cells[sel, 0], cells[sel, 2], cells[sel, 1]] += hfac
        for key, s in used.items():
            if len(s) > 1: srch[key] = srch.get(key, 0.0) + 2.0
        log('it %d pres %.2f routed %d/%d vias %d failed %d conflicts %d %.0fs' % (it, pres, len(routes), NC,
            sum(len(v[1]) for v in routes.values()) + len(planned), len(failed), len(bad), time.time() - T0))
        if not bad and not failed: break
        if not bad and failed and it > 2: break
        todo = sorted(bad | (set(range(NC)) - set(routes)), key=lambda k: -routes[k][2] if k in routes else -1e9)
        if time.time() - T0 > budget: log('budget hit'); break
    bad = conflicts()
    # ---- polish: rip-up and re-route each net with every other route fixed (straighter; hug -> bundled lanes)
    if polish and routes:
        pt = polish_turn if polish_turn is not None else 3.0 * turn
        hist[:] = 0
        for rnd in range(polish):
            nchg = 0
            for k in sorted(routes, key=lambda q: -routes[q][2]):
                if k in bad: continue
                old = routes.pop(k); put(k, old, -1.0)
                b_ = base_for(k)
                if polish_hug > 0:
                    m_ = occ > 0
                    ring = binary_dilation(m_, structure=np.ones((1, 3, 3), bool)) & ~m_
                    b_ = np.where(ring, b_ * np.float32(1.0 - polish_hug), b_).astype(np.float32)
                r = search_one(k, 1e4, 1.0 - polish_hug, maxexp, pt, b_, old[4] if polish_keep_src else None)
                if r is not None:
                    routes[k] = r; put(k, r, 1.0)
                    if overlaps(k, r) or (terms[k][0][r[4]].key is not None and len(used.get(terms[k][0][r[4]].key, ())) > 1):
                        put(k, r, -1.0); r = None
                    else:
                        nchg += 1
                if r is None: routes[k] = old; put(k, old, 1.0)
            log('polish %d: rerouted %d/%d %.0fs' % (rnd, nchg, len(routes), time.time() - T0))
        bad = conflicts()
    # ---- emit spec
    spec = {'tag': tag, 'paths': [], 'vias': [], 'setnet': [], 'padnet': []}
    report = []; final_net = {}
    def emit(k):
        c = conns[k]
        rec = {'net': c['net'], 'from': list(c['_A'][0]['at']), 'to': list(c['_B'][0]['at']), 'status': 'failed'}
        if c.get('_leg'): rec['leg'] = c['_leg'][1]; rec['bridge_via'] = planned[c['_leg'][0]]['at']
        if c.get('group') is not None: rec['group'] = c['group']
        TA, TB = terms[k]
        if not reach[k] and vcost_of(c) <= 0:
            rec['reason'] = 'no single-layer path on %s (static copper separates the ends): allow a via (--via-cost 300 [--bridge]) or another layer' % ','.join(allowed(c))
        if not any(T.cells for T in TA) or not any(T.cells for T in TB):
            rec['reason'] = 'terminal not on routing layers'
        if k not in routes: return rec
        cells, vias, cst, path, st, gt = routes[k]
        ta, tb = TA[st], TB[gt]
        net = c['net']
        if c.get('pool'): net = ta.net or net
        if c.get('_leg') and c['_leg'][1] == 2: net = final_net.get(c['_leg'][0], net)
        if c.get('_leg') and c['_leg'][1] == 1: final_net[c['_leg'][0]] = net
        rec['net'] = net; rec['from'] = list(ta.at); rec['to'] = list(tb.at)
        if c.get('pool'): rec['source'] = ta.a.get('ref') or list(ta.at); rec['dst_net'] = c['net']
        runs, vcells = _cells_to_runs(path, Gd, LAY)
        plist = []
        for ri, (l, pts) in enumerate(runs):
            pts = simplify(pts)
            if ri == 0: pts = snap_end(pts, ta.at)
            if ri == len(runs) - 1: pts = list(reversed(snap_end(list(reversed(pts)), tb.at)))
            if len(pts) == 1: pts = [pts[0], pts[0]]
            plist.append({'layer': LAY[l], 'net': net, 'w': width, 'pts': [[round(x, 4), round(y, 4)] for x, y in pts]})
        vlist = [{'at': list(Gd.xy(i, j)), 'net': net, 'd': via[0], 'drill': via[1]} for (i, j) in vcells]
        ok = k not in bad
        rec.update({'status': 'ok' if ok else 'conflict', 'layers': [p['layer'] for p in plist], 'vias': len(vlist),
                    'length': round(sum(LineString(p['pts']).length for p in plist if len(p['pts']) > 1), 2),
                    'bends': sum(max(0, len(p['pts']) - 2) for p in plist)})
        if ok:
            spec['paths'] += [p for p in plist if p['pts'][0] != p['pts'][-1] or len(p['pts']) > 2]
            spec['vias'] += vlist
            swapped = (c.get('pool') and not c.get('_leg')) or (c.get('_leg') and c['_leg'][1] == 2 and c.get('_pooled'))
            if swapped and net != c['net']:
                rn = rename_island(B, c['net'], tb.at, net, protect)
                if rn.get('error'): rec['status'] = 'conflict'; rec['reason'] = rn['error']
                else: spec['setnet'] += rn['setnet']; spec['padnet'] += rn['padnet']; rec['renamed'] = len(rn['setnet']) + len(rn['padnet'])
        else:
            rec['paths'] = plist
            mid = Gd.xy(int(cells[len(cells) // 2, 1]), int(cells[len(cells) // 2, 2])); rec['at'] = list(mid)
        return rec
    # leg-1 entries first so leg 2 and the bridge via inherit a pool's chosen net
    recs = {}
    for k in sorted(range(NC), key=lambda q: 0 if not conns[q].get('_leg') or conns[q]['_leg'][1] == 1 else 1):
        recs[k] = emit(k)
    report = [recs[k] for k in range(NC)]
    for pid, pv in enumerate(planned):
        legs = [recs[k] for k in range(NC) if conns[k].get('_leg') and conns[k]['_leg'][0] == pid]
        if legs and all(r['status'] == 'ok' for r in legs):
            spec['vias'].append({'at': pv['at'], 'net': final_net.get(pid, pv['net']), 'd': via[0], 'drill': via[1]})
    seen = set(); spec['padnet'] = [p for p in spec['padnet'] if (p['ref'], p['pad']) not in seen and not seen.add((p['ref'], p['pad']))]
    seen = set(); spec['setnet'] = [p for p in spec['setnet'] if p['uuid'] not in seen and not seen.add(p['uuid'])]
    for key in ('setnet', 'padnet'):
        if not spec[key]: del spec[key]
    summ = {'routed': sum(r['status'] == 'ok' for r in report), 'conflict': sum(r['status'] == 'conflict' for r in report),
            'failed': sum(r['status'] == 'failed' for r in report), 'new_vias': len(spec['vias']), 'bridges': len(planned),
            'iters': it + 1, 'time_s': round(time.time() - T0, 1)}
    return {'spec': spec, 'report': report, 'summary': summ}


def rename_island(B, net, at, new_net, protect=()):
    """setnet/padnet entries that move the same-net copper island touching `at` (pads, vias, tracks) to `new_net`.
    Used for pool (pin-swap) routes: the receiver island takes the driver's net. Pads of `protect` refs are never renamed."""
    from . import connect
    P = Point(at)
    for cl in connect.clusters(B, net, zones=False):
        if not any(g.distance(P) < 1e-3 for (_, _, g, _) in cl['items']): continue
        out = {'setnet': [], 'padnet': []}
        for kind, lays, g, a in cl['items']:
            if a is None: continue
            if kind == 'pad':
                ref, num = a['ref'].rsplit('.', 1)
                if ref in protect: return {'error': 'island of %s at %s touches protected %s' % (net, list(at), a['ref'])}
                out['padnet'].append({'ref': ref, 'pad': num, 'net': new_net})
            else:
                out['setnet'].append({'uuid': a['ref'], 'net': new_net})
        return out
    return {'error': 'no %s copper at %s' % (net, list(at))}


def _js(v):
    """json given inline or as a file path"""
    if not v: return None
    v = v.strip()
    return json.loads(v) if v[0] in '[{' else json.load(open(v))


def _parse_layers(s):
    out = {}
    for part in s.split(','):
        if ':' in part: n, m = part.split(':'); out[n] = float(m)
        else: out[part] = 1.0
    return out


def cli(argv):
    import argparse
    from .board import Board
    from . import connect
    ap = argparse.ArgumentParser(prog='pcbtool route', description='negotiated octilinear router (constant width, one layer per connection, optional costly vias)')
    ap.add_argument('board')
    ap.add_argument('--nets', help='regex: route the unrouted connections of these nets (ratsnest)')
    ap.add_argument('--conns', help='json list of connections (ratsnest --json, edited): {net, a, b, [pool, layers, via_cost, bridge, group, follow, follow_nets]}; '
                                    'a/b = anchor | [x,y] | "REF.PAD" | list of them (any one may be used)')
    ap.add_argument('--pools', help='json {name: [[x,y]|"REF.PAD"|anchor, ..]}: pin/output-swap source pools for conns with "pool"')
    ap.add_argument('--protect', default='', help='comma refs whose pads a pool rename must never touch (connectors)')
    ap.add_argument('--layers', required=True, help='e.g. In4.Cu,In1.Cu:1.2,B.Cu:1.5 (cost multipliers)')
    ap.add_argument('--width', type=float, default=0.25); ap.add_argument('--clear', type=float, default=0.15)
    ap.add_argument('--edge', type=float, default=0.5); ap.add_argument('--grid', type=float, default=0.05)
    ap.add_argument('--turn', type=float, default=4.0); ap.add_argument('--via-cost', type=float, default=0.0,
                    help='0 = no new vias; ~200-500 (cells) = only when truly needed; per-connection "via_cost" overrides')
    ap.add_argument('--bridge', action='store_true', help='with --via-cost: plan at most ONE via per connection at the cheapest all-layer-clear site, then route both legs single-layer')
    ap.add_argument('--follow', help='k,D_mm[,pitch_mm]: group lanes stay parallel at pitch (default width+clear; cost +k when D off pitch); needs conns "group" or --group-all/--follow-nets')
    ap.add_argument('--group-all', action='store_true', help='put every connection in one follow group')
    ap.add_argument('--follow-nets', help='comma nets whose existing tracks act as lane references for --follow')
    ap.add_argument('--polish', type=int, default=0, help='rounds of rip-up/re-route with other routes fixed (straighter, fewer bends)')
    ap.add_argument('--polish-turn', type=float, help='bend cost during polish (default 3×turn)')
    ap.add_argument('--polish-hug', type=float, default=0.0, help='0..0.5 discount next to neighbouring routes during polish (bundling)')
    ap.add_argument('--polish-free-src', action='store_true', help='pools: polish may move a connection to another free pool source')
    ap.add_argument('--iters', type=int, default=40); ap.add_argument('--budget', type=float, default=600)
    ap.add_argument('--region', help='x0,y0,x1,y1'); ap.add_argument('--keepout', help='json {layer:[[x0,y0,x1,y1],..]}')
    ap.add_argument('--via-keepout', help='json [[x0,y0,x1,y1],..]')
    ap.add_argument('--zone-cost', help='json {net: mult}, e.g. {"GND":1.5} to avoid splitting planes')
    ap.add_argument('--hug', type=float, default=0.0, help='0..0.5 preference for running alongside obstacles')
    ap.add_argument('--any-anchor', action='store_true', help='multi-seed ends: each connection may start/end on any of its clusters\' 12 nearest anchors (pads, vias, track ends), the router picks the cheapest')
    ap.add_argument('--prefer-vias', action='store_true', help='route via-to-via: end on existing through-vias of each cluster, not its pads')
    ap.add_argument('--no-geodesic', action='store_true', help='octile A* heuristic instead of per-target FMM distance field')
    ap.add_argument('--turn90', type=float, help='cost of a 90° turn (default 4×turn; allows passing 1-cell 90° corridors)')
    ap.add_argument('--tag', default='route'); ap.add_argument('--out', required=True, help='spec json')
    ap.add_argument('--report'); ap.add_argument('--png', help='annotated render of the result (net labels, failures/conflicts ringed)')
    a = ap.parse_args(argv)
    B = Board.load(a.board)
    if a.conns:
        conns = _js(a.conns)
    else:
        conns = connect.ratsnest(B, regex=a.nets, prefer_vias=a.prefer_vias)
    if a.any_anchor:  # multi-seed: any of each cluster's nearest anchors may be the route end (pad, via or free track end)
        for c in conns:
            if c.get('a_all') and not c.get('pool'): c['a'] = c['a_all']
            if c.get('b_all'): c['b'] = c['b_all']
    if a.group_all:
        for c in conns: c.setdefault('group', 'all')
    print('connections', len(conns))
    if not conns: return 0
    fo = [float(v) for v in a.follow.split(',')] if a.follow else None
    res = route(B, conns, _parse_layers(a.layers), a.width, a.clear, a.edge, a.grid, a.turn, a.via_cost, iters=a.iters, budget=a.budget,
                region=[float(v) for v in a.region.split(',')] if a.region else None,
                keepout=_js(a.keepout), via_keepout=_js(a.via_keepout) or (),
                zone_cost=_js(a.zone_cost), tag=a.tag, hug=a.hug, geodesic=not a.no_geodesic, turn90=a.turn90,
                pools=_js(a.pools), bridge=a.bridge, follow=fo, follow_nets=[n for n in (a.follow_nets or '').split(',') if n],
                polish=a.polish, polish_turn=a.polish_turn, polish_hug=a.polish_hug, polish_keep_src=not a.polish_free_src,
                protect=[r for r in a.protect.split(',') if r])
    json.dump(res['spec'], open(a.out, 'w'), indent=0)
    if a.report: json.dump(res['report'], open(a.report, 'w'), indent=1)
    for r in res['report']:
        if r['status'] != 'ok': print('  %-8s %s %s -> %s %s' % (r['status'], r['net'], r['from'], r['to'], r.get('reason', '')))
    print('summary', json.dumps(res['summary']))
    if a.png:
        from . import render
        marks = [{'at': r.get('at', r['from']), 'text': r['status'] + ' ' + r['net'], 'color': 'red'} for r in res['report'] if r['status'] != 'ok']
        lays = list(_parse_layers(a.layers))
        xs = [p[0] for pth in res['spec']['paths'] for p in pth['pts']] or [0]; ys = [p[1] for pth in res['spec']['paths'] for p in pth['pts']] or [0]
        render.render(B, a.png, layers=lays, spec=res['spec'], marks=marks, highlight_nets=sorted({c['net'] for c in conns if c.get('net')}),
                      region=[min(xs) - 2, min(ys) - 2, max(xs) + 2, max(ys) + 2] if res['spec']['paths'] else None, title='route ' + a.tag,
                      netlabels=True)
    return 0 if res['summary']['routed'] == len(res['report']) else 1
