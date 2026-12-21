"""riverkit on a synthetic 4-layer board (no fixtures): waypoint router fails on a blocked leg, virtual board, cluster
connectivity, spans + layer plan, wall-hugging bundle, metrics."""
import os, sys, json, math, pytest
pytest.importorskip('numba'); pytest.importorskip('shapely'); pytest.importorskip('cairocffi')
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'riverkit'))
import rt, nrt, vboard, conncheck, spans, layerplan, metrics

L = ['F.Cu', 'In1.Cu', 'In2.Cu', 'B.Cu']
def sq(x, y, h=0.25): return [[x - h, y - h], [x + h, y - h], [x + h, y + h], [x - h, y + h]]
def board():
    d = {'layers': L, 'tracks': [], 'vias': [], 'pads': [], 'fps': [], 'zones': [], 'keepouts': [],
         'edges': [[0, 0, 30, 0], [30, 0, 30, 20], [30, 20, 0, 20], [0, 20, 0, 0]], 'rules': {'min_clr': 0.127}}
    n = 0
    def via(x, y, net):
        d['vias'].append({'x': x, 'y': y, 'd': 0.6, 'drill': 0.3, 'net': net, 'uuid': 'v%d' % len(d['vias']), 'top': 'F.Cu', 'bot': 'B.Cu'})
    def pad(ref, x, y, net):
        d['pads'].append({'ref': ref, 'num': '1', 'net': net, 'x': x, 'y': y, 'layers': ['F.Cu'], 'pth': False, 'npth': False,
                          'drill': [0, 0], 'size': [0.5, 0.5], 'rot': 0, 'poly': {'F.Cu': [sq(x, y)]}})
    def trk(x1, y1, x2, y2, net, layer='F.Cu'):
        d['tracks'].append({'layer': layer, 'x1': x1, 'y1': y1, 'x2': x2, 'y2': y2, 'w': 0.25, 'net': net, 'uuid': 't%d' % len(d['tracks']), 'cls': 'PCB_TRACK'})
    for k in range(3):                       # drivers D1..3 (west), loads L1..3 (east); each pad has a via 1 mm away
        y = 5 + k
        pad('D%d' % (k + 1), 3, y, 'SRC%d' % k); via(4, y, 'SRC%d' % k); trk(3, y, 4, y, 'SRC%d' % k)
        pad('L%d' % (k + 1), 27, 13 + k, 'DST%d' % k); via(26, 13 + k, 'DST%d' % k); trk(27, 13 + k, 26, 13 + k, 'DST%d' % k)
    return d

def octi(pts):
    return all(abs(b[0] - a[0]) < 1e-6 or abs(b[1] - a[1]) < 1e-6 or abs(abs(b[0] - a[0]) - abs(b[1] - a[1])) < 1e-6 for a, b in zip(pts, pts[1:]))

def test_waypoints_fail_instead_of_detouring(tmp_path):
    d = board(); R = nrt.NR(d)
    a = R.wp('In1.Cu', 'SRC0', [(4, 5), (10, 5), (18, 13), (26, 13)], tag='a')
    assert a is not None and octi(a)
    assert R.wp('In1.Cu', 'SRC2', [(4, 7), (20, 7), (26, 13)], tag='blocked') is None      # runs into the first route / its end via
    b = R.wp('In1.Cu', 'SRC1', [(4, 6), (10.4, 6), (18.4, 14), (26, 14)], tag='b')          # the next lane, 0.4 mm pitch on the diagonal
    assert b is not None and octi(b)
    f = str(tmp_path / 's.json'); R.save(f)
    v, dl = vboard.merged(d, [f])
    assert sum(1 for t in v['tracks'] if t.get('new')) == 6 and not dl
    rules = [{'name': 'X', 'loads': r'^L\d\.1$', 'drivers': r'^D\d\.1$'}]
    out, bad = conncheck.check(v, rules)
    assert out['X']['L1.1'] == ['D1.1'] and out['X']['L2.1'] == ['D2.1']
    assert [b_[1] for b_ in bad] == ['L3.1']                                                # L3 is not routed yet
    sp = spans.spans(v, 'In1.Cu')
    assert len(sp) == 2 and all(s['fits']['In2.Cu'] == [] for s in sp)
    p, rep = layerplan.plan(v, ['In2.Cu', 'In1.Cu'])
    assert set(p.values()) == {'In2.Cu'}
    p2, _ = layerplan.plan(v, ['In2.Cu', 'In1.Cu'], [('In1.Cu', '^SRC0$', 'stay')])
    assert sorted(set(p2.values())) == ['In1.Cu', 'In2.Cu'] and len(layerplan.relayer(v, p2)) == 6
    m = metrics.measure(v)
    # horizontals sit on the 1 mm via pitch (not a bundle); only the diagonals run 0.42 mm apart
    assert m['octilinear %'] == 100.0 and 30 < m['bundled %'] < 60 and m['modal pitch (share)'].startswith('0.42'), m

def test_bundle_hugs_wall_and_keeps_pitch():
    d = board(); terms = [(v['x'], v['y']) for v in d['vias']]
    R = rt.Router(d, terminals=terms); R.build_layer('In2.Cu')
    paths = []
    for k in (2, 1, 0):                                   # outermost first: along the south edge
        res = R.route('In2.Cu', [(4, 5 + k)], [(26, 13 + k)], wall=R.wall_mask('In2.Cu', hug_only=True), kappa=3.0, dmax=10.0, turn=20.0)
        assert res is not None and octi(res[0])
        R.commit('In2.Cu', 'N%d' % k, res[0]); paths.append(res[0])
    from shapely.geometry import LineString
    ls = [LineString(p) for p in paths]
    for i in range(3):
        for j in range(i + 1, 3): assert ls[i].distance(ls[j]) >= 0.4 - 1e-6           # 0.25 track + 0.15 gap, no crossing
    assert ls[0].distance(ls[1]) < 0.46 and ls[1].distance(ls[2]) < 0.46                # nested at pitch, not scattered
