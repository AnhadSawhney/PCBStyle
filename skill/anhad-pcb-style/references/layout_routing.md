# layout_routing.md — placement, routing, vias, pours, silkscreen, outline
FORMAT: rule-id | rule | numbers | evidence (board: metric). Numbers are measured, not guessed. "latest" = 2026 LEDJacket TriangleNode + CentralController human F/B copper.

## 0. Units, grids, coordinates
- G1 | footprint placement grid 0.05 mm; 0.025 for trim. | CC 80.5% on 0.05, 82% on 0.025; BB-v2 73.8% on 0.05; Basilisk 72.6% on 0.05 | dense LED arrays may use computed coordinates (TriangleNode 57% on 0.01 only) — allowed for geometric arrays generated from a formula.
- G2 | route on 0.025 / 0.05 grid; track endpoints land on pad centres or grid. | endpoints on 0.025 grid: Tetris-MCU 71%, BB-v2 76%, Basilisk 68%, CC 49%.
- G3 | chamfer jog quantum = 0.5 mm offset ⇒ diagonal length 0.707 mm. | median diagonal (between two orthogonal runs) = 0.707 on CC and TriangleNode; p10 0.21–0.42 (micro-chamfers on tight corners); long diagonals up to 3–5 mm for deliberate 45° runs.

## 1. Placement
- P1 | Orthogonal rotations; 45° parts only with purpose. | rotations orthogonal 97–100% every board; 45° parts 1–7 per board: TriangleNode MCU QFN (−135°) + SOT parts pointing pins at targets; CC one transceiver (U19 45°) to clear connector; Tetris RF matching/antenna block; BB-v2 7 parts.
- P2 | Pack tight: median pad-edge gap to nearest pad of another footprint 0.5–0.6 mm; p10 0.13–0.4 mm. | CC 0.39/0.62, BB-v2 0.13/0.52, Tetris-MCU 0.04/0.54, Basilisk 0.6/0.78 (p10/p50).
- P3 | Decoupling: cap power pad centre ≤2.3 mm from IC power-pin centre (median 1.7 on latest). Cap on same side as IC, power pad toward the pin, GND pad straight to a via/pour. Bulk caps one ring further out. | decap→pin median: CC 1.65, BB-v1 2.08, BB-v2 2.31, Tetris-MCU 2.29, Basilisk 2.90.
- P4 | Replicated cells: lay out one channel, replicate N×, identical spacing on a pitch that equals the connector/channel pitch. | CC 24× RS485 cell (DFN-8 transceiver + 3×2-via cap + Pico-Lock) on 10.5 mm pitch; Tetris-LED 6 BCR421 regulator cells mirrored; TriangleNode two mirrored LED triangles.
- P5 | Double-sided placement allowed and normal when area-limited: passives/connectors on B. | B.Cu footprints: TriangleNode 24/168, BB-v2 30/164, Tetris-MCU 18/99; CC 1/384 (single-sided by choice, thick connectors).
- P6 | Board-edge features: connectors at edges aligned to outline; parts placed parallel to angled edges (Basilisk 45° edge, TriangleNode 60° edges).
- P7 | Mounting holes: `MountingHole_3.2mm_M3_Pad_Via` (plated, ring of 8 stitching vias) when tied to GND. | CC 6, BB 4, Tetris-MCU 3.
- P8 | Fiducials: 3 global (+local near fine pitch) on assembled boards. | Tetris-LED FID1-7.

## 2. Track widths
- W1 | ladder only: 0.15, 0.2, 0.25, 0.3, 0.35, 0.4, 0.45, 0.5, 0.6, 0.8, 1.0, 1.15, 1.25, 1.5, 2.0.
- W2 | signal default by board class:
  - std 2L/4L 1.0–1.6 mm: 0.25 (BB-v1 89%, BB-v2 95%, Tetris-MCU 79% of signal length)
  - multilayer latest: 0.30 (55%), 0.25 (28%), 0.35 (12%) — width chosen = connected pad width (R2)
  - ultra-dense thin 2L: 0.15 (71%), 0.20 (21%)
  - coarse/early 2L 1.6 mm (Basilisk 2023): single width 0.4 for everything signal (96%) — DO NOT use for new work unless board is coarse and roomy
- W3 | escape width == pad width for pitch ≤0.65 (median ratio 1.00 across 18 package families). Pitch ≥0.8: netclass width (connector 1.0-pitch Pico-Lock 0.6 pad → 0.35 track).
- W4 | power: route as track only for short/low current; choose from 0.4/0.45 (0.6 mm board), 0.5/0.6/0.8/1.0 (2L 1.0), 0.6/1.15/2.0 (multilayer). Anything >~1.5 A or wide → copper zone shape (§5). | CC power widths 0.6, 1.15, 2.0; Tetris 0.8/1.0/2.0; TriangleNode 0.4/0.45.
- W5 | LED/current chains (series LED strings) get their own class: 0.6 mm (Tetris LED class: width 0.6, clearance 0.15).
- W6 | RF 50 Ω: netclass sized to stackup (Tetris had NC_RF-50R class + coplanar ground with via fence); never guess — compute with fab impedance calculator.

## 3. Spacing / clearance (what he actually leaves, not just DRC minimum)
- S1 | diff-net parallel gap preferred: 0.30 (CC mode 23%, Basilisk mode 44%), 0.25 (BB mode 46%, Basilisk 15%), 0.20 (CC 14%, TriangleNode 14%), 0.15–0.175 (Tetris, TriangleNode dense). Min ever: 0.12–0.15 (dense 2L), 0.127 (CC), 0.2 (BB, Basilisk).
- S2 | gap selection formula for a bundle: g = max(g_min_board, P_src − w) where P_src = pitch of the pin row it came from; if free bundle: g = w (0.25/0.25 → 0.5 pitch) on std boards, g = 0.2 with 0.3 tracks (0.5 pitch) on latest multilayer.
- S3 | measured bundle pitches (centre-centre): 0.5 (BB 46%, CC 17%), 0.65 (CC 14%), 0.6 (CC 11%), 1.0 (CC 12%, BB 15%), 0.7 (Basilisk 44%), 0.35 (TriangleNode 14%), 0.318 (TriangleNode, 0.15 tracks at 45°: 0.45/√2), 0.75 (Tetris-LED 23%).
- S4 | track→pad (diff net) typical 0.2–0.25, p5 0.11–0.21 (TET-LED 0.11, TriangleNode 0.13, CC 0.155, Tetris-MCU 0.18, BB 0.2). Do not graze pads at DRC min unless trapped.
- S5 | HV nets (≥30 V: 48 V, VBUS-EPR, LED 45 V): zone/track clearance 0.4–0.5 mm. | CC +48V_XT60 / VBUS(5-48V) zones clearance 0.4.
- S6 | copper→board edge: 0.5 (multilayer, latest), 0.3 (2L thin). Pours pulled back from edge by same.

## 4. Geometry of routing
- A1 | octilinear only (see SKILL R1). Measured turn distribution: 45° turns 88.1–95.6% (BB-v1 88.1 → BB-v2 91.0 → TriangleNode 90.9 → CC 95.6); 90° turns 0.9–3.4%; acute ≤1.1%. Any-angle length: 0% on Tetris; ≤0.3% on CC F/B; TriangleNode 1.7% = only +5V rails drawn parallel to the 60°/120° triangle edges (edge-parallel exception).
- A2 | layer direction preference is weak; do not force H/V layer assignment. Instead: top = component escapes + short local routing; bottom = long bundles/cross-board buses (Basilisk B.Cu 36.7% at 135°: the long 45° edge-hugging bus; TriangleNode B.Cu 53% vertical: 40-line fold-band bus).
- A3 | Bundles hug outlines/edges and each other: route long buses parallel to the nearest board edge or neighbour bundle at constant offset; nested concentric 45° bends (Basilisk diagonal bus; Tetris-LED nested LED chains; BB-v2 QFN→connector bundles).
- A4 | Bend stagger for pitch preservation: for bundle pitch P turning 45°, successive bend vertices shift by Δ = P·tan(22.5°) = 0.4142·P along the run (P=0.5 → 0.207; P=0.65 → 0.269; P=1.0 → 0.414). General: for turn angle θ, vertex offset between neighbours = P·tan(θ/2) (θ=90° → P). A 90° bundle turn is always done as two 45° bends; the inner member gets the shortest diagonal. Drag the whole bundle (KiCad "drag 45°") so it stays concentric.
- A5 | No acute junctions, no T into a track at an angle, no track running diagonally across a pad, no stub ends (dangling) and no loops.
- A6 | Track entry to pads: along pad axis; terminate at pad centre (CC 900 endpoints at pad centres; fine-pitch 60–100%).
- A7 | Minimise vias per signal: prefer 0-via routes; ≤2 vias per net typical. Use layer change only to cross a bus or reach a plane.
- A8 | Same-net parallel duplicates allowed for current (two tracks + zone) but prefer a zone.
- A9 | Keep bus order = pin order (pin-swap at schematic level to untangle, never cross a bundle with itself). On FPGAs/MCUs with free pins, do schematic pin-swaps first (synchronise netlist), then route.
- A10 | Fewest vertices (SKILL R18, Anhad 2026-12-29): no tiny jogs, no dog-legs that cancel out, no notches in wide traces or zone borders. A power trace that steps sideways by a fraction of its width to dodge a pad or via should instead take one straight line that clears it, or one 45° bend placed early. Review check: for every 3 consecutive segments where the 1st and 3rd are parallel and the middle one is shorter than 2x the trace width, either remove the offset or justify it by a named obstacle.
- A11 | One width per route (SKILL R19, Anhad 2026-12-29): a trunk and the links that join it share one width when their required widths differ by less than about 0.5 mm; use the greater one everywhere. Join a branch at an existing corner of the trunk so the node is one clean point with no stub or notch. Pass vias and pads centred in the available gap, not at minimum clearance. Alternatives before mixing widths: a filled zone for many close connections, a different tap point, a different layer. Review check: list every net whose track chain changes width; each one needs either a difference above 0.5 mm with a named reason, or a fix.
- A12 | Long diagonals (SKILL R20, Anhad 2026-12-30): review check: list every 90 degree turn whose chamfer leg is under 1.5 mm; if the chamfer can grow by 0.8 mm or more without breaking clearance, grow it. Process the inside track of a bundle first so the rest nest at the bus pitch.
- A13 | Stitching grids (SKILL R21, Anhad 2026-12-30): one grid per region, anchored so that large pads or standoffs sit symmetrically on it (for standoffs on a 10.75 mm pitch use 10.75/7 = 1.536 mm). Delete or nudge positions for clearance; nudges up to about a third of the pitch. Vias never touch a pad they are not meant to be in. Review check: nearest-neighbour distances of same-net stitching vias in a region should cluster at the grid pitch; flag any group of three or more vias closer than the pitch that is not a deliberate pad array.

## 5. Copper pours / zones  (full detail + NEW corner rules ZR1–ZR8: zones_vias_placement.md)
- Z1 | pour GND on both outer layers of 2L boards; inner plane GND on multilayer (In2 on 6L latest). Every free area filled.
- Z2 | pad connection SOLID ("yes"): CC 151/167 zones, all zones on TriangleNode/Tetris/Basilisk/BB. Thermal reliefs only for hand-soldered THT on thick planes.
- Z3 | zone clearance 0.15 (latest/Tetris), 0.2 (BB 2021, 1.6 mm), HV 0.4–0.5. Min width 0.15 (latest) / 0.25 (2021–2025). Island removal: remove.
- Z4 | "shape zones": power routed as many small zones (<25 mm²) each with a unique priority, outline drawn octilinear hugging pads. | CC 139 small zones, TriangleNode 52 (+5V ×27), Tetris-MCU 15, BB-v2 14. Priority stacking: overlapping shapes get distinct priorities (TriangleNode: 55 zones on 48 priority levels 0..47; CC 30+ levels).
- Z5 | distributed loads (many connectors on one rail) → one rail pour region, not star traces. | CC +5V_ISH_LEDS 49 F.Cu zones feeding 24 connector cells.
- Z6 | zone outline edges octilinear; follow board outline offset by edge clearance.
- Z7 | GND stitching: 2L boards → square lattice 1.5 mm pitch over open GND (Tetris-MCU 206/370 GND vias have NN = 1.5 mm exactly); plus rows along RF traces (fence, ~0.7–1.0 mm) and around board edge/mounting holes.

## 6. Vias
- V1 | sizes (one per board for signals): 0.6/0.3 (2021→2026 all boards ≥1.0 mm), 0.4/0.15 (TriangleNode 0.6 mm 2L), 0.8/0.4 (Basilisk only). Power-only: 1.2/0.7 (power_bodge).
- V2 | diff-net via c-c: min 0.8 (0.2 copper gap, hole-hole 0.5), typical 0.9 (0.3 gap), 1.0, 1.2 for 0.6 vias. 0.4 vias: min 0.78, typ 0.87–1.2.
- V3 | same-net via arrays (power pads, EPs, rail transitions): 0.6 vias at 0.7–0.8 pitch (CC nearest-neighbour over all vias: 0.8 ×418, 0.7 ×56, mostly power arrays); EP lattices 1.0 diagonal (fanout.md F2); 0.8 vias at 1.2 pitch (Basilisk 2×4 arrays). Arrays are rectangular/ staggered grids aligned to the pad, not random.
- V4 | via in pad: allowed for EP/thermal pads and power pads (BB-v1 47, BB-v2 34, Tetris 29, TriangleNode 14 (0.4/0.15 tented/teardropped)). For signal pins prefer via just past toe (fanout.md).
- V5 | fanout via rows: straight rows or diagonal (45°) rows off IC corners; staggered 2-row lattices under fine-pitch connectors (fanout.md F5).
- V6 | teardrops ON for vias/pads on new boards (latest TriangleNode: all 120 vias teardropped; project: td_onsmdpad, td_onpthpad, td_onvia, td_ontrackend = true).

## 7. Board outline / mechanical
- M1 | outline follows the enclosure/product: rounded corners (r 2.25–6.5 mm; small boards 2–3 mm), 45°/60° chamfers when product shape is angular; cut-outs with r ≥0.5 inside corners.
- M2 | stackups used: 2L 1.0 mm (default 2025+), 2L 0.6 mm ENIG (wearable/thin), 6L 1.0 mm ENIG (F/In1/GND-In2/In3/In4/B), 4L 1.6 mm (2021). Choose thinnest that meets mechanics.
- M3 | edge clearance per S6.

## 8. Silkscreen / fab layers
- K1 | refdes 1.0 h / 0.15 t (2023+), 0.8/0.15 (2021). Board labels/titles 1.5/0.25 or 2.0/0.3. Min text 0.8/0.15.
- K2 | hide refdes when it cannot sit adjacent and unambiguous (CC 31% visible; TriangleNode 0% visible, uses fab drawing + iBOM). Never overlap pads.
- K3 | label connectors/pins/polarity/switch functions on silk (BB "AVR"/"STM" jumpers, "HWB", "+" on battery); test points labelled.
- K4 | generate iBOM (InteractiveHtmlBom) + fab drawing for dense boards.

## 9. Power-electronics specifics (from CC buck, BB TPS54821, Tetris LM5157)
- PE1 | hot loop: input cap → high-side FET → low-side FET/diode on same layer, loop area minimal, zone shapes not tracks; SW node a compact zone, no via in SW node unless needed.
- PE2 | power pads get via arrays (V3) into the plane directly under them.
- PE3 | feedback/sense traces 0.25, routed away from SW node, Kelvin-connected at output cap.
- PE4 | annotate trace resistance where it matters (schematic note "0.15 Ω loss from trace" on LED chains).

## 10. Graphic-design rules (his stated intent: neat, evenly spaced, even clearance around obstacles) — measured by tools/evenness_audit.py
- D1 | ONE GAP VALUE PER REGION: the gap he uses between bundle members is the same gap he leaves to pads and vias he routes around. | modes (track-track / track-pad / track-via): CC 0.2,0.3 / 0.2,0.3 / 0.15–0.16 + 0.75; BB-v2 0.25 / 0.25 / 0.28–0.42; Basilisk 0.30 / 0.25 / 0.30; Tetris-LED 0.15 / 0.15 / –; Tetris-MCU 0.15–0.17 / 0.2–0.25 / 0.17–0.28.
- D2 | CENTRE BETWEEN OBSTACLES: a track passing between two obstacles (pads/vias/other tracks within 0.6 mm both sides) sits on the centreline. | median |gap_L − gap_R|: CC 0.005, Basilisk 0.002, Tetris 0.025, TriangleNode 0.026, BB 0.036–0.037 mm; exactly centred (≤0.01) 55–58% on CC/Basilisk. Target: median ≤0.03, ≥55% within 0.05.
- D3 | CONCENTRIC DETOURS: when a bundle meets an obstacle, every member deflects by the same 45° jog so offsets stay constant (bundle "flows" around it as an offset contour); never one track wrapping tight and neighbours straight.
- D4 | EQUAL-LENGTH LOOKING JOGS: chamfers inside a bundle are equal size; jog quantum 0.5 mm offset (0.707 diagonal) or bundle-pitch multiples.
- D5 | ALIGNMENT: via rows aligned on a grid/line, decaps aligned in rows, parallel parts with equal spacing, track ends meeting pads on the pad axis.
- D6 | SYMMETRY: mirror-symmetric circuits get mirror-symmetric routing (goggleFront, DualOSD, TriangleNode halves, Tetris regulators).
- D7 | FILL THE SPACE EVENLY: when room exists, spread a bundle to a larger uniform gap rather than leave it packed at minimum with a big empty area beside it (see conventions_review.md C9).
- D8 | EDGE-PARALLEL: long runs follow the nearest outline edge at constant offset, including non-octilinear edges (TriangleNode 60°).
