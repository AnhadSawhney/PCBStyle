import cairocffi as cairo, math, sys, os

COL = {'F.Cu': (0.85, 0.15, 0.15), 'B.Cu': (0.15, 0.45, 0.95), 'In1.Cu': (0.9, 0.8, 0.1), 'In2.Cu': (0.2, 0.8, 0.3),
       'In3.Cu': (0.8, 0.3, 0.8), 'In4.Cu': (0.2, 0.8, 0.8)}

def bbox(B):
    xs, ys = [], []
    for e in B['edges']:
        for k in ('start', 'end', 'mid', 'center'):
            if k in e: xs.append(e[k][0]); ys.append(e[k][1])
        for p in e.get('pts', []): xs.append(p[0]); ys.append(p[1])
    if not xs:
        for s in B['segments']: xs += [s['a'][0], s['b'][0]]; ys += [s['a'][1], s['b'][1]]
        for f in B['footprints']:
            for p in f['pads']: xs.append(p['x']); ys.append(p['y'])
        for z in B['zones']:
            for p in z['outline']: xs.append(p[0]); ys.append(p[1])
    return min(xs) - 1, min(ys) - 1, max(xs) + 1, max(ys) + 1

def draw_pad(ctx, p, alpha):
    ctx.save(); ctx.translate(p['x'], p['y'])
    # pad absolute rotation already includes fp rot in KiCad files (pad at angle is absolute)
    ctx.rotate(-math.radians(p['rot']))
    w, h = p['sx'], p['sy']
    if p['shape'] in ('circle',):
        ctx.arc(0, 0, w / 2, 0, 2 * math.pi)
    elif p['shape'] == 'oval':
        r = min(w, h) / 2
        if w >= h:
            ctx.arc(-(w / 2 - r), 0, r, math.pi / 2, 3 * math.pi / 2); ctx.arc(w / 2 - r, 0, r, -math.pi / 2, math.pi / 2)
        else:
            ctx.arc(0, -(h / 2 - r), r, math.pi, 2 * math.pi); ctx.arc(0, h / 2 - r, r, 0, math.pi)
        ctx.close_path()
    elif p['shape'] == 'roundrect' and p.get('rr'):
        r = min(w, h) * p['rr']
        x0, y0 = -w / 2, -h / 2
        ctx.new_sub_path()
        ctx.arc(x0 + w - r, y0 + r, r, -math.pi / 2, 0); ctx.arc(x0 + w - r, y0 + h - r, r, 0, math.pi / 2)
        ctx.arc(x0 + r, y0 + h - r, r, math.pi / 2, math.pi); ctx.arc(x0 + r, y0 + r, r, math.pi, 3 * math.pi / 2)
        ctx.close_path()
    else:
        ctx.rectangle(-w / 2, -h / 2, w, h)
    ctx.fill()
    ctx.restore()

def render(B, layers, out, segfilter=None, pxmm=None, maxpx=3200, region=None, show_zones=True, show_pads=True, label=None):
    x0, y0, x1, y1 = region or bbox(B)
    W, H = x1 - x0, y1 - y0
    s = pxmm or min(maxpx / W, maxpx / H, 80)
    surf = cairo.ImageSurface(cairo.FORMAT_RGB24, int(W * s), int(H * s))
    ctx = cairo.Context(surf)
    ctx.set_source_rgb(0.06, 0.06, 0.08); ctx.paint()
    ctx.scale(s, s); ctx.translate(-x0, -y0)
    ctx.set_line_cap(cairo.LINE_CAP_ROUND); ctx.set_line_join(cairo.LINE_JOIN_ROUND)
    for L in reversed(layers):
        r, g, b = COL.get(L, (0.7, 0.7, 0.7))
        if show_zones:
            for z in B['zones']:
                if z['keepout']: continue
                for fl, pts in z['filled']:
                    if fl == L and len(pts) > 2:
                        ctx.set_source_rgba(r, g, b, 0.30)
                        ctx.move_to(*pts[0])
                        for p in pts[1:]: ctx.line_to(*p)
                        ctx.close_path(); ctx.fill()
        ctx.set_source_rgba(r, g, b, 0.95)
        for sg in B['segments']:
            if sg['layer'] != L: continue
            if segfilter and not segfilter(sg): continue
            ctx.set_line_width(sg['w']); ctx.move_to(*sg['a']); ctx.line_to(*sg['b']); ctx.stroke()
        for a in B['arcs']:
            if a['layer'] != L: continue
            ctx.set_line_width(a['w']); ctx.move_to(*a['a']); ctx.line_to(*a['m']); ctx.line_to(*a['b']); ctx.stroke()
        if show_pads:
            ctx.set_source_rgba(r * 0.7 + 0.3, g * 0.7 + 0.3, b * 0.7 + 0.3, 0.85)
            for f in B['footprints']:
                for p in f['pads']:
                    pl = p['layers']
                    if L in pl or ('*.Cu' in pl) or (L in ('F.Cu', 'B.Cu') and '*.Cu' in pl) or (L == 'F.Cu' and 'F&B.Cu' in pl) or (L == 'B.Cu' and 'F&B.Cu' in pl):
                        draw_pad(ctx, p, 0.85)
    # vias
    for v in B['vias']:
        ctx.set_source_rgba(0.85, 0.85, 0.85, 0.9)
        ctx.arc(v['at'][0], v['at'][1], (v['size'] or 0.6) / 2, 0, 2 * math.pi); ctx.fill()
        ctx.set_source_rgb(0.06, 0.06, 0.08)
        ctx.arc(v['at'][0], v['at'][1], (v['drill'] or 0.3) / 2, 0, 2 * math.pi); ctx.fill()
    # drills of pads
    for f in B['footprints']:
        for p in f['pads']:
            if p['drill']:
                ctx.arc(p['x'], p['y'], p['drill'] / 2, 0, 2 * math.pi); ctx.fill()
    # edges
    ctx.set_source_rgb(0.9, 0.9, 0.2); ctx.set_line_width(max(0.1, 1.5 / s))
    for e in B['edges']:
        if e['kind'] == 'gr_line':
            ctx.move_to(*e['start']); ctx.line_to(*e['end']); ctx.stroke()
        elif e['kind'] == 'gr_arc' and 'mid' in e:
            ctx.move_to(*e['start']); ctx.line_to(*e['mid']); ctx.line_to(*e['end']); ctx.stroke()
        elif e['kind'] == 'gr_poly' and e.get('pts'):
            ctx.move_to(*e['pts'][0]); [ctx.line_to(*p) for p in e['pts'][1:]]; ctx.close_path(); ctx.stroke()
        elif e['kind'] == 'gr_circle':
            c = e['center']; r = math.dist(c, e['end']); ctx.arc(c[0], c[1], r, 0, 2 * math.pi); ctx.stroke()
        elif e['kind'] == 'gr_rect':
            a, b2 = e['start'], e['end']; ctx.rectangle(a[0], a[1], b2[0] - a[0], b2[1] - a[1]); ctx.stroke()
    surf.write_to_png(out)
    return s


if __name__ == '__main__':
    import argparse, os
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from kparse import load_board
    ap = argparse.ArgumentParser(description='Render copper layers of a .kicad_pcb to PNG (one per layer, optional zoom region)')
    ap.add_argument('pcb'); ap.add_argument('--out', default='.'); ap.add_argument('--layers', default=None)
    ap.add_argument('--region', default=None, help='x0,y0,x1,y1 in board mm'); ap.add_argument('--pxmm', type=float, default=None)
    a = ap.parse_args()
    B = load_board(a.pcb)
    layers = a.layers.split(',') if a.layers else B['cu_layers']
    reg = tuple(float(v) for v in a.region.split(',')) if a.region else None
    base = os.path.splitext(os.path.basename(a.pcb))[0]
    for L in layers:
        p = os.path.join(a.out, f'{base}_{L.replace(".", "_")}.png')
        render(B, [L], p, region=reg, pxmm=a.pxmm); print(p)
