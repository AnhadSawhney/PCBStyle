# schematic.md — schematic layout style (human-made sources ONLY)
Evidence: Battlebots v1 (2021, SVG) + v2 (2021 .kicad_sch), Basilisk (2023), Tetris LED_Board + MCU_Board + BCR421 SIM (2025). EXCLUDED: all LEDJacket schematics (AI-generated) and LEDJacket SCHEMATIC_STYLE_GUIDE.md.
Latest = Tetris 2025 → follow it; older boards show the same core habits without block frames.

## Sheet
- SC1 | single flat sheet per board; no hierarchy, no global/hierarchical labels (0 global, 0 hier on every board). Up-size paper instead of splitting: A4 (≤70 parts), A3 (≈90 parts, Tetris-MCU), B/A2-ish (≈170 parts incl. 91 LEDs, Tetris-LED). If >~200 parts or a repeated channel ×N, hierarchy with repeated sheets is acceptable (extrapolation; not yet observed).
- SC2 | fill the sheet: used extent ≈ 85–95% of paper (A4: 267×175 / 249×165 mm used).
- SC3 | title block often left default; set at least Title/Rev/Date when creating new (Battlebots v1 had name + title filled — do this).

## Grid & geometry
- SC4 | everything on 1.27 mm grid: 100% of symbols and wire ends (only 12–24% on 2.54 → he uses 1.27 freely).
- SC5 | wires orthogonal only (0–1% diagonal = the deliberate RTS/DTR crossover drawn as an X). Short: median wire 3.8–5.1 mm, p90 8.9–16.5 mm, max ≤36 mm. Long wires across the sheet never.
- SC6 | junction dots at every T (KiCad auto); no 4-way junctions.

## Connectivity style
- SC7 | inter-block nets = LOCAL net labels on short stubs at the pin (2–3 grid units), label text = signal function (MOSI, SCK, SERVO0, I2C_SDA, USB_RX_MCU_TX, PWM1, BOOST_SHDN, TEMP1). Each label name appears ~2–2.5× (source + sinks). Labels mostly point left (rot 180°) on right-side pins and right on left-side pins: text extends away from the symbol.
- SC8 | naming: UPPER_SNAKE; directional UART names from the MCU's view (`USB_RX_MCU_TX`); bus-like names with suffixes (`R1.5`, `LAT.3`, `RED_IREG1`). Avoid generic `Net-(..)` for anything crossing blocks.
- SC9 | power = local power symbols at every point of use (0.3–0.8 power symbols per part), rails pointing UP, GND pointing DOWN. Named rails by voltage+role: `+3.3V`, `+5VL` (logic), `+5VP` (power/LED), `+6V`, `+BATT`, `VBUS`, `+19.5V`, `+45V`. New rails get explicit power symbols, never labels.
- SC10 | unused pins get no-connect X (8–23 per board where ICs have unused pins). Never leave dangling pins.

## Block composition (how a functional cluster is drawn)
- SC11 | one functional block per region; signal flow left→right, power top→bottom. Blocks (2025): frame each with a solid rectangle + bold 5.08 mm title text inside top-left ("MCU + Antenna", "NFC Chip + Antenna", "USB C Port", "PD Chip", "STM32 Programming", "3.3V Buck", "Status LEDs", "Board Connector", "Fiducial(s)", "Mounting Holes", "Jumpers", "Temperature", "Current Regulators", "LEDs", "Boost Converter"). 2021: a dashed box + bold title for one group ("VOLTAGE REGULATORS").
- SC12 | decoupling caps drawn as a horizontal row directly above the IC's supply pins, power symbol above the row, shared GND below/right; values under refs (C1/C2 … "1uF 0.1uF").
- SC13 | repeated structures drawn as regular arrays: LED strings as straight horizontal rows with identical spacing (18/14/13 LEDs per row), regulator cells in a 2×3 grid with identical internal wiring, LED+R indicator pairs as horizontal rows, pull-ups as vertical R columns tied to a common rail.
- SC14 | mechanical/assembly items are real symbols in their own block: mounting holes (tied to GND), fiducials, test points, solder jumpers, programming header (Tag-Connect TC2050), board-to-board connector.
- SC15 | crossover/strap wiring (auto-reset transistor pair) drawn literally with the X.

## Annotation text (strong habit)
- SC16 | engineering notes placed right next to the circuit they justify, 1.27 mm text, plain: current budgets ("4A – motors total", "1A = 20 leds MAX", "5mA MAX"), regulator math ("RT: 100k = 480kHz", "L = 2.7 to 8.1 uH, Ipeak …"), battery spec ("lipo 3s 1000mah 12.6v – 9v"), LED string math ("VF = 2.38V Total: 42.84V", "14 leds"), crystal load formula ("CL = 12pf = (C1*C2)/(C1+C2) + Cstray"), RF tuning ("Tune for 28.5pf …"), boot behaviour ("PA10 forced high during reset = …"), part caveats ("DIODES calls it sot26 but it is in fact sot23-6", "Use thermally stable capacitors here", "Check that 1u is acceptable here instead of 220n"), app-note URL under the block.
- SC17 | trace-resistance notes on high-current paths ("0.15 Ohm Loss from trace").

## Fields / values
- SC18 | ref + value visible (89–100%); footprint field filled on 100% of parts (assign footprints in schematic).
- SC19 | value formats: SI shorthand, lowercase prefixes, no spaces: `100n`, `1u`, `22u`, `18p`, `5.1k`, `16.9K`, `0.1uf` (older), `4.99`, `2.49` (Ω implied). 2025 trend → `100n/1u/22u` style; E96 values when computed.
- SC20 | DNP / not-yet-chosen parts: value `x` (Tetris-MCU 16 parts) or text `DNP`/`NC`.
- SC21 | sourcing fields on production boards (2025): `Manufacturer_Name`, `Manufacturer_Part_Number`, `Mouser Part Number`, `Mouser Price/Stock`, `Height`; sometimes `Digikey PN`, `MPN`, `Unit Cost`.
- SC22 | symbols: KiCad stock `Device:*` for passives (60–75%), project library (`Tetris`, `BattlebotsController`) for custom ICs; mirrored symbols used freely (x-mirror 15–25 parts) to keep wires short.
- SC23 | simulation schematics (ngspice) are separate files with `.param` text directives and Sim.* fields.

## Procedure for an agent drawing/editing a schematic in this style
1. Group parts by function → allocate a rectangle per block on a 1.27 grid; order blocks by signal/power flow (power entry left/bottom, MCU top-left largest block, peripherals right, mechanical items in small blocks along bottom/right).
2. Place IC, then its decaps row above supply pins, then support passives on the pins they serve (≤10 mm wires).
3. Connect intra-block with wires; inter-block with local labels on 2.54 mm stubs; power via power symbols.
4. Add no-connects on every unused pin; add design-note text for every computed value.
5. Fill Footprint (+MPN fields for production). Annotate refs left→right, top→bottom per block.
6. Run ERC (kicad-cli sch erc) → zero errors; check with tools/sch_audit.py (all on 1.27 grid, 0 diagonal wires, wire p90 ≤17 mm, 0 global labels).
