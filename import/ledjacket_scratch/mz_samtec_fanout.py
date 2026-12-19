"""Mezzanine J_MEZZ1 north-row fanout (B.Cu).
- 'direct' pins go north to the transceiver above (B cells: B trace to the pad; F cells: B trace to the cell's via)
- the other north-row DI pins drop from the pad's south end to a staggered 2-row via lattice between the rows
- old LLM copper on these DI nets in the area is deleted (pins 71 and the right-end control pins are kept)
usage: mz_samtec_fanout.py geom.json out_spec.json [--clear 0.1]"""
import json, sys, argparse, itertools
ap = argparse.ArgumentParser(); ap.add_argument('geom'); ap.add_argument('out')
ap.add_argument('--pitch', type=float, default=1.2); ap.add_argument('--ya', type=float, default=83.4)
ap.add_argument('--yb', type=float, default=84.6); ap.add_argument('--clear', type=float, default=0.1)
a = ap.parse_args()
G = json.load(open(a.geom))
PADY, PADTOP, PADBOT = 82.2, 81.45, 82.95
def px(pin): return 172.5 + (79 - pin) * 0.25
padnet = {int(p[1].split('.')[1]): p[2] for p in G['pads'] if p[1].startswith('J_MEZZ1.') and p[1].split('.')[1].isdigit()}
W = 0.3   # pad-width escape on B.Cu

# ---- direct (north) connections: pin -> (net, path) ; nets are reassigned to the pin
direct = {
    73: ('/DI_36', [[px(73), PADY], [174.0, 81.0], [173.5, 80.5], [172.125, 79.125], [172.125, 78.3]]),
    31: ('/DI_35', [[px(31), PADY], [184.5, 81.0], [184.0, 80.5], [182.625, 79.125], [182.625, 78.3]]),
    33: ('/DI_63', [[px(33), PADY], [184.0, 81.4], [183.2, 80.6]]),
    21: ('/DI_62', [[px(21), PADY], [187.0, 81.35], [187.25, 81.1], [189.2, 81.1]]),
    23: ('/DI_34', [[px(23), PADY], [186.5, 80.9], [186.8, 80.6], [188.9, 80.6]]),
}
keep_pins = {71, 17, 15, 13, 11, 9, 7}
north_di = [p for p in range(1, 80, 2) if padnet.get(p, '').startswith('/DI_')]
lattice_pins = [p for p in north_di if p not in direct and p not in keep_pins]
lattice_pins.sort(key=px)

# ---- choose via rows / x by DP (min sum |dx|) with same-row pitch >= a.pitch
DXA, DXB = 0.3, 1.0
best = None
xs = [px(p) for p in lattice_pins]
cand = {}
for i, x in enumerate(xs):
    cand[i] = [('A', round(x + d * 0.05, 3)) for d in range(-6, 7)] + [('B', round(x + d * 0.05, 3)) for d in range(-20, 21)]
# DP state: (lastA, lastB) -> (cost, choices)
states = {(-1e9, -1e9): (0.0, [])}
for i, x in enumerate(xs):
    ns = {}
    for (la, lb), (c, ch) in states.items():
        for r, xv in cand[i]:
            if r == 'A' and xv < la + a.pitch - 1e-6: continue
            if r == 'B' and xv < lb + a.pitch - 1e-6: continue
            if xv < 175.1 or xv > 187.1: continue
            # B stub (vertical at x) must clear the A vias: checked later globally; here keep A at least 0.55 from this pin's x
            key = (xv if r == 'A' else la, xv if r == 'B' else lb)
            key = (round(key[0], 2), round(key[1], 2))
            nc = c + abs(xv - x) + (0.0 if r == 'B' else 0.0)
            if key not in ns or nc < ns[key][0]: ns[key] = (nc, ch + [(r, xv)])
    # prune
    states = dict(sorted(ns.items(), key=lambda kv: kv[1][0])[:4000])
    if not states: sys.exit('DP failed at pin %d' % lattice_pins[i])
choice = min(states.values(), key=lambda v: v[0])[1]

def okB(xp, Avias):
    return all(abs(xp - ax) >= 0.3 + W / 2 + a.clear for ax in Avias)
Avias = [xv for r, xv in choice if r == 'A']
paths, vias, bad = [], [], []
for p, (r, xv) in zip(lattice_pins, choice):
    xp = px(p); net = padnet[p]
    yv = a.ya if r == 'A' else a.yb
    dx = xv - xp
    if r == 'B' and not okB(xp, Avias): bad.append(p)
    knee = yv - abs(dx)
    pts = [[xp, PADY], [xp, round(knee, 4)], [xv, yv]] if abs(dx) > 1e-6 else [[xp, PADY], [xv, yv]]
    paths.append({'layer': 'B.Cu', 'net': net, 'w': W, 'pts': pts})
    vias.append({'at': [xv, yv], 'net': net, 'd': 0.6, 'drill': 0.3})
for p, (net, pts) in direct.items():
    paths.append({'layer': 'B.Cu', 'net': net, 'w': W, 'pts': pts})

# ---- deletions: DI-net copper of the affected pins/cells in the area (not pin 71 / control / Anhad's new stubs)
anh = {(round(t[1], 3), round(t[2], 3), round(t[3], 3), round(t[4], 3)) for t in json.load(open(a.geom.replace('mz0.json', 'mz_anhad_new_tracks.json')))}
oldnets = {padnet[p] for p in lattice_pins} | {padnet[p] for p in direct} | {n for n, _ in direct.values()}
oldnets -= {padnet[p] for p in keep_pins}
dele = []
def inbox(x, y): return 169.5 <= x <= 188.6 and 79.0 <= y <= 85.0
for t in G['tracks']:
    if t[6] in oldnets and (inbox(t[1], t[2]) or inbox(t[3], t[4])):
        k = (round(t[1], 3), round(t[2], 3), round(t[3], 3), round(t[4], 3))
        if k in anh: continue
        if t[0] == 'F.Cu' and t[6] in ('/DI_63', '/DI_64'): continue   # keep F cell stubs to their vias
        if t[0] == 'B.Cu' and t[6] in ('/DI_36', '/DI_35') and min(t[2], t[4]) < 79.2 and max(t[2], t[4]) <= 80.51: continue  # cell stubs reused
        dele.append(t[7])
for v in G['vias']:
    if v[3] in oldnets and 169.5 <= v[0] <= 188.6 and 82.9 <= v[1] <= 85.0: dele.append(v[4])
# pin net reassignment for direct pins
padnet_spec = [{'ref': 'J_MEZZ1', 'pad': str(p), 'net': n} for p, (n, _) in direct.items() if padnet[p] != n]
json.dump({'delete_uuids': dele, 'padnet': padnet_spec, 'paths': paths, 'vias': vias, 'refill': False}, open(a.out, 'w'), indent=0)
print('lattice', len(lattice_pins), 'vias', [(p, r, xv) for p, (r, xv) in zip(lattice_pins, choice)])
print('B-stub conflicts with A vias:', bad)
print('delete', len(dele), 'pin renames', [(s['pad'], padnet[int(s['pad'])], s['net']) for s in padnet_spec])
