"""Aero, an original procedural sports mannequin for Motion Forge.

The profile dimensions below are in millimetres. build() returns metres and
right-handed Y-up glTF coordinates, with the athlete facing positive Z.
Surfaces keep shared normals across seams in the compression suit. The skin
is split by material only after all of the smooth normals have been computed.
"""
from math import cos, sin, sqrt, exp, pi, tau


INK, SUIT, PANEL, BONE, GOLD, GLASS, ICE, TITAN = range(8)
_SWATCHES = [
    # name, sRGB, metallic, roughness
    ("Carbon",     "#111B29", 0.06, 0.60),
    ("Midnight",   "#223752", 0.03, 0.59),
    ("North sea",  "#346078", 0.10, 0.45),
    ("Porcelain",  "#E3EAE6", 0.07, 0.36),
    ("Marigold",   "#FF671C", 0.08, 0.37),
    ("Faceplate",  "#104760", 0.61, 0.18),
    ("Glacier",    "#8BFCF4", 0.05, 0.22),
    ("Titanium",   "#8CA1AD", 0.45, 0.36),
]


def _ease(low, high, value):
    a = max(0.0, min(1.0, (value-low)/(high-low)))
    return a*a*(3-2*a)


def _mix(a, b, t):
    return a + t*(b-a)


def _blend(a, b, t):
    if t < 0.0001:
        return {a: 1.0}
    if t > 0.9999:
        return {b: 1.0}
    return {a: 1-t, b: t}


def _sub(a, b):
    return a[0]-b[0], a[1]-b[1], a[2]-b[2]


def _cross(a, b):
    return (a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2], a[0]*b[1]-a[1]*b[0])


def _unit(a):
    k = 1/sqrt(a[0]*a[0]+a[1]*a[1]+a[2]*a[2])
    return a[0]*k, a[1]*k, a[2]*k


def _weighted(a, b, t):
    return tuple(_mix(x, y, t) for x, y in zip(a, b))


def _signed(x, p):
    return x**p if x >= 0 else -((-x)**p)


class _Mesh:
    """Construct connected ring strips and share normals between panels."""

    def __init__(self):
        self.p = []
        self.w = []
        self.n = []
        self.faces = [[] for _ in _SWATCHES]
        self.sign = 1

    def point(self, xyz, skin):
        x, y, z = xyz
        w = {skin: 1.0} if isinstance(skin, str) else skin(*xyz) if callable(skin) else skin
        self.p.append((self.sign*x, y, z))
        self.w.append(w)
        self.n.append([0.0, 0.0, 0.0])
        return len(self.p)-1

    def face(self, color, a, b, c, d=None):
        # Weight by the square root of the face area. This keeps small bevels
        # legible without alternating highlights from the triangle diagonals.
        p = self.p
        if self.sign < 0:
            a, c = c, a
        n = _cross(_sub(p[c], p[a]), _sub(p[d if d is not None else a], p[b]))
        factor = (n[0]*n[0]+n[1]*n[1]+n[2]*n[2])**(-.25)
        for i in ((a, b, c) if d is None else (a, b, c, d)):
            v = self.n[i]
            v[0] += factor*n[0]
            v[1] += factor*n[1]
            v[2] += factor*n[2]
        self.faces[color].append((a, b, c))
        if d is not None:
            self.faces[color].append((a, c, d))

    def bridge(self, a, b, color, row=0):
        for i in range(len(a)):
            j = (i+1) % len(a)
            c = color(row, i) if callable(color) else color
            self.face(c, a[i], a[j], b[j], b[i])

    def cap(self, ring, color, first=False):
        pts = [self.p[i] for i in ring]
        x, y, z = (sum(a)/len(ring) for a in zip(*pts))
        # End surfaces here are small and within a single skin region.
        i = self.point((self.sign*x, y, z), self.w[ring[0]])
        for j in range(len(ring)):
            a, b = ring[j-1], ring[j]
            if first:
                a, b = b, a
            self.face(color, a, b, i)

    def strip(self, rings, color, ends=True):
        for j in range(len(rings)-1):
            self.bridge(rings[j], rings[j+1], color, j)
        if ends:
            self.cap(rings[0], color(0, 0) if callable(color) else color, True)
            self.cap(rings[-1], color(len(rings)-2, 0) if callable(color) else color)
        return rings

    def vertical(self, sections, count, skin, color, warp=None, ends=True):
        """Rows descend from crown to ground, starting at centre back.

        A row describes elevation, lateral and forward offsets, half-width,
        then radii to the front and back and an optional superellipse exponent.
        """
        rings = []
        for j, (y, x, z, width, front, back, *exp) in enumerate(sections):
            ring = []
            for i in range(count):
                angle = tau*i/count
                u, v = sin(angle), -cos(angle)
                if exp:
                    u, v = _signed(u, exp[0]), _signed(v, exp[0])
                pt = (x+width*u, y, z+v*(front if v > 0 else back))
                if warp:
                    pt = warp(j, i, u, v, *pt)
                ring.append(self.point(pt, skin))
            rings.append(ring)
        return self.strip(rings, color, ends)

    def pipe(self, path, width, skin, color, count=8, guide=(1, 0, 0)):
        """Small moulded seams, curved laces, fingers and other swept forms."""
        rings = []
        for j, point in enumerate(path):
            axis = _unit(_sub(path[min(len(path)-1, j+1)], path[max(0, j-1)]))
            v = _unit(_cross(axis, guide))
            u = _cross(v, axis)
            radius = width[j] if isinstance(width, (list, tuple)) else width
            rx, ry = radius if isinstance(radius, tuple) else (radius, radius)
            ring = []
            for i in range(count):
                a = tau*i/count
                x, y = rx*cos(a), ry*sin(a)
                xyz = tuple(point[k]+u[k]*x+v[k]*y for k in range(3))
                ring.append(self.point(xyz, skin))
            rings.append(ring)
        return self.strip(rings, color)

    def relief(self, surface, path, halfwidth, color, lift=1.5, across=False):
        """Emboss a ribbon along an existing ring surface in its index space.

        Barycentric interpolation keeps the strip on the correct side of the
        triangle's diagonal. Transfer the underlying skin as well as position.
        """
        def place(i, j, height):
            col, row = int(i), int(j)
            u, v = i-col, j-row
            a, b = surface[row], surface[row+1]
            i0, i1 = col % len(a), (col+1) % len(a)
            if u >= v:
                weights = ((a[i0], 1-u), (a[i1], u-v), (b[i1], v))
            else:
                weights = ((a[i0], 1-v), (b[i1], u), (b[i0], v-u))
            pa, pb, pc = (self.p[i] for i, t in weights)
            normal = _unit(_cross(_sub(pb, pa), _sub(pc, pa)))
            pos = [self.sign*height*d for d in normal]
            skin = {}
            for idx, w in weights:
                if w <= 0:
                    continue
                for k, value in enumerate(self.p[idx]):
                    pos[k] += w*value
                for joint, influence in self.w[idx].items():
                    skin[joint] = skin.get(joint, 0)+w*influence
            pos[0] *= self.sign
            return self.point(pos, skin)

        rings = []
        for i, j in path:
            ring = [place(i, j-u*halfwidth, lift*r) if across else place(i+u*halfwidth, j, lift*r)
                    for u, r in ((-.88, 1), (.88, 1), (1, .7), (1, -1), (-1, -1), (-1, .7))]
            rings.append(ring)
        return self.strip(rings, color)

    def result(self):
        positions = [(x*0.001, y*0.001, z*0.001) for x, y, z in self.p]
        normals = [_unit(v) for v in self.n]
        materials, primitives = [], []
        for k, faces in enumerate(self.faces):
            if not faces:
                continue
            name, rgb, metallic, roughness = _SWATCHES[k]
            mapping = {}
            indices = []
            for tri in faces:
                indices.append(tuple(mapping.setdefault(i, len(mapping)) for i in tri))
            primitives.append(dict(
                material=len(materials),
                positions=[positions[i] for i in mapping],
                normals=[normals[i] for i in mapping],
                weights=[self.w[i] for i in mapping],
                triangles=indices,
            ))
            materials.append(dict(name=name, color=rgb, metallic=metallic, roughness=roughness))
        return materials, primitives


def _hip(x, y, z, side):
    """Interpolate thighs across the gusset without a centre-line tear."""
    spread = 46*_ease(0, 100, z)
    t = _ease(1092, max(748, 787-spread), y)
    width = max(1, 61*_ease(751, 871, y))
    other = "Right" if side == "Left" else "Left"
    toward = _ease(-width, width, abs(x))
    spine = _ease(1000, 1110, y)
    w = {
        "Hips": (1-t)*(1-spine),
        "Spine": (1-t)*spine,
        side+"UpperLeg": t*toward,
        other+"UpperLeg": t*(1-toward),
    }
    return {joint: a for joint, a in w.items() if a > 0}


def _trunk(x, y, z):
    lateral = "Left" if x >= 0 else "Right"
    if y > 1410:
        collar = _ease(1490, 1550, y)
        arm = _ease(60, 190, abs(x)) * _ease(1410, 1475, y)
        t = 0.22*_ease(140, 205, abs(x))
        w = {
            "Neck": collar*(1-arm),
            "UpperChest": (1-collar)*(1-arm),
            lateral+"Shoulder": arm*(1-t),
            lateral+"UpperArm": arm*t,
        }
        return {joint: a for joint, a in w.items() if a > 0}
    if y >= 1255:
        return _blend("Chest", "UpperChest", _ease(1255, 1410, y))
    if y >= 1110:
        return _blend("Spine", "Chest", _ease(1110, 1255, y))
    return _hip(x, y, z, lateral)


def _body(mesh):
    torso = [
        (1538, 0,  -1,  52,  51,  52),
        (1528, 0,  -2,  73,  65,  65),
        (1519, 0,  -3,  93,  69,  73),
        (1502, 0,  -4, 146,  80,  85),
        (1482, 0,  -4, 177,  92,  98),
        (1453, 0,  -3, 190, 104, 106, 0.94),
        (1432, 0,  -2, 191, 116, 113, 0.92),
        (1407, 0,  -2, 187, 129, 116, 0.90),
        (1382, 0,  -3, 181, 133, 115, 0.89),
        (1360, 0,  -4, 177, 130, 113, 0.90),
        (1352, 0,  -4, 176, 128, 113, 0.90),
        (1338, 0,  -4, 175, 121, 112, 0.92),
        (1326, 0,  -4, 174, 116, 111, 0.95),
        (1308, 0,  -3, 172, 115, 109),
        (1269, 0,  -1, 165, 112, 106),
        (1222, 0,   2, 151, 111, 100),
        (1171, 0,   4, 141, 107,  97),
        (1123, 0,   4, 140, 106,  94),
        (1090, 0,   3, 146, 105,  95),
        (1086, 0,   3, 149, 107,  98),
        (1076, 0,   2, 152, 108, 101),
        (1056, 0,   1, 157, 107, 110),
        (1049, 0,   1, 158, 106, 113),
        (1045, 0,   1, 156, 104, 112),
        (1011, 0,   0, 167, 104, 131),
        ( 981, 0,   0, 174, 102, 137),
        ( 950, 0,   0, 178, 101, 138),
    ]

    def torso_warp(j, i, u, v, x, y, z):
        a = abs(u)
        # Rear shoulder blades, a gentle central groove and pectoral arcs.
        pec = _ease(1480, 1405, y)*_ease(1290, 1355, y)
        if v > 0:
            z += pec*(9*_ease(0, .34, a)-6)*v
            z += 3*_ease(1290, 1190, y)*_ease(1050, 1190, y)*v**4
        else:
            z += (1-_ease(0, .39, a))*(7+7*pec+13*_ease(1030, 942, y))
            z -= 7*pec*_ease(.95, .4, a)
        if 5 <= j <= 13:
            # Bias the racing stripe up towards the shoulders.
            y += (32*a**2 - 7*v)*min((j-4)*.24, 1, (14-j)*.24)
        elif 18 <= j <= 23:
            y += 6*a*a - 6*v
        elif j >= 24:
            y += ((j-23)/3)*(20*a - 30*(1-a)**2 - 3*v)
        return x, y, z

    def color(j, i):
        k = min(i, 31-i)  # 0 on spine, 8 on side, 15 on sternum
        if j < 2:
            return INK
        if j == 2:
            return SUIT
        if j <= 8:
            if k <= 1:
                return PANEL
            if k <= 4 and j >= 5:
                return SUIT
            if 5 <= k < 10 and j >= 4:
                return PANEL
            return BONE
        if j == 9:
            return GOLD if k >= 4 else PANEL if k < 2 else SUIT
        if j in (10, 11):
            return PANEL if k < 2 or k >= 10 else SUIT
        if j < 18:
            if 5 <= k <= 9:
                return INK
            if k in (4, 10):
                return PANEL
            return SUIT
        if j < 23:
            if j in (20, 21) and k < 2:
                return TITAN
            if j == 19 and 5 <= k < 11:
                return GOLD
            return INK
        return SUIT if k < 5 or k > 9 else PANEL

    rings = mesh.vertical(torso, 32, _trunk, color, torso_warp, False)
    mesh.cap(rings[0], INK, True)
    # The three slanted strokes match the Motion Forge studio mark.
    for k in range(3):
        path = [(13.32+.34*k + .30*t/6, 6.12+1.23*t/6) for t in range(7)]
        mesh.relief(rings, path, .115, GOLD, 1.35)

    # The body divides into two 24-edge leg contours. Eight edges per leg are
    # shared at the gusset, avoiding two spheres sliding through a belt.
    seam = []
    for z, y in ((84, 894), (58, 878), (30, 872), (0, 870),
                 (-32, 871), (-65, 875), (-96, 890)):
        seam.append(mesh.point((0, y, z), _trunk))
    for s, side in ((1, "Left"), (-1, "Right")):
        mesh.sign = s
        split = [rings[-1][(s*i) % 32] for i in range(17)] + seam
        _leg(mesh, side, split)
    mesh.sign = 1


def _leg(mesh, side, split):
    thigh, shin, foot = (side+n for n in ("UpperLeg", "LowerLeg", "Foot"))

    def skin(x, y, z):
        if y > 747:
            return _hip(x, y, z, side)
        if y > 220:
            # A broad falloff at the back gives the calf somewhere to go
            # under deep flexion. The front follows the firmer kneecap.
            span = 73+142*_ease(0, 58, -z)+.18*max(0, z)
            return _blend(thigh, shin, _ease(530+span, 530-span, y))
        return _blend(foot, shin, _ease(64, 162, y))

    # NOTE the quarter-turn offset. Sector 8 is lateral and 14 faces forward.
    sections = [
        (862,  91, -8, 86, 100, 115),
        (831,  92, -6, 85, 100, 108),
        (792,  93, -3, 82, 100,  98),
        (747,  94,  1, 77,  98,  87),
        (688,  95,  4, 69,  91,  76),
        (642,  94,  6, 62,  82,  68),
        (603,  93,  5, 58,  73,  65),
        (581,  92,  4, 56,  67,  63),
        (567,  92,  4, 55,  65,  62),
        (551,  93,  3, 55,  68,  60),
        (532,  94,  3, 56,  70,  57),
        (516,  95,  2, 56,  69,  56),
        (500,  96,  0, 55,  64,  56),
        (478,  97, -3, 53,  59,  58),
        (455,  98, -6, 54,  57,  64),
        (430,  98, -9, 56,  56,  71),
        (406,  97,-13, 57,  55,  77),
        (373,  96,-16, 59,  55,  80),
        (340,  94,-17, 58,  54,  76),
        (295,  93,-15, 51,  52,  66),
        (246,  92,-12, 42,  48,  55),
        (203,  92, -9, 36,  44,  47),
        (179,  93, -7, 34,  42,  44),
        (166,  93, -6, 34,  41,  44),
        (159,  93, -6, 35,  42,  45),
        (149,  93, -5, 35,  41,  45),
        (142,  94, -4, 36,  42,  46),
    ]

    def leg_color(j, i):
        if j < 7:
            if i in (5, 6, 7, 8, 9):
                return PANEL
            if i == 10 and 1 <= j < 5:
                return GOLD
            if i in (18, 19, 20, 21):
                return INK
            return SUIT
        if j < 13:
            if j == 7 and 9 <= i <= 16:
                return TITAN
            if 10 <= i < 17:
                return PANEL if j > 7 else SUIT
            return INK
        if j <= 21:
            if j == 14 and 4 <= i < 13:
                return GOLD
            if 4 <= i <= 9:
                return PANEL
            if 10 <= i < 14:
                return SUIT
            return INK
        if j == 23:
            return BONE
        return SUIT if j < 23 else INK

    rings = []
    for j, (h, x, z, width, front, back) in enumerate(sections):
        ring = []
        for i in range(24):
            a = tau*(i-2)/24
            u, v = sin(a), -cos(a)
            x1, y1, z1 = x+width*u, h, z+v*(front if v > 0 else back)
            # Medial quadriceps, calf heads and the ridge along the tibia.
            if 555 < h < 850:
                x1 += 6*u*_ease(690, 594, h)*_ease(555, 590, h)*max(0, v-u)
                z1 += 4*_ease(570, 695, h)*max(0, v+u)
            if 175 < h < 510:
                z1 += 6*max(0, v)**10
                z1 -= 4*max(0, -v-u)*_ease(473, 380, h)*_ease(214, 327, h)
            if j < 6:
                y1 += (1-j/6)*(35*u-7*v)
            if 6 <= j <= 9:
                y1 += (7*v-4*u)*(1-abs(j-7.5)/2.5)
            if 13 <= j <= 17:
                y1 += (15*u-17*v)*(1-abs(j-14.5)/3.5)
            ring.append(mesh.point((x1, y1, z1), skin))
        rings.append(ring)
    # One extra transition ring follows the uneven line between pelvis and leg.
    blend = []
    for i, (a, b) in enumerate(zip(split, rings[0])):
        x, y, z = _weighted(mesh.p[a], mesh.p[b], .49)
        x *= mesh.sign
        if i < 17:
            x += 3*sin(pi*i/16)
            z += 3 if i > 8 else -3
        blend.append(mesh.point((x, y, z), skin))
    mesh.bridge(split, blend, leg_color)
    mesh.bridge(blend, rings[0], leg_color)
    mesh.strip(rings, leg_color, False)
    _shoe(mesh, side, rings[-1])


def _arm(mesh, side):
    shoulder, arm, forearm, hand = (side+n for n in
                                    ("Shoulder", "UpperArm", "LowerArm", "Hand"))

    def skin(x, y, z):
        if y > 1324:
            t = .19*_ease(1315, 1510, y)*_ease(263, 140, x)
            base = .47*_ease(183, 118, x)
            w = {arm: 1-t, shoulder: t*(1-base), "UpperChest": t*base}
            return {joint: a for joint, a in w.items() if a > 0}
        if y > 987:
            # A wide crease on the inner elbow accommodates forearm twist
            # while the outside stays close to the tip of the olecranon.
            d = 58+108*_ease(-32, 25, z)
            t = max(0., min(1., .5+.5*(1156-y)/d))
            w = t*t*(3-2*t)+.75*(t*(1-t))**2*(1-2*t)
            return _blend(arm, forearm, w)
        return _blend(forearm, hand, _ease(940, 867, y))

    sections = [
        (1503, 174, -3,  14, 15, 15),
        (1499, 181, -3,  36, 40, 38),
        (1489, 187, -4,  53, 56, 55),
        (1472, 193, -4,  65, 68, 67),
        (1453, 195, -4,  70, 73, 72),
        (1428, 197, -4,  70, 72, 72),
        (1403, 198, -4,  67, 68, 68),
        (1395, 199, -4,  65, 66, 66),
        (1379, 200, -4,  61, 62, 64),
        (1352, 201, -2,  56, 59, 64),
        (1326, 201,  0,  54, 60, 64),
        (1288, 200,  1,  53, 63, 64),
        (1254, 200,  2,  50, 59, 60),
        (1218, 199,  1,  46, 52, 54),
        (1194, 199,  0,  42, 44, 49),
        (1177, 199, -2,  40, 40, 47),
        (1158, 199, -3,  40, 39, 49),
        (1141, 200, -3,  41, 41, 45),
        (1123, 201,  0,  43, 45, 44),
        (1095, 202,  3,  46, 49, 45),
        (1065, 202,  6,  46, 48, 44),
        (1037, 201,  7,  42, 46, 43),
        ( 995, 200,  5,  35, 43, 39),
        ( 955, 199,  3,  29, 38, 36),
        ( 944, 199,  3,  28, 37, 35),
        ( 941, 199,  3,  30, 39, 37),
        ( 934, 199,  3,  30, 39, 37),
        ( 916, 199,  2,  28, 38, 36),
        ( 910, 199,  2,  27, 38, 36),
        ( 907, 199,  2,  25, 36, 34),
        ( 895, 199,  2,  24, 35, 34),
    ]

    def warp(j, i, u, v, x, y, z):
        if 3 <= j < 10:
            y += (-17*u + 5*v)*min((j-2)*.28, 1, (10-j)*.35)
        if 12 <= j <= 19:
            y += 6*v*min((j-11)*.4, 1, (20-j)*.4)
        if 17 <= j <= 24:
            y += 8*u*min((j-16)*.3, 1, (25-j)*.35)
        return x, y, z

    def color(j, i):
        if j <= 1:
            return BONE
        if j < 6:
            return SUIT if i >= 13 or i < 1 else BONE
        if j == 6:
            return GOLD if i < 13 else INK
        if j < 14:
            return INK if i >= 12 else PANEL if 3 <= i <= 6 else SUIT
        if j < 18:
            return SUIT if i < 5 else INK
        if j < 23:
            if 1 <= i < 8:
                return PANEL
            return INK if i < 13 else SUIT
        if j < 25:
            return SUIT
        if j == 25:
            return BONE
        if j in (26, 27):
            return GOLD if mesh.sign > 0 else PANEL
        return INK

    arm_rings = mesh.vertical(sections, 40, skin, lambda j, i: color(j, i//2), warp, False)
    mesh.cap(arm_rings[0], BONE, True)
    _glove(mesh, side, arm_rings[-1])


def _glove(mesh, side, wrist):
    """Continue the wrist into a single closed surface with five finger tubes."""
    from hand_bind import _CHAINS

    hand = side+"Hand"
    digits = ("Little", "Ring", "Middle", "Index")
    centers = [_CHAINS[k][0] for k in digits]

    def palm_skin(x, y, z):
        if y > 866:
            return _blend(side+"LowerArm", hand, _ease(940, 867, y))
        i = sum(z > p[2] for p in centers)
        a, b = max(0, i-1), min(3, i)
        factor = _ease(centers[a][2], centers[b][2], z) if b != a else 0
        base = _mix(centers[a][1], centers[b][1], factor)
        t = .70*_ease(base+22, base-11, y)
        if a == b:
            return _blend(hand, side+digits[a]+"1", t)
        w = {hand: 1-t, side+digits[a]+"1": t*(1-factor), side+digits[b]+"1": t*factor}
        return {joint: a for joint, a in w.items() if a > 0}

    # The outer edge passes over the knuckles as a rounded, undulating
    # rectangle. The palmar side is flatter and cups inwards at the centre.
    outline = [(-1,-43), (6,-43), (12,-41), (15,-38), (17,-34),
               (18,-28), (16,-20), (18,-16), (20,-10), (19,-5),
               (17,1), (20,6), (21,12), (20,18), (17,23),
               (18,29), (18,34), (16,39), (12,43), (6,45), (0,46)]
    outline += [(-.87*x, z) for x, z in outline[-2:0:-1]]
    palm = [wrist]
    for j, (y, cx, width, reach, blend) in enumerate((
        (886, 199, 23, 37, .00), (876, 200, 23, 38, .00),
        (867, 200, 24, 40, .00), (857, 201, 25, 42, .04),
        (847, 201, 25, 44, .12), (838, 202, 25, 45, .28),
        (829, 202, 24, 46, .52), (820, 202, 23, 46, .86),
        (810, 202, 22, 46, 1.0)), 1):
        ring = []
        for i, (dx, dz) in enumerate(outline):
            # Leave an 8 × 6 opening in the thenar eminence.
            if 1 < j < 7 and 19 < i < 27:
                ring.append(None)
                continue
            u, v = _signed(sin(tau*i/40), .84), _signed(-cos(tau*i/40), .84)
            x = _mix(cx+u*width, 203+dx, blend)
            z = _mix(2+v*reach, dz, blend)
            h = y + .0051*(dz-12)**2*blend
            if j == 9 and i in (6, 10, 14, 26, 30, 34):
                h -= 1.5
            if i > 24:
                x += 3.8*_ease(26, 30, i)*_ease(35, 30, i)*_ease(870, 828, y)
            # Leave clearance for the thenar fold as the thumb crosses
            # the palm to meet the little finger.
            inset = _ease(23, 27, i)*_ease(32, 27, i)*_ease(896, 867, h)*_ease(807, 832, h)
            x += 5*inset
            z -= 11*inset
            root = .40*_ease(16, 23, i)*_ease(30, 25, i)*_ease(895, 857, h)*_ease(815, 842, h)
            w = {joint: a*(1-root) for joint, a in palm_skin(x,h,z).items()}
            if root > 0:
                w[side+"Thumb1"] = root
            ring.append(mesh.point((x, h, z), w))
        palm.append(ring)

    def cloth(j, i):
        if 2 <= i < 18:
            if j == 7:
                return TITAN
            if 3 <= j <= 6:
                return PANEL if 6 <= i < 14 else SUIT
            if j == 8:
                return SUIT
        if j in (5, 6) and 27 <= i <= 33:
            return SUIT
        return INK

    for j, (a, b) in enumerate(zip(palm, palm[1:])):
        for i in range(40):
            if 1 <= j < 7 and 19 <= i < 27:
                continue
            k = (i+1) % 40
            mesh.face(cloth(j, i), a[i], a[k], b[k], b[i])

    # Split the palm ring into four 16-edge contours. The short web between
    # each pair of knuckles carries a blend of the adjacent proximal bones.
    end = palm[-1]
    webs = []
    for i in (6, 10, 14):
        left, right = end[i], end[40-i]
        web = [left]
        for j in (1, 2, 3):
            x, y, z = _weighted(mesh.p[left], mesh.p[right], j*.25)
            web.append(mesh.point((mesh.sign*x, y-3.1*sin(j*pi/4), z), palm_skin))
        web.append(right)
        webs.append(web)
    little = end[0:6] + webs[0] + end[35:40]
    ring = webs[0][2::-1] + end[7:10] + webs[1] + end[31:34] + webs[0][:2:-1]
    middle = webs[1][2::-1] + end[11:14] + webs[2] + end[27:30] + webs[1][:2:-1]
    index = webs[2][2::-1] + end[15:26] + webs[2][:2:-1]
    for digit, root, size in zip(digits, (little, ring, middle, index), (9.0, 10., 10.4, 10.2)):
        _finger(mesh, side, digit, root, _CHAINS[digit], size)

    opening = (palm[1][19:27] + [palm[j][27] for j in range(1, 7)]
               + palm[7][27:19:-1] + [palm[j][19] for j in range(7, 1, -1)])
    _finger(mesh, side, "Thumb", opening[4:]+opening[:4], _CHAINS["Thumb"], 13.6)


def _finger(mesh, side, digit, start, chain, radius):
    thumb = digit == "Thumb"
    count = len(start)
    hand = side+"Hand"
    bones = [side+digit+str(i) for i in (1, 2, 3)]
    guide = (0, 1, 0) if thumb else (0, 0, -1)
    lengths = [sqrt(sum(x*x for x in _sub(a, b))) for a, b in zip(chain, chain[1:])]
    ends = [0, lengths[0], lengths[0]+lengths[1], sum(lengths)]

    def pose(point):
        part = min(int(point), 2)
        return _weighted(chain[part], chain[part+1], point-part)

    def skin(s, inward):
        d = radius*(1.27+.92*max(0, inward))
        a = _ease(-1.32*radius, 1.75*radius, s)
        b = _ease(ends[1]-d, ends[1]+d, s)
        if not thumb and 0 < b < 1:
            # A flatter gradient at the middle knuckle leaves space for
            # the folded inner pad when the fist closes through 90 degrees.
            t = (s-ends[1]+d)/(2*d)
            b += 1.85*(t*(1-t))**2*(1-2*t)
        c = _ease(ends[2]-.72*d, ends[2]+.72*d, s)
        w = {hand: 1-a, bones[0]: a*(1-b), bones[1]: a*b*(1-c), bones[2]: a*b*c}
        return {joint: v for joint, v in w.items() if v > 0}

    profile = ([(.85, 1.05)] if thumb else [(.40, 1.03), (.55, .99), (.70, .94), (.84, .96)])
    profile += [(.94, 1.0), (1.01, 1.015), (1.15, .965), (1.25, .92),
                (1.38, .89), (1.65, .86), (1.82, .87), (1.96, .91),
                (2.05, .91), (2.16, .86), (2.32, .83), (2.52, .81),
                (2.68, .78), (2.82, .715), (2.92, .57), (2.98, .34)]
    rings = [start]
    for point, size in profile:
        part = min(int(point), 2)
        distance = ends[part]+(point-part)*lengths[part]
        center = pose(point)
        axis = _unit(_sub(pose(point+.15), pose(point-.15)))
        v = _unit(_cross(axis, guide))
        u = _cross(v, axis)
        ring = []
        for i in range(count):
            angle = tau*i/count
            horizontal, vertical = cos(angle), sin(angle)
            # A flatter back on the distal segment and a rounded gripping pad.
            shape = _ease(2.02, 2.55, point)*_ease(2.94, 2.69, point)
            r = size*radius
            a = horizontal*r*.977
            b = vertical*r*(1.035-.18*shape*max(0, vertical))
            p = tuple(center[k]+u[k]*a+v[k]*b for k in range(3))
            inward = -.93*horizontal+.35*vertical if thumb else -vertical
            w = skin(distance, inward)
            if not thumb and point < .52:
                # Carry a fraction of the web when one neighbour straightens.
                bridge = .40*horizontal**2
                q = mesh.w[start[i]]
                w = {k: _mix(w.get(k, 0), q.get(k, 0), bridge) for k in sorted(w.keys() | q.keys())}
            ring.append(mesh.point(p, w))
        rings.append(ring)

    def fabric(j, i):
        point = profile[j][0]
        if i >= count//2:
            return SUIT if 1.29 <= point < 1.77 or 2.31 < point < 2.85 else INK
        if point < .87:
            return SUIT
        if .87 <= point <= 1.15:
            return PANEL if 1 <= i < count//2-1 else SUIT
        if 1.29 <= point <= 1.76:
            return SUIT
        if 2.19 <= point < 2.85:
            return PANEL if 1 <= i < count//2-1 else SUIT
        return INK

    mesh.strip(rings, fabric, False)
    tip = mesh.point(chain[3], bones[2])
    for i in range(count):
        mesh.face(INK, rings[-1][i-1], rings[-1][i], tip)


def _head(mesh):
    def neck(x, y, z):
        if y < 1550:
            return _blend("UpperChest", "Neck", _ease(1490, 1550, y))
        return _blend("Neck", "Head", _ease(1550, 1624, y))

    mesh.vertical([
        (1648, 0,  7, 61, 58, 64),
        (1611, 0,  1, 61, 62, 67),
        (1582, 0, -2, 58, 58, 66),
        (1568, 0, -4, 56, 57, 65),
        (1555, 0, -5, 57, 55, 66),
        (1544, 0, -5, 58, 58, 68),
        (1539, 0, -5, 64, 62, 70),
        (1533, 0, -5, 65, 63, 70),
        (1524, 0, -4, 67, 65, 71),
        (1509, 0, -4, 71, 68, 74),
        (1495, 0, -3, 81, 72, 81),
    ], 24, neck, lambda j, i: GOLD if j == 6 else SUIT if j in (3, 4) else INK)

    shell = [
        (1816, 0,  -2, 14,  16,  17),
        (1813, 0,  -2, 30,  36,  37),
        (1805, 0,  -3, 47,  58,  58),
        (1793, 0,  -4, 62,  76,  75),
        (1778, 0,  -5, 74,  95,  89),
        (1760, 0,  -3, 84, 108, 100),
        (1743, 0,  -2, 90, 116, 105),
        (1736, 0,  -2, 91, 118, 106),
        (1731, 0,  -2, 91, 118, 107),
        (1727, 0,  -2, 90, 116, 108),
        (1722, 0,  -2, 92, 122, 108),
        (1711, 0,  -1, 93, 128, 109),
        (1693, 0,  -1, 93, 134, 108),
        (1674, 0,   0, 92, 134, 104),
        (1654, 0,   1, 89, 130, 100),
        (1637, 0,   4, 85, 123,  97),
        (1629, 0,   5, 82, 119,  94),
        (1625, 0,   6, 81, 115,  91),
        (1621, 0,   8, 81, 117,  88),
        (1616, 0,  11, 80, 115,  84),
        (1607, 0,  16, 76, 108,  77),
        (1594, 0,  25, 68,  95,  73),
        (1580, 0,  39, 57,  73,  65),
        (1575, 0,  47, 50,  60,  56),
        (1573, 0,  51, 42,  52,  45),
    ]

    def warp(j, i, u, v, x, y, z):
        # Swept visor, high at the temples. The lower edge climbs behind
        # the jaw, freeing the neck when the head turns or looks down.
        upper = _ease(1805, 1735, y)*_ease(1655, 1720, y)
        lower = _ease(1700, 1623, y)
        y += (5*v-7*abs(u))*upper
        y += (15*abs(u)**1.6-3*v)*lower
        y += (16-17*v)*_ease(1630, 1575, y)
        z -= 8*abs(u)*max(0, v)*lower + 7*max(0, v)*_ease(1617, 1575, y)
        return x, y, z

    def shell_color(j, i):
        k = min(i, 39-i)
        if j < 7:
            if j >= 3 and k in (3, 4):
                return PANEL
            if j >= 5 and k < 2:
                return TITAN
            return BONE
        if j == 7:
            return GOLD if k >= 8 else INK
        if j in (8, 9):
            return INK
        if j < 16:
            if k >= 11:
                return GLASS
            if k <= 6:
                return SUIT if j in (10, 12, 14) else PANEL
            return INK
        if j in (16, 17) or k < 7:
            return INK
        if j == 18:
            return GOLD if 10 <= k <= 15 else SUIT
        if j < 22:
            if k < 11:
                return PANEL
            if k >= 17:
                return SUIT
            return BONE
        return INK

    mesh.vertical(shell, 40, "Head", shell_color, warp)
    for sign in (-1, 1):
        mesh.sign = sign
        # Ear seals are recessed stepped discs, not flat stickers.
        rings = []
        for x, r in ((78, 35), (86, 39.5), (95, 39), (98, 36), (99, 32),
                     (99.5, 30), (100, 26), (99, 25), (97, 23),
                     (97, 18), (98.5, 16), (99, 12), (99, 9), (98.5, 8)):
            ring = []
            for i in range(24):
                a = tau*i/24
                ring.append(mesh.point((x, 1675+r*cos(a), -12+r*sin(a)), "Head"))
            rings.append(ring)
        colors = (INK, INK, TITAN, BONE, BONE, GOLD, GOLD, INK, INK, PANEL, PANEL, INK, ICE)
        mesh.strip(rings, lambda j, i: colors[j])
    mesh.sign = 1


def _shoe(mesh, side, sock):
    """Build the shoe through the sock ring so ankle motion cannot open a gap."""
    shin, ankle, toe = side+"LowerLeg", side+"Foot", side+"Toes"

    def skin(x, y, z):
        # The tracked plantar contacts are 147 and 195 mm from the ankle.
        # A soft radius behind the ball avoids a hard corner in the sole.
        # The upper has more material around the bend and needs a broad taper.
        d = z-147
        sole = exp(min(d, 0)/22)*_ease(5, 68, z)
        upper = _ease(-1.07, 1.53, d/max(29, y))
        toes = _mix(sole, upper, _ease(2, 45, y))
        shaft = _ease(64, 162, y)*_ease(106, 39, z)
        w = {shin: shaft, toe: toes*(1-shaft), ankle: (1-toes)*(1-shaft)}
        return {joint: a for joint, a in w.items() if a > 0}

    # z, centre, half-width, ground clearance, foam thickness, shoe height
    profile = [
        (-85, 95, 10, 19, 11,  45),
        (-83, 95, 22, 12, 21,  63),
        (-78, 95, 34,  4, 29,  87),
        (-72, 95, 41,  0, 32, 107),
        (-65, 95, 47,  0, 33, 117),
        (-53, 95, 50,  0, 33, 122),
        (-34, 95, 51,  0, 32, 117),
        (-10, 95, 52,  0, 30, 112),
        ( 15, 96, 51,  0, 28, 112),
        ( 40, 97, 50,  0, 27, 119),
        ( 54, 98, 49,  0, 26, 118),
        ( 68, 98, 49,  0, 25, 110),
        ( 82, 99, 50,  0, 24, 102),
        ( 96, 99, 53,  0, 23,  94),
        (110, 99, 55,  0, 22,  86),
        (122, 98, 57,  0, 22,  80),
        (131, 98, 58,  0, 22,  76),
        (138, 97, 58,  0, 22,  73),
        (143, 97, 58,  0, 22,  71),
        (147, 96, 58,  0, 22,  70),
        (152, 95, 58,  0, 22,  69),
        (159, 94, 58,  0, 22,  67),
        (168, 93, 57,  0, 22,  65),
        (179, 91, 54,  0, 22,  62),
        (188, 89, 51,  0, 22,  60),
        (195, 88, 47,  0, 22,  58),
        (197, 88, 46, .6, 22,  57),
        (199, 87, 45, 1.5, 22,  56),
        (202, 86, 43, 3.0, 22, 55),
        (207, 85, 39, 5.6, 21, 53),
        (213, 84, 34, 8.8, 20, 50),
        (218, 83, 27, 11.6, 18,  47),
        (222, 82, 18, 13.6, 16, 44),
        (224, 81,  9, 15, 14,  40),
    ]

    # Sole, foam, upper and tongue share longitudinal sections. An opening
    # (8 by 4 spans) leaves a 24-edge rim, matching the shin's 24 vertices.
    rings = []
    for j, (z, cx, w, ground, sole, top) in enumerate(profile):
        lip = ground+sole
        outer = [
            (0.00, ground), (.70, ground+(.2 if j in (0, len(profile)-1) else 0)),
            (.87, ground+.4),
            (.95, ground+min(2, .14*sole)), (.99, ground+min(5, .28*sole)),
            (1, ground+.45*sole), (.98, ground+.82*sole), (.95, lip),
            (.90, lip+min(1, (top-lip)*.04)),
        ]
        inner = [
            (.90, .10), (.89, .22), (.86, .33), (.82, .52), (.76, .68),
            (.64, .82), (.44, .94), (.23, .985), (0, 1.0),
        ]
        outline = outer + [(u, _mix(lip, top, v)) for u, v in inner]
        outline += [(-u, y) for u, y in outline[-2:0:-1]]
        ring = []
        for i, (u, y) in enumerate(outline):
            if 5 < j < 9 and 13 < i < 21:
                ring.append(None)
                continue
            k = min(i, len(outline)-i)
            # A relieved instep and gently leaning heel counter.
            if k >= 8 and u < 0:
                u *= 1-.12*_ease(-18, 64, z)*_ease(150, 69, z)
            x = cx+w*u
            heel = _ease(-51, -81, z)*_ease(47, 133, y)
            sweep = 17*_ease(-68, -34, z)*_ease(35, -34, z)*_ease(97, 40, y)*_ease(21, 43, y)
            ring.append(mesh.point((x, y, z+11*heel-sweep), skin))
        rings.append(ring)

    def color(j, i):
        k = min(i, 33-i)
        if k <= 3:
            if k <= 1 and j in (5, 8, 12, 14, 17, 21, 23):
                return SUIT
            return GOLD if j < 4 or j >= 28 else INK
        if k <= 6:
            if k == 6 and 2 <= j <= 10:
                return GOLD
            return BONE
        if k == 7:
            return TITAN
        if j < 6:
            return GOLD if 10 <= k <= 14 else SUIT
        if j < 9:
            return PANEL if 9 <= k <= 12 else INK
        if j <= 15:
            return SUIT if k >= 13 else PANEL
        if j >= 29 or k == 8:
            return INK
        if j >= 23 and k <= 10:
            return SUIT
        return PANEL

    for j, (a, b) in enumerate(zip(rings, rings[1:])):
        for i in range(len(a)):
            if 5 <= j < 9 and 13 <= i < 21:
                continue
            k = (i+1) % len(a)
            mesh.face(color(j, i), a[i], a[k], b[k], b[i])
    # Continue the rubber and foam layers uninterrupted around the toe bumper.
    for j, ring in ((0, rings[0]), (len(rings)-2, rings[-1])):
        for i in range(17):
            ids = [ring[i], ring[i+1]]
            if i < 16:
                ids.append(ring[-i-1])
            if i > 0:
                ids.append(ring[-i])
            mesh.face(color(j, i), *(ids[::-1] if j == 0 else ids))

    opening = (rings[5][17:13:-1] + [rings[j][13] for j in range(5, 9)]
               + rings[9][13:21] + [rings[j][21] for j in range(9, 5, -1)]
               + rings[5][21:17:-1])
    sleeve = [sock[2:]+sock[:2]]
    for y, rx, rz, rise, taper in ((135, 37, 46, 3, 0), (135, 39, 49, 4, 0),
                                   (134, 42, 51, 6, 0), (132, 45, 54, 7, 0),
                                   (124, 47, 56, 10, .08), (116, 46, 56, 11, .38)):
        ring = []
        for k, idx in enumerate(opening):
            a = tau*k/24
            crest = (95+rx*sin(a), y+rise*cos(a)**2, -6-rz*cos(a))
            u, v, w = mesh.p[idx]
            point = _weighted(crest, (mesh.sign*u, v, w), taper)
            ring.append(mesh.point(point, skin))
        sleeve.append(ring)
    sleeve.append(opening)
    bands = (INK, INK, INK, INK, GOLD, SUIT, SUIT)
    mesh.strip(sleeve, lambda j, i: bands[j], False)

    # Each flat lace follows the tongue's triangles and inherits its weights.
    for j in range(5):
        row = 10.10+j*1.08
        path = [(14.0+i*.5, row+.15*(1-i/6)**2) for i in range(13)]
        mesh.relief(rings, path, .185, BONE if j else GOLD, 2.9, across=True)


def build():
    """Return PBR materials and skinned indexed triangle lists for Aero."""
    mesh = _Mesh()
    _body(mesh)
    _head(mesh)
    for sign, side in ((1, "Left"), (-1, "Right")):
        mesh.sign = sign
        _arm(mesh, side)
    return mesh.result()
