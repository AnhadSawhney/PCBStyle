"""Octilinear geometry helpers shared by every pcbdesk module (mm, KiCad y-down)."""
import math

T22 = math.tan(math.radians(22.5))
R4 = 4


def rot(px, py, deg):
    a = math.radians(deg); c, s = math.cos(a), math.sin(a)
    return (px * c + py * s, -px * s + py * c)


def rnd(p): return (round(float(p[0]), R4) + 0.0, round(float(p[1]), R4) + 0.0)
def key(p): return (round(p[0], 3), round(p[1], 3))
def dist(a, b): return math.hypot(a[0] - b[0], a[1] - b[1])


def unit(a, b):
    d = dist(a, b)
    return ((b[0] - a[0]) / d, (b[1] - a[1]) / d) if d > 1e-9 else (0.0, 0.0)


def is_octi(a, b, tol=2e-3):
    dx, dy = abs(a[0] - b[0]), abs(a[1] - b[1])
    return dx < tol or dy < tol or abs(dx - dy) < tol


def dir8(v):
    """nearest of the 8 compass directions as a unit vector"""
    a = math.radians(round(math.degrees(math.atan2(v[1], v[0])) / 45) * 45)
    return (round(math.cos(a), 12), round(math.sin(a), 12))


def turn(a, b, c):
    """turn angle in degrees at b (0 = straight on)"""
    u, v = unit(a, b), unit(b, c)
    if u == (0.0, 0.0) or v == (0.0, 0.0): return 0.0
    return abs(math.degrees(math.atan2(u[0] * v[1] - u[1] * v[0], u[0] * v[0] + u[1] * v[1])))


def isect(p, d, q, e):
    """intersection of line p+s*d with q+t*e, or None if parallel"""
    den = d[0] * e[1] - d[1] * e[0]
    if abs(den) < 1e-9: return None
    s = ((q[0] - p[0]) * e[1] - (q[1] - p[1]) * e[0]) / den
    return (p[0] + s * d[0], p[1] + s * d[1])


def join(a, b, diag_first=None, d0=None):
    """octilinear a->b with at most one bend. d0 = wanted leaving direction picks which leg comes first."""
    dx, dy = b[0] - a[0], b[1] - a[1]; ax, ay = abs(dx), abs(dy)
    if ax < 1e-6 or ay < 1e-6 or abs(ax - ay) < 1e-4: return [tuple(a), tuple(b)]
    m = min(ax, ay); sx, sy = math.copysign(1, dx), math.copysign(1, dy)
    A = (a[0] + sx * m, a[1] + sy * m)                                        # diagonal first
    B = (b[0] - sx * m, b[1] - sy * m)                                        # straight first
    if diag_first is None:
        diag_first = False
        if d0 is not None:
            diag_first = unit(a, A)[0] * d0[0] + unit(a, A)[1] * d0[1] > unit(a, B)[0] * d0[0] + unit(a, B)[1] * d0[1]
    return [tuple(a), A if diag_first else B, tuple(b)]


def clean(pts, eps=1e-4):
    """drop repeats and collinear vertices"""
    out = []
    for p in pts:
        if not out or dist(out[-1], p) > eps: out.append((float(p[0]), float(p[1])))
    i = 1
    while i < len(out) - 1:
        if turn(out[i - 1], out[i], out[i + 1]) < 0.05: del out[i]
        else: i += 1
    return out


def chamfer90(pts, leg=0.5, stub=0.3, closed=False):
    """replace every 90 degree corner by two 45s; legs shrink to fit, `stub` mm stays straight at both path ends"""
    P = clean(pts)
    if closed and dist(P[0], P[-1]) < 1e-6: P = P[:-1]
    n = len(P); out = []
    for i, p in enumerate(P):
        if not closed and i in (0, n - 1): out.append(p); continue
        a, b = P[i - 1], P[(i + 1) % n]
        t = turn(a, p, b)
        if abs(t - 90) > 1:
            out.append(p); continue
        la = dist(a, p) * (0.5 if closed or i - 1 > 0 else 1) - (stub if not closed and i - 1 == 0 else 0)
        lb = dist(p, b) * (0.5 if closed or i + 1 < n - 1 else 1) - (stub if not closed and i + 1 == n - 1 else 0)
        l = min(leg, la, lb)
        if l < 0.02: out.append(p); continue
        u, v = unit(p, a), unit(p, b)
        out += [(p[0] + u[0] * l, p[1] + u[1] * l), (p[0] + v[0] * l, p[1] + v[1] * l)]
    return out if closed else clean(out)


def complete(pts, leg=0.5, stub=0.3):
    """sparse way points -> octilinear path with 45 degree corners (R1)"""
    P = [tuple(p) for p in pts]; n = len(P) - 1; H = [dir8((b[0] - a[0], b[1] - a[1])) for a, b in zip(P, P[1:])]; off = [abs((b[0] - a[0]) * h[1] - (b[1] - a[1]) * h[0]) for a, b, h in zip(P, P[1:], H)]
    if n > 1 and max(off) < .05:                                              # typed points a few microns off the pads: keep the headings, slide the corners
        A = P[:n - 1] + [P[n]] if n > 1 else P; Q = [P[0]]
        for k in range(1, n):
            x = isect(A[k - 1] if k > 1 else P[0], H[k - 1], P[n] if k == n - 1 else P[k], H[k]); Q.append(x if x is not None and dist(x, P[k]) < .2 else P[k])
        pts = Q + [P[n]]
    out = [tuple(pts[0])]
    for k, q in enumerate(pts[1:]):
        d0 = unit(out[-2], out[-1]) if len(out) > 1 else None
        out += join(out[-1], q, d0=d0)[1:]
    return [rnd(p) for p in chamfer90(out, leg, stub)]


def length(pts): return sum(dist(a, b) for a, b in zip(pts, pts[1:]))


def offset(pts, o):
    """parallel copy of an octilinear polyline at signed offset o (+ = left of travel on screen); None if a leg collapses.
    Vertex shift per 45 degree bend is o*tan(22.5) = the pitch-preserving stagger (R4)."""
    P = clean(pts); D = [unit(a, b) for a, b in zip(P, P[1:])]
    N = [(d[1], -d[0]) for d in D]
    out = [(P[0][0] + N[0][0] * o, P[0][1] + N[0][1] * o)]
    for i in range(1, len(P) - 1):
        k = o / (1 + N[i - 1][0] * N[i][0] + N[i - 1][1] * N[i][1])
        out.append((P[i][0] + (N[i - 1][0] + N[i][0]) * k, P[i][1] + (N[i - 1][1] + N[i][1]) * k))
    out.append((P[-1][0] + N[-1][0] * o, P[-1][1] + N[-1][1] * o))
    for d, a, b in zip(D, out, out[1:]):
        if (b[0] - a[0]) * d[0] + (b[1] - a[1]) * d[1] < 1e-4: return None
    return out
