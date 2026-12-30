"""KiCad side: a warm KiCad python process for exact zone fills and text boxes, and kicad-cli DRC against a baseline."""
import hashlib, json, os, re, shutil, subprocess, tempfile, threading
from collections import Counter
from . import io as bio
HERE = os.path.dirname(os.path.abspath(__file__))


def find(kind):
    """command for 'py' (KiCad python) or 'cli' (kicad-cli)"""
    env = os.environ.get('PCBKIT_KICAD_PY' if kind == 'py' else 'PCBKIT_KICAD_CLI')
    c = [env] if env else []
    if kind == 'cli': c += [shutil.which('kicad-cli')]
    c += [r'C:\Program Files\KiCad\10.0\bin\%s.exe' % ('python' if kind == 'py' else 'kicad-cli'), '/home/user/bin/' + ('kpy' if kind == 'py' else 'kicad-cli')]
    for x in c:
        if x and os.path.exists(x): return x
    return None


def workdir():
    d = os.environ.get('PCBDESK_DIR') or os.path.join(tempfile.gettempdir(), 'pcbdesk'); os.makedirs(d, exist_ok=True); return d


def boarddir(path):
    """one folder per board file, so that two boards with the same name never share state"""
    path = os.path.realpath(path); d = os.path.join(workdir(), '%s-%s' % (os.path.splitext(os.path.basename(path))[0], hashlib.sha1(path.encode()).hexdigest()[:6])); os.makedirs(d, exist_ok=True); return d


class Worker:
    """lazy: starts on first use, then keeps the board loaded and receives only the differences"""
    def __init__(s, B): s.B = B; s.p = None; s.state = None; s.fp = None; s.lock = threading.RLock()

    def call(s, **m):
        with s.lock:
            if s.p is None or s.p.poll() is not None:
                py = find('py')
                if not py: raise RuntimeError('KiCad python not found (set PCBKIT_KICAD_PY); fills stay estimates')
                s.err = open(os.path.join(workdir(), 'kworker.log'), 'ab'); s.state = None
                s.p = subprocess.Popen([py, '-u', os.path.join(HERE, 'kworker.py')], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=s.err, text=True, cwd=workdir())
                if m['cmd'] != 'load' and m['cmd'] != 'text': s._load()
                elif m['cmd'] == 'text': s._load()
            s.p.stdin.write(json.dumps(m) + '\n'); s.p.stdin.flush(); l = s.p.stdout.readline()
            if not l: raise RuntimeError('KiCad worker died, see %s (empty log with a docker wrapper: it needs docker run -i)' % s.err.name)
            r = json.loads(l)
            if not r['ok']: raise RuntimeError('KiCad worker: ' + r['err'])
            return r

    def _load(s):
        d = tempfile.mkdtemp(dir=workdir(), prefix='wk'); f = os.path.join(d, os.path.basename(s.B.path)); open(f, 'w', encoding='utf-8', newline='').write(s.B.text); os.chmod(d, 0o755)
        for e in ('.kicad_pro', '.kicad_dru'):
            q = os.path.splitext(s.B.path)[0] + e
            if os.path.exists(q): shutil.copy(q, os.path.splitext(f)[0] + e)
        s.state = dict(s.B.text_state); s.fp = dict(s.B.fp_state); s.call(cmd='load', path=f); shutil.rmtree(d, ignore_errors=True)

    def sync(s):
        with s.lock:
            if s.p is None or s.p.poll() is not None or s.state is None: s.p = None; s.call(cmd='ops', ops=[])
            bio.freevias(s.B); ops = []; new = s.B.items
            for i in set(s.state) | set(new):
                a, b = s.state.get(i), new.get(i)
                if a is b: continue
                k = (a or b).k
                if k == 'P':
                    if b is not None and a.net != b.net: ops.append(dict(op='padnet', fp=s.B.fps[b.ref].uuid, uuid=b.uuid, net=b.net))
                    continue
                if k in 'GK' or (k == 'Z' and a is not None and b is not None and bio.zkey(a) == bio.zkey(b)): continue
                if a is not None: ops.append(dict(op='del', uuid=a.uuid))
                if b is not None:
                    if k == 'T': ops.append(dict(op='T', uuid=b.uuid, net=b.net, layer=b.layers[0], a=b.d['a'], b=b.d['b'], w=b.d['w']))
                    elif k == 'V': ops.append(dict(op='V', uuid=b.uuid, net=b.net, at=b.d['at'], dia=b.d['dia'], drill=b.d['drill'], free=bool(b.d.get('free'))))
                    else: ops.append(dict(op='Z', uuid=b.uuid, net=b.net, layers=b.layers, **{x: b.d[x] for x in ('outline', 'holes', 'prio', 'clr', 'minw', 'connect', 'smooth', 'radius', 'island')}))
            for r, f in s.B.fps.items():
                g = s.fp.get(r)
                if g is not f and g is not None and (g.x, g.y, g.rot) != (f.x, f.y, f.rot): ops.insert(0, dict(op='fp', uuid=f.uuid, x=f.x, y=f.y, rot=f.rot))
            s.state = dict(new); s.fp = dict(s.B.fps)
            if ops: s.call(cmd='ops', ops=ops)
            return len(ops)

    def fill(s, ids=None):
        """exact refill of zones; returns ({zone id: {layer: polys}}, renetted tracks)"""
        with s.lock:
            s.sync(); u = {s.B.items[i].uuid: i for i in (ids if ids is not None else [z.id for z in s.B.of('Z')])}
            f = tempfile.mktemp(dir=workdir(), suffix='.json'); r = s.call(cmd='fill', uuids=list(u) if ids is not None else None, out=f); d = json.load(open(f)); os.remove(f)
            return {u[k]: {L: [[tuple(p) for p in q] for q in ps] for L, ps in v.items()} for k, v in d.items() if k in u}, r['renet']

    def text(s, items): return s.call(cmd='text', items=items)['boxes']

    def close(s):
        if s.p and s.p.poll() is None: s.p.stdin.close(); s.p.wait(10)


SKIP = ('lib_footprint_issues', 'lib_footprint_mismatch')


def drc(text, path, parity=False):
    """run kicad-cli DRC on board text (rules files taken from beside `path`); returns the json report"""
    cli = find('cli')
    if not cli: raise RuntimeError('kicad-cli not found')
    d = tempfile.mkdtemp(dir=workdir(), prefix='drc'); f = os.path.join(d, os.path.basename(path)); open(f, 'w', encoding='utf-8', newline='').write(text)
    for e in ('.kicad_pro', '.kicad_dru'):
        q = os.path.splitext(path)[0] + e
        if os.path.exists(q): shutil.copy(q, os.path.splitext(f)[0] + e)
    r = subprocess.run([cli, 'pcb', 'drc', '--format', 'json', '--severity-all', '--all-track-errors', '-o', os.path.join(d, 'r.json'), f], capture_output=True, text=True, cwd=d)
    if not os.path.exists(os.path.join(d, 'r.json')): raise RuntimeError('DRC failed: ' + (r.stderr or r.stdout)[-300:])
    j = json.load(open(os.path.join(d, 'r.json'))); shutil.rmtree(d, ignore_errors=True); return j


def drc_keys(j):
    """violations as {key: short text}; key = type + the two objects (uuid), so moved line numbers and order do not matter"""
    out = {}; cnt = Counter()
    for v in j['violations'] + j['unconnected_items']:
        if v['type'] in SKIP: continue
        it = v['items']; k = (v['type'],) + tuple(sorted(i['uuid'] for i in it))
        if v['type'] == 'unconnected_items': n = (re.search(r'\[(.*?)\]', it[0]['description']) or [None, '?'])[1]; cnt[n] += 1; k = (v['type'], n, cnt[n])  # KiCad picks other partners after every refill
        out[k] = '%s: %s | %s' % (v['type'], re.sub(r'\s*\(rule .*?clearance|board setup constraints', '(', v['description'])[:90], ' <-> '.join('%s @%.2f,%.2f' % (i['description'][:46], i['pos']['x'], i['pos']['y']) for i in it[:2]))
    return out
