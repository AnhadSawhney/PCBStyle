"""Negotiated-congestion (PathFinder) octilinear router, single layer per net, via-to-via.
usage: pf_route.py geom.json jobs.json out_spec.json [--grid 0.1] [--iters 12]
jobs.json like octo_route: width, clear, edge, turn, region, jobs[{net, layers:[one or more], from, to, pref?}]
Each net keeps its own layer choice per iteration (cheapest).  Static copper is hard-blocked;
new routes may overlap during negotiation, with rising present/history costs, until none overlap.
"""
import json, math, heapq, argparse, time
import numpy as np, cairocffi as cairo

ap = argparse.ArgumentParser()
ap.add_argument('geom'); ap.add_argument('jobs'); ap.add_argument('out')
ap.add_argument('--grid', type=float, default=0.1); ap.add_argument('--iters', type=int, default=12)
a = ap.parse_args()
G = json.load(open(a.geom)); J = json.load(open(a.jobs))
W, C, EDGE, TURN = J.get('width', 0.25), J.get('clear', 0.25), J.get('edge', 0.5), J.get('turn', 4.0)
x0, y0, x1, y1 = J['region']; g = a.grid
NX, NY = int(round((x1 - x0) / g)) + 1, int(round((y1 - y0) / g)) + 1
infl = C + W / 2.0

def surface():
    s = cairo.ImageSurface(cairo.FORMAT_A8, NX, NY); c = cairo.Context(s)
    c.scale(1 / g, 1 / g); c.translate(-x0 + g / 2, -y0 + g / 2)
    c.set_line_cap(cairo.LINE_CAP_ROUND); c.set_line_join(cairo.LINE_JOIN_ROUND)
    return s, c
def to_arr(s):
    s.flush(); st = s.get_stride()
    return np.frombuffer(s.get_data(), np.uint8).reshape(NY, st)[:, :NX] > 0

jobnets = {j['net'] for j in J['jobs']}
def static(layer):
    s, c = surface()
    c.rectangle(x0 - 5, y0 - 5, x1 - x0 + 10, y1 - y0 + 10); c.fill()
    ex = G['edges']; c.set_operator(cairo.OPERATOR_CLEAR)
    bx0 = min(min(e[0], e[2]) for e in ex); bx1 = max(max(e[0], e[2]) for e in ex)
    by0 = min(min(e[1], e[3]) for e in ex); by1 = max(max(e[1], e[3]) for e in ex)
    c.rectangle(bx0, by0, bx1 - bx0, by1 - by0); c.fill(); c.set_operator(cairo.OPERATOR_OVER)
    c.set_line_width(2 * (EDGE + W / 2))
    for e in ex: c.move_to(e[0], e[1]); c.line_to(e[2], e[3]); c.stroke()
    for t in G['tracks']:
        if t[0] == layer:
            c.set_line_width(t[5] + 2 * infl); c.move_to(t[1], t[2]); c.line_to(t[3], t[4]); c.stroke()
    for v in G['vias']: c.arc(v[0], v[1], v[2] / 2 + infl, 0, 2 * math.pi); c.fill()
    for p in G['pads']:
        if p[0] == layer or (p[4] and p[0] == 'F.Cu'):
            pts = p[3]; c.move_to(*pts[0])
            for q in pts[1:]: c.line_to(*q)
            c.close_path(); c.set_line_width(2 * infl); c.fill_preserve(); c.stroke()
    for k in J.get('layer_keepout', {}).get(layer, []):
        c.rectangle(k[0], k[1], k[2] - k[0], k[3] - k[1]); c.fill()
    return to_arr(s)

layers = sorted({l for j in J['jobs'] for l in j['layers']})
t0 = time.time()
BLK = {l: static(l) for l in layers}
print('static maps', round(time.time() - t0, 1), 's', flush=True)
def ij(p): return int(round((p[0] - x0) / g)), int(round((p[1] - y0) / g))
def xy(i, j): return [round(x0 + i * g, 4), round(y0 + j * g, 4)]
DIRS = [(1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0), (-1, -1), (0, -1), (1, -1)]
SQ2 = math.sqrt(2); COST = [1.0, SQ2] * 4

occ = {l: np.zeros((NY, NX), np.int16) for l in layers}       # count of new nets' footprints
hist = {l: np.zeros((NY, NX), np.float32) for l in layers}
R = int(math.ceil((W + C) / g))  # footprint radius in cells
disk = [(di, dj) for di in range(-R, R + 1) for dj in range(-R, R + 1) if (di * di + dj * dj) * g * g < (W + C) ** 2 - 1e-9]

def _old_footprint(cells):
    s = set()
    for (i, j) in cells:
        for di, dj in disk:
            ni, nj = i + di, j + dj
            if 0 <= ni < NX and 0 <= nj < NY: s.add((ni, nj))
    return s

import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from astar_nb import astar as nb_astar
def freecells(q):
    out = []
    qx, qy = x0 + q[0] * g, y0 + q[1] * g
    near = [v for v in G['vias'] if abs(v[0] - qx) < 2.5 and abs(v[1] - qy) < 2.5 and (abs(v[0] - qx) > 0.05 or abs(v[1] - qy) > 0.05)]
    rr = int(math.ceil((0.3 + infl) / g))
    for di in range(-rr, rr + 1):
        for dj in range(-rr, rr + 1):
            px, py = qx + di * g, qy + dj * g
            if (di * di + dj * dj) * g * g > (0.3 + infl) ** 2: continue
            if all((px - v[0]) ** 2 + (py - v[1]) ** 2 >= (v[2] / 2 + infl) ** 2 for v in near):
                out.append((q[0] + di, q[1] + dj))
    return out

def astar(layer, src, dst, pres, sdir=-1):
    blk = BLK[layer].copy()
    for q in src + dst:
        for (i, j) in freecells(q):
            if 0 <= i < NX and 0 <= j < NY: blk[j, i] = False
    cost = ((1.0 + hist[layer]) * (1.0 + pres * occ[layer])).astype(np.float32)
    gm = np.zeros((NY, NX), np.bool_)
    for q in dst: gm[q[1], q[0]] = True
    p, c = nb_astar(blk, cost, np.array(src, np.int64), sdir, gm, np.array(dst, np.int64), float(TURN), 6_000_000)
    if len(p) == 0: return None, None
    return [tuple(r) for r in p], c

def footprint(path):
    s, c = surface(); c.set_line_width(2 * (W + C) - 1e-3)
    c.move_to(x0 + path[0][0] * g, y0 + path[0][1] * g)
    for q in path[1:]: c.line_to(x0 + q[0] * g, y0 + q[1] * g)
    c.stroke(); return to_arr(s)

def raster_line(p): return p
routes = {}  # idx -> (layer, path, fp)
pres = 0.5
for it in range(a.iters):
    t1 = time.time(); nfail = 0
    for k, job in enumerate(J['jobs']):
        if k in routes:  # rip up
            l, p, fp = routes.pop(k)
            occ[l] -= fp
        src = [ij(p) for p in job['from']]; dst = [ij(p) for p in job['to']]
        best = None
        for l in job['layers']:
            pen = 1.0 + 0.15 * job['layers'].index(l)
            p, c = astar(l, src, dst, pres)
            if p and (best is None or c * pen < best[0]): best = (c * pen, l, p)
        if not best: nfail += 1; continue
        _, l, p = best; fp = footprint(raster_line(p))
        occ[l] += fp
        routes[k] = (l, p, fp)
    # overlaps
    over = 0
    for k, (l, p, fp) in routes.items():
        for (i, j, d) in p[4:-4]:
            if occ[l][j, i] > 1: over += 1; hist[l][j, i] += 0.6
    print('iter', it, 'overlap cells', over, 'failed', nfail, 'pres', round(pres, 2), round(time.time() - t1, 1), 's', flush=True)
    if over == 0: break
    pres *= 1.6

def simplify(path):
    pts = [(p[0], p[1]) for p in path]; out = [pts[0]]
    for k in range(1, len(pts) - 1):
        d1 = (pts[k][0] - pts[k - 1][0], pts[k][1] - pts[k - 1][1]); d2 = (pts[k + 1][0] - pts[k][0], pts[k + 1][1] - pts[k][1])
        if d1 != d2: out.append(pts[k])
    out.append(pts[-1]); return out
spec = {'paths': []}
bad = {k for k, (l, p, fp) in routes.items() if any(occ[l][j, i] > 1 for (i, j, d) in p[4:-4])}
for k, job in enumerate(J['jobs']):
    if k not in routes: print(job['net'], 'FAILED'); continue
    l, p, fp = routes[k]
    pts = [xy(*q) for q in simplify(p)]
    fi = min(job['from'], key=lambda q: (q[0] - pts[0][0]) ** 2 + (q[1] - pts[0][1]) ** 2)
    ti = min(job['to'], key=lambda q: (q[0] - pts[-1][0]) ** 2 + (q[1] - pts[-1][1]) ** 2)
    pts[0] = fi; pts[-1] = ti
    flag = 'OVERLAP' if k in bad else 'ok'
    print(job['net'], l, flag, 'bends', len(pts) - 2)
    if k not in bad: spec['paths'].append({'layer': l, 'net': job['net'], 'w': W, 'pts': pts})
json.dump(spec, open(a.out, 'w'), indent=0)
