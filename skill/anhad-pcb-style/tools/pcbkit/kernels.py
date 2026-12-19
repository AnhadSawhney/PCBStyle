"""numba kernels for the negotiated octilinear router (ported from LEDJacket scratch pathfinder.py).
search(): multi-source, multi-layer A* over (layer, j, i, dir) states; moves straight/±45°; optional via moves at vsite cells.
stampL/stampV: add/remove a route's halo to the occupancy map."""
import numpy as np, numba as nb, heapq

DX = np.array([1, 1, 0, -1, -1, -1, 0, 1], np.int64)
DY = np.array([0, 1, 1, 1, 0, -1, -1, -1], np.int64)

@nb.njit(cache=True, inline='always')
def _h(hf, use_hf, l, i, j, gi, gj, hw):
    if use_hf:
        return hw * hf[l, j, i]
    dx = abs(gi - i); dy = abs(gj - j)
    return hw * (max(dx, dy) + 0.41421356 * min(dx, dy))


@nb.njit(cache=True)
def search(blk, base, occ, pres, lmul, srcs, scost, goaldir, gi, gj, turn, maxexp, G, P, touched, hw, vsite, vcost, voffs, hf, use_hf, turn90):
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
            heapq.heappush(heap, (g0 + _h(hf, use_hf, l, i, j, gi, gj, hw), g0, np.int64(idx)))
    n = 0; found = -1
    while len(heap) > 0:
        f, g, idx = heapq.heappop(heap)
        if g > G[idx] + 1e-3: continue
        d = idx % 8; cell = idx // 8; i = cell % NX; r = cell // NX; j = r % NY; l = r // NY
        if (goaldir[l, j, i] >> d) & 1:
            found = idx; break
        n += 1
        if n > maxexp or nt > touched.shape[0] - 8: break
        for dd in (0, 1, -1, 2, -2):
            if (dd == 2 or dd == -2) and turn90 <= 0: continue
            nd = (d + dd) % 8
            ni = i + DX[nd]; nj = j + DY[nd]
            if ni < 0 or nj < 0 or ni >= NX or nj >= NY: continue
            if blk[l, nj, ni]: continue
            if nd % 2 == 1 and (blk[l, j, ni] or blk[l, nj, i]): continue
            c = base[l, nj, ni] * (1.0 + pres * occ[l, nj, ni]) * lmul[l]
            step = (1.41421356 if nd % 2 == 1 else 1.0) * c
            if dd == 1 or dd == -1: step += turn
            elif dd != 0: step += turn90
            ng = g + step; nidx = ((l * NY + nj) * NX + ni) * 8 + nd
            if ng < G[nidx]:
                if G[nidx] > 1e29: touched[nt] = nidx; nt += 1
                G[nidx] = ng; P[nidx] = idx
                hh = _h(hf, use_hf, l, ni, nj, gi, gj, hw)
                if hh < 1e20: heapq.heappush(heap, (ng + hh, ng, np.int64(nidx)))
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
                    hh = _h(hf, use_hf, l2, i, j, gi, gj, hw)
                    if hh < 1e20: heapq.heappush(heap, (ng + hh, ng, np.int64(nidx)))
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
