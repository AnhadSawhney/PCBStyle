# routing_method.md — HOW to route so the result is ordered (topology first)

Scope: any group of similar nets between regular terminal arrays (data buses, per-channel selects, fan-outs to replicated cells), plus the control nets around them. Tools: `tools/riverkit/` (README there). Style rules R1–R16 say what copper must look like; this file says how to get there.

SOURCE: process evidence, not hand-style evidence. LEDJacket `CentralControllerMezzanine`, same board routed twice by agents: 2026-12-19 negotiated-congestion search vs 2026-12-21 topology-first. Anhad 2026-12-21: the second "yielded a much better result" (neater, more ordered, more style conformant). Numbers: `evidence/metrics/routing_method_mz_runs.json`; picture: `evidence/renders/routing_method_mz_step11_vs_final.png`.

| inner layers | 12-19 search (`pcbtool route`-type) | 12-21 topology-first (riverkit) |
|---|---|---|
| lines completed | 78 of 104 DI/RE | all 112 + every control net |
| routing vias added | 15 | 7 |
| track length inside a parallel bundle | 27 % | 82 % |
| corners per 100 mm | 19.6 | 14.1 |
| segments < 0.5 mm | 23 % | 9 % |
| 45° corners | 98.4 % | 99.5 % |

Reading: the search result already passed the segment-level rules (R1, R5, R14). It failed R4/R11/R12 at the bundle level, and no polish pass added the order afterwards. Order has to be designed in.

## RM0. The rule
Decide the topology first, then generate paths. A shortest-path, negotiated-congestion or external autorouter never decides where a group of lines goes.

## RM1. Inputs to ask Anhad for (once; else state the assumption and go on)
- arrow sketch: where each signal class flows, one colour per class + legend
- what may be reassigned (connector pins, shift-register / buffer outputs, enable groups, which identical part sits where)
- what is sacred, what may move; track width + gap
- fan-outs finished by hand and replicated (R9): every repeated cell and connector ends in a regular row of vias. Irregular terminals = offer to replicate his template cell first.

## RM2. Plan (write it down before any route)
1. Classes: sets of interchangeable or similar lines.
2. One layer + one direction of travel per class per region. Perimeter classes hug the board edge; local classes fan out from their driver.
3. Regions and GATES. Gate = a line every member of a bundle crosses in order (gap between two cells, edge of a via field, corridor mouth).
4. Lane count at every cut: usable width / pitch ≥ lines crossing (`pcbtool.py capacity`). Short → change the plan, not the pitch or the width (R14).
5. Planes: RM7 now, not after routing.
6. New vias expected: list each with its reason. Target 0.

## RM3. Ordered bundles (river routing) — removes crossings and vias by construction
1. Do not fix source → destination. Route lines without net names.
2. Sources escape in physical pin order to the gate, in whatever order is natural.
3. The ORDER AT THE GATE assigns destinations (first at the gate → nearest destination on that side, outward). Planar nesting.
4. Lay the bundle outermost first; each line hugs the wall = board edge or the previous line, at fixed pitch → concentric 45° bends, pitch kept through corners (R4).
5. Net names and pins afterwards (RM6).
Tools: `riverkit/rt.py` (wall-hugging router), `riverkit/gate.py` (`lattice_gate`, `escape_pf`, `complete`).

## RM4. One-off nets by waypoints (chains, trunks, clock trees, links)
- Each route = list of octilinear waypoints; legs are straight and checked; a blocked leg FAILS. Move the waypoint or the lane; never loosen the search.
- Related lines in adjacent lanes at the bundle pitch → they read as one bus.
- Forced (unchecked) leg only for a measured tight spot; write the clearance beside it.
Tool: `riverkit/nrt.py` `NR.wp(...)`.

## RM5. Where search is allowed
- Rip-up / negotiated search (`gate.escape_pf`, `pcbtool.py route`) only for a small bounded escape (leaving a connector via field) or a few short leftovers, and only after the topology through it is fixed (which slot between which vias: per-source "doors").
- Not converged after a few iterations → stop, look at the render. It is a topology error, not a tuning problem.
- Every time a loose search was allowed on a whole group (strict off, "route the east side"), lines wandered and the result was discarded.

## RM6. Pins after routing
1. `riverkit/vboard.py` (dump + specs) → `conncheck.py` rules → load → driver map by physical cluster.
2. Keep net names another board or firmware depends on (interface pin keeps its net; the freely assignable end is relabelled).
3. Respect balance rules given (e.g. equal loads per enable line).
4. Back-annotate: `sch_apply.py` (labels only), `sch_netcheck.py` (only requested pins changed), DRC `--schematic-parity` = 0. Update pin-map docs; tell Anhad firmware maps changed.

## RM7. Power is part of routing (R15)
- One WHOLE plane per rail in every band of the board. Two classes crossing the same band must not both sit on planes of the same rail.
- Along a plane = narrows it. Across = cuts it. Along a via row = fences what is behind it.
- All vias through → a via-to-via span can sit on any inner layer: re-home spans (`spans.py`, `layerplan.py`) before rerouting.
- DC check on a scratch copy after each class and before applying (`riverkit/power/run_power.py` + `compare.py`, or `pcbtool.py irdrop`): worst drop, NOT CONNECTED loads, current through cut lines, vs the untouched board.
- Hard power keep-outs imposed before routing starve lanes (12-19: completion fell). Prefer the whole-plane rule, then measure.
Evidence: 12-21 first attempt, both data layers on +5 V planes → 6 loads disconnected, worst drop 24 → 175 mV; after re-homing spans 52 mV, all connected.

## RM8. Specs, virtual board, apply once
job scripts → spec JSON per stage (never write the board) → `vboard.py` → `conncheck.py` (0 bad) → assignment → scratch copy: `apply_board.py`, refill, DRC diffed against a DRC of the untouched board, power → no KiCad lock file → real board ONCE → DRC report.

## RM9. Acceptance (adds to workflow.md W3)
| check | tool | flag when |
|---|---|---|
| every planned line connected | `conncheck.py`, DRC unconnected diff | any bad |
| bundled % | `riverkit/metrics.py` | bus-type routing < 60 % (reference 82; search result 27) |
| corners per 100 mm | same | > 18 (reference 14; search 20) |
| segments < 0.5 mm | same | > 15 % (reference 9; search 23) |
| new vias | count, each with a reason | any without a reason |
| power | RM7 | any disconnected load; drop vs baseline reported to Anhad |
| look | `rend.py` per layer: whole board + each dense region | wandering member, uneven pitch, crossing inside a class |
Flag values were picked by an agent between the two runs of one board: they flag a result going wrong; they are not pass marks.

## RM10. Delegation
Subagents get lanes and waypoints, never goals. Look at their renders before using anything.

## Mistakes on record (LEDJacket MZ)
| date | what | result |
|---|---|---|
| 12-18 | freerouting, 112 nets | ~15 min per pass, almost no gain, no output |
| 12-19 | per-net shortest path | every line took the same lane by the cell row; 36 of 55, connector walled in |
| 12-19 | negotiated congestion + rip-up + polish, ~25 configurations | 78 of 104, 15 new vias, 27 % bundled |
| 12-19 | power keep-outs before routing | 64–70 lines |
| 12-21 | power checked last | planes cut; fixed by re-homing spans |
| 12-21 | greedy ordering at the connector | ~1 h lost until the slots through the via rows were fixed by hand |
| 12-21 | loose search for control nets; loosely briefed subagent | wandering lines, redone as explicit lanes |

## Splitting one board between parallel jobs (CentralController In5 run, 2026-12-22)
- Split by signal class and region only AFTER the topology is fixed, and give every job the same checker and the same base dump.
- A region boundary handed to a job is a guess, not copper. A job that reports "does not fit" against such a boundary gets the
  neighbour's real copper and a second pass before any line leaves the layer (10 of 13 lines fitted with the guess, 13 with the copper).
- Name each line by its destination; rename the source via in the spec (`setnet`) and let a pin-assignment step rename the stub and
  the pad afterwards. Shorts at the source pins in a trial before that step are expected; nothing else is.
- Merge all specs and apply once (`riverkit/merge.py`), also on scratch copies.
