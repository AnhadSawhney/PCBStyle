import sys, math, collections, re
import os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from kparse import parse_sexpr, kids, kid, val, xy
import cairocffi as cairo
import numpy as np

def load_sch(path):
    root = parse_sexpr(open(path, encoding='utf-8').read())
    S = {'path': path, 'version': val(root, 'version'), 'paper': val(root, 'paper')}
    libs = {}
    ls = kid(root, 'lib_symbols')
    if ls:
        for s in kids(ls, 'symbol'):
            libs[s[1]] = s
    S['libs'] = libs
    syms = []
    for s in kids(root, 'symbol'):
        at = kid(s, 'at')
        props = {p[1]: p[2] for p in kids(s, 'property')}
        pvis = {}
        for p in kids(s, 'property'):
            eff = kid(p, 'effects')
            hid = ('hide' in p) or val(p, 'hide') == 'yes' or (eff is not None and ('hide' in eff or val(eff, 'hide') == 'yes'))
            pat = kid(p, 'at')
            pvis[p[1]] = (not hid, (float(pat[1]), float(pat[2])) if pat else None)
        mir = val(s, 'mirror')
        syms.append({'lib': val(s, 'lib_id'), 'x': float(at[1]), 'y': float(at[2]), 'rot': float(at[3]) if len(at) > 3 else 0,
                     'mirror': mir, 'props': props, 'pvis': pvis, 'unit': val(s, 'unit', cast=int, default=1)})
    S['symbols'] = syms
    S['wires'] = [[(float(p[1]), float(p[2])) for p in kids(kid(w, 'pts'), 'xy')] for w in kids(root, 'wire')]
    S['buses'] = len(kids(root, 'bus'))
    S['junctions'] = [xy(j, 'at') for j in kids(root, 'junction')]
    S['noconnects'] = [xy(j, 'at') for j in kids(root, 'no_connect')]
    def lab(n):
        at = kid(n, 'at'); eff = kid(n, 'effects'); font = kid(eff, 'font') if eff else None; sz = kid(font, 'size') if font else None
        return {'text': n[1], 'x': float(at[1]), 'y': float(at[2]), 'rot': float(at[3]) if len(at) > 3 else 0, 'size': float(sz[1]) if sz else None,
                'shape': val(n, 'shape')}
    S['labels'] = [lab(n) for n in kids(root, 'label')]
    S['glabels'] = [lab(n) for n in kids(root, 'global_label')]
    S['hlabels'] = [lab(n) for n in kids(root, 'hierarchical_label')]
    S['texts'] = []
    for t in kids(root, 'text'):
        at = kid(t, 'at'); eff = kid(t, 'effects'); font = kid(eff, 'font') if eff else None; sz = kid(font, 'size') if font else None
        S['texts'].append({'text': t[1], 'x': float(at[1]), 'y': float(at[2]), 'size': float(sz[1]) if sz else None,
                           'bold': (font is not None and ('bold' in font or val(font, 'bold') == 'yes'))})
    S['textboxes'] = len(kids(root, 'text_box'))
    S['rects'] = [(xy(r, 'start'), xy(r, 'end'), val(kid(r, 'stroke'), 'type') if kid(r, 'stroke') else None) for r in kids(root, 'rectangle')]
    S['polylines'] = []
    for p in kids(root, 'polyline'):
        pts = [(float(q[1]), float(q[2])) for q in kids(kid(p, 'pts'), 'xy')]
        st = kid(p, 'stroke')
        S['polylines'].append((pts, val(st, 'type') if st else None))
    S['sheets'] = len(kids(root, 'sheet'))
    tb = kid(root, 'title_block')
    S['title_block'] = {c[0]: c[1:] for c in tb[1:] if isinstance(c, list)} if tb else None
    return S

def xf(sym, x, y):
    # lib coords are y-up
    y = -y
    if sym['mirror'] == 'y': x = -x
    if sym['mirror'] == 'x': y = -y
    a = math.radians(sym['rot'])
    # rotate CCW on screen (y-down): (x,y) -> (x cos + y sin, -x sin + y cos)
    rx = x * math.cos(a) + y * math.sin(a)
    ry = -x * math.sin(a) + y * math.cos(a)
    return sym['x'] + rx, sym['y'] + ry

def lib_graphics(S, sym):
    L = S['libs'].get(sym['lib'])
    if L is None: return []
    out = []
    for sub in kids(L, 'symbol'):
        m = re.search(r'_(\d+)_(\d+)$', sub[1])
        if m and int(m.group(1)) not in (0, sym['unit']): continue
        for r in kids(sub, 'rectangle'):
            a, b = xy(r, 'start'), xy(r, 'end')
            out.append(('poly', [a, (b[0], a[1]), b, (a[0], b[1]), a]))
        for p in kids(sub, 'polyline'):
            out.append(('poly', [(float(q[1]), float(q[2])) for q in kids(kid(p, 'pts'), 'xy')]))
        for c in kids(sub, 'circle'):
            out.append(('circle', xy(c, 'center'), val(c, 'radius', cast=float)))
        for a in kids(sub, 'arc'):
            out.append(('poly', [xy(a, 'start'), xy(a, 'mid'), xy(a, 'end')]))
        for p in kids(sub, 'pin'):
            at = kid(p, 'at'); ln = val(p, 'length', cast=float, default=2.54)
            px, py, pr = float(at[1]), float(at[2]), float(at[3]) if len(at) > 3 else 0
            ex, ey = px + ln * math.cos(math.radians(pr)), py + ln * math.sin(math.radians(pr))
            out.append(('pin', [(px, py), (ex, ey)]))
    return out

def render(S, out, pxmm=8):
    xs = [p[0] for w in S['wires'] for p in w] + [s['x'] for s in S['symbols']]
    ys = [p[1] for w in S['wires'] for p in w] + [s['y'] for s in S['symbols']]
    x0, x1, y0, y1 = min(xs) - 15, max(xs) + 15, min(ys) - 15, max(ys) + 15
    s = min(pxmm, 3000 / (x1 - x0), 3000 / (y1 - y0))
    surf = cairo.ImageSurface(cairo.FORMAT_RGB24, int((x1 - x0) * s), int((y1 - y0) * s))
    ctx = cairo.Context(surf); ctx.set_source_rgb(0.98, 0.98, 0.96); ctx.paint()
    ctx.scale(s, s); ctx.translate(-x0, -y0)
    ctx.set_line_width(0.2)
    for (a, b, st) in S['rects']:
        ctx.set_source_rgb(0.2, 0.3, 0.7); ctx.set_dash([1, 0.6] if st in ('dash', 'dot', 'dash_dot') else [])
        ctx.rectangle(a[0], a[1], b[0] - a[0], b[1] - a[1]); ctx.stroke()
    ctx.set_dash([])
    for pts, st in S['polylines']:
        ctx.set_source_rgb(0.2, 0.3, 0.7); ctx.set_dash([1, 0.6] if st in ('dash', 'dot') else [])
        ctx.move_to(*pts[0]); [ctx.line_to(*p) for p in pts[1:]]; ctx.stroke()
    ctx.set_dash([])
    ctx.set_source_rgb(0.0, 0.5, 0.2); ctx.set_line_width(0.18)
    for w in S['wires']:
        ctx.move_to(*w[0]); [ctx.line_to(*p) for p in w[1:]]; ctx.stroke()
    for j in S['junctions']:
        ctx.new_sub_path(); ctx.arc(j[0], j[1], 0.45, 0, 2 * math.pi); ctx.fill()
    for sym in S['symbols']:
        for g in lib_graphics(S, sym):
            if g[0] == 'circle':
                c = xf(sym, *g[1]); ctx.set_source_rgb(0.55, 0.1, 0.1); ctx.new_sub_path(); ctx.arc(c[0], c[1], g[2], 0, 2 * math.pi); ctx.stroke()
            else:
                pts = [xf(sym, *p) for p in g[1] if p is not None]
                if len(pts) < 2: continue
                ctx.set_source_rgb(0.55, 0.1, 0.1) if g[0] == 'poly' else ctx.set_source_rgb(0.5, 0.2, 0.2)
                ctx.move_to(*pts[0]); [ctx.line_to(*p) for p in pts[1:]]; ctx.stroke()
        ctx.new_path(); ctx.set_font_size(1.3); ctx.set_source_rgb(0.1, 0.4, 0.5)
        for k in ('Reference', 'Value'):
            vis, pos = sym['pvis'].get(k, (False, None))
            if vis and pos and not sym['lib'].startswith('power:'):
                ctx.move_to(pos[0], pos[1]); ctx.show_text(sym['props'].get(k, ''))
        if sym['lib'] and sym['lib'].startswith('power:'):
            ctx.move_to(sym['x'] - 1, sym['y'] - 2.6 if 'GND' not in sym['lib'] else sym['y'] + 3.2); ctx.set_source_rgb(0.5, 0.1, 0.1); ctx.show_text(sym['props'].get('Value', ''))
    ctx.set_source_rgb(0.8, 0.1, 0.1)
    for n in S['noconnects']:
        ctx.move_to(n[0] - .6, n[1] - .6); ctx.line_to(n[0] + .6, n[1] + .6); ctx.move_to(n[0] + .6, n[1] - .6); ctx.line_to(n[0] - .6, n[1] + .6); ctx.stroke()
    for L, col in ((S['labels'], (0, 0, 0)), (S['glabels'], (0.6, 0.3, 0)), (S['hlabels'], (0.5, 0.0, 0.5))):
        ctx.set_source_rgb(*col)
        for l in L:
            ctx.set_font_size(l['size'] or 1.27)
            ext = ctx.text_extents(l['text'])
            if l['rot'] in (180,): ctx.move_to(l['x'] - ext[4], l['y'] - 0.3)
            else: ctx.move_to(l['x'], l['y'] - 0.3)
            ctx.show_text(l['text'])
    ctx.set_source_rgb(0.1, 0.1, 0.6)
    for t in S['texts']:
        ctx.set_font_size(t['size'] or 1.27)
        for i, line in enumerate(t['text'].split('\\n')):
            ctx.move_to(t['x'], t['y'] + i * (t['size'] or 1.27) * 1.4); ctx.show_text(line)
    surf.write_to_png(out)

def stats(S):
    R = {'paper': S['paper'], 'version': S['version'], 'sheets': S['sheets']}
    syms = S['symbols']
    pw = [s for s in syms if (s['lib'] or '').startswith('power:')]
    parts = [s for s in syms if not (s['lib'] or '').startswith('power:')]
    R['n_parts'] = len(parts); R['n_power_syms'] = len(pw)
    R['power_sym_kinds'] = collections.Counter(s['props'].get('Value') for s in pw).most_common(10)
    R['power_per_part'] = round(len(pw) / max(1, len(parts)), 2)
    R['n_wires'] = len(S['wires'])
    wl = [math.dist(w[0], w[-1]) for w in S['wires']]
    R['wire_len_mm p50/p90/max'] = (round(float(np.median(wl)), 2), round(float(np.percentile(wl, 90)), 2), round(max(wl), 1)) if wl else None
    R['wire_diag_%'] = round(100 * sum(1 for w in S['wires'] if abs(w[0][0] - w[-1][0]) > 0.01 and abs(w[0][1] - w[-1][1]) > 0.01) / max(1, len(wl)), 1)
    R['labels_local/global/hier'] = (len(S['labels']), len(S['glabels']), len(S['hlabels']))
    R['label_unique_nets'] = len({l['text'] for l in S['labels']})
    R['label_reuse_avg'] = round(len(S['labels']) / max(1, R['label_unique_nets']), 2)
    R['label_size'] = collections.Counter(l['size'] for l in S['labels'] + S['glabels']).most_common(3)
    R['label_rot'] = collections.Counter(l['rot'] for l in S['labels']).most_common(4)
    R['junctions'] = len(S['junctions']); R['noconnects'] = len(S['noconnects'])
    R['texts'] = len(S['texts']); R['text_sizes'] = collections.Counter((t['size'], t['bold']) for t in S['texts']).most_common(6)
    R['text_samples'] = [t['text'][:70].replace('\n', ' | ') for t in sorted(S['texts'], key=lambda t: -(t['size'] or 0))[:14]]
    R['rects'] = len(S['rects']); R['rect_styles'] = collections.Counter(r[2] for r in S['rects']).most_common(3)
    R['polylines'] = len(S['polylines'])
    R['sym_rot'] = collections.Counter(s['rot'] for s in parts).most_common(4)
    R['sym_mirror'] = collections.Counter(s['mirror'] for s in parts).most_common(3)
    on = lambda v, g: abs(v / g - round(v / g)) < 1e-3
    R['sym_on_1.27grid_%'] = round(100 * sum(1 for s in syms if on(s['x'], 1.27) and on(s['y'], 1.27)) / max(1, len(syms)), 1)
    R['sym_on_2.54grid_%'] = round(100 * sum(1 for s in syms if on(s['x'], 2.54) and on(s['y'], 2.54)) / max(1, len(syms)), 1)
    R['wire_end_on_1.27_%'] = round(100 * sum(1 for w in S['wires'] for p in (w[0], w[-1]) if on(p[0], 1.27) and on(p[1], 1.27)) / max(1, 2 * len(S['wires'])), 1)
    R['value_visible_%'] = round(100 * sum(1 for s in parts if s['pvis'].get('Value', (False,))[0]) / max(1, len(parts)), 1)
    R['ref_visible_%'] = round(100 * sum(1 for s in parts if s['pvis'].get('Reference', (False,))[0]) / max(1, len(parts)), 1)
    R['footprint_filled_%'] = round(100 * sum(1 for s in parts if s['props'].get('Footprint')) / max(1, len(parts)), 1)
    R['mpn_fields'] = collections.Counter(k for s in parts for k in s['props'] if k not in ('Reference', 'Value', 'Footprint', 'Datasheet', 'Description', 'ki_keywords', 'ki_description', 'ki_fp_filters', 'Sim.Device', 'Sim.Pins')).most_common(8)
    R['value_samples'] = collections.Counter(s['props'].get('Value') for s in parts if (s['props'].get('Reference') or ' ')[0] in 'RCL').most_common(14)
    R['title_block'] = S['title_block']
    # symbol libs used
    R['lib_prefixes'] = collections.Counter((s['lib'] or '').split(':')[0] for s in parts).most_common(8)
    xs = [p[0] for w in S['wires'] for p in w] + [s['x'] for s in syms]; ys = [p[1] for w in S['wires'] for p in w] + [s['y'] for s in syms]
    R['used_extent_mm'] = (round(max(xs) - min(xs)), round(max(ys) - min(ys))) if xs else None
    return R

if __name__ == '__main__':
    import argparse, os
    ap = argparse.ArgumentParser(description='Schematic style stats + quick PNG render')
    ap.add_argument('sch'); ap.add_argument('--png', default=None)
    a = ap.parse_args()
    S = load_sch(a.sch)
    for k, v in stats(S).items(): print(f'{k}: {v}')
    if a.png: render(S, a.png); print(a.png)
