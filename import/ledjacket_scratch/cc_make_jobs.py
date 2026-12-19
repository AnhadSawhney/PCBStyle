"""Build octo_route jobs for CC DI/RE_N/DE_MAIN_2 from net_clusters output.
usage: cc_make_jobs.py clusters.json out_jobs.json [--di-layers ...] [--re-layers ...] [--only REGEX]"""
import json, sys, re, argparse
ap = argparse.ArgumentParser(); ap.add_argument('cl'); ap.add_argument('out')
ap.add_argument('--di-layers', default='In3.Cu,In4.Cu,B.Cu')
ap.add_argument('--re-layers', default='In4.Cu,In3.Cu,B.Cu')
ap.add_argument('--only', default='.')
ap.add_argument('--grid-region', default='66,170,227,240')
a = ap.parse_args()
cl = json.load(open(a.cl)); only = re.compile(a.only)
jobs = []
def two(net):
    c = cl[net]; assert len(c) == 2, net
    return c[0]['vias'], c[1]['vias']
def num(n): return int(n.rsplit('_', 1)[1])
# DI: SODIMM side cluster = the one whose pads start with U28
def di_job(n, layers):
    A, B = cl[n][0], cl[n][1]
    if not any(p[2].startswith('U28') for p in A['pads']): A, B = B, A
    return {'net': n, 'layers': layers, 'from': A['vias'], 'to': B['vias']}
def re_job(n, layers):
    A, B = cl[n][0], cl[n][1]
    if not any(p[2].startswith(('U37', 'U39', 'U43')) for p in A['pads']): A, B = B, A
    return {'net': n, 'layers': layers, 'from': A['vias'], 'to': B['vias']}
DL = a.di_layers.split(','); RL = a.re_layers.split(',')
# order: top-row westward DI nearest-first, then eastward, then side columns
order_di = [12, 13, 14, 15, 16, 17, 18, 19, 20, 11, 10, 9, 8, 7, 6, 5, 4, 3, 2, 1, 21, 22, 23, 24]
order_re = [12, 13, 14, 15, 16, 17, 18, 19, 11, 10, 9, 8, 7, 6, 5, 4, 3, 2, 1, 20, 21, 22, 23, 24]
for k in order_di:
    n = '/DI_%d' % k
    if n in cl and only.search(n): jobs.append(di_job(n, DL))
for k in order_re:
    n = '/RE_N_%d' % k
    if n in cl and only.search(n): jobs.append(re_job(n, RL))
json.dump({'width': 0.25, 'clear': 0.25, 'edge': 0.5, 'turn': 3.0,
           'region': [float(v) for v in a.grid_region.split(',')], 'jobs': jobs}, open(a.out, 'w'), indent=1)
print(len(jobs), 'jobs')
