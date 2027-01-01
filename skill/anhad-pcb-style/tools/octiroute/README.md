# octiroute: coarse route in, exact 45 degree geometry out
For small dense two-layer jobs with many swappable pins (first used on LEDJacket TriangleNodeMatrix v2.3, 2027-01-01).

| file | what |
|---|---|
| `core.py` | numba A* core for two layers (0, 1) with occupancy, history cost, via cost. Called by a board script that knows the pads, the swap groups and the obstacles |
| `octi.py` | `Problem`: points, segments (fixed direction 0..7), vias, obstacles, edge. `solve()` is a linear program: topology and directions stay, vertices and free vias slide until all clearances hold and the spare room is shared evenly |
| `polish.py` | `check`, `netgaps`, `fatten` (wider runs where they fit), `dejog` (mid-run steps to the run end), `chamfer` |

Worked example with pin swaps, annealed rip-up, placement mutations, export and DRC: `LEDJacket/tasks/triangle_node_matrix/v2.3/router/`.

## Lessons
- OR1 Let the router choose swappable pins (each net ends at a SET of pads). Hand-made pin lists were worse in every trial.
- OR2 Cold runs under a minute do not rank layouts. Start every variant from the best known route and give the rip-up loop 2 to 3 minutes.
- OR3 Put every mechanical keep-out (cable plug path!) and every power source area into the placement check and the terminals BEFORE a swarm. Both were missed once and the best layouts had to be thrown away.
- OR4 A power terminal must be the connector pad itself, not a copper area that a signal can cut off. Mounting pads need a ground terminal too.
- OR5 Obstacle gap includes the via HOLE rule, not only the pad clearance.
- OR6 Cost term for an LP wish (`wx`) must stay below the slack price of a negative length (20), or segments flip.
- OR7 After the LP, a critic pass with exact coordinates removed 3 vias and 9 steps that no search found. Do it before spending more search time.
