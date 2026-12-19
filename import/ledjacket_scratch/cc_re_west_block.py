"""CC RE_N_11..19: west via block (one new via per net, single row y=YV=194.6, x=142.4..152.0 pitch 1.2, east of the F.Cu 5V_ISH MP3 zone),
placed in open board south of the In3 DI_12..19 / In4 DI_20..24 lanes and north of U28's NPTH peg.
B.Cu legs: RE_N_13..19 rise into westbound lanes y=189.4..193.0 (pitch 0.6, RE_N_13 north; clear of C124/MP2
above and the +3.3V B.Cu run below) and peel north into their cell RE vias; RE_N_12/11 (eastmost vias)
rise to eastbound lanes y=187.6/188.2. In1 legs (SR -> block) are routed separately.
usage: cc_re_west_block.py geom.json out_spec.json"""
import json, sys
G = json.load(open(sys.argv[1]))
YV, X11, P, c, L = 194.6, 152.0, 1.2, 0.4, 'B.Cu'
dst = {v[3]: (v[0], v[1]) for v in G['vias'] if v[3].startswith('/RE_N_1') and v[1] < 183 and v[0] < 165}
PEEL = {'/RE_N_15': 118.6, '/RE_N_19': 79.0}        # jog west of C124.2 / east of the DI_21, RE_N_21 vias
paths, vias = [], []
def Pth(net, pts): paths.append({'layer': L, 'net': net, 'w': 0.25, 'pts': [[round(x, 4), round(y, 4)] for x, y in pts]})
vx = {'/RE_N_11': X11}
for k in range(12, 20): vx['/RE_N_%d' % k] = X11 - P * (k - 11)
for n, x in vx.items(): vias.append({'at': [round(x, 4), YV], 'net': n, 'd': 0.6, 'drill': 0.3})
for n, yl in (('/RE_N_12', 187.6), ('/RE_N_11', 188.2)):
    x = vx[n]; dx, dy = dst[n]
    Pth(n, [(x, YV), (x, yl + c), (x + c, yl), (dx - c, yl), (dx, yl - c), (dx, dy)])
for k in range(13, 20):
    n = '/RE_N_%d' % k; x = vx[n]; yl = 189.4 + 0.6 * (k - 13); dx, dy = dst[n]
    xp = PEEL.get(n, dx); pts = [(x, YV), (x, yl + c), (x - c, yl), (xp + c, yl), (xp, yl - c)]
    if xp == dx: pts.append((dx, dy))
    else: d = abs(xp - dx); pts += [(xp, dy + d), (dx, dy)]
    Pth(n, pts)
json.dump({'paths': paths, 'vias': vias, 'refill': False}, open(sys.argv[2], 'w'), indent=0)
