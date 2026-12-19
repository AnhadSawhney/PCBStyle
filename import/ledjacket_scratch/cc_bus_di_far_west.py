"""CC DI_20..24 on In4: SODIMM vias -> left-column cells U23..U27 (pin-4 vias at x~75-77).
Source escapes: straight 45-deg NW diagonals from each via (DI_24 jogs west 0.75 first to clear a via),
turning into westbound lanes y=190.8..193.2 (pitch 0.6, DI_20 north), centred between C124 and C103 pads.
DI_23/24 turn south east of the C59 board cutout (x=111.4/112.0, concentric), then SW diagonals.
DI_22 leaves the trunk SW at x=100.7. Remaining ends (DI_20/21) come from octo_route.
usage: cc_bus_di_far_west.py geom.json out_trunk.json out_jobs.json"""
import json, sys
G = json.load(open(sys.argv[1]))
L = 'In4.Cu'; W = 0.25
lane = {'/DI_20': 190.8, '/DI_21': 191.4, '/DI_22': 192.0, '/DI_23': 192.6, '/DI_24': 193.2}
src = {v[3]: (v[0], v[1]) for v in G['vias'] if v[3] in lane and v[0] > 150}
dst = {v[3]: (v[0], v[1]) for v in G['vias'] if v[3] in lane and v[0] < 90}
paths = []
def P(net, pts): paths.append({'layer': L, 'net': net, 'w': W, 'pts': [[round(x, 4), round(y, 4)] for x, y in pts]})
XW = 88.0
jobs = []
for net, yl in lane.items():
    sx, sy = src[net]; pts = [(sx, sy)]
    if net == '/DI_24': sx -= 0.75; pts.append((sx, sy))
    k = sx - sy; pts.append((yl + k, yl))
    dx, dy = dst[net]
    if net == '/DI_22':
        xt = 100.7; pts += [(xt, yl), (xt - (dy - yl), dy), (dx, dy)]
    elif net in ('/DI_23', '/DI_24'):
        x, c = {'/DI_23': (111.4, 0.6 + 0.3515), '/DI_24': (112.0, 0.6)}[net]
        s = {'/DI_23': 324.6, '/DI_24': 325.45}[net]          # x+y of the SW diagonal (clears cutout corner)
        pts += [(x + c, yl), (x, yl + c), (x, s - x)]
        if net == '/DI_23': yh = dy + 0.2; pts += [(s - yh, yh), (dx + 0.2, yh), (dx, dy)]   # 0.2 below row: clears Q11-G via
        else: yb = 231.9; pts += [(s - yb, yb), (dx + 0.6, yb), (dx, dy)]
    else:
        pts.append((XW, yl)); jobs.append({'net': net, 'layers': [L], 'from': [[XW, yl]], 'to': [list(dst[net])]})
    P(net, pts)
json.dump({'paths': paths, 'vias': [], 'refill': False}, open(sys.argv[2], 'w'), indent=0)
json.dump({'width': W, 'clear': 0.2, 'edge': 0.5, 'turn': 6.0, 'minrun': 3, 'region': [70, 183, 101, 236], 'jobs': jobs}, open(sys.argv[3], 'w'), indent=0)
