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
6b. `skill/anhad-pcb-style/references/conventions_review.md` — flags vs common practice
7. `skill/anhad-pcb-style/references/tooling.md` — MCP/CLI stack
7b. `skill/anhad-pcb-style/references/routing_tools.md` — `tools/pcbtool.py` routing/editing toolkit (router, fanouts, buses, check, islands, irdrop, DRC, renders, question packs)
8. `skill/anhad-pcb-style/references/evolution.md` — evidence/trend; resolve ambiguity toward the latest boards

## Repo layout
- `skill/anhad-pcb-style/` — the skill (also distributed as `anhad-pcb-style.skill`); `tools/` = audit/render scripts + `pcbtool.py`/`pcbkit/` routing toolkit (Python, KiCad only for DRC/refill); `tools/tests/` pytest on fixtures
- `evidence/metrics/` — raw measurements per board (json/txt) used to derive every number
- `evidence/renders/` — per-layer renders + zooms of representative human-routed regions (visual reference for "what it should look like")
- `gerbers/`, `images/` — source material (older boards only available as gerbers/screenshots)

## Rules for agents working IN this repo
- Numbers in the spec must trace to `evidence/`. When adding a new board as evidence: run `tools/style_audit.py` + `tools/fanout_audit.py` on its HUMAN copper only, append results to `evidence/metrics/`, update `references/evolution.md` table, then update rules only if the new board (newest wins) changes a trend.
- Do not learn from AI-generated material (LEDJacket schematics; LEDJacket CentralController inner layers + non-baseline copper; LEDJacket Mezzanine).
- Keep files LLM-dense (tables, rule IDs, numbers); no prose padding.
- Toolkit changes: run `python3 -m pytest -q skill/anhad-pcb-style/tools/tests` (fixtures: copies of LEDJacket CC/MZ boards in /tmp/fx, /tmp/cc, /tmp/mz; tests skip if missing). Agents may commit/push to main freely (Anhad 2026-12-19).
