"""Try choices of the 6 direct-north pins (2 per transceiver site) and report the max lattice pitch for each.
usage: mz_lattice_direct.py"""
import itertools, importlib.util, sys
spec = importlib.util.spec_from_file_location('ls', __file__.replace('mz_lattice_direct.py', 'mz_lattice_search.py'))
src = open(spec.origin).read().split('lo, hi, best = 1.0')[0]
DI_N = [174.0, 174.5, 175.5, 176.0, 176.5, 177.0, 177.5, 178.0, 178.5, 179.5, 180.0, 180.5, 181.0, 181.5, 182.0, 182.5, 183.0,
        184.0, 184.5, 185.0, 185.5, 186.0, 186.5, 187.0]
L = [p for p in DI_N if p <= 178.5]; M = [p for p in DI_N if 179.5 <= p <= 184.5]; R = [p for p in DI_N if p >= 185.0]
res = []
for l in itertools.combinations(L, 2):
    if l[1] - l[0] > 0.5: continue
    for m in itertools.combinations(M, 2):
        if m[1] - m[0] > 0.5: continue
        for r in itertools.combinations(R, 2):
            if r[1] - r[0] > 0.5: continue
            pads = [p for p in DI_N if p not in l + m + r]
            ns = {'PADS_OVERRIDE': pads, '__name__': 'x'}; exec(src.replace('PADS = [', 'PADS = PADS_OVERRIDE or ['), ns)
            lo, hi = 1.15, 1.8
            for _ in range(8):
                mid = (lo + hi) / 2
                if ns['solve'](mid): lo = mid
                else: hi = mid
            res.append((round(lo, 3), l, m, r))
res.sort(reverse=True)
for q in res[:12]: print(q)
