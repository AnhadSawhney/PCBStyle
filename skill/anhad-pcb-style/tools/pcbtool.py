#!/usr/bin/env python3
"""pcbtool — style-compliant KiCad routing/editing toolkit (anhad-pcb-style). Pure Python; KiCad only for drc/refill.
Docs: ../references/routing_tools.md.  Run `pcbtool.py <cmd> -h` for options.

 inspect   info        board summary (layers, nets, counts, via sizes, widths)
           pads        footprint pad rows / pitch / class           ratsnest   unrouted connections (cluster MST)
           capacity    tracks that fit across a cut line
 generate  escape      fanouts: stubs | via_row | via_lattice | qfn_spider | ep_vias  -> spec
           bus         pitch-preserving bus plan -> spec              route      negotiated router -> spec
 verify    check       spec: clearance + style lint (no spec: lint the board: constant width / necking / angles)
           islands     starved pour areas / dead islands + fix hints  power      current vs width (IPC-2152)
           ipc2152     width calculator                               drc        kicad-cli DRC run + summary (+ style overlay)
 write     apply       spec -> board (backup, idempotent by tag)      refill     headless zone refill (kicad-cli)
 schematic netcheck    PCB nets vs schematic (swaps separate)       schdiff    visual schematic diff between git revisions
 review    render      annotated per-layer PNGs                      consult    area render pack for the layout consultant
Workflow: generate spec -> check -> render+LOOK -> apply -> refill -> drc -> islands -> render."""
import json, os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def _info(argv):
    import argparse, collections
    from pcbkit.board import Board
    ap = argparse.ArgumentParser(prog='pcbtool info'); ap.add_argument('board'); a = ap.parse_args(argv)
    B = Board.load(a.board)
    print('file', a.board); print('copper', B.cu, 'bbox', [round(v, 2) for v in B.bbox()])
    print('pads %d tracks %d vias %d zones %d footprints %d nets %d' % (len(B.pads), len(B.tracks), len(B.vias), len(B.zones), len(B.footprints), len(B.nets)))
    print('via sizes', dict(collections.Counter((v['d'], v['drill']) for v in B.vias)))
    w = collections.Counter();
    for t in B.tracks:
        w[(t['layer'], t['w'])] += 1
    for l in B.cu:
        print('  %-7s widths %s' % (l, dict(sorted((k[1], n) for k, n in w.items() if k[0] == l))))
    return 0


def _consult(argv):
    """Render pack for the spatial-reasoning consultant: stacked + per-layer zooms of an area with nets labelled,
    optional spec overlay and question marks, plus a context JSON (what is where, rules, free capacity)."""
    import argparse, json
    from pcbkit.board import Board
    from pcbkit import render
    ap = argparse.ArgumentParser(prog='pcbtool consult')
    ap.add_argument('board'); ap.add_argument('--region', required=True, help='x0,y0,x1,y1')
    ap.add_argument('--layers', help='default: all copper'); ap.add_argument('--nets', help='comma list of nets to highlight (or regex with ~)')
    ap.add_argument('--spec', help='proposed spec to overlay'); ap.add_argument('--marks', help='json [{at,text,color}]')
    ap.add_argument('--question', default='', help='the question, written into the context file and the image title')
    ap.add_argument('--out', required=True, help='output folder')
    a = ap.parse_args(argv)
    os.makedirs(a.out, exist_ok=True)
    B = Board.load(a.board)
    reg = [float(v) for v in a.region.split(',')]
    lays = a.layers.split(',') if a.layers else B.cu
    nets = None
    if a.nets:
        if a.nets.startswith('~'):
            import re; rx = re.compile(a.nets[1:]); nets = sorted(n for n in B.nets if rx.search(n))
        else:
            nets = a.nets.split(',')
    spec = json.load(open(a.spec)) if a.spec else None
    marks = json.load(open(a.marks)) if a.marks else None
    title = (a.question[:90] + '…') if len(a.question) > 90 else a.question
    files = [render.render(B, os.path.join(a.out, 'stack.png'), layers=lays, region=reg, stack=True, highlight_nets=nets, spec=spec, marks=marks, title=title or 'stack')]
    for l in lays:
        files.append(render.render(B, os.path.join(a.out, 'layer_%s.png' % l.replace('.', '_')), layers=[l], region=reg, highlight_nets=nets, spec=spec, marks=marks, title=l))
    x0, y0, x1, y1 = reg
    inside = lambda p: x0 <= p[0] <= x1 and y0 <= p[1] <= y1
    ctx = {'board': os.path.basename(a.board), 'region': reg, 'question': a.question, 'layers': lays,
           'footprints': sorted({p['ref'] for p in B.pads if inside((p['x'], p['y']))}),
           'nets_in_area': sorted({t['net'] for t in B.tracks if inside(t['a']) or inside(t['b'])} | {p['net'] for p in B.pads if inside((p['x'], p['y']))} - {''}),
           'vias_in_area': sum(1 for v in B.vias if inside(v['at'])),
           'style_rules': ['octilinear 0/45/90 only, 45° chamfers', 'constant trace width, signals 0.25 mm, never neck down between vias',
                           'pitch-preserving buses with concentric 45° bends (stagger P·tan22.5°)', 'even spacing, centred between obstacles',
                           'minimal vias (0 preferred, ≤2/net), vias in neat rows/lattices', 'no pour islands: traces must not fence off pour areas',
                           'one via size 0.6/0.3', 'clearance 0.15 (HV 0.4), edge 0.5'],
           'images': [os.path.basename(f) for f in files]}
    if spec: ctx['spec_summary'] = {'paths': len(spec.get('paths', [])), 'vias': len(spec.get('vias', []))}
    json.dump(ctx, open(os.path.join(a.out, 'context.json'), 'w'), indent=1)
    print('\n'.join(files + [os.path.join(a.out, 'context.json')]))
    return 0


def _ask(argv):
    """Question pack for the layout consultant / designer: overview + annotated zooms + option images + ask.md."""
    import argparse
    from pcbkit.board import Board
    from pcbkit import render
    ap = argparse.ArgumentParser(prog='pcbtool ask')
    ap.add_argument('board'); ap.add_argument('--region', required=True, help='x0,y0,x1,y1 mm'); ap.add_argument('--out', required=True)
    ap.add_argument('--question', default=''); ap.add_argument('--refs', help='comma list of reference designators')
    ap.add_argument('--nets', help="comma list or ~regex of nets to highlight"); ap.add_argument('--points', help="'A:181.2,84.6;B:190,88'")
    ap.add_argument('--option', action='append', default=[], help='NAME:spec.json (repeatable)'); ap.add_argument('--marks', help='json [{at,text}]')
    ap.add_argument('--layers', help='comma list (default all copper)')
    a = ap.parse_args(argv)
    B = Board.load(a.board)
    opts = [tuple(o.split(':', 1)) for o in a.option]
    files = render.ask(B, a.board, [float(v) for v in a.region.split(',')], a.out, a.question, refs=[r for r in (a.refs or '').split(',') if r],
                       nets_arg=a.nets, points_arg=a.points, options=opts, marks=json.load(open(a.marks)) if a.marks else None,
                       layers=a.layers.split(',') if a.layers else None)
    print('\n'.join(files)); return 0


def _unmangle(argv):
    """Git Bash (MSYS) rewrites args that start with '/' into Windows paths ('/RE_N_22' -> 'C:/Program Files/Git/RE_N_22').
    Undo that for anything under the MSYS root that is not an existing file (net names, regexes)."""
    if os.name != 'nt': return argv
    roots = [r for r in (os.environ.get('EXEPATH'), os.environ.get('MSYSTEM_PREFIX') and os.path.dirname(os.environ['MSYSTEM_PREFIX']),
                         r'C:/Program Files/Git') if r]
    roots = sorted({os.path.normpath(r).replace('\\', '/').rstrip('/') + '/' for r in roots}, key=len, reverse=True)
    out = []
    for a in argv:
        b = a.replace('\\', '/')
        for r in roots:
            if b.lower().startswith(r.lower()) and not os.path.exists(a):
                a = '/' + b[len(r):]; break
        out.append(a)
    return out


def main(argv=None):
    argv = _unmangle(list(sys.argv[1:] if argv is None else argv))
    for st in (sys.stdout, sys.stderr):  # Windows consoles default to cp1252: reports use ≤ ° × etc.
        try: st.reconfigure(encoding='utf-8', errors='replace')
        except Exception: pass
    if not argv or argv[0] in ('-h', '--help', 'help'):
        print(__doc__); return 0
    cmd, rest = argv[0], argv[1:]
    from importlib import import_module
    M = lambda m: import_module('pcbkit.' + m)
    table = {
        'info': lambda r: _info(r),
        'schdiff': lambda r: M('schdiff').cli(r),
        'pads': lambda r: M('pads').cli(r),
        'ratsnest': lambda r: M('connect').cli(r),
        'capacity': lambda r: M('bus').cli(['capacity'] + r),
        'bus': lambda r: M('bus').cli(['bus'] + r),
        'escape': lambda r: M('escape').cli(r),
        'route': lambda r: M('route').cli(r),
        'check': lambda r: M('check').cli(r),
        'lint': lambda r: M('check').cli(r),
        'islands': lambda r: M('islands').cli(r),
        'power': lambda r: M('power').cli(r),
        'ipc2152': lambda r: M('power').cli_ipc2152(r),
        'irdrop': lambda r: M('irdrop').cli(r),
        'drc': lambda r: M('drc').cli(r if r and r[0] in ('run', 'refill') else ['run'] + r),
        'refill': lambda r: M('drc').cli(['refill'] + r),
        'apply': lambda r: M('edit').cli(r),
        'render': lambda r: M('render').cli(r),
        'consult': lambda r: _consult(r),
        'ask': lambda r: _ask(r),
        'netcheck': lambda r: M('netcheck').cli(r),
    }
    if cmd not in table:
        print('unknown command %r\n' % cmd + __doc__); return 2
    rc = table[cmd](rest)
    return rc or 0


if __name__ == '__main__':
    sys.exit(main())
