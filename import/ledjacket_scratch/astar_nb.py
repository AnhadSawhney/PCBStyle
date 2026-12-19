"""numba octilinear A* kernel shared by the routers.
astar(blk[NY,NX] bool, cost[NY,NX] float32, src int64[n,2] (i,j), sdir int (-1 any), goalmask bool[NY,NX],
      goals int64[m,2], turn float) -> (path int64[k,3] (i,j,d) or empty, total cost)"""
import numpy as np, numba as nb, heapq, math

SQ2 = math.sqrt(2.0)
DX = np.array([1, 1, 0, -1, -1, -1, 0, 1], np.int64)
DY = np.array([0, 1, 1, 1, 0, -1, -1, -1], np.int64)

@nb.njit(cache=True)
def _h(i, j, goals):
    best = 1e18
    for k in range(goals.shape[0]):
        dx = abs(goals[k, 0] - i); dy = abs(goals[k, 1] - j)
        v = max(dx, dy) + (1.4142135623730951 - 1.0) * min(dx, dy)
        if v < best: best = v
    return best

@nb.njit(cache=True)
def astar(blk, cost, src, sdir, goalmask, goals, turn, maxexp):
    NY, NX = blk.shape
    G = np.full(NY * NX * 8, 1e30, np.float64)
    P = np.full(NY * NX * 8, -1, np.int64)
    heap = [(0.0, 0.0, np.int64(0))]; heap.pop()
    for s in range(src.shape[0]):
        i = src[s, 0]; j = src[s, 1]
        for d in range(8):
            if sdir >= 0 and d != sdir: continue
            idx = (j * NX + i) * 8 + d
            G[idx] = 0.0
            heapq.heappush(heap, (_h(i, j, goals), 0.0, np.int64(idx)))
    n = 0
    while len(heap) > 0:
        f, g, idx = heapq.heappop(heap)
        if g > G[idx]: continue
        d = idx % 8; cell = idx // 8; i = cell % NX; j = cell // NX
        if goalmask[j, i]:
            L = 0; t = idx
            while t >= 0: L += 1; t = P[t]
            out = np.empty((L, 3), np.int64); t = idx; k = L - 1
            while t >= 0:
                c2 = t // 8; out[k, 0] = c2 % NX; out[k, 1] = c2 // NX; out[k, 2] = t % 8; k -= 1; t = P[t]
            return out, g
        n += 1
        if n > maxexp: break
        for dd in (0, 1, -1):
            nd = (d + dd) % 8
            ni = i + DX[nd]; nj = j + DY[nd]
            if ni < 0 or nj < 0 or ni >= NX or nj >= NY: continue
            if blk[nj, ni]: continue
            if nd % 2 == 1 and (blk[j, ni] or blk[nj, i]): continue
            step = (1.4142135623730951 if nd % 2 == 1 else 1.0) * cost[nj, ni]
            if dd != 0: step += turn
            ng = g + step; nidx = (nj * NX + ni) * 8 + nd
            if ng < G[nidx]:
                G[nidx] = ng; P[nidx] = idx
                heapq.heappush(heap, (ng + _h(ni, nj, goals), ng, np.int64(nidx)))
    return np.empty((0, 3), np.int64), 0.0
