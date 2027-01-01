"""Command `pools`: one through via per net inside the net's own filled copper, where the zone pools or along the board edge.
Candidates = grid points whose whole ring lies in the own fill, clear of every pad; value = room around the via - distance to the target - too close to the edge.
All nets are solved together (integer program: one via per net, spacing kept, best total)."""
import math, os, uuid
import numpy as np, shapely
from scipy.optimize import Bounds, LinearConstraint, milp
from scipy.sparse import coo_matrix
from scipy.spatial import cKDTree
from shapely.geometry import Point, box
from shapely.ops import unary_union
from . import common as Z


class Pools:
    def __init__(P, B, sp):
        P.B, P.sp = B, sp; g = sp.get; P.layer = Z.layername(B, g('layer', 'F.Cu')); P.r = g('size', .4) / 2; P.h = g('drill', .15) / 2; P.clr = g('clearance', .1); P.hc = g('hole_clearance', .15); P.hh = g('hole_to_hole', .25)
        P.hm = g('hole_to_micro', .25); P.emin = g('edge_min', .4); P.epref = g('edge', .5); P.pg = g('pad_gap', .05); P.step = g('step', .05); P.warn = []
        fl = Z.fills(B, P.layer); pat = g('nets') or ['.']; P.nets = [n for n in sorted(fl) if n and Z.match(pat, n)]; P.fill = fl
        P.old = [v for v in B.of('V') if v.d['vtype'] == 'through' and v.net in P.nets and g('replace', True)]; gone = {v.id for v in P.old}
        P.sag = {}; P.gone = gone; P.back = g('keep_off', ['F.Cu', 'B.Cu']); P.cand = {n: P.points(n, gone) for n in P.nets}

    def target(P, n):
        t = (P.sp.get('targets') or {}).get(n)
        if isinstance(t, str): return [P.B.items[t].at]
        if t: return [tuple(t)]
        q = [p.at for p in P.B.of('P') if p.net == n and P.layer not in p.layers]; return q or None

    def points(P, n, gone, relax=''):
        """[(value, x, y, room, distance to target, distance to edge)] best first"""
        B, g = P.B, P.fill[n]; rows = []
        for m in P.sp.get('margins', [0.0, -.05, -.1, -.15, -.2]):                            # next tries: the ring sticks out of the fill, the neighbour will give way
            a = g.buffer(-(P.r + m)).intersection(B.outline.buffer(-P.emin))
            if m < 0: o = unary_union([f for k, f in P.fill.items() if k != n] or [Point(0, 0)]); a = a.difference(o.buffer(P.r + P.clr + m, 8))
            if a.is_empty: continue
            bad = [box(*q) for q in P.sp.get('avoid', [])]
            for i in B.of('PVG' + ('T' if P.sp.get('tracks') else '')):
                if i.id in gone or i.k == 'G' and not i.d.get('cu'): continue
                own = i.net == n
                if i.k == 'P' and (relax == 'parts' and P.layer not in i.layers or relax == 'own pad' and own): continue
                if i.k == 'P':
                    for l in i.layers: bad.append(i.geom(l).buffer(P.r + (P.pg if own else max(P.clr, P.pg, P.hc + P.h - P.r)) if (l in P.back or not own) else 0))
                    if i.d['hole']: bad.append(i.d['hole'][0].buffer(i.d['hole'][1] + P.hh + P.h))
                elif i.k == 'V':
                    hh = P.hm if i.d['vtype'] == 'micro' else P.hh; bad.append(i.core.buffer(max(i.d['drill'] / 2 + hh + P.h, 0 if own else i.r + P.clr + P.r)))
                elif not own: bad.append(i.geom().buffer(P.r + P.clr))
            for l in B.cu: bad.append(Z.keepouts(B, l, 'vias').buffer(P.r)) if not Z.keepouts(B, l, 'vias').is_empty else None
            a = a.difference(unary_union(bad)); shapely.prepare(a)
            if a.is_empty: continue
            x0, y0, x1, y1 = a.bounds; s = P.step; X, Y = np.meshgrid(np.arange(math.ceil(x0 / s), x1 / s + 1e-9) * s, np.arange(math.ceil(y0 / s), y1 / s + 1e-9) * s); p = np.column_stack([X.ravel(), Y.ravel()]); q = shapely.points(p); k = shapely.intersects(a, q)
            if not k.any(): q = np.array([x.representative_point() for x in Z.parts(a)]); p = shapely.get_coordinates(q); k = np.ones(len(p), bool)
            p, q = p[k], q[k]; room = shapely.distance(q, g.boundary); ed = shapely.distance(q, B.edge); tg = P.target(n); d = cKDTree(tg).query(p)[0] if tg else np.zeros(len(p))
            near = np.clip(1 - (ed - P.epref) / .6, 0, 1) * (ed >= P.epref - 1e-6)                            # along the edge is as good as a pool
            v = P.sp.get('w_room', 4) * np.minimum(room, .45) + P.sp.get('w_edge', .4) * near - P.sp.get('w_target', .12) * d - 6 * np.maximum(0, P.epref - ed) + 20 * m; P.sag[n] = -m
            rows = [(float(v[i]), round(float(p[i][0]), 4), round(float(p[i][1]), 4), float(room[i]), float(d[i]), float(ed[i])) for i in np.argsort(-v, kind='stable')]; break
        keep = []                                                             # spread: no crowd of near copies
        tight = rows and P.sag.get(n, 0) > 0; fp = [(i.net, i.geom(P.layer)) for i in B.of('P') if P.layer in i.layers and i.net != n] if tight else []; w = P.sp.get('width', .1)
        def passes(c):                                                        # a neighbour squeezed between ring and next pad keeps its width
            for k, q in fp:
                if q.distance(c) < P.r + 2 * P.clr + w - 1e-6:
                    L = shapely.shortest_line(c, q)
                    if any(m not in (n, k) and L.intersection(f).length > .01 for m, f in P.fill.items()): return False
            return True
        for r in rows:
            if tight and not passes(Point(r[1:3])): continue
            if all(math.dist(r[1:3], k[1:3]) > .12 for k in keep): keep.append(r)
            if len(keep) >= P.sp.get('candidates', 60): break
        return keep

    def solve(P):
        L = [(n, c) for n in P.nets for c in P.cand[n]]; miss = [n for n in P.nets if not P.cand[n]]; P.warn += ['no legal place in %s' % n + ''.join('; free if %s: (%.2f, %.2f)' % (t, *c[0][1:3]) for k, t in (('parts', 'parts on the other side move'), ('own pad', 'the via may overlap its own pad')) for c in [P.points(n, P.gone, k)] if c) for n in miss]
        if not L: return {}
        xy = np.array([c[1:3] for _, c in L]); sep = max(2 * P.r + P.clr, 2 * P.h + P.hh); I = []; J = []; row = 0; lo = []; hi = []
        for n in P.nets:
            k = [i for i, (m, _) in enumerate(L) if m == n]
            if k: I += [row] * len(k); J += k; lo.append(0); hi.append(1); row += 1
        for i, j in sorted(cKDTree(xy).query_pairs(sep - 1e-6)):
            if L[i][0] != L[j][0]: I += [row, row]; J += [i, j]; lo.append(0); hi.append(1); row += 1
        r = milp(-(np.array([c[0] for _, c in L]) + 100), constraints=LinearConstraint(coo_matrix((np.ones(len(I)), (I, J)), shape=(row, len(L))).tocsr(), lo, hi), integrality=np.ones(len(L)), bounds=Bounds(0, 1), options=dict(time_limit=20))
        if r.x is None: raise SystemExit('no assignment: ' + r.message)
        res = {L[i][0]: L[i][1] for i in np.where(r.x > .5)[0]}; P.warn += ['no via for %s: its places collide with its neighbours' % n for n in P.nets if n not in res and n not in miss]; return res

    def write(P, res):
        for v in P.old: P.B.set_(v.id, None)
        for n, c in res.items(): P.B.add_via(n, c[1:3], 2 * P.r, 2 * P.h)


def run(B, spec, out, kicad=True):
    P = Pools(B, spec); res = P.solve(); show = spec.get('show', 3); o = ['%d nets, %d vias placed; room = via centre to the edge of its own copper' % (len(P.nets), len(res))]
    for n in P.nets:
        c = res.get(n)
        if c: o.append('%-12s (%.3f, %.3f) room %.2f, target %.1f, edge %.2f%s' % (n.split('/')[-1], *c[1:], ''.join('; or (%.2f, %.2f) room %.2f' % k[1:4] for k in P.cand[n][:show] if k != c)))
    o += ['! %s: no pool wide enough, the ring takes %.2f mm from a neighbour (run tangent again with vias=true)' % (n, m) for n, m in P.sag.items() if m > 0 and n in res]
    o += ['! ' + w for w in P.warn]; w = spec.get('write', True)
    if w: P.write(res)
    Z.write(B, out)
    if kicad and w: o += Z.drc_lines(Z.refill(out)); B = Z.model.Board(out)
    return o, lambda png, zoom, ol: Z.picture(B, P.layer, png, region=zoom, outlines=ol, marks=[(c[1], c[2], n.split('_')[-1]) for n, c in res.items()], other=('B.Cu',))
