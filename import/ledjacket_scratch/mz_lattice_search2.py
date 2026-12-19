"""Geometric lattice search for the Mezzanine north-row escapes (v3). DP over the 18 lattice pads (left->right);
each pad is A (via at YA, offset o) or B (pre-shift under the pad, straight through an A gap, 45 deg to a via at
YB). Every candidate stub+via is checked with shapely against fixed copper (other-net pads/tracks/vias, minus the
v2 lattice copper) and the previous two choices, at clearance CL. Bisects the row pitch P (both rows).
usage: mz_lattice_search2.py geom_before_fan3.json fan3.json(for delete list) out_plan.json"""
import json, sys, functools
from shapely.geometry import LineString, Point, Polygon
from shapely.strtree import STRtree
G = json.load(open(sys.argv[1])); DEL = set(json.load(open(sys.argv[2]))['delete_uuids'])
import os
YA, YB, PB, W, CL, VR = 83.35, 84.65, 82.95, float(os.environ.get("STUBW", 0.3)), 0.127, 0.3
LAT = [175.5, 176.0, 176.5, 177.0, 177.5, 178.0, 178.5, 179.5, 180.0, 180.5, 181.0, 181.5, 182.0, 182.5, 183.0, 185.0, 185.5, 186.0]
pin_of = lambda x: int(round(79 - (x - 172.5) / 0.25))
padnet = {int(p[1].split('.')[1]): p[2] for p in G['pads'] if p[1].startswith('J_MEZZ1.') and p[1].split('.')[1].isdigit() and p[0] == 'B.Cu'}
NET = {x: padnet[pin_of(x)] for x in LAT}
fixed = []   # (geom, net)
for t in G['tracks']:
    if t[0] == 'B.Cu' and t[7] not in DEL: fixed.append((LineString([(t[1], t[2]), (t[3], t[4])]).buffer(t[5] / 2), t[6]))
for v in G['vias']:
    if v[4] not in DEL: fixed.append((Point(v[0], v[1]).buffer(v[2] / 2), v[3]))
for p in G['pads']:
    if p[0] == 'B.Cu' or p[4] or p[1].endswith('.'): fixed.append((Polygon(p[3]), p[2]))
fixed = [(g, n) for g, n in fixed if g.bounds[2] > 172 and g.bounds[0] < 189 and g.bounds[3] > 80 and g.bounds[1] < 87]
tree = STRtree([g for g, _ in fixed])
def clash_fixed(geom, net):
    for i in tree.query(geom.buffer(CL)):
        g, n = fixed[i]
        if n != net and g.distance(geom) < CL - 1e-6: return True
    return False
def build(opt):
    k, x = opt[0], opt[1]; net = NET[x]
    if k == 'A':
        xa = opt[2]; o = abs(xa - x)
        pts = [(x, 82.15), (x, YA)] if o < 1e-6 else [(x, 82.15), (x, YA - o), (xa, YA)]
        via = (xa, YA)
    else:
        xb, xs = opt[2], opt[3]; pre, s = abs(xs - x), abs(xb - xs)
        if PB + pre > YA - VR - CL - W / 2 + 0.6: return None
        pts = [(x, 82.15)] + ([(x, PB)] if pre > 1e-6 else []) + [(xs, PB + pre), (xs, YB - s), (xb, YB)]
        if YB - s < PB + pre: return None
        via = (xb, YB)
    g = LineString(pts).buffer(W / 2).union(Point(*via).buffer(VR))
    return g, net
@functools.lru_cache(None)
def geom(opt): return build(opt)
def ok_pair(a, b):
    ga, gb = geom(a), geom(b)
    return ga[0].distance(gb[0]) >= CL - 1e-6
def options(x):
    for o in (0.0, -0.25, 0.25, -0.35, 0.35):
        yield ('A', x, round(x + o, 2))
    for pre in (0.0, -0.15, 0.15, -0.25, 0.25, -0.35, 0.35):
        xs = round(x + pre, 2)
        for k in range(-18, 19):
            yield ('B', x, round(xs + 0.05 * k, 2), xs)
OPTS = {}
def opts(x):
    if x not in OPTS:
        OPTS[x] = [o for o in options(x) if geom(o) is not None and not clash_fixed(*geom(o))]
    return OPTS[x]
def solve(P):
    n = len(LAT)
    @functools.lru_cache(None)
    def f(i, prev, prev2, lastA, lastB):
        if i == n: return ()
        for o in opts(LAT[i]):
            if o[0] == 'A':
                if lastA is not None and o[2] - lastA < P - 1e-9: continue
            else:
                if lastB is not None and o[2] - lastB < P - 1e-9: continue
            if prev and not ok_pair(o, prev): continue
            if prev2 and not ok_pair(o, prev2): continue
            r = f(i + 1, o, prev, o[2] if o[0] == 'A' else lastA, o[2] if o[0] == 'B' else lastB)
            if r is not None: return (o,) + r
        return None
    return f(0, None, None, None, None)
lo, hi, best = 0.9, 1.8, None
for _ in range(10):
    mid = (lo + hi) / 2; r = solve(mid)
    if r: lo, best = mid, r
    else: hi = mid
print('max pitch', round(lo, 3))
for q in best or []: print(q)
json.dump({'pitch': lo, 'plan': best}, open(sys.argv[3], 'w'))
