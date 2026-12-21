"""powerlib - DC power-integrity (IR drop / current density) solver for copper nets on a KiCad board dump.

Input is the JSON produced by ../dump.py (KiCad python, pcbnew): tracks, vias, pads (with polygons), zone filled
polygons (with holes), edges.  Everything is read-only.

Model (per net):
  * every copper layer is rasterised at `grid` mm (square cells, centre sampling): zone fills (even-odd, holes honoured),
    tracks (round caps, arcs polylined), pad polygons, via / PTH-pad discs;
  * each copper cell is a node; 4-neighbour edges have conductance  G = t/rho  (square cell -> sheet conductance);
  * vias and plated-through pads join the same (x,y) cells on consecutive copper layers through the barrel
    R = rho * L / (pi*(drill+plating)*plating)  (L = dielectric gap + half of each copper thickness, split over the cells);
  * Dirichlet (0 V) on all cells of the source pads (all layers), current injected spread over the cells of each load pad;
  * sparse Laplacian is factorised once (SuperLU) and re-used for every load case.
Limitations: see README.md.
"""
import math, re, os, time, json
import numpy as np
import scipy.sparse as sp
import scipy.sparse.linalg as spla
from scipy import ndimage
from scipy.sparse.csgraph import connected_components
import shapely
from shapely.geometry import Polygon, Point, LineString, MultiLineString
from shapely.strtree import STRtree
try:
    import cairocffi as cairo
except Exception:  # pragma: no cover
    import cairo

RHO20 = 1.72e-8      # ohm*m
ALPHA = 0.00393      # 1/K
PLATING = 0.025      # mm, via/PTH barrel plating
DEFAULT_T = 0.035    # mm


# --------------------------------------------------------------------------------------------- stackup
def read_stackup(board_path):
    """-> (copper thickness {layer: mm}, [dielectric gap mm between consecutive copper layers]) from the .kicad_pcb."""
    txt = open(board_path, encoding='utf-8', errors='replace').read()
    i = txt.find('(stackup')
    if i < 0:
        return {}, []
    depth, j = 0, i
    while j < len(txt):
        c = txt[j]
        if c == '(': depth += 1
        elif c == ')':
            depth -= 1
            if depth == 0: break
        j += 1
    blk = txt[i:j + 1]
    cu, gaps, cur = {}, [], None
    for chunk in blk.split('(layer "')[1:]:
        name = chunk.split('"', 1)[0]
        typ = re.search(r'\(type "([^"]*)"\)', chunk); typ = typ.group(1).lower() if typ else ''
        th = re.search(r'\(thickness ([0-9.]+)\)', chunk); th = float(th.group(1)) if th else None
        if typ == 'copper':
            cu[name] = th
            if cur is not None: gaps.append(cur)
            cur = 0.0
        elif cur is not None and th and typ in ('core', 'prepreg'):
            cur += th
    return cu, gaps


# --------------------------------------------------------------------------------------------- raster helpers
def _raster(W, H, g, x0, y0, draw):
    surf = cairo.ImageSurface(cairo.FORMAT_A8, W, H); ctx = cairo.Context(surf)
    ctx.set_antialias(cairo.ANTIALIAS_NONE); ctx.scale(1.0 / g, 1.0 / g); ctx.translate(-x0, -y0)
    ctx.set_source_rgba(0, 0, 0, 1); ctx.set_line_cap(cairo.LINE_CAP_ROUND); ctx.set_line_join(cairo.LINE_JOIN_ROUND)
    draw(ctx); surf.flush()
    buf = np.frombuffer(surf.get_data(), dtype=np.uint8)
    return buf.reshape(H, surf.get_stride())[:, :W] > 0


def _poly_path(ctx, pts):
    ctx.move_to(*pts[0])
    for p in pts[1:]: ctx.line_to(*p)
    ctx.close_path()


def arc_points(a, m, b, n=24):
    """polyline through 3 points a, m, b on a circle."""
    ax, ay = a; bx, by = m; cx, cy = b
    d = 2 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
    if abs(d) < 1e-12: return [a, b]
    ux = ((ax**2 + ay**2) * (by - cy) + (bx**2 + by**2) * (cy - ay) + (cx**2 + cy**2) * (ay - by)) / d
    uy = ((ax**2 + ay**2) * (cx - bx) + (bx**2 + by**2) * (ax - cx) + (cx**2 + cy**2) * (bx - ax)) / d
    r = math.hypot(ax - ux, ay - uy)
    a0 = math.atan2(ay - uy, ax - ux); a1 = math.atan2(by - uy, bx - ux); a2 = math.atan2(cy - uy, cx - ux)
    def norm(x): return (x + 2 * math.pi) % (2 * math.pi)
    ccw = norm(a1 - a0) < norm(a2 - a0)
    sweep = norm(a2 - a0) if ccw else -norm(a0 - a2)
    return [(ux + r * math.cos(a0 + sweep * k / n), uy + r * math.sin(a0 + sweep * k / n)) for k in range(n + 1)]


def cells_in_polys(polys, x0, y0, g, W, H):
    """(ii, jj) of cells whose centre lies inside any polygon; falls back to the centroid cell for tiny polygons."""
    I, J = [], []
    for poly in polys:
        if len(poly) < 3: continue
        xs = [p[0] for p in poly]; ys = [p[1] for p in poly]
        i0 = max(0, int(math.floor((min(xs) - x0) / g))); i1 = min(W - 1, int(math.floor((max(xs) - x0) / g)))
        j0 = max(0, int(math.floor((min(ys) - y0) / g))); j1 = min(H - 1, int(math.floor((max(ys) - y0) / g)))
        if i1 < i0 or j1 < j0: continue
        gi, gj = np.meshgrid(np.arange(i0, i1 + 1), np.arange(j0, j1 + 1)); gi = gi.ravel(); gj = gj.ravel()
        cx = x0 + (gi + .5) * g; cy = y0 + (gj + .5) * g
        try: ins = shapely.contains_xy(Polygon(poly).buffer(0), cx, cy)
        except Exception: ins = np.zeros(len(gi), bool)
        if ins.any():
            I.append(gi[ins]); J.append(gj[ins])
        else:
            ci = int(math.floor((sum(xs) / len(xs) - x0) / g)); cj = int(math.floor((sum(ys) / len(ys) - y0) / g))
            if 0 <= ci < W and 0 <= cj < H: I.append(np.array([ci])); J.append(np.array([cj]))
    if not I: return np.zeros(0, int), np.zeros(0, int)
    return np.concatenate(I), np.concatenate(J)


def disc_cells(cx, cy, r, x0, y0, g, W, H):
    r = max(r, g * 0.5)
    i0 = int(math.floor((cx - r - x0) / g)); i1 = int(math.floor((cx + r - x0) / g))
    j0 = int(math.floor((cy - r - y0) / g)); j1 = int(math.floor((cy + r - y0) / g))
    out = [(i, j) for j in range(j0, j1 + 1) for i in range(i0, i1 + 1)
           if 0 <= i < W and 0 <= j < H and (x0 + (i + .5) * g - cx) ** 2 + (y0 + (j + .5) * g - cy) ** 2 <= r * r]
    if not out:
        i = int(math.floor((cx - x0) / g)); j = int(math.floor((cy - y0) / g))
        if 0 <= i < W and 0 <= j < H: out = [(i, j)]
    return out


class Model: pass


# --------------------------------------------------------------------------------------------- build
def board_region(D, margin=1.0):
    xs = [e[0] for e in D['edges']] + [e[2] for e in D['edges']]; ys = [e[1] for e in D['edges']] + [e[3] for e in D['edges']]
    return (min(xs) - margin, min(ys) - margin, max(xs) + margin, max(ys) + margin)


def build(D, net, g, region, t, gaps, rho, plating=PLATING):
    """rasterise copper of `net`. t: {layer: mm}; gaps: dielectric mm between consecutive layers."""
    layers = list(D['layers']); lset = set(layers)
    x0, y0, x1, y1 = region
    W = int(math.ceil((x1 - x0) / g)); H = int(math.ceil((y1 - y0) / g))
    pads = [p for p in D['pads'] if p['net'] == net]
    tracks = [tr for tr in D['tracks'] if tr['net'] == net]
    vias = [v for v in D['vias'] if v['net'] == net]
    zones = [z for z in D['zones'] if z['net'] == net]
    masks, part = {}, {}                # part: per-layer {'zone','track','pad'} masks for neck classification
    for l in layers:
        def mk(kind, l=l):
            def draw(ctx):
                if kind == 'zone':
                    ctx.set_fill_rule(cairo.FILL_RULE_EVEN_ODD)
                    for z in zones:
                        for f in z['fills'].get(l, []):
                            ctx.new_path(); _poly_path(ctx, f['o'])
                            for h in f['h']: _poly_path(ctx, h)
                            ctx.fill()
                elif kind == 'track':
                    for tr in tracks:
                        if tr['layer'] != l: continue
                        ctx.new_path(); ctx.set_line_width(tr['w'])
                        if 'mx' in tr:
                            pts = arc_points((tr['x1'], tr['y1']), (tr['mx'], tr['my']), (tr['x2'], tr['y2']))
                            ctx.move_to(*pts[0])
                            for p in pts[1:]: ctx.line_to(*p)
                        else:
                            ctx.move_to(tr['x1'], tr['y1']); ctx.line_to(tr['x2'], tr['y2'])
                        ctx.stroke()
                elif kind == 'pad':
                    for p in pads:
                        for poly in p['poly'].get(l, []):
                            if len(poly) >= 3:
                                ctx.new_path(); _poly_path(ctx, poly); ctx.fill()
                    for v in vias:
                        ctx.new_path(); ctx.arc(v['x'], v['y'], v['d'] / 2, 0, 2 * math.pi); ctx.fill()
            return draw
        part[l] = {k: _raster(W, H, g, x0, y0, mk(k)) for k in ('zone', 'track', 'pad')}
        masks[l] = part[l]['zone'] | part[l]['track'] | part[l]['pad']
    # pad cell sets
    pad_cells = {}
    for k, p in enumerate(pads):
        d = {}
        for l in layers:
            polys = p['poly'].get(l)
            if polys:
                ii, jj = cells_in_polys(polys, x0, y0, g, W, H)
                if len(ii):
                    masks[l][jj, ii] = True; part[l]['pad'][jj, ii] = True; d[l] = (ii, jj)
        pad_cells[k] = d
    li = {l: k for k, l in enumerate(layers)}
    via_defs = []
    for v in vias:
        cells = [c for c in disc_cells(v['x'], v['y'], v['drill'] / 2, x0, y0, g, W, H)]
        if not cells: continue
        a, b = sorted((li.get(v['top'], 0), li.get(v['bot'], len(layers) - 1)))
        vl = layers[a:b + 1]
        for l in vl:
            for (i, j) in cells: masks[l][j, i] = True; part[l]['pad'][j, i] = True
        via_defs.append(dict(cells=cells, layers=vl, drill=v['drill'], kind='via', at=(v['x'], v['y']), ref='via', net=net))
    for k, p in enumerate(pads):
        dr = p.get('drill'); dr = max(dr) if isinstance(dr, (list, tuple)) and dr else (dr or 0)
        vl = [l for l in layers if l in p['layers']]
        if p.get('pth') and not p.get('npth') and dr > 0 and len(vl) > 1:
            cells = disc_cells(p['x'], p['y'], dr / 2, x0, y0, g, W, H)
            for l in vl:
                for (i, j) in cells: masks[l][j, i] = True; part[l]['pad'][j, i] = True
            via_defs.append(dict(cells=cells, layers=vl, drill=dr, kind='pth', at=(p['x'], p['y']), ref='%s.%s' % (p['ref'], p['num']), net=net))
    M = Model(); M.layers = layers; M.masks = masks; M.part = part; M.W, M.H, M.g, M.x0, M.y0 = W, H, g, x0, y0
    M.t = t; M.gaps = gaps; M.pads = pads; M.pad_cells = pad_cells; M.via_defs = via_defs; M.rho = rho; M.net = net
    M.plating = plating
    return M


def assemble(M):
    layers = M.layers; M.idx = {}; off = 0
    for l in layers:
        m = M.masks[l]; a = -np.ones(m.shape, np.int64); n = int(m.sum()); a[m] = np.arange(off, off + n); M.idx[l] = a; off += n
    M.N = off
    ea, eb, eg = [], [], []; M.layer_edges = {}
    for l in layers:
        m = M.masks[l]; a = M.idx[l]; Gs = M.t[l] * 1e-3 / M.rho
        hb = m[:, :-1] & m[:, 1:]; vb = m[:-1, :] & m[1:, :]
        ha, hbb = a[:, :-1][hb], a[:, 1:][hb]; va, vbb = a[:-1, :][vb], a[1:, :][vb]
        ea += [ha, va]; eb += [hbb, vbb]; eg += [np.full(len(ha), Gs), np.full(len(va), Gs)]
        M.layer_edges[l] = (hb, vb, Gs)
    li = {l: k for k, l in enumerate(layers)}
    va_, vb_, vg_, vid_ = [], [], [], []
    M.via_seg = []     # (vid, segment index, layer a, layer b)
    for vid, v in enumerate(M.via_defs):
        ii = np.array([c[0] for c in v['cells']]); jj = np.array([c[1] for c in v['cells']])
        vl = v['layers']
        for s in range(len(vl) - 1):
            la, lb = vl[s], vl[s + 1]
            na, nb = M.idx[la][jj, ii], M.idx[lb][jj, ii]
            dist = sum(M.gaps[k] for k in range(li[la], li[lb])) + 0.5 * (M.t[la] + M.t[lb])
            area = math.pi * (v['drill'] + M.plating) * M.plating                 # mm^2
            R = M.rho * dist * 1e-3 / (area * 1e-6)                                # ohm
            va_.append(na); vb_.append(nb); vg_.append(np.full(len(na), 1.0 / R / len(na)))
            vid_.append(np.full(len(na), len(M.via_seg))); M.via_seg.append((vid, s, la, lb))
    cat = lambda L, dt=None: np.concatenate(L) if L else np.zeros(0, dt or np.int64)
    M.via_edges = (cat(va_), cat(vb_), cat(vg_, float), cat(vid_))
    M.ea = np.concatenate(ea + [M.via_edges[0]]); M.eb = np.concatenate(eb + [M.via_edges[1]])
    M.eg = np.concatenate(eg + [M.via_edges[2]])
    A = sp.coo_matrix((M.eg, (M.ea, M.eb)), shape=(M.N, M.N)); A = (A + A.T).tocsr()
    M.Aadj = A
    M.ncomp, M.comp = connected_components(A > 0, directed=False)


def pad_nodes(M, k, layer=None):
    out = []
    for l, (ii, jj) in M.pad_cells[k].items():
        if layer is not None and l != layer: continue
        n = M.idx[l][jj, ii]; out += list(n[n >= 0])
    return out


class Factor:
    """Dirichlet-eliminated Laplacian factorisation shared between load cases."""
    def __init__(self, M, src_nodes):
        N = M.N; A = M.Aadj; deg = np.asarray(A.sum(axis=1)).ravel()
        good = np.unique(M.comp[src_nodes]); self.incomp = np.isin(M.comp, good)
        isrc = np.zeros(N, bool); isrc[src_nodes] = True
        self.u = np.where(self.incomp & ~isrc)[0]; self.s = np.where(isrc)[0]
        L = (sp.diags(deg) - A).tocsr(); self.Luu = L[self.u][:, self.u].tocsc()
        self.scale = self.Luu.diagonal().mean()
        t0 = time.time()
        self.lu = spla.splu((self.Luu / self.scale).tocsc(), permc_spec='COLAMD')
        self.factor_s = time.time() - t0; self.N = N

    def solve(self, inj):
        V = np.zeros(self.N); b = inj[self.u] / self.scale
        x = self.lu.solve(b)
        V[self.u] = x
        res = np.linalg.norm(self.Luu @ x - inj[self.u]) / max(np.linalg.norm(inj[self.u]), 1e-30)
        return V, res


# --------------------------------------------------------------------------------------------- field analysis
def edge_currents(M, V):
    """per-layer (Ih, Iv) in A.  Ih[j,i] = current from cell (i,j) to (i+1,j); Iv[j,i] from (i,j) to (i,j+1)."""
    out = {}
    for l in M.layers:
        hb, vb, Gs = M.layer_edges[l]; a = M.idx[l]
        Vl = np.where(a >= 0, V[np.maximum(a, 0)], 0.0)
        Ih = np.zeros(a.shape); Iv = np.zeros(a.shape)
        Ih[:, :-1] = np.where(hb, Gs * (Vl[:, :-1] - Vl[:, 1:]), 0.0)
        Iv[:-1, :] = np.where(vb, Gs * (Vl[:-1, :] - Vl[1:, :]), 0.0)
        out[l] = (Ih, Iv)
    return out


def current_density(M, ec, incomp, smooth_mm):
    """|J| (A per mm of width) per layer, smoothed over smooth_mm, plus jx, jy."""
    res = {}
    for l in M.layers:
        Ih, Iv = ec[l]; m = M.masks[l]; a = M.idx[l]
        inc = np.where(a >= 0, incomp[np.maximum(a, 0)], False)
        jx = Ih.copy(); jx[:, 1:] += Ih[:, :-1]; jx *= 0.5 / M.g
        jy = Iv.copy(); jy[1:, :] += Iv[:-1, :]; jy *= 0.5 / M.g
        mm = (m & inc).astype(float)
        if smooth_mm > M.g * 1.5:
            k = max(1, int(round(smooth_mm / M.g)))
            den = ndimage.uniform_filter(mm, k, mode='constant') + 1e-12
            jxs = ndimage.uniform_filter(jx * mm, k, mode='constant') / den
            jys = ndimage.uniform_filter(jy * mm, k, mode='constant') / den
        else:
            jxs, jys = jx, jy
        res[l] = dict(J=np.hypot(jxs, jys) * mm, jx=jxs * mm, jy=jys * mm, mask=mm > 0)
    return res


def via_currents(M, V):
    """-> list of dict per via/PTH: max |I| over barrel segments (A), plus the layer pair of the peak segment."""
    ve = M.via_edges; out = {}
    if not len(ve[0]): return []
    I = ve[2] * (V[ve[0]] - V[ve[1]])
    seg = np.bincount(ve[3], weights=I, minlength=len(M.via_seg))
    for sidx, (vid, s, la, lb) in enumerate(M.via_seg):
        cur = abs(seg[sidx])
        o = out.setdefault(vid, dict(I=0.0, pair=None, total=0.0))
        o['total'] += cur
        if cur > o['I']: o['I'] = cur; o['pair'] = '%s-%s' % (la, lb)
    res = []
    for vid, o in out.items():
        v = M.via_defs[vid]
        res.append(dict(kind=v['kind'], ref=v['ref'], x=v['at'][0], y=v['at'][1], drill=v['drill'], I_A=o['I'], peak_segment=o['pair'], layers=len(v['layers'])))
    return res


def cut_crossing(M, ec, p1, p2):
    """signed (along normal) and absolute current crossing the segment p1-p2, per layer.  Normal = rotate(p2-p1, +90 deg in y-down coords)."""
    p1 = np.array(p1, float); p2 = np.array(p2, float); d = p2 - p1; Ld = np.hypot(*d)
    nrm = np.array([-d[1], d[0]]) / Ld
    res = {}
    gx = M.x0 + (np.arange(M.W) + .5) * M.g; gy = M.y0 + (np.arange(M.H) + .5) * M.g
    X, Y = np.meshgrid(gx, gy)
    side = (d[0] * (Y - p1[1]) - d[1] * (X - p1[0]))           # cross(d, c-p1)
    along = ((X - p1[0]) * d[0] + (Y - p1[1]) * d[1]) / Ld ** 2
    for l in M.layers:
        Ih, Iv = ec[l]; sgn = 0.0; ab = 0.0
        # horizontal edges: from (i,j) to (i+1,j)
        s0 = side[:, :-1]; s1 = side[:, 1:]; cr = (s0 * s1 < 0) | ((s0 == 0) & (s1 != 0))
        tt = np.where(cr, s0 / np.where(s0 - s1 == 0, 1, s0 - s1), 0)
        pa = along[:, :-1] + tt * (along[:, 1:] - along[:, :-1]); ok = cr & (pa >= 0) & (pa <= 1)
        # current flows i->i+1 (direction +x); contribution to the normal direction = I * sign(dot(+x, nrm)) -> I*nrm[0]/|nrm[0]| when crossing
        # crossing direction is determined by the side change: moving from s0 to s1 (s0>0 -> s1<0 means towards decreasing side)
        # normal of side function: grad(side) = (-d[1], d[0]) = nrm*Ld, so moving to larger side = +nrm direction.
        dirc = np.sign(s1 - s0)
        sgn += float((Ih[:, :-1] * dirc)[ok].sum()); ab += float(np.abs(Ih[:, :-1])[ok].sum())
        s0 = side[:-1, :]; s1 = side[1:, :]; cr = (s0 * s1 < 0) | ((s0 == 0) & (s1 != 0))
        tt = np.where(cr, s0 / np.where(s0 - s1 == 0, 1, s0 - s1), 0)
        pa = along[:-1, :] + tt * (along[1:, :] - along[:-1, :]); ok = cr & (pa >= 0) & (pa <= 1)
        dirc = np.sign(s1 - s0)
        sgn += float((Iv[:-1, :] * dirc)[ok].sum()); ab += float(np.abs(Iv[:-1, :])[ok].sum())
        res[l] = (sgn, ab)
    return res


# --------------------------------------------------------------------------------------------- IPC limits
def ipc2221_limit_a(w_mm, t_mm, external, dT=10.0):
    """allowable current (A) for a track of width w, copper thickness t (IPC-2221 chart equation, dT rise)."""
    k = 0.048 if external else 0.024
    wc = min(w_mm, 5.0)                     # above 5 mm the per-mm limit is frozen (chart is not meaningful for planes)
    area_mil2 = (wc / 0.0254) * (t_mm / 0.0254)
    return k * dT ** 0.44 * area_mil2 ** 0.725 * max(w_mm / 5.0, 1.0)


def ref_limit_per_mm(t_mm, external, ref_w=2.0, dT=10.0):
    return ipc2221_limit_a(ref_w, t_mm, external, dT) / ref_w


# --------------------------------------------------------------------------------------------- neck features
class Neighbours:
    """per-layer STRtree of other-net copper + board edge for naming what bounds a neck."""
    def __init__(self, D, net):
        self.D = D; self.net = net; self.trees = {}
        edges = MultiLineString([((e[0], e[1]), (e[2], e[3])) for e in D['edges'] if (e[0], e[1]) != (e[2], e[3])])
        self.edge = edges
        self.items = {}
        for l in D['layers']:
            geoms, labels = [], []
            for p in D['pads']:
                if p['net'] == net or l not in p['poly']: continue
                for poly in p['poly'][l]:
                    if len(poly) >= 3:
                        try: geoms.append(Polygon(poly).buffer(0)); labels.append('%s.%s(%s)' % (p['ref'], p['num'], p['net']))
                        except Exception: pass
            for v in D['vias']:
                if v['net'] == net: continue
                geoms.append(Point(v['x'], v['y']).buffer(v['d'] / 2)); labels.append('via(%s)' % v['net'])
            for tr in D['tracks']:
                if tr['net'] == net or tr['layer'] != l: continue
                geoms.append(LineString([(tr['x1'], tr['y1']), (tr['x2'], tr['y2'])]).buffer(tr['w'] / 2)); labels.append('track(%s)' % tr['net'])
            geoms.append(edges); labels.append('board edge')
            zg, zl = [], []
            for z in D['zones']:
                if z['net'] == net: continue
                for f in z['fills'].get(l, []):
                    try: zg.append(Polygon(f['o']).buffer(0)); zl.append('zone(%s)' % z['net'])
                    except Exception: pass
            self.items[l] = (geoms, labels, zg, zl)
            self.trees[l] = (STRtree(geoms), STRtree(zg) if zg else None)

    def nearest(self, l, x, y, maxd=0.6):
        geoms, labels, zg, zl = self.items[l]; pt = Point(x, y)
        t, tz = self.trees[l]
        i = t.nearest(pt); d = pt.distance(geoms[i])
        if d <= maxd: return labels[i]
        if tz is not None:
            j = tz.nearest(pt)
            if pt.distance(zg[j]) <= maxd: return zl[j]
        return 'void (%.1f mm to %s)' % (d, labels[i])


def neck_feature(M, dens, l, i, j, nb):
    """cast a ray perpendicular to the current at cell (i,j); returns width, cross-section current and a text description."""
    d = dens[l]; m = M.masks[l]; g = M.g
    jx, jy = d['jx'][j, i], d['jy'][j, i]; nrm = math.hypot(jx, jy)
    if nrm < 1e-9: return None
    px, py = -jy / nrm, jx / nrm          # perpendicular
    cx, cy = M.x0 + (i + .5) * g, M.y0 + (j + .5) * g
    step = g / 2; Icross = 0.0; ends = []
    for sgn in (1, -1):
        s = 0.0
        while s < 40:
            x = cx + sgn * px * (s + step); y = cy + sgn * py * (s + step)
            ii = int(math.floor((x - M.x0) / g)); jj = int(math.floor((y - M.y0) / g))
            if not (0 <= ii < M.W and 0 <= jj < M.H) or not m[jj, ii]: break
            Icross += float(d['J'][jj, ii]) * step; s += step
        ends.append((cx + sgn * px * (s + 0.25), cy + sgn * py * (s + 0.25)))
        if sgn == 1: w1 = s
        else: w2 = s
    Icross += float(d['J'][j, i]) * step
    width = w1 + w2 + step
    a = M.part[l]; trackonly = a['track'][j, i] and not a['zone'][j, i]
    kind = 'track' if trackonly else ('pad/via' if (a['pad'][j, i] and not a['zone'][j, i]) else 'zone')
    e1 = nb.nearest(l, *ends[0]); e2 = nb.nearest(l, *ends[1])
    return dict(width=width, I_cross=Icross, kind=kind, bounds=(e1, e2), dir=(px, py))


# --------------------------------------------------------------------------------------------- hotspots
def find_hotspots(M, dens, nb, excl_mask, t_ext, n_per_layer=10, sep_mm=1.5, dT=10.0):
    out = []
    for l in M.layers:
        J = dens[l]['J'].copy(); J[excl_mask[l]] = 0
        r = max(1, int(sep_mm / M.g)); yy, xx = np.ogrid[:J.shape[0], :J.shape[1]]
        for _ in range(n_per_layer):
            k = int(np.argmax(J)); j, i = divmod(k, J.shape[1]); v = float(J[j, i])
            if v <= 0.05: break
            f = neck_feature(M, dens, l, i, j, nb)
            J[(yy - j) ** 2 + (xx - i) ** 2 <= r * r] = 0
            if f is None: continue
            ext = l in ('F.Cu', 'B.Cu'); w = max(f['width'], M.g)
            lim = ipc2221_limit_a(w, M.t[l], ext, dT)
            out.append(dict(layer=l, x=round(M.x0 + (i + .5) * M.g, 2), y=round(M.y0 + (j + .5) * M.g, 2), J_A_per_mm=round(v, 3),
                            neck_width_mm=round(f['width'], 2), I_cross_A=round(f['I_cross'], 3), I_limit_A=round(lim, 3),
                            ratio=round(f['I_cross'] / lim, 3), res_limited=bool(f['width'] < 2 * M.g), kind=f['kind'], bounded_by='%s | %s' % f['bounds']))
    out.sort(key=lambda h: -h['ratio'])
    return out
