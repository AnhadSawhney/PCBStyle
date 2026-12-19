# Render geometry JSON (from pcb_dump_geom.py) with per-net highlighting.
# usage: netview.py geom.json out.png --layers In3.Cu,In4.Cu [--region x0,y0,x1,y1] [--hl regex[,regex..]] [--pxmm 20] [--nozones] [--labels]
import json, re, argparse, matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Polygon, Circle
ap = argparse.ArgumentParser(); ap.add_argument("geom"); ap.add_argument("out")
ap.add_argument("--layers", default="F.Cu"); ap.add_argument("--region"); ap.add_argument("--hl", default="")
ap.add_argument("--pxmm", type=float, default=12); ap.add_argument("--nozones", action="store_true"); ap.add_argument("--labels", action="store_true")
a = ap.parse_args(); d = json.load(open(a.geom))
layers = a.layers.split(","); hls = [re.compile(h) for h in a.hl.split(",") if h]
LC = {"F.Cu": "#c83434", "In1.Cu": "#c2c200", "In2.Cu": "#c239c2", "In3.Cu": "#2fb52f", "In4.Cu": "#d67a1c", "B.Cu": "#4d7fc4"}
HC = ["#00ffff", "#ffff00", "#ff00ff", "#00ff00", "#ff8800", "#ffffff", "#ff4444", "#4488ff", "#88ff88", "#ff88ff"]
def hcol(net):
    for i, h in enumerate(hls):
        if h.search(net or ""): return HC[i % len(HC)]
    return None
xs = [e[0] for e in d["edges"]] + [e[2] for e in d["edges"]]; ys = [e[1] for e in d["edges"]] + [e[3] for e in d["edges"]]
x0, y0, x1, y1 = map(float, a.region.split(",")) if a.region else (min(xs), min(ys), max(xs), max(ys))
W, H = (x1 - x0) * a.pxmm / 100, (y1 - y0) * a.pxmm / 100
fig = plt.figure(figsize=(W, H), dpi=100); ax = fig.add_axes([0, 0, 1, 1]); ax.set_facecolor("#101014")
ax.set_xlim(x0, x1); ax.set_ylim(y1, y0); ax.set_aspect("equal"); ax.axis("off"); fig.patch.set_facecolor("#101014")
dim = len(hls) > 0
if not a.nozones:
    for lay, net, pr, pts in d["zones"]:
        if lay in layers:
            c = hcol(net); ax.add_patch(Polygon(pts, closed=True, fc=c or LC[lay], alpha=0.35 if c else (0.12 if dim else 0.25), lw=0))
for lay, ref, net, pts, pth in d["pads"]:
    if lay in layers or (pth and lay == "F.Cu"):
        c = hcol(net); ax.add_patch(Polygon(pts, closed=True, fc=c or "#888888", alpha=1 if c else (0.35 if dim else 0.7), lw=0))
for lay in layers:
    for t in d["tracks"]:
        if t[0] != lay: continue
        c = hcol(t[6]); lwpt = t[5] * a.pxmm * 0.72
        ax.plot([t[1], t[3]], [t[2], t[4]], color=c or LC[lay], lw=lwpt, solid_capstyle="round", alpha=1 if c else (0.35 if dim else 0.9))
for v in d["vias"]:
    c = hcol(v[3]); ax.add_patch(Circle((v[0], v[1]), v[2] / 2, fc=c or "#d0d0d0", alpha=1 if c else (0.4 if dim else 0.9), lw=0))
    ax.add_patch(Circle((v[0], v[1]), 0.15, fc="#101014", lw=0))
for e in d["edges"]: ax.plot([e[0], e[2]], [e[1], e[3]], color="#e0e000", lw=0.8)
if a.labels:
    for v in d["vias"]:
        if x0 < v[0] < x1 and y0 < v[1] < y1 and v[3]: ax.text(v[0], v[1] - 0.4, v[3].replace("/", ""), fontsize=4, color="w", ha="center")
fig.savefig(a.out, dpi=100); print(a.out)
