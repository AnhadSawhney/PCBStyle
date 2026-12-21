"""Via-to-via spans.  When every via is a through via, the tracks between two vias / plated pads (a "span") can sit on any
inner layer without changing connectivity.  This splits a layer's tracks into spans and tests which other inner layers each
span fits on (track-to-track clearance only: vias and plated pads are the same on every inner layer, zones refill).
usage: spans.py dump.json LAYER [-v] [--clr 0.127]
import: inner(d) -> inner layer names;  spans(d, layer, layers=None, clr=None) -> [dict(net, uuids, L, bbox, fits={layer: [blocking nets]})]"""
import json, sys, collections
from shapely.geometry import LineString, Point
from shapely.strtree import STRtree
CLR = 0.127
def inner(d): return list(d['layers'][1:-1])
def clearance(d, clr=None): return clr if clr is not None else (d.get('rules', {}).get('min_clr') or CLR)
def spans(d, layer, layers=None, clr=None):
    layers = layers or inner(d); clr = clearance(d, clr)
    ts = [t for t in d['tracks'] if t['layer'] == layer]
    geo = [LineString([(t['x1'], t['y1']), (t['x2'], t['y2'])]) for t in ts]
    term = collections.defaultdict(list)          # net -> terminal points (vias, PTH pads)
    for v in d['vias']: term[v['net']].append((v['x'], v['y']))
    for p in d['pads']:
        if p.get('drill') or p.get('pth') or len(p.get('layers', [])) > 2: term[p['net']].append((p['x'], p['y']))
    key = lambda x, y: (round(x * 200), round(y * 200))
    tk = {n: {key(*q) for q in pts} for n, pts in term.items()}
    par = {}
    def f(a):
        par.setdefault(a, a)
        while par[a] != a: par[a] = par[par[a]]; a = par[a]
        return a
    # union track i with node keys of its two ends unless the end is a terminal
    for i, t in enumerate(ts):
        for (x, y) in ((t['x1'], t['y1']), (t['x2'], t['y2'])):
            k = key(x, y)
            if k in tk.get(t['net'], ()): continue
            par[f(('t', i))] = f(('n', t['net'], k))
    # T-junctions: an end landing mid-segment of another track of the same net
    tree = STRtree(geo)
    for i, t in enumerate(ts):
        for (x, y) in ((t['x1'], t['y1']), (t['x2'], t['y2'])):
            if key(x, y) in tk.get(t['net'], ()): continue
            for j in tree.query(Point(x, y).buffer(0.02)):
                if j != i and ts[j]['net'] == t['net'] and geo[j].distance(Point(x, y)) < 0.01: par[f(('t', i))] = f(('t', j))
    gs = collections.defaultdict(list)
    for i in range(len(ts)): gs[f(('t', i))].append(i)
    other = {}
    for o in layers:
        ot = [t for t in d['tracks'] if t['layer'] == o]
        og = [LineString([(t['x1'], t['y1']), (t['x2'], t['y2'])]) for t in ot]
        other[o] = (ot, og, STRtree(og) if og else None)
    out = []
    for g in gs.values():
        xs = [v for i in g for v in (ts[i]['x1'], ts[i]['x2'])]; ys = [v for i in g for v in (ts[i]['y1'], ts[i]['y2'])]
        fits = {}
        for o in layers:
            if o == layer: continue
            ot, og, tr = other[o]; bad = set()
            if tr is not None:
                for i in g:
                    for j in tr.query(geo[i].buffer(1.0)):
                        if ot[j]['net'] != ts[i]['net'] and og[j].distance(geo[i]) < (ts[i]['w'] + ot[j]['w']) / 2 + clr - 1e-6: bad.add(ot[j]['net'])
            fits[o] = sorted(bad)
        out.append({'net': ts[g[0]]['net'], 'uuids': [ts[i]['uuid'] for i in g], 'L': sum(geo[i].length for i in g), 'bbox': (min(xs), min(ys), max(xs), max(ys)), 'fits': fits})
    return out
if __name__ == '__main__':
    a = sys.argv[1:]
    if len(a) < 2: raise SystemExit(__doc__)
    d = json.load(open(a[0])); layer = a[1]; clr = float(a[a.index('--clr') + 1]) if '--clr' in a else None
    sp = spans(d, layer, clr=clr); tot = collections.Counter()
    for s in sorted(sp, key=lambda s: (s['net'], s['bbox'][0])):
        ok = [o for o, b in s['fits'].items() if not b]
        tot[tuple(ok)] += s['L']
        if '-v' in a: print('%-22s L=%6.1f (%.1f,%.1f)-(%.1f,%.1f) n=%d fits %s' % (s['net'], s['L'], *s['bbox'], len(s['uuids']), ok))
    print(len(sp), 'spans, total', round(sum(s['L'] for s in sp), 1), 'mm; length by set of other layers it fits on:'); print({k: round(v, 1) for k, v in tot.items()})
