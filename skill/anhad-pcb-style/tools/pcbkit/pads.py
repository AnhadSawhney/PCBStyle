"""pads.py — group a footprint's pads into rows and classify the package.

    rows = pad_rows(B, ref)     -> list of row dicts (see below), sorted N,E,S,W then by offset
    classify(B, ref)            -> 'qfn'|'dfn'|'lqfp'|'sop'|'connector-row'|'passive'|'other'
    ep_pad(B, ref)              -> exposed-pad dict or None
Row dict: {ref, side 'N|E|S|W|Dxxx', normal (nx,ny) outward from footprint centre, tangent (tx,ty)=(-ny,nx),
           offset (pad-centre coordinate along normal), pads [pad dicts sorted along tangent], u [tangent coords],
           n, pitch (median spacing, None if n<2), width (pad size across pitch), length (pad size along the normal),
           toe (coordinate along normal of the outer pad end)}
Coordinates are KiCad (y down); N = normal (0,-1)."""
import math, statistics, argparse, json, sys
from . import board


def pad_axes(p):
    """Return (long_axis_unit_vec, long, short) from pad size & rotation."""
    ax = board.rot(1, 0, p['rot']); ay = board.rot(0, 1, p['rot'])
    if p['sx'] >= p['sy']:
        return ax, p['sx'], p['sy']
    return ay, p['sy'], p['sx']


def outer_layer(p):
    for l in ('F.Cu', 'B.Cu'):
        if l in p['layers']:
            return l
    return p['layers'][0]


def _area(p):
    return p['sx'] * p['sy']


def ep_pad(B, ref):
    ps = [p for p in B.fp(ref) if p['type'] != 'np_thru_hole']
    if len(ps) < 3:
        return None
    ps_sorted = sorted(ps, key=_area, reverse=True)
    big = ps_sorted[0]
    rest = [p for p in ps if p is not big]
    med = statistics.median(_area(p) for p in rest) or 1e-9
    if _area(big) < 3 * med:
        return None
    cx = sum(p['x'] for p in ps) / len(ps); cy = sum(p['y'] for p in ps) / len(ps)
    xs = [p['x'] for p in ps]; ys = [p['y'] for p in ps]
    mx, my = (max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2
    # exposed pad sits (nearly) at the middle of the pad bbox and is surrounded by smaller pads
    if math.hypot(big['x'] - mx, big['y'] - my) > 0.35 * max(max(xs) - min(xs), max(ys) - min(ys), 1e-6):
        return None
    return big


def _snap_normal(v):
    n = math.hypot(*v)
    v = (v[0] / n, v[1] / n)
    for d in range(8):
        a = math.radians(45 * d)
        c = (math.cos(a), math.sin(a))
        if v[0] * c[0] + v[1] * c[1] > 0.995:
            return (round(c[0], 6) + 0.0, round(c[1], 6) + 0.0)
    return (round(v[0], 5), round(v[1], 5))


def _side(n):
    t = {(0.0, -1.0): 'N', (1.0, 0.0): 'E', (0.0, 1.0): 'S', (-1.0, 0.0): 'W'}
    for k, v in t.items():
        if abs(n[0] - k[0]) < 1e-3 and abs(n[1] - k[1]) < 1e-3:
            return v
    return 'D%d' % round(math.degrees(math.atan2(n[1], n[0])) % 360)


def pad_rows(B, ref, aspect=1.3):
    """Group the elongated signal pads of footprint `ref` into rows. Squarish pads are returned in row-less
    fashion via `loose_pads(B, ref)`."""
    ep = ep_pad(B, ref)
    ps = [p for p in B.fp(ref) if p is not ep and p['type'] != 'np_thru_hole' and p['shape'] != 'circle' or
          (p['ref'] == ref and p is not ep and p['shape'] == 'circle' and p['type'] != 'np_thru_hole' and p['sx'] != p['sy'])]
    elong = []
    for p in ps:
        ax, L, S = pad_axes(p)
        if S > 0 and L / S >= aspect:
            elong.append((p, ax))
    if not elong:
        return []
    cx = sum(p['x'] for p, _ in elong) / len(elong); cy = sum(p['y'] for p, _ in elong) / len(elong)
    groups = {}
    for p, ax in elong:
        s = (p['x'] - cx) * ax[0] + (p['y'] - cy) * ax[1]
        a = ax if s >= 0 else (-ax[0], -ax[1])
        n = _snap_normal(a)
        groups.setdefault(n, []).append(p)
    rows = []
    for n, pl in groups.items():
        t = (-n[1], n[0])
        pl = sorted(pl, key=lambda p: round(p['x'] * n[0] + p['y'] * n[1], 6))
        clusters = []
        for p in pl:
            off = p['x'] * n[0] + p['y'] * n[1]
            if clusters and abs(off - clusters[-1][0]) < 0.06:
                clusters[-1][1].append(p)
            else:
                clusters.append([off, [p]])
        for off, cp in clusters:
            cp = sorted(cp, key=lambda p: p['x'] * t[0] + p['y'] * t[1])
            u = [p['x'] * t[0] + p['y'] * t[1] for p in cp]
            pitch = statistics.median([b - a for a, b in zip(u, u[1:])]) if len(u) > 1 else None
            ax, L, S = pad_axes(cp[0])
            rows.append({'ref': ref, 'side': _side(n), 'normal': n, 'tangent': t, 'offset': off, 'pads': cp, 'u': u,
                         'n': len(cp), 'pitch': pitch, 'width': S, 'length': L, 'toe': off + L / 2})
    order = {'N': 0, 'E': 1, 'S': 2, 'W': 3}
    rows.sort(key=lambda r: (order.get(r['side'], 9), r['offset']))
    return rows


def classify(B, ref):
    lib = next((f['lib'] for f in B.footprints if f['ref'] == ref), '').upper()
    allp = [p for p in B.fp(ref) if p['type'] != 'np_thru_hole']
    rows = pad_rows(B, ref)
    nsig = len([p for p in allp if p is not ep_pad(B, ref)])
    if nsig <= 3 and not rows:
        return 'passive'
    if nsig <= 3:
        return 'passive'
    sides = {r['side'] for r in rows}
    if 'QFP' in lib and len(rows) >= 4:
        return 'lqfp'
    if len(rows) >= 4:
        return 'qfn' if any(k in lib for k in ('QFN', 'LGA', 'SON')) or True else 'other'
    if len(rows) == 2 and rows[0]['normal'][0] == -rows[1]['normal'][0] and rows[0]['normal'][1] == -rows[1]['normal'][1]:
        r0, r1 = rows
        pt = r0['pitch'] or 9
        if any(k in lib for k in ('DFN', 'SON', 'WSON')):
            return 'dfn'
        if any(k in lib for k in ('SOIC', 'SSOP', 'TSSOP', 'SOP', 'SO-', 'MSOP', 'SOT')):
            return 'sop'
        facing = (r0['offset'] - r1['offset']) * (r0['normal'][0] * 1 + r0['normal'][1] * 1) > 0
        if (pt <= 0.8 and r0['n'] >= 10) or 'CONN' in lib or 'SAMTEC' in lib:
            return 'connector-row'
        return 'dfn' if pt <= 0.8 and r0['n'] <= 8 and ep_pad(B, ref) else 'sop'
    if len(rows) >= 1 and rows[0]['n'] >= 4:
        return 'connector-row'
    return 'other'


def _row_summary(r):
    return {'side': r['side'], 'normal': list(r['normal']), 'n': r['n'], 'pitch': r['pitch'], 'width': round(r['width'], 4),
            'length': round(r['length'], 4), 'offset': round(r['offset'], 4), 'pads': [p['num'] for p in r['pads']],
            'u': [round(x, 4) for x in r['u']]}


def cli(argv=None):
    ap = argparse.ArgumentParser(prog='pcbtool pads', description='list pad rows + package class of a footprint')
    ap.add_argument('pcb'); ap.add_argument('ref'); ap.add_argument('--out')
    a = ap.parse_args(argv)
    B = board.load(a.pcb)
    ep = ep_pad(B, a.ref)
    res = {'ref': a.ref, 'class': classify(B, a.ref), 'ep': ep['num'] if ep else None, 'rows': [_row_summary(r) for r in pad_rows(B, a.ref)]}
    s = json.dumps(res, indent=1)
    if a.out: open(a.out, 'w').write(s)
    else: print(s)
    return res


if __name__ == '__main__':
    cli(sys.argv[1:])
