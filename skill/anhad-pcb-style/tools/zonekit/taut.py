"""Taut strings: the shortest curve of a given homotopy class among discs, each disc with its own radius.

Topology comes from a Delaunay triangulation of the pad centres: a curve is the word of triangulation edges it crosses. Each crossed edge is a gate with one pad
on the left and one on the right, and the number of lines that cross the gate between pad and string sets the distance the string keeps from that pad.
Result: straight tangents between discs, arcs on the discs. Left = (-uy, ux) of the direction, in raw board coordinates."""
import math
import numpy as np, shapely
from scipy.spatial import Delaunay
from shapely.geometry import LineString


class Mesh:
    def __init__(M, pts, rim=None):
        """rim: boundary line; triangulation edges that lie on it are no gates"""
        M.p = np.asarray(pts, float); T = Delaunay(M.p).simplices
        e = {tuple(sorted((int(t[i]), int(t[i - 1])))) for t in T for i in range(3)}
        M.e = sorted(e)
        if rim is not None: d = shapely.distance(shapely.points([(M.p[a] + M.p[b]) / 2 for a, b in M.e]), rim) + shapely.distance(shapely.points([M.p[a] * .8 + M.p[b] * .2 for a, b in M.e]), rim); M.e = [x for x, v in zip(M.e, d) if v > 2e-3]
        M.seg = shapely.linestrings([[M.p[a], M.p[b]] for a, b in M.e]); M.tree = shapely.STRtree(M.seg)

    def word(M, line, closed=False):
        """reduced crossing word of a polyline: [(edge, t on the edge, left point)]"""
        P = np.asarray(line, float); S = shapely.linestrings(np.stack([P[:-1], P[1:]], 1)); out = []
        I, J = M.tree.query(S, predicate='intersects')
        for i, j in zip(I, J):
            a, b = M.e[j]; p, r = P[i], P[i + 1] - P[i]; q, s = M.p[a], M.p[b] - M.p[a]; d = r[0] * s[1] - r[1] * s[0]
            if abs(d) < 1e-14: continue
            w = q - p; u = (w[0] * s[1] - w[1] * s[0]) / d; t = (w[0] * r[1] - w[1] * r[0]) / d
            if 0 <= u < 1 and 0 <= t <= 1: out.append((i + u, int(j), t, b if d > 0 else a))     # b lies left of the direction when cross(r, s) > 0
        st = []
        for _, j, t, l in sorted(out):
            if st and st[-1][0] == j: st.pop()
            else: st.append((j, t, l))
        if closed:
            while len(st) > 1 and st[0][0] == st[-1][0]: st = st[1:-1]
        return st


def funnel(E0, E1, gates):
    """taut string through point gates [(left xy, right xy)]: [(gate index, side)] of the corners it touches"""
    G = [(E0, E0)] + list(gates) + [(E1, E1)]
    area = lambda a, b, c: (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
    same = lambda a, b: abs(a[0] - b[0]) + abs(a[1] - b[1]) < 1e-9
    out = []; ap = l = r = G[0][0]; ai = li = ri = 0; i = 1; n = 0
    while i < len(G) and n < 200000:
        n += 1; L, R = G[i]
        if area(ap, r, R) >= 0:                                                # right side tightens (turns left)
            if same(ap, r) or area(ap, l, R) < 0: r, ri = R, i
            else:
                out.append((li - 1, 1)); ap, ai = l, li; l = r = ap; ri = li; i = li + 1; continue
        if area(ap, l, L) <= 0:
            if same(ap, l) or area(ap, r, L) > 0: l, li = L, i
            else:
                out.append((ri - 1, -1)); ap, ai = r, ri; l = r = ap; li = ri; i = ri + 1; continue
        i += 1
    return [o for o in out if 0 <= o[0] < len(gates)]


class Visit:
    """one pad passed on one side: corners (k,2), corner radius r, wanted offset, first and last gate"""
    __slots__ = ('pad', 'side', 'off', 'lo', 'hi')
    def __init__(v, pad, side, off, lo): v.pad, v.side, v.off, v.lo, v.hi = pad, side, off, lo, lo


class String:
    """discs: arrays over all corners of all visits. W: list of disc indices touched, in order"""
    TOL = 2e-5

    def __init__(S, E0, E1, gates, pads, offs, slack=1e-4):
        """gates [(left pad, right pad)], pads: id -> (centre, corners, r), offs: [(left offset, right offset)]"""
        S.E0, S.E1 = tuple(E0), tuple(E1); S.vis = []; cur = {1: None, -1: None}; S.gv = []
        for i, (g, o) in enumerate(zip(gates, offs)):
            row = []
            for sd, p, f in ((1, g[0], o[0]), (-1, g[1], o[1])):
                v = cur[sd]
                if v is None or v.pad != p: v = cur[sd] = Visit(p, sd, f, i); S.vis.append(v)
                v.off = max(v.off, f); v.hi = i; row.append(v)
            S.gv.append(row)
        C0 = []; C1 = []; R = []; V = []
        S.first = {}
        for k, v in enumerate(S.vis):
            c, cs, r = pads[v.pad]; S.first[id(v)] = len(R)
            for q in cs: C0.append(c); C1.append(q); R.append(max(0.0, r + v.off - slack)); V.append(k)
        S.C0, S.C1, S.R = np.array(C0, float).reshape(-1, 2), np.array(C1, float).reshape(-1, 2), np.array(R, float)
        S.V = np.array(V, int); S.sd = np.array([S.vis[k].side for k in V], int)
        S.lo = np.array([S.vis[k].lo for k in V], int); S.hi = np.array([S.vis[k].hi for k in V], int)
        pc = [(pads[a][0], pads[b][0]) for a, b in gates]; S.gc = np.array(pc, float).reshape(-1, 2, 2)
        S.W = [S.first[id(S.gv[i][0 if s > 0 else 1])] for i, s in funnel(S.E0, S.E1, pc)]
        S.W = [w for i, w in enumerate(S.W) if i == 0 or S.W[i - 1] != w]; S.bad = []; S.s = 1.0
        for s in list(np.linspace(0.02, 0.9, 23)) + [0.95, 1.0]:
            S.relax(s)
            if S.bad: break

    def _seg(S, a, b, s):
        """common tangent from disc a to disc b (None = end point): start, end, unit vector"""
        def d(i, E): return (np.array(E), 0.0) if i is None else (S.c[i], S.sd[i] * S.r[i])
        (ca, ra), (cb, rb) = d(a, S.E0), d(b, S.E1); v = cb - ca; L = math.hypot(*v)
        if L < 1e-12: return ca, cb, np.array([1.0, 0.0])
        q = max(-1.0, min(1.0, (rb - ra) / L)); th = math.atan2(v[1], v[0]) - math.asin(q)
        u = np.array([math.cos(th), math.sin(th)]); n = np.array([-u[1], u[0]])
        return ca - ra * n, cb - rb * n, u

    def _turn(S, w, u, v):
        """angle wrapped around disc w, negative = the string bends the other way; a little more than half a turn is allowed"""
        t = math.atan2(u[0] * v[1] - u[1] * v[0], u @ v) * S.sd[w]; return t + 2 * math.pi if t < -2.2 else t

    def _span(S, a, b, u):
        """gates a segment crosses: the fan around a pad it leaves (enters) is split by the direction of the segment"""
        lo, hi = 0, len(S.gc) - 1
        if a is not None:
            i, j = S.lo[a], S.hi[a]; o = 1 if S.sd[a] > 0 else 0; x = np.where((S.gc[i:j + 1, o] - S.C0[a]) @ u < 0)[0]; lo = i + (int(x[-1]) if len(x) else 0)
        if b is not None:
            i, j = S.lo[b], S.hi[b]; o = 1 if S.sd[b] > 0 else 0; x = np.where((S.gc[i:j + 1, o] - S.C0[b]) @ u > 0)[0]; hi = i + int(x[0]) if len(x) else j
        return lo, hi

    def relax(S, s=1.0):
        S.s = s; S.c = S.C0 + s * (S.C1 - S.C0); S.r = s * S.R; seen = {}
        for it in range(80 + 4 * len(S.vis)):
            i = 1
            while i < len(S.W):
                if S.W[i] == S.W[i - 1]: del S.W[i]
                else: i += 1
            W = [None] + S.W + [None]; seg = [S._seg(W[i], W[i + 1], s) for i in range(len(W) - 1)]
            # release discs the string no longer bends around
            bad = None
            for i, w in enumerate(S.W):
                u, v = seg[i][2], seg[i + 1][2]; t = S._turn(w, u, v)
                if t < -1e-9 and (bad is None or t < bad[0]): bad = (t, i)
            if bad is not None:
                k = (tuple(S.W), 'r'); seen[k] = seen.get(k, 0) + 1
                if seen[k] < 3: S.W.pop(bad[1]); continue
            worst = None
            for i, (p, q, u) in enumerate(seg):
                L = (q - p) @ u; lo, hi = S._span(W[i], W[i + 1], u)
                m = (S.hi >= lo) & (S.lo <= hi)
                for w in (W[i], W[i + 1]):
                    if w is not None: m[w] = False
                if L <= 1e-9 or not m.any(): continue
                x = S.c - p; t = x @ u; d = (x[:, 1] * u[0] - x[:, 0] * u[1]) * S.sd; e = np.where(m & (t > -1e-4) & (t < L + 1e-4), S.r - d, -1)
                j = int(np.argmax(e))
                if e[j] > S.TOL and (worst is None or e[j] > worst[0]): worst = (e[j], i, j)
            if worst is None:                                                 # other corners of the same pad that stick out of an arc (wraps near or over half a turn)
                for i, w in enumerate(S.W):
                    t = S._turn(w, seg[i][2], seg[i + 1][2])
                    if t < .05: continue
                    o = np.where(S.V == S.V[w])[0]; v = S.c[o] - S.c[w]; d = np.hypot(v[:, 0], v[:, 1]); u = seg[i][2]; a0 = math.atan2(-u[0], u[1]) if S.sd[w] > 0 else math.atan2(u[0], -u[1])
                    a = ((np.arctan2(v[:, 1], v[:, 0]) - a0) * S.sd[w]) % (2 * math.pi); e = np.where((o != w) & (a > 1e-3) & (a < t - 1e-3), d + S.r[o] - S.r[w], -1); j = int(np.argmax(e))
                    if e[j] > S.TOL: worst = (i, int(o[j])); break
                if worst is None: break
                S.W[worst[0] + 1:worst[0] + 1] = [worst[1], S.W[worst[0]]]; continue
            S.W.insert(worst[1], worst[2])
        else: S.bad.append((s, 'no convergence'))
        W = [None] + S.W + [None]; S.seg = [S._seg(W[i], W[i + 1], s) for i in range(len(W) - 1)]; return S

    def length(S):
        return sum(float((q - p) @ u) for p, q, u in S.seg)

    def wraps(S):
        """[(disc, turn angle, tangent point in, tangent point out)]"""
        o = []
        for i, w in enumerate(S.W):
            u, v = S.seg[i][2], S.seg[i + 1][2]; o.append((w, max(0.0, S._turn(w, u, v)), S.seg[i][1], S.seg[i + 1][0]))
        return o

    def dense(S, step=0.1):
        """the exact curve with its arcs"""
        P = [S.E0]
        for w, a, p, q in S.wraps():
            c, r = S.c[w], S.r[w]; n = max(1, int(a / step)); P.append(tuple(p))
            a0 = math.atan2(*(p - c)[::-1]); sg = S.sd[w]
            if r > 1e-9:
                for k in range(1, n): P.append((c[0] + r * math.cos(a0 + sg * a * k / n), c[1] + r * math.sin(a0 + sg * a * k / n)))
            P.append(tuple(q))
        return P + [S.E1]
