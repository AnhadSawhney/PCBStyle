# query geom json: q.py geom.json netregex [x0,y0,x1,y1]  -> vias, pads, track endpoints of matching nets
import json, re, sys
d = json.load(open(sys.argv[1])); rx = re.compile(sys.argv[2])
R = list(map(float, sys.argv[3].split(","))) if len(sys.argv) > 3 else None
inr = lambda x, y: R is None or (R[0] <= x <= R[2] and R[1] <= y <= R[3])
for v in d["vias"]:
    if rx.search(v[3]) and inr(v[0], v[1]): print("VIA", v[3], round(v[0], 3), round(v[1], 3))
seen = set()
for lay, ref, net, pts, pth in d["pads"]:
    if rx.search(net) and ref not in seen:
        xs = [p[0] for p in pts]; ys = [p[1] for p in pts]; cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
        if inr(cx, cy): seen.add(ref); print("PAD", net, ref, lay, round(cx, 3), round(cy, 3), "size", round(max(xs) - min(xs), 2), round(max(ys) - min(ys), 2))
for t in d["tracks"]:
    if rx.search(t[6]) and (inr(t[1], t[2]) or inr(t[3], t[4])):
        print("TRK", t[6], t[0], [round(t[1], 3), round(t[2], 3)], [round(t[3], 3), round(t[4], 3)], t[5])
