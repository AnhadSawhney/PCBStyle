import pcbnew, math
mm=pcbnew.FromMM
b=pcbnew.LoadBoard('test.kicad_pcb'); b.GetDesignSettings().m_ZoneKeepExternalFillets=True
net=[n for n in b.GetNetsByName().values() if n.GetNetname()=='P5V'][0] if False else b.FindNet('P5V')
def zone(poly,R,w,prio):
    z=pcbnew.ZONE(b); z.SetLayer(pcbnew.F_Cu); z.SetNet(net); o=z.Outline(); o.NewOutline()
    for x,y in poly: o.Append(mm(x),mm(y))
    z.SetCornerSmoothingType(pcbnew.ZONE_SETTINGS.SMOOTHING_FILLET); z.SetCornerRadius(mm(R)); z.SetMinThickness(mm(w))
    z.SetPadConnection(pcbnew.ZONE_CONNECTION_FULL); z.SetIslandRemovalMode(pcbnew.ISLAND_REMOVAL_MODE_NEVER)
    try: z.SetAssignedPriority(prio)
    except Exception: z.SetPriority(prio)
    b.Add(z); return z
z1=zone([(12,10),(18,10),(18,12),(12,12)],0.35,0.25,5)   # horizontal bar
z2=zone([(12,10),(14,10),(14,17),(12,17)],0.35,0.25,6)   # vertical bar, same net, overlapping -> L union with concave corner at (14,12)
pcbnew.ZONE_FILLER(b).Fill(b.Zones())
from shapely.geometry import Polygon
from shapely.ops import unary_union
polys=[]
for z in (z1,z2):
    fp=z.GetFilledPolysList(pcbnew.F_Cu)
    for i in range(fp.OutlineCount()):
        ol=fp.Outline(i); polys.append(Polygon([(pcbnew.ToMM(ol.CPoint(j).x),pcbnew.ToMM(ol.CPoint(j).y)) for j in range(ol.PointCount())]).buffer(0))
u=unary_union(polys)
print('union type',u.geom_type)
ext=list(u.exterior.coords) if u.geom_type=='Polygon' else []
print('pts near junction (14,12):',[[round(c,3) for c in p] for p in ext if math.dist(p,(14,12))<0.5])
print('pts near outer corner (18,10):',len([p for p in ext if math.dist(p,(18,10))<0.5]))
