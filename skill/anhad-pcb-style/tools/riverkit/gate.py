"""Gate-ordered river routing: sources escape to a gate line in whatever order is natural (stage 1); the order along
the gate then fixes which destination each line gets (planar nesting), and lines are completed outermost-first (stage 2)."""
import json, time, math, numpy as np
from scipy import ndimage
import rt

def seg_mask(R, a, b):
    m = np.zeros((R.NY, R.NX), np.bool_)
    (i0, j0), (i1, j1) = R.ij(a), R.ij(b)
    n = max(abs(i1 - i0), abs(j1 - j0))
    for k in range(n + 1):
        m[j0 + round((j1 - j0) * k / n), i0 + round((i1 - i0) * k / n)] = True
    return m

def _labels_near(R, lab, p, r=15):
    i, j = R.ij(p)
    sub = lab[j - r:j + r + 1, i - r:i + r + 1]
    yy, xx = np.ogrid[-r:r + 1, -r:r + 1]; ring = (xx * xx + yy * yy <= r * r) & (xx * xx + yy * yy >= 121)
    return set(np.unique(sub[ring]).tolist()) - {0}

def escape(R, layer, srcs, gate, allow, net, log=print, turn=10.0, tries=60, gmask=None):
    """route every source to the gate; returns list of dict(src, pi) ordered along the gate (a->b)"""
    gm = gmask if gmask is not None else seg_mask(R, gate[0], gate[1])
    gx = (gate[0][0] + gate[1][0]) / 2; gy = (gate[0][1] + gate[1][1]) / 2
    horiz = abs(gate[1][0] - gate[0][0]) > abs(gate[1][1] - gate[0][1])
    order = sorted(srcs, key=lambda s: abs(s[1] - gy) if horiz else abs(s[0] - gx))
    for attempt in range(tries):
        done = []; bad = None
        for s in order:
            res = R.route(layer, [s], [], allow=allow, turn=turn, goalmask=gm)
            if res is None: bad = s; break
            pts = res[0]
            pi = R.commit(layer, net, pts, hug=False)
            done.append({'src': s, 'end': pts[-1], 'pts': pts})
            # are the others still able to reach the gate?
            blk = R.base[layer] | (R.tcnt[layer] > 0) | R.routed[layer] | ~allow
            lab, n = ndimage.label(~blk)
            gl = set(np.unique(lab[gm]).tolist()) - {0}
            rest = [q for q in order if q not in [x['src'] for x in done]]
            stuck = [q for q in rest if not (_labels_near(R, lab, q) & gl)]
            if stuck: bad = stuck[0]; break
        if bad is None: break
        log('  escape attempt %d: %s stranded -> moved to front' % (attempt, bad))
        for _ in done: R.uncommit()
        order = [bad] + [q for q in order if q != bad]
    else:
        raise RuntimeError('escape failed')
    key = (lambda e: e['end'][0]) if horiz else (lambda e: e['end'][1])
    done.sort(key=key)
    return done

def _find(R, pts):
    for i, p in enumerate(R.new_paths):
        if p['pts'] == [list(q) for q in pts]: return i
    raise KeyError

def _lastdir(pts):
    a, b = pts[-2], pts[-1]
    dx, dy = b[0] - a[0], b[1] - a[1]
    return round(math.atan2(dy, dx) / (math.pi / 4)) % 8

def _merge(a, b):
    pts = [tuple(p) for p in a] + [tuple(p) for p in b[1:]]
    out = [pts[0]]
    for k in range(1, len(pts) - 1):
        d1 = rt._dir(out[-1], pts[k]); d2 = rt._dir(pts[k], pts[k + 1])
        if abs(d1[0] - d2[0]) > 1e-6 or abs(d1[1] - d2[1]) > 1e-6: out.append(pts[k])
    out.append(pts[-1])
    return out

def lattice_gate(R, layer, y, intervals, pitch=8):
    """goal cells on the line y inside the given x-intervals: every `pitch`-th cell of each free run"""
    blk = R.base[layer] | (R.tcnt[layer] > 0)
    gm = np.zeros((R.NY, R.NX), np.bool_)
    j = R.ij((0, y))[1]
    for xa, xb in intervals:
        i0 = R.ij((xa, y))[0]; i1 = R.ij((xb, y))[0]
        run = None
        for i in range(i0, i1 + 2):
            free = i <= i1 and not blk[j, i]
            if free and run is None: run = i
            if not free and run is not None:
                for k in range(run, i, pitch): gm[j, k] = True
                run = None
    return gm

def complete(R, layer, esc, seq, split, cellvias, allow, net, per=2, mode='outer', hug_ext=True, kappa=3.0, dmax=10.0, turn=20.0, log=print, tag='', only=None, counts=None, hug_edges=False):
    """esc: gate-ordered escapes; seq: cell ids in gate order (each takes counts[i] lines, default `per`);
    split: number of seq entries fanning toward the gate start.
    mode 'outer': entries next to the split first (lines hug the outer wall and nest inward);
    mode 'inner': entries at the gate ends first (lines hug each other from the inside out).
    only: restrict to these cell ids (others keep their escape stubs for a later call)."""
    counts = counts or [per] * len(seq)
    assert len(esc) == sum(counts), (len(esc), sum(counts))
    off = [sum(counts[:k]) for k in range(len(seq))]
    left = list(range(split))[::-1]; right = list(range(split, len(seq)))
    order = []
    while left or right:
        if left: order.append((left.pop(0), 'L'))
        if right: order.append((right.pop(0), 'R'))
    if mode == 'inner': order = order[::-1]
    assign = []
    def run(e, via):
        R.uncommit(_find(R, e['pts']))
        wall = R.wall_mask(layer, hug_only=True) if hug_ext else R.hug[layer]
        if hug_edges: wall = wall | R.nonboard
        if not wall.any(): wall = None
        res = R.route(layer, [e['end']], [via], wall=wall, allow=allow, kappa=kappa, dmax=dmax, turn=turn, sdirs=[_lastdir(e['pts'])])
        if res is None:
            R.commit(layer, net, e['pts'], hug=False); return None
        full = _merge(e['pts'], res[0])
        R.commit(layer, net, full, hug=True)
        return res[3], full
    def undo(e, full):
        R.uncommit(_find(R, full)); R.commit(layer, net, e['pts'], hug=False)
    for ci, side in order:
        cid = seq[ci]; v = list(cellvias[cid]); t0 = time.time()
        if only is not None and cid not in only: continue
        if counts[ci] == 1:
            e = esc[off[ci]]; best = None
            for va in v:
                r = run(e, va)
                if r is None: continue
                if best is None or r[0] < best[0]: best = (r[0], va, r[1])
                undo(e, r[1])
            if best is None:
                log('%s %s FAILED' % (tag, cid)); assign.append({'cell': cid, 'failed': True, 'src': list(e['src'])}); continue
            R.uncommit(_find(R, e['pts'])); R.commit(layer, net, best[2], hug=True)
            assign.append({'cell': cid, 'src': list(e['src']), 'dst': list(best[1]), 'layer': layer, 'pts': [list(p) for p in best[2]]})
            log('%s %s: %s->%s len %.1f %.0fs' % (tag, cid, e['src'], best[1], best[0], time.time() - t0)); continue
        a, b = esc[off[ci]], esc[off[ci] + 1]
        eo, ei = (b, a) if side == 'L' else (a, b)
        firsts = [(eo, ei), (ei, eo)] if mode == 'outer' else [(ei, eo), (eo, ei)]
        best = None
        for e1, e2 in firsts:
            for va, vb in ((v[0], v[1]), (v[1], v[0])):
                r1 = run(e1, va)
                if r1 is None: continue
                r2 = run(e2, vb)
                if r2 is None: undo(e1, r1[1]); continue
                tot = r1[0] + r2[0]
                if best is None or tot < best[0]: best = (tot, e1, e2, va, vb, r1[1], r2[1])
                undo(e2, r2[1]); undo(e1, r1[1])
            if best is not None: break
        if best is None:
            log('%s %s FAILED' % (tag, cid)); assign.append({'cell': cid, 'failed': True, 'src': [list(eo['src']), list(ei['src'])]}); continue
        tot, e1, e2, va, vb, f1, f2 = best
        R.uncommit(_find(R, e1['pts'])); R.commit(layer, net, f1, hug=True)
        R.uncommit(_find(R, e2['pts'])); R.commit(layer, net, f2, hug=True)
        assign.append({'cell': cid, 'src': list(e1['src']), 'dst': list(va), 'layer': layer, 'pts': [list(p) for p in f1]})
        assign.append({'cell': cid, 'src': list(e2['src']), 'dst': list(vb), 'layer': layer, 'pts': [list(p) for p in f2]})
        log('%s %s: %s->%s, %s->%s  len %.1f %.0fs' % (tag, cid, e1['src'], va, e2['src'], vb, tot, time.time() - t0))
    return assign


def escape_pf(R, layer, srcs, gmask, allow, net, log=print, turn=8.0, iters=80, horiz=True, dbg=None, allow_of=None, goal_of=None):
    """negotiated-congestion escape: every source reaches its own gate slot; conflicts are priced, not forbidden,
    and prices grow until all paths are mutually legal. allow_of(src) -> per-source allow mask (topology doors).
    Returns gate-ordered escapes (committed, hug=False)."""
    r = R.w / 2 + R.clr + R.w / 2
    K = np.zeros((R.NY, R.NX), np.int16)          # keep-out stamps of all current paths
    hist = np.zeros((R.NY, R.NX), np.float32)
    paths = {s: None for s in srcs}
    def stamp(pts, inc):
        tmp = np.zeros((R.NY, R.NX), np.bool_)
        for a, b in zip(pts, pts[1:]): rt.stamp_seg(tmp, R.x0, R.y0, rt.G, a[0], a[1], b[0], b[1], r, True)
        K[tmp] += inc
    def centre(pts):
        tmp = np.zeros((R.NY, R.NX), np.bool_)
        for a, b in zip(pts, pts[1:]): rt.stamp_seg(tmp, R.x0, R.y0, rt.G, a[0], a[1], b[0], b[1], 0.03, True)
        return tmp
    pres = 1.0; order = list(srcs)
    for it in range(iters):
        for s in order:
            if paths[s] is not None: stamp(paths[s], -1)
            ce = ((1.0 + hist) * (1.0 + pres * (K > 0))).astype(np.float32)
            al = allow_of(s) if allow_of else allow
            res = R.route(layer, [s], [], allow=al, turn=turn, goalmask=(goal_of(s) if goal_of else gmask), cost_extra=ce, dejog=False)
            if res is None: raise RuntimeError('no path at all for %s' % (s,))
            paths[s] = res[0]; stamp(paths[s], +1)
        nconf = 0; bad = []
        for s in order:
            stamp(paths[s], -1)
            c = centre(paths[s]) & (K > 0)
            if int(c.sum()): nconf += 1; hist[c] += 0.3; bad.append(s)
            stamp(paths[s], +1)
        log('  pf iter %d: %d conflicting, pres %.1f' % (it, nconf, pres))
        if dbg: json.dump({'paths': [{'layer': layer, 'net': 'X', 'w': R.w, 'pts': [list(q) for q in paths[s]]} for s in order], 'bad': [list(b) for b in bad]}, open(dbg, 'w'))
        if nconf == 0: break
        if nconf <= 8 and it >= 6:
            # legalise: rip the clashing few and put them back one by one against hard obstacles, trying a few orders
            import itertools
            keep = {s: paths[s] for s in bad}
            for s in bad: stamp(paths[s], -1)
            ok = False
            orders = [bad, bad[::-1]] + [list(p) for p in itertools.islice(itertools.permutations(bad), 2, 8)]
            for od in orders:
                done_l = []
                for s in od:
                    al = (allow_of(s) if allow_of else allow) & ~(K > 0)
                    res = R.route(layer, [s], [], allow=al, turn=turn, goalmask=(goal_of(s) if goal_of else gmask), dejog=False)
                    if res is None: break
                    paths[s] = res[0]; stamp(paths[s], +1); done_l.append(s)
                if len(done_l) == len(od): ok = True; break
                for s in done_l: stamp(paths[s], -1)
            if ok:
                log('  legalised %d clashing paths' % len(bad)); break
            for s in bad: paths[s] = keep[s]; stamp(paths[s], +1)
        pres = min(pres * 1.3, 80.0)
        order = bad + [s for s in order if s not in bad]
    else:
        raise RuntimeError('escape_pf did not converge')
    done = []
    for s in srcs:
        R.commit(layer, net, paths[s], hug=False)
        done.append({'src': s, 'end': paths[s][-1], 'pts': paths[s]})
    done.sort(key=(lambda e: e['end'][0]) if horiz else (lambda e: e['end'][1]))
    return done
