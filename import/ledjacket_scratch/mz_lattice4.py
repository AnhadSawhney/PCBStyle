"""MZ north-row escape lattice v4 (Anhad 2026-12-18): via size fixed 0.6/0.3; per-row via pitch >= P so two
inner-layer traces fit between horizontally adjacent vias (south-pin escapes go north through the lattice);
rows at YA/YB leave one trace between rows. Minimise pins sent north; tie-break: larger min pitch.
Each pin: A = via in row A under the pin (offset <=0.15); B = stub down through row A, along the inter-row
channel (y=YC) and into a row-B via; N = sent north. usage: mz_lattice4.py out_plan.json [P]"""
import json, sys, functools
P = float(sys.argv[2]) if len(sys.argv) > 2 else 1.38
YA, YB, YC = 83.35, 84.65, 84.0
LAT = [175.5, 176.0, 176.5, 177.0, 177.5, 178.0, 178.5, 179.5, 180.0, 180.5, 181.0, 181.5, 182.0, 182.5, 183.0, 185.0, 185.5, 186.0]
FIXB = [183.0, 189.0]                   # existing row-B vias (DI_53 south escape, GLOBAL_LED_DE_FPGA)
AMIN, AMAX, BMIN, BMAX, CMAX = 173.0, 187.42, 173.0, 187.62, 188.1
VS = 0.527
NOK = {177.0, 178.5, 180.5, 182.0}   # north vias at y=81.0 known to fit (fan2)                              # via centre to 0.2 stub centre
G = lambda v: round(v, 2)
gridB = [G(BMIN + 0.05 * k) for k in range(int((BMAX - BMIN) / 0.05) + 1)]
N = len(LAT)
def okB(xb):
    return all(abs(xb - f) >= P - 1e-6 for f in FIXB)
def chan(x, xb):   # channel x-interval used by a B escape (0.2 wide); straight drop uses none
    if abs(x - xb) < 1e-6: return None
    return (min(x, xb) - 0.25, max(x, xb) + 0.25)
@functools.lru_cache(None)
def solve(i, lastA, lastB, chEnd, lastBs):
    """returns (nNorth, -minslack, plan) ; lastBs = x of last B stub (for A-via clearance)"""
    if i == N: return (0, 0.0, ())
    x = LAT[i]; best = None
    def take(cost, slack, step, *st):
        nonlocal best
        r = solve(i + 1, *st)
        if r is None: return
        c = (r[0] + cost, max(r[1], -slack), (step,) + r[2])
        if best is None or c[:2] < best[:2]: best = c
    # A
    for o in (0.0, -0.05, 0.05, -0.1, 0.1, -0.15, 0.15):
        xa = G(x + o)
        if not (AMIN <= xa <= AMAX): continue
        if lastA is not None and xa - lastA < P - 1e-6: continue
        if lastBs is not None and abs(xa - lastBs) < VS: continue
        if chEnd is not None and False: pass
        take(0, xa - lastA if lastA is not None else 9, ('A', x, xa), xa, lastB, chEnd, lastBs)
    # B
    if lastA is None or abs(x - lastA) >= VS:
        for xb in gridB:
            if lastB is not None and xb - lastB < P - 1e-6: continue
            if not okB(xb): continue
            c = chan(x, xb)
            if c is not None:
                if c[1] > CMAX: continue
                if chEnd is not None and c[0] < chEnd + 0.127 - 1e-6: continue
                nce = c[1]
            else:
                if chEnd is not None and x - 0.1 < chEnd + 0.127 - 1e-6: continue
                nce = chEnd
            if abs(xb - x) > 6: continue
            take(0, xb - lastB if lastB is not None else 9, ('B', x, xb), lastA, xb, nce, x)
    # N
    take(1 if x in NOK else 1.01, 9, ('N', x), lastA, lastB, chEnd, lastBs)
    return best
# lastA-vs-later-B-stub is checked in B branch; A-vs-earlier-B-stub via lastBs. B stub vs A vias further away: VS<P so only neighbours matter.
r = solve(0, None, None, None, None)
print('north', r[0], 'minpitch', -r[1] if r[1] < 0 else None)
for s in r[2]: print(s)
json.dump({'P': P, 'north': r[0], 'plan': r[2]}, open(sys.argv[1], 'w'))
