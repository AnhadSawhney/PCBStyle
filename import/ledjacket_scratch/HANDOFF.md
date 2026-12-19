# Routing session handoff (updated 2026-12-18, cloud session)

All work is committed to the parent repo (`main`). The real board files in LEDJacket_PCB are untouched.
Cloud setup: KiCad 10 runs in Docker (`kicad/kicad:10.0`, start `sudo dockerd`). Wrappers `kpy` / `kicad-cli` live in /home/user/bin.
Run DRC inside the `proj/` folder (or a copy that has the .kicad_pro/.kicad_dru). Without those files the rules default to 0.2 and you get hundreds of false errors.

## Central controller (`reports_and_nets/cc_work/proj/CentralController.kicad_pcb`)
DRC baseline (unchanged by every step): clearance 8, hole_clearance 8, courtyards 53, pth_inside_courtyard 2, copper_edge 7, starved_thermal 13, solder_mask_bridge 73.
Unconnected: 100 -> 65.
- Done (each step has a backup `cc_stepN_before_*.kicad_pcb` and a spec `stepN_*.json`):
  - DI1-5, DI6-11, DI20-24 In4 bundles. DI12-19 is on In3.
  - RE1-5 on B.Cu.
  - RE11-19: a 9-via block at y=194.6, x 142.4-152.0, with B.Cu legs.
  - RE6-10 (step9) and RE20-24 (step10): no new vias. These are long explorer routes on In1/In3/In4/B.Cu.
  - SR outputs are permuted per `re_map1..4.json`.
  - RE12 zigzag fixed (step9b).
- Remaining unconnected:
  - Power and zone islands (GND, +3.3V_ALWAYSON, +5V_FPGA, +48V, +5V_DIRECT_*, VBUS).
  - DE_MAIN_2 west column (6).
  - SHARED_LED_RO, RE_SR_CLK/LATCH, SR_CASCADE_MAIN_TO_MEZZ.
  - About 30 MCU/PD/JTAG/IMU signals. Most are U2 to the PD controller area at x~77; see `drc10.json`.
  - The rest are test pads (ignore).
- Freerouting: `scripts/fr_export.py` (lock all copper, unnet TPs, export DSN) -> `scripts/fr_filter2.py` (class route/skip, drop GND planes) -> `java -jar freerouting-2.1.0.jar -de x.dsn -do x.ses -mp 2 -mt 1 -inc skip --gui.enabled=false --router.optimizer.enabled=false` under `timeout 600` -> `scripts/ses_to_spec.py` -> `pcb_add.py`.
  - The 30-net run did not finish one pass in 10 min, so use small subsets.
- `scripts/explore_route.py`: sequential A* from a source pool. Footprint Edge.Cuts cutouts (C59) are NOT obstacles, so pass them as `keepout`.

## Mezzanine (`reports_and_nets/mz_work/proj/...kicad_pcb` = `mz_step1_before_fan3` = fan2_base state)
- North-row escape: Anhad's rule is "2 traces between horizontally adjacent vias". That needs a 1.38 mm via pitch, and the 2.2 mm gap can't hold all 18 south escapes at that pitch.
  - Question posted with picture `mz_north_fanout_question.png` (project files/routing).
  - Options: send ~6 more pins north (recommended), a tight lattice with 1 trace between, or smaller vias.
  - Waiting on his answer. `fan3.json` is invalid.
- Then: transceivers and hook-up. Keep the power planes intact (~2.5 A per connector).

## Update (2026-12-18, later)
- CC: all 24 RE lines are routed. Unconnected count is 65.
- MZ: lattice v5 is in `proj/` (vias in shared vertical columns, 6 pins north) and Anhad accepted it "for now". v4 (staggered) is kept as `mz_step3_v4_before_fan5`.
- Freerouting 2.1.0 never produced a .ses:
  - `-mp` is ignored, so use `--router.max_passes=N`. `--router.save_intermediate_stages` writes nothing in CLI mode.
  - CC (30 nets): about 17 min for pass 1 and 2-8 min per pass after that. It plateaus around pass 17-22.
  - MZ (112 nets, In2/In3 typed as power): about 15 min per pass with almost no gain.
  - The cloud VM restarted mid-run and killed the last CC run at pass 6 of 8.
  - The DSNs are in `cc_work/freerouting/`. On a local PC, freerouting can run to completion with a GUI.

## MZ hook-up attempt (2026-12-19)
- `octo_route.py` now has `detour` [ratio, slack] pruning and `zone_block` (fills of listed nets act as obstacles). `explore_route.py` passes `detour` through.
- Greedy one-net-at-a-time routing on In4/In1:
  - RE-first: 36 of 55 RE routed, and they walled in the connector.
  - DI fixed pairs: 13 of 43 routed. DI with a source pool: 11 of 43 routed.
  - Each net routes fine on its own. The cause is that every shortest path takes the single lane at y≈78 between the cell vias and the cutouts, while the band above the cell row (y 68-74) stays empty.
- Picture: project files routing/mz_hookup_congestion.png.
- Next step: a lane planner (CC-bus style). Assign each net a lane in the top band (y 68-74) and in the side bands, ordered so there are no crossings. Use A* only for the short escapes. Nothing from these trials has been applied to the board.
- Rainbow trial (`exMZdi4.json`: hug [1,15], penalty for the cell-row lane, farthest-first, grid 0.2, hw 1.5): 9 of 49 routed. The outer lanes work, but the first few escapes fence in the connector on In4/In1, so everything after them fails. The connector escape needs to be designed deterministically: straight north between the via columns, then through the gaps in the cell row into the top band. After that, the router only has to join lanes. Picture: routing/mz_rainbow_trial.png.
- `scripts/cut_capacity.py` counts free lanes across cut lines on each layer. Capacity is fine everywhere (In4 alone: right band ~33, connector exits 16 W / 23 E).

## MZ negotiated router (2026-12-19, paused at Anhad's request)
- New: `scratch/scripts/pathfinder.py` (numba PathFinder: each connection = one track on ONE layer via-to-via; pools allow
  DI / SR-output reassignment on the MZ side only; optional costly deliberate vias via `via_cost`). `pathfinder_v1.py` = no-via version.
  Render: `scratch/scripts/render_pf.py geom spec out.png [x0,y0,x1,y1] [px/mm] [conflict_pts.json]`.
- Inputs/state in `reports_and_nets/mz_work/pathfinder/` (mz5.json = geometry of the current MZ board with fan5; gunzip the *.npy.gz histories).
  Run: `python3 pathfinder.py mz5.json pf3.json pf3_out.json --iters 200 --state pf3_st.json --budget 540` (resumes from state).
- Result so far (pf2, no new vias, 58 iterations): 103/104 connections find a path but ~20 still overlap, mostly crossings in the
  right-side band (x 214-224, y 95-135, In4 only; In1 there is fenced by the RO/DE bus, B.Cu full of parts) and around U_SR4 (150-165, 75-85).
  These look like true single-layer topology limits -> pf3 adds deliberate vias at cost 500 (keepout over the connector [160,76,200,90]);
  pf3 only ran ~1 iteration before the pause.
- Bug fixed: float32 G vs float64 g stale-check skipped valid states (made reachable dests look unreachable).
- Not done yet: output is not in Anhad's style (meandering lanes). Plan after convergence: style pass (re-route each net with
  others fixed, straight lanes, nesting, even spacing), apply to board (rename MZ dest nets to the source net, never CC/J37), DRC, renders.
