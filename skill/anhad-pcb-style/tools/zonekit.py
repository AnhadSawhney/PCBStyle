#!/usr/bin/env python3
"""zonekit.py tangent|pools|voronoi BOARD -o OUT.kicad_pcb [--spec S.json] [--set key=value ...] [--png P.png] [--zoom x0,y0,x1,y1] [--no-kicad]
Full-coverage zones on a copy of a board. Doc: references/zonekit.md"""
import argparse, json, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def main(av=None):
    a = argparse.ArgumentParser(prog='zonekit.py', description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument('cmd', choices=['tangent', 'pools', 'voronoi']); a.add_argument('board'); a.add_argument('-o', '--out', required=True)
    a.add_argument('--spec', default=''); a.add_argument('--set', action='append', default=[], metavar='K=V'); a.add_argument('--png'); a.add_argument('--zoom'); a.add_argument('--outlines', action='store_true'); a.add_argument('--no-kicad', action='store_true')
    a = a.parse_args(av)
    from zonekit import common as Z
    if os.path.exists(a.out) and os.path.realpath(a.out) == os.path.realpath(a.board) and not os.path.basename(a.board).startswith('zk_'): sys.exit('refused: -o must be another file (or a working copy named zk_*)')
    sp = Z.load_spec(a.spec); sp = {**{k: v for k, v in sp.items() if k not in ('tangent', 'pools', 'voronoi')}, **sp.get(a.cmd, {}), '_all': sp}
    for kv in a.set:
        k, v = kv.split('=', 1)
        try: sp[k] = json.loads(v)
        except ValueError:
            try: sp[k] = float(v)
            except ValueError: sp[k] = v
    t = time.time(); B = Z.model.Board(a.board); mod = __import__('zonekit.' + a.cmd, fromlist=['run']); out, draw = mod.run(B, sp, a.out, not a.no_kicad)
    print('\n'.join(out)); png = a.png or os.path.splitext(a.out)[0] + '_%s.png' % a.cmd; zoom = tuple(float(v) for v in a.zoom.split(',')) if a.zoom else None
    print('picture', draw(png, zoom, a.outlines)); print('board', a.out, '| %.0f s' % (time.time() - t))


if __name__ == '__main__': main()
