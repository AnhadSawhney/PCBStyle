"""Constrain a KiCad-exported Specctra DSN for a targeted Freerouting pass.
usage: dsn_constrain.py in.dsn out.dsn --nets REGEX --layers In3.Cu,In4.Cu,B.Cu
        [--width 250] [--clear 250] [--drop-planes In3.Cu,In4.Cu,B.Cu] [--region x0,y0,x1,y1]
 - every existing wire/via becomes (type fix) so Freerouting cannot move it
 - nets not matching REGEX keep only their first pin (router sees them as complete)
 - matching nets go into class 'target' restricted to --layers
 - plane polygons on --drop-planes layers are removed (pours get refilled by KiCad)
"""
import re, sys, argparse

ap = argparse.ArgumentParser()
ap.add_argument('inp'); ap.add_argument('out')
ap.add_argument('--nets', required=True)
ap.add_argument('--layers', default='In3.Cu,In4.Cu,B.Cu')
ap.add_argument('--width', type=int, default=250)
ap.add_argument('--clear', type=int, default=250)
ap.add_argument('--drop-planes', default='')
a = ap.parse_args()
pat = re.compile(a.nets)

txt = open(a.inp, encoding='utf-8').read()
txt = txt.replace('(string_quote ")', '(string_quote QUOTE)')

def tokenize(s):
    i, n = 0, len(s)
    while i < n:
        c = s[i]
        if c in ' \t\r\n': i += 1
        elif c in '()': yield c; i += 1
        elif c == '"':
            j = s.index('"', i + 1); yield s[i:j + 1]; i = j + 1
        else:
            j = i
            while j < n and s[j] not in ' \t\r\n()': j += 1
            yield s[i:j]; i = j

def parse(tokens):
    stack = [[]]
    for t in tokens:
        if t == '(': stack.append([])
        elif t == ')':
            x = stack.pop(); stack[-1].append(x)
        else: stack[-1].append(t)
    return stack[0][0]

def unq(s): return s[1:-1] if s.startswith('"') else s
def q(s): return '"%s"' % s if (re.search(r'[\s()"]', s) or s == '') else s

def dump(x, ind=0):
    if not isinstance(x, list): return x
    flat = all(not isinstance(e, list) for e in x)
    if flat or len(str(x)) < 120:
        return '(' + ' '.join(dump(e) for e in x) + ')'
    return '(' + ' '.join(e for e in x if not isinstance(e, list)) + ''.join(
        '\n' + '  ' * (ind + 1) + dump(e, ind + 1) for e in x if isinstance(e, list)) + ')'

root = parse(tokenize(txt))
def child(node, key): return [e for e in node if isinstance(e, list) and e and e[0] == key]

drop = set(a.drop_planes.split(',')) if a.drop_planes else set()
structure = child(root, 'structure')[0]
nplane = 0
for e in list(structure):
    if isinstance(e, list) and e and e[0] == 'plane':
        poly = child(e, 'polygon')[0]
        if poly[1] in drop:
            structure.remove(e); nplane += 1

network = child(root, 'network')[0]
targets = []
for net in child(network, 'net'):
    name = unq(net[1])
    pins = child(net, 'pins')
    if pat.search(name):
        targets.append(net[1])
    elif pins and len(pins[0]) > 2:
        del pins[0][2:]
for cl in child(network, 'class'):
    for t in targets:
        if t in cl: cl.remove(t)
layers = a.layers.split(',')
via = child(structure, 'via')[0][1]
network.append(['class', 'target'] + targets + [
    ['circuit', ['use_via', via], ['use_layer'] + layers],
    ['rule', ['width', str(a.width)], ['clearance', str(a.clear)]]])

wiring = child(root, 'wiring')[0]
nfix = 0
for w in wiring:
    if isinstance(w, list):
        for t in child(w, 'type'):
            t[1] = 'fix'; nfix += 1

out = dump(root).replace('(string_quote QUOTE)', '(string_quote ")')
open(a.out, 'w', encoding='utf-8').write(out + '\n')
print('targets', len(targets), 'planes dropped', nplane, 'fixed', nfix)
