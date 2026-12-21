"""Connectivity check by physical copper cluster, ignoring net names.  Use it while pins are still unassigned: the question is
not "is net X complete" but "does every load reach exactly one driver of its pool".
usage: conncheck.py dump.json rules.json [--map out.json] [--skip NET,NET,..]
rules.json: [{"name": "DI", "loads": "^U(2[5-9]|[3-7][0-9]|80)\\.4$", "drivers": "^J_MEZZ1\\.",
              "drivers_per_load": 1, "loads_per_driver": 1, "others": 0}, ...]
  loads / drivers : regex on "REF.PAD".  For every load pad the cluster it sits in must hold exactly drivers_per_load driver
  pads, at most loads_per_driver load pads (null = any number, e.g. a bus), and at most `others` further pads (null = any).
Prints every violation and the load -> driver map; --map writes {rule: {load: [drivers]}} for the pin-assignment step.
--skip: nets left out of the clustering (default: nets that own a zone).  Exit 1 when anything is bad."""
import json, re, sys, collections
from phys import phys, zone_nets
def check(d, rules, skip=None):
    cl = phys(d, skip=skip)
    nm = lambda p: '%s.%s' % (p['ref'], p['num'])
    by = {}
    for k, c in enumerate(cl):
        for x in c:
            if x[0] == 'pad': by.setdefault(nm(x[3]), k)
    pads = [sorted({nm(x[3]) for x in c if x[0] == 'pad'}) for c in cl]
    out = {}; bad = []
    for r in rules:
        lo, dr = re.compile(r['loads']), re.compile(r['drivers']); m = out.setdefault(r['name'], {})
        loads = sorted((p for p in by if lo.search(p)), key=lambda s: [int(t) if t.isdigit() else t for t in re.split(r'(\d+)', s)])
        if not loads: bad.append((r['name'], 'no pad matches loads', r['loads']))
        for p in loads:
            ps = pads[by[p]]
            L = [q for q in ps if lo.search(q)]; D = [q for q in ps if dr.search(q) and not lo.search(q)]; O = [q for q in ps if q not in L and q not in D]
            m[p] = D
            if len(D) != r.get('drivers_per_load', 1): bad.append((r['name'], p, 'drivers', D))
            if r.get('loads_per_driver', 1) is not None and len(L) > r.get('loads_per_driver', 1): bad.append((r['name'], p, 'loads sharing', L))
            if r.get('others', 0) is not None and len(O) > r.get('others', 0): bad.append((r['name'], p, 'other pads', O))
    return out, bad
if __name__ == '__main__':
    a = sys.argv[1:]
    if len(a) < 2: raise SystemExit(__doc__)
    d = json.load(open(a[0])); rules = json.load(open(a[1])); skip = None
    if '--skip' in a:
        sk = set(a[a.index('--skip') + 1].split(',')) | {''}; skip = lambda n: n in sk
    out, bad = check(d, rules, skip)
    for b in bad: print('BAD', *b)
    for name, m in out.items():
        use = collections.Counter(x for v in m.values() for x in v)
        print('%-8s loads %d, drivers used %d, max loads on one driver %d' % (name, len(m), len(use), max(use.values()) if use else 0))
    print('bad', len(bad))
    if '--map' in a: json.dump(out, open(a[a.index('--map') + 1], 'w'), indent=1)
    sys.exit(1 if bad else 0)
