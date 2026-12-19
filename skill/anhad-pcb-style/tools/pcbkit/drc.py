"""DRC via kicad-cli: run_drc, summarize, refill.  CLI: python -m pcbkit.drc {run,refill} ..."""
import argparse, collections, json, os, re, shutil, sys, tempfile, time
from . import kicad


def _overlay_rules(board_path, overlay, tmp):
    base = os.path.splitext(board_path)[0]
    name = os.path.basename(base)
    shutil.copy(board_path, os.path.join(tmp, name + '.kicad_pcb'))
    for ext in ('.kicad_pro',):
        if os.path.exists(base + ext): shutil.copy(base + ext, os.path.join(tmp, name + ext))
    dru = base + '.kicad_dru'
    txt = open(dru).read() if os.path.exists(dru) else '(version 1)\n'
    add = open(overlay).read()
    add = re.sub(r'^\s*\(version\s+1\)\s*$', '', add, flags=re.M)
    open(os.path.join(tmp, name + '.kicad_dru'), 'w').write(txt.rstrip() + '\n' + add + '\n')
    return os.path.join(tmp, name + '.kicad_pcb')


def run_drc(board_path, out_json=None, refill=True, parity=False, extra_rules=None, timeout=900):
    """Run kicad-cli DRC -> report dict (also has '_runtime_s'). Needs .kicad_pro/.kicad_dru beside the board."""
    board_path = os.path.abspath(board_path)
    tmp = None; work = board_path
    if extra_rules:
        tmp = tempfile.mkdtemp(prefix='pcbkit_drc_', dir=os.path.dirname(board_path))
        work = _overlay_rules(board_path, os.path.abspath(extra_rules), tmp)
    out = os.path.abspath(out_json) if out_json else os.path.splitext(work)[0] + '.drc.json'
    argv = kicad.kicad_cli() + ['pcb', 'drc', '--format', 'json', '--severity-all']
    if refill: argv.append('--refill-zones')
    if parity: argv.append('--schematic-parity')
    argv += ['-o', out, work]
    t0 = time.time()
    try:
        rc, so, se = kicad.run(argv, timeout, cwd=os.path.dirname(work))
        if not os.path.exists(out):
            raise RuntimeError(f'kicad-cli drc failed rc={rc}: {se[-500:]} {so[-500:]}')
        rep = json.load(open(out))
        rep['_runtime_s'] = round(time.time() - t0, 1)
        return rep
    finally:
        if tmp: shutil.rmtree(tmp, ignore_errors=True)


def _netof(desc):
    m = re.search(r'\[([^\]]+)\]', desc or '')
    return m.group(1) if m else '?'


def _items(r):
    return [(it.get('description', ''), round(it['pos']['x'], 2), round(it['pos']['y'], 2)) for it in r.get('items', [])]


def summarize(report, net_regex=None, baseline=None):
    """-> (summary dict, text). baseline = report or summary dict (or json path)."""
    if isinstance(baseline, str): baseline = json.load(open(baseline))
    unc = report.get('unconnected_items', [])
    bynet = collections.Counter(_netof(i['items'][0]['description']) if i.get('items') else '?' for i in unc)
    types = collections.defaultdict(lambda: collections.Counter())
    for key in ('violations', 'schematic_parity'):
        for v in report.get(key, []):
            types[v['type']][v['severity']] += 1
    S = {'unconnected': len(unc), 'unconnected_by_net': dict(bynet.most_common()),
         'violations': {t: dict(c) for t, c in types.items()}}
    L = [f"unconnected {len(unc)}"]
    if bynet: L.append('  by net: ' + ', '.join(f'{n}:{c}' for n, c in bynet.most_common(15)) + (' ...' if len(bynet) > 15 else ''))
    for t, c in sorted(types.items(), key=lambda x: -sum(x[1].values())):
        L.append(f"  {t}: " + ' '.join(f'{s}={n}' for s, n in c.items()))
    if baseline is not None:
        if 'violations' in baseline and isinstance(baseline['violations'], dict):
            bt = {t: sum(c.values()) for t, c in baseline['violations'].items()}; bu = baseline.get('unconnected', 0)
        else:
            bs, _ = summarize(baseline); bt = {t: sum(c.values()) for t, c in bs['violations'].items()}; bu = bs['unconnected']
        d = {}
        for t in set(bt) | {t for t in types}:
            n = sum(types[t].values()) if t in types else 0
            if n != bt.get(t, 0): d[t] = n - bt.get(t, 0)
        d['unconnected'] = len(unc) - bu
        S['delta'] = d
        L.append('delta vs baseline: ' + ', '.join(f'{t}:{v:+d}' for t, v in d.items() if v) if any(d.values()) else 'delta vs baseline: none')
    if net_regex:
        rx = re.compile(net_regex); S['matches'] = []
        for i in unc:
            if any(rx.search(x['description']) for x in i.get('items', [])):
                S['matches'].append({'kind': 'unconnected', 'items': _items(i)}); L.append('U ' + str(_items(i)))
        for key in ('violations',):
            for v in report.get(key, []):
                if any(rx.search(x['description']) for x in v.get('items', [])):
                    S['matches'].append({'kind': v['type'], 'severity': v['severity'], 'items': _items(v)})
                    L.append(f"{v['severity'][0].upper()} {v['type']} {_items(v)}")
    if '_runtime_s' in report: S['runtime_s'] = report['_runtime_s']; L.append(f"runtime {report['_runtime_s']}s")
    return S, '\n'.join(L)


def refill(board_path, out_path=None, timeout=900):
    """Refill zones headless (kicad-cli pcb drc --refill-zones --save-board on a copy). In-place keeps a backup in pcbkit_backups/."""
    board_path = os.path.abspath(board_path)
    d = os.path.dirname(board_path)
    tmp = tempfile.mkdtemp(prefix='pcbkit_refill_', dir=d)
    try:
        base = os.path.splitext(board_path)[0]
        name = os.path.basename(base)
        for ext in ('.kicad_pcb', '.kicad_pro', '.kicad_dru'):
            if os.path.exists(base + ext): shutil.copy(base + ext, os.path.join(tmp, name + ext))
        w = os.path.join(tmp, name + '.kicad_pcb')
        rc, so, se = kicad.run(kicad.kicad_cli() + ['pcb', 'drc', '--refill-zones', '--save-board', '--format', 'json',
                                '-o', os.path.join(tmp, 'r.json'), w], timeout, cwd=tmp)
        if not os.path.exists(os.path.join(tmp, 'r.json')): raise RuntimeError(f'refill failed rc={rc} {se[-500:]}')
        if out_path is None:
            bk = os.path.join(d, 'pcbkit_backups'); os.makedirs(bk, exist_ok=True)
            shutil.copy(board_path, os.path.join(bk, name + '.prerefill.kicad_pcb'))
            out_path = board_path
        shutil.copy(w, out_path)
        return out_path
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def cli(argv=None):
    ap = argparse.ArgumentParser(prog='pcbtool drc')
    sub = ap.add_subparsers(dest='cmd', required=True)
    r = sub.add_parser('run'); r.add_argument('board'); r.add_argument('-o', '--out')
    r.add_argument('--no-refill', action='store_true'); r.add_argument('--parity', action='store_true')
    r.add_argument('--rules', help='overlay .kicad_dru (e.g. templates/anhad_style.kicad_dru)')
    r.add_argument('--nets', help='regex to list matching items'); r.add_argument('--baseline', help='previous drc json')
    r.add_argument('--timeout', type=int, default=900)
    f = sub.add_parser('refill'); f.add_argument('board'); f.add_argument('-o', '--out')
    a = ap.parse_args(argv)
    if a.cmd == 'run':
        rep = run_drc(a.board, a.out, not a.no_refill, a.parity, a.rules, a.timeout)
        S, txt = summarize(rep, a.nets, a.baseline); print(txt)
    else:
        print(refill(a.board, a.out))
    return 0


if __name__ == '__main__':
    sys.exit(cli())
