"""Read-only PCB inventory. Run with KiCad's python:
  python pcb_inventory.py <board.kicad_pcb> --tag CC --out <dir> [--drc-json file] [--hist base.kicad_pcb gemini.kicad_pcb --sacred out.json]
"""
import sys, os, json, math, argparse, re
from collections import defaultdict, Counter
import pcbnew

MM = 1e6
def mm(v): return v / MM
def r3(v): return round(v / MM, 3)

def lname(b, l): return b.GetLayerName(l)

def load_items(path):
    b = pcbnew.LoadBoard(path)
    tracks, vias, zones = [], [], []
    for t in b.GetTracks():
        cls = t.GetClass()
        if cls == 'PCB_VIA':
            vias.append(dict(uuid=t.m_Uuid.AsString(), pos=[r3(t.GetPosition().x), r3(t.GetPosition().y)],
                             dia=mm(t.GetWidth(t.GetLayer())) if False else mm(t.GetWidth(pcbnew.F_Cu)),
                             drill=mm(t.GetDrill()), net=t.GetNetname(),
                             type=str(t.GetViaType()), l1=lname(b, t.TopLayer()), l2=lname(b, t.BottomLayer())))
        else:
            arc = cls == 'PCB_ARC'
            tracks.append(dict(uuid=t.m_Uuid.AsString(), layer=lname(b, t.GetLayer()),
                               start=[r3(t.GetStart().x), r3(t.GetStart().y)], end=[r3(t.GetEnd().x), r3(t.GetEnd().y)],
                               width=mm(t.GetWidth()), net=t.GetNetname(), arc=arc, length=mm(t.GetLength())))
    for z in b.Zones():
        ol = z.Outline()
        pts = []
        for i in range(ol.OutlineCount()):
            ch = ol.Outline(i)
            pts.append([[r3(ch.CPoint(k).x), r3(ch.CPoint(k).y)] for k in range(ch.PointCount())])
        bb = z.GetBoundingBox()
        layers = [lname(b, l) for l in z.GetLayerSet().Seq()]
        zones.append(dict(uuid=z.m_Uuid.AsString(), name=z.GetZoneName(), layers=layers, layer=lname(b, z.GetFirstLayer()),
                          net=z.GetNetname(), priority=z.GetAssignedPriority(), rule_area=z.GetIsRuleArea(),
                          filled_area=mm(mm(z.GetFilledArea())) if not z.GetIsRuleArea() else None,
                          bbox=[r3(bb.GetLeft()), r3(bb.GetTop()), r3(bb.GetRight()), r3(bb.GetBottom())],
                          min_width=mm(z.GetMinThickness()), clearance=mm(z.GetLocalClearance() or 0),
                          pad_connection=int(z.GetPadConnection()), outline=pts))
    return b, tracks, vias, zones

def tkey(t):
    a, c = tuple(t['start']), tuple(t['end'])
    if c < a: a, c = c, a
    return (t['layer'], a, c, round(t['width'], 3), t['net'])
def vkey(v): return (tuple(v['pos']), round(v['dia'], 3), round(v['drill'], 3), v['net'])
def zkey(z): return (z['layer'], z['net'], json.dumps(z['outline']))

def angle_ok(t):
    dx, dy = t['end'][0] - t['start'][0], t['end'][1] - t['start'][1]
    if dx == 0 and dy == 0: return True
    a = math.degrees(math.atan2(dy, dx)) % 45
    return min(a, 45 - a) <= 0.5

def md_table(h, rows):
    out = ['| ' + ' | '.join(h) + ' |', '|' + '---|' * len(h)]
    for r in rows: out.append('| ' + ' | '.join(str(x) for x in r) + ' |')
    return '\n'.join(out)

def classify_fp(ref, fpname, val):
    s = (fpname + ' ' + val).lower()
    if re.match(r'^(H|MH|SO)\d', ref) or 'mountinghole' in s or 'standoff' in s: return 'mounting/standoff'
    if ref.startswith(('TP', 'FID')) or 'testpoint' in s or 'fiducial' in s: return 'test pads/fiducials'
    if ref.startswith(('J', 'P', 'CN', 'X')) or any(k in s for k in ('sodimm', 'samtec', 'conn', 'rj45', 'rs485', 'header', 'usb')): return 'connectors'
    if ref.startswith('U') or ref.startswith('IC'): return 'ICs'
    if ref.startswith(('R', 'C', 'L', 'D', 'F', 'FB', 'LED', 'Q', 'Y', 'SW')): return 'passives/discretes'
    return 'other'

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('board'); ap.add_argument('--tag', default='BRD'); ap.add_argument('--out', required=True)
    ap.add_argument('--drc-json'); ap.add_argument('--hist', nargs=2); ap.add_argument('--sacred')
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    b, tracks, vias, zones = load_items(a.board)
    R = {'board': a.board}
    L = []
    # 1. outline
    bb = b.GetBoardEdgesBoundingBox()
    ds = b.GetDesignSettings()
    copper = [lname(b, l) for l in b.GetEnabledLayers().CuStack()]
    pro = json.load(open(a.board.replace('.kicad_pcb', '.kicad_pro')))
    dsp = pro['board']['design_settings']
    R['outline'] = dict(bbox=[r3(bb.GetLeft()), r3(bb.GetTop()), r3(bb.GetRight()), r3(bb.GetBottom())],
                        size=[r3(bb.GetWidth()), r3(bb.GetHeight())])
    R['copper_layers'] = copper
    R['thickness_mm'] = mm(ds.GetBoardThickness())
    R['design'] = dict(min_track=dsp['rules'].get('min_track_width'), min_clearance=dsp['rules'].get('min_clearance'),
                       min_via_dia=dsp['rules'].get('min_via_diameter'), min_via_drill=dsp['rules'].get('min_through_hole_diameter'),
                       min_copper_edge=dsp['rules'].get('min_copper_edge_clearance'),
                       via_dimensions=dsp.get('via_dimensions'), track_widths=dsp.get('track_widths'))
    ns = pro['net_settings']
    R['netclasses'] = [dict(name=c['name'], clearance=c.get('clearance'), track_width=c.get('track_width'),
                            via_dia=c.get('via_diameter'), via_drill=c.get('via_drill'), priority=c.get('priority'),
                            nets=[n for n, c2 in ns.get('netclass_assignments', {}).items() if (c2 == c['name'] or c['name'] in (c2 if isinstance(c2, list) else []))],
                            patterns=[p for p in ns.get('netclass_patterns', []) if p.get('netclass') == c['name']]) for c in ns['classes']]
    R['netclass_assignments'] = ns.get('netclass_assignments')
    R['netclass_patterns'] = ns.get('netclass_patterns')
    L.append(f"# {a.tag} inventory\nBoard: `{a.board}`\n")
    L.append(f"Outline bbox mm (l,t,r,b): {R['outline']['bbox']}; size {R['outline']['size']}; thickness {R['thickness_mm']} mm")
    L.append(f"Copper layers (stack order): {copper}\n")
    L.append('Design settings: ' + json.dumps(R['design']) + '\n')
    L.append('## Netclasses\n' + md_table(['name', 'clr', 'width', 'via dia', 'via drill', 'prio', 'nets', 'patterns'],
             [[c['name'], c['clearance'], c['track_width'], c['via_dia'], c['via_drill'], c['priority'], c['nets'], c['patterns']] for c in R['netclasses']]))
    # 2. footprints
    fps = []
    for f in b.GetFootprints():
        fid = f.GetFPID()
        ref, val = f.GetReference(), f.GetValue()
        fps.append(dict(ref=ref, value=val, lib=str(fid.GetLibNickname()), fp=str(fid.GetLibItemName()),
                        x=r3(f.GetPosition().x), y=r3(f.GetPosition().y), rot=round(f.GetOrientationDegrees(), 2),
                        side='B' if f.IsFlipped() else 'F', npads=len(f.Pads()),
                        group=classify_fp(ref, str(fid.GetLibItemName()), val)))
    fps.sort(key=lambda x: (x['group'], x['ref']))
    R['footprints'] = fps
    R['fp_count_by_lib'] = dict(Counter(f['lib'] for f in fps))
    R['fp_count_by_fp'] = dict(Counter(f['fp'] for f in fps))
    main_re = re.compile(r'sodimm|samtec|rs485|rs-485|mount|standoff|rj45|usb|hirose|molex', re.I)
    R['main_connectors'] = [f for f in fps if f['group'] in ('connectors', 'mounting/standoff') and (main_re.search(f['fp'] + f['value']) or f['npads'] > 20 or f['group'] == 'mounting/standoff')]
    L.append(f"\n## Footprints ({len(fps)}) by library\n" + md_table(['lib', 'n'], sorted(R['fp_count_by_lib'].items())))
    L.append('\nBy group: ' + str(dict(Counter(f['group'] for f in fps))))
    L.append('\n## Main connectors / mounting (flagged)\n' + md_table(['ref', 'value', 'fp', 'x', 'y', 'rot', 'side', 'pads'],
             [[f['ref'], f['value'], f['fp'], f['x'], f['y'], f['rot'], f['side'], f['npads']] for f in R['main_connectors']]))
    for g in ('connectors', 'ICs', 'mounting/standoff', 'test pads/fiducials', 'other'):
        rows = [f for f in fps if f['group'] == g]
        if rows:
            L.append(f'\n### {g} ({len(rows)})\n' + md_table(['ref', 'value', 'fp', 'x', 'y', 'rot', 'side'],
                     [[f['ref'], f['value'], f['fp'], f['x'], f['y'], f['rot'], f['side']] for f in rows]))
    pas = [f for f in fps if f['group'] == 'passives/discretes']
    L.append(f"\n### passives/discretes ({len(pas)}) - counts by (value,fp), full list in JSON\n" +
             md_table(['value', 'fp', 'n'], [[k[0], k[1], v] for k, v in sorted(Counter((f['value'], f['fp']) for f in pas).items())]))
    # 3. tracks per layer
    L.append('\n## Tracks per layer')
    R['tracks_by_layer'] = {}
    for ly in copper:
        ts = [t for t in tracks if t['layer'] == ly]
        h = defaultdict(lambda: [0, 0.0])
        for t in ts: h[round(t['width'], 3)][0] += 1; h[round(t['width'], 3)][1] += t['length']
        non = sum(1 for t in ts if not t['arc'] and not angle_ok(t))
        d = dict(count=len(ts), length=round(sum(t['length'] for t in ts), 2), arcs=sum(t['arc'] for t in ts), non_octilinear=non,
                 widths={str(k): [v[0], round(v[1], 2)] for k, v in sorted(h.items())})
        R['tracks_by_layer'][ly] = d
        L.append(f"\n**{ly}**: {d['count']} tracks, {d['length']} mm, arcs {d['arcs']}, non-octilinear {non}")
        if h: L.append(md_table(['width', 'n', 'len mm'], [[k, v[0], round(v[1], 2)] for k, v in sorted(h.items())]))
    # 4. vias
    vc = Counter((round(v['dia'], 3), round(v['drill'], 3), v['l1'] + '>' + v['l2'], 'through' if (v['l1'] == copper[0] and v['l2'] == copper[-1]) else 'blind/buried') for v in vias)
    R['vias'] = dict(total=len(vias), groups=[dict(dia=k[0], drill=k[1], span=k[2], kind=k[3], n=n) for k, n in vc.items()])
    L.append(f'\n## Vias ({len(vias)})\n' + md_table(['dia', 'drill', 'span', 'kind', 'n'], [[*k, n] for k, n in sorted(vc.items())]))
    # 5. zones
    zs = sorted(zones, key=lambda z: (copper.index(z['layer']) if z['layer'] in copper else 99, -z['priority']))
    R['zones'] = [{k: v for k, v in z.items() if k != 'outline'} for z in zs]
    grp = {}
    for z in zs:
        k = (','.join(z['layers']), z['net'], z['rule_area'])
        g = grp.setdefault(k, dict(n=0, area=0.0, prio=[], bb=list(z['bbox']), mw=set(), clr=set(), pc=set(), names=set()))
        g['n'] += 1; g['area'] += z['filled_area'] or 0; g['prio'].append(z['priority'])
        g['bb'] = [min(g['bb'][0], z['bbox'][0]), min(g['bb'][1], z['bbox'][1]), max(g['bb'][2], z['bbox'][2]), max(g['bb'][3], z['bbox'][3])]
        g['mw'].add(z['min_width']); g['clr'].add(z['clearance']); g['pc'].add(z['pad_connection']); g['names'].add(z['name'])
    L.append(f'\n## Zones ({len(zs)}), grouped by (layer, net); per-zone detail in JSON. padconn: 0=inherit,1=thermal,2=solid,3=thru-hole-thermal,4=none\n' +
             md_table(['layer(s)', 'net', 'n', 'prio min-max', 'total area mm2', 'union bbox', 'minw', 'clr', 'padconn', 'ruleArea', 'names'],
             [[k[0], k[1], g['n'], f"{min(g['prio'])}-{max(g['prio'])}", round(g['area'], 1), g['bb'], sorted(g['mw']), sorted(g['clr']), sorted(g['pc']), k[2], sorted(g['names'])] for k, g in grp.items()]))
    # 6. nets
    padc = Counter();
    for f in b.GetFootprints():
        for p in f.Pads(): padc[p.GetNetname()] += 1
    routed = set(t['net'] for t in tracks) | set(v['net'] for v in vias) | set(z['net'] for z in zones if not z['rule_area'])
    netnames = [n for n in b.GetNetsByName().keys()] if hasattr(b.GetNetsByName(), 'keys') else []
    netnames = [str(n) for n in netnames if str(n)]
    R['net_total'] = len(netnames)
    R['nets'] = {n: dict(pads=padc.get(n, 0), routed=n in routed, tracks=sum(1 for t in tracks if t['net'] == n),
                         vias=sum(1 for v in vias if v['net'] == n)) for n in netnames}
    pw = re.compile(r'GND|5V|3V3|3\.3|VBUS|VIN|LED|VCC|VDD|PWR|BAT|VSYS|12V|24V|1V8|1V2|VOUT', re.I)
    R['power_nets'] = {n: v['pads'] for n, v in R['nets'].items() if pw.search(n)}
    L.append(f"\n## Nets: {len(netnames)} total; {sum(1 for v in R['nets'].values() if not v['routed'])} with no routing (incl. 1-pad)\n"
             + md_table(['net', 'pads', 'tracks', 'vias'], [[n, R['nets'][n]['pads'], R['nets'][n]['tracks'], R['nets'][n]['vias']] for n in sorted(R['power_nets'])]))
    nr = [n for n, v in R['nets'].items() if not v['routed'] and v['pads'] > 1]
    L.append(f"\nMulti-pad nets with zero routing ({len(nr)}): " + ', '.join(sorted(nr)))
    # DRC
    if a.drc_json and os.path.exists(a.drc_json):
        d = json.load(open(a.drc_json))
        unc = Counter()
        for it in d.get('unconnected_items', []):
            nets = set()
            for x in it.get('items', []):
                m = re.search(r'\[([^\]]+)\]', x.get('description', ''))
                if m: nets.add(m.group(1))
            for n in (nets or {'?'}): unc[n] += 1
        errs = Counter();
        for sec in ('violations', 'schematic_parity'):
            for v in d.get(sec, []): errs[(sec, v.get('type'), v.get('severity'))] += 1
        R['drc'] = dict(unconnected=len(d.get('unconnected_items', [])), unconnected_by_net=dict(unc.most_common()),
                        violations_by_type={'|'.join(map(str, k)): n for k, n in errs.items()})
        L.append(f"\n## DRC: unconnected items = {R['drc']['unconnected']}\n" + md_table(['type', 'n'], [[k, n] for k, n in sorted(R['drc']['violations_by_type'].items())]))
        L.append('\nUnconnected per net (top 40): ' + ', '.join(f'{n}:{c}' for n, c in unc.most_common(40)))
    # 7. provenance
    if a.hist:
        _, t0, v0, z0 = load_items(a.hist[0]); _, t1, v1, z1 = load_items(a.hist[1])
        k0t, k1t = set(map(tkey, t0)), set(map(tkey, t1)); k0v, k1v = set(map(vkey, v0)), set(map(vkey, v1))
        k0z, k1z = set(map(zkey, z0)), set(map(zkey, z1))
        def cat(inb, ing): return 'human_baseline' if inb else ('gemini_kept' if ing else 'human_cleanup')
        for t in tracks: t['prov'] = cat(tkey(t) in k0t, tkey(t) in k1t)
        for v in vias: v['prov'] = cat(vkey(v) in k0v, vkey(v) in k1v)
        for z in zones: z['prov'] = cat(zkey(z) in k0z, zkey(z) in k1z)
        P = {}
        for ly in copper:
            P[ly] = {}
            for c in ('human_baseline', 'gemini_kept', 'human_cleanup'):
                ts = [t for t in tracks if t['layer'] == ly and t['prov'] == c]
                P[ly][c] = dict(tracks=len(ts), length=round(sum(t['length'] for t in ts), 2),
                                zones=sum(1 for z in zones if z['layer'] == ly and z['prov'] == c))
        P['vias'] = {c: sum(1 for v in vias if v['prov'] == c) for c in ('human_baseline', 'gemini_kept', 'human_cleanup')}
        R['provenance'] = P
        L.append('\n## Provenance (current vs history)\n' + md_table(['layer', 'category', 'tracks', 'len mm', 'zones'],
                 [[ly, c, P[ly][c]['tracks'], P[ly][c]['length'], P[ly][c]['zones']] for ly in copper for c in P[ly]]) + f"\n\nVias: {P['vias']}")
        gk = defaultdict(lambda: defaultdict(lambda: [0, 0.0]))
        for t in tracks:
            if t['prov'] == 'gemini_kept':
                gk[t['layer']][t['net']][0] += 1; gk[t['layer']][t['net']][1] += t['length']
        R['gemini_kept_nets_by_layer'] = {ly: {n: [c, round(l, 2)] for n, (c, l) in sorted(d.items(), key=lambda kv: -kv[1][1])} for ly, d in gk.items()}
        L.append('\n## gemini_kept tracks: nets per layer (count, mm)')
        for ly, d in R['gemini_kept_nets_by_layer'].items():
            L.append(f"**{ly}**: " + ', '.join(f'{n}({c},{l})' for n, (c, l) in d.items()))
        gv = Counter(v['net'] for v in vias if v['prov'] == 'gemini_kept')
        L.append('\ngemini_kept vias by net: ' + str(dict(gv)))
        L.append('\nZones by provenance: ' + str([(z['layer'], z['net'], z['prov']) for z in zones if not z['rule_area']]))
        if a.sacred:
            def keep(ly, prov): return ly == 'F.Cu' or (ly == 'B.Cu' and prov == 'human_baseline')
            S = dict(tracks=[dict(uuid=t['uuid'], layer=t['layer'], start=t['start'], end=t['end'], width=t['width'], net=t['net'], arc=t['arc'])
                             for t in tracks if keep(t['layer'], t['prov'])],
                     vias=[dict(uuid=v['uuid'], pos=v['pos'], dia=v['dia'], drill=v['drill'], net=v['net'], span=[v['l1'], v['l2']], prov=v['prov'])
                           for v in vias if v['l1'] == 'F.Cu' or v['l2'] == 'F.Cu' or v['prov'] == 'human_baseline'],
                     zones=[dict(uuid=z['uuid'], layer=z['layer'], layers=z['layers'], net=z['net'], priority=z['priority'], name=z['name'], outline=z['outline'], prov=z['prov'])
                            for z in zones if keep(z['layer'], z['prov'])])
            json.dump(S, open(a.sacred, 'w'))
            L.append(f"\nSacred baseline written: {a.sacred} ({len(S['tracks'])} tracks, {len(S['vias'])} vias, {len(S['zones'])} zones). Vias included = any touching F.Cu or human_baseline.")
    json.dump(R, open(os.path.join(a.out, a.tag + '_inventory.json'), 'w'), indent=1)
    open(os.path.join(a.out, a.tag + '_inventory.md'), 'w', encoding='utf-8').write('\n'.join(L) + '\n')
    print('done', a.tag)

main()
