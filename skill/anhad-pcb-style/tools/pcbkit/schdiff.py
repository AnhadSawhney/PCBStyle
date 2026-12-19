"""Visual + textual schematic diff between two git revisions (or the worktree).

    python3 pcbtool.py schdiff SCH.kicad_sch [--rev-a HEAD] [--rev-b WORKTREE|<rev>] [--repo DIR] --out DIR

Materialises every .kicad_sch in the project dir at each revision into /tmp, exports SVG via kicad-cli,
pairs sheets by filename, and writes DIR/index.html (side-by-side, overlay [A red / B cyan, multiply-blend],
slider/toggle, changed/unchanged list, and a symbol/label change summary). Nothing in the repo is modified."""
import argparse, html, os, re, shutil, subprocess, sys, tempfile
from pcbkit import kicad


def _tok(t):
    return re.findall(r'\(|\)|"(?:\\.|[^"\\])*"|[^\s()"]+', t)


def parse(text):
    st, cur = [], []
    for k in _tok(text):
        if k == '(':
            st.append(cur); cur = []
        elif k == ')':
            n = cur; cur = st.pop(); cur.append(n)
        elif k[0] == '"':
            cur.append(('s', k[1:-1]))
        else:
            cur.append(k)
    return cur[0] if cur else []


def _s(x):
    return x[1] if isinstance(x, tuple) else x


def _kids(n, name):
    return [c for c in n if isinstance(c, list) and c and c[0] == name]


def summarize(path):
    """-> {'sym': {ref: (value, footprint, lib_id)}, 'lab': set((kind,text))}"""
    out = {'sym': {}, 'lab': set()}
    try:
        t = parse(open(path, encoding='utf-8').read())
    except Exception:
        return out
    for c in t:
        if not isinstance(c, list) or not c: continue
        if c[0] == 'symbol' and _kids(c, 'lib_id'):
            props = {_s(p[1]): _s(p[2]) for p in _kids(c, 'property') if len(p) > 2}
            ref = props.get('Reference', '?')
            if ref.startswith('#'): ref = '%s@%s' % (ref, _s(_kids(c, 'uuid')[0][1])[:6]) if _kids(c, 'uuid') else ref
            out['sym'][ref] = (props.get('Value', ''), props.get('Footprint', ''), _s(_kids(c, 'lib_id')[0][1]))
        elif c[0] in ('label', 'global_label', 'hierarchical_label') and len(c) > 1:
            out['lab'].add((c[0], _s(c[1])))
    return out


def text_diff(sa, sb, name):
    L = []
    A, B = sa['sym'], sb['sym']
    for r in sorted(set(B) - set(A)): L.append('+ symbol %s  %s  [%s]' % (r, B[r][0], B[r][2]))
    for r in sorted(set(A) - set(B)): L.append('- symbol %s  %s  [%s]' % (r, A[r][0], A[r][2]))
    for r in sorted(set(A) & set(B)):
        for i, f in enumerate(('value', 'footprint', 'lib_id')):
            if A[r][i] != B[r][i]: L.append('~ %s %s: %r -> %r' % (r, f, A[r][i], B[r][i]))
    for k, t in sorted(sb['lab'] - sa['lab']): L.append('+ %s %s' % (k, t))
    for k, t in sorted(sa['lab'] - sb['lab']): L.append('- %s %s' % (k, t))
    return L


def _git(repo, *a):
    return subprocess.run(['git', '-C', repo] + list(a), capture_output=True)


def materialize(repo, sch, rev, dest):
    """Copy project dir's .kicad_sch (+ .kicad_pro) at rev into dest; returns dict relname->path."""
    pdir = os.path.dirname(os.path.abspath(sch))
    top = _git(repo, 'rev-parse', '--show-toplevel').stdout.decode().strip()
    rel = os.path.relpath(pdir, top)
    os.makedirs(dest, exist_ok=True)
    files = {}
    if rev.upper() == 'WORKTREE':
        for f in os.listdir(pdir):
            if f.endswith(('.kicad_sch', '.kicad_pro', '.kicad_sym')) or f == 'sym-lib-table':
                shutil.copy2(os.path.join(pdir, f), dest)
    else:
        ls = _git(repo, 'ls-tree', '--full-tree', '--name-only', rev, rel + '/').stdout.decode().split('\n')
        for p in ls:
            b = os.path.basename(p)
            if p and (b.endswith(('.kicad_sch', '.kicad_pro', '.kicad_sym')) or b == 'sym-lib-table'):
                r = _git(repo, 'show', '%s:%s' % (rev, p))
                if r.returncode == 0: open(os.path.join(dest, b), 'wb').write(r.stdout)
    for f in os.listdir(dest):
        if f.endswith('.kicad_sch'): files[f] = os.path.join(dest, f)
    return files


def export_svgs(dest, files):
    od = os.path.join(dest, 'svg'); os.makedirs(od, exist_ok=True)
    top = [f for f in files if os.path.splitext(f)[0] == os.path.splitext(os.path.basename(files and next(iter(files))))[0]]
    return od


def export_all(dest, root_name):
    """Export root schematic (all sheets in hierarchy) to dest/svg; returns {sheetfile: svgpath}."""
    od = os.path.join(dest, 'svg'); os.makedirs(od, exist_ok=True)
    rc, so, se = kicad.run(kicad.kicad_cli() + ['sch', 'export', 'svg', '-o', od, os.path.join(dest, root_name)], cwd=dest)
    if rc != 0: print('kicad-cli failed rc=%s %s' % (rc, (se or so)[-300:]), file=sys.stderr)
    return {f: os.path.join(od, f) for f in sorted(os.listdir(od)) if f.endswith('.svg')}


def norm_svg(t):
    t = re.sub(r'<!--.*?-->', '', t, flags=re.S)
    t = re.sub(r'(date|timestamp|generated)[^<\n]*', '', t, flags=re.I)
    return re.sub(r'\s+', ' ', t)


CSS = """body{font:13px sans-serif;margin:0;background:#222;color:#ddd}header{padding:8px 12px;background:#111;position:sticky;top:0;z-index:5}
h2{margin:18px 12px 4px}.sheet{margin:0 12px 24px;border:1px solid #444;padding:6px}.row{display:flex;gap:6px}.row>div{flex:1;background:#fff;min-width:0}
.row img,.ov img{width:100%;display:block}.ov{position:relative;background:#fff}.ov img{mix-blend-mode:multiply}.ov img+img{position:absolute;left:0;top:0}
.A{filter:url(#fa)}.B{filter:url(#fb)}.changed{color:#f88}.same{color:#8c8}pre{background:#111;padding:8px;margin:8px 12px;overflow:auto}
.cmp{position:relative;background:#fff}.cmp img{width:100%;display:block}.cmp .top{position:absolute;left:0;top:0;clip-path:inset(0 50% 0 0)}
label{margin-right:10px}"""
SVGF = """<svg width=0 height=0 style="position:absolute"><filter id=fa><feColorMatrix type=matrix values="1 0 0 0 0  1 0 0 0 0.0  1 0 0 0 0.0  0 0 0 1 0"/>
<feComponentTransfer><feFuncG type=linear slope=0.35 intercept=0.65 /><feFuncB type=linear slope=0.35 intercept=0.65 /></feComponentTransfer></filter>
<filter id=fb><feColorMatrix type=matrix values="1 0 0 0 0  1 0 0 0 0  1 0 0 0 0  0 0 0 1 0"/>
<feComponentTransfer><feFuncR type=linear slope=0.35 intercept=0.65 /></feComponentTransfer></filter></svg>"""
JS = """function mode(s,m){const e=document.getElementById('s'+s);e.className='sheet m-'+m}
document.querySelectorAll('.sl').forEach(r=>r.oninput=()=>{r.nextElementSibling.querySelector('.top').style.clipPath='inset(0 '+(100-r.value)+'% 0 0)'});
"""


def build_html(out, ra, rb, sheets, summ):
    h = ['<!doctype html><meta charset=utf-8><title>schdiff %s..%s</title><style>%s .m-side .ov,.m-side .cmp,.m-ov .row,.m-ov .cmp,.m-sl .row,.m-sl .ov{display:none}</style>' % (ra, rb, CSS), SVGF,
         '<header><b>A=%s</b> (red) &nbsp; <b>B=%s</b> (cyan) — overlap shows dark; red-only = removed, cyan-only = added</header>' % (html.escape(ra), html.escape(rb))]
    h.append('<h2>Summary</h2><pre>%s</pre>' % html.escape('\n'.join(summ) or 'no symbol/label changes'))
    h.append('<h2>Sheets</h2><ul style="margin:0 12px">' + ''.join(
        '<li><a href="#s%d" class="%s">%s — %s</a></li>' % (i, 'changed' if st != 'unchanged' else 'same', html.escape(n), st) for i, (n, st, a, b) in enumerate(sheets)) + '</ul>')
    for i, (n, st, a, b) in enumerate(sheets):
        ia = '<img class=A src="A/%s">' % a if a else ''
        ib = '<img class=B src="B/%s">' % b if b else ''
        h.append('<h2 id="h%d">%s <span class="%s">(%s)</span></h2><div class="sheet m-side" id="s%d"><div>'
                 '<label><input type=radio name=m%d checked onclick="mode(%d,\'side\')">side by side</label>'
                 '<label><input type=radio name=m%d onclick="mode(%d,\'ov\')">overlay</label>'
                 '<label><input type=radio name=m%d onclick="mode(%d,\'sl\')">slider (A left | B right)</label></div>'
                 '<div class=row><div>A%s</div><div>B%s</div></div><div class=ov>%s%s</div>'
                 '<div><input type=range class=sl min=0 max=100 value=50 style="width:100%%"><div class=cmp>%s<span class=top-wrap></span>%s</div></div></div>'
                 % (i, html.escape(n), 'changed' if st != 'unchanged' else 'same', st, i, i, i, i, i, i, i,
                    '<img src="A/%s">' % a if a else ' missing', '<img src="B/%s">' % b if b else ' missing', ia, ib,
                    '<img src="B/%s">' % b if b else '', '<img class=top src="A/%s">' % a if a else ''))
    h.append('<script>%s</script>' % JS)
    open(os.path.join(out, 'index.html'), 'w', encoding='utf-8').write('\n'.join(h))


def cli(argv):
    ap = argparse.ArgumentParser(prog='schdiff')
    ap.add_argument('sch'); ap.add_argument('--rev-a', default='HEAD'); ap.add_argument('--rev-b', default='WORKTREE')
    ap.add_argument('--repo'); ap.add_argument('--out', required=True)
    a = ap.parse_args(argv)
    sch = os.path.abspath(a.sch); repo = a.repo or os.path.dirname(sch)
    out = os.path.abspath(a.out); os.makedirs(out, exist_ok=True)
    root = os.path.basename(sch)
    tmp = tempfile.mkdtemp(prefix='schdiff_', dir='/tmp') if os.path.isdir('/tmp') else tempfile.mkdtemp(prefix='schdiff_')
    res = {}
    for tag, rev in (('A', a.rev_a), ('B', a.rev_b)):
        d = os.path.join(tmp, tag)
        files = materialize(repo, sch, rev, d)
        if root not in files: print('%s not present at %s' % (root, rev), file=sys.stderr)
        svgs = export_all(d, root) if root in files else {}
        od = os.path.join(out, tag)
        shutil.rmtree(od, ignore_errors=True); os.makedirs(od)
        for f, p in svgs.items(): shutil.copy2(p, od)
        res[tag] = (files, svgs)
    fa, sa = res['A']; fb, sb = res['B']
    names = sorted(set(sa) | set(sb))
    sheets = []
    for n in names:
        if n in sa and n in sb:
            same = norm_svg(open(sa[n], errors='replace').read()) == norm_svg(open(sb[n], errors='replace').read())
            sheets.append((n, 'unchanged' if same else 'CHANGED', n, n))
        else:
            sheets.append((n, 'ADDED' if n in sb else 'REMOVED', n if n in sa else None, n if n in sb else None))
    sheets.sort(key=lambda s: s[1] == 'unchanged')
    summ = []
    for f in sorted(set(fa) | set(fb)):
        ea = summarize(fa[f]) if f in fa else {'sym': {}, 'lab': set()}
        eb = summarize(fb[f]) if f in fb else {'sym': {}, 'lab': set()}
        d = text_diff(ea, eb, f)
        if d: summ += ['== %s' % f] + d
    build_html(out, a.rev_a, a.rev_b, sheets, summ)
    print('\n'.join(summ) or 'no symbol/label changes')
    print('sheets: ' + ', '.join('%s=%s' % (s[0], s[1]) for s in sheets))
    print('wrote', os.path.join(out, 'index.html'))
    shutil.rmtree(tmp, ignore_errors=True)
    return 0
