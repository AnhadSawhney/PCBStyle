# KiCad python: apply an edit spec (JSON) to a board file in place.
# spec: {"paths":[{"layer":"In3.Cu","net":"/X","w":0.3,"pts":[[x,y],...]}],
#        "vias":[{"at":[x,y],"net":"/X","d":0.6,"drill":0.3}],
#        "delete_uuids":[...], "setnet":[{"uuid":..,"net":..}], "padnet":[{"ref":"U28","pad":"127","net":"/DI_3"}],
#        "zones":[{"layer":"In3.Cu","net":"..","priority":N,"pts":[[x,y],...],"clearance":0.15,"minw":0.15,"name":""}]}
import sys, json, pcbnew
pcb, spec = sys.argv[1], json.load(open(sys.argv[2]))
b = pcbnew.LoadBoard(pcb)
V = lambda x, y: pcbnew.VECTOR2I(pcbnew.FromMM(x), pcbnew.FromMM(y))
nets = b.GetNetsByName()
def net(n):
    if not nets.has_key(n): raise SystemExit("no net " + n)
    return nets[n]
byuuid = {t.m_Uuid.AsString(): t for t in b.GetTracks()}
for u in spec.get("delete_uuids", []):
    if u in byuuid: b.Delete(byuuid[u])
for s in spec.get("setnet", []):
    byuuid[s["uuid"]].SetNet(net(s["net"]))
for s in spec.get("padnet", []):
    fp = b.FindFootprintByReference(s["ref"])
    for p in fp.Pads():
        if p.GetNumber() == str(s["pad"]): p.SetNet(net(s["net"]))
n = 0
for pth in spec.get("paths", []):
    lid = b.GetLayerID(pth["layer"]); pts = pth["pts"]
    for a, c in zip(pts, pts[1:]):
        t = pcbnew.PCB_TRACK(b); t.SetStart(V(*a)); t.SetEnd(V(*c)); t.SetWidth(pcbnew.FromMM(pth["w"]))
        t.SetLayer(lid); t.SetNet(net(pth["net"])); b.Add(t); n += 1
for v in spec.get("vias", []):
    t = pcbnew.PCB_VIA(b); t.SetPosition(V(*v["at"])); t.SetWidth(pcbnew.FromMM(v.get("d", 0.6))); t.SetDrill(pcbnew.FromMM(v.get("drill", 0.3)))
    t.SetLayerPair(pcbnew.F_Cu, pcbnew.B_Cu); t.SetNet(net(v["net"])); b.Add(t); n += 1
for z in spec.get("zones", []):
    zn = pcbnew.ZONE(b); zn.SetLayer(b.GetLayerID(z["layer"])); zn.SetNet(net(z["net"]))
    ol = zn.Outline(); ol.NewOutline()
    for x, y in z["pts"]: ol.Append(pcbnew.FromMM(x), pcbnew.FromMM(y))
    zn.SetAssignedPriority(z.get("priority", 10)); zn.SetLocalClearance(pcbnew.FromMM(z.get("clearance", 0.15)))
    zn.SetMinThickness(pcbnew.FromMM(z.get("minw", 0.15))); zn.SetPadConnection(pcbnew.ZONE_CONNECTION_FULL)
    zn.SetIslandRemovalMode(pcbnew.ISLAND_REMOVAL_MODE_ALWAYS)
    if z.get("name"): zn.SetZoneName(z["name"])
    b.Add(zn); n += 1
if spec.get("refill", True): pcbnew.ZONE_FILLER(b).Fill(b.Zones())
pcbnew.SaveBoard(pcb, b)
print("added", n)
