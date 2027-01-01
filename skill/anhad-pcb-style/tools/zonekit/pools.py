"""Command `pools`: one through via per net inside the net's own filled copper, where the zone pools or along the board edge.
Candidates = grid points whose whole ring lies in the own fill, clear of every pad; value = room around the via - distance to the target - too close to the edge.
All nets are solved together (integer program: one via per net, spacing kept, best total)."""
import math, time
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
        P.sag = {}; P.memo = {}; P.pad = {}; P.loose = set(); P.gone = gone; P.back = g('keep_off', ['F.Cu', 'B.Cu']); P.host = {}; P.cand = {n: P.points(n, gone) for n in P.nets}; fo = g('foreign')
        if fo:
            P.nets = sorted(set(P.nets) | {i.net for i in B.of('P') if P.layer in i.layers and Z.match(fo, i.net) and Z.match(pat, i.net)})
            for n in P.nets:
                if Z.match(fo, n) and not P.cand.get(n): P.cand[n] = P.foreign(n)

    def target(P, n):
        t = (P.sp.get('targets') or {}).get(n)
        if isinstance(t, str): return [P.B.items[t].at]
        if t: return [tuple(t)]
        q = [p.at for p in P.B.of('P') if p.net == n and P.layer not in p.layers]; return q or None

    def blocked(P, n, gone, relax):
        """where the via centre of net n may not be: pads, holes, vias, copper graphics, rule areas"""
        if (n, relax) in P.memo: return P.memo[n, relax]
        B = P.B
        bad = [box(*q) for q in P.sp.get('avoid', [])]
        for i in B.of('PVG' + ('T' if P.sp.get('tracks') else '')):
            if i.id in gone or i.k == 'G' and not i.d.get('cu'): continue
            own = i.net == n
            if i.k == 'P' and (relax == 'parts' and P.layer not in i.layers or relax == 'own pad' and own or relax == 'in pad' and own and P.layer in i.layers): continue
            if i.k == 'P':
                for l in i.layers: bad.append(i.geom(l).buffer(P.r + (P.pg if own else max(P.clr, P.pg, P.hc + P.h - P.r)) if (l in P.back or not own) else 0))
                if i.d['hole']: bad.append(i.d['hole'][0].buffer(i.d['hole'][1] + P.hh + P.h))
            elif i.k == 'V':
                hh = P.hm if i.d['vtype'] == 'micro' else P.hh; bad.append(i.core.buffer(max(i.d['drill'] / 2 + hh + P.h, 0 if own else i.r + P.clr + P.r)))
            elif not own: bad.append(i.geom().buffer(P.r + P.clr))
        for l in B.cu: bad.append(Z.keepouts(B, l, 'vias').buffer(P.r)) if not Z.keepouts(B, l, 'vias').is_empty else None
        P.memo[n, relax] = r = unary_union(bad); return r

    def points(P, n, gone, relax='', pool=None, spread=.12):
        """[(value, x, y, room, distance to target, distance to edge)] best first"""
        B, g = P.B, P.fill.get(n, Point(0, 0).buffer(0)) if pool is None else pool; rows = []
        for m in P.sp.get('margins', [0.0, -.05, -.1, -.15, -.2]) if pool is None else [0.0]:                            # next tries: the ring sticks out of the fill, the neighbour will give way
            a = g.buffer(-(P.r + m)).intersection(B.outline.buffer(-P.emin))
            if m < 0: o = unary_union([f for k, f in P.fill.items() if k != n] or [Point(0, 0)]); a = a.difference(o.buffer(P.r + P.clr + m, 8))
            if a.is_empty: continue
            a = a.difference(P.blocked(n, gone, relax)); shapely.prepare(a)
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
            if all(math.dist(r[1:3], k[1:3]) > spread for k in keep): keep.append(r)
            if len(keep) >= P.sp.get('candidates', 60): break
        return keep

    def foreign(P, n, relax=''):
        """places in the pool of another net, for nets whose zone is on another layer. Only where the nearest via that stays is one of its own (else the links of the other layer would cross);
        the host's pads stay joined as they were at every width up to `foreign_neck`"""
        B = P.B; rows = []; stay = [v for v in B.of('V') if v.id not in P.gone and v.d['vtype'] != 'through']; own = [v.at for v in stay if v.net == n]; oth = [v.at for v in stay if v.net != n and Z.match(P.sp['foreign'], v.net)]
        if not own: return rows
        T, O = cKDTree(own), cKDTree(oth or [(1e6, 1e6)])
        for h, f in P.fill.items():
            if h == n: continue
            for g in Z.parts(f):
                for v, x, y, room, d, e in P.points(n, P.gone, relax, g, spread=.2):
                    d = float(T.query((x, y))[0])
                    if d < O.query((x, y))[0]: rows.append((v - 10 - 1.5 * d, x, y, room, d, e, h))
        rows.sort(reverse=True); keep = []; an = {}; ws = np.arange(P.sp.get('width', .1) * .9, P.sp.get('foreign_neck', .25) + .01, .03)
        def groups(h, f, w):
            q = [p.buffer(w / 2 + .01) for p in Z.parts(f.buffer(-w / 2, 4))]; return len({next((i for i, p in enumerate(q) if p.intersects(c)), -k - 1) for k, c in enumerate(an[h])})
        loose = []
        for r in rows[:80]:
            h = r[6]; f = P.fill[h]
            if h not in an: an[h] = [i.core for i in B.of('PV') if i.net == h and P.layer in i.layers and i.id not in P.gone]; an[h, 0] = [groups(h, f, w) for w in ws]
            g = [groups(h, f.difference(Point(r[1:3]).buffer(P.r + P.clr)), w) for w in ws]; P.host[n, r[1], r[2]] = h
            if g == an[h, 0]: keep.append(r[:6])
            elif g[0] == an[h, 0][0] and an[h, 0][-1] > an[h, 0][0] and len(loose) < 6: loose.append((r[0] - 20,) + r[1:6]); P.loose.add((n, r[1], r[2]))   # the host is as narrow as this elsewhere already
            if len(keep) >= 12: break
        return keep + loose

    def in_pad(P, res):
        """nets still without a place take the centre of one of their own pads on this layer, if it is clear of the pads behind, holes and other vias; turned twins get the same pad when both can"""
        B = P.B; todo = [n for n in P.nets if n not in res and P.sp.get('in_pad') and Z.match(P.sp['in_pad'], n)]; C = {}; c0 = B.outline.centroid; mid = (c0.x, c0.y); used = [c[1:3] for c in res.values()]; sep = max(2 * P.r + P.clr, 2 * P.h + P.hh) - 1e-6; room = B.outline.buffer(-P.emin)
        for n in todo:
            bad = P.blocked(n, P.gone, 'in pad'); tg = P.target(n); C[n] = []
            for i in B.of('P'):
                if i.net != n or P.layer not in i.layers: continue
                q = Point(i.at)
                if room.covers(q) and not bad.intersects(q): C[n].append((min((math.dist(i.at, t) for t in tg), default=0) if tg else 0, i.at, i.id, float(B.edge.distance(q)), float(i.geom(P.layer).boundary.distance(q))))
            C[n].sort()
        free = lambda *p: all(math.dist(a, b) >= sep for k, a in enumerate(p) for b in used + list(p[:k]))
        def take(n, c): used.append(c[1]); res[n] = (0.0, *c[1], c[4], c[0], c[3]); P.pad[n] = c[2]
        pairs = sorted((a[0] + b[0], n, m, a, b) for n in todo for m in todo if n < m for a in C[n] for b in C[m] if math.dist((2 * mid[0] - a[1][0], 2 * mid[1] - a[1][1]), b[1]) < .02)
        score = {}                                                            # the twin of a net is the net that shares most turned pads
        for _, n, m, a, b in pairs: score[n, m] = score.get((n, m), 0) + 1
        for _, n, m, a, b in pairs:
            if n not in res and m not in res and score[n, m] == max(v for k, v in score.items() if n in k or m in k) and free(a[1], b[1]): take(n, a); take(m, b)
        for n in todo:
            if n not in res:
                c = next((c for c in C[n] if free(c[1])), None)
                if c: take(n, c)
                else: P.warn.append('%s: no own pad is free for a via either' % n)
        P.warn = [w for w in P.warn if not any(w.startswith(('no legal place in %s;' % n, 'no legal place in %s ' % n)) or w == 'no legal place in %s' % n or w.startswith('no via for %s:' % n) for n in P.pad)]; return res

    def untangle(P, res, sp):
        """a via in a foreign pool may cut the other layer in two: try its other places until the links of that layer (spec of `voronoi`) cross nothing"""
        from . import voronoi as vo
        B = P.B; P.write(res); mine = {v.net: v for v in B.of('V') if v.net in res and v.at == res[v.net][1:3]}; sep = max(2 * P.r + P.clr, 2 * P.h + P.hh); fo = [n for n in res if (n, *res[n][1:3]) in P.host]; secs = P.sp.get('inner_seconds', 35); t0 = time.time()
        def without(n): v = mine[n]; B.set_(v.id, None); c = vo.crossings(B, sp, [v.at]); B.set_(v.id, v); return c
        fo = [n for n in fo if vo.crossings(B, sp, [res[n][1:3]])]; fo.sort(key=without)                                                                        # the one that is to blame first
        for n in fo:
            bad = vo.crossings(B, sp, [res[n][1:3]]); best = (bad, res[n])
            if not bad: continue
            k = P.cand[n]; tight = [c for c in k if (n, *c[1:3]) in P.loose]; far = [c for c in k if c[5] > 1 and c not in tight]; order = far[:4] + [c for c in k if c not in far and c not in tight][:2] + tight[:4]                                                   # away from the edge first: there it blocks the least
            for c in order:
                if c == res[n] or time.time() - t0 > secs or any(math.dist(c[1:3], v.at) < sep - 1e-6 for m, v in mine.items() if m != n): continue
                B.set_(mine[n].id, None); mine[n] = B.add_via(n, c[1:3], 2 * P.r, 2 * P.h); b = vo.crossings(B, sp, [c[1:3]])
                if b < best[0]: best = (b, c)
                if not b: break
            if mine[n].at != tuple(best[1][1:3]): B.set_(mine[n].id, None); mine[n] = B.add_via(n, best[1][1:3], 2 * P.r, 2 * P.h)
            res[n] = best[1]; P.warn += ['%s: %d crossings left on the other layer' % (n, best[0])] if best[0] else []

    def solve(P):
        res = P.assign(); again = [n for n in P.nets if n not in res and P.cand[n] and not any((n, *c[1:3]) in P.host for c in P.cand[n]) and P.sp.get('foreign') and Z.match(P.sp['foreign'], n)]
        if again:                                                             # own places are taken by neighbours
            for n in again: P.cand[n] = P.cand[n] + P.foreign(n)
            P.warn = []; res = P.assign()
        return res

    def assign(P):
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
    P = Pools(B, spec); res = P.in_pad(P.solve()); w = spec.get('write', True); inner = (spec.get('_all') or {}).get('voronoi')
    if w and inner and any((n, *c[1:3]) in P.host for n, c in res.items()): P.untangle(res, {**spec['_all'], **inner})
    elif w: P.write(res)
    show = spec.get('show', 3); o = ['%d nets, %d vias placed; room = via centre to the edge of its own copper' % (len(P.nets), len(res))]
    for n in P.nets:
        c = res.get(n)
        if c: o.append('%-12s (%.3f, %.3f) room %.2f, target %.1f, edge %.2f%s' % (n.split('/')[-1], *c[1:], ''.join('; or (%.2f, %.2f) room %.2f' % k[1:4] for k in P.cand[n][:show] if k != c and n not in P.pad)) + (' | in the pool of ' + P.host[(n, *c[1:3])].split('/')[-1] if (n, *c[1:3]) in P.host else '') + (' | in pad ' + P.pad[n] if n in P.pad else ''))
    o += ['! %s: no pool wide enough, the ring takes %.2f mm from a neighbour (run tangent again with vias=true)' % (n, m) for n, m in P.sag.items() if m > 0 and n in res and (n, *res[n][1:3]) not in P.host]
    o += ['! %s: its via takes the wide way of %s at %s, which keeps only a slot of minimum width there (it has such slots elsewhere)' % (n, P.host[(n, *c[1:3])], Z.at(c[1:3])) for n, c in res.items() if (n, *c[1:3]) in P.loose]
    o += ['! ' + w for w in P.warn]
    Z.write(B, out)
    if kicad and w: o += Z.drc_lines(Z.refill(out)); B = Z.model.Board(out)
    return o, lambda png, zoom, ol: Z.picture(B, P.layer, png, region=zoom, outlines=ol, marks=[(c[1], c[2], n.split('_')[-1]) for n, c in res.items()], other=('B.Cu',))
