"""Swap the nets of pairs of SODIMM DI fanouts (pad + copper inside a box).
usage: cc_net_swap.py geom.json out_spec.json out_geom.json NETA:NETB [NETC:NETD ...]
box: x 158..172, y 186..203 (U28 fanout area)."""
import json, sys
G = json.load(open(sys.argv[1])); pairs = [p.split(':') for p in sys.argv[4:]]
BX = (158, 186, 172, 203.5)
def inb(x, y): return BX[0] <= x <= BX[2] and BX[1] <= y <= BX[3]
m = {}
for a, b in pairs: m[a] = b; m[b] = a
setnet, padnet = [], []
for t in G['tracks']:
    if t[6] in m and inb(t[1], t[2]) and inb(t[3], t[4]): setnet.append({'uuid': t[7], 'net': m[t[6]]}); t[6] = m[t[6]]
for v in G['vias']:
    if v[3] in m and inb(v[0], v[1]): setnet.append({'uuid': v[4], 'net': m[v[3]]}); v[3] = m[v[3]]
for p in G['pads']:
    if p[2] in m and p[1].startswith('U28.'):
        padnet.append({'ref': 'U28', 'pad': p[1].split('.', 1)[1], 'net': m[p[2]]}); p[2] = m[p[2]]
json.dump({'setnet': setnet, 'padnet': padnet, 'refill': False}, open(sys.argv[2], 'w'), indent=0)
json.dump(G, open(sys.argv[3], 'w'))
print('setnet', len(setnet), 'pads', [(q['pad'], q['net']) for q in padnet])
