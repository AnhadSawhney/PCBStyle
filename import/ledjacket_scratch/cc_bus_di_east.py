"""CC DI_1..5 bundle on In4: SODIMM south rows -> eastbound lanes south of the Samtec -> right column cells.
Source escapes (via -> lane start at x=XS) come from octo_route (route_di15_src.json); trunk + east fan are explicit.
usage: cc_bus_di_east.py src_route.json out_spec.json"""
import json, sys
SRC = json.load(open(sys.argv[1]))
L = 'In4.Cu'; W = 0.25; XS = 174.0
lane = {'/DI_5': 198.75, '/DI_4': 199.25, '/DI_3': 199.75, '/DI_2': 200.25, '/DI_1': 200.75}
paths = []
def P(net, pts): paths.append({'layer': L, 'net': net, 'w': W, 'pts': [[round(x, 4), round(y, 4)] for x, y in pts]})
# north pair: left turn, DI_5 inner
P('/DI_5', [(XS, 198.75), (206.0, 198.75), (210.85, 193.9), (210.85, 184.4), (211.95, 183.3), (215.2, 183.3)])
P('/DI_4', [(XS, 199.25), (206.207, 199.25), (211.657, 193.8), (215.2, 193.8)])
# south trio: right turn, DI_1 inner; concentric 45 deg bends (x-y offsets 0.778)
c1 = 203.0 - 200.75
for net, k, X, yt, xt in (('/DI_1', 0, 204.2, 225.7, 216.2), ('/DI_2', 1, 204.7, 214.8, 215.2), ('/DI_3', 2, 205.2, 204.3, 215.2)):
    c = c1 + 0.707 * k; y = lane[net]
    bx = c + y; ye = X - c
    P(net, [(XS, y), (bx, y), (X, ye), (X, yt - 0.6), (X + 0.6, yt), (xt, yt)])
for p in SRC['paths']:
    paths.append(p)
json.dump({'paths': paths, 'vias': [], 'refill': False}, open(sys.argv[2], 'w'), indent=0)
print('paths', len(paths))
