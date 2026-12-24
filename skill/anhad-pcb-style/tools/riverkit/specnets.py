"""specnets.py SPEC.json DUMP_AFTER.json [--pours NET:LAYER[,LAYER...] ...]

After a trial apply: every track segment and via the spec ADDED must exist in the board dump with the net the spec
asked for. KiCad silently renames copper that shorts onto another net, and a per-uuid net diff (before vs after) only
sees items that existed before the apply, so it misses renamed NEW copper. Also flags two vias at one position.

--pours counts the separate filled pieces of a net's zones per layer (area in mm2, largest first), to catch a plane that
several agents' specs cut in two together although each spec alone left it whole.

SPEC is the merged spec that was applied; DUMP_AFTER is dump.py of the board after apply + refill. Exit 1 on any problem."""
import argparse, collections, json, sys


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('spec'); ap.add_argument('dump')
    ap.add_argument('--pours', nargs='*', default=[], metavar='NET:LAYERS')
    a = ap.parse_args()
    spec = json.load(open(a.spec)); d = json.load(open(a.dump))
    R = lambda v: round(v * 1000)
    seg = collections.defaultdict(list)
    for t in d['tracks']:
        seg[(t['layer'],) + tuple(sorted([(R(t['x1']), R(t['y1'])), (R(t['x2']), R(t['y2']))]))].append(t)
    via = collections.defaultdict(list)
    for v in d['vias']: via[(R(v['x']), R(v['y']))].append(v)
    bad = n = 0
    for p in spec.get('paths', []):
        for p0, p1 in zip(p['pts'], p['pts'][1:]):
            if p0 == p1: continue
            n += 1
            hit = seg.get((p['layer'],) + tuple(sorted([(R(p0[0]), R(p0[1])), (R(p1[0]), R(p1[1]))])), [])
            if not hit: bad += 1; print('MISSING track', p['layer'], p['net'], p0, p1)
            elif not any(h['net'] == p['net'] for h in hit):
                bad += 1; print('NET CHANGED track', p['layer'], 'spec', p['net'], 'board', [h['net'] for h in hit], p0, p1)
    for v in spec.get('vias', []):
        n += 1; hit = via.get((R(v['at'][0]), R(v['at'][1])), [])
        if not hit: bad += 1; print('MISSING via', v['net'], v['at'])
        elif not any(h['net'] == v['net'] for h in hit):
            bad += 1; print('NET CHANGED via spec', v['net'], 'board', [h['net'] for h in hit], v['at'])
        elif len(hit) > 1: bad += 1; print('DUPLICATE via', v['at'], [h['net'] for h in hit])
    print('checked', n, 'added items; problems:', bad)
    if a.pours:
        from shapely.geometry import Polygon
        from shapely.ops import unary_union
        for item in a.pours:
            net, layers = item.rsplit(':', 1)
            for L in layers.split(','):
                polys = []
                for z in d['zones']:
                    if z['net'] != net: continue
                    for p in (z.get('fills') or {}).get(L, []):
                        g = Polygon(p['o'], p.get('h') or []).buffer(0)
                        if not g.is_empty: polys.append(g)
                u = unary_union(polys); gs = list(u.geoms) if hasattr(u, 'geoms') else ([] if u.is_empty else [u])
                ar = sorted((round(g.area, 1) for g in gs), reverse=True)
                print('%-16s %-7s pieces %2d  areas mm2 %s' % (net, L, len(ar), ar[:8]))
    sys.exit(1 if bad else 0)


if __name__ == '__main__':
    main()
