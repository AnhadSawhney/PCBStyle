# AGENTS.md — PCBStyle (entry point for AI agents)

PURPOSE: authoritative, measured spec of Anhad Sawhney's hand PCB layout/routing + schematic style. Point any agent that creates, edits or reviews KiCad boards for Anhad here.

## Read order
1. `skill/anhad-pcb-style/SKILL.md` — hard rules R1–R10, defaults table, style signature
2. `skill/anhad-pcb-style/references/layout_routing.md` — full numeric rules
3. `skill/anhad-pcb-style/references/fanout.md` — escape/via formulas
3b. `skill/anhad-pcb-style/references/zones_vias_placement.md` — zones, islands, pad attachment, stitching, via arrays, placement rows + rounded-zone rules (KiCad fillet + min width; verified fill behaviour)
4. `skill/anhad-pcb-style/references/drc_overlay.md` + `templates/` — rules/netclasses to apply
5. `skill/anhad-pcb-style/references/schematic.md` — when schematics are involved
6. `skill/anhad-pcb-style/references/workflow.md` — procedure + acceptance checklist (mandatory)
6a. `skill/anhad-pcb-style/references/routing_method.md` — how to route so the result is ordered (topology first, ordered bundles, pins after, power before applying); tools `tools/riverkit/`
6b. `skill/anhad-pcb-style/references/conventions_review.md` — flags vs common practice
7. `skill/anhad-pcb-style/references/tooling.md` — MCP/CLI stack
7a. skill/anhad-pcb-style/references/pcbdesk.md — tools/desk.py, the default tool for editing a board (tracks, zones, bundles, cells; checks and pictures built in; push into pcbnew)
7a2. skill/anhad-pcb-style/references/zonekit.md — tools/zonekit.py, layers made only of zones (LED/key matrices): tangent borders, vias in the pools, Voronoi inner layer
7b. `skill/anhad-pcb-style/references/routing_tools.md` — `tools/pcbtool.py` routing/editing toolkit (router, fanouts, buses, check, islands, irdrop, DRC, renders, question packs)
7c. `skill/anhad-pcb-style/references/functional_audit.md` — unified non-aesthetic pre-fab checklist (ERC/DRC, power, digital, BOM, DFA, DFM, PI, SI/EMC, system); one agent per domain letter
8. `skill/anhad-pcb-style/references/evolution.md` — evidence/trend; resolve ambiguity toward the latest boards

## Repo layout
- `skill/anhad-pcb-style/` — the skill (also distributed as `anhad-pcb-style.skill`); `tools/` = audit/render scripts + `pcbtool.py`/`pcbkit/` routing toolkit (Python, KiCad only for DRC/refill) + `riverkit/` topology-first routing tools (ordered bundles, waypoints, virtual board, layer plan, power; `dump.py`/`apply_board.py` need KiCad python) + `octiroute/` two-layer trial route to exact 45° geometry (LP); `tools/tests/` pytest on fixtures
- `evidence/metrics/` — raw measurements per board (json/txt) used to derive every number
- `evidence/renders/` — per-layer renders + zooms of representative human-routed regions (visual reference for "what it should look like")
- `gerbers/`, `images/` — source material (older boards only available as gerbers/screenshots)

## Rules for agents working IN this repo
- Numbers in the spec must trace to `evidence/`. When adding a new board as evidence: run `tools/style_audit.py` + `tools/fanout_audit.py` on its HUMAN copper only, append results to `evidence/metrics/`, update `references/evolution.md` table, then update rules only if the new board (newest wins) changes a trend.
- Do not learn STYLE from AI-generated material (LEDJacket schematics; LEDJacket CentralController inner layers + non-baseline copper; LEDJacket Mezzanine). Process evidence is separate: `references/routing_method.md` compares two agent runs on the Mezzanine and is about method, not about what his hand looks like.
- Keep files LLM-dense (tables, rule IDs, numbers); no prose padding.
- Toolkit changes: run `python3 -m pytest -q skill/anhad-pcb-style/tools/tests` (fixtures: copies of LEDJacket CC/MZ boards in /tmp/fx, /tmp/cc, /tmp/mz; tests skip if missing). Agents may commit/push to main freely (Anhad 2026-12-19).

## Audit agents
- Style critic (aesthetics + his spacing conventions, read-only, Opus): `.claude/agents/pcb-style-critic.md`. In Claude Code started in this repo: "use the pcb-style-critic agent on <board.kicad_pcb>, output to <folder>". Elsewhere: give the file's body as the agent prompt.
- Functional audit: `references/functional_audit.md`, domains A to I, one agent each, same report format.
