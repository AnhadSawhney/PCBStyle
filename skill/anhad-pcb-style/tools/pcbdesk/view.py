"""Small captioned PNGs. diff(): one image per edit, before | after, one row per changed layer. view(): any region, for checking or for Anhad."""
import math
try: import cairocffi as cairo
except Exception: import cairo
import numpy as np, shapely
from shapely.geometry import Polygon, box

COL = {'F.Cu': (.90, .28, .25), 'B.Cu': (.30, .52, .95), 'In1.Cu': (.88, .78, .20), 'In2.Cu': (.35, .80, .42), 'In3.Cu': (.82, .42, .82), 'In4.Cu': (.30, .80, .80), 'In5.Cu': (.95, .60, .25), 'In6.Cu': (.66, .56, .95)}
BG = (.07, .08, .10); HI = (1, 1, 1); BAD = (1, .15, .55); ADD = (.55, 1, .45); DEL = (1, .45, .35)
ZOOM = (4, 6, 8, 12, 16, 24, 32, 48, 64, 90)


def col(L): return COL.get(L, (.7, .7, .7))


class Panel:
    def __init__(s, ctx, x, y, w, h, reg, px): s.c, s.x, s.y, s.w, s.h, s.reg, s.px = ctx, x, y, w, h, reg, px
    def X(s, x): return s.x + (x - s.reg[0]) * s.px
    def Y(s, y): return s.y + (y - s.reg[1]) * s.px

    def path(s, pts, close=False):
        s.c.move_to(s.X(pts[0][0]), s.Y(pts[0][1]))
        for p in pts[1:]: s.c.line_to(s.X(p[0]), s.Y(p[1]))
        if close: s.c.close_path()

    def poly(s, g, rgba, stroke=None, lw=1):
        s.c.new_path()
        for p in () if g.is_empty else ([g] if g.geom_type == 'Polygon' else [q for q in getattr(g, 'geoms', []) if q.geom_type == 'Polygon']):
            for r in [p.exterior] + list(p.interiors): s.path(np.asarray(r.coords), True)
        s.c.set_fill_rule(cairo.FILL_RULE_EVEN_ODD)
        if rgba: s.c.set_source_rgba(*rgba); s.c.fill_preserve() if stroke else s.c.fill()
        if stroke: s.c.set_source_rgba(*stroke); s.c.set_line_width(lw); s.c.stroke()

    def item(s, i, L, rgba, grow=0.0):
        g, r = i.shape(L); s.c.set_source_rgba(*rgba); s.c.set_line_cap(cairo.LINE_CAP_ROUND); s.c.set_line_join(cairo.LINE_JOIN_ROUND); r += grow
        if g.geom_type == 'Point': s.c.new_path(); s.c.arc(s.X(g.x), s.Y(g.y), max(r * s.px, .6), 0, 6.2832); s.c.fill()
        elif g.geom_type == 'LineString': s.c.new_path(); s.path(np.asarray(g.coords)); s.c.set_line_width(max(2 * r * s.px, .8)); s.c.stroke()
        else: s.poly(g.buffer(r) if r > 0 else g, rgba)

    def text(s, x, y, t, size=11, c=(1, 1, 1), center=True, bg=True, taken=None):
        s.c.select_font_face('DejaVu Sans', cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL); s.c.set_font_size(size); e = s.c.text_extents(t); w, h = e[2] + 4, size + 2
        X = x - w / 2 if center else x; Y = y - h / 2; X = min(max(X, s.x + 1), s.x + s.w - w - 1); Y = min(max(Y, s.y + 1), s.y + s.h - h - 1)
        if taken is not None:
            for dy in (0, h, -h, 2 * h, -2 * h, 3 * h, None):
                if dy is None: return False
                b = (X, Y + dy, X + w, Y + dy + h)
                if all(b[2] <= q[0] or b[0] >= q[2] or b[3] <= q[1] or b[1] >= q[3] for q in taken): Y += dy; taken.append(b); break
        if bg: s.c.set_source_rgba(.05, .06, .08, .78); s.c.rectangle(X, Y, w, h); s.c.fill()
        s.c.set_source_rgb(*c); s.c.move_to(X + 2, Y + h - 4); s.c.show_text(t); return True


def draw(P, B, items, L, hot=(), hotcol=HI, nets=None, marks=(), refs=True, names=True, caption='', silk=False, only=None, ghost=()):
    """one layer (or a list of layers drawn over each other) of a region. hot = item ids outlined, nets = names drawn bright, ghost = lanes as [(layer, pts, w)]"""
    c = P.c; Ls = [L] if isinstance(L, str) else list(L); reg = box(*P.reg); c.save(); c.rectangle(P.x, P.y, P.w, P.h); c.clip(); c.set_source_rgb(*BG); c.paint_with_alpha(1) if False else (c.rectangle(P.x, P.y, P.w, P.h), c.fill())
    P.poly(B.outline.intersection(reg.buffer(1)), (.115, .125, .15, 1), (.75, .75, .3, 1), 1.5)
    vis = [i for i in items.values() if i.k != 'Z' and i.k != 'K' and i.core is not None and any(l in i.layers for l in Ls)]
    if vis: vis = [vis[k] for k in shapely.STRtree([i.core for i in vis]).query(reg.buffer(3))]
    dim = nets is not None; taken = []
    from .fill import fillgeom
    for l in reversed(Ls):
        k = col(l)
        for z in sorted((i for i in items.values() if i.k == 'Z' and l in i.layers), key=lambda z: z.d['prio']):
            g = shapely.clip_by_rect(fillgeom(z, l), *reg.buffer(1).bounds)
            if g.is_empty: continue
            on = dim and z.net in nets; a = .17 if z.d['prio'] <= 8 else .42
            P.poly(g, (*k, .60 if on else a * (.6 if dim else 1)), (*k, .55 if z.d['prio'] > 8 or on else .25), .7)
            if z.id in hot: P.poly(Polygon(z.d['outline']), None, (*hotcol, .9), 1.6)
        for kind in 'TGP':
            for i in vis:
                if i.k != kind or l not in i.layers: continue
                on = not dim or i.net in nets; f = 1 if on else .33
                if i.id in hot: P.item(i, l, (*hotcol, .95), 1.6 / P.px)
                kk = tuple(min(1, v * 1.15 + .12) for v in k) if kind == 'P' else k
                P.item(i, l, (*[v * f for v in kk], 1))
    for i in vis:
        if i.k == 'V' and any(l in i.layers for l in Ls):
            f = 1 if not dim or i.net in nets else .4
            if i.id in hot: P.item(i, Ls[0], (*hotcol, .95), 1.8 / P.px)
            P.item(i, Ls[0], (.62 * f, .64 * f, .68 * f, 1)); c.set_source_rgb(*BG); c.new_path(); c.arc(P.X(i.d['at'][0]), P.Y(i.d['at'][1]), max(i.d['drill'] / 2 * P.px, .5), 0, 6.2832); c.fill()
        elif i.k == 'P' and i.d['hole']: P.poly(i.d['hole'][0].buffer(i.d['hole'][1]), (*BG, 1))
    for l, pts, w in ghost: c.new_path(); P.path(pts); c.set_source_rgba(*ADD, .55); c.set_line_width(max(w * P.px, 1)); c.stroke()
    side = 'F' if 'F.Cu' in Ls else 'B' if 'B.Cu' in Ls else None
    if silk and side:
        for f in B.fps.values():
            for lay, g, w in f.silk:
                if lay[0] == side and g.intersects(reg): c.set_source_rgba(.95, .95, .9, .8); _line(P, g, w)
        for i in items.values():
            if i.k == 'G' and i.layers[0] == side + '.SilkS' and i.core.intersects(reg):
                c.set_source_rgba(*(hotcol if i.id in hot else (.95, .95, .9)), .9)
                if i.d['gt'] == 'text': P.text(P.X(i.at[0]), P.Y(i.at[1]), i.d['text'].replace('\n', ' '), max(7, i.d['size'] * P.px * 1.1), (.95, .95, .9), bg=False)
                else: _line(P, i.core, i.d['w'])
    if refs and side and P.px >= 7:
        for r, f in B.fps.items():
            if f.layer[0] == side and P.reg[0] < f.x < P.reg[2] and P.reg[1] < f.y < P.reg[3] and '~' not in r: P.text(P.X(f.x), P.Y(f.y), r, 10 if P.px < 30 else 12, (1, .95, .6), taken=taken)
    if names and P.px >= 14:
        seen = set()
        for i in sorted(vis, key=lambda i: -i.core.length):
            if i.k == 'T' and i.net not in seen and (i.id in hot or (dim and i.net in nets)) and reg.contains(shapely.Point(i.at)): seen.add(i.net); P.text(P.X(i.at[0]), P.Y(i.at[1]), i.net, 10, (1, 1, 1), taken=taken)
    for n, m in enumerate(marks, 1):
        x, y = m[0], m[1]; c.set_source_rgb(*BAD); c.set_line_width(2); c.new_path(); c.arc(P.X(x), P.Y(y), max(7, .3 * P.px), 0, 6.2832); c.stroke()
        P.text(P.X(x) + 14, P.Y(y) - 12, m[2] if len(m) > 2 else str(n), 11, BAD, taken=taken)
    st = next(v for v in (.5, 1, 2, 5, 10, 20, 50) if v * P.px > 55); c.set_line_width(1)          # mm scale on the rim, so coordinates can be read off
    for ax in (0, 1):
        v = math.ceil(P.reg[ax] / st) * st
        while v < P.reg[ax + 2]:
            c.set_source_rgba(1, 1, 1, .5); t = ('%.1f' if st < 1 else '%.0f') % v
            if ax == 0: c.move_to(P.X(v), P.y + P.h); c.line_to(P.X(v), P.y + P.h - 5); c.stroke(); P.text(P.X(v), P.y + P.h - 12, t, 9, (.75, .78, .8))
            else: c.move_to(P.x, P.Y(v)); c.line_to(P.x + 5, P.Y(v)); c.stroke(); P.text(P.x + 18, P.Y(v), t, 9, (.75, .78, .8))
            v += st
    if caption: P.text(P.x + 3, P.y + 9, caption, 12, col(Ls[0]) if len(Ls) == 1 else (1, 1, 1), center=False)
    c.restore(); c.set_source_rgb(.3, .32, .36); c.set_line_width(1); c.rectangle(P.x + .5, P.y + .5, P.w - 1, P.h - 1); c.stroke()


def _line(P, g, w):
    for q in getattr(g, 'geoms', [g]):
        P.c.new_path()
        if q.geom_type == 'Polygon': P.path(np.asarray(q.exterior.coords), True); P.c.set_line_width(1); P.c.stroke()
        elif q.geom_type == 'LineString': P.path(np.asarray(q.coords)); P.c.set_line_width(max(w * P.px, 1)); P.c.set_line_cap(cairo.LINE_CAP_ROUND); P.c.stroke()


def frame(reg, maxw, maxh, minmm=6, zoom=None):
    """fixed zoom ladder: grow the region to minmm, take the largest step that fits"""
    x0, y0, x1, y1 = reg; cx, cy = (x0 + x1) / 2, (y0 + y1) / 2; w, h = max(x1 - x0, minmm), max(y1 - y0, minmm * .7)
    px = zoom or max([z for z in ZOOM if w * z <= maxw and h * z <= maxh] or [min(maxw / w, maxh / h)]); W, H = max(w, min(maxw / px, w * 1.3)), max(h, min(maxh / px, h * 1.15))
    return (cx - W / 2, cy - H / 2, cx + W / 2, cy + H / 2), px, int(W * px), int(H * px)


def surface(w, h, title, foot=''):
    top = 20 if title else 0; s = cairo.ImageSurface(cairo.FORMAT_RGB24, w, h + top + (16 if foot else 0)); c = cairo.Context(s); c.set_source_rgb(.03, .03, .04); c.paint()
    if title: P = Panel(c, 0, 0, w, 20, (0, 0, 1, 1), 1); P.text(4, 10, title, 12, (.95, .95, .95), center=False, bg=False)
    if foot: P = Panel(c, 0, h + top, w, 16, (0, 0, 1, 1), 1); P.text(4, h + top + 8, foot, 10, (.7, .75, .8), center=False, bg=False)
    return s, c, top


def diff(B, before, rows, out, title='', old=(), new=(), marks=(), silk=False):
    """rows = [(region, layer)]: before | after for each"""
    F = [(L, *frame(reg, 560, 420 if len(rows) < 3 else 300)) for reg, L in rows]; W = max(f[3] for f in F); s, c, y = surface(2 * W + 4, sum(f[4] + 4 for f in F), title, 'red outline: removed or changed   green outline: new   pink ring: rule error')
    for L, reg, px, w, h in F:
        mk = [m for m in marks if (len(m) < 4 or not m[3] or m[3] == L) and reg[0] < m[0] < reg[2] and reg[1] < m[1] < reg[3]]
        draw(Panel(c, 0, y, w, h, reg, px), B, before, L, old, DEL, caption='%s before' % L, silk=silk); draw(Panel(c, W + 4, y, w, h, reg, px), B, B.items, L, new, ADD, marks=mk, caption='%s after' % L, silk=silk); y += h + 4
    s.write_to_png(out); return out


def view(B, reg, layers, out, nets=None, title='', marks=(), stack=False, hot=(), maxpx=1100, scale=1, silk=False, zoom=None, refs=True, cols=None, ghost=()):
    n = 1 if stack else len(layers); cols = cols or (1 if n == 1 else 2); mw = (maxpx - 4 * (cols - 1)) // cols
    reg, px, w, h = frame(reg, mw, 900 if n <= 2 else 520, zoom=zoom); rows = math.ceil(n / cols)
    s = cairo.ImageSurface(cairo.FORMAT_RGB24, int((cols * (w + 4) - 4) * scale), int((rows * (h + 4) + (20 if title else 0)) * scale)); c = cairo.Context(s); c.scale(scale, scale); c.set_source_rgb(.03, .03, .04); c.paint(); top = 0
    if title: Panel(c, 0, 0, cols * (w + 4) - 4, 20, (0, 0, 1, 1), 1).text(4, 10, title, 12, (.95, .95, .95), center=False, bg=False); top = 20
    for k in range(n):
        L = layers if stack else layers[k]; gh = [g for g in ghost if stack or g[0] == L]
        draw(Panel(c, (k % cols) * (w + 4), top + (k // cols) * (h + 4), w, h, reg, px), B, B.items, L, hot, ADD, nets=nets, marks=marks, caption=' + '.join(L) if stack else L, silk=silk, refs=refs, ghost=gh)
    s.write_to_png(out); return out
