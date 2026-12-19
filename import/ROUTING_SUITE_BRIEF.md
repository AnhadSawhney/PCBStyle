# Brief: build the style-compliant KiCad routing tool suite

Goal: reusable, general KiCad routing/editing tools in this repo that produce work compliant with Anhad's style spec, for future Claude sessions editing his boards.

Read first: `AGENTS.md`, `skill/anhad-pcb-style/SKILL.md`, all `references/*.md` (esp. layout_routing, fanout, zones_vias_placement, drc_overlay, workflow, tooling), `templates/`, existing `tools/`.

Port + generalize `import/ledjacket_scratch/` (read its HANDOFF.md first): negotiated one-layer-per-connection router (pathfinder.py, pf_route.py, astar_nb.py, render_pf.py), lane/bus planners (cc_bus_di_*, mz_lattice*, cut_capacity, pad_rows), fanouts (mz_fanout*, mz_samtec_fanout), board editing (pcb_add, pcb_refill, pcb_dump_geom), DRC summary (drcsum, check_spec). Remove hardcoded coords/nets. No freerouting.

Fixtures: clone github.com/AnhadSawhney/LEDJacket read-only (never push to it); use `scratch/checkpoints/20261218_0143_start/*.kicad_pcb`.

Cover: (1) board model/IO with safe idempotent write-back + backups; (2) escapes/fanouts per fanout.md; (3) pitch-preserving bus/lane planning; (4) via-minimizing negotiated octilinear router; (5) current-sized power traces/zones (IPC-2152 calc, netclass mapping); (6) pour-island detection (traces/vias fencing off unfillable pour = violation) + fix hints; (7) DRC with custom rules (kicad-cli + templates/anhad_style.kicad_dru), summarized; (8) annotated per-layer renders. One CLI (`tools/pcbtool.py <subcommand>`), pure Python where possible.

Done = tools in `skill/anhad-pcb-style/tools/` with tests/demo run on the fixtures; new `references/routing_tools.md`; updated tooling.md, workflow.md, SKILL.md, AGENTS.md; rebuilt `anhad-pcb-style.skill`; `import/` removed once ported. Commit/push to PCBStyle main freely. Never commit to LEDJacket. Delegate tedious porting to Sonnet/Haiku subagents.
