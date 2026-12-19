"""power.py — current-carrying sizing (IPC-2152 / IPC-2221), net classes, and a copper-neck check.

    ipc2221_width(I, dT=10, oz=1.0, layer='external') -> mm   (old IPC-2221: A=(I/(k dT^0.44))^(1/0.725), k=.048 ext/.024 int)
    ipc2152_width(I, dT=10, oz=1.0, layer='external') -> mm   (IPC-2152 baseline-chart fit, see below)
    recommend(I, dT, oz, layer, method='2152') -> {raw_mm, ladder_mm|None, zone:bool, min_neck_mm}
    ladder_up(w) -> next width of the style ladder >= w, or None if > 2.0 (=> use a zone)
    stackup_copper(B) -> {layer: thickness_mm};  net_class(net, B=None) -> class name or 'Default'
    load_currents(path) -> {pattern: amps};  current_for(net, currents) -> amps|None
    check_power(B, currents, temp_rise=10, method='2152') -> [finding dicts]
    cli(argv)  (`power --currents f.json board [--rise 10] [--json out]`);  cli_ipc2152(argv)

IPC-2152 estimate used (cross-section area, mil^2): the published fit  A = (117.555*dT^-0.913 + 1.15) * I^(0.84*dT^-0.018 + 1.159)
gives an I-exponent of 1.97 at 10 C, which over-predicts 3 A (2.5 mm) and 12 A (38 mm) vs the 2152 chart. We keep its dT coefficient
(1 A anchor) but use the chart-consistent exponent 1/0.725:   A = (117.555*dT^-0.913 + 1.15) * I^1.379     width = A / (1.378 mil * oz)
IPC-2152 does not distinguish internal/external for the baseline (internal layers in a board with planes are no worse than
external), so `layer` only changes the 2221 formula; ipc2152_width() returns the same for both unless method '2221'/'max'.
Sanity (1 oz, dT=10 C):  1 A -> 0.29 mm (2221: 0.30 mm ext / 0.78 mm int);  3 A -> 1.3 mm;  12 A -> 8.8 mm (zone).
Currents file: {"currents": {"+5V_ISH_LEDS": 12.0, "+48V*": 3.0}}  (glob patterns; exact name wins, then longest pattern;
a leading '/' of the net name is ignored when matching)."""
import fnmatch, json, os, sys, argparse, math
from . import board as _board

HERE = os.path.dirname(os.path.abspath(__file__))
LADDER = [0.15, 0.2, 0.25, 0.3, 0.35, 0.4, 0.45, 0.5, 0.6, 0.8, 1.0, 1.15, 1.25, 1.5, 2.0]
MIL = 0.0254
OZ_MM = 0.035


def ipc2221_width(current_a, temp_rise_c=10, copper_oz=1.0, layer='external', thickness_mm=None):
    k = 0.048 if layer == 'external' else 0.024
    A = (current_a / (k * temp_rise_c ** 0.44)) ** (1 / 0.725)          # mil^2
    t = (thickness_mm / MIL) if thickness_mm else 1.378 * copper_oz
    return A / t * MIL


def ipc2152_width(current_a, temp_rise_c=10, copper_oz=1.0, layer='external', thickness_mm=None):
    dT = temp_rise_c
    A = (117.555 * dT ** -0.913 + 1.15) * current_a ** (1 / 0.725)   # mil^2
    t = (thickness_mm / MIL) if thickness_mm else 1.378 * copper_oz
    return A / t * MIL


def ladder_up(w):
    for l in LADDER:
        if w <= l + 1e-9: return l
    return None


def recommend(current_a, temp_rise_c=10, copper_oz=1.0, layer='external', method='2152', thickness_mm=None):
    f2152 = ipc2152_width(current_a, temp_rise_c, copper_oz, layer, thickness_mm)
    f2221 = ipc2221_width(current_a, temp_rise_c, copper_oz, layer, thickness_mm)
    raw = {'2152': f2152, '2221': f2221, 'max': max(f2152, f2221)}[method]
    lad = ladder_up(raw)
    return {'current_a': current_a, 'raw_mm': round(raw, 3), 'ipc2152_mm': round(f2152, 3), 'ipc2221_mm': round(f2221, 3),
            'ladder_mm': lad, 'zone': lad is None, 'min_neck_mm': round(raw, 2)}


# ---------------------------------------------------------------- stackup / netclasses
def stackup_copper(B):
    """{copper layer: thickness mm} from setup/stackup, default 0.035 (1 oz) per layer."""
    out = {l: OZ_MM for l in B.cu}
    try:
        for s in B.raw[1:]:
            if isinstance(s, list) and s and s[0] == 'setup':
                for st in s[1:]:
                    if isinstance(st, list) and st and st[0] == 'stackup':
                        for l in st[1:]:
                            if isinstance(l, list) and l and l[0] == 'layer' and l[1] in out:
                                for p in l[2:]:
                                    if isinstance(p, list) and p and p[0] == 'thickness':
                                        out[l[1]] = float(p[1]); break
    except Exception:
        pass
    return out


def _load_json(p):
    try: return json.load(open(p))
    except Exception: return None


_STYLE = None
def _style():
    global _STYLE
    if _STYLE is None:
        _STYLE = _load_json(os.path.normpath(os.path.join(HERE, '..', '..', 'templates', 'netclasses.json'))) or {}
    return _STYLE


def _pro_path(B):
    p = os.path.splitext(B.path)[0] + '.kicad_pro'
    return p if os.path.exists(p) else None


def _patterns(B=None):
    pats = []
    if B is not None and _pro_path(B):
        pro = _load_json(_pro_path(B)) or {}
        ns = pro.get('net_settings', {})
        for x in ns.get('netclass_patterns', []): pats.append((x.get('pattern', ''), x.get('netclass', 'Default')))
        for net, cls in (ns.get('netclass_assignments') or {}).items():
            if isinstance(cls, list): cls = cls[0] if cls else 'Default'
            pats.append((net, cls))
    for x in _style().get('netclass_patterns', []): pats.append((x['pattern'], x['netclass']))
    return pats


def net_class(net, B=None):
    n = net.lstrip('/')
    for pat, cls in _patterns(B):
        if fnmatch.fnmatchcase(net, pat) or fnmatch.fnmatchcase(n, pat.lstrip('/')): return cls
    return 'Default'


def class_defs(B=None):
    d = {c['name']: c for c in _style().get('classes', [])}
    if B is not None and _pro_path(B):
        for c in (_load_json(_pro_path(B)) or {}).get('net_settings', {}).get('classes', []): d[c['name']] = {**d.get(c['name'], {}), **c}
    return d


def load_currents(path):
    j = json.load(open(path))
    return {k: float(v) for k, v in j.get('currents', j).items()}


def current_for(net, currents):
    n = net.lstrip('/')
    best = None
    for pat, amps in currents.items():
        p = pat.lstrip('/')
        if pat == net or p == n: return amps
        if fnmatch.fnmatchcase(net, pat) or fnmatch.fnmatchcase(n, p):
            if best is None or len(pat) > best[0]: best = (len(pat), amps)
    return best[1] if best else None


# ---------------------------------------------------------------- check
def _layer_kind(l): return 'external' if l in ('F.Cu', 'B.Cu') else 'internal'


def _zone_necks(B, net, layer, req_w, max_probe=None):
    """For fill geometry of `net` on `layer`, find terminal pairs (pads/vias of the net) that are joined in the fill but fall
    apart when the fill is opened by req_w. Returns list of dict(neck_mm, at, area_comp) (neck = widest opening that keeps them joined)."""
    from shapely.geometry import Polygon, Point
    from shapely.ops import unary_union
    polys = [Polygon(p).buffer(0) for z in B.zones if not z['keepout'] and z['net'] == net for p in z['fills'].get(layer, []) if len(p) >= 3]
    if not polys: return []
    G = unary_union(polys)
    terms = []
    for p in B.pads:
        if p['net'] == net and layer in p['layers']:
            pg = Polygon(p['poly']).buffer(0)
            if pg.intersects(G): terms.append(pg.intersection(G))
    for v in B.vias:
        if v['net'] == net and layer in v['layers']:
            pg = Point(v['at']).buffer(v['d'] / 2)
            if pg.intersects(G): terms.append(pg.intersection(G))
    out = []
    comps = list(G.geoms) if hasattr(G, 'geoms') else [G]
    for C in comps:
        T = [t for t in terms if t.intersects(C)]
        if len(T) < 2: continue
        def joined(w):
            O = C.buffer(-w / 2, 8).buffer(w / 2, 8) if w > 0 else C
            O = unary_union([O] + T)
            parts = list(O.geoms) if hasattr(O, 'geoms') else [O]
            if len(parts) == 1: return True, None
            # split between terminals: report centroid of the pair of nearest terminals in different parts
            lab = []
            for t in T:
                for i, pr in enumerate(parts):
                    if pr.intersects(t): lab.append(i); break
            return len(set(lab)) == 1, (T, lab, parts)
        ok, info = joined(req_w)
        if ok: continue
        lo, hi = 0.0, req_w
        for _ in range(7):
            mid = (lo + hi) / 2
            if joined(mid)[0]: lo = mid
            else: hi = mid
        T, lab, parts = joined(hi)[1]
        # location: point between two terminals of different parts that are closest
        best = None
        for i, a in enumerate(T):
            for j, b in enumerate(T):
                if lab[i] < lab[j]:
                    d = a.distance(b)
                    if best is None or d < best[0]: best = (d, a, b)
        if best:
            pa, pb = best[1].centroid, best[2].centroid
            at = [round((pa.x + pb.x) / 2, 2), round((pa.y + pb.y) / 2, 2)]
        else:
            at = [round(C.centroid.x, 2), round(C.centroid.y, 2)]
        out.append({'neck_mm': round(lo, 2), 'at': at})
    return out


def check_power(B, currents, temp_rise=10, method='2152', zones=True):
    """Findings per (net, layer): required width (IPC), actual narrowest track, zone necks. status PASS/FAIL/INFO."""
    cu = stackup_copper(B)
    res = []
    for net in sorted(B.nets):
        amps = current_for(net, currents)
        if amps is None: continue
        bylayer = {}
        for t in B.tracks:
            if t['net'] == net: bylayer.setdefault(t['layer'], []).append(t)
        layers = set(bylayer) | {l for z in B.zones if z['net'] == net and not z['keepout'] for l in z['fills']}
        for layer in sorted(layers, key=lambda l: B.cu.index(l) if l in B.cu else 99):
            thick = cu.get(layer, OZ_MM)
            rec = recommend(amps, temp_rise, 1.0, _layer_kind(layer), method, thickness_mm=thick)
            req = rec['ladder_mm'] if rec['ladder_mm'] else rec['min_neck_mm']
            f = {'net': net, 'layer': layer, 'amps': amps, 'class': net_class(net, B), 'required_mm': req, 'raw_mm': rec['raw_mm'],
                 'zone_recommended': rec['zone'], 'tracks': None, 'necks': []}
            ts = bylayer.get(layer, [])
            if ts:
                m = min(ts, key=lambda t: t['w'])
                f['tracks'] = {'n': len(ts), 'min_w': m['w'], 'at': [round((m['a'][0] + m['b'][0]) / 2, 2), round((m['a'][1] + m['b'][1]) / 2, 2)], 'uuid': m['uuid'],
                               'n_below': sum(1 for t in ts if t['w'] < rec['raw_mm'] - 1e-6)}
            status = 'PASS'
            if ts and f['tracks']['min_w'] < rec['raw_mm'] - 1e-6:
                # many short narrow stubs are normal at pads; flag as FAIL only if rated below need
                status = 'FAIL'
                f['tracks']['note'] = 'narrow track(s) < required %.2f mm%s' % (req, ' (carry as zone)' if rec['zone'] else '')
            if zones and any(z['net'] == net and z['fills'].get(layer) for z in B.zones if not z['keepout']):
                nk = _zone_necks(B, net, layer, rec['raw_mm'] if rec['zone'] else min(req, rec['raw_mm'] if rec['raw_mm'] > 0 else req))
                f['necks'] = nk
                if nk: status = 'FAIL'
            f['status'] = status
            res.append(f)
    return res


# ---------------------------------------------------------------- CLI
def cli_ipc2152(argv):
    ap = argparse.ArgumentParser(prog='ipc2152')
    ap.add_argument('--amps', type=float, required=True); ap.add_argument('--rise', type=float, default=10)
    ap.add_argument('--oz', type=float, default=1.0); ap.add_argument('--internal', action='store_true')
    ap.add_argument('--method', default='2152', choices=['2152', '2221', 'max'])
    a = ap.parse_args(argv)
    r = recommend(a.amps, a.rise, a.oz, 'internal' if a.internal else 'external', a.method)
    print(json.dumps(r)); return 0


def cli(argv):
    ap = argparse.ArgumentParser(prog='power')
    ap.add_argument('board'); ap.add_argument('--currents', required=True); ap.add_argument('--rise', type=float, default=10)
    ap.add_argument('--method', default='2152', choices=['2152', '2221', 'max']); ap.add_argument('--json'); ap.add_argument('--no-zones', action='store_true')
    a = ap.parse_args(argv)
    B = _board.load(a.board)
    fs = check_power(B, load_currents(a.currents), a.rise, a.method, zones=not a.no_zones)
    for f in fs:
        t = f['tracks']
        print('%-4s %-24s %-7s %5.1fA need %.2f mm' % (f['status'], f['net'], f['layer'], f['amps'], f['required_mm']) + (' ZONE' if f['zone_recommended'] else '') +
              ('  track min %.2f @%s (%d below)' % (t['min_w'], t['at'], t['n_below']) if t else '') +
              ''.join('  neck %.2f mm @%s' % (n['neck_mm'], n['at']) for n in f['necks']))
    if a.json: json.dump(fs, open(a.json, 'w'), indent=1)
    return 1 if any(f['status'] == 'FAIL' for f in fs) else 0


if __name__ == '__main__':
    sys.exit(cli(sys.argv[1:]))
