"""Clearance-check a pcb_add spec against a geometry dump (and against itself).
usage: check_spec.py geom.json spec.json [--clear 0.2] [--edge 0.3]"""
import json, sys, argparse
from shapely.geometry import LineString, Point, Polygon
from shapely.strtree import STRtree
ap = argparse.ArgumentParser(); ap.add_argument('geom'); ap.add_argument('spec')
ap.add_argument('--clear', type=float, default=0.2); ap.add_argument('--edge', type=float, default=0.3)
a = ap.parse_args()
G = json.load(open(a.geom)); S = json.load(open(a.spec))
DEL = set(S.get('delete_uuids', []))
G['tracks'] = [t for t in G['tracks'] if len(t) < 8 or t[7] not in DEL]
G['vias'] = [v for v in G['vias'] if len(v) < 5 or v[4] not in DEL]
PN = {s['ref'] + '.' + s['pad']: s['net'] for s in S.get('padnet', [])}
for p in G['pads']:
    if p[1] in PN: p[2] = PN[p[1]]
obs = {}  # layer -> list of (geom, net, label)
def add(layer, g, net, lab): obs.setdefault(layer, []).append((g, net, lab))
LAY = ['F.Cu', 'In1.Cu', 'In2.Cu', 'In3.Cu', 'In4.Cu', 'B.Cu']
for t in G['tracks']: add(t[0], LineString([(t[1], t[2]), (t[3], t[4])]).buffer(t[5] / 2), t[6], 'trk')
for v in G['vias']:
    for l in LAY: add(l, Point(v[0], v[1]).buffer(v[2] / 2), v[3], 'via')
for p in G['pads']:
    g = Polygon(p[3]).buffer(0)
    if p[4]:
        if p[0] == 'F.Cu':
            for l in LAY: add(l, g, p[2], 'pad ' + p[1])
    else: add(p[0], g, p[2], 'pad ' + p[1])
edges = [LineString([(e[0], e[1]), (e[2], e[3])]) for e in G['edges']]
new = []
for p in S.get('paths', []):
    for u, v in zip(p['pts'], p['pts'][1:]):
        new.append((p['layer'], LineString([u, v]), p['w'], p['net']))
for v in S.get('vias', []):
    for l in LAY:
        c = Point(*v['at']); new.append((l, LineString([v['at'], [v['at'][0] + 1e-4, v['at'][1]]]), v.get('d', 0.6), v['net']))
trees = {l: STRtree([o[0] for o in obs.get(l, [])]) for l in LAY}
nbad = 0
for l, ln, w, net in new:
    g = ln.buffer(w / 2 + a.clear - 1e-4)
    for i in trees[l].query(g):
        o = obs[l][i]
        if o[1] != net and o[1] != '' and g.intersects(o[0]) or (o[1] == '' and g.intersects(o[0])):
            nbad += 1; c = ln.interpolate(0.5, normalized=True)
            print('CLASH', net, l, 'near (%.2f,%.2f)' % (c.x, c.y), 'with', o[1], o[2])
    for e in edges:
        if ln.distance(e) < w / 2 + a.edge: nbad += 1; print('EDGE', net, l, ln.coords[0])
for i in range(len(new)):
    for k in range(i + 1, len(new)):
        A, B = new[i], new[k]
        if A[0] == B[0] and A[3] != B[3] and A[1].distance(B[1]) < (A[2] + B[2]) / 2 + a.clear - 1e-4:
            nbad += 1; c = A[1].interpolate(0.5, normalized=True)
            print('SELF', A[3], B[3], A[0], 'near (%.2f,%.2f)' % (c.x, c.y), 'd=%.3f' % A[1].distance(B[1]))
print('violations', nbad)
