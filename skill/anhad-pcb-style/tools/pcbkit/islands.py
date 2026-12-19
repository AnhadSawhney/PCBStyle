"""islands.py — pour starvation / dead-island detection, fence attribution and fix hints.

Style rule (Anhad): no unfilled islands where traces/vias fence off area from pours; a track/via of another net must not cut a
pour so that part of the zone outline is left unfilled or becomes a disconnected (removed/dead) island.

    find_islands(B, nets=None, layers=None, emulate=False, region=None, min_area=1.0, extra=None, remove=()) -> [dict]
        dict: {zone_uuid, net, layer, kind:'starved'|'dead', area, centroid, bbox, fence:[{uuid,net,layer,kind,share}], hints:[str], stitch:[x,y]|None}
        stored mode (default): starved = nominal - stored fill - other-net copper(+clearance); dead = stored fill component with no net item.
        emulate=True: fill is rebuilt = (outline & board) - other copper(+clearance), opened by min_thickness/2, components not touching
        a net pad/via/track dropped (reported 'dead' = KiCad would remove it); starved = nominal - opened fill.
    islands_for_spec(B, spec, region=None, **kw) -> NEW starved/dead areas caused by spec (paths/vias/delete_uuids/setnet) vs current (emulated)
    cli(argv)   `islands board [--layer L] [--net N] [--emulate] [--spec s.json] [--region x0,y0,x1,y1] [--json out]`
nominal = zone outline & board (inset edge_clear 0.5) - higher-priority other-net zones - keepout copperpour - other-net copper inflated by
zone clearance (>=0.15). A starved area must hold a disc of radius min_thickness (width >= 2*min_thickness) and area >= min_area."""
import argparse, json, sys, time
from shapely.geometry import Polygon, Point, LineString, box, MultiPolygon
from shapely.ops import unary_union, polylabel
from shapely.strtree import STRtree
from . import board as _board

EDGE_CLEAR = 0.5
VIA_D, VIA_DRILL, VIA_CLR = 0.6, 0.3, 0.15


def _parts(g):
    if g is None or g.is_empty: return []
    if hasattr(g, 'geoms'):
        out = []
        for p in g.geoms: out += _parts(p)
        return out
    return [g] if g.geom_type == 'Polygon' else []


class _Ctx:
    """Obstacle index per layer: base board copper (minus removed uuids / retargeted nets) plus extra items."""
    def __init__(self, B, extra=None, remove=(), setnet=None):
        self.B = B; self.extra = extra or {}; self.remove = set(remove); self.setnet = setnet or {}
        self._items = {}; self._tree = {}; self._board = None; self._fill = {}; self._outl = {}

    def outl(self, z):
        k = id(z)
        if k not in self._outl: self._outl[k] = Polygon(z['outline']).buffer(0)
        return self._outl[k]

    def fill(self, z, layer):
        k = (id(z), layer)
        if k not in self._fill:
            ps = [Polygon(p).buffer(0) for p in z['fills'].get(layer, []) if len(p) >= 3]
            self._fill[k] = unary_union(ps) if ps else Polygon()
        return self._fill[k]

    def board_poly(self):
        if self._board is None: self._board = self.B.outline()
        return self._board

    def items(self, layer):
        if layer not in self._items:
            L = []
            for g, net, kind, uid in self.B.copper_on(layer, zones=False):
                if uid in self.remove: continue
                L.append((g, self.setnet.get(uid, net), kind, uid))
            L += self.extra.get(layer, [])
            self._items[layer] = L
            self._tree[layer] = STRtree([i[0] for i in L]) if L else None
        return self._items[layer]

    def query(self, layer, geom):
        L = self.items(layer); t = self._tree[layer]
        if not t: return []
        return [L[i] for i in t.query(geom)]


def _zone_nominal(ctx, z, layer, edge_clear, region):
    B = ctx.B
    nom = ctx.outl(z)
    nom = nom.intersection(ctx.board_poly().buffer(-edge_clear))
    if region is not None: nom = nom.intersection(box(*region))
    if nom.is_empty: return nom
    for o in B.zones:
        if o is z or o['keepout'] or layer not in o['layers'] or not o['outline']: continue
        if o['net'] != z['net'] and o['priority'] > z['priority']:
            op = ctx.outl(o)
            if op.intersects(nom): nom = nom.difference(op)
    for k in B.keepouts(layer, 'copperpour'):
        if k.intersects(nom): nom = nom.difference(k)
    return nom


def _analyze(ctx, z, layer, emulate, region, min_area, edge_clear=EDGE_CLEAR):
    """-> dict(nominal, clear, starved(geom list), dead(geom list), fence_items(list of (infl, item)), clr)"""
    B = ctx.B
    clr = max(z['clearance'] or 0.0, 0.15); mt = z['min_thickness'] or 0.25
    nom = _zone_nominal(ctx, z, layer, edge_clear, region)
    if nom.is_empty: return None
    net = z['net']
    obst, netitems = [], []
    for it in ctx.query(layer, nom.buffer(clr + 0.5)):
        g, n, kind, uid = it
        if n == net: netitems.append(it)
        else: obst.append((g.buffer(clr, 8), it))
    # other same-net zones on this layer connect (and fill) the same copper
    same = [ctx.outl(o) for o in B.zones if o is not z and not o['keepout'] and o['net'] == net and layer in o['layers'] and o['outline']]
    clear = nom.difference(unary_union([g for g, _ in obst])) if obst else nom
    # thermal-relief pads of own net: gaps/spokes are not "starvation"
    if (z['connect'] or 'thermal') not in ('yes', 'full'):
        pads = [Polygon(p['poly']).buffer(0.8) for p in B.pads if p['net'] == net and layer in p['layers'] and not p['poly'] is None]
        pads = [p for p in pads if p.intersects(nom)]
    else:
        pads = []
    res = {'nominal': nom, 'clear': clear, 'fence': obst, 'clr': clr, 'mt': mt, 'starved': [], 'dead': [], 'netitems': netitems}
    def connected(c):
        if region is not None and c.intersects(box(*region).boundary.buffer(1e-3)): return True
        if any(s.intersects(c) for s in same): return True
        cb = c.buffer(0.01)
        return any(g.intersects(cb) for g, n, k, u in netitems)
    if emulate:
        opened = clear.buffer(-mt / 2, 8).buffer(mt / 2, 8)
        live = []
        for c in _parts(opened):
            (live if connected(c) else res['dead']).append(c)
        fill = unary_union(live) if live else Polygon()
        res['dead'] = [c for c in res['dead'] if c.area >= min_area]
        res['fill'] = fill
    else:
        fill = ctx.fill(z, layer)
        if region is not None: fill = fill.intersection(box(*region))
        res['fill'] = fill
        for c in _parts(fill):
            if c.area >= min_area * 0.2 and not connected(c) and not any(c.intersects(p) for p in pads):
                res['dead'].append(c)
        res['dead'] = [c for c in res['dead'] if c.area >= min_area * 0.2]
    resid = clear.difference(res['fill'].buffer(0.02)) if not res['fill'].is_empty else clear
    if emulate and res['dead']: resid = resid.difference(unary_union(res['dead']).buffer(0.05))
    for p in pads: resid = resid.difference(p) if resid.intersects(p) else resid
    resid = resid.buffer(-mt, 8).buffer(mt, 8)           # keep only parts where a disc of radius mt fits (width >= 2*mt)
    res['starved'] = [c for c in _parts(resid) if c.area >= min_area]
    return res


def _attribute(ctx, z, layer, geom, res, emulate):
    """fence list: other-net items whose clearance-inflated shape touches the area, with share of the area's boundary."""
    gb = geom.buffer(0.05); bd = gb.boundary; total = max(bd.length, 1e-9); fence = []
    for g, it in res['fence']:
        if g.intersects(gb):
            share = g.boundary.intersection(gb).length / total
            fence.append({'uuid': it[3], 'net': it[1], 'layer': layer, 'kind': it[2], 'share': round(share, 3)})
    for o in ctx.B.zones:                              # higher-priority other-net zones
        if o is z or o['keepout'] or layer not in o['layers'] or o['net'] == z['net'] or o['priority'] <= z['priority'] or not o['outline']: continue
        op = ctx.outl(o)
        if op.intersects(gb):
            fence.append({'uuid': o['uuid'], 'net': o['net'], 'layer': layer, 'kind': 'zone', 'share': round(op.boundary.intersection(gb).length / total, 3)})
    fence.sort(key=lambda f: -f['share'])
    return fence


def _other_layer_has_net(ctx, net, layer, pt):
    d = Point(pt).buffer(VIA_D / 2)
    for o in ctx.B.zones:
        if o['keepout'] or o['net'] != net or not o['outline']: continue
        for l in o['layers']:
            if l == layer: continue
            if o['fills'].get(l):
                if ctx.fill(o, l).contains(d): return l
            elif ctx.outl(o).contains(d): return l
    return None


def _via_ok(ctx, net, pt):
    d = Point(pt).buffer(VIA_D / 2 + VIA_CLR)
    for l in ctx.B.cu:
        for g, n, k, u in ctx.query(l, d):
            if n != net and g.intersects(d): return False
    return True


def _stitch_point(ctx, z, layer, geom):
    net = z['net']
    core = geom.buffer(-(VIA_D / 2), 4)
    if core.is_empty: return None, None
    cands = []
    for c in _parts(core):
        try: cands.append(polylabel(c, 0.05))
        except Exception: pass
    for c in _parts(core)[:3]:
        minx, miny, maxx, maxy = c.bounds; x = minx
        while x <= maxx and len(cands) < 40:
            y = miny
            while y <= maxy:
                p = Point(round(x * 20) / 20, round(y * 20) / 20)
                if c.contains(p): cands.append(p)
                y += 0.5
            x += 0.5
    for p in cands[:40]:
        pt = (round(p.x, 2), round(p.y, 2))
        if not geom.buffer(1e-6).contains(Point(pt).buffer(VIA_D / 2 - 0.01)): continue
        ol = _other_layer_has_net(ctx, net, layer, pt)
        if ol and _via_ok(ctx, net, pt): return pt, ol
    return None, None


def _record(ctx, z, layer, geom, kind, res, emulate):
    fence = _attribute(ctx, z, layer, geom, res, emulate)
    pt, ol = _stitch_point(ctx, z, layer, geom)
    hints = []
    if pt: hints.append('add stitching via at (%.2f, %.2f) %.1f/%.1f net %s -> reaches %s' % (pt[0], pt[1], VIA_D, VIA_DRILL, z['net'], ol))
    fn = {}
    for f in fence:
        if f['kind'] != 'pad': fn.setdefault(f['net'], []).append(f)
    if fn:
        order = sorted(fn.items(), key=lambda kv: -sum(f['share'] for f in kv[1]))
        hints.append('reroute fence net ' + '; '.join('%s (%s)' % (n, ','.join(f['uuid'][:8] for f in fs[:4])) for n, fs in order[:3]))
    if geom.area < 4.0 and not pt: hints.append('shrink/remove zone outline here (tiny, no stitch possible)')
    c = geom.representative_point() if not geom.is_valid else geom.centroid
    return {'zone_uuid': z['uuid'], 'net': z['net'], 'layer': layer, 'kind': kind, 'area': round(geom.area, 2),
            'centroid': [round(c.x, 2), round(c.y, 2)], 'bbox': [round(v, 2) for v in geom.bounds],
            'fence': fence, 'hints': hints, 'stitch': list(pt) if pt else None}


def _targets(B, nets, layers):
    for z in B.zones:
        if z['keepout'] or not z['net'] or len(z['outline']) < 3: continue
        if nets and z['net'] not in nets: continue
        for l in z['layers']:
            if layers and l not in layers: continue
            yield z, l


def find_islands(B, nets=None, layers=None, emulate=False, region=None, min_area=1.0, extra=None, remove=(), setnet=None, ctx=None, edge_clear=EDGE_CLEAR, _raw=False):
    ctx = ctx or _Ctx(B, extra, remove, setnet)
    nets = set([nets] if isinstance(nets, str) else nets) if nets else None
    layers = set([layers] if isinstance(layers, str) else layers) if layers else None
    out = []
    for z, l in _targets(B, nets, layers):
        if region is not None and not Polygon(z['outline']).buffer(0).intersects(box(*region)): continue
        r = _analyze(ctx, z, l, emulate, region, min_area, edge_clear)
        if r is None: continue
        if _raw: out.append((z, l, r)); continue
        for g in r['starved']: out.append(_record(ctx, z, l, g, 'starved', r, emulate))
        for g in r['dead']: out.append(_record(ctx, z, l, g, 'dead', r, emulate))
    if not _raw: out.sort(key=lambda d: -d['area'])
    return out


def _spec_extra(B, spec):
    from shapely.geometry import LineString
    extra, nets = {}, set()
    for i, p in enumerate(spec.get('paths', [])):
        pts = [tuple(q) for q in p['pts']]
        g = LineString(pts).buffer(p['w'] / 2, 8) if len(pts) > 1 else Point(pts[0]).buffer(p['w'] / 2)
        extra.setdefault(p['layer'], []).append((g, p['net'], 'track', 'spec:path%d' % i)); nets.add(p['net'])
    for i, v in enumerate(spec.get('vias', [])):
        ls = v.get('layers') or B.cu
        if v.get('layers') and len(v['layers']) == 2 and all(l in B.cu for l in v['layers']):
            a, b = sorted(B.cu.index(l) for l in v['layers']); ls = B.cu[a:b + 1]
        g = Point(v['at']).buffer(v.get('d', 0.6) / 2, 12)
        for l in ls: extra.setdefault(l, []).append((g, v['net'], 'via', 'spec:via%d' % i))
        nets.add(v['net'])
    return extra, nets


def islands_for_spec(B, spec, region=None, margin=6.0, min_area=1.0, **kw):
    """NEW starved/dead areas (emulated) that applying `spec` would create, relative to the board as it is now."""
    extra, nets = _spec_extra(B, spec)
    xs, ys, ls = [], [], set(extra)
    for l, its in extra.items():
        for g, *_ in its: b = g.bounds; xs += [b[0], b[2]]; ys += [b[1], b[3]]
    rm = {z['uuid'] for z in B.zones}
    remove = set(spec.get('delete_uuids', [])); setnet = {s['uuid']: s['net'] for s in spec.get('setnet', [])}
    for u in remove | set(setnet):
        for t in B.tracks:
            if t['uuid'] == u: ls.add(t['layer']); xs += [t['a'][0], t['b'][0]]; ys += [t['a'][1], t['b'][1]]
        for v in B.vias:
            if v['uuid'] == u: ls |= set(v['layers']); xs.append(v['at'][0]); ys.append(v['at'][1])
    if not xs: return []
    if region is None: region = (min(xs) - margin, min(ys) - margin, max(xs) + margin, max(ys) + margin)
    c0 = _Ctx(B); c1 = _Ctx(B, extra, remove, setnet)
    A = find_islands(B, layers=ls, emulate=True, region=region, min_area=min_area, ctx=c0, _raw=True, **kw)
    N = find_islands(B, layers=ls, emulate=True, region=region, min_area=min_area, ctx=c1, _raw=True, **kw)
    before = {(z['uuid'], l): r for z, l, r in A}
    new = []
    for z, l, r in N:
        b = before.get((z['uuid'], l))
        for kind in ('starved', 'dead'):
            old = unary_union(b[kind]).buffer(0.1) if b and b[kind] else None
            for g in r[kind]:
                gg = g.difference(old) if old is not None else g
                gg = gg.buffer(-0.02).buffer(0.02) if not gg.is_empty else gg
                for p in _parts(gg):
                    if p.area >= min_area: new.append(_record(c1, z, l, p, kind, r, True))
    new.sort(key=lambda d: -d['area'])
    return new


def cli(argv):
    ap = argparse.ArgumentParser(prog='islands')
    ap.add_argument('board'); ap.add_argument('--layer', action='append'); ap.add_argument('--net', action='append')
    ap.add_argument('--emulate', action='store_true'); ap.add_argument('--spec'); ap.add_argument('--region')
    ap.add_argument('--min-area', type=float, default=1.0); ap.add_argument('--json'); ap.add_argument('--top', type=int, default=25)
    ap.add_argument('--baseline', help='other board (e.g. the pre-edit backup) or an islands --json file: report only NEW / FIXED areas')
    a = ap.parse_args(argv)
    B = _board.load(a.board); t0 = time.time()
    region = tuple(float(v) for v in a.region.split(',')) if a.region else None
    if a.spec: res = islands_for_spec(B, json.load(open(a.spec)), region=region, min_area=a.min_area, nets=a.net)
    else: res = find_islands(B, a.net, a.layer, a.emulate, region, a.min_area)
    res = sorted(res, key=lambda d: -d['area'])
    if a.baseline:
        if a.baseline.endswith('.json'): base = json.load(open(a.baseline))
        else: base = find_islands(_board.load(a.baseline), a.net, a.layer, a.emulate, region, a.min_area)
        def key(d):  # same zone net/layer/kind and overlapping bbox = same area
            return (d['net'], d['layer'], d['kind'])
        def same(d, e):
            b1, b2 = d['bbox'], e['bbox']
            return key(d) == key(e) and not (b1[2] < b2[0] or b2[2] < b1[0] or b1[3] < b2[1] or b2[3] < b1[1]) and abs(d['area'] - e['area']) < 0.5 * max(d['area'], e['area']) + 0.5
        new = [d for d in res if not any(same(d, e) for e in base)]
        fixed = [e for e in base if not any(same(d, e) for d in res)]
        print('baseline %d areas, now %d: NEW %d (%.1f mm2), FIXED %d (%.1f mm2)' % (len(base), len(res), len(new), sum(d['area'] for d in new), len(fixed), sum(d['area'] for d in fixed)))
        for e in fixed[:a.top]: print('FIXED    %-22s %-7s %7.2f mm2 @%s' % (e['net'], e['layer'], e['area'], e['centroid']))
        print('NEW areas:'); res = new
    for d in res[:a.top]:
        print('%-8s %-22s %-7s %7.2f mm2 @%s fence=%s' % (d['kind'], d['net'], d['layer'], d['area'], d['centroid'],
              ','.join('%s:%s' % (f['net'], f['kind']) for f in d['fence'][:4])))
        for h in d['hints']: print('     -', h)
    print('%d area(s) (%d starved, %d dead) in %.1fs' % (len(res), sum(d['kind'] == 'starved' for d in res), sum(d['kind'] == 'dead' for d in res), time.time() - t0))
    if a.json: json.dump(res, open(a.json, 'w'), indent=1)
    return 1 if res else 0


if __name__ == '__main__':
    sys.exit(cli(sys.argv[1:]))
