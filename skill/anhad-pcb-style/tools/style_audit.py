import json, math, collections, sys
import numpy as np
_pct=np.percentile
np.percentile=lambda *a,**k: float(_pct(*a,**k))
_med=np.median
np.median=lambda *a,**k: float(_med(*a,**k))
from shapely.geometry import LineString, Point, Polygon, box
from shapely.strtree import STRtree
from shapely import affinity

import os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from kparse import load_board, load_pro

def is_power(n):
    u = n.upper().lstrip('/')
    return (u.startswith('+') or u.startswith('-') or 'GND' in u or u.startswith('V') and any(c.isdigit() for c in u[:6])
            or 'VBUS' in u or 'VBAT' in u or 'VCC' in u or 'VDD' in u or 'VIN' in u or 'BATT' in u or 'VSYS' in u or 'PWR' in u
            or '48V' in u or '5V' in u or '3V3' in u or '12V' in u or 'VOUT' in u or u.startswith('SW') or 'MOTOR' in u)

def ang(s):
    dx, dy = s['b'][0] - s['a'][0], s['b'][1] - s['a'][1]
    return math.degrees(math.atan2(-dy, dx)) % 180, math.hypot(dx, dy)

def cat_angle(a, tol=0.6):
    for t in (0, 45, 90, 135, 180):
        if abs(a - t) <= tol:
            return t % 180
    return 'other'

def pad_poly(p):
    w, h = p['sx'], p['sy']
    if p['shape'] == 'circle':
        g = Point(0, 0).buffer(w / 2, 16)
    elif p['shape'] == 'oval':
        r = min(w, h) / 2
        g = LineString([(-(w / 2 - r), 0), (w / 2 - r, 0)]).buffer(r, 8) if w >= h else LineString([(0, -(h / 2 - r)), (0, h / 2 - r)]).buffer(r, 8)
    else:
        g = box(-w / 2, -h / 2, w / 2, h / 2)
    g = affinity.rotate(g, -p['rot'], origin=(0, 0))  # y-down coords: KiCad CCW visual = negative in y-down math
    return affinity.translate(g, p['x'], p['y'])

def onlayer(p, L):
    pl = p['layers']
    return L in pl or '*.Cu' in pl or 'F&B.Cu' in pl

def board_area(B):
    # approx from edge bbox and polygon if available
    xs, ys = [], []
    for e in B['edges']:
        for k in ('start', 'end', 'mid', 'center'):
            if k in e: xs.append(e[k][0]); ys.append(e[k][1])
        for p in e.get('pts', []): xs.append(p[0]); ys.append(p[1])
    if not xs: return None, None
    return (max(xs) - min(xs)), (max(ys) - min(ys))

def hist(vals, weights=None, nd=3):
    c = collections.Counter()
    for i, v in enumerate(vals):
        c[round(v, nd) if nd is not None else v] += (weights[i] if weights else 1)
    tot = sum(c.values())
    return [(k, round(100 * v / tot, 1)) for k, v in sorted(c.items(), key=lambda kv: -kv[1])[:14]] if tot else []

def analyze(B, key='board', segfilter=None, layers=None):
    segs = [s for s in B['segments'] if (segfilter is None or segfilter(s)) and (layers is None or s['layer'] in layers)]
    R = {'board': key, 'kicad_version': B['version'], 'cu_layers': len(B['cu_layers']), 'thickness': B['thickness']}
    w, h = board_area(B); R['bbox_mm'] = (round(w, 2), round(h, 2)) if w else None
    R['n_fp'] = len(B['footprints']); R['n_pads'] = sum(len(f['pads']) for f in B['footprints'])
    R['n_seg'] = len(segs); R['n_arc'] = len(B['arcs']); R['n_via'] = len(B['vias'])
    if w: R['pads_per_cm2'] = round(R['n_pads'] / (w * h / 100), 1)
    # widths
    lens = [ang(s)[1] for s in segs]
    R['width_hist_lenweighted_%'] = hist([s['w'] for s in segs], lens)
    R['width_hist_signal'] = hist([s['w'] for s in segs if not is_power(s['net'])], [l for s, l in zip(segs, lens) if not is_power(s['net'])])
    R['width_hist_power'] = hist([s['w'] for s in segs if is_power(s['net'])], [l for s, l in zip(segs, lens) if is_power(s['net'])])
    R['total_track_mm'] = round(sum(lens), 1)
    # angles
    ac = collections.Counter(); acl = collections.defaultdict(collections.Counter)
    for s, l in zip(segs, lens):
        c = cat_angle(ang(s)[0]); ac[c] += l; acl[s['layer']][c] += l
    tot = sum(ac.values()) or 1
    R['angle_%_lenweighted'] = {str(k): round(100 * v / tot, 1) for k, v in ac.items()}
    R['angle_by_layer'] = {L: {str(k): round(100 * v / (sum(c.values()) or 1), 1) for k, v in c.items()} for L, c in acl.items()}
    # corners: nodes with exactly 2 segs same net/layer, not on pad/via
    node = collections.defaultdict(list)
    for s in segs:
        for end in ('a', 'b'):
            node[(s['layer'], round(s[end][0], 4), round(s[end][1], 4))].append(s)
    viapts = {(round(v['at'][0], 4), round(v['at'][1], 4)) for v in B['vias']}
    turns = collections.Counter(); chamfer_lens = []; deg2 = 0
    for (L, x, y), lst in node.items():
        if len(lst) != 2 or (x, y) in viapts: continue
        s1, s2 = lst
        # direction vectors pointing away from node
        def vec(s):
            if (round(s['a'][0], 4), round(s['a'][1], 4)) == (x, y): o = s['b']
            else: o = s['a']
            return (o[0] - x, o[1] - y)
        v1, v2 = vec(s1), vec(s2)
        n1, n2 = math.hypot(*v1), math.hypot(*v2)
        if n1 < 1e-6 or n2 < 1e-6: continue
        cosang = max(-1, min(1, (v1[0] * v2[0] + v1[1] * v2[1]) / (n1 * n2)))
        interior = math.degrees(math.acos(cosang))
        turn = 180 - interior
        tc = 'straight' if turn < 1 else ('45' if abs(turn - 45) < 2 else ('90' if abs(turn - 90) < 2 else ('135' if abs(turn - 135) < 2 else 'other')))
        turns[tc] += 1; deg2 += 1
    tot = sum(turns.values()) or 1
    R['turns_%'] = {k: round(100 * v / tot, 1) for k, v in turns.items()}
    # chamfer segment length: diagonal seg whose both neighbors are orthogonal
    for s, l in zip(segs, lens):
        a = cat_angle(ang(s)[0])
        if a not in (45, 135): continue
        ok = 0
        for end in ('a', 'b'):
            lst = node[(s['layer'], round(s[end][0], 4), round(s[end][1], 4))]
            if len(lst) == 2:
                o = lst[0] if lst[1] is s else lst[1]
                if cat_angle(ang(o)[0]) in (0, 90): ok += 1
        if ok == 2: chamfer_lens.append(l)
    if chamfer_lens:
        R['chamfer_diag_len_mm'] = {'n': len(chamfer_lens), 'p10': round(np.percentile(chamfer_lens, 10), 3), 'median': round(np.median(chamfer_lens), 3), 'p90': round(np.percentile(chamfer_lens, 90), 3)}
    # parallel spacing (different nets) & same-net
    gaps = []; pitches = []
    by_layer = collections.defaultdict(list)
    for s, l in zip(segs, lens):
        if l < 0.3: continue
        by_layer[s['layer']].append(s)
    for L, lst in by_layer.items():
        geoms = [LineString([s['a'], s['b']]) for s in lst]
        tree = STRtree(geoms)
        for i, s in enumerate(lst):
            ai, li = ang(s)
            idx = tree.query(geoms[i].buffer(1.2))
            for j in idx:
                if j <= i: continue
                t = lst[j]
                if t['net'] == s['net']: continue
                aj, lj = ang(t)
                da = abs(ai - aj); da = min(da, 180 - da)
                if da > 0.5: continue
                # overlap of projections
                ux, uy = math.cos(math.radians(ai)), -math.sin(math.radians(ai))
                p = lambda P: P[0] * ux + P[1] * uy
                a0, a1 = sorted((p(s['a']), p(s['b']))); b0, b1 = sorted((p(t['a']), p(t['b'])))
                ov = min(a1, b1) - max(a0, b0)
                if ov < 0.5: continue
                d = geoms[i].distance(geoms[j])
                g = d - (s['w'] + t['w']) / 2
                if g < 1.0:
                    gaps.append(round(g, 3)); pitches.append(round(d, 3))
    R['parallel_diffnet_gap_hist'] = hist(gaps, nd=3)[:10]
    R['parallel_diffnet_pitch_hist'] = hist(pitches, nd=3)[:10]
    if gaps:
        R['parallel_gap_stats'] = {'n': len(gaps), 'min': min(gaps), 'p10': round(np.percentile(gaps, 10), 3), 'median': round(np.median(gaps), 3)}
    # track-to-pad clearance (different net) & track-to-track min
    pads = [(f, p) for f in B['footprints'] for p in f['pads'] if p['type'] != 'np_thru_hole']
    padg = {}
    for L in set(s['layer'] for s in segs):
        pl = [(f, p) for f, p in pads if onlayer(p, L)]
        polys = [pad_poly(p) for f, p in pl]
        padg[L] = (pl, polys, STRtree(polys) if polys else None)
    tp = []
    for s in segs:
        pl, polys, tree = padg[s['layer']]
        if tree is None: continue
        g = LineString([s['a'], s['b']]) if math.dist(s['a'], s['b']) > 1e-6 else Point(s['a'])
        for j in tree.query(g.buffer(s['w'] / 2 + 0.6)):
            f, p = pl[j]
            if p['net'] == s['net'] or not p['net']: continue
            tp.append(round(g.distance(polys[j]) - s['w'] / 2, 3))
    if tp:
        tp = [x for x in tp if x < 0.6]
        R['track_to_pad_gap'] = {'n': len(tp), 'min': min(tp) if tp else None, 'p5': round(np.percentile(tp, 5), 3) if tp else None, 'p25': round(np.percentile(tp, 25), 3) if tp else None, 'hist': hist(tp, nd=2)[:8]}
    # vias
    vs = B['vias']
    R['via_size_drill_hist'] = hist([f"{v['size']}/{v['drill']}" for v in vs], nd=None) if vs else []
    if vs:
        vxy = np.array([v['at'] for v in vs])
        gndv = np.array([v['at'] for v in vs if 'GND' in v['net'].upper()])
        if len(gndv) > 3:
            from scipy.spatial import cKDTree
            t = cKDTree(gndv); d, _ = t.query(gndv, k=2)
            R['gnd_via_nn_mm'] = {'n': len(gndv), 'p10': round(np.percentile(d[:, 1], 10), 3), 'median': round(np.median(d[:, 1]), 3)}
        # different-net via-to-via center distance
        from scipy.spatial import cKDTree
        t = cKDTree(vxy); pairs = t.query_pairs(1.5)
        dd = [round(math.dist(vs[i]['at'], vs[j]['at']), 3) for i, j in pairs if vs[i]['net'] != vs[j]['net']]
        if dd: R['diffnet_via_pitch'] = {'min': min(dd), 'p10': round(np.percentile(dd, 10), 3), 'median': round(np.median(dd), 3), 'hist': hist(dd, nd=2)[:6]}
        # via in pad / distance to nearest same-net pad edge
        allpads = [p for f in B['footprints'] for p in f['pads'] if p['type'] == 'smd']
        polys = [pad_poly(p) for p in allpads]
        tree = STRtree(polys) if polys else None
        inpad = 0; dists = []
        for v in vs:
            if tree is None: break
            pt = Point(v['at'])
            best = None
            for j in tree.query(pt.buffer(3)):
                if allpads[j]['net'] != v['net']: continue
                d = polys[j].distance(pt)
                best = d if best is None else min(best, d)
            if best is not None:
                if best == 0: inpad += 1
                else: dists.append(best)
        R['via_in_smd_pad'] = inpad
        if dists: R['via_to_samenet_pad_edge_mm'] = {'p10': round(np.percentile(dists, 10), 3), 'median': round(np.median(dists), 3), 'p90': round(np.percentile(dists, 90), 3)}
    # footprint rotation and placement grid
    rots = collections.Counter()
    for f in B['footprints']:
        r = f['rot'] % 360
        rots['orth' if abs(r % 90) < 0.01 or abs(r % 90 - 90) < 0.01 else ('45' if abs(r % 45) < 0.01 else 'other')] += 1
    R['fp_rotation'] = dict(rots)
    R['fp_layer'] = dict(collections.Counter(f['layer'] for f in B['footprints']))
    grids = {}
    for g in (0.01, 0.025, 0.05, 0.1, 0.127, 0.25, 0.5, 1.0):
        on = sum(1 for f in B['footprints'] if all(abs(c / g - round(c / g)) < 1e-3 for c in (f['x'], f['y'])))
        grids[g] = round(100 * on / max(1, len(B['footprints'])), 1)
    R['fp_grid_%'] = grids
    sg = {}
    for g in (0.005, 0.01, 0.025, 0.05, 0.1, 0.25):
        pts = [c for s in segs for c in (s['a'], s['b'])]
        on = sum(1 for p in pts if all(abs(c / g - round(c / g)) < 1e-3 for c in p))
        sg[g] = round(100 * on / max(1, len(pts)), 1)
    R['seg_endpoint_grid_%'] = sg
    # segment endpoint at pad center?
    pc = {(round(p['x'], 3), round(p['y'], 3)) for f in B['footprints'] for p in f['pads']}
    ends = [(round(c[0], 3), round(c[1], 3)) for s in segs for c in (s['a'], s['b'])]
    R['seg_ends_on_pad_center'] = sum(1 for e in ends if e in pc)
    # zones
    zs = [z for z in B['zones'] if not z['keepout'] and not z['teardrop']]
    R['zones'] = {'n': len(zs), 'keepouts': sum(1 for z in B['zones'] if z['keepout']),
                  'by_layer': dict(collections.Counter('+'.join(z['layers']) for z in zs)),
                  'connect': dict(collections.Counter(z['connect'] for z in zs)),
                  'clearance': dict(collections.Counter(z['clearance'] for z in zs)),
                  'min_thickness': dict(collections.Counter(z['min_thickness'] for z in zs)),
                  'thermal_gap/bridge': dict(collections.Counter(f"{z['thermal_gap']}/{z['thermal_bridge']}" for z in zs)),
                  'nets_top': collections.Counter(z['net'] for z in zs).most_common(8),
                  'small_shape_zones(<25mm2)': sum(1 for z in zs if len(z['outline']) > 2 and Polygon(z['outline']).area < 25),
                  'priorities': dict(collections.Counter(z['priority'] for z in zs)), 'hatch': sum(1 for z in zs if z['hatch_fill'])}
    # zone outline edge angle categories
    zc = collections.Counter()
    for z in zs:
        pts = z['outline']
        for i in range(len(pts)):
            a, b = pts[i], pts[(i + 1) % len(pts)]
            l = math.dist(a, b)
            if l < 1e-6: continue
            zc[cat_angle(math.degrees(math.atan2(-(b[1] - a[1]), b[0] - a[0])) % 180)] += l
    t = sum(zc.values()) or 1
    R['zones']['outline_edge_angle_%'] = {str(k): round(100 * v / t, 1) for k, v in zc.items()}
    # silk text
    sh = collections.Counter()
    vis = 0; hid = 0
    for f in B['footprints']:
        for t in f['silk']:
            if t['kind'] in ('reference', 'Reference'):
                if t['hidden']: hid += 1
                else: vis += 1; sh[(t['h'], t['t'])] += 1
    R['silk_ref_visible/hidden'] = (vis, hid)
    R['silk_ref_size_thick'] = sh.most_common(4)
    R['silk_gr_text'] = collections.Counter((t['h'], t['t']) for t in B['silk_gr']).most_common(4)
    # pro rules
    P = B.get('pro')
    if P:
        R['pro_rules'] = {k: v for k, v in P['rules'].items() if k.startswith('min') or k in ('use_height_for_length_calcs',)}
        R['pro_track_widths'] = P['track_widths']; R['pro_vias'] = P['via_dimensions']
        R['pro_classes'] = [{k: c.get(k) for k in ('name', 'clearance', 'track_width', 'via_diameter', 'via_drill', 'diff_pair_width', 'diff_pair_gap')} for c in P['classes']]
        R['pro_patterns'] = P['netclass_patterns'][:12]
        R['pro_teardrops'] = P['teardrop_options']
    R['netclasses_pcb'] = [{k: v for k, v in c.items() if k != 'nets'} | {'n_nets': len(c['nets'])} for c in B['netclasses_pcb']]
    R['stackup'] = B.get('stackup')
    R['setup'] = B['setup']
    R['teardrop_zones'] = sum(1 for z in B['zones'] if z['teardrop'])
    R['via_teardrops'] = sum(1 for v in B['vias'] if v['teardrop'])
    return R


# ---------------- spec checks (thresholds from references/layout_routing.md) ----------------
def check(R):
    out = []
    def add(level, msg): out.append(f"[{level}] {msg}")
    t = R.get('turns_%', {})
    if t:
        if t.get('45', 0) < 88: add('FAIL', f"45-degree corners {t.get('45',0)}% < 88% (spec: >=90%)")
        if t.get('90', 0) > 3.5: add('FAIL', f"90-degree corners {t.get('90')}% > 3.5%")
        if t.get('135', 0) > 1.2: add('FAIL', f"acute (135-degree turn) corners {t.get('135')}% > 1.2%")
        if t.get('other', 0) > 2: add('WARN', f"non-octilinear corners {t.get('other')}% > 2%")
    a = R.get('angle_%_lenweighted', {})
    if a.get('other', 0) > 3: add('FAIL', f"any-angle track length {a.get('other')}% > 3% (spec: octilinear only)")
    ladder = {0.1, 0.12, 0.15, 0.2, 0.25, 0.3, 0.35, 0.4, 0.45, 0.5, 0.6, 0.8, 1.0, 1.15, 1.25, 1.5, 2.0, 2.5, 3.0}
    odd = [w for w, p in R.get('width_hist_lenweighted_%', []) if round(w, 3) not in ladder and p > 0.5]
    if odd: add('WARN', f"track widths off the width ladder: {odd}")
    g = R.get('parallel_gap_stats')
    if g and g['min'] < 0.12: add('FAIL', f"parallel diff-net gap min {g['min']} < 0.12")
    tp = R.get('track_to_pad_gap')
    if tp and tp.get('p5') is not None and tp['p5'] < 0.12: add('WARN', f"track-to-pad gap p5 {tp['p5']} < 0.12")
    vs = [k for k, p in R.get('via_size_drill_hist', [])]
    std = {'0.6/0.3', '0.4/0.15', '0.8/0.4', '0.45/0.2', '0.5/0.25', '1.2/0.7', '1.0/0.5'}
    bad = [v for v in vs if v not in std]
    if bad: add('WARN', f"non-standard via sizes {bad}")
    if len(vs) > 3: add('WARN', f"{len(vs)} via sizes in use (spec: 1 signal size + <=1 power size)")
    z = R.get('zones', {})
    if z and z.get('connect') and z['connect'].get('thermal', 0) > 0.2 * max(1, z['n']): add('WARN', 'many zones use thermal-relief pad connection (spec: solid)')
    fr = R.get('fp_rotation', {})
    if fr.get('other', 0): add('WARN', f"{fr['other']} footprints at non-45-multiple rotations")
    if not out: out.append('[PASS] all style checks passed')
    return out

if __name__ == '__main__':
    import argparse
    ap = argparse.ArgumentParser(description='Measure a KiCad board against the anhad-pcb-style spec')
    ap.add_argument('pcb'); ap.add_argument('--pro', default=None)
    ap.add_argument('--layers', default=None, help='comma list, e.g. F.Cu,B.Cu (default: all copper)')
    ap.add_argument('--uuid-allowlist', default=None, help='json file with {"tracks":[{"uuid":..}]} to restrict to human copper')
    ap.add_argument('--json', default=None, help='write metrics json here')
    a = ap.parse_args()
    B = load_board(a.pcb)
    pro = a.pro or (a.pcb[:-len('.kicad_pcb')] + '.kicad_pro')
    B['pro'] = load_pro(pro) if os.path.exists(pro) else None
    f = None
    if a.uuid_allowlist:
        allow = {t['uuid'] for t in json.load(open(a.uuid_allowlist))['tracks']}
        f = lambda s: s['uuid'] in allow
    R = analyze(B, os.path.basename(a.pcb), f, a.layers.split(',') if a.layers else None)
    for kk, vv in R.items():
        if kk in ('setup', 'stackup'): continue
        print(f'{kk}: {vv}')
    print('---- checks ----')
    for line in check(R): print(line)
    if a.json: json.dump(R, open(a.json, 'w'), indent=1, default=str)
