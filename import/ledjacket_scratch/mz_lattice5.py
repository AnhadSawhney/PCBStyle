"""MZ north-row escape lattice v5 (Anhad 2026-12-18): rows A/B share vertical via COLUMNS (column pitch >= P) so
inner-layer escapes run straight north between columns with no corners; all jogs happen on B.Cu.
Pin options: A (via in row A of a column within 0.15 of the pin), B (stub down through row A, along the B.Cu
inter-row channel to a row-B via), N (north). Minimise N. usage: mz_lattice5.py out.json [P]"""
import json, sys, functools
P = float(sys.argv[2]) if len(sys.argv) > 2 else 1.38
LAT = [175.5, 176.0, 176.5, 177.0, 177.5, 178.0, 178.5, 179.5, 180.0, 180.5, 181.0, 181.5, 182.0, 182.5, 183.0, 185.0, 185.5, 186.0]
FIX = 183.0                  # DI_53 row-B via (fixed column, B used)
XMIN, XMAX, CMAX, VS = 173.0, 187.42, 188.1, 0.527
NOK = {177.0, 178.5, 180.5, 182.0}
G = lambda v: round(v, 2)
grid = [G(XMIN + 0.05 * k) for k in range(int((XMAX - XMIN) / 0.05) + 1)]
def newcol_ok(c, last):
    if last is not None and c - last < P - 1e-6: return False
    return abs(c - FIX) < 1e-6 or abs(c - FIX) >= P - 1e-6
def mk(c): return (c, False, abs(c - FIX) < 1e-6)
@functools.lru_cache(None)
def solve(i, cols, chEnd, lastBs, lastN=None):
    # cols: tuple of up to 2 most recent columns (x, Aused, Bused)
    if i == N_:
        # fixed column must exist or be clear of all
        return (0, ())
    x = LAT[i]; best = None; last = cols[-1][0] if cols else None
    def push(cols, col): return (cols + (col,))[-2:]
    def take(cost, step, *st):
        nonlocal best
        r = solve(i + 1, *st) if len(st) == 4 else solve(i + 1, *st)
        if r is None: return
        c = (r[0] + cost, (step,) + r[1])
        if best is None or c[0] < best[0]: best = c
    # A on existing column
    for k, (c, a, b) in enumerate(cols):
        if not a and abs(c - x) <= 0.15 + 1e-6 and (lastBs is None or abs(c - lastBs) >= VS):
            nc = list(cols); nc[k] = (c, True, b); take(0, ('A', x, c), tuple(nc), chEnd, lastBs, lastN)
    # A on new column
    for o in (0.0, -0.05, 0.05, -0.1, 0.1, -0.15, 0.15):
        c = G(x + o)
        if XMIN <= c <= XMAX and newcol_ok(c, last) and (lastBs is None or abs(c - lastBs) >= VS):
            col = mk(c); take(0, ('A', x, c), push(cols, (c, True, col[2])), chEnd, lastBs, lastN)
    # B: stub at x must clear A-used columns
    if all(not a or abs(c - x) >= VS for c, a, b in cols):
        def chan_ok(xb):
            if abs(xb - x) < 1e-6: return (chEnd is None or x - 0.1 >= chEnd + 0.127 - 1e-6), chEnd
            lo, hi = min(x, xb) - 0.25, max(x, xb) + 0.25
            return (hi <= CMAX and (chEnd is None or lo >= chEnd + 0.127 - 1e-6)), hi
        for k, (c, a, b) in enumerate(cols):
            if not b:
                ok, ne = chan_ok(c)
                if ok:
                    nc = list(cols); nc[k] = (c, a, True); take(0, ('B', x, c), tuple(nc), ne, x, lastN)
        for c in grid:
            if abs(c - x) > 5 or not newcol_ok(c, last) or abs(c - FIX) < 1e-6: continue
            ok, ne = chan_ok(c)
            if ok: take(0, ('B', x, c), push(cols, (c, False, True)), ne, x, lastN)
    if x not in (183.0, 185.0, 186.0) and (lastN is None or x - lastN >= 1.0 - 1e-6): take(1 if x in NOK else 1.01, ('N', x), cols, chEnd, lastBs, x)
    return best
N_ = len(LAT)
r = solve(0, (), None, None)
print('north', r[0]); [print(s) for s in r[1]]
cols = sorted(set([s[2] for s in r[1] if s[0] != 'N'] + [FIX]))
print('columns', cols, 'pitches', [round(b - a, 2) for a, b in zip(cols, cols[1:])])
json.dump({'P': P, 'north': r[0], 'plan': r[1], 'columns': cols}, open(sys.argv[1], 'w'))
