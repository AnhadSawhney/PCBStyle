# workflow.md — procedures + acceptance checklist

## W0. Before ANY edit
1. Identify KiCad version (file header `generator_version`); his current = KiCad 10. Never down-convert files.
2. Snapshot: `git status` clean or commit; otherwise copy `<board>.kicad_pcb` → `<board>.pre_<task>.kicad_pcb` in the project's scratch area (follow the project's AGENTS.md for where scratch goes).
3. Capture a sacred baseline (UUID + geometry of every segment/via/zone/footprint) → JSON, e.g. `scratch/<board>_baseline.json` (format `{"tracks":[{"uuid":..}],...}` compatible with `tools/style_audit.py --uuid-allowlist`). Human copper in the baseline is immutable unless the user says otherwise.
4. Read the board's existing netclasses/rules; do not silently change them.

## W1. New board (schematic → layout)
1. Schematic per schematic.md (flat, framed blocks, labels on stubs, notes). ERC clean.
2. Board setup: stackup (2L 1.0 default; 0.6 for wearable; 6L 1.0 ENIG when dense multi-rail), fab rule file + `templates/anhad_style.kicad_dru`, netclasses from `templates/netclasses.json`, width ladder + via list, teardrops on.
3. Outline from mechanical (DXF from SolidWorks/Onshape): rounded corners r 2–6.5, chamfers matching enclosure; edge clearance zone.
4. Placement (layout_routing §1): connectors/mechanical first (locked), then ICs oriented so pin groups face their destinations (rotate 45° if it removes a crossing), decaps ≤2 mm, replicate channels, double-side passives if area-bound. Pin-swap in schematic to untangle, re-sync.
5. Power first: pours (GND both sides / plane), shape zones for rails with distinct priorities, via arrays at power pads, hot loops compact. Zone geometry per zones_vias_placement.md §C (few on-grid octilinear vertices; rounding = KiCad Fillet R + min width 0.25 + external fillets; corner vias concentric).
6. Fanouts (fanout.md): pad-width stubs, via rows/lattices by formula.
7. Buses and every group of similar nets: routing_method.md (R17). Plan layer/direction/gates per class (RM2), ordered bundles in physical pin order (RM3, `tools/riverkit`), pins assigned afterwards (RM6), power checked on a scratch copy (RM7). Pitch-preserving, concentric 45°; hug edges/neighbours.
8. Remaining single nets: checked waypoints (RM4) or shortest octilinear path (`pcbtool.py route`), ≤2 vias. No Freerouting (R16).
9. GND stitching lattice (1.5 mm on 2L), via fences on RF, stitching at plane transitions.
10. Silk/fab: refs 1.0/0.15 where room, labels, polarity, iBOM, fab drawing.

## W2. Editing an existing board
- Touch only what the task requires. Match the surrounding local style (measure neighbours with tools/style_audit.py on a region, or read widths of adjacent tracks) — local consistency beats global defaults.
- New tracks must snap to existing bundle pitch and bend stagger.
- Routing more than a handful of nets on an existing board is W1 step 7: routing_method.md, specs + virtual board, scratch-copy trial, apply once (RM8).
- Never re-pour with different zone settings; never change priorities of existing zones without reason.

## W3. Verification loop (mandatory before reporting done)
1. `kicad-cli pcb drc --refill-zones --schematic-parity --severity-error <board>.kicad_pcb -o <report>`: 0 errors, 0 unconnected.
2. `python tools/style_audit.py <board>.kicad_pcb [--layers ...]`: no FAIL. Compare metrics against references/evolution.md row for the same board class.
3. `python tools/fanout_audit.py <board>.kicad_pcb`: w/W = 1.0 for P ≤0.65, straight stub share ≥60%. `python tools/evenness_audit.py <board>.kicad_pcb`: no WARN (centring, uniform gap). `python tools/zone_audit.py <board>.kicad_pcb`: Z1–Z4 PASS for zones you created/edited, 0 dead islands, Z9 ≈ 0 after refill.
4. `python tools/render_layers.py <board>.kicad_pcb --out <dir>` + zoom renders of every fine-pitch IC/connector; LOOK at each image. Reject: wobbly bundles, uneven pitch, random via scatter, acute joins, tracks crossing pads diagonally, any-angle segments, unnecessary vias.
4b. After routing a group of nets: `python tools/riverkit/metrics.py tag=dump.json` (routing_method.md RM9): bundled %, corners per 100 mm, short-segment share, new vias each with a reason. A result can pass style_audit segment by segment and still not run as buses.
5. Baseline audit: every baseline UUID still present & unchanged (unless instructed).
6. Report: what changed (nets/regions), audit numbers, renders.

## Acceptance checklist (copy into report)
[ ] octilinear 100%; 45° corners ≥90%; 90° ≤3%; acute ≤1%
[ ] widths ∈ ladder; escape width = pad width (P ≤0.65)
[ ] topology planned before routing (routing_method.md RM2); bundles ordered, no crossings inside a class; pins assigned after routing; riverkit metrics reported (RM9)
[ ] bundles pitch-preserving, concentric bends (visual); one gap per region incl. obstacles; tracks centred between obstacles (evenness_audit)
[ ] conventions_review flags that apply were mentioned to Anhad
[ ] one signal via size; diff-net via c-c ≥0.8 (0.6 vias) / ≥0.78 (0.4 vias); vias ≤2 per signal net
[ ] pours solid-connected, clearance 0.15 (HV 0.4), islands removed; power via shape zones + arrays
[ ] zones rounded by KiCad only: Fillet R = r_via+0.05 (0.35), min width 0.25, project zones_allow_external_fillets true, corner vias concentric, outlines few octilinear on-grid vertices (zone_audit Z1–Z4 PASS, 0 dead islands)
[ ] stitching on one global lattice (1.5 mm, edge row 1.0 mm); arrays 0.8 pitch tangent to zone edges; passive rows courtyard-abutting
[ ] decaps ≤2.3 mm (≤1.7 target) from pins
[ ] replicated cells identical
[ ] teardrops on; edge clearance per variant; silk ≥0.8/0.15 not on pads
[ ] DRC 0 errors / ERC 0 errors; sacred copper untouched
[ ] constant width per trace, signals 0.25, no necking (`pcbtool.py check`/`lint`: 0 NECK); no new pour islands (`pcbtool.py islands --emulate`); power copper sized (`power`/`irdrop`)

## W4. Asking Anhad a question (Anhad 2026-12-19: "Do not assume I have the board layout memorized")
Routing is visual; text-only routing questions are hard for him to judge. Every question about a board area MUST come with pictures made by `tools/pcbtool.py ask` (or equivalent):
1. Overview: whole board, dim, with the area boxed and labelled, so he knows WHERE on the board it is.
2. Area zoom: crisp (≥40 px/mm), stacked layers + one image per relevant layer, mm grid with tick labels on all sides, scale bar, legend (layer colours, net→colour).
3. Every coordinate, refdes and net named in the question is ANNOTATED on the picture: refs outlined + labelled, nets highlighted in distinct colours and name-labelled along their copper, coordinates as labelled crosshairs ("A (181.20, 84.60)"). If the text mentions it, the picture shows it.
4. Options: one image per option (A/B/…) with the proposed copper overlaid in a bright colour on the same zoom; state the recommended option and why in one line.
5. Question text: short, lead with the decision needed, name constraints (clearance, layer, via budget) in plain words; refer to the labels in the images (A, B, U34, /DI_53), not raw uuids.
6. Before sending, LOOK at every image: labels readable, nothing important hidden, the thing asked about is obvious in under 5 seconds.
Command: `python3 tools/pcbtool.py ask BOARD --region x0,y0,x1,y1 --question "..." --refs U34,J_MEZZ1 --nets /DI_53,~^/RE_N_ --points 'A:181.2,84.6' --option A:a.json --option B:b.json --out DIR` → overview.png, area_stack.png, area_<layer>.png, option_<X>.png, ask.md (paste-ready text + tables).
For the layout consultant thread use `pcbtool.py consult` (render pack + context.json with the style rules).
