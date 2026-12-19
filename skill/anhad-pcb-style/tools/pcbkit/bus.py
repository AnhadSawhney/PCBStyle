"""bus.py — pitch-preserving bus planning.

    offset_bus(centreline_pts, n, pitch, side='both'|'left'|'right', chamfer=None, return_info=False) -> n lanes (left->right)
    plan_bus(B, starts, ends=None, layer='F.Cu', width=0.25, gap=None, waypoints=(), clearance=0.15) -> spec
    lane_capacity(B, layer, cut, width, clearance, edge_clearance=0.3) -> {'n','intervals',...}
Geometry in KiCad coords (y down). 'left' = on screen left of the travel direction (normal (dy,-dx))."""
import math, argparse, json, sys, statistics
from . import board
from .escape import _new_spec, check_spec, Checker, TAN22, finalize

EPS = 1e-9


def _dir(a, b):
    d = (b[0] - a[0], b[1] - a[1]); l = math.hypot(*d)
    return (d[0] / l, d[1] / l), l


def _is_octi(d, tol=1e-6):
    return abs(d[0]) < tol or abs(d[1]) < tol or abs(abs(d[0]) - abs(d[1])) < 1e-4


def _left(d):
    return (d[1], -d[0])


def _clean(pts):
    out = [tuple(pts[0])]
    for p in pts[1:]:
        if math.hypot(p[0] - out[-1][0], p[1] - out[-1][1]) > 1e-9:
            out.append(tuple(p))
    ch = True
    while ch and len(out) > 2:
        ch = False
        for i in range(1, len(out) - 1):
            d1, _ = _dir(out[i - 1], out[i]); d2, _ = _dir(out[i], out[i + 1])
            if abs(d1[0] * d2[1] - d1[1] * d2[0]) < 1e-9 and d1[0] * d2[0] + d1[1] * d2[1] > 0:
                del out[i]; ch = True; break
    return out


def _turn(d1, d2):
    cr = d1[0] * d2[1] - d1[1] * d2[0]; dt = d1[0] * d2[0] + d1[1] * d2[1]
    return math.degrees(math.atan2(cr, dt))  # signed (y-down: + = clockwise on screen)


def offsets_for(n, pitch, side):
    if side == 'both': return [(i - (n - 1) / 2) * pitch for i in range(n)]
    if side == 'left': return [i * pitch for i in range(n)]
    if side == 'right': return [-i * pitch for i in range(n)]
    raise ValueError(side)


def split_90(pts, offs, chamfer=None, min_diag=0.3):
    """Replace each 90° vertex by two 45° vertices. Diagonal length (centreline) >= 2*max|inner offset|*tan(22.5°)+min_diag
    so even the innermost lane keeps a positive diagonal. Returns new pts."""
    omax = max(abs(o) for o in offs) if offs else 0
    need = 2 * omax * TAN22 + min_diag
    cl = max(chamfer or 0.0, need)
    out = [pts[0]]
    for i in range(1, len(pts) - 1):
        d1, l1 = _dir(pts[i - 1], pts[i]); d2, l2 = _dir(pts[i], pts[i + 1])
        ang = abs(_turn(d1, d2))
        if abs(ang - 90) < 1e-3:
            a = cl / math.sqrt(2) if abs(d1[0]) < EPS or abs(d1[1]) < EPS else cl / 2  # axis legs; diag-based 90° (rare)
            a_out = a
            if a > l1 + 1e-9 or a > l2 + 1e-9:
                raise ValueError('segment too short for 90° chamfer: need %.3f have %.3f/%.3f' % (a, l1, l2))
            out.append((pts[i][0] - d1[0] * a, pts[i][1] - d1[1] * a))
            out.append((pts[i][0] + d2[0] * a, pts[i][1] + d2[1] * a))
        elif abs(ang - 45) < 1e-3 or ang < 1e-6:
            out.append(pts[i])
        else:
            raise ValueError('unsupported turn %.1f° at vertex %d (use 45° steps)' % (ang, i))
    out.append(pts[-1])
    return out


def offset_bus(centreline_pts, n, pitch, side='both', chamfer=None, return_info=False, min_diag=0.3):
    """n concentric octilinear offsets of an octilinear centreline, lanes ordered left->right w.r.t. travel direction.
    Each 45° vertex of lane at signed left-offset o moves by o*tan(22.5°) along the run (A4: P*tan(θ/2) per lane)."""
    pts = _clean([tuple(p) for p in centreline_pts])
    for a, b in zip(pts, pts[1:]):
        d, _ = _dir(a, b)
        if not _is_octi(d):
            raise ValueError('centreline segment %s->%s not octilinear' % (a, b))
    offs = offsets_for(n, pitch, side)
    pts = split_90(pts, offs, chamfer, min_diag)
    pts = _clean(pts)
    dirs = [_dir(a, b)[0] for a, b in zip(pts, pts[1:])]
    lens = [_dir(a, b)[1] for a, b in zip(pts, pts[1:])]
    lanes = []
    for o in offs:
        lp = [(pts[0][0] + _left(dirs[0])[0] * o, pts[0][1] + _left(dirs[0])[1] * o)]
        for i in range(1, len(pts) - 1):
            n1, n2 = _left(dirs[i - 1]), _left(dirs[i])
            k = o / (1 + n1[0] * n2[0] + n1[1] * n2[1])
            lp.append((pts[i][0] + (n1[0] + n2[0]) * k, pts[i][1] + (n1[1] + n2[1]) * k))
        lp.append((pts[-1][0] + _left(dirs[-1])[0] * o, pts[-1][1] + _left(dirs[-1])[1] * o))
        # validate: no segment collapsed / reversed
        for i, (a, b) in enumerate(zip(lp, lp[1:])):
            v = (b[0] - a[0], b[1] - a[1])
            if v[0] * dirs[i][0] + v[1] * dirs[i][1] < 1e-6:
                raise ValueError('bend stagger exceeds segment %d length for offset %.3f (segment too short)' % (i, o))
        lanes.append(lp)
    lanes = sorted(lanes, key=lambda l: 0)  # keep creation order
    # creation order is by offs ascending 'left' offset => reorder left->right = descending left offset
    order = sorted(range(len(offs)), key=lambda i: -offs[i])
    lanes = [lanes[i] for i in order]
    info = {'centreline': pts, 'offsets_left_to_right': [offs[i] for i in order]}
    return (lanes, info) if return_info else lanes


def octi_path(a, b, diag_last=True):
    """Shortest octilinear polyline a->b: axis run then 45° (diag_last) or 45° then axis run."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    ax, ay = abs(dx), abs(dy)
    if ax < 1e-9 or ay < 1e-9 or abs(ax - ay) < 1e-9:
        return [tuple(a), tuple(b)]
    sx, sy = (1 if dx > 0 else -1), (1 if dy > 0 else -1)
    m = min(ax, ay)
    if ax > ay:
        mid = (b[0] - sx * m, a[1]) if diag_last else (a[0] + sx * m, a[1] + sy * m)
    else:
        mid = (a[0], b[1] - sy * m) if diag_last else (a[0] + sx * m, a[1] + sy * m)
    return [tuple(a), mid, tuple(b)]


def _snap8(v):
    ang = math.degrees(math.atan2(v[1], v[0]))
    a = round(ang / 45) * 45
    return (round(math.cos(math.radians(a)), 6), round(math.sin(math.radians(a)), 6))


def _inversions(seq):
    return sum(1 for i in range(len(seq)) for j in range(i + 1, len(seq)) if seq[i] > seq[j])


def plan_bus(B, starts, ends=None, layer='F.Cu', width=0.25, gap=None, waypoints=(), clearance=0.15, tag='bus', min_diag=0.3, check=True):
    """Plan a constant-width bus. starts/ends: [{'net','at':[x,y]}]. Lanes are assigned left->right (relative to the first
    travel direction) in geometric start order, so there are no crossings at the start. Each start joins its lane with a
    45° entry; each lane peels off to its end with a 45° exit (outermost lane peels first). If the end order differs from
    the lane order, meta.permutation (end index per lane) and meta.crossings report it (lanes are still drawn, crossings
    show up in meta.conflicts)."""
    spec = _new_spec(tag)
    n = len(starts)
    S = [tuple(s['at']) for s in starts]
    cs = (sum(p[0] for p in S) / n, sum(p[1] for p in S) / n)
    # source pitch
    if gap is None:
        srt = sorted(S, key=lambda p: (p[0], p[1]))
        sp = [math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(srt, srt[1:])]
        src_pitch = statistics.median(sp) if sp else width + clearance
        gap = max(src_pitch - width, clearance)
    pitch = width + gap
    # first direction
    wps = [tuple(w) for w in waypoints]
    tgt = wps[0] if wps else (tuple(sum(e['at'][i] for e in ends) / len(ends) for i in (0, 1)) if ends else None)
    if tgt is None:
        raise ValueError('need waypoints or ends')
    d0 = _snap8((tgt[0] - cs[0], tgt[1] - cs[1]))
    if _dir(cs, tgt)[1] > 1e-9:
        dd, _ = _dir(cs, tgt)
        if _is_octi(dd): d0 = dd
    l0 = _left(d0)
    lat = [((p[0] - cs[0]) * l0[0] + (p[1] - cs[1]) * l0[1]) for p in S]
    alo = [((p[0] - cs[0]) * d0[0] + (p[1] - cs[1]) * d0[1]) for p in S]
    order = sorted(range(n), key=lambda i: -lat[i])  # left -> right
    offs = offsets_for(n, pitch, 'both')              # left->right is descending left-offset
    lane_off = sorted(offs, reverse=True)
    entry = max(abs(lane_off[i] - lat[order[i]]) for i in range(n)) + 0.3
    c0 = (cs[0] + d0[0] * (max(alo) + entry), cs[1] + d0[1] * (max(alo) + entry))
    # centreline through waypoints (auto 45° fill)
    cl = [c0]
    for w in wps:
        seg = octi_path(cl[-1], w)
        cl += seg[1:]
    final_ref = cl[-1]
    peel = None
    if ends:
        E = [tuple(e['at']) for e in ends]
        ce = (sum(p[0] for p in E) / len(E), sum(p[1] for p in E) / len(E))
        if len(cl) == 1 or wps == []:
            seg = octi_path(cl[-1], ce, diag_last=False)
            cl = [c0] + seg[1:] if len(cl) == 1 else cl + seg[1:]
        dF, _ = _dir(cl[-2], cl[-1]) if len(cl) > 1 else (d0, 0)
        lF = _left(dF)
        # extend final line past all ends
        amax = max((p[0] - cl[-1][0]) * dF[0] + (p[1] - cl[-1][1]) * dF[1] for p in E)
        ext = max(amax, 0) + 0.5
        cl.append((cl[-1][0] + dF[0] * ext, cl[-1][1] + dF[1] * ext))
        last_anchor = cl[-2]
    lanes, info = offset_bus(cl, n, pitch, 'both', min_diag=min_diag, return_info=True)
    # attach starts
    paths = []
    for rank, i in enumerate(order):
        lp = list(lanes[rank])
        sp_ = S[i]
        q = lp[0]
        # entry: along d0 from start then 45° into lane start
        dl = (q[0] - sp_[0]) * l0[0] + (q[1] - sp_[1]) * l0[1]
        da = (q[0] - sp_[0]) * d0[0] + (q[1] - sp_[1]) * d0[1]
        pts = [sp_]
        if abs(dl) > 1e-6:
            s1 = (q[0] - d0[0] * abs(dl) - l0[0] * dl, q[1] - d0[1] * abs(dl) - l0[1] * dl)
            if da - abs(dl) < -1e-6:
                spec['meta'].setdefault('warnings', []).append('entry too short for %s' % starts[i]['net'])
            pts.append(s1)
        pts += lp
        paths.append([i, pts])
    perm = None; crossings = 0
    if ends:
        # end order left->right in final frame
        lat_e = [((p[0] - cl[-2][0]) * lF[0] + (p[1] - cl[-2][1]) * lF[1]) for p in E]
        # match ends to starts by net name when available, else by index
        eidx = {}
        for j, e in enumerate(ends): eidx.setdefault(e.get('net'), j)
        lane_end = []
        for rank, i in enumerate(order):
            j = eidx.get(starts[i]['net'], i)
            lane_end.append(j)
        end_rank = sorted(range(len(E)), key=lambda j: -lat_e[j])
        pos = {j: r for r, j in enumerate(end_rank)}
        perm = [pos[j] for j in lane_end]
        crossings = _inversions(perm)
        for rank, i in enumerate(order):
            j = lane_end[rank]
            pts = paths[rank][1]
            o = lane_off[rank]
            e = E[j]
            a_e = (e[0] - cl[-2][0]) * dF[0] + (e[1] - cl[-2][1]) * dF[1]
            dlat = lat_e[j] - o
            a_peel = a_e - abs(dlat)
            # last lane vertex is at the far extension end; cut back to the peel point on the final segment
            f0 = pts[-2]
            seg_a0 = (f0[0] - cl[-2][0]) * dF[0] + (f0[1] - cl[-2][1]) * dF[1]
            if a_peel < seg_a0 - 1e-6:
                spec['meta'].setdefault('warnings', []).append('peel of %s starts before final bend by %.3f' % (starts[i]['net'], seg_a0 - a_peel))
            pk = (cl[-2][0] + lF[0] * o + dF[0] * a_peel, cl[-2][1] + lF[1] * o + dF[1] * a_peel)
            pts[-1] = pk
            if abs(dlat) > 1e-6:
                pts.append(tuple(e))
            else:
                pts[-1] = tuple(e)
    for rank, (i, pts) in enumerate(paths):
        pts = _clean(pts)
        spec['paths'].append({'layer': layer, 'net': starts[i]['net'], 'w': width, 'pts': [[round(x, 4), round(y, 4)] for x, y in pts]})
        endd = _dir(pts[-2], pts[-1])[0]
        spec['meta']['endpoints'].append({'net': starts[i]['net'], 'at': [round(pts[-1][0], 4), round(pts[-1][1], 4)], 'layers': [layer],
                                          'dir': [round(endd[0], 6), round(endd[1], 6)], 'via': False})
    spec['meta'].update({'kind': 'plan_bus', 'pitch': round(pitch, 4), 'gap': round(gap, 4), 'width': width, 'lane_order_nets': [starts[i]['net'] for i in order],
                         'permutation': perm, 'crossings': crossings, 'centreline': [[round(x, 4), round(y, 4)] for x, y in info['centreline']]})
    if check:
        check_spec(B, spec, clearance)
    return finalize(spec)


# ------------------------------------------------------------------ lane capacity
def lane_capacity(B, layer, cut, width=0.25, clearance=0.15, edge_clearance=0.3):
    """How many constant-width tracks fit across the cut segment [[x1,y1],[x2,y2]] on `layer`: free intervals of the cut after
    subtracting obstacles inflated by clearance+w/2 (tracks, vias on the layer, pads on the layer or through, board edge)."""
    from shapely.geometry import LineString
    from shapely.ops import unary_union
    cut = [tuple(c) for c in cut]
    L = LineString(cut)
    infl = clearance + width / 2
    obs = []
    for g, net, kind, i in B.copper_on(layer, zones=False):
        obs.append(g.buffer(infl))
    for e in B.edges:
        if (e[0], e[1]) != (e[2], e[3]):
            obs.append(LineString([(e[0], e[1]), (e[2], e[3])]).buffer(edge_clearance + width / 2))
    for kp in B.keepouts(layer, 'tracks'):
        obs.append(kp.buffer(width / 2))
    free = L.difference(unary_union(obs)) if obs else L
    geoms = [g for g in getattr(free, 'geoms', [free]) if g.length > 1e-9 or not g.is_empty]
    pitch = width + clearance
    ints, total = [], 0
    for g in geoms:
        if g.is_empty: continue
        c = list(g.coords)
        ln = g.length
        k = int((ln + 1e-9) // pitch) + 1
        total += k
        ints.append({'a': [round(c[0][0], 4), round(c[0][1], 4)], 'b': [round(c[-1][0], 4), round(c[-1][1], 4)], 'length': round(ln, 4), 'n': k})
    return {'n': total, 'intervals': ints, 'cut_length': round(L.length, 4), 'pitch': pitch, 'layer': layer}


# ------------------------------------------------------------------ CLI
def cli(argv=None):
    ap = argparse.ArgumentParser(prog='pcbtool bus|capacity')
    sub = ap.add_subparsers(dest='cmd', required=True)
    b = sub.add_parser('bus'); b.add_argument('pcb'); b.add_argument('--config', required=True, help='json: {starts:[{net,at}],ends:[..]|null,layer,width,gap,waypoints,clearance,tag}')
    b.add_argument('--out')
    c = sub.add_parser('capacity'); c.add_argument('pcb'); c.add_argument('--layer', required=True)
    c.add_argument('--cut', required=True, help='x1,y1,x2,y2'); c.add_argument('--width', type=float, default=0.25); c.add_argument('--clearance', type=float, default=0.15)
    c.add_argument('--out')
    a = ap.parse_args(argv)
    B = board.load(a.pcb)
    if a.cmd == 'bus':
        cfg = json.load(open(a.config))
        res = plan_bus(B, cfg['starts'], cfg.get('ends'), cfg.get('layer', 'F.Cu'), cfg.get('width', 0.25), cfg.get('gap'), cfg.get('waypoints', []), cfg.get('clearance', 0.15), cfg.get('tag', 'bus'))
        print('bus: %d lanes pitch %.3f crossings %d conflicts %d' % (len(res['paths']), res['meta']['pitch'], res['meta']['crossings'], len(res['meta']['conflicts'])), file=sys.stderr)
    else:
        x1, y1, x2, y2 = map(float, a.cut.split(','))
        res = lane_capacity(B, a.layer, [[x1, y1], [x2, y2]], a.width, a.clearance)
        print('capacity: %d tracks across cut' % res['n'], file=sys.stderr)
    s = json.dumps(res, indent=1)
    if a.out: open(a.out, 'w').write(s)
    else: print(s)
    return res


if __name__ == '__main__':
    cli(sys.argv[1:])
