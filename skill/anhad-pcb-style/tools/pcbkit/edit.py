"""Safe, idempotent write-back of an edit spec (SPEC_FORMAT.md) to a .kicad_pcb, pure text edits.

apply(board_path, spec, out=None, ledger=None, backup=True) -> report dict
 - untouched parts of the file stay byte-identical
 - new items get deterministic uuids (uuid5 of tag + content) -> applying the same spec twice adds nothing
 - "tag": items added by an earlier apply of the same tag are removed first (ledger file <board>.pcbkit.json beside the board)
 - backup: copy to pcbkit_backups/<name>.<timestamp>.kicad_pcb before an in-place write; atomic replace
Close the board in KiCad first (or revert after), KiCad overwrites on save."""
import json, os, re, shutil, time, uuid
from . import sexpr
from .sexpr import num, q

NS = uuid.UUID('6f1c8a52-4d0e-4b8e-9a51-70636b6b6974')  # 'pcbkit'


def _uid(*parts):
    return str(uuid.uuid5(NS, '|'.join(str(p) for p in parts)))


def _net_ref(net, netcode):
    """KiCad 10 writes (net "name"); <=9 writes (net code "name")."""
    if netcode:
        if net not in netcode:
            raise KeyError('net not in board: %r' % net)
        return '(net %s %s)' % (netcode[net], q(net))
    return '(net %s)' % q(net)


def segment_text(a, b, w, layer, net, uid, netcode=None, ind='\t'):
    return ('%s(segment\n%s\t(start %s %s)\n%s\t(end %s %s)\n%s\t(width %s)\n%s\t(layer %s)\n%s\t%s\n%s\t(uuid %s)\n%s)\n'
            % (ind, ind, num(a[0]), num(a[1]), ind, num(b[0]), num(b[1]), ind, num(w), ind, q(layer), ind, _net_ref(net, netcode), ind, q(uid), ind))


def via_text(at, d, drill, net, uid, layers=('F.Cu', 'B.Cu'), netcode=None, ind='\t'):
    vt = '' if tuple(layers) == ('F.Cu', 'B.Cu') else ' blind'
    return ('%s(via%s\n%s\t(at %s %s)\n%s\t(size %s)\n%s\t(drill %s)\n%s\t(layers %s)\n%s\t%s\n%s\t(uuid %s)\n%s)\n'
            % (ind, vt, ind, num(at[0]), num(at[1]), ind, num(d), ind, num(drill), ind, ' '.join(q(l) for l in layers), ind,
               _net_ref(net, netcode), ind, q(uid), ind))


def zone_text(z, uid, netcode=None, ind='\t'):
    pts = ' '.join('(xy %s %s)' % (num(x), num(y)) for x, y in z['pts'])
    netpart = _net_ref(z['net'], netcode)
    if netcode:
        netpart += '\n%s\t(net_name %s)' % (ind, q(z['net']))
    fil = z.get('fillet', 0.35)
    smooth = ('\n%s\t\t(smoothing fillet)\n%s\t\t(radius %s)' % (ind, ind, num(fil))) if fil else ''
    name = ('\n%s\t(name %s)' % (ind, q(z['name']))) if z.get('name') else ''
    return ('%s(zone\n%s\t%s\n%s\t(layer %s)\n%s\t(uuid %s)%s\n%s\t(hatch edge 0.5)\n%s\t(priority %d)\n'
            '%s\t(connect_pads yes\n%s\t\t(clearance %s)\n%s\t)\n%s\t(min_thickness %s)\n%s\t(filled_areas_thickness no)\n'
            '%s\t(fill yes\n%s\t\t(thermal_gap 0.2)\n%s\t\t(thermal_bridge_width 0.2)%s\n%s\t\t(island_removal_mode 0)\n%s\t)\n'
            '%s\t(polygon\n%s\t\t(pts\n%s\t\t\t%s\n%s\t\t)\n%s\t)\n%s)\n'
            % (ind, ind, netpart, ind, q(z['layer']), ind, q(uid), name, ind, ind, int(z.get('priority', 10)),
               ind, ind, num(z.get('clearance', 0.15)), ind, ind, num(z.get('min_thickness', 0.25)), ind,
               ind, ind, ind, smooth, ind, ind, ind, ind, ind, pts, ind, ind, ind))


def _top_index(text):
    """uuid -> (head, s, e) of top-level items; also footprint spans by reference."""
    by_uuid, fps = {}, {}
    for head, s, e in sexpr.spans(text, 1):
        if head in ('segment', 'arc', 'via', 'zone', 'gr_line', 'gr_arc', 'group'):
            u = sexpr.child_uuid(text, s, e)
            if u: by_uuid[u] = (head, s, e)
        elif head in ('footprint', 'module'):
            m = re.search(r'\(property\s+"Reference"\s+"((?:[^"\\]|\\.)*)"', text[s:e]) or re.search(r'\(fp_text\s+reference\s+"?([^"\s)]+)', text[s:e])
            if m: fps[m.group(1)] = (s, e)
    return by_uuid, fps


def _replace_net(node_text, net, netcode):
    new = _net_ref(net, netcode)
    out, n = re.subn(r'\(net\s+(?:\d+\s+)?"(?:[^"\\]|\\.)*"\s*\)|\(net\s+\d+\s*\)', new, node_text, count=1)
    if n == 0:  # unconnected pad: add a net after its layers/at line
        out = re.sub(r'(\(layers[^)]*\))', r'\1 ' + new, node_text, count=1)
    return out


def ledger_path(board_path):
    return board_path + '.pcbkit.json'


def build(board_text, spec, netcode=None, prev_uuids=()):
    """Return (new_text, added_uuids, stats). Pure function on text."""
    tag = spec.get('tag', '')
    by_uuid, fps = _top_index(board_text)
    edits = []  # (s, e, replacement)
    stats = {'deleted': 0, 'added': 0, 'skipped_existing': 0, 'setnet': 0, 'padnet': 0, 'missing': []}
    dele = set(spec.get('delete_uuids', [])) | set(prev_uuids)
    for u in dele:
        if u in by_uuid:
            h, s, e = by_uuid[u]
            # swallow the line's leading whitespace and trailing newline
            ls = board_text.rfind('\n', 0, s) + 1
            le = e + 1 if board_text[e:e + 1] == '\n' else e
            edits.append((ls if board_text[ls:s].strip() == '' else s, le, '')); stats['deleted'] += 1
        elif u in spec.get('delete_uuids', []):
            stats['missing'].append(u)
    for sn in spec.get('setnet', []):
        if sn['uuid'] in by_uuid and sn['uuid'] not in dele:
            h, s, e = by_uuid[sn['uuid']]
            edits.append((s, e, _replace_net(board_text[s:e], sn['net'], netcode))); stats['setnet'] += 1
        else:
            stats['missing'].append(sn['uuid'])
    # pad nets: edit inside footprint spans
    pn_by_ref = {}
    for p in spec.get('padnet', []):
        pn_by_ref.setdefault(p['ref'], {})[str(p['pad'])] = p['net']
    for ref, m in pn_by_ref.items():
        if ref not in fps:
            stats['missing'].append(ref); continue
        fs, fe = fps[ref]
        for head, s, e in sexpr.spans(board_text, 1, fs, fe):
            if head != 'pad': continue
            mm = re.match(r'\(pad\s+"?((?:[^"\\\s]|\\.)*)"?', board_text[s:e])
            if mm and mm.group(1) in m:
                edits.append((s, e, _replace_net(board_text[s:e], m[mm.group(1)], netcode))); stats['padnet'] += 1
    # new items
    add, added = [], []
    def new(kind, uid, txt):
        if uid in by_uuid and uid not in dele:
            stats['skipped_existing'] += 1; return
        add.append(txt); added.append(uid); stats['added'] += 1
    for k, p in enumerate(spec.get('paths', [])):
        pts = p['pts']
        for i, (a, b) in enumerate(zip(pts, pts[1:])):
            if abs(a[0] - b[0]) < 1e-6 and abs(a[1] - b[1]) < 1e-6: continue
            uid = _uid(tag, 'seg', p['layer'], p['net'], p['w'], num(a[0]), num(a[1]), num(b[0]), num(b[1]))
            new('seg', uid, segment_text(a, b, p['w'], p['layer'], p['net'], uid, netcode))
    for v in spec.get('vias', []):
        uid = _uid(tag, 'via', v['net'], num(v['at'][0]), num(v['at'][1]))
        new('via', uid, via_text(v['at'], v.get('d', 0.6), v.get('drill', 0.3), v['net'], uid, tuple(v.get('layers', ('F.Cu', 'B.Cu'))), netcode))
    for z in spec.get('zones', []):
        uid = _uid(tag, 'zone', z['layer'], z['net'], json.dumps(z['pts']))
        new('zone', uid, zone_text(z, uid, netcode))
    # sanity: overlapping edits
    edits.sort()
    for (s1, e1, _), (s2, e2, _) in zip(edits, edits[1:]):
        if s2 < e1: raise ValueError('overlapping edits (same item deleted and retargeted?)')
    out, last = [], 0
    for s, e, r in edits:
        out.append(board_text[last:s]); out.append(r); last = e
    out.append(board_text[last:])
    text = ''.join(out)
    if add:
        k = text.rstrip().rfind(')')
        text = text[:k] + ''.join(add) + text[k:]
    return text, added, stats


def apply(board_path, spec, out=None, ledger=None, backup=True):
    from .board import Board
    text = open(board_path, encoding='utf-8').read()
    B = Board.load(board_path)
    netcode = B.netcode if B.netcode else None
    for item in spec.get('paths', []) + spec.get('vias', []) + spec.get('zones', []) + spec.get('setnet', []) + spec.get('padnet', []):
        if item['net'] in spec.get('newnets', []): continue
        if item['net'] not in B.nets and not netcode and item['net'] not in {p['net'] for p in B.pads}:
            # KiCad 10 boards without a net table accept any name, but a typo would create a floating net: refuse
            raise KeyError('net not on board: %r' % item['net'])
    lp = ledger or ledger_path(out or board_path)
    L = json.load(open(lp)) if os.path.exists(lp) else {}
    tag = spec.get('tag')
    prev = L.get(tag, {}).get('uuids', []) if tag else []
    if netcode and spec.get('newnets'):
        # old (<=KiCad 9) formats keep a net table: append new nets with fresh codes
        nxt = max(int(c) for c in netcode.values()) + 1; add = ''
        for n in spec['newnets']:
            if n not in netcode:
                netcode[n] = str(nxt); add += '\t(net %d %s)\n' % (nxt, sexpr.q(n)); nxt += 1
        if add:
            m = list(re.finditer(r'\n\t\(net \d+ [^\n]*\)', text))
            k = m[-1].end() + 1 if m else text.index('\n') + 1
            text = text[:k] + add + text[k:]
    new_text, added, stats = build(text, spec, netcode, prev)
    dst = out or board_path
    if backup and dst == board_path:
        bd = os.path.join(os.path.dirname(os.path.abspath(board_path)), 'pcbkit_backups'); os.makedirs(bd, exist_ok=True)
        stats['backup'] = os.path.join(bd, '%s.%s.kicad_pcb' % (os.path.basename(board_path)[:-10], time.strftime('%Y%m%d_%H%M%S')))
        shutil.copy2(board_path, stats['backup'])
    tmp = dst + '.tmp'
    open(tmp, 'w', encoding='utf-8', newline='').write(new_text)
    os.replace(tmp, dst)
    if tag:
        L[tag] = {'uuids': added, 'time': time.strftime('%Y-%m-%d %H:%M:%S'), 'stats': {k: v for k, v in stats.items() if k != 'missing'}}
        json.dump(L, open(lp, 'w'), indent=1)
    stats['out'] = dst
    return stats


def cli(argv):
    import argparse
    ap = argparse.ArgumentParser(prog='pcbtool apply', description='apply an edit spec to a board (backup + idempotent)')
    ap.add_argument('board'); ap.add_argument('spec', nargs='+', help='one or more spec json files (applied in order)')
    ap.add_argument('--out', help='write to this file instead of in place')
    ap.add_argument('--tag', help='override/assign spec tag (re-apply replaces earlier items of this tag)')
    ap.add_argument('--no-backup', action='store_true')
    ap.add_argument('--force', action='store_true', help='apply even if `check` finds clearance/style errors')
    a = ap.parse_args(argv)
    src = a.board
    for sp in a.spec:
        spec = json.load(open(sp))
        if a.tag: spec['tag'] = a.tag
        if not a.force:
            from . import check
            rep = check.check_spec(src, spec)
            if rep['errors']:
                print(check.format_report(rep)); print('refusing to apply (use --force to override)'); return 2
        st = apply(src, spec, out=a.out, backup=not a.no_backup)
        print(sp, json.dumps(st))
        if a.out: src = a.out
    return 0
