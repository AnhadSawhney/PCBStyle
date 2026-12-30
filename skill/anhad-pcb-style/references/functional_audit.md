# functional_audit.md — unified non-aesthetic pre-fab checklist (schematic, electrical, DFM, DFA, mechanical, BOM, release)

USE: final audit before ordering. Aesthetics and routing style are NOT here (see `.claude/agents/pcb-style-critic.md`). One agent per domain letter; every check gets PASS / FAIL / N-A / CANNOT-CHECK with evidence. Never mark PASS without having looked.
SOURCES merged: Gemini "cc_mz_supreme_audit" (LEDJacket, 2026-12-25), azonenberg/pcb-checklist (schematic + layout), aklofas/kicad-happy (kicad, emc, jlcpcb skills), Altium/Cadence/JLCPCB review guides, IPC-2221/7351 habits, lessons from LEDJacket threads (marked LJ).
RULES FOR AUDITORS: schematic is trusted over docs. Datasheet beats memory: quote page/table or say "from memory". Measure on the board file, give refs, nets, layer, (x, y) mm. Geometric claims need a rendered crop. Work on copies, read-only. Known intentional exceptions must be listed up front by the lead (LJ: mezzanine J_MEZZ1 GND pins 19,20,35,36,53,54,69,70 unconnected; solid pour connections by choice).

## A. Tool gates (ERC / DRC / parity / file hygiene)
- A1 ERC run with all severities; every error and warning classified (real / library-path noise / accepted).
- A2 DRC with schematic parity; every violation type counted, each instance classified; compare with previous audit counts.
- A3 Zones refilled before DRC; no stale fills; zone priorities give the intended winner.
- A4 Schematic parity: missing/extra footprints, net mismatches, field mismatches (Value, MPN, LCSC), DNP and exclude-from-BOM/position flags equal on both sides.
- A5 "Update PCB from schematic" would be a no-op (LJ: value edits once sat in the schematic only).
- A6 Unconnected items: each explained. Dangling tracks/vias, zero-length tracks, tracks ending inside pads off-centre, duplicate overlapping tracks.
- A7 After any refill: diff track/via nets against the previous commit (LJ: KiCad silently renetted a track touching a bigger pad).
- A8 Custom rules file (.kicad_dru) loads, rules match intent, no rule silently overrides zone/netclass clearance (LJ: generated 0.127 rule overrides 0.15 zones).
- A9 Board setup: stackup, thickness, copper weights, min values, net classes sane and equal to fab drawing.
- A10 Library links resolve; board footprints equal library footprints or the differences are intended.

## B. Power architecture and protection (schematic)
- B1 Power tree drawn from every inlet to every load: voltage, max current, source rating, margin >= 20 %.
- B2 Every inlet: reverse polarity, over-voltage/TVS (standoff > max operating, clamp < abs max of what it protects), fuse or limit, inrush with total downstream capacitance, hot-plug ringing.
- B3 Multiple inlets (USB-PD, battery, direct 5 V): back-feed between inlets in every combination, ideal-diode/load-switch direction, body diodes, what happens when a disabled path sees voltage on its output.
- B4 Each regulator: Vout from FB network (compute), tolerance, Vin range incl. transients, EN/UVLO thresholds, soft-start, switching frequency, inductor ripple and saturation, current limit, compensation/stability with real output capacitance (DC-bias derated), bootstrap, min on-time, PG pull-ups, thermal dissipation and junction temperature.
- B5 Control inputs on regulators (DAC injection, mode/config resistors, sync): range of outputs over the control range, state when the controller is in reset or unpowered, decoded-resistor pins use a table value.
- B6 Sequencing and dependencies: which rails come up first, IO driven into unpowered ICs (back-powering through protection diodes), always-on vs switched domains, brown-out behaviour.
- B7 Current sensing: sensor range vs max current, bandwidth, filter, ADC scaling, reference.
- B8 Load switches / eFuses / PTCs per port: hold and trip at max ambient, voltage rating, voltage drop at load, behaviour in a short.
- B9 Gate drives: Vgs max, pull-downs, gate resistors, dV/dt caps, body-diode orientation, SOA during inrush and short.
- B10 Bulk capacitance: ripple current rating, voltage derating (ceramics >= 2x at DC bias, electrolytic/polymer per vendor), lifetime at temperature, surge rating of tantalum/polymer on low-impedance rails.
- B11 Discharge paths and safe state when unplugged; bleeders on HV caps.
- B12 Thermal budget of the whole product in its enclosure (wearable: touch temperature).
- B13 USB-PD: CC pull resistors/controller config, sink and source roles, VBUS discharge, VCONN, advertised current never above what the path can carry, dead-battery behaviour.

## C. Digital, interfaces and firmware contract (schematic)
- C1 Every IC: pin numbers and functions vs datasheet for the exact package; thermal pad net; NC pins; reserved pins.
- C2 MCU: alternate-function mapping valid for each peripheral, boot/strap pins, reset network, debug port reachable and not power gated, oscillator pins, VDDA/VREF, VCAP, unused pins.
- C3 FPGA/module: pin file equals schematic, bank voltages, clock-capable pins for clocks, config pins, module connector pinout and orientation.
- C4 Every bus: TX/RX crossing, direction pins, pull-ups (I2C value vs speed and capacitance), chip selects idle state, SPI mode, shared lines contention at reset.
- C5 Level compatibility of every connection (VOH/VOL vs VIH/VIL, 5 V tolerance, open-drain needs).
- C6 Default states: every enable, DE/RE, OE, CS, gate, mode pin has a defined level at power-up before firmware runs, and that level is safe.
- C7 RS-485/differential drivers: A/B polarity end to end through connectors and cables, termination, fail-safe bias, common-mode range, driver enable timing, unit loads and stub lengths, bus loading (capacitance per node x nodes).
- C8 USB: D+/D- not swapped, series/ESD parts, CC resistors, shield connection, VBUS sensing, speed vs ESD capacitance.
- C9 Ethernet: PHY/magnetics pairing and polarity, centre taps, Bob Smith, LEDs, isolation gap.
- C10 Shift registers / expanders: chain order equals firmware table, cascade direction, OE default, clock integrity at fan-out.
- C11 Clocks: crystal load caps vs CL and stray, drive level, startup margin; shared clocks fan-out.
- C12 Analog: ADC source impedance vs sampling time, divider ratios at max input, reference, filter corner, DAC load.
- C13 EEPROM/config memories: address, ORG/WP pins, wiring for the host's expected type.
- C14 Connectors: pin 1, numbering, mating part pin map, cable straight vs crossed, power pins rating, keyed so it cannot be mis-plugged into a different-voltage port.
- C15 Test and bring-up: test point on every rail and key signal, ground points, programming without disassembly, ability to isolate each rail (0 ohm or jumper).
- C16 Firmware constraints list: everything the hardware requires firmware to do or never do (LJ: ramp DAC slowly, keep bucks off until rail ramps, phone port current cap, reference enable). Each has an owner.
- C17 ESD on every external pin: part present, working voltage, capacitance, placed before the protected IC.
- C18 Hidden shorts in the netlist: nets with unexpected pin counts, power nets merged by labels, single-pin nets, same local/global label names.

## D. BOM, sourcing, data consistency
- D1 Every line: Value, footprint, MPN and supplier number describe the SAME part (resistance, tolerance, package, voltage, dielectric).
- D2 Same value + package appears as ONE line (no duplicate MPNs for identical parts across boards); one-off values justified.
- D3 Stock and lifecycle at the chosen supplier; no NRND/EOL; alternates for single-source parts; extended vs basic parts cost.
- D4 Ratings: resistor power and voltage, capacitor voltage/dielectric/DC bias, inductor Isat and Irms, connector current per pin at temperature, fuse/PTC curves, diode/TVS/FET voltage.
- D5 DNP parts intentional and marked on both sides; excluded-from-BOM parts are really not bought; bought mechanical parts ARE in the BOM (standoffs, bus bars, sockets, screws).
- D6 Reference designators unique, prefixes consistent, no annotation gaps that hide deleted parts needed elsewhere.
- D7 Polarised and oriented parts: schematic pin 1/cathode vs footprint vs supplier tape orientation (CPL rotation offsets).
- D8 Hand-solder, press-fit and after-reflow parts listed with assembly notes; height and temperature limits for reflow on both sides.
- D9 Quantity per board and totals, MOQ, attrition.

## E. Footprints, mechanical, assembly (DFA)
- E1 Every non-standard footprint vs datasheet land pattern: pad size, pitch, row spacing, hole and slot sizes with plating tolerance, pin 1 mark, courtyard, paste, 3D model alignment.
- E2 Symbol pin to footprint pad mapping for multi-row and unusual packages (top vs bottom view errors).
- E3 Connectors: orientation, overhang past the edge, mating clearance for plug and cable, latch access, height.
- E4 Board-to-board stack: connector positions on both boards coincide, stack height vs standoffs, pin maps mirrored correctly, tall parts vs the other board (collision check in 3D), cutouts.
- E5 Enclosure: outline, mounting holes, keep-outs, component heights vs lid/floor, buttons/LEDs/ports align with openings, things that press on copper.
- E6 Mounting holes: plated or not, net, annular ring, keep-out for screw head/washer, clearance to tracks on all layers.
- E7 Courtyard overlaps: each reviewed for real body collision and nozzle access; components under/near tall parts.
- E8 Fiducials (3 per assembled side, asymmetric), tooling holes, panel rails if needed.
- E9 Tombstoning risk: small passives with unequal copper on the two pads; solid plane connections on 0402 (LJ: accepted by choice, list them anyway).
- E10 Via-in-pad or via touching pad: plugged/tented as specified, paste theft.
- E11 Paste: aperture reduction on large pads, windowed thermal pads, no paste on test points/edge fingers.
- E12 Both-side assembly: heavy parts on the second-reflow side, glue need.
- E13 Hand-probe and rework access: test points not under parts, probe clearance.
- E14 Heat-sensitive or pressure-sensitive parts (MEMS, crystals) away from board flex, screws, hot parts.

## F. Fabrication (DFM)
- F1 Fab capability table for the chosen fab and layer count vs board minimums: track/space per layer (inner vs outer), via drill/pad/annular ring, hole to hole, hole to copper, copper to edge, slot width, board thickness vs aspect ratio.
- F2 Solder mask: expansion, minimum web between pads, bridges between different nets, mask openings on vias (tented/plugged policy stated), mask on fine-pitch connector pins.
- F3 Silkscreen: min height/line, not on pads/holes/edges, mirrored correctly on bottom, readable after assembly, polarity and pin 1 marks, board name, revision, date.
- F4 Copper balance per layer pair, large copper-free areas, isolated copper islands, acid traps (acute angles), slivers, starved thermals.
- F5 Edge: closed outline, internal cutouts and slots, minimum radius, copper pull-back, components and copper clearance to routed edges and V-score/mouse bites.
- F6 Plane clearance around NPTH and slots on every layer.
- F7 Stackup: symmetric, dielectric thicknesses, copper weights for current, impedance needs stated or none.
- F8 Drill table: sizes consolidated, plated vs non-plated correct, slot definitions export correctly.
- F9 Teardrops policy applied or consciously skipped.
- F10 Fab drawing and notes current: dimensions, thickness, layer count, material/Tg, finish, mask/silk colours, plugged-via spec, tolerances, special instructions; matches the board file as of today.
- F11 Output package: gerbers, drill, position, BOM regenerate cleanly and were visually checked in a gerber viewer; layer order and names clear.

## G. Power integrity, current capacity, high voltage, thermal (layout)
- G1 Every power path from source to load traced on copper: narrowest neck, layer changes, via count per transition (1 A per 0.3 mm via as a first limit), plane splits; DC drop and current density computed for rails above 1 A.
- G2 Track and zone widths vs current for the copper weight and temperature rise; connector and standoff contact areas actually connected on the layers that carry the current.
- G3 Antipad swiss-cheese: via fields that cut a plane's cross-section.
- G4 HV nets (above about 30 V): clearance on every layer incl. zones, vias, pads, board edge and mounting hardware; creepage across slots; rule covers all HV nets.
- G5 Decoupling: every supply pin has its cap within reach, cap return via present, loop small; bulk near the load step.
- G6 Switcher layout: hot loop area, SW node size, feedback sense point and routing away from SW/inductor, AGND/PGND tie, bootstrap loop, input cap placement, thermal vias under power pads.
- G7 Kelvin connections on sense resistors/DCR networks; sense lines routed as a pair.
- G8 Thermal: copper area and vias under hot parts, heat-sensitive parts near hot ones, hot spots under the enclosure contact points.
- G9 Ground: one continuous reference under every signal layer region; stitching between ground layers near every layer change of fast signals and around the edge; no ground islands fed by a single via.
- G10 Protection parts in the surge path: TVS/ESD return to ground with short wide copper and vias; surge current does not pass the protected IC first.

## H. Signal integrity and EMC (layout)
- H1 Differential pairs (USB, Ethernet, RS-485 trunks): pair kept together, spacing to others, skew, reference plane continuous, layer changes with return vias, stubs.
- H2 Fast single-ended (FIFO, SPI, clocks, shift-register clock/latch): length, series termination, crosstalk (parallel run length vs gap, broadside overlap on adjacent signal layers), return path.
- H3 Tracks crossing plane splits or voids, or running along a plane edge.
- H4 Crystal: short symmetric tracks, ground guard/pour, nothing switching under it, load caps return.
- H5 Clock and noisy nets kept from connectors and board edge; filtering at connectors.
- H6 Sensitive analog (current sense, ADC, FB, COMP, references) kept from inductors, SW nodes and digital buses on all layers.
- H7 ESD parts close to the connector, in line with the signal, with their own ground vias.
- H8 Magnetics/isolation moat respected on every layer; chassis/shield connection scheme.
- H9 Long unterminated lines and unused driven lines; antenna-like stubs and dangling copper.
- H10 Bus capacitance and rise time budget for shared multi-drop lines.
- H11 Via stubs and test-point stubs on fast nets.
- H12 Unshielded inductors near sensors, crystals, ADC inputs.

## I. System, cross-board and documentation
- I1 Inter-board and cable pin maps checked pin by pin on both sides, including mirrored views and odd/even swaps.
- I2 Port numbering and labels equal across schematic, silkscreen, illustration, firmware and docs.
- I3 Channel replication: every repeated cell electrically identical (same values, same nets pattern); deviations listed.
- I4 Labels on silkscreen/illustration state true limits from the schematic.
- I5 Test point list complete and labelled; nets named in docs exist.
- I6 Previous audit's open items re-verified against today's files, each closed or carried.
- I7 Docs flagged where they contradict the schematic.
- I8 Revision, date, licence/attribution marks on boards; files in repo equal what will be ordered.

## Report format (per finding)
`ID (domain letter + check + running number) | board | severity (critical/high/medium/low/info) | where (refs, nets, layer, x,y) | evidence (measured value, datasheet quote, file) | why it matters | proposed fix (exact) | confidence (high/medium/low) | picture file`
End each domain report with the PASS list (one line per check with the evidence) and the CANNOT-CHECK list.
