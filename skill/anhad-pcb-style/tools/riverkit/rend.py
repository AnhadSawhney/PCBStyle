"""Render a board dump (dump.py JSON or a vboard.py virtual board) to PNG; routing specs can be overlaid before they are applied.
usage: rend.py dump.json out.png x0,y0,x1,y1 pxmm LAYERS(comma) [--spec spec.json ...] [--nozone] [--grid MM]
               [--labels] [--short 'RE_N_=R,DI_=D'] [--refs [REGEX]] [--dim A] [--annot notes.json]
  --dim     alpha of the existing tracks (default 0.85); use 0.3 under an --annot overlay
  --annot   option / decision pictures: JSON {title, legend:[{color,text}], paths:[{pts,color,w,dash}],
            marks:[{at,kind:via|ring|x,color,r}], notes:[{text,at,to,color}], legend_at:[x,y], font_px}  (mm, colours r,g,b 0..1; note = box at 'at', leader to 'to')
  --labels  net name on every via of a net without a zone (--short: text replacements to keep labels small)
  --refs    footprint references (regex on the reference, default all)
Colours: one per layer for tracks; vias coloured by net class (net name without its digits); zone nets muted.
LOOK at the result: per layer, whole board and every dense region."""
import json, sys, re, math, argparse
import cairocffi as cairo
ap = argparse.ArgumentParser()
ap.add_argument('dump'); ap.add_argument('out'); ap.add_argument('region'); ap.add_argument('pxmm', type=float); ap.add_argument('layers')
ap.add_argument('--labels', action='store_true'); ap.add_argument('--spec', action='append', default=[]); ap.add_argument('--nozone', action='store_true')
ap.add_argument('--dim', type=float, default=0.85); ap.add_argument('--annot', default=None)
ap.add_argument('--refs', nargs='?', const='.', default=None); ap.add_argument('--grid', type=float, default=0); ap.add_argument('--short', default='')
a = ap.parse_args()
d = json.load(open(a.dump))
x0, y0, x1, y1 = map(float, a.region.split(',')); s = a.pxmm
layers = a.layers.split(',')
W, H = int((x1 - x0) * s), int((y1 - y0) * s)
surf = cairo.ImageSurface(cairo.FORMAT_RGB24, W, H); ctx = cairo.Context(surf)
ctx.set_source_rgb(0.05, 0.05, 0.07); ctx.paint(); ctx.scale(s, s); ctx.translate(-x0, -y0)
ctx.set_line_cap(cairo.LINE_CAP_ROUND); ctx.set_line_join(cairo.LINE_JOIN_ROUND)
import colorsys, zlib
LC = {'F.Cu': (0.9, 0.2, 0.2), 'In1.Cu': (0.9, 0.8, 0.1), 'In2.Cu': (0.2, 0.8, 0.3), 'In3.Cu': (0.85, 0.35, 0.85), 'In4.Cu': (0.2, 0.8, 0.8), 'B.Cu': (0.25, 0.5, 1.0)}
for _k, _l in enumerate(d['layers']): LC.setdefault(_l, colorsys.hsv_to_rgb((_k * 0.61) % 1, 0.7, 0.9))
ZN = {z['net'] for z in d.get('zones', [])}
def hue(key, sat, val): return colorsys.hsv_to_rgb((zlib.crc32(key.encode()) % 360) / 360.0, sat, val)
def netcol(n, lay):
    if n.upper().startswith('GND') or n == '': return (0.35, 0.35, 0.35)
    if n in ZN: return hue(re.sub(r'\d+$', '', n), 0.6, 0.5)
    return LC[lay]
def inr(x, y, m=2): return x0 - m <= x <= x1 + m and y0 - m <= y <= y1 + m
def poly(pts):
    ctx.move_to(*pts[0])
    for p in pts[1:]: ctx.line_to(*p)
    ctx.close_path()
if not a.nozone:
    for z in d['zones']:
        for lay in layers:
            for f in z['fills'].get(lay, []):
                c = netcol(z['net'], lay); ctx.set_source_rgba(c[0], c[1], c[2], 0.35)
                poly(f['o'])
                for h in f['h']: poly(h)
                ctx.set_fill_rule(cairo.FILL_RULE_EVEN_ODD); ctx.fill()
ctx.set_source_rgb(1, 1, 0.3); ctx.set_line_width(0.08)
for e in d['edges']:
    ctx.move_to(e[0], e[1]); ctx.line_to(e[2], e[3]); ctx.stroke()
for p in d['pads']:
    if not inr(p['x'], p['y']): continue
    for lay in layers:
        if lay in p['poly'] and p['poly'][lay]:
            c = netcol(p['net'], lay); ctx.set_source_rgba(c[0], c[1], c[2], 0.9); poly(p['poly'][lay][0]); ctx.fill()
        elif p['pth'] and p['poly']:
            ctx.set_source_rgba(0.6, 0.6, 0.6, 0.9); poly(list(p['poly'].values())[0][0]); ctx.fill()
    if p['pth']:
        ctx.set_source_rgb(0, 0, 0); ctx.arc(p['x'], p['y'], max(p['drill'][0], 0.1) / 2, 0, 7); ctx.fill()
def seg(t, alpha=1.0, col=None):
    c = col or netcol(t['net'], t['layer']); ctx.set_source_rgba(c[0], c[1], c[2], alpha); ctx.set_line_width(t['w'])
    ctx.move_to(t['x1'], t['y1']); ctx.line_to(t['x2'], t['y2']); ctx.stroke()
for lay in reversed(layers):
    for t in d['tracks']:
        if t['layer'] == lay and (inr(t['x1'], t['y1']) or inr(t['x2'], t['y2'])): seg(t, a.dim)
def vcol(n):
    if n.upper().startswith('GND') or n == '': return (0.45, 0.45, 0.45)
    if n in ZN: return hue(re.sub(r'\d+$', '', n), 0.7, 0.7)
    return hue(re.sub(r'\d+', '', n), 0.75, 1.0)          # one colour per net class (name without digits)
for v in d['vias']:
    if not inr(v['x'], v['y']): continue
    ctx.set_source_rgb(*vcol(v['net'])); ctx.arc(v['x'], v['y'], v['d'] / 2, 0, 7); ctx.fill()
    ctx.set_source_rgb(0, 0, 0); ctx.arc(v['x'], v['y'], v['drill'] / 2 * (0.5 if a.labels else 1), 0, 7); ctx.fill()
for si, sp in enumerate(a.spec):
    S = json.load(open(sp))
    for k, pth in enumerate(S.get('paths', [])):
        if pth['layer'] not in layers: continue
        c = LC[pth['layer']]
        ctx.set_source_rgba(min(1, c[0] + 0.3), min(1, c[1] + 0.3), min(1, c[2] + 0.3), 1); ctx.set_line_width(pth.get('w') or 0.25)
        ctx.move_to(*pth['pts'][0])
        for p in pth['pts'][1:]: ctx.line_to(*p)
        ctx.stroke()
    for v in S.get('vias', []):
        ctx.set_source_rgb(1, 1, 1); ctx.arc(v['at'][0], v['at'][1], v.get('d', 0.6) / 2, 0, 7); ctx.fill()
        ctx.set_source_rgb(1, 0, 0); ctx.arc(v['at'][0], v['at'][1], v.get('drill', 0.3) / 2, 0, 7); ctx.fill()
if a.grid:
    ctx.set_source_rgba(1, 1, 1, 0.18); ctx.set_line_width(0.03)
    g = a.grid; x = math.ceil(x0 / g) * g
    while x < x1: ctx.move_to(x, y0); ctx.line_to(x, y1); ctx.stroke(); x += g
    y = math.ceil(y0 / g) * g
    while y < y1: ctx.move_to(x0, y); ctx.line_to(x1, y); ctx.stroke(); y += g
    ctx.set_font_size(max(0.6, 12 / a.pxmm)); ctx.set_source_rgb(1, 1, 1)
    x = math.ceil(x0 / g) * g
    while x < x1: ctx.move_to(x + 0.05, y0 + max(0.7, 12 / a.pxmm)); ctx.show_text(f'{x:g}'); x += g
    y = math.ceil(y0 / g) * g
    while y < y1: ctx.move_to(x0 + 0.05, y - 0.05); ctx.show_text(f'{y:g}'); y += g
def short(n):
    n = n.split('/')[-1]
    for kv in filter(None, a.short.split(',')):
        k, v = kv.split('='); n = n.replace(k, v)
    return n
if a.labels:
    fs = max(0.2, 9 / a.pxmm); ctx.set_font_size(fs)
    for v in d['vias']:
        if inr(v['x'], v['y'], 0) and v['net'] not in ZN and v['net']:
            t = short(v['net']); ctx.set_source_rgb(0, 0, 0); ctx.move_to(v['x'] - 0.29, v['y'] + fs * 0.35); ctx.show_text(t)
if a.refs is not None:
    fs = max(0.5, 11 / a.pxmm); ctx.set_font_size(fs)
    for f in d['fps']:
        if inr(f['x'], f['y'], 0) and re.search(a.refs, f['ref']):
            ctx.set_source_rgb(0.5, 1, 0.5) if f['layer'] == d['layers'][0] else ctx.set_source_rgb(0.5, 0.8, 1)
            ctx.move_to(f['x'] - 0.8, f['y']); ctx.show_text(f['ref'])
if a.annot:
    A = json.load(open(a.annot)); px = 1.0 / s; WH = (1, 1, 1)
    for p in A.get('paths', []):
        ctx.set_source_rgba(*p.get('color', WH), p.get('alpha', 1)); ctx.set_line_width(p.get('w', 0.45))
        ctx.set_dash([p['dash'], p['dash']] if p.get('dash') else [])
        ctx.move_to(*p['pts'][0])
        for q in p['pts'][1:]: ctx.line_to(*q)
        ctx.stroke()
    ctx.set_dash([])
    for m in A.get('marks', []):
        x, y = m['at']; r = m.get('r', 0.6); c = m.get('color', WH); k = m.get('kind', 'ring')
        if k == 'via':
            ctx.set_source_rgb(*c); ctx.arc(x, y, r, 0, 7); ctx.fill(); ctx.set_source_rgb(0, 0, 0); ctx.arc(x, y, r / 2, 0, 7); ctx.fill()
        elif k == 'x':
            ctx.set_source_rgb(*c); ctx.set_line_width(3 * px)
            ctx.move_to(x - r, y - r); ctx.line_to(x + r, y + r); ctx.move_to(x - r, y + r); ctx.line_to(x + r, y - r); ctx.stroke()
        else:
            ctx.set_source_rgb(*c); ctx.set_line_width(2.5 * px); ctx.arc(x, y, r, 0, 7); ctx.stroke()
    fpx = A.get('font_px', 15); fs = fpx * px; ctx.select_font_face('Arial', cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD); ctx.set_font_size(fs)
    def box(x, y, lines, c):
        w = max(ctx.text_extents(l)[4] for l in lines) + 0.8 * fs; h = (len(lines) * 1.25 + 0.5) * fs
        ctx.set_source_rgba(0, 0, 0, 0.82); ctx.rectangle(x, y, w, h); ctx.fill()
        ctx.set_source_rgb(*c); ctx.set_line_width(1.5 * px); ctx.rectangle(x, y, w, h); ctx.stroke()
        for i, l in enumerate(lines): ctx.move_to(x + 0.4 * fs, y + (1.1 + 1.25 * i) * fs); ctx.show_text(l)
        return w, h
    for n in A.get('notes', []):
        c = n.get('color', WH); lines = n['text'].split('\n'); x, y = n['at']
        w = max(ctx.text_extents(l)[4] for l in lines) + 0.8 * fs; h = (len(lines) * 1.25 + 0.5) * fs
        if n.get('to'):
            tx, ty = n['to']; ex = min(max(tx, x), x + w); ey = min(max(ty, y), y + h)
            ctx.set_source_rgb(*c); ctx.set_line_width(1.8 * px); ctx.move_to(ex, ey); ctx.line_to(tx, ty); ctx.stroke(); ctx.arc(tx, ty, 3 * px, 0, 7); ctx.fill()
        box(x, y, lines, c)
    ty = y0 + 0.4 * fs
    if A.get('title'):
        ctx.set_font_size(fs * 1.35); t = A['title']; w = ctx.text_extents(t)[4]
        ctx.set_source_rgba(0, 0, 0, 0.85); ctx.rectangle(x0, y0, w + fs, fs * 2.1); ctx.fill(); ctx.set_source_rgb(1, 1, 1); ctx.move_to(x0 + 0.5 * fs, y0 + 1.5 * fs); ctx.show_text(t)
        ty = y0 + 2.4 * fs; ctx.set_font_size(fs)
    L = A.get('legend', [])
    if L:
        w = max(ctx.text_extents(e['text'])[4] for e in L) + 3.6 * fs; h = (len(L) * 1.35 + 0.4) * fs
        lx, ty = A.get('legend_at', (x0, ty))
        ctx.set_source_rgba(0, 0, 0, 0.82); ctx.rectangle(lx, ty, w, h); ctx.fill()
        for i, e in enumerate(L):
            yy = ty + (0.9 + 1.35 * i) * fs; ctx.set_source_rgb(*e['color']); ctx.set_line_width(0.3 * fs)
            ctx.set_dash([0.35 * fs, 0.25 * fs] if e.get('dash') else []); ctx.move_to(lx + 0.5 * fs, yy); ctx.line_to(lx + 2.6 * fs, yy); ctx.stroke(); ctx.set_dash([])
            ctx.set_source_rgb(1, 1, 1); ctx.move_to(lx + 3.1 * fs, yy + 0.35 * fs); ctx.show_text(e['text'])
surf.write_to_png(a.out); print(a.out, W, H)
