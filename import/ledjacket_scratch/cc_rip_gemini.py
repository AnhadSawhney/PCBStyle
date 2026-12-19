# KiCad python. Remove Gemini-made copper from CC working board (not F.Cu), keep listed In1 shared buses.
import sys, json, pcbnew
pcb, provf = sys.argv[1], sys.argv[2]
KEEP_IN1 = {"/SHARED_LED_RO", "/DE_MAIN_1", "/DE_MAIN_2"}
b = pcbnew.LoadBoard(pcb); prov = json.load(open(provf))
items = list(b.GetTracks())
rm = set(); keep_t = []
for t in items:
    if t.GetClass() == "PCB_VIA": continue
    u = t.m_Uuid.AsString(); ln = b.GetLayerName(t.GetLayer())
    if prov.get(u) == "gemini" and ln != "F.Cu" and not (ln == "In1.Cu" and t.GetNetname() in KEEP_IN1):
        rm.add(u)
    else:
        keep_t.append(t)
ends = set()
for t in keep_t:
    for p in (t.GetStart(), t.GetEnd()): ends.add((round(pcbnew.ToMM(p.x), 3), round(pcbnew.ToMM(p.y), 3)))
nv = 0
for v in items:
    if v.GetClass() == "PCB_VIA" and prov.get(v.m_Uuid.AsString()) == "gemini":
        p = v.GetPosition()
        if (round(pcbnew.ToMM(p.x), 3), round(pcbnew.ToMM(p.y), 3)) not in ends: rm.add(v.m_Uuid.AsString()); nv += 1
for t in items:
    if t.m_Uuid.AsString() in rm: b.Delete(t)
pcbnew.SaveBoard(pcb, b)
print("removed", len(rm), "of which vias", nv)
