import pcbnew, math, json, sys
mm = pcbnew.FromMM
b = pcbnew.NewBoard("t0.kicad_pcb")
ni = pcbnew.NETINFO_ITEM(b, "P5V"); b.Add(ni)
no = pcbnew.NETINFO_ITEM(b, "SIG"); b.Add(no)
# board outline 20x20
pts = [(0,0),(20,0),(20,20),(0,20)]
for i in range(4):
    s = pcbnew.PCB_SHAPE(b); s.SetShape(pcbnew.SHAPE_T_SEGMENT); s.SetLayer(pcbnew.Edge_Cuts)
    s.SetStart(pcbnew.VECTOR2I(mm(pts[i][0]),mm(pts[i][1]))); s.SetEnd(pcbnew.VECTOR2I(mm(pts[(i+1)%4][0]),mm(pts[(i+1)%4][1]))); b.Add(s)
def zone(poly, net, R, w, prio=0):
    z = pcbnew.ZONE(b); z.SetLayer(pcbnew.F_Cu); z.SetNet(net)
    o = z.Outline(); o.NewOutline()
    for x,y in poly: o.Append(mm(x), mm(y))
    z.SetCornerSmoothingType(pcbnew.ZONE_SETTINGS.SMOOTHING_FILLET); z.SetCornerRadius(mm(R))
    z.SetMinThickness(mm(w)); z.SetLocalClearance(mm(0.15)); z.SetPadConnection(pcbnew.ZONE_CONNECTION_FULL)
    z.SetIslandRemovalMode(pcbnew.ISLAND_REMOVAL_MODE_NEVER); z.SetAssignedPriority(prio) if hasattr(z,'SetAssignedPriority') else z.SetPriority(prio)
    b.Add(z); return z
def via(x,y,net,d=0.6,dr=0.3):
    v = pcbnew.PCB_VIA(b); v.SetPosition(pcbnew.VECTOR2I(mm(x),mm(y))); v.SetWidth(mm(d)); v.SetDrill(mm(dr)); v.SetNet(net); b.Add(v)
# zone A: rectangle with 4 corner vias at (R,R)
zA = zone([(2,2),(6,2),(6,5),(2,5)], ni, 0.35, 0.25)
for x,y in [(2.35,2.35),(5.65,2.35),(5.65,4.65),(2.35,4.65)]: via(x,y,ni)
# zone B: L-shape with a concave corner, no vias
zB = zone([(9,2),(15,2),(15,4),(11,4),(11,8),(9,8)], ni, 0.35, 0.25)
# zone C: rectangle cut by other-net track -> knockouts, min width rounding
zC = zone([(2,10),(10,10),(10,16),(2,16)], ni, 0.35, 0.25)
t = pcbnew.PCB_TRACK(b); t.SetStart(pcbnew.VECTOR2I(mm(4),mm(8))); t.SetEnd(pcbnew.VECTOR2I(mm(4),mm(13))); t.SetWidth(mm(0.25)); t.SetLayer(pcbnew.F_Cu); t.SetNet(no); b.Add(t)
t2 = pcbnew.PCB_TRACK(b); t2.SetStart(pcbnew.VECTOR2I(mm(4),mm(13))); t2.SetEnd(pcbnew.VECTOR2I(mm(6),mm(15))); t2.SetWidth(mm(0.25)); t2.SetLayer(pcbnew.F_Cu); t2.SetNet(no); b.Add(t2)
via(6,15,no)
filler = pcbnew.ZONE_FILLER(b); filler.Fill(b.Zones())
out = {}
for name, z in (('A',zA),('B',zB),('C',zC)):
    fp = z.GetFilledPolysList(pcbnew.F_Cu)
    polys = []
    for i in range(fp.OutlineCount()):
        ol = fp.Outline(i); polys.append([(pcbnew.ToMM(ol.CPoint(j).x), pcbnew.ToMM(ol.CPoint(j).y)) for j in range(ol.PointCount())])
        for h in range(fp.HoleCount(i)):
            hl = fp.Hole(i,h); polys.append([(pcbnew.ToMM(hl.CPoint(j).x), pcbnew.ToMM(hl.CPoint(j).y)) for j in range(hl.PointCount())])
    out[name] = polys
    print(name, 'outline pts written:', z.Outline().TotalVertices(), ' fill contours:', len(polys), [len(p) for p in polys])
json.dump(out, open('fills.json','w'))
pcbnew.SaveBoard('test.kicad_pcb', b)
