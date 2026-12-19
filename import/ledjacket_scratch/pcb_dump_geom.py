# Run with KiCad's python: dump tracks/vias/pads/zone fills of a board to JSON for netview.py
import sys, json, pcbnew
b = pcbnew.LoadBoard(sys.argv[1]); out = sys.argv[2]
mm = pcbnew.ToMM
L = lambda i: b.GetLayerName(i)
d = {"tracks": [], "vias": [], "pads": [], "zones": [], "edges": []}
for t in b.GetTracks():
    if t.GetClass() == "PCB_VIA":
        p = t.GetPosition()
        d["vias"].append([mm(p.x), mm(p.y), mm(t.GetWidth(pcbnew.F_Cu)), t.GetNetname(), str(t.m_Uuid.AsString())])
    else:
        s, e = t.GetStart(), t.GetEnd()
        d["tracks"].append([L(t.GetLayer()), mm(s.x), mm(s.y), mm(e.x), mm(e.y), mm(t.GetWidth()), t.GetNetname(), str(t.m_Uuid.AsString())])
for f in b.GetFootprints():
    for p in f.Pads():
        poly = pcbnew.SHAPE_POLY_SET()
        lays = [L(l) for l in p.GetLayerSet().CuStack()]
        for lay in ("F.Cu", "B.Cu"):
            if lay in lays or (p.GetAttribute() == pcbnew.PAD_ATTRIB_PTH):
                poly = pcbnew.SHAPE_POLY_SET(); p.TransformShapeToPolygon(poly, b.GetLayerID(lay), 0, 10000, pcbnew.ERROR_INSIDE)
                for i in range(poly.OutlineCount()):
                    o = poly.Outline(i)
                    d["pads"].append([lay, f.GetReference() + "." + p.GetNumber(), p.GetNetname(), [[mm(o.CPoint(k).x), mm(o.CPoint(k).y)] for k in range(o.PointCount())], p.GetAttribute() == pcbnew.PAD_ATTRIB_PTH])
for z in b.Zones():
    if z.GetIsRuleArea(): continue
    for lid in z.GetLayerSet().CuStack():
        fp = z.GetFilledPolysList(lid)
        for i in range(fp.OutlineCount()):
            o = fp.Outline(i)
            d["zones"].append([L(lid), z.GetNetname(), z.GetAssignedPriority(), [[mm(o.CPoint(k).x), mm(o.CPoint(k).y)] for k in range(o.PointCount())]])
for s in b.GetDrawings():
    if s.GetLayerName() == "Edge.Cuts" and s.GetClass() == "PCB_SHAPE":
        if s.GetShape() == pcbnew.SHAPE_T_SEGMENT:
            d["edges"].append([mm(s.GetStart().x), mm(s.GetStart().y), mm(s.GetEnd().x), mm(s.GetEnd().y)])
        else:
            poly = pcbnew.SHAPE_POLY_SET(); s.TransformShapeToPolygon(poly, pcbnew.Edge_Cuts, 0, 10000, pcbnew.ERROR_INSIDE)
            for i in range(poly.OutlineCount()):
                o = poly.Outline(i); pts = [[mm(o.CPoint(k).x), mm(o.CPoint(k).y)] for k in range(o.PointCount())]
                for k in range(len(pts)): d["edges"].append(pts[k] + pts[(k + 1) % len(pts)])
json.dump(d, open(out, "w"))
print("tracks", len(d["tracks"]), "vias", len(d["vias"]), "pads", len(d["pads"]), "zonepolys", len(d["zones"]))
