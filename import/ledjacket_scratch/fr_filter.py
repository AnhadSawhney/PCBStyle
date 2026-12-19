"""Restrict a KiCad DSN to target nets: other nets keep only their first pin (nothing to route), GND planes
are dropped (pours re-fill around new copper), default rule width set. usage: fr_filter.py in.dsn out.dsn targets.txt [width_um]"""
import sys, re
src = open(sys.argv[1]).read(); T = set(l.strip() for l in open(sys.argv[3]) if l.strip())
W = sys.argv[4] if len(sys.argv) > 4 else '250'
def netname(s): return s.strip('"')
out, i = [], 0
lines = src.split('\n'); res = []; k = 0
while k < len(lines):
    L = lines[k]
    m = re.match(r'(\s*)\(net ("[^"]*"|\S+)\s*$', L)
    if m and k + 1 < len(lines) and '(pins' in lines[k + 1]:
        name = netname(m.group(2)); res.append(L); k += 1
        pins = []; 
        while True:
            pl = lines[k]; pins.append(pl); k += 1
            if pl.rstrip().endswith(')') and pl.count('(') < pl.count(')') + (1 if '(pins' in pl else 0) or pl.rstrip().endswith('))'): break
            if lines[k].strip() == ')': break
        if name in T: res.extend(pins)
        else:
            ind = re.match(r'(\s*)', pins[0]).group(1); toks = ' '.join(pins).replace('(pins', '').replace(')', '').split()
            res.append(ind + '(pins ' + toks[0] + ')')
        continue
    m = re.match(r'\s*\(plane GND ', L)
    if m:   # skip plane block (balanced parens)
        depth = L.count('(') - L.count(')'); k += 1
        while depth > 0: depth += lines[k].count('(') - lines[k].count(')'); k += 1
        continue
    res.append(L); k += 1
s = '\n'.join(res)
s = re.sub(r'\(width 200\)', '(width %s)' % W, s)
open(sys.argv[2], 'w').write(s)
