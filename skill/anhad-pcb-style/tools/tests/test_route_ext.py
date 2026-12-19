"""Router extensions on synthetic 2-layer boards: bridge via planning, per-connection via cost, multi-seed ends, pools
(pin swap + island rename), group follow, polish."""
import os, sys, pytest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pcbkit import board, route, edit, check

L2 = {'F.Cu': 1.0, 'B.Cu': 1.0}


def _fp(ref, x, y, net_no, net, layer='F.Cu'):
    return ('(footprint "x" (layer "F.Cu") (at %g %g) (property "Reference" "%s") (uuid "fp-%s")\n'
            '  (pad "1" smd rect (at 0 0) (size 0.6 0.6) (layers "%s") (net %d "%s")))\n') % (x, y, ref, ref, layer, net_no, net)


def _board(tmp_path, fps, nets):
    s = '(kicad_pcb (version 20240108) (generator "t")\n (layers (0 "F.Cu" signal) (31 "B.Cu" signal) (44 "Edge.Cuts" user))\n'
    s += ' (net 0 "")' + ''.join(' (net %d "%s")' % (i + 1, n) for i, n in enumerate(nets)) + '\n'
    s += ' (gr_rect (start 0 0) (end 30 20) (stroke (width 0.1) (type default)) (fill none) (layer "Edge.Cuts"))\n'
    s += ''.join(fps) + ')\n'
    p = tmp_path / 'b.kicad_pcb'; p.write_text(s); return str(p)


def test_bridge_plans_one_via(tmp_path):
    p = _board(tmp_path, [_fp('A', 3, 10, 1, 'SIG'), _fp('B', 27, 10, 1, 'SIG', 'B.Cu')], ['SIG'])
    B = board.load(p)
    c = [{'net': 'SIG', 'a': 'A.1', 'b': 'B.1'}]
    r0 = route.route(B, c, L2, grid=0.1, verbose=False, budget=60)
    assert r0['summary']['routed'] == 0 and 'single-layer' in r0['report'][0]['reason']
    r = route.route(B, [dict(c[0], via_cost=200)], L2, grid=0.1, verbose=False, budget=60, bridge=True)
    s = r['summary']
    assert s['bridges'] == 1 and s['routed'] == 2 and s['new_vias'] == 1, s
    assert {p_['layer'] for p_ in r['spec']['paths']} == {'F.Cu', 'B.Cu'}
    # legs end exactly on the planned via
    v = r['spec']['vias'][0]['at']
    ends = [tuple(p_['pts'][-1]) for p_ in r['spec']['paths'] if p_['layer'] == 'F.Cu'] + [tuple(p_['pts'][0]) for p_ in r['spec']['paths'] if p_['layer'] == 'B.Cu']
    assert all(abs(e[0] - v[0]) < 1e-6 and abs(e[1] - v[1]) < 1e-6 for e in ends)
    edit.apply(p, r['spec'], backup=False)
    errs = [f for f in check.check(board.load(p), r['spec']) if f.get('sev') == 'error'] if hasattr(check, 'check') else []
    assert not errs, errs


def test_per_connection_via_cost_without_bridge(tmp_path):
    p = _board(tmp_path, [_fp('A', 3, 10, 1, 'SIG'), _fp('B', 27, 10, 1, 'SIG', 'B.Cu')], ['SIG'])
    r = route.route(board.load(p), [{'net': 'SIG', 'a': 'A.1', 'b': 'B.1', 'via_cost': 150}], L2, grid=0.1, verbose=False, budget=60)
    assert r['summary']['routed'] == 1 and r['summary']['new_vias'] == 1


def test_multi_seed_end_takes_nearest(tmp_path):
    p = _board(tmp_path, [_fp('A', 3, 10, 1, 'SIG'), _fp('B', 27, 3, 1, 'SIG'), _fp('C', 9, 10, 1, 'SIG')], ['SIG'])
    r = route.route(board.load(p), [{'net': 'SIG', 'a': 'A.1', 'b': ['B.1', 'C.1']}], {'F.Cu': 1.0}, grid=0.1, verbose=False, budget=60)
    assert r['summary']['routed'] == 1
    assert r['report'][0]['to'] == [9.0, 10.0]


def test_pool_swap_uncrosses_and_renames(tmp_path):
    # drivers D1 (y=5, net DA), D2 (y=15, net DB); receivers R1 (y=15, net RX), R2 (y=5, net RY). One layer: the
    # straight assignment would cross, so the pool must give R1<-D2 and R2<-D1, then rename the receiver pads.
    fps = [_fp('D1', 3, 5, 1, 'DA'), _fp('D2', 3, 15, 2, 'DB'), _fp('R1', 27, 15, 3, 'RX'), _fp('R2', 27, 5, 4, 'RY')]
    p = _board(tmp_path, fps, ['DA', 'DB', 'RX', 'RY'])
    B = board.load(p)
    conns = [{'net': 'RX', 'pool': 'D', 'b': 'R1.1'}, {'net': 'RY', 'pool': 'D', 'b': 'R2.1'}]
    r = route.route(B, conns, {'F.Cu': 1.0}, grid=0.1, verbose=False, budget=60, pools={'D': ['D1.1', 'D2.1']}, polish=1)
    assert r['summary']['routed'] == 2, r['report']
    src = {rr['dst_net']: rr['source'] for rr in r['report']}
    assert src == {'RX': 'D2.1', 'RY': 'D1.1'}
    pn = {(x['ref'], x['net']) for x in r['spec']['padnet']}
    assert pn == {('R1', 'DB'), ('R2', 'DA')}
    edit.apply(p, r['spec'], backup=False)
    B2 = board.load(p)
    assert B2.pad('R1', '1')['net'] == 'DB' and B2.pad('R2', '1')['net'] == 'DA'


def test_pool_protect_blocks_rename(tmp_path):
    fps = [_fp('D1', 3, 5, 1, 'DA'), _fp('R1', 27, 5, 2, 'RX')]
    p = _board(tmp_path, fps, ['DA', 'RX'])
    r = route.route(board.load(p), [{'net': 'RX', 'pool': 'D', 'b': 'R1.1'}], {'F.Cu': 1.0}, grid=0.1, verbose=False,
                    budget=60, pools={'D': ['D1.1']}, protect=['R1'])
    assert r['summary']['routed'] == 0 and 'protected' in r['report'][0]['reason']


def test_follow_and_polish_keep_lanes(tmp_path):
    fps = [_fp('A%d' % k, 3, 4 + k, k + 1, 'S%d' % k) for k in range(3)] + [_fp('B%d' % k, 27, 12 + k, k + 1, 'S%d' % k) for k in range(3)]
    p = _board(tmp_path, fps, ['S0', 'S1', 'S2'])
    B = board.load(p)
    conns = [{'net': 'S%d' % k, 'a': 'A%d.1' % k, 'b': 'B%d.1' % k, 'group': 'bus'} for k in range(3)]
    def lane_y(r):  # y of each net's longest horizontal run
        out = {}
        for p_ in r['spec']['paths']:
            segs = [(a, b) for a, b in zip(p_['pts'], p_['pts'][1:]) if abs(a[1] - b[1]) < 1e-6]
            a, b = max(segs, key=lambda s_: abs(s_[1][0] - s_[0][0])); out[p_['net']] = (a[1], abs(b[0] - a[0]))
        return out
    r = route.route(B, conns, {'F.Cu': 1.0}, grid=0.1, verbose=False, budget=60, follow=[2.0, 1.0], polish=1)
    y = lane_y(r)
    assert r['summary']['routed'] == 3 and all(v[1] > 10 for v in y.values())
    assert abs(y['S1'][0] - y['S0'][0] - 0.4) < 0.06 and abs(y['S2'][0] - y['S1'][0] - 0.4) < 0.06   # tight bundle at w+c
    r = route.route(B, conns, {'F.Cu': 1.0}, grid=0.1, verbose=False, budget=60, follow=[2.0, 1.0, 1.0])
    y = lane_y(r)
    assert abs(y['S1'][0] - y['S0'][0] - 1.0) < 0.06 and abs(y['S2'][0] - y['S1'][0] - 1.0) < 0.06   # pitch-preserving
