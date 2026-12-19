import pcbnew, math, sys
mm=pcbnew.FromMM
for ext in (False, True):
    b=pcbnew.LoadBoard('test.kicad_pcb'); b.GetDesignSettings().m_ZoneKeepExternalFillets=ext
    net=b.FindNet('P5V')
    z=pcbnew.ZONE(b); z.SetLayer(pcbnew.F_Cu); z.SetNet(net); o=z.Outline(); o.NewOutline()
    for x,y in [(12,13),(19,13),(19,19),(12,19)]: o.Append(mm(x),mm(y))
    o.NewHole()
    for x,y in [(14,15),(17,15),(17,17),(14,17)]: o.Append(mm(x),mm(y),0,0)
    z.SetCornerSmoothingType(pcbnew.ZONE_SETTINGS.SMOOTHING_FILLET); z.SetCornerRadius(mm(0.35)); z.SetMinThickness(mm(0.25))
    z.SetIslandRemovalMode(pcbnew.ISLAND_REMOVAL_MODE_NEVER); b.Add(z)
    pcbnew.ZONE_FILLER(b).Fill(b.Zones())
    fp=z.GetFilledPolysList(pcbnew.F_Cu)
    print('ext',ext,'outlines',fp.OutlineCount(),'holes',[fp.HoleCount(i) for i in range(fp.OutlineCount())])
    ol=fp.Outline(0); pts=[(pcbnew.ToMM(ol.CPoint(j).x),pcbnew.ToMM(ol.CPoint(j).y)) for j in range(ol.PointCount())]
    print('  pts near hole corner (14,15):', [[round(c,3) for c in p] for p in pts if math.dist(p,(14,15))<0.5])
