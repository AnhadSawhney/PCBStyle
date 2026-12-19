"""Core toolkit tests: board model, apply (backup/idempotent/tag), check (NECK/ANGLE/CLEARANCE), ratsnest, router."""
import json, os, shutil, sys
import pytest
FX = os.environ.get('PCBKIT_FX', '/tmp/fx')
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pcbkit import board, edit, check, connect, route

CC = os.path.join(FX, 'CentralController.kicad_pcb')
need = pytest.mark.skipif(not os.path.exists(CC), reason='fixture missing')


@pytest.fixture
def cc(tmp_path):
    p = tmp_path / 'cc.kicad_pcb'; shutil.copy(CC, p); return str(p)


@need
def test_apply_idempotent_and_tag(cc):
    B = board.load(cc); n0 = len(B.tracks)
    net = next(t['net'] for t in B.tracks if t['net'].startswith('/'))
    spec = {'tag': 't1', 'paths': [{'layer': 'In4.Cu', 'net': net, 'w': 0.25, 'pts': [[100, 200], [101, 200], [102, 201]]}]}
    st = edit.apply(cc, spec); assert st['added'] == 2 and os.path.exists(st['backup'])
    edit.apply(cc, spec); assert len(board.load(cc).tracks) == n0 + 2          # same tag re-applied: replaced, not duplicated
    spec['paths'][0]['pts'] = [[100, 200], [100, 202]]
    edit.apply(cc, spec); assert len(board.load(cc).tracks) == n0 + 1          # tag items replaced by the new version
    spec2 = dict(spec, tag=None); spec2.pop('tag')
    edit.apply(cc, {'paths': spec['paths']}); edit.apply(cc, {'paths': spec['paths']})
    assert len(board.load(cc).tracks) == n0 + 2                                 # untagged: identical content skipped


@need
def test_untouched_bytes(cc):
    before = open(cc).read()
    edit.apply(cc, {'paths': [], 'vias': []}, backup=False)
    assert open(cc).read() == before


@need
def test_check_flags_neck_and_angle():
    B = board.load(CC)
    t = next(t for t in B.tracks if t['net'].startswith('/') and t['w'] == 0.25 and t['layer'] == 'In4.Cu')
    end = list(t['b'])
    spec = {'paths': [{'layer': 'In4.Cu', 'net': t['net'], 'w': 0.2, 'pts': [end, [end[0] + 0.3, end[1] + 0.1]]}]}
    rep = check.check_spec(B, spec)
    kinds = {e['kind'] for e in rep['errors']} | {w['kind'] for w in rep['warnings']}
    assert 'ANGLE' in kinds and 'NARROW' in kinds


@need
def test_ratsnest_and_route():
    B = board.load(CC)
    conns = connect.ratsnest(B, regex='^/RE_N_2[24]$')
    assert len(conns) == 2
    res = route.route(B, conns, {'In1.Cu': 1.0, 'In4.Cu': 1.1}, verbose=False, budget=60)
    assert res['summary']['routed'] == 2
    rep = check.check_spec(B, res['spec'])
    assert not rep['errors'], rep['errors'][:3]
    for p in res['spec']['paths']:
        assert all(check.octi(a, b) for a, b in zip(p['pts'], p['pts'][1:]))
    ends = {tuple(map(lambda v: round(v, 3), p['pts'][0])) for p in res['spec']['paths']} | {tuple(map(lambda v: round(v, 3), p['pts'][-1])) for p in res['spec']['paths']}
    for c in conns:
        assert tuple(round(v, 3) for v in c['a']['at']) in ends
