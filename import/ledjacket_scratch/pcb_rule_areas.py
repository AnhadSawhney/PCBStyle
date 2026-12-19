import pcbnew,sys
b=pcbnew.LoadBoard(sys.argv[1])
for z in b.Zones():
    if z.GetIsRuleArea():
        bb=z.GetBoundingBox(); print('RULE',z.GetZoneName(),[b.GetLayerName(l) for l in z.GetLayerSet().CuStack()], pcbnew.ToMM(bb.GetX()),pcbnew.ToMM(bb.GetY()),pcbnew.ToMM(bb.GetRight()),pcbnew.ToMM(bb.GetBottom()), z.GetDoNotAllowTracks(), z.GetDoNotAllowVias())
for f in b.GetFootprints():
    p=f.GetPosition()
    if 66<pcbnew.ToMM(p.x)<170 and 180<pcbnew.ToMM(p.y)<240 and any(pd.GetAttribute()==pcbnew.PAD_ATTRIB_PTH or pd.GetAttribute()==pcbnew.PAD_ATTRIB_NPTH for pd in f.Pads()):
        print(f.GetReference(), round(pcbnew.ToMM(p.x),2), round(pcbnew.ToMM(p.y),2), f.GetFPID().GetLibItemName())
