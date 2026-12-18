# fanout.md — escape & via-field formulas (generic, measured)
Symbols: P = pin pitch; W = pad width (across pitch); Lp = pad length; w = track width; g = diff-net copper gap; D = via outer diameter; d = via drill; r = D/2; s = via centre-centre spacing; g_vv = via-via copper gap; c_toe = via-centre distance past pad toe.
Board constants (latest): D/d = 0.6/0.3 (or 0.4/0.15 ultra-dense); g_vv_min = 0.20, g_vv_typ = 0.30; g_min = 0.15 (2L) / 0.20 (ML); c_toe = r + 0.25…0.45.

## F1. Escape track (all packages)
w = W if P ≤ 0.65 else w_class.            (measured median w/W = 1.00 on QFN/LQFP/DFN/WSON/TSSOP/SSOP/LGA/SODIMM*/Samtec, 0.4–0.65 pitch)
stub direction = pad long axis, outward.   (straight 0° exit 65–90% of fine-pitch stubs; remainder 90°/180° = routed along row or inward under body)
stub length from pad centre L_s ≈ Lp/2 + 0.3…0.8  → typical 0.7–1.2 mm (QFN 0.68–0.99, DFN 0.83, LQFP 1.19–1.23, WSON 0.91, SODIMM 1.62, Samtec 1.64).
then single 45° bend toward destination; bundle members bend concentrically (layout_routing A4).
gap in the escaped bundle: g = P − W (0.5-pitch QFN 0.25 pad → g 0.25; LQFP 0.3 pad → g 0.20; DFN-0.65 0.35 pad → g 0.30; WQFN-0.4 0.2 pad → g 0.20). Keep this pitch until the bundle needs to change it; widen only with a 45° fan.
(*SODIMM-200 0.6 pitch, 0.35 pad → 0.30 track: the one place he necks 0.05 to get 0.3 gap.)

## F2. QFN / DFN / WSON (pads on 4 sides, P 0.4–0.65)
- Middle pins of a side: straight stub (F1) then 45° toward destination.
- Corner-adjacent pins (last 2–3 per side): stub then 45° AWAY from the corner → radial "spider" fan. Never cut across the corner diagonally from the pad.
- Pins needing another layer: via at c_toe past toe on the pin axis (DFN 0.575 ⇒ via edge 0.275 past toe; DHVQFN 0.6; WSON 0.92; Tetris QFN-32 vias ring the package ~1–1.5 past toe).
- Exposed pad: STAGGERED (checkerboard) via lattice filling the EP, nearest-neighbour 1.0 mm for 0.6/0.3 vias (orthogonal pitch ≈1.4). Counts measured: QFN-32 EP3.7 → 13 vias (3-2-3-2-3); ESOP-8 EP2.4×3.3 → 8; TSDSO EP2.65×4.0 → 11 @1.03; 2021 QFN-32 → 5 (2-1-2) @1.2; 0.4/0.15 vias in QFN-20 EP1.65 → 3 @0.9. Formula: n_x = floor((EP_x − D)/1.4)+1 alternating with n_x−1, rows every 0.7 (diag 1.0). EP also tied by solid zone shape on top layer.
- GND pins adjacent to EP: short stub into EP copper (solid zone) instead of separate via.

## F3. LQFP / TSSOP / SSOP (gull-wing, P 0.5–0.65)
- Same as F1; stubs longer (LQFP 1.19–1.23 mm) because vias/caps sit outside the pad ring.
- Decaps placed in the corner gaps or right off the VDD/VSS pin pair; fanout vias in a row parallel to the side at c_toe (LQFP-48: 0.6 past toe) or under the body (−1.4…−2.1 = inside the pad ring, between rows) for GND/VDD.

## F4. Single via row for small packages (P < s)
Need one via per pin for n pins on a side with P < s_min:
  s = max(s_min, P) where s_min = D + g_vv  (0.6 vias → 0.8 min, 0.9 typ)
  via_i lateral position = (i − (n−1)/2)·s ; pin_i lateral = (i − (n−1)/2)·P
  each escape: straight stub, then one 45° jog of lateral (i − (n−1)/2)·(s − P), then straight to via (vias in one row at c_toe…c_toe+0.5 past toe).
Example (CC RS485 DFN-8, P=0.65, n=4): s=0.8 → outer pins jog 0.225 out, inner 0.075; via row 0.575 past toe; 0.35 tracks. Seen identical ×24.

## F5. Staggered via lattice for fine-pitch connectors / dense rows (P < s, many pins)
Pins alternate between k via rows.
  in-row spacing  S_row = k·P ≥ s_min (choose smallest integer k)
  row offset Δ chosen so adjacent-pin vias are ≥ s apart: Δ = sqrt(s² − P²)   (if k=2, vias of adjacent pins are diagonal neighbours)
  for k=3 with two facing pad rows (dual-row SMT connector, vias between rows): rows spaced Δ, lateral offset between rows S_row/2; check sqrt((S_row/2)² + Δ²) ≥ s.
Worked (measured):
  SODIMM-200 (P=0.6, D=0.6, s=0.92): k=2, S_row=1.2, Δ_min=√(0.92²−0.6²)=0.70 → measured row spacing 0.8 (Δ ≥ Δ_min), via NN 0.92 ×23 / 1.2 ×21, lateral offset 0 (each via on its pin's axis).
  Samtec LSHM-140 (P=0.5, dual row, vias between rows): k=3, S_row=1.5, Δ=0.5 → NN √(0.75²+0.5²)=0.90 ✓ measured 0.9.
Tracks from the lattice to the far side keep pin pitch (pitch-preserving bus), jog together with concentric 45° bends.

## F6. Diagonal via rows off IC corners (2021 style, still valid on 2L)
When escaping a QFN corner region to the other layer, vias are placed on a 45° line at 0.8 c-c along the diagonal (= s_min), each net's stub ending at its via (BB-v2 TLE94004 NN 0.8 ×9; FT2232/STM32 on CC NN 0.8 ×14).

## F7. Passive / connector pads (P ≥ 0.8)
- 0402/0603/0201: track enters along long axis to pad centre; w = class width ≤ pad width; via for GND/VDD within 0.3–0.6 of pad edge (CC median via-centre→pad-edge 0.625; TriangleNode 0.08 = via kissing pad, teardropped).
- Pico-Lock / JST-SH (1.0 pitch, 0.6 pad): w = 0.35 (latest) or 0.25 (2025); stubs exit straight or at 45° (both common — 45° exits allowed for 1.0-pitch rows when the bundle turns immediately).
- SOT-23-x: power pins at 0.5–0.6 width; signal 0.25.

## F8. Ultra-dense thin-board variant (TriangleNode, 0.6 mm 2L, 77 pads/cm²)
- vias 0.4/0.15 placed touching/overlapping same-net pad edge (median via-centre→pad-edge 0.078) with teardrops; via c-c ≥0.78 diff-net.
- signals 0.15, gaps 0.15–0.2, LED matrix rows connected by octilinear 0.15 tracks threading between 1010 LED pads (pad 0.45).
- a 40-line bus crosses a no-component fold band at 0.3–0.35 pitch, perpendicular to the fold.
- MCU (QFN-20 0.4 pitch) rotated 45° so its pins face the LED field and the connector simultaneously.

## F9. Acceptance numbers for any fanout (tools/fanout_audit.py)
w/W median = 1.00 (P ≤ 0.65); straight-stub share ≥60%; via c-c (diff net) ≥0.8 (0.6 vias) / ≥0.78 (0.4 vias); via-centre past toe 0.5–0.8 (std) ; no via between two adjacent fine-pitch pads.
