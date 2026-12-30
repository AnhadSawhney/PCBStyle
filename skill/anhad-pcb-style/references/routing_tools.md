# routing_tools.md — pcbtool: style-compliant routing/editing toolkit (no freerouting)
Entry: `python3 tools/pcbtool.py <cmd> -h`. Package `tools/pcbkit/`. Pure Python (numpy shapely cairocffi numba scipy scikit-fmm; pyamg optional for irdrop). KiCad (kicad-cli) only for `drc`/`refill`.
KiCad lookup: env `PCBKIT_KICAD_CLI` / `PCBKIT_KICAD_PY` → PATH → `C:\Program Files\KiCad\10.0\bin\kicad-cli.exe` → `/home/user/bin/kicad-cli` (cloud: docker wrapper, see tooling.md).
Board files are edited as TEXT (untouched bytes stay identical). Close the board in KiCad first (or File→Revert after), KiCad overwrites on save.

EDITING A BOARD: use tools/desk.py (pcbdesk.md) first; pcbtool for planning, capacity, IR drop, question packs.
WHICH TOOL (R17, routing_method.md): a GROUP of similar nets (bus, fan-out to replicated cells, per-channel selects) → plan the topology, then `tools/riverkit` (ordered bundles `rt.py`+`gate.py`, waypoints `nrt.py`). `pcbtool.py bus` for a single pitch-preserving bundle along a known centreline. `pcbtool.py route` (negotiated search) only for a small bounded escape or a few leftovers once the topology is fixed: on LEDJacket MZ it stalled at 78 of 104 lines with 27 % of track length bundled, against 112 of 112 and 82 % for the ordered method. riverkit specs use the same format, so `check`, `render --spec` and `apply` below work on them.

## Core loop (every edit)
```
ratsnest / pads / capacity           # understand: what is unrouted, pin rows, free lanes
escape | bus | route  --out s.json   # GENERATE a spec (never writes the board)
check BOARD s.json [--islands]       # clearance + style lint: errors block apply
ask/consult/render --spec s.json     # LOOK (mandatory); ask Anhad with annotated pictures if unsure (workflow.md W4)
apply BOARD s.json [--tag T]         # backup -> pcbkit_backups/, atomic, idempotent; same tag again replaces its items
refill BOARD ; drc BOARD --baseline before.json ; islands BOARD ; lint BOARD
```
Spec format: `tools/pcbkit/SPEC_FORMAT.md` (paths/vias/zones/delete_uuids/setnet/padnet/tag). Work on a COPY or in scratch; never on a sub-repo the user reviews by hand.

## Commands
| cmd | does | key options |
|---|---|---|
| info | layers, counts, via sizes, widths per layer | |
| pads REF | pad rows, pitch, side, class (qfn/dfn/lqfp/connector-row) | |
| ratsnest | unrouted connections: copper connectivity (pads, vias, tracks, zone fills) → clusters → MST, closest anchors | `--nets REGEX --skip-zone-nets --json` |
| capacity | how many w/c tracks cross a cut line on a layer + free intervals | `--layer --cut x1,y1,x2,y2 --width --clearance` |
| escape KIND REF | fanouts per fanout.md: `stubs` (F1 pad-width straight stub), `via_row` (F4), `via_lattice` (F5, v5 shared columns), `qfn_spider` (F2), `ep_vias` (F2 EP lattice); `meta.endpoints` = where routing continues | `--pins --side --s --c-toe --out` |
| bus | pitch-preserving bundle: concentric offsets of an octilinear centreline, bend stagger P·tan(θ/2), 90° = two 45°, nested peel-off; reports lane permutation/crossings | `--config {starts,ends,layer,width,gap,waypoints}` |
| route | negotiated-congestion (PathFinder) octilinear router: one constant-width track per connection, one layer unless a via is allowed, elongated pads left along their axis, ends snap exactly to pad/via centres; precheck says which connections have no single-layer path | `--nets REGEX / --conns json --layers In4.Cu,In1.Cu:1.2 --width 0.25 --clear 0.15 --grid 0.05(0.1 big boards) --turn 4 --via-cost 0|300 [--bridge] --via-keepout --keepout --zone-cost '{"GND":1.5}' --hug 0.2 --follow k,D[,pitch] --group-all --follow-nets --polish N --polish-hug 0.3 --pools json --protect REFS --budget s --png` |
| check BOARD SPEC | errors: CLEARANCE (HV 0.4), EDGE, SELF, ANGLE (non-octilinear), LADDER, NECK (R14 width change at a free node), VIA_SIZE; warnings: NARROW (<0.25 signal), VIA_COUNT (>2), TURN90, DANGLING, ISLAND (`--islands`) | `--signal-width --clearance --edge` |
| lint BOARD | same lint on existing copper (find necking/any-angle/off-ladder) | `--layers` |
| islands | starved pour areas + dead islands per zone/layer, the fencing tracks/vias, hints (stitch via at x,y / reroute net X / shrink zone); `--emulate` recomputes fills (use after apply, before refill); `--spec` = only NEW islands a spec creates | `--net --layer --region --min-area` |
| power | copper width/necks of current-carrying nets vs IPC-2152 (currents file `{"currents":{"+5V*":3}}`) | `--currents --rise` |
| ipc2152 | width calculator → ladder width or "zone" | `--amps --rise --oz --internal` |
| irdrop | DC IR-drop / current density on multi-layer copper (raster resistive grid, vias as barrels, sparse solve): drop per sink, hotspots vs IPC limit, via currents, heatmap PNG per layer | `--net --source REF[.PAD][:V] --sink REF[.PAD]:A --grid 0.1 --region --out` |
| drc | kicad-cli DRC (+ refill), summary by type/net, `--rules templates/anhad_style.kicad_dru` overlay on a temp copy, `--baseline` delta | `--nets REGEX --no-refill --parity` |
| apply BOARD SPEC.. | write specs (runs `check` first; `--force` to override) | `--out --tag --no-backup` |
| refill BOARD | headless zone refill (backup first) | |
| render | per-layer/stacked PNGs, spec overlay, marks, highlight nets | `--layers --region --stack --nets --spec --marks --drc` |
| netcheck BOARD | PCB pad nets vs schematic netlist (kicad-cli export): MISMATCH / MISSING / EXTRA / NET_RENAMED, intentional SWAPS (pin permutations, incl. across ICs of one net family) listed separately; `--swaps {"allowed":[{"ref":..},{"net_regex":..}]}` | `--sch --netlist --json` |
| schdiff SCH | visual schematic diff between git revisions (kicad-cli SVG; index.html with side-by-side / red-cyan overlay / slider + symbol/label change list). KiRI is bash/Linux, no KiCad 10 → not used | `--rev-a HEAD --rev-b WORKTREE --repo --out` |
| ask | question pack for Anhad: overview + area zooms + per-option images, refs/nets/points labelled, ask.md | see workflow.md W4 |
| consult | render pack + context.json (rules, nets, refs in area) for the layout consultant thread | `--region --nets --spec --question` |

## Router notes for `route` (from LEDJacket CC/MZ; for leftovers and bounded escapes, see WHICH TOOL above)
- Route a GROUP together (e.g. all `/DI_` + `/RE_N_` of a region) so negotiation resolves crossings; order = longest first.
- `single-layer reachable: n/m` tells how many connections can be done with 0 new vias on the given layers. For the rest: add a layer or allow deliberate vias (`--via-cost 300`, `--via-keepout` over connectors/fine-pitch areas); Anhad wants new vias rare, together in one neat row in open space.
- `--bridge` (with `--via-cost`): per connection, plan AT MOST ONE via at the cheapest site where a 0.6/0.3 via clears every layer (geodesic distance from both ends, all layer pairs); used only when no single layer joins the ends or the via saves more than via_cost (cells). Then both legs route single-layer in the same negotiation; the via is emitted only if both legs succeed. Planned vias keep via-to-via spacing; check the row looks neat (render) before apply.
- `--conns` json per connection: `a`/`b` = anchor | `[x,y]` | `"REF.PAD"` | LIST of those (multi-seed: the router picks the cheapest end, e.g. any of a cluster's vias); `layers` (subset), `via_cost`, `bridge`, `group`, `follow`, `follow_nets`.
- Pin swap (`--pools {"DI":["J1.3","J1.5",[x,y],..]}`, conns `{"net":<receiver net>,"pool":"DI","b":..}`): each pool source feeds at most one connection (clash = conflict, negotiated); the route takes the chosen source's net and the receiver's copper island (pads/vias/tracks touching `b`) is renamed via spec `padnet`/`setnet`; `--protect J_MEZZ1,J37` refuses renames that would touch those refs. Only swap where the schematic allows it (MZ DI/SR outputs on the MZ side) and update the schematic/`netcheck --swaps` afterwards.
- Lanes: `--follow k,D[,pitch]` + `group` (or `--group-all`, `--follow-nets` for existing tracks): cost +k when D mm off the target pitch from the group's other lanes -> parallel bundle; pitch default width+clear (tight), give the pad pitch for a pitch-preserving bus.
- `--polish N`: after negotiation, rip-up/re-route each net with all others fixed at higher bend cost (`--polish-turn`, default 3×turn) -> fewer bends; `--polish-hug 0.3` also pulls lanes against neighbours (bundling). Pools keep their source unless `--polish-free-src`.
- Router output is clean octilinear; for long parallel runs still check pitch/evenness and use `bus` (pitch-preserving) where nets run together.
- MZ-type boards: `--prefer-vias` (route via-to-via between existing cell vias) and open every signal layer; FMM geodesic heuristic is on by default (first iteration pays for the distance fields; fields are cached as float16).
- Big board: `--grid 0.1` (4× faster); fine-pitch areas `--grid 0.05 --region ...`.
- `--zone-cost '{"GND":1.5}'` discourages slicing planes; always run `check --islands` / `islands --emulate` before apply.
- `--png` = annotated result: route layers, spec paths bright with net labels, failures/conflicts ringed. `render --spec s.json --netlabels` for the same on any region.

## Gotchas
- DRC must run with `.kicad_pro` + `.kicad_dru` beside the board (else hundreds of false clearance errors).
- Stored zone fills are stale after apply → `refill` before trusting `islands`/`irdrop`/DRC.
- `apply` refuses nets not on the board (typo guard); ledger `<board>.pcbkit.json` records uuids per tag.
- Arcs are tessellated in the model (read-only); tools never write arcs.
- Git Bash (MSYS) rewrites any argument that starts with `/` into a Windows path (`--nets /RE_N_22` -> `C:/Program Files/Git/RE_N_22`). pcbtool undoes this for args under the Git root that are not existing files, but other tools don't: in Git Bash prefix commands with `MSYS_NO_PATHCONV=1` and write board paths as `C:/...` (not `/c/...`, which then stops converting), or use PowerShell. Regexes starting with `^/` are safe.
- Tests: `python -m pytest -q tools/tests`; fixtures = copies of the LEDJacket CC/MZ checkpoint boards in `$PCBKIT_FX` (default `/tmp/fx`), skipped if missing; `test_route_ext.py` needs no fixtures.
