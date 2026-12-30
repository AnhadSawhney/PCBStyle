# pcbtool toolkit — status + handoff (2026-12-19, cloud session → local agents)
Reference: `skill/anhad-pcb-style/references/routing_tools.md`. Entry: `python3 skill/anhad-pcb-style/tools/pcbtool.py -h`.
Windows local: `py -3.12 -m pip install shapely cairocffi numpy scipy numba pyamg scikit-fmm` (cairocffi needs the Cairo DLL: KiCad ships `libcairo-2.dll` in `C:\Program Files\KiCad\10.0\bin` — put that on PATH, or `pip install pycairo` which pcbkit falls back to). kicad-cli is found at the default KiCad 10 path automatically.

## Verified (cloud, on copies of LEDJacket CC/MZ)
- Board model: pad polygons match KiCad's own (pcbnew) shapes exactly (1772/1772 pads); arcs, footprint Edge.Cuts cutouts, KiCad 6–10 net formats.
- apply: text edits, untouched bytes identical, backup, idempotent by tag. E2E on CC copy: route /RE_N_22,/RE_N_24 → check (0 errors) → apply → refill → DRC: unconnected −2, no new errors (16 s DRC).
- check/lint catch NECK (R14), NARROW, ANGLE, CLEARANCE (HV 0.4), EDGE, LADDER, VIA_SIZE/COUNT, DANGLING, new ISLANDS.
- ratsnest from real copper connectivity (zone fills included). Shows 0 mm items = missing layer change (track ends on two layers at one point).
- irdrop: CC +5V_ISH_LEDS (U32.5 → BUS4/BUS5/MP1 2.5 A each) max drop 3.5 mV, 18 s. GND return (corrected 2026-12-19: U32 pin 2 is the ACS772 LOGIC ground, not the return path; the return enters at J27's GND MP pads): 3.2 mV, no hotspot over the IPC guide.
- irdrop repro (CC checkpoint 20261218_0143_start, 1 oz all layers from stackup default):
  `pcbtool.py irdrop CentralController.kicad_pcb --net GND --source J27 --sink BUS6:3.75 --sink BUS7:3.75 --grid 0.1 --out out_gnd` (source = both J27 MP pads; auto-coarsened to 0.125 mm, 2.31 M nodes) → drop BUS6 3.19 mV (0.85 mΩ), BUS7 2.62 mV (0.70 mΩ); worst density B.Cu (124.30, 247.86) 1.47 A/mm smoothed = 59 % of the IPC-2152 1 mm/10 °C guide; worst barrel J28 THT pad 1.06 A. The old In1 (121.4, 202.1) 125 % hotspot came from the wrong source (U32.2) and is not real. Runtime 1105 s on Windows WITHOUT pyamg (install it: `py -3.12 -m pip install pyamg`).
  `--net +5V_ISH_LEDS --source U32.5 --sink BUS4:2.5 --sink BUS5:2.5 --sink MP1:2.5` → 3.5 mV, worst 1.44 A/mm (58 %). Sources/sinks were picked from the pad list, not the schematic: confirm the real load currents.
- tests: `python3 -m pytest -q skill/anhad-pcb-style/tools/tests` (fixtures copied to /tmp/fx; skip if missing).

- netcheck: MZ = only intentional J_MEZZ1 DI swap (11 pins) + 5 mounting holes on GND not in schematic; CC = U28 DI swap, RE_N swap across U37/U39/U43, and 2 REAL mismatches: J1.1 and U1.38 are /JTAG_TCK in the schematic but +5V_DIRECT_PROTECTED on the board (checkpoint 0143 copy) — check on the live board.
- schdiff: works (CentralController.kicad_sch bccefe3 vs 6584784, 4.5 s); HTML overlay not browser-checked.

## Router state / known limits
- MZ /DI_ + /RE_N_ (106 connections) on In4+In1 at grid 0.1: only 41 have a single-layer path at all (static copper separates the rest: connector lattice / cell rows) → they need a layer change or deliberate via (`--via-cost 300 --via-keepout ...`) or a pin/SR-output reassignment (MZ side only). See latest run numbers in the board threads.
- Negotiation keeps the previous route when a re-search fails; present cost capped (30).
- Output is octilinear, constant width, ends exact on pad/via centres, elongated pads left along their axis. Not yet: automatic bundling/even spacing of parallel nets (use `bus` for bundles), pools for pin-swap (was in LEDJacket scratch pathfinder.py `pools`; port if needed — `git show 419d94c:import/ledjacket_scratch/pathfinder.py`).
- `via_lattice` (escape) does not yet produce a clean J_MEZZ1 north row (reports conflicts); the accepted v5 lattice is already on the MZ board.
- qfn_spider bends corner pins toward the side end (radial); confirm with Anhad if it matters.
- islands on stored fills: stale fills give false "starved" areas — refill first (`pcbtool refill`) or use `--emulate`.

## MZ feedback round 1 (2026-12-19 07:00Z) — done in 825bd6f
- per-target geodesic heuristic (scikit-fmm on each layer's free space, inf outside the goal's 4-connected component → pruned); `--no-geodesic` to disable. Field computed once per target (first iteration is the slow one: ~300 s for 106 targets × 4 layers at grid 0.1 on MZ; later iterations ~50 s).
- 90° turns allowed at 4× turn cost (`--turn90`), so 1-cell 90° corridors are passable.
- `--prefer-vias` (ratsnest/route): end connections on the existing cell through-vias instead of B.Cu-only pads → MZ /DI_+/RE_N_ on In4,In1,In3,F.Cu: 106/106 single-layer reachable (was 41/106 with pad ends on In4/In1).
- source/goal states are the exact terminal centre cell only, already restricted to the component (reach precheck).
## Merged from LEDJacket scratch/scripts (local, 2026-12-19)
- bridge_route.py → `route --bridge` (with `--via-cost`): per connection, cheapest all-layer-clear via site from geodesic distances of both ends over all layer pairs, used only if no single layer joins the ends or it saves > via_cost; both legs then route single-layer in the same negotiation (via emitted only if both legs succeed). Per-connection `via_cost`/`bridge`/`layers` in `--conns`. Multi-seed ends: `a`/`b` may be lists (`--any-anchor` uses each ratsnest cluster's 12 nearest anchors). Group follow: `group` + `--follow k,D[,pitch]` (+ `--follow-nets`).
- pathfinder.py → `route --pools/--protect` (pin/output swap pools, source clash negotiated with history, receiver island renamed via padnet/setnet = pf_to_board), `--polish N --polish-hug --polish-turn --polish-free-src`. FMM fields cached as float16.
- annot_render.py → `render --netlabels` / `route --png` (net labels on spec paths; spec now drawn on every layer of a `--stack` render).
- Fixes found while testing on CC: a free track END as a route terminal was trapped inside its own track's clearance halo (route failed); terminals now open their own net's halo within 1 mm. Windows: pcbtool forces UTF-8 stdout; undoes MSYS path mangling of `/NET` args.
- Verified (Windows, KiCad 10 fixtures = CC/MZ checkpoint 20261218_0143_start): 47 tests pass (`PCBKIT_FX=<dir> py -3.12 -m pytest -q skill/anhad-pcb-style/tools/tests`), incl. new `test_route_ext.py` (synthetic boards: bridge, per-conn via cost, multi-seed, pool swap+rename+apply, protect, follow tight/pitch-preserving, polish). CC demo: `route --nets '^(/IMU_RS485_D[EI]|Net-.RN2)' --layers F.Cu,In3.Cu,In4.Cu:1.2 --via-cost 300 --bridge --any-anchor --grid 0.1` → 4/4 nets (6 legs) routed in 14 s, 2 bridge vias + 1 search via, `check` 0 errors.
- Not done: via-site planner that lines a group's new vias up in one row (bridge picks per connection, keeps spacing only); FMM npz reuse across runs; pools not yet tried on the real MZ DI/SR set.

## MZ full negotiation (cloud, 07:20Z, before the cache fix)
`route --nets '^/(DI|RE_N)_' --prefer-vias --layers In4.Cu,In1.Cu:1.1,In3.Cu:1.2,F.Cu:1.5 --grid 0.1`: 92/106 find paths, 14 fail, ~90 still overlap after 2 iterations (it0 303 s, it1 358 s: the FMM cache was thrashing at 64 entries, now 160). Negotiation alone does not untangle MZ: plan lanes/bundles first (capacity + bus, or bridge_route group-follow), then route joins per region with --region to keep iterations fast.

## CC feedback round 1 (07:17Z)
- done: `islands --baseline BOARD|json` (NEW/FIXED delta; output sorted by area), `apply` honours spec `newnets` (creates nets missing from the board, e.g. /JTAG_TCK; old-format net tables get new codes), irdrop repro above.
- route targets: pcbkit anchors always carry `layers` and the router only starts/ends on the terminal's own layers (pad layers, via span, track-end layer), so a bare (x,y) target cannot land on a wrong layer. Keep it that way when porting bridge_route.py.
- TODO from LEDJacket scratch/scripts/bridge_route.py: auto via-site search (per-layer Dijkstra maps from both ends + all-layer-clear mask → cheapest via cell), per-job via_cost (conns[i]['via_cost']), multiple seed sources/targets per connection, "group follow" penalty keeping lanes of a group parallel.

## Next (in priority order)
1. Feedback from CC and MZ routing threads → fix/extend.
2. Router: run pools on the MZ DI/SR set; via-site planner that puts all new vias of a group in one neat row; even spacing between lanes when room exists (R12).
3. escape.via_lattice: inward+outward split so 80-pin dual-row connectors fully escape.

## riverkit (2026-12-21, local session) — topology-first routing tools
- New: `skill/anhad-pcb-style/tools/riverkit/` (README there) + `references/routing_method.md` (RM0–RM10) + SKILL.md R17. Ported from `LEDJacket/tasks/mz_route_fanout/`, where the mezzanine job scripts stay as worked examples (they find riverkit through `_skill.py`).
- Why: on LEDJacket MZ the negotiated router (`pcbtool route` type) stalled at 78 of 104 lines, 27 % of track length bundled; ordered bundles + waypoints + pins-after gave 112 of 112, 82 % bundled, 7 new vias. Anhad: "much better result". `route` stays for leftovers and bounded escapes.
- Verified after the port (venv python, Windows): `vboard` = recorded virtual board (3710 tracks); `layerplan` = recorded plan (44 free spans); `conncheck` with MZ rules = 0 bad and the same load→driver map as the task's own check; `metrics` = recorded numbers; `nrt`/`rt`/`viaf` re-ran two waypoint stages (55 paths, 3 vias) byte-identical to the applied specs; `rt`+`gate` re-ran the RE bundle job (56 paths) identical to the same job on the pre-port modules; `power/run_power` = 51.768 mV / 37.239 mV as recorded, selftest ALL PASS; `tools/tests/test_riverkit.py` (synthetic board, no fixtures) passes.
- Not done: riverkit uses its own JSON dump (`dump.py`, needs KiCad python) instead of the pcbkit board model; `apply_board.py` needs pcbnew. Specs are pcbkit-format, so `pcbtool check/render/apply` work on them, but `swap` and `relayer` exist only in `apply_board.py`. `gate.complete` handles destination groups of 1 or 2 lines. No CLI wrapper in `pcbtool.py` yet.

## pcbdesk (2026-12-30, cloud session) — tools/desk.py
- New: resident board editor for agents (tools/desk.py, tools/pcbdesk/, guide references/pcbdesk.md). Tested on copies of CC, MZ, TN only; test summary and limits are in the guide.
- Finding: the generated konnect:*:clearance rules (0.127) in the CC/MZ .kicad_dru override the zones' own 0.15 mm, so pours sit at 0.127.
- Not done: automatic lane finding for spread bundles (a negotiation router was tried on CC RE_N and dropped, it never converged), mirrored cells in stamp, Windows run.
