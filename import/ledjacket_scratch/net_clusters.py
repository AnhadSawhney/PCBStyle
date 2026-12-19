"""Connectivity clusters of nets (tracks, vias, pads; zones ignored).
usage: net_clusters.py geom.json NETREGEX [out.json]
prints each net with >1 cluster: cluster -> its through-via centres (and pads)"""
import json, sys, re
from shapely.geometry import Point, Polygon, LineString
G = json.load(open(sys.argv[1])); pat = re.compile(sys.argv[2])
nets = sorted({t[6] for t in G['tracks']} | {v[3] for v in G['vias']} | {p[2] for p in G['pads']})
out = {}
for net in nets:
    if not net or not pat.search(net): continue
    items = []  # (kind, layers, geom, info)
    for t in G['tracks']:
        if t[6] == net: items.append(('t', {t[0]}, LineString([(t[1], t[2]), (t[3], t[4])]).buffer(t[5] / 2), None))
    for v in G['vias']:
        if v[3] == net: items.append(('v', None, Point(v[0], v[1]).buffer(v[2] / 2), [v[0], v[1]]))
    for p in G['pads']:
        if p[2] == net:
            cx = sum(q[0] for q in p[3]) / len(p[3]); cy = sum(q[1] for q in p[3]) / len(p[3])
            items.append(('p', None if p[4] else {p[0]}, Polygon(p[3]).buffer(0), [round(cx, 3), round(cy, 3), p[1], p[0]]))
    par = list(range(len(items)))
    def f(i):
        while par[i] != i: par[i] = par[par[i]]; i = par[i]
        return i
    for i in range(len(items)):
        for k in range(i + 1, len(items)):
            li, lk = items[i][1], items[k][1]
            if li is not None and lk is not None and not (li & lk): continue
            if items[i][2].intersects(items[k][2]): par[f(i)] = f(k)
    cl = {}
    for i, it in enumerate(items): cl.setdefault(f(i), []).append(it)
    if len(cl) > 1:
        out[net] = [{'vias': [it[3] for it in c if it[0] == 'v'], 'pads': [it[3] for it in c if it[0] == 'p']} for c in cl.values()]
for n, cs in out.items():
    print(n)
    for c in cs: print('   vias', c['vias'], 'pads', [p[2] for p in c['pads']])
if len(sys.argv) > 3: json.dump(out, open(sys.argv[3], 'w'), indent=1)
