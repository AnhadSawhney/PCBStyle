"""Merge pcb_add spec paths/vias into a geometry dump (for previews). usage: spec_merge.py geom.json out.json spec1.json [spec2.json ...]"""
import json, sys
G = json.load(open(sys.argv[1]))
for s in sys.argv[3:]:
    S = json.load(open(s))
    for p in S.get('paths', []):
        for a, b in zip(p['pts'], p['pts'][1:]):
            G['tracks'].append([p['layer'], a[0], a[1], b[0], b[1], p['w'], p['net'], 'new'])
    for v in S.get('vias', []):
        G['vias'].append([v['at'][0], v['at'][1], v.get('d', 0.6), v['net'], 'new'])
json.dump(G, open(sys.argv[2], 'w'))
