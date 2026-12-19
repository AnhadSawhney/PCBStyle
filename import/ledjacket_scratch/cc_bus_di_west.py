"""Explicit octilinear bundle: SODIMM north-row DI vias -> top-row cells (west), one layer.
North lines (pins 167.25..161.25 -> DI_12..17) rise to lanes ya, run west, jog SW to lanes yb.
Channel lines (pins 168.45, 169.65 -> DI_18, DI_19) drop into the channel between the SODIMM via rows,
run west, jog SW first (east of the north jog) to the two southernmost lanes.
usage: cc_bus_di_west.py clusters.json out_spec.json [opts]"""
import json, argparse
ap = argparse.ArgumentParser(); ap.add_argument('cl'); ap.add_argument('out')
ap.add_argument('--layer', default='In3.Cu')
ap.add_argument('--ya0', type=float, default=186.8); ap.add_argument('--yb0', type=float, default=189.0)
ap.add_argument('--x0', type=float, default=158.5); ap.add_argument('--xc0', type=float, default=160.0)
ap.add_argument('--ych', default='191.3,191.9')
ap.add_argument('--pitch', type=float, default=0.6); ap.add_argument('--w', type=float, default=0.25)
ap.add_argument('--c1', type=float, default=0.6); ap.add_argument('--peel', type=float, default=1.0)
a = ap.parse_args()
cl = json.load(open(a.cl)); P = a.pitch; T = P * 0.41421356
def ends(n):
    A, B = cl[n]
    if not any(p[2].startswith('U28') for p in A['pads']): A, B = B, A
    return A['vias'][0], B['vias'][0]
paths = []
R = lambda pts: [[round(x, 4), round(y, 4)] for x, y in pts]
nnorth = 6
for i in range(8):
    n = '/DI_%d' % (12 + i); (xs, ys), (xc, yc) = ends(n)
    yb = a.yb0 + P * i; e = a.peel
    if i < nnorth:
        ya = a.ya0 + P * i; D = yb - ya; xj = a.x0 + T * i; c1 = a.c1
        pts = [[xs, ys], [xs, ya + c1], [xs - c1, ya], [xj, ya], [xj - D, yb]]
    else:
        ych = float(a.ych.split(',')[i - nnorth]); c = 0.4; D = yb - ych; xj = a.xc0 + T * (i - nnorth)
        pts = [[xs, ys], [xs, ych - c], [xs - c, ych], [xj, ych], [xj - D, yb]]
    pts += [[xc + e, yb], [xc, yb - e], [xc, yc]]
    paths.append({'layer': a.layer, 'net': n, 'w': a.w, 'pts': R(pts)})
json.dump({'paths': paths}, open(a.out, 'w'), indent=0)
print(len(paths), 'paths')
