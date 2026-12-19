"""Octilinear grid A* router for via-to-via connections on one layer (no new vias).
usage: octo_route.py geom.json jobs.json out_spec.json [--grid 0.05] [--png out.png]
jobs.json: {"width":0.25,"clear":0.25,"edge":0.5,"turn":2.0,"region":[x0,y0,x1,y1],
            "jobs":[{"net":"/DI_6","layers":["In3.Cu","In4.Cu"],"from":[[x,y],...],"to":[[x,y],...],
                     "bias":{"layer":"In3.Cu"}?, "keepout":[[x0,y0,x1,y1],...]?}, ...]}
 - from/to are lists of candidate points (through-via centres of each cluster); route on the first layer
   in the list that succeeds, or the shortest when "best":true
 - every routed track becomes an obstacle for later jobs (job order = priority)
 - only 0/45/90 directions, turn <=45 deg per grid step, turn penalty -> long straight runs
"""
import json, sys, math, heapq, argparse
import numpy as np, cairocffi as cairo

ap = argparse.ArgumentParser()
ap.add_argument('geom'); ap.add_argument('jobs'); ap.add_argument('out')
ap.add_argument('--grid', type=float, default=0.05)
ap.add_argument('--png', default=None)
a = ap.parse_args()
G = json.load(open(a.geom)); J = json.load(open(a.jobs))
W, C, EDGE = J.get('width', 0.25), J.get('clear', 0.25), J.get('edge', 0.5)
TURN = J.get('turn', 2.0); K = J.get('minrun', 4)
x0, y0, x1, y1 = J['region']
g = a.grid
NX, NY = int(round((x1 - x0) / g)) + 1, int(round((y1 - y0) / g)) + 1
PX = 1.0 / g
MAXN = int(J.get("maxn", 4_000_000))
infl = C + W / 2.0
HW = J.get('hw', 1.0)
DPEN = None   # heuristic weight (>1 = weighted A*, much faster, slightly suboptimal)  # obstacle inflation for a track centreline

def surface():
    s = cairo.ImageSurface(cairo.FORMAT_A8, NX, NY); c = cairo.Context(s)
    c.scale(PX, PX); c.translate(-x0 + g / 2, -y0 + g / 2)
    c.set_line_cap(cairo.LINE_CAP_ROUND); c.set_line_join(cairo.LINE_JOIN_ROUND)
    return s, c
def to_arr(s):
    s.flush(); st = s.get_stride()
    return np.frombuffer(s.get_data(), np.uint8).reshape(NY, st)[:, :NX] > 0

layers = sorted({l for j in J['jobs'] for l in j['layers']})
def stamp_tracks(c, tracks, extra):
    for t in tracks:
        c.set_line_width(t[5] + 2 * extra); c.move_to(t[1], t[2]); c.line_to(t[3], t[4]); c.stroke()
def stamp_poly(c, pts, extra):
    c.move_to(*pts[0])
    for p in pts[1:]: c.line_to(*p)
    c.close_path(); c.set_line_width(2 * extra); c.fill_preserve(); c.stroke()

# per-layer, per-net blocked maps are built as: base (everything) minus own-net copper
def build(layer, net):
    s, c = surface()
    # board outside + edge clearance
    c.rectangle(x0 - 5, y0 - 5, x1 - x0 + 10, y1 - y0 + 10); c.fill()
    c.set_operator(cairo.OPERATOR_CLEAR)
    # board interior: even-odd of edge loops is hard; approximate with outline bbox interior and then
    # re-stamp edges with clearance (cutouts are stamped as edges too)
    ex = [e for e in G['edges']]
    bx0 = min(min(e[0], e[2]) for e in ex); bx1 = max(max(e[0], e[2]) for e in ex)
    by0 = min(min(e[1], e[3]) for e in ex); by1 = max(max(e[1], e[3]) for e in ex)
    c.rectangle(bx0, by0, bx1 - bx0, by1 - by0); c.fill()
    c.set_operator(cairo.OPERATOR_OVER)
    c.set_line_width(2 * (EDGE + W / 2))
    for e in ex: c.move_to(e[0], e[1]); c.line_to(e[2], e[3]); c.stroke()
    stamp_tracks(c, [t for t in G['tracks'] if t[0] == layer and t[6] != net], infl)
    for v in G['vias']:
        if v[3] != net: c.arc(v[0], v[1], v[2] / 2 + infl, 0, 2 * math.pi); c.fill()
    for p in G['pads']:
        if p[2] == net and p[2] != '': continue
        if p[0] == layer or ((p[4] or p[1].endswith('.')) and p[0] == 'F.Cu'):   # PTH and NPTH holes block every layer
            stamp_poly(c, p[3], infl)
    for z in G.get('zones', []):   # filled pours of listed nets (e.g. power) are obstacles
        if z[0] == layer and z[1] != net and (z[1] in J.get('zone_block', []) or J.get('zone_block') == '*'):
            stamp_poly(c, z[3], infl)
    for k in J.get('keepout', []) + [k for k in J.get('layer_keepout', {}).get(layer, [])]:
        c.rectangle(k[0], k[1], k[2] - k[0], k[3] - k[1]); c.fill()
    return to_arr(s)

DIRS = [(1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0), (-1, -1), (0, -1), (1, -1)]
COST = [1.0, math.sqrt(2)] * 4
def ij(p): return int(round((p[0] - x0) / g)), int(round((p[1] - y0) / g))
def xy(i, j): return [round(x0 + i * g, 4), round(y0 + j * g, 4)]

def astar(blocked, srcs, goals, sdir=None, pen=None):
    DP = DPEN
    goalset = set(goals)
    gx = np.array([q[0] for q in goals]); gy = np.array([q[1] for q in goals])
    def h(i, j):
        dx = np.abs(gx - i); dy = np.abs(gy - j)
        return HW * float(np.min(np.maximum(dx, dy) + (math.sqrt(2) - 1) * np.minimum(dx, dy)))
    best = {}; pq = []; parent = {}
    DR = J.get('detour')   # [ratio, slack_mm]: prune paths longer than ratio*octile+slack (fail fast, no monster detours)
    LIM = min(h(*s) for s in srcs) * DR[0] + DR[1] / g if DR else 1e18
    for s in srcs:
        for d in (range(8) if sdir is None else [sdir]):
            st = (s[0], s[1], d, K); best[st] = 0.0; parent[st] = None
            heapq.heappush(pq, (h(*s), 0.0, st))
    n = 0
    while pq:
        f, gc, st = heapq.heappop(pq)
        if gc > best.get(st, 1e18): continue
        i, j, d, r = st
        if (i, j) in goalset:
            path = []
            while st: path.append(st); st = parent[st]
            return path[::-1], gc
        n += 1
        if n > MAXN: return None, None
        for dd, tc in ((0, 0.0), (1, TURN), (-1, TURN)):
            if dd and r < K: continue
            nd = (d + dd) % 8; ni, nj = i + DIRS[nd][0], j + DIRS[nd][1]
            nr = min(K, r + 1) if dd == 0 else 1
            if not (0 <= ni < NX and 0 <= nj < NY): continue
            if blocked[nj, ni] and (ni, nj) not in goalset: continue
            if nd % 2 == 1 and (blocked[j, ni] or blocked[nj, i]) and (ni, nj) not in goalset: continue
            m = 1.0 + (pen[nj, ni] if pen is not None else 0.0)
            if DP is not None and nd % 4 != 2 and DP[nj, ni] > 0: m *= DP[nj, ni]   # non-vertical moves cost more in dirpen boxes
            ng = gc + COST[nd] * m + tc; ns = (ni, nj, nd, nr)
            if ng + h(ni, nj) > LIM: continue
            if ng < best.get(ns, 1e18):
                best[ns] = ng; parent[ns] = st; heapq.heappush(pq, (ng + h(ni, nj), ng, ns))
    return None, None

def simplify(path):
    pts = [(p[0], p[1]) for p in path]
    out = [pts[0]]
    for k in range(1, len(pts) - 1):
        d1 = (pts[k][0] - pts[k - 1][0], pts[k][1] - pts[k - 1][1]); d2 = (pts[k + 1][0] - pts[k][0], pts[k + 1][1] - pts[k][1])
        if d1 != d2: out.append(pts[k])
    out.append(pts[-1]); return out

added = []  # tracks added this run, in dump format
spec = {'paths': []}; report = []
cache = {}
for job in J['jobs']:
    global_dummy = None
    net = job['net']; res = []
    for layer in job['layers']:
        blk = build(layer, net)
        # earlier routed tracks of other nets on this layer
        if added:
            s, c = surface(); stamp_tracks(c, [t for t in added if t[0] == layer and t[6] != net], infl)
            blk = blk | to_arr(s)
        src = [ij(p) for p in job['from']]; dst = [ij(p) for p in job['to']]
        for q in src + dst:  # endpoints sit on own via: clear a small disc
            blk[max(0, q[1] - 3):q[1] + 4, max(0, q[0] - 3):q[0] + 4] = False
        pen = None
        boxes = [b for b in J.get('penalty', []) if len(b) < 6 or b[5] == layer]
        if J.get('hug'):   # cost grows with distance from the board outline bbox -> routes nest along the outline (farthest-first gives rainbow lanes)
            k, D = J['hug']; ex = G['edges']
            bx0 = min(min(e[0], e[2]) for e in ex); bx1 = max(max(e[0], e[2]) for e in ex)
            by0 = min(min(e[1], e[3]) for e in ex); by1 = max(max(e[1], e[3]) for e in ex)
            X = x0 + np.arange(blk.shape[1]) * g; Y = y0 + np.arange(blk.shape[0]) * g
            d = np.minimum(np.minimum(X[None, :] - bx0, bx1 - X[None, :]), np.minimum(Y[:, None] - by0, by1 - Y[:, None]))
            pen = (k * np.clip(d, 0, D) / D).astype(np.float32)
        if boxes:   # soft cost boxes [x0,y0,x1,y1,extra_cost_per_unit(,layer)] steer routes away from scarce lanes
            pen = np.zeros(blk.shape, np.float32) if pen is None else pen
            for b in boxes:
                (i0, j0), (i1, j1) = ij(b[:2]), ij(b[2:4])
                pen[max(0, j0):j1 + 1, max(0, i0):i1 + 1] = np.maximum(pen[max(0, j0):j1 + 1, max(0, i0):i1 + 1], b[4])
        if J.get('dirpen'):   # [[x0,y0,x1,y1,mult],..]: horizontal/diagonal steps cost mult x inside (forces vertical escapes)
            DPEN = np.zeros(blk.shape, np.float32)
            for b in [b for b in J['dirpen'] if len(b) < 6 or b[5] == layer]:
                (i0, j0), (i1, j1) = ij(b[:2]), ij(b[2:4]); DPEN[max(0, j0):j1 + 1, max(0, i0):i1 + 1] = b[4]
        wps = [[ij(p)] for p in job.get('via', [])]
        stages = [src] + wps + [dst]
        path, cost, sdir = [], 0.0, None
        for sa, sb in zip(stages, stages[1:]):
            pp, cc = astar(blk, sa, sb, sdir, pen)
            if not pp: path = None; break
            path += pp if not path else pp[1:]; cost += cc; sdir = pp[-1][2]
        if path:
            res.append((cost, layer, path))
            if not job.get('best'): break
    if not res:
        report.append((net, 'FAILED')); print(net, 'FAILED', flush=True); continue
    cost, layer, path = min(res, key=lambda r: r[0])
    cell = simplify(path)
    pts = [xy(*p) for p in cell]
    # snap the ends exactly onto the via centres
    fi = min(job['from'], key=lambda p: (p[0] - pts[0][0]) ** 2 + (p[1] - pts[0][1]) ** 2)
    ti = min(job['to'], key=lambda p: (p[0] - pts[-1][0]) ** 2 + (p[1] - pts[-1][1]) ** 2)
    pts[0] = fi; pts[-1] = ti
    spec['paths'].append({'layer': layer, 'net': net, 'w': W, 'pts': pts})
    for p, q in zip(pts, pts[1:]): added.append([layer, p[0], p[1], q[0], q[1], W, net, ''])
    L = cost * g
    report.append((net, layer, round(L, 1), len(pts) - 2)); print(net, layer, 'len~%.1f' % L, 'bends', len(pts) - 2, flush=True)
    json.dump(spec, open(a.out, 'w'), indent=0)
json.dump(spec, open(a.out, 'w'), indent=0)
