"""Minimal KiCad s-expression parser + board extractor (KiCad 5..10)."""
import re, math, sys, json

TOK = re.compile(r'\(|\)|"(?:[^"\\]|\\.)*"|[^\s()"]+')

def parse_sexpr(text):
    stack = [[]]
    for m in TOK.finditer(text):
        t = m.group(0)
        if t == '(':
            stack.append([])
        elif t == ')':
            node = stack.pop()
            stack[-1].append(node)
        else:
            if t[0] == '"':
                t = t[1:-1].replace('\\"', '"')
            stack[-1].append(t)
    return stack[0][0]

def kids(node, name):
    return [c for c in node[1:] if isinstance(c, list) and c and c[0] == name]

def kid(node, name):
    for c in node[1:]:
        if isinstance(c, list) and c and c[0] == name:
            return c
    return None

def val(node, name, idx=1, cast=None, default=None):
    k = kid(node, name)
    if k is None or len(k) <= idx:
        return default
    v = k[idx]
    if cast:
        try:
            return cast(v)
        except Exception:
            return default
    return v

def xy(node, name):
    k = kid(node, name)
    if k is None:
        return None
    return (float(k[1]), float(k[2]))

def rot(px, py, deg):
    # KiCad: positive angle = CCW on screen, y axis down -> rotate by -deg in math coords
    a = math.radians(deg)
    c, s = math.cos(a), math.sin(a)
    return (px * c + py * s, -px * s + py * c)

def load_board(path):
    text = open(path, encoding='utf-8', errors='replace').read()
    root = parse_sexpr(text)
    B = {'path': path, 'version': val(root, 'version')}
    # nets table (old formats)
    netmap = {}
    for n in kids(root, 'net'):
        if len(n) >= 3:
            netmap[n[1]] = n[2]
    def netname(node):
        k = kid(node, 'net')
        if k is None:
            return ''
        if len(k) >= 3:
            return k[2]
        v = k[1]
        return netmap.get(v, v)
    # layers
    L = kid(root, 'layers')
    B['layers'] = [l[1] for l in L[1:] if isinstance(l, list)] if L else []
    B['cu_layers'] = [l for l in B['layers'] if l.endswith('.Cu')]
    gen = kid(root, 'general')
    B['thickness'] = val(gen, 'thickness', cast=float) if gen else None
    setup = kid(root, 'setup')
    B['setup'] = {}
    if setup:
        for c in setup[1:]:
            if isinstance(c, list) and len(c) == 2 and not isinstance(c[1], list):
                B['setup'][c[0]] = c[1]
        st = kid(setup, 'stackup')
        if st:
            B['stackup'] = []
            for l in kids(st, 'layer'):
                B['stackup'].append({'name': l[1], 'type': val(l, 'type'), 'thickness': val(l, 'thickness', cast=float),
                                     'material': val(l, 'material'), 'epsilon_r': val(l, 'epsilon_r')})
            B['copper_finish'] = val(st, 'copper_finish')
    # old-style net classes (v5)
    B['netclasses_pcb'] = []
    for nc in kids(root, 'net_class'):
        d = {'name': nc[1]}
        for k in ('clearance', 'trace_width', 'via_dia', 'via_drill', 'uvia_dia', 'uvia_drill', 'diff_pair_width', 'diff_pair_gap'):
            d[k] = val(nc, k, cast=float)
        d['nets'] = [a[1] for a in kids(nc, 'add_net')]
        B['netclasses_pcb'].append(d)
    # tracks
    segs, arcs, vias = [], [], []
    for s in kids(root, 'segment'):
        segs.append({'a': xy(s, 'start'), 'b': xy(s, 'end'), 'w': val(s, 'width', cast=float),
                     'layer': val(s, 'layer'), 'net': netname(s),
                     'uuid': val(s, 'uuid') or val(s, 'tstamp'), 'locked': ('locked' in s) or val(s, 'locked') == 'yes'})
    for s in kids(root, 'arc'):
        arcs.append({'a': xy(s, 'start'), 'm': xy(s, 'mid'), 'b': xy(s, 'end'), 'w': val(s, 'width', cast=float),
                     'layer': val(s, 'layer'), 'net': netname(s), 'uuid': val(s, 'uuid') or val(s, 'tstamp')})
    for v in kids(root, 'via'):
        lk = kid(v, 'layers')
        vias.append({'at': xy(v, 'at'), 'size': val(v, 'size', cast=float), 'drill': val(v, 'drill', cast=float),
                     'layers': lk[1:] if lk else [], 'net': netname(v), 'type': v[1] if len(v) > 1 and isinstance(v[1], str) else 'through',
                     'uuid': val(v, 'uuid') or val(v, 'tstamp'),
                     'tented': kid(v, 'tenting') is not None, 'teardrop': kid(v, 'teardrops') is not None})
    B['segments'], B['arcs'], B['vias'] = segs, arcs, vias
    # footprints
    fps = []
    for f in kids(root, 'footprint') + kids(root, 'module'):
        at = kid(f, 'at')
        fx, fy = float(at[1]), float(at[2])
        frot = float(at[3]) if len(at) > 3 and not isinstance(at[3], list) else 0.0
        layer = val(f, 'layer')
        ref = ''
        value = ''
        for t in kids(f, 'fp_text'):
            if t[1] == 'reference': ref = t[2]
            if t[1] == 'value': value = t[2]
        for p in kids(f, 'property'):
            if p[1] == 'Reference': ref = p[2]
            if p[1] == 'Value': value = p[2]
        # silkscreen text sizes
        silk = []
        for t in kids(f, 'fp_text') + kids(f, 'property'):
            lay = val(t, 'layer')
            eff = kid(t, 'effects')
            hidden = ('hide' in t) or (val(t, 'hide') == 'yes') or (eff is not None and ('hide' in eff or val(eff, 'hide') == 'yes'))
            if lay and 'Silk' in lay and eff is not None:
                font = kid(eff, 'font')
                sz = kid(font, 'size') if font else None
                th = val(font, 'thickness', cast=float) if font else None
                silk.append({'kind': t[1], 'h': float(sz[1]) if sz else None, 'w': float(sz[2]) if sz else None, 't': th, 'hidden': hidden})
        pads = []
        for p in kids(f, 'pad'):
            pat = kid(p, 'at')
            px, py = float(pat[1]), float(pat[2])
            prot = float(pat[3]) if len(pat) > 3 else 0.0
            dx, dy = rot(px, py, frot)
            size = kid(p, 'size')
            drill = kid(p, 'drill')
            dval = None
            if drill is not None:
                nums = [x for x in drill[1:] if isinstance(x, str) and re.match(r'^[0-9.]+$', x)]
                dval = float(nums[0]) if nums else None
            lk = kid(p, 'layers')
            pads.append({'num': p[1], 'type': p[2], 'shape': p[3], 'x': fx + dx, 'y': fy + dy,
                         'rot': prot, 'sx': float(size[1]) if size else 0, 'sy': float(size[2]) if size else 0,
                         'drill': dval, 'net': netname(p), 'layers': lk[1:] if lk else [],
                         'rr': val(p, 'roundrect_rratio', cast=float)})
        attr = kid(f, 'attr')
        fps.append({'ref': ref, 'value': value, 'lib': f[1], 'x': fx, 'y': fy, 'rot': frot, 'layer': layer,
                    'pads': pads, 'silk': silk, 'attr': attr[1:] if attr else [],
                    'locked': ('locked' in f) or val(f, 'locked') == 'yes'})
    B['footprints'] = fps
    # zones
    zones = []
    for z in kids(root, 'zone'):
        lay = val(z, 'layer')
        lk = kid(z, 'layers')
        layers = lk[1:] if lk else ([lay] if lay else [])
        cp = kid(z, 'connect_pads')
        fill = kid(z, 'fill')
        poly = kid(z, 'polygon')
        pts = []
        if poly:
            ptsn = kid(poly, 'pts')
            if ptsn:
                pts = [(float(p[1]), float(p[2])) for p in kids(ptsn, 'xy')]
        filled = []
        for fp in kids(z, 'filled_polygon'):
            fl = val(fp, 'layer')
            ptsn = kid(fp, 'pts')
            if ptsn:
                filled.append((fl, [(float(p[1]), float(p[2])) for p in kids(ptsn, 'xy')]))
        zones.append({'net': val(z, 'net_name') or netname(z), 'layers': layers, 'priority': val(z, 'priority', cast=int, default=0),
                      'connect': (cp[1] if cp and len(cp) > 1 and isinstance(cp[1], str) else 'thermal'),
                      'clearance': val(cp, 'clearance', cast=float) if cp else None,
                      'min_thickness': val(z, 'min_thickness', cast=float),
                      'thermal_gap': val(fill, 'thermal_gap', cast=float) if fill else None,
                      'thermal_bridge': val(fill, 'thermal_bridge_width', cast=float) if fill else None,
                      'island_removal': val(fill, 'island_removal_mode') if fill else None,
                      'smoothing': val(fill, 'smoothing') if fill else None,
                      'radius': val(fill, 'radius', cast=float) if fill else None,
                      'keepout': kid(z, 'keepout') is not None, 'teardrop': kid(z, 'attr') is not None,
                      'hatch_fill': (val(fill, 'mode') == 'hatch') if fill else False,
                      'name': val(z, 'name'), 'outline': pts, 'filled': filled})
    B['zones'] = zones
    # graphics
    edges, silk_gr = [], []
    for g in [c for c in root[1:] if isinstance(c, list) and c and c[0] in ('gr_line', 'gr_arc', 'gr_circle', 'gr_rect', 'gr_poly', 'gr_text')]:
        lay = val(g, 'layer')
        if lay == 'Edge.Cuts':
            d = {'kind': g[0]}
            for k in ('start', 'end', 'mid', 'center'):
                p = xy(g, k)
                if p: d[k] = p
            if g[0] == 'gr_poly':
                ptsn = kid(g, 'pts')
                d['pts'] = [(float(p[1]), float(p[2])) for p in kids(ptsn, 'xy')] if ptsn else []
            if g[0] == 'gr_arc':
                d['angle'] = val(g, 'angle', cast=float)
            edges.append(d)
        elif lay and 'Silk' in lay and g[0] == 'gr_text':
            eff = kid(g, 'effects'); font = kid(eff, 'font') if eff else None
            sz = kid(font, 'size') if font else None
            silk_gr.append({'text': g[1], 'h': float(sz[1]) if sz else None, 't': val(font, 'thickness', cast=float) if font else None})
    # footprint edge cuts too
    for f in kids(root, 'footprint') + kids(root, 'module'):
        for g in kids(f, 'fp_line') + kids(f, 'fp_arc') + kids(f, 'fp_circle') + kids(f, 'fp_poly'):
            if val(g, 'layer') == 'Edge.Cuts':
                edges.append({'kind': 'fp_' + g[0], 'fp': True})
    B['edges'] = edges
    B['silk_gr'] = silk_gr
    return B

def load_pro(path):
    try:
        j = json.load(open(path))
    except Exception:
        return None
    out = {}
    ds = j.get('board', {}).get('design_settings', {})
    out['rules'] = ds.get('rules', {})
    out['track_widths'] = ds.get('track_widths', [])
    out['via_dimensions'] = ds.get('via_dimensions', [])
    out['diff_pair_dimensions'] = ds.get('diff_pair_dimensions', [])
    out['teardrop_options'] = ds.get('teardrop_options')
    out['defaults'] = {k: ds.get('defaults', {}).get(k) for k in ('board_outline_line_width', 'copper_text_size_h', 'silk_text_size_h', 'silk_text_thickness', 'silk_line_width', 'fab_text_size_h', 'pads') if k in ds.get('defaults', {})}
    ns = j.get('net_settings', {})
    out['classes'] = ns.get('classes', [])
    out['netclass_patterns'] = ns.get('netclass_patterns', [])
    out['netclass_assignments'] = ns.get('netclass_assignments')
    return out

if __name__ == '__main__':
    B = load_board(sys.argv[1])
    print({k: (len(v) if isinstance(v, list) else v) for k, v in B.items() if k not in ('setup',)})
