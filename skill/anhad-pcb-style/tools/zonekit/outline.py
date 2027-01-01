"""Few outline vertices: vertices are dropped or merged as long as the copper (after KiCad's corner fillet) stays the same outside `free`, the area that is decided by something else
(pads, clearances, higher zones, tracks, the board edge)."""
import math
import numpy as np, shapely
from shapely.geometry import Polygon
from . import common as Z


def fillet(c, R, seg=5):
    """ring with its corners rounded as KiCad does: radius R, less where an edge is shorter than two tangent lengths"""
    P = np.asarray(c, float); a, b = np.roll(P, 1, 0) - P, np.roll(P, -1, 0) - P; la, lb = np.hypot(*a.T), np.hypot(*b.T); ua, ub = a / np.maximum(la, 1e-12)[:, None], b / np.maximum(lb, 1e-12)[:, None]
    th = np.arccos(np.clip((ua * ub).sum(1), -1, 1)); t = np.minimum(R / np.maximum(np.tan(th / 2), 1e-9), np.minimum(la, lb) * .5); r = t * np.tan(th / 2); ok = (th < math.pi - 1e-3) & (th > 1e-3) & (t > 1e-6)
    bi = ua + ub; bi /= np.maximum(np.hypot(*bi.T), 1e-12)[:, None]; C = P + bi * (r / np.maximum(np.sin(th / 2), 1e-9))[:, None]; p, q = P + ua * t[:, None], P + ub * t[:, None]; k = np.linspace(0, 1, seg)[:, None, None]
    u, v = (p - C), (q - C); w = (math.pi - th); s = np.maximum(np.sin(w), 1e-9)[None, :, None]; A = C + (np.sin((1 - k) * w[None, :, None]) * u + np.sin(k * w[None, :, None]) * v) / s
    small = w < 1e-3; A[:, small] = P[small]; A[:, ~ok] = P[~ok]; return A.transpose(1, 0, 2).reshape(-1, 2)


def poly(c, R):
    g = Polygon(fillet(c, R)); return g if g.is_valid else g.buffer(0)


def meet(a, b, c, d):
    """where the lines ab and cd meet"""
    u, v = b - a, d - c; k = u[0] * v[1] - u[1] * v[0]
    return None if abs(k) < 1e-3 * math.hypot(*u) * math.hypot(*v) + 1e-12 else a + u * (((c - a)[0] * v[1] - (c - a)[1] * v[0]) / k)


def minus(q, g, m=.01):
    """q without g; g is cut to the neighbourhood of q first"""
    if q.is_empty: return q
    b = q.bounds; w = (b[0] - m, b[1] - m, b[2] + m, b[3] + m)
    try: return q.difference(shapely.clip_by_rect(g, *w))
    except shapely.errors.GEOSException: return q.buffer(0).difference(g.intersection(shapely.box(*w)).buffer(0))


def fewer(c, free, R, tol=.005, inside=None, reach=3.0):
    """ring c with as few vertices as possible"""
    V = [np.array(p, float) for p in c]; ref = poly(V, R); free = free.buffer(3e-4, 2).simplify(3e-4); lim = inside
    def ok(W, near, old):
        """old: the vertices that go, between their two neighbours"""
        if len(W) < 3: return False
        sw = Polygon(list(old) + list(near)[::-1]) if len(old) + len(near) > 2 else None
        if sw is not None:                                                    # quick no: the swept area is far too thick
            q = minus(sw if sw.is_valid else sw.buffer(0), free)
            if q.area > .002 and not q.buffer(-.06, 2).is_empty: return False
        g = Polygon(W)
        if not g.is_valid: return False
        if lim is not None and any(not lim.contains(shapely.Point(p)) for p in near): return False
        d = poly(W, R).symmetric_difference(ref)
        if d.is_empty or d.area < 1e-7: return True
        for q in shapely.get_parts(d):
            if q.area < 1e-7 or q.length < 2 * tol: continue
            r = minus(q, free)
            if not r.is_empty and not r.buffer(-tol / 2, 2).is_empty: return False
        return True
    ch = True; n = 0
    while ch and n < 6:
        ch = False; n += 1
        for k in (12, 8, 5, 3, 2, 1) if n == 1 else (3, 2, 1):
            i = 0
            while i < len(V) and len(V) - k >= 3:
                U = V[i:] + V[:i]; W = U[k:]                                  # without k vertices
                if ok(W, [], [U[-1]] + U[:k + 1]): V = W[-i:] + W[:-i] if i else W; ch = True; continue
                if k > 1:                                                     # k vertices become one
                    a, b = U[-1], U[k]; X = [meet(a, U[0], U[k - 1], b), (U[0] + U[k - 1]) / 2] + ([U[k // 2]] if k > 2 else []); X = [x for x in X if x is not None and math.hypot(*(x - U[0])) < reach]
                    x = next((x for x in X if ok([x] + W, [x], [U[-1]] + U[:k + 1])), None)
                    if x is not None: W = [x] + W; V = W[-i:] + W[:-i] if i else W; ch = True
                i += 1
    return [tuple(round(float(x), 4) for x in p) for p in V]


def straight(l, room, tol, step=.2, off=5):
    """line with the fewest corners between the ends of l: every segment stays inside `room` and within tol of l. Shortest chain over points beside l"""
    l = l.simplify(.004); full = l.buffer(tol, 4).intersection(room).union(l.buffer(1e-3, 1)).simplify(4e-4); shapely.prepare(full); n = max(2, int(math.ceil(l.length / step))); s = np.linspace(0, l.length, n + 1); P = shapely.get_coordinates(shapely.line_interpolate_point(l, s)); e = min(.3, l.length / 4)
    T = shapely.get_coordinates(shapely.line_interpolate_point(l, np.minimum(s + e, l.length))) - shapely.get_coordinates(shapely.line_interpolate_point(l, np.maximum(s - e, 0))); T /= np.maximum(np.hypot(*T.T), 1e-9)[:, None]; N = np.column_stack([-T[:, 1], T[:, 0]])
    d = np.linspace(-.95, .95, off) * tol; Q = (P[:, None] + N[:, None] * d[None, :, None]).reshape(-1, 2); lev = np.repeat(np.arange(n + 1), off); ok = shapely.covers(full, shapely.points(Q)) & (lev > 0) & (lev < n)
    Q = np.vstack([P[:1], Q[ok], P[-1:]]); lev = np.concatenate([[0], lev[ok], [n]]); dev = np.concatenate([[0], np.abs(np.tile(d, n + 1))[ok], [0]]); m = len(Q); best = np.full(m, 1e9); best[0] = 0; prev = np.zeros(m, int)
    done = np.zeros(m, bool); front = np.array([0])                           # breadth first: one more segment per round
    for k in range(1, 400):
        done[front] = True; a, b = [], []
        for i in front: j = np.where(~done & (lev > lev[i]))[0]; a.append(np.full(len(j), i)); b.append(j)
        if not a: break
        a, b = np.concatenate(a), np.concatenate(b)
        if not len(a): break
        for f in (.5, .25, .75, .12, .88): g = shapely.covers(full, shapely.points(Q[a] + (Q[b] - Q[a]) * f)); a, b = a[g], b[g]                # cheap tests first
        if not len(a): break
        g = shapely.covers(full, shapely.linestrings(np.stack([Q[a], Q[b]], 1))); a, b = a[g], b[g]; w = best[a] + np.hypot(*(Q[a] - Q[b]).T) + dev[b]; o = np.argsort(w); new = []
        for i in o:
            if best[b[i]] > 1e8: best[b[i]] = w[i]; prev[b[i]] = a[i]; new.append(b[i])
        if best[-1] < 1e8 or not new: break
        front = np.array(new)
    if best[-1] > 1e8: return l
    o = [m - 1]
    while o[-1]: o.append(prev[o[-1]])
    return shapely.LineString(Q[o[::-1]])


def chains(regions, tol, block=None, memo=None):
    """Partition with straight borders: every border between two junctions is one polyline with few corners, within tol, the same for both sides, outside `block`. regions {name: polygon}; tol a number or a function of the border.
    `memo` keeps solved borders between calls with the same regions. Returns (regions, [(names, line)])"""
    from shapely.ops import linemerge, polygonize, unary_union
    R = {n: shapely.set_precision(g, 1e-4) for n, g in regions.items()}; U = unary_union([g.boundary for g in R.values()]); m = linemerge(U) if U.geom_type != 'LineString' else U; L = list(m.geoms) if hasattr(m, 'geoms') else [m]
    out = unary_union(list(R.values())).boundary.buffer(1e-3); names = list(R); tr = shapely.STRtree([R[n] for n in names]); S = []; who = []; T = []; b = unary_union(list(R.values())).buffer(.01); b = b.difference(block) if block is not None else b
    memo = {} if memo is None else memo
    def fit(i, t):
        if (i, t) not in memo: memo[i, t] = straight(L[i], b, t)
        return memo[i, t]
    for h, l in enumerate(L):
        q = l.interpolate(.5, normalized=True); who.append(sorted(names[i] for i in tr.query(q.buffer(2e-3), predicate='intersects'))[:2]); T.append(tol(l) if callable(tol) else tol)
        S.append(l.simplify(min(T[-1], .005)) if out.covers(q) else l.simplify(T[-1] / 3) if l.is_ring else fit(h, T[-1]))
    for k in range(5):                                                        # borders that now touch each other go back a little
        st = shapely.STRtree(S); bad = {i for i, l in enumerate(S) if not l.is_simple or any(j != i and not l.touches(S[j]) for j in st.query(l, predicate='intersects'))}
        if not bad: break
        for i in bad: T[i] *= .5; S[i] = L[i] if k > 2 else L[i].simplify(T[i]) if out.covers(L[i].interpolate(.5, normalized=True)) or L[i].is_ring else fit(i, T[i])
    got = {n: [] for n in R}
    for f in polygonize(unary_union(S)):
        a = {n: f.intersection(g).area for n, g in R.items() if f.intersects(g)}; n = max(a, key=a.get, default=None)
        if n is not None and a[n] > .3 * f.area: got[n].append(f)
    return {n: unary_union(f) for n, f in got.items() if f}, [(w, l) for w, l in zip(who, S) if len(w) == 2]
