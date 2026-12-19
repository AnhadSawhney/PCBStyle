"""escape.py — fanout generators (fanout.md F1–F5). Every generator returns a spec dict (SPEC_FORMAT.md) and never writes a board.

    stubs(B, ref, pins=None, length=None, width='pad', clearance=0.15)
    via_row(B, ref, side=None, pins=None, s=0.9, c_toe=None, layer_out=None, width='pad', ...)
    via_lattice(B, ref, pins=None, k=None, columns_pitch=None, shared_columns=True, n_between=2, ...)
    qfn_spider(B, ref, length=None, bend_len=0.5, n_fan=None, bend='radial', ...)
    ep_vias(B, ref, pad=None, ...)
spec['meta'] = {'endpoints':[{net,at,layers,dir}], 'conflicts':[{...}], 'skipped':[...], ...}
A colliding escape is still emitted but listed in meta.conflicts (drop with drop_conflicts(spec))."""
import math, itertools, argparse, json, sys, collections
from . import board, pads as P

LADDER = [0.15, 0.2, 0.25, 0.3, 0.35, 0.4, 0.45, 0.5, 0.6, 0.8, 1.0, 1.15, 1.25, 1.5, 2.0]
GRID = 0.025
TAN22 = math.tan(math.radians(22.5))


def snap(v, g=GRID):
    return round(round(v / g) * g, 6)


def ladder_floor(w):
    c = [x for x in LADDER if x <= w + 1e-6]
    return c[-1] if c else w


def board_via(B):
    c = collections.Counter((v['d'], v['drill']) for v in B.vias)
    return c.most_common(1)[0][0] if c else (0.6, 0.3)


def _rnd(p):
    return [round(p[0], 4), round(p[1], 4)]


# ------------------------------------------------------------------ clearance checking
class Checker:
    """Clearance of new copper vs board copper of OTHER nets (+ among the new items themselves)."""

    def __init__(self, B, clearance=0.15, edge_clearance=0.3):
        from shapely.strtree import STRtree
        self.B, self.c, self.ec = B, clearance, edge_clearance
        self._cache = {}
        self._ST = STRtree

    def _layer(self, layer):
        if layer not in self._cache:
            from shapely.geometry import LineString
            items = [(g, n, k, i) for g, n, k, i in self.B.copper_on(layer, zones=False)]
            for e in self.B.edges:
                if (e[0], e[1]) != (e[2], e[3]):
                    items.append((LineString([(e[0], e[1]), (e[2], e[3])]), '\x00edge', 'edge', 'edge'))
            self._cache[layer] = (items, self._ST([it[0] for it in items]) if items else None)
        return self._cache[layer]

    def hits(self, geom, net, layer, ignore_uuid=()):
        items, tree = self._layer(layer)
        out = []
        if tree is None:
            return out
        for idx in tree.query(geom.buffer(max(self.c, self.ec) + 0.01)):
            g, n, k, i = items[idx]
            if k != 'edge' and (n == net and net != ''):
                continue
            if i in ignore_uuid:
                continue
            need = self.ec if k == 'edge' else self.c
            d = g.distance(geom)
            if d < need - 1e-6:
                out.append({'layer': layer, 'kind': k, 'id': i, 'net': n if k != 'edge' else '', 'dist': round(d, 4), 'need': need})
        return out


def path_geom(pts, w):
    from shapely.geometry import LineString, Point
    return LineString(pts).buffer(w / 2, 6) if len(pts) > 1 else Point(pts[0]).buffer(w / 2)


def via_geom(at, d):
    from shapely.geometry import Point
    return Point(at).buffer(d / 2, 12)


def _new_items(spec):
    """[(geom, net, layers, label)] of all new copper in spec."""
    out = []
    for i, p in enumerate(spec['paths']):
        out.append((path_geom(p['pts'], p['w']), p['net'], [p['layer']], 'path%d' % i))
    for i, v in enumerate(spec['vias']):
        out.append((via_geom(v['at'], v['d']), v['net'], v.get('layers') or v.get('_layers') or [], 'via%d' % i))
    return out


def check_spec(B, spec, clearance=0.15, self_check=True, checker=None):
    """Fill spec['meta']['conflicts']: new copper vs board (other nets) and new-vs-new (different nets)."""
    from shapely.strtree import STRtree
    ck = checker or Checker(B, clearance)
    conf = []
    items = _new_items(spec)
    for g, net, lays, lab in items:
        for l in lays:
            for h in ck.hits(g, net, l):
                h['item'] = lab; h['net_new'] = net; conf.append(h)
    if self_check and items:
        tree = STRtree([it[0] for it in items])
        seen = set()
        for i, (g, net, lays, lab) in enumerate(items):
            for j in tree.query(g.buffer(clearance + 0.01)):
                if j <= i: continue
                g2, n2, l2, lab2 = items[j]
                if n2 == net or not (set(lays) & set(l2)): continue
                d = g.distance(g2)
                if d < clearance - 1e-6 and (i, j) not in seen:
                    seen.add((i, j)); conf.append({'kind': 'self', 'item': lab, 'id': lab2, 'net': n2, 'net_new': net, 'dist': round(d, 4), 'need': clearance})
    spec.setdefault('meta', {})['conflicts'] = conf
    return conf


def drop_conflicts(spec):
    """Remove paths/vias that appear in meta.conflicts (kept in meta.dropped)."""
    bad = {c['item'] for c in spec['meta'].get('conflicts', [])}
    bad_nets = {c['net_new'] for c in spec['meta'].get('conflicts', [])}
    spec['meta']['dropped_nets'] = sorted(bad_nets)
    spec['paths'] = [p for p in spec['paths'] if p['net'] not in bad_nets]
    spec['vias'] = [v for v in spec['vias'] if v['net'] not in bad_nets]
    spec['meta']['endpoints'] = [e for e in spec['meta']['endpoints'] if e['net'] not in bad_nets]
    return spec


def _new_spec(tag):
    return {'tag': tag, 'paths': [], 'vias': [], 'meta': {'endpoints': [], 'conflicts': [], 'skipped': []}}


def _via_layers(B):
    return list(B.cu)


def _add_via(spec, B, at, net, via):
    spec['vias'].append({'at': _rnd(at), 'net': net, 'd': via[0], 'drill': via[1], '_layers': list(B.cu), 'layers': list(B.cu)})
    # 'layers' only used by the checker; strip with finalize()


def finalize(spec):
    for v in spec['vias']:
        v.pop('_layers', None)
        v.pop('layers', None)
    return spec


def _pick_pins(rows, pins):
    sel = []
    for r in rows:
        for k, p in enumerate(r['pads']):
            if p['net'] == '' : continue
            if pins is None or str(p['num']) in {str(x) for x in pins}:
                sel.append((r, k, p))
    return sel


def _wsel(width, row, B):
    if width in ('pad', None):
        return ladder_floor(row['width'])
    return float(width)


def _pt(p, n, t, du, dv):
    """point from pad centre p: dv along outward normal n, du along tangent t."""
    return (p['x'] + n[0] * dv + t[0] * du, p['y'] + n[1] * dv + t[1] * du)


def _emit(spec, B, net, layer, pts, w, via_at=None, via=None, endpoint_dir=None, layers_after=None, pad_ref=None):
    pts = [_rnd(p) for p in pts]
    spec['paths'].append({'layer': layer, 'net': net, 'w': w, 'pts': pts, 'from': pad_ref})
    if via_at is not None:
        _add_via(spec, B, via_at, net, via)
        spec['meta']['endpoints'].append({'net': net, 'at': _rnd(via_at), 'layers': [l for l in B.cu if l != layer] or [layer], 'dir': endpoint_dir, 'via': True})
    else:
        spec['meta']['endpoints'].append({'net': net, 'at': pts[-1], 'layers': [layer], 'dir': endpoint_dir, 'via': False})


# ------------------------------------------------------------------ F1 stubs
def stubs(B, ref, pins=None, length=None, width='pad', clearance=0.15, extra=0.55, layer=None, grid=True):
    """F1: straight pad-width stub along the pad long axis, outward. length measured from pad centre
    (default Lp/2+extra, extra in 0.3..0.8); end snapped to the 0.025 grid along the stub axis when axis-aligned."""
    spec = _new_spec('stubs_' + ref)
    rows = P.pad_rows(B, ref)
    for r, k, p in _pick_pins(rows, pins):
        n, t = r['normal'], r['tangent']
        w = _wsel(width, r, B)
        L = length if length is not None else r['length'] / 2 + extra
        end = _pt(p, n, t, 0, L)
        if grid and (abs(n[0]) < 1e-6 or abs(n[1]) < 1e-6):
            if abs(n[0]) < 1e-6:
                ey = snap(end[1]); L = (ey - p['y']) / n[1]
            else:
                ex = snap(end[0]); L = (ex - p['x']) / n[0]
            end = _pt(p, n, t, 0, L)
        lay = layer or P.outer_layer(p)
        _emit(spec, B, p['net'], lay, [(p['x'], p['y']), end], w, endpoint_dir=[n[0], n[1]], pad_ref='%s.%s' % (ref, p['num']))
    spec['meta'].update({'kind': 'stubs', 'ref': ref})
    check_spec(B, spec, clearance)
    return finalize(spec)


# ------------------------------------------------------------------ F4 single via row
def via_row(B, ref, side=None, pins=None, s=0.9, c_toe=None, layer_out=None, width='pad', clearance=0.15, via=None, jog_start=0.2):
    """F4: one via per pin in a single row parallel to the pad row. via lateral_i = (i-(n-1)/2)*s about the row centre of
    the selected pins, one 45° jog per escape (outer pins jog outward, none for the centre pin), via centre c_toe past
    the toe (default r+0.275 = 0.575 for 0.6 vias)."""
    via = via or board_via(B)
    D = via[0]
    ctoe = c_toe if c_toe is not None else D / 2 + 0.275
    spec = _new_spec('via_row_' + ref)
    rows = P.pad_rows(B, ref)
    if side:
        rows = [r for r in rows if r['side'] in (side if isinstance(side, (list, tuple)) else [side])]
    for r in rows:
        sel = [(k, p) for k, p in enumerate(r['pads']) if p['net'] != '' and (pins is None or str(p['num']) in {str(x) for x in pins})]
        if not sel:
            continue
        n, t = r['normal'], r['tangent']
        P_ = r['pitch'] or s
        s_eff = max(s, P_)
        us = [r['u'][k] for k, _ in sel]
        uc = (us[0] + us[-1]) / 2
        m = len(sel)
        jogs = []
        for i, (k, p) in enumerate(sel):
            via_u = uc + (i - (m - 1) / 2) * s_eff
            jogs.append(via_u - r['u'][k])
        dmax = max(abs(j) for j in jogs)
        v_via = r['length'] / 2 + ctoe
        v1 = max(v_via - dmax - 0.15, r['length'] / 2 + jog_start)
        w = _wsel(width, r, B)
        for (k, p), j in zip(sel, jogs):
            lay = layer_out or P.outer_layer(p)
            pts = [(p['x'], p['y']), _pt(p, n, t, 0, v1)]
            if abs(j) > 1e-6:
                pts.append(_pt(p, n, t, j, v1 + abs(j)))
            end = _pt(p, n, t, j, v_via)
            if abs(j) > 1e-6 and v1 + abs(j) > v_via + 1e-6:
                spec['meta']['skipped'].append({'pad': '%s.%s' % (ref, p['num']), 'why': 'jog does not fit before via'})
            if math.hypot(pts[-1][0] - end[0], pts[-1][1] - end[1]) > 1e-6:
                pts.append(end)
            _emit(spec, B, p['net'], lay, pts, w, via_at=end, via=via, endpoint_dir=[n[0], n[1]], pad_ref='%s.%s' % (ref, p['num']))
    spec['meta'].update({'kind': 'via_row', 'ref': ref, 's': s, 'c_toe': ctoe, 'via': list(via)})
    check_spec(B, spec, clearance)
    return finalize(spec)


# ------------------------------------------------------------------ F5 lattice
def lattice_column_pitch(width, via_d, clearance, n_between=2, P=0.5, floor=1.38):
    """Column pitch so n_between traces fit between adjacent via columns: D + N*w + (N+1)*g, quantised up to a
    multiple of the pin pitch, never below `floor` (Anhad v5 rule)."""
    req = max(via_d + n_between * width + (n_between + 1) * clearance, floor)
    k = max(1, math.ceil(req / P - 1e-9))
    return req, k * P, k


def via_lattice(B, ref, pins=None, k=None, columns_pitch=None, shared_columns=True, n_between=2, s=0.9, c_toe=None,
                direction=None, layer_out=None, width='pad', clearance=0.15, col_gap=0.10, via=None, spreads=(0.0, 0.1, 0.2, 0.3)):
    """F5 staggered via lattice for fine-pitch connector rows.
    shared_columns=True (v5): the vias of ALL rows sit in common columns (tangent coordinate grid, pitch >= D+N*w+(N+1)*g,
    default g=col_gap=0.10, floor 1.38 -> 1.5 for a 0.5 pitch row); a column holds m=pitch/P pins per row stacked on m via
    levels (level step sqrt(s^2-P^2) = F5 delta). Jogs only on the outer layer (one 45° jog per pin). Per column group the
    level assignment (permutation) and a small outward lateral spread are searched to minimise clearance conflicts.
    shared_columns=False: classic F5: k levels, via on its own pin axis (level = index mod k).
    direction: 'inward' (default for two facing rows: vias between the rows) | 'outward'."""
    from itertools import permutations
    via = via or board_via(B)
    D = via[0]
    ctoe = c_toe if c_toe is not None else D / 2 + 0.275
    spec = _new_spec('via_lattice_' + ref)
    rows = P.pad_rows(B, ref)
    if pins is not None:
        ps = {str(x) for x in pins}
    ck = Checker(B, clearance)
    facing = len(rows) == 2 and abs(rows[0]['normal'][0] + rows[1]['normal'][0]) < 1e-6 and abs(rows[0]['normal'][1] + rows[1]['normal'][1]) < 1e-6
    sign = -1 if (direction == 'inward' or (direction is None and facing)) else 1
    plan = []
    for r in rows:
        sel = [(kk, p) for kk, p in enumerate(r['pads']) if p['net'] != '' and (pins is None or str(p['num']) in ps)]
        if sel:
            plan.append((r, sel))
    if not plan:
        return finalize(spec)
    P0 = plan[0][0]['pitch'] or 0.5
    w0 = _wsel(width, plan[0][0], B)
    req, colp, m = lattice_column_pitch(w0, D, col_gap, n_between, P0)
    if columns_pitch:
        colp = columns_pitch; m = max(1, round(colp / P0))
    if not shared_columns:
        m = k or max(1, math.ceil(s / P0 - 1e-9))
    spec['meta'].update({'kind': 'via_lattice', 'ref': ref, 'column_pitch': colp, 'pins_per_column': m, 'required_pitch': req,
                         'direction': 'inward' if sign < 0 else 'outward', 'via': list(via)})
    dv = math.sqrt(max(s * s - P0 * P0, 0.04)) if P0 < s else 0.3
    if facing and sign < 0:
        depth = abs(rows[0]['toe'] + rows[1]['toe']) if False else abs((rows[0]['offset'] + rows[0]['length'] / 2 * -1) - (rows[1]['offset'] * -1 - rows[1]['length'] / 2 * -1)) if False else None
        gap = math.hypot(*(rows[0]['pads'][0]['x'] - rows[1]['pads'][0]['x'], rows[0]['pads'][0]['y'] - rows[1]['pads'][0]['y'])) if False else None
        # distance between the two facing toes along the normal
        n0 = rows[0]['normal']
        c0 = rows[0]['offset']; c1 = rows[1]['offset']
        sep = abs(c1 - c0 if False else (rows[1]['pads'][0]['x'] - rows[0]['pads'][0]['x']) * n0[0] + (rows[1]['pads'][0]['y'] - rows[0]['pads'][0]['y']) * n0[1])
        free = sep - (rows[0]['length'] + rows[1]['length']) / 2 - 2 * (clearance + D / 2)
        spec['meta']['levels_fit'] = int(max(0, math.floor(free / dv + 1e-9)) + 1) if free >= 0 else 0
        spec['meta']['band_free'] = round(free, 3)
    # common tangent origin of the columns (rows share tangent only if parallel & facing: use world x/y projection)
    def world_u(r, p):  # coordinate along a fixed axis shared by both rows: abs(tangent)
        tt = r['tangent']
        if tt[0] < -1e-6 or (abs(tt[0]) < 1e-6 and tt[1] < 0): tt = (-tt[0], -tt[1])
        return p['x'] * tt[0] + p['y'] * tt[1], tt
    allu = [world_u(r, p)[0] for r, sel in plan for _, p in sel]
    u0 = min(allu) - 1e-6
    for r, sel in plan:
        n, t = r['normal'], r['tangent']
        w = _wsel(width, r, B)
        dirv = (sign * n[0], sign * n[1])
        flip = world_u(r, sel[0][1])[1] != tuple(t)  # tangent used for columns is reversed w.r.t. row tangent
        groups = collections.OrderedDict()
        for kk, p in sel:
            uw, tt = world_u(r, p)
            if shared_columns:
                gi = int((uw - u0) // colp)
            else:
                gi = (kk // m)
            groups.setdefault(gi, []).append((kk, p, uw))
        for gi, gl in groups.items():
            if shared_columns:
                ucol_w = u0 + (gi + 0.5) * colp
            else:
                ucol_w = sum(x[2] for x in gl) / len(gl)
            tt = world_u(r, gl[0][1])[1]
            best = None
            nl = len(gl)
            for perm in permutations(range(m if shared_columns else m)[:max(nl, 1)] if False else range(nl)):
                for spr in (spreads if shared_columns else (0.0,)):
                    items = []
                    for (kk, p, uw), lev in zip(gl, perm):
                        d_pin = uw - ucol_w
                        vu = ucol_w + d_pin * (1 + spr / max(P0, 1e-6)) if shared_columns else uw
                        if not shared_columns:
                            lev = kk % m
                        v_via = r['length'] / 2 + ctoe + lev * dv
                        jog = vu - uw
                        v1 = v_via - abs(jog)
                        v1 = max(v1, r['length'] / 2 + 0.2)
                        pts = [(p['x'], p['y']), (p['x'] + dirv[0] * v1, p['y'] + dirv[1] * v1)]
                        if abs(jog) > 1e-6:
                            pts.append((pts[-1][0] + tt[0] * jog + dirv[0] * abs(jog), pts[-1][1] + tt[1] * jog + dirv[1] * abs(jog)))
                        end = (p['x'] + dirv[0] * v_via + tt[0] * jog, p['y'] + dirv[1] * v_via + tt[1] * jog)
                        if pts[-1] != end and abs(jog) < 1e-9: pts[-1] = end
                        elif math.hypot(pts[-1][0] - end[0], pts[-1][1] - end[1]) > 1e-6: pts.append(end)
                        items.append((p, pts, end))
                    tmp = _new_spec('t')
                    lay = layer_out or P.outer_layer(gl[0][1])
                    for p, pts, end in items:
                        tmp['paths'].append({'layer': lay, 'net': p['net'], 'w': w, 'pts': [_rnd(q) for q in pts]})
                        tmp['vias'].append({'at': _rnd(end), 'net': p['net'], 'd': via[0], 'drill': via[1], 'layers': list(B.cu)})
                    cs = check_spec(B, tmp, clearance, checker=ck)
                    # own-group + previous-group self conflicts are included via spec check below
                    score = len(cs)
                    if best is None or score < best[0]:
                        best = (score, items)
                    if score == 0: break
                if best and best[0] == 0: break
            for p, pts, end in best[1]:
                lay = layer_out or P.outer_layer(p)
                _emit(spec, B, p['net'], lay, pts, w, via_at=end, via=via, endpoint_dir=[dirv[0], dirv[1]], pad_ref='%s.%s' % (ref, p['num']))
    check_spec(B, spec, clearance, checker=ck)
    return finalize(spec)


# ------------------------------------------------------------------ F2 spider
def qfn_spider(B, ref, length=None, bend_len=0.5, n_fan=None, bend='radial', width='pad', clearance=0.15, extra=0.55, layer=None):
    """F2: per side the middle pins get a straight F1 stub; the 2 (n<=8: 2, else 3) pins nearest each corner get stub +
    one 45° bend (radial fan: bend toward the side's end, i.e. away from the footprint centre line; bend='inward' mirrors it).
    Bends are staggered by P*tan(22.5°) so the fanned lanes keep their pitch (A4); the pin nearest the corner bends first."""
    spec = _new_spec('spider_' + ref)
    for r in P.pad_rows(B, ref):
        n, t = r['normal'], r['tangent']
        nn = r['n']
        nf = n_fan if n_fan is not None else (2 if nn <= 8 else 3)
        Pt = r['pitch'] or 0.5
        w = _wsel(width, r, B)
        L0 = length if length is not None else r['length'] / 2 + extra
        for k, p in enumerate(r['pads']):
            if p['net'] == '':
                continue
            lay = layer or P.outer_layer(p)
            stub_end = (p['x'] + n[0] * L0, p['y'] + n[1] * L0)
            if abs(n[0]) < 1e-6 or abs(n[1]) < 1e-6:
                L = L0
                L = (snap(p['y'] + n[1] * L0) - p['y']) / n[1] if abs(n[0]) < 1e-6 else (snap(p['x'] + n[0] * L0) - p['x']) / n[0]
                L0_k = L
            else:
                L0_k = L0
            from_end = min(k, nn - 1 - k)  # 0 = nearest a corner
            pts = [(p['x'], p['y'])]
            if from_end < nf and nn > 2 * nf - 1:
                sgn = -1 if k < nn - 1 - k else 1  # corner side along tangent
                if bend == 'inward': sgn = -sgn
                bs = L0_k + from_end * Pt * TAN22
                b1 = (p['x'] + n[0] * bs, p['y'] + n[1] * bs)
                b2 = (b1[0] + sgn * t[0] * bend_len + n[0] * bend_len, b1[1] + sgn * t[1] * bend_len + n[1] * bend_len)
                pts += [b1, b2]
                d = (sgn * t[0] + n[0], sgn * t[1] + n[1]); dl = math.hypot(*d); d = [d[0] / dl, d[1] / dl]
            else:
                pts.append((p['x'] + n[0] * L0_k, p['y'] + n[1] * L0_k)); d = [n[0], n[1]]
            _emit(spec, B, p['net'], lay, pts, w, endpoint_dir=[round(d[0], 6), round(d[1], 6)], pad_ref='%s.%s' % (ref, p['num']))
    spec['meta'].update({'kind': 'qfn_spider', 'ref': ref})
    check_spec(B, spec, clearance)
    return finalize(spec)


# ------------------------------------------------------------------ F2 exposed pad lattice
def ep_vias(B, ref, pad=None, clearance=0.15, via=None, pitch_x=1.4, pitch_y=0.7, inset=0.1):
    """F2: staggered (checkerboard) via lattice inside the exposed pad: n_x=floor((EP_x-D)/1.4)+1 alternating with n_x-1,
    rows every 0.7. Vias carry the EP net; centred on the pad."""
    via = via or board_via(B)
    D = via[0]
    ep = B.pad(ref, pad) if pad is not None else P.ep_pad(B, ref)
    spec = _new_spec('ep_' + ref)
    if ep is None:
        spec['meta']['skipped'].append({'why': 'no exposed pad'})
        return finalize(spec)
    xs = [q[0] for q in ep['poly']]; ys = [q[1] for q in ep['poly']]
    ex, ey = max(xs) - min(xs), max(ys) - min(ys)
    cx, cy = (max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2
    nx = int(math.floor((ex - D - 2 * inset + 1e-9) / pitch_x)) + 1
    nrow = int(math.floor((ey - D - 2 * inset + 1e-9) / pitch_y)) + 1
    nx = max(nx, 1)
    for i in range(nrow):
        cnt = nx if i % 2 == 0 else nx - 1
        for j in range(cnt):
            x = cx + (j - (cnt - 1) / 2) * pitch_x
            y = cy + (i - (nrow - 1) / 2) * pitch_y
            _add_via(spec, B, (x, y), ep['net'], via)
    spec['meta'].update({'kind': 'ep_vias', 'ref': ref, 'pad': ep['num'], 'ep_size': [round(ex, 3), round(ey, 3)], 'count': len(spec['vias'])})
    check_spec(B, spec, clearance)
    return finalize(spec)


# ------------------------------------------------------------------ CLI
def cli(argv=None):
    ap = argparse.ArgumentParser(prog='pcbtool escape', description='fanout generators -> JSON edit spec')
    ap.add_argument('kind', choices=['stubs', 'via_row', 'via_lattice', 'qfn_spider', 'ep_vias'])
    ap.add_argument('pcb'); ap.add_argument('ref')
    ap.add_argument('--pins', help='comma separated pad numbers')
    ap.add_argument('--side'); ap.add_argument('--length', type=float); ap.add_argument('--width', default='pad')
    ap.add_argument('--s', type=float, default=0.9); ap.add_argument('--c-toe', type=float)
    ap.add_argument('--layer-out'); ap.add_argument('--clearance', type=float, default=0.15)
    ap.add_argument('--k', type=int); ap.add_argument('--columns-pitch', type=float)
    ap.add_argument('--no-shared-columns', action='store_true'); ap.add_argument('--n-between', type=int, default=2)
    ap.add_argument('--direction'); ap.add_argument('--pad')
    ap.add_argument('--drop-conflicts', action='store_true'); ap.add_argument('--out')
    a = ap.parse_args(argv)
    B = board.load(a.pcb)
    pins = a.pins.split(',') if a.pins else None
    wd = a.width if a.width == 'pad' else float(a.width)
    if a.kind == 'stubs': sp = stubs(B, a.ref, pins, a.length, wd, a.clearance)
    elif a.kind == 'via_row': sp = via_row(B, a.ref, a.side, pins, a.s, a.c_toe, a.layer_out, wd, a.clearance)
    elif a.kind == 'via_lattice':
        sp = via_lattice(B, a.ref, pins, a.k, a.columns_pitch, not a.no_shared_columns, a.n_between, a.s, a.c_toe, a.direction, a.layer_out, wd, a.clearance)
    elif a.kind == 'qfn_spider': sp = qfn_spider(B, a.ref, a.length, width=wd, clearance=a.clearance)
    else: sp = ep_vias(B, a.ref, a.pad, a.clearance)
    if a.drop_conflicts: drop_conflicts(sp)
    s = json.dumps(sp, indent=1)
    if a.out: open(a.out, 'w').write(s)
    print('%s %s: %d paths, %d vias, %d endpoints, %d conflicts' % (a.kind, a.ref, len(sp['paths']), len(sp['vias']), len(sp['meta']['endpoints']), len(sp['meta']['conflicts'])), file=sys.stderr)
    return sp


if __name__ == '__main__':
    cli(sys.argv[1:])
