import sys, math, collections
sys.path.insert(0, '/mnt/user-data/outputs/PCBStyle/skill/anhad-pcb-style/tools')
from kparse import load_board
from zone_outline import kicad_fill
from style_audit import pad_poly, onlayer
from shapely.geometry import Polygon, Point, LineString, box
from shapely.ops import unary_union
import cairocffi as cairo

WIN = box(*map(float, sys.argv[1].split(','))) if len(sys.argv) > 1 else box(77.8, 176.6, 84.4, 182.2)
L = 'F.Cu'
U = '/mnt/user-data/uploads/LEDJacket/LEDJacket_PCB/CentralController/CentralController.kicad_pcb'
A = load_board(U); Bf = load_board('/tmp/cc_fix.kicad_pcb')
big = WIN.buffer(3)
def objs(B):
    pads = [p for f in B['footprints'] for p in f['pads'] if onlayer(p, L) and pad_poly(p).intersects(big)]
    segs = [t for t in B['segments'] if t['layer'] == L and LineString([t['a'], t['b']]).intersects(big) and math.dist(t['a'], t['b']) > 1e-6]
    vias = [v for v in B['vias'] if Point(v['at']).intersects(big)]
    zones = [z for z in B['zones'] if L in z['layers'] and not z['keepout'] and not z['teardrop'] and len(z['outline']) > 2 and Polygon(z['outline']).buffer(0).intersects(big)]
    return pads, segs, vias, zones
def copper(net, pads, segs, vias):
    g = [pad_poly(p) for p in pads if p['net'] == net] + [LineString([t['a'], t['b']]).buffer(t['w'] / 2) for t in segs if t['net'] == net] + [Point(v['at']).buffer(v['size'] / 2) for v in vias if v['net'] == net]
    return unary_union(g) if g else Polygon()
def emulate(B):
    pads, segs, vias, zones = objs(B); fills = {}
    for z in sorted(zones, key=lambda z: -z['priority']):
        cl = z['clearance'] or 0.15
        ko = [pad_poly(p).buffer(cl) for p in pads if p['net'] != z['net']] + [LineString([t['a'], t['b']]).buffer(t['w'] / 2 + cl) for t in segs if t['net'] != z['net']] + [Point(v['at']).buffer(v['size'] / 2 + cl) for v in vias if v['net'] != z['net']]
        ko += [f.buffer(cl) for (zz, f) in fills.items() if zz[0] != z['net'] and zz[1] > z['priority']]
        g = kicad_fill(z['outline'], z['radius'] or 0, z['min_thickness'] or 0.15, unary_union(ko), None, external_fillets=True)
        fills[(z['net'], z['priority'], id(z))] = g
    return fills, (pads, segs, vias, zones)
def stored(B):
    pads, segs, vias, zones = objs(B); fills = {}
    for z in zones:
        fills[(z['net'], z['priority'], id(z))] = unary_union([Polygon(p).buffer(0) for l, p in z['filled'] if l == L] or [Polygon()])
    return fills, (pads, segs, vias, zones)

S = 110; W, H = WIN.bounds[2] - WIN.bounds[0], WIN.bounds[3] - WIN.bounds[1]
PW, PH = int(W * S), int(H * S); TOP = 46
surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, PW * 2 + 30, PH + TOP + 10); ctx = cairo.Context(surf)
ctx.set_source_rgb(0.07, 0.08, 0.10); ctx.paint()
def path(g):
    gs = getattr(g, 'geoms', [g])
    for p in gs:
        if p.is_empty or p.geom_type != 'Polygon': continue
        for ring in [p.exterior] + list(p.interiors):
            c = list(ring.coords); ctx.move_to(*c[0])
            for q in c[1:]: ctx.line_to(*q)
            ctx.close_path()
def panel(ox, title, fills, objs_, show_outline):
    pads, segs, vias, zones = objs_
    ctx.save(); ctx.rectangle(ox, TOP, PW, PH); ctx.clip()
    ctx.translate(ox - WIN.bounds[0] * S, TOP - WIN.bounds[1] * S); ctx.scale(S, S)
    ctx.set_fill_rule(cairo.FILL_RULE_EVEN_ODD)
    for k, g in fills.items():
        ctx.set_source_rgba(0.80, 0.50, 0.20, 0.85) if k[0] == '+5V_ISH_LEDS' else ctx.set_source_rgba(0.55, 0.38, 0.22, 0.55)
        path(g.intersection(WIN.buffer(0.5))); ctx.fill()
    for t in segs:
        ctx.set_source_rgba(0.85, 0.55, 0.25, 0.9); ctx.set_line_width(t['w']); ctx.set_line_cap(cairo.LINE_CAP_ROUND)
        ctx.move_to(*t['a']); ctx.line_to(*t['b']); ctx.stroke()
    for p in pads:
        ctx.set_source_rgba(0.92, 0.80, 0.45, 0.95); path(pad_poly(p)); ctx.fill()
    for v in vias:
        ctx.set_source_rgba(0.90, 0.90, 0.88, 1); ctx.arc(v['at'][0], v['at'][1], v['size'] / 2, 0, 2 * math.pi); ctx.fill()
        ctx.set_source_rgb(0.07, 0.08, 0.10); ctx.arc(v['at'][0], v['at'][1], v['drill'] / 2 if v.get('drill') else 0.15, 0, 2 * math.pi); ctx.fill()
    if show_outline:
        for z in zones:
            if z['net'] != '+5V_ISH_LEDS': continue
            ctx.set_source_rgba(0.35, 0.85, 1.0, 0.95); ctx.set_line_width(0.012); ctx.set_dash([0.05, 0.035])
            c = z['outline']; ctx.move_to(*c[0]); [ctx.line_to(*q) for q in c[1:]]; ctx.close_path(); ctx.stroke(); ctx.set_dash([])
            for q in c: ctx.arc(q[0], q[1], 0.03, 0, 2 * math.pi); ctx.fill()
    ctx.restore()
    ctx.set_source_rgb(0.92, 0.92, 0.92); ctx.select_font_face('DejaVu Sans', 0, 0); ctx.set_font_size(15)
    for i, line in enumerate(title.split('\n')): ctx.move_to(ox + 4, 18 + 18 * i); ctx.show_text(line)
fa, oa = stored(A); fb, ob = emulate(Bf)
panel(0, 'BEFORE (as routed): no smoothing, min width 0.15\nsharp concave + outline corners', fa, oa, True)
panel(PW + 30, 'AFTER: 4-vertex grid outline (top/bottom edges moved 0.05) + KiCad Fillet R0.35,\nmin width 0.25 -> corner vias concentric; GND neck <0.25 above is dropped', fb, ob, True)
surf.write_to_png(sys.argv[2] if len(sys.argv) > 2 else '/home/claude/demo/zone_rule_demo.png')
print('ok', PW * 2 + 30, PH + TOP + 10)
