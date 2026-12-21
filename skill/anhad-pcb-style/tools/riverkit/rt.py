"""Sequential wall-hugging octilinear bundle router (grid A*, numba).  Input: board dump JSON from dump.py.
Each bundle is routed outermost-first; every net hugs the wall (board edge or the nets already routed in
the bundle), which yields nested, pitch-preserving bundles with concentric 45-degree bends.
"""
import json, math, heapq, sys
import numpy as np, numba as nb
from scipy import ndimage
from shapely.geometry import LineString, Polygon, Point, box
from shapely.ops import polygonize, unary_union

G = 0.05  # grid mm

@nb.njit(cache=True)
def stamp_seg(mask, x0, y0, g, ax, ay, bx, by, r, val):
    """set mask[j,i]=val for grid points within distance < r of segment a-b"""
    NY, NX = mask.shape
    i0 = max(0, int(math.floor((min(ax, bx) - r - x0) / g))); i1 = min(NX - 1, int(math.ceil((max(ax, bx) + r - x0) / g)))
    j0 = max(0, int(math.floor((min(ay, by) - r - y0) / g))); j1 = min(NY - 1, int(math.ceil((max(ay, by) + r - y0) / g)))
    dx = bx - ax; dy = by - ay; L2 = dx * dx + dy * dy; r2 = (r - 1e-7) * (r - 1e-7)
    for j in range(j0, j1 + 1):
        py = y0 + j * g
        for i in range(i0, i1 + 1):
            px = x0 + i * g
            if L2 == 0.0: t = 0.0
            else:
                t = ((px - ax) * dx + (py - ay) * dy) / L2
                if t < 0.0: t = 0.0
                elif t > 1.0: t = 1.0
            ex = px - (ax + t * dx); ey = py - (ay + t * dy)
            if ex * ex + ey * ey < r2: mask[j, i] = val

@nb.njit(cache=True)
def add_seg(cnt, x0, y0, g, ax, ay, bx, by, r, inc):
    NY, NX = cnt.shape
    i0 = max(0, int(math.floor((min(ax, bx) - r - x0) / g))); i1 = min(NX - 1, int(math.ceil((max(ax, bx) + r - x0) / g)))
    j0 = max(0, int(math.floor((min(ay, by) - r - y0) / g))); j1 = min(NY - 1, int(math.ceil((max(ay, by) + r - y0) / g)))
    dx = bx - ax; dy = by - ay; L2 = dx * dx + dy * dy; r2 = (r - 1e-7) * (r - 1e-7)
    for j in range(j0, j1 + 1):
        py = y0 + j * g
        for i in range(i0, i1 + 1):
            px = x0 + i * g
            if L2 == 0.0: t = 0.0
            else:
                t = ((px - ax) * dx + (py - ay) * dy) / L2
                if t < 0.0: t = 0.0
                elif t > 1.0: t = 1.0
            ex = px - (ax + t * dx); ey = py - (ay + t * dy)
            if ex * ex + ey * ey < r2: cnt[j, i] += inc

DXY = np.array([[1, 0], [1, 1], [0, 1], [-1, 1], [-1, 0], [-1, -1], [0, -1], [1, -1]], np.int64)

@nb.njit(cache=True)
def astar(blk, cost, src, goalmask, goals, turn, maxexp, sdirmask, hw):
    NY, NX = blk.shape
    Gs = np.full(NY * NX * 8, 1e30, np.float64)
    P = np.full(NY * NX * 8, -1, np.int32)
    heap = [(0.0, 0.0, np.int64(0))]; heap.pop()
    def h(i, j):
        best = 1e18
        for k in range(goals.shape[0]):
            dx = abs(goals[k, 0] - i); dy = abs(goals[k, 1] - j)
            v = max(dx, dy) + 0.41421356 * min(dx, dy)
            if v < best: best = v
        return best * hw
    for s in range(src.shape[0]):
        i = src[s, 0]; j = src[s, 1]
        for d in range(8):
            if not sdirmask[d]: continue
            idx = (j * NX + i) * 8 + d
            Gs[idx] = 0.0
            heapq.heappush(heap, (h(i, j), 0.0, np.int64(idx)))
    n = 0
    while len(heap) > 0:
        f, g, idx = heapq.heappop(heap)
        if g > Gs[idx] + 1e-4: continue
        d = idx % 8; cell = idx // 8; i = cell % NX; j = cell // NX
        if goalmask[j, i]:
            L = 0; t = idx
            while t >= 0: L += 1; t = P[t]
            out = np.empty((L, 3), np.int64); t = idx; k = L - 1
            while t >= 0:
                c2 = t // 8; out[k, 0] = c2 % NX; out[k, 1] = c2 // NX; out[k, 2] = t % 8; k -= 1; t = P[t]
            return out, g, n
        n += 1
        if n > maxexp: break
        for dd in (0, 1, -1):
            nd = (d + dd) % 8
            ni = i + DXY[nd, 0]; nj = j + DXY[nd, 1]
            if ni < 0 or nj < 0 or ni >= NX or nj >= NY: continue
            if blk[nj, ni]: continue
            if nd % 2 == 1 and (blk[j, ni] or blk[nj, i]): continue
            step = (1.4142135623730951 if nd % 2 == 1 else 1.0) * cost[nj, ni]
            if dd != 0: step += turn
            ng = g + step; nidx = (nj * NX + ni) * 8 + nd
            if ng < Gs[nidx] - 1e-4:
                Gs[nidx] = ng; P[nidx] = idx
                heapq.heappush(heap, (ng + h(ni, nj), ng, np.int64(nidx)))
    return np.empty((0, 3), np.int64), 0.0, n


class Router:
    def __init__(self, dump, w=0.25, clr=0.15, edge=0.4, terminals=()):
        d = self.d = json.load(open(dump)) if isinstance(dump, str) else dump
        self.w, self.clr, self.edge = w, clr, edge
        xs = [e[0] for e in d['edges']] + [e[2] for e in d['edges']]; ys = [e[1] for e in d['edges']] + [e[3] for e in d['edges']]
        self.x0, self.y0 = math.floor(min(xs)) - 1.0, math.floor(min(ys)) - 1.0
        self.NX = int(round((math.ceil(max(xs)) + 1.0 - self.x0) / G)) + 1; self.NY = int(round((math.ceil(max(ys)) + 1.0 - self.y0) / G)) + 1
        # board polygon from edge segments
        lines = [LineString([(round(e[0], 4), round(e[1], 4)), (round(e[2], 4), round(e[3], 4))]) for e in d['edges'] if (e[0], e[1]) != (e[2], e[3])]
        polys = list(polygonize(unary_union(lines)))
        polys.sort(key=lambda p: -p.area)
        outer = Polygon(polys[0].exterior)
        self.outer = outer
        holes = [p for p in polys[1:] if outer.contains(p.representative_point())]
        # faces inside outer: the board itself is the face(s) not being cutouts. polygonize returns faces; the board face has holes.
        self.board = polys[0]
        self.terminals = {(round(x, 3), round(y, 3)) for x, y in terminals}
        self.base = {}; self.tcnt = {}; self.routed = {}; self.rcnt = {}; self.hug = {}   # per layer
        self.term_r = {}      # terminal via -> pad radius
        self.new_paths = []   # dicts layer, net, w, pts
        self.extra_obs = []   # (layer or '*', ax, ay, bx, by, r_copper)

    def ij(self, p): return int(round((p[0] - self.x0) / G)), int(round((p[1] - self.y0) / G))
    def xy(self, i, j): return (round(self.x0 + i * G, 4), round(self.y0 + j * G, 4))

    def _poly_mask(self, poly, inflate=0.0):
        """grid points inside shapely polygon (optionally buffered)"""
        import cairocffi as cairo
        s = cairo.ImageSurface(cairo.FORMAT_A8, self.NX, self.NY); c = cairo.Context(s)
        c.set_antialias(cairo.ANTIALIAS_NONE)
        c.scale(1 / G, 1 / G); c.translate(-self.x0 + G / 2, -self.y0 + G / 2)
        geoms = [poly] if poly.geom_type == 'Polygon' else list(poly.geoms)
        for gm in geoms:
            c.move_to(*gm.exterior.coords[0])
            for q in gm.exterior.coords[1:]: c.line_to(*q)
            c.close_path()
            for h in gm.interiors:
                c.move_to(*h.coords[0])
                for q in h.coords[1:]: c.line_to(*q)
                c.close_path()
        c.set_fill_rule(cairo.FILL_RULE_EVEN_ODD); c.fill(); s.flush()
        return (np.frombuffer(s.get_data(), np.uint8).reshape(self.NY, s.get_stride())[:, :self.NX] > 0).copy()

    def build_layer(self, layer):
        if layer in self.base: return
        d = self.d; infl = self.clr + self.w / 2
        base = ~self._poly_mask(self.board)
        self.nonboard = base.copy()
        outside = ~self._poly_mask(self.outer)
        er = self.edge + self.w / 2
        for e in d['edges']:
            stamp_seg(base, self.x0, self.y0, G, e[0], e[1], e[2], e[3], er, True)
        # exterior wall seed: outside outer ring, grown by edge clearance
        wall = outside.copy()
        for ring in [self.outer.exterior]:
            cs = list(ring.coords)
            for a, b in zip(cs, cs[1:]): stamp_seg(wall, self.x0, self.y0, G, a[0], a[1], b[0], b[1], er, True)
        tc = np.zeros((self.NY, self.NX), np.int16)
        for v in d['vias']:
            key = (round(v['x'], 3), round(v['y'], 3))
            if key in self.terminals:
                self.term_r[key] = v['d'] / 2
                add_seg(tc, self.x0, self.y0, G, v['x'], v['y'], v['x'], v['y'], v['d'] / 2 + infl, 1)
            else: stamp_seg(base, self.x0, self.y0, G, v['x'], v['y'], v['x'], v['y'], v['d'] / 2 + infl, True)
        for t in d['tracks']:
            if t['layer'] == layer: stamp_seg(base, self.x0, self.y0, G, t['x1'], t['y1'], t['x2'], t['y2'], t['w'] / 2 + infl, True)
        for p in d['pads']:
            polys = p['poly'].get(layer) or ([] if not p['pth'] else (list(p['poly'].values())[0] if p['poly'] else []))
            if p['pth'] and not polys:
                r = max(p['size']) / 2 if not p['npth'] else max(p['drill']) / 2
                stamp_seg(base, self.x0, self.y0, G, p['x'], p['y'], p['x'], p['y'], r + max(infl, 0.25 + self.w / 2), True); continue
            if not polys: continue
            pts = polys[0]
            extra = max(infl, (0.25 + self.w / 2) if p['npth'] else 0)
            base |= self._poly_mask(Polygon(pts))
            for a, b in zip(pts, pts[1:] + pts[:1]): stamp_seg(base, self.x0, self.y0, G, a[0], a[1], b[0], b[1], extra, True)
        for (lay, ax, ay, bx, by, r) in self.extra_obs:
            if lay in ('*', layer): stamp_seg(base, self.x0, self.y0, G, ax, ay, bx, by, r + infl, True)
        self.base[layer] = base; self.tcnt[layer] = tc; self.wall0 = wall
        self.routed[layer] = np.zeros((self.NY, self.NX), np.bool_)
        self.rcnt[layer] = np.zeros((self.NY, self.NX), np.int16)
        self.hug[layer] = np.zeros((self.NY, self.NX), np.bool_)

    def blocked(self, layer, own_pts):
        self.build_layer(layer)
        tc = self.tcnt[layer].copy(); infl = self.clr + self.w / 2
        for p in own_pts:
            key = (round(p[0], 3), round(p[1], 3))
            if key in self.terminals:
                add_seg(tc, self.x0, self.y0, G, p[0], p[1], p[0], p[1], self.term_r.get(key, 0.3) + infl, -1)
        return self.base[layer] | (tc > 0) | self.routed[layer]

    def commit(self, layer, net, pts, w=None, hug=True):
        w = w or self.w
        self.build_layer(layer)
        r = w / 2 + self.clr + self.w / 2
        tmp = np.zeros((self.NY, self.NX), np.bool_)
        for a, b in zip(pts, pts[1:]): stamp_seg(tmp, self.x0, self.y0, G, a[0], a[1], b[0], b[1], r, True)
        self.rcnt[layer] += tmp
        self.routed[layer] = self.rcnt[layer] > 0
        if hug: self.hug[layer] |= tmp
        self.new_paths.append({'layer': layer, 'net': net, 'w': w, 'pts': [list(p) for p in pts], '_hug': hug})
        return len(self.new_paths) - 1

    def uncommit(self, idx=-1):
        p = self.new_paths.pop(idx)
        layer = p['layer']; r = p['w'] / 2 + self.clr + self.w / 2
        tmp = np.zeros((self.NY, self.NX), np.bool_)
        pts = p['pts']
        for a, b in zip(pts, pts[1:]): stamp_seg(tmp, self.x0, self.y0, G, a[0], a[1], b[0], b[1], r, True)
        self.rcnt[layer] -= tmp
        self.routed[layer] = self.rcnt[layer] > 0
        if p.get('_hug'):
            self.hug[layer][:] = False
            for q in self.new_paths:
                if q['layer'] == layer and q.get('_hug'):
                    rr = q['w'] / 2 + self.clr + self.w / 2
                    for a, b in zip(q['pts'], q['pts'][1:]): stamp_seg(self.hug[layer], self.x0, self.y0, G, a[0], a[1], b[0], b[1], rr, True)
        return p

    def route(self, layer, src, dst, wall=None, kappa=3.0, dmax=3.0, turn=12.0, allow=None, maxexp=40_000_000, hw=1.0, cost_extra=None, sdirs=None, goalmask=None, dejog=True, dist=None):
        """src,dst: lists of candidate points (mm). wall: bool mask to hug (None = no hug). allow: bool mask of permitted cells.
        goalmask: route to any free cell of this mask instead of dst (dst ignored; Dijkstra)."""
        dst = [] if goalmask is not None else list(dst)
        blk = self.blocked(layer, list(src) + list(dst))
        if allow is not None: blk = blk | ~allow
        S = np.array([self.ij(p) for p in src], np.int64)
        if goalmask is not None:
            gm = goalmask & ~blk
            jj, ii = np.nonzero(gm)
            if len(ii) == 0: return None
            T = np.array([[ii[0], jj[0]]], np.int64); hw = 0.0
            for q in list(S): blk[q[1], q[0]] = False
        else:
            T = np.array([self.ij(p) for p in dst], np.int64)
            for q in list(S) + list(T): blk[q[1], q[0]] = False
            gm = np.zeros(blk.shape, np.bool_)
            for q in T: gm[q[1], q[0]] = True
        if wall is not None or dist is not None:
            if dist is None: dist = ndimage.distance_transform_edt(~wall) * G
            cost = (1.0 + kappa * np.minimum(dist, dmax) / dmax).astype(np.float32)
        else:
            cost = np.ones(blk.shape, np.float32)
        if cost_extra is not None: cost = cost * cost_extra
        sd = np.ones(8, np.bool_)
        if sdirs is not None:
            sd[:] = False
            for k in sdirs: sd[k] = True
        path, c, n = astar(blk, cost, S, gm, T, turn, maxexp, sd, hw)
        if len(path) == 0: return None
        cells = [(int(p[0]), int(p[1])) for p in path]
        out = [cells[0]]
        for k in range(1, len(cells) - 1):
            d1 = (cells[k][0] - cells[k - 1][0], cells[k][1] - cells[k - 1][1]); d2 = (cells[k + 1][0] - cells[k][0], cells[k + 1][1] - cells[k][1])
            if d1 != d2: out.append(cells[k])
        out.append(cells[-1])
        if dejog: out = dejog_cells(out, blk)
        pts = [self.xy(*q) for q in out]
        s_real = min(src, key=lambda p: (p[0] - pts[0][0]) ** 2 + (p[1] - pts[0][1]) ** 2)
        pts = snap_end(pts[::-1], s_real)[::-1]
        if goalmask is not None:
            return pts, tuple(s_real), tuple(pts[-1]), c * G, n
        t_real = min(dst, key=lambda p: (p[0] - pts[-1][0]) ** 2 + (p[1] - pts[-1][1]) ** 2)
        pts = snap_end(pts, t_real)
        return pts, tuple(s_real), tuple(t_real), c * G, n

    def wall_mask(self, layer, include_routed=True, seeds=None, hug_only=False):
        self.build_layer(layer)
        wmask = self.wall0.copy()
        if hug_only: wmask |= self.hug[layer]
        elif include_routed: wmask |= self.routed[layer]
        return wmask


def _dir(a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    n = math.hypot(dx, dy)
    return (dx / n, dy / n) if n > 1e-9 else (0.0, 0.0)

def _octdir(a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    ang = round(math.atan2(dy, dx) / (math.pi / 4)) % 8
    return [(1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0), (-1, -1), (0, -1), (1, -1)][ang]

def snap_end(pts, target):
    """move the last point to target exactly, keeping every segment exactly octilinear (adjusts the last bend)"""
    pts = [tuple(p) for p in pts]
    if abs(pts[-1][0] - target[0]) < 1e-6 and abs(pts[-1][1] - target[1]) < 1e-6:
        pts[-1] = tuple(target); return pts
    if len(pts) == 1: return [tuple(target)]
    if len(pts) == 2:
        # single segment: insert a small dogleg near the end
        a = pts[0]; d = _octdir(a, pts[1])
        # find point q on line a+d*t such that q->target is octilinear (use axis dir perpendicular-ish)
        best = None
        for d2 in [(1, 0), (0, 1), (1, 1), (1, -1)]:
            det = d[0] * (-d2[1]) - (-d2[0]) * d[1]
            if abs(det) < 1e-9: continue
            rx, ry = target[0] - a[0], target[1] - a[1]
            t = (rx * (-d2[1]) - (-d2[0]) * ry) / det
            q = (a[0] + d[0] * t, a[1] + d[1] * t)
            L = math.hypot(q[0] - target[0], q[1] - target[1])
            if t > 0 and (best is None or L < best[0]): best = (L, q)
        return [a, (round(best[1][0], 6), round(best[1][1], 6)), tuple(target)]
    a, b = pts[-3], pts[-2]
    d1 = _octdir(a, b); d2 = _octdir(b, pts[-1])
    det = d1[0] * (-d2[1]) - (-d2[0]) * d1[1]
    if abs(det) < 1e-9:
        return pts[:-1] + [tuple(target)]
    rx, ry = target[0] - a[0], target[1] - a[1]
    t = (rx * (-d2[1]) - (-d2[0]) * ry) / det
    q = (round(a[0] + d1[0] * t, 6), round(a[1] + d1[1] * t, 6))
    return pts[:-2] + [q, tuple(target)]

def box_mask(R, boxes):
    m = np.zeros((R.NY, R.NX), np.bool_)
    for (xa, ya, xb, yb) in boxes:
        i0, j0 = R.ij((xa, ya)); i1, j1 = R.ij((xb, yb))
        m[max(0, j0):j1 + 1, max(0, i0):i1 + 1] = True
    return m


def _sgn(v): return (v > 0) - (v < 0)

def _seg_free(a, b, blk):
    dx, dy = b[0] - a[0], b[1] - a[1]
    n = max(abs(dx), abs(dy))
    if n == 0: return not blk[a[1], a[0]]
    if not (dx == 0 or dy == 0 or abs(dx) == abs(dy)): return False
    sx, sy = _sgn(dx), _sgn(dy)
    for k in range(n + 1):
        i, j = a[0] + sx * k, a[1] + sy * k
        if blk[j, i]: return False
        if sx and sy and k < n and (blk[j, i + sx] or blk[j + sy, i]): return False
    return True

def _isect(p, d, q, e):
    """intersection of line p+t*d and q+u*e (integer cells, octilinear dirs); None if parallel or off-grid"""
    det = d[0] * (-e[1]) - (-e[0]) * d[1]
    if det == 0: return None
    rx, ry = q[0] - p[0], q[1] - p[1]
    tn = rx * (-e[1]) - (-e[0]) * ry
    if tn % det != 0: return None
    t = tn // det
    return (p[0] + d[0] * t, p[1] + d[1] * t)

def dejog_cells(cells, blk, maxoff=3, maxlen=12):
    """remove micro-jogs: a short segment between two parallel segments laterally offset by <= maxoff cells.
    The later (or earlier) parallel segment is slid onto the line of the other one if the new copper is free."""
    pts = [tuple(c) for c in cells]
    changed = True; guard = 0
    while changed and guard < 200:
        changed = False; guard += 1
        for k in range(1, len(pts) - 2):
            a, b, c, d = pts[k - 1], pts[k], pts[k + 1], pts[k + 2]
            d1 = (_sgn(b[0] - a[0]), _sgn(b[1] - a[1])); d2 = (_sgn(d[0] - c[0]), _sgn(d[1] - c[1]))
            if d1 != d2: continue
            jl = max(abs(c[0] - b[0]), abs(c[1] - b[1]))
            if jl > maxlen: continue
            # lateral offset between the two parallel lines
            off = abs((c[0] - b[0]) * d1[1] - (c[1] - b[1]) * d1[0])
            if d1[0] and d1[1]: offc = off  # diagonal: in units of cell/sqrt2*... keep small
            if off > maxoff * (2 if (d1[0] and d1[1]) else 1): continue
            # option A: slide segment c-d onto line (a,d1): new d' on line through d with direction of next segment
            done = False
            if k + 3 < len(pts):
                e = pts[k + 3]; d3 = (_sgn(e[0] - d[0]), _sgn(e[1] - d[1]))
                q = _isect(a, d1, d, d3)
                if q is not None:
                    # q must lie before e along d3 and after a along d1
                    if ((q[0] - a[0]) * d1[0] + (q[1] - a[1]) * d1[1]) > 0 and ((e[0] - q[0]) * d3[0] + (e[1] - q[1]) * d3[1]) >= 0:
                        if _seg_free(a, q, blk) and _seg_free(q, e, blk):
                            pts[k:k + 3] = [q] if q != e else []; done = True
            if not done and k - 2 >= 0:
                z = pts[k - 2]; d0 = (_sgn(a[0] - z[0]), _sgn(a[1] - z[1]))
                q = _isect(d, d1, a, d0)
                if q is not None:
                    if ((d[0] - q[0]) * d1[0] + (d[1] - q[1]) * d1[1]) > 0 and ((q[0] - z[0]) * d0[0] + (q[1] - z[1]) * d0[1]) >= 0:
                        if _seg_free(z, q, blk) and _seg_free(q, d, blk):
                            pts[k - 1:k + 2] = [q] if q != z else []; done = True
            if done:
                changed = True; break
    # drop collinear points
    out = [pts[0]]
    for k in range(1, len(pts) - 1):
        d1 = (_sgn(pts[k][0] - out[-1][0]), _sgn(pts[k][1] - out[-1][1])); d2 = (_sgn(pts[k + 1][0] - pts[k][0]), _sgn(pts[k + 1][1] - pts[k][1]))
        if d1 != d2 and pts[k] != out[-1]: out.append(pts[k])
    out.append(pts[-1])
    return out
