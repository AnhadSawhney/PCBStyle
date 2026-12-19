"""Validate an edit spec against a board BEFORE writing it: clearance + Anhad style lint (+ optional pour islands).
Also `lint_board`: style lint of existing copper (constant width / necking, octilinear, ladder, via size).

Errors (block apply):  CLEARANCE (other-net copper, per-class clearance), EDGE, SELF (spec vs spec), ANGLE (non-octilinear),
                       LADDER (width not on ladder), NECK (width change along a trace not at a pad/via = R14), VIA_SIZE
Warnings:              NARROW (signal narrower than --signal-width), VIA_COUNT (>2 vias on a signal net), TURN90 / ACUTE,
                       DANGLING (path end not on same-net copper), ISLAND (new starved pour area; with islands=True)"""
import json, math
from shapely.geometry import LineString, Point, Polygon
from shapely.strtree import STRtree
from .board import Board

LADDER = [0.15, 0.2, 0.25, 0.3, 0.35, 0.4, 0.45, 0.5, 0.6, 0.8, 1.0, 1.15, 1.25, 1.5, 2.0]
EPS = 1e-4


def _is_power(net):
    try:
        from .power import net_class
        if net_class(net) in ('Power', 'PowerHV', 'LED'): return True
    except Exception:
        pass
    n = net.upper().lstrip('/')
    return n.startswith(('+', 'GND', 'VBUS', 'VIN', 'VCC', 'VDD', 'PWR', '-'))


def _clear_for(a, b, base, hv):
    return max(base, hv) if (_hv(a) or _hv(b)) else base


def _hv(net):
    try:
        from .power import net_class
        return net_class(net) == 'PowerHV'
    except Exception:
        return '48V' in net


def octi(a, b, tol=0.01):
    dx, dy = b[0] - a[0], b[1] - a[1]
    if abs(dx) < 1e-6 and abs(dy) < 1e-6: return True
    ang = math.degrees(math.atan2(dy, dx)) % 45
    return min(ang, 45 - ang) < tol * 45 / max(math.hypot(dx, dy), 1e-6) + 0.05


def turn_deg(a, b, c):
    v1 = (b[0] - a[0], b[1] - a[1]); v2 = (c[0] - b[0], c[1] - b[1])
    n1, n2 = math.hypot(*v1), math.hypot(*v2)
    if n1 < 1e-9 or n2 < 1e-9: return 0
    cs = max(-1, min(1, (v1[0] * v2[0] + v1[1] * v2[1]) / n1 / n2))
    return math.degrees(math.acos(cs))


class Ctx:
    """Per-layer STRtrees of board copper (pads, tracks, vias; zone fills optional) + edges."""
    def __init__(self, B, zones=False, remove=()):
        self.B = B; self.layers = {}
        rm = set(remove)
        for l in B.cu:
            items = [it for it in B.copper_on(l, zones=zones) if it[3] not in rm]
            self.layers[l] = (STRtree([it[0] for it in items]) if items else None, items)
        self.edge_lines = [LineString([(e[0], e[1]), (e[2], e[3])]) for e in B.edges]
        self.edge_tree = STRtree(self.edge_lines) if self.edge_lines else None

    def near(self, layer, geom, dist):
        tr, items = self.layers.get(layer, (None, []))
        if tr is None: return []
        return [items[i] for i in tr.query(geom.buffer(dist))]


def _spec_items(spec, B):
    out = []  # (layer, geom_centreline, w, net, label, kind)
    for k, p in enumerate(spec.get('paths', [])):
        for a, b in zip(p['pts'], p['pts'][1:]):
            out.append((p['layer'], LineString([a, b]) if a != b else Point(a), p['w'], p['net'], 'path%d' % k, 'track'))
    for k, v in enumerate(spec.get('vias', [])):
        lays = v.get('layers')
        span = B.cu if not lays or tuple(lays) == ('F.Cu', 'B.Cu') else B.cu[min(B.cu.index(x) for x in lays):max(B.cu.index(x) for x in lays) + 1]
        for l in span:
            out.append((l, Point(v['at']), v.get('d', 0.6), v['net'], 'via%d' % k, 'via'))
    return out


def check_spec(board, spec, clearance=0.15, hv_clearance=0.4, edge=0.5, signal_width=0.25, islands=False, max_vias=2):
    B = board if isinstance(board, Board) else Board.load(board)
    rm = set(spec.get('delete_uuids', []))
    padnet = {(p['ref'], str(p['pad'])): p['net'] for p in spec.get('padnet', [])}
    if padnet:
        for p in B.pads:
            k = (p['ref'], str(p['num']))
            if k in padnet: p['net'] = padnet[k]
    setnet = {s['uuid']: s['net'] for s in spec.get('setnet', [])}
    for t in B.tracks + B.vias:
        if t['uuid'] in setnet: t['net'] = setnet[t['uuid']]
    ctx = Ctx(B, zones=False, remove=rm)
    errs, warns = [], []
    def E(kind, msg, at): errs.append({'kind': kind, 'msg': msg, 'at': [round(at[0], 3), round(at[1], 3)]})
    def W(kind, msg, at): warns.append({'kind': kind, 'msg': msg, 'at': [round(at[0], 3), round(at[1], 3)]})
    items = _spec_items(spec, B)
    for (layer, g, w, net, lab, kind) in items:
        c = g.interpolate(0.5, normalized=True) if isinstance(g, LineString) else g
        cl = _clear_for(net, '', clearance, hv_clearance)
        for (og, onet, okind, oref) in ctx.near(layer, g, w / 2 + max(cl, hv_clearance)):
            if onet == net and onet != '': continue
            need = w / 2 + _clear_for(net, onet, clearance, hv_clearance) - EPS
            d = g.distance(og)
            if d < need:
                E('CLEARANCE', '%s %s on %s: %.3f < %.3f to %s %s (%s)' % (lab, net, layer, d + w / 2 - w / 2, need, okind, oref, onet), (c.x, c.y))
        if ctx.edge_tree is not None:
            for i in ctx.edge_tree.query(g.buffer(w / 2 + edge)):
                if g.distance(ctx.edge_lines[i]) < w / 2 + edge - EPS:
                    E('EDGE', '%s %s on %s within %.2f of board edge' % (lab, net, layer, edge), (c.x, c.y)); break
    # spec vs spec
    tr = STRtree([it[1] for it in items]) if items else None
    for i, A in enumerate(items):
        for j in tr.query(A[1].buffer(A[2] / 2 + hv_clearance + 1.0)):
            if j <= i: continue
            Bi = items[j]
            if A[0] != Bi[0] or A[3] == Bi[3]: continue
            need = (A[2] + Bi[2]) / 2 + _clear_for(A[3], Bi[3], clearance, hv_clearance) - EPS
            if A[1].distance(Bi[1]) < need:
                c = A[1].interpolate(0.5, normalized=True) if isinstance(A[1], LineString) else A[1]
                E('SELF', '%s %s vs %s %s on %s: %.3f < %.3f' % (A[4], A[3], Bi[4], Bi[3], A[0], A[1].distance(Bi[1]), need), (c.x, c.y))
    # style lint on paths
    via_sizes = {(round(v['d'], 3), round(v['drill'], 3)) for v in B.vias if not _is_power(v['net'])}
    for k, p in enumerate(spec.get('paths', [])):
        pts, w, net = p['pts'], p['w'], p['net']
        if not any(abs(w - x) < 1e-6 for x in LADDER): E('LADDER', 'path%d %s width %.3f not on ladder' % (k, net, w), pts[0])
        if not _is_power(net) and w < signal_width - 1e-6:
            W('NARROW', 'path%d %s width %.3f < signal width %.2f (Anhad: keep 0.25, never neck between vias)' % (k, net, w, signal_width), pts[0])
        for a, b in zip(pts, pts[1:]):
            if not octi(a, b): E('ANGLE', 'path%d %s segment %s->%s not octilinear' % (k, net, a, b), a)
        for a, b, c in zip(pts, pts[1:], pts[2:]):
            t = turn_deg(a, b, c)
            if t > 135 - 1: E('ACUTE', 'path%d %s acute turn %.0f deg' % (k, net, t), b)
            elif t > 46: W('TURN90', 'path%d %s %.0f deg corner (use two 45s)' % (k, net, t), b)
    # necking: path end meets same-net track of a different width at a point that is not a pad/via
    nodes = {}
    def addnode(pt, w, src):
        nodes.setdefault((round(pt[0], 3), round(pt[1], 3)), []).append((w, src))
    for p in spec.get('paths', []):
        addnode(p['pts'][0], p['w'], ('spec', p['net'], p['layer'])); addnode(p['pts'][-1], p['w'], ('spec', p['net'], p['layer']))
    for t in B.tracks:
        if t['uuid'] in rm: continue
        for pt in (t['a'], t['b']):
            key = (round(pt[0], 3), round(pt[1], 3))
            if key in nodes: addnode(pt, t['w'], ('board', t['net'], t['layer']))
    for key, lst in nodes.items():
        ws = {round(w, 3) for w, s in lst}
        if len(ws) > 1 and any(s[0] == 'spec' for w, s in lst):
            P = Point(key)
            on_term = any(it[2] in ('pad', 'via') and it[0].distance(P) < 1e-3 for l in B.cu for it in ctx.near(l, P, 0.01))
            on_term = on_term or any(math.hypot(v['at'][0] - key[0], v['at'][1] - key[1]) < 1e-3 for v in spec.get('vias', []))
            if not on_term: E('NECK', 'width changes %s at a free point (R14 constant width)' % sorted(ws), key)
    for v in spec.get('vias', []):
        sz = (round(v.get('d', 0.6), 3), round(v.get('drill', 0.3), 3))
        if not _is_power(v['net']) and via_sizes and sz not in via_sizes and len(via_sizes) == 1:
            E('VIA_SIZE', 'via %s %s differs from board signal via %s (R6)' % (v['net'], sz, via_sizes), v['at'])
    cnt = {}
    for v in spec.get('vias', []): cnt[v['net']] = cnt.get(v['net'], 0) + 1
    for net, n in cnt.items():
        tot = n + sum(1 for v in B.vias if v['net'] == net and v['uuid'] not in rm)
        if not _is_power(net) and tot > max_vias:
            W('VIA_COUNT', '%s has %d vias (%d new); style ≤%d per signal net' % (net, tot, n, max_vias), [0, 0])
    # dangling ends
    for k, p in enumerate(spec.get('paths', [])):
        for end in (p['pts'][0], p['pts'][-1]):
            P = Point(end)
            ok = any(it[1] == p['net'] for it in ctx.near(p['layer'], P, 0.001) if it[0].distance(P) < 1e-3)
            ok = ok or any(math.hypot(v['at'][0] - end[0], v['at'][1] - end[1]) < 1e-3 for v in spec.get('vias', []) if v['net'] == p['net'])
            ok = ok or any(q is not p and q['net'] == p['net'] and q['layer'] == p['layer'] and LineString(q['pts']).distance(P) < 1e-3
                           for q in spec.get('paths', []) if len(q['pts']) > 1)
            if not ok: W('DANGLING', 'path%d %s end %s not on same-net copper' % (k, p['net'], end), end)
    if islands:
        try:
            from .islands import islands_for_spec
            for r in islands_for_spec(B, spec):
                W('ISLAND', 'new %s %s area on %s %.1f mm² fenced by %s' % (r['kind'], r['net'], r['layer'], r['area'],
                  ','.join(sorted({f['net'] for f in r['fence'][:3]}))), r['centroid'])
        except Exception as ex:  # never let the optional check kill a check run
            W('ISLAND', 'island check failed: %s' % ex, [0, 0])
    return {'errors': errs, 'warnings': warns}


def lint_board(board, signal_width=0.25, layers=None, nets=None):
    """Style lint of existing copper: NECK (width change at a free node), ANGLE, LADDER, NARROW signal, VIA_SIZE mix."""
    B = board if isinstance(board, Board) else Board.load(board)
    errs, warns = [], []
    term = {}
    for p in B.pads:
        for l in p['layers']: term.setdefault(l, []).append(Polygon(p['poly']).buffer(0))
    for v in B.vias:
        for l in v['layers']: term.setdefault(l, []).append(Point(v['at']).buffer(v['d'] / 2))
    trees = {l: STRtree(g) for l, g in term.items()}
    nodes = {}
    for t in B.tracks:
        if layers and t['layer'] not in layers: continue
        if nets and t['net'] not in nets: continue
        if t.get('arc'): continue
        for pt in (t['a'], t['b']):
            nodes.setdefault((t['layer'], t['net'], round(pt[0], 3), round(pt[1], 3)), set()).add(round(t['w'], 3))
        if not octi(t['a'], t['b']):
            errs.append({'kind': 'ANGLE', 'msg': '%s %s any-angle segment' % (t['net'], t['layer']), 'at': t['a'], 'uuid': t['uuid']})
        if not any(abs(t['w'] - x) < 1e-6 for x in LADDER):
            errs.append({'kind': 'LADDER', 'msg': '%s width %.3f off ladder' % (t['net'], t['w']), 'at': t['a'], 'uuid': t['uuid']})
        if not _is_power(t['net']) and t['w'] < signal_width - 1e-6:
            warns.append({'kind': 'NARROW', 'msg': '%s %s width %.3f' % (t['net'], t['layer'], t['w']), 'at': t['a'], 'uuid': t['uuid']})
    for (l, net, x, y), ws in nodes.items():
        if len(ws) > 1:
            P = Point(x, y); tr = trees.get(l)
            if tr is not None and any(term[l][i].distance(P) < 1e-3 for i in tr.query(P.buffer(0.01))): continue
            errs.append({'kind': 'NECK', 'msg': '%s %s width changes %s at free node' % (net, l, sorted(ws)), 'at': [x, y]})
    vs = {}
    for v in B.vias:
        if not _is_power(v['net']): vs[(v['d'], v['drill'])] = vs.get((v['d'], v['drill']), 0) + 1
    if len(vs) > 1:
        warns.append({'kind': 'VIA_SIZE', 'msg': 'signal via sizes mixed: %s' % vs, 'at': [0, 0]})
    return {'errors': errs, 'warnings': warns}


def format_report(rep, limit=40):
    from collections import Counter
    out = ['errors %d  warnings %d' % (len(rep['errors']), len(rep['warnings']))]
    for name in ('errors', 'warnings'):
        c = Counter(x['kind'] for x in rep[name])
        if c: out.append('  %s: %s' % (name, dict(c)))
        for x in rep[name][:limit]:
            out.append('  %s %-9s %s @(%.2f,%.2f)' % ('E' if name == 'errors' else 'W', x['kind'], x['msg'], x['at'][0], x['at'][1]))
        if len(rep[name]) > limit: out.append('  ... %d more' % (len(rep[name]) - limit))
    return '\n'.join(out)


def cli(argv):
    import argparse
    ap = argparse.ArgumentParser(prog='pcbtool check', description='clearance + style check of a spec (or lint the board with no spec)')
    ap.add_argument('board'); ap.add_argument('spec', nargs='?')
    ap.add_argument('--clearance', type=float, default=0.15); ap.add_argument('--hv', type=float, default=0.4)
    ap.add_argument('--edge', type=float, default=0.5); ap.add_argument('--signal-width', type=float, default=0.25)
    ap.add_argument('--islands', action='store_true', help='also report new starved pour areas the spec creates')
    ap.add_argument('--layers'); ap.add_argument('--json'); ap.add_argument('--limit', type=int, default=40)
    a = ap.parse_args(argv)
    if a.spec:
        rep = check_spec(a.board, json.load(open(a.spec)), a.clearance, a.hv, a.edge, a.signal_width, a.islands)
    else:
        rep = lint_board(a.board, a.signal_width, a.layers.split(',') if a.layers else None)
    print(format_report(rep, a.limit))
    if a.json: json.dump(rep, open(a.json, 'w'), indent=1)
    return 1 if rep['errors'] else 0
