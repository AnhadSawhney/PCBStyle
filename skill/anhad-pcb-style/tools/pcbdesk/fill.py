"""Zone fill. preview(): instant in-process estimate for a window (used after every edit); KiCad's own filler (kicad.py) gives the
exact result on fill()/save(). The estimate follows KiCad's order: smoothed outline, minus clearances, minus higher zones, min width, islands."""
import shapely
from shapely.geometry import Polygon, box
from shapely.ops import unary_union


def polys(g):
    if g.is_empty: return []
    if g.geom_type == 'Polygon': return [g]
    return [p for p in getattr(g, 'geoms', []) if p.geom_type == 'Polygon']


def fracture(p):
    """polygon with holes -> single ring with bridges (KiCad's stored form)"""
    ring = list(p.exterior.coords)[:-1]
    for h in sorted(p.interiors, key=lambda h: min(c[0] for c in h.coords)):
        hc = list(h.coords)[:-1]; k = min(range(len(hc)), key=lambda i: hc[i][0]); x, y = hc[k]; best = None
        n = len(ring)
        for i in range(n):                                                     # bridge to the left, like KiCad
            (x1, y1), (x2, y2) = ring[i], ring[(i + 1) % n]
            if min(y1, y2) <= y <= max(y1, y2) and y1 != y2:
                xx = x1 + (y - y1) * (x2 - x1) / (y2 - y1)
                if xx <= x + 1e-9 and (best is None or xx > best[0]): best = (xx, i)
        if best is None: continue
        q = (best[0], y); ring = ring[:best[1] + 1] + [q] + hc[k:] + hc[:k + 1] + [q] + ring[best[1] + 1:]
    return ring


def outline(z):
    """zone outline with KiCad's corner fillet (convex corners; concave ones only with the project option)"""
    c = z._cache
    if c is None:
        g = Polygon(z.d['outline'], z.d.get('holes') or None).buffer(0)
        if z.d.get('smooth') == 'fillet' and z.d['radius'] > 0:
            r = z.d['radius']; o = g.buffer(-r, join_style='mitre').buffer(r, 16); g = o if not o.is_empty else g
        z._cache = c = g
    return c


_FG = {}
def fillgeom(z, L):
    """stored fill as one geometry (cached per fill list)"""
    ps = z.d['fills'].get(L)
    if not ps: return Polygon()
    c = _FG.get(id(ps))
    if c is None or c[0] is not ps:
        out = []
        for p in ps:
            if isinstance(p, Polygon): out.append(p)
            elif len(p) > 2: q = Polygon(p); out += [q] if q.is_valid else polys(q.buffer(0))
        g = shapely.multipolygons(out) if out else Polygon()
        if not g.is_valid: g = unary_union(out)
        if len(_FG) > 3000: _FG.clear()
        c = _FG[id(ps)] = (ps, g)
    return c[1]


def zclr(R, z, it, L):
    """a custom rule replaces the zone's own clearance (measured on both LEDJacket boards); otherwise the larger one counts"""
    c, rule = R.get('clearance', z, it, L)
    return max(c, z.d['clr'] or 0, (it.d.get('clr') or 0) if it.k == 'Z' else 0) if rule.startswith('class ') or rule == 'board' else c


def compute(B, R, z, L, win, fills):
    """fill of zone z on L inside window win (shapely box); fills = {(zone id, L): geometry} already updated"""
    m = R.maxclr + 1.0; W = win.buffer(m, join_style='mitre'); g = outline(z).intersection(W)
    if g.is_empty: return g
    its, cores, rad, tree = B.idx(L); cut = []
    for j in tree.query(W):
        i = its[j]
        if i.net == z.net and i.net:
            if i.k == 'P' and i.d.get('zc') == 0: cut.append(cores[j].buffer(rad[j] + (z.d['clr'] or 0), 8))
            continue
        cut.append(cores[j].buffer(rad[j] + zclr(R, z, i, L), 8))
    H, hg, hr, ht = B.holes()
    for j in ht.query(W):
        i = H[j]
        if i.net == z.net and i.net or (i.k == 'V'): continue
        cut.append(hg[j].buffer(hr[j] + max(R.get('hole_clearance', i, z, L)[0], 0), 8))
    for k in B.items.values():
        if k.k == 'K' and L in k.layers and k.d['rules'].get('copperpour') == 'not_allowed' and k.core.intersects(W): cut.append(k.core)
        elif k.k == 'Z' and k is not z and L in k.layers and (k.d['prio'], k.uuid) > (z.d['prio'], z.uuid) and outline(k).intersects(W):
            if k.net == z.net: cut.append(outline(k).buffer(-0.002) if (k.id, L) not in fills else fills[(k.id, L)].buffer(-0.002))
            else:
                f = fills.get((k.id, L)); f = shapely.clip_by_rect(fillgeom(k, L), *W.bounds) if f is None else f
                cut.append(f.intersection(W).buffer(zclr(R, z, k, L), 8))
    g = g.intersection(B.outline.buffer(-R.min['edge_clearance']))
    if cut: g = g.difference(unary_union(cut))
    h = z.d['minw'] / 2 - 0.001
    return g.buffer(-h, 8).buffer(h, 8).buffer(0)


def affected(B, layers_boxes, zones=()):
    """zones whose fill can change: outline meets a changed box on its layer, plus lower zones under a changed zone"""
    S = {}
    for z in B.of('Z'):
        for L in z.layers:
            for b in layers_boxes.get(L, []):
                if outline(z).intersects(b): S.setdefault(z.id, set()).add(L); break
    return S


def preview(B, R, boxes, margin=0.7, cut=None):
    """re-estimate every fill inside the changed boxes {layer: [shapely box]}; returns ids of zones changed"""
    done = set(); fills = {}
    for L, bs in boxes.items():
        if L not in B.cu or not bs: continue
        win = unary_union([b.buffer(margin, join_style='mitre') for b in bs]); win = box(*win.bounds) if win.area > 0.5 * box(*win.bounds).area else win
        zs = [z for z in B.of('Z') if L in z.layers and not z.d['teardrop'] and outline(z).intersects(win)]
        zs.sort(key=lambda z: (-z.d['prio'], z.uuid))
        for z in zs:
            old = fillgeom(z, L); new = compute(B, R, z, L, win, fills).intersection(win)
            ov = win.buffer(-0.002); g = unary_union([old.difference(ov), new]); ps = [p for p in polys(g) if p.area > 0.02]
            if z.d['island'] in (0, None) and ps:                              # drop pieces that touch no pad or via of the net
                its, cores, rad, tree = B.idx(L); keep = []; oldp = polys(old)
                for p in ps:
                    if any(its[j].net == z.net and its[j].k in 'PVT' and shapely.distance(cores[j], p) <= rad[j] for j in tree.query(p)): keep.append(p)
                    elif cut is not None and p.intersects(win) and p.area > .5 and any(o.intersects(p) and any(its[j].net == z.net and its[j].k in 'PVT' and shapely.distance(cores[j], o) <= rad[j] for j in tree.query(o)) for o in oldp): q = p.representative_point(); cut.append((z.id, L, p.area, (q.x, q.y)))
                ps = keep
            fills[(z.id, L)] = unary_union(ps) if ps else Polygon()
            f = dict(B.items[z.id].d['fills']); f[L] = ps
            B.set_(z.id, B.items[z.id].but(fills=f, approx=True)); done.add(z.id)
    return done
