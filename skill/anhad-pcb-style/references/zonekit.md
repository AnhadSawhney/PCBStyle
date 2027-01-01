# zonekit.md — `tools/zonekit.py`: full-coverage zones for matrix boards (tangents, pool vias, Voronoi)
USE FOR: a layer that is to be all zones, no tracks: LED/key/sensor matrices, pad grids, via fan-in layers. Single zones and pours stay with desk.py.
HOW ANHAD WANTS IT: gap = minimum width, borders are tangents between rounded pad corners, KiCad's fillet and fill do the rest. Few outline points: no curve is made of points; round copper comes from arc tracks, pads, clearances and the fillet. Centre of a pad = micro via; through vias go where zones pool or along the edge. Inner layer = Voronoi of the vias.
Setup as pcbdesk.md, plus `pip install scikit-image`. Keep `.kicad_pro`/`.kicad_dru` beside the board and `zones_allow_external_fillets` on. Nothing is edited in place: every command writes `-o` (+ `.kicad_pro`/`.kicad_dru`), refills with KiCad, runs DRC, measures the copper, draws a picture.

## Order
```
Z="python3 tools/zonekit.py"; S="--spec zones.json"
$Z tangent b.kicad_pcb -o 1.kicad_pcb $S                    # outer layer, vias ignored
$Z pools   1.kicad_pcb -o 2.kicad_pcb $S                    # one through via per net into the pools (replaces that net's old through vias)
$Z tangent 2.kicad_pcb -o 3.kicad_pcb $S --set vias=true    # again, borders now go round the vias
$Z voronoi 3.kicad_pcb -o 4.kicad_pcb $S                    # inner layer
```
All four at once: `tools/zonekit/chain.sh IN.kicad_pcb OUTDIR [SPEC.json]` → `OUTDIR/4_finished.kicad_pcb` (about 2.5 min on the LED triangle).
Options: `--set key=value` (JSON value, overrides the spec), `--png P`, `--zoom x0,y0,x1,y1`, `--outlines` (draws the zone outlines too), `--no-kicad` (quick, no fill). LOOK at the picture with `--zoom` at 3-4 places before calling it done.
Spec = shared keys + one block per command:
```
{"gap":0.1, "remove":["^F (TOP|BOT)_"],
 "tangent":{"layer":"F.Cu","lines":{"json":"lines.json"},"width":0.1,"edge":0.3},
 "pools":{"nets":"_CS\\d+$","size":0.4,"drill":0.15,"hole_to_hole":0.5},
 "voronoi":{"layer":"In1.Cu","nets":"_SW\\d+$","neck":0.25}}
```
`remove` = names (regex) of hand-made zones to delete on that layer. Own zones carry a prefix (`ZT `, `ZV `) and are replaced on every rerun. Paths in the spec are relative to the spec.

## Report
`!` lines are problems, with coordinates. "outline vertices, per zone" = points you would have to drag by hand; a snake of nine pads needs about 45-55 (one per visible bend), low zones 4-15, `voronoi` zones 12-22. "narrowest copper per net" is measured on KiCad's fill plus tracks. Open items of nets whose vias end nowhere yet are normal until the other layers exist.

## tangent
Needs centre lines = which pads hang together in which order, roughly drawn; only the topology counts. `lines`: `{"json":file}` {net:[[[x,y],..],..]}, `{"layer":"User.5"}` graphics (each line must touch pads of one net), or `{"tracks":true}` existing tracks.
1. nearest-line partition → who is beside whom; 2. colouring → priorities, the higher zone draws the border exactly, the lower one lies 0.045 under it and is cut back by KiCad; 3. each border = taut string: 0 from its own pads, `gap` from the neighbour's, gap+k·(width+gap) where k more lines squeeze through the same slot (the pink arc in the sketch); 4. ends run on horizontally/vertically ("hv"), else square to the edge ("perp").
5. where a strip is squeezed to `width`: an ARC TRACK round the corner of the far pad (radius corner+gap+width/2) between the two tangent points, and a straight track through the slot, net of the zone, all in the KiCad group `ZT tracks <layer>`. A rerun deletes the members of that group first; delete the group by hand = plain zones again.
6. outline points dropped or merged while the filled copper stays within `tol` (0.007): points end up under pads, clearances, arc tracks, higher zones, beyond the edge (at most `outside` 0.6). The outlines look like loose lassos and cross each other: that is meant, priorities decide. Do not "repair" them.
- Pads without a line: at the rim they get the free space, inside they stay bare. A via beside its own rim pad joins that pad's zone.
- A part that is a turned/shifted copy gets the same zones (`twins`:false to switch off); vias that differ break the copy.
- "too tight: A between P and Q needs .., has .." = the slot cannot hold the lines at gap/width: change the line order or the pads. "did not settle", "no area left" = look there.
Keys: gap, width, edge, min_thickness, radius (default pad radius+gap/2), tol, outside, tracks:false (no arc tracks), tidy:false (all points), remove_tracks (old tracks of these nets on the layer, default yes unless they are the centre lines), priority {net:level}, hv, rim, reach, nets, vias, prefix, base_priority.

## pools
Needs filled zones on `layer`. Candidates: grid points whose ring lies in the own copper, clear of all pads (`keep_off` layers), holes, keepouts, copper graphics; all nets solved together. Value = room around the via + near the edge − distance to the target (pad of the net on another layer, or `targets` {net:[x,y]}).
- `foreign`: nets whose zone is on another layer may use a pool of another net when their own pool has no legal place (order: own pool, edge, foreign pool). Only where the nearest remaining via of those nets is their own; the host's pads stay joined as before at every width up to `foreign_neck` (0.25). If the spec has a `voronoi` block, the links of that layer are tried and another place is taken when they cross; last resort is a place that leaves the host only a slot of minimum width, if it has such slots elsewhere (`!` "takes the wide way of").
- `in_pad` (regex of nets, default off): a net that still has no place takes the centre of one of its own pads on `layer` (via in pad), if that is clear of the pads behind, holes and other vias; nearest to the target first, and two nets whose pads are turned by 180° about the board centre get the same pad when both can. Reported as `in pad D58.4`. Needs filled and capped vias.
- "the ring takes x mm from a neighbour" → rerun tangent with vias=true. "no legal place ...; free if ..." names what would free a place: a part on the other side, or overlap with its own pad. Decide, then set `avoid`/`keep_off`/`pad_gap` or move the part.
Keys: nets, size, drill, clearance, hole_clearance, hole_to_hole, hole_to_micro, edge_min (centre to edge: at least edge rule + ring), edge, pad_gap, step, avoid [[x0,y0,x1,y1]], targets, replace, tracks, write:false (only list), show.

## voronoi
Every net with 2+ vias on `layer` (or `nets`) shares out the layer.
1. links: shortest way through the own vias, straight where free, no crossing of other nets; several orders tried, widest channels win. Crossing left over → `auto` takes the old tracks as links if there are any, otherwise it is reported: move a via or join that net on another layer.
2. weighted Voronoi: attached vias from radius 0, other vias from their clearance hole. Nets that fall apart get the link as a site (listed). An unattached via goes to the host that keeps the widest neck.
3. every border between two junctions = the fewest straight segments within `straighten` (0.15) of the Voronoi line that stay clear of all vias; where a neck would fall below 90 % the border is fitted tighter, and a `neck of X falls` line says if that did not help. More than 0.15 gives hardly fewer points and can cut a net.
4. every zone has its own priority: of two neighbours the higher one draws the border (pulled back by half the gap), the lower one is a loose lasso underneath that KiCad cuts back. Short inner zones are highest, the zone that touches the most others is lowest; `lowest` [regex, lowest first] names the big outer zones yourself, which saves them points. KiCad fillet `radius`.
Removes that net's tracks on the layer (`remove_tracks`:false keeps them). Keys: gap, edge, neck (wanted width; too large = no solution), links auto|own|tracks, straighten, lowest, radius, orders, seconds, spread, twins, hole_radius.

## Limits
One layer per run. Order of nets in a slot is taken from the lines, never changed. `pools` does not know tracks of other layers unless `tracks`:true. Pads that had a through via in them lose it in `pools`: give them a micro via before. `voronoi` keeps nothing free for later vias: place them first.
