"""The board's real design rules, in process: net classes + board constraints (.kicad_pro) and custom rules (.kicad_dru).
Semantics follow KiCad: custom rules are tried last to first, the first one that matches (A,B) or (B,A) wins; without a match
the larger net class clearance applies; pad/footprint local clearance overrides beat rules; the board minimum is the floor for the rest."""
import fnmatch, json, os, re
from .model import kid, kids, val
from pcbkit import sexpr

TOK = re.compile(r"\s*(?:(\d+(?:\.\d+)?\s*(?:mm|mil|in|deg)?)|('(?:[^'])*')|([A-Za-z_][\w]*(?:\.[A-Za-z_]\w*)?)|(&&|\|\||==|!=|<=|>=|[<>!()+\-*/,]))")
TYPES = {'T': 'Track', 'V': 'Via', 'P': 'Pad', 'Z': 'Zone', 'G': 'Graphic', 'K': 'Rule Area'}
PADT = {'smd': 'SMD', 'thru_hole': 'Through-hole', 'np_thru_hole': 'NPTH, mechanical', 'connect': 'Edge connector'}


def mm(s):
    m = re.match(r'^\s*(-?[\d.]+)\s*(mm|mil|in|deg)?', s); v = float(m.group(1))
    return v * {'mm': 1, None: 1, 'mil': 0.0254, 'in': 25.4, 'deg': 1}[m.group(2)]


class Geo(Exception): pass


class Rules:
    def __init__(R, B, pro=None, dru=None):
        R.B = B; base = os.path.splitext(B.path)[0]; R.warn = []; R.rules = []
        pro = pro or base + '.kicad_pro'; dru = dru or base + '.kicad_dru'; R.files = (pro, dru)
        R.classes = {'Default': {'clearance': 0.2, 'track_width': 0.2}}; R.patterns = []; R.assign = {}; r = {}; R.project = {}
        if os.path.exists(pro):
            R.project = P = json.load(open(pro, encoding='utf-8')); ns = P.get('net_settings', {})
            for c in ns.get('classes', []): R.classes[c['name']] = c
            R.patterns = [(p['pattern'], p['netclass']) for p in ns.get('netclass_patterns') or []]; R.assign = ns.get('netclass_assignments') or {}
            r = P.get('board', {}).get('design_settings', {}).get('rules', {})
        else: R.warn.append('no .kicad_pro beside the board: KiCad default rules used')
        R.min = {'clearance': r.get('min_clearance', 0), 'hole_clearance': r.get('min_hole_clearance', 0.25), 'hole_to_hole': r.get('min_hole_to_hole', 0.25), 'edge_clearance': r.get('min_copper_edge_clearance', 0.5),
                 'track_width': r.get('min_track_width', 0), 'via_diameter': r.get('min_via_diameter', 0), 'annular_width': r.get('min_via_annular_width', 0), 'hole_size': r.get('min_through_hole_diameter', 0)}
        R._nc = {}; R._c = {}; R._geo = False
        if os.path.exists(dru): R._load(open(dru, encoding='utf-8').read())
        m = [c.get('clearance') or 0 for c in R.classes.values()] + [R.min['clearance'], R.min['hole_clearance']]
        for ru in R.rules:
            for t, (lo, op) in ru['con'].items():
                if t in ('clearance', 'hole_clearance') and lo: m.append(lo)
        R.maxclr = max(m + [i.d.get('clr') or 0 for i in B.items.values() if i.k == 'P'])

    def _load(R, text):
        text = '(root ' + re.sub(r'^\s*#.*$', '', text, flags=re.M) + ')'
        for n in kids(sexpr.parse(text), 'rule'):
            con = {}
            for c in kids(n, 'constraint'):
                lo, op = kid(c, 'min'), kid(c, 'opt'); con[c[1]] = (mm(lo[1]) if lo else None, mm(op[1]) if op else None)
                if c[1] == 'disallow': con['disallow'] = (c[2:], None)
            cond = val(n, 'condition'); fn = None
            try: fn = R._compile(cond) if cond else None
            except ValueError as e: R.warn.append('rule "%s" NOT enforced: %s' % (n[1], e)); continue
            R.rules.append({'name': n[1], 'layer': val(n, 'layer'), 'fn': fn, 'con': con, 'cond': cond})

    # ---- expression -> python closure
    def _compile(R, s):
        toks = []; i = 0
        while i < len(s):
            if s[i:].strip() == '': break
            m = TOK.match(s, i)
            if not m: raise ValueError('cannot read "%s"' % s[i:i + 20])
            toks.append(m); i = m.end()
        out = []; j = 0; names = []
        while j < len(toks):
            n, st, idn, op = toks[j].groups()
            if n: out.append(repr(mm(n)))
            elif st: out.append('S(%r)' % st[1:-1])
            elif idn:
                if '.' not in idn: raise ValueError('unknown name ' + idn)
                o, p = idn.split('.')
                if o not in 'AB': raise ValueError('unknown object ' + o)
                if j + 1 < len(toks) and toks[j + 1].group(4) == '(':
                    if not hasattr(R, 'f_' + p.lower()): raise ValueError('function %s() is not supported' % p)
                    args = []; j += 2
                    while toks[j].group(4) != ')':
                        if toks[j].group(2): args.append(toks[j].group(2)[1:-1])
                        j += 1
                    out.append('R.f_%s(%s,L,%s)' % (p.lower(), o, ','.join(map(repr, args))))
                else:
                    if not hasattr(R, 'p_' + p.lower()): raise ValueError('property %s is not supported' % p)
                    out.append('R.p_%s(%s,L)' % (p.lower(), o))
            else: out.append({'&&': ' and ', '||': ' or ', '!': ' not '}.get(op, op))
            j += 1
        return eval('lambda R,A,B,L: bool(%s)' % ''.join(out), {'S': S})

    def p_type(R, i, L): return S(TYPES.get(i.k, '?'))
    def p_netname(R, i, L): return S(i.net)
    def p_net(R, i, L): return i.net
    def p_netclass(R, i, L): return S(R.netclass(i.net))
    def p_layer(R, i, L): return S(L if L in i.layers else i.layers[0] if i.layers else '')
    def p_pad_type(R, i, L): return S(PADT.get(i.d.get('ptype'), ''))
    def p_fabrication_property(R, i, L): return S('None')
    def p_width(R, i, L): return i.d.get('w', 0)
    def p_diameter(R, i, L): return i.d.get('dia', 0)
    def p_hole(R, i, L): return i.d.get('drill', 0)
    def _hs(R, i, a):
        h = i.d.get('hole')
        if not h: return 0
        b = h[0].bounds; return b[2 + a] - b[a] + 2 * h[1]
    def p_hole_size_x(R, i, L): return R._hs(i, 0)
    def p_hole_size_y(R, i, L): return R._hs(i, 1)
    def p_size_x(R, i, L): return i.d.get('size', (0, 0))[0]
    def p_size_y(R, i, L): return i.d.get('size', (0, 0))[1]
    def p_reference(R, i, L): return S(i.ref)
    def p_name(R, i, L): return S(i.d.get('name', ''))
    def f_isplated(R, i, L): return bool(i.d.get('plated'))
    def f_ismicrovia(R, i, L): return i.d.get('vtype') == 'micro'
    def f_isblindburiedvia(R, i, L): return i.d.get('vtype') in ('blind', 'buried')
    def f_memberoffootprint(R, i, L, pat): return bool(i.ref) and i.k == 'P' and fnmatch.fnmatchcase(i.ref, pat)
    f_memberof = f_memberoffootprint
    def f_hasnetclass(R, i, L, n): return n in R.netclass(i.net).split(',')
    def f_existsonlayer(R, i, L, l): return l in i.layers
    def f_intersectscourtyard(R, i, L, pat, side='FB'):
        R._geo = True
        for r, f in R.B.fps.items():
            if fnmatch.fnmatchcase(r, pat):
                for s, c in f.crt.items():
                    if s in side and i.geom(L).intersects(c): return True
        return False
    def f_intersectsfrontcourtyard(R, i, L, pat): return R.f_intersectscourtyard(i, L, pat, 'F')
    def f_intersectsbackcourtyard(R, i, L, pat): return R.f_intersectscourtyard(i, L, pat, 'B')
    f_insidecourtyard = f_intersectscourtyard
    def f_intersectsarea(R, i, L, pat):
        R._geo = True
        return any(k.k in 'KZ' and (fnmatch.fnmatchcase(k.d.get('name', ''), pat) or k.uuid == pat) and i.geom(L).intersects(Polygon(k.d['outline'])) for k in R.B.items.values())
    f_enclosedbyarea = f_insidearea = f_intersectsarea

    # ---- queries
    def netclass(R, net):
        c = R._nc.get(net)
        if c is None:
            m = [n for p, n in R.patterns if fnmatch.fnmatchcase(net, p.replace('[', '[[]'))]; a = R.assign.get(net)
            m += a if isinstance(a, list) else [a] if a else []
            m = [x for x in dict.fromkeys(m) if x in R.classes]; m.sort(key=lambda n: R.classes[n].get('priority', 0)); c = R._nc[net] = m[0] if m else 'Default'
        return c

    def _lay(R, want, L):
        if not want: return True
        if L is None: return False
        if want == 'outer': return L in ('F.Cu', 'B.Cu')
        if want == 'inner': return L not in ('F.Cu', 'B.Cu') and L.endswith('.Cu')
        return fnmatch.fnmatchcase(L, want)

    def _k(R, i): return (i.k, i.net, i.ref, i.d.get('ptype'), i.d.get('w') or i.d.get('dia') or i.d.get('size'), i.d.get('drill'), i.d.get('clr'))

    def get(R, con, a, b, L):
        """-> (minimum, rule name). b may be None for one-object constraints."""
        k = (con, L, R._k(a), R._k(b) if b is not None else None); c = R._c.get(k)
        if c is not None: return c
        R._geo = False; c = R._eval(con, a, b, L)
        if not R._geo: R._c[k] = c
        return c

    def _eval(R, con, a, b, L):
        base = R.min.get(con, 0) or 0
        if con == 'clearance':
            o = [R._local(i) for i in (a, b)]; o = [x for x in o if x]
            if o: return max(o + [base]), 'pad override'
        for ru in reversed(R.rules):
            if con not in ru['con'] or ru['con'][con][0] is None or not R._lay(ru['layer'], L): continue
            f = ru['fn']
            if f is None or (f(R, a, b, L) if b is not None else ('B.' not in ru['cond'] and f(R, a, a, L))) or (b is not None and f(R, b, a, L)):
                return ru['con'][con][0], ru['name']                     # an explicit rule also beats the board minimum
        if con == 'clearance':
            ca, cb = R.classes[R.netclass(a.net)].get('clearance') or 0, R.classes[R.netclass(b.net)].get('clearance') or 0
            return max(ca, cb, base), 'class ' + R.netclass(a.net if ca >= cb else b.net)
        return base, 'board'

    def _local(R, i):
        if i.k != 'P': return None
        return i.d.get('clr') or (R.B.fps[i.ref].clr if i.ref in R.B.fps else None)

    def clr(R, a, b, L): return R.get('clearance', a, b, L)[0]


class S(str):
    """KiCad string compare: case-insensitive, right side may hold * and ? wildcards"""
    def __eq__(s, o):
        a, b = str.lower(s), str.lower(o)
        if '*' in b or '?' in b: return fnmatch.fnmatchcase(a, b.replace('[', '[[]'))
        return a == b
    def __ne__(s, o): return not s == o
    __hash__ = str.__hash__
