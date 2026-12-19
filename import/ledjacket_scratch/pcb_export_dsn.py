# KiCad python: export Specctra DSN. usage: pcb_export_dsn.py board.kicad_pcb out.dsn
import sys, pcbnew
b = pcbnew.LoadBoard(sys.argv[1])
print("ok" if pcbnew.ExportSpecctraDSN(b, sys.argv[2]) else "FAILED")
