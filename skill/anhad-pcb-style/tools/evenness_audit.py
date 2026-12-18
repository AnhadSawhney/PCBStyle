import json, math, collections, sys, os
import numpy as np
from shapely.geometry import LineString, Point
from shapely.strtree import STRtree
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from kparse import load_board
from style_audit import pad_poly, onlayer

def run(B, segfilter=None, layers=None):
    segs = [s for s in B['segments'] if (segfilter is None or segfilter(s)) and (layers is None or s['layer'] in layers) and math.dist(s['a'], s['b']) > 0.4]
    allsegs = [s for s in B['segments'] if (layers is None or s['layer'] in layers)]
    res = {'track_track': [], 'track_pad': [], 'track_via': [], 'lr_delta': [], 'lr_pairs': []}
    for L in set(s['layer'] for s in segs):
        items = []
        for s in allsegs:
            if s['layer'] == L and math.dist(s['a'], s['b']) > 1e-6:
                items.append(('track', s['net'], LineString([s['a'], s['b']]).buffer(s['w'] / 2, 8), s.get('uuid')))
        for f in B['footprints']:
            for p in f['pads']:
                if onlayer(p, L) and p['type'] != 'np_thru_hole':
                    items.append(('pad', p['net'], pad_poly(p), None))
        for v in B['vias']:
            items.append(('via', v['net'], Point(v['at']).buffer(v['size'] / 2, 12), None))
        tree = STRtree([g for _, _, g, _ in items])
        for s in [s for s in segs if s['layer'] == L]:
            ln = LineString([s['a'], s['b']])
            left = ln.buffer(0.9, single_sided=True); right = ln.buffer(-0.9, single_sided=True)
            best = {'L': None, 'R': None}
            for j in tree.query(ln.buffer(0.9 + s['w'] / 2)):
                kind, net, g, u = items[j]
                if net == s['net'] or (u is not None and u == s.get('uuid')): continue
                gap = round(ln.distance(g) - s['w'] / 2, 3)
                if gap < 0 or gap > 0.8: continue
                res['track_' + kind].append(gap)
                for side, half in (('L', left), ('R', right)):
                    if g.intersects(half):
                        if best[side] is None or gap < best[side][0]: best[side] = (gap, kind)
            if best['L'] and best['R'] and best['L'][0] < 0.6 and best['R'][0] < 0.6:
                res['lr_delta'].append(abs(best['L'][0] - best['R'][0]))
                res['lr_pairs'].append((best['L'][1], best['R'][1]))
    out = {}
    for k in ('track_track', 'track_pad', 'track_via'):
        v = res[k]
        if v:
            c = collections.Counter(round(x, 2) for x in v)
            out[k + '_gap_modes'] = [(g, round(100 * n / len(v), 1)) for g, n in c.most_common(5)]
    d = np.array(res['lr_delta'])
    if len(d):
        out['between_obstacles_n'] = len(d)
        out['centered_within_0.01'] = round(100 * float((d <= 0.011).mean()), 1)
        out['centered_within_0.05'] = round(100 * float((d <= 0.051).mean()), 1)
        out['lr_delta_median'] = round(float(np.median(d)), 3)
    return out
if __name__ == '__main__':
    # Evenness ("graphic design") audit: gap modes for track-track / track-pad / track-via, and centring of
    # tracks that pass between two obstacles. Spec: same gap value for all three (uniform clearance),
    # lr_delta_median <= 0.03 mm, centered_within_0.05 >= 55%.
    import argparse
    ap = argparse.ArgumentParser(); ap.add_argument('pcb'); ap.add_argument('--layers', default=None)
    ap.add_argument('--uuid-allowlist', default=None)
    a = ap.parse_args()
    B = load_board(a.pcb)
    f = None
    if a.uuid_allowlist:
        allow = {t['uuid'] for t in json.load(open(a.uuid_allowlist))['tracks']}
        f = lambda s: s['uuid'] in allow
    R = run(B, f, a.layers.split(',') if a.layers else None)
    for k, v in R.items(): print(f'{k}: {v}')
    tt = [g for g, p in R.get('track_track_gap_modes', [])[:2]]
    tp = [g for g, p in R.get('track_pad_gap_modes', [])[:3] + R.get('track_via_gap_modes', [])[:3]]
    print('---- checks ----')
    if R.get('lr_delta_median', 0) > 0.03: print(f"[WARN] tracks between obstacles not centred: median |L-R| {R['lr_delta_median']} > 0.03")
    if R.get('centered_within_0.05', 100) < 55: print(f"[WARN] only {R['centered_within_0.05']}% centred within 0.05")
    if tt and tp and not any(abs(a - b) <= 0.06 for a in tt for b in tp): print(f"[WARN] bundle gap {tt} differs from obstacle gaps {tp} (spec: same value +-0.05)")
    else: print('[PASS] evenness checks done (see any WARN above)')
