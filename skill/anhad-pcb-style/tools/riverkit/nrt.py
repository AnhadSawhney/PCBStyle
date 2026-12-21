"""Net-aware waypoint router for one-off nets (chains, trunks, clock trees, single links) on any layer.
Obstacles are counted per physical copper cluster, so a route may touch the copper it belongs to
(the clusters of its own terminals plus earlier new paths of the same net) and nothing else."""
import json, math, numpy as np
from shapely.geometry import Polygon
import rt
from rt import G, stamp_seg, add_seg
from phys import phys


class NR(rt.Router):
    via_d = 0.6; via_drill = 0.3      # size of the vias added with add_via()
    def __init__(self, dump, w=0.25, clr=0.15, edge=0.4, prior=()):
        super().__init__(dump, w=w, clr=clr, edge=edge, terminals=())
        d = self.d
        self.cid = {}
        for k, c in enumerate(phys(d, skip=lambda n: False)):
            for it in c: self.cid[id(it[3])] = k
        self.fixed = {}; self.cnt = {}; self.objs = {}
        self.ctx_cids = set(); self.ctx_net = None
        self.prior = list(prior)      # new paths routed elsewhere (other scripts): dicts layer, net, w, pts
        self.newvias = []             # (x, y, net)

    # ---- geometry of one existing object on a layer, as stamp calls
    def _stamp_obj(self, arr, o, kind, layer, inc):
        infl = self.clr + self.w / 2
        if kind == 'via':
            add_seg(arr, self.x0, self.y0, G, o['x'], o['y'], o['x'], o['y'], o['d'] / 2 + infl, inc)
        elif kind == 'trk':
            add_seg(arr, self.x0, self.y0, G, o['x1'], o['y1'], o['x2'], o['y2'], o['w'] / 2 + infl, inc)
        else:
            polys = o['poly'].get(layer) or (list(o['poly'].values())[0] if (o['pth'] and o['poly']) else [])
            if not polys:
                r = max(o['size']) / 2
                add_seg(arr, self.x0, self.y0, G, o['x'], o['y'], o['x'], o['y'], r + infl, inc); return
            pts = polys[0]
            m = self._poly_mask(Polygon(pts))
            tmp = np.zeros((self.NY, self.NX), np.bool_)
            for a, b in zip(pts, pts[1:] + pts[:1]): stamp_seg(tmp, self.x0, self.y0, G, a[0], a[1], b[0], b[1], infl, True)
            arr += ((m | tmp).astype(np.int16) * inc)

    def build_layer(self, layer):
        if layer in self.fixed: return
        d = self.d
        fixed = ~self._poly_mask(self.board)
        self.nonboard = fixed.copy()
        er = self.edge + self.w / 2
        for e in d['edges']: stamp_seg(fixed, self.x0, self.y0, G, e[0], e[1], e[2], e[3], er, True)
        cnt = np.zeros((self.NY, self.NX), np.int16); objs = []
        for v in d['vias']: objs.append(('via', v))
        for t in d['tracks']:
            if t['layer'] == layer: objs.append(('trk', t))
        for p in d['pads']:
            if p['npth']:
                r = max(p['drill']) / 2
                stamp_seg(fixed, self.x0, self.y0, G, p['x'], p['y'], p['x'], p['y'], r + 0.25 + self.w / 2, True); continue
            if p['poly'].get(layer) or p['pth']: objs.append(('pad', p))
        for kind, o in objs: self._stamp_obj(cnt, o, kind, layer, 1)
        for (lay, ax, ay, bx, by, r) in self.extra_obs:
            if lay in ('*', layer): stamp_seg(fixed, self.x0, self.y0, G, ax, ay, bx, by, r + self.clr + self.w / 2, True)
        self.fixed[layer] = fixed; self.cnt[layer] = cnt; self.objs[layer] = objs
        self.base[layer] = fixed | (cnt > 0)
        self.tcnt[layer] = np.zeros((self.NY, self.NX), np.int16)
        self.routed[layer] = np.zeros((self.NY, self.NX), np.bool_)
        self.rcnt[layer] = np.zeros((self.NY, self.NX), np.int16)
        self.hug[layer] = np.zeros((self.NY, self.NX), np.bool_)
        for p in self.prior:
            if p['layer'] == layer: self._stamp_path(self.rcnt[layer], p, 1)
        for (x, y, net) in self.newvias: add_seg(self.rcnt[layer], self.x0, self.y0, G, x, y, x, y, self.via_d / 2 + self.clr + self.w / 2, 1)
        self.routed[layer] = self.rcnt[layer] > 0

    def _stamp_path(self, arr, p, inc):
        r = p['w'] / 2 + self.clr + self.w / 2
        tmp = np.zeros((self.NY, self.NX), np.bool_)
        for a, b in zip(p['pts'], p['pts'][1:]): stamp_seg(tmp, self.x0, self.y0, G, a[0], a[1], b[0], b[1], r, True)
        arr += tmp.astype(np.int16) * inc

    def blocked(self, layer, own_pts):
        self.build_layer(layer)
        own = np.zeros((self.NY, self.NX), np.int16)
        for kind, o in self.objs[layer]:
            if self.cid.get(id(o)) in self.ctx_cids: self._stamp_obj(own, o, kind, layer, 1)
        ownr = np.zeros((self.NY, self.NX), np.int16)
        for p in self.new_paths + self.prior:
            if p['layer'] == layer and p['net'] == self.ctx_net: self._stamp_path(ownr, p, 1)
        for (x, y, net) in self.newvias:
            if net == self.ctx_net: add_seg(ownr, self.x0, self.y0, G, x, y, x, y, self.via_d / 2 + self.clr + self.w / 2, 1)
        return self.fixed[layer] | ((self.cnt[layer] - own) > 0) | ((self.rcnt[layer] - ownr) > 0)

    def add_via(self, x, y, net):
        self.newvias.append((x, y, net))
        for layer in self.rcnt: add_seg(self.rcnt[layer], self.x0, self.y0, G, x, y, x, y, self.via_d / 2 + self.clr + self.w / 2, 1); self.routed[layer] = self.rcnt[layer] > 0

    def cid_at(self, pt, layer=None, tol=0.05):
        best = None
        for v in self.d['vias']:
            if abs(v['x'] - pt[0]) <= tol and abs(v['y'] - pt[1]) <= tol: return self.cid[id(v)]
        for p in self.d['pads']:
            if abs(p['x'] - pt[0]) <= tol and abs(p['y'] - pt[1]) <= tol and (layer is None or p['pth'] or p['poly'].get(layer)): return self.cid[id(p)]
        for t in self.d['tracks']:
            if layer is not None and t['layer'] != layer: continue
            for q in ((t['x1'], t['y1']), (t['x2'], t['y2'])):
                if abs(q[0] - pt[0]) <= tol and abs(q[1] - pt[1]) <= tol: return self.cid[id(t)]
        return best

    def _straight(self, a, b, blk):
        dx, dy = b[0] - a[0], b[1] - a[1]
        if not (abs(dx) < 1e-9 or abs(dy) < 1e-9 or abs(abs(dx) - abs(dy)) < 1e-9): return None
        n = max(1, int(round(max(abs(dx), abs(dy)) / G)))
        for k in range(n + 1):
            i, j = self.ij((a[0] + dx * k / n, a[1] + dy * k / n))
            if blk[j, i]: return (round(a[0] + dx * k / n, 2), round(a[1] + dy * k / n, 2))
        return True

    def wp(self, layer, net, pts, own=(), w=None, kappa=0.8, dmax=1.5, turn=6.0, hug=True, allow=None, tag='', force=False, strict=True):
        """Route net through waypoints: each entry a point (x, y) or a box (x0, y0, x1, y1) = 'any free cell inside'.
        Consecutive octilinear points are joined by a straight segment when it is free (exact geometry). A blocked straight
        leg FAILS (strict=True, the default): fix the waypoint, do not loosen the search. strict=False lets A* detour (lines
        wander; avoid). force=True takes the straight legs unchecked (measure the clearance yourself and note it).
        Non-octilinear legs and legs to a box are searched with A*.
        own: extra points whose copper clusters belong to this net. Returns the committed point list (or None)."""
        self.build_layer(layer)
        self.ctx_net = net
        self.ctx_cids = {self.cid_at(p, layer) for p in list(own) + [q for q in pts if len(q) == 2]} - {None}
        cur = tuple(pts[0]); out = [cur]; sd = None
        wall = self.hug[layer] if (hug and self.hug[layer].any()) else None
        blk0 = None
        for k, tgt in enumerate(pts[1:]):
            if len(tgt) == 2:
                if blk0 is None:
                    blk0 = self.blocked(layer, [])
                    for q in pts:
                        if len(q) == 2 and self.cid_at(q, layer) is not None:
                            i, j = self.ij(q); blk0[j, i] = False
                st = True if force else self._straight(cur, tuple(tgt), blk0)
                if st is True:
                    out.append(tuple(tgt)); cur = tuple(tgt); sd = None; continue
                if st is not None and strict:
                    print('  !! %s %s leg %d straight %s -> %s blocked at %s' % (tag, net, k, cur, tgt, st), flush=True); return None
            if len(tgt) == 2: res = self.route(layer, [cur], [tuple(tgt)], wall=wall, kappa=kappa, dmax=dmax, turn=turn, allow=allow, sdirs=sd)
            else: res = self.route(layer, [cur], [], wall=wall, kappa=kappa, dmax=dmax, turn=turn, allow=allow, sdirs=sd, goalmask=rt.box_mask(self, [tgt]))
            if res is None and sd is not None:
                if len(tgt) == 2: res = self.route(layer, [cur], [tuple(tgt)], wall=wall, kappa=kappa, dmax=dmax, turn=turn, allow=allow)
                else: res = self.route(layer, [cur], [], wall=wall, kappa=kappa, dmax=dmax, turn=turn, allow=allow, goalmask=rt.box_mask(self, [tgt]))
            if res is None:
                bl = self.blocked(layer, [cur]); i, j = self.ij(cur)
                tb = None
                if len(tgt) == 2: ti, tj = self.ij(tgt); tb = bool(bl[tj, ti])
                print('  !! %s %s leg %d FAILED %s -> %s  (src blocked %s, tgt blocked %s)' % (tag, net, k, cur, tgt, bool(bl[j, i]), tb), flush=True); return None
            seg = res[0]
            out = out[:-1] + [tuple(q) for q in seg] if (abs(out[-1][0] - seg[0][0]) < 1e-6 and abs(out[-1][1] - seg[0][1]) < 1e-6) else out + [tuple(q) for q in seg]
            cur = out[-1]
            a, b = out[-2], out[-1]
            dx = (b[0] > a[0] + 1e-9) - (b[0] < a[0] - 1e-9); dy = (b[1] > a[1] + 1e-9) - (b[1] < a[1] - 1e-9)
            dd = [(1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0), (-1, -1), (0, -1), (1, -1)].index((dx, dy))
            sd = [dd, (dd + 1) % 8, (dd - 1) % 8]
        # merge collinear
        m = [out[0]]
        for q in out[1:]:
            if len(m) >= 2:
                a, b = m[-2], m[-1]
                if abs((b[0] - a[0]) * (q[1] - b[1]) - (b[1] - a[1]) * (q[0] - b[0])) < 1e-9: m[-1] = q; continue
            if q != m[-1]: m.append(q)
        self.commit(layer, net, m, w=w, hug=hug)
        L = sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(m, m[1:]))
        print('  %s %s %s %d pts %.1f mm' % (tag, layer, net, len(m), L), flush=True)
        return m

    def save(self, fn):
        json.dump({'paths': [{k: v for k, v in p.items() if k != '_hug'} for p in self.new_paths],
                   'vias': [{'at': [x, y], 'net': n, 'd': self.via_d, 'drill': self.via_drill} for x, y, n in self.newvias]}, open(fn, 'w'))
