# zones_vias_placement.md — filled zones, islands, pad attachment, via arrays/stitching, placement
Evidence: evidence/metrics/zone_study.txt, via_study.json, placement_study.json; renders evidence/renders/z_*.png. Human copper only (CC = zones/tracks in cc_sacred_baseline.json, 150 F/B zones).
Section A = observed habits (measured). Section B = NEW RULES stated by Anhad 2026-12-18 — they override A for any zone an agent creates or edits.

## A1. Zone taxonomy (observed)
| board | zones | small <25 mm² | median area mm² | pads touched/zone (med) | vias inside/zone (med / p90) |
|---|---|---|---|---|---|
| TriangleNode 2026 | 55 | 95% | 2.6 | 2 | 1 / 5 |
| CentralController 2026 (human) | 150 | 87% | 6.9 | 2 | 2 / 9 |
| Tetris MCU 2025 | 20 | 75% | 4.1 | 2.5 | 1 / 18 |
| BB v2 2021 | 20 | 70% | 7.8 | 3 | 1 / 78 (GND pour) |
| Basilisk 2023 | 12 | 17% | 47.5 | 3 | 5 / 9 |
Kinds: (1) POUR — whole-layer GND (both sides on 2L), rail regions; (2) SHAPE ZONE — small zone drawn as a lasso around a pad cluster to act as a fat, solid connection (pads cover 26–46% of its area); (3) KEEPOUT — RF/antenna (Tetris 16), mechanical, edge; (4) teardrops (auto).

## A2. How zone outlines are drawn (observed)
- vertices snapped onto pad edges: vertex→nearest-pad-edge distance mode 0.00 mm (TriangleNode 82, BB-v2 42, Tetris 22, BB-v1 17 vertices); CC modes 0.97 / 0.00 / 0.07–0.09.
- corner mix (outline interior angles): CC 69% 90°, 8.5% 135°, 5% 225°, 3% 270°; Tetris-MCU 18.5% 90°, 9.9% 135°; BB-v2 20.6% 90°, 8% 135°; the rest are loose free-angle vertices (11% CC … 63% Tetris, 77% TriangleNode incl. 60° triangle geometry). 10–36% of non-octilinear vertices are buried inside clearance (invisible in the fill) → he draws outlines as quick lassos and judges the FILL, not the outline.
- priorities: (near-)distinct level per overlapping shape — TriangleNode 48 levels / 55 zones, CC 65 / 150, Tetris 16 / 20; shape zones above the pour.
- corner smoothing: never set (TriangleNode 45 zones say "fillet" but no radius saved = no effect). Project option "Allow fillets outside zone outline" (`zones_allow_external_fillets`) already ON in TriangleNode, Tetris MCU, BB v2; OFF in CentralController, Basilisk, Tetris LED/T_Connector/antenna, IMUNode, BB v1.
- KiCad rounds convex FILL corners by min_width/2 (0.075 mm at 0.15) → fills almost never show a true 90° (CC fill vertices at 90°: 1.4%).

## A3. Islands (observed)
- pours: island removal = always (default). Shape zones: "never remove" (CC 98/150, TriangleNode 43/55) so a lasso that only partially overlaps its pads is never deleted.
- dead copper actually left after fill: 0 on TriangleNode, Tetris, BB-v2, Basilisk, CC F/B (CC's 5 dead islands, 0.27–2.63 mm² of +48V_XT60, are on the AI-made In1/In2); BB-v1 (2021) 3 (0.08–3.69 mm²) → since 2021 he leaves no dead copper. T_Connector intentionally keeps islands (un-netted mechanical zone, min island 10 mm², 8 islands, 40 vias).

## A4. Zone → pad attachment (observed)
- pad connection solid ("yes") on ~all zones; CC has 16 thermal zones (gap 0.2 / spoke 0.2: some GND and +5V_ISH_LEDS).
- per-pad overrides: mounting-hole pad + its 8 ring-via pads forced SOLID (CC 54 pads, Tetris 28); IC GND/EP pads SOLID (CC 32); FET no-connect pads NONE (CC 12); RF antenna feed pads NONE (Tetris AE1: keep GND pour off the feed); solder-jumper pads SOLID (BB-v2, Tetris).
- zone clearance 0.15 (latest); HV 0.4–0.5 (CC 13 zones: +48V_XT60, VBUS(5-48V), Net-(D6-K), buck nets); min width 0.15 (CC/TriangleNode; 12 TriangleNode zones 0.125), 0.25 (Tetris 18/20), 0.254 (BB v2 14/20).

## A5. Vias (observed)
- class mix: CC fanout 344 / pour-stitch 308 / shape-zone 240 / in-pad 9; Tetris-MCU stitch 341 (74%) / fanout 70 / in-pad 29 / shape 21; BB-v2 fanout 92 / stitch 59 / in-pad 34; TriangleNode stitch 49 / shape 32 / fanout 25 / in-pad 14.
- STITCH LATTICE (Tetris-MCU): square grid, pitch 1.50 mm, ONE board-wide phase (x ≡ 1.00, y ≡ 0.10 mod 1.5 for ~70% of 335 vias), 71% of nearest neighbours axis-aligned; lattice vias that collide with tracks/parts are DELETED, never shifted; edge rows 1.0–1.6 mm from the outline. 2021 (BB-v1): dense 1.0 mm (0.8 near parts) stitch fields. TriangleNode: opportunistic stitches in LED-grid interstices (no lattice).
- EDGE FENCE: T_Connector 18 vias at exactly 1.0 mm from edge; Tetris-MCU 45 vias within 1.6 mm of edge. RF FENCE: rows at 0.70 pitch along the antenna feed (Tetris).
- VIA ARRAYS (≥3 same-net vias, NN ≤1.05, no tracks): CC 82 arrays — 3-in-line ×53 (e.g. RS485 cell: 3 vias along each short edge of the cap's GND shape zone), 2×2, 2×3, 2×6 — pitch 0.80 (68/82); Tetris power fields 0.70–0.71 (4×2, 3×5, 24-via) + EP staggered 0.99; BB 1.0–1.03.
- VIA IN ZONE CORNER: CC 247 vias sit in a zone corner (213 in 90° corners, 34 in 135°); annulus tangent to both zone edges (gap 0.00 ×167, 0.05 ×123, 0.10 ×70, 0.20 ×42). Tetris: 10/12 in 135° chamfers, tangent. → habit: park vias in corners, outline tangent to the annulus.
- stitch vias are KiCad "free" vias (Tetris 393/461; CC 334/982).
- mounting holes: MountingHole_3.2mm_M3_Pad_Via (8-via ring), all pads solid.

## A6. Placement (observed)
- 2-pad passives sharing an exact centre x or y with a neighbour ≤6 mm away: CC 64%, BB-v2 70.5%, Basilisk 63%, Tetris 49–50%; rotation identical inside such rows 97–100%.
- ROW PITCH = ABUTTING COURTYARDS (KiCad IPC courtyard height): 0402 side-by-side 1.00 (end-to-end 1.90–2.00), 0603 1.47, 0805 2.0–2.1, 1206 2.2, 1210 3.20–3.25.
- package trend: 0805-only (Basilisk 2023) → 0402 dominant (BB 2021, Tetris 2025, CC 155/237 two-pad parts) → 0201 / 0603 on TriangleNode; 1206/1210 for bulk.
- ICs/connectors on 0.05 grid 67–91%.

## B0. KiCad zone rounding — verified behaviour (pcbnew ZONE_FILLER, KiCad 7.0.11 test boards; same SHAPE_POLY_SET::chamferFilletPolygon in KiCad master)
| case | result |
|---|---|
| convex outline corner, Fillet R | rounded at R; fill points 0.346–0.350 from a via placed (R,R) from a 90° corner (R 0.35) → concentric |
| concave outline corner (L/U shape) | SHARP unless project "Allow fillets outside zone outline" ON; then rounded at R (adds ≤R(√2−1)=0.145 copper outside the drawn outline; knock-outs still applied after) |
| corners of a zone cutout (hole) | same as concave: rounded only with that option |
| junction of two overlapping SAME-net zones | stays SHARP even with the option → draw one zone per copper shape |
| fill corners at clearance knock-outs / board edge | rounded by min width: convex ≈ w/2, concave = knock-out shape (pad+clearance → r = clearance); max fill-vertex turn 33° at w 0.25 |
| radius on short edges | clamped per corner: tangent length ≤ ½ edge ⇒ full R needs edge ≥ 2R/tan(θ/2) (90°: 2R; 135°: 0.83R) |
| R = 0 | no-op (`(smoothing fillet)` with no radius, as in TriangleNode) |
| thermal spokes | notch the fill with sharp corners → solid connection |
`tools/zone_outline.py kicad_fill()` emulates this to ≤0.03 mm² per zone (used for renders/audits only).

## B. RULES (Anhad 2026-12-18: "everything should be rounded … 0.05 mm seems fine for the gap … use KiCad's built-in filleting and minimum width") — every zone an agent draws or edits
- ZR1 OUTLINE = few vertices: octilinear edges (0/45/90/135°; only exception: edge parallel to a non-octilinear board edge), vertices on the 0.05 grid or exactly on a pad edge (his habit). NEVER add points to approximate an arc or a round; no free-angle lasso points. Zone borders have ONLY 135° corners (Anhad 2026-12-29, supersedes the earlier "prefer 90°"): chamfer every right-angle corner, convex or concave, with a 45° edge (about a quarter of the shorter adjacent edge, max 1 mm), shrinking the chamfer where it would uncover a same-net via or track end. `tools`-side helper: LEDJacket scratch/scripts/cc_power_cleanup_2026-12-29/chamfer.py. Use 45° edges where the zone follows a 45° obstacle/track run (even-clearance, layout_routing §10).
- ZR2 ROUNDING BY KiCad: every copper zone Corner smoothing = Fillet, radius R > 0 (file: `(fill yes … (smoothing fillet) (radius R))`). One R per zone: R = r_via + 0.05 where vias sit in its corners (0.6 via → 0.35, 0.4 via → 0.25); otherwise 0.35 for shape zones (board-wide uniformity), pours 0.35–1.0 (one value per board).
- ZR3 CORNER VIAS CONCENTRIC: a same-net via in a 90° corner between H/V edges sits exactly R from both edges (vertex = via ∓ (R, R), on grid) → KiCad's fillet is concentric, copper ring 0.05 beyond the annulus. Move the zone EDGES, never the via (`snap_edges_to_via` / `fix-corners`). All corner vias in one zone = one via size. No corner vias in 45° corners (a 45° edge can't be exactly R from a gridded via with gridded vertices). Vias along a straight edge: edge at R from the via centre (same look).
- ZR4 MIN WIDTH 0.25 (default; = round of ~0.125 on every knock-out corner). Drop to 0.2/0.15 only where a needed copper neck between knock-outs would vanish (check unconnected items after refill). Never below 0.15.
- ZR5 CONCAVE CORNERS: set the project option "Allow fillets outside zone outline" (Board Setup › Design Rules › Constraints; `.kicad_pro` board.design_settings `"zones_allow_external_fillets": true`). Draw each copper shape as ONE zone (L/U/T shapes as a single polygon) — overlapping same-net zones leave sharp junctions. Shape a pour with zone CUTOUTS (filleted) rather than sharp-cornered rule areas.
- ZR6 EDGE LENGTH ≥ 2R/tan(θ/2) next to every corner (0.70 for 90° at R 0.35, 0.29 for 135°) or KiCad silently shrinks that round (uneven look, breaks via concentricity).
- ZR7 islands: pours = always remove; shape zones may stay "never remove", but after every refill there must be 0 dead islands (delete or stitch). T_Connector-style intentional floating copper must be named (zone name) and justified.
- ZR8 pad attachment: solid default (spokes = sharp notches); mounting-hole + ring vias solid; RF feed pads none; thermal for ≤0603 passives on large pours (conventions_review C1) — tell Anhad when applied.
- ZR9 NO FENCED-OFF VOIDS (Anhad 2026-12-19, style violation): on every copper layer, no area inside a pour outline may be left blank because traces/vias/other zones wall it off from the fill (a "starved" area), and no filled island may be cut off (dead). Check: `pcbtool islands BOARD` after every apply+refill — target 0 starved areas >= 3 mm2 that a routing change could avoid. Fix, in order: (1) re-lane the fencing traces so they run tight together (pitch = width + clearance) and hug other copper, leaving the pour one connected region; (2) move the fencing trace to a layer where it splits nothing; (3) shrink/reshape the zone outline (power shape zones) so it does not claim area it can't reach; (4) last resort for GND pours: a stitch via in the void (list each one for Anhad). Current-carrying zones: a signal must not cross the current path's narrow part; keep the remaining neck >= the IPC-2152 width for the net's current (`pcbtool power`, `irdrop`).
- VR1 stitching: one board-wide square lattice (1.5 mm on 2L 1.0 mm boards), phase chosen so edge rows sit 1.0 mm from the outline; delete (never nudge) colliding lattice vias; edge fence 1.0 mm from edge; RF fence 0.7 mm pitch.
- VR2 via arrays: straight rows / rectangular grids, pitch 0.8 (0.6/0.3) or 0.7 when same-net dense; aligned with the pad edge they serve; put the end vias in the zone's 90° corners at (R, R) (→ ZR3) and the rest at R from the edge.
- PR1 passive rows: same package side by side at courtyard-abutting pitch, identical rotation, exact shared centre line.

## D. SPECIAL CASE: routing a region with zones instead of traces (Anhad 2027-01-01, TriangleNodeMatrix)
USE WHEN a pad matrix (LEDs, keys, sensors) or its via layer is to be all copper: every net is a zone, no free traces. Overrides ZR1 (octilinear, 135° corners), ZR2 (one fillet radius) and ZR4 (min width 0.25) inside that region only. Tool: `tools/zonekit.py`, `references/zonekit.md`.
- ZT1 GAP = MIN WIDTH. Use one number g for zone clearance and minimum copper width (0.10 on TriangleNodeMatrix). A line that squeezes between two pads then takes exactly 3g.
- ZT2 BORDERS ARE TANGENTS. A border is a straight line tangent to two rounded shapes: the corner of an own pad, or the clearance corner (pad radius + g) of a foreign pad the zone goes round. String these together like a taut string.
- ZT3 SQUEEZE ARC. Where a zone leaves a slot between two foreign pads, its minimum-width strip goes on round the pad corner as an arc of the same width, and the next border is tangent to that arc. Draw it as a real ARC TRACK on the zone's net (width g, radius pad corner + 1.5g, concentric), not as points in the outline.
- ZT4 ORDER. Outline first the zones whose borders are known, then the zone whose far side is ambiguous (squeeze arcs). The zone left between them gets a loose outline and a lower priority: KiCad fills the rest and gives it the matching tangents.
- ZT5 FREE SPACE. Where a zone can spread, continue the nearest clearance border straight on, horizontally or vertically. No orphan voids.
- ZT6 FEWEST POINTS. Never approximate a curve with many points. Rounding comes from: arc tracks on the net, rounded pad corners, clearance borders, KiCad's minimum-width rounding, and the zone fillet. Put vertices where they are hidden: inside own pads, inside foreign clearance, under a zone of higher priority.
- ZT7 VIAS AFTER THE ZONES. Microvias in the centre of pads. Through vias where a broken pattern leaves a pool of copper, or along the board edge. Then run the zones again round the vias.
- ZT8 VIA LAYER = VORONOI. (1) Link the vias of each net to their nearest neighbours with straight lines: this is the topology, links of different nets must not cross. (2) Grow circles from all vias at the same rate: vias that connect to the zone around them start at radius 0, all others at the clearance. (3) The bisectors, drawn g wide, divide the whole layer. (4) One zone per net along them, rounded corners, priorities set so KiCad fills as intended.
- ZT9 HIGH-CURRENT NETS in such a board: the supply pins of a connector get the largest possible copper on every layer that reaches them, straight to the row of strips or vias they feed. Signals go to the outer end of the row, not between the pin and its strips.
- FP1 FINE-PITCH QFN IN A TIGHT CORNER: lands of unused pins may be left out of a custom footprint, so the ground pour reaches the exposed pad. Courtyard close to the lands (0.10 mm used).

## C. Agent procedure for a zone
1. decide kind (pour / shape / keepout), net, priority (unique among overlaps), clearance 0.15 (HV 0.4), min width 0.25, pad connection solid, islands (pour: always; shape: never + verify), Fillet R (ZR2). Project: zones_allow_external_fillets true (once per board).
2. draw the region as ONE octilinear polygon hugging pad edges (vertices on grid/pad edges), every edge ≥ ZR6 length.
3. place corner/edge vias on grid, then move the zone edges to R from them: `zone_outline.snap_edges_to_via` (one corner) or `python tools/zone_outline.py fix-corners in.kicad_pcb -o out.kicad_pcb [--net N]` (whole board; edges move ≤0.2, vias never; sets R + min width). Settings only: `zone_outline.py apply … --radius 0.35 --min-width 0.25`.
4. refill: KiCad (B), or headless on a COPY `kicad-cli pcb drc --refill-zones --save-board -o drc.rpt copy.kicad_pcb` (KiCad 10; saves in place), or pcbnew Python `ZONE_FILLER(b).Fill(b.Zones())`.
5. `python tools/zone_audit.py board.kicad_pcb` → Z1 Z2 Z3 Z4(tessellation) PASS, 0 dead islands, Z9 ≈ 0 after refill → render (`tools/render_layers.py`) and look.
