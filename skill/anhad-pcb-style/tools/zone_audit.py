"""zone_audit.py — check copper zones against ZR1–ZR8 (references/zones_vias_placement.md).

Rounding rule (Anhad 2026-12-18): NO sharp copper corners, done with KiCad's own features, never with
hand-tessellated outline points:
  Z1 zone smoothing = Fillet with radius > 0                       (fill (smoothing fillet) (radius R))
  Z2 concave corners / cutouts need the project option "Allow fillets outside zone outline"
     (.kicad_pro "zones_allow_external_fillets": true) — otherwise KiCad leaves them sharp
  Z3 a same-net via in a corner is concentric with KiCad's fillet (centre R from both edges), gap R - r_via = 0.05
  Z4 outline = few vertices, octilinear edges, on the 0.05 grid or on a pad edge; no tessellated arcs
  Z5 edges long enough for the full radius (else KiCad clamps R at that corner -> uneven rounds)
  Z6 min width set (>= 0.15; 0.25 default) -> fill corners at knock-outs rounded by ~w/2
  Z7 solid pad connection (thermal spokes cut sharp notches)
  Z8 0 dead islands; Z9 (info) visible sharp vertices in the stored fill (fills may be stale: refill first)

usage: python zone_audit.py board.kicad_pcb [--pro board.kicad_pro] [--layers F.Cu,B.Cu] [--verbose]
"""
import sys, os, math, json, argparse, collections
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from kparse import load_board
from zone_outline import corner_angles, check_outline

GRID = 0.05; GAP = 0.05

def _dedupe(P, eps=0.002):
    out = []
    for p in P:
        if not out or math.dist(p, out[-1]) > eps: out.append(p)
    if len(out) > 2 and math.dist(out[0], out[-1]) <= eps: out.pop()
    return out

def _line_dist(p, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]; L = math.hypot(dx, dy)
    return abs((p[0] - a[0]) * dy - (p[1] - a[1]) * dx) / L if L else math.dist(p, a)

def _fillet_centre(a, b, c, R):
    u1 = ((a[0] - b[0]), (a[1] - b[1])); l1 = math.hypot(*u1); u1 = (u1[0] / l1, u1[1] / l1)
    u2 = ((c[0] - b[0]), (c[1] - b[1])); l2 = math.hypot(*u2); u2 = (u2[0] / l2, u2[1] / l2)
    cos = max(-1.0, min(1.0, u1[0] * u2[0] + u1[1] * u2[1])); th = math.acos(cos)
    r = min(R, 0.5 * l1 * math.tan(th / 2), 0.5 * l2 * math.tan(th / 2))      # KiCad clamp
    bis = (u1[0] + u2[0], u1[1] + u2[1]); lb = math.hypot(*bis); bis = (bis[0] / lb, bis[1] / lb)
    d = r / math.sin(th / 2)
    return (b[0] + bis[0] * d, b[1] + bis[1] * d), r

def main():
    ap = argparse.ArgumentParser(); ap.add_argument('pcb'); ap.add_argument('--pro'); ap.add_argument('--layers'); ap.add_argument('--verbose', action='store_true')
    a = ap.parse_args()
    B = load_board(a.pcb)
    layers = a.layers.split(',') if a.layers else None
    pro = a.pro or os.path.splitext(a.pcb)[0] + '.kicad_pro'
    ext = None
    if os.path.exists(pro):
        try: ext = json.load(open(pro, encoding='utf-8'))['board']['design_settings'].get('zones_allow_external_fillets')
        except Exception: ext = None
    try:
        from shapely.geometry import Polygon, Point, LineString
        from shapely.ops import unary_union
        from style_audit import pad_poly, onlayer
        have_shp = True
    except Exception as e:
        have_shp = False; print('shapely/style_audit unavailable:', e)
    pads = [p for f in B['footprints'] for p in f['pads']]
    C = collections.Counter(); bad = collections.defaultdict(list); settings = collections.Counter()
    zones = [z for z in B['zones'] if not z['keepout'] and not z['teardrop'] and len(z['outline']) >= 3
             and (not layers or set(z['layers']) & set(layers))]
    for z in zones:
        net = z['net']; R = z['radius'] or 0.0
        rounded = z['smoothing'] == 'fillet' and R > 0
        settings[('smoothing', z['smoothing'], R)] += 1; settings[('min_width', z['min_thickness'])] += 1
        settings[('connect', z['connect'])] += 1; settings[('islands', z['island_removal'])] += 1
        tag = f"{net or '<no net>'}@{'+'.join(z['layers'])}"
        C['zones'] += 1
        if not rounded:
            C['Z1_not_rounded'] += 1; bad['Z1'].append(f"{tag} smoothing={z['smoothing']} radius={z['radius']}")
        P, angs = corner_angles(z['outline'])
        concave = sum(1 for x in angs if x > 180.5)
        if concave:
            C['zones_with_concave'] += 1
            if ext is not True: C['Z2_concave_sharp'] += concave; bad['Z2'].append(f'{tag} {concave} concave corners')
        # Z4/Z5 outline geometry
        pad_xy = []
        if have_shp:
            for p in pads:
                if any(onlayer(p, L) for L in z['layers']) and abs(p['rot'] % 90) < 0.01:
                    x0, y0, x1, y1 = pad_poly(p).bounds; pad_xy += [(x0, y0), (x1, y1)]
        for prob in check_outline(P, R if rounded else 0.0, GRID, pad_xy):
            k = 'Z4_tessellated' if 'shallow' in prob else 'Z4_not_octilinear' if 'octilinear' in prob else 'Z4_off_grid' if 'grid' in prob else 'Z5_clamped'
            C[k] += 1; bad[k].append(f'{tag} {prob}')
        # Z3 corner vias
        n = len(P)
        for i, ang in enumerate(angs):
            if ang > 179.5 or ang < 1: continue
            a_, b_, c_ = P[i - 1], P[i], P[(i + 1) % n]
            for v in B['vias']:
                if v['net'] != net: continue
                rv = v['size'] / 2; reach = rv + GAP + 0.2            # same window as zone_outline.fix_corner_vias(max_move=0.2)
                if math.dist(v['at'], b_) > reach / math.sin(math.radians(ang) / 2) + 0.01: continue
                if _line_dist(v['at'], a_, b_) > reach or _line_dist(v['at'], b_, c_) > reach: continue
                if have_shp and not Polygon(P).buffer(1e-6).contains(Point(v['at'])): continue
                C['corner_vias'] += 1
                if not rounded: continue
                cen, r_eff = _fillet_centre(a_, b_, c_, R)
                off = math.dist(cen, v['at'])
                if off <= 0.011:
                    if abs((r_eff - rv) - GAP) <= 0.011: C['Z3_ok'] += 1
                    else: C['Z3_gap'] += 1; bad['Z3_gap'].append(f'{tag} via {v["at"]} concentric but gap {r_eff - rv:.3f} != {GAP}')
                else:
                    C['Z3_not_concentric'] += 1
                    bad['Z3'].append(f'{tag} via {v["at"]} d={v["size"]}: fillet centre {tuple(round(q, 3) for q in cen)} (off {off:.3f}); '
                                     f'move the two edges to {rv + GAP:.3f} from the via (zone_outline.snap_edges_to_via) and set R={rv + GAP:.3f}')
                break
        # Z6/Z7
        if not z['min_thickness'] or z['min_thickness'] < 0.15 - 1e-6: C['Z6_min_width_low'] += 1; bad['Z6'].append(f"{tag} min width {z['min_thickness']}")
        if z['connect'] not in ('yes', 'full', 'solid') and net: C['Z7_thermal'] += 1; bad['Z7'].append(f"{tag} pad connection {z['connect']}")
    # Z8 dead islands + Z9 sharp vertices in stored fill
    dead = []; sharp_vis = 0; sharp_zones = collections.Counter()
    if have_shp:
        for z in zones:
            if not z['net']: continue
            for L, pts in z['filled']:
                if len(pts) < 3: continue
                fp = Polygon(pts).buffer(0)
                same = [pad_poly(p) for p in pads if p['net'] == z['net'] and onlayer(p, L) and pad_poly(p).intersects(fp)]
                same += [Point(v['at']).buffer(v['size'] / 2) for v in B['vias'] if v['net'] == z['net'] and fp.intersects(Point(v['at']).buffer(v['size'] / 2))]
                same += [LineString([t['a'], t['b']]).buffer((t.get('w') or 0.15) / 2) for t in B['segments'] if t['net'] == z['net'] and t['layer'] == L
                         and math.dist(t['a'], t['b']) > 1e-6 and fp.intersects(LineString([t['a'], t['b']]))]
                if not same: dead.append((z['net'], L, round(fp.area, 2), tuple(round(c, 2) for c in fp.centroid.coords[0]))); continue
                cover = unary_union(same)
                Q = _dedupe(pts); m = len(Q)
                for i in range(m):
                    p0, p1, p2 = Q[i - 1], Q[i], Q[(i + 1) % m]
                    v1 = (p1[0] - p0[0], p1[1] - p0[1]); v2 = (p2[0] - p1[0], p2[1] - p1[1])
                    t = abs(math.degrees(math.atan2(v1[0] * v2[1] - v1[1] * v2[0], v1[0] * v2[0] + v1[1] * v2[1])))
                    if t > 40 and math.dist(p0, p1) >= 0.1 and math.dist(p1, p2) >= 0.1 and not cover.buffer(0.01).contains(Point(p1)):
                        sharp_vis += 1; sharp_zones[f"{z['net']}@{L}"] += 1
    # ---- report
    print(f"zones checked: {C['zones']}  project zones_allow_external_fillets: {ext}  ({pro if os.path.exists(pro) else 'no .kicad_pro found'})")
    print('settings:', sorted(settings.items(), key=lambda kv: str(kv[0]))[:20])
    print('counts:', {k: v for k, v in C.items()})
    for k in sorted(bad):
        if a.verbose or len(bad[k]) <= 8:
            for line in bad[k][: (None if a.verbose else 8)]: print(f'  {k}: {line}')
        else:
            for line in bad[k][:5]: print(f'  {k}: {line}')
            print(f'  {k}: ... {len(bad[k]) - 5} more (--verbose)')
    print('dead islands:', len(dead), dead[:6])
    print('---- checks ----')
    def chk(ok, msg_ok, msg_bad, level='FAIL'): print(f'[PASS] {msg_ok}' if ok else f'[{level}] {msg_bad}')
    chk(C['Z1_not_rounded'] == 0, 'Z1 every zone rounded (fillet, R>0)', f"Z1 {C['Z1_not_rounded']}/{C['zones']} zones without fillet radius -> set Corner smoothing=Fillet, R (tools/zone_outline.py apply)")
    chk(C['Z2_concave_sharp'] == 0, 'Z2 concave corners rounded (or none)', f"Z2 {C['Z2_concave_sharp']} concave corners in {C['zones_with_concave']} zones stay sharp: enable Board Setup>Design Rules>Constraints 'Allow fillets outside zone outline'")
    if C['zones'] == C['Z1_not_rounded']: print(f"[SKIP] Z3 corner vias ({C['corner_vias']} found): no rounded zones yet")
    else: chk(C['Z3_not_concentric'] == 0, f"Z3 corner vias concentric ({C['Z3_ok']} ok)", f"Z3 {C['Z3_not_concentric']} corner vias not concentric with the fillet")
    if C['zones'] != C['Z1_not_rounded']: chk(C['Z3_gap'] == 0, 'Z3 corner-via gap 0.05', f"Z3 {C['Z3_gap']} concentric corner vias with gap != 0.05", 'WARN')
    chk(C['Z4_tessellated'] == 0, 'Z4 no hand-tessellated arcs in outlines', f"Z4 {C['Z4_tessellated']} outline vertices with shallow (<40 deg) turns: tessellated arc or free-angle lasso point -> octilinear corners + KiCad fillet")
    chk(C['Z4_not_octilinear'] == 0, 'Z4 outline edges octilinear', f"Z4 {C['Z4_not_octilinear']} non-octilinear outline edges (ok only parallel to a non-octilinear board edge)", 'WARN')
    chk(C['Z4_off_grid'] == 0, 'Z4 outline vertices on 0.05 grid / pad edges', f"Z4 {C['Z4_off_grid']} off-grid outline vertices", 'WARN')
    chk(C['Z5_clamped'] == 0, 'Z5 edges long enough for full R', f"Z5 {C['Z5_clamped']} corners where KiCad clamps R (edge < 2R/tan(theta/2))", 'WARN')
    chk(C['Z6_min_width_low'] == 0, 'Z6 min width >= 0.15', f"Z6 {C['Z6_min_width_low']} zones with min width < 0.15", 'WARN')
    chk(C['Z7_thermal'] == 0, 'Z7 solid pad connection', f"Z7 {C['Z7_thermal']} zones with thermal/none connection (spokes = sharp notches; OK only per conventions_review C1)", 'WARN')
    chk(not dead, 'Z8 no dead islands', f'Z8 {len(dead)} dead copper islands (delete or stitch)')
    print(f'[INFO] Z9 visible sharp vertices in stored fill: {sharp_vis} ' + (str(sharp_zones.most_common(4)) if sharp_vis else '') + ' (stale until refilled)')

if __name__ == '__main__':
    main()
