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
7. Buses: route ordered bundles manually or scripted, pitch-preserving, concentric 45°; hug edges/neighbours.
8. Remaining nets: shortest octilinear path, ≤2 vias. Autorouter (Freerouting) only for non-critical leftovers, 0-via pass first, then CLEAN its output to octilinear/ladder widths/regular via spacing, or reject it.
9. GND stitching lattice (1.5 mm on 2L), via fences on RF, stitching at plane transitions.
10. Silk/fab: refs 1.0/0.15 where room, labels, polarity, iBOM, fab drawing.

## W2. Editing an existing board
- Touch only what the task requires. Match the surrounding local style (measure neighbours with tools/style_audit.py on a region, or read widths of adjacent tracks) — local consistency beats global defaults.
- New tracks must snap to existing bundle pitch and bend stagger.
- Never re-pour with different zone settings; never change priorities of existing zones without reason.

## W3. Verification loop (mandatory before reporting done)
1. `kicad-cli pcb drc --refill-zones --schematic-parity --severity-error <board>.kicad_pcb -o <report>`: 0 errors, 0 unconnected.
2. `python tools/style_audit.py <board>.kicad_pcb [--layers ...]`: no FAIL. Compare metrics against references/evolution.md row for the same board class.
3. `python tools/fanout_audit.py <board>.kicad_pcb`: w/W = 1.0 for P ≤0.65, straight stub share ≥60%. `python tools/evenness_audit.py <board>.kicad_pcb`: no WARN (centring, uniform gap). `python tools/zone_audit.py <board>.kicad_pcb`: Z1–Z4 PASS for zones you created/edited, 0 dead islands, Z9 ≈ 0 after refill.
4. `python tools/render_layers.py <board>.kicad_pcb --out <dir>` + zoom renders of every fine-pitch IC/connector; LOOK at each image. Reject: wobbly bundles, uneven pitch, random via scatter, acute joins, tracks crossing pads diagonally, any-angle segments, unnecessary vias.
5. Baseline audit: every baseline UUID still present & unchanged (unless instructed).
6. Report: what changed (nets/regions), audit numbers, renders.

## Acceptance checklist (copy into report)
[ ] octilinear 100%; 45° corners ≥90%; 90° ≤3%; acute ≤1%
[ ] widths ∈ ladder; escape width = pad width (P ≤0.65)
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
