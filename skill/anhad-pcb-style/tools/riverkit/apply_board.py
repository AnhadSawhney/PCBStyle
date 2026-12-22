# KiCad python:  "C:\Program Files\KiCad\10.0\bin\python.exe" -I apply_board.py <board.kicad_pcb> spec.json
# Applies a spec to the board IN PLACE (run it on a scratch copy first; check no KiCad lock file exists):
#   swap [[refA, refB], ..]  exchange position + rotation of two footprints
#   move [{ref, x, y, rot}]  put a footprint at x, y (mm) with rotation rot (degrees); rot optional
#   zone_outline [{uuid, outline: [[x, y], ..]}]  replace the outline of a zone (one closed polygon, mm)
#   delete_uuids, setnet [{uuid, net}], padnet [{ref, pad, net}], paths [{layer, net, w, pts}], vias [{at, net, d, drill}]
#   relayer [[layer, x1, y1, x2, y2, new_layer], ..]  move existing or new track segments to another layer (layerplan.py)
#   refill (default true)  refill zones before saving
# Same paths/vias/delete_uuids/setnet/padnet keys as pcbkit/SPEC_FORMAT.md; swap, move, zone_outline and relayer exist only here.
import sys, json, pcbnew
pcb, spec = sys.argv[1], json.load(open(sys.argv[2]))
b = pcbnew.LoadBoard(pcb)
V = lambda x, y: pcbnew.VECTOR2I(pcbnew.FromMM(x), pcbnew.FromMM(y))
nets = b.GetNetsByName()
def net(n):
    if not nets.has_key(n): raise SystemExit('no net ' + n)
    return nets[n]
for a, c in spec.get('swap', []):
    fa, fc = b.FindFootprintByReference(a), b.FindFootprintByReference(c)
    pa, pc = fa.GetPosition(), fc.GetPosition(); ra, rc = fa.GetOrientationDegrees(), fc.GetOrientationDegrees()
    pa = pcbnew.VECTOR2I(pa.x, pa.y); pc = pcbnew.VECTOR2I(pc.x, pc.y)
    fa.SetOrientationDegrees(rc); fa.SetPosition(pc); fc.SetOrientationDegrees(ra); fc.SetPosition(pa)
    print('swapped', a, c)
for m in spec.get('move', []):
    f = b.FindFootprintByReference(m['ref']); assert f is not None, m
    if 'rot' in m: f.SetOrientationDegrees(m['rot'])
    f.SetPosition(V(m['x'], m['y'])); print('moved', m['ref'], m['x'], m['y'], m.get('rot', ''))
zb = {z.m_Uuid.AsString(): z for z in b.Zones()}
for zo in spec.get('zone_outline', []):
    z = zb[zo['uuid']]; ol = z.Outline(); ol.RemoveAllContours(); ol.NewOutline()
    for x, y in zo['outline']: ol.Append(pcbnew.FromMM(x), pcbnew.FromMM(y))
    z.UnFill(); z.HatchBorder()
if spec.get('zone_outline'): print('zone outlines set', len(spec['zone_outline']))
byuuid = {t.m_Uuid.AsString(): t for t in b.GetTracks()}
nd = 0
for u in spec.get('delete_uuids', []):
    if u in byuuid: b.Delete(byuuid.pop(u)); nd += 1
for s in spec.get('setnet', []): byuuid[s['uuid']].SetNet(net(s['net']))
for s in spec.get('padnet', []):
    hit = 0
    for p in b.FindFootprintByReference(s['ref']).Pads():
        if p.GetNumber() == str(s['pad']): p.SetNet(net(s['net'])); hit += 1
    assert hit == 1, s
n = 0
for pth in spec.get('paths', []):
    lid = b.GetLayerID(pth['layer']); pts = pth['pts']
    for a, c in zip(pts, pts[1:]):
        if a == c: continue
        t = pcbnew.PCB_TRACK(b); t.SetStart(V(*a)); t.SetEnd(V(*c)); t.SetWidth(pcbnew.FromMM(pth['w']))
        t.SetLayer(lid); t.SetNet(net(pth['net'])); b.Add(t); n += 1
for v in spec.get('vias', []):
    t = pcbnew.PCB_VIA(b); t.SetPosition(V(*v['at'])); t.SetWidth(pcbnew.FromMM(v.get('d', 0.6))); t.SetDrill(pcbnew.FromMM(v.get('drill', 0.3)))
    t.SetLayerPair(pcbnew.F_Cu, pcbnew.B_Cu); t.SetNet(net(v['net'])); b.Add(t); n += 1
# layer plan (layerplan.py): every inner-layer track segment listed as [layer, x1, y1, x2, y2, new_layer] moves to new_layer.
# All vias are through vias and the plan moves whole via-to-via spans, so connectivity is unchanged.
K = lambda L, x1, y1, x2, y2: (L,) + min(((round(x1 * 1000), round(y1 * 1000)), (round(x2 * 1000), round(y2 * 1000))), ((round(x2 * 1000), round(y2 * 1000)), (round(x1 * 1000), round(y1 * 1000))))
rl = {K(*r[:5]): r[5] for r in spec.get('relayer', [])}
ns = 0
if rl:
    for t in b.GetTracks():
        if t.GetClass() == 'PCB_VIA': continue
        s0, e0 = t.GetStart(), t.GetEnd()
        k = K(b.GetLayerName(t.GetLayer()), pcbnew.ToMM(s0.x), pcbnew.ToMM(s0.y), pcbnew.ToMM(e0.x), pcbnew.ToMM(e0.y))
        if k in rl:
            if rl[k] != k[0]: t.SetLayer(b.GetLayerID(rl[k])); ns += 1
            rl[k] = None
    assert all(v is None for v in rl.values()), [k for k, v in rl.items() if v is not None][:5]
    print('relayered tracks', ns)
if spec.get('refill', True): pcbnew.ZONE_FILLER(b).Fill(b.Zones())
pcbnew.SaveBoard(pcb, b)
print('deleted', nd, 'setnet', len(spec.get('setnet', [])), 'padnet', len(spec.get('padnet', [])), 'added', n)
