import json, math, collections, sys
import numpy as np
import os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from kparse import load_board

def pad_axes(p, f):
    a = math.radians(p['rot'])
    ex = (math.cos(a), -math.sin(a))  # pad local x in y-down coords
    ey = (math.sin(a), math.cos(a))
    if p['sx'] >= p['sy']: u, L, W = ex, p['sx'], p['sy']
    else: u, L, W = ey, p['sy'], p['sx']
    # outward from footprint center
    vx, vy = p['x'] - f['x'], p['y'] - f['y']
    if u[0] * vx + u[1] * vy < 0: u = (-u[0], -u[1])
    return u, (-u[1], u[0]), L, W

def pitch_of(f):
    pts = [(p['x'], p['y']) for p in f['pads'] if p['type'] == 'smd']
    if len(pts) < 4: return None
    A = np.array(pts)
    d = np.sqrt(((A[:, None, :] - A[None, :, :]) ** 2).sum(-1)); np.fill_diagonal(d, 1e9)
    return float(np.round(np.median(d.min(1)), 3))

def run(B, key='board', segfilter=None, layers=None):
    segs = [s for s in B['segments'] if (segfilter is None or segfilter(s)) and s['layer'] in layers] if layers else [s for s in B['segments'] if segfilter is None or segfilter(s)]
    ends = collections.defaultdict(list)
    for s in segs:
        ends[(round(s['a'][0], 3), round(s['a'][1], 3), s['layer'])].append((s, 'a'))
        ends[(round(s['b'][0], 3), round(s['b'][1], 3), s['layer'])].append((s, 'b'))
    res = collections.defaultdict(lambda: collections.defaultdict(list))
    for f in B['footprints']:
        pitch = pitch_of(f)
        if pitch is None or pitch > 1.0: continue
        fam = f['lib'].split(':')[-1][:28]
        for p in f['pads']:
            if p['type'] != 'smd' or not p['net'] or 'unconnected' in p['net']: continue
            u, v, L, W = pad_axes(p, f)
            # vias of same net near pad
            for vi in B['vias']:
                if vi['net'] != p['net']: continue
                dx, dy = vi['at'][0] - p['x'], vi['at'][1] - p['y']
                if math.hypot(dx, dy) > 3.0: continue
                dout = dx * u[0] + dy * u[1] - L / 2
                dlat = dx * v[0] + dy * v[1]
                res[(key, fam, pitch)]['via_out'].append(round(dout, 3))
                res[(key, fam, pitch)]['via_lat'].append(round(dlat, 3))
            # stub segments touching pad (endpoint inside pad rect)
            for s in segs:
                if s['net'] != p['net']: continue
                for end, other in (('a', 'b'), ('b', 'a')):
                    ex, ey = s[end][0] - p['x'], s[end][1] - p['y']
                    lu, lv = ex * u[0] + ey * u[1], ex * v[0] + ey * v[1]
                    if abs(lu) <= L / 2 + 1e-3 and abs(lv) <= W / 2 + 1e-3:
                        ox, oy = s[other][0] - s[end][0], s[other][1] - s[end][1]
                        ln = math.hypot(ox, oy)
                        if ln < 1e-6: continue
                        cang = (ox * u[0] + oy * u[1]) / ln
                        angle = math.degrees(math.acos(max(-1, min(1, cang))))
                        res[(key, fam, pitch)]['stub_angle'].append(round(angle))
                        res[(key, fam, pitch)]['stub_len'].append(round(ln, 3))
                        res[(key, fam, pitch)]['w_over_padW'].append(round(s['w'] / W, 2))
                        res[(key, fam, pitch)]['w'].append(s['w'])
                        res[(key, fam, pitch)]['padW'].append(round(W, 3))
                        res[(key, fam, pitch)]['end_at_center'].append(abs(lu) < 0.01 and abs(lv) < 0.01)
                        res[(key, fam, pitch)]['end_lu'].append(round(lu, 3))
    return res

def summarize(res):
    out = []
    for (key, fam, pitch), d in sorted(res.items()):
        if not d.get('stub_angle') and not d.get('via_out'): continue
        r = {'board': key, 'fp': fam, 'pitch': pitch}
        if d.get('w'):
            r['n_stubs'] = len(d['w'])
            r['w_mode'] = collections.Counter(d['w']).most_common(3)
            r['padW'] = collections.Counter(d['padW']).most_common(2)
            r['w/padW_med'] = float(np.median(d['w_over_padW']))
            r['stub_angle_hist'] = collections.Counter(d['stub_angle']).most_common(4)
            sl = [l for l, a in zip(d['stub_len'], d['stub_angle']) if a < 5]
            if sl: r['straight_stub_len_p50/p90'] = (float(np.median(sl)), float(np.percentile(sl, 90)))
            r['end_at_pad_center_%'] = round(100 * sum(d['end_at_center']) / len(d['end_at_center']))
        if d.get('via_out'):
            r['n_vias'] = len(d['via_out'])
            vo = np.array(d['via_out'])
            r['via_beyond_pad_end_mm(p10,p50,p90)'] = tuple(float(x) for x in np.round(np.percentile(vo, [10, 50, 90]), 3))
            r['via_out_modes'] = collections.Counter(np.round(vo, 2)).most_common(4)
            r['via_lat_abs_modes'] = collections.Counter(np.round(np.abs(d['via_lat']), 2)).most_common(4)
        out.append(r)
    return out

if __name__ == '__main__':
    # usage: python fanout_audit.py board.kicad_pcb  -> per fine-pitch footprint family: stub width/pad width, stub angle, via offsets
    B = load_board(sys.argv[1])
    for r in summarize(run(B, os.path.basename(sys.argv[1]))):
        print(r)
