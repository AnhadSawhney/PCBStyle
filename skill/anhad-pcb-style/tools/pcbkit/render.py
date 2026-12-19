"""Annotated PNG renders of a Board for human review.  CLI: python -m pcbkit.render board.kicad_pcb -o out.png [...]"""
import argparse, json, math, os, sys
try:
    import cairocffi as cairo
except Exception:  # Windows without the cairo DLL: pycairo
    import cairo

COL = {'F.Cu': (0.86, 0.2, 0.2), 'B.Cu': (0.2, 0.45, 0.95), 'In1.Cu': (0.9, 0.8, 0.15), 'In2.Cu': (0.25, 0.8, 0.35),
       'In3.Cu': (0.8, 0.35, 0.8), 'In4.Cu': (0.25, 0.8, 0.8), 'In5.Cu': (0.9, 0.55, 0.2), 'In6.Cu': (0.6, 0.6, 0.9)}
BG = (0.07, 0.08, 0.1)
MARKC = {'red': (1, .2, .2), 'yellow': (1, .9, .1), 'green': (.2, 1, .3), 'cyan': (.2, 1, 1), 'magenta': (1, .3, 1), 'white': (1, 1, 1), 'orange': (1, .6, .1)}


def _bbox(B):
    pts = [(e[0], e[1]) for e in B.edges] + [(e[2], e[3]) for e in B.edges]
    if not pts: pts = [(p['x'], p['y']) for p in B.pads] or [(0, 0), (10, 10)]
    xs, ys = zip(*pts)
    return [min(xs) - 1, min(ys) - 1, max(xs) + 1, max(ys) + 1]


def _nice_step(pxmm):
    for s in (1, 5, 10, 20):
        if s * pxmm >= 60: return s
    return 50


def _poly(ctx, pts):
    ctx.move_to(*pts[0])
    for p in pts[1:]: ctx.line_to(*p)
    ctx.close_path()


def _layer_panel(ctx, B, layer, region, pxmm, color, highlight, spec, marks, title, W, H, netlabels=False):
    x0, y0, x1, y1 = region
    ctx.save()
    ctx.rectangle(0, 0, W, H); ctx.clip()
    ctx.set_source_rgb(*BG); ctx.paint()
    ctx.save(); ctx.scale(pxmm, pxmm); ctx.translate(-x0, -y0)
    hl = set(highlight or [])
    dim = 0.35 if hl else 1.0
    # zones
    for z in B.zones:
        for poly in z.get('fills', {}).get(layer, []) or []:
            if len(poly) < 3: continue
            _poly(ctx, poly)
            a = 0.22 if (not hl or z['net'] in hl) else 0.08
            ctx.set_source_rgba(*color, a); ctx.fill()
    # edges
    ctx.set_line_width(max(0.1, 1.2 / pxmm)); ctx.set_source_rgb(0.9, 0.85, 0.3)
    for e in B.edges:
        ctx.move_to(e[0], e[1]); ctx.line_to(e[2], e[3])
    ctx.stroke()
    ctx.set_line_cap(cairo.LINE_CAP_ROUND)
    # tracks
    for t in B.tracks:
        if t['layer'] != layer: continue
        on = not hl or t['net'] in hl
        ctx.set_source_rgba(*color, 0.95 * (1 if on else 0.3) if on else 0.3)
        ctx.set_line_width(t['w']); ctx.move_to(*t['a']); ctx.line_to(*t['b']); ctx.stroke()
    # pads
    for p in B.pads:
        if layer not in p['layers'] or not p.get('poly'): continue
        on = not hl or p['net'] in hl
        _poly(ctx, p['poly']); ctx.set_source_rgba(*color, 0.85 if on else 0.3); ctx.fill()
        if p.get('drill'):
            ctx.arc(p['x'], p['y'], p['drill'] / 2, 0, 2 * math.pi); ctx.set_source_rgb(*BG); ctx.fill()
    # vias
    for v in B.vias:
        if layer not in v['layers']: continue
        on = not hl or v['net'] in hl
        ctx.arc(v['at'][0], v['at'][1], v['d'] / 2, 0, 2 * math.pi); ctx.set_source_rgba(0.75, 0.75, 0.8, 0.9 if on else 0.3); ctx.fill()
        ctx.arc(v['at'][0], v['at'][1], v['drill'] / 2, 0, 2 * math.pi); ctx.set_source_rgb(*BG); ctx.fill()
    # spec overlay
    if spec:
        for pa in spec.get('paths', []):
            if pa['layer'] != layer: continue
            pts = pa['pts']
            ctx.set_line_join(cairo.LINE_JOIN_ROUND)
            for width, c in ((pa.get('w', 0.25) + 0.12, (1, 1, 1)), (pa.get('w', 0.25), (0.3, 1, 0.4))):
                ctx.set_source_rgb(*c); ctx.set_line_width(width); ctx.move_to(*pts[0])
                for q in pts[1:]: ctx.line_to(*q)
                ctx.stroke()
        for v in spec.get('vias', []):
            d = v.get('d', 0.6); dr = v.get('drill', 0.3)
            ctx.arc(*v['at'], d / 2 + 0.06, 0, 2 * math.pi); ctx.set_source_rgb(1, 1, 1); ctx.fill()
            ctx.arc(*v['at'], d / 2, 0, 2 * math.pi); ctx.set_source_rgb(0.3, 1, 0.4); ctx.fill()
            ctx.arc(*v['at'], dr / 2, 0, 2 * math.pi); ctx.set_source_rgb(*BG); ctx.fill()
    ctx.restore()
    # screen-space annotations
    ctx.select_font_face('DejaVu Sans Mono'); 
    def sx(x): return (x - x0) * pxmm
    def sy(y): return (y - y0) * pxmm
    # grid ticks
    step = _nice_step(pxmm); ctx.set_font_size(11)
    ctx.set_line_width(1)
    gx = math.ceil(x0 / step) * step
    while gx <= x1:
        ctx.set_source_rgba(1, 1, 1, 0.07); ctx.move_to(sx(gx), 0); ctx.line_to(sx(gx), H); ctx.stroke()
        ctx.set_source_rgba(1, 1, 1, 0.6); ctx.move_to(sx(gx) + 2, 12); ctx.show_text(f'{gx:g}')
        gx += step
    gy = math.ceil(y0 / step) * step
    while gy <= y1:
        ctx.set_source_rgba(1, 1, 1, 0.07); ctx.move_to(0, sy(gy)); ctx.line_to(W, sy(gy)); ctx.stroke()
        ctx.set_source_rgba(1, 1, 1, 0.6); ctx.move_to(2, sy(gy) - 2); ctx.show_text(f'{gy:g}')
        gy += step
    # net labels for highlighted nets
    if hl:
        ctx.set_font_size(12); seen = set()
        for t in B.tracks:
            if t['layer'] == layer and t['net'] in hl and t['net'] not in seen:
                mx, my = (t['a'][0] + t['b'][0]) / 2, (t['a'][1] + t['b'][1]) / 2
                if x0 <= mx <= x1 and y0 <= my <= y1:
                    seen.add(t['net']); ctx.set_source_rgb(1, 1, 1); ctx.move_to(sx(mx) + 4, sy(my) - 4); ctx.show_text(t['net'])
    # spec net labels (one per net per layer, at the middle of its longest segment)
    if netlabels and spec:
        ctx.set_font_size(12); seen = set()
        for pa in spec.get('paths', []):
            if pa['layer'] != layer or pa['net'] in seen or len(pa['pts']) < 2: continue
            segs = list(zip(pa['pts'], pa['pts'][1:])); a_, b_ = max(segs, key=lambda s_: math.hypot(s_[1][0] - s_[0][0], s_[1][1] - s_[0][1]))
            mx, my = (a_[0] + b_[0]) / 2, (a_[1] + b_[1]) / 2
            if not (x0 <= mx <= x1 and y0 <= my <= y1): continue
            seen.add(pa['net']); txt = pa['net'].lstrip('/'); e = ctx.text_extents(txt)
            ctx.set_source_rgba(0, 0, 0, 0.7); ctx.rectangle(sx(mx) + 2, sy(my) - e[3] - 6, e[2] + 4, e[3] + 5); ctx.fill()
            ctx.set_source_rgb(0.6, 1, 0.65); ctx.move_to(sx(mx) + 4, sy(my) - 4); ctx.show_text(txt)
    # marks
    for m in marks or []:
        mx, my = m['at']
        if not (x0 <= mx <= x1 and y0 <= my <= y1): continue
        c = MARKC.get(m.get('color', 'red'), (1, .2, .2))
        ctx.set_source_rgb(*c); ctx.set_line_width(2); ctx.new_path(); ctx.arc(sx(mx), sy(my), 10, 0, 2 * math.pi); ctx.stroke()
        if m.get('text'):
            ctx.set_font_size(12); ctx.move_to(sx(mx) + 13, sy(my) - 8); ctx.show_text(str(m['text']))
    # scale bar
    L = _nice_step(pxmm) if pxmm * 5 < W / 2 else 1
    for L in (10, 5, 2, 1, 0.5):
        if L * pxmm < W / 3: break
    ctx.set_source_rgb(1, 1, 1); ctx.set_line_width(3)
    ctx.move_to(W - 20 - L * pxmm, H - 20); ctx.line_to(W - 20, H - 20); ctx.stroke()
    ctx.set_font_size(12); ctx.move_to(W - 20 - L * pxmm, H - 26); ctx.show_text(f'{L:g} mm')
    # legend
    if title == '\0nolegend': ctx.restore(); return
    ctx.set_source_rgb(*color); ctx.rectangle(8, H - 28, 14, 14); ctx.fill()
    ctx.set_source_rgb(1, 1, 1); ctx.set_font_size(14); ctx.move_to(28, H - 16)
    ctx.show_text(f'{layer}' + (f'  {title}' if title else ''))
    ctx.restore()


def render(B, out_png, layers=None, region=None, pxmm=None, highlight_nets=None, spec=None, marks=None, title=None, stack=False, maxpx=3000, netlabels=False):
    """Render copper layers. layers None -> all copper, one panel per layer (stacked vertically). stack=True -> one overlaid image.
    region=[x0,y0,x1,y1] mm; marks=[{'at':[x,y],'text':..,'color':'red'}]; spec = pcbkit spec dict drawn bright on top."""
    layers = list(layers) if layers else list(B.cu)
    region = list(region) if region else _bbox(B)
    x0, y0, x1, y1 = region
    if pxmm is None: pxmm = min(maxpx / (x1 - x0), 60.0)
    W, H = int((x1 - x0) * pxmm), int((y1 - y0) * pxmm)
    while W * H * (1 if stack else len(layers)) > 60e6 and pxmm > 1: pxmm *= 0.8; W, H = int((x1 - x0) * pxmm), int((y1 - y0) * pxmm)
    n = 1 if stack else len(layers)
    surf = cairo.ImageSurface(cairo.FORMAT_RGB24, W, H * n); ctx = cairo.Context(surf)
    if stack:
        ctx.set_source_rgb(*BG); ctx.paint()
        ctx.rectangle(0, 0, W, H); ctx.clip()
        # draw each layer overlay: render sequentially with additive-ish alpha by using panels on transparent bg
        tmp = cairo.ImageSurface(cairo.FORMAT_ARGB32, W, H)
        for i, l in enumerate(reversed(layers)):
            t = cairo.Context(tmp)
            _layer_panel(t, B, l, region, pxmm, COL.get(l, (.8, .8, .8)), highlight_nets, spec,
                         marks if i == len(layers) - 1 else None, '\0nolegend', W, H, netlabels) if i == 0 else \
                _layer_panel_overlay(t, B, l, region, pxmm, COL.get(l, (.8, .8, .8)), highlight_nets, spec,
                                     marks if i == len(layers) - 1 else None, '\0nolegend', W, H, netlabels)
        ctx.set_source_surface(tmp, 0, 0); ctx.paint()
        ctx.set_font_size(14); y = H - 16
        if title: ctx.set_source_rgb(1, 1, 1); ctx.move_to(8, 20); ctx.show_text(title)
        for k, l in enumerate(layers):
            ctx.set_source_rgb(*COL.get(l, (.8, .8, .8))); ctx.move_to(8, y - 18 * k); ctx.show_text(l)
    else:
        for i, l in enumerate(layers):
            ctx.save(); ctx.translate(0, i * H)
            _layer_panel(ctx, B, l, region, pxmm, COL.get(l, (.8, .8, .8)), highlight_nets, spec, marks, title, W, H, netlabels)
            ctx.restore()
    os.makedirs(os.path.dirname(os.path.abspath(out_png)), exist_ok=True)
    surf.write_to_png(out_png)
    return out_png


def _layer_panel_overlay(ctx, *a):
    # overlay variant: same drawing but without painting the opaque background
    import types
    class NoPaint:  # wrapper that ignores the first full-surface paint
        def __init__(s, c): s.c = c; s.skip = True
        def __getattr__(s, n): return getattr(s.c, n)
        def paint(s):
            if s.skip: s.skip = False; return
            s.c.paint()
    _layer_panel(NoPaint(ctx), *a)


def render_drc(B, report, out_png, region=None, types=None, layers=None, **kw):
    """Mark DRC violations (short type labels) and unconnected items on a stacked render."""
    marks = []
    for v in report.get('violations', []):
        if types and v['type'] not in types: continue
        it = v.get('items') or []
        if not it: continue
        p = it[0]['pos']; marks.append({'at': [p['x'], p['y']], 'text': v['type'][:14], 'color': 'red' if v['severity'] == 'error' else 'yellow'})
    if not types or 'unconnected' in types:
        for u in report.get('unconnected_items', []):
            it = u.get('items') or []
            if it: marks.append({'at': [it[0]['pos']['x'], it[0]['pos']['y']], 'text': 'unconn', 'color': 'magenta'})
    return render(B, out_png, layers=layers, region=region, marks=marks, stack=True, **kw)


def cli(argv=None):
    from . import board
    ap = argparse.ArgumentParser(prog='pcbtool render')
    ap.add_argument('board'); ap.add_argument('-o', '--out', required=True)
    ap.add_argument('--layers', help='comma list'); ap.add_argument('--region', help='x0,y0,x1,y1')
    ap.add_argument('--stack', action='store_true'); ap.add_argument('--nets', help='comma list of nets to highlight')
    ap.add_argument('--spec'); ap.add_argument('--marks', help='json file: list of marks'); ap.add_argument('--title')
    ap.add_argument('--drc', help='drc json report: mark violations'); ap.add_argument('--pxmm', type=float)
    ap.add_argument('--netlabels', action='store_true', help='label each spec path with its net')
    a = ap.parse_args(argv)
    B = board.load(a.board)
    kw = dict(layers=a.layers.split(',') if a.layers else None, region=[float(x) for x in a.region.split(',')] if a.region else None,
              pxmm=a.pxmm, title=a.title)
    if a.drc:
        render_drc(B, json.load(open(a.drc)), a.out, **kw)
    else:
        render(B, a.out, stack=a.stack, highlight_nets=a.nets.split(',') if a.nets else None,
               spec=json.load(open(a.spec)) if a.spec else None, marks=json.load(open(a.marks)) if a.marks else None, netlabels=a.netlabels, **kw)
    print(a.out); return 0


if __name__ == '__main__':
    sys.exit(cli())


# ---------------------------------------------------------------------------------------------------------------------
# `pcbtool ask`: annotated question packs (overview + zooms + per-option images + ask.md)
# ---------------------------------------------------------------------------------------------------------------------
NET_PAL = [(1, .35, .85), (.2, 1, .35), (1, .85, .1), (.1, .9, 1), (1, .5, .1), (.65, .5, 1), (.55, 1, .8), (1, .45, .45),
           (.8, 1, .2), (.4, .65, 1)]
OPT_PAL = [(.2, 1, .3), (1, .6, .05), (.1, 1, 1), (1, .2, 1), (1, 1, .2), (.6, .6, 1)]
FS = 15  # label font px (never scaled with zoom)


def _fnt(ctx, size=FS, bold=False):
    ctx.select_font_face('DejaVu Sans Mono', cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD if bold else cairo.FONT_WEIGHT_NORMAL)
    ctx.set_font_size(size)


def _wrap(ctx, text, maxw):
    lines = []
    for para in str(text).split('\n'):
        cur = ''
        for w in para.split():
            t = (cur + ' ' + w).strip()
            if ctx.text_extents(t)[4] > maxw and cur: lines.append(cur); cur = w
            else: cur = t
        lines.append(cur)
    return lines


class _Labeler:
    def __init__(self, ctx, view):  # view=(x0,y0,x1,y1) px where labels may go
        self.ctx, self.view, self.boxes = ctx, view, []

    def _free(self, b, pad=2):
        v = self.view
        if b[0] < v[0] or b[1] < v[1] or b[2] > v[2] or b[3] > v[3]: return False
        return all(b[2] + pad <= o[0] or b[0] - pad >= o[2] or b[3] + pad <= o[1] or b[1] - pad >= o[3] for o in self.boxes)

    def size(self, text):
        e = self.ctx.text_extents(text); fe = self.ctx.font_extents()
        return e[4] + 10, fe[2] + 6

    def cands(self, ax, ay, w, h, g):
        return [(ax + g, ay - h / 2), (ax - g - w, ay - h / 2), (ax - w / 2, ay - g - h), (ax - w / 2, ay + g),
                (ax + g, ay - g - h), (ax - g - w, ay - g - h), (ax + g, ay + g), (ax - g - w, ay + g)]

    def place(self, text, ax, ay, gaps=(8, 22, 40, 70), extra=()):
        w, h = self.size(text)
        for c in list(extra) + [c for g in gaps for c in self.cands(ax, ay, w, h, g)]:
            b = (c[0], c[1], c[0] + w, c[1] + h)
            if self._free(b): self.boxes.append(b); return b
        # fallback: clamp the first candidate into the view
        c = self.cands(ax, ay, w, h, 8)[0]; v = self.view
        x = min(max(c[0], v[0]), v[2] - w); y = min(max(c[1], v[1]), v[3] - h)
        b = (x, y, x + w, y + h); self.boxes.append(b); return b

    def draw(self, text, b, color, border=None):
        c = self.ctx
        c.rectangle(b[0], b[1], b[2] - b[0], b[3] - b[1]); c.set_source_rgba(0.03, 0.03, 0.05, 0.82); c.fill()
        if border:
            c.rectangle(b[0] + .5, b[1] + .5, b[2] - b[0] - 1, b[3] - b[1] - 1); c.set_source_rgb(*border); c.set_line_width(1.5); c.stroke()
        c.set_source_rgb(*color); fe = c.font_extents(); c.move_to(b[0] + 5, b[1] + 3 + fe[0]); c.show_text(text)


def _nearest_on_box(b, px, py):
    return (min(max(px, b[0]), b[2]), min(max(py, b[1]), b[3]))


def _fpinfo(B, ref):
    return next((f for f in B.footprints if f['ref'] == ref), None)


def _ref_bbox(B, ref, m=0.25):
    pts = [q for p in B.pads if p['ref'] == ref for q in (p.get('poly') or [(p['x'], p['y'])])]
    if not pts:
        f = _fpinfo(B, ref)
        return None if not f else [f['x'] - 1, f['y'] - 1, f['x'] + 1, f['y'] + 1]
    xs, ys = zip(*pts)
    return [min(xs) - m, min(ys) - m, max(xs) + m, max(ys) + m]


def _copper_base(ctx, B, layers, stack, dim, hl_nets, pxmm):
    """draw copper in layer colours (world coords already set). hl_nets: dict net->color drawn bright on top."""
    ctx.set_line_cap(cairo.LINE_CAP_ROUND); ctx.set_line_join(cairo.LINE_JOIN_ROUND)
    for i, layer in enumerate(reversed(layers)):
        col = COL.get(layer, (.8, .8, .8)); a = dim * (0.7 if stack else 1.0)
        for z in B.zones:
            for poly in z.get('fills', {}).get(layer, []) or []:
                if len(poly) >= 3: _poly(ctx, poly); ctx.set_source_rgba(*col, 0.16 * dim); ctx.fill()
        for t in B.tracks:
            if t['layer'] != layer or t['net'] in hl_nets: continue
            ctx.set_source_rgba(*col, a); ctx.set_line_width(t['w']); ctx.move_to(*t['a']); ctx.line_to(*t['b']); ctx.stroke()
        for p in B.pads:
            if layer in p['layers'] and p.get('poly') and p['net'] not in hl_nets:
                _poly(ctx, p['poly']); ctx.set_source_rgba(*col, a); ctx.fill()
        for v in B.vias:
            if layer in v['layers'] and v['net'] not in hl_nets:
                ctx.arc(v['at'][0], v['at'][1], v['d'] / 2, 0, 2 * math.pi); ctx.set_source_rgba(.75, .75, .8, a); ctx.fill()
    # bright nets on top
    for layer in reversed(layers):
        for t in B.tracks:
            if t['layer'] == layer and t['net'] in hl_nets:
                ctx.set_source_rgba(*hl_nets[t['net']], 1); ctx.set_line_width(t['w']); ctx.move_to(*t['a']); ctx.line_to(*t['b']); ctx.stroke()
        for p in B.pads:
            if layer in p['layers'] and p.get('poly') and p['net'] in hl_nets:
                _poly(ctx, p['poly']); ctx.set_source_rgba(*hl_nets[p['net']], 1); ctx.fill()
    for v in B.vias:
        if v['net'] in hl_nets and any(l in v['layers'] for l in layers):
            ctx.arc(v['at'][0], v['at'][1], v['d'] / 2, 0, 2 * math.pi); ctx.set_source_rgb(*hl_nets[v['net']]); ctx.fill()
    for p in B.pads:  # drills
        if p.get('drill') and any(l in p['layers'] for l in layers):
            ctx.arc(p['x'], p['y'], p['drill'] / 2, 0, 2 * math.pi); ctx.set_source_rgb(*BG); ctx.fill()
    for v in B.vias:
        if any(l in v['layers'] for l in layers):
            ctx.arc(v['at'][0], v['at'][1], v['drill'] / 2, 0, 2 * math.pi); ctx.set_source_rgb(*BG); ctx.fill()
    ctx.set_line_width(max(0.08, 1.5 / pxmm)); ctx.set_source_rgb(0.9, .85, .3)
    for e in B.edges: ctx.move_to(e[0], e[1]); ctx.line_to(e[2], e[3])
    ctx.stroke()


def _draw_spec(ctx, spec, layers, color, pxmm):
    ctx.set_line_join(cairo.LINE_JOIN_ROUND); ctx.set_line_cap(cairo.LINE_CAP_ROUND)
    for pa in spec.get('paths', []):
        if pa['layer'] not in layers: continue
        for width, c in ((pa.get('w', .25) + 3 / pxmm, (1, 1, 1)), (pa.get('w', .25), color)):
            ctx.set_source_rgb(*c); ctx.set_line_width(width); ctx.move_to(*pa['pts'][0])
            for q in pa['pts'][1:]: ctx.line_to(*q)
            ctx.stroke()
    for v in spec.get('vias', []):
        d, dr = v.get('d', .6), v.get('drill', .3)
        ctx.arc(*v['at'], d / 2 + 2 / pxmm, 0, 2 * math.pi); ctx.set_source_rgb(1, 1, 1); ctx.fill()
        ctx.arc(*v['at'], d / 2, 0, 2 * math.pi); ctx.set_source_rgb(*color); ctx.fill()
        ctx.arc(*v['at'], dr / 2, 0, 2 * math.pi); ctx.set_source_rgb(*BG); ctx.fill()


def _net_anchor_pts(B, net, layers, region, n=3, mind=1.5):
    """up to n anchor points (mm) along the copper of `net` inside region, preferring long segments, spread apart."""
    x0, y0, x1, y1 = region; cands = []
    for t in B.tracks:
        if t['net'] != net or t['layer'] not in layers: continue
        ax, ay, bx, by = *t['a'], *t['b']
        # clip midpoint of the visible part
        ts = [0, 1]; mx, my = (ax + bx) / 2, (ay + by) / 2
        L = math.hypot(bx - ax, by - ay)
        for k in range(1, 10):
            f = k / 10; px, py = ax + (bx - ax) * f, ay + (by - ay) * f
            if x0 + .5 < px < x1 - .5 and y0 + .5 < py < y1 - .5: mx, my = px, py; break
        else:
            continue
        cands.append((L, mx, my))
    cands.sort(reverse=True); out = []
    for L, x, y in cands:
        if all(math.hypot(x - a, y - b) >= mind for a, b in out): out.append((x, y))
        if len(out) >= n: break
    if not out:
        for p in B.pads:
            if p['net'] == net and x0 < p['x'] < x1 and y0 < p['y'] < y1: out.append((p['x'], p['y'])); break
    return out


def _grid_step(pxmm):
    for s in (0.5, 1, 2, 5, 10, 20, 50):
        if s * pxmm >= 70: return s
    return 100


def _fmt(v): return ('%.2f' % v).rstrip('0').rstrip('.') if abs(v - round(v)) > 1e-9 else '%d' % round(v)


def _stats_header(ctx, W, title, sub):
    _fnt(ctx, 18, True); lines = _wrap(ctx, title, W - 24)
    _fnt(ctx, 14); sl = _wrap(ctx, sub, W - 24) if sub else []
    return lines, sl


def _render_view(B, out, region, layers, stack, q, refs, nets, points, spec=None, spec_color=None, title_extra='', dim=0.5,
                 pxmm=None, label_layer=None):
    """One annotated zoom image. refs: list; nets: dict net->color; points: list (name,x,y)."""
    x0, y0, x1, y1 = region
    if pxmm is None: pxmm = min(max(40.0, 1600.0 / (x1 - x0)), 4200.0 / (x1 - x0), 140.0)
    VW, VH = int(round((x1 - x0) * pxmm)), int(round((y1 - y0) * pxmm))
    M = 44  # margin for tick labels
    tmp = cairo.ImageSurface(cairo.FORMAT_RGB24, 10, 10); tc = cairo.Context(tmp)
    W = VW + 2 * M
    ttl = 'Q: ' + q if q else ''
    ttl_lines, _ = _stats_header(tc, W, (title_extra + ('  —  ' if title_extra and ttl else '') + ttl).strip() or ' ', '')
    TH = 12 + 24 * len(ttl_lines) + 28
    # legend rows
    _fnt(tc, 14)
    legend = [('layer', l, COL.get(l, (.8, .8, .8))) for l in layers]
    if spec_color is not None: legend.append(('opt', 'proposed route (this option)', spec_color))
    legend += [('net', n + ('' ), c) for n, c in nets.items()]
    cols = max(1, W // 330); BH = 14 + 22 * (-(-len(legend) // cols)) + 40 if legend else 50
    H = TH + M + VH + M + BH
    surf = cairo.ImageSurface(cairo.FORMAT_RGB24, W, H); ctx = cairo.Context(surf)
    ctx.set_source_rgb(0.04, 0.04, 0.05); ctx.paint()
    vx, vy = M, TH + M
    # title bar
    ctx.set_source_rgb(0.14, 0.16, 0.22); ctx.rectangle(0, 0, W, TH); ctx.fill()
    _fnt(ctx, 18, True); ctx.set_source_rgb(1, 1, 1)
    for i, ln in enumerate(ttl_lines): ctx.move_to(12, 12 + 24 * i + 16); ctx.show_text(ln)
    _fnt(ctx, 14); lay = ('Layer: ' + label_layer) if label_layer else 'Layers: ' + ', '.join(layers)
    ctx.set_source_rgb(.75, .85, 1); ctx.move_to(12, TH - 9); ctx.show_text(lay + '   |   region %s,%s → %s,%s mm' % tuple(_fmt(v) for v in region))
    # view
    ctx.save(); ctx.rectangle(vx, vy, VW, VH); ctx.clip()
    ctx.set_source_rgb(*BG); ctx.paint()
    ctx.save(); ctx.translate(vx, vy); ctx.scale(pxmm, pxmm); ctx.translate(-x0, -y0)
    _copper_base(ctx, B, layers, stack, dim, nets, pxmm)
    if spec: _draw_spec(ctx, spec, layers, spec_color or OPT_PAL[0], pxmm)
    ctx.restore()
    sx = lambda x: vx + (x - x0) * pxmm; sy = lambda y: vy + (y - y0) * pxmm
    # grid
    st = _grid_step(pxmm); ctx.set_line_width(1)
    g = math.ceil(x0 / st) * st
    while g <= x1 + 1e-9:
        ctx.set_source_rgba(1, 1, 1, .09); ctx.move_to(sx(g), vy); ctx.line_to(sx(g), vy + VH); ctx.stroke(); g += st
    g = math.ceil(y0 / st) * st
    while g <= y1 + 1e-9:
        ctx.set_source_rgba(1, 1, 1, .09); ctx.move_to(vx, sy(g)); ctx.line_to(vx + VW, sy(g)); ctx.stroke(); g += st
    # refs outlines
    ctx.set_source_rgb(1, 1, 1); ctx.set_line_width(2); ctx.set_dash([9, 6])
    rbox = {}
    for r in refs:
        bb = _ref_bbox(B, r)
        if not bb: continue
        b = (sx(bb[0]), sy(bb[1]), sx(bb[2]), sy(bb[3]))
        cb = (max(b[0], vx), max(b[1], vy), min(b[2], vx + VW), min(b[3], vy + VH))
        if cb[0] >= cb[2] or cb[1] >= cb[3]: continue
        rbox[r] = (b, cb)
        ctx.rectangle(cb[0], cb[1], cb[2] - cb[0], cb[3] - cb[1]); ctx.stroke()
    ctx.set_dash([])
    ctx.restore()
    # frame + ticks on four sides
    _fnt(ctx, 13); ctx.set_source_rgb(.6, .6, .65); ctx.set_line_width(1.5); ctx.rectangle(vx, vy, VW, VH); ctx.stroke()
    g = math.ceil(x0 / st) * st
    while g <= x1 + 1e-9:
        lab = _fmt(g); w = ctx.text_extents(lab)[4]
        ctx.set_source_rgb(.8, .8, .85)
        ctx.move_to(sx(g) - w / 2, vy - 10); ctx.show_text(lab); ctx.move_to(sx(g) - w / 2, vy + VH + 20); ctx.show_text(lab)
        ctx.set_source_rgb(.6, .6, .65); ctx.move_to(sx(g), vy - 6); ctx.line_to(sx(g), vy); ctx.move_to(sx(g), vy + VH); ctx.line_to(sx(g), vy + VH + 6); ctx.stroke(); g += st
    g = math.ceil(y0 / st) * st
    while g <= y1 + 1e-9:
        lab = _fmt(g); w = ctx.text_extents(lab)[4]
        ctx.set_source_rgb(.8, .8, .85)
        ctx.move_to(vx - 8 - w, sy(g) + 5); ctx.show_text(lab); ctx.move_to(vx + VW + 8, sy(g) + 5); ctx.show_text(lab)
        ctx.set_source_rgb(.6, .6, .65); ctx.move_to(vx - 6, sy(g)); ctx.line_to(vx, sy(g)); ctx.move_to(vx + VW, sy(g)); ctx.line_to(vx + VW + 6, sy(g)); ctx.stroke(); g += st
    # labels (clipped to view)
    ctx.save(); ctx.rectangle(vx, vy, VW, VH); ctx.clip()
    _fnt(ctx, FS)
    L = _Labeler(ctx, (vx + 2, vy + 2, vx + VW - 2, vy + VH - 2))
    todo = []
    # points first (highest priority): crosshair + label
    for nm, px, py in points:
        if not (x0 <= px <= x1 and y0 <= py <= y1): continue
        X, Y = sx(px), sy(py)
        ctx.set_line_width(4); ctx.set_source_rgba(0, 0, 0, .8)
        for d in ((-1, 0, 1, 0), (0, -1, 0, 1)):
            ctx.move_to(X + d[0] * 18, Y + d[1] * 18); ctx.line_to(X + d[2] * 18, Y + d[3] * 18); ctx.stroke()
        ctx.set_line_width(2); ctx.set_source_rgb(1, 1, .2)
        for d in ((-1, 0, 1, 0), (0, -1, 0, 1)):
            ctx.move_to(X + d[0] * 16, Y + d[1] * 16); ctx.line_to(X + d[2] * 16, Y + d[3] * 16); ctx.stroke()
        ctx.arc(X, Y, 6, 0, 2 * math.pi); ctx.stroke()
        t = '%s (%.2f, %.2f)' % (nm, px, py); b = L.place(t, X, Y, gaps=(14, 30, 55)); L.draw(t, b, (1, 1, .2), (1, 1, .2))
    # ref labels with leader
    for r, (b, cb) in rbox.items():
        w, h = L.size(r); gap = 26
        cx, cy = (cb[0] + cb[2]) / 2, (cb[1] + cb[3]) / 2
        outs = [(cb[2] + gap, cy - h / 2), (cb[0] - gap - w, cy - h / 2), (cx - w / 2, cb[1] - gap - h), (cx - w / 2, cb[3] + gap),
                (cb[2] + gap, cb[1] - h - gap // 2), (cb[0] - gap - w, cb[1] - h - gap // 2), (cb[2] + gap, cb[3] + gap // 2),
                (cb[0] - gap - w, cb[3] + gap // 2),
                (cb[0] + 12, cb[1] + 12), (cb[2] - w - 12, cb[1] + 12), (cb[0] + 12, cb[3] - h - 12), (cb[2] - w - 12, cb[3] - h - 12)]
        # bbox taller than view: sweep along the box edges
        for k in range(1, 8):
            fx = cb[0] + (cb[2] - cb[0]) * k / 8; fy = cb[1] + (cb[3] - cb[1]) * k / 8
            outs += [(fx - w / 2, cb[1] + 14), (fx - w / 2, cb[3] - h - 14), (cb[0] + 14, fy - h / 2), (cb[2] - w - 14, fy - h / 2)]
        bb = None
        for c in outs:
            cand = (c[0], c[1], c[0] + w, c[1] + h)
            if L._free(cand): bb = cand; L.boxes.append(bb); break
        if bb is None: bb = L.place(r, cx, cy)
        lx, ly = _nearest_on_box(bb, cx, cy); ex, ey = _nearest_on_box(cb, (bb[0] + bb[2]) / 2, (bb[1] + bb[3]) / 2)
        ctx.set_source_rgb(1, 1, 1); ctx.set_line_width(1.5); ctx.move_to(lx, ly); ctx.line_to(ex, ey); ctx.stroke()
        ctx.arc(ex, ey, 3, 0, 2 * math.pi); ctx.fill()
        L.draw(r, bb, (1, 1, 1), (1, 1, 1))
    # net labels
    for n, c in nets.items():
        for (mx, my) in _net_anchor_pts(B, n, layers, region):
            X, Y = sx(mx), sy(my); b = L.place(n, X, Y); L.draw(n, b, c, c)
            bx, by = _nearest_on_box(b, X, Y)
            if math.hypot(bx - X, by - Y) > 3:
                ctx.set_source_rgb(*c); ctx.set_line_width(1.5); ctx.move_to(bx, by); ctx.line_to(X, Y); ctx.stroke()
    # option path layer tags
    if spec:
        for pa in spec.get('paths', []):
            if pa['layer'] not in layers or len(layers) < 2: continue
            pts = pa['pts']; m = pts[len(pts) // 2] if len(pts) % 2 else [(pts[len(pts) // 2 - 1][0] + pts[len(pts) // 2][0]) / 2, (pts[len(pts) // 2 - 1][1] + pts[len(pts) // 2][1]) / 2]
            if x0 <= m[0] <= x1 and y0 <= m[1] <= y1:
                t = '%s %s' % (pa.get('net', ''), pa['layer']); X, Y = sx(m[0]), sy(m[1]); b = L.place(t, X, Y)
                L.draw(t, b, spec_color or OPT_PAL[0], spec_color or OPT_PAL[0])
    ctx.restore()
    # bottom strip: legend + scale bar
    by = vy + VH + M
    _fnt(ctx, 14); cw = W // cols if legend else W
    for i, (kind, name, c) in enumerate(legend):
        X = 12 + (i % cols) * cw; Y = by + 8 + (i // cols) * 22
        ctx.set_source_rgb(*c); ctx.rectangle(X, Y, 18, 14); ctx.fill()
        ctx.set_source_rgb(1, 1, 1); ctx.move_to(X + 26, Y + 12); ctx.show_text(name)
    Lm = next((s for s in (20, 10, 5, 2, 1, 0.5) if s * pxmm < VW / 3), 0.5)
    sy0 = H - 24; ctx.set_source_rgb(1, 1, 1); ctx.set_line_width(4)
    ctx.move_to(W - 24 - Lm * pxmm, sy0); ctx.line_to(W - 24, sy0); ctx.stroke()
    ctx.move_to(W - 24 - Lm * pxmm, sy0 - 6); ctx.line_to(W - 24 - Lm * pxmm, sy0 + 6); ctx.move_to(W - 24, sy0 - 6); ctx.line_to(W - 24, sy0 + 6); ctx.set_line_width(2); ctx.stroke()
    t = '%s mm   (%.0f px/mm)' % (_fmt(Lm), pxmm); w = ctx.text_extents(t)[4]
    ctx.move_to(W - 24 - Lm * pxmm / 2 - w / 2, sy0 - 12); ctx.show_text(t)
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    surf.write_to_png(out); return out


def _render_overview(B, out, region, refs, nets, points, q, maxw=2000):
    bb = _bbox(B); bx0, by0, bx1, by1 = bb
    pxmm = min(maxw / (bx1 - bx0), 30.0); M = 20
    VW, VH = int((bx1 - bx0) * pxmm), int((by1 - by0) * pxmm)
    tmp = cairo.ImageSurface(cairo.FORMAT_RGB24, 10, 10); tc = cairo.Context(tmp)
    W = VW + 2 * M; lines, _ = _stats_header(tc, W, 'WHERE ON THE BOARD: ' + (q or ''), '')
    TH = 12 + 24 * len(lines) + 12; H = TH + VH + 2 * M
    surf = cairo.ImageSurface(cairo.FORMAT_RGB24, W, H); ctx = cairo.Context(surf)
    ctx.set_source_rgb(.04, .04, .05); ctx.paint(); ctx.set_source_rgb(.14, .16, .22); ctx.rectangle(0, 0, W, TH); ctx.fill()
    _fnt(ctx, 18, True); ctx.set_source_rgb(1, 1, 1)
    for i, ln in enumerate(lines): ctx.move_to(12, 12 + 24 * i + 16); ctx.show_text(ln)
    vx, vy = M, TH + M
    ctx.save(); ctx.rectangle(vx, vy, VW, VH); ctx.clip(); ctx.set_source_rgb(*BG); ctx.paint()
    ctx.translate(vx, vy); ctx.scale(pxmm, pxmm); ctx.translate(-bx0, -by0)
    _copper_base(ctx, B, list(B.cu), True, 0.55, nets, pxmm)
    ctx.restore()
    sx = lambda x: vx + (x - bx0) * pxmm; sy = lambda y: vy + (y - by0) * pxmm
    _fnt(ctx, FS); L = _Labeler(ctx, (vx + 2, vy + 2, vx + VW - 2, vy + VH - 2))
    x0, y0, x1, y1 = region
    ctx.set_source_rgb(1, .9, .1); ctx.set_line_width(4); ctx.rectangle(sx(x0), sy(y0), (x1 - x0) * pxmm, (y1 - y0) * pxmm); ctx.stroke()
    ab = (sx(x0), sy(y0), sx(x1), sy(y1)); L.boxes.append(ab)
    w, h = L.size('AREA'); _fnt(ctx, 20, True)
    t = 'AREA  %s,%s → %s,%s' % tuple(_fmt(v) for v in region); bw, bh = L.size(t)
    c = (ab[0], ab[1] - bh - 6, ab[0] + bw, ab[1] - 6)
    if not L._free(c, 0): c = (ab[0], ab[3] + 6, ab[0] + bw, ab[3] + 6 + bh)
    L.boxes.append(c); L.draw(t, c, (1, .9, .1), (1, .9, .1)); _fnt(ctx, FS)
    ctx.set_dash([9, 6])
    for r in refs:
        rb = _ref_bbox(B, r)
        if not rb: continue
        b = (sx(rb[0]), sy(rb[1]), sx(rb[2]), sy(rb[3]))
        ctx.set_source_rgb(1, 1, 1); ctx.set_line_width(2); ctx.rectangle(b[0], b[1], b[2] - b[0], b[3] - b[1]); ctx.stroke()
    ctx.set_dash([])
    for r in refs:
        rb = _ref_bbox(B, r)
        if not rb: continue
        cx, cy = sx((rb[0] + rb[2]) / 2), sy((rb[1] + rb[3]) / 2); bb2 = L.place(r, cx, cy, gaps=(30, 55, 85))
        ex, ey = _nearest_on_box(bb2, cx, cy)
        ctx.set_source_rgb(1, 1, 1); ctx.set_line_width(1.5); ctx.move_to(ex, ey); ctx.line_to(cx, cy); ctx.stroke(); L.draw(r, bb2, (1, 1, 1), (1, 1, 1))
    for nm, px, py in points:
        X, Y = sx(px), sy(py); ctx.set_source_rgb(1, 1, .2); ctx.set_line_width(2)
        ctx.move_to(X - 8, Y); ctx.line_to(X + 8, Y); ctx.move_to(X, Y - 8); ctx.line_to(X, Y + 8); ctx.stroke()
        b = L.place(nm, X, Y, gaps=(10, 30)); L.draw(nm, b, (1, 1, .2))
    ctx.set_source_rgb(.8, .8, .85); _fnt(ctx, 13)
    ctx.move_to(vx + 6, vy + VH - 6); ctx.show_text('board overview, all copper layers stacked (dim); mm origin top-left = %s, %s' % (_fmt(bx0), _fmt(by0)))
    surf.write_to_png(out); return out


def _parse_nets(B, s):
    if not s: return []
    if s.startswith('~'):
        import re; rx = re.compile(s[1:]); return sorted((n for n in B.nets if n and rx.search(n)), key=lambda n: (len(n), n))
    return [n for n in s.split(',') if n]


def _parse_points(s):
    out = []
    for item in (s or '').split(';'):
        if not item.strip(): continue
        nm, xy = item.split(':'); x, y = xy.split(','); out.append((nm.strip(), float(x), float(y)))
    return out


def ask(B, board_path, region, out_dir, question, refs=(), nets_arg=None, points_arg=None, options=(), marks=None, layers=None):
    os.makedirs(out_dir, exist_ok=True)
    layers = list(layers) if layers else list(B.cu)
    netl = _parse_nets(B, nets_arg); netc = {n: NET_PAL[i % len(NET_PAL)] for i, n in enumerate(netl)}
    pts = _parse_points(points_arg)
    for m in marks or []:  # marks.json entries become labelled points too
        pts.append((str(m.get('text') or 'M'), m['at'][0], m['at'][1]))
    refs = [r for r in refs if _fpinfo(B, r)]
    j = lambda f: os.path.join(out_dir, f)
    files = []  # (filename, caption)
    reg = list(region)
    files.append((_render_overview(B, j('overview.png'), reg, refs, netc, pts, question), 'Whole board with the area (yellow rectangle "AREA") and the referenced parts marked'))
    files.append((_render_view(B, j('area_stack.png'), reg, layers, True, question, refs, netc, pts, title_extra='All layers stacked'),
                  'Area zoom, chosen layers stacked (layer colours in legend)'))
    for l in layers:
        files.append((_render_view(B, j('area_%s.png' % l.replace('.', '_')), reg, [l], False, question, refs, netc, pts, title_extra=l, dim=0.8, label_layer=l),
                      'Area zoom, layer %s only' % l))
    optinfo = []
    for i, (nm, path) in enumerate(options):
        spec = json.load(open(path)); col = OPT_PAL[i % len(OPT_PAL)]
        lab = spec.get('note') or spec.get('tag') or os.path.basename(path)
        f = _render_view(B, j('option_%s.png' % nm), reg, layers, True, question, refs, netc, pts, spec=spec, spec_color=col,
                         title_extra='Option %s: %s' % (nm, lab), dim=0.4)
        files.append((f, 'Option %s: %s — proposed paths/vias in %s, all layers stacked' % (nm, lab, 'bright colour with white outline')))
        optinfo.append((nm, lab, spec))
    # --- ask.md
    x0, y0, x1, y1 = reg
    md = ['# Routing question', '', question or '(no question text)', '',
          '**Board:** `%s`  **Region:** x %s–%s, y %s–%s mm (%.1f × %.1f mm)  **Layers:** %s' % (os.path.basename(board_path), _fmt(x0), _fmt(x1), _fmt(y0), _fmt(y1), x1 - x0, y1 - y0, ', '.join(layers)), '',
          '## Images', '']
    for f, cap in files: md.append('- `%s` — %s' % (os.path.basename(f), cap))
    md += ['', '## Referenced items', '']
    if refs:
        md += ['| Ref | Centre (x, y) | Side | Pads | Pad bbox (x0,y0 – x1,y1) | Nets (first) |', '|---|---|---|---|---|---|']
        for r in refs:
            f = _fpinfo(B, r); bb = _ref_bbox(B, r) or [0, 0, 0, 0]; ps = [p for p in B.pads if p['ref'] == r]
            ns = sorted({p['net'] for p in ps if p['net']})
            md.append('| %s | %.2f, %.2f | %s | %d | %.2f,%.2f – %.2f,%.2f | %s |' % (r, f['x'] if f else 0, f['y'] if f else 0, f['layer'] if f else '?', len(ps), *bb, ', '.join(ns[:5]) + (' …' if len(ns) > 5 else '')))
        md.append('')
    if netl:
        md += ['| Net | Colour | Layers with copper in region | Tracks | Vias | Pads | Label anchors (x, y) |', '|---|---|---|---|---|---|---|']
        cname = lambda c: '#%02x%02x%02x' % tuple(int(v * 255) for v in c)
        for n in netl:
            tl = [t for t in B.tracks if t['net'] == n and any(x0 <= p[0] <= x1 and y0 <= p[1] <= y1 for p in (t['a'], t['b']))]
            vs = [v for v in B.vias if v['net'] == n and x0 <= v['at'][0] <= x1 and y0 <= v['at'][1] <= y1]
            ps = [p for p in B.pads if p['net'] == n and x0 <= p['x'] <= x1 and y0 <= p['y'] <= y1]
            ls = sorted({t['layer'] for t in tl}); an = _net_anchor_pts(B, n, layers, reg)
            md.append('| %s | %s | %s | %d | %d | %d | %s |' % (n, cname(netc[n]), ', '.join(ls) or '—', len(tl), len(vs), len(ps), '; '.join('%.1f, %.1f' % a for a in an) or '—'))
        md.append('')
    if pts:
        md += ['| Point | Coordinates (mm) | Copper at/near point (layer:net) |', '|---|---|---|']
        for nm, px, py in pts:
            near = set()
            for t in B.tracks:
                if t['layer'] in layers and _segd(px, py, *t['a'], *t['b']) <= t['w'] / 2 + .1: near.add('%s:%s' % (t['layer'], t['net']))
            for p in B.pads:
                if abs(p['x'] - px) < 3 and abs(p['y'] - py) < 3 and p.get('poly') and _inpoly(px, py, p['poly']):
                    near.update('%s:%s' % (l, p['net']) for l in p['layers'] if l in layers) if False else near.add('pad %s.%s:%s' % (p['ref'], p['num'], p['net']))
            for v in B.vias:
                if math.hypot(v['at'][0] - px, v['at'][1] - py) <= v['d'] / 2 + .1: near.add('via:%s' % v['net'])
            md.append('| %s | %.2f, %.2f | %s |' % (nm, px, py, ', '.join(sorted(near)) or 'empty / pour only'))
        md.append('')
    if optinfo:
        md += ['| Option | Description | Paths | Vias | Nets |', '|---|---|---|---|---|']
        for nm, lab, spec in optinfo:
            md.append('| %s | %s | %d | %d | %s |' % (nm, lab, len(spec.get('paths', [])), len(spec.get('vias', [])), ', '.join(sorted({p.get('net', '') for p in spec.get('paths', [])}))))
        md.append('')
    open(j('ask.md'), 'w').write('\n'.join(md))
    return [f for f, _ in files] + [j('ask.md')]


def _segd(px, py, ax, ay, bx, by):
    dx, dy = bx - ax, by - ay; L = dx * dx + dy * dy
    t = 0 if L == 0 else max(0, min(1, ((px - ax) * dx + (py - ay) * dy) / L))
    return math.hypot(px - ax - t * dx, py - ay - t * dy)


def _inpoly(x, y, poly):
    c = False; n = len(poly)
    for i in range(n):
        (ax, ay), (bx, by) = poly[i], poly[(i + 1) % n]
        if (ay > y) != (by > y) and x < (bx - ax) * (y - ay) / (by - ay) + ax: c = not c
    return c
