"""DSN for freerouting: target nets in class 'route' (width W), all other nets in class 'skip' (pass
--router.ignore_net_classes=skip / -inc skip). GND planes dropped so new copper can cross the GND pours
(they re-fill around it). usage: fr_filter2.py in.dsn out.dsn targets.txt [width_um]"""
import sys, re
s = open(sys.argv[1]).read(); T = set(l.strip() for l in open(sys.argv[3]) if l.strip()); W = sys.argv[4] if len(sys.argv) > 4 else '250'
lines = s.split('\n'); res = []; k = 0
while k < len(lines):
    if re.match(r'\s*\(plane GND ', lines[k]):
        d = lines[k].count('(') - lines[k].count(')'); k += 1
        while d > 0: d += lines[k].count('(') - lines[k].count(')'); k += 1
        continue
    res.append(lines[k]); k += 1
s = '\n'.join(res)
a = s.index('(class kicad_default'); b = s.index('(circuit', a); e = a; d = 0
while True:
    c = s[e]; d += (c == '(') - (c == ')'); e += 1
    if d == 0: break
names = re.findall(r'"[^"]*"|[^\s()]+', s[a + len('(class kicad_default'):b])
tail = s[b:e - 1]
mk = lambda cls, ns, w: '(class %s %s\n      %s' % (cls, ' '.join(ns), tail.replace('(width 200)', '(width %s)' % w)) + ')'
tn = [n for n in names if n.strip('"') in T]; sn = [n for n in names if n.strip('"') not in T]
s = s[:a] + mk('route', tn, W) + '\n    ' + mk('skip', sn, '200') + s[e:]
open(sys.argv[2], 'w').write(s); print('route', len(tn), 'skip', len(sn))
