"""Copy the session's changes into a running pcbnew through the KiCad IPC API (KiCad 10, Preferences > Plugins > Enable KiCad API; pip install kicad-python).
One commit = one Ctrl+Z in pcbnew. Nothing is sent when the board in pcbnew differs from what the session started from at any touched object."""
import math, os
from . import io as bio
NM = 1_000_000


def _nm(v): return int(round(v * NM))


def connect(path, socket=None):
    try: from kipy import KiCad
    except ImportError: raise RuntimeError('pip install kicad-python (the KiCad IPC client) first')
    try: k = KiCad(socket_path=socket, timeout_ms=60000); b = k.get_board()
    except Exception as e: raise RuntimeError('no pcbnew to talk to: %s. Open the board in pcbnew and switch on Preferences > Plugins > Enable KiCad API' % e)
    if os.path.basename(b.name) != os.path.basename(path): raise RuntimeError('pcbnew has %s open, not %s' % (b.name, os.path.basename(path)))
    return k, b


def _silk(y, vec, lay, BoardText, BoardSegment, Angle):
    if y.d['gt'] == 'text':
        o = BoardText(); o.value = y.d['text']; o.position = vec(y.d['at']); o.layer = lay(y.layers[0]); a = o.attributes; a.size = vec((y.d['size'], y.d['size'])); a.stroke_width = _nm(y.d['thick']); a.angle = y.d['rot']; a.mirrored = y.layers[0][0] == 'B'; a.multiline = '\n' in y.d['text']
        from kipy.proto.common.types import HorizontalAlignment as H, VerticalAlignment as W
        a.horizontal_alignment = H.Value('HA_CENTER'); a.vertical_alignment = W.Value('VA_CENTER'); return o
    if y.d['gt'] == 'line' and 'a' in y.d:
        o = BoardSegment(); o.start, o.end, o.layer = vec(y.d['a']), vec(y.d['b']), lay(y.layers[0]); o.attributes.stroke.width = _nm(y.d['w']); return o
    return None                                                               # arcs and polygons of the original board are never edited here


def push(S, socket=None, dry=False, refill=True, save=False):
    from kipy.board_types import Track, Via, Zone, BoardText, BoardSegment
    from kipy.geometry import Vector2, Angle, PolygonWithHoles, PolyLine, PolyLineNode
    from kipy.proto.board import board_types_pb2 as pb
    from kipy.proto.common.types import KIID
    k, b = connect(S.path, socket); layer = {}
    from kipy.util.board_layer import layer_from_canonical_name as lay
    bio.freevias(S.B); vec = lambda p: Vector2.from_xy(_nm(p[0]), _nm(p[1])); nets = {n.name: n for n in b.get_nets()}; ID = lambda u: KIID(value=u)
    close = lambda v, p: abs(v.x - _nm(p[0])) < 1500 and abs(v.y - _nm(p[1])) < 1500
    old, new = S.B.text_state, S.B.items; diff = []
    for i in set(old) | set(new):
        x, y = old.get(i), new.get(i)
        if x is y or (x or y).k in 'PK' or (x and y and x.k == 'Z' and bio.zkey(x) == bio.zkey(y)) or (x or y).d.get('teardrop'): continue
        diff.append((x, y))
    fps = [(S.B.fp_state[r], f) for r, f in S.B.fps.items() if S.B.fp_state.get(r) is not f]
    if not diff and not fps: return 'nothing to push'
    live = {i.id.value: i for i in list(b.get_tracks()) + list(b.get_vias()) + list(b.get_zones()) + list(b.get_text()) + list(b.get_shapes())}; lf = {f.id.value: f for f in b.get_footprints()}; clash = []

    def same(x):
        """does the live object still look like the one this session started from?"""
        l = live.get(x.uuid)
        if l is None: return False
        if x.k == 'T': return l.net.name == x.net and (close(l.start, x.d['a']) and close(l.end, x.d['b']) or close(l.start, x.d['b']) and close(l.end, x.d['a'])) and abs(l.width - _nm(x.d['w'])) < 1500
        if x.k == 'V': return l.net.name == x.net and close(l.position, x.d['at'])
        if x.k == 'Z': return (l.net.name if l.net else '') == x.net and l.priority == x.d['prio'] and len(l.outline.outline) == len(x.d['outline'])
        return True
    for x, y in diff:
        if x is not None and not same(x): clash.append('%s %s' % (x.id, x.net))
    for f, g in fps:
        l = lf.get(f.uuid)
        if l is None or not close(l.position, (f.x, f.y)): clash.append(f.ref)
    if clash: raise RuntimeError('the board in pcbnew was changed at objects this session also changed: %s. Save it there, reopen the session and redo' % ', '.join(clash[:8]))

    def fill_in(y, o):
        if y.k == 'T': o.start, o.end, o.width, o.layer, o.net = vec(y.d['a']), vec(y.d['b']), _nm(y.d['w']), lay(y.layers[0]), nets[y.net]
        elif y.k == 'V': o.position, o.net = vec(y.d['at']), nets[y.net]; o.diameter, o.drill_diameter = _nm(y.d['dia']), _nm(y.d['drill']); o.is_free = bool(y.d.get('free'))
        elif y.k == 'Z':
            P = PolygonWithHoles()
            for q in y.d['outline']: P.outline.append(PolyLineNode.from_point(vec(q)))
            for h in y.d['holes']:
                H = PolyLine(); [H.append(PolyLineNode.from_point(vec(q))) for q in h]; H.closed = True; P.add_hole(H)
            P.outline.closed = True; o.outline = P; o.layers = [lay(l) for l in y.layers]; o.priority = y.d['prio']; o.name = y.d['name'] or ''; c = o.proto.copper_settings
            if y.net: o.net = nets[y.net]
            c.clearance.value_nm = _nm(y.d['clr']); c.min_thickness.value_nm = _nm(y.d['minw']); c.connection.zone_connection = {'yes': pb.ZCS_FULL, 'no': pb.ZCS_NONE, 'thru_hole_only': pb.ZCS_PTH_THERMAL}.get(y.d['connect'], pb.ZCS_THERMAL)
            c.corner_smoothing = {'fillet': pb.ZCSM_FILLET, 'chamfer': pb.ZCSM_CHAMFER}.get(y.d['smooth'], pb.ZCSM_NONE); c.corner_radius.value_nm = _nm(y.d['radius'] or 0); c.island_mode = {0: pb.IRM_ALWAYS, 1: pb.IRM_NEVER, 2: pb.IRM_AREA}.get(y.d['island'] or 0, pb.IRM_ALWAYS)
        return o
    make = []; upd = []; rm = []; skipped = []
    for x, y in diff:
        i = x or y
        if i.k == 'G' and y is not None:
            o = _silk(y, vec, lay, BoardText, BoardSegment, Angle)
            if o is None: skipped.append(y.id); continue
            if x is not None: rm.append(ID(x.uuid))
            else: o.proto.id.value = y.uuid
            make.append(o); continue
        if y is None: rm.append(ID(x.uuid)); continue
        if x is not None: upd.append(fill_in(y, live[x.uuid])); continue
        o = {'T': Track, 'V': Via, 'Z': Zone}[y.k]()
        if y.k == 'V': o.type = pb.VT_THROUGH
        if y.k == 'Z': o.type = pb.ZT_COPPER
        o.proto.id.value = y.uuid; make.append(fill_in(y, o))
    for f, g in fps:
        o = lf[f.uuid]; o.position = vec((g.x, g.y))
        if abs((g.rot - f.rot) % 360) > 1e-6: o.orientation = Angle.from_degrees(((g.rot + 180) % 360) - 180)
        upd.append(o)
    txt = '+%d ~%d -%d objects%s' % (len(make), len(upd), len(rm), ', not sent: ' + ' '.join(skipped) if skipped else '')
    if dry: return 'would push ' + txt
    c = b.begin_commit()
    try:
        if rm: b.remove_items_by_id(rm)
        if upd: b.update_items(upd)
        got = b.create_items(make) if make else []
        if len(got) != len(make): raise RuntimeError('pcbnew created %d of %d objects' % (len(got), len(make)))
        b.push_commit(c, 'pcbdesk: ' + (S.hist[-1][1] if len(S.hist) == 1 and S.hist[-1][1] else '%d edits' % len(S.hist)))
    except Exception: b.drop_commit(c); raise
    if refill and any((x or y).k in 'TVZ' for x, y in diff) or refill and fps: b.refill_zones()
    # read back
    k, b = connect(S.path, socket)
    live = {i.id.value: i for i in list(b.get_tracks()) + list(b.get_vias()) + list(b.get_zones())}; bad = [(x or y).id for x, y in diff if (x or y).k in 'TVZ' and (y is None and x.uuid in live or y is not None and not same(y))]
    S.B.text_state = dict(S.B.items); S.B.fp_state = dict(S.B.fps); S.pushed = True
    if save and not bad: b.save()
    return 'pushed %s into pcbnew as one undo step (the zone refill is a second one); %s. %s' % (txt, 'read back identical' if not bad else 'READ-BACK DIFFERS at ' + ' '.join(bad[:10]), 'Saved there' if save and not bad else 'Not saved yet: Ctrl+S in pcbnew')
