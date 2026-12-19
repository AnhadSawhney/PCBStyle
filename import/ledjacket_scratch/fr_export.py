# KiCad python: lock all copper, unnet test pads, export DSN. usage: fr_export.py in.kicad_pcb out.dsn
import sys, pcbnew
b = pcbnew.LoadBoard(sys.argv[1])
for t in b.GetTracks(): t.SetLocked(True)
for fp in b.GetFootprints():
    if fp.GetReference().startswith('TP'):
        for p in fp.Pads(): p.SetNetCode(0)
print(pcbnew.ExportSpecctraDSN(b, sys.argv[2]))
