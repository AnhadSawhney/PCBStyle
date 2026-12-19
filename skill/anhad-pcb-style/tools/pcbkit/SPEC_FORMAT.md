# pcbkit edit spec (JSON) — the one interchange format every generator emits and `pcbtool apply` consumes
{
  "tag": "mz_di_bus",                       # optional; re-applying a tag first removes items added by the previous apply of that tag
  "paths":  [{"layer":"In4.Cu","net":"/DI_3","w":0.25,"pts":[[x,y],[x,y],...]}],   # one constant width per path (style R14)
  "vias":   [{"at":[x,y],"net":"/DI_3","d":0.6,"drill":0.3}],                       # through vias unless "layers":[a,b]
  "zones":  [{"layer":"F.Cu","net":"+5V","priority":10,"pts":[[x,y],..],"clearance":0.15,"min_thickness":0.25,"fillet":0.35,"name":""}],
  "delete_uuids": ["..."],                  # tracks/vias/zones by uuid
  "setnet": [{"uuid":"..","net":".."}],     # retarget a track/via
  "padnet": [{"ref":"U3","pad":"7","net":".."}],
  "newnets": ["/JTAG_TCK"]                  # nets the spec may create (apply otherwise refuses unknown nets as typos)
}
Units mm, KiCad coordinates (y down). Generators never write the board themselves: they emit a spec, `pcbtool check` validates it
(clearance + style lint), `pcbtool apply` writes it (backup + idempotent), `pcbtool refill` refills zones.
Board model: `from pcbkit import board; B = board.load(path)` -> B.pads/tracks/vias/zones/edges/cu (see board.py docstring).
