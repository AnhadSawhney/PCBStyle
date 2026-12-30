# pcbdesk.md — `tools/desk.py`: PCB editor for agents (board stays loaded, verbs in, short report + picture out)
USE FOR: every copper/zone/via/silk edit on a board. `pcbtool.py`/`riverkit` remain for whole-board planning, IR drop, capacity, question pictures.
WHY: one call = one transaction: edit → zone fill estimate → clearance/hole/edge/keepout/courtyard check → connection check → style lint → picture of only what changed → rollback if it broke something. No JSON specs, no KiCad round trip per edit, no board dumps in context.

## Setup
`pip install numpy shapely scipy numba cairocffi kicad-python`. KiCad 10 does the exact fills, `drc()` and `save()`; it is found as in tooling.md (`PCBKIT_KICAD_CLI`, `PCBKIT_KICAD_PY`, PATH, `/home/user/bin`). Cloud: start dockerd + wrappers first (tooling.md; the python wrapper needs `docker run -i`).
Keep `.kicad_pro` and `.kicad_dru` beside the board: rules are read from them (last matching custom rule wins; it also beats the zone's own clearance).
Session data (log, pictures, backups): `/tmp/pcbdesk/<board>-<hash>/` or `$PCBDESK_DIR`.

## Loop
```
D="python3 tools/desk.py BOARD.kicad_pcb"
$D open                                         # about 4 s on the controller, later calls 0.5-1.5 s
$D -c "near('U1.19',1); net('/FT_D1')"          # look: ids like t321 (track) v1455 (via) z4eee (zone)
$D -t "RE_N 7 to J37" <<'E'                     # act: batch related verbs in ONE call
rm(dict(net='/RE_N_7',layer='In5'))
wire('U3.5','F',(171,200),'In5',(180,209),'F','J37.12',w=.25)
E
$D -c "drc()"                                   # KiCad DRC, only what is new since open
$D -c "save()"                                  # or push() into the open pcbnew window
$D stop
```
- Input is Python: loops, variables and `B` (board model) work. Points: `(x,y)`, `'U3.5'`, an id. Layers: `'F'`, `'In5'`, `'F,B'`. `desk.py help <verb>` prints the arguments.
- Report says `#n` (undo number) or `REJECTED` + reasons with everything rolled back. Fix the cause. `--allow` only when ripping up on purpose; `--dry` to try.
- LOOK at the picture when the path is new or the report has a style note. `--noimg` for bulk work.
- `undo(n)`, `redo()`, `log()`, `changes()` work across calls. The file changes only with `save()` (backup kept, read back and compared). `save()` refuses if the file changed on disk meanwhile or the board is open in KiCad.
- ALWAYS `drc()` before `save()`/`push()`: silk over the edge, narrow necks, isolated copper and dangling vias are judged by KiCad only.

## Which verb
| want | verb |
|---|---|
| what is here / why does it not fit | `near` `region` `room(p)` `spots(net,p)` `fp` `net` `opens` `clusters` |
| known path | `trace` (one layer), `wire` (points + layer names; a layer name after a point drops a via). Corners become 45°, off-grid ends are absorbed |
| one connection, path unknown | `route(a,b,'F,In5',vias=1)`; split it at a way point to steer it |
| N parallel nets | `bundle(nets,a,b,layer)`; between facing pin rows it finds the comb itself; spread-out ends need `trunk=`/`through=` guides |
| lanes along a given centre line | `lanes(nets,pts,layer,w,gap)` |
| escapes | `fanout(ref,pins,kind='via' or 'stub')` |
| nudge | `move(ids or ref or box,dx,dy)`; attached tracks follow |
| power copper | `zone` `zadd` `zcut` `zedge` `zmerge` `zfix` (135° corners + fillet; `square='out'` or `'in'` also turns odd-angle edges into straight + 45° parts), then `necks(net,width)` `islands()` |
| via grid (R21) | `stitch(net,area,pitch)`: one even grid, blocked positions dropped or nudged; `dry=True` counts. `pattern='checker'` with `net='GND,+5V'` alternates two nets; `avoid=['H4.1'],keep=.2` keeps vias off a solder land |
| repeated cells (R9) | `capture('port','U5 R5 C5')` on the good one → `stamp('port','U6 U7')` → `celldiff('port')` lists every deviation. Never edit copies one by one |
| silk | `label(text,target)` finds a free place; `silkline` |
| pictures | `view(area,layers,nets,stack=True,marks=[...])` for questions to Anhad (W4) |

`zmerge` keeps the largest clearance of the merged zones (says so when they differ; `clr=` overrides) and squares only the cut corners where the zones meet.
In a script `set(x)` without properties is Python's own set; with properties it is the verb.

## Token habits
Batch verbs; query with a small radius; give nets by regex; do not print `B`; read the picture instead of long `region` lists; one `capture`+`stamp` instead of N edits.

## Into pcbnew
- KiCad closed: `save()`.
- Board open in KiCad: Preferences → Plugins → enable the API server, then `push()`. It refuses if objects you changed were also changed in the window, writes ONE undo step (the zone refill is a second one), reads back and compares. `push(save=True)` also saves the file there.

## Limits (measured 2026-12-30)
- `bundle` with spread ends (CC RE_N 7-10) works only with the whole route given as guides; with sparse guides it refuses. RE_N 21-24, the TN resistor packs and CC ETH2 were not solved: plan with riverkit or by hand, then `lanes`/`wire`.
- `route` rebuilt 67 of 84 randomly removed connections; the rest were refused, mostly on the packed mezzanine. Illegal results are rolled back.
- `stamp` refuses instances on the other board side (mirrored cells).
- `rules(all=True)` lists teardrop gaps (`[teardrop; ...]`) that KiCad's DRC does not report. Those present at open do not block.
- `zfix(square=)` can leave a few odd corners on very small or dense outlines (4 of 108 trials); the style line names them. Edits that touch whole planes take 5-10 s.
- Fill areas in reports are estimates (within 0.4 % on whole zones) until `fill()`, `drc()` or `save()`.
- Not tried on Windows; the pcbnew push was tested on Linux KiCad 10.0.9. First Windows use: on a copy.

## How it was tested
Copies of CentralController, Mezzanine and TriangleNode: rule check against KiCad DRC (99 of 99 clearance errors on CC), bundles of 7-10 lines rebuilt, 1,200 random moves with exact undo, mixed random edits then KiCad DRC, save read-back, push + Ctrl+Z in a live pcbnew window. `tools/tests/test_pcbdesk.py` runs on a synthetic board in 2 s without KiCad.
Code: `tools/pcbdesk/`: model, rules, check, fill, route, session (verbs), view, io, kworker (runs in KiCad's Python), push.
