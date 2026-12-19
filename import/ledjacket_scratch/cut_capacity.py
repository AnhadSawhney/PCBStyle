"""Count how many w/c tracks can cross a cut segment on each layer. usage: cut_capacity.py geom.json"""
import json, sys
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import unary_union
G = json.load(open(sys.argv[1])); W, C, E = 0.2, 0.15, 0.3
CUTS = {'right neck (x 205-226 @y 78)': [(205, 78), (226, 78)], 'right band @y100': [(214, 100), (227, 100)],
        'right band @y125': [(213, 125), (227, 125)], 'left band @y100': [(66, 100), (82, 100)], 'left neck @y 82': [(66, 82.5), (82, 82.5)],
        'top band @x150 (y66-90)': [(150, 66), (150, 89)], 'top band @x100': [(100, 66), (100, 82)], 'top band @x205': [(205, 66), (205, 82)],
        'bottom corridor @x200': [(200, 128), (200, 157)], 'bottom corridor @x150': [(150, 128), (150, 157)], 'connector west @x171': [(171, 79), (171, 89)], 'connector east @x192': [(192, 79), (192, 89)]}
def obst(layer):
    o = [LineString([(e[0], e[1]), (e[2], e[3])]).buffer(E + W / 2) for e in G['edges']]
    o += [Point(v[0], v[1]).buffer(v[2] / 2 + C + W / 2) for v in G['vias']]
    o += [LineString([(t[1], t[2]), (t[3], t[4])]).buffer(t[5] / 2 + C + W / 2) for t in G['tracks'] if t[0] == layer]
    o += [Polygon(p[3]).buffer(C + W / 2) for p in G['pads'] if p[0] == layer or p[4] or p[1].endswith('.')]
    return unary_union(o)
for L in sys.argv[2].split(','):
    O = obst(L); out = []
    for k, seg in CUTS.items():
        free = LineString(seg).difference(O)
        geoms = getattr(free, 'geoms', [free])
        n = sum(int((g.length + 1e-9) // (W + C)) + 1 for g in geoms if g.length > 1e-6)
        out.append('%s: %d' % (k, n))
    print(L, '|', '; '.join(out))
