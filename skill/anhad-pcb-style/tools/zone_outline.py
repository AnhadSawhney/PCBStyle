"""zone_outline.py — rounded zones done with KiCad's OWN corner fillet + minimum width (rules ZR1–ZR6).

Anhad 2026-12-18: "everything should be rounded", gap 0.05, and "don't do your rounding by approximating your arc
with a bunch of off-grid points on the zone outline. Use kicad's built in filleting and minimum width functions".
So the outline you WRITE is a clean octilinear polygon with few vertices on the 0.05 grid (or on pad edges), and
the ROUNDING is set as zone properties:
  * Zone > Shape > Corner smoothing = Fillet, Fillet radius R   ->  file: (fill yes ... (smoothing fillet) (radius R))
    One R per zone. R is clamped per corner so the tangent length never exceeds half of an adjacent edge.
    R = 0 / no radius = no-op (TriangleNode zones: "(smoothing fillet)" with no radius).
    CONVEX corners: always rounded. CONCAVE corners (inner corners of L/U shapes AND every corner of a zone
    cutout) are rounded ONLY when the project allows external fillets:
      Board Setup > Design Rules > Constraints > "Allow fillets outside zone outline"
      .kicad_pro: board.design_settings "zones_allow_external_fillets": true
    (verified by filling test boards with KiCad 7.0.11 pcbnew ZONE_FILLER; same algorithm in KiCad master).
    The junction where two separate same-net zones overlap stays SHARP even with that option -> one zone per shape.
  * Zone > Electrical > Minimum width w                          ->  file: (min_thickness w)
    the fill is opened by w/2 (deflate+inflate) -> convex FILL corners at clearance knock-outs / board edge
    get radius ~w/2; copper necks narrower than w are removed. Concave knock-out corners follow the knock-out
    (pad+clearance -> radius = clearance).

Geometry
  * KiCad's fillet centre for a corner of interior angle theta lies on the bisector, R/sin(theta/2) from the
    vertex = exactly R from BOTH edges. A via centred R from both edges of a 90 deg corner is concentric with
    KiCad's fillet. R = via_dia/2 + 0.05  (0.6 via -> 0.35, 0.4 via -> 0.25)  => vertex = via -/+ (R, R): on grid.
  * full radius needs each adjacent edge >= 2*R/tan(theta/2): 90 deg corner 2R (0.70 @ R .35), 135 deg 0.83R (0.29).
  * corner vias only in 90 deg corners between H/V edges (a 45 deg edge cannot be exactly R from a gridded via
    while keeping gridded vertices).

API
  fillet_radius(via_dia, gap=0.05) -> R
  corner_via_center(prev, vertex, next, R) -> (x, y)           where a via must sit to be concentric
  snap_edges_to_via(poly, idx, (x, y, dia), gap=0.05) -> poly  move the 2 edges at vertex idx to exactly R from the via
  check_outline(poly, R, grid=0.05, pad_edge_xy=()) -> [problems]
  kicad_fillet(poly, R, err=0.005) -> pts   EMULATION of KiCad's fillet (for audits/renders ONLY — never write these
                                             points into a zone; KiCad generates them itself from (smoothing fillet))
  kicad_fill(outline, R, min_width, knockouts=None, same_net=None) -> shapely geometry  emulated fill (render/audit)
  set_zone_rounding(pcb_text, R, min_width, match) -> (text, n)  textual edit of zone settings in a .kicad_pcb
  fix_corner_vias(poly, vias, gap=0.05, max_move=0.2) -> (poly, R, log)   move edges (not vias) to make corner vias concentric
  move_edge(poly, j, target, ref)  shift one edge, re-intersect neighbours (octilinear neighbours stay octilinear)
  rewrite_zone_outlines(text, vias_by_net, ...) -> (text, log)   fix_corner_vias + set_zone_rounding on a whole board

CLI
  python zone_outline.py demo
  python zone_outline.py apply board.kicad_pcb -o out.kicad_pcb [--net GND] [--layer F.Cu] [--radius 0.35] [--min-width 0.25]
     sets fillet R + min width on matching copper zones (outlines untouched)
  python zone_outline.py fix-corners board.kicad_pcb -o out.kicad_pcb [--net ..] [--layer ..] [--max-move 0.2]
     also moves zone edges (never vias) so every via in a 90 deg H/V corner is concentric (R = r_via + 0.05),
     R per zone from its corner vias, else --radius
     (writes a NEW file; refill zones in KiCad (B) or via `kicad-cli pcb drc --refill-zones` where available)
"""
import math, re, sys, os, argparse, collections

# ---------------------------------------------------------------- basics
def fillet_radius(via_dia, gap=0.05):
    return round(via_dia / 2 + gap, 4)

def _unit(v):
    l = math.hypot(*v)
    return (v[0] / l, v[1] / l) if l else (0.0, 0.0)

def _clean(poly):
    P = [tuple(p) for i, p in enumerate(poly) if i == 0 or math.dist(p, poly[i - 1]) > 1e-6]
    if len(P) > 2 and math.dist(P[0], P[-1]) < 1e-6: P = P[:-1]
    return P

def _signed_area(P):
    return sum(P[i][0] * P[(i + 1) % len(P)][1] - P[(i + 1) % len(P)][0] * P[i][1] for i in range(len(P))) / 2

def corner_angles(poly):
    """interior angle (deg) at every vertex; convex < 180, concave > 180."""
    P = _clean(poly); n = len(P); s = 1 if _signed_area(P) > 0 else -1; out = []
    for i in range(n):
        a, b, c = P[i - 1], P[i], P[(i + 1) % n]
        v1 = (b[0] - a[0], b[1] - a[1]); v2 = (c[0] - b[0], c[1] - b[1])
        turn = math.degrees(math.atan2(v1[0] * v2[1] - v1[1] * v2[0], v1[0] * v2[0] + v1[1] * v2[1])) * s
        out.append(180 - turn)
    return P, out

def corner_via_center(prev, vertex, nxt, R):
    u1 = _unit((prev[0] - vertex[0], prev[1] - vertex[1])); u2 = _unit((nxt[0] - vertex[0], nxt[1] - vertex[1]))
    theta = math.acos(max(-1.0, min(1.0, u1[0] * u2[0] + u1[1] * u2[1])))
    bis = _unit((u1[0] + u2[0], u1[1] + u2[1])); d = R / math.sin(theta / 2)
    return (round(vertex[0] + bis[0] * d, 4), round(vertex[1] + bis[1] * d, 4))

def _dist_point_line(p, a, b):
    d = _unit((b[0] - a[0], b[1] - a[1]))
    t = (p[0] - a[0]) * d[0] + (p[1] - a[1]) * d[1]
    foot = (a[0] + t * d[0], a[1] + t * d[1])
    return math.dist(p, foot), foot

def snap_edges_to_via(poly, idx, via, gap=0.05):
    """Translate the two edges meeting at vertex idx along their normals to exactly R = r_via + gap from the via.
    Valid for H/V edges (vertices stay on grid when via and R are on grid). Keeps the via (human copper) fixed."""
    P = [list(p) for p in _clean(poly)]; n = len(P)
    vx, vy, dia = via; R = dia / 2 + gap
    for e0, e1 in ((idx - 1, idx), (idx, (idx + 1) % n)):
        d, foot = _dist_point_line((vx, vy), P[e0], P[e1])
        nrm = _unit((foot[0] - vx, foot[1] - vy))
        for j in (e0 % n, e1):
            P[j][0] += nrm[0] * (R - d); P[j][1] += nrm[1] * (R - d)
    return [(round(p[0], 4), round(p[1], 4)) for p in P]

def check_outline(poly, R, grid=0.05, pad_edge_xy=()):
    """Problems: off-grid vertex (unless on a pad edge x/y), non-octilinear edge, tessellated-arc vertex,
    edge too short for full radius (KiCad clamps -> non-uniform / non-concentric round)."""
    P, angs = corner_angles(poly); n = len(P); probs = []
    on = lambda v: abs(v / grid - round(v / grid)) < 2e-3
    padx = {round(x, 3) for x, _ in pad_edge_xy}; pady = {round(y, 3) for _, y in pad_edge_xy}
    for i, p in enumerate(P):
        if not ((on(p[0]) or round(p[0], 3) in padx) and (on(p[1]) or round(p[1], 3) in pady)):
            probs.append(f'vertex {i} {p}: off the {grid} grid and not on a pad edge')
        a, b = p, P[(i + 1) % n]
        ang = math.degrees(math.atan2(b[1] - a[1], b[0] - a[0])) % 45
        if min(ang, 45 - ang) > 0.5: probs.append(f'edge {i}->{(i + 1) % n}: not octilinear')
        turn = abs(180 - angs[i])
        if 0.5 < turn < 40: probs.append(f'vertex {i}: shallow turn {turn:.1f} deg (tessellated arc or free-angle point); use octilinear corners + KiCad fillet')
        theta = math.radians(min(angs[i], 360 - angs[i]))
        if turn > 0.5 and theta > 1e-3:
            need = 2 * R / math.tan(theta / 2)
            short = [round(math.dist(*e), 3) for e in ((P[i - 1], p), (p, P[(i + 1) % n])) if math.dist(*e) + 1e-6 < need]
            if short: probs.append(f'vertex {i}: edge {short} < {need:.3f} -> KiCad clamps R here (non-uniform round)')
    return probs

# ---------------------------------------------------------------- batch: make corner vias concentric
def _isect(p1, p2, p3, p4):
    d = (p1[0] - p2[0]) * (p3[1] - p4[1]) - (p1[1] - p2[1]) * (p3[0] - p4[0])
    if abs(d) < 1e-12: return None
    t = ((p1[0] - p3[0]) * (p3[1] - p4[1]) - (p1[1] - p3[1]) * (p3[0] - p4[0])) / d
    return (p1[0] + t * (p2[0] - p1[0]), p1[1] + t * (p2[1] - p1[1]))

def move_edge(P, j, target, ref):
    """Move edge j (P[j]->P[j+1]) parallel to itself so it lies `target` mm from point `ref` (same side);
    re-intersect with the neighbouring edges so octilinear neighbours stay octilinear."""
    P = [tuple(p) for p in P]; n = len(P); a, b = P[j], P[(j + 1) % n]
    d, foot = _dist_point_line(ref, a, b); nrm = _unit((foot[0] - ref[0], foot[1] - ref[1])); s = target - d
    a2 = (a[0] + nrm[0] * s, a[1] + nrm[1] * s); b2 = (b[0] + nrm[0] * s, b[1] + nrm[1] * s)
    pa = _isect(P[j - 1], a, a2, b2) or a2
    pb = _isect(b, P[(j + 2) % n], a2, b2) or b2
    P[j] = (round(pa[0], 4), round(pa[1], 4)); P[(j + 1) % n] = (round(pb[0], 4), round(pb[1], 4))
    return P

def fix_corner_vias(poly, vias, gap=0.05, max_move=0.2):
    """For every 90-deg corner between H/V edges that holds a via (x, y, dia) of the zone's net, move both edges to
    R = r + gap from it (vias never move: human copper). Returns (poly, R or None, log)."""
    P = _clean(poly); log = []; Rs = collections.Counter()
    for _ in range(2):                                   # second pass settles corners sharing an edge
        P2, angs = corner_angles(P); P = P2; n = len(P)
        for i, ang in enumerate(angs):
            if abs(ang - 90) > 1: continue
            a, b, c = P[i - 1], P[i], P[(i + 1) % n]
            hv = all(abs(q[0] - b[0]) < 1e-6 or abs(q[1] - b[1]) < 1e-6 for q in (a, c))
            if not hv: continue
            for (vx, vy, dia) in vias:
                R = round(dia / 2 + gap, 4); v = (vx, vy)
                d1, _ = _dist_point_line(v, a, b); d2, _ = _dist_point_line(v, b, c)
                if math.dist(v, b) > 2.5 * (R + 0.2) or d1 > R + max_move or d2 > R + max_move: continue
                if not _inside_poly(v, P): continue
                if abs(d1 - R) < 1e-4 and abs(d2 - R) < 1e-4: Rs[R] += 1; break
                if abs(d1 - R) > max_move or abs(d2 - R) > max_move: log.append(f'corner {b}: via {v} needs >{max_move} move, skipped'); break
                P = move_edge(P, (i - 1) % n, R, v); P = move_edge(P, i, R, v); Rs[R] += 1
                log.append(f'corner {b}: edges moved {R - d1:+.3f}/{R - d2:+.3f} -> concentric with via {v}, R {R}')
                break
    if len(Rs) > 1: log.append(f'mixed corner-via sizes {dict(Rs)}: one fillet R per zone -> use one via size in corners')
    return P, (Rs.most_common(1)[0][0] if Rs else None), log

def _inside_poly(pt, P):
    x, y = pt; ins = False
    for i in range(len(P)):
        (x1, y1), (x2, y2) = P[i], P[(i + 1) % len(P)]
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1: ins = not ins
    return ins

# ---------------------------------------------------------------- KiCad emulation (verification / rendering only)
def kicad_fillet(poly, R, err=0.005):
    """Port of SHAPE_POLY_SET::chamferFilletPolygon(FILLETED) (KiCad master, 2026). err = board 'max arc error'."""
    P = _clean(poly); n = len(P); out = []
    for i in range(n):
        x1, y1 = P[i]; xa, ya = P[i - 1][0] - x1, P[i - 1][1] - y1; xb, yb = P[(i + 1) % n][0] - x1, P[(i + 1) % n][1] - y1
        if abs(xa + xb) < 1e-12 and abs(ya + yb) < 1e-12: continue
        lena, lenb = math.hypot(xa, ya), math.hypot(xb, yb)
        cosine = (xa * xb + ya * yb) / (lena * lenb)
        if 1 + cosine < 1e-12: continue                       # straight vertex
        denom = math.sqrt(max(0.0, 2.0 / (1 + cosine) - 1))   # tan(theta/2)
        r = min(R, 0.5 * lena * denom, 0.5 * lenb * denom)
        if r <= 0: out.append((x1, y1)); continue
        k = r / math.sqrt(0.5 * (1 - cosine))
        lab = math.hypot(xa / lena + xb / lenb, ya / lena + yb / lenb)
        xc = x1 + k * (xa / lena + xb / lenb) / lab; yc = y1 + k * (ya / lena + yb / lenb) / lab
        k = r / denom
        xs, ys = x1 + k * xa / lena - xc, y1 + k * ya / lena - yc
        xe, ye = x1 + k * xb / lenb - xc, y1 + k * yb / lenb - yc
        arc = math.acos(max(-1.0, min(1.0, (xs * xe + ys * ye) / (r * r))))
        seg_ang = 2 * math.acos(max(-1.0, 1 - err / r)) if r > err else math.pi / 2
        segs = max(1, int(math.ceil(arc / seg_ang)))
        a0 = math.atan2(ys, xs); a1 = math.atan2(ye, xe)
        sweep = a1 - a0
        while sweep <= -math.pi: sweep += 2 * math.pi
        while sweep > math.pi: sweep -= 2 * math.pi
        for j in range(segs + 1):
            t = a0 + sweep * j / segs; out.append((xc + r * math.cos(t), yc + r * math.sin(t)))
    return out

def kicad_fill(outline, R, min_width, knockouts=None, same_net=None, err=0.005, external_fillets=True):
    """Emulated copper of one zone: fillet(outline) [clipped to the outline unless the project allows external
    fillets] - knockouts, opened by min_width/2 (round joins), + same-net copper. Matches KiCad 7 ZONE_FILLER to
    <=0.03 mm^2 per zone in kitest (convex, concave, knock-out cases)."""
    from shapely.geometry import Polygon
    base = Polygon(_clean(outline)).buffer(0)
    g = Polygon(kicad_fillet(outline, R, err)).buffer(0) if R > 0 else base
    if not external_fillets: g = g.intersection(base)
    if knockouts is not None and not knockouts.is_empty: g = g.difference(knockouts)
    qs = max(4, int(math.ceil(math.pi / 2 / (2 * math.acos(max(-1.0, 1 - err / max(min_width / 2, err)))))))
    g = g.buffer(-min_width / 2, quad_segs=qs).buffer(min_width / 2, quad_segs=qs)
    if same_net is not None and not same_net.is_empty: g = g.union(same_net)
    return g

# ---------------------------------------------------------------- .kicad_pcb text edit
def _blocks(text, head):
    """(start, end) spans of every '(head ' s-expr block (any depth)."""
    out = []
    for m in re.finditer(r'\(' + re.escape(head) + r'[\s)]', text):
        i = m.start(); d = 0; j = i; ins = False
        while j < len(text):
            ch = text[j]
            if ch == '"' and text[j - 1] != '\\': ins = not ins
            elif not ins:
                if ch == '(': d += 1
                elif ch == ')':
                    d -= 1
                    if d == 0: break
            j += 1
        out.append((i, j + 1))
    return out

def set_zone_rounding(text, R, min_width, match=lambda zone_text: True):
    """Set (smoothing fillet)(radius R) inside (fill ...) and (min_thickness w) on every copper zone matching `match`.
    Rule areas (keepout) and teardrops are skipped. Returns (new_text, n_zones_changed)."""
    spans = [s for s in _blocks(text, 'zone')]
    out, last, n = [], 0, 0
    for s, e in spans:
        z = text[s:e]
        if '(keepout' in z or '(attr' in z or not match(z): continue
        z2 = re.sub(r'\(min_thickness\s+[-\d.]+\)', f'(min_thickness {min_width:g})', z, count=1)
        fb = _blocks(z2, 'fill')
        if fb:
            fs, fe = fb[0]; f = z2[fs:fe]
            f = re.sub(r'\s*\(smoothing\s+\w+\)', '', f); f = re.sub(r'\s*\(radius\s+[-\d.]+\)', '', f)
            body = f[:-1]; m = re.search(r'(\r?\n)([ \t]*)$', body)
            if m:   # KiCad 7+ multi-line layout: keep it
                nl, ind = m.group(1), m.group(2)
                f = body[:m.start()] + f'{nl}{ind}\t(smoothing fillet){nl}{ind}\t(radius {R:g}){nl}{ind})'
            else:
                f = body.rstrip() + f' (smoothing fillet) (radius {R:g}))'
            z2 = z2[:fs] + f + z2[fe:]
        else:
            z2 = z2[:-1].rstrip() + f' (fill (smoothing fillet) (radius {R:g})))'
        out.append(text[last:s]); out.append(z2); last = e; n += 1
    out.append(text[last:])
    return ''.join(out), n

def _zone_net(z):
    m = re.search(r'\(net_name\s+"([^"]*)"\)', z) or re.search(r'\(net\s+"([^"]*)"\)', z)
    return m.group(1) if m else ''

def rewrite_zone_outlines(text, vias_by_net, R_default=0.35, min_width=0.25, gap=0.05, max_move=0.2, match=lambda z: True):
    """fix_corner_vias on every matching copper zone's first polygon + set fillet R (from its corner vias, else
    R_default) and min width. Returns (text, log)."""
    out, last, log = [], 0, []
    for s0, e0 in _blocks(text, 'zone'):
        z = text[s0:e0]
        if '(keepout' in z or '(attr' in z or not match(z): continue
        net = _zone_net(z)
        pb = _blocks(z, 'polygon')
        if not pb: continue
        ps, pe = pb[0]; poly_txt = z[ps:pe]
        pts = [(float(x), float(y)) for x, y in re.findall(r'\(xy\s+([-\d.]+)\s+([-\d.]+)\)', poly_txt)]
        if len(pts) < 3 or '(arc' in poly_txt: continue
        P, R, zl = fix_corner_vias(pts, vias_by_net.get(net, []), gap, max_move)
        R = R or R_default
        if zl: log += [f'{net}: {l}' for l in zl]
        if P != _clean(pts):
            first = re.search(r'([ \t]*)\(xy', poly_txt); ind = first.group(1) if first else ''
            nl = '\r\n' if '\r\n' in poly_txt else '\n'
            xs = f'{nl}{ind}'.join(f'(xy {x:g} {y:g})' for x, y in P)
            poly_txt = re.sub(r'\(xy[\s\S]*\)(?=\s*\)\s*\)\s*$)', xs, poly_txt, count=1)
            z = z[:ps] + poly_txt + z[pe:]
        z, _ = set_zone_rounding(z, R, min_width)
        out.append(text[last:s0]); out.append(z); last = e0
    out.append(text[last:])
    return ''.join(out), log

# ---------------------------------------------------------------- CLI
def _demo():
    R = fillet_radius(0.6)
    lasso = [(79.9, 177.8), (82.2, 177.8), (82.2, 180.9), (79.9, 180.9)]      # CC +5V_ISH_LEDS cap zone (human)
    vias = [(80.25, 178.1, .6), (81.85, 178.1, .6), (80.25, 180.6, .6), (81.85, 180.6, .6)]
    print('R =', R); print('as drawn :', check_outline(lasso, R))
    P = lasso
    for idx, v in zip((0, 1, 3, 2), vias): P = snap_edges_to_via(P, idx, v)
    print('snapped  :', P, check_outline(P, R))
    for i, v in zip((0, 1, 3, 2), vias):
        c = corner_via_center(P[i - 1], P[i], P[(i + 1) % 4], R); print(f'  corner {i}: KiCad fillet centre {c}  via {v[:2]}  concentric={math.dist(c, v[:2]) < 1e-3}')
    print('zone settings: (min_thickness 0.25) ... (fill yes ... (smoothing fillet) (radius 0.35))')

if __name__ == '__main__':
    if len(sys.argv) < 2 or sys.argv[1] == 'demo': _demo(); sys.exit()
    ap = argparse.ArgumentParser(); ap.add_argument('cmd'); ap.add_argument('pcb'); ap.add_argument('-o', required=True)
    ap.add_argument('--net'); ap.add_argument('--layer'); ap.add_argument('--radius', type=float, default=0.35); ap.add_argument('--min-width', type=float, default=0.25); ap.add_argument('--max-move', type=float, default=0.2)
    a = ap.parse_args()
    def m(z):
        if a.net and _zone_net(z) != a.net: return False
        if a.layer and a.layer not in z[:400]: return False
        return True
    if os.path.abspath(a.o) == os.path.abspath(a.pcb): sys.exit('refusing to overwrite the input; write a new file and review the diff')
    t = open(a.pcb, encoding='utf-8', newline='').read()
    if a.cmd == 'apply':
        t2, n = set_zone_rounding(t, a.radius, a.min_width, m); print(f'{n} zones set to fillet R={a.radius}, min width {a.min_width}')
    elif a.cmd == 'fix-corners':
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); from kparse import load_board
        vb = collections.defaultdict(list)
        for v in load_board(a.pcb)['vias']: vb[v['net']].append((v['at'][0], v['at'][1], v['size']))
        t2, log = rewrite_zone_outlines(t, vb, a.radius, a.min_width, 0.05, a.max_move, m)
        print('\n'.join(log)); print(f"{sum('concentric' in l for l in log)} corners made concentric, {sum('skipped' in l for l in log)} skipped")
    else: sys.exit('cmd: demo | apply | fix-corners')
    open(a.o, 'w', encoding='utf-8', newline='').write(t2); print('->', a.o, '(refill zones in KiCad: B)')
