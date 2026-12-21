"""Re-home via-to-via spans between inner layers (spans.py) without rerouting, e.g. to give a power rail one whole plane back.
usage: layerplan.py dump.json plan.json --pref In1.Cu,In2.Cu,In4.Cu,In3.Cu [--rule 'LAYER_RE:NET_RE:TARGET' ...] [--clr 0.127]
                    [--into spec.json --out spec_plan.json] [-v]
  --rule  evaluated in order on (current layer, net) of each span; TARGET = a layer name or 'stay'. Rules are fixed decisions
          (a whole signal class that must sit on one layer). Use ';' instead of ':' as separator when a regex needs ':'.
  --pref  every span no rule matches goes, longest first, to the first layer of this list on which it clears everything
          already placed. Put the plane you want to keep whole LAST.
  --into/--out  add the 'relayer' list ([layer, x1, y1, x2, y2, new_layer] per track) to an apply spec for apply_board.py.
plan.json = {track uuid: layer}.  Run the power check on a scratch copy afterwards; this tool only guarantees clearance.
import: plan(d, pref, rules=(), clr=None) -> (plan, report lines);  relayer(d, plan) -> list"""
import json, sys, re, collections
from shapely.geometry import LineString
import spans as S
def plan(d, pref, rules=(), clr=None, verbose=False):
    clr = S.clearance(d, clr); layers = S.inner(d)
    T = {t['uuid']: t for t in d['tracks']}
    placed = collections.defaultdict(list)          # layer -> [(LineString, w, net)]
    def add(layer, uu):
        for u in uu:
            t = T[u]; placed[layer].append((LineString([(t['x1'], t['y1']), (t['x2'], t['y2'])]), t['w'], t['net']))
    def conflicts(layer, uu, where=None):
        bad = set()
        for u in uu:
            t = T[u]; g = LineString([(t['x1'], t['y1']), (t['x2'], t['y2'])])
            for (og, ow, on) in placed[layer]:
                if on != t['net'] and og.distance(g) < (t['w'] + ow) / 2 + clr - 1e-6:
                    bad.add(on)
                    if where is not None: where.append((on, round(g.centroid.x, 1), round(g.centroid.y, 1)))
        return bad
    out = {}; free = []
    def put(tgt, s):
        add(tgt, s['uuids'])
        for u in s['uuids']: out[u] = tgt
    rules = [(re.compile(a), re.compile(b), c) for a, b, c in rules]
    for L in layers:
        for s in S.spans(d, L, layers=layers, clr=clr):
            for lre, nre, tgt in rules:
                if lre.fullmatch(L) and nre.search(s['net']): put(L if tgt == 'stay' else tgt, s); break
            else: free.append((L, s))
    res = collections.Counter(); rep = []
    for L, s in sorted(free, key=lambda q: -q[1]['L']):
        for tgt in pref:
            if not conflicts(tgt, s['uuids']): break
        else: raise SystemExit('no layer for %s %s' % (s['net'], s['bbox']))
        put(tgt, s); res[tgt] += s['L']
        if tgt == pref[-1]:
            for o in pref[:-1]:
                w = []; conflicts(o, s['uuids'], w)
                xs = [q[1] for q in w]; ys = [q[2] for q in w]
                rep.append('      vs %s: %d hits, nets %s, x %.1f..%.1f y %.1f..%.1f' % (o, len(w), sorted(set(q[0] for q in w))[:6], min(xs), max(xs), min(ys), max(ys)))
        if tgt == pref[-1] or verbose: rep.append('%s %-20s L=%6.1f (%.1f,%.1f)-(%.1f,%.1f) was %s' % (tgt, s['net'], s['L'], *s['bbox'], L))
    rep.insert(0, 'free spans %d, length placed per layer %s' % (len(free), {k: round(v, 1) for k, v in res.items()}))
    return out, rep
def relayer(d, plan):
    return [[t['layer'], t['x1'], t['y1'], t['x2'], t['y2'], plan[t['uuid']]] for t in d['tracks'] if t['uuid'] in plan]
if __name__ == '__main__':
    a = sys.argv[1:]
    if len(a) < 2 or '--pref' not in a: raise SystemExit(__doc__)
    d = json.load(open(a[0])); opt = lambda k: a[a.index(k) + 1] if k in a else None
    rules = []
    for i, x in enumerate(a):
        if x == '--rule': rules.append(tuple(a[i + 1].split(';' if ';' in a[i + 1] else ':')))
    p, rep = plan(d, opt('--pref').split(','), rules, clr=float(opt('--clr')) if opt('--clr') else None, verbose='-v' in a)
    json.dump(p, open(a[1], 'w')); print('\n'.join(rep))
    if opt('--into'):
        sp = json.load(open(opt('--into'))); sp['relayer'] = relayer(d, p)
        json.dump(sp, open(opt('--out') or opt('--into'), 'w'))
        print('relayer entries', len(sp['relayer']), 'moving', sum(1 for r in sp['relayer'] if r[0] != r[5]))
