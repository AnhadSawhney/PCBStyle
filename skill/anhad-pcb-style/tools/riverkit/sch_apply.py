"""Back-annotate pin->net reassignments into a KiCad schematic by editing label text only (byte-preserving).
usage: python sch_apply.py <in.kicad_sch> <changes.json> <out.kicad_sch>
changes.json: {"U25": {"4": "/DI_31", "2": "/RE_N_44"}, "U_SR4": {"1": "/RE_N_30"}}
Net names use KiCad netlist style: root-sheet local label "X" is net "/X". Leading '/' is stripped to get label text.
Each listed pin must sit on a wire-cluster (pin end, optionally via wires) that contains exactly one label and no other
symbol pin; otherwise nothing is written and the problem pins are reported (exit 2)."""
import re, sys, json, math

def tokenize(s):
    i, n = 0, len(s)
    while i < n:
        c = s[i]
        if c in ' \t\r\n': i += 1
        elif c in '()': yield (c, i, i + 1); i += 1
        elif c == '"':
            j = i + 1
            while s[j] != '"': j += 2 if s[j] == '\\' else 1
            yield ('S', i, j + 1); i = j + 1
        else:
            j = i
            while j < n and s[j] not in ' \t\r\n()"': j += 1
            yield ('A', i, j); i = j

def parse(s):
    root = []; st = [root]
    for k, a, b in tokenize(s):
        if k == '(':
            l = []; st[-1].append(l); st.append(l)
        elif k == ')': st.pop()
        else: st[-1].append((s[a + 1:b - 1] if k == 'S' else s[a:b], a, b))
    return root[0]

def head(n): return n[0][0] if n and isinstance(n[0], tuple) else None
def kids(n, h): return [c for c in n[1:] if isinstance(c, list) and head(c) == h]
def num(n, i): return float(n[i][0])

def analyse(t):
    """returns pinpos {(ref,pin):(x,y)}, allpins [(pos,ref,pin)], labels, wires, noconn"""
    tree = parse(t)
    libsyms = {ls[1][0]: ls for ls in kids(kids(tree, 'lib_symbols')[0], 'symbol')}
    def pins_of(lib, unit, body):
        out = []
        for sub in kids(lib, 'symbol'):
            m = re.match(r'.*_(\d+)_(\d+)$', sub[1][0]); u, b = int(m[1]), int(m[2])
            if u not in (0, unit) or b not in (0, body): continue
            for p in kids(sub, 'pin'):
                at = kids(p, 'at')[0]; out.append((kids(p, 'number')[0][1][0], num(at, 1), num(at, 2)))
        return out
    allpins = []; pinpos = {}
    for s in kids(tree, 'symbol'):
        lid = kids(s, 'lib_id')
        if not lid: continue
        props = {p[1][0]: p[2][0] for p in kids(s, 'property')}
        ref = props.get('Reference', '?')
        ln = kids(s, 'lib_name'); key = ln[0][1][0] if ln else lid[0][1][0]
        lib = libsyms.get(key) or libsyms[lid[0][1][0]]
        at = kids(s, 'at')[0]; x0, y0, rot = num(at, 1), num(at, 2), num(at, 3)
        un = kids(s, 'unit'); unit = int(un[0][1][0]) if un else 1
        bs = kids(s, 'body_style'); body = int(bs[0][1][0]) if bs else 1
        mir = kids(s, 'mirror'); mir = mir[0][1][0] if mir else ''
        r = math.radians(rot)
        for number, px, py in pins_of(lib, unit, body):
            lx, ly = px, py
            if mir == 'x': ly = -ly
            if mir == 'y': lx = -lx
            rx = lx * math.cos(r) - ly * math.sin(r); ry = lx * math.sin(r) + ly * math.cos(r)
            p = (round(x0 + rx, 2), round(y0 - ry, 2))
            allpins.append((p, ref, number)); pinpos[(ref, number)] = p
    labels = []; wires = []; noconn = []
    for n in tree[1:]:
        if not isinstance(n, list): continue
        h = head(n)
        if h in ('label', 'global_label', 'hierarchical_label'):
            at = kids(n, 'at')[0]
            labels.append(dict(kind=h, text=n[1][0], pos=(round(num(at, 1), 2), round(num(at, 2), 2)), span=(n[1][1], n[1][2])))
        elif h == 'wire':
            pts = kids(kids(n, 'pts')[0], 'xy'); wires.append([(round(num(p, 1), 2), round(num(p, 2), 2)) for p in pts])
        elif h == 'no_connect':
            at = kids(n, 'at')[0]; noconn.append((round(num(at, 1), 2), round(num(at, 2), 2)))
    return pinpos, allpins, labels, wires

def on(p, seg, tol=0.02):
    (x1, y1), (x2, y2) = seg; x, y = p
    if abs((x2 - x1) * (y - y1) - (y2 - y1) * (x - x1)) > tol * max(1, math.hypot(x2 - x1, y2 - y1)): return False
    return min(x1, x2) - tol <= x <= max(x1, x2) + tol and min(y1, y2) - tol <= y <= max(y1, y2) + tol

def resolve(t, changes):
    """returns (edits {span:(old,new)}, problems [str])"""
    pinpos, allpins, labels, wires = analyse(t)
    par = list(range(len(wires)))
    def f(a):
        while par[a] != a: par[a] = par[par[a]]; a = par[a]
        return a
    for i, w in enumerate(wires):
        for j in range(i + 1, len(wires)):
            if any(on(p, wires[j]) for p in w) or any(on(p, w) for p in wires[j]): par[f(i)] = f(j)
    edits = {}; problems = []; ok = {}
    for ref, d in changes.items():
        for pin, net in d.items():
            tag = f'{ref}.{pin}'
            if (ref, pin) not in pinpos: problems.append(f'{tag}: pin not found'); continue
            p = pinpos[(ref, pin)]
            grp = {f(i) for i, w in enumerate(wires) if on(p, w)}
            def attached(q): return any(abs(q[0]-p[0]) < .02 and abs(q[1]-p[1]) < .02 for _ in [0]) or any(f(i) in grp and on(q, w) for i, w in enumerate(wires))
            ls = [l for l in labels if attached(l['pos'])]
            others = [(r, n) for (q, r, n) in allpins if (r, n) != (ref, pin) and attached(q)]
            if others: problems.append(f'{tag}: net shared with other pin(s) {others}'); continue
            if len(ls) != 1: problems.append(f'{tag}: {len(ls)} labels on pin net {[l["text"] for l in ls]}'); continue
            l = ls[0]; new = net[1:] if net.startswith('/') else net
            if l['span'] in edits and edits[l['span']][1] != new: problems.append(f'{tag}: label shared with another pin with conflicting target'); continue
            edits[l['span']] = (l['text'], new, tag, l['kind'])
    return edits, problems

def main():
    if len(sys.argv) != 4: sys.exit(__doc__)
    t = open(sys.argv[1], encoding='utf8', newline='').read()
    changes = json.load(open(sys.argv[2]))
    edits, problems = resolve(t, changes)
    if problems:
        print('REFUSING; problem pins:'); [print('  ', q) for q in problems]; sys.exit(2)
    out = []; last = 0
    for (a, b), (old, new, tag, kind) in sorted(edits.items()):
        assert t[a + 1:b - 1] == old
        out.append(t[last:a + 1]); out.append(new); last = b - 1
        print(f'{tag}: {kind} "{old}" -> "{new}"' if old != new else f'{tag}: unchanged "{old}"')
    out.append(t[last:])
    open(sys.argv[3], 'w', encoding='utf8', newline='').write(''.join(out))
    print('edited labels:', sum(1 for v in edits.values() if v[0] != v[1]))
if __name__ == '__main__': main()
