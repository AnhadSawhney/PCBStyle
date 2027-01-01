"""zonekit on synthetic boards: staggered pad grid at 2.6 x 2.2 mm (slanted column nets, island pads), via grid for the inner layer. No KiCad and no fixture needed."""
import itertools, json, math, os, sys
import pytest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
shapely = pytest.importorskip('shapely'); pytest.importorskip('numba'); pytest.importorskip('scipy'); pytest.importorskip('skimage')
import numpy as np
from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import unary_union
from zonekit import common as Z, outline, pools, tangent, voronoi

W, H = 20, 16
HEAD = '(kicad_pcb\n\t(version 20260206)\n\t(generator "pcbnew")\n\t(generator_version "10.0")\n\t(general\n\t\t(thickness 0.8)\n\t)\n\t(paper "A4")\n\t(layers\n\t\t(0 "F.Cu" signal)\n\t\t(4 "In1.Cu" signal)\n\t\t(6 "In2.Cu" signal)\n\t\t(2 "B.Cu" signal)\n\t\t(25 "Edge.Cuts" user)\n\t\t(39 "User.1" user)\n\t)\n\t(setup\n\t)\n'
_n = itertools.count(1)


def uid(): return '%08d-0000-4000-8000-000000000000' % next(_n)


def pad(ref, x, y, net, w=.8, h=.8, r=.2):
    return '\t(footprint "t:P"\n\t\t(layer "F.Cu")\n\t\t(uuid "%s")\n\t\t(at %g %g)\n\t\t(property "Reference" "%s"\n\t\t\t(at 0 0 0)\n\t\t\t(layer "F.Fab")\n\t\t\t(uuid "%s")\n\t\t)\n\t\t(pad "1" smd roundrect\n\t\t\t(at 0 0)\n\t\t\t(size %g %g)\n\t\t\t(layers "F.Cu" "F.Mask")\n\t\t\t(roundrect_rratio %g)\n\t\t\t(net "%s")\n\t\t\t(uuid "%s")\n\t\t)\n\t)\n' % (uid(), x, y, ref, uid(), w, h, r / min(w, h), net, uid())


def line(kind, a, b, layer, net=None): return '\t(%s\n\t\t(start %.4f %.4f)\n\t\t(end %.4f %.4f)\n\t\t%s\n\t\t(layer "%s")\n%s\t\t(uuid "%s")\n\t)\n' % (kind, *a, *b, '(width 0.1)' if kind == 'segment' else '(stroke\n\t\t\t(width 0.05)\n\t\t\t(type default)\n\t\t)', layer, '\t\t(net "%s")\n' % net if net else '', uid())


def board(tmp, body, name='b'):
    f = tmp / (name + '.kicad_pcb'); f.write_text(HEAD + body + '\t(gr_rect\n\t\t(start 0 0)\n\t\t(end %g %g)\n\t\t(stroke\n\t\t\t(width 0.05)\n\t\t\t(type default)\n\t\t)\n\t\t(fill no)\n\t\t(layer "Edge.Cuts")\n\t\t(uuid "%s")\n\t)\n)\n' % (W, H, uid())); (tmp / (name + '.kicad_pro')).write_text('{}'); return Z.model.Board(str(f))


COL = {'/C%d' % c: [(2.6 + 2.6 * c + .5 * r, 2.5 + 2.2 * r) for r in range(6)] for c in range(6)}


def grid(lines):
    """column nets /C0.. slanted to the right, an island pad /S.. between two columns in every other row"""
    o = ''.join(pad('%s%d' % (n[1:], r), x, y, n) for n, P in COL.items() for r, (x, y) in enumerate(P))
    o += ''.join(pad('S%d%d' % (c, r), 2.6 + 2.6 * c + .5 * r + 1.3, 2.5 + 2.2 * r, '/S%d' % r, .5, .5, .1) for c in range(5) for r in (1, 3))
    if lines == 'tracks': o += ''.join(line('segment', a, b, 'F.Cu', n) for n, P in COL.items() for a, b in zip(P, P[1:]))
    if lines == 'layer': o += ''.join(line('gr_line', a, b, 'User.1') for P in COL.values() for a, b in zip(P, P[1:]))
    return o


def solve(tmp, how, body=None, cols=None, **k):
    B = board(tmp, body or grid(how)); sp = {'layer': 'F.Cu', 'gap': .15, 'width': .15, 'edge': .3, 'lines': {'tracks': True} if how == 'tracks' else {'layer': 'User.1'} if how == 'layer' else {'json': str(tmp / 'l.json')}, **k}
    (tmp / 'l.json').write_text(json.dumps({n: [P] for n, P in (cols or COL).items()})); return B, tangent.Tangent(B, sp)


def copper(T):
    """net -> area a filler would leave: higher zones first, the gap around them and around foreign pads"""
    out = {}; done = []; tr = [(s.name.get(a, a), LineString(tangent.bow(p) if len(p) == 3 else p).buffer(T.w / 2)) for s in T.parts for a, p in s.trk]
    for net, q, l, a in sorted(T.zones(), key=lambda z: z[2]):
        g = q.intersection(T.dom).difference(unary_union([p.geom(T.layer).buffer(T.g) for p in T.pads if p.net != net] + [d.buffer(T.g - 2e-3) for d in done] + [t.buffer(T.g) for m, t in tr if m != net])); done.append(g); out[net] = unary_union([out.get(net, Polygon()), g])
    return out


@pytest.mark.parametrize('how', ['json', 'tracks', 'layer'])
def test_tangent_covers_and_connects(tmp_path, how):
    B, T = solve(tmp_path, how); assert not T.warn, T.warn
    C = copper(T); assert set(COL) <= set(C)
    for n in COL:
        g = max(Z.parts(C[n].buffer(-.06)), key=lambda p: p.area); assert all(g.buffer(.07).contains(Point(p.at)) for p in T.pads if p.net == n), n      # one piece, wide enough everywhere
    for p in T.pads: assert all(p.geom('F.Cu').distance(g) > T.g - 5e-3 for n, g in C.items() if n != p.net)
    free = T.dom.difference(unary_union([p.geom('F.Cu').buffer(T.g) for p in T.pads])); assert unary_union(list(C.values())).area > .75 * free.area


def test_tangent_strings_touch_the_offset_circles(tmp_path):
    B, T = solve(tmp_path, 'json'); n = 0
    for x in T.parts[0].str:
        for w in x['wraps']:
            p = w['p']; assert abs(math.dist(p, w['c']) - w['r']) < 1e-6; n += 1
            if w['pad'] != '#edge': k = B.items[w['pad']]; assert abs(k.geom('F.Cu').distance(Point(p)) - w['off']) < .01                       # offset counted from the rounded pad
    assert n > 3


def test_tangent_write_and_rerun_replace(tmp_path):
    B, T = solve(tmp_path, 'json'); T.apply(); k = len(B.of('Z')); Z.write(B, str(tmp_path / 'o.kicad_pcb')); C = Z.model.Board(str(tmp_path / 'o.kicad_pcb')); assert len(C.of('Z')) == k >= 6
    assert len({z.d['prio'] for z in C.of('Z')}) == k and all(z.d['smooth'] == 'fillet' for z in C.of('Z'))
    T2 = tangent.Tangent(C, T.spec); assert T2.apply()[0] == k; assert len(C.of('Z')) == k


def test_pools_places_legal_vias(tmp_path):
    B, T = solve(tmp_path, 'json'); T.apply(); C = copper(T)
    for n in COL: z = next(z for z in B.of('Z') if z.net == n); z.d['fills'] = {'F.Cu': [list(p.exterior.coords) for p in Z.parts(C[n])]}
    P = pools.Pools(B, {'nets': '/C\\d', 'hole_to_hole': .25}); r = P.solve(); assert set(r) == set(COL), P.warn
    c = {n: Point(v[1:3]).buffer(.2) for n, v in r.items()}
    for n, v in c.items():
        assert B.outline.exterior.distance(v) > .19 and all(p.geom('F.Cu').distance(v) > .04 for p in B.of('P'))
        if P.sag.get(n, 0) <= 0: assert C[n].buffer(.01).covers(v)
    P.write(r); assert len(B.of('V')) == 6


def vias(tmp, nets, other=()):
    B = board(tmp, '', 'v')
    for n, P in nets.items():
        for p in P: B.add_via(n, p, .4, .2)
    for p in other: B.add_via('/X', p, .4, .2)
    return B


NET = {'/A': [(3, 3), (9, 4), (16, 3)], '/B': [(3, 7), (10, 8), (17, 7)], '/D': [(4, 13), (10, 12.5), (16, 13)]}


def regions(V): return {n: unary_union(ps) for n, ps in V.poly.items()}


def test_voronoi_divides_the_layer(tmp_path):
    B = vias(tmp_path, NET, [(6, 5), (13, 10)]); V = voronoi.Vor(B, {'nets': '/[ABD]', 'gap': .15, 'neck': .3}); assert not V.warn
    R = regions(V); assert set(R) == set(NET)
    for n, ps in V.poly.items(): assert len(ps) == 1 and all(ps[0].contains(Point(p)) for p in NET[n])
    for k, n in enumerate(V.order): R[n] = R[n].difference(unary_union([R[m].buffer(.15) for m in V.order[:k]]))                  # the higher zone draws the border
    for a, b in itertools.combinations(R, 2): assert R[a].distance(R[b]) > .15 - 1e-3
    assert unary_union(list(R.values())).area > .93 * V.dom.area and all(h in NET for h in V.host.values()) and min(V.W.values()) > .3


def test_voronoi_links_a_split_net(tmp_path):
    N = {'/A': [(2, 8), (18, 8)], '/B': [(10, 5), (10, 2)], '/D': [(10, 11), (10, 14)]}; V = voronoi.Vor(vias(tmp_path, N), {'nets': '/[ABD]'})
    assert '/A' in V.use and V.note and len(V.poly['/A']) == 1 and all(V.poly['/A'][0].contains(Point(p)) for p in N['/A'])


def test_voronoi_goes_round(tmp_path):
    N = {'/A': [(2, 8), (18, 8)], '/B': [(10, 3), (10, 13)]}; V = voronoi.Vor(vias(tmp_path, N), {'nets': '/[AB]'}); assert not V.warn                       # straight lines would cross
    a, b = (unary_union(V.link[n]) for n in ('/A', '/B')); assert not a.intersects(b) and all(len(p) == 1 for p in V.poly.values())


def test_voronoi_write(tmp_path):
    V = voronoi.Vor(vias(tmp_path, NET), {'nets': '/[ABD]'}); V.apply(); o = str(tmp_path / 'w.kicad_pcb'); Z.write(V.B, o); C = Z.model.Board(o); assert len(C.of('Z')) == 3 and all(list(z.layers) == ['In1.Cu'] for z in C.of('Z'))


def test_voronoi_twin_links(tmp_path):
    N = {'/A': [(2, 7), (9, 7), (9, 3)], '/B': [(18, 9), (11, 9), (11, 13)]}; V = voronoi.Vor(vias(tmp_path, N), {'nets': '/[AB]'}); d = V.parts[0]; t = V.twin([(d, V.link)], d, V.own)    # the board turned by 180 degrees is itself, A and B trade places
    assert set(t) == set(N); f = lambda g: shapely.transform(g, lambda P: [W, H] - P)
    assert shapely.hausdorff_distance(f(unary_union(V.link['/A'])), unary_union(t['/B'])) < .15


SLOT = {'/K': [(5, 5), (5, 8), (4, 11)], '/L': [(4.5, 2), (5.6, 4), (5.625, 5), (5.65, 6), (7.5, 7), (8, 10)], '/M': [(6.25, 5), (9, 4), (12, 9)]}        # /L squeezes between a pad of /K and a pad of /M


def slot(tmp, **k):
    return solve(tmp, 'json', ''.join(pad('%s%d' % (n[1:], i), *p, n) for n, P in SLOT.items() for i, p in enumerate(P) if (n, i) not in (('/L', 1), ('/L', 2), ('/L', 3))), SLOT, **k)


def test_arcs_and_straights_where_a_zone_is_squeezed(tmp_path):
    B, T = slot(tmp_path); assert not T.warn, T.warn
    T.apply(); arcs = [(n, p) for n, p in T.trk if len(p) == 3]; assert arcs and any(len(p) == 2 for _, p in T.trk); sh = T.B.of('P')
    for n, p in T.trk:
        c = LineString(tangent.bow(p) if len(p) == 3 else p); d = min(k.geom('F.Cu').distance(c) for k in sh if k.net != n); assert d > T.g + T.w / 2 - 1e-3, (n, p)      # exact clearance to the pad it goes round
        if len(p) == 3: assert abs(d - T.g - T.w / 2) < 2e-3
    o = str(tmp_path / 'o.kicad_pcb'); Z.write(B, o); t = open(o).read(); assert t.count('(group "ZT tracks F.Cu"') == 1 and t.count('\n\t(arc\n') == len(arcs)
    C = Z.model.Board(o); k = len(C.of('T')); assert k == len(T.trk); T2 = tangent.Tangent(C, T.spec); assert T2.gone == k; T2.apply(); Z.write(C, o); t = open(o).read()
    assert t.count('(group "ZT tracks F.Cu"') == 1 and len(Z.model.Board(o).of('T')) == len(T2.trk) == k                                       # a rerun replaces them


def test_few_vertices_same_copper(tmp_path):
    B, T = slot(tmp_path); _, U = slot(tmp_path, tidy=False); T.apply(); U.apply(); n, m = (sum(a for a, _ in x.vert) for x in (T, U)); assert n < .6 * m, (T.vert, U.vert)
    a, b = copper(T), copper(U)
    for k in SLOT:
        tr = unary_union([LineString(tangent.bow(p) if len(p) == 3 else p).buffer(T.w / 2) for q, p in T.trk if q == k]); d = a[k].union(tr).symmetric_difference(b[k].union(tr)).difference(unary_union([p.geom('F.Cu') for p in T.pads])); assert d.buffer(-.02).is_empty, (k, d.area)


def test_outline_fewer():
    c = [(0, 0), (4, 0), (4, 1), (5, 1.5), (5, 2), (4, 2.5), (4, 4), (2, 4.002), (0, 4)]; r = outline.fewer(c, box(3.9, .5, 6, 3), .1); assert len(r) == 4                          # the bulge lies in the free area, one point is collinear
    assert len(outline.fewer(c, Polygon(), .1)) == 8
    A, B = Polygon([(0, 0), (5, 0), (5, 1), (4, 1.02), (3, .98), (2, 1.02), (0, 1)]), Polygon([(0, 1), (2, 1.02), (3, .98), (4, 1.02), (5, 1), (5, 3), (0, 3)]); q, L = outline.chains({'a': A, 'b': B}, .05)
    assert sum(len(g.exterior.coords) - 1 for g in q.values()) == 8 and [w for w, _ in L] == [['a', 'b']] and q['a'].intersection(q['b']).area < 1e-9 and abs(q['a'].union(q['b']).area - 15) < 1e-6


def test_pools_foreign_place(tmp_path):
    B, T = solve(tmp_path, 'json'); T.apply(); C = copper(T)
    for n in COL: z = next(z for z in B.of('Z') if z.net == n); z.d['fills'] = {'F.Cu': [list(p.exterior.coords) for p in Z.parts(C[n])]}
    for p in B.of('P'):
        if p.net == '/S1': v = B.add_via(p.net, p.at, .25, .1); B.set_(v.id, v.but(vtype='micro'))
    P = pools.Pools(B, {'nets': '/(C\\d|S1)', 'foreign': '/S\\d'}); r = P.solve(); assert set(r) == set(COL) | {'/S1'}, P.warn
    x = Point(r['/S1'][1:3]); h = P.host[('/S1', *r['/S1'][1:3])]; assert all(p.geom('F.Cu').distance(x) > .2 for p in B.of('P')) and C[h].buffer(1e-3).covers(x.buffer(.2))
    g = [p for p in Z.parts(C[h].difference(x.buffer(.3)).buffer(-.1)) if any(q.net == h and p.distance(q.core) < .1 for q in B.of('P'))]; assert len(g) == 1         # the host is not cut


def test_voronoi_few_vertices(tmp_path):
    V = voronoi.Vor(vias(tmp_path, NET), {'nets': '/[ABD]'}); V.apply(); assert sum(a for a, _ in V.vert) <= 40, V.vert


def test_voronoi_priorities_and_straight_borders(tmp_path):
    N = {'/A': [(2 + 2 * k, 3 + .2 * (k % 2)) for k in range(9)], '/B': [(2 + 2 * k, 8 + .2 * (k % 2)) for k in range(9)], '/D': [(2 + 2 * k, 13) for k in range(9)]}; V = voronoi.Vor(vias(tmp_path, N), {'nets': '/[ABD]'}); V.apply()
    assert max(a for a, _ in V.vert) <= 8, V.vert; assert voronoi.Vor(V.B, {'nets': '/[ABD]', 'lowest': '/D'}).order[-1] == '/D'; assert len({z.d['prio'] for z in V.B.of('Z')}) == 3 and set(V.order) == set(N)                           # wiggles of 0.2 mm vanish
    done = []
    for n in V.order:                                                         # what the filler leaves: gap kept, own vias in one piece
        g = unary_union(V.poly[n]).intersection(V.dom).difference(unary_union([d.buffer(V.g) for d in done])); assert all(g.covers(Point(p).buffer(.2)) for p in N[n]) and len(Z.parts(g.buffer(-.1))) == 1; done.append(g)
    assert unary_union(done).area > .95 * V.dom.area


def test_straight_line_has_few_corners():
    x = np.linspace(0, 10, 60); l = LineString(np.column_stack([x, .1 * np.sin(4 * x)])); r = outline.straight(l, box(-1, -1, 11, 1), .15); assert len(r.coords) <= 3 and r.coords[0] == l.coords[0]
    r = outline.straight(l, box(-1, -1, 11, 1).difference(Point(5, 0).buffer(.12)), .3); assert r.distance(Point(5, 0)) >= .11 and len(r.coords) <= 5


def test_pools_in_pad(tmp_path):
    B, T = solve(tmp_path, 'json'); T.apply(); C = copper(T)
    for n in COL: z = next(z for z in B.of('Z') if z.net == n); z.d['fills'] = {'F.Cu': [list(p.exterior.coords) for p in Z.parts(C[n])]}
    P = pools.Pools(B, {'nets': '/C\\d', 'avoid': [[0, 0, W, H]], 'in_pad': '/C[05]$'}); assert not P.solve()
    P = pools.Pools(B, {'nets': '/C\\d', 'in_pad': '/C[05]$'}); P.cand['/C0'] = []; P.cand['/C5'] = []; r = P.in_pad(P.solve()); assert set(r) == set(COL) and set(P.pad) == {'/C0', '/C5'}
    assert all(any(math.dist(p.at, r[n][1:3]) < 1e-6 for p in B.of('P') if p.net == n) for n in P.pad)
