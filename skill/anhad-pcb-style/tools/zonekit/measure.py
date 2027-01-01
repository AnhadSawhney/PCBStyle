"""Report on a filled layer: pieces per net, dead copper, narrowest path between the anchors of a net, empty spots."""
from collections import defaultdict
import shapely
from shapely.geometry import Point
from shapely.ops import unary_union
from . import common as Z


def layer(B, name, nets, gap, edge, minw, widths=True):
    """returns (lines, dict net -> neck width)"""
    fl = Z.fills(B, name); cop = Z.copper(B, name); o = []; W = {}; an = defaultdict(list)
    for i in B.of('PV'):
        if name in i.layers: an[i.net].append(i)
    dead = []
    for n, g in fl.items():
        for p in Z.parts(g):
            if not any(p.distance(a.geom(name)) < 1e-3 for a in an[n]) and not any(name in t.layers and p.intersects(t.geom(name)) for t in B.of('T') if t.net == n): dead.append((n, p))
    split = []
    for n in sorted(nets):
        g = cop.get(n)
        if g is None: o.append('! %s: no copper' % n); continue
        k = [p for p in Z.parts(g.buffer(5e-4)) if any(p.intersects(a.core) for a in an[n])]
        if len(k) > 1: split.append('%s in %d pieces (%s)' % (n, len(k), ', '.join(Z.at(p.representative_point().coords[0]) for p in k[:4]))); continue
        if widths and len(an[n]) > 1: W[n] = Z.neck(g, [a.geom(name) for a in an[n]])
    ko = Z.keepouts(B, name, 'copperpour'); dom = B.outline.buffer(-edge).difference(ko); allc = unary_union(list(cop.values())); v = Z.voids(dom, cop.values(), gap, minw)
    o.append('copper covers %.0f%% of the usable area; %d dead pieces; %d empty spots' % (100 * allc.intersection(dom).area / dom.area, len(dead), len(v)))
    o += ['! dead copper %s %.3f mm2 at %s' % (n, p.area, Z.at(p.representative_point().coords[0])) for n, p in dead[:8]] + ['! empty spot at %s' % Z.at(c) for a, c in v[:8]] + ['! ' + s for s in split]
    w = sorted(((a[0], n, a[1]) for n, a in W.items() if a[0] is not None), key=lambda t: t[0])
    if w: o.append('narrowest copper per net (mm): ' + ', '.join('%s %.3f%s' % (n.split('/')[-1], x, ' ' + Z.at(c) if c and i < 4 else '') for i, (x, n, c) in enumerate(w)))
    return o, W
