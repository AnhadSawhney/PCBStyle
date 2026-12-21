"""Synthetic verification of powerlib against closed-form resistances.  usage: python selftest.py"""
import sys, os, math
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np
import powerlib as P

T = 0.035; RHO = P.RHO20


def rect(x0, y0, x1, y1): return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]


def dump(layers, zones, pads, vias=()):
    return dict(layers=layers, tracks=[], vias=list(vias), pads=pads, zones=zones, edges=[[0, 0, 40, 0], [40, 0, 40, 5], [40, 5, 0, 5], [0, 5, 0, 0]], fps=[])


def pad(ref, x0, y0, x1, y1, layer, net='N'):
    return dict(ref=ref, num='1', net=net, x=(x0 + x1) / 2, y=(y0 + y1) / 2, layers=[layer], pth=False, npth=False, drill=[0, 0], size=[1, 1], poly={layer: [rect(x0, y0, x1, y1)]})


def solve_R(D, g, gaps, src, snk, amps=1.0):
    t = {l: T for l in D['layers']}
    M = P.build(D, 'N', g, (0, 0, 40, 5), t, gaps, RHO); P.assemble(M)
    kmap = {p['ref']: k for k, p in enumerate(M.pads)}
    sn = np.array([n for r in src for n in P.pad_nodes(M, kmap[r])], np.int64)
    inj = np.zeros(M.N); nodes = [n for r in snk for n in P.pad_nodes(M, kmap[r])]
    inj[nodes] -= amps / len(nodes)
    F = P.Factor(M, sn); V, res = F.solve(inj)
    solve_R.last = (M, V, F)
    return -float(V[nodes].mean()) / amps, res, M


ok = True
def check(name, got, exp, tol):
    global ok
    e = abs(got - exp) / exp; flag = 'PASS' if e <= tol else 'FAIL'; ok &= (e <= tol)
    print('%-52s got %.4f mOhm  expected %.4f mOhm  err %.2f%%  %s' % (name, got * 1e3, exp * 1e3, e * 100, flag))

Rs = RHO / (T * 1e-3)
for g in (0.2, 0.1):
    # 1. single-layer strip 40x5 mm, source column x in [0,1], sink column x in [39,40]: centre-to-centre 39 mm
    D = dump(['F.Cu'], [dict(net='N', layers=['F.Cu'], fills={'F.Cu': [dict(o=rect(0, 0, 40, 5), h=[])]})],
             [pad('S', 0, 0, 1, 5, 'F.Cu'), pad('K', 39, 0, 40, 5, 'F.Cu')])
    R, res, M = solve_R(D, g, [], ['S'], ['K'])
    # exact discrete expectation: Dirichlet columns end at x=1-g/2, then 38+g/2 mm of full current, then a uniformly-injecting sink column
    # (mean of linearly decaying current adds 1/3 mm):  L_eff = 38 + g/2 + 1/3
    check('strip 40x5mm 1oz  (g=%.2f)' % g, R, Rs * (38 + g / 2 + 1 / 3) / 5, 0.005)
    M1, V1, F1 = solve_R.last; ec = P.edge_currents(M1, V1)
    for cx, ang in ((20, (20, -1, 20, 6)), (10.3, (10.3, -1, 25.7, 6))):    # vertical cut and a slanted cut: both must see 1.000 A
        cr = P.cut_crossing(M1, ec, (ang[0], ang[1]), (ang[2], ang[3]))['F.Cu']
        check('cut line current 1 A  %s (g=%.2f)' % (ang, g), abs(cr[0]) * 1e-3, 1e-3, 0.01)
    # 2. same strip with a 2 mm wide hole-free neck: width 5 -> 1 mm for 10 mm length (zone with holes)
    holes_zone = dict(net='N', layers=['F.Cu'], fills={'F.Cu': [dict(o=rect(0, 0, 40, 5), h=[rect(15, 0, 25, 2), rect(15, 3, 25, 5)])]})
    D2 = dump(['F.Cu'], [holes_zone], [pad('S', 0, 0, 1, 5, 'F.Cu'), pad('K', 39, 0, 40, 5, 'F.Cu')])
    R, res, M = solve_R(D2, g, [], ['S'], ['K'])
    # 14.1 mm of 5 wide + 10 mm of 1 mm neck + 14.33 mm of 5 wide, plus ~0.4 squares of constriction spreading resistance per end
    exp = Rs * ((15 - (1 - g / 2)) / 5 + 10 / 1 + (14 + 1 / 3) / 5 + 2 * 0.4)
    check('strip 1 mm x 10 mm neck (+2x0.4sq spreading) g=%.2f' % g, R, exp, 0.02)
    # 3. two identical layers joined by a dense via fence at both ends -> half the single-layer resistance
    vias = [dict(x=x, y=y, d=0.6, drill=0.3, net='N', top='F.Cu', bot='B.Cu') for x in (1.6, 38.4) for y in np.arange(0.3, 5, 0.4)]
    z = lambda l: dict(net='N', layers=[l], fills={l: [dict(o=rect(0, 0, 40, 5), h=[])]})
    D3 = dump(['F.Cu', 'B.Cu'], [z('F.Cu'), z('B.Cu')], [pad('S', 0, 0, 1, 5, 'F.Cu'), pad('K', 39, 0, 40, 5, 'F.Cu')], vias)
    R, res, M = solve_R(D3, g, [1.5], ['S'], ['K'])
    # F-only 0.7 mm + 36.8 mm shared by two layers + 0.6+1/3 mm F-only at the sink
    check('2 layers + via fences (g=%.2f)' % g, R, Rs * (0.7 + 36.8 / 2 + 0.6 + 1 / 3) / 5, 0.03)
# 4. barrel resistance: tiny plates joined by a single via, F->B through 1.53 mm of dielectric
g = 0.1
vias = [dict(x=2.5, y=2.5, d=0.6, drill=0.3, net='N', top='F.Cu', bot='B.Cu')]
z = lambda l: dict(net='N', layers=[l], fills={l: [dict(o=rect(2.2, 2.2, 2.8, 2.8), h=[])]})
D4 = dump(['F.Cu', 'B.Cu'], [z('F.Cu'), z('B.Cu')], [pad('S', 2.2, 2.2, 2.8, 2.8, 'F.Cu'), pad('K', 2.2, 2.2, 2.8, 2.8, 'B.Cu')], vias)
D4['pads'][1]['poly'] = {'B.Cu': [rect(2.2, 2.2, 2.8, 2.8)]}
R, res, M = solve_R(D4, g, [1.53], ['S'], ['K'])
area = math.pi * (0.3 + 0.025) * 0.025
# plates 0.6 mm square add ~0.07 mOhm of lateral spreading to the pure barrel value
check('single 0.3mm via barrel 1.6mm (+plate spreading)', R, RHO * (1.53 + 0.035) * 1e-3 / (area * 1e-6) + 0.07e-3, 0.03)
print('ALL PASS' if ok else 'SOME FAILED'); sys.exit(0 if ok else 1)
