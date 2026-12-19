# KiCad zone rounding test (2026-12-18) — KiCad 7.0.11 pcbnew Python (Ubuntu 24.04 package), ZONE_FILLER
make_and_fill.py builds a 20x20 board: A = 4x3 rect zone, Fillet R 0.35, min width 0.25, 0.6/0.3 vias at (R,R) from each corner;
B = L-shaped zone (one concave corner); C = rect zone crossed by an other-net 0.25 track + via (knock-outs).
- A: fill points within 0.5 mm of each corner via are 0.3458–0.3501 from the via centre -> KiCad fillet concentric with the via.
- B: concave corner (11,4) stays a sharp vertex with zones_allow_external_fillets=false; with true it is a 0.35 arc
  (SHAPE_POLY_SET::Fillet itself rounds concave corners; ZONE::BuildSmoothedPoly clips the result back to the outline unless the option is on).
- cutout_corners.py: corners of a zone cutout behave like concave corners (sharp unless the option is on).
- overlap_same_net.py: the concave junction where two overlapping same-net zones meet stays sharp with the option on or off.
- C: max turn per fill vertex after dedupe 32.7 deg at min width 0.25 -> knock-out corners rounded.
- zone_outline.kicad_fill emulation vs KiCad fill: symmetric difference 0.0000 (A), 0.0000 (B, option off), 0.0124 mm^2 (C).
render_zone_demo.py -> evidence/zone_rule_demo.png (CentralController +5V_ISH_LEDS cap zone: stored fill vs emulated fill after
`zone_outline.py fix-corners`; outline moved 0.05 at top/bottom, vias untouched).
