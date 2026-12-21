"""Board -> JSON geometry dump (read-only). Needs KiCad's own python (pcbnew):
  "C:\\Program Files\\KiCad\\10.0\\bin\\python.exe" -I dump.py board.kicad_pcb out.json
Keys: layers, tracks, vias, pads (with polygons per layer), fps, zones (outline + stored fills), keepouts, edges, rules.
Zone fills are taken as saved in the file: refill and save first."""
import sys, json, pcbnew
b = pcbnew.LoadBoard(sys.argv[1]); out = sys.argv[2]
mm = pcbnew.ToMM
L = lambda i: b.GetLayerName(i)
CU = [l for l in b.GetEnabledLayers().CuStack()]
d = {"layers": [L(l) for l in CU], "tracks": [], "vias": [], "fps": [], "pads": [], "zones": [], "edges": [], "keepouts": []}
for t in b.GetTracks():
    if t.GetClass() == "PCB_VIA":
        p = t.GetPosition()
        d["vias"].append({"x": mm(p.x), "y": mm(p.y), "d": mm(t.GetWidth(pcbnew.F_Cu)), "drill": mm(t.GetDrill()), "net": t.GetNetname(),
                          "uuid": t.m_Uuid.AsString(), "top": L(t.TopLayer()), "bot": L(t.BottomLayer())})
    else:
        s, e = t.GetStart(), t.GetEnd()
        r = {"layer": L(t.GetLayer()), "x1": mm(s.x), "y1": mm(s.y), "x2": mm(e.x), "y2": mm(e.y), "w": mm(t.GetWidth()),
             "net": t.GetNetname(), "uuid": t.m_Uuid.AsString(), "cls": t.GetClass()}
        if t.GetClass() == "PCB_ARC":
            m = t.GetMid(); r["mx"] = mm(m.x); r["my"] = mm(m.y)
        d["tracks"].append(r)
def polys(ps):
    o = []
    for i in range(ps.OutlineCount()):
        ol = ps.Outline(i)
        o.append([[mm(ol.CPoint(k).x), mm(ol.CPoint(k).y)] for k in range(ol.PointCount())])
    return o
for f in b.GetFootprints():
    bb = f.GetBoundingBox(False)
    p = f.GetPosition()
    cy = f.GetCourtyard(f.GetLayer())
    d["fps"].append({"ref": f.GetReference(), "val": f.GetValue(), "x": mm(p.x), "y": mm(p.y), "rot": f.GetOrientationDegrees(),
                     "layer": L(f.GetLayer()), "fpid": f.GetFPIDAsString(),
                     "bbox": [mm(bb.GetLeft()), mm(bb.GetTop()), mm(bb.GetRight()), mm(bb.GetBottom())], "court": polys(cy)})
    for pd in f.Pads():
        pp = pd.GetPosition()
        lays = [L(l) for l in pd.GetLayerSet().CuStack()]
        pth = pd.GetAttribute() in (pcbnew.PAD_ATTRIB_PTH, pcbnew.PAD_ATTRIB_NPTH)
        rec = {"ref": f.GetReference(), "num": pd.GetNumber(), "net": pd.GetNetname(), "x": mm(pp.x), "y": mm(pp.y),
               "layers": lays, "pth": pth, "npth": pd.GetAttribute() == pcbnew.PAD_ATTRIB_NPTH,
               "drill": [mm(pd.GetDrillSize().x), mm(pd.GetDrillSize().y)],
               "size": [mm(pd.GetSize(pcbnew.F_Cu).x), mm(pd.GetSize(pcbnew.F_Cu).y)], "rot": pd.GetOrientationDegrees(), "poly": {}}
        for lay in lays:
            if lay in ("F.Cu", "B.Cu") or pth:
                ps = pcbnew.SHAPE_POLY_SET(); pd.TransformShapeToPolygon(ps, b.GetLayerID(lay), 0, 5000, pcbnew.ERROR_OUTSIDE)
                rec["poly"][lay] = polys(ps)
                if pth and lay not in ("F.Cu", "B.Cu"):
                    pass
        d["pads"].append(rec)
for z in b.Zones():
    ol = polys(z.Outline())
    lays = [L(l) for l in z.GetLayerSet().CuStack()]
    if z.GetIsRuleArea():
        d["keepouts"].append({"layers": lays, "outline": ol, "name": z.GetZoneName(), "notracks": z.GetDoNotAllowTracks(),
                              "novias": z.GetDoNotAllowVias(), "nozone": z.GetDoNotAllowZoneFills()})
        continue
    fills = {}
    for lid in z.GetLayerSet().CuStack():
        fp = z.GetFilledPolysList(lid)
        fl = []
        for i in range(fp.OutlineCount()):
            o = fp.Outline(i)
            holes = []
            for h in range(fp.HoleCount(i)):
                ho = fp.Hole(i, h)
                holes.append([[mm(ho.CPoint(k).x), mm(ho.CPoint(k).y)] for k in range(ho.PointCount())])
            fl.append({"o": [[mm(o.CPoint(k).x), mm(o.CPoint(k).y)] for k in range(o.PointCount())], "h": holes})
        fills[L(lid)] = fl
    d["zones"].append({"net": z.GetNetname(), "layers": lays, "prio": z.GetAssignedPriority(), "name": z.GetZoneName(), "outline": ol,
                       "fills": fills, "uuid": z.m_Uuid.AsString(), "clr": str(z.GetLocalClearance()),
                       "minw": mm(z.GetMinThickness())})
for s in list(b.GetDrawings()) + [g for f in b.GetFootprints() for g in f.GraphicalItems()]:
    if s.GetLayerName() == "Edge.Cuts" and s.GetClass() == "PCB_SHAPE":
        if s.GetShape() == pcbnew.SHAPE_T_SEGMENT:
            d["edges"].append([mm(s.GetStart().x), mm(s.GetStart().y), mm(s.GetEnd().x), mm(s.GetEnd().y)])
        else:
            ps = pcbnew.SHAPE_POLY_SET(); s.TransformShapeToPolygon(ps, pcbnew.Edge_Cuts, 0, 5000, pcbnew.ERROR_INSIDE)
            for pts in polys(ps):
                for k in range(len(pts)): d["edges"].append(pts[k] + pts[(k + 1) % len(pts)])
ds = b.GetDesignSettings()
d["rules"] = {"min_clr": mm(ds.m_MinClearance), "min_track": mm(ds.m_TrackMinWidth), "edge_clr": mm(ds.m_CopperEdgeClearance),
              "hole_clr": mm(ds.m_HoleClearance), "hole2hole": mm(ds.m_HoleToHoleMin), "min_via": mm(ds.m_ViasMinSize)}
json.dump(d, open(out, "w"))
print("layers", d["layers"])
print("tracks", len(d["tracks"]), "vias", len(d["vias"]), "fps", len(d["fps"]), "pads", len(d["pads"]), "zones", len(d["zones"]), "keepouts", len(d["keepouts"]), "edges", len(d["edges"]))
print(d["rules"])
