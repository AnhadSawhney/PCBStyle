import os, sys, pytest
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from pcbkit import board, irdrop

PCB = '''(kicad_pcb (version 20240108) (generator "t")
 (layers (0 "F.Cu" signal) (31 "B.Cu" signal) (44 "Edge.Cuts" user))
 (net 0 "") (net 1 "N")
 (footprint "x" (layer "F.Cu") (at 0 0) (property "Reference" "J1") (uuid "a")
  (pad "1" smd rect (at 0.05 0.5) (size 0.1 1) (layers "F.Cu") (net 1 "N")))
 (footprint "x" (layer "F.Cu") (at 0 0) (property "Reference" "J2") (uuid "b")
  (pad "1" smd rect (at 9.95 0.5) (size 0.1 1) (layers "F.Cu") (net 1 "N")))
 (zone (net 1) (net_name "N") (layer "F.Cu") (uuid "z") (priority 0) (min_thickness 0.1)
  (fill yes) (polygon (pts (xy 0 0) (xy 10 0) (xy 10 1) (xy 0 1)))
  (filled_polygon (layer "F.Cu") (pts (xy 0 0) (xy 10 0) (xy 10 1) (xy 0 1))))
)'''


def test_strip_resistance(tmp_path):
    p = tmp_path / 's.kicad_pcb'; p.write_text(PCB)
    B = board.load(str(p))
    r = irdrop.run(B, 'N', ['J1'], ['J2:1.0'], grid=0.05, region=(-0.5, -0.5, 10.5, 1.5), verbose=False)
    expect = 1.72e-8 * 0.0098 / (1e-3 * 35e-6) * 1000   # mOhm for the 9.8 mm between pad inner edges... ~4.9
    drop = r['max_drop_mV']
    assert drop == pytest.approx(4.914, rel=0.05), (drop, expect)
    assert r['sinks'][0]['connected']


def test_unconnected_sink_warns(tmp_path):
    p = tmp_path / 's.kicad_pcb'
    p.write_text(PCB.replace('(xy 10 0) (xy 10 1)', '(xy 5 0) (xy 5 1)'))   # fill cut at 5 mm -> sink island
    B = board.load(str(p))
    r = irdrop.run(B, 'N', ['J1'], ['J2:1.0'], grid=0.1, region=(-0.5, -0.5, 10.5, 1.5), verbose=False)
    assert not r['sinks'][0]['connected'] and r['warnings']
