# tooling.md — what an agent needs to make comprehensive KiCad edits (researched Dec 2026)
Target: Windows + KiCad 10 (his projects are KiCad 10; older ones 5–9, opened read-only for reference).

## This skill's own toolkit (use first)
tools/desk.py — board editor for agents, see pcbdesk.md (also needs numba and kicad-python).
`tools/pcbtool.py` — generate/check/apply/verify routing in Anhad's style without KiCad running (KiCad only for drc/refill). Full reference: routing_tools.md. Freerouting is NOT used (Anhad 2026-12-19).
Cloud container: KiCad 10 via docker (`sudo dockerd &`; `docker pull kicad/kicad:10.0`; wrappers `/home/user/bin/kicad-cli`, `/home/user/bin/kpy` = `sudo docker run --rm -i -u $(id -u):$(id -g) -v /home/user:/home/user -v /tmp:/tmp -w "$PWD" kicad/kicad:10.0 kicad-cli|python3 "$@"`). `-i` is required: desk.py talks to KiCad over stdin. pip: `shapely cairocffi numpy scipy numba pyamg kicad-python`.

## Required
| # | tool | role | install / link | status for Anhad |
|---|---|---|---|---|
| 1 | KiCad 10 + `kicad-cli` | ERC/DRC (`kicad-cli sch erc`, `kicad-cli pcb drc --refill-zones --schematic-parity`), exports (gerber/drill/pos/BOM/SVG/PDF/STEP), `pcb render` | https://www.kicad.org/download/windows/ ; put `C:\Program Files\KiCad\10.0\bin` on PATH so agents can call `kicad-cli` | installed (projects are v10); verify PATH |
| 2 | KiCad IPC API server enabled | live editing of the open board (tracks, vias, zones, footprints, undo-able commits) | KiCad → Preferences → Plugins → "Enable IPC API Server" (KiCad 10: PCB editor only; schematic IPC is KiCad 11+) | enable |
| 3 | Konnect-EDA (MCP; successor of mixelpixx "Konnect") | primary agent interface: 228 tools / 21 toolsets; schematic = direct file edits, PCB = IPC API, ERC/DRC/exports via kicad-cli, Specctra/Freerouting bridge; ships Claude skills/hooks | releases: https://github.com/Orchis-ai-LLC/Konnect-EDA/releases → `konnect-pcm-v<ver>-windows.zip` → KiCad PCM "Install from File" → restart; then register the bundled `konnect.exe` in Claude/Claude Code MCP config (PCM installs it under `Documents\KiCad\10.0\3rdparty\plugins\<konnect package id>\bin\`; the old package id was `com_github_mixelpixx_konnect` — check the folder after install) | he has an older "konnect"; the repo moved (old mixelpixx/Konnect archived). UPDATE. Note: closed-source, free in beta; license key + paid for business use from 1.0 |
| 4 | Python ≥3.11 env with `shapely cairocffi numpy scipy kicad-python kicad-skip kiutils gerbonara askiff` | runs this skill's `tools/*.py` (no KiCad needed) + file-level KiCad/gerber libs | see "Agent Python environments" below | installed (Cowork VM venv + cloud container) |
| 5 | `kicad-python` (official IPC bindings, `kipy`) | scripted geometry the MCP lacks: compute fanout via lattices / bundle staircases from fanout.md formulas and push them as one undo-able commit | `pip install kicad-python` ; docs https://docs.kicad.org/kicad-python-main/ | installed in agent envs; only works where it can reach the running KiCad (same Windows machine) — from the Cowork VM use file edits instead |
| 6 | Freerouting 2.x | DO NOT USE (Anhad 2026-12-19: too slow/unhelpful on constrained boards); use pcbtool route | https://github.com/freerouting/freerouting/releases | optional (Konnect bundles a Specctra bridge; still needs Freerouting jar/exe) |

## Recommended
| tool | why | link |
|---|---|---|
| askiff (Antmicro) | typed KiCad 8–10 file parser that leaves unsupported sections byte-identical (zero git diff) → safest headless file edits of .kicad_pcb/.kicad_sch when KiCad is not running | not on PyPI; needs Python ≥3.11: `pip install git+https://github.com/antmicro/askiff` |
| kicad-skip | quick regex-style schematic/PCB file manipulation (KiCad 7+) for bulk symbol/label/field edits | https://pypi.org/project/kicad-skip |
| original KiCAD-MCP-Server (MIT) | open-source fallback MCP if Konnect licensing/beta is a problem; IPC + SWIG, JLCPCB parts search | https://github.com/mixelpixx/KiCAD-MCP-Server |
| kicad-mcp-pro (MIT, PyPI) | second-opinion MCP with profiles (pcb_only, analysis, manufacturing), DRC-rule editing, KiCad 10-first | https://pypi.org/project/kicad-mcp-pro/ (`uvx kicad-mcp-pro`) |
| InteractiveHtmlBom | iBOM for dense boards (he uses it on every project) | https://github.com/openscopeproject/InteractiveHtmlBom |
| KiBot | CI-style fab output generation (gerbers, iBOM, renders, diffs) | https://github.com/INTI-CMNB/KiBot |
| Fabrication Toolkit (JLCPCB) | his production zips (`production/` folders w/ bom/positions/designators/netlist.ipc) | KiCad PCM: "Fabrication Toolkit" |
| KiKit | panelization (Tetris LED boards, triangle panels) | https://github.com/yaqwsx/KiKit |

## Not recommended / caveats
- Do not let any autorouter's raw output stand (fails style_audit: any-angle, random vias). Freerouting = scaffolding only.
- SWIG `pcbnew` Python is maintenance-only; prefer IPC (`kicad-python`) for live edits, askiff for file edits.
- Editing a .kicad_pcb file while it is open in KiCad → KiCad will overwrite on save. Either edit via IPC, or close/revert in KiCad after file edits.
- KiCad 10 IPC has no schematic commands → schematic edits are file edits (Konnect/askiff/kicad-skip) followed by reopening in KiCad.

## Headless zone refill (needed after zone_outline.py apply / fix-corners)
- KiCad 10: `kicad-cli pcb drc --refill-zones --save-board -o drc.rpt COPY.kicad_pcb` (saves the refilled board in place → run on a copy).
- pcbnew Python (KiCad's bundled python, ≥7): `b = pcbnew.LoadBoard(p); pcbnew.ZONE_FILLER(b).Fill(b.Zones()); pcbnew.SaveBoard(out, b)`; `b.GetDesignSettings().m_ZoneKeepExternalFillets` = the "Allow fillets outside zone outline" option.
- Analysis container (no KiCad 10): `apt-get install --no-install-recommends kicad` gives KiCad 7 pcbnew — enough to test fill behaviour on KiCad-7-format scratch boards (it cannot load v10 files).

## Safe-edit protocol (all tools)
1. baseline JSON of UUIDs (workflow.md W0) → 2. edit via IPC (preferred) or file (KiCad closed) → 3. kicad-cli DRC/ERC → 4. tools/style_audit.py + render + LOOK → 5. baseline diff → 6. commit with message describing nets/regions changed.

## Minimal MCP config (Claude Code `.mcp.json` in project root; adjust path)
```json
{ "mcpServers": { "konnect": { "command": "C:\\Users\\Anhad\\Documents\\KiCad\\10.0\\3rdparty\\plugins\\<konnect package id>\\bin\\konnect.exe" } } }
```
(Konnect: call `load_user_config` at session start; load toolsets on demand via `list_toolboxes` / `load_toolset`.)

## Agent Python environments (installed Dec 2026)
| where | interpreter | packages | notes |
|---|---|---|---|
| Cowork device VM (device_bash, Ubuntu 22.04) | `$HOME/.venvs/kicad/bin/python` (3.12, via uv) | shapely cairocffi numpy scipy kicad-python kicad-skip kiutils gerbonara askiff | system python3 is 3.10 (too old for askiff); always call the venv python, e.g. `$HOME/.venvs/kicad/bin/python -B tools/style_audit.py board.kicad_pcb` (`-B` keeps __pycache__ out of the repo). VM session state may be reset → recreate with the block below |
| Claude cloud container (Bash) | `python3` 3.13 | same set | `pip install --break-system-packages ...` |
| Windows (Claude Code / KiCad host) | not provisioned by agent | — | if an agent runs there: `py -3.12 -m pip install ...` same list; `kicad-cli` from KiCad install |

Recreate VM env:
```bash
python3 -m pip install --user -q uv && export PATH=$HOME/.local/bin:$PATH
uv python install 3.12 && uv venv --python 3.12 $HOME/.venvs/kicad
uv pip install --python $HOME/.venvs/kicad/bin/python shapely cairocffi numpy scipy kicad-python kicad-skip kiutils gerbonara "git+https://github.com/antmicro/askiff"
```
