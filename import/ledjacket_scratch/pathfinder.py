"""Negotiated-congestion (PathFinder) router: every connection = one track on ONE layer, via to via, no new vias.
Pools: connections in the same pool may take any free source of that pool (pin-swap / output reassignment).
usage: pathfinder.py geom.json cfg.json out.json [--iters N] [--state st.npz]
cfg: {"grid":0.1,"width":0.2,"clear":0.15,"edge":0.3,"turn":4,"layers":{"In1.Cu":1.0,"In4.Cu":1.0,"B.Cu":1.4},
      "zone_block":[...nets...], "keepout":{"In1.Cu":[[x0,y0,x1,y1],..]},
      "pools":{"DI":[[x,y],..],..}, "conns":[{"id":"..","pool":"DI","to":[x,y]},..]}
Track halo = width+clear around each centreline cell; a centreline inside another net's halo is a conflict.
"""
import json, math, sys, time, argparse
import numpy as np, numba as nb, heapq
try:
    import cairocffi as cairo
except Exception:
    import cairo  # pycairo (Windows)

DX = np.array([1, 1, 0, -1, -1, -1, 0, 1], np.int64)
DY = np.array([0, 1, 1, 1, 0, -1, -1, -1], np.int64)

@nb.njit(cache=True)
def search(blk, base, occ, pres, lmul, srcs, scost, goaldir, gi, gj, turn, maxexp, G, P, touched, hw, vsite, vcost, voffs):
    L, NY, NX = blk.shape
    nt = 0
    heap = [(0.0, 0.0, np.int64(0))]; heap.pop()
    for s in range(srcs.shape[0]):
        l = srcs[s, 0]; i = srcs[s, 1]; j = srcs[s, 2]; d = srcs[s, 3]
        idx = ((l * NY + j) * NX + i) * 8 + d
        g0 = scost[s]
        if g0 < G[idx]:
            if G[idx] > 1e29: touched[nt] = idx; nt += 1
            G[idx] = g0; P[idx] = -1 - s
            dx = abs(gi - i); dy = abs(gj - j)
            heapq.heappush(heap, (g0 + hw * (max(dx, dy) + 0.41421356 * min(dx, dy)), g0, np.int64(idx)))
    n = 0; found = -1
    while len(heap) > 0:
        f, g, idx = heapq.heappop(heap)
        if g > G[idx] + 1e-3: continue
        d = idx % 8; cell = idx // 8; i = cell % NX; r = cell // NX; j = r % NY; l = r // NY
        if (goaldir[l, j, i] >> d) & 1:
            found = idx; break
        n += 1
        if n > maxexp or nt > touched.shape[0] - 8: break
        for dd in (0, 1, -1):
            nd = (d + dd) % 8
            ni = i + DX[nd]; nj = j + DY[nd]
            if ni < 0 or nj < 0 or ni >= NX or nj >= NY: continue
            if blk[l, nj, ni]: continue
            if nd % 2 == 1 and (blk[l, j, ni] or blk[l, nj, i]): continue
            c = base[l, nj, ni] * (1.0 + pres * occ[l, nj, ni]) * lmul[l]
            step = (1.41421356 if nd % 2 == 1 else 1.0) * c
            if dd != 0: step += turn
            ng = g + step; nidx = ((l * NY + nj) * NX + ni) * 8 + nd
            if ng < G[nidx]:
                if G[nidx] > 1e29: touched[nt] = nidx; nt += 1
                G[nidx] = ng; P[nidx] = idx
                dx = abs(gi - ni); dy = abs(gj - nj)
                heapq.heappush(heap, (ng + hw * (max(dx, dy) + 0.41421356 * min(dx, dy)), ng, np.int64(nidx)))
        if vcost > 0 and vsite[j, i]:
            vo = 0.0
            for l2 in range(L):
                m = 0.0
                for o in range(voffs.shape[0]):
                    ii = i + voffs[o, 0]; jj = j + voffs[o, 1]
                    if 0 <= ii < NX and 0 <= jj < NY and occ[l2, jj, ii] > m: m = occ[l2, jj, ii]
                vo += m
            for l2 in range(L):
                if l2 == l: continue
                ng = g + vcost * (1.0 + pres * vo); nidx = ((l2 * NY + j) * NX + i) * 8 + d
                if ng < G[nidx]:
                    if G[nidx] > 1e29: touched[nt] = nidx; nt += 1
                    G[nidx] = ng; P[nidx] = idx
                    dx = abs(gi - i); dy = abs(gj - j)
                    heapq.heappush(heap, (ng + hw * (max(dx, dy) + 0.41421356 * min(dx, dy)), ng, np.int64(nidx)))
    out = np.empty((0, 4), np.int64); cost = 0.0; si = -1
    if found >= 0:
        cost = G[found]
        k = 0; t = found
        while t >= 0: k += 1; t = P[t]
        out = np.empty((k, 4), np.int64); t = found; m = k - 1
        while True:
            c2 = t // 8; out[m, 0] = (c2 // NX) // NY; out[m, 1] = c2 % NX; out[m, 2] = (c2 // NX) % NY; out[m, 3] = t % 8
            if P[t] < 0: si = -1 - P[t]; break
            t = P[t]; m -= 1
    for q in range(nt): G[touched[q]] = 1e30; P[touched[q]] = -1
    return out, cost, si, n

@nb.njit(cache=True)
def stampL(occ, cells, offs, v):
    L, NY, NX = occ.shape
    for q in range(cells.shape[0]):
        for o in range(offs.shape[0]):
            i = cells[q, 1] + offs[o, 0]; j = cells[q, 2] + offs[o, 1]
            if 0 <= i < NX and 0 <= j < NY: occ[cells[q, 0], j, i] += v

@nb.njit(cache=True)
def stampV(occ, vias, offs, v):
    L, NY, NX = occ.shape
    for q in range(vias.shape[0]):
        for l in range(L):
            for o in range(offs.shape[0]):
                i = vias[q, 0] + offs[o, 0]; j = vias[q, 1] + offs[o, 1]
                if 0 <= i < NX and 0 <= j < NY: occ[l, j, i] += v

@nb.njit(cache=True)
def stamp(occ, l, pts, offs, v):
    L, NY, NX = occ.shape
    # pts: (k,2) cells; mark each halo cell once per call using a tiny dedupe by writing to a scratch? use max-of trick:
    for q in range(pts.shape[0]):
        for o in range(offs.shape[0]):
            i = pts[q, 0] + offs[o, 0]; j = pts[q, 1] + offs[o, 1]
            if 0 <= i < NX and 0 <= j < NY: occ[l, j, i] += v

def main():
    ap = argparse.ArgumentParser(); ap.add_argument('geom'); ap.add_argument('cfg'); ap.add_argument('out')
    ap.add_argument('--iters', type=int, default=30); ap.add_argument('--state', default=None)
    ap.add_argument('--budget', type=float, default=540)
    a = ap.parse_args(); T0 = time.time()
    Gm = json.load(open(a.geom)); C = json.load(open(a.cfg))
    g = C.get('grid', 0.1); W = C.get('width', 0.2); CL = C.get('clear', 0.15); EDGE = C.get('edge', 0.3)
    infl = CL + W / 2
    LAY = list(C['layers'].keys()); lmul = np.array([C['layers'][k] for k in LAY], np.float32)
    ex = Gm['edges']
    bx0 = min(min(e[0], e[2]) for e in ex); bx1 = max(max(e[0], e[2]) for e in ex)
    by0 = min(min(e[1], e[3]) for e in ex); by1 = max(max(e[1], e[3]) for e in ex)
    x0, y0, x1, y1 = C.get('region', [bx0 - 1, by0 - 1, bx1 + 1, by1 + 1])
    NX, NY = int(round((x1 - x0) / g)) + 1, int(round((y1 - y0) / g)) + 1
    ij = lambda p: (int(round((p[0] - x0) / g)), int(round((p[1] - y0) / g)))
    xy = lambda i, j: [round(x0 + i * g, 4), round(y0 + j * g, 4)]
    pools = {k: [tuple(p) for p in v] for k, v in C['pools'].items()}
    conns = C['conns']
    endpts = {tuple(p) for v in pools.values() for p in v} | {tuple(c['to']) for c in conns}
    isend = lambda v: (round(v[0], 3), round(v[1], 3)) in {(round(p[0], 3), round(p[1], 3)) for p in endpts}
    endset = {(round(p[0], 3), round(p[1], 3)) for p in endpts}
    vnet = {(round(v[0], 3), round(v[1], 3)): v for v in Gm['vias']}

    def raster(layer, skip_end, infl=infl, edge_w=None):
        s = cairo.ImageSurface(cairo.FORMAT_A8, NX, NY); c = cairo.Context(s)
        c.scale(1 / g, 1 / g); c.translate(-x0 + g / 2, -y0 + g / 2)
        c.set_line_cap(cairo.LINE_CAP_ROUND); c.set_line_join(cairo.LINE_JOIN_ROUND)
        c.rectangle(x0 - 5, y0 - 5, x1 - x0 + 10, y1 - y0 + 10); c.fill()
        c.set_operator(cairo.OPERATOR_CLEAR); c.rectangle(bx0, by0, bx1 - bx0, by1 - by0); c.fill()
        c.set_operator(cairo.OPERATOR_OVER)
        c.set_line_width(2 * (EDGE + (W / 2 if edge_w is None else edge_w)))
        for e in ex: c.move_to(e[0], e[1]); c.line_to(e[2], e[3]); c.stroke()
        for t in Gm['tracks']:
            if t[0] == layer: c.set_line_width(t[5] + 2 * infl); c.move_to(t[1], t[2]); c.line_to(t[3], t[4]); c.stroke()
        for v in Gm['vias']:
            if skip_end and (round(v[0], 3), round(v[1], 3)) in endset: continue
            c.arc(v[0], v[1], v[2] / 2 + infl, 0, 2 * math.pi); c.fill()
        def poly(pts):
            c.move_to(*pts[0])
            for p in pts[1:]: c.line_to(*p)
            c.close_path(); c.set_line_width(2 * infl); c.fill_preserve(); c.stroke()
        for p in Gm['pads']:
            if p[0] == layer or ((p[4] or p[1].endswith('.')) and p[0] == 'F.Cu'): poly(p[3])
        zb = C.get('zone_block', [])
        for z in Gm.get('zones', []):
            if z[0] == layer and (z[1] in zb or zb == '*'): poly(z[3])
        for k in C.get('keepout', {}).get(layer, []):
            c.rectangle(k[0], k[1], k[2] - k[0], k[3] - k[1]); c.fill()
        s.flush(); st = s.get_stride()
        return np.frombuffer(s.get_data(), np.uint8).reshape(NY, st)[:, :NX] > 0

    t = time.time()
    blk = np.stack([raster(l, False) for l in LAY]).astype(np.uint8)
    blk2 = np.stack([raster(l, True) for l in LAY]).astype(np.uint8)
    VR = C.get('via', [0.6, 0.3])[0] / 2
    VC = C.get('via_cost', 0)
    if VC > 0:
        vl = sorted(set(LAY) | {'F.Cu', 'B.Cu', 'In1.Cu', 'In4.Cu'})
        vsite = np.ones((NY, NX), np.uint8)
        for l in vl: vsite &= (~raster(l, False, CL + VR, VR)).astype(np.uint8)
        for k in C.get('via_keepout', []):
            vsite[max(0, ij(k[:2])[1]):ij(k[2:])[1] + 1, max(0, ij(k[:2])[0]):ij(k[2:])[0] + 1] = 0
        print('via sites', int(vsite.sum()), flush=True)
    else: vsite = np.zeros((NY, NX), np.uint8)
    print('raster', NX, NY, len(LAY), '%.1fs' % (time.time() - t), flush=True)
    if C.get('dumpblk'):
        np.save(C['dumpblk'], blk); json.dump([x0, y0, g, LAY], open(C['dumpblk'] + '.json', 'w')); return
    R = {}   # endpoint -> list of (l, i, j, rdir, ncells)  ring starts along 8 rays
    for p in endpts:
        ci, cj = ij(p); v = vnet[(round(p[0], 3), round(p[1], 3))]; Rv = v[2] / 2 + infl
        others = [q for q in endpts if q != p and (q[0] - p[0]) ** 2 + (q[1] - p[1]) ** 2 < (2 * Rv + 0.1) ** 2]
        out = []
        for l in range(len(LAY)):
            for d in range(8):
                for k in range(1, 40):
                    i, j = ci + DX[d] * k, cj + DY[d] * k
                    if not (0 <= i < NX and 0 <= j < NY): break
                    if blk2[l, j, i]: break
                    X, Y = xy(i, j)
                    if any((X - q[0]) ** 2 + (Y - q[1]) ** 2 < (vnet[(round(q[0], 3), round(q[1], 3))][2] / 2 + infl) ** 2 for q in others): break
                    if not blk[l, j, i]: out.append((l, i, j, d, k)); break
        R[p] = out
    nring = [len(R[p]) for p in endpts]; print('rings min/avg', min(nring), sum(nring) / len(nring), flush=True)
    if C.get('diag'):
        for p in sorted(endpts): print('ring', p, [(LAY[q[0]], q[3]) for q in R[p]])
        return
    r = (W + CL) / g; rr = int(math.ceil(r))
    offs = np.array([(a_, b_) for a_ in range(-rr, rr + 1) for b_ in range(-rr, rr + 1) if a_ * a_ + b_ * b_ < r * r - 1e-6], np.int64)
    L_ = len(LAY)
    rv = (VR + CL + W / 2) / g; rvr = int(math.ceil(rv))
    voffs_st = np.array([(a_, b_) for a_ in range(-rvr, rvr + 1) for b_ in range(-rvr, rvr + 1) if a_ * a_ + b_ * b_ < rv * rv - 1e-6], np.int64)
    rc = max(VR + CL + W / 2 - (W + CL), 0) / g
    voffs_chk = np.array([(a_, b_) for a_ in range(-3, 4) for b_ in range(-3, 4) if a_ * a_ + b_ * b_ <= rc * rc + 1e-6], np.int64)
    gdir_buf = np.zeros((L_, NY, NX), np.uint8); goals_cache = {}
    occ = np.zeros((L_, NY, NX), np.float32); hist = np.zeros((L_, NY, NX), np.float32)
    Gbuf = np.full(L_ * NY * NX * 8, 1e30, np.float32); Pbuf = np.full(L_ * NY * NX * 8, -1, np.int64)
    touched = np.zeros(60_000_000, np.int64)
    route = {}   # cid -> (src point, layer, cells array (k,2), cost)
    used = {}    # src point -> set(cids)
    srch = {}    # src point history
    if a.state:
        try:
            S = json.load(open(a.state)); hist[:] = np.load(a.state + '.npy')
            for cid, (sp, cells, vias, cst) in S['route'].items():
                sp = tuple(sp); cells = np.array(cells, np.int64).reshape(-1, 3); vias = np.array(vias, np.int64).reshape(-1, 2); route[cid] = (sp, cells, vias, cst)
                stampL(occ, cells, offs, 1.0); stampV(occ, vias, voffs_st, 1.0); used.setdefault(sp, set()).add(cid)
            srch = {tuple(json.loads(k)): v for k, v in S.get('srch', {}).items()}
            it0 = S['it'] + 1; print('resumed at it', it0, flush=True)
        except FileNotFoundError: it0 = 0
    else: it0 = 0
    TURN = C.get('turn', 4.0); MAXE = C.get('maxexp', 8_000_000)
    hfac = C.get('hfac', 0.3)

    def conflicts():
        bad = set()
        for cid, (sp, cells, vias, cst) in route.items():
            stampL(occ, cells, offs, -1.0); stampV(occ, vias, voffs_st, -1.0)
            if (occ[cells[:, 0], cells[:, 2], cells[:, 1]] > 0).any(): bad.add(cid)
            for (vi, vj) in vias:
                for o in voffs_chk:
                    if (occ[:, vj + o[1], vi + o[0]] > 0).any(): bad.add(cid)
            stampL(occ, cells, offs, 1.0); stampV(occ, vias, voffs_st, 1.0)
        for sp, s in used.items():
            if len(s) > 1: bad |= s
        return bad

    def dump(it):
        spec = {'paths': [], 'assign': {}}
        for c_ in conns:
            cid = c_['id']
            if cid not in route: continue
            sp, cells, vias, cst = route[cid]
            runs = []; cur = [list(sp)]; lcur = int(cells[0, 0])
            for (l_, a_, b_) in cells:
                if l_ != lcur: runs.append((lcur, cur)); cur = [xy(int(a_), int(b_))]; lcur = int(l_)
                else: cur.append(xy(int(a_), int(b_)))
            cur.append(list(c_['to'])); runs.append((lcur, cur))
            sv = vnet[(round(sp[0], 3), round(sp[1], 3))]; dv = vnet[(round(c_['to'][0], 3), round(c_['to'][1], 3))]
            for (vi, vj) in vias: spec.setdefault('vias', []).append({'net': sv[3], 'id': cid, 'at': xy(int(vi), int(vj))})
            for l, pts in runs:
              out = [pts[0]]
              for k in range(1, len(pts) - 1):
                d1 = (round(pts[k][0] - out[-1][0], 4), round(pts[k][1] - out[-1][1], 4)); d2 = (round(pts[k + 1][0] - pts[k][0], 4), round(pts[k + 1][1] - pts[k][1], 4))
                n1 = math.hypot(*d1); n2 = math.hypot(*d2)
                if n1 > 0 and n2 > 0 and abs(d1[0] * d2[1] - d1[1] * d2[0]) < 1e-6 * n1 * n2 and d1[0] * d2[0] + d1[1] * d2[1] > 0: continue
                out.append(pts[k])
              out.append(pts[-1])
              spec['paths'].append({'layer': LAY[l], 'net': sv[3], 'dst_net': dv[3], 'id': cid, 'w': W, 'pts': out})
        json.dump(spec, open(a.out, 'w'), indent=0)
        if a.state:
            json.dump({'it': it, 'route': {k: [list(v[0]), v[1].tolist(), v[2].tolist(), v[3]] for k, v in route.items()},
                       'srch': {json.dumps(list(k)): v for k, v in srch.items()}}, open(a.state, 'w'))
            np.save(a.state + '.npy', hist)

    todo = [c_['id'] for c_ in conns] if not route else sorted(conflicts() | {c_['id'] for c_ in conns if c_['id'] not in route})
    byid = {c_['id']: c_ for c_ in conns}
    lastfail = set()
    for it in range(it0, a.iters):
        pres = min(C.get('pres0', 0.5) * (1.6 ** it), C.get('pres_cap', 1e9))
        nfail = 0; failset = set()
        # route longer (harder) connections first
        for cid in todo:
            c_ = byid[cid]
            if cid in route:
                sp, cells, vias, cst = route.pop(cid); stampL(occ, cells, offs, -1.0); stampV(occ, vias, voffs_st, -1.0); used[sp].discard(cid)
            srcs = []; scost = []
            for sp in pools[c_['pool']]:
                sc = 1.0 + srch.get(sp, 0.0)
                if used.get(sp): sc += pres * 200.0 * len(used[sp])
                for (l, i, j, d, k) in R[sp]: srcs.append((l, i, j, d)); scost.append(sc + k * lmul[l]);
            gd = goals_cache.get(cid)
            if gd is None:
                gd = []
                for (l, i, j, d, k) in R[tuple(c_['to'])]: gd.append((l, i, j, d))
                goals_cache[cid] = gd
            gdir = gdir_buf
            for (l, i, j, d) in gd: gdir[l, j, i] |= (255 if C.get("anyarr") else (1 << ((d + 4) % 8)) | (1 << ((d + 3) % 8)) | (1 << ((d + 5) % 8)))
            gi, gj = ij(c_['to'])
            base = 1.0 + hist
            path, cost, si, n = search(blk, base, occ, np.float32(pres), lmul, np.array(srcs, np.int64), np.array(scost, np.float64), gdir, gi, gj, TURN, MAXE, Gbuf, Pbuf, touched, float(C.get('hw', 1.0)) * (C.get('fail_hw', 1.0) if cid in lastfail else 1.0), vsite, float(VC), voffs_chk)
            if len(path) == 0:   # trapped: take an overlapping path anyway so the conflict enters negotiation
                path, cost, si, n = search(blk, base, occ, np.float32(min(pres, 1.0)), lmul, np.array(srcs, np.int64), np.array(scost, np.float64), gdir, gi, gj, TURN, 3 * MAXE, Gbuf, Pbuf, touched, 2.0, vsite, float(VC), voffs_chk)
            for (l, i, j, d) in gd: gdir[l, j, i] = 0
            if len(path) == 0: nfail += 1; failset.add(cid); print(' fail', cid, 'exp', n, flush=True); continue
            # identify source point
            l0, i0, j0, d0 = path[0]
            sp = None
            for p in pools[c_['pool']]:
                if any(rr_[0] == l0 and rr_[1] == i0 and rr_[2] == j0 and rr_[3] == d0 for rr_ in R[p]): sp = p; break
            cells = np.ascontiguousarray(path[:, 0:3])
            vl_ = [(int(path[k, 1]), int(path[k, 2])) for k in range(1, len(path)) if path[k, 0] != path[k - 1, 0]]
            vias = np.array(vl_, np.int64).reshape(-1, 2)
            route[cid] = (sp, cells, vias, float(cost)); stampL(occ, cells, offs, 1.0); stampV(occ, vias, voffs_st, 1.0); used.setdefault(sp, set()).add(cid)
            if time.time() - T0 > a.budget: break
        lastfail = failset
        bad = conflicts()
        for cid in bad:
            sp, cells, vias, cst = route[cid]
            sel = occ[cells[:, 0], cells[:, 2], cells[:, 1]] > 1
            hist[cells[sel, 0], cells[sel, 2], cells[sel, 1]] += hfac
        for sp, s in used.items():
            if len(s) > 1: srch[sp] = srch.get(sp, 0.0) + 2.0
        nsrc = sum(1 for s in used.values() if len(s) > 1)
        print('it', it, 'pres %.2f' % pres, 'routed', len(route), 'vias', sum(len(v[2]) for v in route.values()), 'fail', nfail, 'conflict nets', len(bad), 'src clashes', nsrc, '%.0fs' % (time.time() - T0), flush=True)
        dump(it)
        if not bad and len(route) == len(conns): print('CONVERGED'); break
        todo = sorted(bad | {c_['id'] for c_ in conns if c_['id'] not in route}, key=lambda k: -route[k][3] if k in route else -1e9)
        if time.time() - T0 > a.budget: print('budget'); break

if __name__ == '__main__':
    main()
