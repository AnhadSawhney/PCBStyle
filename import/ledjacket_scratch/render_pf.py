"""render pathfinder output over board geometry. usage: render_pf.py geom.json spec.json out.png [x0,y0,x1,y1] [pxmm]"""
import json, sys, math
try:
    import cairocffi as cairo
except Exception:
    import cairo
G = json.load(open(sys.argv[1])); S = json.load(open(sys.argv[2])); out = sys.argv[3]
ex = G['edges']
bb = [min(min(e[0], e[2]) for e in ex), min(min(e[1], e[3]) for e in ex), max(max(e[0], e[2]) for e in ex), max(max(e[1], e[3]) for e in ex)]
x0, y0, x1, y1 = [float(v) for v in sys.argv[4].split(',')] if len(sys.argv) > 4 and sys.argv[4] else bb
px = float(sys.argv[5]) if len(sys.argv) > 5 else 12
Wd, Ht = int((x1 - x0) * px), int((y1 - y0) * px)
s = cairo.ImageSurface(cairo.FORMAT_RGB24, Wd, Ht); c = cairo.Context(s)
c.set_source_rgb(.06, .06, .08); c.paint(); c.scale(px, px); c.translate(-x0, -y0)
c.set_line_cap(cairo.LINE_CAP_ROUND)
COL = {'F.Cu': (.85, .2, .2), 'B.Cu': (.2, .45, 1), 'In1.Cu': (.95, .75, .1), 'In4.Cu': (.2, .9, .4)}
c.set_source_rgba(.5, .5, .5, .25)
for t in G['tracks']: c.set_line_width(t[5]); c.move_to(t[1], t[2]); c.line_to(t[3], t[4]); c.stroke()
c.set_source_rgb(.8, .8, .3); c.set_line_width(0.1)
for e in ex: c.move_to(e[0], e[1]); c.line_to(e[2], e[3]); c.stroke()
c.set_source_rgba(.6, .6, .6, .6)
for v in G['vias']: c.arc(v[0], v[1], v[2] / 2, 0, 2 * math.pi); c.fill()
for p in S['paths']:
    c.set_source_rgb(*COL[p['layer']]); c.set_line_width(p['w']); pts = p['pts']
    c.move_to(*pts[0]); [c.line_to(*q) for q in pts[1:]]; c.stroke()
for p in S['paths']:
    c.set_source_rgb(1, 1, 1); c.arc(*p['pts'][0], .2, 0, 6.3); c.fill(); c.set_source_rgb(1, 0, 1); c.arc(*p['pts'][-1], .2, 0, 6.3); c.fill()
if len(sys.argv) > 6:
    lays = {p['layer'] for p in S['paths']}
    c.set_source_rgba(1, 0, 0, .8)
    for l, x, y in json.load(open(sys.argv[6])):
        if l in lays: c.arc(x, y, .12, 0, 6.3); c.fill()
c.identity_matrix(); c.set_font_size(14)
for k, (n, col) in enumerate(COL.items()): c.set_source_rgb(*col); c.move_to(10, 20 + 18 * k); c.show_text(n)
s.write_to_png(out)
