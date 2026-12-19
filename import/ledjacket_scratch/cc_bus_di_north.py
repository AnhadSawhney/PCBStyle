"""CC DI_6..11 on In4: SODIMM via row y=193.8 -> top-row cells (U9..U14 pin-4 vias at y~181.3).
After swap: s0..s5 (x=163.05..169.05) = DI_11, DI_10, DI_9, DI_8, DI_7, DI_6.
DI_11/DI_10 go north through the DI12-19 via row (necked to 0.2 for clearance), the other four
take eastbound lanes (pitch 0.6) in the channel between rows 190.55 and 193.8 and peel north.
usage: cc_bus_di_north.py out_spec.json"""
import json, sys
L = 'In4.Cu'; W = 0.25; c = 0.4; Y0 = 193.8
paths = []
def P(net, pts, w=W): paths.append({'layer': L, 'net': net, 'w': w, 'pts': [[round(x, 4), round(y, 4)] for x, y in pts]})
# DI_11: s0 straight north, jog to 163.5
P('/DI_11', [(163.05, Y0), (163.05, 189.9)], 0.2)
P('/DI_11', [(163.05, 189.9), (163.05, 182.75), (163.5, 182.3), (163.5, 181.3)])
# DI_10: s1 north, east lane y=183.0, NE into (174,181.3) from the south
P('/DI_10', [(164.25, Y0), (164.25, 189.9)], 0.2)
P('/DI_10', [(164.25, 189.9), (164.25, 183.0 + c), (164.25 + c, 183.0), (173.4, 183.0), (174.0, 182.4), (174.0, 181.3)])
# east lanes
lanes = [('/DI_9', 165.45, 191.3, 191.0), ('/DI_8', 166.65, 191.9, 195.45), ('/DI_7', 167.85, 192.5, 205.5), ('/DI_6', 169.05, 193.1, 207.5)]
dest = {'/DI_9': None, '/DI_8': 181.3, '/DI_7': 181.3, '/DI_6': 180.2}
for net, xs, yl, xp in lanes:
    pts = [(xs, Y0), (xs, yl + c), (xs + c, yl), (xp - c, yl), (xp, yl - c)]
    if net == '/DI_9':   # north at x=191, west along y=181.95 corridor, NW into (184.5,181.3)
        yc = 181.95
        pts += [(xp, yc + c), (xp - c, yc), (185.15, yc), (184.5, 181.3)]
    elif net == '/DI_8':  # stay clear of J37.S2 peg (x<=194.82): run at 195.45, jog into via
        pts += [(xp, 182.2), (195.0, 181.75), (195.0, 181.3)]
    elif net == '/DI_6':  # pass west of C100.1 (x>=208.3), NE over its top, north into via
        pts += [(xp, 184.6), (209.55, 182.55), (209.55, 180.2)]
    else:
        pts += [(xp, dest[net])]
    P(net, pts)
json.dump({'paths': paths, 'vias': [], 'refill': True}, open(sys.argv[1], 'w'), indent=0)
print('paths', len(paths))
