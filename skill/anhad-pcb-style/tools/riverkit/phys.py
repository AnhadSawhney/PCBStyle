"""Physical (net-agnostic) clustering of copper in a board dump: pads, vias and tracks that touch form one cluster,
whatever their net names say.  phys(d, skip) -> list of clusters, each a list of (kind, layer, geom, obj).
skip(net) -> True leaves that net out; default = nets that own a zone (planes/pours) and the empty net.
CLI: phys.py dump.json  -> clusters holding more than one net name (shorts, or pins waiting for reassignment)."""
import json, sys, collections, re
from shapely.geometry import Point, LineString, Polygon
from shapely.strtree import STRtree
def zone_nets(d): return {z['net'] for z in d.get('zones', [])} | {''}
def phys(d, skip=None):
    if skip is None:
        zn = zone_nets(d); skip = lambda n: n in zn
    its = []
    for p in d['pads']:
        if skip(p['net']): continue
        for lay, polys in p['poly'].items():
            if polys: its.append(('pad', lay, Polygon(polys[0]).buffer(0), p))
    for v in d['vias']:
        if skip(v['net']): continue
        its.append(('via', '*', Point(v['x'], v['y']).buffer(v['d'] / 2), v))
    for t in d['tracks']:
        if skip(t['net']): continue
        its.append(('trk', t['layer'], LineString([(t['x1'], t['y1']), (t['x2'], t['y2'])]).buffer(t['w'] / 2 * 0.98), t))
    geoms = [i[2] for i in its]; tree = STRtree(geoms)
    par = list(range(len(its)))
    def find(a):
        while par[a] != a: par[a] = par[par[a]]; a = par[a]
        return a
    for i, g in enumerate(geoms):
        for j in tree.query(g):
            if j <= i: continue
            li, lj = its[i][1], its[j][1]
            if (li == lj or li == '*' or lj == '*') and g.intersects(geoms[j]): par[find(i)] = find(int(j))
    cl = collections.defaultdict(list)
    for i in range(len(its)): cl[find(i)].append(its[i])
    return list(cl.values())
if __name__ == '__main__':
    d = json.load(open(sys.argv[1]))
    for c in phys(d):
        nets = collections.Counter(x[3]['net'] for x in c)
        if len(nets) > 1:
            pads = [f"{x[3]['ref']}.{x[3]['num']}:{x[3]['net']}" for x in c if x[0] == 'pad']
            vias = [(round(x[3]['x'], 2), round(x[3]['y'], 2), x[3]['net']) for x in c if x[0] == 'via']
            print('MIXED', dict(nets), 'pads', pads, 'vias', vias)
