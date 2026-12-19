import os, sys, math, itertools
import pytest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pcbkit import board, pads, escape, bus

FX = os.environ.get('PCBKIT_FX', '/tmp/fx')
MZ = os.path.join(FX, 'CentralControllerMezzanine.kicad_pcb')
CC = os.path.join(FX, 'CentralController.kicad_pcb')
need_fx = pytest.mark.skipif(not (os.path.exists(MZ) and os.path.exists(CC)), reason='fixtures missing')


def _seg_dist_parallel(a, b, p):
    """perpendicular distance from p to infinite line a-b"""
    dx, dy = b[0] - a[0], b[1] - a[1]; l = math.hypot(dx, dy)
    return abs((p[0] - a[0]) * dy - (p[1] - a[1]) * dx) / l


@pytest.mark.parametrize('cl', [
    [(0, 0), (10, 0), (14, 4), (14, 10)],                 # two 45° bends
    [(0, 0), (10, 0), (10, 10)],                          # 90° turn (auto chamfer)
    [(0, 0), (10, 0), (10, 10), (0, 20)],                 # 90° then 45°
    [(0, 0), (10, 10), (20, 10), (20, 0)],                # 45, 45, 90
])
@pytest.mark.parametrize('side', ['both', 'left', 'right'])
def test_offset_bus_pitch_preserved(cl, side):
    pitch = 0.65
    lanes = bus.offset_bus(cl, 5, pitch, side)
    assert len(lanes) == 5
    nseg = {len(l) for l in lanes}
    assert len(nseg) == 1                                # same topology for every lane
    for l in lanes:
        for a, b in zip(l, l[1:]):
            dx, dy = abs(b[0] - a[0]), abs(b[1] - a[1])
            assert dx < 1e-6 or dy < 1e-6 or abs(dx - dy) < 1e-6, 'not octilinear'
    for l1, l2 in zip(lanes, lanes[1:]):
        for i in range(len(l1) - 1):
            d = _seg_dist_parallel(l1[i], l1[i + 1], l2[i]); d2 = _seg_dist_parallel(l1[i], l1[i + 1], l2[i + 1])
            assert abs(d - pitch) < 1e-6 and abs(d2 - pitch) < 1e-6
    from shapely.geometry import LineString
    for l in lanes:
        assert LineString(l).is_simple
    for l1, l2 in itertools.combinations(lanes, 2):
        assert not LineString(l1).intersects(LineString(l2))


def test_bend_stagger_45():
    lanes = bus.offset_bus([(0, 0), (10, 0), (14, 4)], 3, 0.5)
    xs = sorted(l[1][0] for l in lanes)
    assert abs((xs[1] - xs[0]) - 0.5 * math.tan(math.radians(22.5))) < 1e-9


def test_non_octilinear_rejected():
    with pytest.raises(ValueError):
        bus.offset_bus([(0, 0), (10, 3)], 2, 0.5)


def test_plan_bus_synthetic():
    B = board.Board(); B.cu = ['F.Cu', 'B.Cu']
    starts = [{'net': 'n%d' % i, 'at': [i * 0.5, 0]} for i in range(6)]
    ends = [{'net': 'n%d' % i, 'at': [30, 25 - i * 1.0]} for i in range(6)]
    sp = bus.plan_bus(B, starts, ends, 'F.Cu', 0.25, waypoints=[[2.5, 10]], check=True)
    assert len(sp['paths']) == 6 and sp['meta']['crossings'] == 0
    assert {p['w'] for p in sp['paths']} == {0.25}
    assert sp['meta']['conflicts'] == []
    for p in sp['paths']:
        for a, b in zip(p['pts'], p['pts'][1:]):
            dx, dy = abs(b[0] - a[0]), abs(b[1] - a[1])
            assert dx < 1e-3 or dy < 1e-3 or abs(dx - dy) < 1e-3
    # reversed end order -> crossings reported
    ends_r = ends[::-1]
    ends_r = [{'net': e['net'], 'at': ends[5 - i]['at']} for i, e in enumerate(ends)]
    sp2 = bus.plan_bus(B, starts, ends_r, 'F.Cu', 0.25, waypoints=[[2.5, 10]], check=False)
    assert sp2['meta']['crossings'] == 15


@need_fx
def test_pad_rows_mezz():
    B = board.load(MZ)
    rows = pads.pad_rows(B, 'J_MEZZ1')
    assert [r['n'] for r in rows] == [40, 40]
    assert {r['side'] for r in rows} == {'N', 'S'}
    assert all(abs(r['pitch'] - 0.5) < 1e-3 and abs(r['width'] - 0.3) < 1e-3 for r in rows)
    assert pads.classify(B, 'J_MEZZ1') == 'connector-row'


@need_fx
def test_pad_rows_qfp_and_classes():
    C = board.load(CC)
    rows = pads.pad_rows(C, 'U2')
    assert pads.classify(C, 'U2') == 'lqfp' and sorted(r['side'] for r in rows) == ['E', 'N', 'S', 'W'] and all(r['n'] == 12 for r in rows)
    assert pads.classify(C, 'U9') == 'dfn' and pads.ep_pad(C, 'U9') is not None
    r0 = [f['ref'] for f in C.footprints if 'C_0402' in f['lib']][0]
    assert pads.classify(C, r0) == 'passive'


def _bare(path):
    B = board.load(path); B.tracks = []; B.vias = []   # geometric check without pre-existing hand routing
    return B


@need_fx
def test_stubs_mezz():
    B = _bare(MZ)
    sp = escape.stubs(B, 'J_MEZZ1')
    assert len(sp['paths']) == 80 and len(sp['meta']['endpoints']) == 80
    for p in sp['paths']:
        assert abs(p['w'] - 0.3) < 1e-9
        (x0, y0), (x1, y1) = p['pts']
        assert abs(x1 - x0) < 1e-6 and 0.7 < abs(y1 - y0) < 1.5
        assert abs(round(y1 / 0.025) * 0.025 - y1) < 1e-3


@need_fx
def test_via_row_dfn8():
    C = board.load(CC); C.tracks = []; C.vias = []
    ref = 'U20'  # DFN-8 rotated, P=0.65
    sp = escape.via_row(C, ref, side='N', s=0.8)
    assert len(sp['vias']) == 4
    jogs = []
    for p in sp['paths']:
        pts = p['pts']
        jogs.append(round(abs(pts[-1][0] - pts[0][0]), 3))   # side N: tangent = x
    assert sorted(jogs) == [0.075, 0.075, 0.225, 0.225]
    # via spacing along row = 0.8, via centre 0.575 past the toe
    vs = sorted((v['at'] for v in sp['vias']))
    ds = sorted(math.hypot(a[0] - b[0], a[1] - b[1]) for a, b in zip(vs, vs[1:]))
    assert all(abs(d - 0.8) < 1e-3 for d in ds)
    rows = pads.pad_rows(C, ref); r = [r for r in rows if r['side'] == 'N'][0]
    toe_to_via = [abs((v['at'][0] - r['pads'][0]['x']) * r['normal'][0] + (v['at'][1] - r['pads'][0]['y']) * r['normal'][1]) - r['length'] / 2 for v in sp['vias']]
    assert all(abs(t - 0.575) < 1e-3 for t in toe_to_via)
    assert all(v['d'] == 0.6 and v['drill'] == 0.3 for v in sp['vias'])


@need_fx
def test_lattice_mezz_north():
    B = _bare(MZ)
    north = [p['num'] for p in pads.pad_rows(B, 'J_MEZZ1')[0]['pads']]
    sp = escape.via_lattice(B, 'J_MEZZ1', pins=north)
    assert len(sp['vias']) == len([p for p in pads.pad_rows(B, 'J_MEZZ1')[0]['pads'] if p['net']])
    assert sp['meta']['column_pitch'] >= 1.38 - 1e-9 and sp['meta']['pins_per_column'] == 3
    assert 'conflicts' in sp['meta'] and 'levels_fit' in sp['meta']
    assert {p['w'] for p in sp['paths']} <= {0.3}


@need_fx
def test_spider_and_ep():
    C = board.load(CC)
    sp = escape.qfn_spider(C, 'U2')
    assert len(sp['paths']) == len([p for p in C.fp('U2') if p['net']])
    ep = escape.ep_vias(C, 'U9')
    assert len(ep['vias']) >= 1


def test_lane_capacity_synthetic():
    B = board.Board(); B.cu = ['F.Cu', 'B.Cu']
    B.edges = [[0, 0, 10, 0], [0, 10, 10, 10]]
    r = bus.lane_capacity(B, 'F.Cu', [[5, 0], [5, 10]], 0.25, 0.15, edge_clearance=0.3)
    # free = 10 - 2*(0.3+0.125) = 9.15 -> floor(9.15/0.4)+1 = 23
    assert r['n'] == 23
