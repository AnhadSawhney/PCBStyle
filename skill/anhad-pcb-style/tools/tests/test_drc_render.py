import os, sys, json, shutil, pytest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from pcbkit import board, drc, render, kicad

FX = os.environ.get('PCBKIT_FX', '/tmp/fx')
MZ = f'{FX}/CentralControllerMezzanine.kicad_pcb'
CC = f'{FX}/CentralController.kicad_pcb'
OVERLAY = os.path.join(os.path.dirname(__file__), '..', '..', 'templates', 'anhad_style.kicad_dru')
pytestmark = pytest.mark.skipif(not os.path.exists(MZ), reason='fixtures missing')


def test_kicad_locate():
    assert kicad.kicad_cli() and kicad.kicad_python()


def test_render_panels_and_stack(tmp_path):
    B = board.load(MZ)
    p = render.render(B, str(tmp_path / 'a.png'), layers=['F.Cu', 'In4.Cu', 'B.Cu'], region=[160, 70, 200, 95], title='t')
    q = render.render(B, str(tmp_path / 'b.png'), layers=['F.Cu', 'B.Cu'], region=[160, 70, 200, 95], stack=True,
                      marks=[{'at': [180, 80], 'text': 'x'}], spec={'paths': [{'layer': 'F.Cu', 'w': .25, 'pts': [[170, 75], [175, 80]]}]})
    assert os.path.getsize(p) > 10000 and os.path.getsize(q) > 10000


def test_summarize_synthetic():
    rep = {'unconnected_items': [{'items': [{'description': 'Pad 1 [GND] of U1', 'pos': {'x': 1, 'y': 2}}]}],
           'violations': [{'type': 'clearance', 'severity': 'error', 'items': [{'description': 'Track [GND]', 'pos': {'x': 3, 'y': 4}}]}]}
    S, txt = drc.summarize(rep, net_regex='GND', baseline={'unconnected': 3, 'violations': {'clearance': {'error': 1}}})
    assert S['unconnected'] == 1 and S['delta']['unconnected'] == -2 and len(S['matches']) == 2


@pytest.mark.slow
def test_drc_cc(tmp_path):
    rep = drc.run_drc(CC, str(tmp_path / 'r.json'))
    S, txt = drc.summarize(rep)
    print(txt)
    assert S['violations'].get('courtyards_overlap') and S['unconnected'] > 0
    B = board.load(CC)
    render.render_drc(B, rep, str(tmp_path / 'd.png'), region=[0, 0, 60, 60], layers=['F.Cu', 'B.Cu'])


@pytest.mark.slow
def test_drc_overlay_leaves_original(tmp_path):
    before = open(f'{FX}/CentralController.kicad_dru').read()
    drc.run_drc(CC, str(tmp_path / 'o.json'), extra_rules=OVERLAY)
    assert open(f'{FX}/CentralController.kicad_dru').read() == before
    assert not [d for d in os.listdir(FX) if d.startswith('pcbkit_drc_')]


@pytest.mark.slow
def test_refill_copy(tmp_path):
    out = drc.refill(MZ, str(tmp_path / 'mz.kicad_pcb'))
    assert os.path.getsize(out) > 1e5
