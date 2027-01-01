"""Command `tangent`: a layer divided into zones whose borders are taut strings between pad corners (Anhad's method of tangents).
1 centre lines -> nearest-line partition of the layer = who is beside whom
2 colour the neighbour graph = priorities; of two neighbours the higher one draws the border exactly, the other fills up to it
3 every border = shortest curve that keeps 0 from its own pads, gap from its neighbour's pads and (gap + width) per line squeezed in between
4 string ends run on to the board edge or to the neighbour, horizontally or vertically where that is not a detour"""
import json, math, multiprocessing, os
from collections import defaultdict
import numpy as np, shapely, shapely.affinity
from scipy.spatial import Voronoi, cKDTree
from shapely.geometry import LineString, MultiLineString, Point, Polygon
from shapely.ops import linemerge, polygonize, unary_union
from . import common as Z
from .outline import fewer, poly
from .taut import Mesh, String
from pcbkit import sexpr

EDGE = '#edge'


def get_lines(B, spec, layer):
    """net -> [polyline]"""
    L = spec.get('lines', {'tracks': True}); pads = [i for i in B.of('PV') if layer in i.layers and i.net]; tree = shapely.STRtree([p.geom(layer) for p in pads]); out = defaultdict(list)
    if 'json' in L:
        for n, ps in json.load(open(Z.spath(spec, L['json']))).items(): out[n] = [[tuple(q) for q in p] for p in ps]
        return dict(out)
    if 'tracks' in L:
        for t in B.of('T'):
            if t.layers[0] == layer: out[t.net].append([tuple(c) for c in t.core.coords])
        res = {}
        for n, ps in out.items():
            m = linemerge(MultiLineString([p for p in ps if p[0] != p[-1]])); res[n] = [list(g.coords) for g in (m.geoms if hasattr(m, 'geoms') else [m])]
        return res
    seg = []
    for g in sexpr.parse(B.text)[1:]:
        if isinstance(g, list) and g and g[0] in ('gr_line', 'gr_poly', 'gr_arc') and model_layer(g) == L['layer']:
            geo, _ = B._gr_geom(g, 'gr_'); seg.append(shapely.set_precision(geo, 1e-4))
    if not seg: raise SystemExit('no graphics on ' + L['layer'])
    m = linemerge(unary_union(seg))
    for g in (m.geoms if hasattr(m, 'geoms') else [m]):
        c = list(g.coords); ns = {pads[i].net for q in (c[0], c[-1]) for i in tree.query(Point(q), predicate='intersects')}
        if len(ns) != 1: raise SystemExit('line from %s to %s touches pads of %s' % (Z.at(c[0]), Z.at(c[-1]), sorted(ns) or 'no net'))
        out[ns.pop()].append(c)
    return dict(out)


def model_layer(g):
    for c in g:
        if isinstance(c, list) and c[0] == 'layer': return c[1]


def opened(g, r=.004):
    """without slivers"""
    return g.buffer(-r, join_style='mitre').buffer(r, join_style='mitre')


def bow(p, n=12):
    """points on the arc start, middle, end"""
    a, m, b = (np.array(q, float) for q in p); u, v = m - a, b - a; k = 2 * (u[0] * v[1] - u[1] * v[0])
    if abs(k) < 1e-12: return [tuple(a), tuple(b)]
    c = a + np.array([v[1] * (u @ u) - u[1] * (v @ v), u[0] * (v @ v) - v[0] * (u @ u)]) / k; r = math.dist(a, c); t0, t1 = (math.atan2(*(q - c)[::-1]) for q in (a, b)); d = (t1 - t0) % (2 * math.pi); d = d if k > 0 else d - 2 * math.pi
    return [(c[0] + r * math.cos(t0 + d * i / n), c[1] + r * math.sin(t0 + d * i / n)) for i in range(n + 1)]


def densify(c, step):
    P = [c[0]]
    for a, b in zip(c, c[1:]):
        n = max(1, int(math.ceil(math.dist(a, b) / step))); P += [(a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n) for k in range(1, n + 1)]
    return P


class Part:
    """one connected piece of the layer"""
    def __init__(s, T, dom):
        s.T, s.dom = T, dom; s.pads = [p for p in T.pads if p.geom(T.layer).intersects(dom)]; s.warn = T.warn; s.name = {}
        s.partition(); s.colour(); s.mesh(); s.solve()

    # ---------------------------------------------------------------- who is beside whom
    def partition(s):
        T = s.T; pts = []; lab = []; s.lab = {}
        for n, ps in T.lines.items():
            for p in ps:
                if LineString(p).intersects(s.dom):
                    q = densify(p, .04); pts += q; lab += [n] * len(q)
        free = [p for p in s.pads if p.net not in T.lines]; far = s.nearest(free); ln = unary_union([LineString(p) for ps in T.lines.values() for p in ps])
        for p in s.pads:
            l = p.net if p.net in T.lines else '#' + p.id
            if p.k == 'V' and p in free:                                      # a via beside a pad of its net belongs to that pad's zone
                o = min((q for q in free if q.k == 'P' and q.net == p.net), key=lambda q: math.dist(q.at, p.at), default=None); w = o and LineString([o.at, p.at])
                if o and w.length < T.reach and not w.intersects(ln) and far.get(p.id) == o.id: l = '#' + o.id; s.lab[p.id] = l; s.name[l] = p.net; continue   # no site of its own: it would take the rim from the neighbours
            s.lab[p.id] = l; s.name[l] = p.net; q = densify(list(p.geom(T.layer).exterior.coords), .05); pts += q; lab += [l] * len(q)
        P = np.round(np.array(pts), 5); P, i = np.unique(P, axis=0, return_index=True); lab = np.array(lab, dtype=object)[i]
        P = P + np.random.default_rng(1).uniform(-1e-6, 1e-6, P.shape); b = s.dom.bounds; w = 4 * max(b[2] - b[0], b[3] - b[1]); m = ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)
        V = Voronoi(np.vstack([P, [(m[0] + w, m[1]), (m[0] - w, m[1]), (m[0], m[1] + w), (m[0], m[1] - w)]])); cells = defaultdict(list)
        for k in range(len(P)): cells[lab[k]].append(Polygon(V.vertices[V.regions[V.point_region[k]]]))
        s.cell = {l: unary_union(c).intersection(s.dom) for l, c in cells.items()}
        s.tree, s.plab = cKDTree(P), lab; s.own = [l for l in s.cell if l[0] != '#']; s.touch()
        # pads without a line: at the rim they get the space that is left, inside they are islands in the lower neighbour
        s.rim = [l for l in s.cell if l[0] == '#' and T.rim and T.B.items[l[1:]].k == 'P' and s.con[l].get(EDGE, 0) > T.w]; s.isl = [l for l in s.cell if l[0] == '#' and l not in s.rim]

    def nearest(s, free):
        """via without a line -> the pad without a line it is closest to, None if a line or another net's pad is closer"""
        V = [p for p in free if p.k == 'V']; out = {}
        if not V: return out
        pads = [p for p in s.pads if p.k == 'P']; tp = shapely.STRtree([p.geom(s.T.layer) for p in pads]); ln = unary_union([LineString(p) for ps in s.T.lines.values() for p in ps])
        for v in V:
            q = Point(v.at); k = pads[int(tp.nearest(q))]; out[v.id] = k.id if k.net == v.net and k.geom(s.T.layer).distance(q) <= ln.distance(q) else None
        return out

    def touch(s):
        """contact length between cells"""
        s.con = defaultdict(lambda: defaultdict(float)); s.ring = {}
        for l, g in s.cell.items():
            s.ring[l] = []
            for p in Z.parts(g):
                for r in [p.exterior] + list(p.interiors):
                    c = np.array(r.coords) if r.is_ccw else np.array(r.coords)[::-1]; s.ring[l].append((c, s.beside(l, c)))
                    for n, d in zip(s.ring[l][-1][1], np.hypot(*(c[1:] - c[:-1]).T)): s.con[l][n] += d

    def beside(s, l, c):
        """label on the other side of every segment of a ring"""
        m = (c[1:] + c[:-1]) / 2; ed = shapely.distance(shapely.points(m), s.dom.boundary) < 1e-5; out = np.array([EDGE] * len(m), dtype=object)
        for i in np.where(~ed)[0]:
            for k in (8, 64, 512):
                _, j = s.tree.query(m[i], k=min(k, len(s.plab))); o = [s.plab[x] for x in j if s.alias.get(s.plab[x], s.plab[x]) != l]
                if o: out[i] = s.alias.get(o[0], o[0]); break
        return out
    alias = {}

    def colour(s):
        """level per label, 0 = drawn first. Neighbours differ"""
        T = s.T; adj = {a: set() for a in s.own}; tol = .02
        for a in s.own:
            for b, d in s.con[a].items():
                if b in adj and d > tol: adj[a].add(b); adj[b].add(a)
        for i in s.isl:                                                       # an island joins its neighbours
            n = [b for b, d in s.con[i].items() if b in adj and d > T.w]
            for a in n: adj[a] |= set(n) - {a}
        cen = s.dom.centroid; rank = lambda a: (round(Point(T.mid).distance(s.cell[a].centroid), 2), a); order = []; fix = {a: T.prio[a] for a in s.own if a in T.prio}
        left = set(s.own)
        while left:                                                           # saturation order, same for mirrored halves
            a = max(left, key=lambda x: (len(adj[x] & set(order)), len(adj[x]), [-v for v in rank(x)[:1]])); order.append(a); left.discard(a)
        for k in range(1, 9):
            lv = dict(fix); n = [0]
            def go(i):
                n[0] += 1
                if n[0] > 200000: return False
                if i == len(order): return True
                a = order[i]
                if a in fix: return go(i + 1)
                for c in range(k):
                    if all(lv.get(b) != c for b in adj[a]):
                        lv[a] = c
                        if go(i + 1): return True
                        del lv[a]
                return False
            if go(0): break
        cnt = defaultdict(int)
        for a, c in lv.items(): cnt[c] += 1
        if not fix: m = {c: i for i, c in enumerate(sorted(cnt, key=lambda c: -cnt[c]))}; lv = {a: m[c] for a, c in lv.items()}
        top = max(lv.values(), default=-1) + 1
        for a in s.rim: lv[a] = top + sum(1 for b in s.rim if b < a and s.con[a].get(b, 0) > 0)
        s.alias = {}
        for i in s.isl:
            n = {b: d for b, d in s.con[i].items() if b in lv}
            if not n: s.alias[i] = None; continue
            m = max(n.values()); s.alias[i] = max((b for b in n if n[b] >= .25 * m), key=lambda b: (lv[b] < top, lv[b], n[b]))
        s.lv = lv; s.adj = adj
        for i, a in s.alias.items():
            if a: s.cell[a] = unary_union([s.cell[a], s.cell.pop(i)])
        s.touch()

    # ---------------------------------------------------------------- topology: what crosses each triangulation edge
    def mesh(s):
        T = s.T; P = [p.at for p in s.pads]; s.pid = [p.id for p in s.pads]; s.disc = {}
        for k, p in enumerate(s.pads): c, r = Z.corners(p, T.layer); s.disc[k] = (p.at, c, r)
        for r in [s.dom.exterior] + list(s.dom.interiors):
            n = max(8, int(r.length / .4))
            for k in range(n): q = r.interpolate(k / n, normalized=True); s.disc[len(P)] = ((q.x, q.y), [(q.x, q.y)], 0.0); P.append((q.x, q.y)); s.pid.append(EDGE)
        s.M = Mesh(P, s.dom.boundary); s.cross = defaultdict(list)
        for n, ps in T.lines.items():
            own = [Point(p.at).buffer(.04) for p in s.pads if p.net == n]
            for c in ps:
                g = LineString(c)
                if not g.intersects(s.dom): continue
                g = g.difference(unary_union(own))
                for q in (g.geoms if hasattr(g, 'geoms') else [g]):
                    if q.length > 1e-6:
                        for e, t, l in s.M.word(q.coords): s.cross[e].append((t, n))
        for e in s.cross: s.cross[e].sort()
        for e, L in s.cross.items():                                          # room between two pads
            a, b = s.M.e[e]
            if EDGE in (s.pid[a], s.pid[b]): continue
            A, C = (shapely.MultiPoint(s.disc[k][1]).convex_hull for k in (a, b)); d = A.distance(C) - s.disc[a][2] - s.disc[b][2]; ns = [n for _, n in L]; ns = [n for i, n in enumerate(ns) if i == 0 or ns[i - 1] != n]
            if ns and ns[0] == s.net(a): ns = ns[1:]
            if ns and ns[-1] == s.net(b): ns = ns[:-1]
            need = len(ns) * (T.w + T.g) + T.g
            if ns and d < need - 1e-3: s.warn.append('too tight: %s between %s and %s at %s needs %.3f, has %.3f' % (', '.join(ns), s.pid[a], s.pid[b], Z.at((s.M.p[a] + s.M.p[b]) / 2), need, d))

    def net(s, k): return None if s.pid[k] == EDGE else s.pads[k].net
    def label(s, k): return EDGE if s.pid[k] == EDGE else s.alias.get(s.lab[s.pid[k]], s.lab[s.pid[k]])

    def gate(s, A, e, t, left):
        """offsets (left, right) a string = edge of net A keeps at a crossing: A lies to the left"""
        T = s.T; a, b = s.M.e[e]; L = s.cross.get(e, []); lo = [n for u, n in L if u < t][::-1][::-1]; hi = [n for u, n in L if u > t][::-1]
        def between(k, seq):                                                  # seq from the pad outwards
            o = s.net(k); seq = list(seq)
            while seq and seq[0] == o: seq.pop(0)
            return [n for i, n in enumerate(seq) if i == 0 or seq[i - 1] != n]
        seq = {a: lo, b: hi}; right = a if left == b else b; ln = between(left, seq[left]); m = len(ln); p = T.w + T.g
        if s.pid[left] == EDGE: l = max(0, m * p - T.g)
        else: l = 0.0 if m == 0 and s.net(left) == s.name.get(A, A) else max(m * p, T.g)
        rn = between(right, seq[right]); m = len(rn); return (right, l, m * p if s.pid[right] == EDGE else T.g + m * p, ln, rn)

    # ---------------------------------------------------------------- strings
    def strings(s, A):
        """maximal runs of A's border against lower neighbours: [(points, closed, kind of start, kind of end)], A on the left"""
        for c, lab in s.ring[A]:
            low = np.array([l != EDGE and (s.lv.get(l, 99), l) > (s.lv[A], A) for l in lab]); n = len(low)
            if not low.any(): continue
            d = np.hypot(*(c[1:] - c[:-1]).T); i0 = int(np.where(low)[0][0]); run = []                     # a short touch with an equal is part of the border
            for i in [(i0 + k) % n for k in range(n)] + [i0]:
                if not low[i]: run.append(i)
                elif run:
                    if all(lab[j] != EDGE and s.lv.get(lab[j], 99) == s.lv[A] for j in run) and d[run].sum() < .03: low[run] = True
                    run = []
            if low.all(): yield c, True, None, None; continue
            i0 = int(np.where(~low)[0][0]); idx = [(i0 + k) % n for k in range(n)]; run = []
            for i in idx + [i0]:
                if low[i]: run.append(i)
                elif run:
                    P = [c[j] for j in run] + [c[(run[-1] + 1) % n]]; yield np.array(P), False, lab[run[0] - 1], lab[(run[-1] + 1) % n]; run = []

    def solve(s):
        T = s.T; s.poly = {}; s.str = []; s.ln = [(n, LineString(p)) for n, ps in T.lines.items() for p in ps]; names = sorted(s.lv, key=lambda a: (s.lv[a], a))
        for A in names:
            S = []
            for P, closed, e0, e1 in s.strings(A):
                if LineString(P).length < .02: continue
                x = s.taut(A, P, closed, e0, e1)
                if x is not None: S.append(x)
            s.str += S; s.cut(A, S)

    def make(s, A, P, E0, E1, closed=False):
        w = s.M.word(P, closed); gates = []; offs = []; sq = []
        for e, t, l in w: r, ol, or_, ln, rn = s.gate(A, e, t, l); gates.append((l, r)); offs.append((ol, or_)); sq.append((ln, rn))
        if closed:
            n = len(gates)
            if n < 3: return None
            X = String(E0, E1, gates * 3, s.disc, offs * 3); X.n = n; X.sq = sq * 3; return X
        X = String(E0, E1, gates, s.disc, offs); X.sq = sq; return X

    def taut(s, A, P, closed, e0, e1):
        T = s.T
        if closed:
            X = s.make(A, P, P[0], P[0], True)
            if X is None: return None
            n = X.n; W = X.wraps(); key = lambda w: (X.vis[X.V[w[0]]].pad, w[0] - X.first[id(X.vis[X.V[w[0]]])], X.sd[w[0]]); M = []
            for i, w in enumerate(W):                                         # one period out of three
                if X.lo[w[0]] >= n:
                    j = next((j for j in range(i + 1, len(W)) if key(W[j]) == key(w) and abs(X.lo[W[j][0]] - X.lo[w[0]] - n) <= 1), None); M = W[i:j] if j else []; break
            if len(M) < 2: s.warn.append('%s: closed border at %s not solved' % (A, Z.at(P[0]))); return None
            return dict(net=A, closed=True, wraps=[s.wrap(X, w) for w in M], bad=X.bad)
        P = [tuple(map(float, p)) for p in P]; kind = [e0, e1]; dirs = [None, None]
        for k in (0, 1):                                                      # the neighbour's border has moved since the partition: reach it
            if kind[k] != EDGE and not s.poly[kind[k]].is_empty and not s.poly[kind[k]].covers(Point(P[-k])):
                q = shapely.shortest_line(Point(P[-k]), s.poly[kind[k]].boundary).coords[1]; P = P + densify([P[-1], q], .05)[1:] if k else densify([q, P[0]], .05)[:-1] + P
        ends = [P[0], P[-1]]; X = s.make(A, P, *ends)
        tg = [s.dom.boundary if e == EDGE else (s.cell[e] if s.poly[e].is_empty else s.poly[e]).boundary for e in kind]; Y = None if X.W else s.plumb(A, X, ends, tg, kind)
        if Y: X, ends = Y; ends = list(ends); dirs = ['hv', 'hv']
        for k in (1, 0, 1) if not Y else ():                                  # let the ends slide along what they run into
            Y = s.slide(A, P, X, ends, k, tg[k], kind[k])
            if Y: X, ends[k], dirs[k], P = Y
        if X.bad: s.warn.append('%s: border near %s did not settle' % (A, Z.at(P[len(P) // 2])))
        return dict(net=A, closed=False, E0=ends[0], E1=ends[1], wraps=[s.wrap(X, w) for w in X.wraps()], dirs=dirs, kind=kind, bad=X.bad, len=X.length())

    def wrap(s, X, w):
        d = w[0]; k = X.vis[X.V[d]]; return dict(nets=max((X.sq[i][0 if k.side > 0 else 1] for i in range(k.lo, k.hi + 1)), key=len), c=tuple(X.c[d]), r=float(X.r[d]), ang=w[1], p=tuple(w[2]), q=tuple(w[3]), side=int(X.sd[d]), pad=s.pid[k.pad], off=k.off)

    def slide(s, A, P, X, ends, k, tgt, kind):
        """move end k along `tgt`: straight on horizontally or vertically if possible, else the shortest way"""
        T = s.T; W = X.W
        if not W: return None
        w = W[-1] if k else W[0]; c = X.C1[w]; r = X.R[w] * X.sd[w]; E = ends[k]; near = tgt.intersection(Point(E).buffer(T.reach)); cand = []
        if near.is_empty: return None
        rays = [((1, 0), 1), ((-1, 0), 1), ((0, 1), 1), ((0, -1), 1)]
        for g in (near.geoms if hasattr(near, 'geoms') else [near]):
            q = np.array(g.coords)
            for a, b in zip(q, q[1:]):
                v = b - a; L = math.hypot(*v)
                if L > .05: u = (-v[1] / L, v[0] / L); rays += [(u, 0), ((-u[0], -u[1]), 0)]
        far = 3 * T.reach; seen = set(); inn = s.dom.buffer(-.02).boundary
        for u, hv in rays:
            if (round(u[0], 4), round(u[1], 4)) in seen: continue
            seen.add((round(u[0], 4), round(u[1], 4)))
            f = u if k else (-u[0], -u[1]); n = np.array([-f[1], f[0]]); x = c - r * n                         # travel direction f; u points outwards
            h = LineString([x, x + far * np.array(u)]).intersection(near)
            if h.is_empty: continue
            h = min((Point(q) for g in (h.geoms if hasattr(h, 'geoms') else [h]) for q in g.coords), key=lambda q: q.distance(Point(x))); d = h.distance(Point(x))
            if d < 1e-6: continue
            cand.append((d * (.35 if hv and T.hv else 1), d, (h.x, h.y), hv, u, tuple(x)))
        for sc, d, H, hv, u, x in sorted(cand, key=lambda t: t[0])[:8]:
            way = LineString([x, H])
            if any(way.crosses(l) for n, l in s.ln if n != kind): continue
            tri = Polygon([x, H, E]).buffer(-1e-4)
            if any(tri.intersects(Point(p.at)) for p in s.pads) or any(tri.intersection(l).length > .05 for n, l in s.ln if n != kind): continue
            e = list(ends); e[k] = H; Q = list(map(tuple, P)) if k else list(map(tuple, P))[::-1]; D = densify([Q[-1], H], .05)
            if kind == EDGE: D = [inn.interpolate(inn.project(Point(q))).coords[0] for q in D]
            Q = Q[:-1] + D; Y = s.make(A, Q if k else Q[::-1], *e)
            if Y.bad or not Y.W: continue
            a, b, v = Y.seg[-1 if k else 0]; v = v if k else -v
            i = -1 if k else 0
            if Y.wraps()[i][1] > max(1.75, X.wraps()[i][1] + .3): continue      # came round the other side of a pad
            if any(p.geom(T.layer).buffer(-.02).intersects(LineString([a, b])) for p in s.pads if Point(p.at).distance(Point(a)) < T.reach + 1): continue
            if v @ np.array(u) > .9995 and Y.length() < X.length() + d + .5: return Y, H, 'hv' if hv else 'perp', Q if k else Q[::-1]
        return None

    def plumb(s, A, X, ends, tgt, kind):
        """a border that touches no corner: make it horizontal or vertical"""
        T = s.T; p, q = map(np.array, ends); near = [t.intersection(Point(e).buffer(T.reach)) for t, e in zip(tgt, ends)]; best = None
        for ax in (0, 1):                                                     # ax = the coordinate that stays constant
            lo, hi = sorted((p[ax], q[ax])); pad = .15
            for c in sorted(np.linspace(lo - pad, hi + pad, 13), key=lambda c: abs(c - (lo + hi) / 2)):
                far = [0, 0]; far[1 - ax] = 50; o = [0, 0]; o[ax] = c; o[1 - ax] = (p[1 - ax] + q[1 - ax]) / 2; L = LineString([(o[0] - far[0], o[1] - far[1]), (o[0] + far[0], o[1] + far[1])]); e = []
                for n, w in zip(near, (p, q)):
                    h = L.intersection(n); h = [v for g in (h.geoms if hasattr(h, 'geoms') else [h]) for v in g.coords]
                    if not h and n.distance(L) < .12: h = [shapely.shortest_line(L, n).coords[0]]            # just past it: the end is led in
                    if h: e.append(tuple(map(float, min(h, key=lambda v: math.dist(v, w)))))
                if len(e) < 2 or math.dist(*e) < .02 or (e[1][1 - ax] - e[0][1 - ax]) * (q[1 - ax] - p[1 - ax]) <= 0: continue
                g = LineString(e)
                if any(g.crosses(l) for n, l in s.ln if n not in kind): continue
                d = math.dist(*e) + .3 * abs(c - (lo + hi) / 2)
                if d > 1.5 * X.length() + .1 or best and d >= best[0]: continue
                Y = s.make(A, densify(e, .05), *e)
                if not Y.bad and not Y.W: best = (d, Y, e)
        return best and best[1:]

    # ---------------------------------------------------------------- copper where a zone is squeezed to its minimum width
    def squeezed(s):
        """[(net label, 2 or 3 points)]: arcs round the pad corner a strip passes, straight pieces through the slots"""
        T = s.T; out = []; seen = set(); P = {p.id: p for p in s.pads}
        def put(n, p):
            if math.dist(p[0], p[-1]) < .015: return
            k = (n, tuple(sorted((round(q[0], 2), round(q[1], 2)) for q in (p[0], p[-1]))))
            if k not in seen: seen.add(k); out.append((n, [tuple(map(float, q)) for q in p]))
        for x in s.str:
            W = x['wraps']; m = len(W)
            for i, w in enumerate(W):
                if w['pad'] == EDGE or not w['nets']: continue
                c, r, p, q = np.array(w['c']), w['r'], np.array(w['p']), np.array(w['q'])
                if r < 1e-6: continue
                u, v = (p - c) / r, (q - c) / r; h = u + v; h /= math.hypot(*h) or 1; corner = r - w['off']
                for j, n in enumerate(w['nets']):
                    d = T.g + T.w / 2 + j * (T.g + T.w); R = corner + d + 2e-4
                    if 1e-3 < w['ang'] < 3.0: put(n, [c + R * u, c + R * h, c + R * v])
                    near = P[w['pad']].geom(T.layer).buffer(d + .03)
                    for a, b, k in ((q, W[(i + 1) % m]['p'] if x['closed'] or i + 1 < m else x['E1'], v), (W[i - 1]['q'] if x['closed'] or i else x['E0'], p, u)):
                        L = LineString([np.array(a) - k * (r - R), np.array(b) - k * (r - R)])
                        for g in shapely.get_parts(L.intersection(near)):
                            if g.geom_type == 'LineString' and g.length > .02: put(n, [g.coords[0], g.coords[-1]])
        return out

    def tidy(s):
        """outlines with few vertices; everything hidden under pads, clearances, tracks, higher zones and beyond the usable area is free"""
        T = s.T; s.trk = s.squeezed() if T.spec.get('tracks', True) else []; nm = lambda a: s.name.get(a, a); R = T.fillet()
        if not T.spec.get('tidy', True): return
        g = T.g; out = T.B.outline.buffer(3).difference(T.dom); lim = T.B.outline.buffer(T.spec.get('outside', .6)); tr = [(n, LineString(p if len(p) == 2 else bow(p)).buffer(T.w / 2)) for n, p in s.trk]; higher = []; names = list(s.poly)
        for a in sorted(names, key=lambda a: (s.lv[a], -names.index(a))):
            n = nm(a); own = [p.geom(T.layer) for p in s.pads if p.net == n] + [t for m, t in tr if m == n]; foe = unary_union([p.geom(T.layer).buffer(g) for p in s.pads if p.net != n] + [t.buffer(g) for m, t in tr if m != n] + higher + [out])
            free = unary_union([foe] + own); new = []
            for q in Z.parts(s.poly[a]):
                c = fewer(clean(list(q.simplify(.0005).exterior.coords)[:-1]), free, R, T.spec.get('tol', .007), lim); new.append(Polygon(c, [h.coords for h in q.interiors if Polygon(h).area > .01]))
            s.poly[a] = unary_union(new) if len(new) > 1 else new[0] if new else s.poly[a]
            f = unary_union([poly(list(q.exterior.coords)[:-1], R) for q in new]).difference(foe); higher.append(unary_union([opened(f, T.w * .4)] + own).buffer(g))

    # ---------------------------------------------------------------- polygons
    def vertices(s, x):
        """few outline vertices: one where the two tangents meet, or the two tangent points where the corner is hidden by a pad or its clearance"""
        T = s.T; V = []
        for w in x['wraps']:
            c, r, a, p, q = np.array(w['c']), w['r'], w['ang'], np.array(w['p']), np.array(w['q'])
            if a < 1e-4 or r < 1e-6: V.append(tuple(p)); continue
            sag = r * (1 / math.cos(min(a, 3) / 2) - 1); outer = w['side'] > 0 and w['off'] > T.g + 1e-9 or w['side'] < 0 and w['off'] > T.g + 1e-9
            if sag < .004 or (outer and a < 1.75 and not (w['nets'] and T.spec.get('tracks', True))): n = 1
            elif outer and T.spec.get('tracks', True) and w['nets']:          # the arc track makes the corner, the outline cuts it short underneath
                n = int(math.ceil(a / 1.4)); u = (p - c) / r; V += [tuple(c + r * np.array([u[0] * math.cos(t) - u[1] * math.sin(t), u[0] * math.sin(t) + u[1] * math.cos(t)])) for t in (w['side'] * a * k / n for k in range(n + 1))]; continue
            elif outer: n = int(math.ceil(a / 1.4))
            else: V += [tuple(p), tuple(q)]; continue
            f = a / n; u = (p - c) / r; sg = w['side']; R = r / math.cos(f / 2)
            for k in range(n):
                t = sg * f * (k + .5); V.append(tuple(c + R * np.array([u[0] * math.cos(t) - u[1] * math.sin(t), u[0] * math.sin(t) + u[1] * math.cos(t)])))
        return V if x['closed'] else [x['E0']] + V + [x['E1']]

    def core(s, p, more=0):
        """a finished zone without the strip along its borders (the strip at the board edge stays)"""
        return p.difference(p.boundary.difference(s.T.outer_of(s.dom).boundary.buffer(1e-4)).buffer(s.T.hide + more, join_style='mitre'))

    def cut(s, A, S):
        """zone of A = its piece of what higher zones left, cut out by its strings"""
        T = s.T; higher = [p for n, p in s.poly.items()]; full = T.outer_of(s.dom)
        hi = unary_union(higher); free = opened(full.difference(hi)) if higher else full; cuts = []
        for x in S:
            V = s.vertices(x); x['V'] = V
            if x['closed']: cuts.append(LineString(V + [V[0]])); continue
            for k in (0, 1):                                                  # run on to where the end is hidden
                i, j = (0, 1) if k == 0 else (-1, -2); a, b = np.array(V[i]), np.array(V[j]); u = a - b; u = u / (math.hypot(*u) or 1); far = T.edge * 2.2 + .2 if x['kind'][k] == EDGE else T.hide + .02
                e = tuple(a + u * far)
                if x['kind'][k] == EDGE: V[i] = e; continue
                inner = s.core(s.poly[x['kind'][k]], .01)
                if inner.is_empty or inner.covers(Point(e)): V[i] = e; continue
                e = shapely.shortest_line(Point(V[i]), inner).coords[1]; V.insert(0, e) if k == 0 else V.append(e)
            cuts.append(LineString(V))
        F = Z.parts(free.difference(unary_union(cuts).buffer(2e-5, join_style='mitre')) if cuts else free)
        for f in F[:]:                                                        # two nets that only meet at a point were given no border: cut the neck there
            inside = {s.lab[p.id] for p in s.pads if f.contains(Point(p.at))}
            if A not in inside: continue
            for b in sorted(inside):
                if b == A or b in s.alias or s.lv.get(b) != s.lv[A]: continue
                f = next((x for x in F if any(s.lab[p.id] == A and x.contains(Point(p.at)) for p in s.pads) and any(s.lab[p.id] == b and x.contains(Point(p.at)) for p in s.pads)), None)
                if f is None: continue
                t = s.cell[A].intersection(s.cell[b]); c = t.centroid if not t.is_empty else shapely.shortest_line(s.cell[A], s.cell[b]).centroid
                q = shapely.shortest_line(c, f.boundary).coords; u = np.array(q[0]) - np.array(q[1]); u = u / (math.hypot(*u) or 1); best = None
                for a in np.linspace(-1.2, 1.2, 49):
                    v = np.array([u[0] * math.cos(a) - u[1] * math.sin(a), u[0] * math.sin(a) + u[1] * math.cos(a)]) * 3; L = LineString([np.array(c.coords[0]) - v, np.array(c.coords[0]) + v]).intersection(f)
                    L = min((g for g in (L.geoms if hasattr(L, 'geoms') else [L]) if g.length > 0), key=lambda g: g.distance(c), default=None)
                    if L is not None and (best is None or L.length < best.length) and len(Z.parts(f.difference(shapely.affinity.scale(L, 1.05, 1.05).buffer(2e-5)))) > 1: best = L
                if best is None: s.warn.append('%s and %s share one area near %s' % (A, b, Z.at(c.coords[0]))); continue
                F.remove(f); F += Z.parts(f.difference(shapely.affinity.scale(best, 1.05, 1.05).buffer(2e-5)))
        cell = s.cell[A].difference(hi)
        keep = []
        for f in F:
            a = f.intersection(cell).area; own = any(s.lab[p.id] == A and f.contains(Point(p.at)) for p in s.pads)
            o = max((f.intersection(s.cell[b]).area for b in s.lv if b != A and b not in s.poly), default=0)
            if own or a > max(.02, o): keep.append(f)
        g = unary_union(keep).buffer(0); ps = Z.parts(g); g = unary_union([p for p in ps if p.area > .01 or len(ps) == 1])
        g = unary_union([g, g.buffer(T.hide, join_style='mitre').intersection(hi)]).buffer(1e-4, join_style='mitre').buffer(-1e-4, join_style='mitre'); g = opened(g); ps = Z.parts(g)   # under the neighbour's edge
        if not ps: s.warn.append('%s: no area left' % A); s.poly[A] = Polygon(); return
        if len(ps) > 1:
            ps.sort(key=lambda p: -p.area)
            if ps[1].area > .05: s.warn.append('%s: outline falls into %d pieces, second %.2f mm2 at %s' % (A, len(ps), ps[1].area, Z.at(ps[1].representative_point().coords[0])))
        s.poly[A] = g


def job(i): s = job.parts[i]; s.tidy(); return s.poly, s.trk


class Tangent:
    def __init__(T, B, spec):
        T.B, T.spec = B, spec; T.layer = Z.layername(B, spec.get('layer', 'F.Cu')); T.g = spec.get('gap', .1); T.w = spec.get('width', .1); T.edge = spec.get('edge', .3); T.rim = spec.get('rim', True); T.hv = spec.get('hv', True)
        T.reach = spec.get('reach', 2.0); T.hide = T.w * .45; T.prio = spec.get('priority', {}); T.warn = []; T.pre = spec.get('prefix', 'ZT '); T.grp = Z.group(T.pre, T.layer); T.gone = Z.remove_group(B, T.grp); T.lines = get_lines(B, spec, T.layer)
        pat = spec.get('nets')
        if pat: T.lines = {n: v for n, v in T.lines.items() if Z.match(pat, n)}
        if not T.lines: raise SystemExit('no centre lines')
        T.pads = [i for i in B.of('P' + ('V' if spec.get('vias') else '')) if T.layer in i.layers]
        pg = [(p.net, p.geom(T.layer).buffer(.01)) for p in T.pads if p.k == 'P']; pt = shapely.STRtree([g for _, g in pg])                # a via inside a pad of its own adds nothing
        T.pads = [v for v in T.pads if v.k == 'P' or not any(pg[i][0] == v.net and pg[i][1].covers(v.geom(T.layer)) for i in pt.query(v.geom(T.layer)))]
        ko = Z.keepouts(B, T.layer, 'copperpour'); T.outer = B.outline.difference(ko); T.dom = B.outline.buffer(-T.edge, join_style='mitre').difference(ko); c = B.outline.centroid; T.mid = (c.x, c.y)
        T.ko = ko; T.parts = []
        for d in sorted(Z.parts(T.dom), key=lambda d: d.centroid.coords[0][::-1]):
            if any(p.geom(T.layer).intersects(d) for p in T.pads): T.parts.append((T.twin(d) if spec.get('twins', True) else None) or Part(T, d))
        new = [s for s in T.parts if not hasattr(s, 'of')]; job.parts = new
        if len(new) > 1 and 'fork' in multiprocessing.get_all_start_methods():
            with multiprocessing.get_context('fork').Pool(min(len(new), os.cpu_count() or 1)) as p: res = p.map(job, range(len(new)))
        else: res = [job(i) for i in range(len(new))]
        for s, r in zip(new, res): s.poly, s.trk = r
        for s in T.parts:
            if hasattr(s, 'of'): s.poly = {l: shapely.transform(g, s.f) for l, g in s.of.poly.items()}; s.trk = [(n, [tuple(q) for q in s.f(p)]) for n, p in s.of.trk]

    def twin(T, d):
        """a piece that is a turned or shifted copy of a solved one gets the same zones (R9)"""
        mine = [p for p in T.pads if p.geom(T.layer).intersects(d)]
        for s in T.parts:
            if len(mine) != len(s.pads) or hasattr(s, 'of'): continue
            a = np.array([p.at for p in s.pads]); b = np.array([p.at for p in mine]); tr = cKDTree(b)
            for sg, how in ((-1, 'turned 180 degrees'), (1, 'shifted')):
                off = b.mean(0) - sg * a.mean(0); dist, j = tr.query(sg * a + off); nm = {}; f = lambda g: shapely.transform(g, lambda P: sg * P + off)
                if dist.max() > .002 or len(set(j)) < len(j) or f(s.dom).symmetric_difference(d).area > .02: continue
                ok = all(nm.setdefault(p.net, mine[k].net) == mine[k].net and abs(f(p.geom(T.layer)).symmetric_difference(mine[k].geom(T.layer)).area) < 1e-3 for p, k in zip(s.pads, j)) and len(set(nm.values())) == len(nm)
                if not ok or any(shapely.hausdorff_distance(f(shapely.MultiLineString(T.lines[n])), shapely.MultiLineString(T.lines.get(nm.get(n), [[(0, 0), (1, 1)]]))) > .02 for n in s.own if all(LineString(q).intersects(s.dom) for q in T.lines[n])): continue
                c = object.__new__(Part); c.__dict__.update(s.__dict__); c.of, c.how, c.dom, c.pads = s, how, d, mine; c.name = {l: nm[n] for l, n in s.name.items()}; c.f = lambda P, sg=sg, off=off: sg * np.asarray(P) + off; return c

    def outer_of(T, dom):
        """outline area of a part: to the board edge, and a little into rule areas, so that end corners are hidden"""
        o = [p for p in Z.parts(T.outer) if p.intersects(dom)]; g = unary_union(o); return g.union(T.ko.intersection(g.buffer(.1, join_style='mitre'))).buffer(0) if not T.ko.is_empty else g

    def zones(T):
        """[(net, polygon, level, label)]"""
        return [(s.name.get(a, a), q, s.lv[a], a) for s in T.parts for a, g in s.poly.items() for q in Z.parts(g)]

    def fillet(T):
        rad = T.spec.get('radius')
        return rad if rad is not None else round(float(np.median([Z.corners(p, T.layer)[1] for p in T.pads if p.k == 'P'])) + (T.g / 2 if T.spec.get('tracks', True) else T.g + T.w), 3)

    def apply(T):
        B, sp = T.B, T.spec; n = Z.remove_zones(B, T.layer, sp, T.pre); T.rad = T.fillet(); zs = sorted(T.zones(), key=lambda z: -z[2]); base = sp.get('base_priority', 10); T.vert = []
        T.old = Z.remove_tracks(B, T.layer, set(T.lines)) if sp.get('remove_tracks', 'tracks' not in sp.get('lines', {'tracks': 1})) else 0
        for i, (net, q, l, a) in enumerate(zs):
            c = clean(list(q.exterior.coords)[:-1]); T.vert.append((len(c), net))
            B.add_zone(net, (T.layer,), c, holes=[clean(list(h.coords)[:-1]) for h in q.interiors if Polygon(h).area > .01], prio=base + i, clr=T.g, minw=sp.get('min_thickness', T.w - .01), connect='yes', radius=T.rad, island=sp.get('island', 0), name=T.pre + net.split('/')[-1])
        T.trk = [(s.name.get(a, a), p) for s in T.parts for a, p in s.trk]; Z.add_tracks(B, T.grp, T.layer, T.w, T.trk); return n, len(zs)

    def report(T):
        o = []
        for s in T.parts:
            if hasattr(s, 'of'): o.append('part %s: same as part %s, %s' % (Z.at(s.dom.centroid.coords[0]), Z.at(s.of.dom.centroid.coords[0]), s.how)); continue
            lv = defaultdict(list)
            for a, l in s.lv.items(): lv[l].append(s.name.get(a, a).split('/')[-1])
            o.append('part %s: %d nets, %d rim pads, %d islands; draw order %s' % (Z.at(s.dom.centroid.coords[0]), len(s.own), len(s.rim), len(s.isl), ' > '.join('{%s}' % ' '.join(sorted(lv[l])) for l in sorted(lv))))
            o.append('  %d borders, ends: %s' % (len(s.str), ', '.join('%d %s' % (sum(d == k for x in s.str for d in x.get('dirs', [])), k or 'as found') for k in ('hv', 'perp', None))))
        return o + ['! ' + w for w in T.warn]


def clean(c, tol=1e-3):
    """drop repeated and collinear vertices"""
    P = [tuple(round(v, 4) for v in p) for p in c]; ch = True
    while ch and len(P) > 3:
        ch = False
        for i in range(len(P)):
            a, b, d = P[i - 1], P[i], P[(i + 1) % len(P)]; L = math.dist(a, d)
            if math.dist(a, b) < .003 or (abs((b[0] - a[0]) * (d[1] - a[1]) - (b[1] - a[1]) * (d[0] - a[0])) < tol * max(L, 1e-9) and (b[0] - a[0]) * (d[0] - b[0]) + (b[1] - a[1]) * (d[1] - b[1]) >= 0): del P[i]; ch = True; break
    return P


def run(B, spec, out, kicad=True):
    T = Tangent(B, spec); n, m = T.apply(); o = ['%d old zones, %d old group tracks and %d other tracks removed; %d zones made, fillet %.3f' % (n, T.gone, T.old, m, T.rad), Z.points(T.vert), '%d arcs and %d straight tracks where a zone is squeezed, group "%s"' % (sum(len(p) == 3 for _, p in T.trk), sum(len(p) == 2 for _, p in T.trk), T.grp)] + T.report(); Z.write(B, out)
    if kicad:
        from . import measure
        j = Z.refill(out); B = Z.model.Board(out); o += Z.drc_lines(j); o += measure.layer(B, T.layer, {s.name[a] if a in s.name else a for s in T.parts for a in s.lv if a[0] != '#'}, T.g, T.edge, T.w)[0]
    col = {}
    for net, _, l, a in T.zones(): col.setdefault(net, Z.PAL[l % len(Z.PAL)])
    return o, lambda png, zoom, ol: Z.picture(B, T.layer, png, region=zoom, colors=col, outlines=ol)
