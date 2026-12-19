"""Build an SR-output net permutation: routed legs fix (source via -> net); other SR outputs get the leftover nets
in their current order. usage: sr_perm.py geom.json routed.json [routed2.json ...] -> prints OLD:NEW args"""
import json, sys
G = json.load(open(sys.argv[1]))
box = lambda v: 192 < v[0] < 200 and 208 < v[1] < 229
srv = {(round(v[0], 3), round(v[1], 3)): v[3] for v in G['vias'] if box(v) and v[3].startswith('/RE_N_')}
want = {}
for f in sys.argv[2:]:
    for r in json.load(open(f)):
        if r.get('failed'): continue
        s = tuple(round(c, 3) for c in r['pts'][0]); want[s] = r['label']
fixed = set(want.values())
left_nets = [n for n in sorted(srv.values(), key=lambda n: int(n.split('_')[-1])) if n not in fixed]
left_pos = [p for p in sorted(srv) if p not in want]
# keep nets that already sit at a free position, fill the rest
assign = dict(want)
for p in left_pos:
    if srv[p] not in fixed and srv[p] not in assign.values(): assign[p] = srv[p]
rest = [n for n in left_nets if n not in assign.values()]
for p in left_pos:
    if p not in assign: assign[p] = rest.pop(0)
print(' '.join('%s:%s' % (srv[p], assign[p]) for p in sorted(srv) if srv[p] != assign[p]))
