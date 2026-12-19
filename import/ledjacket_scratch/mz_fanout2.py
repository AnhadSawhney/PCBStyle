"""Mezzanine J_MEZZ1 north-row fanout, v2.
Builds: spec (deletions, pin-net swaps, direct north lines, lattice vias), a filtered geometry
dump (deletions/renames applied) and a pf_route job file for the lattice stubs on B.Cu.
usage: mz_fanout2.py mz0.json anhad_new.json outdir"""
import json, sys, os
G = json.load(open(sys.argv[1])); ANH = json.load(open(sys.argv[2])); OUT = sys.argv[3]
def px(pin): return 172.5 + (79 - pin) * 0.25 * 2 / 2 if False else 172.5 + (79 - pin) * 0.25
PY = 82.2
pn = {}
for p in G['pads']:
    if p[1].startswith('J_MEZZ1.') and p[1].split('.')[1].isdigit(): pn[int(p[1].split('.')[1])] = p[2]
orig = dict(pn)
target = {73: '/DI_36', 71: '/DI_64', 33: '/DI_63', 31: '/DI_35', 23: '/DI_34', 21: '/DI_62'}
for p, t in target.items():
    q = next(k for k, v in pn.items() if v == t)
    pn[p], pn[q] = pn[q], pn[p]
changed = {p: (orig[p], pn[p]) for p in pn if pn[p] != orig[p]}
print('pin swaps:', {p: f'{a}->{b}' for p, (a, b) in sorted(changed.items())})
anh = {(round(t[1], 3), round(t[2], 3), round(t[3], 3), round(t[4], 3)) for t in ANH}
def tk(t): return (round(t[1], 3), round(t[2], 3), round(t[3], 3), round(t[4], 3))
north_di = [p for p in range(21, 74, 2) if orig[p].startswith('/DI_')]
direct = set(target)
lattice = sorted([p for p in north_di if p not in direct], key=px)
old_n = {orig[p] for p in north_di}
dele, setnet = [], []
def near(x, y, x0, y0, x1, y1): return x0 <= x <= x1 and y0 <= y <= y1
for t in G['tracks']:
    if tk(t) in anh: continue
    a_, b_ = (t[1], t[2]), (t[3], t[4])
    inb = lambda x0, y0, x1, y1: near(*a_, x0, y0, x1, y1) or near(*b_, x0, y0, x1, y1)
    if t[0] == 'B.Cu' and t[6] in old_n and inb(169.0, 80.3, 188.6, 85.0): dele.append(t[7])
    # old DI_36 B stub (redrawn), old DI_64 F diagonal (rerouted)
    if t[6] == '/DI_36' and t[0] == 'B.Cu' and inb(172.0, 78.2, 173.6, 80.6): dele.append(t[7])
    if t[6] == '/DI_64' and t[0] == 'F.Cu' and inb(172.6, 79.2, 173.0, 80.7): dele.append(t[7])
for v in G['vias']:
    if v[3] == '/DI_64' and abs(v[0] - 172.7) < .01 and abs(v[1] - 80.6) < .01: dele.append(v[4])
    if v[3] in ('/DI_80', '/DI_78') and near(v[0], v[1], 169.0, 83.0, 172.0, 85.2): dele.append(v[4])
    if v[3] == 'GND' and near(v[0], v[1], 172.0, 83.2, 187.8, 84.9): dele.append(v[4])
    if v[3] in old_n and near(v[0], v[1], 172.0, 82.9, 187.8, 85.0) and v[4] not in dele: dele.append(v[4])
dele = sorted(set(dele))
# south-row pins whose net changed: rename their wall copper (stub + via) too
for p, (a, b) in changed.items():
    if p % 2: continue
    x = 172.75 + (80 - p) * 0.25  # even pins: south row
    for t in G['tracks']:
        if t[6] == a and t[0] == 'B.Cu' and 84.5 < min(t[2], t[4]) and max(t[2], t[4]) < 88.6 and min(t[1], t[3]) > 168: setnet.append({'uuid': t[7], 'net': b})
    for v in G['vias']:
        if v[3] == a and 86.5 < v[1] < 88.6 and 168 < v[0] < 196: setnet.append({'uuid': v[4], 'net': b})
paths, vias = [], []
B, F = 'B.Cu', 'F.Cu'
def P(layer, net, pts, w=0.3): paths.append({'layer': layer, 'net': net, 'w': w, 'pts': pts})
P(B, '/DI_36', [[172.125, 78.3], [172.125, 79.425], [174.0, 81.3], [174.0, PY]])
P(B, '/DI_64', [[174.5, PY], [174.5, 81.05], [174.55, 81.0]])
vias.append({'at': [174.55, 81.0], 'net': '/DI_64', 'd': 0.6, 'drill': 0.3})
P(F, '/DI_64', [[174.075, 79.125], [173.4, 79.8], [173.4, 80.3], [174.1, 81.0], [174.55, 81.0]])
P(B, '/DI_63', [[184.0, PY], [184.0, 81.35], [183.25, 80.6], [183.2, 80.6]])
P(B, '/DI_35', [[184.5, PY], [184.5, 81.0], [184.0, 80.5]])
P(B, '/DI_34', [[186.5, PY], [186.5, 80.9], [186.8, 80.6], [188.9, 80.6]])
P(B, '/DI_62', [[187.0, PY], [187.0, 81.35], [187.25, 81.1], [189.2, 81.1]])
# ---- escape pattern copied from Anhad's CC J37 fanout: S = straight to deep via, SE/SW = 0.35 stub + 45 deg to
# shallow via offset 0.25, N = via just north of the pad (y 81.0, clear of In1 DE_MEZZ_3 at 80.4)
YS, YA, YN = 84.05, 83.55, 81.0
PAT = {175.5: 'SW', 176.0: 'S', 176.5: 'SE', 177.0: 'N', 177.5: 'S', 178.0: 'SE', 178.5: 'N',
       179.5: 'S', 180.0: 'SE', 180.5: 'N', 181.0: 'S', 181.5: 'SE', 182.0: 'N', 182.5: 'S', 183.0: 'SE',
       185.0: 'SW', 185.5: 'S', 186.0: 'SE'}
for p in lattice:
    x = round(px(p), 3); k = PAT[x]; net = pn[p]
    if k == 'S': pts, va = [[x, PY], [x, YS]], [x, YS]
    elif k == 'N': pts, va = [[x, PY], [x, YN]], [x, YN]
    else:
        s = 0.25 if k == 'SE' else -0.25
        pts, va = [[x, PY], [x, YA - 0.25], [x + s, YA]], [x + s, YA]
    P(B, net, pts)
    vias.append({'at': va, 'net': net, 'd': 0.6, 'drill': 0.3})
print('pattern:', [(p, pn[p], PAT[round(px(p), 3)]) for p in lattice])
jobs = []
padnet = [{'ref': 'J_MEZZ1', 'pad': str(p), 'net': b} for p, (a, b) in changed.items()]
spec = {'delete_uuids': dele, 'setnet': setnet, 'padnet': padnet, 'paths': paths, 'vias': vias, 'refill': False}
json.dump(spec, open(os.path.join(OUT, 'fan2_base.json'), 'w'), indent=0)
# filtered geometry for the router
D_ = set(dele); SN = {s['uuid']: s['net'] for s in setnet}
G2 = dict(G)
G2['tracks'] = [t[:6] + [SN.get(t[7], t[6])] + t[7:] for t in G['tracks'] if t[7] not in D_]
G2['vias'] = [v[:3] + [SN.get(v[4], v[3])] + v[4:] for v in G['vias'] if v[4] not in D_]
pads = []
for p in G['pads']:
    q = list(p)
    if p[1].startswith('J_MEZZ1.') and p[1].split('.')[1].isdigit() and int(p[1].split('.')[1]) in changed: q[2] = pn[int(p[1].split('.')[1])]
    pads.append(q)
G2['pads'] = pads
for pth in paths:
    for u, v in zip(pth['pts'], pth['pts'][1:]): G2['tracks'].append([pth['layer'], u[0], u[1], v[0], v[1], pth['w'], pth['net'], 'new'])
for v in vias: G2['vias'].append([v['at'][0], v['at'][1], 0.6, v['net'], 'new'])
json.dump(G2, open(os.path.join(OUT, 'mzF.json'), 'w'))
json.dump({'width': 0.3, 'clear': 0.13, 'edge': 0.3, 'turn': 3.0, 'minrun': 2, 'region': [171.0, 81.0, 189.0, 85.6], 'jobs': jobs},
          open(os.path.join(OUT, 'jobs_lat.json'), 'w'), indent=1)
print('deletes', len(dele), 'setnet', len(setnet))
