# PCBStyle

This repo holds a measured description of how Anhad lays out and routes PCBs and draws schematics, written for AI agents. It was distilled from all hand-made boards from 2019 to 2026: KiCad projects, gerbers and screenshots.

- Agents: start at `AGENTS.md`.
- Skill: `skill/anhad-pcb-style/` (the packaged copy is `anhad-pcb-style.skill`).
- Style check for any board: `python skill/anhad-pcb-style/tools/style_audit.py path/to/board.kicad_pcb`
- Evidence: `evidence/metrics/` (numbers) and `evidence/renders/` (images).
