#!/usr/bin/env python3
"""desk.py: PCB layout for agents. The board stays loaded in a background process; every call sends a few lines of verbs and gets a short report.

  desk.py BOARD.kicad_pcb [-t "title"] [--dry] [--allow] [--noimg] <<'E'     run verbs as one transaction (starts the background process if needed)
  route('U3.5', 'R12.1', 'F,B', vias=1)
  E
  desk.py BOARD -c "near('U3.5')"      one line                 desk.py BOARD status | stop        desk.py help [verb]
--dry shows the result and rolls back. --allow keeps an edit although it breaks a rule or a connection (ripping up on purpose).
The file on disk changes only with save(); undo(), redo(), log(), changes() work across calls. Guide: references/pcbdesk.md"""
import argparse, json, os, secrets, socket, subprocess, sys, time
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
IDLE = 6 * 3600


def paths(board):
    from pcbdesk import kicad
    d = kicad.boarddir(board); return d, os.path.join(d, 'session.json')


def send(st, msg, timeout=None):
    s = socket.create_connection(('127.0.0.1', st['port']), timeout=5); s.settimeout(timeout); s.sendall((json.dumps(dict(msg, token=st['token'])) + '\n').encode()); b = b''
    while not b.endswith(b'\n'):
        c = s.recv(65536)
        if not c: break
        b += c
    s.close(); return json.loads(b) if b else dict(out='the background process ended without an answer, see desk.log', ok=False)


def state(f):
    try: st = json.load(open(f)); send(st, dict(cmd='ping'), 60); return st
    except (OSError, ValueError): return None


def serve(board):
    """one board, one request at a time"""
    d, f = paths(board); from pcbdesk.session import Session
    S = Session(board); srv = socket.socket(); srv.bind(('127.0.0.1', 0)); srv.listen(4); srv.settimeout(60); tok = secrets.token_hex(16); last = time.time(); warm(S)
    fd = os.open(f + '.tmp', os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600); os.write(fd, json.dumps(dict(port=srv.getsockname()[1], token=tok, pid=os.getpid(), hello=S.hello)).encode()); os.close(fd); os.replace(f + '.tmp', f)
    while True:
        try: c, _ = srv.accept()
        except socket.timeout:
            if time.time() - last > IDLE and not S.hist: break
            continue
        try:
            c.settimeout(10); b = b''
            while not b.endswith(b'\n'):
                q = c.recv(65536)
                if not q: break
                b += q
            m = json.loads(b); ok = secrets.compare_digest(str(m.get('token', '')), tok)
            if not ok: c.close(); continue
            stop = m['cmd'] == 'stop'; last = time.time() if m['cmd'] != 'ping' else last
            if m['cmd'] == 'run':
                try: r = S.run(m['code'], m.get('title', ''), allow=m.get('allow'), dry=m.get('dry'), img=not m.get('noimg'))
                except Exception as e:
                    import traceback; traceback.print_exc(); S.B.revert(); r = 'TOOL ERROR %s: %s (see desk.log; edit rolled back)' % (type(e).__name__, e)
                c.settimeout(60); a = dict(out=r, ok=not any(x in r for x in ('REJECTED', 'FAILED', 'ERROR')))
            else: a = dict(ok=True, out='%s\n%d edits, %s' % (S.hello, len(S.hist), 'unsaved changes' if S.unsaved() else 'nothing unsaved'), unsaved=S.unsaved())
            c.sendall((json.dumps(a) + '\n').encode()); c.close()
            if stop: break
        except (OSError, ValueError) as e: print('request failed:', e, flush=True)
    try: os.remove(f)
    except OSError: pass
    S.W.close()


def warm(S):
    """compile the numba routines in the background, so that the first route is fast"""
    import threading

    def go():
        try:
            from pcbdesk import route
            x, y = S.B.outline.representative_point().coords[0]; R = route.Raster(S.B, S.R, (x - 1, y - 1, x + 1, y + 1), ['F.Cu'], .1, (x, y)); R.search([(0, (x - .5, y))], [(0, (x + .5, y))])
        except Exception: pass
    threading.Thread(target=go, daemon=True).start()


def start(board):
    d, f = paths(board); st = state(f)
    if st: return st
    try: os.remove(f)
    except OSError: pass
    log = open(os.path.join(d, 'desk.log'), 'ab'); kw = dict(creationflags=0x00000208) if os.name == 'nt' else dict(start_new_session=True)
    p = subprocess.Popen([sys.executable, os.path.abspath(__file__), os.path.abspath(board), 'serve'], stdin=subprocess.DEVNULL, stdout=log, stderr=log, **kw); t = time.time()
    while time.time() - t < 120:
        if os.path.exists(f): st = json.load(open(f)); print(st['hello']); return st
        if p.poll() is not None: sys.exit('could not open the board:\n' + open(log.name, errors='replace').read()[-1500:])
        time.sleep(.1)
    sys.exit('the background process did not start in 2 minutes, see ' + log.name)


def help_(verb=None):
    import inspect
    from pcbdesk.session import Session, HIDDEN
    for k, v in vars(Session).items():
        k = k.rstrip('_') if k == 'rules_' else k
        if k.startswith('_') or k in HIDDEN or not callable(v) or (verb and k != verb): continue
        g = str(inspect.signature(v)).replace('(S, ', '(').replace('(S)', '()'); doc = ' '.join((v.__doc__ or '').split()); print('%s%s%s' % (k, g, '\n    ' + doc if verb and doc else '  ' + doc.split('. ')[0][:110] if doc else ''))


def main():
    if len(sys.argv) > 1 and sys.argv[1] in ('help', '-h', '--help'): print(__doc__, '\n') if len(sys.argv) < 3 else None; return help_(sys.argv[2] if len(sys.argv) > 2 else None)
    a = argparse.ArgumentParser(); a.add_argument('board'); a.add_argument('cmd', nargs='?'); a.add_argument('-c', dest='code'); a.add_argument('-t', dest='title', default='')
    for x in ('dry', 'allow', 'noimg', 'force'): a.add_argument('--' + x, action='store_true')
    a = a.parse_args()
    if not a.board.endswith('.kicad_pcb') or not os.path.exists(a.board): sys.exit('no such board: ' + a.board)
    if a.cmd == 'serve': return serve(a.board)
    d, f = paths(a.board)
    if a.cmd in ('status', 'stop'):
        st = state(f)
        if not st: print('not open'); return
        r = send(st, dict(cmd='status'))
        if a.cmd == 'stop' and r.get('unsaved') and not a.force: print(r['out'] + '\nNOT stopped: save() first, or stop --force to throw the changes away'); sys.exit(1)
        print(r['out'] if a.cmd == 'status' else send(st, dict(cmd='stop'))['out'] + '\nstopped'); return
    if a.cmd not in (None, 'open', 'run'): sys.exit('unknown command %s (open, status, stop, or verbs on stdin)' % a.cmd)
    code = a.code if a.code is not None else '' if a.cmd == 'open' or sys.stdin.isatty() else sys.stdin.read(); st = start(a.board)
    if not code.strip(): return
    r = send(st, dict(cmd='run', code=code, title=a.title, dry=a.dry, allow=a.allow, noimg=a.noimg)); print(r['out']); sys.exit(0 if r['ok'] else 1)


if __name__ == '__main__': main()
