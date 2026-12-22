"""Glove support functions for gesture planning. Distances are millimetres.

The planner uses the same bind vertices and weights as the exported figure.
Small overlapping convex patches cover the phalanges. The independent
hand_check command tests the triangles of the baked file itself.
"""
from functools import lru_cache
from itertools import combinations
from math import sqrt

from hands import DIGITS
from kinematics import (
    BIND, OFFSET, TIPS, I, ZERO, add, clamp, cross, dot, inv, length, mul,
    qmul, rotate, sub,
)


def _affine(q, p):
    """Local scaled vertex + scaled weight -> an unscaled posed point."""
    x, y, z, w = q
    return (1-2*(y*y+z*z), 2*(x*y-z*w), 2*(x*z+y*w), p[0],
            2*(x*y+z*w), 1-2*(x*x+z*z), 2*(y*z-x*w), p[1],
            2*(x*z-y*w), 2*(y*z+x*w), 1-2*(x*x+y*y), p[2])


def _pose(matrices, vertex):
    a = b = c = 0.
    for i, x, y, z, w in vertex:
        m = matrices[i]
        a += m[0]*x + m[1]*y + m[2]*z + m[3]*w
        b += m[4]*x + m[5]*y + m[6]*z + m[7]*w
        c += m[8]*x + m[9]*y + m[10]*z + m[11]*w
    return a, b, c


def _along(point, chain):
    # Find the closest bind segment and a continuous coordinate along it.
    nearest = float("inf")
    for i, (a, b) in enumerate(zip(chain, chain[1:])):
        d = sub(b, a)
        t = clamp(dot(d, sub(point, a))/dot(d, d))
        delta = sub(sub(point, a), mul(d, t))
        distance = dot(delta, delta)
        if distance < nearest:
            nearest, place = distance, i+t
    return place


class Glove:
    def __init__(self, side):
        from figure import _Mesh, _arm
        mesh = _Mesh()
        mesh.sign = 1 if side == "Left" else -1
        _arm(mesh, side)
        hand, forearm = side+"Hand", side+"LowerArm"
        self.side = side
        self.names = {d: [side+d+str(j) for j in (1, 2, 3)] for d in DIGITS}
        bones = [hand, forearm]+[n for d in DIGITS for n in self.names[d]]
        index = {n: i for i, n in enumerate(bones)}
        self.offset = {n: mul(OFFSET[n], 1000.) for n in bones}
        chains = {d: [mul(BIND[n], 1000.) for n in names]+[mul(TIPS[names[-1]], 1000.)]
                  for d, names in self.names.items()}
        self.roots = {d: self.offset[ns[0]] for d, ns in self.names.items()}
        self.tips = {d: sub(chain[-1], chain[-2]) for d, chain in chains.items()}
        self.vertices = {d: [] for d in (*DIGITS, "Palm")}
        coords = {}
        for i, (p, weights) in enumerate(zip(mesh.p, mesh.w)):
            if p[1] >= 929 or any(n not in index for n in weights):
                continue
            row = []
            # A correction on the proximal joint moves the entire phalanx
            # as a rigid unit. Web vertices with a palm weight remain separate.
            groups = set()
            for n, weight in weights.items():
                if weight > 0.:
                    xyz = mul(sub(p, mul(BIND[n], 1000.)), weight)
                    row.append((index[n], *xyz, weight))
                    groups.add((index[n]-2)//3)
            part = DIGITS[min(groups)] if len(groups) == 1 and min(groups) >= 0 else "Palm"
            if part != "Palm":
                coords[i] = (part, len(self.vertices[part]), _along(p, chains[part]))
            self.vertices[part].append(tuple(row))
        self.groups = {d: [[] for _ in range(12)] for d in DIGITS}
        for triangles in mesh.faces:
            for face in triangles:
                if all(i in coords for i in face):
                    rows = [coords[i] for i in face]
                    part = rows[0][0]
                    if all(d == part for d, _, _ in rows):
                        group = min(11, int(sum(z for _, _, z in rows)*4/3))
                        self.groups[part][group].extend(j for _, j, _ in rows)
        for d in DIGITS:
            self.groups[d] = [tuple(sorted(set(g))) for g in self.groups[d] if g]

    def palette(self, rotations):
        hand = self.side+"Hand"
        lower = inv(rotations.get(hand, I))
        matrices = [_affine(I, ZERO), _affine(lower, rotate(lower, mul(self.offset[hand], -1.)))]
        centers = {}
        for digit, bones in self.names.items():
            path = []
            q, p = I, ZERO
            for bone in bones:
                p = add(p, rotate(q, self.offset[bone]))
                q = qmul(q, rotations[bone])
                matrices.append(_affine(q, p))
                path.append(p)
            path.append(add(p, rotate(q, self.tips[digit])))
            centers[digit] = path
        return matrices, centers

    def points(self, matrices, part):
        return [_pose(matrices, v) for v in self.vertices[part]]

    def support(self, matrices, axis, parts):
        """Maximum signed distance of each skinned part from the wrist plane."""
        a, b, c = axis
        rows = [tuple(a*m[i]+b*m[i+4]+c*m[i+8] for i in range(4)) for m in matrices]
        result = {}
        for part in parts:
            best = -float("inf")
            for vertex in self.vertices[part]:
                distance = 0.
                for j, x, y, z, w in vertex:
                    u, v, s, t = rows[j]
                    distance += u*x+v*y+s*z+t*w
                if distance > best:
                    best = distance
            result[part] = best
        return result

    def patches(self, points, part):
        return [Patch([points[i] for i in ids]) for ids in self.groups[part]]


@lru_cache(maxsize=2)
def glove(side):
    return Glove(side)


class Patch:
    """Convex hull of a short band of skinned rings."""
    __slots__ = ("points", "low", "high", "center")

    def __init__(self, points):
        self.points = points
        cols = tuple(zip(*points))
        self.low = tuple(map(min, cols))
        self.high = tuple(map(max, cols))
        self.center = mul(add(self.low, self.high), .5)

    def extreme(self, direction):
        a, b, c = direction
        best = -float("inf")
        for p in self.points:
            value = a*p[0]+b*p[1]+c*p[2]
            if value > best:
                best, point = value, p
        return point


def _closest(simplex):
    """Closest point to the origin and the face on which it lies."""
    best = float("inf")
    def offer(p, vertices):
        nonlocal best, result
        distance = dot(p, p)
        if distance < best:
            best, result = distance, (p, vertices)
    result = None
    for p in simplex:
        offer(p, [p])
    for a, b in combinations(simplex, 2):
        ab = sub(b, a)
        denominator = dot(ab, ab)
        if denominator > 1.e-20:
            t = -dot(a, ab)/denominator
            if 0. < t < 1.:
                offer(add(a, mul(ab, t)), [a, b])
    inside = len(simplex) == 4
    for a, b, c in combinations(simplex, 3):
        ab, ac = sub(b, a), sub(c, a)
        n = cross(ab, ac)
        n2 = dot(n, n)
        if n2 <= 1.e-20:
            inside = False
            continue
        height = dot(a, n)
        if inside:
            fourth = next((p for p in simplex if p is not a and p is not b and p is not c), a)
            inside = height*dot(sub(fourth, a), n) < 0.
        u = dot(cross(ac, a), n)/n2
        v = dot(cross(a, ab), n)/n2
        if u >= 0. and v >= 0. and u+v <= 1.:
            offer(mul(n, height/n2), [a, b, c])
    return (ZERO, []) if inside else result


def too_close(a, b, gap):
    """Bound a convex pair's separation with a small GJK simplex."""
    for i in range(3):
        if a.low[i] > b.high[i]+gap or b.low[i] > a.high[i]+gap:
            return False
    direction = sub(a.center, b.center)
    if length(direction) < 1.e-8:
        direction = (1., 0., 0.)
    simplex = []
    for _ in range(24):
        point = sub(a.extreme(mul(direction, -1.)), b.extreme(direction))
        norm = sqrt(dot(direction, direction))
        if dot(point, direction) > gap*norm:
            return False
        if point in simplex:
            return norm <= gap+1.e-6
        direction, simplex = _closest(simplex+[point])
        if dot(direction, direction) <= gap*gap+1.e-14:
            return True
    return True  # unresolved at the iteration limit, keep the safer trajectory


def touching(a, b, gap):
    return any(too_close(x, y, gap) for x in a for y in b)
