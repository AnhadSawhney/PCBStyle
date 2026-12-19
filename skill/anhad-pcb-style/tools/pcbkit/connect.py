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
                    if best is None or d < best[0]: best = (d, a, b, i, j)
            return best
        inT = [False] * n; inT[0] = True
        best = {j: dpair(0, j) for j in range(1, n)}; src = {j: 0 for j in range(1, n)}
        for _ in range(n - 1):
            j = min(best, key=lambda k: best[k][0]); d, a, b, ci, cj = best.pop(j); inT[j] = True
            def near(c, p, n=12):  # the cluster's anchors closest to the other end: alternative (multi-seed) ends
                return sorted(c['anchors'], key=lambda x: math.hypot(x['at'][0] - p[0], x['at'][1] - p[1]))[:n]
            out.append({'net': net, 'a': a, 'b': b, 'dist': round(math.hypot(a['at'][0] - b['at'][0], a['at'][1] - b['at'][1]), 3),
                        'a_all': near(cs[ci], b['at']), 'b_all': near(cs[cj], a['at'])})
            for k in list(best):
                c = dpair(j, k)
                if c[0] < best[k][0]: best[k] = c
    return out


def anchor_at(B, s, layers=None):
    """Resolve an anchor spec to a router anchor {at, layers, kind, ref, net(, pad, d)}.
    s: anchor dict (pad re-attached from 'ref' if needed) | [x, y] (via, else pad, else track end at that point) | 'REF.PAD'.
    layers: optional restriction of the anchor's layers (e.g. a via used from one layer only)."""
    def lim(a):
        if layers: a = dict(a, layers=[l for l in a['layers'] if l in layers])
        return a
    if isinstance(s, dict):
        a = dict(s); a['at'] = tuple(a['at'])
        if a.get('kind') == 'pad' and a.get('ref') and a.get('pad') is None:
            r, n = a['ref'].rsplit('.', 1); a['pad'] = B.pad(r, n)
        if 'net' not in a:
            if a.get('pad') is not None: a['net'] = a['pad']['net']
            else:
                v = [v for v in B.vias if math.hypot(v['at'][0] - a['at'][0], v['at'][1] - a['at'][1]) < 0.01]
                a['net'] = v[0]['net'] if v else None
        return lim(a)
    if isinstance(s, str):
        r, n = s.rsplit('.', 1); p = B.pad(r, n)
        if p is None: raise ValueError('no pad %s' % s)
        return lim({'at': (p['x'], p['y']), 'layers': p['layers'], 'kind': 'pad', 'ref': s, 'pad': p, 'net': p['net']})
    x, y = float(s[0]), float(s[1])
    for v in B.vias:
        if math.hypot(v['at'][0] - x, v['at'][1] - y) < 0.01:
            return lim({'at': tuple(v['at']), 'layers': v['layers'], 'kind': 'via', 'ref': v['uuid'], 'd': v['d'], 'net': v['net']})
    P = Point(x, y)
    for p in B.pads:
        if abs(p['x'] - x) < 3 and abs(p['y'] - y) < 3 and p.get('poly') and Polygon(p['poly']).buffer(1e-3).contains(P):
            return lim({'at': (p['x'], p['y']), 'layers': p['layers'], 'kind': 'pad', 'ref': '%s.%s' % (p['ref'], p['num']), 'pad': p, 'net': p['net']})
    for t in B.tracks:
        for q in (t['a'], t['b']):
            if math.hypot(q[0] - x, q[1] - y) < 0.01:
                return lim({'at': tuple(q), 'layers': [t['layer']], 'kind': 'track_end', 'ref': t['uuid'], 'w': t['w'], 'net': t['net']})
    raise ValueError('nothing to connect to at (%.3f, %.3f)' % (x, y))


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
        json.dump([{'net': r['net'], 'dist': r['dist'], 'a': clean(r['a']), 'b': clean(r['b']),
                    'a_all': [clean(x) for x in r['a_all']], 'b_all': [clean(x) for x in r['b_all']]} for r in R], open(a.json, 'w'), indent=1)
    return 0
