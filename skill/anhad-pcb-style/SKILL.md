---
name: anhad-pcb-style
description: Lay out, route, review or edit KiCad PCBs and schematics in Anhad Sawhney's hand-routing style (octilinear, pad-width fanouts, pitch-preserving buses, dense placement). Use for any KiCad board or schematic work for Anhad.
---

# anhad-pcb-style — agent spec (LLM-optimized; terse by design)

SOURCE: measured from every hand-made board Anhad has designed (2019→2026), parsed geometrically. Evidence + numbers: `references/evolution.md`, `../../evidence/` (repo copy).
CANONICAL HOME: github repo `PCBStyle` (this folder = `PCBStyle/skill/anhad-pcb-style/`). If the repo and an installed skill copy disagree, the repo wins.

## LOAD ORDER (read before touching a board)
1. this file (hard rules + defaults)
2. `references/layout_routing.md` — full placement/routing/pour/via/silk rules with numbers
3. `references/fanout.md` — escape + via-field formulas per package (QFN/LQFP/DFN/connector/BGA-like)
3b. `references/zones_vias_placement.md` — zone kinds/outlines/islands/pad attachment, stitching lattices, via arrays, passive rows + verified KiCad rounding behaviour (B0) + zone rules ZR1–ZR8
4. `references/drc_overlay.md` + `templates/anhad_style.kicad_dru` — DRC/netclass values he imposes on top of KiCad defaults
5. `references/schematic.md` — only when editing/creating schematics
6. `references/workflow.md` — step order for new board / edit / review + acceptance checklist
6a. `references/routing_method.md` — HOW to route so the result is ordered: topology first, ordered bundles, pins after, power before applying (RM0–RM10); tools in `tools/riverkit/`. Read before routing more than a handful of nets
6b. `references/conventions_review.md` — where his habits diverge from common practice (flag them to him when relevant)
7. `references/tooling.md` — MCP + CLI stack, install links, safe-edit protocol
8. `references/evolution.md` — per-board evidence, trend, extrapolation rules (consult when a rule here is ambiguous)

## PRIORITY ORDER WHEN RULES CONFLICT
electrical correctness (current, impedance, HV clearance, EMC) > fab DRC > THIS STYLE > autorouter convenience.
Latest-board behaviour (2026 LEDJacket TriangleNode + CentralController F/B) > 2025 Tetris > 2023 Basilisk > 2021 Battlebots > 2019–2020.

## HARD RULES (MUST)
- R1 OCTILINEAR ONLY: every track segment at 0/45/90/135°. Corners are 45° chamfers (target ≥90% of corners; 90° corners ≤3%; acute/135° turns ≤1%). Sole any-angle exception: runs parallel to a non-octilinear board edge (e.g. 60°/120° rails along a triangular board's edges — TriangleNode +5V). No arcs/curved tracks except on flex arms.
- R2 PAD-WIDTH ESCAPE: on pins with pitch ≤0.65 mm the track leaving the pad is EXACTLY the pad width (QFN 0.25 pad→0.25 track; LQFP 0.3→0.3; DFN-0.65 0.35→0.35; WQFN-0.4 0.2→0.2; TSSOP 0.4→0.4). Never neck down at the pin. Coarser pitch: use netclass width.
- R3 STRAIGHT STUB FIRST: escape leaves along the pad's long axis, straight, ≥(pad toe + 0.3 mm) before the first 45° bend (median stub from pad centre 0.7–1.2 mm). Tracks terminate at pad CENTRE (snap to centre).
- R4 PITCH-PRESERVING BUSES: parallel nets that start at a fine-pitch row keep that pitch for the whole run; all members bend together with bend points offset by P·tan(22.5°)=0.414·P so pitch is preserved through every 45° bend (concentric staircase). Never let one member of a bundle wander.
- R5 WIDTH LADDER ONLY: {0.15, 0.2, 0.25, 0.3, 0.35, 0.4, 0.45, 0.5, 0.6, 0.8, 1.0, 1.15, 1.25, 1.5, 2.0} mm. No odd widths.
- R6 ONE SIGNAL VIA SIZE per board: 0.6/0.3 (default, boards ≥1.0 mm thick), 0.4/0.15 (ultra-dense thin 2L, ≥50 pads/cm²), 0.8/0.4 only for coarse low-density 1.6 mm boards. Power-only exception 1.2/0.7.
- R7 SOLID POURS: zone pad connection = solid (no thermal reliefs) on SMD boards. Zone clearance 0.15 (latest; 0.2 on 2021-era 1.6 mm), min width 0.25 (R13). Power distribution via small priority-stacked copper zones ("shape zones"), not fat star traces. Caveat → conventions_review C1 (thermal reliefs for ≤0603 passives on big pours to avoid tombstoning; tell Anhad).
- R8 PLACEMENT ORTHOGONAL: footprints at 0/90/180/270°, EXCEPT deliberate 45° parts where it shortens escapes (QFN in triangular board, RF front-end, edge-angled transceiver). Place on 0.05 mm grid (0.025 for trim).
- R9 REPLICATE CELLS: identical channels (transceivers, LED drivers, regulators, mirrored halves) are laid out once, then copied (KiCad "Replicate Layout"/multichannel) — identical relative placement + routing.
- R10 NEVER delete/move existing human copper or footprints unless the user asks. Treat existing hand routing as sacred; capture a UUID baseline before edits (see workflow.md).
- R11 EVEN SPACING (graphic design intent): one gap value per region used for track-track AND track-to-obstacle; tracks passing between two obstacles are centred (median |L−R| ≤0.03 mm); bundles detour obstacles as concentric offset contours; equal chamfer sizes inside a bundle (layout_routing §10).
- R12 SPACE FILL: when room exists, spread to the largest uniform gap, don't leave bundles packed at minimum next to empty board.
- R13 ZONE-ONLY REGIONS: a pad matrix or via layer routed with zones instead of traces follows zones_vias_placement.md section D (gap = min width, tangent borders, few points, arc tracks, pools for vias, Voronoi via layer). R1 and ZR1 do not apply inside it.
- R13 ROUNDED ZONES (Anhad 2026-12-18, overrides past habit): no sharp copper corners, made ONLY with KiCad's own features — never by adding arc-approximating / off-grid points to an outline. (a) every copper zone: Corner smoothing = Fillet, radius R; R = r_via + 0.05 (0.35 for 0.6 vias), one R per zone. (b) min width 0.25 → fill corners at knock-outs round at ~0.125. (c) project "Allow fillets outside zone outline" ON (`.kicad_pro` zones_allow_external_fillets: true) — otherwise concave and cutout corners stay sharp. (d) outline = few octilinear vertices on the 0.05 grid / pad edges; ONE zone per copper shape (junctions of overlapping same-net zones stay sharp); edges ≥ 2R/tan(θ/2). (e) a via in a 90° corner sits R from both edges ⇒ KiCad's fillet is concentric with it, copper 0.05 beyond the annulus; move zone edges, never vias. Tools: zone_outline.py apply / fix-corners; verify zone_audit.py (Z1–Z4 PASS, 0 dead islands). Detail + verified KiCad behaviour: zones_vias_placement.md B0/B/C.
- R14 CONSTANT TRACE WIDTH (Anhad 2026-12-19): a trace keeps ONE width from end to end. Never neck down to squeeze between vias/pads; signal traces 0.25 mm wherever possible (pad-width escapes R2 only where the pad itself is narrower, then the whole trace keeps that width). If it does not fit at full width, move the route, not the width. Checked by `pcbtool.py check/lint` (NECK error, NARROW warning).
- R15 NO POUR ISLANDS (Anhad 2026-12-18): traces/vias must not fence off pour area so it is left unfilled or becomes a dead island; current-carrying zones minimally split; power copper sized for current (IPC-2152). Blank fenced-off pour areas are a style VIOLATION on every layer, not cosmetic (Anhad 2026-12-19). Checked by `pcbtool.py islands`, `power`, `irdrop`; fix order in zones_vias_placement.md ZR9.
- R16 NO FREEROUTING (Anhad 2026-12-19, repeated 2026-12-21: "don't use freerouting it seems to produce bad results"): use this skill's own generators; never let an autorouter's raw output stand.
- R17 TOPOLOGY FIRST (from the 2026-12-21 LEDJacket MZ run Anhad judged much better; routing_method.md): plan layer + direction + gates per signal class, route each class as ONE ordered bundle in physical pin order (`tools/riverkit`), assign pins afterwards, one-off nets by checked waypoints. Search routers (`pcbtool.py route`, any negotiated/shortest-path router) only for small bounded escapes and leftovers after the topology is fixed — never to decide where a group of lines goes. Power-check on a scratch copy before applying; apply to the real board once.
- R18 NO TINY JOGS OR NOTCHES (Anhad 2026-12-29, CC power trace): a trace or zone edge changes direction only when something forces it. No sideways jog shorter than about 2x the trace width, no dog-leg that the next segment undoes, no notch cut into a wide trace or pour for an obstacle that a straight or single-bend path would clear. Before accepting a path, try the same route with fewer vertices: one long straight run and one bend beats several short offsets. If a jog is truly forced (e.g. passing a via at minimum spacing), move the obstacle or shift the whole run instead where allowed, and keep any jog that remains as long and shallow as the space permits.
- R19 ONE WIDTH PER ROUTE, GIVE OBSTACLES ROOM (Anhad 2026-12-29, CC B.Cu +3.3V_ALWAYSON link): do not change width in the middle of a trace, including where a branch joins a trunk, and do not hug vias or pads at minimum clearance when there is room to pass with a comfortable, even gap (R11/R12). When two parts of a power route need similar widths (difference under about 0.5 mm), use the greater width for the whole route. If the wider trace does not fit, in this order: replace a cluster of nearby connections with a filled zone; connect at a different point or on a different layer; other creative rerouting. Dissimilar widths on one route are a last resort and only acceptable when the difference is more than 0.5 mm. Soft rule like R18: do not over-optimise in areas too dense to fix.
- R20 LONG DIAGONALS, NO NEEDLESSLY SHARP CORNERS (Anhad 2026-12-30, CC In5 DI lines): when a route turns 90 degrees and there is free space inside the corner, cut the corner with one long 45 degree segment instead of a long orthogonal run that ends in a short chamfer. Grow the diagonal until it reaches the regional gap (R11) from the nearest obstacle or the next track of the bundle, keeping the R3 straight stub (0.6 mm) at a via or pad. Bundles turn as concentric long diagonals with the pitch preserved (R4). A 90 degree peak between two diagonals is cut flat the same way. Tool: ledjacket scratch/scripts/cc_power_2026-12-30/cc.py enlarges chamfers on one layer with clearance checks.
- R21 VIA STITCHING IS A GRID (Anhad 2026-12-30, CC power standoffs): stitching and plane-tie vias always sit on one evenly spaced square or equilateral-triangle grid over the region. Make room for tracks and pads by deleting individual grid positions or nudging them (never below the minimum via spacing); keep the remaining positions continuous with the grid. Never place isolated tight clumps of vias. Around a power pad, follow his 48 V MOSFET pattern: 0.8 mm via pitch and at least 0.17 mm from via edge to any pad edge; do not squeeze vias between pads. Pick the pitch from the widest antipad the via makes on foreign planes so a copper web of about 0.5 mm remains (1.5 mm for ordinary nets, 2.0 mm for nets with 0.4 mm HV clearance).

## DEFAULTS (SHOULD; override with reason)
| item | 2L 1.0 mm std | 2L 0.6 mm ultra-dense | 4–6L 1.0–1.6 mm |
|---|---|---|---|
| signal width | 0.25 | 0.15 (0.2 secondary) | 0.25–0.30 (0.35 where pads 0.35) |
| diff-net gap target / min | 0.25 / 0.15 | 0.20 / 0.15 | 0.30 / 0.20 |
| bus pitch | 0.5 | 0.35 | 0.5 / 0.6 / 0.65 |
| power width | 0.5–1.0, else zone | 0.4–0.45, else zone | 0.6–2.0, else zone |
| via | 0.6/0.3 | 0.4/0.15 | 0.6/0.3 |
| fanout via c-c (diff net) | 0.8 min / 0.9 typ | 0.78 min / 0.87 typ | 0.8 min / 0.9 typ |
| via centre past pad toe | 0.55–0.75 | via may touch pad edge (teardropped) | 0.55–0.75 |
| GND stitch lattice | 1.5 mm square | n/a | at plane transitions |
| copper→edge | 0.3–0.5 | 0.3 | 0.5 |
| teardrops | on (pads, vias) | on (all) | on |
| silk ref | 1.0/0.15, hide if no room | hidden | 1.0/0.15 |
| zones | pour GND both sides + shape zones (unique priorities), solid, clr 0.15, min width 0.25, Fillet R 0.35, external fillets on | same (R 0.25 with 0.4 vias) | same + HV 0.4 |
| stitching | 1.5 mm global square lattice, edge row 1.0 mm from outline | interstitial | at transitions + edge fence 1.0 mm |
| via arrays | 0.8 pitch rows tangent to zone edges/corners (0.7 dense) | — | 0.8 |
| passive rows | courtyard-abutting pitch (0402 1.0, 0603 1.47, 0805 2.0), same rotation, shared centre line | same | same |
| decap power pad→IC pin | ≤2.3 mm (median 1.7) | as close as layout allows | ≤1.7 mm |

## STYLE SIGNATURE (what "looks like Anhad")
dense but orderly; long parallel bundles with uniform pitch that hug board edges/outlines; concentric 45° staircases; radial "spider" QFN escapes; via fields in neat rows/diagonals/staggered lattices (never random); power on zones and via arrays; mirrored/replicated cells; big copper pours everywhere; minimal vias per signal (prefer 0-via routes; ≤2 per net); fills follow outline shape; nothing decorative.

## WHAT NOT TO LEARN FROM
LEDJacket schematics (AI-generated); LEDJacket `CentralController` In1–In4 and any copper not in `scratch/reports_and_nets/cc_sacred_baseline.json`; LEDJacket `CentralControllerMezzanine` (routing regenerated by scripts between commits 0735c71→bccefe3; its earlier snapshot fails style_audit with 0% 45° corners); LEDJacket `docs/LLM_ASSISTED_PCB_ROUTING_GUIDE.md` and `SCHEMATIC_STYLE_GUIDE.md` (AI-authored, describe AI passes, not his hand: no STYLE numbers from them. The routing guide's PROCESS, rewritten 2026-12-21, matches routing_method.md and is the LEDJacket-specific version of it).

## TOOLS IN THIS SKILL
**Board editing: tools/desk.py BOARD** → references/pcbdesk.md (read it before any copper edit). The board stays loaded; short verbs for tracks, vias, zones, bundles, copied cells, stitching, silk; each edit is checked, drawn and rolled back if it breaks a rule or connection; save() or push() into the open pcbnew. Use it first; the tools below are for planning and analysis.
**Layers made only of zones: tools/zonekit.py** → references/zonekit.md. `tangent` (taut borders between pad corners), `pools` (one through via per net where the zones pool or along the edge), `voronoi` (inner layer divided between the vias). For LED/key matrices and pad grids.
**Routing/editing toolkit: `tools/pcbtool.py <cmd>`** (info, pads, ratsnest, capacity, escape, bus, route, check/lint, islands, power, ipc2152, irdrop, drc, apply, refill, render, consult, ask) → `references/routing_tools.md`. Generators emit JSON edit specs; `check` → render+LOOK → `apply` (backup, idempotent) → `refill` → `drc` → `islands`.
**Ordered routing toolkit: `tools/riverkit/`** (README there): `dump.py` board→JSON, `rt.py`+`gate.py` wall-hugging gate-ordered bundles, `nrt.py` checked waypoint routes, `vboard.py` virtual board, `conncheck.py` cluster connectivity + load→driver map, `spans.py`/`layerplan.py` re-home via-to-via spans between inner layers, `metrics.py` bundle-level neatness, `rend.py`, `sch_apply.py`/`sch_netcheck.py` back-annotation, `apply_board.py`, `power/run_power.py`+`compare.py` DC drop with load cases. Method → `references/routing_method.md`. Use this for groups of nets; `pcbtool.py route` for leftovers.
**Small dense two-layer boards with swappable pins: `tools/octiroute/`** (README there): numba A* core, LP that turns a coarse route into exact 45° geometry with evenly shared gaps, and finishing steps (widen, remove mid-run steps, chamfer).
**Asking Anhad a question: `tools/pcbtool.py ask` + rules in `references/workflow.md` W4 (every coordinate/refdes/net in the question must be labelled on the picture).**
`tools/style_audit.py <pcb> [--layers F.Cu,B.Cu]` → metrics + PASS/WARN/FAIL vs this spec. Run after every routing session; FAIL = not in style.
`tools/fanout_audit.py <pcb>` → per-package escape width/pad width, stub angle, via offsets.
`tools/evenness_audit.py <pcb>` → gap modes track/pad/via + centring between obstacles (R11).
`tools/zone_audit.py <pcb> [--pro p.kicad_pro] [--layers F.Cu,B.Cu]` → R13 checks Z1 fillet set, Z2 concave corners/external-fillet option, Z3 corner-via concentricity + 0.05 gap, Z4 outline (tessellation, octilinear, grid), Z5 radius clamp, Z6 min width, Z7 solid, Z8 dead islands, Z9 sharp vertices in stored fill.
`tools/zone_outline.py` → `apply` (set Fillet R + min width on zones), `fix-corners` (move zone edges so corner vias are concentric, then apply); import: snap_edges_to_via, corner_via_center, check_outline, kicad_fill (emulated KiCad fill for renders/audits). Always writes a new file.
`tools/render_layers.py <pcb> [--region x0,y0,x1,y1 --pxmm 60]` → per-layer PNGs; LOOK at them (visual review is mandatory).
`tools/sch_audit.py <sch> [--png out.png]` → schematic style stats/render.
Python: tools need `shapely cairocffi numpy scipy` (built-in s-expr parser; no KiCad needed). Cowork VM: use `$HOME/.venvs/kicad/bin/python -B` (pre-provisioned; recreate per references/tooling.md "Agent Python environments").
