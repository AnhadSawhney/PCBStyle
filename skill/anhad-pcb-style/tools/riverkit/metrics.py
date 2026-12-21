"""Neatness metrics of the routing in a board dump (dump.py JSON or a vboard.py virtual board).
usage: metrics.py [--layers In1.Cu,In4.Cu] [--json out.json] tag=dump.json [tag2=dump2.json ...]  -> markdown table
Measures order at the bundle level, which style_audit.py does not: bundled % (share of track length running parallel to a
different-net neighbour within 0.55 mm), modal pitch inside bundles, corners per 100 mm, share of segments under 0.5 mm,
corner mix, octilinear share, crossings between layers, via counts.  Default layers: the inner layers of the first dump.
Reference (LEDJacket mezzanine, inner layers): ordered river routing 82 % bundled / 14 corners per 100 mm / 9 % short
segments; negotiated-congestion autoroute of the same board 27 % / 20 / 23 %.  A low bundled % with good corner numbers
means every segment is in style but the lines do not run as buses."""
import json, sys, math, collections
import numpy as np
from shapely.geometry import LineString, Point
from shapely.strtree import STRtree
def ang(t): return math.degrees(math.atan2(t['y2'] - t['y1'], t['x2'] - t['x1'])) % 180
def L(t): return math.hypot(t['x2'] - t['x1'], t['y2'] - t['y1'])
def measure(d, layers=None):
    INNER = tuple(layers or d['layers'][1:-1] or d['layers'])
    ts = [t for t in d['tracks'] if t['layer'] in INNER and L(t) > 1e-6]
    if not ts: return {'segments': 0}
    m = {}
    tot = sum(L(t) for t in ts); m['inner len mm'] = round(tot); m['segments'] = len(ts)
    m['nets on inner'] = len({t['net'] for t in ts})
    octo = sum(L(t) for t in ts if min(abs(ang(t) - a) for a in (0, 45, 90, 135, 180)) < 0.5)
    m['octilinear %'] = round(100 * octo / tot, 1)
    m['seg <0.5mm %'] = round(100 * sum(1 for t in ts if L(t) < 0.5) / len(ts), 1)
    w = collections.Counter()
    for t in ts: w[round(t['w'], 3)] += L(t)
    m['widths (% len)'] = ' '.join('%g:%d' % (k, round(100 * v / tot)) for k, v in sorted(w.items(), key=lambda q: -q[1])[:4])
    # corners
    ends = collections.defaultdict(list)
    for i, t in enumerate(ts):
        for e, (x, y) in enumerate(((t['x1'], t['y1']), (t['x2'], t['y2']))): ends[(t['layer'], t['net'], round(x, 3), round(y, 3))].append((i, e))
    c = collections.Counter()
    for k, lst in ends.items():
        if len(lst) != 2: continue
        (i, ei), (j, ej) = lst
        def vec(t, e):
            v = (t['x2'] - t['x1'], t['y2'] - t['y1']) if e == 0 else (t['x1'] - t['x2'], t['y1'] - t['y2'])
            n = math.hypot(*v); return (v[0] / n, v[1] / n)
        a, b = vec(ts[i], ei), vec(ts[j], ej)
        turn = 180 - math.degrees(math.acos(max(-1, min(1, a[0] * b[0] + a[1] * b[1]))))
        c['45' if abs(turn - 45) < 2 else '90' if abs(turn - 90) < 2 else '0' if turn < 2 else 'acute' if turn > 92 else 'odd'] += 1
    nc = sum(v for k, v in c.items() if k != '0')
    m['corners /100mm'] = round(100 * nc / tot, 1)
    m['45deg corners %'] = round(100 * c['45'] / max(nc, 1), 1); m['90deg %'] = round(100 * c['90'] / max(nc, 1), 1)
    m['odd/acute %'] = round(100 * (c['odd'] + c['acute']) / max(nc, 1), 1)
    # bundling: sample points every 0.5 mm; nearest parallel different-net neighbour on the same layer
    by = {l: [t for t in ts if t['layer'] == l] for l in INNER}
    samp = 0; bund = 0; pitches = []
    for l, tl in by.items():
        if not tl: continue
        geo = [LineString([(t['x1'], t['y1']), (t['x2'], t['y2'])]) for t in tl]; tree = STRtree(geo)
        for i, t in enumerate(tl):
            n = max(1, int(L(t) / 0.5))
            for k in range(n):
                f = (k + 0.5) / n; p = Point(t['x1'] + f * (t['x2'] - t['x1']), t['y1'] + f * (t['y2'] - t['y1'])); samp += 1; best = None
                for j in tree.query(p.buffer(0.6)):
                    o = tl[j]
                    if o['net'] == t['net']: continue
                    da = abs(ang(o) - ang(t)); da = min(da, 180 - da)
                    if da > 1: continue
                    dd = geo[j].distance(p)
                    if dd <= 0.56 and (best is None or dd < best): best = dd
                if best is not None: bund += 1; pitches.append(round(best, 2))
    m['bundled %'] = round(100 * bund / samp, 1)
    pc = collections.Counter(pitches); top = pc.most_common(1)[0] if pc else (0, 0)
    m['modal pitch (share)'] = '%.2f (%d%%)' % (top[0], round(100 * top[1] / max(len(pitches), 1)))
    # crossings between different inner layers (different nets)
    geo = [LineString([(t['x1'], t['y1']), (t['x2'], t['y2'])]) for t in ts]; tree = STRtree(geo); x = 0
    for i, g in enumerate(geo):
        for j in tree.query(g):
            if j > i and ts[j]['layer'] != ts[i]['layer'] and ts[j]['net'] != ts[i]['net'] and g.crosses(geo[j]): x += 1
    m['layer-to-layer crossings'] = x; m['crossings /100mm'] = round(100 * x / tot, 1)
    zn = {z['net'] for z in d.get('zones', [])} | {''}
    sv = [v for v in d['vias'] if v['net'] not in zn]
    m['vias total / on nets without a zone'] = '%d / %d' % (len(d['vias']), len(sv))
    per = collections.Counter(t['layer'].replace('.Cu', '') for t in ts)
    m['segments per layer'] = ' '.join('%s:%d' % (k, v) for k, v in sorted(per.items()))
    return m
if __name__ == '__main__':
    args = sys.argv[1:]; layers = None; jout = None
    if '--layers' in args: i = args.index('--layers'); layers = args[i + 1].split(','); del args[i:i + 2]
    if '--json' in args: i = args.index('--json'); jout = args[i + 1]; del args[i:i + 2]
    if not args: raise SystemExit(__doc__)
    res = {}
    for a in args:
        tag, fn = a.split('=', 1) if '=' in a else (a, a); res[tag] = measure(json.load(open(fn)), layers)
    keys = max((list(v.keys()) for v in res.values()), key=len)
    print('| metric | ' + ' | '.join(res) + ' |'); print('|---|' + '---|' * len(res))
    for k in keys: print('| %s | ' % k + ' | '.join(str(res[t].get(k, '')) for t in res) + ' |')
    if jout: json.dump(res, open(jout, 'w'), indent=1)
