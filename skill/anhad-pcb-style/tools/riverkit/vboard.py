"""Virtual board = board dump + routing specs (new tracks / vias, minus delete_uuids), without touching the real board.
Use it for connectivity checks, pin assignment, renders, metrics and the power run before anything is applied.
usage: vboard.py base_dump.json out.json spec.json [spec.json ...]
import: merged(base, specs) -> (dump dict, sorted deleted uuids); new items carry 'new': <spec file> and uuid 'new:<spec>:<i>:<k>'."""
import json, sys
def merged(base, specs, default_w=0.25):
    d = json.load(open(base)) if isinstance(base, str) else base
    dl = set(); nt = []; nv = []
    for fn in specs:
        o = json.load(open(fn)); dl |= set(o.get('delete_uuids', []))
        for i, p in enumerate(o.get('paths', [])):
            for k, (a, b) in enumerate(zip(p['pts'], p['pts'][1:])):
                if a == b: continue
                nt.append({'x1': a[0], 'y1': a[1], 'x2': b[0], 'y2': b[1], 'w': p.get('w') or default_w, 'layer': p['layer'], 'net': p['net'], 'uuid': 'new:%s:%d:%d' % (fn, i, k), 'new': fn})
        for i, v in enumerate(o.get('vias', [])):
            nv.append({'x': v['at'][0], 'y': v['at'][1], 'd': v.get('d', 0.6), 'drill': v.get('drill', 0.3), 'net': v['net'], 'uuid': 'new:%s:v%d' % (fn, i), 'top': d['layers'][0], 'bot': d['layers'][-1], 'new': fn})
    d['tracks'] = [t for t in d['tracks'] if t['uuid'] not in dl] + nt
    d['vias'] = d['vias'] + nv
    return d, sorted(dl)
if __name__ == '__main__':
    if len(sys.argv) < 4: raise SystemExit(__doc__)
    d, dl = merged(sys.argv[1], sys.argv[3:])
    json.dump(d, open(sys.argv[2], 'w'))
    print('tracks', len(d['tracks']), 'vias', len(d['vias']), 'deleted', len(dl), 'new tracks', sum(1 for t in d['tracks'] if t.get('new')), 'new vias', sum(1 for v in d['vias'] if v.get('new')))
