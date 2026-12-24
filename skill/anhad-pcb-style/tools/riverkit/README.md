# riverkit — topology-first routing tools (ordered bundles, waypoints, virtual board)

Tools behind `references/routing_method.md`. Read that first: these tools only work when the topology is decided before they run.
Origin: LEDJacket `CentralControllerMezzanine` fan-out, 2026-12-21 (all 112 lines, 7 new vias, 82 % of track length in bundles). Ported from `LEDJacket/tasks/mz_route_fanout/`; the board-specific job scripts stay there as worked examples.

## How it fits together
```
dump.py board.kicad_pcb base.json            # KiCad python; read-only geometry dump (the baseline)
  rt.py + gate.py  (your job script)  -> spec_a.json    # one ordered bundle per signal class
  nrt.py           (your job script)  -> spec_b.json    # one-off nets by waypoints
vboard.py base.json virt.json spec_a.json spec_b.json   # virtual board: nothing written to the real board
  conncheck.py virt.json rules.json --map map.json      # every load reaches exactly one driver (net names ignored)
  rend.py virt.json out.png x0,y0,x1,y1 20 In1.Cu       # LOOK
  metrics.py final=virt.json                            # bundled %, corners / 100 mm, short segments
  power/run_power.py virt.json out --config cfg.json    # or on a scratch-copy dump after zones are refilled
  layerplan.py virt.json plan.json --pref ...           # re-home spans if a plane got cut
(your assign script: map.json -> setnet / padnet + schematic changes)
sch_apply.py in.kicad_sch changes.json out.kicad_sch ; sch_netcheck.py out.kicad_sch changes.json in.kicad_sch
apply_board.py scratch_copy.kicad_pcb final_spec.json   # KiCad python; scratch copy first, DRC, power, then the real board ONCE
```
Flat modules, not a package: run them as scripts, or put this folder on `sys.path` / `PYTHONPATH` and `import rt, gate, nrt`.
Python: analysis venv (`numpy numba scipy shapely cairocffi`; power also `matplotlib`). `dump.py` and `apply_board.py` need KiCad's own python (`pcbnew`): `"C:\Program Files\KiCad\10.0\bin\python.exe" -I`.
Specs use the pcbkit format (`../pcbkit/SPEC_FORMAT.md`: paths, vias, delete_uuids, setnet, padnet), so `pcbtool.py check / render --spec / apply` also work on them. `apply_board.py` adds `swap` (exchange two footprints), `relayer`, `move` (`[{ref,x,y,rot}]`) and `zone_outline` (`[{uuid,outline}]`); `vboard.py` mirrors them. `apply_board.py` also takes `zones` (new zone on one or several layers), `zone_props` (`[{uuid, clearance?, priority?, min_thickness?, layers?, net?}]`), `keepouts` (new rule areas) and deletes zones listed in `delete_uuids`; `vboard.py` does NOT model these (zone fills only exist after a real refill), so check them on a scratch-copy trial.

## Tools
| file | what | use |
|---|---|---|
| `dump.py` | board -> JSON (layers, tracks, vias, pads + polygons, zones + stored fills, edges, rules) | `dump.py board.kicad_pcb out.json` (KiCad python). Refill + save zones first |
| `rt.py` | `Router`: 0.05 mm grid octilinear A* that hugs a wall (board edge or the previous line of the bundle) -> nested, pitch-preserving bundles with concentric 45° bends. Jog removal, exact end snapping | `R = rt.Router(dump, w=0.25, clr=0.15, edge=0.4, terminals=[(x, y), ...])`; `R.route(layer, [src], [dst], wall=R.wall_mask(layer, hug_only=True), allow=mask)`; `R.commit(...)`; `rt.box_mask(R, boxes)` |
| `gate.py` | gate-ordered river routing. `escape` / `escape_pf`: every source reaches a gate line (slots from `lattice_gate`); the ORDER at the gate then decides which destination each line gets. `complete`: lines finished outermost-first, each hugging the previous | `esc = gate.escape_pf(R, layer, srcs, gmask, allow, net, allow_of=door)`; `gate.complete(R, layer, esc, seq, split, dest_vias, allow, net, counts=...)` -> assignment list |
| `nrt.py` | `NR(rt.Router)`: waypoint router, obstacles counted per physical copper cluster so a route may touch its own copper only. `wp(layer, net, [points or boxes])`: straight octilinear legs, checked; a blocked leg FAILS (strict). `force=True` = unchecked leg (measure it). `add_via`, `save(spec.json)` | one `W(...)` call per route in a job script; `prior=` paths from earlier specs are obstacles |
| `viaf.py` | where a new through via clears every layer: `via_ok(R, net, owns)`, `candidates(R, ok, pad)` | only after the 0-via options are exhausted |
| `phys.py` | physical clustering (pads + vias + tracks that touch), net names ignored. CLI lists clusters with more than one net name | `phys(d, skip=None)`; default skips nets that own a zone |
| `vboard.py` | virtual board = dump + specs | `vboard.py base.json out.json spec...`; `merged(base, specs)` |
| `merge.py` | several specs -> one spec, so the board gets ONE apply | `merge.py out.json spec...`. Applying specs one after another can leave a short in an intermediate board (new via on a track a later spec deletes); KiCad then renames the shorted item to the other net. Diff net names per uuid (before vs after dump) after every trial. |
| `specnets.py` | after a trial: every track and via the spec added exists with the spec's net; optional plane piece count | `specnets.py merged.json dump_after.json --pours "GND:In1.Cu,B.Cu"`. Catches new copper that KiCad renamed (a per-uuid net diff cannot see it) and a plane cut in two by several specs together. Exit 1 on a problem. |
| `conncheck.py` | connectivity by cluster against rules (loads regex, drivers regex, drivers per load, loads per driver); writes the load -> driver map used for pin assignment | `conncheck.py virt.json rules.json --map map.json`; exit 1 if bad |
| `clash.py` | pairs of spec paths on one layer closer than the pitch | `clash.py --min 0.399 spec.json` |
| `spans.py` | via-to-via spans of a layer and which other inner layers each fits on | `spans.py virt.json In1.Cu -v` |
| `layerplan.py` | re-home spans between inner layers (fixed rules per signal class, then longest-first into a preference list); adds `relayer` to an apply spec | `layerplan.py virt.json plan.json --pref In1.Cu,In2.Cu,In4.Cu,In3.Cu --rule 'In3.Cu:^/DI_:In1.Cu' --into spec.json --out spec_plan.json` |
| `rend.py` | PNG of a dump / virtual board, specs overlaid, grid, via net labels, refs | `rend.py virt.json out.png x0,y0,x1,y1 pxmm LAYERS --grid 10 --nozone`  `--annot notes.json --dim 0.3` draws option / decision pictures (title, legend, coloured sketch paths, marks, boxed notes with leaders). |
| `metrics.py` | bundle-level neatness numbers (see `routing_method.md` RM9) | `metrics.py before=a.json after=b.json` |
| `sch_apply.py`, `sch_netcheck.py` | back-annotate pin -> net changes into a schematic by editing label text only (byte-preserving); verify via kicad-cli netlist that only the requested pins changed | `changes.json = {"U25": {"4": "/DI_31"}}` |
| `apply_board.py` | apply a spec to a board in place (swap, delete, setnet, padnet, paths, vias, relayer, refill) | KiCad python; scratch copy first; no KiCad lock file |
| `power/run_power.py`, `power/compare.py` | DC drop + current density per net on all layers (zone fills, tracks, via barrels; sparse solve), load cases, per-load drop, via currents, current through cut lines, NOT CONNECTED loads; compare two runs | `run_power.py dump.json OUT --config cfg.json --board board.kicad_pcb`; `compare.py BASE NEW`. Config: copy `power/power_config.example.json` (nets: source refs, load ref template `F{n}` + pad; numbered load sets; cases; cut lines). `selftest.py` checks the solver analytically |

## Writing a job script (the board-specific part)
1. Collect terminals: source vias/pads and destination vias per group (cell), from the dump.
2. Bundle (one signal class, one layer): build `Router` with all terminals, `build_layer`, define the gate (`lattice_gate` in the gaps the lines must pass), an `allow` mask for the region (`box_mask`, distance from wall), `escape_pf` with per-source doors when the topology through a via field must be fixed, then `complete` with the destination sequence in gate order.
3. One-off nets: `NR(dump, prior=paths of earlier specs)`, then one waypoint list per route, lanes at the bundle pitch (0.4 mm for 0.25 / 0.15).
4. Save a spec per stage; never write the board from a job script.
Worked examples: `LEDJacket/tasks/mz_route_fanout/` — `di2.py`, `re2.py` (bundles), `in1.py`, `chain.py`, `east2.py` (waypoints), `assign.py` (pin assignment from the cluster map), `check.py` (board-specific checks), `trial.sh` (scratch-copy trial).

## Limits
- Grid 0.05 mm; terminals off the grid are reached by snapping the last bend (stays octilinear).
- All vias are treated as through vias. `spans.py` / `layerplan.py` are only valid under that assumption, for inner layers.
- `nrt` assumes one via size for new vias (`NR.via_d`, `NR.via_drill`, default 0.6 / 0.3).
- `gate.complete` handles destination groups of 1 or 2 lines.
- No arcs. Zone fills are read as stored; refill before dumping when power or islands matter.
- These tools produce order only if the plan is right. A search that does not converge is a topology error: look at the render.
