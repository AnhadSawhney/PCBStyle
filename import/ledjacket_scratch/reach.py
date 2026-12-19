"""Per-layer reachability for a 0.25 track @0.2 clearance: label free-space components and report which
of the given points share a component. usage: reach.py geom.json pts.json [--png prefix]
pts.json: {"layers":[...], "region":[x0,y0,x1,y1], "points":{"name":[x,y],...}}"""
import json, sys, math, numpy as np, cairocffi as cairo
from scipy import ndimage
G = json.load(open(sys.argv[1])); C = json.load(open(sys.argv[2]))
x0, y0, x1, y1 = C['region']; g = 0.05; W, CL = .25, .2; infl = CL + W / 2
NX, NY = int((x1 - x0) / g) + 1, int((y1 - y0) / g) + 1
for layer in C['layers']:
    s = cairo.ImageSurface(cairo.FORMAT_A8, NX, NY); c = cairo.Context(s); c.scale(1 / g, 1 / g); c.translate(-x0, -y0)
    c.set_line_cap(cairo.LINE_CAP_ROUND)
    c.set_line_width(2 * (0.5 + W / 2))
    for e in G['edges']: c.move_to(e[0], e[1]); c.line_to(e[2], e[3]); c.stroke()
    for t in G['tracks']:
        if t[0] == layer: c.set_line_width(t[5] + 2 * infl); c.move_to(t[1], t[2]); c.line_to(t[3], t[4]); c.stroke()
    for v in G['vias']: c.arc(v[0], v[1], v[2] / 2 + infl, 0, 2 * math.pi); c.fill()
    for p in G['pads']:
        if p[0] == layer or (p[4] and p[0] == 'F.Cu'):
            c.move_to(*p[3][0]); [c.line_to(*q) for q in p[3][1:]]; c.close_path(); c.set_line_width(2 * infl); c.fill_preserve(); c.stroke()
    for z in G['zones']:
        if z[0] == layer and z[1] not in C.get('pour_nets', ['GND', '+5V_ISH_LEDS']):
            c.move_to(*z[3][0]); [c.line_to(*q) for q in z[3][1:]]; c.close_path(); c.set_line_width(2 * infl); c.fill_preserve(); c.stroke()
    s.flush(); a = np.frombuffer(s.get_data(), np.uint8).reshape(NY, s.get_stride())[:, :NX] > 0
    lab, n = ndimage.label(~a)
    def comp(p):
        i, j = int((p[0] - x0) / g), int((p[1] - y0) / g)
        # via centres are blocked; look in a ring just outside the via for free cells
        best = set()
        for r in (0.3 + infl + 0.06,):
            for k in range(24):
                ii, jj = int(i + r / g * math.cos(k * math.pi / 12)), int(j + r / g * math.sin(k * math.pi / 12))
                if 0 <= ii < NX and 0 <= jj < NY and lab[jj, ii]: best.add(int(lab[jj, ii]))
        return sorted(best)
    print(layer, {k: comp(p) for k, p in C['points'].items()})
    if len(sys.argv) > 3:
        from PIL import Image
        rng = np.random.RandomState(1); col = rng.randint(40, 255, (n + 1, 3)).astype(np.uint8); col[0] = 0
        Image.fromarray(col[lab]).save(sys.argv[4] + layer + '.png')
