"""Mezzanine J_MEZZ1 north-row fanout v3 (replaces the rejected v2 18-escape part; keeps v2's 6 direct lines).
Two-row lattice in the gap between pad rows: A row y=83.3 (pitch 1.25), B row y=84.7 (pitch 1.25), from
mz_lattice_search.py. A pads: straight stub (or 0.25 offset at 45 deg) to the A via. B pads: optional 45-deg
pre-shift right under the pad, straight down through an A gap, 45 deg to the B via. Stubs keep pad width 0.3.
usage: mz_fanout3.py geom_current.json out_spec.json"""
import json, sys
G = json.load(open(sys.argv[1]))
YA, YB, PB = 83.3, 84.7, 82.95          # PB: just below the pad toe (pads span y 81.4..82.9, centre 82.15)
PLAN = [('B', 175.5, 174.3, 175.2), ('A', 176.0, 175.75), ('B', 176.5, 175.55, 176.35), ('A', 177.0, 177.0),
        ('B', 177.5, 176.8, 177.65), ('A', 178.0, 178.25), ('B', 178.5, 178.05, 178.8), ('B', 179.5, 179.3, 179.2),
        ('A', 180.0, 179.75), ('B', 180.5, 180.55, 180.35), ('A', 181.0, 181.0), ('B', 181.5, 181.8, 181.65),
        ('A', 182.0, 182.25), ('B', 182.5, 183.05, 182.8), ('B', 183.0, 184.3, 183.45), ('A', 185.0, 185.0),
        ('B', 185.5, 185.55, 185.65), ('A', 186.0, 186.25)]
pin_of = lambda x: int(round(79 - (x - 172.5) / 0.25))
padnet = {int(p[1].split('.')[1]): p[2] for p in G['pads'] if p[1].startswith('J_MEZZ1.') and p[1].split('.')[1].isdigit() and p[0] == 'B.Cu'}
lat_nets = {padnet[pin_of(q[1])] for q in PLAN}
# remove v2 lattice copper: B.Cu tracks of these nets inside the gap/north strip box, and their v2 vias
dele = [t[7] for t in G['tracks'] if t[0] == 'B.Cu' and t[6] in lat_nets and all(175.0 <= x <= 186.6 for x in (t[1], t[3])) and all(80.5 <= y <= 84.3 for y in (t[2], t[4]))]
dele += [v[4] for v in G['vias'] if v[3] in lat_nets and 175.0 <= v[0] <= 186.6 and 80.5 <= v[1] <= 84.3]
paths, vias = [], []
R = lambda pts: [[round(x, 4), round(y, 4)] for x, y in pts]
for q in PLAN:
    x = q[1]; net = padnet[pin_of(x)]
    if q[0] == 'A':
        xa = q[2]; o = xa - x
        pts = [(x, 82.15), (x, YA)] if abs(o) < 1e-6 else [(x, 82.15), (x, YA - abs(o)), (xa, YA)]
        vias.append({'at': [xa, YA], 'net': net, 'd': 0.6, 'drill': 0.3})
    else:
        xb, xs = q[2], q[3]; pre = xs - x; s = xb - xs; y1 = PB + abs(pre); y2 = YB - abs(s)
        pts = [(x, 82.15)] + ([(x, PB)] if abs(pre) > 1e-6 else []) + [(xs, y1), (xs, y2), (xb, YB)]
        vias.append({'at': [xb, YB], 'net': net, 'd': 0.6, 'drill': 0.3})
    # drop zero-length / collinear duplicates
    out = [pts[0]]
    for p in pts[1:]:
        if abs(p[0] - out[-1][0]) > 1e-6 or abs(p[1] - out[-1][1]) > 1e-6: out.append(p)
    paths.append({'layer': 'B.Cu', 'net': net, 'w': 0.3, 'pts': R(out)})
json.dump({'delete_uuids': sorted(set(dele)), 'paths': paths, 'vias': vias, 'refill': True}, open(sys.argv[2], 'w'), indent=0)
print('delete', len(set(dele)), 'paths', len(paths), 'vias', len(vias))
