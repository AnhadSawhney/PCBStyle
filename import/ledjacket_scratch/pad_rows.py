"""List a footprint's pads grouped into rows. usage: pad_rows.py geom.json REF"""
import json, sys
d = json.load(open(sys.argv[1])); ref = sys.argv[2]
ps = [p for p in d['pads'] if p[1].split('.')[0] == ref]
rows = {}
for p in ps:
    cx = sum(q[0] for q in p[3]) / len(p[3]); cy = sum(q[1] for q in p[3]) / len(p[3])
    w = max(q[0] for q in p[3]) - min(q[0] for q in p[3]); h = max(q[1] for q in p[3]) - min(q[1] for q in p[3])
    rows.setdefault(round(cy, 1), []).append((round(cx, 3), p[1].split('.')[1], p[2], round(w, 2), round(h, 2), p[0]))
for y in sorted(rows):
    r = sorted(rows[y]); print('ROW y=%s n=%d size=%sx%s layer=%s' % (y, len(r), r[0][3], r[0][4], r[0][5]))
    print('  ' + '  '.join('%s:%s:%s' % (x, n, net.replace('/', '')) for x, n, net, *_ in r))
