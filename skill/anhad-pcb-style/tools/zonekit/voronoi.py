"""Command `voronoi`: an inner layer divided completely between the nets whose vias land on it.
1 links: each net's vias joined by short lines, straight where nothing is in the way; no line crosses a line of another net (rip-up and retry)
2 sites: attached vias grow from radius 0, unattached vias from the radius of their clearance hole; equal growth = additively weighted Voronoi. An unattached via goes to the host that keeps the widest neck
3 a net whose sites alone do not hold together also gets its link as a site (reported)
4 borders: bisectors straightened within a tolerance, each zone pulled back by half the gap, corners rounded by KiCad's fillet; the higher zone draws a border, the lower one lies under it"""
import math
from collections import defaultdict
import numpy as np, shapely
from scipy.spatial import Voronoi as SV
from shapely.geometry import LineString, MultiLineString, Point, Polygon
from shapely.ops import linemerge, unary_union
from . import common as Z
from .outline import chains, fewer, poly
from .tangent import clean, densify, opened


class Vor:
    def __init__(V, B, sp, near=None):
        g = sp.get; V.B, V.sp = B, sp; V.layer = Z.layername(B, g('layer', 'In1.Cu')); V.g = g('gap', .1); V.edge = g('edge', .3); V.neck = g('neck', .25); V.tol = g('straighten', .15); V.rad = g('radius', .5); V.warn = []; V.note = []
        an = [i for i in B.of('PV') if V.layer in i.layers and (i.k == 'V' or i.d['hole'] or len(i.layers) < 3)]; pat = g('nets'); cnt = defaultdict(list)
        for i in an: cnt[i.net].append(i)
        V.nets = sorted(n for n in cnt if n and (Z.match(pat, n) if pat else len(cnt[n]) > 1)); V.own = {n: cnt[n] for n in V.nets}; V.free = [i for i in an if i.net not in V.own]; V.an = an
        ko = Z.keepouts(B, V.layer, 'copperpour'); V.ko = ko; V.dom = B.outline.buffer(-V.edge).difference(ko); V.outer = B.outline.difference(ko); V.parts = [p for p in Z.parts(V.dom) if p.area > .5]
        if near is not None: V.parts = [d for d in V.parts if any(d.distance(Point(p)) < 1 for p in near)]; V.link, V.bad = V.route(); return
        V.link = V.spread(V.links()); V.radius = {i.id: V.sp.get('hole_radius') or math.sqrt(i.geom(V.layer).area / math.pi) + V.g for i in V.free}; V.solve()

    # ---------------------------------------------------------------- links
    def mst(V, n):
        """own vias joined by straight lines, closest first"""
        P = [i.at for i in V.own[n]]; c = list(range(len(P))); out = []
        def f(i):
            while c[i] != i: i = c[i]
            return i
        for d, i, j in sorted((math.dist(P[i], P[j]), i, j) for i in range(len(P)) for j in range(i)):
            if f(i) != f(j) and LineString([P[i], P[j]]).within(V.dom.buffer(.01)): c[f(i)] = f(j); out.append((i, j))
        return out

    def links(V):
        mode = V.sp.get('links', 'auto')
        if mode == 'tracks': return V.from_tracks()
        L, bad = V.route()
        if bad and mode == 'auto':
            T = V.from_tracks()
            if all(T.get(n) for n in V.nets if len(V.own[n]) > 1): V.note.append('links taken from the old tracks (own search left %d crossings)' % len(bad)); return T
        V.warn += bad; return L

    def from_tracks(V):
        d = defaultdict(list)
        for t in V.B.of('T'):
            if V.layer in t.layers and t.net in V.own: d[t.net].append(LineString(t.core.coords))
        return {n: list((lambda m: m.geoms if hasattr(m, 'geoms') else [m])(linemerge(MultiLineString(l)) if len(l) > 1 else l[0])) for n, l in d.items()}

    def route(V):
        """negotiated search on a grid, one part of the board after the other: everybody takes the cheapest way, crossings get dearer every round, several orders are tried, every path is pulled straight"""
        L = defaultdict(list); bad = []; V.steps = 0; solved = []
        for d in V.parts:
            own = {n: [i for i in V.own[n] if i.core.intersects(d)] for n in V.nets}; own = {n: v for n, v in own.items() if len(v) > 1}
            if own:
                V.sp['_wide'] = min([.4] + [V.channel(V.spread(x)) for _, x in solved]) if V.sp.get('twins', True) else .25; t = V.twin(solved, d, own) if V.sp.get('twins', True) else None; l, b = V.route_part(d, own, t); bad += b; solved.append((d, l))
                for n in l: L[n] += l[n]
        return dict(L), bad

    def twin(V, solved, d, own):
        """links of a solved part with the same shape, turned or shifted onto this one; None if they do not fit its vias"""
        for d0, L0 in solved:
            for sg in (-1, 1):
                a, b = np.array(d0.centroid.coords[0]), np.array(d.centroid.coords[0]); f = lambda g: shapely.transform(g, lambda P: sg * (P - a) + b)
                if f(d0).symmetric_difference(d).area > .02: continue
                out = {}; ok = True
                for n, ls in L0.items():
                    G = [f(l) for l in ls]; U = unary_union(G); m = {k: sum(U.distance(i.core) < .05 for i in v) for k, v in own.items()}; k = max(m, key=m.get)
                    if k in out or m[k] < 2: ok = False; break
                    at = [i.at for i in own[k]]; snap = lambda p: min(at, key=lambda q: math.dist(p, q)) if min(math.dist(p, q) for q in at) < .12 else p
                    G = [LineString([snap(q) for q in g.coords]) for g in G]; ends = [q for g in G for q in (g.coords[0], g.coords[-1])]; G = [g for g in G if g.length > .01 and all(q in at or ends.count(q) > 1 or sum(h.distance(Point(q)) < 1e-6 for h in G) > 1 for q in (g.coords[0], g.coords[-1]))]
                    for p in at:
                        if G and min(g.distance(Point(p)) for g in G) > 1e-6: G.append(LineString([min(at, key=lambda q: (q == p or min(g.distance(Point(q)) for g in G) > 1e-6, math.dist(p, q))), p]))
                    out[k] = G
                    if not G or len(Z.parts(unary_union(G).buffer(1e-3))) > 1: ok = False; break
                if not ok or set(out) != set(own): continue
                T = {n: unary_union(g) for n, g in out.items()}
                if all(T[x].distance(T[y]) > V.g + .05 for x in T for y in T if x < y) and all(T[n].distance(i.geom(V.layer)) > V.g for n in T for i in V.an if i.net != n): return out

    def route_part(V, dom, own, twin=None):
        from skimage.graph import MCP_Geometric
        import random, time
        if twin and V.channel(V.spread(twin)) >= .9 * V.sp.get('_wide', .25): V.note.append('one part has the links of its twin'); return twin, []
        h = V.sp.get('grid', .1); x0, y0, x1, y1 = dom.bounds; nx, ny = int((x1 - x0) / h) + 2, int((y1 - y0) / h) + 2; X, Y = np.meshgrid(x0 + np.arange(nx) * h, y0 + np.arange(ny) * h); Q = shapely.points(X.ravel(), Y.ravel()); inside = shapely.intersects(dom.buffer(-V.neck / 2), Q).reshape(ny, nx)
        cell = lambda p: (min(ny - 1, max(0, round((p[1] - y0) / h))), min(nx - 1, max(0, round((p[0] - x0) / h)))); pt = lambda c: (x0 + c[1] * h, y0 + c[0] * h); dist = lambda g: shapely.distance(Q, g).reshape(ny, nx)
        an = [i for i in V.an if i.core.distance(dom) < 1]; near = {i.id: np.hypot(X - i.at[0], Y - i.at[1]) - math.sqrt(i.geom(V.layer).area / math.pi) for i in an}; need = V.g + V.neck / 2; lane = V.g + V.neck; base = {}; wall = {}; grown = dom.buffer(1e-3)
        for n in own:
            c = np.where(inside, 1.0, -1.0)
            for i in an:
                if i.net != n: c[near[i.id] < need - .05] = -1; c[(near[i.id] < need + .1) & (c > 0)] = 1.6
            base[n] = c; wall[n] = unary_union([i.geom(V.layer) for i in an if i.net != n]).buffer(need - .03)
        size = {n: shapely.MultiPoint([i.at for i in v]).convex_hull.length for n, v in own.items()}; ml = lambda ls: MultiLineString([list(l.coords) for l in ls])

        def tree(n, L, D, hist, pres):
            c = base[n].copy(); oth = [m for m in L if m != n]; V.steps += 1
            for m in oth: d = D[m]; c[(c > 0) & (d < lane)] += pres * .15; c[(c > 0) & (d < h * .8)] += pres
            c = np.where(c > 0, c + hist, c); O = unary_union([l for m in oth for l in L[m]]) if oth else None; comp = [[i.at] for i in own[n]]; out = []
            def clear(a, b):
                s = LineString([a, b]); return s.within(grown) and not s.intersects(wall[n]) and (O is None or s.distance(O) > lane - .02)
            for p in [p for k in comp for p in k]: r, s = cell(p); w = c[max(0, r - 2):r + 3, max(0, s - 2):s + 3]; np.maximum(w, 1, out=w)
            while len(comp) > 1:
                best = min(((math.dist(p, q), i, j, p, q) for i in range(len(comp)) for j in range(i) for p in comp[i] for q in comp[j] if clear(p, q)), default=None); maze = []
                i = min(range(len(comp)), key=lambda i: len(comp[i])) if not best else best[1]
                if best: path = [best[3], best[4]]; j = best[2]
                else:
                    m = MCP_Geometric(c); cost, _ = m.find_costs([cell(p) for p in comp[i]]); e = min(((cost[cell(p)], j, p) for j in range(len(comp)) if j != i for p in comp[j]), key=lambda t: t[0])
                    if not np.isfinite(e[0]): return None
                    j = e[1]; path = [pt(t) for t in m.traceback(cell(e[2]))]; path[0] = min(comp[i], key=lambda p: math.dist(p, path[0])); path[-1] = e[2]; k = 0; q = [path[0]]
                    while k < len(path) - 1:                                  # pull straight
                        z = len(path) - 1
                        while z > k + 1 and not clear(path[k], path[z]): z = max(k + 1, k + (z - k) * 3 // 4)
                        q.append(path[z]); k = z
                    path = list(LineString(q).simplify(h * .4).coords) if len(q) > 1 and LineString(q).length else q
                out.append(LineString(path)); a, b = sorted((i, j)); comp[a] = comp[a] + comp[b] + [tuple(p) for p in path[1:-1]]; comp.pop(b)
            return out

        best = None; good = []; t0 = time.time(); limit = V.sp.get('seconds', 30) / len(V.parts); seed = 0
        while best is None or seed < V.sp.get('orders', 6) and time.time() - t0 < limit or best[0][0] and time.time() - t0 < limit:
            rnd = random.Random(seed); order = sorted(own, key=lambda n: size[n] * (1 if not seed else rnd.uniform(.3, 3))); seed += 1; L = {}; D = {}; hist = np.zeros((ny, nx)); dead = []
            for r in range(V.sp.get('rounds', 14)):
                todo = order if r < 2 else [n for n in order if n in hot]
                for n in todo:
                    L.pop(n, None); D.pop(n, None); t = tree(n, L, D, hist, 2.0 * 1.7 ** r)
                    if t is None: dead.append(n); continue
                    L[n] = t; D[n] = dist(ml(t))
                order = [n for n in order if n not in dead]; G = {n: ml(L[n]) for n in L}; X2 = [(a, b) for a in L for b in L if a < b and G[a].distance(G[b]) < V.g + .05]; hard = [(a, b) for a, b in X2 if G[a].intersects(G[b])]; key = (len(hard) + len(dead), len(X2), sum(g.length for g in G.values()))
                if best is None or key < best[0]: best = (key, dict(L), ['%s crosses %s near %s' % (a, b, Z.at(shapely.get_coordinates(G[a].intersection(G[b]))[0])) for a, b in hard] + ['%s: no way to join its vias at neck %.2f' % (n, V.neck) for n in dead])
                if not X2 and not dead: good.append((key[2], dict(L)))
                if not X2 or time.time() - t0 > limit: break
                hot = {n for p in X2 for n in p}
                for a, b in X2: hist[np.maximum(D[a], D[b]) < lane] += 1 + r * .5
        if good:                                                              # of the shortest solutions the one with the widest channels
            pick = []
            for l, L in sorted(good, key=lambda t: t[0]):
                if all(abs(l - k[0]) > .05 for k in pick) and len(pick) < V.sp.get('compare', 4) and l < 1.15 * min(g[0] for g in good): pick.append((l, L))
            if twin: pick.append((0, twin))
            score = [(round(min(V.channel(V.spread(L)), V.sp.get('channel', .4)), 2), -l) for l, L in pick]; 
            if twin and score[-1][0] >= .9 * max(score)[0]: V.note.append('one part has the links of its twin'); return twin, []
            top = max(score)[0]; return next(L for (c, _), (_, L) in zip(score, pick) if c >= .9 * top), []              # channels nearly as wide: the shortest
        return best[1], best[2]

    def channel(V, L):
        """narrowest channel around the links: distance to foreign links and vias"""
        G = {n: unary_union(l) for n, l in L.items()}; d = [9.0]
        for n, g in G.items():
            d += [g.distance(G[m]) for m in G if m > n] + [g.distance(i.core) - (V.g if i.net not in V.own else 0) for i in V.an if i.net != n]
        return min(d)


    def spread(V, L, it=45):
        """links pushed apart until every channel is shared evenly; ends stay on their vias"""
        D = V.sp.get('spread', .7)
        if not D or not L: return L
        from scipy.spatial import cKDTree
        g0 = {n: unary_union(ls) for n, ls in L.items()}; C = [(n, np.array(densify(list(l.coords), .2), float)) for n, ls in L.items() for l in ls]; fix = {n: cKDTree([i.at for i in V.own[n]] + [p for l in ls for p in l.coords if sum(math.dist(p, q) < 1e-6 for m in ls for q in m.coords) > 1]) for n, ls in L.items()}; held = [fix[n].query(c)[0] < 1e-6 for n, c in C]
        for h in held: h[0] = h[-1] = True
        vp = np.array([i.at for i in V.an]); vn = np.array([i.net for i in V.an]); vr = np.array([0 if i.net in V.own else math.sqrt(i.geom(V.layer).area / math.pi) + V.g for i in V.an]); rim = V.dom.boundary
        for _ in range(it):
            new = []
            for (n, c), h in zip(C, held):
                f = np.zeros_like(c); f[1:-1] = .35 * ((c[2:] + c[:-2]) / 2 - c[1:-1]); o = [x for m, x in C if m != n]
                def push(q, d): u = (c - q) / np.maximum(np.hypot(*(c - q).T), 1e-6)[:, None]; return u * np.clip(D - d, 0, .5)[:, None] * .2
                if o: o = np.vstack(o); d, k = cKDTree(o).query(c); f += push(o[k], d)
                k = vn != n
                if k.any(): w = np.hypot(c[:, None, 0] - vp[k][None, :, 0], c[:, None, 1] - vp[k][None, :, 1]) - vr[k]; j = w.argmin(1); f += push(vp[k][j], w[np.arange(len(c)), j])
                e = shapely.points(c); q = shapely.get_coordinates(shapely.line_interpolate_point(rim, shapely.line_locate_point(rim, e))); f += push(q, np.hypot(*(c - q).T) + D / 2)
                f = np.clip(f, -.04, .04); f[h] = 0; new.append((n, c + f))
            C = new
        out = defaultdict(list)
        for n, c in C: out[n].append(LineString(c))
        G = {n: unary_union(l) for n, l in out.items()}; vg = np.array([i.geom(V.layer) for i in V.an]); ok = lambda G: sum(G[a].intersects(G[b]) for a in G for b in G if a < b) + sum(shapely.intersects(G[n], vg[vn != n]).any() for n in G)
        return dict(out) if ok(G) <= ok(g0) else L

    # ---------------------------------------------------------------- partition
    def cells(V, use):
        """label -> region. Labels: nets and ids of unattached vias"""
        out = defaultdict(list)
        for d in V.parts:
            pts = []; lab = []
            for i in V.an:
                if not d.buffer(.5).contains(i.core): continue
                r = V.radius.get(i.id, 0); q = [(i.at[0] + r * math.cos(t), i.at[1] + r * math.sin(t)) for t in np.linspace(0, 2 * math.pi, 24, endpoint=False)] if r else [i.at]; pts += q; lab += [i.net if i.net in V.own else i.id] * len(q)
            for n in sorted(use):
                for l in V.link.get(n, []):
                    if l.intersects(d): q = densify(list(l.coords), .04); pts += q; lab += [n] * len(q)
            if not pts: continue
            P, k = np.unique(np.round(np.array(pts, float), 5), axis=0, return_index=True); lab = [lab[i] for i in k]; b = d.bounds; w = 9 * max(b[2] - b[0], b[3] - b[1]); m = ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)
            S = SV(np.vstack([P, [(m[0] + w, m[1]), (m[0] - w, m[1]), (m[0], m[1] + w), (m[0], m[1] - w)]])); by = defaultdict(list)
            for i in range(len(P)): by[lab[i]].append(Polygon(S.vertices[S.regions[S.point_region[i]]]))
            o = unary_union([p for p in Z.parts(V.outer) if p.intersects(d)]); o = o.union(V.ko.intersection(o.buffer(.1, join_style='mitre'))) if not V.ko.is_empty else o
            for l, c in by.items(): out[l].append(unary_union(c).intersection(o))
        return {l: unary_union(g) for l, g in out.items()}

    def join(V, C, host): return {n: unary_union([C[n]] + [C[i] for i, h in host.items() if h == n and i in C]) for n in V.nets if n in C}

    def width(V, n, g):
        """neck of net n in region g, with the gap and the antipads taken off"""
        hol = [i.geom(V.layer).buffer(V.g) for i in V.an if i.net != n and i.core.distance(g) < .5]; c = g.buffer(-V.g / 2).intersection(V.dom); c = c.difference(unary_union(hol)) if hol else c
        out = 9.0
        for d in V.parts:
            a = [i.geom(V.layer) for i in V.own[n] if i.core.intersects(d)]
            if len(a) > 1: out = min(out, Z.neck(unary_union([c.intersection(d)] + a), a, tol=.02, hi=.8)[0] or 0)
        return out

    def solve(V):
        use = set(V.nets) if V.sp.get('link_sites') == 'all' else set(); need = V.neck
        for _ in range(len(V.nets) + 1):
            C = V.cells(use); host = {}; nb = {}
            for i in V.free:
                if i.id not in C: continue
                d = {n: C[i.id].boundary.buffer(1e-5).intersection(C[n].boundary).length for n in V.nets if n in C and C[n].distance(C[i.id]) < 1e-5}; nb[i.id] = sorted(d, key=lambda n: -d[n])[:3]; host[i.id] = nb[i.id][0] if d else None
            R = V.join(C, host); W = {n: V.width(n, R[n]) for n in R}; weak = [n for n in V.nets if n in W and W[n] < need and n not in use]
            if not weak: break
            use |= set(weak)
        for _ in range(3):                                                    # hosts: move an unattached via to the neighbour where the narrower of the two necks gets wider
            ch = False
            for i, hs in nb.items():
                for h in hs[1:]:
                    a = host[i]
                    if a is None or h == a or min(W[a], W[h]) >= .45: continue
                    t = {**host, i: h}; r = {n: unary_union([C[n]] + [C[k] for k, x in t.items() if x == n]) for n in (a, h)}; w = {n: V.width(n, r[n]) for n in r}
                    if min(w.values()) > min(W[a], W[h]) + .02: host = t; W.update(w); R.update(r); ch = True
            if not ch: break
        V.use, V.host, V.W, V.R = use, host, W, R
        if use: V.note.append('sites along the link (vias alone do not hold the net together at %.2f mm): %s' % (need, ', '.join(n.split('/')[-1] for n in sorted(use))))
        V.borders()

    # ---------------------------------------------------------------- outlines
    def narrow(V, n, g):
        """(neck, where) of net n with the corners rounded, per part the narrowest"""
        hol = [i.geom(V.layer).buffer(V.g) for i in V.an if i.net != n and i.core.distance(g) < .5]; c = unary_union([poly(list(p.exterior.coords)[:-1], V.rad) for p in Z.parts(g.buffer(-V.g / 2, join_style='mitre', mitre_limit=3))]).intersection(V.dom); c = c.difference(unary_union(hol)) if hol else c; out = (9.0, None)
        for d in V.parts:
            a = [i.geom(V.layer) for i in V.own[n] if i.core.intersects(d)]
            if len(a) > 1: w = Z.neck(unary_union([c.intersection(d)] + a), a, tol=.02, hi=.8); out = min(out, (w[0] or 0, w[1]), key=lambda t: t[0])
        return out

    def borders(V):
        """one line per border between two junctions, the same for both sides, with as few corners as `straighten`, the via clearances and the necks (90 %) allow. Of two neighbours the higher zone draws it (pulled back by half the gap),
        the lower one runs on underneath and KiCad cuts it back. Highest = fewest corners to draw, so the long outer zones come last"""
        ref = {n: V.narrow(n, g)[0] for n, g in V.R.items()}; block = unary_union([i.geom(V.layer).buffer(V.g / 2 + .02) for i in V.an]); slow = []; best = None; memo = {}
        for k in range(8):
            tol = lambda l: V.tol * min([f for p, f in slow if l.distance(p) < .45] or [1]); R, L = chains(V.R, tol, block, memo); w = {n: V.narrow(n, R[n]) for n in R}; weak = {n: w[n] for n in w if w[n][0] < .9 * ref[n] - .011}; lost = len(V.R) - len(R); key = (lost, sum(1 + 10 * (1 - w[n][0] / ref[n]) for n in weak))
            if best is None or key < best[0]: best = (key, R, L, w)
            if not weak and not lost: break
            for n, (x, p) in weak.items():
                if p is None: p = V.own[n][0].at
                q = Point(p); old = [f for o, f in slow if o.distance(q) < .3]; slow.append((q, .5 * min(old or [1])))
        _, R, L, w = best; V.R = R; V.W = {n: w[n][0] for n in w}; V.note += ['neck of %s falls from %.2f to %.2f' % (n, ref[n], V.W[n]) for n in R if V.W[n] < .9 * ref[n] - .011]; left = set(R); V.order = []
        pat = V.sp.get('lowest', []); pat = [pat] if isinstance(pat, str) else pat; low = lambda n: next((len(pat) - k for k, x in enumerate(pat) if Z.match(x, n)), 0)
        while left:                                                           # highest first
            cost = {n: sum(len(l.coords) for a, l in L if n in a and set(a) <= left) for n in left}; n = min(sorted(left), key=lambda n: (low(n), cost[n], R[n].intersection(V.dom).boundary.intersection(V.dom.boundary.buffer(1e-3)).length)); left.discard(n); V.order.append(n)
        V.poly = {}; out = V.B.outline.buffer(3).difference(V.dom); lim = V.B.outline.buffer(V.sp.get('outside', .6)); higher = []
        for n in V.order:
            own = [i.geom(V.layer) for i in V.own[n]]; foe = unary_union([out] + higher + [i.geom(V.layer).buffer(V.g) for i in V.an if i.net != n]); free = unary_union([foe] + own); new = []
            for p in Z.parts(opened(R[n].buffer(-V.g / 2 - 2e-4, join_style='mitre', mitre_limit=3), .02)):
                if any(i.core.intersects(p) for i in V.own[n]): new.append(Polygon(fewer(clean(list(p.exterior.coords)[:-1]), free, V.rad, V.sp.get('tol', .02), lim), [h.coords for h in p.interiors if Polygon(h).area > .01]))
            V.poly[n] = new; higher.append(unary_union([opened(unary_union([poly(list(q.exterior.coords)[:-1], V.rad) for q in new]).difference(foe), .045)] + own).buffer(V.g))

    def apply(V):
        B, sp = V.B, V.sp; pre = sp.get('prefix', 'ZV '); n = Z.remove_zones(B, V.layer, sp, pre); k = 0; base = sp.get('base_priority', 10)
        if sp.get('remove_tracks', True):
            for t in B.of('T'):
                if V.layer in t.layers and t.net in V.own: B.set_(t.id, None)
        V.vert = []
        for net in reversed(V.order):                                       # lowest first
            for q in V.poly[net]:
                c = clean(list(q.exterior.coords)[:-1]); V.vert.append((len(c), net)); k += 1
                B.add_zone(net, (V.layer,), c, holes=[clean(list(h.coords)[:-1]) for h in q.interiors if Polygon(h).area > .01], prio=base + k, clr=V.g, minw=sp.get('min_thickness', .1), connect='yes', radius=V.rad, island=0, name=pre + net.split('/')[-1])
        return n, k


def crossings(B, sp, near, seconds=3):
    """how many links cross, in the parts of the layer round the points `near`: for `pools`, which asks before it puts a via there"""
    return len(Vor(B, {**sp, 'seconds': seconds, 'orders': 1, 'twins': False, 'compare': 1}, near).bad)


def run(B, spec, out, kicad=True):
    V = Vor(B, spec); old = len([t for t in B.of('T') if V.layer in t.layers and t.net in V.own]); n, m = V.apply(); Z.write(B, out)
    o = ['%d nets, %d attached vias, %d other vias hosted; %d old zones and %d tracks removed, %d zones made' % (len(V.nets), sum(map(len, V.own.values())), len(V.free), n, old if spec.get('remove_tracks', True) else 0, m), Z.points(V.vert)] + V.note + ['! ' + w for w in V.warn]
    if kicad:
        from . import measure
        j = Z.refill(out); B = Z.model.Board(out); o += Z.drc_lines(j); l, W = measure.layer(B, V.layer, V.nets, V.g, V.edge, .1); o += l; o += ['! %s: neck %.3f mm at %s' % (n, w, Z.at(c) if c else '?') for n, (w, c) in sorted(W.items()) if w is not None and w < V.neck - .01]
    col = Z_colors(V); lk = [(list(l.coords), (1, 1, 1), .03) for ls in V.link.values() for l in ls] if spec.get('show_links', True) else []
    return o, lambda png, zoom, ol: Z.picture(B, V.layer, png, region=zoom, colors=col, outlines=ol, lines=lk)


def Z_colors(V):
    """neighbours in different colours"""
    c = {}
    for n in V.R:
        used = {c[m] for m in c if V.R[m].distance(V.R[n]) < .01}; c[n] = next(k for k in range(40) if k not in used)
    return {n: Z.PAL[k % len(Z.PAL)] for n, k in c.items()}
