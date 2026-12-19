# drc_overlay.md — rules he imposes on top of KiCad defaults
KiCad defaults: clearance 0.2, track 0.2, via 0.8/0.4 (KiCad 6–10 "Default" netclass). He never keeps them as-is. Measured project settings (Board Setup → Constraints / Net Classes):

| board (yr) | class Default clr / trk / via | extra classes | min_track | min_clr | edge clr | via min | teardrops |
|---|---|---|---|---|---|---|---|
| BB v1/v2 (2021, 4L 1.6) | 0.20 / 0.25 / 0.6/0.3 | — | 0.20 | 0 | 0.025/0.2 | 0.4 | off |
| Basilisk (2023, 2L 1.6) | 0.20 / 0.40 / 0.8/0.4 | — | 0.20 | 0 | 0 | 0.2 | off |
| Tetris MCU (2025, 2L 1.0) | 0.11 / 0.20 / 0.6/0.3 | IPD, NC_RF-50R (pattern-assigned) | 0.15 | 0.15 | 0.5 | 0.5 | smd+pth+via |
| Tetris LED (2025, 2L 1.0) | 0.12 / 0.25 / 0.6/0.3 | LED: clr 0.15 trk 0.6 (`+45V`, `Net-(D*)`) | 0.12 | 0.12 | 0.3 | 0.5 | — |
| TriangleNode (2026, 2L 0.6) | 0.10 / 0.10 / 0.3/0.15 (vias used: 0.4/0.15) | — + fab rule file (JLC∩PCBWay 4L-1oz generic) | 0.15 | 0.15 | 0.3 | 0.4 | all on |
| CentralController (2026, 6L 1.0) | 0.20 / 0.20 / 0.6/0.3 | (rules file later overwritten by tooling) | 0.20 | 0 | 0.5 | 0.5 | off |
Pattern: netclass Default is set to the board's MINIMUM (so the interactive router never blocks him), and the real style values are applied by hand per net via the width ladder. The DRC is a floor, not the style. An agent cannot rely on "DRC clean" == "in style"; run tools/style_audit.py too.

## Overlay to apply on a new board (pick variant by board class)
Variant STD_2L (2L 1.0 mm, ≤20 pads/cm²) | DENSE_THIN (2L ≤0.8 mm or ≥40 pads/cm²) | MULTI (4–6L)
- clearance min: 0.15 | 0.15 (0.12 only where unavoidable) | 0.15 (0.127 only under fine-pitch)
- track_width min: 0.15 | 0.15 | 0.15 ; opt (router default): 0.25 | 0.15 | 0.25
- via: 0.6/0.3 | 0.4/0.15 | 0.6/0.3 (annular ≥0.15)
- hole_to_hole (diff net) ≥0.5 for 0.3 drills (gives 0.8 c-c min) | ≥0.38 (0.78 c-c for 0.4 vias) | ≥0.5
- edge_clearance: 0.5 | 0.3 | 0.5
- zone: clearance 0.15, min width 0.25 (was 0.15; ZR4), Fillet R 0.35, pad connection SOLID, remove islands on pours; project `zones_allow_external_fillets: true` (ZR5)
- HV class (nets ≥30 V): clearance 0.4 (0.5 to LV pours), track ≥0.5
- Power class: track opt 0.6 (STD), 0.45 (DENSE), 0.6 (MULTI); via 0.6/0.3; prefer zones
- LED-chain class: track 0.6, clearance 0.15
- RF50 class: width from stackup calculator; coplanar gap from calculator; via fence 0.7–1.0 pitch
- silk text ≥0.8 h, ≥0.15 t
- teardrops: on (pads, vias, track ends), default KiCad teardrop shape
- via_count per signal net ≤2 (WARN level) — encodes his minimal-via habit

Files: `templates/anhad_style.kicad_dru` (style overlay; append AFTER a fab-capability rule file — KiCad applies the last matching rule), `templates/netclasses.json` (merge into `.kicad_pro` → `net_settings`).

## Fab capability floor
He orders from JLCPCB/PCBWay. Use the intersection rule file (as in TriangleNode.kicad_dru, generated "Generic 4L-1oz" JLC∩PCBWay) as the floor, then append the style overlay. Key fab floors used: trace/space outer 0.09, inner 0.1; via hole ≥0.2, annular ≥0.15; avoid 4-wire Kelvin test (hole <0.3 & dia ≤0.4 → keep annular ≥0.125); PTH-to-trace 0.33; NPTH-to-trace 0.254; hole-hole diff net 0.5.
