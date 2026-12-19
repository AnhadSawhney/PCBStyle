"""Remap nets inside a box (pads of REF + copper fully inside the box). Generalises cc_net_swap.py to any permutation.
usage: net_remap.py geom.json out_spec.json out_geom.json REFS x0,y0,x1,y1 OLD:NEW [OLD:NEW ...]
REFS: comma list of footprint refs whose pads are remapped (e.g. U37,U39,U43)."""
import json, sys
G = json.load(open(sys.argv[1])); refs = sys.argv[4].split(','); bx = list(map(float, sys.argv[5].split(',')))
m = dict(p.split(':') for p in sys.argv[6:])
inb = lambda x, y: bx[0] <= x <= bx[2] and bx[1] <= y <= bx[3]
setnet, padnet = [], []
for t in G['tracks']:
    if t[6] in m and inb(t[1], t[2]) and inb(t[3], t[4]): setnet.append({'uuid': t[7], 'net': m[t[6]]}); t[6] = m[t[6]]
for v in G['vias']:
    if v[3] in m and inb(v[0], v[1]): setnet.append({'uuid': v[4], 'net': m[v[3]]}); v[3] = m[v[3]]
seen = set()
for p in G['pads']:
    ref, num = p[1].split('.', 1)
    if ref in refs and p[2] in m:
        if (ref, num) not in seen: padnet.append({'ref': ref, 'pad': num, 'net': m[p[2]]}); seen.add((ref, num))
        p[2] = m[p[2]]
json.dump({'setnet': setnet, 'padnet': padnet, 'refill': False}, open(sys.argv[2], 'w'), indent=0)
json.dump(G, open(sys.argv[3], 'w'))
print('setnet', len(setnet), 'pads', len(padnet))
