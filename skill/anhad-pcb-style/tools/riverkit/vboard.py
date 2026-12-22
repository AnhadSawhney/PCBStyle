"""Virtual board = board dump + routing specs (new tracks / vias, minus delete_uuids; move, zone_outline, relayer), without touching the real board.
Use it for connectivity checks, pin assignment, renders, metrics and the power run before anything is applied.
usage: vboard.py base_dump.json out.json spec.json [spec.json ...]
import: merged(base, specs) -> (dump dict, sorted deleted uuids); new items carry 'new': <spec file> and uuid 'new:<spec>:<i>:<k>'."""
import json, sys, math
def _move(d, m):
    """footprint to x, y, rot: its pads (positions, rotation, polygons) follow. KiCad rotation: x' = x cos a + y sin a, y' = -x sin a + y cos a."""
    f = next(f for f in d['fps'] if f['ref'] == m['ref']); ox, oy = f['x'], f['y']
    a = math.radians(m.get('rot', f['rot']) - f['rot']); c, s = math.cos(a), math.sin(a)
    def T(x, y): return [m['x'] + (x - ox) * c + (y - oy) * s, m['y'] - (x - ox) * s + (y - oy) * c]
    for p in d['pads']:
        if p['ref'] != m['ref']: continue
        p['x'], p['y'] = T(p['x'], p['y']); p['rot'] = (p['rot'] + math.degrees(a)) % 360
        p['poly'] = {l: [[T(*q) for q in ring] for ring in rings] for l, rings in p['poly'].items()}
    f['x'], f['y'] = m['x'], m['y']; f['rot'] = m.get('rot', f['rot']); f.pop('bbox', None); f.pop('court', None)
def merged(base, specs, default_w=0.25):
    d = json.load(open(base)) if isinstance(base, str) else base
    dl = set(); nt = []; nv = []
    for fn in specs:
        o = json.load(open(fn)); dl |= set(o.get('delete_uuids', []))
        for m in o.get('move', []): _move(d, m)
        zo = {z['uuid']: z['outline'] for z in o.get('zone_outline', [])}
        for z in d['zones']:
            if z['uuid'] in zo: z['outline'] = [zo[z['uuid']]]; z['fills'] = {}
        rl = {(r[0], round(r[1], 3), round(r[2], 3), round(r[3], 3), round(r[4], 3)): r[5] for r in o.get('relayer', [])}
        for t in d['tracks'] + nt:
            k = (t['layer'], round(t['x1'], 3), round(t['y1'], 3), round(t['x2'], 3), round(t['y2'], 3)); k2 = (k[0], k[3], k[4], k[1], k[2])
            if k in rl: t['layer'] = rl[k]
            elif k2 in rl: t['layer'] = rl[k2]
        for i, p in enumerate(o.get('paths', [])):
            for k, (a, b) in enumerate(zip(p['pts'], p['pts'][1:])):
                if a == b: continue
                nt.append({'x1': a[0], 'y1': a[1], 'x2': b[0], 'y2': b[1], 'w': p.get('w') or default_w, 'layer': p['layer'], 'net': p['net'], 'uuid': 'new:%s:%d:%d' % (fn, i, k), 'new': fn})
        for i, v in enumerate(o.get('vias', [])):
            nv.append({'x': v['at'][0], 'y': v['at'][1], 'd': v.get('d', 0.6), 'drill': v.get('drill', 0.3), 'net': v['net'], 'uuid': 'new:%s:v%d' % (fn, i), 'top': d['layers'][0], 'bot': d['layers'][-1], 'new': fn})
    d['tracks'] = [t for t in d['tracks'] if t['uuid'] not in dl] + nt
    d['vias'] = [x for x in d['vias'] if x['uuid'] not in dl] + nv
    return d, sorted(dl)
if __name__ == '__main__':
    if len(sys.argv) < 4: raise SystemExit(__doc__)
    d, dl = merged(sys.argv[1], sys.argv[3:])
    json.dump(d, open(sys.argv[2], 'w'))
    print('tracks', len(d['tracks']), 'vias', len(d['vias']), 'deleted', len(dl), 'new tracks', sum(1 for t in d['tracks'] if t.get('new')), 'new vias', sum(1 for v in d['vias'] if v.get('new')))
