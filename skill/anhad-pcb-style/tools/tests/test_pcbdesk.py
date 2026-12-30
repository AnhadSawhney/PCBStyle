"""pcbdesk on a small synthetic board: verbs, rejection and rollback, undo, bundle quality, cells, zones, write-back. No KiCad and no fixture needed."""
import math, os, subprocess, sys
import pytest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
pytest.importorskip('shapely'); pytest.importorskip('numba')
from pcbdesk import check, io as bio, model
from pcbdesk.session import Session

PRO = '{"board":{"design_settings":{"rules":{"min_clearance":0.127,"min_hole_clearance":0.25,"min_hole_to_hole":0.25,"min_copper_edge_clearance":0.3,"min_track_width":0.15,"min_via_diameter":0.4,"min_through_hole_diameter":0.2}}},"net_settings":{"classes":[{"name":"Default","clearance":0.15,"track_width":0.25,"via_diameter":0.6,"via_drill":0.3}]}}'


def fp(ref, x, y, pads, n):
    p = ''.join('\n\t\t(pad "%s" smd rect\n\t\t\t(at %g %g)\n\t\t\t(size %g %g)\n\t\t\t(layers "F.Cu" "F.Mask")\n\t\t\t(net "%s")\n\t\t\t(uuid "%s")\n\t\t)' % (k + 1, px, py, w, h, net, uid('a', n, k)) for k, (px, py, w, h, net) in enumerate(pads))
    return '\t(footprint "t:%s"\n\t\t(layer "F.Cu")\n\t\t(uuid "%s")\n\t\t(at %g %g)\n\t\t(property "Reference" "%s"\n\t\t\t(at 0 -3 0)\n\t\t\t(layer "F.SilkS")\n\t\t\t(uuid "%s")\n\t\t\t(effects\n\t\t\t\t(font\n\t\t\t\t\t(size 1 1)\n\t\t\t\t\t(thickness 0.15)\n\t\t\t\t)\n\t\t\t)\n\t\t)%s\n\t)\n' % (ref[0], uid('f', n), x, y, ref, uid('b', n), p)


def uid(c, *n): return '%s%07d-0000-4000-8000-%012d' % (c, n[0], n[1] if len(n) > 1 else 0)


@pytest.fixture
def S(tmp_path, monkeypatch):
    monkeypatch.setenv('PCBDESK_DIR', str(tmp_path / 'w')); f = tmp_path / 'b.kicad_pcb'
    row = lambda dy, pre, pitch: [((k - 2.5) * pitch, 0, .3, 1.5, '/%s%d' % (pre, k)) for k in range(6)]
    cell = lambda i: [(-1, 0, .6, .6, '/P%d' % i), (1, 0, .6, .6, '/Q%d' % i)]; two = lambda i: [(0, 0, .6, .6, '/Q%d' % i), (0, 1.5, .6, .6, 'GND')]
    t = ['(kicad_pcb\n\t(version 20260206)\n\t(generator "pcbnew")\n\t(generator_version "10.0")\n\t(general\n\t\t(thickness 1.6)\n\t)\n\t(paper "A4")\n\t(layers\n\t\t(0 "F.Cu" signal)\n\t\t(2 "B.Cu" signal)\n\t\t(5 "F.SilkS" user)\n\t\t(7 "B.SilkS" user)\n\t\t(25 "Edge.Cuts" user)\n\t)\n']
    t += [fp('J1', 20, 10, row(0, 'D', .5), 1), fp('J2', 23, 18, row(0, 'D', .6), 2)]
    for i in range(3): t += [fp('U%d' % (i + 1), 10 + 10 * i, 30, cell(i), 10 + i), fp('R%d' % (i + 1), 14 + 10 * i, 32, two(i), 20 + i)]
    t.append('\t(gr_rect\n\t\t(start 0 0)\n\t\t(end 50 40)\n\t\t(stroke\n\t\t\t(width 0.05)\n\t\t\t(type default)\n\t\t)\n\t\t(fill no)\n\t\t(layer "Edge.Cuts")\n\t\t(uuid "%s")\n\t)\n)\n' % uid('e', 1))
    f.write_text(''.join(t)); (tmp_path / 'b.kicad_pro').write_text(PRO); return Session(str(f))


def run(S, code, **k): return S.run(code, img=False, **k)


def test_open_and_queries(S):
    assert len(S.B.fps) == 8 and not S.base
    assert 'J2.1' in run(S, "fp('J2')") or '/D0' in run(S, "fp('J2')")
    assert '/D3' in run(S, "opens()")


def test_bundle_is_clean_and_regular(S):
    r = run(S, "bundle('/D\\\\d','J1','J2','F')"); assert 'rules: ok' in r, r
    T = S.B.of('T'); assert len(T) == 18                                         # straight, 45, straight for each of six
    assert all(abs((abs(t.d['a'][0] - t.d['b'][0]) or abs(t.d['a'][1] - t.d['b'][1])) - max(abs(t.d['a'][0] - t.d['b'][0]), abs(t.d['a'][1] - t.d['b'][1]))) < 1e-3 or min(abs(t.d['a'][0] - t.d['b'][0]), abs(t.d['a'][1] - t.d['b'][1])) < 1e-3 for t in T)
    assert not check.check(S.B, S.R) and all(len(S.clusters('/D%d' % k)) == 1 for k in range(6))


def test_illegal_edit_is_rolled_back(S):
    n = dict(S.B.items); r = run(S, "trace('F',['J1.1',(18.75,12),(20.25,12),(20.25,10)],net='/D0')")
    assert 'REJECTED' in r and S.B.items == n and not S.hist


def test_broken_net_is_refused_and_allow_keeps_it(S):
    run(S, "route('U1.2','R1.1','F')"); t = S.B.of('T')[0].id
    assert 'REJECTED' in run(S, "rm(%r)" % t) and t in S.B.items
    assert 'REJECTED' not in run(S, "rm(%r)" % t, allow=True) and t not in S.B.items


def test_route_move_undo_redo(S):
    r = run(S, "route('U1.2','R1.1','F')"); assert 'rules: ok' in r and len(S.clusters('/Q0')) == 1
    a = dict(S.B.items); r = run(S, "move('R1',dy=.4)"); assert 'rules: ok' in r and len(S.clusters('/Q0')) == 1, r
    b = dict(S.B.items); run(S, 'undo()'); assert S.B.items == a; run(S, 'redo()'); assert S.B.items == b


def test_wire_keeps_headings_off_grid(S):
    r = run(S, "wire('U1.2',(11.001,30.8),(12.203,32),'R1.1')\nwire('U2.2','F',(21,31),'B',(22.8,31),(23.8,32),'F','R2.1')"); assert 'rules: ok' in r and 'R1 ' not in r, r
    assert len(S.clusters('/Q0')) == len(S.clusters('/Q1')) == 1 and len(S.B.of('V')) == 2


def test_cell_stamp(S):
    run(S, "route('U1.2','R1.1','F',w=.3)\nvia('R1.2',net='GND') if 0 else None"); n = len(S.B.of('T'))
    r = run(S, "capture('c',['U1','R1'])\nstamp('c','U2 U3')\ncelldiff('c','U2 U3')"); assert '2 ok' in r and '2 instances identical' in r, r
    assert len(S.B.of('T')) == 3 * n and len(S.clusters('/Q2')) == 1 and {t.net for t in S.B.of('T')} == {'/Q0', '/Q1', '/Q2'}


def test_zone_corners_and_stitch(S):
    r = run(S, "zone('F',pts=[(2,2),(12,2),(12,8),(2,8)],net='GND',prio=3,name='z')\nzone('B',pts=[(2,2),(12,2),(12,8),(2,8)],net='GND',prio=3)"); assert 'rules: ok' in r
    from pcbdesk.geo import turn
    P = S.B.of('Z')[0].d['outline']; assert len(P) == 8 and all(abs(turn(P[i - 1], P[i], P[(i + 1) % 8]) - 45) < 1 for i in range(8))
    r = run(S, "stitch('GND',(2.5,2.5,11.5,7.5),pitch=2,tag='g')"); v = [i.at for i in S.B.of('V')]; assert len(v) >= 6
    assert all(abs(((p[0] - v[0][0]) / 2 + .001) % 1) < .01 and abs(((p[1] - v[0][1]) / 2 + .001) % 1) < .01 for p in v)


def test_merge_square_checker(S):
    r = run(S, "a=zone('F',pts=[(2,2),(6,2),(6,8),(2,8)],net='GND',prio=3)\nb=zone('F',pts=[(6,2),(12,2),(12,8),(6,8)],net='GND',prio=4,clr=.4)\nzmerge(a,b)"); assert 'clearances differ' in r and 'rules: ok' in r, r
    z, = S.B.of('Z'); assert z.d['clr'] == .4 and z.d['prio'] == 4 and len(z.d['outline']) == 8
    r = run(S, "z=S.B.of('Z')[0]\nS._zset(z,S.zpoly(z))"); assert 'ERROR' not in r, r             # a change that changes nothing
    run(S, "set('%s',outline=[(2,2),(12,2),(12,6),(2,8)])" % z.id); r = run(S, "zfix('%s',square='out')" % z.id); P = S.B.items[z.id].d['outline']; assert 'ERROR' not in r, r
    for a, b in zip(P, P[1:] + P[:1]): dx, dy = abs(a[0] - b[0]), abs(a[1] - b[1]); assert min(dx, dy, abs(dx - dy)) < 2e-3, P
    assert S.zpoly(S.B.items[z.id]).area > 54 and run(S, "print(len(set([1,1,2])))") == '2'


def test_checker_and_avoid(S):
    run(S, "for l in 'FB': zone(l,pts=[(2,2),(12,2),(12,8),(2,8)],net='GND',prio=3)\nzone('F',pts=[(2,20),(12,20),(12,26),(2,26)],net='GND',prio=3)")
    r = run(S, "stitch('GND',(2.5,2.5,11.5,7.5),pitch=1.5,avoid=[(7,5)],keep=1)"); V = [i.at for i in S.B.of('V')]; assert V and all(math.dist(p, (7, 5)) > 1.29 for p in V), r
    r = run(S, "stitch('GND,/P0',(2.5,2.5,11.5,7.5),pattern='checker',minfill=0,dry=True)"); assert 'GND//P0 checker' in r and 'ERROR' not in r, r


def test_write_back_keeps_everything_else(S):
    old = S.B.text; run(S, "route('U1.2','R1.1','F')\nvia((5,5),net='GND')\nmove('J2',dx=.1)"); T = bio.build(S.B)
    p = S.path + '.x.kicad_pcb'; open(p, 'w').write(T); C = model.Board(p)
    assert {(i.net, i.d['a'], i.d['b']) for i in C.of('T')} == {(i.net, i.d['a'], i.d['b']) for i in S.B.of('T')}
    assert C.of('V')[0].d['free']                                               # a lone via must be marked free or KiCad gives it the net of the pour around it
    assert C.fps['J2'].x == pytest.approx(23.1) and T.count('(footprint') == old.count('(footprint')
    run(S, 'undo()'); assert bio.build(S.B) == old


def test_command_line(S):
    D = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'desk.py'); go = lambda *a, **k: subprocess.run([sys.executable, D, S.path, *a], capture_output=True, text=True, timeout=90, **k)
    try:
        r = go('--noimg', input="route('U1.2','R1.1','F')\n"); assert r.returncode == 0 and 'rules: ok' in r.stdout, r.stdout + r.stderr
        assert '1 edits' in go('status').stdout
        r = go('stop'); assert r.returncode == 1 and 'NOT stopped' in r.stdout
        assert 'undid' in go('-c', 'undo()').stdout
    finally: assert 'stopped' in go('stop', '--force').stdout
