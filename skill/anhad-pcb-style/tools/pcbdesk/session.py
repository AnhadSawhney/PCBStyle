"""Session = the verbs an agent uses. Every verb changes the in-memory board only; run() wraps a batch of verbs in one transaction:
rule check -> reject or keep, style notes, fill estimate, connectivity change, one before/after image, one short report."""
import fnmatch, io as sio, json, math, os, re, time, traceback, contextlib, threading
import numpy as np, shapely
from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import unary_union
from . import model, rules, check, fill, route, view, kicad, io as bio
from .geo import *                                                            # noqa: F401,F403
from .geo import rot as rotv
LADDER = (.15, .2, .25, .3, .35, .4, .45, .5, .6, .8, 1.0, 1.15, 1.25, 1.5, 2.0)


HIDDEN = ('run', 'env', 'row', 'it', 'lay', 'ids', 'pt', 'nets_', 'lay_path', 'zpoly', 'corners', 'vtext', 'netof', 'obj', 'unsaved', 'out_heading', 'parallel')


class Reject(Exception): pass


def f2(p): return '%.2f,%.2f' % (p[0], p[1])
def ln(v): return ('%.3f' % v).rstrip('0').rstrip('.')


class Session:
    def __init__(S, path):
        t = time.time(); S.path = os.path.abspath(path); S.B = model.Board(S.path); S.R = rules.Rules(S.B); S.W = kicad.Worker(S.B); S.hist = []; S.redo_ = []; S.n = 0; S.cells = {}; S.tags = {}
        S.dir = kicad.boarddir(S.path); os.makedirs(S.dir, exist_ok=True); S.base = {check.key(v): v for v in check.check(S.B, S.R) + check.courtyards(S.B)}; S.known = dict(S.base)
        S.stale = set(); S.defaults = dict(w=.25, gap=None, dia=.6, drill=.3); S.last = None; S.drcbase = None; S.mtime = os.path.getmtime(S.path); S._cl = {}
        S.hello = 'open %s: %d layers, %d footprints, %d tracks, %d vias, %d zones, %d rules, %d known rule errors (%.1f s)' % (os.path.basename(path), len(S.B.cu), len(S.B.fps), len(S.B.of('T')), len(S.B.of('V')), len(S.B.of('Z')), len(S.R.rules), len(S.base), time.time() - t)
        for w in S.R.warn + S.B.warn: S.hello += '\nWARNING ' + w

    # ================================================================ references
    def it(S, i):
        """item from an id; unique prefixes are accepted"""
        if isinstance(i, model.Item): return S.B.items[i.id]
        if i in S.B.items: return S.B.items[i]
        m = [k for k in S.B.items if k.startswith(i)]
        if len(m) == 1: return S.B.items[m[0]]
        raise KeyError('no object %s%s' % (i, ' (ambiguous: %s)' % ', '.join(m[:6]) if m else ''))

    def pt(S, p):
        """(x,y) | 'U3.5' | via id | 't12ab:a' / ':b' track end | 'U3' footprint | (ref, dx, dy) offset from any of these"""
        if isinstance(p, str):
            if p[-2:] in (':a', ':b'): return S.it(p[:-2]).d[p[-1]]
            if p in S.B.items: return S.B.items[p].at
            if p in S.B.fps: return (S.B.fps[p].x, S.B.fps[p].y)
            return S.it(p).at
        if isinstance(p, model.Item): return p.at
        if len(p) == 3: q = S.pt(p[0]); return (q[0] + p[1], q[1] + p[2])
        return (float(p[0]), float(p[1]))

    def obj(S, p):
        if isinstance(p, model.Item): return p
        return S.B.items.get(p.split(':')[0]) if isinstance(p, str) else None

    def netof(S, *ps):
        for p in ps:
            o = S.obj(p) if not (isinstance(p, tuple) and len(p) == 3) else S.obj(p[0])
            if o is not None and o.net: return o.net
        raise ValueError('give net=, none of the points names a net')

    def lay(S, L):
        if L is None: return list(S.B.cu)
        if isinstance(L, str): L = L.replace(' ', '').split(',')
        out = [x if x.endswith('.Cu') else x + '.Cu' for x in L]
        for x in out:
            if x not in S.B.cu: raise ValueError('no layer %s (have %s)' % (x, ' '.join(S.B.cu)))
        return out

    def nets_(S, rx):
        """net names from a name, a list, a glob or a regex"""
        if not isinstance(rx, str): return list(rx)
        if rx in S.B.nets: return [rx]
        g = [n for n in S.B.nets if fnmatch.fnmatchcase(n, rx)]
        if not g: g = [n for n in S.B.nets if re.search(rx, n)]
        nat = lambda n: [int(x) if x.isdigit() else x for x in re.split(r'(\d+)', n)]
        return sorted(g, key=nat)

    def ids(S, what):
        """ids from: id, list, glob on ids, dict(net=, layer=, box=, kind='TV')"""
        if isinstance(what, model.Item): return [what.id]
        if isinstance(what, dict):
            bx = box(*what['box']) if what.get('box') else None; nn = set(S.nets_(what['net'])) if what.get('net') else None; L = set(S.lay(what['layer'])) if what.get('layer') else None
            return [i.id for i in S.B.items.values() if i.k in what.get('kind', 'TV') and (nn is None or i.net in nn) and (L is None or (i.k == 'T' and i.layers[0] in L) or (i.k != 'T' and L & set(i.layers)))
                    and (bx is None or bx.contains(Polygon(i.d['outline']) if i.k in 'ZK' else i.core))]
        if isinstance(what, str): return [S.it(what).id]
        return [j for w in what for j in S.ids(w)]

    # ================================================================ queries (short tables)
    def row(S, i):
        d = i.d
        if i.k == 'T': return '%s %s %s w%s %s>%s' % (i.id, i.layers[0][:-3], i.net, ln(d['w']), f2(d['a']), f2(d['b']))
        if i.k == 'V': return '%s via %s %s/%s @%s' % (i.id, i.net, ln(d['dia']), ln(d['drill']), f2(d['at']))
        if i.k == 'P': return '%s pad %s %s %sx%s @%s' % (i.id, i.net or '(no net)', 'all' if len(i.layers) > 2 else ','.join(l[:-3] for l in i.layers), ln(d['size'][0]), ln(d['size'][1]), f2(d['at']))
        if i.k == 'Z': b = Polygon(d['outline']).bounds; return '%s zone %s %s prio%d clr%s min%s R%s %dpts box %s..%s fill %.1fmm2' % (i.id, i.net, ','.join(l[:-3] for l in i.layers), d['prio'], ln(d['clr'] or 0), ln(d['minw']), ln(d['radius'] or 0), len(d['outline']), f2(b[:2]), f2(b[2:]), sum(fill.fillgeom(i, l).area for l in i.layers))
        if i.k == 'K': return '%s keepout %s %s' % (i.id, ','.join(l[:-3] for l in i.layers), ' '.join(k for k, v in d['rules'].items() if v == 'not_allowed'))
        return '%s silk %s %s' % (i.id, d['gt'], repr(d.get('text', '')) if d['gt'] == 'text' else '')

    def _out(S, rows, limit):
        print('\n'.join(rows[:limit]) + ('\n... %d more' % (len(rows) - limit) if len(rows) > limit else '') if rows else '(nothing)')

    def near(S, p, r=1.5, layers=None, limit=20):
        """what is around a point: gap from the point to each object, closest first"""
        q = Point(S.pt(p)); Ls = set(S.lay(layers)); o = []
        for i in S.B.items.values():
            if i.k in 'TVP' and Ls & set(i.layers): d = i.core.distance(q) - i.r
            elif i.k in 'ZK' and Ls & set(i.layers): d = Polygon(i.d['outline']).distance(q) if i.k == 'K' else min([fill.fillgeom(i, l).distance(q) for l in i.layers if l in Ls and i.d['fills'].get(l)] or [9e9])
            else: continue
            if d <= r: o.append((max(d, 0), i))
        zz = {}
        for d, i in o:                                                        # pours are one line, not one each
            if i.k == 'Z' and d == 0: zz.setdefault(i.net, []).append('%s(%s)' % (i.id, '/'.join(l[:-3] for l in i.layers if l in Ls)))
        o = [t for t in o if t[1].k != 'Z' or t[0] > 0]; o.sort(key=lambda t: (t[0], t[1].id))
        if zz: print('in fill of: ' + '; '.join('%s %s' % (n, ' '.join(v)) for n, v in zz.items()))
        S._out(['%.2f  %s' % (d, S.row(i)) for d, i in o], limit)

    def region(S, x0, y0, x1, y1, layers=None, kinds='TVPZ', nets=None, limit=60):
        b = box(x0, y0, x1, y1); Ls = set(S.lay(layers)); nn = set(S.nets_(nets)) if nets else None
        S._out([S.row(i) for i in sorted(S.B.items.values(), key=lambda i: ('PVTZKG'.index(i.k), i.net, i.id)) if i.k in kinds and Ls & set(i.layers) and (nn is None or i.net in nn) and (Polygon(i.d['outline']) if i.k in 'ZK' else i.core).intersects(b)], limit)

    def fp(S, ref):
        """footprint and its pins, one line per net"""
        f = S.B.fps[ref]; d = {}
        for p in f.pads: i = S.B.items[p]; d.setdefault(i.net or '-', []).append('%s@%s' % (i.d['num'], f2(i.at)))
        print('%s %s %s @%.3f,%.3f rot%g %s' % (ref, f.value, f.lib.split(':')[-1], f.x, f.y, f.rot, f.layer)); print('\n'.join('  %s: %s' % (n, ' '.join(v[:8]) + (' +%d' % (len(v) - 8) if len(v) > 8 else '')) for n, v in d.items()))

    def net(S, name):
        """length, vias, widths per layer and the unconnected islands of a net"""
        for n in S.nets_(name):
            I = S.B.bynet(n); T = [i for i in I if i.k == 'T']; o = {}
            for t in T: e = o.setdefault(t.layers[0][:-3], [0, set()]); e[0] += dist(t.d['a'], t.d['b']); e[1].add(t.d['w'])
            C = S.clusters(n); print('%s [%s] %d pads %d vias %d zones | %s | %s' % (n, S.R.netclass(n), sum(i.k == 'P' for i in I), sum(i.k == 'V' for i in I), sum(i.k == 'Z' for i in I), ' '.join('%s %.1fmm w%s' % (l, v[0], '/'.join(map(ln, sorted(v[1])))) for l, v in o.items()) or 'no tracks',
                  'connected' if len(C) < 2 else 'OPEN: %d islands: %s' % (len(C), ' | '.join(','.join([i for i in c if '.' in i][:4]) for c in C[:6]))))

    def nets(S, rx='.'): print(' '.join(S.nets_(rx)) or '(none)')
    def find(S, rx): print(' '.join(sorted(r for r, f in S.B.fps.items() if re.search(rx, r) or re.search(rx, f.value))) or '(none)')
    def show(S, *what): S._out([S.row(S.B.items[i]) for i in S.ids(list(what))], 80)

    def room(S, p, net='', layer='F.Cu'):
        """largest legal round copper of `net` at a point on one layer, and what stops it"""
        q = Point(S.pt(p)); L = S.lay(layer)[0]; o = S.obj(p); net = net or (o.net if o is not None else ''); me = model.track('?', '?', net, L, (0, 0), (0, 0), .25); its, c, r, t = S.B.idx(L); best = (S.B.edge.distance(q) - S.R.get('edge_clearance', me, None, L)[0], 'board edge')
        for j in t.query(q.buffer(8)):
            i = its[j]
            if i.net == net and net: continue
            x = c[j].distance(q) - r[j] - S.R.clr(me, i, L)
            if x < best[0]: best = (x, S.row(i))
        w = 2 * best[0]; v = route.via_block(S.B, S.R, net, (q.x, q.y)); print('%s at %s: max width %.2f, limited by %s; 0.6/0.3 via %s' % (L, f2((q.x, q.y)), max(w, 0), best[1], 'fits' if v is None else 'blocked by %s (gap %s need %s)' % v))
        return max(w, 0)

    def spots(S, net, p, r=5, n=6, dia=None, g=.1):
        """nearest legal via sites for a net around a point"""
        c = S.pt(p); dia = dia or S.defaults['dia']; R = route.Raster(S.B, S.R, (c[0] - r, c[1] - r, c[0] + r, c[1] + r), S.B.cu[:1], g, (round(c[0] / g) * g, round(c[1] / g) * g)).vias(net, dia, S.defaults['drill']); I = np.argwhere(R.vok); P = [rnd(R.pt(*k)) for k in I]; P = sorted(P, key=lambda q: dist(q, c)); o = []
        for q in P:
            if dist(q, c) > r or len(o) >= n: break
            if all(dist(q, z) > dia for z in o) and route.via_block(S.B, S.R, net, q, dia, S.defaults['drill']) is None: o.append(q)
        print('via sites: ' + ('  '.join('%s (%.1fmm)' % (f2(q), dist(q, c)) for q in o) or 'none within %gmm' % r)); return o

    # ================================================================ connectivity
    def clusters(S, net):
        """electrically joined groups of a net's copper (lists of ids; groups of loose tracks do not count)"""
        I = [i for i in S.B.bynet(net) if i.k in 'TVP' and i.layers or i.k == 'Z' or i.d.get('cu')]; key_ = tuple(sorted((i.id, id(i)) for i in I)); c = S._cl.get(net)
        if c and c[0] == key_: return c[1]
        N = {}; par = []
        def nd(k):
            if k not in N: N[k] = len(par); par.append(len(par))
            return N[k]
        def root(a):
            while par[a] != a: par[a] = par[par[a]]; a = par[a]
            return a
        cop = [i for i in I if i.k != 'Z']
        for i in cop: nd(i.id)
        for L in S.B.cu:
            for a, b in S._links(net, L, [i for i in cop if L in i.layers], [z for z in I if z.k == 'Z' and L in z.layers]): par[root(nd(a))] = root(nd(b))
        G = {}
        for i in cop: G.setdefault(root(N[i.id]), []).append(i.id)
        C = [sorted(v) for v in G.values() if any(S.B.items[i].k in 'PV' for i in v)]; C.sort(key=len, reverse=True); S._cl[net] = (key_, C, I); return C

    def _links(S, net, L, on, zs):
        """what touches what on one layer; remembered until something of this net changes there"""
        if not on: return []
        key_ = tuple(sorted((i.id, id(i)) for i in on + zs)); c = S._cl.get((net, L))
        if c and c[0] == key_: return c[1]
        out = []; fp_ = []; sh = [i.shape(L) for i in on]; g = np.array([s[0] for s in sh], object); r = np.array([s[1] for s in sh]); bx = shapely.box(*(shapely.bounds(g).T + np.array([-r, -r, r, r]))); t = shapely.STRtree(bx); a, b = t.query(bx); k = a < b; a, b = a[k], b[k]
        d = shapely.distance(g[a], g[b]) - r[a] - r[b]; out += [(on[x].id, on[y].id) for x, y in zip(a[d < 1e-3], b[d < 1e-3])]
        for z in zs:
            for n, p in enumerate(fill.polys(fill.fillgeom(z, L))):
                shapely.prepare(p); q = t.query(p)
                if len(q): out += [((z.id, L, n), on[x].id) for x in q[shapely.distance(g[q], p) - r[q] < 1e-3]]
                fp_.append(((z.id, L, n), p))
        if len(fp_) > 1:                                                       # abutting fills of two zones of one net
            t = shapely.STRtree([p for _, p in fp_]); a, b = t.query([p.buffer(.004) for _, p in fp_])
            out += [(fp_[x][0], fp_[y][0]) for x, y in zip(a, b) if x < y and fp_[x][0][0] != fp_[y][0][0] and fp_[x][1].distance(fp_[y][1]) < 3e-3]
        S._cl[(net, L)] = (key_, out, on + zs); return out

    def opens(S, nets=None, quiet=False):
        """unconnected nets of the board (or of the given nets)"""
        o = []
        for n in (S.nets_(nets) if nets else sorted({i.net for i in S.B.of('P') if i.net})):
            if len({i.id for i in S.B.bynet(n) if i.k == 'P'}) < 2: continue
            C = S.clusters(n)
            if len(C) > 1: o.append((n, C))
        if not quiet: S._out(['%s: %d islands: %s' % (n, len(C), ' | '.join(','.join([i for i in c if '.' in i][:3]) for c in C[:5])) for n, C in o] or ['all connected'], 40)
        return [n for n, C in o]

    # ================================================================ draw copper
    def _w(S, w, p, L):
        if w is None: return S.defaults['w']
        if w == 'pad':
            o = S.obj(p); g = min(o.d['size']) if o is not None and o.k == 'P' else .25; return max([x for x in LADDER if x <= g + 1e-6] or [.15])
        return float(w)

    def lay_path(S, net, L, pts, w):
        P = clean(pts); return [S.B.add_track(net, L, a, b, w).id for a, b in zip(P, P[1:])]

    def trace(S, layer, pts, w=None, net=None, leg=.5):
        """one constant-width track through way points (any point form). Missing 45s are added, 90 corners are chamfered by `leg`."""
        L = S.lay(layer)[0]; net = net or S.netof(*pts); return S.lay_path(net, L, complete([S.pt(p) for p in pts], leg), S._w(w, pts[0], L))

    def via(S, p, net=None, dia=None, drill=None):
        q = S.pt(p); return S.B.add_via(net or S.netof(p), q, dia or S.defaults['dia'], drill or S.defaults['drill']).id

    def wire(S, *steps, w=None, net=None, leg=.5):
        """path with layer changes: wire('U3.5', 'F.Cu', (x,y), 'In5', (x2,y2), 'F.Cu', 'U7.2'). A layer name after a point puts a via there."""
        names = set(S.B.cu) | {l[:-3] for l in S.B.cu}; ps = [s for s in steps if not (isinstance(s, str) and s in names)]; net = net or S.netof(*ps); o = S.obj(ps[0]); L = o.layers[0] if o is not None and len(o.layers) == 1 else 'F.Cu'; run = []; out = []; W = S._w(w, ps[0], None)
        for s in steps:
            if isinstance(s, str) and s in names:
                l = S.lay(s)[0]
                if len(run) > 0 and l != L and not (len(run) == 1 and s is steps[1]):
                    if len(run) > 1: out += S.lay_path(net, L, complete(run, leg), W)
                    o = [i for i in S.B.bynet(net) if i.k in 'VP' and len(i.layers) > 1 and dist(i.at, run[-1]) < .01]
                    if not o: out.append(S.via(run[-1], net))
                    run = [run[-1]]
                L = l
            else: run.append(S.pt(s))
        if len(run) > 1: out += S.lay_path(net, L, complete(run, leg), W)
        return out

    def rm(S, *what):
        """delete copper or silk by id / list / dict(net=, layer=, box=, kind=)"""
        I = S.ids(list(what))
        for i in I:
            if S.B.items[i].k == 'P': raise ValueError('pads are not deletable: ' + i)
            if S.B.items[i].d.get('locked'): raise ValueError(i + ' is locked in KiCad')
            S.B.set_(i, None)
        return len(I)

    def set(S, what=(), **kw):
        """change properties: set('t12ab', w=0.35) set(ids, net='GND') set('z3', prio=5, clr=.2, minw=.25, radius=.35, layers='F.Cu')"""
        if not kw: return builtins_set(what)                                  # plain python set() in a script
        for i in S.ids(what):
            o = S.B.items[i]; k = dict(kw)
            if 'layer' in k: k['layers'] = tuple(S.lay(k.pop('layer')))
            elif 'layers' in k: k['layers'] = tuple(S.lay(k['layers']))
            S.B.set_(i, o.but(**k))

    # ================================================================ routing
    def _ends(S, p):
        """(points, layers, headings, stub) of a routing end"""
        o = S.obj(p); q = S.pt(p)
        if o is None: return q, None, None, None
        if o.k == 'P':
            a, b = o.d['size']; hd = st = None
            if max(a, b) > 1.3 * min(a, b) and min(a, b) < 1.2:
                ang = o.d['rot'] + (0 if a > b else 90); u = rotv(1, 0, ang); hd = [u, (-u[0], -u[1])]; e = max(a, b) / 2 + .3; st = ((q[0] - u[0] * e, q[1] - u[1] * e), (q[0] + u[0] * e, q[1] + u[1] * e))
                if not is_octi((0, 0), u): hd = st = None
            return q, set(o.layers), hd, st
        return q, set(o.layers), None, None

    def out_heading(S, p):
        """heading(s) in which a track should leave a pad: long axis, away from its footprint"""
        o = S.obj(p); q, ls, hd, st = S._ends(p)
        if hd is None: return [dir8((math.cos(k * math.pi / 4), math.sin(k * math.pi / 4))) for k in range(8)]
        f = S.B.fps[o.ref]; v = (q[0] - f.x, q[1] - f.y); s = [h for h in hd if h[0] * v[0] + h[1] * v[1] > 1e-6]; return s or hd

    def route(S, a, b=None, layers='F.Cu', w=None, vias=0, margin=6, grid=None, comfort=.1, avoid=2.0, net=None, quiet=False, gaps=None, band=None, turn=6.0, skip=()):
        """autoroute one connection. b=None: to the nearest unconnected copper of the net. vias=0 stays on one layer (each listed layer is tried);
        vias=1.. allows layer changes at a cost. Returns ids; raises with the blocker if there is no way."""
        net = net or S.netof(a, b) if b is not None else net or S.netof(a); Ls = S.lay(layers); W = S._w(w, a, None); qa, la, ha, sa = S._ends(a); dst = []
        if b is None:
            C = S.clusters(net); me = S.obj(a).id; mine = next((c for c in C if me in c), [me])
            for i in S.B.bynet(net):
                if i.id in mine or i.k not in 'TVP': continue
                for q in ([i.d['a'], i.d['b']] if i.k == 'T' else [i.at]): dst += [(l, q) for l in i.layers if l in Ls]
            if not dst: raise Reject('%s has no other copper on %s' % (net, layers))
            dst.sort(key=lambda t: dist(t[1], qa)); dst = [t for t in dst if dist(t[1], qa) < dist(dst[0][1], qa) * 1.5 + 2]; hb = sb = None
        else:
            qb, lb, hb, sb = S._ends(b); dst = [(l, qb) for l in Ls if lb is None or l in lb]
        src = [(l, qa) for l in Ls if la is None or l in la]
        if not src or not dst: raise Reject('%s: an end is not on %s, use vias=1 with more layers' % (net, layers))
        best = None; why = ''
        for m, sh in ((margin, 0), (margin, 1), (margin * 3, 0), (margin * 3, 1)):
            xs = [p[1][0] for p in src + dst]; ys = [p[1][1] for p in src + dst]; bx = (min(xs) - m, min(ys) - m, max(xs) + m, max(ys) + m); g = grid or (.05 if (bx[2] - bx[0]) * (bx[3] - bx[1]) < 1600 / (1 if not vias else len(Ls)) else .1)
            for LL in ([Ls] if vias else [[l] for l in Ls]):
                s0 = [(LL.index(l), p) for l, p in src if l in LL]; d0 = [(LL.index(l), p) for l, p in dst if l in LL]
                if not s0 or not d0: continue
                R = route.Raster(S.B, S.R, bx, LL, g, qa).obstacles(net, W, comfort=comfort, zcost=avoid, gaps=gaps, skip=skip, shrink=sh * g / 2)
                if vias: R.vias(net, S.defaults['dia'], S.defaults['drill'])
                if band is not None: band(R)
                stubs = [(k, *st) for st in (sa, sb) if st for k in range(len(LL))]; rev = [(-h[0], -h[1]) for h in hb] if hb else None; legs = None
                for f in ((1, 4, 12) if vias else (0,)):                      # more vias than allowed: dearer vias
                    vc = f * (3.0 / g) / max(vias, 1); legs = R.search(s0, d0, ha, rev, turn=turn, vcost=vc, stubs=stubs) or (R.search(s0, d0, turn=turn, vcost=vc) if (ha or hb) else None)
                    if not legs or len(legs) - 1 <= vias: break
                if legs and len(legs) - 1 > max(vias, 0): why = 'needs %d vias on %s' % (len(legs) - 1, ','.join(LL)); continue
                if not legs: why = 'no path on %s' % ','.join(LL); continue
                if True:
                    legs = [(l, route.repair(route.Probe(S.B, S.R, net, LL[l], W, gaps=gaps, skip=skip), p)) for l, p in legs]
                    if any(p is None for l, p in legs): why = 'a gap on %s is just too narrow' % ','.join(LL); continue
                c = sum(length(p) for l, p in legs) + 3 * (len(legs) - 1)
                if best is None or c < best[0]: best = (c, [(LL[l], p) for l, p in legs])
            if best: break
        if not best: raise Reject('route %s: %s (w %s, searched %.0f mm around)' % (net, why, ln(W), margin * 3))
        out = []; legs = best[1]
        for k, (l, p) in enumerate(legs):
            pr = route.Probe(S.B, S.R, net, l, W, gaps=gaps, skip=skip); q = [rnd(x) for x in p]; bad = pr.path(q)
            if bad: q = route.repair(pr, q)
            if q is None: raise Reject('route %s: %s is in the way at %s on %s (gap %s, need %s)' % (net, bad[0], f2(bad[3]), l, bad[1], bad[2]))
            if True: q = route.tidy(pr, q, slack=min(comfort, .05) if pr.path(q, min(comfort, .05)) is None else 0)
            out += S.lay_path(net, l, q, W)
            if k: out.append(S.B.add_via(net, q[0], S.defaults['dia'], S.defaults['drill']).id)
        if not quiet: T = [S.B.items[i] for i in out if i[0] == 't']; print('routed %s on %s: %.1f mm, %d segments, %d vias' % (net, '+'.join(dict.fromkeys(l[:-3] for l, p in legs)), sum(dist(t.d['a'], t.d['b']) for t in T), len(T), len(out) - len(T)))
        return out

    def bundle(S, nets, a, b, layer, w=None, gap=None, d0=None, d1=None, through=(), order=None, trunk=None, mode='auto', margin=8, quiet=False):
        """route N nets as one ordered, pitch-preserving bundle on one layer. nets: list/regex. a, b: footprint ref, list of point refs, or {net: point}.
        gap: copper gap between lanes (default: pin pitch - w, at least the rule). through: way points for the centre line, or {net: way points} when the ends are spread out; order: nets from the first laid lane outwards (spread ends).
        trunk: centre line of the whole bundle for spread ends, order = lanes left to right seen from a to b; members join and leave it where they are. d0/d1: leaving headings at a / b."""
        N = S.nets_(nets); L = S.lay(layer)[0]; W = S._w(w, None, L); n = len(N)
        def ends(e):
            if isinstance(e, dict): return [e[x] for x in N]
            if isinstance(e, (list, tuple)): m = {S.netof(x): x for x in e if S.obj(x) is not None}; return [m[x] for x in N]
            o = []
            for x in N:
                c = [i for i in S.B.fps[e].pads if S.B.items[i].net == x]
                if not c: raise ValueError('%s has no pin on %s' % (e, x))
                o.append(c[0])
            return o
        A, Z = ends(a), ends(b); pa, pz = [S.pt(x) for x in A], [S.pt(x) for x in Z]
        for x in A + Z:
            if S.obj(x) is not None and L not in S.obj(x).layers: raise ValueError('%s is not on %s: put its via first (via(), fanout()) and give the via as the end' % (x, L))
        cen = lambda P: (sum(p[0] for p in P) / n, sum(p[1] for p in P) / n); ca, cz = cen(pa), cen(pz); rule = S.R.clr(model.track('?', '?', N[0], L, (0, 0), (1, 1), W), model.track('?', '?', N[-1], L, (0, 0), (1, 1), W), L)
        if gap is None:
            pp = min((dist(pa[i], pa[j]) for i in range(n) for j in range(i)), default=.5); gap = max(rule, min(pp - W, .3)) if pp - W > rule else max(rule, .15)
        gap = max(gap, rule); P = W + gap
        order0 = S.nets_(order) if order else None
        if trunk:
            c = chamfer90(complete([S.pt(p) for p in trunk]), .5 + n * P / 2); o = order0 or N; through = {}
            for k, x in enumerate(o):
                q = offset(c, ((n - 1) / 2 - k) * P)
                if q is None: raise Reject('a trunk bend is too tight for %d lanes' % n)
                through[x] = q
            order0 = o
        if isinstance(through, dict) or order or trunk: mode = 'hug'
        tgt = S.pt(through[0]) if through and mode != 'hug' else cz; tg2 = S.pt(through[-1]) if through and mode != 'hug' else ca
        def heads(E, Q, c, t, d):
            if d is not None: return [dir8(d)]
            h = [tuple(map(tuple, S.out_heading(x))) for x in E]; com = set(h[0]).intersection(*h[1:]) if h else set(); v = unit(c, t); H = sorted(com or [dir8(v)], key=lambda u: -(u[0] * v[0] + u[1] * v[1]))
            ax = max(((unit(Q[i], Q[j]), dist(Q[i], Q[j])) for i in range(n) for j in range(i)), key=lambda t: t[1])[0] if n > 1 else (0, 0)
            return sorted(H, key=lambda u: (abs(u[0] * ax[0] + u[1] * ax[1]) > .8, -(u[0] * v[0] + u[1] * v[1])))[:3]
        base = dict(S.B.tx); own = {i.id for x in N for i in S.B.bynet(x)}; tried = []
        def back():
            for k in list(S.B.tx):
                if k not in base: S.B.set_(k, S.B.tx[k]); del S.B.tx[k]
        def lanes(order, side, cl):
            """offset lanes of a centre line, attach both ends; order = net indices left to right"""
            got = {}
            seq = sorted(range(n), key=lambda k: abs(k - (n - 1) / 2), reverse=True) if side is None else (range(n) if side > 0 else range(n - 1, -1, -1))
            for k in seq:
                i = order[k]; off = offset(cl, ((n - 1) / 2 - k) * P)
                if off is None: return None, 'bend too tight for %d lanes' % n
                pr = route.Probe(S.B, S.R, N[i], L, W, gaps={x: gap for x in N}); q = route.attach(pa[i], H0, off, pr); 
                if q is None: return None, 'pin %s cannot reach its lane' % A[i]
                q = route.attach(pz[i], H1, q[::-1], pr)
                if q is None: return None, 'pin %s cannot reach its lane' % Z[i]
                q = [rnd(x) for x in q[::-1]]; bad = pr.path(q)
                if bad: return None, 'lane %s hits %s (gap %s need %s)' % (N[i], bad[0], bad[1], bad[2])
                got[i] = q; S.lay_path(N[i], L, q, W)
            return got, None
        done = None
        if mode in ('auto', 'comb') and not through and n > 1:
            for gp in dict.fromkeys([gap] + [x for x in (.2, .15, rule) if rule <= x < gap]):
                for less in (0, .2, .3):
                  r, why = route.comb(S.B, S.R, N, pa, pz, L, W, gp, [S._ends(x)[2] or S.out_heading(x) for x in A], [S._ends(x)[2] or S.out_heading(x) for x in Z], [(S._ends(x)[3], S._ends(y)[3]) for x, y in zip(A, Z)], less)
                  if r: break
                if r: done = r; gap = gp; P = W + gap; order = sorted(range(n), key=lambda i: route.lateral(pa, unit(ca, cz))[i]); [S.lay_path(N[i], L, q, W) for i, q in r.items()]; break
                tried.append('comb: ' + why); 
        for u in heads(A, pa, ca, tgt, d0):
            if done: break
            for v in heads(Z, pz, cz, tg2, d1):
                H0, H1 = [u], [v]; la = route.lateral(pa, u); lz = route.lateral(pz, (-v[0], -v[1])); order = sorted(range(n), key=lambda i: -la[i]); oz = sorted(range(n), key=lambda i: -lz[i])
                if order != oz: tried.append('order differs (%s at a, %s at b)' % (' '.join(N[i] for i in order), ' '.join(N[i] for i in oz))); continue
                if mode in ('auto', 'wide'):
                    half = (n - 1) * P / 2; ea = max(abs(((n - 1) / 2 - k) * P - (la[i] - sum(la) / n)) for k, i in enumerate(order)); ez = max(abs(((n - 1) / 2 - k) * P - (lz[i] - sum(lz) / n)) for k, i in enumerate(order))
                    fa = max((p[0] - ca[0]) * u[0] + (p[1] - ca[1]) * u[1] for p in pa); fz = max((p[0] - cz[0]) * v[0] + (p[1] - cz[1]) * v[1] for p in pz)
                    for grow in (.5, 1.2, 2.5):
                        s = (ca[0] + u[0] * (fa + ea + grow), ca[1] + u[1] * (fa + ea + grow)); e = (cz[0] + v[0] * (fz + ez + grow), cz[1] + v[1] * (fz + ez + grow)); way = [s] + [S.pt(t) for t in through] + [e]; cl = [s]; ok = True
                        xs = [p[0] for p in way]; ys = [p[1] for p in way]; m = margin + half; bx = (min(xs) - m, min(ys) - m, max(xs) + m, max(ys) + m); g = .05 if (bx[2] - bx[0]) * (bx[3] - bx[1]) < 1200 else .1
                        R = route.Raster(S.B, S.R, bx, [L], g, s).obstacles(N[0], W, own=N, extra=half, comfort=.05); sk = {i for i in own}
                        for j, (p, q) in enumerate(zip(way, way[1:])):
                            legs = R.search([(0, p)], [(0, q)], [u] if j == 0 else [unit(cl[-2], cl[-1])], [(-v[0], -v[1])] if j == len(way) - 2 else None, turn=6 + 4 * half / g * .4)
                            if not legs: ok = False; break
                            cl += legs[0][1][1:]
                        if not ok: tried.append('no corridor %.2f mm wide on %s' % (n * W + (n - 1) * gap, L)); continue
                        wide = route.Probe(S.B, S.R, N[0], L, W + 2 * half, skip=sk); cl = clean(cl)
                        if wide.path(cl) is None and not through: cl = route.tidy(wide, cl, stub=.5 + half * T22)
                        done, err = lanes(order, None, cl)
                        if done: break
                        tried.append(err); back()
                if done: break
            if done: break
        if not done and mode in ('auto', 'hug'): done, order, gap = S._hug(N, A, Z, pa, pz, L, W, gap, rule, d0, d1, margin, tried, back, through, order0); P = W + gap
        if not done: raise Reject('bundle of %d on %s failed: %s' % (n, L, '; '.join(list(dict.fromkeys(tried))[-3:])))
        if not quiet:
            par = S.parallel([done[i] for i in order], P); print('bundle %d nets on %s: pitch %.3f (w %s gap %.3f), length %.1f..%.1f mm, %d%% at exact pitch, order %s' % (n, L[:-3], P, ln(W), gap, min(length(q) for q in done.values()), max(length(q) for q in done.values()), par, ' '.join(N[i] for i in order)))
        return {N[i]: q for i, q in done.items()}

    def _hug(S, N, A, Z, pa, pz, L, W, gap, rule, d0, d1, margin, tried, back, through=(), order=None):
        """bundle whose members join along the way: lay the lanes one after the other, then redraw them as exact offsets of each other"""
        through = {S.nets_(k)[0]: [tuple(S.pt(p)) for p in v] for k, v in through.items()} if isinstance(through, dict) else [S.pt(p) for p in through]
        n = len(N); any8 = [dir8((math.cos(k * math.pi / 4), math.sin(k * math.pi / 4))) for k in range(8)]; X = pa + pz; bx = (min(p[0] for p in X) - margin, min(p[1] for p in X) - margin, max(p[0] for p in X) + margin, max(p[1] for p in X) + margin)
        ha = [[dir8(d0)] if d0 else S.out_heading(x) for x in A]; hz = [[dir8(d1)] if d1 else S.out_heading(x) for x in Z]; st = [(S._ends(x)[3], S._ends(y)[3]) for x, y in zip(A, Z)]; g = .05 if (bx[2] - bx[0]) * (bx[3] - bx[1]) < 2800 else .1; got = None
        t0 = time.time(); near = sorted(range(n), key=lambda i: dist(pa[i], pz[i])); seqs = [[N.index(x) for x in order]] if order else [list(range(n)), list(range(n))[::-1], near, near[::-1]]; seqs = [list(q) for q in dict.fromkeys(map(tuple, seqs))]
        for gp in dict.fromkeys([gap] + [x for x in (.2, .15, rule) if rule <= x < gap]):
            for q in seqs:
                if time.time() - t0 > 15: tried.append('gave up after 15 s'); break
                at = lambda v: [v[i] for i in q]
                r, why = route.nest(S.B, S.R, at(N), at(pa), at(pz), L, W, gp, bx, g, at(ha), at(hz), at(st), pa[0], through=through, shrink=g / 2)
                if r and (got is None or sum(map(length, r)) < got[0]): got = (sum(map(length, r)), dict(zip(q, r)), q)
                if not r: tried.append('order %s gap %s: %s' % (' '.join(N[i].split('_')[-1] for i in q), ln(gp), why))
            if got: gap = gp; break
            if time.time() - t0 > 15: break
        if not got: return None, None, gap
        P = W + gap; order = got[2]; got = got[1]; best = None
        for seq, sd in ((order, 1), (order[::-1], -1)):
            res = {}; score = 0; prev = None
            for i in seq:
                pr = route.Probe(S.B, S.R, N[i], L, W, gaps={x: gap for x in N}); q = None
                if prev is not None:
                    off = offset(prev, -sd * P)
                    if off is not None:
                        q = route.attach(pa[i], ha[i] if len(ha[i]) < 8 else any8, off, pr); q = route.attach(pz[i], hz[i] if len(hz[i]) < 8 else any8, q[::-1], pr) if q else None; q = [rnd(x) for x in q[::-1]] if q else None
                        if q and (pr.path(q) or any(turn(q[k - 1], q[k], q[k + 1]) > 46 for k in range(1, len(q) - 1))): q = None
                if q is None:
                    score += 40; q = [rnd(x) for x in got[i]]; q = route.repair(pr, q) or q
                    if pr.path(q) is None: q = route.tidy(pr, q)
                    else:
                        pv = prev
                        def band(R):
                            if pv is None: return
                            M = np.zeros((R.H, R.W), np.uint8); R._put(M, LineString(pv), P + R.g * .8, 1); R.mul[0][M == 0] *= 1.35
                        try: I = S.route(A[i], Z[i], L, W, margin=margin, quiet=True, gaps={x: gap for x in N}, band=band, net=N[i], grid=g)
                        except Reject as ex: tried.append(str(ex)); res = None; break
                        T = [S.B.items[t] for t in I]; q = [T[0].d['a']] + [t.d['b'] for t in T]; res[i] = q; prev = q; score += length(q) + 2 * len(q); continue
                S.lay_path(N[i], L, q, W); res[i] = q; prev = q; score += length(q) + 2 * len(q)
            back()
            if res and (best is None or score < best[0]): best = (score, res)
        if not best:                                                          # keep the searched lanes: slide them to legal places, then straighten each between its neighbours
            res = {}
            for i in order:
                pr = route.Probe(S.B, S.R, N[i], L, W, gaps={x: gap for x in N}); q = route.repair(pr, [rnd(x) for x in got[i]]) or route.repair(route.Probe(S.B, S.R, N[i], L, W), [rnd(x) for x in got[i]], reach=.1)
                if q is None: tried.append('%s does not fit at gap %s: %s' % (N[i], ln(gap), pr.path(got[i]))); break
                S.lay_path(N[i], L, q, W); res[i] = q
            back()
            if len(res) == n:
                for k in range(2):
                    for i in order if k else order[::-1]:
                        for j in order:
                            if j != i: S.lay_path(N[j], L, res[j], W)
                        pr = route.Probe(S.B, S.R, N[i], L, W, gaps={x: gap for x in N}); res[i] = route.tidy(pr if pr.path(res[i]) is None else route.Probe(S.B, S.R, N[i], L, W), res[i]); back()
                best = (0, res)
        if not best: return None, None, gap
        for i, q in best[1].items(): S.lay_path(N[i], L, q, W)
        return best[1], order, gap

    def lanes(S, nets, pts, layer, w=None, gap=.15, leg=None):
        """trunk only: exact parallel lanes around the centre line pts; nets listed left to right as seen travelling along it. Ends are joined afterwards with route(pin)."""
        N = S.nets_(nets); L = S.lay(layer)[0]; W = S._w(w, None, L); P = W + gap; n = len(N); c = complete([S.pt(p) for p in pts]); c = chamfer90(c, leg or .5 + n * P / 2); out = []
        for k, x in enumerate(N):
            o = offset(c, ((n - 1) / 2 - k) * P)
            if o is None: raise Reject('a bend is too tight for %d lanes' % n)
            out += S.lay_path(x, L, [rnd(q) for q in o], W)
        return out

    def parallel(S, paths, P):
        """share of inner lane length that runs at exactly pitch P beside its neighbour"""
        tot = ok = 0
        for a, b in zip(paths, paths[1:]):
            g = LineString(a)
            for p, q in zip(b, b[1:]):
                d = dist(p, q)
                for k in range(int(d / .25) + 1): x = Point(p[0] + (q[0] - p[0]) * (k * .25) / max(d, 1e-9), p[1] + (q[1] - p[1]) * (k * .25) / max(d, 1e-9)); tot += 1; ok += abs(g.distance(x) - P) < .006
        return round(100 * ok / max(tot, 1))

    def fanout(S, ref, pins=None, kind='via', d=None, w='pad', layer=None, out=.3):
        """escape pins: straight stub along the pad axis plus a via just past the toe (kind='via') or 'stub'. Vias stay in one row, blocked ones step outwards.
        Returns {net: via or stub end id/point} for use as bundle ends."""
        f = S.B.fps[ref]; res = {}; P = [S.B.items[i] for i in f.pads if S.B.items[i].net and (pins is None or S.B.items[i].d['num'] in {str(p) for p in pins} or S.B.items[i].net in (pins if not isinstance(pins, str) else S.nets_(pins)))]
        for i in P:
            L = S.lay(layer)[0] if layer else i.layers[0]; W = S._w(w, i.id, L); h = S.out_heading(i.id)[0]; hs = [dir8(d)] if d else [h]; q = i.at; e = max(i.d['size']) / 2; u = hs[0]; dia = S.defaults['dia']
            for s in np.arange(e + (out + dia / 2 if kind == 'via' else .3), e + 6, .05):
                m = rnd((q[0] + u[0] * s, q[1] + u[1] * s)); pr = route.Probe(S.B, S.R, i.net, L, W)
                if pr.path([q, m]): s = None; break
                if kind != 'via' or route.via_block(S.B, S.R, i.net, m) is None: break
            else: s = None
            if s is None: print('fanout %s %s: blocked' % (i.id, i.net)); continue
            S.lay_path(i.net, L, [q, m], W); res[i.net] = S.B.add_via(i.net, m, dia, S.defaults['drill']).id if kind == 'via' else m
        return res

    # ================================================================ move with rubber banding
    def _drag(S, mv):
        """mv {(net, key(point)): new point, ...}: pull the attached tracks along, keeping their headings"""
        own = {}
        for t in S.B.of('T'):
            for e in 'ab': own.setdefault((t.net, t.layers[0], key(t.d[e])), []).append((t.id, e))
        fixed = {(i.net, key(i.at)) for i in S.B.of('VP')}
        for (net, k), new in mv.items():
            for L in S.B.cu:
                for tid, e in own.get((net, L, k), []):
                    if tid not in S.B.items or tid in S._moved: continue
                    t = S.B.items[tid]
                    if key(t.d[e]) != k: continue
                    o = 'b' if e == 'a' else 'a'; q = t.d[o]; u = unit(t.d[e], q); w = t.d['w']; nb = [x for x in own.get((net, L, key(q)), []) if x[0] != tid and x[0] in S.B.items]; dn = (new[0] - t.d[e][0], new[1] - t.d[e][1])
                    if (net, key(q)) in mv: S.B.set_(tid, t.but(**{e: rnd(new), o: rnd(mv[(net, key(q))])})) if is_octi(new, mv[(net, key(q))]) else S._re(t, new, mv[(net, key(q))]); continue
                    if abs(dn[0] * u[1] - dn[1] * u[0]) < 1e-6 and (q[0] - new[0]) * u[0] + (q[1] - new[1]) * u[1] > .01: S.B.set_(tid, t.but(**{e: rnd(new)})); continue
                    if len(nb) == 1 and (net, key(q)) not in fixed:
                        n = S.B.items[nb[0][0]]; ne = nb[0][1]; far = n.d['b' if ne == 'a' else 'a']; x = isect(new, u, far, unit(q, far))
                        if x is not None and (x[0] - new[0]) * u[0] + (x[1] - new[1]) * u[1] > .05 and (far[0] - x[0]) * (far[0] - q[0]) + (far[1] - x[1]) * (far[1] - q[1]) > 0 and dist(x, far) > .05 and route.Probe(S.B, S.R, net, L, w, skip=S._moved).path([new, x, far]) is None:
                            S.B.set_(tid, t.but(**{e: rnd(new), o: rnd(x)})); S.B.set_(n.id, n.but(**{ne: rnd(x)})); own.setdefault((net, L, key(x)), []).extend([(tid, o), (n.id, ne)]); continue
                    S._re(t, new, q)

    def _re(S, t, a, b):
        L = t.layers[0]; pr = route.Probe(S.B, S.R, t.net, L, t.d['w'], skip=S._moved); c = [join(a, b, True), join(a, b, False)]; ok = [p for p in c if pr.path([rnd(x) for x in p]) is None]
        S.B.set_(t.id, None); S.lay_path(t.net, L, (ok or c)[0], t.d['w'])

    def move(S, what, dx=0, dy=0, rot=0, zones=False):
        """move vias, tracks or footprints ('v12ab', 'C36', a list, dict(box=..)); attached tracks follow on every layer, still octilinear.
        rot turns footprints about their own origin. zones=True also shifts zones that lie fully inside a dict(box=) selection."""
        W = [what] if isinstance(what, (str, dict)) else list(what); refs = [w for w in W if isinstance(w, str) and w in S.B.fps]; rest = [w for w in W if w not in refs]; I = []
        for w in rest:
            I += S.ids(dict(w, kind='TVZ' if zones else 'TV') if isinstance(w, dict) else w)
            if isinstance(w, dict) and w.get('box'): refs += [r for r, f in S.B.fps.items() if box(*w['box']).contains(Point(f.x, f.y))]
        mv = {}; S._moved = set(I) | {p for r in refs for p in S.B.fps[r].pads}
        for r in dict.fromkeys(refs): S._fpmove(r, dx, dy, rot, mv)
        for i in I:
            o = S.B.items[i]; sh = lambda p: rnd((p[0] + dx, p[1] + dy))
            if o.k == 'V': mv[(o.net, key(o.at))] = sh(o.at); S.B.set_(i, o.but(at=sh(o.at)))
            elif o.k == 'T':
                for e in 'ab': mv[(o.net, key(o.d[e]))] = sh(o.d[e])
                S.B.set_(i, o.but(a=sh(o.d['a']), b=sh(o.d['b'])))
            elif o.k == 'Z': S.B.set_(i, o.but(outline=[sh(p) for p in o.d['outline']], holes=[[sh(p) for p in h] for h in o.d['holes']], fills={}))
        S._drag(mv); S._moved = set()

    def _fpmove(S, r, dx, dy, drot, mv):
        f = S.B.fps[r]
        if f.locked: raise ValueError(r + ' is locked in KiCad')
        nx, ny = round(f.x + dx, 6), round(f.y + dy, 6); a = math.radians(drot); c, s = math.cos(a), math.sin(a); X = lambda P: np.column_stack([(P[:, 0] - f.x) * c + (P[:, 1] - f.y) * s + nx, -(P[:, 0] - f.x) * s + (P[:, 1] - f.y) * c + ny]); T = lambda g: shapely.transform(g, X); pt = lambda p: tuple(X(np.array([p], float))[0])
        S.B.setfp(r, f.but(x=nx, y=ny, rot=(f.rot + drot) % 360, crt={k: T(g) for k, g in f.crt.items()}, silk=[(l, T(g), w) for l, g, w in f.silk]))
        for p in f.pads:
            i = S.B.items[p]; q = pt(i.at); mv[(i.net, key(i.at))] = rnd(q); kw = dict(core=T(i.core), at=(round(float(q[0]), 6), round(float(q[1]), 6)), rot=(i.d['rot'] + drot) % 360, hole=(T(i.d['hole'][0]), i.d['hole'][1]) if i.d['hole'] else None)
            if i.d.get('per_layer'): kw['per_layer'] = {l: (T(g), rr) for l, (g, rr) in i.d['per_layer'].items()}
            for t in S.B.bynet(i.net) if i.net else []:                        # ends that sit inside the pad but off its centre
                if t.k == 'T' and set(t.layers) & set(i.layers):
                    for e in 'ab':
                        if i.core.distance(Point(t.d[e])) <= i.r + 1e-6: mv.setdefault((i.net, key(t.d[e])), rnd(pt(t.d[e])))
            S.B.set_(p, i.but(**kw))
        for k in [k for k in S.B.of('KZ') if k.ref == r]: S.B.set_(k.id, k.but(core=T(k.core) if k.core is not None else None, outline=[rnd(pt(p)) for p in k.d['outline']]))

    # ================================================================ zones
    def corners(S, g, leg=None):
        """polygon -> octilinear outline whose corners are all 135 degrees (ZR1). Edges within 8 degrees of a compass direction are straightened about their middle."""
        out = []; cot = 1 / math.sqrt(2)
        for r in [g.exterior] + list(g.interiors):
            P = clean([(round(x, 3), round(y, 3)) for x, y in list(r.coords)[:-1]])
            while len(P) > 3 and dist(P[0], P[-1]) < .02: P.pop()
            for it in range(2):
                while len(P) > 3 and turn(P[-2], P[-1], P[0]) < .1: P.pop()
                while len(P) > 3 and turn(P[-1], P[0], P[1]) < .1: P.pop(0)
                n = len(P); E = []
                for k in range(n):
                    a, b = P[k], P[(k + 1) % n]; u = unit(a, b); h = dir8(u); m = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
                    if u[0] * h[0] + u[1] * h[1] > .9902: E.append((h, a if u[0] * h[0] + u[1] * h[1] > 1 - 1e-9 else m))
                    else: E.append((u, a))
                Q = []
                for k in range(n): x = isect(E[k - 1][1], E[k - 1][0], E[k][1], E[k][0]); Q.append(x if x is not None and dist(x, P[k]) < .5 else P[k])
                P = clean(Q)
            for ang in (135, 90):
                n = len(P); Q = []
                for k, p in enumerate(P):
                    a, b = P[k - 1], P[(k + 1) % n]; t = turn(a, p, b)
                    if abs(t - ang) < 1:
                        q = 4 if leg is None else 2.01; l = min(1.0 if leg is None else leg, dist(a, p) / q, dist(p, b) / q); l = max(math.floor(l / .05) * .05, 0) or l; u, v = unit(p, a), unit(p, b)
                        if ang == 135: Q += [(p[0] + u[0] * l, p[1] + u[1] * l), (p[0] + v[0] * l * cot, p[1] + v[1] * l * cot)]
                        else: Q += [(p[0] + u[0] * l, p[1] + u[1] * l), (p[0] + v[0] * l, p[1] + v[1] * l)]
                    else: Q.append(p)
                P = clean(Q)
            out.append([rnd(q) for q in P])
        return out

    def _octhull(S, geoms, m):
        """smallest octagon-sided hull around shapes, grown by m"""
        c = np.vstack([shapely.get_coordinates(g) for g in geoms]); x0, y0 = c.min(0) - m; x1, y1 = c.max(0) + m; k = m * (2 - math.sqrt(2)) + 1e-9; s, d = c.sum(1), c[:, 0] - c[:, 1]; b = box(x0, y0, x1, y1)
        for n, lim in (((1, 1), s.max() + 2 * m - k), ((-1, -1), -(s.min() - 2 * m + k)), ((1, -1), d.max() + 2 * m - k), ((-1, 1), -(d.min() - 2 * m + k))):
            q = np.array(n, float); o = q * lim / 2; t = np.array([-q[1], q[0]]); F = 500; b = b.intersection(Polygon([o + t * F, o - t * F, o - t * F - q * F, o + t * F - q * F]))
        return b

    def zone(S, layer, pts=None, around=None, margin=.15, net=None, prio=None, clr=.15, minw=.25, radius=.35, leg=None, name='', island=0):
        """filled zone from an outline or as the octagonal hull `around` pads/vias/points. Corners become 135 degrees, KiCad rounds them (R13)."""
        L = tuple(S.lay(layer)); net = net or S.netof(*(around or [])); G = Polygon([S.pt(p) for p in pts]) if pts else None
        if around:
            sh = []
            for p in around: o = S.obj(p); sh.append(o.geom(L[0]) if o is not None else Point(S.pt(p)).buffer(.01))
            h = S._octhull(sh, margin); G = h if G is None else G.union(h)
        r = S.corners(G, leg); over = [z.d['prio'] for z in S.B.of('Z') if set(L) & set(z.layers) and not z.d['teardrop'] and Polygon(z.d['outline']).intersects(G)]
        return S.B.add_zone(net, L, r[0], r[1:], max(over, default=0) + 1 if prio is None else prio, clr, minw, radius=radius, name=name, island=island).id

    def _zset(S, z, g, leg=None):
        if g.geom_type != 'Polygon': raise ValueError('%s would fall into %d pieces' % (z.id, len(g.geoms)))
        r = S.corners(g, leg); S.B.set_(z.id, z.but(outline=r[0], holes=r[1:]))

    def _square(S, g, side):
        """odd-angle edges (more than 0.5 degrees off the compass) -> two octilinear legs outside or inside the polygon"""
        if side not in ('out', 'in'): raise ValueError("square= is 'out' or 'in'")
        g = shapely.geometry.polygon.orient(g); R = []; o = 1 if side == 'out' else -1
        for r in [g.exterior] + list(g.interiors):
            P = clean([tuple(p) for p in list(r.coords)[:-1]]); n = len(P); E = []            # a line per edge: (direction, point, index of the vertex it starts at)
            for k in range(n):
                a, b = P[k], P[(k + 1) % n]; u = unit(a, b); h = dir8(u); d = u[0] * h[1] - u[1] * h[0]; out_ = lambda p, q, m: (q[0] - p[0]) * (m[1] - p[1]) - (q[1] - p[1]) * (m[0] - p[0]) < 0   # right of travel is outside
                if abs(d) < .009: E.append((h, a, k)); continue
                if abs(d) * dist(a, b) < .3:                                      # nearly straight: one line through the outer (or inner) end
                    E.append((h, b if out_(a, (a[0] + h[0], a[1] + h[1]), b) == (o > 0) else a, k)); continue
                m = next((m for f in (True, False) for m in [join(a, b, f)[1]] if out_(a, b, m) == (o > 0)), None)
                if m is None: E.append((u, a, k)); continue
                E += [(unit(a, m), a, k), (unit(m, b), b, None)]
            Q = []
            for k in range(len(E)):
                x = isect(E[k - 1][1], E[k - 1][0], E[k][1], E[k][0]); v = P[E[k][2]] if E[k][2] is not None else None
                if x is not None and (v is None or dist(x, v) < 1): Q.append(rnd(x))
                elif v is not None: Q.append(v)
            R.append(clean(Q))
        q = Polygon(R[0], R[1:]).buffer(0); ps = [p for p in fill.polys(q) if p.area > .05]; return ps[0] if len(ps) == 1 else unary_union(ps)

    def zpoly(S, z): return Polygon(z.d['outline'], z.d['holes'] or None).buffer(0)
    def zadd(S, z, pts=None, around=None, margin=.15, leg=None):
        """grow a zone by a polygon or by the hull around objects"""
        z = S.it(z); g = Polygon([S.pt(p) for p in pts]) if pts else S._octhull([S.obj(p).geom(z.layers[0]) if S.obj(p) is not None else Point(S.pt(p)).buffer(.01) for p in around], margin); S._zset(z, S.zpoly(z).union(g), leg)
    def zcut(S, z, pts, leg=None): z = S.it(z); S._zset(z, S.zpoly(z).difference(Polygon([S.pt(p) for p in pts])), leg)
    def zedge(S, z, side, to, leg=None):
        """move one side of a zone: side 'left' 'right' 'top' 'bottom', to = new coordinate"""
        z = S.it(z); g = S.zpoly(z); b = list(g.bounds); k = {'left': 0, 'top': 1, 'right': 2, 'bottom': 3}[side]; e = 1.2 * max((dist(p, q) for p, q in zip(z.d['outline'], z.d['outline'][1:] + z.d['outline'][:1]) if abs(p[k % 2] - q[k % 2]) > 1e-6 and abs(p[k % 2] - q[k % 2]) == abs(p[1 - k % 2] - q[1 - k % 2]) and min(abs(p[k % 2] - b[k]), abs(q[k % 2] - b[k])) < 1e-6), default=0)
        P = [tuple(to if j == k % 2 and abs(p[j] - b[k]) < 1e-6 else p[j] for j in (0, 1)) for p in z.d['outline']]; d = to - b[k]
        Q = [tuple(p[j] + d if j == k % 2 and abs(p[j] - b[k]) <= e + 1e-6 else p[j] for j in (0, 1)) for p in z.d['outline']]; g = Polygon(Q); S._zset(z, g if g.is_valid else Polygon(P).buffer(0), leg)
    def zmerge(S, *zs, leg=None, clr=None, close=2.5):
        """same-net zones on the same layers -> one zone (the first keeps its id; highest priority, largest clearance unless clr= is given). close= longest cut corner that is squared where the zones meet, 0 = keep the notches"""
        Z = [S.it(z) for z in zs]; a = Z[0]; cs = sorted({z.d['clr'] or 0 for z in Z}); mw = sorted({z.d['minw'] for z in Z}); clr = cs[-1] if clr is None else clr
        if len(cs) > 1: print('zmerge %s: clearances differ (%s), using %s' % (a.id, ' '.join(map(ln, cs)), ln(clr)))
        if len(mw) > 1: print('zmerge %s: minimum widths differ (%s), using %s' % (a.id, ' '.join(map(ln, mw)), ln(a.d['minw'])))
        if any(z.net != a.net or z.layers != a.layers for z in Z): raise ValueError('zones differ in net or layers')
        g = unary_union([S.zpoly(z) for z in Z]); g = g if g.geom_type == 'Polygon' else g.buffer(.026, join_style='mitre').buffer(-.026, join_style='mitre')
        if close:                                                             # cut corners that meet another of the zones are squared first, so no notch stays; other slots are left alone
            for z in Z:
                P = z.d['outline']; n = len(P); o = [S.zpoly(q) for q in Z if q is not z]
                for k in range(n):
                    a0, b, c, d = P[k - 1], P[k], P[(k + 1) % n], P[(k + 2) % n]
                    if not .02 < dist(b, c) <= close or abs(turn(a0, b, c) - 45) > 3 or abs(turn(b, c, d) - 45) > 3: continue
                    x = isect(b, unit(a0, b), c, unit(c, d)); t = Polygon([b, rnd(x), c]) if x is not None else None
                    if t is not None and not g.contains(t.buffer(-.01)) and not g.contains(t.centroid) and any(q.distance(t) < .06 for q in o): g = unary_union([g, t])
        for z in Z[1:]: S.B.set_(z.id, None)
        S.B.set_(a.id, a.but(prio=max(z.d['prio'] for z in Z), clr=clr)); S._zset(S.B.items[a.id], g, leg)
    def zfix(S, *zs, leg=None, minw=None, square=None):
        """135 degree corners and fillet on zones; minw= also sets the minimum width (0.25 is the house value, check that thin links survive).
        square='out' or 'in' also turns odd-angle edges into a straight and a 45 degree part, growing or shrinking the zone (without it they stay as drawn)"""
        for z in S.ids(list(zs)): i = S.it(z); S._zset(i, S._square(S.zpoly(i), square) if square else S.zpoly(i), leg); S.B.set_(z, S.B.items[z].but(smooth='fillet', radius=i.d['radius'] or .35, minw=minw or i.d['minw']))

    def islands(S, net=None, layers=None, minarea=1.0, limit=20):
        """fill pieces without a pad or via, and outline area the fill cannot reach (fenced off by foreign copper)"""
        o = []
        for z in S.B.of('Z'):
            if z.d['teardrop'] or (net and z.net not in S.nets_(net)): continue
            for L in z.layers:
                if layers and L not in S.lay(layers): continue
                g = fill.fillgeom(z, L); its, c, r, t = S.B.idx(L)
                for p in fill.polys(g):
                    if p.area >= .1 and not any(its[j].net == z.net and its[j].k in 'VPT' and shapely.distance(c[j], p) <= r[j] for j in t.query(p)): o.append((p.area, 'dead %s %s %s %.1fmm2 @%s' % (z.id, z.net, L, p.area, f2(p.representative_point().coords[0]))))
                full = fill.compute(S.B, S.R, z, L, box(*S.B.outline.bounds) if len(z.d['outline']) and fill.outline(z).area > 2000 else fill.outline(z).envelope, {}) if net or fill.outline(z).area < 400 else None
                if full is not None:
                    for p in fill.polys(full.difference(g.buffer(.05))):
                        if p.area >= minarea and p.buffer(-.15).area > .2 * minarea: o.append((p.area, 'starved %s %s %s %.1fmm2 @%s' % (z.id, z.net, L, p.area, f2(p.representative_point().coords[0]))))
        S._out([x[1] for x in sorted(o, reverse=True)] or ['no dead or starved areas'], limit)

    def necks(S, net, width, layers=None, limit=12):
        """places where a net's fill is narrower than `width` between two parts that carry pads or vias"""
        o = []
        for z in [i for i in S.B.bynet(net) if i.k == 'Z']:
            for L in z.layers:
                if layers and L not in S.lay(layers): continue
                its, c, r, t = S.B.idx(L)
                for p in fill.polys(fill.fillgeom(z, L)):
                    q = [x for x in fill.polys(p.buffer(-width / 2)) if x.area > .02]
                    live = [x for x in q if any(its[j].net == net and its[j].k in 'VP' and c[j].distance(x) < r[j] + width / 2 for j in t.query(x.buffer(width)))]
                    for i, a in enumerate(live):
                        for b in live[i + 1:]:
                            s = shapely.shortest_line(a, b)
                            if s.length < 3: m = s.interpolate(.5, normalized=True); k = LineString([(m.x - 3, m.y), (m.x + 3, m.y)]); w = min((LineString([(m.x - 3 * math.cos(h), m.y - 3 * math.sin(h)), (m.x + 3 * math.cos(h), m.y + 3 * math.sin(h))]).intersection(p) for h in np.arange(0, 3.14, .2)), key=lambda g: min((e.length for e in getattr(g, 'geoms', [g]) if e.distance(m) < .05), default=9)); o.append((min((e.length for e in getattr(w, 'geoms', [w]) if e.distance(m) < .05), default=0), '%s %s neck about %.2f mm @%.2f,%.2f' % (z.id, L, min((e.length for e in getattr(w, 'geoms', [w]) if e.distance(m) < .05), default=0), m.x, m.y)))
        S._out([x[1] for x in sorted(o)] or ['no neck under %s mm' % ln(width)], limit)

    # ================================================================ stitching grids (R21)
    def stitch(S, net, area, pitch=1.5, origin=None, pattern='square', layers=None, nudge=.34, tag=None, dia=None, drill=None, minfill=2, dry=False, avoid=None, keep=.15):
        """vias on one even grid inside `area` (box, polygon points or zone id). A blocked node is nudged up to nudge*pitch, else dropped. A second call with the same tag replaces the first grid.
        pattern 'square', 'tri' or 'checker' (net='GND,+5V': the nets alternate like a chess board). avoid= pads/refs/points whose land stays free of vias by `keep` mm, also on the same net.
        A node counts only where the net's fill surrounds it on at least `minfill` layers (or on all of `layers`)."""
        dia = dia or S.defaults['dia']; drill = drill or S.defaults['drill']
        if tag and tag in S.tags:
            for i in S.tags[tag]:
                if i in S.B.items: S.B.set_(i, None)
        N = [n for x in ([net] if isinstance(net, str) else net) for n in ([x] if S.B.bynet(x) else x.split(','))]
        if (pattern == 'checker') != (len(N) == 2): raise ValueError("pattern='checker' needs exactly two nets, the other patterns one")
        off = []
        for a in ([] if avoid is None else [avoid] if isinstance(avoid, str) or isinstance(avoid[0], (int, float)) else avoid):
            o = S.obj(a) if isinstance(a, str) else None; off += [o.geom(l) for l in o.layers] if o is not None else [p.geom(l) for p in S.B.items.values() if p.k == 'P' and p.ref == a for l in p.layers] if isinstance(a, str) and a in S.B.fps else [Point(S.pt(a))]
        off = unary_union(off).buffer(keep + dia / 2) if off else None
        z = S.obj(area) if isinstance(area, str) else None; G = S.zpoly(z) if z is not None else box(*area) if len(area) == 4 and not isinstance(area[0], (tuple, list)) else Polygon([S.pt(p) for p in area])
        o = S.pt(origin) if origin is not None else (round(G.bounds[0] / pitch) * pitch, round(G.bounds[1] / pitch) * pitch); h = pitch * (math.sqrt(3) / 2 if pattern == 'tri' else 1); x0, y0, x1, y1 = G.bounds
        def fills(net):
            F = {L: [fill.fillgeom(i, L) if i.d['fills'].get(L) else S.zpoly(i) for i in S.B.bynet(net) if i.k == 'Z' and not i.d.get('teardrop') and L in i.layers] for L in S.B.cu}; F = {L: unary_union(v) for L, v in F.items() if v}
            for g in F.values(): shapely.prepare(g)
            return F
        FF = {n: fills(n) for n in N}
        need = S.lay(layers) if layers else None; ex = [i.at for n in N for i in S.B.bynet(n) if i.k == 'V']; out = []; st = dict(placed=0, nudged=0, there=0, nofill=0, blocked=0); why = {}
        def ok(p, net):
            F = FF[net]
            d = Point(p).buffer(dia / 2 + .02); n = [L for L, g in F.items() if g.contains(d)]
            if (need and not set(need) <= set(n)) or len(n) < minfill: return 'nofill'
            if off is not None and off.contains(Point(p)): return 'land'
            if any(dist(p, q) < pitch * .75 for q in ex + [v[1] for v in out]): return 'near'
            b = route.via_block(S.B, S.R, net, p, dia, drill); return b and b[0]
        for r in range(math.floor((y0 - o[1]) / h), math.ceil((y1 - o[1]) / h) + 1):
            for k in range(math.floor((x0 - o[0]) / pitch) - 1, math.ceil((x1 - o[0]) / pitch) + 1):
                p = (o[0] + (k + (.5 if pattern == 'tri' and r % 2 else 0)) * pitch, o[1] + r * h)
                if not G.contains(Point(p).buffer(dia / 2)): continue
                if any(dist(p, q) < pitch * .5 for q in ex): st['there'] += 1; continue
                m = N[(r + k) % 2] if len(N) == 2 else N[0]; e = ok(p, m); q = p
                if e and e != 'nofill' and nudge:
                    for d in np.arange(.05, nudge * pitch + 1e-9, .05):
                        c = [q2 for t in range(8) if ok(q2 := rnd((p[0] + d * math.cos(t * math.pi / 4), p[1] + d * math.sin(t * math.pi / 4))), m) is None]
                        if c: q, e = c[0], None; st['nudged'] += 1; break
                if e: st['nofill' if e == 'nofill' else 'blocked'] += 1; why[e] = why.get(e, 0) + 1; continue
                out.append((m, rnd(q))); st['placed'] += 1
        I = [] if dry else [S.B.add_via(m, p, dia, drill).id for m, p in out]
        if tag: S.tags[tag] = I
        print('stitch %s %s %.3f: %s%s' % ('/'.join(N), pattern, pitch, ' '.join('%s %d' % v for v in st.items()), ' | blockers ' + ' '.join('%s x%d' % v for v in sorted(why.items(), key=lambda v: -v[1]) if v[0] not in ('nofill', 'near'))[:160] if why else '')); return I

    # ================================================================ repeated cells
    def _inv(S, f): a = math.radians(-f.rot); c, s = math.cos(a), math.sin(a); return lambda p: rnd(((p[0] - f.x) * c + (p[1] - f.y) * s, -(p[0] - f.x) * s + (p[1] - f.y) * c))
    def _fwd(S, f): return lambda p: rnd(tuple(v + o for v, o in zip(rotv(p[0], p[1], f.rot), (f.x, f.y))))

    def capture(S, name, refs, area=None, nets=None, kinds='TVZ', layers=None, margin=.3):
        """remember a laid-out cell. refs[0] is the anchor. Copper fully inside `area` (default: box around the parts + margin) belongs to the cell; nets=, kinds=, layers= narrow it."""
        ls = set(S.lay(layers)) if layers else None
        refs = refs.split() if isinstance(refs, str) else list(refs); A = S.B.fps[refs[0]]; inv = S._inv(A); P = [p for r in refs for p in S.B.fps[r].pads]; pn = {}
        for p in P:
            if S.B.items[p].net: pn.setdefault(S.B.items[p].net, []).append((S.B.items[p].ref, S.B.items[p].d['num']))
        g = [S.B.items[p].geom() for p in P] + [c for r in refs for c in S.B.fps[r].crt.values()]; b = box(*area) if area else box(*unary_union(g).buffer(margin).bounds); sel = set(S.nets_(nets)) if nets else None; I = []
        for i in S.B.items.values():
            if i.k not in kinds or i.d.get('teardrop') or ls and i.k != 'V' and not set(i.layers) <= ls or (sel and i.net not in sel) or (not sel and i.net not in pn and i.net not in ('GND',)): continue
            if i.k in 'TV' and b.contains(i.core) or i.k == 'Z' and len(i.d['outline']) and b.buffer(.01).contains(Polygon(i.d['outline'])): I.append(i)
        S.cells[name] = dict(refs=refs, kinds=kinds, ls=ls, sel=sel, side=S._side(refs[0]), sides={r: S._side(r) for r in refs}, lib={r: S.B.fps[r].lib for r in refs}, pos={r: (*inv((S.B.fps[r].x, S.B.fps[r].y)), (S.B.fps[r].rot - A.rot) % 360) for r in refs}, nets=pn, items=[S._norm(i, inv) for i in I], area=[inv(p) for p in list(b.exterior.coords)[:-1]], ids={i.id for i in I})
        n = lambda k: sum(i.k == k for i in I); print('cell %s: %s, %d tracks %d vias %d zones, nets %s' % (name, ' '.join(refs), n('T'), n('V'), n('Z'), ' '.join(sorted({i.net for i in I})))); return name

    def _norm(S, i, f):
        if i.k == 'T': return ('T', i.net, i.layers, tuple(sorted((f(i.d['a']), f(i.d['b'])))), i.d['w'])
        if i.k == 'V': return ('V', i.net, (), (f(i.d['at']),), (i.d['dia'], i.d['drill']))
        return ('Z', i.net, i.layers, tuple(f(p) for p in i.d['outline']), dict(prio=i.d['prio'], clr=i.d['clr'], minw=i.d['minw'], connect=i.d['connect'], radius=i.d['radius'], island=i.d['island']))

    def _side(S, r):
        """'F' or 'B', from the pads"""
        for i in S.B.fps[r].pads:
            l = S.B.items[i].layers
            if len(l) == 1: return l[0][0]
        return 'F'

    def _inst(S, C, anchor, place):
        """refs of the instance around `anchor`, and {cell net: instance net}"""
        A = S.B.fps[anchor]; fw = S._fwd(A); m = {C['refs'][0]: anchor}; miss = []
        if A.lib != C['lib'][C['refs'][0]]: raise Reject('%s is a %s, not a %s' % (anchor, A.lib, C['lib'][C['refs'][0]]))
        if S._side(anchor) != C['side']: raise Reject('%s is on the other side of the board, cells are not mirrored' % anchor)
        a0 = {num: n for n, v in C['nets'].items() for r, num in v if r == C['refs'][0]}
        for r in C['refs'][1:]:
            x, y, rr = C['pos'][r]; p = fw((x, y)); near_ = [(dist((f.x, f.y), p), k) for k, f in S.B.fps.items() if f.lib == C['lib'][r] and k not in m.values() and S._side(k) == C['sides'][r]]; near_.sort()
            if near_ and near_[0][0] < .35 and not place: m[r] = near_[0][1]; continue
            want = {}                                                          # by connection: same pad joined to the same anchor pin
            for n, v in C['nets'].items():
                for q, num in v:
                    if q == r:
                        for q2, num2 in v:
                            if q2 in m and q2 != r: want[num] = S.B.items['%s.%s' % (m[q2], num2)].net
            c = [(sum(('%s.%s' % (k, num)) in S.B.items and S.B.items['%s.%s' % (k, num)].net == n for num, n in want.items() if n not in ('GND',)), -d, k) for d, k in near_]; c = max(c, default=None)
            if c and c[0] > 0: m[r] = c[2]
            elif near_ and place and near_[0][0] < 15: m[r] = near_[0][1]
            else: miss.append(r)
            if r in m and not place: miss.append('%s=%s is %.2f mm off its place' % (r, m[r], dist((S.B.fps[m[r]].x, S.B.fps[m[r]].y), p)))
        if miss: raise Reject('%s: no counterpart for %s (place=True moves the parts)' % (anchor, ', '.join(miss)))
        nm = {}
        for n, v in C['nets'].items():
            s = {S.B.items['%s.%s' % (m[r], num)].net for r, num in v if '%s.%s' % (m[r], num) in S.B.items}
            if len(s) != 1: raise Reject('%s: cell net %s maps to %s' % (anchor, n, ' and '.join(sorted(s)) or 'nothing'))
            nm[n] = s.pop()
        return m, nm

    def stamp(S, name, anchors, place=False, replace=True, force=False):
        """copy a cell onto other anchors ('U5 U6' or regex), nets translated pin by pin. replace: old copper of the cell's own nets inside the cell area goes. place=True also moves the parts.
        An instance that would break a rule is left as it was and reported."""
        C = S.cells[name]; An = [a for a in (anchors.split() if isinstance(anchors, str) and ' ' in anchors or anchors in S.B.fps else sorted(r for r in S.B.fps if re.fullmatch(anchors, r)) if isinstance(anchors, str) else anchors) if a != C['refs'][0]]; good = []; bad = []
        for a in An:
            snap_ = dict(S.B.tx); state = {}
            before = (dict(S.B.items), dict(S.B.fps))
            try:
                m, nm = S._inst(C, a, place); A = S.B.fps[a]; fw = S._fwd(A)
                if place:
                    for r in C['refs'][1:]:
                        x, y, rr = C['pos'][r]; p = fw((x, y)); f = S.B.fps[m[r]]; S._moved = set(f.pads); S._fpmove(m[r], p[0] - f.x, p[1] - f.y, ((A.rot + rr) - f.rot) % 360, {})
                    S._moved = set()
                want = [S._put_norm(t, fw, nm) for t in C['items']]; ar = Polygon([fw(p) for p in C['area']]).buffer(.01); have = {}
                for i in list(S.B.items.values()):
                    if i.k in C['kinds'] and not i.d.get('teardrop') and i.net in {b for a_, b in nm.items() if not C['sel'] or a_ in C['sel']} and (not C['ls'] or i.k == 'V' or set(i.layers) <= C['ls']) and ar.contains(Polygon(i.d['outline']) if i.k == 'Z' else i.core): have[S._sig(S._norm(i, rnd))] = i.id
                new = []; ws = {S._sig(w) for w in want}
                for w in want:
                    if S._sig(w) not in have: new.append(S._make(w))
                own = {v for k, v in nm.items() if k != v} | {v for v in nm.values() if len(S.B.bynet(v)) < 60}
                if replace:
                    for s, i in have.items():
                        if s not in ws and S.B.items[i].net in own: S.B.set_(i, None)
                V = [v for v in check.check(S.B, S.R, new + [p for r in m.values() for p in S.B.fps[r].pads if place]) if check.key(v) not in S.known]
                if V and not force: raise Reject('%s: %s' % (a, S.vtext(V[0]) + (' +%d' % (len(V) - 1) if len(V) > 1 else '')))
                good.append((a, len(new)))
            except (Reject, KeyError) as e:
                for k in list(S.B.items.keys() | before[0].keys()):
                    if S.B.items.get(k) is not before[0].get(k): S.B.set_(k, before[0].get(k))
                S.B.fps = before[1]; S.B.tx = {k: v for k, v in S.B.tx.items() if k in snap_ or k[0] == '@' and False or S.B.items.get(k) is not v}; bad.append(str(e))
        print('stamp %s: %d ok (%s)%s' % (name, len(good), ' '.join('%s+%d' % g for g in good), ''.join('\n  SKIPPED ' + b for b in bad))); return [g[0] for g in good]

    def _put_norm(S, t, f, nm): return (t[0], nm.get(t[1], t[1]), t[2], tuple(sorted(map(f, t[3]))) if t[0] == 'T' else tuple(map(f, t[3])), t[4])
    def _sig(S, t): return (t[0], t[1], t[2], tuple((round(p[0], 2), round(p[1], 2)) for p in (sorted(t[3]) if t[0] != 'V' else t[3])), str(t[4]) if t[0] != 'Z' else '')
    def _make(S, w):
        if w[0] == 'T': return S.B.add_track(w[1], w[2][0], w[3][0], w[3][1], w[4]).id
        if w[0] == 'V': return S.B.add_via(w[1], w[3][0], *w[4]).id
        d = w[4]; return S.B.add_zone(w[1], w[2], w[3], (), d['prio'], d['clr'], d['minw'], d['connect'], d['radius'], d['island']).id

    def celldiff(S, name, anchors=None, limit=30):
        """compare every instance of a cell with the captured one: missing, extra copper"""
        C = S.cells[name]; o = []; same = 0; An = anchors.split() if isinstance(anchors, str) else anchors or [r for r, f in S.B.fps.items() if f.lib == C['lib'][C['refs'][0]] and r != C['refs'][0]]
        for a in sorted(An):
            try: m, nm = S._inst(C, a, False)
            except (Reject, KeyError) as e: o.append(str(e)); continue
            fw = S._fwd(S.B.fps[a]); want = {S._sig(S._put_norm(t, fw, nm)): t for t in C['items']}; ar = Polygon([fw(p) for p in C['area']]).buffer(.01); have = {S._sig(S._norm(i, rnd)): i.id for i in S.B.items.values() if i.k in C['kinds'] and not i.d.get('teardrop') and i.net in {b for a_, b in nm.items() if not C['sel'] or a_ in C['sel']} and (not C['ls'] or i.k == 'V' or set(i.layers) <= C['ls']) and ar.contains(Polygon(i.d['outline']) if i.k == 'Z' else i.core)}
            mi = [k for k in want if k not in have]; ex = [v for k, v in have.items() if k not in want]
            if mi or ex: o.append('%s: missing %d (%s) extra %d (%s)' % (a, len(mi), ' '.join('%s %s@%s' % (k[0], k[1], f2(k[3][0])) for k in mi[:3]), len(ex), ' '.join(ex[:5])))
            else: same += 1
        print('%d instances identical to %s' % (same, C['refs'][0])); S._out(o, limit) if o else None

    # ================================================================ silkscreen
    def _tbox(S, text, size, thick):
        try: return S.W.text([dict(text=text, size=size, thick=thick)])[0]
        except Exception: w = max(len(t) for t in text.split('\n')) * size * .95; h = size * (1 + 1.62 * text.count('\n')); return [-w / 2, -h / 2, w / 2, h / 2]

    def _silkbad(S, g, side, skip=(), gap=.15):
        """first thing a silk shape collides with"""
        L = side + '.Cu'; its, c, r, t = S.B.idx(L)
        for j in t.query(g.buffer(gap + .3)):
            i = its[j]
            if i.k == 'P' and (side + '.Mask') in i.d['mask'] and c[j].distance(g) < r[j] + max(i.d.get('mm') or 0, 0) + gap: return i.id
        H, hg, hr, ht = S.B.holes()
        for j in ht.query(g.buffer(gap)):
            if H[j].k == 'P' and hg[j].distance(g) < hr[j] + gap: return H[j].id
        for i in S.B.of('G'):
            if i.layers[0] == side + '.SilkS' and i.id not in skip and i.core.distance(g) < i.r + .1: return i.id
        for f in S.B.fps.values():
            for l, q, w in f.silk:
                if l == side + '.SilkS' and q.distance(g) < w / 2 + .1: return 'silk of ' + f.ref
        return None if S.B.outline.buffer(-.3).contains(g) else 'board edge'

    def label(S, text, p, at=None, size=1.0, thick=.15, side='F', leader=None, reach=8, rot=0):
        """silk text for a target point. at=None searches the nearest free place; a leader line (one 45 degree bend) is drawn when the text ends up more than 1.5 mm away."""
        import uuid
        if size < .8 or thick < .15 - 1e-9: raise ValueError('silk text under 0.8 mm / 0.15 mm is not printable')
        c = S.pt(p); b = S._tbox(text, size, thick); L = side + '.SilkS'; w, h = b[2] - b[0], b[3] - b[1]; w, h = (h, w) if rot % 180 else (w, h); mk = lambda q: box(q[0] - w / 2, q[1] - h / 2, q[0] + w / 2, q[1] + h / 2); best = None; o = S.obj(p); r0 = max(o.geom().bounds[2] - c[0], .2) if o is not None else .2
        C = [S.pt(at)] if at is not None else [(c[0] + dx, c[1] + dy) for d in np.arange(.2, reach, .25) for dx, dy in ((0, -(h / 2 + r0 + d)), (0, h / 2 + r0 + d), (w / 2 + r0 + d, 0), (-(w / 2 + r0 + d), 0), *[(sx * (w / 2 + r0 + d), sy * (h / 2 + r0 + d)) for sx in (1, -1) for sy in (1, -1)])]
        for q in C:
            t = mk(q); bad = S._silkbad(t, side)
            if bad: continue
            ld = None
            if leader or (leader is None and t.distance(Point(c)) > 1.5 + r0):
                e = (min(max(c[0], q[0] - w / 2), q[0] + w / 2), min(max(c[1], q[1] - h / 2), q[1] + h / 2)); u = unit(e, c); e = (e[0] + u[0] * .25, e[1] + u[1] * .25)
                for dg in (True, False):
                    P = join(e, c, dg); g = LineString(P); g = shapely.ops.substring(g, 0, max(g.length - r0 - .25, .1)); 
                    if S._silkbad(g.buffer(.075), side) is None: ld = list(g.coords); break
                if ld is None: continue
            best = (rnd(q), t, ld); break
        if best is None: raise Reject('no free place for "%s" (%s)' % (text, bad))
        q, t, ld = best; k = S.B.add(model.Item('G', None, str(uuid.uuid4()), '', (L,), t, 0, '', gt='text', text=text, at=q, size=size, rot=rot, thick=thick), 'g'); out = [k.id]
        for a, e in zip(ld or [], (ld or [])[1:]): out.append(S.silkline(a, e, .15, side))
        return out

    def silkline(S, a, b, w=.15, side='F'):
        import uuid
        a, b = rnd(S.pt(a)), rnd(S.pt(b)); return S.B.add(model.Item('G', None, str(uuid.uuid4()), '', (side + '.SilkS',), LineString([a, b]), w / 2, '', gt='line', a=a, b=b, w=w), 'g').id

    # ================================================================ checks
    def _vgroup(S, V):
        """one line per pair of objects, however many layers it repeats on"""
        D = {}
        for v in sorted(V, key=lambda v: v['got'] - v['need']): D.setdefault((v['t'], v['a'], v['b']), []).append(v)
        return [S.vtext(g[0]) + (' on %d layers' % len(g) if len(g) > 1 else '') for g in D.values()]

    def vtext(S, v): return '%s %s~%s %s %.3f<%s @%s [%s]%s' % (v['t'], v['a'], v['b'] or '', v['L'][:-3], v['got'], ln(v['need']), f2(v['at']), v['rule'], ' ' + '~'.join(filter(None, (S.B.items[x].net for x in (v['a'], v['b']) if x in S.B.items and S.B.items[x].net))) if v['t'] in ('clearance', 'short', 'hole') else '')

    def rules_(S, all=False, limit=20):
        """rule errors of the whole board that were not there when the session opened (all=True: every one)"""
        V = check.check(S.B, S.R) + check.courtyards(S.B); N = [v for v in V if all or check.key(v) not in S.base]; print('%d rule errors, %d new since open' % (len(V), sum(check.key(v) not in S.base for v in V))); S._out(S._vgroup(N), limit) if N else None

    def _along_edge(S, a, b):
        """odd angle that follows a board edge (within 3 degrees, 6 mm): the one place where it is right"""
        u = unit(a, b); l = LineString([a, b])
        for g in getattr(S.B.edge, 'geoms', [S.B.edge]):
            c = list(g.coords)
            for p, q in zip(c, c[1:]):
                if dist(p, q) > 1 and abs(u[0] * unit(p, q)[1] - u[1] * unit(p, q)[0]) < .053 and LineString([p, q]).distance(l) < 6: return True
        return False

    def style(S, ids=None, limit=12, quiet=False):
        """PCB style notes on given items (default: everything changed in this session). Rule numbers as in SKILL.md."""
        if ids is None: ids = {i for i in S.B.items if S.B.items[i] is not S.B.text_state.get(i)}
        o = []; node = {}; term = {(i.net, key(i.at)) for i in S.B.of('VP')}; my = [S.B.items[i] for i in ids if i in S.B.items]; nets = {i.net for i in my}
        for n in nets:
            for t in S.B.bynet(n):
                if t.k == 'T':
                    for e in 'ab': node.setdefault((n, t.layers[0], key(t.d[e])), []).append((t, t.d['b' if e == 'a' else 'a']))
        def onpad(n, L, p): q = Point(p); its, c, r, tr = S.B.idx(L); return any(its[j].net == n and its[j].k in 'PV' and c[j].distance(q) <= r[j] + 1e-3 for j in tr.query(q))
        seen = set()
        for t in my:
            if t.k == 'T' and not t.d.get('arc'):
                a, b, L, w = t.d['a'], t.d['b'], t.layers[0], t.d['w']
                if not is_octi(a, b) and not S._along_edge(a, b): o.append((0, 'R1 %s not octilinear @%s' % (t.id, f2(a))))
                if not any(abs(w - x) < 1e-6 for x in LADDER): o.append((0, 'R5 %s width %s is not on the ladder' % (t.id, ln(w))))
                deg = []
                for p in (a, b):
                    k = (t.net, L, key(p)); N = node.get(k, []); deg.append(len(N))
                    if k in seen: continue
                    seen.add(k)
                    if len(N) == 1 and not onpad(t.net, L, p) and not any(x.id != t.id and x.core.distance(Point(p)) < x.r for x in S.B.bynet(t.net) if x.k == 'T' and L in x.layers) and not any(fill.fillgeom(z, L).distance(Point(p)) < 1e-3 for z in S.B.bynet(t.net) if z.k == 'Z' and L in z.layers): o.append((1, 'dangling end %s @%s' % (t.id, f2(p))))
                    if len({round(x.d['w'], 3) for x, q in N}) > 1 and not onpad(t.net, L, p): o.append((1, 'R14 width changes %s on %s @%s' % ('/'.join(sorted({ln(x.d['w']) for x, q in N})), t.net, f2(p))))
                    if len(N) == 2:
                        g = turn(N[0][1], p, N[1][1])
                        if g > 91: o.append((0, 'R1 acute corner %s @%s' % (t.net, f2(p))))
                        elif g > 46 and not onpad(t.net, L, p): o.append((1, 'R1 90 degree corner %s @%s' % (t.net, f2(p))))
                if dist(a, b) < 2 * w and deg == [2, 2] and not onpad(t.net, L, a) and not onpad(t.net, L, b):
                    na, nb = [[q for x, q in node[(t.net, L, key(p))] if x.id != t.id] for p in (a, b)]
                    if na and nb and turn(na[0], a, b) > 40 and unit(na[0], a) == unit(b, nb[0]) or na and nb and abs(unit(na[0], a)[0] - unit(b, nb[0])[0]) + abs(unit(na[0], a)[1] - unit(b, nb[0])[1]) < 1e-3: o.append((1, 'R18 tiny jog %s %.2f mm @%s' % (t.net, dist(a, b), f2(a))))
            elif t.k == 'Z' and not t.d['teardrop']:
                P = t.d['outline']; n = len(P); sharp = sum(abs(turn(P[i - 1], P[i], P[(i + 1) % n]) - 45) > 1.5 for i in range(n))
                if sharp: o.append((1, 'ZR1 %s has %d corners that are not 135 degrees (zfix)' % (t.id, sharp)))
                if not (t.d['smooth'] == 'fillet' and t.d['radius']): o.append((1, 'R13 %s has no fillet' % t.id))
        for n in nets:
            k = sum(i.k == 'V' for i in S.B.bynet(n)); m = sum(i.k == 'V' and i.net == n for i in my)
            if m and k > 2 and not any(i.k == 'Z' for i in S.B.bynet(n)): o.append((1, 'A7 %s has %d vias' % (n, k)))
        o = [x[1] for x in sorted(set(o))]
        if not quiet: S._out(o or ['style ok'], limit)
        return o

    # ================================================================ transactions
    def _boxes(S, tx):
        """{layer: [boxes]} of everything a transaction touched"""
        bx = {}
        for k, (a, b) in tx.items():
            if k[0] == '@': continue
            if (a or b).k == 'Z' and a is not None and b is not None and bio.zkey(a) == bio.zkey(b): continue
            for i in (a, b):
                if i is None: continue
                g = Polygon(i.d['outline']).bounds if i.k in 'ZK' else (lambda c: (c[0] - i.r, c[1] - i.r, c[2] + i.r, c[3] + i.r))(i.core.bounds)
                for L in i.layers: bx.setdefault(L, []).append(box(*g))
        return bx

    def run(S, code, title='', allow=False, img=True, dry=False, estimate=True, env=None):
        """execute verbs as one transaction and report"""
        t0 = time.time(); S.B.tx = {}; buf = sio.StringIO(); err = None; ns = S.env(); ns.update(env or {})
        with contextlib.redirect_stdout(buf):
            try:
                lines = code if isinstance(code, str) else ''; exec(compile(lines, '<pcbdesk>', 'exec'), ns)
            except Reject as e: err = 'FAILED ' + str(e)
            except Exception as e:
                tb = [f.lineno for f in traceback.extract_tb(e.__traceback__) if f.filename == '<pcbdesk>']; err = 'ERROR line %s: %s: %s' % (tb[-1] if tb else '?', type(e).__name__, e)
                open(os.path.join(S.dir, 'error.log'), 'w').write(traceback.format_exc())
        out = buf.getvalue().rstrip()
        if err: S.B.revert(); S._moved = set(); return (out + '\n' if out else '') + err + ' (nothing changed)'
        tx = S.B.commit(); tx = {k: v for k, v in tx.items()}
        if not tx: return out or 'ok (%.1f s)' % (time.time() - t0)
        rep = [out] if out else []; S.n += 1; geo_ = {k: v for k, v in tx.items() if k[0] != '@'}; touched = [k for k, (a, b) in geo_.items() if b is not None and b.k in 'TVP']
        if any(a is not None and a.k == 'K' or b is not None and b.k == 'K' for a, b in geo_.values()): S.R._c.clear()
        gone = {k for k, (a, b) in geo_.items() if b is None}; mvf = {k[1:] for k in tx if k[0] == '@'}; V = (check.check(S.B, S.R, touched) if touched else []) + (check.courtyards(S.B, mvf) if mvf else []); vk = {check.key(v): v for v in V}; new = [v for k, v in vk.items() if k not in S.known]
        tset = set(touched) | gone | mvf; fixed = [k for k in S.known if (k[2] in tset or k[-1] in tset) and k not in vk and k[2] is not None]
        reject = bool(new) and not allow
        bx = S._boxes(tx); cut = []
        old_open = {}; old_c = {}; nets = {i.net for a, b in geo_.values() for i in (a, b) if i is not None and i.net}
        if len(geo_) > 60 and sum(v[1] is not None and v[1].k == 'Z' for v in geo_.values()) > 40: estimate = False; S.stale |= {z.id for z in S.B.of('Z') if any(l in bx for l in z.layers)}; rep.append('many zones at once: no fill estimate and no connection check, run fill() then opens()')
        if estimate and bx:
            S.B.tx = {}; old = {}
            for k, (a, b) in geo_.items(): old[k] = a
            cur = S.B.items; prev = dict(cur)
            for k, a in old.items():
                if a is None: prev.pop(k, None)
                else: prev[k] = a
            ch = fill.preview(S.B, S.R, bx, cut=cut); S.stale |= ch; tx2 = S.B.commit(); nets |= {S.B.items[z].net for z in ch if z in S.B.items and S.B.items[z].net}; cur = S.B.items
            S.B.items = prev; S.B._netidx = None; old_c = {n: S.clusters(n) for n in nets}; old_open = {n: len(c) for n, c in old_c.items()}; S.B.items = cur; S.B._netidx = None
            for k, (a, b) in tx2.items(): tx[k] = (tx[k][0] if k in tx else a, b)
        before = dict(S.B.items)
        for k, (a, b) in tx.items():
            if k[0] == '@': continue
            if a is None: before.pop(k, None)
            else: before[k] = a
        c = lambda f: ' '.join('%s%d%s' % (s, n, k) for k in 'TVZPG' for s, n in (('+', sum(a is None and b.k == k for a, b in geo_.values())), ('-', sum(b is None and a.k == k for a, b in geo_.values())), ('~', sum(a is not None and b is not None and b.k == k and k != 'P' for a, b in geo_.values()))) if n); fps = [k[1:] for k in tx if k[0] == '@']
        hd = len(rep); rep.append('#%d %s%s%s| %s | %s' % (S.n, '\0', c(0) + ' ', 'moved ' + ' '.join(fps[:6]) + ' ' if fps else '', ' '.join(sorted(nets))[:110], ' '.join(l[:-3] for l in S.B.cu if l in bx)))
        hum = [k for k in gone if k in S.B.text_state]
        if hum: rep[-1] += ' | removed %d objects that were on the board' % len(hum)
        rep.append('rules: %s%s' % ('ok' if not new else '%d NEW' % len(new), ', %d fixed' % len(fixed) if fixed else '')); G = S._vgroup(new); rep += ['  ' + x for x in G[:8]] + (['  ... %d more' % (len(G) - 8)] if len(G) > 8 else [])
        st = S.style(set(touched) | {k for k, (a, b) in geo_.items() if b is not None and b.k == 'Z' and (a is None or bio.zkey(a) != bio.zkey(b))}, quiet=True)
        if st: rep.append('style: ' + '; '.join(st[:6]) + (' ... +%d' % (len(st) - 6) if len(st) > 6 else ''))
        hard = [s for s in st if s.startswith('R1 ') and 'not octi' in s and any(s.split()[1] == k and geo_[k][0] is None for k in geo_)]
        if hard and not allow: reject = True; rep[-1] += '  <- illegal geometry'
        if estimate and bx:
            new_c = {n: S.clusters(n) for n in sorted(nets)}; oc = []
            for n, c in new_c.items():
                w = {i: k for k, g in enumerate(c) for i in g}; split = any(len({w[i] for i in g if i in w and S.B.items[i].k in 'PV'}) > 1 for g in old_c.get(n, ()))
                if split or old_open.get(n, 0) != len(c): oc.append((n, old_open.get(n, 0), len(c), split))
            if oc: rep.append('connections: ' + '; '.join('%s %d>%d islands%s' % (n, a, b, ' BROKEN' if k else ' (now complete)' if b == 1 else '') for n, a, b, k in sorted(oc, key=lambda x: not x[3])[:8]))
            if any(x[3] for x in oc) and not allow: reject = True
            cut = [x for x in cut if x[2] >= .5]
            if cut: rep.append('fill cut off: ' + '; '.join('%s %s %.1fmm2 @%s' % (S.B.items[z].net, L[:-3], a, f2(p)) for z, L, a, p in sorted(cut, key=lambda x: -x[2])[:4]))
        if img and bx: rep.append('image ' + S._diffimg(tx, before, bx, new, title))
        rep[hd] = rep[hd].replace('\0', 'REJECTED ' if reject else 'DRY ' if dry else '')
        if reject or dry:
            S.B.revert(tx); S.B.tx = {}; rep.append('rolled back%s' % ('' if dry else '; fix it, or run with --allow if it is meant to stay')); S.n -= 1
        else:
            for k in fixed: S.known.pop(k, None)
            for v in new: S.known[check.key(v)] = v
            S.hist.append((S.n, title, tx, fixed, [check.key(v) for v in new])); S.redo_ = []
        return '\n'.join(rep)

    def _diffimg(S, tx, before, bx, new, title):
        ch = {k: v for k, v in tx.items() if k[0] != '@' and not (v[0] is not None and v[1] is not None and v[0].k == 'Z' and bio.zkey(v[0]) == bio.zkey(v[1]))}; cnt = {}; silk = any((a or b).k == 'G' for a, b in ch.values())
        for a, b in ch.values():
            for i in (a, b):
                if i is not None and i.k in 'TZP':
                    for L in i.layers if i.k != 'P' or len(i.layers) < 3 else (): cnt[L] = cnt.get(L, 0) + 1
                elif i is not None and i.k == 'G': cnt[i.layers[0][0] + '.Cu'] = 1
        for v in new: cnt[v['L']] = cnt.get(v['L'], 0) + 5 if v['L'] else 0
        Ls = sorted([l for l in cnt if l in S.B.cu], key=lambda l: -cnt[l])[:4] or ['F.Cu', 'B.Cu']; Ls.sort(key=S.B.cu.index)
        cu = {l: v for l, v in bx.items() if l in Ls} or bx; U = unary_union([box(*q.bounds).buffer(4) for v in cu.values() for q in v]); G = [list(g.bounds) for g in getattr(U, 'geoms', [U])]
        while len(G) > 4:                                                     # far apart changes get a crop each, at most four
            k, l = min(((x, y) for x in range(len(G)) for y in range(x)), key=lambda t: box(*G[t[0]]).union(box(*G[t[1]])).envelope.area); a, b = G[k], G[l]; G = [g for x, g in enumerate(G) if x not in (k, l)] + [[min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])]]
        tot = shapely.total_bounds([box(*g) for g in G]); G = [list(tot)] if max(tot[2] - tot[0], tot[3] - tot[1]) < 40 else G; rows = []
        for g in sorted(G, key=lambda g: (g[1], g[0])):
            m = .06 * max(g[2] - g[0], g[3] - g[1]) - 2.8; reg = (g[0] - m, g[1] - m, g[2] + m, g[3] + m); bb = box(*g); hit = [l for l in Ls if any(q.intersects(bb) for q in bx.get(l, ()))] or Ls; rows += [(reg, l) for l in hit]
        f = os.path.join(S.dir, '%03d%s.png' % (S.n, 'r' if new else '')); return view.diff(S.B, before, rows[:8], f, '#%d %s' % (S.n, title), {k for k, (a, _) in ch.items() if a is not None}, {k for k, (_, q) in ch.items() if q is not None}, [(*v['at'], '%.2f<%s' % (v['got'], ln(v['need'])), v['L']) for v in new[:12]], silk=silk)

    def undo(S, n=1):
        for _ in range(n):
            if not S.hist: print('nothing to undo'); return
            k, t, tx, fixed, new = S.hist.pop(); S.B.revert(tx); S.B.tx = {}
            for x in new: S.known.pop(x, None)
            for x in fixed: S.known[x] = S.base.get(x) or dict(t='?')
            S.redo_.append((k, t, tx, fixed, new)); print('undid #%d %s' % (k, t))

    def redo(S):
        if not S.redo_: print('nothing to redo'); return
        k, t, tx, fixed, new = S.redo_.pop(); S.B.revert({a: (v[1], v[0]) for a, v in tx.items()}); S.B.tx = {}; S.hist.append((k, t, tx, fixed, new)); print('redid #%d %s' % (k, t))
        for x in fixed: S.known.pop(x, None)
        for x in new: S.known[x] = dict(t='?')

    def unsaved(S): return any(S.B.text_state.get(k) is not v and not (v.k == 'Z' and k in S.B.text_state and bio.zkey(v) == bio.zkey(S.B.text_state[k])) for k, v in S.B.items.items()) or bool(set(S.B.text_state) - set(S.B.items)) or any(S.B.fp_state.get(r) is not f for r, f in S.B.fps.items())

    def log(S): print('\n'.join('#%d %s (%d objects)' % (k, t, len(tx)) for k, t, tx, *_ in S.hist) or 'no edits')

    def changes(S):
        """everything that differs from the file on disk"""
        o = {}
        for i in set(S.B.items) | set(S.B.text_state):
            a, b = S.B.text_state.get(i), S.B.items.get(i)
            if a is b or (a is not None and b is not None and a.k == 'Z' and bio.zkey(a) == bio.zkey(b)): continue
            k = ('added' if a is None else 'removed' if b is None else 'changed', (a or b).k); o.setdefault(k, set()).add((a or b).net or i)
        print('\n'.join('%s %s: %s' % (*k, ' '.join(sorted(v))[:200]) for k, v in sorted(o.items())) or 'no changes'); m = [r for r, f in S.B.fps.items() if f is not S.B.fp_state[r]]; print('moved: ' + ' '.join(m)) if m else None

    # ================================================================ KiCad
    def fill(S, all=False):
        """exact KiCad fill of the zones that only have an estimate (all=True: every zone)"""
        S.B.tx = {}; t = time.time(); nets = {S.B.items[z].net for z in S.stale if z in S.B.items}; con = {n: len(S.clusters(n)) for n in nets if n}; ids = None if all else [z for z in S.stale if z in S.B.items]
        if ids == []: print('fills are exact already'); return
        F, ren = S.W.fill(ids); n = 0; d = 0.
        for i, f in F.items():
            z = S.B.items[i]
            if z.d['teardrop']: continue
            o = z.d['fills']; same = set(o) == set(f) and builtins_all(len(o[L]) == len(f[L]) and builtins_all(isinstance(p, (list, tuple)) and len(p) == len(q) and builtins_all(dist(u, v) < 2e-6 for u, v in zip(p, q)) for p, q in zip(o[L], f[L])) for L in f)
            if not same: d += sum(fill.fillgeom(z, L).symmetric_difference(fill.fillgeom(z.but(fills=f), L)).area for L in z.layers); S.B.set_(i, z.but(fills=f, approx=False)); n += 1
        tx = S.B.commit(); S.stale = set() if all else S.stale - set(F)
        if tx: S.hist.append((S.n, 'KiCad fill', tx, [], []))
        print('KiCad filled %d zones, %d changed, estimate was off by %.2f mm2 in total (%.1f s)' % (len(F), n, d, time.time() - t))
        S.B._netidx = None; br = [(n, c, len(S.clusters(n))) for n, c in con.items()]; br = [x for x in br if x[2] > x[1]]
        if br: print('BROKEN by the exact fill: ' + '; '.join('%s %d>%d islands' % x for x in br[:8]))
        if ren: print('KiCad WOULD RENAME %d tracks (they touch other copper): %s' % (len(ren), '; '.join('%s>%s' % (a, b) for u, a, b in ren[:5])))

    def save(S, out=None, exact=True, force=False):
        """write the board. Exact fills first; then the file is read back and compared with the session."""
        out = os.path.abspath(out) if out else S.path
        if out == S.path and getattr(S, 'pushed', False) and not force: raise Reject('these changes already live in pcbnew: save there (Ctrl+S), then stop and reopen this session')
        if out == S.path and os.path.getmtime(S.path) != S.mtime and not force: raise Reject('%s changed on disk since it was opened; reopen it (or save(force=True))' % os.path.basename(S.path))
        lock = os.path.join(os.path.dirname(out), '~' + os.path.basename(out) + '.lck')
        if os.path.exists(lock) and not force: raise Reject('the board is open in KiCad (%s). Use push() for a live copy, or close it there first' % os.path.basename(lock))
        if exact and S.stale: S.fill()
        T = bio.build(S.B); tmp = out + '.tmp'; open(tmp, 'w', encoding='utf-8', newline='').write(T); C = model.Board(tmp); bad = []
        sig = lambda i: (i.net, i.layers, i.d.get('a'), i.d.get('b'), i.d.get('w'), bool(i.d.get('free')), i.d.get('at') if i.k in 'VPG' else None, bio.zkey(i) if i.k == 'Z' else None)
        A = {i.uuid: i for i in S.B.items.values() if i.k in 'TVPZ' and i.uuid and not i.uuid.startswith('ee0')}; D = {i.uuid: i for i in C.items.values() if i.k in 'TVPZ' and i.uuid and not i.uuid.startswith('ee0')}
        bad = [u for u in set(A) ^ set(D)] + [u for u in set(A) & set(D) if str(sig(A[u])) != str(sig(D[u]))]
        if bad: raise RuntimeError('read-back differs in %d objects (%s); file not replaced, see %s' % (len(bad), ', '.join((A.get(u) or D.get(u)).id for u in bad[:4]), tmp))
        if out == S.path:
            bd = os.path.join(S.dir, 'backup'); os.makedirs(bd, exist_ok=True); f = os.path.join(bd, time.strftime('%Y%m%d_%H%M%S.kicad_pcb')); open(f, 'w', encoding='utf-8', newline='').write(S.B.text)
        os.replace(tmp, out); print('saved %s, read back identical (%d objects)' % (out, len(A)))
        if out == S.path: S.B.text = T; S.B.text_state = dict(S.B.items); S.B.fp_state = dict(S.B.fps); S.mtime = os.path.getmtime(out)

    def drc(S, limit=15, all=False):
        """KiCad DRC of the session state, only what is new against the board as opened"""
        if S.stale: S.fill()
        t = time.time(); T = bio.build(S.B); r = {}
        def go(k, x): r[k] = kicad.drc_keys(kicad.drc(x, S.path))
        th = [threading.Thread(target=go, args=('now', T))] + ([threading.Thread(target=go, args=('base', open(S.path, encoding='utf-8').read() if S.drcbase is None and not S.hist else S._opened()))] if S.drcbase is None else [])
        for x in th: x.start()
        for x in th: x.join()
        if 'base' in r: S.drcbase = r['base']
        if 'now' not in r or S.drcbase is None: raise RuntimeError('DRC did not run')
        new = [v for k, v in r['now'].items() if k not in S.drcbase]; print('KiCad DRC: %d items, %d new, %d gone since open (%.0f s)' % (len(r['now']), len(new), sum(k not in r['now'] for k in S.drcbase), time.time() - t)); S._out(new, limit) if new else None; return new

    def _opened(S): return S._text0

    def push(S, **kw):
        """copy the changes into a running pcbnew as one undoable step (KiCad IPC API). dry=True only counts, save=True also saves there"""
        from . import push as P
        if S.stale: S.fill()
        print(P.push(S, **kw))

    # ================================================================ pictures
    def view(S, area, layers='F.Cu,B.Cu', nets=None, title='', stack=False, big=False, silk=False, marks=(), out=None, zoom=None, pad=1.0):
        """picture of an area: box, footprint ref, net, or point (6 mm around). nets= highlights, big=True for a sharp picture for Anhad. marks [(x,y,'text')]"""
        if isinstance(area, str) and area not in S.B.fps and area not in S.B.items: nets = nets or area; g = shapely.total_bounds([i.core for n in S.nets_(area) for i in S.B.bynet(n) if i.k in 'TVP']); b = (g[0] - pad, g[1] - pad, g[2] + pad, g[3] + pad)
        elif isinstance(area, str) and area in S.B.fps: g = shapely.total_bounds([S.B.items[p].geom() for p in S.B.fps[area].pads]); b = (g[0] - 2 * pad, g[1] - 2 * pad, g[2] + 2 * pad, g[3] + 2 * pad)
        elif not isinstance(area, str) and len(area) == 4: b = area
        else: q = S.pt(area); b = (q[0] - 3, q[1] - 3, q[0] + 3, q[1] + 3)
        S.vn = getattr(S, 'vn', 0) + 1; f = out or os.path.join(S.dir, 'view%d.png' % S.vn)
        print('image ' + view.view(S.B, b, S.lay(layers), f, set(S.nets_(nets)) if nets else None, title, [(*S.pt(m[:2] if len(m) > 2 and not isinstance(m[0], str) else m[0]), str(m[-1])) for m in marks], stack, maxpx=1600 if big else 1100, scale=2 if big else 1, silk=silk, zoom=zoom))

    def env(S):
        n = {k: getattr(S, k) for k in dir(S) if not k.startswith('_') and callable(getattr(S, k)) and k not in HIDDEN + ('rules_', 'unsaved')}
        n['rules'] = S.rules_; n.update(S=S, B=S.B, math=math, pt=S.pt, ids=S.ids, defaults=S.defaults); S._text0 = getattr(S, '_text0', S.B.text); return n


from builtins import set as builtins_set, all as builtins_all                                      # noqa: E402  (fill() has a parameter named all)
