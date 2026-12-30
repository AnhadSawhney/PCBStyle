"""Exact clearance checks against rules.Rules. audit() checks the whole board, touched() only given items.
Violation = dict(t type, a, b item ids, L layer, need, got, at, rule); key() identifies the same violation across runs."""
import numpy as np, shapely
from shapely.geometry import Point, Polygon
from .fill import fillgeom
EPS = 5e-4                                                                    # KiCad's own DRC epsilon


def key(v): return (v['t'], v['L'] if v['t'] == 'clearance' else '', *sorted((v['a'], v['b'] or '')))


def _mid(g1, g2):
    l = shapely.shortest_line(g1, g2); p = l.interpolate(0.5, normalized=True); return (round(p.x, 3), round(p.y, 3))


def check(B, R, ids=None, limit=None):
    """all violations that involve the items `ids` (None = whole board)"""
    out = []; full = ids is None
    mine = [B.items[i] for i in (B.items if full else ids) if i in B.items and B.items[i].k in 'TVPG' and (B.items[i].k != 'G' or B.items[i].d.get('cu'))]
    ms = {i.id for i in mine}
    for L in B.cu:
        its, cores, rad, tree = B.idx(L); sel = [j for j, i in enumerate(its) if i.id in ms]
        if not sel: continue
        sel = np.array(sel); b = shapely.bounds(cores[sel]).reshape(-1, 4); m = R.maxclr + rad[sel]
        q = shapely.box(b[:, 0] - m, b[:, 1] - m, b[:, 2] + m, b[:, 3] + m)
        i1, i2 = tree.query(q); i1 = sel[i1]
        inm = np.zeros(len(its), bool); inm[sel] = True
        keep = (i1 != i2) & ~(inm[i2] & (i2 < i1)); i1, i2 = i1[keep], i2[keep]
        d = shapely.distance(cores[i1], cores[i2]) - rad[i1] - rad[i2]; keep = d < R.maxclr - EPS
        for a, c, g in zip(i1[keep], i2[keep], d[keep]):
            A, C = its[a], its[c]
            if A.net == C.net and (A.net or (A.k == 'P' and C.k == 'P' and A.ref == C.ref)): continue
            if A.k == 'P' and C.k == 'P' and A.ref == C.ref and A.d['num'] == C.d['num'] and A.d['num']: continue
            if A.k == 'P' and not A.d['plated'] and A.d['hole'] and A.d['ptype'] == 'np_thru_hole' or C.k == 'P' and C.d['ptype'] == 'np_thru_hole': continue
            need, rule = R.get('clearance', A, C, L)
            if g < need - EPS: out.append(dict(t='clearance' if g > 0 else 'short', a=A.id, b=C.id, L=L, need=round(need, 4), got=round(max(g, 0), 4), at=_mid(cores[a], cores[c]), rule=rule))
        td = [z for z in B.items.values() if z.k == 'Z' and z.d.get('teardrop') and L in z.layers and z.d['fills'].get(L)]
        if td:                                                                 # KiCad's teardrops do not refill around new copper, so they count as obstacles
            tg = [fillgeom(z, L) for z in td]; a1, a2 = shapely.STRtree(tg).query(q)
            for a, c in zip(sel[a1], a2):
                A, z = its[a], td[c]
                if A.net == z.net: continue
                g = tg[c].distance(cores[a]) - rad[a]; need, rule = R.get('clearance', A, z, L) if g < R.maxclr else (0, '')
                if g < need - EPS: out.append(dict(t='clearance', a=A.id, b=z.id, L=L, need=round(need, 4), got=round(max(g, 0), 4), at=_mid(cores[a], tg[c]), rule='teardrop; ' + rule))
        # copper to foreign holes
        H, hg, hr, ht = B.holes()
        if len(H):
            m = 0.6 + rad[sel]; q = shapely.box(b[:, 0] - m, b[:, 1] - m, b[:, 2] + m, b[:, 3] + m)
            i1, i2 = ht.query(q); i1 = sel[i1]
            _holes(B, R, out, its, cores, rad, i1, i2, H, hg, hr, L)
        if not full:                                                           # holes of touched items against untouched copper
            hs = np.array([j for j, h in enumerate(H) if h.id in ms], int)
            if len(hs):
                i2, i1 = tree.query(shapely.buffer(hg[hs], hr[hs] + 0.6)); i2 = hs[i2]; k = ~inm[i1]
                _holes(B, R, out, its, cores, rad, i1[k], i2[k], H, hg, hr, L)
        # board edge
        d = shapely.distance(cores[sel], B.edge) - rad[sel]
        for j, g in zip(sel, d):
            if g < 1.0:
                need, rule = R.get('edge_clearance', its[j], None, L)
                inside = B.outline.contains(its[j].core) if its[j].core.geom_type != 'Point' else B.outline.contains(its[j].core)
                if (g < need - EPS or not inside) and not any(v['t'] == 'edge' and v['a'] == its[j].id for v in out[-40:]) and its[j].d.get('ptype') != 'np_thru_hole':
                    out.append(dict(t='edge', a=its[j].id, b=None, L=L, need=need, got=round(max(g, 0), 4) if inside else 0, at=_mid(cores[j], B.edge), rule=rule))
        # keepouts
        for k in B.items.values():
            if k.k != 'K' or L not in k.layers: continue
            for j in sel[shapely.distance(cores[sel], k.core) < rad[sel] - EPS]:
                i = its[j]; w = {'T': 'tracks', 'V': 'vias', 'P': 'pads'}.get(i.k)
                if w and k.d['rules'].get(w) == 'not_allowed' and not (k.ref and i.ref == k.ref) and not any(v['t'] == 'keepout' and v['a'] == i.id and v['b'] == k.id for v in out):
                    out.append(dict(t='keepout', a=i.id, b=k.id, L=L, need=0, got=0, at=i.at, rule=k.d['name'] or w))
    H, hg, hr, ht = B.holes(); hs = np.array([j for j, h in enumerate(H) if h.id in ms], int)
    if len(hs):
        i1, i2 = ht.query(shapely.buffer(hg[hs], hr[hs] + 0.6)); i1 = hs[i1]; inm = np.zeros(len(H), bool); inm[hs] = True
        k = (i1 != i2) & ~(inm[i2] & (i2 < i1)); i1, i2 = i1[k], i2[k]; d = shapely.distance(hg[i1], hg[i2]) - hr[i1] - hr[i2]
        for a, c, g in zip(i1, i2, d):
            if g > 0.6 or H[a].id == H[c].id or (H[a].ref and H[a].ref == H[c].ref): continue
            need, rule = R.get('hole_to_hole', H[a], H[c], None)
            if g < need - EPS: out.append(dict(t='hole_to_hole', a=H[a].id, b=H[c].id, L='', need=need, got=round(max(g, 0), 4), at=_mid(hg[a], hg[c]), rule=rule))
    for i in mine:
        if i.k == 'T':
            need, rule = R.get('track_width', i, None, i.layers[0])
            if i.d['w'] < need - EPS: out.append(dict(t='width', a=i.id, b=None, L=i.layers[0], need=need, got=i.d['w'], at=i.at, rule=rule))
        elif i.k == 'V':
            for con, got in (('via_diameter', i.d['dia']), ('annular_width', (i.d['dia'] - i.d['drill']) / 2), ('hole_size', i.d['drill'])):
                need, rule = R.get(con, i, None, None)
                if got < need - EPS: out.append(dict(t=con, a=i.id, b=None, L='', need=need, got=round(got, 4), at=i.at, rule=rule))
    return out


def _holes(B, R, out, its, cores, rad, i1, i2, H, hg, hr, L):
    d = shapely.distance(cores[i1], hg[i2]) - rad[i1] - hr[i2]; k = d < 0.6
    for a, c, g in zip(i1[k], i2[k], d[k]):
        A, C = its[a], H[c]
        if A.id == C.id or (A.net == C.net and A.net) or L not in (C.layers or B.cu) and C.k == 'V': continue
        if A.k == 'P' and A.d['ptype'] == 'np_thru_hole': continue
        need, rule = R.get('hole_clearance', C, A, L)
        if g < need - EPS and not any(v['t'] == 'hole' and v['a'] == A.id and v['b'] == C.id for v in out[-60:]):
            out.append(dict(t='hole', a=A.id, b=C.id, L=L, need=need, got=round(max(g, 0), 4), at=_mid(cores[a], hg[c]), rule=rule))


def courtyards(B, refs=None):
    """overlapping courtyards of footprints on the same side (KiCad reports them as errors)"""
    out = []
    for side in ('F', 'B'):
        F = [(r, g) for r, f in B.fps.items() for k, g in f.crt.items() if k[0] == side and not g.is_empty]
        if not F: continue
        G = [g for _, g in F]; t = shapely.STRtree(G)
        for j, (r, g) in enumerate(F):
            if refs is not None and r not in refs: continue
            for k in t.query(g, predicate='intersects'):
                q = F[k][0]
                if q == r or (refs is None or q in refs) and k < j: continue
                a = g.intersection(G[k])
                if not a.buffer(-.003).is_empty: p = a.representative_point(); out.append(dict(t='courtyard', a=r, b=q, L=side + '.CrtYd', need=0, got=-round(a.area, 3), at=(round(p.x, 3), round(p.y, 3)), rule='courtyards overlap (mm2)'))
    return out
