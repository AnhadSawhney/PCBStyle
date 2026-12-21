"""Pitch check inside routing specs: pairs of paths closer than --min (centre to centre) and where.
usage: clash.py [--min 0.399] spec.json ..."""
import json, sys
from shapely.geometry import LineString
from shapely.ops import nearest_points
args = sys.argv[1:]; MIN = 0.399
if args and args[0] == '--min': MIN = float(args[1]); args = args[2:]
for f in args:
    d = json.load(open(f))['paths']
    ls = [LineString(p['pts']) for p in d]
    print(f)
    for a in range(len(ls)):
        for b in range(a + 1, len(ls)):
            if d[a]['layer'] != d[b]['layer']: continue
            dist = ls[a].distance(ls[b])
            if dist < MIN:
                p, q = nearest_points(ls[a], ls[b])
                print('  %s x %s  d=%.2f at (%.2f,%.2f)' % (d[a]['pts'][0], d[b]['pts'][0], dist, p.x, p.y))
