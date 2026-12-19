"""Freerouting SES -> pcb_add spec, keeping only new (non-fixed) wires/vias of target nets.
usage: ses_to_spec.py in.ses targets.txt out_spec.json"""
import re, sys, json
s = open(sys.argv[1]).read(); T = set(l.strip() for l in open(sys.argv[2]) if l.strip())
m = re.search(r'\(resolution\s+(\w+)\s+([\d.]+)\)', s); unit, res = m.group(1), float(m.group(2))
scale = (1.0 if unit == 'mm' else 0.001 if unit == 'um' else 0.0254 if unit == 'mil' else 1.0) / res
def toks(t):
    return re.findall(r'"[^"]*"|\(|\)|[^\s()]+', t)
tk = toks(s[s.index('(network_out'):]); i = 0
def parse():
    global i
    assert tk[i] == '('; i += 1; out = []
    while tk[i] != ')':
        if tk[i] == '(': out.append(parse())
        else: out.append(tk[i]); i += 1
    i += 1; return out
tree = parse()
spec = {'paths': [], 'vias': [], 'refill': True}
for net in tree[1:]:
    if not isinstance(net, list) or net[0] != 'net': continue
    name = net[1].strip('"')
    if name not in T: continue
    for it in net[2:]:
        if not isinstance(it, list): continue
        typ = [x for x in it if isinstance(x, list) and x[0] == 'type']
        if typ and typ[0][1] in ('fix', 'protect'): continue
        if it[0] == 'wire':
            p = [x for x in it if isinstance(x, list) and x[0] == 'path'][0]
            lay, w = p[1], float(p[2]) * scale; c = list(map(float, p[3:]))
            pts = [[round(c[k] * scale, 4), round(-c[k + 1] * scale, 4)] for k in range(0, len(c), 2)]
            spec['paths'].append({'layer': lay, 'net': name, 'w': round(w, 3), 'pts': pts})
        elif it[0] == 'via':
            spec['vias'].append({'at': [round(float(it[2]) * scale, 4), round(-float(it[3]) * scale, 4)], 'net': name, 'd': 0.6, 'drill': 0.3})
json.dump(spec, open(sys.argv[3], 'w'))
print('paths', len(spec['paths']), 'vias', len(spec['vias']))
