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
    def __init__(self, anchor, B, Gd, layers, infl, w, others_geom):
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
            z = zone.difference(others_geom.get(l)) if others_geom.get(l) is not None else zone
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


def route(B, conns, layers, width=0.25, clear=0.15, edge=0.5, grid=0.05, turn=4.0, via_cost=0.0, via=(0.6, 0.3),
          iters=40, budget=600, region=None, margin=4.0, keepout=None, via_keepout=(), zone_cost=None, zone_block=(),
          pres0=0.5, pres_cap=30.0, hfac=0.3, geodesic=True, turn90=None, maxexp=6_000_000, tag='route', verbose=True, hug=0.0):
    T0 = time.time()
    turn90 = 4.0 * turn if turn90 is None else turn90
    log = (lambda *a: print(*a, flush=True)) if verbose else (lambda *a: None)
    LAY = list(layers.keys()); lmul = np.array([float(layers[k]) for k in LAY], np.float32)
    if region is None:  # whole board: a cropped window silently cuts lanes along the board edge
        bb = B.bbox(); region = [bb[0] - 0.5, bb[1] - 0.5, bb[2] + 0.5, bb[3] + 0.5]
    Gd = Grid(region, grid); NX, NY = Gd.NX, Gd.NY; L_ = len(LAY)
    infl = clear + width / 2
    log('grid %dx%d x %d layers @%.3f, region %s' % (NX, NY, L_, grid, [round(v, 2) for v in region]))
    keepout = keepout or {}
    t = time.time()
    blk = np.stack([obstacle_map(B, Gd, l, infl, edge=edge, w=width, keepouts=keepout.get(l, []), zone_block=zone_block) for l in LAY]).astype(np.uint8)
    log('obstacles %.1fs' % (time.time() - t))
    # base cost: zone_cost multipliers inside pours of given nets (avoid fencing planes)
    base = np.ones((L_, NY, NX), np.float32)
    if zone_cost:
        for li, l in enumerate(LAY):
            for z in B.zones:
                if z['keepout'] or z['net'] not in zone_cost: continue
                polys = [Polygon(p).buffer(0) for p in z['fills'].get(l, []) if len(p) >= 3]
                if polys:
                    m = Gd.raster_geom(polys); base[li][m] = np.maximum(base[li][m], float(zone_cost[z['net']]))
    if hug:
        # mild preference for running one clearance-gap from obstacles (even spacing look): cells just outside the halo are cheaper
        from scipy.ndimage import binary_dilation
        for li in range(L_):
            ring = binary_dilation(blk[li] > 0, iterations=max(1, int(round(0.5 * width / grid)))) & ~(blk[li] > 0)
            base[li][ring] *= (1.0 - hug)
    # via sites
    VR = via[0] / 2
    vsite = np.zeros((NY, NX), np.uint8)
    if via_cost > 0:
        vsite[:] = 1
        for l in B.cu:
            vm = obstacle_map(B, Gd, l, clear + VR, edge=edge, w=via[0], keepouts=keepout.get(l, []), zone_block=zone_block)
            vsite &= (~vm).astype(np.uint8)
        for k in via_keepout:
            a0, b0 = Gd.ij(k[:2]); a1, b1 = Gd.ij(k[2:]); vsite[max(0, b0):b1 + 1, max(0, a0):a1 + 1] = 0
        log('via sites', int(vsite.sum()))
    # other-net copper per layer (for carving terminal zones)
    from .check import Ctx
    ctx = Ctx(B)
    terms = []
    for c in conns:
        tt = []
        for end in (c['a'], c['b']):
            near = {}
            for l in LAY:
                if l not in end['layers']: continue
                P = Point(end['at'])
                obs = [g.buffer(infl) for (g, n, k, r) in ctx.near(l, P, 3.0) if n != c['net']]
                near[l] = unary_union(obs) if obs else None
            tt.append(Terminal(end, B, Gd, LAY, infl, width, near))
        terms.append(tt)
    li_of = {l: i for i, l in enumerate(LAY)}
    # reachability precheck: connected components of free space per layer (all terminals carved)
    from scipy.ndimage import label as _label
    free = blk == 0
    for tt in terms:
        for T in tt:
            for l, cells in T.cells.items():
                li = li_of[l]
                for (i, j) in cells:
                    if 0 <= i < NX and 0 <= j < NY: free[li, j, i] = True
    comp = [(_label(free[li])[0]) for li in range(L_)]  # 4-connected: diagonal moves need both orthogonal neighbours free
    reach = []
    for k, (ta, tb) in enumerate(terms):
        ok = []
        for l in LAY:
            if l in ta.cells and l in tb.cells:
                li = li_of[l]
                ca = comp[li][ta.ci[1], ta.ci[0]] if 0 <= ta.ci[0] < NX and 0 <= ta.ci[1] < NY else 0
                cb = comp[li][tb.ci[1], tb.ci[0]] if 0 <= tb.ci[0] < NX and 0 <= tb.ci[1] < NY else 0
                if ca and ca == cb: ok.append(l)
        reach.append(ok)
        if verbose == 2 and not ok:
            log('  unreachable %s: ' % conns[k]['net'] + ' '.join('%s a=%d(%d cells) b=%d(%d cells)' % (l, comp[li_of[l]][ta.ci[1], ta.ci[0]], len(ta.cells.get(l, [])), comp[li_of[l]][tb.ci[1], tb.ci[0]], len(tb.cells.get(l, []))) for l in LAY if l in ta.cells and l in tb.cells))
    nov = [k for k in range(len(conns)) if not reach[k]]
    log('single-layer reachable: %d/%d connections' % (len(conns) - len(nov), len(conns)))
    offs = _disk((width + clear) / grid)
    voffs_st = _disk((VR + clear + width / 2) / grid)
    rc = max(VR + clear + width / 2 - (width + clear), 0) / grid
    voffs_chk = np.array([(a, b) for a in range(-3, 4) for b in range(-3, 4) if a * a + b * b <= rc * rc + 1e-6] or [(0, 0)], np.int64)
    occ = np.zeros((L_, NY, NX), np.float32); hist = np.zeros((L_, NY, NX), np.float32)
    Gbuf = np.full(L_ * NY * NX * 8, 1e30, np.float32); Pbuf = np.full(L_ * NY * NX * 8, -1, np.int64)
    touched = np.zeros(min(40_000_000, L_ * NY * NX * 8), np.int64)
    gdir = np.zeros((L_, NY, NX), np.uint8)
    routes = {}  # k -> (cells (n,3), vias (m,2), cost)

    dummy_hf = np.zeros((1, 1, 1), np.float32)
    fields = {}

    def _field(k, tb):
        """per-target geodesic distance (cells) on each layer's free space (FMM); inf outside the goal's component."""
        key = tb.ci
        if key in fields: return fields[key]
        import skfmm
        hf = np.full((L_, NY, NX), np.float32(1e30), np.float32)
        gi_, gj_ = tb.ci
        for li in range(L_):
            if not (0 <= gi_ < NX and 0 <= gj_ < NY): continue
            c = comp[li][gj_, gi_]
            if not c: continue
            m = comp[li] == c
            phi = np.ones((NY, NX)); phi[gj_, gi_] = -1
            d = skfmm.distance(np.ma.MaskedArray(phi, ~m), dx=1.0)
            dd = np.ma.filled(d, 1e30).astype(np.float32); dd[~m] = 1e30
            hf[li] = np.maximum(dd - 1.0, 0)  # admissible: fmm distance is from the zero contour
        if len(fields) > 160: fields.clear()  # ~22 MB per target per 4 layers at MZ size
        fields[key] = hf
        return hf

    def search_one(k, pres, hwmul=1.0, mexp=maxexp):
        ta, tb = terms[k]
        srcs, scost, goals = [], [], []
        use = reach[k] if (via_cost <= 0 or reach[k]) else list(LAY)
        if via_cost <= 0 and not reach[k]: return None
        for l in ta.cells:
            if via_cost > 0 or l in use:
                for d in range(8): srcs.append((li_of[l], ta.ci[0], ta.ci[1], d)); scost.append(0.0)
        for l in tb.cells:
            if via_cost > 0 or l in use: goals.append((li_of[l], tb.ci[0], tb.ci[1]))
        if not srcs or not goals: return None
        sv = []
        for (l, i, j) in goals:
            if 0 <= i < NX and 0 <= j < NY: gdir[l, j, i] = 255; sv.append((l, i, j)); blk[l, j, i] = 0 if False else blk[l, j, i]
        # temporarily unblock both terminal zones
        saved = []
        for T in (ta, tb):
            for l, cells in T.cells.items():
                li = li_of[l]
                for (i, j) in cells:
                    if 0 <= i < NX and 0 <= j < NY and blk[li, j, i]: saved.append((li, j, i)); blk[li, j, i] = 0
        s_arr = np.array([s for s in srcs if 0 <= s[1] < NX and 0 <= s[2] < NY], np.int64)
        sc_arr = np.array([scost[q] for q, s in enumerate(srcs) if 0 <= s[1] < NX and 0 <= s[2] < NY], np.float64)
        gi, gj = tb.ci
        hf, use_hf = (_field(k, tb), True) if (geodesic and via_cost <= 0) else (dummy_hf, False)
        path, cost, si, n = K.search(blk, base + hist, occ, np.float32(pres), lmul, s_arr, sc_arr, gdir, gi, gj, float(turn), mexp,
                                     Gbuf, Pbuf, touched, 1.0 * hwmul, vsite, float(via_cost), voffs_chk, hf, use_hf, float(turn90))
        for (li, j, i) in saved: blk[li, j, i] = 1
        for (l, i, j) in sv: gdir[l, j, i] = 0
        if len(path) == 0:
            if verbose == 2:
                log('  fail k=%d exp=%d srcs=%d goals=%d blk@a=%s blk@b=%s' % (k, n, len(s_arr), len(goals), [int(blk[li_of[l], ta.ci[1], ta.ci[0]]) for l in ta.cells], [int(blk[li_of[l], tb.ci[1], tb.ci[0]]) for l in tb.cells]))
            return None
        cells = np.ascontiguousarray(path[:, 0:3])
        vl = [(int(path[q, 1]), int(path[q, 2])) for q in range(1, len(path)) if path[q, 0] != path[q - 1, 0]]
        return cells, np.array(vl, np.int64).reshape(-1, 2), float(cost), path

    def conflicts():
        bad = set()
        for k, (cells, vias, cst, path) in routes.items():
            K.stampL(occ, cells, offs, -1.0); K.stampV(occ, vias, voffs_st, -1.0)
            if (occ[cells[:, 0], cells[:, 2], cells[:, 1]] > 0).any(): bad.add(k)
            for (vi, vj) in vias:
                for o in voffs_chk:
                    if 0 <= vj + o[1] < NY and 0 <= vi + o[0] < NX and (occ[:, vj + o[1], vi + o[0]] > 0).any(): bad.add(k)
            K.stampL(occ, cells, offs, 1.0); K.stampV(occ, vias, voffs_st, 1.0)
        return bad

    order = sorted(range(len(conns)), key=lambda k: -conns[k].get('dist', 0))
    todo = order; failed = set(); it = 0
    for it in range(iters):
        pres = min(pres0 * (1.6 ** it), pres_cap)
        failed = set()
        for k in todo:
            if via_cost <= 0 and not reach[k]: failed.add(k); continue
            old = routes.pop(k, None)
            if old is not None:
                K.stampL(occ, old[0], offs, -1.0); K.stampV(occ, old[1], voffs_st, -1.0)
            r = search_one(k, pres)
            if r is None:
                r = search_one(k, min(pres, 1.0), 2.0, 2 * maxexp)
            if r is None:
                r = old  # keep the previous (conflicting) route in negotiation rather than dropping it
            if r is None: failed.add(k); continue
            routes[k] = r; K.stampL(occ, r[0], offs, 1.0); K.stampV(occ, r[1], voffs_st, 1.0)
            if time.time() - T0 > budget: break
        bad = conflicts()
        for k in bad:
            cells = routes[k][0]; sel = occ[cells[:, 0], cells[:, 2], cells[:, 1]] > 1
            hist[cells[sel, 0], cells[sel, 2], cells[sel, 1]] += hfac
        log('it %d pres %.2f routed %d/%d vias %d failed %d conflicts %d %.0fs' % (it, pres, len(routes), len(conns),
            sum(len(v[1]) for v in routes.values()), len(failed), len(bad), time.time() - T0))
        if not bad and not failed: break
        if not bad and failed and it > 2: break
        todo = sorted(bad | (set(range(len(conns))) - set(routes)), key=lambda k: -routes[k][2] if k in routes else -1e9)
        if time.time() - T0 > budget: log('budget hit'); break
    bad = conflicts()
    # ---- emit spec
    spec = {'tag': tag, 'paths': [], 'vias': []}
    report = []
    for k, c in enumerate(conns):
        rec = {'net': c['net'], 'from': list(c['a']['at']), 'to': list(c['b']['at']), 'status': 'failed'}
        if not reach[k] and via_cost <= 0:
            rec['reason'] = 'no single-layer path on %s (static copper separates the ends): allow a via (--via-cost 300) or another layer' % ','.join(LAY)
        if not terms[k][0].cells or not terms[k][1].cells:
            rec['reason'] = 'terminal not on routing layers (%s -> %s)' % (','.join(c['a']['layers'][:3]), ','.join(c['b']['layers'][:3]))
        if k in routes:
            cells, vias, cst, path = routes[k]
            runs, vcells = _cells_to_runs(path, Gd, LAY)
            ta, tb = terms[k]
            w = width
            plist = []
            for ri, (l, pts) in enumerate(runs):
                pts = simplify(pts)
                if ri == 0: pts = snap_end(pts, ta.at)
                if ri == len(runs) - 1: pts = list(reversed(snap_end(list(reversed(pts)), tb.at)))
                if len(pts) == 1: pts = [pts[0], pts[0]]
                plist.append({'layer': LAY[l], 'net': c['net'], 'w': w, 'pts': [[round(x, 4), round(y, 4)] for x, y in pts]})
            vlist = [{'at': list(Gd.xy(i, j)), 'net': c['net'], 'd': via[0], 'drill': via[1]} for (i, j) in vcells]
            ok = k not in bad
            rec.update({'status': 'ok' if ok else 'conflict', 'layers': [p['layer'] for p in plist], 'vias': len(vlist),
                        'length': round(sum(LineString(p['pts']).length for p in plist if len(p['pts']) > 1), 2),
                        'bends': sum(max(0, len(p['pts']) - 2) for p in plist)})
            if ok:
                spec['paths'] += [p for p in plist if p['pts'][0] != p['pts'][-1] or len(p['pts']) > 2]
                spec['vias'] += vlist
            else:
                rec['paths'] = plist
                mid = Gd.xy(int(cells[len(cells) // 2, 1]), int(cells[len(cells) // 2, 2])); rec['at'] = list(mid)
        report.append(rec)
    summ = {'routed': sum(r['status'] == 'ok' for r in report), 'conflict': sum(r['status'] == 'conflict' for r in report),
            'failed': sum(r['status'] == 'failed' for r in report), 'new_vias': len(spec['vias']), 'iters': it + 1,
            'time_s': round(time.time() - T0, 1)}
    return {'spec': spec, 'report': report, 'summary': summ}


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
    ap.add_argument('--conns', help='json list of connections [{net,a:{at,layers,kind},b:{..}}] (e.g. from ratsnest --json, edited)')
    ap.add_argument('--layers', required=True, help='e.g. In4.Cu,In1.Cu:1.2,B.Cu:1.5 (cost multipliers)')
    ap.add_argument('--width', type=float, default=0.25); ap.add_argument('--clear', type=float, default=0.15)
    ap.add_argument('--edge', type=float, default=0.5); ap.add_argument('--grid', type=float, default=0.05)
    ap.add_argument('--turn', type=float, default=4.0); ap.add_argument('--via-cost', type=float, default=0.0,
                    help='0 = no new vias; ~200-500 = only when truly needed')
    ap.add_argument('--iters', type=int, default=40); ap.add_argument('--budget', type=float, default=600)
    ap.add_argument('--region', help='x0,y0,x1,y1'); ap.add_argument('--keepout', help='json {layer:[[x0,y0,x1,y1],..]}')
    ap.add_argument('--via-keepout', help='json [[x0,y0,x1,y1],..]')
    ap.add_argument('--zone-cost', help='json {net: mult}, e.g. {"GND":1.5} to avoid splitting planes')
    ap.add_argument('--hug', type=float, default=0.0, help='0..0.5 preference for running alongside obstacles')
    ap.add_argument('--prefer-vias', action='store_true', help='route via-to-via: end on existing through-vias of each cluster, not its pads')
    ap.add_argument('--no-geodesic', action='store_true', help='octile A* heuristic instead of per-target FMM distance field')
    ap.add_argument('--turn90', type=float, help='cost of a 90° turn (default 4×turn; allows passing 1-cell 90° corridors)')
    ap.add_argument('--tag', default='route'); ap.add_argument('--out', required=True, help='spec json')
    ap.add_argument('--report'); ap.add_argument('--png', help='annotated render of the result')
    a = ap.parse_args(argv)
    B = Board.load(a.board)
    if a.conns:
        conns = json.load(open(a.conns))
        for c in conns:  # re-attach pad objects
            for e in ('a', 'b'):
                if c[e].get('kind') == 'pad' and c[e].get('ref'):
                    r, n = c[e]['ref'].rsplit('.', 1); c[e]['pad'] = B.pad(r, n)
    else:
        conns = connect.ratsnest(B, regex=a.nets, prefer_vias=a.prefer_vias)
    print('connections', len(conns))
    if not conns: return 0
    res = route(B, conns, _parse_layers(a.layers), a.width, a.clear, a.edge, a.grid, a.turn, a.via_cost, iters=a.iters, budget=a.budget,
                region=[float(v) for v in a.region.split(',')] if a.region else None,
                keepout=_js(a.keepout), via_keepout=_js(a.via_keepout) or (),
                zone_cost=_js(a.zone_cost), tag=a.tag, hug=a.hug, geodesic=not a.no_geodesic, turn90=a.turn90)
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
        render.render(B, a.png, layers=lays, spec=res['spec'], marks=marks, highlight_nets=sorted({c['net'] for c in conns}),
                      region=[min(xs) - 2, min(ys) - 2, max(xs) + 2, max(ys) + 2] if res['spec']['paths'] else None, title='route ' + a.tag)
    return 0 if res['summary']['routed'] == len(conns) else 1
