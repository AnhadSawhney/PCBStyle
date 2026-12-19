"""Search a 2-row staggered via lattice for the Mezzanine J_MEZZ1 north-row escapes.
Each lattice pad is either A (via at y=YA, offset o in {-.25,0,.25} from pad x) or B (straight stub through
the A row, then 45 deg to a via at y=YB, lateral shift |s|<=SMAX). Rows need pitch >= P (two traces between
horizontal neighbours). Finds max P by bisection; prints the assignment. usage: mz_lattice_search.py"""
import functools
PADS = [175.5, 176.0, 176.5, 177.0, 177.5, 178.0, 178.5, 179.5, 180.0, 180.5, 181.0, 181.5, 182.0, 182.5, 183.0, 185.0, 185.5, 186.0]
OTHER_PADS = [172.5, 173.0, 173.5, 174.0, 174.5, 175.0, 179.0, 183.5, 184.0, 184.5, 186.5, 187.0, 187.5]
YA, YB, SMAX, PRE = 83.3, 84.7, 0.9, 0.45   # PRE: lateral shift of a B stub before it crosses the A row
AMIN, AMAX, BMIN, BMAX = 172.6, 187.3, 173.1, 187.7
CLR_B_A = 0.55        # B stub centre to A via centre at the A row (0.3 via + 0.1 gap + 0.15 half of a 0.3 pad-width stub)
def solve(P):
    shifts = [round(-SMAX + 0.05 * k, 2) for k in range(int(2 * SMAX / 0.05) + 1)]
    n = len(PADS)
    @functools.lru_cache(None)
    def f(i, lastA, lastB, lastS=None):
        # lastA / lastB: x of previous A / B via (None = none). Returns plan or None.
        if i == n: return ()
        x = PADS[i]; best = None
        for o in (0.0, -0.25, 0.25, -0.45, 0.45):        # A option
            xa = round(x + o, 2)
            if not (AMIN <= xa <= AMAX): continue
            if lastA is not None and xa - lastA < P - 1e-9: continue
            # every earlier/later B stub must clear this A via: check previous B stub (pad i-1 if B) handled lazily below
            r = f(i + 1, xa, lastB, lastS)
            if r is not None: return (('A', x, xa),) + r
        for pre in (0.0, -0.15, 0.15, -0.3, 0.3, -0.45, 0.45):   # B option: crossing x at the A row
            xs = round(x + pre, 2)
            if lastA is not None and xs - lastA < CLR_B_A - 1e-9: continue
            if lastS is not None and xs - lastS < 0.4 - 1e-9: continue   # 0.3 stubs + 0.1 gap
            for s in shifts:
                xb = round(xs + s, 2)
                if not (BMIN <= xb <= BMAX): continue
                if lastB is not None and xb - lastB < P - 1e-9: continue
                r = f(i + 1, lastA, xb, xs)
                if r is None: continue
                nxt = next((q for q in r if q[0] == 'A'), None)
                if nxt and nxt[2] - xs < CLR_B_A - 1e-9: continue
                return (('B', x, xb, xs),) + r
        return None
    return f(0, None, None, None)
lo, hi, best = 1.0, 2.5, None
for _ in range(20):
    mid = (lo + hi) / 2; r = solve(mid)
    if r: lo, best = mid, r
    else: hi = mid
print('max pitch', round(lo, 3))
for q in best: print(q)
