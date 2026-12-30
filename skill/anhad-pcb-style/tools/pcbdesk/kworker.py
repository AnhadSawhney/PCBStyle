# Runs under KiCad's own python. JSON lines in on stdin, answers on stdout. Holds one board in memory so that a refill costs only the fill.
import sys, json, time, os
_out = os.dup(1); os.dup2(2, 1)                                               # KiCad chatter goes to stderr
import pcbnew
OUT = os.fdopen(_out, 'w')
b = None; U = {}
mm = pcbnew.FromMM
V = lambda p: pcbnew.VECTOR2I(mm(float(p[0])), mm(float(p[1])))
def nc(n):
    x = b.FindNet(n)
    if x is None: raise ValueError('net not on board: ' + n)
    return x.GetNetCode()
def index():
    U.clear()
    for t in b.GetTracks(): U[t.m_Uuid.AsString()] = t
    for z in b.Zones(): U[z.m_Uuid.AsString()] = z
    for f in b.GetFootprints(): U[f.m_Uuid.AsString()] = f
def op(o):
    k = o['op']
    if k == 'del':
        x = U.pop(o['uuid'], None)
        if x is not None: b.RemoveNative(x) if hasattr(b, 'RemoveNative') else b.Remove(x)
        return
    if k == 'T':
        t = pcbnew.PCB_TRACK(b); t.SetStart(V(o['a'])); t.SetEnd(V(o['b'])); t.SetWidth(mm(o['w'])); t.SetLayer(b.GetLayerID(o['layer']))
    elif k == 'V':
        t = pcbnew.PCB_VIA(b); t.SetPosition(V(o['at'])); t.SetWidth(mm(o['dia'])); t.SetDrill(mm(o['drill'])); t.SetIsFree(bool(o.get('free')))
    elif k == 'Z':
        t = pcbnew.ZONE(b); s = pcbnew.LSET()
        for l in o['layers']: s.AddLayer(b.GetLayerID(l))
        t.SetLayerSet(s); ps = pcbnew.SHAPE_POLY_SET(); ps.NewOutline()
        for p in o['outline']: ps.Append(V(p))
        for h in o.get('holes') or []:
            ps.NewHole()
            for p in h: ps.Append(mm(p[0]), mm(p[1]), 0, ps.HoleCount(0) - 1)
        t.SetOutline(ps); ps.thisown = False
        t.SetAssignedPriority(int(o['prio'])); t.SetLocalClearance(mm(o['clr'] or 0)); t.SetMinThickness(mm(o['minw'])); t.SetIslandRemovalMode(int(o['island']))
        t.SetPadConnection({'yes': pcbnew.ZONE_CONNECTION_FULL, 'no': pcbnew.ZONE_CONNECTION_NONE, 'thru_hole_only': pcbnew.ZONE_CONNECTION_THT_THERMAL}.get(o['connect'], pcbnew.ZONE_CONNECTION_THERMAL))
        t.SetCornerSmoothingType(3 if o['smooth'] == 'fillet' else 1 if o['smooth'] == 'chamfer' else 0); t.SetCornerRadius(mm(o['radius'] or 0))
    elif k == 'fp':
        f = U[o['uuid']]; f.SetOrientationDegrees(o['rot']); f.SetPosition(V((o['x'], o['y']))); return
    elif k == 'padnet':
        for p in U[o['fp']].Pads():
            if p.m_Uuid.AsString() == o['uuid']: p.SetNetCode(nc(o['net']) if o['net'] else 0)
        return
    t.SetNetCode(nc(o['net'])); t.SetUuidDirect(pcbnew.KIID(o['uuid'])); b.Add(t); U[o['uuid']] = t
def dump(zs):
    out = {}
    for z in zs:
        d = {}
        for l in z.GetLayerSet().Seq():
            if z.HasFilledPolysForLayer(l):
                ps = z.GetFilledPolysList(l); L = []
                for i in range(ps.OutlineCount()):
                    c = ps.Outline(i); L.append([[round(c.CPoint(j).x / 1e6, 6), round(c.CPoint(j).y / 1e6, 6)] for j in range(c.PointCount())])
                d[b.GetLayerName(l)] = L
        out[z.m_Uuid.AsString()] = d
    return out
def handle(m):
    global b
    c = m['cmd']
    if c == 'load': b = pcbnew.LoadBoard(m['path']); index(); return {'n': len(U)}
    if c == 'ops':
        for o in m['ops']: op(o)
        return {}
    if c == 'fill':
        nets = {t.m_Uuid.AsString(): t.GetNetname() for t in b.GetTracks()}; b.BuildConnectivity(); Z = [z for z in b.Zones() if not z.GetIsRuleArea()]
        if m.get('uuids') is not None: w = set(m['uuids']); Z = [z for z in Z if z.m_Uuid.AsString() in w]
        pcbnew.ZONE_FILLER(b).Fill(pcbnew.ZONES(Z))
        ren = [[u, n, U[u].GetNetname()] for u, n in nets.items() if U[u].GetNetname() != n]
        json.dump(dump(Z), open(m['out'], 'w')); return {'zones': len(Z), 'renet': ren}
    if c == 'text':                                                           # exact stroke-font box of a silk text, at the origin
        r = []
        for q in m['items']:
            x = pcbnew.PCB_TEXT(b); x.SetText(q['text']); x.SetTextSize(V((q['size'], q['size']))); x.SetTextThickness(mm(q['thick'])); x.SetPosition(V((0, 0)))
            bb = pcbnew.SHAPE_POLY_SET(); x.TransformTextToPolySet(bb, 0, 5000, pcbnew.ERROR_INSIDE); k = bb.BBox(); r.append([k.GetLeft() / 1e6, k.GetTop() / 1e6, k.GetRight() / 1e6, k.GetBottom() / 1e6])
        return {'boxes': r}
    raise ValueError(c)
for line in sys.stdin:
    try: r = handle(json.loads(line)); r['ok'] = True
    except Exception as e: r = {'ok': False, 'err': '%s: %s' % (type(e).__name__, e)}
    OUT.write(json.dumps(r) + '\n'); OUT.flush()
