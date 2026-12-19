"""Sequential exploration: route a list of destinations from a shared pool of source points on given layers,
each job picking the cheapest remaining source. usage: explore_route.py geom.json cfg.json out.json
cfg: {"layers":[..], "region":[..], "pool":[[x,y],..], "dests":[["label",[x,y]],..], "width":.25, "clear":.2, "turn":6, "keepout":[]}"""
import json, sys, subprocess, os, tempfile
G = sys.argv[1]; C = json.load(open(sys.argv[2])); out = sys.argv[3]
pool = [tuple(p) for p in C['pool']]; geom = json.load(open(G)); res = []
near = lambda v, P: any(abs(v[0] - p[0]) < 1e-3 and abs(v[1] - p[1]) < 1e-3 for p in P)
for v in geom['vias']:   # pool + destination vias become the routed pseudo-net so they are not obstacles
    if near(v, pool): v[3] = '__x__'
for t in geom['tracks']:  # their stubs too (copper touching those vias on the routing layers)
    pass
tmpd = tempfile.mkdtemp(dir='/home/user/tmp')
for lab, d in C['dests']:
    best = None
    for v in geom['vias']:
        if near(v, [d]): v[3] = '__x__'
    jobs = {'width': C.get('width', .25), 'clear': C.get('clear', .2), 'edge': .5, 'turn': C.get('turn', 6.0), 'minrun': 3,
            'region': C['region'], 'keepout': C.get('keepout', []), 'maxn': C.get('maxn', 12000000), 'detour': C.get('detour'), 'penalty': C.get('penalty', []), 'hug': C.get('hug'), 'hw': C.get('hw', 1.0), 'dirpen': C.get('dirpen'),
            'jobs': [{'net': '__x__', 'layers': C['layers'], 'from': [list(p) for p in pool], 'to': [d], 'best': C.get('best', True)}]}
    gj = os.path.join(tmpd, 'g.json'); jj = os.path.join(tmpd, 'j.json'); oj = os.path.join(tmpd, 'o.json')
    json.dump(geom, open(gj, 'w')); json.dump(jobs, open(jj, 'w'))
    r = subprocess.run([sys.executable, os.path.join(os.path.dirname(__file__), 'octo_route.py'), gj, jj, oj, '--grid', str(C.get('grid', 0.05))], capture_output=True, text=True, timeout=1800)
    sp = json.load(open(oj))['paths'] if os.path.exists(oj) else []
    if not sp: print(lab, 'FAILED', flush=True); res.append({'label': lab, 'failed': True}); continue
    p = sp[0]; s = tuple(p['pts'][0]); pool.remove(min(pool, key=lambda q: (q[0]-s[0])**2 + (q[1]-s[1])**2))
    print(lab, p['layer'], 'from', s, 'bends', len(p['pts']) - 2, flush=True)
    res.append({'label': lab, 'layer': p['layer'], 'pts': p['pts']})
    for a, b in zip(p['pts'], p['pts'][1:]): geom['tracks'].append([p['layer'], a[0], a[1], b[0], b[1], .25, lab, ''])
    for v in geom['vias']:
        if near(v, [s, tuple(p['pts'][-1])]): v[3] = lab
    os.remove(oj)
    json.dump(res, open(out, 'w'))
json.dump(geom, open(out + '.geom.json', 'w'))
