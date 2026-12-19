"""netcheck: compare board pad nets against the schematic netlist (kicad-cli export).
usage: pcbtool.py netcheck BOARD [--sch ROOT.kicad_sch] [--netlist f.net] [--swaps swaps.json] [--json out]
Categories: MISMATCH, MISSING_ON_BOARD, EXTRA_ON_BOARD, NET_RENAMED, SWAP (intentional-looking permutations
within one footprint; ALLOWED if matched by --swaps {"allowed":[{"ref":..},{"net_regex":..}]})."""
import argparse, json, os, re, sys, tempfile
from collections import defaultdict, Counter
from . import kicad, sexpr
from .board import Board


def _norm(n):
    n = n or ''
    return '' if (n.startswith('unconnected-') or n.startswith('unconnected_')) else n


def _kd(node, key):
    return [c for c in node if isinstance(c, list) and c and c[0] == key]


def parse_netlist(text):
    root = sexpr.parse(text)
    sch, comps = {}, set()
    for c in _kd(_kd(root, 'components')[0] if _kd(root, 'components') else [], 'comp'):
        r = _kd(c, 'ref')
        if r: comps.add(r[0][1])
    for nets in _kd(root, 'nets'):
        for n in _kd(nets, 'net'):
            nm = _kd(n, 'name')[0][1]
            for nd in _kd(n, 'node'):
                sch[(_kd(nd, 'ref')[0][1], str(_kd(nd, 'pin')[0][1]))] = _norm(nm)
    return sch, comps


def compare(sch, comps, bpads, allowed=None):
    allowed = allowed or []
    out = {k: [] for k in ('MISMATCH', 'MISSING_ON_BOARD', 'EXTRA_ON_BOARD', 'NET_RENAMED', 'SWAP')}
    brd = {}
    for p in bpads:
        k = (p['ref'], str(p['num']))
        n = _norm(p['net'])
        if k not in brd or (n and not brd[k]): brd[k] = n
    brefs = {k[0] for k in brd}
    mism = []
    for k, sn in sch.items():
        if k not in brd:
            out['MISSING_ON_BOARD'].append({'ref': k[0], 'pin': k[1], 'sch': sn,
                                            'why': 'footprint absent' if k[0] not in brefs else 'pad absent'})
        elif brd[k] != sn:
            mism.append((k, sn, brd[k]))
    for k, bn in brd.items():
        if bn and k not in sch:
            out['EXTRA_ON_BOARD'].append({'ref': k[0], 'pin': k[1], 'board': bn,
                                          'why': 'ref not in schematic' if k[0] not in comps else 'schematic pin unconnected'})
    # renames: schematic net whose every pad carries one same different board net, and that board net is not used by other sch nets
    by_s = defaultdict(list)
    for k, sn in sch.items():
        if sn and k in brd: by_s[sn].append(k)
    mset = {m[0] for m in mism}
    renamed = {}
    for sn, ks in by_s.items():
        bs = {brd[k] for k in ks}
        if len(bs) == 1 and next(iter(bs)) and next(iter(bs)) != sn and all(k in mset for k in ks):
            renamed[sn] = next(iter(bs))
    bn_use = Counter(renamed.values())
    rn_keys = set()
    for sn, bn in renamed.items():
        if bn_use[bn] == 1 and not any(s2 == bn for s2 in by_s):
            out['NET_RENAMED'].append({'sch': sn, 'board': bn, 'pins': [f'{r}.{p}' for r, p in sorted(by_s[sn])]})
            rn_keys |= set(by_s[sn])
    rest = [m for m in mism if m[0] not in rn_keys]
    left = []
    perref = defaultdict(list)
    for m in rest: perref[m[0][0]].append(m)
    for ref, ms in sorted(perref.items()):
        sset = Counter(m[1] for m in ms); bset = Counter(m[2] for m in ms)
        if sset == bset and len(ms) > 1:
            al = any(('ref' in a and a['ref'] == ref) or ('net_regex' in a and any(re.search(a['net_regex'], m[1]) for m in ms))
                     for a in allowed)
            out['SWAP'].append({'ref': ref, 'allowed': al, 'cycles': cycles(ms),
                                'pins': [{'pin': m[0][1], 'sch': m[1], 'board': m[2]} for m in ms]})
        else:
            left.extend(ms)
    # cross-footprint permutation: group leftovers by net family (name minus trailing digits)
    fam = defaultdict(list)
    for m in left: fam[re.sub(r'\d+$', '', m[1]) if m[1] == m[1] and re.sub(r'\d+$', '', m[1]) == re.sub(r'\d+$', '', m[2]) else None].append(m)
    for f, ms in fam.items():
        if f is not None and len(ms) > 1 and Counter(m[1] for m in ms) == Counter(m[2] for m in ms):
            refs = sorted({m[0][0] for m in ms})
            al = any(('ref' in a and a['ref'] in refs) or ('net_regex' in a and any(re.search(a['net_regex'], m[1]) for m in ms)) for a in allowed)
            out['SWAP'].append({'ref': '+'.join(refs), 'allowed': al, 'cycles': [f'{m[0][0]}.{m[0][1]}: {m[1]} -> {m[2]}' for m in ms],
                                'pins': [{'pin': f'{m[0][0]}.{m[0][1]}', 'sch': m[1], 'board': m[2]} for m in ms]})
        else:
            for k, sn, bn in ms:
                out['MISMATCH'].append({'ref': k[0], 'pin': k[1], 'sch': sn, 'board': bn})
    return out


def cycles(ms):
    """describe permutation: pins whose nets move around; chain net X (sch) -> board net on that pin."""
    return [f'pin {m[0][1]}: {m[1] or "<none>"} -> {m[2] or "<none>"}' for m in sorted(ms, key=lambda m: (len(m[0][1]), m[0][1]))]


def cli(argv):
    ap = argparse.ArgumentParser(prog='netcheck')
    ap.add_argument('board'); ap.add_argument('--sch'); ap.add_argument('--netlist')
    ap.add_argument('--swaps'); ap.add_argument('--json')
    a = ap.parse_args(argv)
    board = os.path.abspath(a.board)
    nl = a.netlist
    if not nl:
        sch = os.path.abspath(a.sch or os.path.splitext(board)[0] + '.kicad_sch')
        nl = os.path.join(tempfile.mkdtemp(prefix='netcheck_', dir='/tmp'), 'out.net')
        rc, so, se = kicad.run(kicad.kicad_cli() + ['sch', 'export', 'netlist', '--format', 'kicadsexpr', '-o', nl, sch],
                               cwd=os.path.dirname(sch))
        if rc != 0 or not os.path.exists(nl):
            print('netlist export failed:', se or so); return 2
    sn, comps = parse_netlist(open(nl, encoding='utf-8').read())
    allowed = json.load(open(a.swaps)).get('allowed', []) if a.swaps else []
    B = Board.load(board)
    r = compare(sn, comps, B.pads, allowed)
    print(f'netcheck {os.path.basename(board)}: {len(sn)} sch pins')
    print('SWAPS (permutations within a footprint): %d footprint(s)' % len(r['SWAP']))
    for s in r['SWAP']:
        print(f"  {s['ref']} {'[ALLOWED]' if s['allowed'] else '[unlisted]'} {len(s['pins'])} pins")
        for c in s['cycles']: print('    ' + c)
    for k in ('MISMATCH', 'MISSING_ON_BOARD', 'EXTRA_ON_BOARD', 'NET_RENAMED'):
        print(f'{k}: {len(r[k])}')
        for e in r[k][:60]: print('  ' + json.dumps(e))
        if len(r[k]) > 60: print(f'  ... {len(r[k]) - 60} more')
    if a.json: json.dump(r, open(a.json, 'w'), indent=1)
    return 1 if (r['MISMATCH'] or r['MISSING_ON_BOARD'] or r['EXTRA_ON_BOARD'] or any(not s['allowed'] for s in r['SWAP'])) else 0
