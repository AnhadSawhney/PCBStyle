"""DC current / IR-drop solver for copper nets (zone fills + tracks + pads + vias) on a KiCad board.

    python3 pcbtool.py irdrop board.kicad_pcb --net +5V --source U32.5 --sink BUS4:2.5 --sink BUS5:2.5 [--grid 0.1] [--out dir]

Method: rasterise the net's copper per layer at --grid mm; each copper cell is a node; lateral conductance between
4-neighbours = 1/Rs (Rs = rho/t, square cells); vias / plated THT pads join the same (x,y) cells across layers via a
barrel resistance. Sources are Dirichlet nodes, sinks inject -I spread uniformly over their pad cells. Sparse
Laplacian solved with pyamg (CG-accelerated SA-AMG) if available, else spsolve (small) / Jacobi-CG.
Outputs: report.json, irdrop_<layer>.png (current-density heatmaps, hotspots circled), console summary.
Coordinates are KiCad mm (y down). Limitations: no thermal feedback, no skin effect, zone fills as stored in the file
(refill first!), grid-resolution current crowding at pad corners/vias (hotspots use a --smooth window)."""
import argparse, json, math, os, re, sys, time
import numpy as np
try:
    import cairocffi as cairo
except Exception:  # Windows without the cairo DLL: pycairo
    import cairo
import scipy.sparse as sp
import scipy.sparse.linalg as spla
from scipy.sparse.csgraph import connected_components
from scipy import ndimage

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import kparse  # noqa: E402
from .board import Board  # noqa: E402
from . import power  # noqa: E402

RHO20 = 1.72e-8          # ohm*m
PLATING = 0.025          # mm via barrel plating
OZ_MM = 0.035


# ------------------------------------------------------------------ stackup
def read_stackup(B):
    """-> ({copper layer: thickness mm}, [gap mm between consecutive copper layers in B.cu order]); missing -> ({}, [])."""
    try:
        setup = kparse.kid(B.raw, 'setup'); st = kparse.kid(setup, 'stackup')
    except Exception:
        return {}, []
    if not st: return {}, []
    cu, gaps, cur = {}, [], None
    order = []
    for l in kparse.kids(st, 'layer'):
        typ = (kparse.val(l, 'type') or '').lower(); th = kparse.val(l, 'thickness', cast=float)
        if typ == 'copper':
            cu[l[1]] = th; order.append(l[1])
            if cur is not None: gaps.append(cur)
            cur = 0.0
        elif cur is not None and th and typ in ('core', 'prepreg') or (cur is not None and th and 'dielectric' in l[1].lower()):
            cur += th
    return cu, gaps


# ------------------------------------------------------------------ rasterisation
def _raster(W, H, g, x0, y0, draw):
    surf = cairo.ImageSurface(cairo.FORMAT_A8, W, H); ctx = cairo.Context(surf)
    ctx.set_antialias(cairo.ANTIALIAS_NONE); ctx.scale(1.0 / g, 1.0 / g); ctx.translate(-x0, -y0)
    ctx.set_source_rgba(0, 0, 0, 1); ctx.set_line_cap(cairo.LINE_CAP_ROUND); ctx.set_line_join(cairo.LINE_JOIN_ROUND)
    draw(ctx); surf.flush()
    buf = np.frombuffer(surf.get_data(), dtype=np.uint8)
    return buf.reshape(H, surf.get_stride())[:, :W] > 0


def _cell(x, y, x0, y0, g, W, H):
    i = int(math.floor((x - x0) / g)); j = int(math.floor((y - y0) / g))
    return i, j


def _cells_in_poly(poly, x0, y0, g, W, H):
    """(ii, jj) cell indices whose centres are inside poly (+ the centre cell if none)."""
    import shapely
    from shapely.geometry import Polygon
    xs = [p[0] for p in poly]; ys = [p[1] for p in poly]
    i0 = max(0, int(math.floor((min(xs) - x0) / g))); i1 = min(W - 1, int(math.floor((max(xs) - x0) / g)))
    j0 = max(0, int(math.floor((min(ys) - y0) / g))); j1 = min(H - 1, int(math.floor((max(ys) - y0) / g)))
    if i1 < i0 or j1 < j0: return np.zeros(0, int), np.zeros(0, int)
    gi, gj = np.meshgrid(np.arange(i0, i1 + 1), np.arange(j0, j1 + 1))
    gi = gi.ravel(); gj = gj.ravel()
    cx = x0 + (gi + 0.5) * g; cy = y0 + (gj + 0.5) * g
    try:
        ins = shapely.contains_xy(Polygon(poly).buffer(0), cx, cy)
    except Exception:
        ins = np.zeros(len(gi), bool)
    gi, gj = gi[ins], gj[ins]
    if len(gi) == 0:
        c = _cell(sum(xs) / len(xs), sum(ys) / len(ys), x0, y0, g, W, H)
        if 0 <= c[0] < W and 0 <= c[1] < H: return np.array([c[0]]), np.array([c[1]])
    return gi, gj


def _disc_cells(cx, cy, r, x0, y0, g, W, H):
    r = max(r, g * 0.5)
    i0 = int(math.floor((cx - r - x0) / g)); i1 = int(math.floor((cx + r - x0) / g))
    j0 = int(math.floor((cy - r - y0) / g)); j1 = int(math.floor((cy + r - y0) / g))
    out = [(i, j) for j in range(j0, j1 + 1) for i in range(i0, i1 + 1)
           if 0 <= i < W and 0 <= j < H and (x0 + (i + .5) * g - cx) ** 2 + (y0 + (j + .5) * g - cy) ** 2 <= r * r]
    if not out:
        i, j = _cell(cx, cy, x0, y0, g, W, H)
        if 0 <= i < W and 0 <= j < H: out = [(i, j)]
    return out


def _parse_spec(s, need_val, default=None):
    ref, _, v = s.partition(':') if ':' in s else (s, '', '')
    pad = None
    if '.' in ref: ref, pad = ref.split('.', 1)
    if need_val and not v: raise SystemExit('sink %r needs :amps' % s)
    return ref, pad, (float(v) if v else default)


class Model:
    pass


def build(B, net, g, region, oz, thick_over, rho, temp_dummy=None):
    cu_th, gaps = read_stackup(B)
    layers = list(B.cu)
    t = {}
    for l in layers:
        t[l] = (oz * OZ_MM) if oz else (cu_th.get(l) or OZ_MM)
    if len(gaps) != len(layers) - 1:
        total = 1.6
        try:
            gaps = [max(total - sum(t.values()), 0.2) / max(len(layers) - 1, 1)] * (len(layers) - 1)
        except Exception:
            gaps = [0.2] * (len(layers) - 1)
    x0, y0, x1, y1 = region
    W = int(math.ceil((x1 - x0) / g)); H = int(math.ceil((y1 - y0) / g))
    masks = {}
    pads = [p for p in B.pads if p['net'] == net]
    tracks = [tr for tr in B.tracks if tr['net'] == net]
    vias = [v for v in B.vias if v['net'] == net]
    zones = [z for z in B.zones if z['net'] == net and not z['keepout']]
    for l in layers:
        def draw(ctx, l=l):
            for z in zones:
                for poly in z['fills'].get(l, []):
                    ctx.new_path(); ctx.move_to(*poly[0])
                    for p in poly[1:]: ctx.line_to(*p)
                    ctx.close_path(); ctx.fill()
            for tr in tracks:
                if tr['layer'] != l: continue
                ctx.new_path(); ctx.set_line_width(tr['w']); ctx.move_to(*tr['a']); ctx.line_to(*tr['b']); ctx.stroke()
            for p in pads:
                if l in p['layers'] and p['poly']:
                    ctx.new_path(); ctx.move_to(*p['poly'][0])
                    for q in p['poly'][1:]: ctx.line_to(*q)
                    ctx.close_path(); ctx.fill()
            for v in vias:
                if l in v['layers']:
                    ctx.new_path(); ctx.arc(v['at'][0], v['at'][1], v['d'] / 2, 0, 2 * math.pi); ctx.fill()
        masks[l] = _raster(W, H, g, x0, y0, draw)
    # pad cell sets (also force pad-centre cell as copper so tiny pads still exist)
    pad_cells = {}   # id(pad) -> {layer: (ii,jj)}
    for k, p in enumerate(pads):
        d = {}
        for l in p['layers']:
            if p['poly']:
                ii, jj = _cells_in_poly(p['poly'], x0, y0, g, W, H)
                if len(ii):
                    masks[l][jj, ii] = True; d[l] = (ii, jj)
        pad_cells[k] = d
    # via cells
    via_defs = []   # (cells list, layers, drill, kind)
    for v in vias:
        cells = _disc_cells(v['at'][0], v['at'][1], v['drill'] / 2, x0, y0, g, W, H)
        cells = [c for c in cells if 0 <= c[0] < W and 0 <= c[1] < H]
        if not cells: continue
        for l in v['layers']:
            for (i, j) in cells: masks[l][j, i] = True
        via_defs.append((cells, v['layers'], v['drill'], 'via', v))
    for k, p in enumerate(pads):
        dr = p.get('drill')
        if isinstance(dr, (list, tuple)): dr = max(dr) if dr else 0
        if p.get('pth') and dr and len(p['layers']) > 1:
            cells = _disc_cells(p['x'], p['y'], dr / 2, x0, y0, g, W, H)
            cells = [c for c in cells if 0 <= c[0] < W and 0 <= c[1] < H]
            if cells:
                for l in p['layers']:
                    for (i, j) in cells: masks[l][j, i] = True
                via_defs.append((cells, [l for l in layers if l in p['layers']], dr, 'pad', p))
    M = Model(); M.layers = layers; M.masks = masks; M.W, M.H, M.g, M.x0, M.y0 = W, H, g, x0, y0
    M.t = t; M.gaps = gaps; M.pads = pads; M.pad_cells = pad_cells; M.via_defs = via_defs; M.rho = rho
    return M


def assemble(M):
    layers = M.layers; idx = {}; off = 0
    for l in layers:
        m = M.masks[l]; a = -np.ones(m.shape, np.int64)
        n = int(m.sum()); a[m] = np.arange(off, off + n); idx[l] = a; off += n
    M.idx = idx; M.N = off
    ea, eb, eg = [], [], []
    M.layer_edges = {}
    for l in layers:
        m = M.masks[l]; a = idx[l]; Gs = M.t[l] / M.rho * 1e-3 * 1e3  # t[mm]/rho[ohm*m] -> t*1e-3/rho  (S per square)
        Gs = (M.t[l] * 1e-3) / M.rho
        hb = m[:, :-1] & m[:, 1:]; vb = m[:-1, :] & m[1:, :]
        ha, hbb = a[:, :-1][hb], a[:, 1:][hb]; va, vbb = a[:-1, :][vb], a[1:, :][vb]
        ea += [ha, va]; eb += [hbb, vbb]; eg += [np.full(len(ha), Gs), np.full(len(va), Gs)]
        M.layer_edges[l] = (hb, vb, Gs)
    vea, veb, veg, vkey = [], [], [], []
    li = {l: k for k, l in enumerate(layers)}
    for vid, (cells, vl, drill, kind, obj) in enumerate(M.via_defs):
        vl = sorted(vl, key=lambda l: li[l])
        ii = np.array([c[0] for c in cells]); jj = np.array([c[1] for c in cells])
        nodes = [(l, idx[l][jj, ii]) for l in vl]
        nodes = [(l, n) for l, n in nodes if (n >= 0).all()]
        for s in range(len(nodes) - 1):
            la, na = nodes[s]; lb, nb = nodes[s + 1]
            dist = sum(M.gaps[k] for k in range(li[la], li[lb])) if M.gaps else 0.2
            area = math.pi * (drill + PLATING) * PLATING            # mm^2
            R = M.rho * (dist * 1e-3) / (area * 1e-6)             # ohm
            Gc = 1.0 / R / len(cells)
            vea.append(na); veb.append(nb); veg.append(np.full(len(na), Gc)); vkey.append(np.full(len(na), vid * 16 + s))
    M.via_edges = (np.concatenate(vea) if vea else np.zeros(0, np.int64), np.concatenate(veb) if veb else np.zeros(0, np.int64),
                   np.concatenate(veg) if veg else np.zeros(0), np.concatenate(vkey) if vkey else np.zeros(0, np.int64))
    A = np.concatenate(ea + [M.via_edges[0]]); Bn = np.concatenate(eb + [M.via_edges[1]]); G = np.concatenate(eg + [M.via_edges[2]])
    M.ea, M.eb, M.eg = A, Bn, G


def solve(M, src_nodes, src_volts, inj, verbose=True):
    N = M.N; A, Bn, G = M.ea, M.eb, M.eg
    Aadj = sp.coo_matrix((G, (A, Bn)), shape=(N, N)); Aadj = (Aadj + Aadj.T).tocsr()
    deg = np.asarray(Aadj.sum(axis=1)).ravel()
    ncomp, lab = connected_components(Aadj > 0, directed=False)
    good = np.unique(lab[src_nodes]); incomp = np.isin(lab, good)
    isrc = np.zeros(N, bool); isrc[src_nodes] = True
    Vs = np.zeros(N); Vs[src_nodes] = src_volts
    u = np.where(incomp & ~isrc)[0]
    L = (sp.diags(deg) - Aadj).tocsr()
    Luu = L[u][:, u].tocsr()
    s = np.where(isrc)[0]
    rhs = inj[u] - L[u][:, s] @ Vs[s]
    V = np.zeros(N)
    V[s] = Vs[s]
    if len(u):
        sol = _linsolve(Luu, rhs, verbose)
        V[u] = sol
    M.incomp = incomp
    return V, incomp


def _linsolve(Luu, rhs, verbose):
    n = Luu.shape[0]
    scale = Luu.diagonal().mean()
    A = (Luu / scale).tocsr(); b = rhs / scale
    if n <= 200000:
        return spla.spsolve(A.tocsc(), b)
    try:
        import pyamg
        ml = pyamg.smoothed_aggregation_solver(A, max_coarse=2000)
        res = []
        x = ml.solve(b, tol=1e-9, accel='cg', maxiter=300, residuals=res)
        r = np.linalg.norm(b - A @ x) / max(np.linalg.norm(b), 1e-30)
        if verbose: print('  amg: %d iters, rel.resid %.2e' % (len(res), r))
        if r < 1e-6: return x
    except ImportError:
        pass
    d = 1.0 / A.diagonal()
    x, info = spla.cg(A, b, rtol=1e-8, maxiter=20000, M=spla.LinearOperator(A.shape, matvec=lambda v: d * v))
    if info: print('  warning: CG did not fully converge (info=%s)' % info)
    return x


# ------------------------------------------------------------------ analysis
def ipc_limit_a_per_mm(t_mm, dT=10.0):
    lo, hi = 0.01, 200.0
    for _ in range(60):
        mid = (lo + hi) / 2
        if power.ipc2152_width(mid, dT, thickness_mm=t_mm) > 1.0: hi = mid
        else: lo = mid
    return lo


COLORS = [(0.0, (0, 0, 4)), (0.2, (60, 15, 110)), (0.4, (150, 38, 105)), (0.6, (225, 80, 60)), (0.8, (250, 160, 20)), (1.0, (252, 255, 160))]


def cmap(x):
    x = np.clip(x, 0, 1); out = np.zeros(x.shape + (3,))
    for (a, ca), (b, cb) in zip(COLORS, COLORS[1:]):
        m = (x >= a) & (x <= b); f = ((x - a) / (b - a))[m][:, None]
        out[m] = np.array(ca) * (1 - f) + np.array(cb) * f
    return out


def current_density(M, V, smooth_mm):
    """per-layer |J| in A/mm width (smoothed), plus jx, jy."""
    res = {}
    for l in M.layers:
        hb, vb, Gs = M.layer_edges[l]; a = M.idx[l]; m = M.masks[l]
        Vl = np.where(a >= 0, V[np.maximum(a, 0)], 0.0)
        inc = np.where(a >= 0, M.incomp[np.maximum(a, 0)], False)
        Ih = np.zeros(m.shape); Iv = np.zeros(m.shape)
        Ih[:, :-1] = np.where(hb, Gs * (Vl[:, :-1] - Vl[:, 1:]), 0.0)    # A, flowing +x between col j and j+1
        Iv[:-1, :] = np.where(vb, Gs * (Vl[:-1, :] - Vl[1:, :]), 0.0)
        jx = Ih.copy(); jx[:, 1:] += Ih[:, :-1]; jx *= 0.5 / M.g       # A/mm
        jy = Iv.copy(); jy[1:, :] += Iv[:-1, :]; jy *= 0.5 / M.g
        mm = (m & inc).astype(float)
        if smooth_mm > M.g * 1.5:
            k = max(1, int(round(smooth_mm / M.g))); den = ndimage.uniform_filter(mm, k, mode='constant') + 1e-12
            jxs = ndimage.uniform_filter(jx * mm, k, mode='constant') / den; jys = ndimage.uniform_filter(jy * mm, k, mode='constant') / den
        else:
            jxs, jys = jx, jy
        J = np.hypot(jxs, jys) * mm
        res[l] = dict(J=J, mask=(mm > 0), jx=jxs, jy=jys)
    return res


def hotspots(M, dens, lims, top, sep_mm=1.5):
    out = []
    for l in M.layers:
        J = dens[l]['J'].copy(); r = int(sep_mm / M.g)
        yy, xx = np.ogrid[:J.shape[0], :J.shape[1]]
        for _ in range(top):
            k = np.argmax(J); j, i = divmod(k, J.shape[1]); v = J[j, i]
            if v <= 0: break
            out.append(dict(layer=l, x=round(M.x0 + (i + .5) * M.g, 3), y=round(M.y0 + (j + .5) * M.g, 3), J_A_per_mm=round(float(v), 3),
                            limit_A_per_mm=round(lims[l], 2), ratio=round(float(v) / lims[l], 2),
                            flag='OVER' if v > lims[l] else 'ok'))
            J[(yy - j) ** 2 + (xx - i) ** 2 <= r * r] = 0
    out.sort(key=lambda h: -h['ratio'])
    return out


def render_png(M, dens, lims, hot, title, path, srcs, sinks, vmax):
    J = dens['J']; m = dens['mask']
    ys_, xs_ = np.where(m); pad_ = 25
    cj0 = max(0, ys_.min() - pad_); cj1 = min(J.shape[0], ys_.max() + pad_ + 1); ci0 = max(0, xs_.min() - pad_); ci1 = min(J.shape[1], xs_.max() + pad_ + 1)
    J = J[cj0:cj1, ci0:ci1]; m = m[cj0:cj1, ci0:ci1]; H, W = J.shape
    ox, oy = M.x0 + ci0 * M.g, M.y0 + cj0 * M.g
    sc = max(1, int(1400 // W)) if W < 1400 else 1
    rgb = np.zeros((H, W, 3)); rgb[:] = (25, 25, 28)
    rgb[m] = (55, 55, 60)
    hot_m = m & (J > 0.03 * vmax)
    rgb[hot_m] = cmap(J[hot_m] / vmax)
    rgb = np.repeat(np.repeat(rgb, sc, axis=0), sc, axis=1).astype(np.uint8)
    h, w = rgb.shape[:2]
    top, right = 46, 110
    surf = cairo.ImageSurface(cairo.FORMAT_RGB24, w + right, h + top)
    ctx = cairo.Context(surf); ctx.set_source_rgb(.08, .08, .09); ctx.paint()
    bgra = np.zeros((h, w, 4), np.uint8); bgra[..., 0] = rgb[..., 2]; bgra[..., 1] = rgb[..., 1]; bgra[..., 2] = rgb[..., 0]; bgra[..., 3] = 255
    stride = cairo.ImageSurface.format_stride_for_width(cairo.FORMAT_RGB24, w)
    buf = np.zeros((h, stride // 4, 4), np.uint8); buf[:, :w] = bgra
    img = cairo.ImageSurface.create_for_data(bytearray(buf.tobytes()), cairo.FORMAT_RGB24, w, h, stride)
    ctx.set_source_surface(img, 0, top); ctx.paint()
    px = lambda x, y: ((x - ox) / M.g * sc, top + (y - oy) / M.g * sc)
    ctx.select_font_face('sans', cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD); ctx.set_font_size(13)
    ctx.set_source_rgb(1, 1, 1); ctx.move_to(8, 18); ctx.show_text(title[0]); ctx.set_font_size(11); ctx.move_to(8, 36); ctx.show_text(title[1])
    for (lab, x, y, col) in [(a[0], a[1], a[2], (.2, 1, .3)) for a in srcs] + [(a[0], a[1], a[2], (.3, .9, 1)) for a in sinks]:
        X, Y = px(x, y); ctx.new_path(); ctx.set_source_rgb(*col); ctx.set_line_width(1.5); ctx.rectangle(X - 5, Y - 5, 10, 10); ctx.stroke()
        ctx.set_font_size(10); ctx.move_to(X + 7, Y - 5); ctx.show_text(lab)
    n = 0
    for hs in hot:
        if hs['layer'] != dens['name']: continue
        n += 1
        X, Y = px(hs['x'], hs['y']); col = (1, .2, .2) if hs['flag'] == 'OVER' else (1, 1, 1)
        ctx.new_path(); ctx.set_source_rgb(*col); ctx.set_line_width(1.8); ctx.arc(X, Y, 9, 0, 2 * math.pi); ctx.stroke()
        ctx.set_font_size(10); ctx.move_to(X + 11, Y + 12); ctx.show_text('H%d %.1fA/mm (%.0f%%)' % (n, hs['J_A_per_mm'], 100 * hs['ratio']))
        if n >= 6: break
    # colour bar
    bx, by, bw, bh = w + 20, top + 20, 18, min(h - 40, 400)
    for k in range(bh):
        c = cmap(np.array([1 - k / bh]))[0] / 255.0; ctx.set_source_rgb(*c); ctx.rectangle(bx, by + k, bw, 1.5); ctx.fill()
    ctx.set_source_rgb(1, 1, 1); ctx.set_font_size(10)
    for f in (0, .25, .5, .75, 1):
        ctx.move_to(bx + bw + 4, by + (1 - f) * bh + 4); ctx.show_text('%.2f' % (f * vmax))
    ctx.move_to(bx - 6, by - 6); ctx.show_text('A/mm')
    lim = lims[dens['name']]
    if lim < vmax:
        yl = by + (1 - lim / vmax) * bh; ctx.new_path(); ctx.set_source_rgb(1, .2, .2); ctx.move_to(bx - 4, yl); ctx.line_to(bx + bw + 4, yl); ctx.stroke()
        ctx.new_path(); ctx.move_to(bx - 6, yl - 4); ctx.show_text('IPC10C %.1f' % lim)
    surf.write_to_png(path)


# ------------------------------------------------------------------ run
def run(board, net, sources, sinks, grid=0.1, oz=None, temp=20.0, region=None, out=None, smooth=0.4, top=5,
        max_nodes=3_500_000, png=True, verbose=True):
    t0 = time.time()
    B = board if not isinstance(board, str) else Board.load(board)
    warns = []
    rho = RHO20 * (1 + 0.00393 * (temp - 20.0))
    if net not in B.nets: raise SystemExit('net %r not on board' % net)
    if region is None:
        xs, ys = [], []
        for z in B.zones:
            if z['net'] == net:
                for ps in z['fills'].values():
                    for poly in ps:
                        xs += [p[0] for p in poly]; ys += [p[1] for p in poly]
        for p in B.pads:
            if p['net'] == net: xs.append(p['x']); ys.append(p['y'])
        for tr in B.tracks:
            if tr['net'] == net: xs += [tr['a'][0], tr['b'][0]]; ys += [tr['a'][1], tr['b'][1]]
        region = (min(xs) - 1, min(ys) - 1, max(xs) + 1, max(ys) + 1)
    g = grid
    while True:
        M = build(B, net, g, region, oz, None, rho)
        n = sum(int(m.sum()) for m in M.masks.values())
        if verbose: print('grid %.3f mm: %dx%d cells, %d copper nodes (%.1fs)' % (g, M.W, M.H, n, time.time() - t0))
        if n <= max_nodes: break
        g = round(g * 1.25, 4); warns.append('grid coarsened to %.3f mm (> --max-nodes %d)' % (g, max_nodes))
        if verbose: print('  too many nodes -> coarsening to %.3f' % g)
    assemble(M)
    li = {l: k for k, l in enumerate(M.layers)}
    # sources
    def pad_nodes(k):
        out_ = []
        for l, (ii, jj) in M.pad_cells[k].items():
            out_ += list(M.idx[l][jj, ii][M.idx[l][jj, ii] >= 0])
        return out_
    def match(ref, padn):
        return [k for k, p in enumerate(M.pads) if p['ref'] == ref and (padn is None or p['num'] == padn)]
    src_nodes, src_volts, src_info = [], [], []
    for s in sources:
        ref, padn, volts = _parse_spec(s, False, 0.0)
        ks = match(ref, padn)
        if not ks: raise SystemExit('source %s: no pads of net %s' % (s, net))
        nodes = [x for k in ks for x in pad_nodes(k)]
        if not nodes: raise SystemExit('source %s: pads outside region/no copper' % s)
        src_nodes += nodes; src_volts += [volts] * len(nodes)
        p0 = M.pads[ks[0]]; src_info.append((s, p0['x'], p0['y']))
    src_nodes = np.array(src_nodes, np.int64); src_volts = np.array(src_volts)
    inj = np.zeros(M.N); sink_info = []; sink_nodes = {}
    for s in sinks:
        ref, padn, amps = _parse_spec(s, True)
        ks = match(ref, padn)
        if not ks: raise SystemExit('sink %s: no pads of net %s' % (s, net))
        per = amps / len(ks); got = 0; allnodes = []
        for k in ks:
            nodes = pad_nodes(k)
            if nodes:
                inj[nodes] -= per / len(nodes); got += 1; allnodes += nodes
        if not got: warns.append('sink %s has no copper cells in region' % s)
        sink_nodes[s] = (np.array(allnodes, np.int64), amps, len(ks), got)
        p0 = M.pads[ks[0]]; sink_info.append((s, p0['x'], p0['y']))
    tb = time.time()
    V, incomp = solve(M, src_nodes, src_volts, inj, verbose)
    if verbose: print('solve %.1fs' % (time.time() - tb))
    vref = float(src_volts.max()) if len(src_volts) else 0.0
    sink_rep = []
    for s, (nodes, amps, npads, got) in sink_nodes.items():
        ok = len(nodes) > 0 and incomp[nodes].all()
        if not ok:
            warns.append('SINK %s NOT CONNECTED to the source (islands/open) — its current ignored' % s)
            sink_rep.append(dict(sink=s, amps=amps, connected=False)); continue
        v = float(V[nodes].mean())
        sink_rep.append(dict(sink=s, amps=amps, pads=npads, connected=True, volts=round(v, 6), drop_mV=round((vref - v) * 1000, 3),
                             R_mohm=round((vref - v) / amps * 1000, 3) if amps else None))
    lims = {l: ipc_limit_a_per_mm(M.t[l]) for l in M.layers}
    dens = current_density(M, V, smooth)
    for l in M.layers: dens[l]['name'] = l
    hot = hotspots(M, dens, lims, top)
    # vias
    ve = M.via_edges; vrep = []
    if len(ve[0]):
        Iseg = ve[2] * (V[ve[0]] - V[ve[1]]); keys, inv = np.unique(ve[3], return_inverse=True)
        segsum = np.bincount(inv, weights=Iseg); vid = keys // 16
        best = {}
        for k, v_ in zip(vid, segsum): best[k] = max(best.get(k, 0), abs(v_))
        for k, I in sorted(best.items(), key=lambda kv: -kv[1])[:10]:
            cells, vl, drill, kind, obj = M.via_defs[k]
            at = obj['at'] if kind == 'via' else (obj['x'], obj['y'])
            lim = 1.0 * drill / 0.3
            vrep.append(dict(kind=kind, at=[round(at[0], 3), round(at[1], 3)], drill=drill, ref=obj.get('ref') if kind == 'pad' else None,
                             current_A=round(float(I), 4), limit_A=round(lim, 2), flag='WARN' if I > lim else 'ok'))
    drops = [r['drop_mV'] for r in sink_rep if r.get('connected')]
    layer_rep = {}
    for l in M.layers:
        d = dens[l]; layer_rep[l] = dict(thickness_um=round(M.t[l] * 1000, 1), copper_cells=int(M.masks[l].sum()),
                                         max_J_A_per_mm=round(float(d['J'].max()), 3), ipc_limit_A_per_mm=round(lims[l], 2))
    report = dict(board=getattr(B, 'path', None), net=net, grid_mm=g, region=list(region), rho_ohm_m=rho, temp_C=temp, nodes=int(M.N),
                  sources=sources, sinks=sink_rep, max_drop_mV=max(drops) if drops else None, layers=layer_rep, hotspots=hot,
                  vias_top10=vrep, warnings=warns, runtime_s=round(time.time() - t0, 1))
    if out:
        os.makedirs(out, exist_ok=True)
        json.dump(report, open(os.path.join(out, 'report.json'), 'w'), indent=1)
        if png:
            allJ = np.concatenate([dens[l]['J'][dens[l]['mask']] for l in M.layers if dens[l]['mask'].any()])
            vmax = max(float(np.percentile(allJ, 99.95)) if len(allJ) else 1.0, 0.5 * min(lims.values()), 0.05)
            files = []
            for l in M.layers:
                if not M.masks[l].any(): continue
                pth = os.path.join(out, 'irdrop_%s_%s.png' % (re.sub(r'\W', '', net), l.replace('.', '')))
                title = ('%s  %s   max drop %s mV' % (net, l, report['max_drop_mV']),
                         'src: %s   sinks: %s   grid %.2f mm   t=%.0f um' % (','.join(sources), ','.join(sinks), g, M.t[l] * 1000))
                render_png(M, dens[l], lims, hot, title, pth, src_info, sink_info, vmax); files.append(pth)
            report['png'] = files; json.dump(report, open(os.path.join(out, 'report.json'), 'w'), indent=1)
    return report


def print_report(r):
    print('\nNet %s  grid %.3f mm  nodes %d  rho %.3e  runtime %.1fs' % (r['net'], r['grid_mm'], r['nodes'], r['rho_ohm_m'], r['runtime_s']))
    for s in r['sinks']:
        print('  sink %-14s %5.2f A  ' % (s['sink'], s['amps']) + ('drop %.2f mV  (R %.2f mOhm)' % (s['drop_mV'], s['R_mohm']) if s['connected'] else 'NOT CONNECTED'))
    print('  MAX DROP: %s mV' % r['max_drop_mV'])
    print('  hotspots (smoothed |J| vs IPC-2152 10C limit):')
    for h in r['hotspots'][:10]:
        print('    %-7s (%.2f, %.2f)  %.2f A/mm  limit %.2f  %3.0f%%  %s' % (h['layer'], h['x'], h['y'], h['J_A_per_mm'], h['limit_A_per_mm'], 100 * h['ratio'], h['flag']))
    print('  top vias/THT pads by barrel current:')
    for v in r['vias_top10']:
        print('    %-4s at (%.2f, %.2f) drill %.2f  %.3f A  (limit %.2f) %s' % (v['kind'], v['at'][0], v['at'][1], v['drill'], v['current_A'], v['limit_A'], v['flag']))
    for w in r['warnings']: print('  WARNING:', w)
    for p in r.get('png', []): print('  png', p)


def cli(argv):
    ap = argparse.ArgumentParser(prog='pcbtool irdrop', description=__doc__.split('\n')[0])
    ap.add_argument('board'); ap.add_argument('--net', required=True)
    ap.add_argument('--source', action='append', required=True, help='REF[.PAD][:volts]  (default all pads of REF on the net, 0 V = reference)')
    ap.add_argument('--sink', action='append', required=True, help='REF[.PAD]:amps (repeatable; split evenly over that ref\'s pads on the net)')
    ap.add_argument('--grid', type=float, default=0.1, help='cell size mm (auto-coarsened above --max-nodes)')
    ap.add_argument('--oz', type=float, help='override copper weight on all layers (default: stackup, else 1 oz)')
    ap.add_argument('--temp', type=float, default=20.0, help='copper temperature C')
    ap.add_argument('--region', help='x0,y0,x1,y1 crop (mm)'); ap.add_argument('--out', default='irdrop_out')
    ap.add_argument('--smooth', type=float, default=0.4, help='hotspot smoothing window mm'); ap.add_argument('--top', type=int, default=5, help='hotspots per layer')
    ap.add_argument('--max-nodes', type=int, default=3500000); ap.add_argument('--no-png', action='store_true')
    a = ap.parse_args(argv)
    reg = tuple(float(v) for v in a.region.split(',')) if a.region else None
    r = run(a.board, a.net, a.source, a.sink, a.grid, a.oz, a.temp, reg, a.out, a.smooth, a.top, a.max_nodes, not a.no_png)
    print_report(r)
    return 1 if any(not s['connected'] for s in r['sinks']) else 0


if __name__ == '__main__':
    sys.exit(cli(sys.argv[1:]))
