"""Connectivity + ratsnest from board copper (pads, vias, tracks, zone fills), pure Python.

clusters(B, net) -> list of clusters, each {'items': [...], 'anchors': [{at, layers, kind, ref, pad}]}
ratsnest(B, nets=None, regex=None, zones=True) -> [{net, a: anchor, b: anchor, dist}]  (MST between clusters, closest anchors)
Anchors are where a router may start/end: pad centres, via centres, free track ends."""
import math, re
from shapely.geometry import LineString, Point, Polygon
from shapely.strtree import STRtree


class UF:
    def __init__(self, n): self.p = list(range(n))
    def f(self, x):
        while self.p[x] != x:
            self.p[x] = self.p[self.p[x]]; x = self.p[x]
        return x
    def u(self, a, b): self.p[self.f(a)] = self.f(b)


def _items(B, net, zones=True):
    it = []  # (kind, layers, geom_by_layer fn, anchor or None, ref)
    for p in B.pads:
        if p['net'] == net:
            g = Polygon(p['poly']).buffer(0)
            it.append(('pad', p['layers'], g, {'at': (p['x'], p['y']), 'layers': p['layers'], 'kind': 'pad', 'ref': '%s.%s' % (p['ref'], p['num']), 'pad': p}))
    for v in B.vias:
        if v['net'] == net:
            it.append(('via', v['layers'], Point(v['at']).buffer(v['d'] / 2, 8), {'at': tuple(v['at']), 'layers': v['layers'], 'kind': 'via', 'ref': v['uuid'], 'd': v['d']}))
    for t in B.tracks:
        if t['net'] == net:
            g = LineString([t['a'], t['b']]).buffer(t['w'] / 2, 4) if t['a'] != t['b'] else Point(t['a']).buffer(t['w'] / 2)
            it.append(('track', [t['layer']], g, {'at': tuple(t['a']), 'b': tuple(t['b']), 'layers': [t['layer']], 'kind': 'track', 'ref': t['uuid'], 'w': t['w']}))
    if zones:
        for z in B.zones:
            if z['net'] != net or z['keepout']: continue
            for l, polys in z['fills'].items():
                for poly in polys:
                    if len(poly) >= 3:
                        it.append(('zone', [l], Polygon(poly).buffer(0), None))
    return it


def clusters(B, net, zones=True):
    it = _items(B, net, zones)
    if not it: return []
    uf = UF(len(it))
    bylayer = {}
    for k, x in enumerate(it):
        for l in x[1]: bylayer.setdefault(l, []).append(k)
    for l, ks in bylayer.items():
        geoms = [it[k][2] for k in ks]
        tr = STRtree(geoms)
        for a_i, k in enumerate(ks):
            for b_i in tr.query(geoms[a_i]):
                kb = ks[b_i]
                if kb > k and geoms[a_i].intersects(geoms[b_i]): uf.u(k, kb)
    groups = {}
    for k in range(len(it)): groups.setdefault(uf.f(k), []).append(k)
    out = []
    for ks in groups.values():
        anchors = []
        ends = {}
        for k in ks:
            a = it[k][3]
            if a is None: continue
            if a['kind'] == 'track':
                for pt in (a['at'], a['b']):
                    key = (round(pt[0], 3), round(pt[1], 3), a['layers'][0]); ends[key] = ends.get(key, 0) + 1
            else:
                anchors.append(a)
        # free track ends (touching nothing else in the cluster) are anchors too
        for (x, y, l), n in ends.items():
            if n == 1 and not any(math.hypot(a['at'][0] - x, a['at'][1] - y) < 0.01 for a in anchors):
                anchors.append({'at': (x, y), 'layers': [l], 'kind': 'track_end', 'ref': None})
        has_zone = any(it[k][0] == 'zone' for k in ks)
        if anchors:
            out.append({'items': [it[k] for k in ks], 'anchors': anchors, 'zone': has_zone})
    return out


def ratsnest(B, nets=None, regex=None, zones=True, skip_zone_nets=False, prefer_vias=False):
    rx = re.compile(regex) if regex else None
    todo = sorted(nets) if nets else sorted(B.nets)
    out = []
    for net in todo:
        if rx and not rx.search(net): continue
        if not net or net.startswith('unconnected-') or net.startswith('Net-(') and False: continue
        cs = clusters(B, net, zones)
        if len(cs) < 2: continue
        if skip_zone_nets and any(c['zone'] for c in cs): continue
        # Prim MST on clusters with closest-anchor distance
        n = len(cs)
        def dpair(i, j):
            best = None
            def pen(c, a):  # prefer existing through-vias of a cluster as route ends (route via-to-via)
                return 1000.0 if prefer_vias and a['kind'] != 'via' and any(x['kind'] == 'via' for x in c['anchors']) else 0.0
            for a in cs[i]['anchors']:
                for b in cs[j]['anchors']:
                    d = math.hypot(a['at'][0] - b['at'][0], a['at'][1] - b['at'][1]) + pen(cs[i], a) + pen(cs[j], b)
                    if best is None or d < best[0]: best = (d, a, b)
            return best
        inT = [False] * n; inT[0] = True
        best = {j: dpair(0, j) for j in range(1, n)}; src = {j: 0 for j in range(1, n)}
        for _ in range(n - 1):
            j = min(best, key=lambda k: best[k][0]); d, a, b = best.pop(j); inT[j] = True
            out.append({'net': net, 'a': a, 'b': b, 'dist': round(math.hypot(a['at'][0] - b['at'][0], a['at'][1] - b['at'][1]), 3)})
            for k in list(best):
                c = dpair(j, k)
                if c[0] < best[k][0]: best[k] = c
    return out


def _anchor_str(a):
    return '%s %s (%.3f,%.3f) %s' % (a['kind'], a['ref'] or '', a['at'][0], a['at'][1], ','.join(a['layers']) if len(a['layers']) < 3 else 'all')


def cli(argv):
    import argparse, json
    from .board import Board
    ap = argparse.ArgumentParser(prog='pcbtool ratsnest', description='unrouted connections (cluster MST) from copper connectivity')
    ap.add_argument('board'); ap.add_argument('--nets', help='regex of nets'); ap.add_argument('--json')
    ap.add_argument('--no-zones', action='store_true', help='ignore zone fills for connectivity')
    ap.add_argument('--skip-zone-nets', action='store_true', help='skip nets that have zones (power/GND)')
    ap.add_argument('--prefer-vias', action='store_true', help='end connections on existing through-vias of a cluster instead of its pads')
    a = ap.parse_args(argv)
    B = Board.load(a.board)
    R = ratsnest(B, regex=a.nets, zones=not a.no_zones, skip_zone_nets=a.skip_zone_nets, prefer_vias=a.prefer_vias)
    for r in R:
        print('%-28s %7.2f mm  %s  ->  %s' % (r['net'], r['dist'], _anchor_str(r['a']), _anchor_str(r['b'])))
    print('connections', len(R), 'nets', len({r['net'] for r in R}))
    if a.json:
        def clean(x): return {k: v for k, v in x.items() if k != 'pad'}
        json.dump([{'net': r['net'], 'dist': r['dist'], 'a': clean(r['a']), 'b': clean(r['b'])} for r in R], open(a.json, 'w'), indent=1)
    return 0
