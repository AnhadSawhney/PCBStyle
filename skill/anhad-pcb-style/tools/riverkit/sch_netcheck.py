"""usage: python sch_netcheck.py <sch> <changes.json> [original.kicad_sch]
Exports netlist via kicad-cli (temp file next to each sch), verifies requested pin nets, and lists any other pin whose net
differs from the original's netlist. Exit 1 on failure."""
import sys, os, json, subprocess, re
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sch_apply import parse, kids, head
import shutil
CLI = os.environ.get("PCBKIT_KICAD_CLI") or shutil.which("kicad-cli") or r"C:\Program Files\KiCad\10.0\bin\kicad-cli.exe"
def pinnets(sch):
    out = os.path.join(os.path.dirname(os.path.abspath(sch)), '_tmp_netcheck_%d.net' % os.getpid())
    subprocess.run([CLI, 'sch', 'export', 'netlist', '--format', 'kicadsexpr', '-o', out, sch], check=True, capture_output=True)
    t = open(out, encoding='utf8').read(); os.remove(out)
    tree = parse(t); m = {}
    for net in kids(kids(tree, 'nets')[0], 'net'):
        name = kids(net, 'name')[0][1][0]
        for nd in kids(net, 'node'):
            m[(kids(nd, 'ref')[0][1][0], kids(nd, 'pin')[0][1][0])] = name
    return m
if __name__ == '__main__':
    sch, ch = sys.argv[1], json.load(open(sys.argv[2])); new = pinnets(sch); bad = 0
    req = {(r, p): n for r, d in ch.items() for p, n in d.items()}
    for k, n in sorted(req.items()):
        if new.get(k) != n: bad += 1; print('FAIL', k, 'is', new.get(k), 'want', n)
    print('requested pins ok: %d/%d' % (len(req) - bad, len(req)))
    if len(sys.argv) > 3:
        old = pinnets(sys.argv[3]); unexpected = 0
        for k in sorted(set(old) | set(new)):
            if old.get(k) != new.get(k) and k not in req:
                unexpected += 1; print('UNEXPECTED CHANGE', k, old.get(k), '->', new.get(k))
        print('unexpected changed pins:', unexpected); bad += unexpected
        print('requested pins whose net actually changed:', sum(1 for k in req if old.get(k) != new.get(k)))
    sys.exit(1 if bad else 0)
