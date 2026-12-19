import os, sys, json, pytest
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from pcbkit import board, power, islands

def _pcb(track=True):
    seg = '(segment (start 14 -1) (end 14 11) (width 0.25) (layer "F.Cu") (net 2) (uuid "trk-1"))' if track else ''
    return '''(kicad_pcb (version 20240108) (generator "t")
 (layers (0 "F.Cu" signal) (31 "B.Cu" signal) (44 "Edge.Cuts" user))
 (setup (stackup (layer "F.Cu" (type "copper") (thickness 0.035)) (layer "B.Cu" (type "copper") (thickness 0.07))))
 (net 0 "") (net 1 "GND") (net 2 "SIG")
 (gr_rect (start -5 -5) (end 25 15) (stroke (width 0.1) (type default)) (fill none) (layer "Edge.Cuts"))
 (footprint "x" (layer "F.Cu") (at 3 5) (property "Reference" "J1") (uuid "fp1")
  (pad "1" smd rect (at 0 0) (size 1.5 1.5) (layers "F.Cu") (net 1 "GND")))
 %s
 (zone (net 1) (net_name "GND") (layer "F.Cu") (uuid "zf") (priority 0) (connect_pads yes (clearance 0.15)) (min_thickness 0.25)
  (fill yes) (polygon (pts (xy 0 0) (xy 20 0) (xy 20 10) (xy 0 10)))
  (filled_polygon (layer "F.Cu") (pts (xy 0.5 0.5) (xy 13.7 0.5) (xy 13.7 9.5) (xy 0.5 9.5))))
 (zone (net 1) (net_name "GND") (layer "B.Cu") (uuid "zb") (priority 0) (connect_pads yes (clearance 0.15)) (min_thickness 0.25)
  (fill yes) (polygon (pts (xy -4 -4) (xy 24 -4) (xy 24 14) (xy -4 14)))
  (filled_polygon (layer "B.Cu") (pts (xy -4 -4) (xy 24 -4) (xy 24 14) (xy -4 14))))
)''' % seg

@pytest.fixture
def tiny(tmp_path):
    p = tmp_path / 't.kicad_pcb'; p.write_text(_pcb()); return board.load(str(p))

def test_starved_detected_with_fence_and_stitch(tiny):
    res = islands.find_islands(tiny, nets='GND', layers='F.Cu')
    st = [r for r in res if r['kind'] == 'starved']
    assert len(st) == 1
    r = st[0]
    assert r['area'] > 40 and r['centroid'][0] > 14
    assert r['fence'][0]['uuid'] == 'trk-1' and r['fence'][0]['net'] == 'SIG'
    assert any('stitching via' in h for h in r['hints']) and r['stitch'] and r['stitch'][0] > 14

def test_emulate_marks_right_side_dead(tiny):
    res = islands.find_islands(tiny, nets='GND', layers='F.Cu', emulate=True)
    assert [r['kind'] for r in res] == ['dead'] and res[0]['fence'][0]['uuid'] == 'trk-1'

def test_spec_new_island(tmp_path):
    p = tmp_path / 't.kicad_pcb'; p.write_text(_pcb(track=False)); B = board.load(str(p))
    assert islands.find_islands(B, nets='GND', layers='F.Cu', emulate=True) == []
    spec = {'paths': [{'layer': 'F.Cu', 'net': 'SIG', 'w': 0.25, 'pts': [[14, -1], [14, 11]]}]}
    new = islands.islands_for_spec(B, spec)
    assert len(new) == 1 and new[0]['net'] == 'GND' and new[0]['fence'][0]['uuid'].startswith('spec:')
    ok = {'paths': [{'layer': 'F.Cu', 'net': 'SIG', 'w': 0.25, 'pts': [[14, 4], [18, 4]]}]}
    assert islands.islands_for_spec(B, ok) == []

def test_ipc_numbers():
    assert power.ipc2221_width(1, 10, 1, 'external') == pytest.approx(0.30, abs=0.02)
    assert 0.25 < power.ipc2152_width(1) < 0.35
    assert power.recommend(1)['ladder_mm'] == 0.3
    assert power.recommend(20)['zone'] is True
    assert power.ladder_up(0.31) == 0.35

def test_netclass_and_current():
    assert power.net_class('+48V_XT60') == 'PowerHV' and power.net_class('/+5V_X') == 'Power' and power.net_class('/DI_3') == 'Default'
    assert power.current_for('+48V_XT60', {'+48V*': 3.0, '+48V_XT60': 5.0}) == 5.0
    assert power.current_for('/+5V_A', {'+5V*': 2.0}) == 2.0

def test_check_power_tiny(tiny):
    f = power.check_power(tiny, {'SIG': 3.0})
    assert f and f[0]['status'] == 'FAIL' and f[0]['tracks']['min_w'] == 0.25
    assert power.stackup_copper(tiny)['B.Cu'] == 0.07

FX = os.path.join(os.environ.get('PCBKIT_FX', '/tmp/fx'), 'CentralController.kicad_pcb')
@pytest.mark.skipif(not os.path.exists(FX), reason='fixture missing')
def test_fixture_runs():
    B = board.load(FX)
    res = islands.find_islands(B, nets='GND', layers='In4.Cu')
    assert res and all(r['area'] >= 1.0 for r in res)
    assert isinstance(power.check_power(B, {'+48V*': 3.0}, zones=False), list)
