"""Routing engines: exact path probe, octilinear A* on a rule-true raster, path tidy, bundles as exact parallel offsets.
Every obstacle distance comes from rules.Rules, so a result that passes here passes KiCad DRC."""
import math
import numpy as np, numba as nb, shapely
from shapely.geometry import LineString, Point, Polygon
from .geo import dist, unit, clean, rnd, join, offset, length, turn, isect, is_octi, dir8, chamfer90
from .model import track, via
DX = np.array([1, 1, 0, -1, -1, -1, 0, 1]); DY = np.array([0, 1, 1, 1, 0, -1, -1, -1])


class Probe:
    """exact legality of a track path or via of one net: path(pts) -> None if legal, else (item, gap, need, at)"""
    def __init__(s, B, R, net, L, w, skip=(), gaps=None):
        s.B, s.R, s.net, s.L, s.w, s.skip, s.gaps = B, R, net, L, w, set(skip), gaps or {}; s.me = track('?', '?', net, L, (0, 0), (1, 1), w); s.n = {}
        s.edge = R.get('edge_clearance', s.me, None, L)[0]; s.ko = [k for k in B.of('K') if L in k.layers and k.d['rules'].get('tracks') == 'not_allowed']

    def need(s, i):
        v = s.n.get(i.id)
        if v is None: v = s.n[i.id] = max(s.R.clr(s.me, i, s.L), s.gaps.get(i.net, 0) if i.k == 'T' else 0) if i.net != s.net or not i.net else -1
        return v

    def path(s, pts, slack=0.0):
        g = LineString(pts) if len(pts) > 1 else Point(pts[0]); its, cores, rad, tree = s.B.idx(s.L); h = s.w / 2; m = h + s.R.maxclr + max(s.gaps.values(), default=0)
        b = g.bounds; J = tree.query(shapely.box(b[0] - m, b[1] - m, b[2] + m, b[3] + m)) if len(pts) == 2 else np.unique(tree.query(shapely.box(*np.array([(min(p[0], q[0]) - m, min(p[1], q[1]) - m, max(p[0], q[0]) + m, max(p[1], q[1]) + m) for p, q in zip(pts, pts[1:])]).T))[1])
        if len(J):
            d = shapely.distance(cores[J], g) - rad[J] - h
            for j, x in zip(J, d):
                if x < m:
                    i = its[j]
                    if i.id in s.skip: continue
                    n = s.need(i)
                    if x < n + slack - 4e-4: p = shapely.shortest_line(g, cores[j]).coords[0]; return (i.id, round(float(x), 3), n, rnd(p))
        H, hg, hr, ht = s.B.holes()
        for j in ht.query(shapely.box(b[0] - m, b[1] - m, b[2] + m, b[3] + m)) if len(H) else []:
            i = H[j]
            if i.net == s.net and i.net or i.id in s.skip: continue
            x = hg[j].distance(g) - hr[j] - h; n = s.R.get('hole_clearance', i, s.me, s.L)[0]
            if x < n - 4e-4: return (i.id, round(x, 3), n, rnd(hg[j].centroid.coords[0]))
        if s.B.edge.distance(g) < h + s.edge - 4e-4 or not s.B.outline.contains(g): return ('edge', round(s.B.edge.distance(g) - h, 3), s.edge, rnd(pts[0]))
        for k in s.ko:
            if k.core.distance(g) < h - 1e-4: return (k.id, 0, 0, rnd(pts[0]))
        return None


def via_block(B, R, net, at, dia=0.6, drill=0.3, skip=(), inpad=False, gap=0.15):
    """None if a through via of `net` is legal at `at`, else (object, gap, need). Also keeps it out of same-net SMD pads and off other vias."""
    v = via('?', '?', net, B.cu, at, dia, drill); p = Point(at); r = dia / 2; m = r + R.maxclr
    for L in B.cu:
        its, cores, rad, tree = B.idx(L)
        for j in tree.query(p.buffer(m)):
            i = its[j]
            if i.id in skip: continue
            x = cores[j].distance(p) - rad[j] - r
            if i.net == net and net:
                if i.k == 'P' and not i.d['hole'] and not inpad and x < gap - 1e-4: return (i.id, round(x, 3), gap)
                continue
            n = R.clr(v, i, L)
            if x < n - 4e-4: return (i.id, round(x, 3), n)
            if i.k == 'T' or i.k == 'P':
                n = R.get('hole_clearance', v, i, L)[0]; x2 = x + r - drill / 2
                if x2 < n - 4e-4: return (i.id, round(x2, 3), n)
    H, hg, hr, ht = B.holes()
    for j in ht.query(p.buffer(r + 1.0)):
        i = H[j]
        if i.id in skip: continue
        x = hg[j].distance(p) - hr[j] - drill / 2; n = R.get('hole_to_hole', v, i, None)[0]
        if x < n - 4e-4: return (i.id, round(x, 3), n)
        if i.net != net:
            x = hg[j].distance(p) - hr[j] - r; n = R.get('hole_clearance', i, v, 'F.Cu')[0]
            if x < n - 4e-4: return (i.id, round(x, 3), n)
    e = R.get('edge_clearance', v, None, None)[0]
    if B.edge.distance(p) < r + e - 4e-4 or not B.outline.contains(p): return ('edge', round(B.edge.distance(p) - r, 3), e)
    for k in B.of('K'):
        if k.d['rules'].get('vias') == 'not_allowed' and k.core.distance(p) < r: return (k.id, 0, 0)
    return None


# ------------------------------------------------------------------ raster
@nb.njit(cache=True)
def _stamp(M, x0, y0, g, S, val):
    H, W = M.shape
    for k in range(S.shape[0]):
        ax, ay, bx, by, R = S[k]; i0 = max(0, int(math.ceil((min(ay, by) - R - y0) / g))); i1 = min(H - 1, int((max(ay, by) + R - y0) / g)); j0 = max(0, int(math.ceil((min(ax, bx) - R - x0) / g))); j1 = min(W - 1, int((max(ax, bx) + R - x0) / g))
        dx = bx - ax; dy = by - ay; l2 = dx * dx + dy * dy; R2 = (R - 1e-6) ** 2
        if R <= 0: continue
        for i in range(i0, i1 + 1):
            y = y0 + i * g
            for j in range(j0, j1 + 1):
                x = x0 + j * g; t = 0.0
                if l2 > 0: t = min(1.0, max(0.0, ((x - ax) * dx + (y - ay) * dy) / l2))
                ex = ax + t * dx - x; ey = ay + t * dy - y
                if ex * ex + ey * ey < R2 and M[i, j] < val: M[i, j] = val


@nb.njit(cache=True)
def _inside(M, x0, y0, g, P, val):
    H, W = M.shape; n = P.shape[0]
    for i in range(max(0, int((P[:, 1].min() - y0) / g)), min(H, int((P[:, 1].max() - y0) / g) + 2)):
        y = y0 + i * g + 1e-7
        for j in range(max(0, int((P[:, 0].min() - x0) / g)), min(W, int((P[:, 0].max() - x0) / g) + 2)):
            x = x0 + j * g; c = False; k = n - 1
            for q in range(n):
                if (P[q, 1] > y) != (P[k, 1] > y) and x < (P[k, 0] - P[q, 0]) * (y - P[q, 1]) / (P[k, 1] - P[q, 1]) + P[q, 0]: c = not c
                k = q
            if c and M[i, j] < val: M[i, j] = val


def segs(g, R):
    if g.geom_type == 'Point': return [(g.x, g.y, g.x, g.y, R)]
    if g.geom_type == 'LineString': c = np.asarray(g.coords); return [(*a, *b, R) for a, b in zip(c, c[1:])]
    out = []
    for p in getattr(g, 'geoms', [g]):
        for r in ([p.exterior] + list(p.interiors)) if p.geom_type == 'Polygon' else [p]: c = np.asarray(r.coords); out += [(*a, *b, R) for a, b in zip(c, c[1:])]
    return out


@nb.njit(cache=True)
def _astar(blk, mul, vok, nt, src, dst, dmask, turn, vcost, dend, maxpop):
    """blk/mul [L,H,W]; vok [H,W]; nt = no-turn cells (pad stubs); src rows (l,i,j); dst rows (l,i,j). State = cell x heading."""
    NL, H, W = blk.shape; G = np.full((NL, H, W, 8), np.float32(1e18)); P = np.full((NL, H, W, 8), np.int8(-1)); goal = np.zeros((NL, H, W), np.uint8)
    dx = np.array([1, 1, 0, -1, -1, -1, 0, 1]); dy = np.array([0, 1, 1, 1, 0, -1, -1, -1]); cap = 1 << 16; hf = np.empty(cap, np.float64); hs = np.empty(cap, np.int64); n = 0
    gi0 = dst[:, 1].min(); gi1 = dst[:, 1].max(); gj0 = dst[:, 2].min(); gj1 = dst[:, 2].max()
    for k in range(dst.shape[0]): goal[dst[k, 0], dst[k, 1], dst[k, 2]] = 1
    pend = 0; pops = 0
    for k in range(src.shape[0]):
        for d in range(8):
            if not (dmask >> d) & 1: continue
            l, i, j = src[k]; G[l, i, j, d] = 0; P[l, i, j, d] = 100
            f = 0.0; s = ((l * H + i) * W + j) * 8 + d
            if n + 1 >= cap: break
            c = n; n += 1
            while c > 0 and hf[(c - 1) >> 1] > f: hf[c] = hf[(c - 1) >> 1]; hs[c] = hs[(c - 1) >> 1]; c = (c - 1) >> 1
            hf[c] = f; hs[c] = s
    done = np.zeros((NL, H, W, 8), np.uint8)
    while n > 0:
        s = hs[0]; n -= 1; f = hf[n]; t = hs[n]; c = 0
        while True:
            q = 2 * c + 1
            if q >= n: break
            if q + 1 < n and hf[q + 1] < hf[q]: q += 1
            if hf[q] >= f: break
            hf[c] = hf[q]; hs[c] = hs[q]; c = q
        hf[c] = f; hs[c] = t
        d = int(s % 8); r = s // 8; j = int(r % W); r //= W; i = int(r % H); l = int(r // H)
        if done[l, i, j, d]: continue
        done[l, i, j, d] = 1; pops += 1; g0 = G[l, i, j, d]
        if goal[l, i, j] and (dend >> d) & 1: return s, G, P, pops
        if pops > maxpop: break
        for e in range(-2, 3):
            if e in (-2, 2): continue                                          # 90 degree corners are never laid (R1)
            if e != 0 and nt[l, i, j]: continue
            nd = (d + e) % 8; a = i + dy[nd]; b = j + dx[nd]
            if a < 0 or b < 0 or a >= H or b >= W or blk[l, a, b]: continue
            ng = g0 + (1.41421356 if nd & 1 else 1.0) * 0.5 * (mul[l, a, b] + mul[l, i, j]) + (turn if e else 0.0)
            if ng < G[l, a, b, nd] - 1e-4:
                G[l, a, b, nd] = ng; P[l, a, b, nd] = d
                u = abs(a - min(max(a, gi0), gi1)); v = abs(b - min(max(b, gj0), gj1)); h = max(u, v) + 0.41421356 * min(u, v); f = ng + h * 0.999
                if n + 2 >= cap:
                    cap *= 2; h2 = np.empty(cap, np.float64); h2[:n] = hf[:n]; hf = h2; s2 = np.empty(cap, np.int64); s2[:n] = hs[:n]; hs = s2
                c = n; n += 1; t = ((l * H + a) * W + b) * 8 + nd
                while c > 0 and hf[(c - 1) >> 1] > f: hf[c] = hf[(c - 1) >> 1]; hs[c] = hs[(c - 1) >> 1]; c = (c - 1) >> 1
                hf[c] = f; hs[c] = t
        if vcost > 0 and vok[i, j]:
            for l2 in range(NL):
                if l2 == l or blk[l2, i, j]: continue
                ng = g0 + vcost
                for nd in range(8):
                    if ng < G[l2, i, j, nd] - 1e-4:
                        G[l2, i, j, nd] = ng; P[l2, i, j, nd] = 16 + l * 8 + d
                        u = abs(i - min(max(i, gi0), gi1)); v = abs(j - min(max(j, gj0), gj1)); f = ng + (max(u, v) + 0.41421356 * min(u, v)) * 0.999
                        if n + 2 >= cap:
                            cap *= 2; h2 = np.empty(cap, np.float64); h2[:n] = hf[:n]; hf = h2; s2 = np.empty(cap, np.int64); s2[:n] = hs[:n]; hs = s2
                        c = n; n += 1; t = ((l2 * H + i) * W + j) * 8 + nd
                        while c > 0 and hf[(c - 1) >> 1] > f: hf[c] = hf[(c - 1) >> 1]; hs[c] = hs[(c - 1) >> 1]; c = (c - 1) >> 1
                        hf[c] = f; hs[c] = t
    return -1, G, P, pops


class Raster:
    def __init__(s, B, R, box, layers, g, org):
        s.B, s.R, s.g, s.layers = B, R, g, layers; s.x0 = org[0] - math.ceil((org[0] - box[0]) / g) * g; s.y0 = org[1] - math.ceil((org[1] - box[1]) / g) * g
        s.W = int((box[2] - s.x0) / g) + 1; s.H = int((box[3] - s.y0) / g) + 1; s.box = shapely.box(s.x0 - 3, s.y0 - 3, box[2] + 3, box[3] + 3)
        s.blk = np.zeros((len(layers), s.H, s.W), np.uint8); s.mul = np.ones((len(layers), s.H, s.W), np.float32)

    def cell(s, p): return int(round((p[1] - s.y0) / s.g)), int(round((p[0] - s.x0) / s.g))
    def pt(s, i, j): return (s.x0 + j * s.g, s.y0 + i * s.g)

    def _put(s, M, geo, R, val):
        S = np.array(segs(geo, R), float)
        if len(S): _stamp(M, s.x0, s.y0, s.g, S, val)
        if geo.geom_type in ('Polygon', 'MultiPolygon'):
            for p in getattr(geo, 'geoms', [geo]): _inside(M, s.x0, s.y0, s.g, np.asarray(p.exterior.coords), val)

    def obstacles(s, net, w, own=(), extra=0.0, comfort=0.1, gaps=None, ccost=1.6, zcost=2.0, skip=(), shrink=0.0):
        """block track centres of `net`. own = other nets that do not count, extra = extra half width (bundles), shrink = let paths come this much too close (repair() then moves them off the grid)"""
        extra = extra - shrink
        own = set(own) | ({net} if net else set()); gaps = gaps or {}
        for k, L in enumerate(s.layers):
            pr = Probe(s.B, s.R, net, L, w, gaps=gaps); its, cores, rad, tree = s.B.idx(L); near = np.zeros((s.H, s.W), np.uint8)
            for j in tree.query(s.box):
                i = its[j]
                if i.net in own or i.id in skip: continue
                r = rad[j] + pr.need(i) + w / 2 + extra; s._put(s.blk[k], cores[j], r, 1)
                if comfort: s._put(near, cores[j], r + comfort, 1)
            H, hg, hr, ht = s.B.holes()
            for j in ht.query(s.box):
                if H[j].net in own and H[j].net: continue
                s._put(s.blk[k], hg[j], hr[j] + s.R.get('hole_clearance', H[j], pr.me, L)[0] + w / 2 + extra, 1)
            s._put(s.blk[k], s.B.edge.intersection(s.box) if s.B.edge.intersects(s.box) else Point(-1e6, 0), pr.edge + w / 2 + extra, 1)
            for q in pr.ko: s._put(s.blk[k], q.core, w / 2 + extra, 1)
            s.mul[k][near > 0] = ccost
            if zcost > 1:                                                      # do not slice other nets' shape zones for free
                Z = np.zeros((s.H, s.W), np.uint8)
                from .fill import outline
                for z in s.B.of('Z'):
                    if L in z.layers and z.net not in own and z.net != 'GND' and z.d['prio'] > 8 and not z.d['teardrop'] and outline(z).intersects(s.box): s._put(Z, outline(z), 0, 1)
                s.mul[k][Z > 0] *= zcost
        return s

    def vias(s, net, dia, drill, own=()):
        own = set(own) | {net}; M = np.zeros((s.H, s.W), np.uint8); v = via('?', '?', net, s.B.cu, (0, 0), dia, drill); r = dia / 2
        for L in s.B.cu:
            its, cores, rad, tree = s.B.idx(L)
            for j in tree.query(s.box):
                i = its[j]
                if i.net == net:
                    if i.k == 'P' and not i.d['hole']: s._put(M, cores[j], rad[j] + r + 0.15, 1)
                    continue
                n = s.R.clr(v, i, L) + r
                if i.k in 'TP': n = max(n, s.R.get('hole_clearance', v, i, L)[0] + drill / 2)
                s._put(M, cores[j], rad[j] + n, 1)
        H, hg, hr, ht = s.B.holes()
        for j in ht.query(s.box): s._put(M, hg[j], hr[j] + max(s.R.get('hole_to_hole', v, H[j], None)[0] + drill / 2, (s.R.get('hole_clearance', H[j], v, 'F.Cu')[0] + r) if H[j].net != net else 0), 1)
        if s.B.edge.intersects(s.box): s._put(M, s.B.edge.intersection(s.box), s.R.get('edge_clearance', v, None, None)[0] + r, 1)
        for k in s.B.of('K'):
            if k.d['rules'].get('vias') == 'not_allowed': s._put(M, k.core, r, 1)
        s.vok = (M == 0).astype(np.uint8); return s

    def search(s, src, dst, d0=None, d1=None, turn=6.0, vcost=0.0, stubs=(), maxpop=40_000_000):
        """src/dst = [(layer index, (x, y))]; d0/d1 = allowed unit headings at start / end. -> [(layer index, pts)] or None"""
        bits = lambda ds: sum(1 << (round(math.degrees(math.atan2(d[1], d[0])) / 45) % 8) for d in ds) if ds else 255
        nt = np.zeros_like(s.blk)
        for l, a, b in stubs:                                                  # straight stub: no bend while over the pad (R3)
            S = np.array([(*a, *b, s.g * 1.1)], float); _stamp(nt[l], s.x0, s.y0, s.g, S, 1)
        sc = np.array([(l, *s.cell(p)) for l, p in src]); dc = np.array([(l, *s.cell(p)) for l, p in dst])
        for l, i, j in list(sc) + list(dc):
            if not (0 <= i < s.H and 0 <= j < s.W): return None
            s.blk[l, i, j] = 0
        st, G, P, pops = _astar(s.blk, s.mul, s.vok if vcost > 0 else np.zeros((s.H, s.W), np.uint8), nt, sc, dc, bits(d0), float(turn), float(vcost), bits(d1), maxpop)
        s.pops = pops
        if st < 0: return None
        cells = []; d = int(st % 8); r = st // 8; j = int(r % s.W); r //= s.W; i = int(r % s.H); l = int(r // s.H)
        while True:
            cells.append((l, i, j)); p = int(P[l, i, j, d])
            if p == 100: break
            if p >= 16: l, d = (p - 16) // 8, (p - 16) % 8; continue
            i -= int(DY[d]); j -= int(DX[d]); d = p
        cells.reverse(); legs = []
        for l, i, j in cells:
            if not legs or legs[-1][0] != l: legs.append((l, []))
            legs[-1][1].append(s.pt(i, j))
        legs = [(l, clean(p)) for l, p in legs]
        near = lambda ends, l, p: min((q for m, q in ends if m == l), key=lambda q: dist(q, p), default=p)
        l, p = legs[0]; legs[0] = (l, snap(p[::-1], near(src, l, p[0]))[::-1]); l, p = legs[-1]; legs[-1] = (l, snap(p, near(dst, l, p[-1])))
        return legs


def snap(pts, e):
    """move the free end of an octilinear path exactly onto e by stretching its last two different headings"""
    if dist(pts[-1], e) < 1e-6: return pts
    if len(pts) == 1: return [e]
    if len(pts) == 2: return join(pts[0], e)
    a, b, c = pts[-3], pts[-2], pts[-1]; q = isect(a, unit(a, b), e, unit(b, c))
    if q is None or (q[0] - a[0]) * (b[0] - a[0]) + (q[1] - a[1]) * (b[1] - a[1]) < 0 or (e[0] - q[0]) * (c[0] - b[0]) + (e[1] - q[1]) * (c[1] - b[1]) < 0: return pts[:-2] + join(pts[-3], e)[1:]
    return pts[:-2] + [q, tuple(e)]


def repair(pr, pts, reach=.06, step=.005):
    """slide single segments sideways until an almost legal path is exactly legal (gaps between grid lines). Keeps headings. -> pts or None"""
    P = clean(pts); n = len(P)
    if pr.path(P) is None: return P
    if n < 3: return None
    H = [unit(P[k], P[k + 1]) for k in range(n - 1)]; O = [0.0] * (n - 1); shifts = [0.0] + [x * sg for x in np.arange(step, reach + 1e-9, step) for sg in (1, -1)]
    def build(O):
        q = [P[0]]
        for k in range(1, n - 1):
            a = (P[k][0] - H[k - 1][1] * O[k - 1], P[k][1] + H[k - 1][0] * O[k - 1]); b = (P[k][0] - H[k][1] * O[k], P[k][1] + H[k][0] * O[k]); x = isect(a, H[k - 1], b, H[k])
            if x is None: return None
            q.append(x)
        return q + [P[-1]]
    def lack(a, b):
        r = pr.path([a, b]); return 0 if r is None else max(.002, r[2] - r[1])
    bad = lambda Q: sum(lack(a, b) for a, b in zip(Q, Q[1:]))
    cur = bad(P)
    for it in range(5):
        for k in (range(1, n - 2) if it % 2 == 0 else range(n - 3, 0, -1)):
            Q = build(O)
            if all(pr.path([Q[i], Q[i + 1]]) is None for i in (k - 1, k, k + 1)): continue
            best = None
            for d in shifts:
                T = list(O); T[k] = d; Q = build(T)
                if Q is None: continue
                b = sum(lack(Q[i], Q[i + 1]) for i in (k - 1, k, k + 1))
                if best is None or b < best[0] - 1e-6: best = (b, d)
                if b == 0: break
            if best: O[k] = best[1]
        Q = build(O); c = bad(Q) if Q else 99
        if c == 0:
            Q = [rnd(x) for x in Q]
            return Q if pr.path(Q) is None else None
        if c >= cur and it: break
        cur = c
    return None


def tidy(pr, pts, slack=0.0, stub=0.3, keep=0):
    """fewer vertices at the same or shorter length: every sub-path is offered one-bend and two-bend replacements (R18, R20)"""
    P = clean(pts); best = True
    while best:
        best = None; n = len(P)
        for i in range(keep, n - 2):
            for j in range(n - 1 - keep, i + 1, -1):
                L0 = length(P[i:j + 1]); alts = [join(P[i], P[j], True), join(P[i], P[j], False)]; a, b = P[i], P[j]; dx, dy = b[0] - a[0], b[1] - a[1]; m = min(abs(dx), abs(dy))
                if j - i > 3 and m > 0.2 and abs(abs(dx) - abs(dy)) > 0.4:           # straight, diagonal, straight
                    ex = (math.copysign(1, dx), 0) if abs(dx) > abs(dy) else (0, math.copysign(1, dy)); rest = abs(abs(dx) - abs(dy))
                    for f in (.5, .25, .75):
                        p = (a[0] + ex[0] * rest * f, a[1] + ex[1] * rest * f); alts.append([a, p, (p[0] + math.copysign(m, dx), p[1] + math.copysign(m, dy)), b])
                for A in alts:
                    Q = clean(P[:i] + A + P[j + 1:])
                    if len(Q) >= n or length(A) > L0 + 1e-6: continue
                    if any(turn(Q[k - 1], Q[k], Q[k + 1]) > 46 for k in range(1, len(Q) - 1)): continue
                    if stub and len(Q) > 2 and (dist(Q[0], Q[1]) < min(stub, dist(P[0], P[1])) - 1e-6 or dist(Q[-1], Q[-2]) < min(stub, dist(P[-1], P[-2])) - 1e-6): continue
                    if pr.path(A, slack) is None and (best is None or (len(Q), length(Q)) < best[0]): best = ((len(Q), length(Q)), Q)
            if best: break
        if best: P = best[1]
    k = 0
    while k < len(P) - 5:                                                     # a staircase along an odd-angle edge becomes one straight odd-angle track
        j = k
        while j < len(P) - 1 and dist(P[j], P[j + 1]) < .8: j += 1
        done = False
        if j - k >= 5:
            for i0 in range(k, k + 3):
                for j0 in range(j, j - 3, -1):
                    if j0 - i0 >= 4 and not done:
                        for s0 in (0, .5):
                            a = P[i0]; b = P[j0]; o = [a, b] if not s0 else [((P[i][0] + P[i + 1][0]) / 2, (P[i][1] + P[i + 1][1]) / 2) for i in (i0, j0 - 1)]; Q = P[:i0 + (s0 > 0)] + o + P[j0 + (s0 == 0):]
                            if pr.path(Q, slack) is None or pr.path(Q) is None and slack: P = Q; done = True; break
        k = k + 2 if done else max(j, k + 1)
    return [rnd(p) for p in P]


# ------------------------------------------------------------------ bundles
def attach(p, d0s, lane, pr, stub=0.4, reach=5.0):
    """connect pin p to an offset lane that passes near it: straight stub along a heading in d0s, then 45 degrees onto the lane, travelling with it.
    -> full path (pin first) or None. Fewest bends, then shortest: neighbours nest."""
    best = None; q = Point(p); near = [k for k in range(len(lane) - 1) if q.distance(LineString(lane[k:k + 2])) < reach][:8]; r = math.sqrt(.5)
    for k in near:
        a, b = lane[k], lane[k + 1]; u = unit(a, b); Ls = dist(a, b)
        for d0 in d0s:
            c = []; x = isect(p, d0, a, u)
            if x is not None: c.append([p, x])
            elif abs((a[0] - p[0]) * u[1] - (a[1] - p[1]) * u[0]) < 1e-6 and u[0] * d0[0] + u[1] * d0[1] > .99 and (b[0] - p[0]) * u[0] + (b[1] - p[1]) * u[1] > 0: c.append([p, b])
            for sgn in (1, -1):
                e = (r * (d0[0] - sgn * d0[1]), r * (sgn * d0[0] + d0[1]))
                for m_ in np.arange(stub, reach, .1):
                    m = (p[0] + d0[0] * m_, p[1] + d0[1] * m_); x = isect(m, e, a, u)
                    if x is None: break
                    if (x[0] - m[0]) * e[0] + (x[1] - m[1]) * e[1] < 1e-6: continue
                    c.append([p, m, x])
            for A in c:
                x = A[-1]; t = (x[0] - a[0]) * u[0] + (x[1] - a[1]) * u[1]
                if t < -1e-6 or t > Ls + 1e-6 or (A[1][0] - p[0]) * d0[0] + (A[1][1] - p[1]) * d0[1] < stub - 1e-6: continue
                Q = clean(A + lane[k + 1:])
                if any(turn(Q[i - 1], Q[i], Q[i + 1]) > 46 for i in range(1, min(len(Q) - 1, len(A) + 1))): continue
                s = (len(Q), length(Q))
                if best is not None and s >= best[0]: continue
                if pr.path(clean(A + [b]) if dist(x, b) > 1e-6 else A) is None: best = (s, Q)
    return best[1] if best else None


def comb(B, R, N, A, Z, L, w, gap, ha, hz, stubs, less=0.0):
    """row of pins to a facing row of pins: every net is straight, one 45 degree piece, straight; the diagonals slide until they nest.
    -> ({i: pts}, None) or (None, reason)"""
    n = len(N); com = lambda H: set.intersection(*[{tuple(round(c, 6) + 0.0 for c in dir8(h)) for h in x} for x in H]); best = None; why = 'rows do not face each other'
    for u in com(ha):
        if not any(abs(u[0] + v[0]) + abs(u[1] + v[1]) < 1e-6 for v in com(hz)): continue
        D = [(q[0] - p[0]) * u[0] + (q[1] - p[1]) * u[1] for p, q in zip(A, Z)]; S = [(q[0] - p[0]) * -u[1] + (q[1] - p[1]) * u[0] for p, q in zip(A, Z)]; la = lateral(A, u); lz = lateral(Z, u)
        o = sorted(range(n), key=lambda i: la[i])
        if o != sorted(range(n), key=lambda i: lz[i]): why = 'pin order differs between the rows'; continue
        lo = [(max(abs((e[0] - A[i][0]) * u[0] + (e[1] - A[i][1]) * u[1]) for e in stubs[i][0]) - less if stubs[i][0] else .3) for i in range(n)]; hi = [D[i] - abs(S[i]) - (max(abs((e[0] - Z[i][0]) * u[0] + (e[1] - Z[i][1]) * u[1]) for e in stubs[i][1]) - less if stubs[i][1] else .3) for i in range(n)]
        if max(D) <= 0: continue
        bad = [i for i in range(n) if hi[i] < lo[i] and abs(S[i]) > 1e-3 or D[i] <= 0]
        if bad: why = 'no room for the 45 of %s between the rows' % N[bad[0]]; continue
        F = [LineString([a, z]) for a, z in zip(A, Z)]
        for f in (.5, .15, .85):
            for seq in (o, o[::-1]):
                got = {}; ts = []
                for i in seq:
                    pr = Probe(B, R, N[i], L, w, gaps={x: gap for x in N}); c = []
                    tg = lo[i] + (hi[i] - lo[i]) * f; g = [LineString(q) for q in got.values()]
                    for t in ([lo[i]] if abs(S[i]) < 1e-3 else sorted({round(x, 3) for x in np.arange(lo[i], hi[i] + 1e-6, .02)} | {round(tg, 3)}, key=lambda x: abs(x - tg))):
                        k = D[i] - abs(S[i]) - t; q = [rnd(x) for x in clean([A[i], (A[i][0] + u[0] * t, A[i][1] + u[1] * t), (Z[i][0] - u[0] * k, Z[i][1] - u[1] * k), Z[i]])] if abs(S[i]) >= 1e-3 else [A[i], Z[i]]; l = LineString(q)
                        if any(l.distance(x) < w + gap - 4e-4 for x in g): continue
                        if pr.path(q) is None: c = q; break
                    if not c: why = 'lane %s does not fit between its neighbours' % N[i]; break
                    got[i] = c; ts.append(t)
                else:
                    s_ = max(ts) - min(ts)
                    if best is None or s_ < best[0] - .05: best = (s_, got)
    return (best[1], None) if best else (None, why)


def nest(B, R, N, A, Z, L, w, gap, box, g, ha, hz, stubs, org, through=(), turn=6.0, pull=1.6, shrink=0.0):
    """lanes laid one after the other, each hugging the one before (lane order = order of N). through = guide points for the first lane, or {net: guide points}.
    -> (list of paths, None) or (None, reason with the lane that walls it in)"""
    P = w + gap; T = Raster(B, R, box, [L], g, org).obstacles(N[0], w, own=N, comfort=.03, shrink=shrink); base = T.blk[0].copy(); mul = T.mul[0].copy(); out = []; zero = np.zeros_like(base); hard = zero.copy()
    F = {x: [i for i in B.bynet(x) if i.k in 'PVT' and L in i.layers] for x in N}
    for i in range(len(N)):
        M = zero.copy(); pr = Probe(B, R, N[i], L, w); C = zero.copy()
        for x in N:
            if x != N[i]:
                for q in F[x]: T._put(M, q.shape(L)[0], q.shape(L)[1] + pr.need(q) + w / 2 - shrink, 1)
        th = through.get(N[i], ()) if isinstance(through, dict) else through if i == 0 else ()
        if out and not th: T._put(C, LineString(out[-1]), P + 1.6 * g, 1)
        elif th:
            q = [A[i]] + list(th) + [Z[i]]; T._put(C, LineString(q), .5, 1); T._put(C, LineString(q), 1.5 * g, 2)
        def find(h):
            T.blk[0] = base | M | h; T.mul[0] = mul
            if C.any(): T.mul[0][C == 0] *= 3.0 if th else pull; T.mul[0][C == 1] *= 1.5 if th else 1
            r = T.search([(0, A[i])], [(0, Z[i])], ha[i], [(-h_[0], -h_[1]) for h_ in hz[i]] if hz[i] else None, turn=turn, stubs=[(0, *s) for s in stubs[i] if s]) or T.search([(0, A[i])], [(0, Z[i])], turn=turn)
            return r[0][1] if r else None
        p = find(hard)
        if p is None:
            q = find(zero)
            if q is None: return None, 'no path for %s on %s even alone' % (N[i], L)
            why = []
            for k, o in enumerate(out):
                X = LineString(q).intersection(LineString(o).buffer(P - g)); X = [x for x in getattr(X, 'geoms', [X]) if not x.is_empty]
                if X: c = X[0].interpolate(0) if X[0].geom_type == 'LineString' else X[0]; why.append('%s near %.1f,%.1f' % (N[k], c.x, c.y))
            return None, '%s is walled in by %s' % (N[i], ', '.join(why))
        out.append(p); T._put(hard, LineString(p), P - .3 * g, 1)
    return out, None


def lateral(pts, d):
    n = (d[1], -d[0]); return [p[0] * n[0] + p[1] * n[1] for p in pts]
