"""Original game props for Motion Forge. Build meshes or export rigid GLB files.

The design coordinates below are millimetres. Public geometry is in metres,
with Y up, Z forward and X to the actor's left. Built-in props are centred
on their main grip. Custom meshes preserve their authored object origin.
Only the Python standard library is needed.
"""
import argparse
import json
import math
import os
import re
from pathlib import Path
import struct
import tempfile


MODELS = ("device", "carbine", "survey")
GRIPS = {
    "device": ((0., 0., 0.),),
    "carbine": ((0., 0., 0.), (0., 0., .264)),
    "survey": ((0., 0., 0.), (.272, 0., 0.)),
}

# Deliberately shared materials for all pieces. Each material costs one draw.
PALETTE = {
    "ink":    ("Basalt",   "#1a252f", .66, .05),
    "slate":  ("Slate",    "#384855", .51, .24),
    "alloy":  ("Titanium", "#8497a4", .36, .55),
    "ivory":  ("Ceramic",  "#e3e7e5", .39, .14),
    "orange": ("Signal",   "#ff622e", .38, .11),
    "glass":  ("Optics",   "#0e3342", .18, .24),
    "light":  ("Cyan",     "#5ff8df", .26, .03),
}

SIDE = ((0., 0., 1.), (0., 1., 0.), (-1., 0., 0.))
FRONT = ((1., 0., 0.), (0., 1., 0.), (0., 0., 1.))
TOP = ((-1., 0., 0.), (0., 0., 1.), (0., 1., 0.))


def _point(center, basis, u, v, h):
    a, b, n = basis
    return tuple(c + i*u + j*v + k*h for c, i, j, k in zip(center, a, b, n))


def _fillet(points, radius, steps):
    """Round a convex CCW outline. Keep straight edges between adjacent arcs."""
    data = []
    for (x, y), (a, b) in zip(points, points[1:] + points[:1]):
        d = math.hypot(a-x, b-y)
        data.append(((b-y)/d, (x-a)/d, d))
    corners = []
    for i, (u, v, length) in enumerate(data):
        x, y, _ = data[i-1]
        angle = math.atan2(x*v-y*u, x*u+y*v)
        if not 0. < angle < math.pi:
            raise ValueError(f"Kein konvexes Profil bei {points[i]}")
        corners.append((math.atan2(y, x), angle, math.tan(.5*angle)))
    for i, (_, _, length) in enumerate(data):
        radius = min(radius, .94*length/(corners[i][2]+corners[(i+1) % len(data)][2]))
    result = []
    for (x, y), (start, delta, tangent) in zip(points, corners):
        cx = x - radius*(math.cos(start)-tangent*math.sin(start))
        cy = y - radius*(math.sin(start)+tangent*math.cos(start))
        for k in range(steps+1):
            theta = start + delta*k/steps
            u, v = math.cos(theta), math.sin(theta)
            result.append((cx+radius*u, cy+radius*v, u, v))
    return result, radius


class _Mesh:
    def __init__(self):
        self.parts = {}
        self.section = "housing"

    def _solid(self, color, center, basis, profile, depth, bevel, segments):
        """Sweep a filleted section through a second bevel along the depth axis."""
        p = self.parts.setdefault(color, dict(positions=[], normals=[], triangles=[]))
        xyz, normals, triangles = p["positions"], p["normals"], p["triangles"]
        half = depth*.5
        bevel = min(bevel, half*.91)
        count = len(profile)
        start = len(xyz)

        def vertex(x, y, h, nx, ny, nh):
            xyz.append(tuple(c*.001 for c in _point(center, basis, x, y, h)))
            normals.append(_point((0., 0., 0.), basis, nx, ny, nh))

        for sign in (-1, 1):
            for k in (range(segments+1) if sign < 0 else range(segments, -1, -1)):
                theta = .5*math.pi*k/segments
                side, normal = math.sin(theta), math.cos(theta)*sign
                inset, z = (1.-side)*bevel, (half-bevel)*sign+normal*bevel
                index = len(xyz)
                for x, y, nx, ny in profile:
                    vertex(x-inset*nx, y-inset*ny, z, nx*side, ny*side, normal)
                if index > start:
                    for j in range(count):
                        a, b = index + j, index + (j+1) % count
                        triangles.extend(((a-count, b-count, b), (a-count, b, a)))

        # A centroid fan keeps both caps flat even for elongated profiles.
        center_x = sum(row[0] for row in profile)/count
        center_y = sum(row[1] for row in profile)/count
        for sign, index in ((-1, start), (1, len(xyz)-count)):
            mid = len(xyz)
            vertex(center_x, center_y, sign*half, 0., 0., sign)
            for j in range(count):
                a, b = index + j, index + (j+1) % count
                triangles.append((mid, a, b) if sign > 0 else (mid, b, a))

    def panel(self, color, points, depth, radius, bevel, center=(0., 0., 0.),
              basis=SIDE, detail=1):
        profile, radius = _fillet(points, radius, detail)
        self._solid(color, center, basis, profile, depth, min(bevel, radius*.86), detail)

    def plate(self, color, center, size, radius, bevel, basis=SIDE, detail=1):
        """Width, height, depth are expressed in the local plane basis."""
        x, y, d = size[0]*.5, size[1]*.5, size[2]
        self.panel(color, [(-x, -y), (x, -y), (x, y), (-x, y)], d, radius, bevel,
                   center, basis, detail)

    def disc(self, color, center, radius, depth, bevel, basis=SIDE, n=16):
        profile = []
        for i in range(n):
            theta = (i+.5)*math.tau/n
            u, v = math.cos(theta), math.sin(theta)
            profile.append((radius*u, radius*v, u, v))
        self._solid(color, center, basis, profile, depth, bevel, 1)

    def finish(self):
        materials, primitives = [], []
        for i, (color, part) in enumerate(self.parts.items()):
            name, rgb, rough, metal = PALETTE[color]
            materials.append(dict(name=name, color=rgb, roughness=rough, metallic=metal))
            primitives.append(dict(material=i, **part))
        return materials, primitives


def _grip(m, z):
    m.section = "main_grip" if z == 0 else "front_grip"
    m.disc("ink", (0, 0, z), 15.6, 121, 1.5, TOP, 20)
    for y in (-40, -20, 0, 20, 40):
        m.disc("slate", (0, y, z), 16.1, 4, .65, TOP)
    m.disc("orange", (0, -57, z), 17, 5, .8, TOP)
    m.disc("slate", (0, -62, z), 19, 7, 1.7, TOP)
    m.plate("ink", (0, 63, z), (41, 46, 13), 12, 2, TOP, 2)
    m.section = "housing"


def _scanner(m):
    _grip(m, 0)
    m.panel("slate", [(-63, 80), (-42, 64), (73, 64), (103, 78), (103, 119),
                      (86, 135), (-4, 135), (-63, 89)], 72, 6, 3, detail=2)
    m.panel("ink", [(-44, 66), (-37, 61), (68, 61), (78, 70), (-44, 70)], 61, 3, 1)
    m.panel("ivory", [(-45, 80), (-35, 73), (69, 73), (80, 84), (80, 127),
                      (72, 136), (3, 136), (-45, 99)], 78, 7, 3, detail=2)
    m.panel("orange", [(78, 81), (84, 72), (99, 76), (105, 82), (105, 119),
                       (90, 134), (78, 134)], 81, 5, 2.4, detail=2)

    # Forward-facing optical array.
    m.plate("ink", (0, 100, 104), (74, 42, 9), 9, 2, FRONT, 2)
    m.plate("glass", (0, 100, 109), (63, 29, 4), 6, 1, FRONT, 2)
    m.plate("light", (0, 100, 111), (50, 5, 1.6), 2, .4, FRONT, 2)
    m.plate("slate", (0, 137, 40), (40, 56, 4), 6, 1.25, TOP)
    for z in (25, 35, 45, 55):
        m.plate("ink", (0, 139, z), (28, 4, 2), 1.6, .5, TOP)
    for sign in (-1, 1):
        def at(x, y=104, z=47):
            return (sign*x, y, z)
        m.disc("slate", at(40), 20, 5, 1.5, n=24)
        m.disc("alloy", at(43), 15, 3, 1., n=24)
        m.disc("glass", at(44.5), 11.5, 2.5, .85, n=24)
        m.disc("light", at(46), 5, 1.4, .4)
        for z in (-16, -6, 4):
            m.panel("orange", [(z, 88), (z+5, 88), (z+10, 102), (z+5, 102)],
                    2, .9, .45, at(39, 0, 0))
        m.disc("alloy", at(39, 123, 12), 2.6, 2, .4, n=8)
        m.disc("alloy", at(39, 83, 66), 2.6, 2, .4, n=8)

    # The display faces the holder. Its raised frame follows the rear bevel.
    d = math.hypot(46, 59)
    screen = ((-1., 0., 0.), (0., 46/d, 59/d), (0., 59/d, -46/d))
    def display(u, v, h):
        return _point((0., 112., -33.5), screen, u, v, h)

    m.plate("ink", display(0, 0, 2), (78, 74, 10), 8, 2.4, screen, 2)
    m.plate("alloy", display(0, 0, 7), (69, 65, 2), 6, .65, screen, 2)
    m.plate("glass", display(0, 0, 8), (65, 61, 2), 5, .5, screen, 2)
    m.plate("light", display(-12, 23, 9), (24, 2, .8), .7, .18, screen)
    for x in (13, 18, 23):
        m.plate("orange", display(x, 23, 9), (3, 2, .8), .7, .18, screen)
    for i, h in enumerate((3, 6, 9, 5, 4, 7, 5, 10, 7, 4, 6, 3)):
        m.plate("light", display(i*4.2-23.1, -24+h/2, 9), (2.5, h, .8), .6, .15, screen)
    m.disc("light", display(0, 3, 9), 12.5, .8, .15, screen, 24)
    m.disc("glass", display(0, 3, 9.5), 11., .6, .12, screen, 24)
    m.disc("orange", display(0, 3, 10), 3., .8, .2, screen, 12)


def _carbine(m):
    for _, _, z in GRIPS["carbine"]:
        _grip(m, z*1000)

    # The swept, open tail leaves room for the actor's chest in low poses.
    m.panel("slate", [(-104, 96), (-35, 118), (6, 147), (-127, 147), (-130, 132)],
            44, 6, 2.5, detail=2)
    m.panel("alloy", [(-95, 71), (-36, 64), (-5, 79), (-101, 83)],
            31, 4, 1.8)
    m.panel("ink", [(-104, 68), (-76, 68), (-119, 147), (-153, 147)],
            35, 6, 2.5, detail=2)
    m.panel("orange", [(-94, 68), (-86, 68), (-131, 147), (-139, 147)],
            38, 2.5, 1.2)
    m.panel("ivory", [(-111, 110), (-35, 119), (-14, 149), (-130, 149)],
            47, 4, 2)
    m.panel("ink", [(-54, 66), (-32, 60), (319, 60), (370, 83), (370, 134),
                    (337, 150), (-19, 150), (-54, 113)], 57, 8, 3.6, detail=2)
    m.panel("slate", [(-48, 80), (-23, 68), (112, 68), (143, 143), (-16, 143), (-48, 112)],
            67, 7, 3, detail=2)
    m.panel("ivory", [(83, 68), (187, 68), (220, 151), (117, 151)], 71, 5, 2.6, detail=2)
    m.panel("orange", [(191, 68), (207, 68), (240, 151), (224, 151)], 70, 4, 1.5)
    m.panel("slate", [(211, 68), (327, 68), (361, 85), (361, 135),
                     (330, 151), (244, 151)], 68, 7, 2.8, detail=2)
    m.panel("ivory", [(258, 105), (333, 105), (362, 120), (362, 139), (333, 153),
                      (276, 153)], 73, 5, 2.4)
    # A short power cell between the handles, with a bright removable sleeve.
    m.panel("slate", [(122, 25), (174, 25), (193, 72), (141, 72)], 37, 4, 2)
    m.panel("orange", [(118, 19), (172, 19), (176, 31), (122, 31)], 40, 3, 1)

    # Raised carrying bridge.
    m.panel("slate", [(34, 144), (69, 144), (88, 181), (55, 181)], 38, 4, 2)
    m.panel("slate", [(182, 144), (216, 144), (192, 181), (158, 181)], 38, 4, 2)
    m.plate("ink", (0, 179, 123), (142, 17, 43), 7, 2.6, detail=2)
    m.plate("alloy", (0, 187, 123), (94, 6, 35), 2.5, 1)

    # Split, shrouded emitter and a contrasting luminous core.
    m.plate("ink", (0, 108, 368), (35, 69, 60), 8, 3, detail=2)
    m.plate("orange", (0, 108, 375), (12, 72, 65), 4, 1.75)
    m.plate("glass", (0, 108, 403), (57, 49, 48), 9, 3, detail=2)
    m.plate("light", (0, 108, 430), (6, 37, 40), 2, .85)
    m.panel("slate", [(379, 114), (457, 114), (442, 141), (379, 141)], 57, 4, 2.2)
    m.panel("slate", [(379, 75), (442, 75), (457, 102), (379, 102)], 57, 4, 2.2)
    for sign in (-1, 1):
        def at(x, y=107, z=23):
            return (sign*x, y, z)
        m.disc("ink", at(34), 25, 5, 1.5, n=24)
        m.disc("orange", at(36), 19, 4, 1, n=24)
        m.disc("slate", at(38), 15, 3, 1.4, n=24)
        m.disc("alloy", at(39.5), 9., 2.5, .8, n=12)
        m.disc("ink", at(41), 4., 1., .35, n=6)
        m.plate("glass", at(36, 112, 150), (46, 15, 2.7), 5, 1)
        for z in (137, 146, 155):
            m.plate("light", at(37.6, 112, z), (6, 6, 1), 1, .35)
        for z in (276, 292, 308, 324):
            m.panel("ink", [(z, 115), (z+8, 115), (z+17, 141), (z+9, 141)],
                    3, 1.75, .85, at(36, 0, 0))
        m.plate("light", at(24, 108, 402), (34, 4, 2), 1.7, .55)
        for z, y, x in ((-107, 132, 23.5), (70, 125, 33.5), (309, 86, 34)):
            m.disc("alloy", at(x, y, z), 3.6, 2, .45, n=8)


def _survey(m):
    """Portable stereo inspection camera. Both hand wells open to the sides."""
    for sign in (-1, 1):
        x = 136 + sign*136
        m.section = "main_grip" if sign == -1 else "front_grip"
        m.disc("ink", (x, 0, 0), 16, 136, 1.8, TOP, 32)
        for pole in (-1, 1):
            m.disc("slate", (x, pole*59, 0), 17.6, 8, 1., TOP, 24)
            m.disc("orange", (x, pole*63.5, 0), 17.6, 3.2, .5, TOP, 24)
        m.section = "housing"
        for pole in (-1, 1):
            m.plate("ink", (x-sign*39, pole*73, 1), (119, 43, 16), 15, 3, TOP, 3)
            m.plate("slate", (x-sign*44, pole*80, 5), (102, 27, 8), 11, 1.8, TOP, 2)
            m.disc("alloy", (x, pole*84, 0), 7.8, 2.4, .45, TOP)
            m.disc("ink", (x, pole*85.4, 0), 3.7, 1., .26, TOP, 6)
            m.plate("orange", (x-sign*46, pole*83, 5), (42, 8, 3), 3.2, .8, TOP)

    def at(x=0., y=0., z=0.):
        return (136+x, y, z)

    core = [(-62,-54),(-48,-75),(38,-75),(64,-48),
            (64,48),(42,76),(-42,76),(-62,51)]
    m.panel("ink", core, 140, 11., 4., at(), detail=3)
    m.panel("ivory", [(-54,-52),(-42,-67),(22,-67),(51,-42),
                      (51,42),(36,68),(-39,68),(-54,49)],
            145, 8., 4., at(), detail=3)
    for side in (-1, 1):
        m.plate("slate", at(side*72, -2, 4), (70, 90, 6), 13, 1.6, detail=2)
        m.disc("ink", at(side*75, 4, 4), 25, 4, .75, n=24)
        m.disc("alloy", at(side*77, 4, 4), 18, 2.5, .6, n=24)
        m.disc("ink", at(side*78.5, 4, 4), 11, 1.5, .45, n=12)
        for j in range(3):
            m.panel("orange", [(j*9-15, -33), (j*9-10, -33),
                               (j*9-6, -22), (j*9-11, -22)],
                    1.5, .8, .3, at(side*75, 0, 1), detail=2)
    m.plate("ink", at(0, 4, 61), (128, 104, 19), 22, 4, FRONT, 3)
    m.plate("orange", at(0, 3, 70), (123, 94, 8), 18, 2., FRONT, 3)
    m.plate("slate", at(0, 2, 75), (117, 86, 11), 16, 2., FRONT, 3)
    for x, r in ((-19, 34), (34, 15)):
        for color, z, factor, d in (
                ("ink", 82, 1.04, 12), ("alloy", 90, 1., 6),
                ("ink", 94, .94, 9), ("light", 99, .82, 2),
                ("glass", 100, .75, 5), ("ink", 103, .47, 2),
                ("glass", 104, .36, 1.5)):
            m.disc(color, at(x, 2, z), r*factor, d, min(.8,.29*d), FRONT, 32)
        m.disc("light", at(x-.21*r, 2+.18*r, 105), r*.063, 1., .22, FRONT, 12)
    m.plate("light", at(33, 27, 81), (25, 6, 3), 2., .55, FRONT)
    for i in range(3):
        m.disc("orange", at(25+i*8, -24, 81), 2.7, 2.4, .35, FRONT, 8)

    # Rear display with bracket marks, a level line and a column graph.
    rear = ((-1., 0., 0.), (0., 1., 0.), (0., 0., -1.))
    for color, z, w, h, d in (("ink",-61,129,111,12), ("alloy",-67,118,101,6),
                             ("glass",-70,109,91,5)):
        m.plate(color, at(0, 2, z), (w, h, d), 9, 1.7, rear, 2)
    for i, height in enumerate((5, 10, 7, 16, 13, 8, 6, 7, 9, 13, 16, 8, 14, 6, 12)):
        m.plate("light", at(42-6*i, -31+height*.5, -73),
                (3, height, 1.5), 1.1, .34, rear)
    for sign in (-1, 1):
        m.plate("light", at(sign*32, 11, -73), (23, 2., 1.4), .8, .25, rear)
        for top in (-1, 1):
            m.plate("alloy", at(sign*19, 11+top*17, -73), (8, 2, 1.4), .7, .25, rear)
            m.plate("alloy", at(sign*22, 11+top*14, -73), (2, 8, 1.4), .7, .25, rear)
    m.disc("orange", at(0, 11, -73), 10, 1.4, .33, rear, 24)
    m.disc("glass", at(0, 11, -74), 8, 1.2, .26, rear, 24)
    m.disc("light", at(0, 11, -74.6), 2., 1.1, .24, rear, 12)
    m.plate("alloy", at(0, 77, 5), (86, 62, 7), 8, 1.5, TOP, 2)
    for i in range(6):
        m.plate("ink", at(-26+i*10, 81, 5), (5, 42, 3), 1.75, .7, TOP)


def _number(value, name, low=-10., high=10.):
    if type(value) not in (int, float) or not math.isfinite(value) or not low <= value <= high:
        raise ValueError(f"{name} muss im Bereich {low} bis {high} liegen.")
    return float(value)


def _triple(value, name, low=-10., high=10.):
    if not isinstance(value, (tuple, list)) or len(value) != 3:
        raise ValueError(f"{name} erfordert drei Zahlen.")
    return tuple(_number(x, name, low, high) for x in value)


def _axes(rotation, basis):
    """Yaw, pitch, roll in degrees, matching kinematics.euler."""
    y, x, z = (math.radians(a) for a in rotation)
    cy, sy = math.cos(y), math.sin(y)
    cx, sx = math.cos(x), math.sin(x)
    cz, sz = math.cos(z), math.sin(z)

    def apply(point):
        i, j, k = point
        i, j = cz*i-sz*j, sz*i+cz*j
        j, k = cx*j-sx*k, sx*j+cx*k
        return cy*i+sy*k, j, cy*k-sy*i
    return tuple(apply(p) for p in basis)


def _custom_mesh(model, geometry, mesh=None):
    """Validate compact, inert JSON geometry. No external files or code."""
    if not isinstance(model, str) or not re.fullmatch(r"[a-z][a-z0-9_]{0,39}", model) or model in MODELS:
        raise ValueError("Für eigene Requisiten einen neuen Namen aus a-z, 0-9 und _ wählen.")
    if not isinstance(geometry, dict) or set(geometry) != {"parts"}:
        raise ValueError("Eigene Geometrie benötigt eine Liste 'parts'.")
    parts = geometry["parts"]
    if not isinstance(parts, list) or not 1 <= len(parts) <= 128:
        raise ValueError("Je Modell 1 bis 128 konvexe Teile angeben.")
    sockets = {}
    for i, part in enumerate(parts):
        if not isinstance(part, dict) or part.get("kind") not in ("box", "disc", "grip"):
            raise ValueError(f"Teil {i} benötigt kind box, disc oder grip.")
        kind = part["kind"]
        allowed = {"kind", "center", "rotation", "color", "bevel", "radius"}
        allowed.update({"size"} if kind == "box" else {"length"})
        if kind == "grip":
            allowed.add("id")
        if set(part)-allowed:
            raise ValueError(f"Unbekannte Felder in Teil {i}: {sorted(set(part)-allowed)}.")
        center = _triple(part.get("center", (0., 0., 0.)), "center")
        xyz = tuple(x*1000. for x in center)
        rotation = _triple(part.get("rotation", (0., 0., 0.)), "rotation", -3600., 3600.)
        color = part.get("color", "ink" if kind == "grip" else "slate")
        if not isinstance(color, str) or color not in PALETTE:
            raise ValueError("Farbe aus der Palette wählen: "+", ".join(PALETTE))
        if kind == "box":
            size = _triple(part.get("size"), "size", .001, 10.)
            radius = _number(part.get("radius", min(.008, min(size[:2])*.18)), "radius",
                             .0001, .5*min(size[:2]))
            depth = size[2]
        else:
            radius = _number(part.get("radius", .016), "radius", .0005, 2.)
            depth = _number(part.get("length", .128 if kind == "grip" else None), "length", .001, 10.)
        bevel = _number(part.get("bevel", min(.002, radius*.45, depth*.20)),
                        "bevel", .00002, min(.90*radius, .48*depth))
        section = "housing"
        if kind == "grip":
            key = part.get("id")
            if not isinstance(key, str) or not re.fullmatch(r"[a-z][a-z0-9_]{0,31}", key) or key in sockets:
                raise ValueError("Jeder Griff benötigt eine eindeutige id aus a-z, 0-9 und _.")
            section = key+"_grip"
            sockets[key] = dict(center=center, rotation=rotation, section=section,
                                length=depth, radius=radius)
        if mesh is None:
            continue
        mesh.section = section
        if kind == "box":
            mesh.plate(color, xyz, tuple(x*1000. for x in size), radius*1000., bevel*1000.,
                       _axes(rotation, FRONT), detail=2)
        else:
            mesh.disc(color, xyz, radius*1000., depth*1000., bevel*1000., _axes(rotation, TOP), 32)
    # A mounted control surface can be touched without a supporting handle.
    # The interaction planner still requires a real grip for carrying.
    return mesh if mesh is not None else sockets


def handles(model, geometry=None):
    if geometry is not None:
        return _custom_mesh(model, geometry)
    if model not in MODELS:
        raise ValueError(f"Unbekannte Requisite {model!r}. Eigene Geometrie angeben.")
    return {key: dict(center=center, rotation=(0., 0., 0.), section=key+"_grip",
                      length=.136 if model == "survey" else .121,
                      radius=.016 if model == "survey" else .0156)
            for key, center in zip(("main", "front"), GRIPS[model])}


def geometries(report):
    """Resolve one unambiguous geometry per model in a report or recipe."""
    if not isinstance(report, dict) or not any(k in report for k in ("clips", "layers")):
        raise ValueError("Ein Bewegungsbericht oder Rezept mit clips bzw. layers wird benötigt.")
    registry = {}
    for clip in (*report.get("clips", ()), *report.get("layers", ())):
        if not isinstance(clip, dict):
            raise ValueError("Ungültige Clipbeschreibung.")
        prop = clip.get("prop") or clip.get("interaction")
        if not prop:
            continue
        if not isinstance(prop, dict) or not isinstance(prop.get("model", "device"), str):
            raise ValueError("Ungültige Requisitenkennung.")
        model = prop.get("model", "device")
        geometry = prop.get("geometry")
        handles(model, geometry)
        if model in registry and geometry != registry[model]:
            raise ValueError(f"Verschiedene Geometrien für dieselbe Modellkennung {model!r}.")
        registry[model] = geometry
    return registry


def _assemble(model, mesh, geometry=None):
    if geometry is not None:
        return _custom_mesh(model, geometry, mesh)
    if model not in MODELS:
        raise ValueError(f"Unbekannte Requisite {model!r}. Möglich sind {', '.join(MODELS)}.")
    {"device": _scanner, "carbine": _carbine, "survey": _survey}[model](mesh)
    return mesh


def build(model, geometry=None):
    """Return PBR materials and indexed position/normal primitives in metres."""
    return _assemble(model, _Mesh(), geometry).finish()


def collision_parts(model, geometry=None):
    """The rendered convex pieces, before merging them by material."""
    class Pieces(_Mesh):
        def __init__(self):
            super().__init__()
            self.pieces = []

        def _solid(self, color, *args):
            p = self.parts.get(color, {})
            start = len(p.get("positions", ()))
            first = len(p.get("triangles", ()))
            super()._solid(color, *args)
            p = self.parts[color]
            triangles = [tuple(i-start for i in tri) for tri in p["triangles"][first:]]
            self.pieces.append(dict(section=self.section, positions=p["positions"][start:],
                                    triangles=triangles))

    return _assemble(model, Pieces(), geometry).pieces


def linear_color(rgb):
    values = (int(rgb[i:i+2], 16)/255. for i in (1, 3, 5))
    return [v/12.92 if v <= .04045 else ((v+.055)/1.055)**2.4 for v in values]


def glb_bytes(model, geometry=None):
    """Create one identity node and one mesh. No skeleton or world offsets."""
    materials, primitives_data = build(model, geometry)
    extra = dict(grips=[part["center"] for part in handles(model, geometry).values()])
    if geometry is not None:
        extra["geometry"] = geometry
    data = bytearray()
    views, accessors, primitives = [], [], []

    def buffer(rows, indices=False, bounds=False):
        offset = len(data)
        pack = struct.Struct("<3I" if indices else "<3f").pack
        for row in rows:
            data.extend(pack(*row))
        views.append(dict(buffer=0, byteOffset=offset, byteLength=len(data)-offset,
                          target=34963 if indices else 34962))
        desc = dict(bufferView=len(views)-1, componentType=5125 if indices else 5126,
                    type="SCALAR" if indices else "VEC3", count=len(rows)*(3 if indices else 1))
        if bounds:
            values = list(zip(*struct.iter_unpack("<3f", data[offset:])))
            desc.update(min=[min(v) for v in values], max=[max(v) for v in values])
        accessors.append(desc)
        return len(accessors)-1

    for p in primitives_data:
        attrs = dict(POSITION=buffer(p["positions"], bounds=True), NORMAL=buffer(p["normals"]))
        primitives.append(dict(attributes=attrs, material=p["material"],
                               indices=buffer(p["triangles"], indices=True)))
    pbr = [dict(name=m["name"], pbrMetallicRoughness=dict(
        baseColorFactor=linear_color(m["color"])+[1.],
        roughnessFactor=m["roughness"], metallicFactor=m["metallic"])) for m in materials]
    name = "MF_" + model.capitalize()
    doc = dict(asset=dict(version="2.0", generator="Motion Forge"), scene=0,
               scenes=[dict(nodes=[0])], nodes=[dict(name=name, mesh=0, extras=extra)],
               meshes=[dict(name=name, primitives=primitives)], materials=pbr,
               buffers=[dict(byteLength=len(data))], bufferViews=views, accessors=accessors)
    header = json.dumps(doc, separators=(",", ":"), allow_nan=False).encode("utf-8")
    header += b" "*(-len(header) % 4)
    return (struct.pack("<4sIII4s", b"glTF", 2, 28+len(header)+len(data), len(header), b"JSON")
            + header + struct.pack("<I4s", len(data), b"BIN\0") + data)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Eine starre Motion-Forge-Requisite als GLB exportieren.")
    parser.add_argument("--model", required=True, help="Objektname, z. B. "+", ".join(MODELS))
    parser.add_argument("--geometry", type=Path, help="Eigene Geometrie oder Motion-Forge-JSON-Bericht")
    parser.add_argument("--out", type=Path, required=True, help="Zieldatei mit Endung .glb")
    parser.add_argument("--replace", action="store_true", help="Bestehende Zieldatei ersetzen")
    args = parser.parse_args(argv)
    if args.out.suffix.lower() != ".glb":
        parser.error("Die Ausgabedatei muss auf .glb enden.")
    try:
        geometry = None
        if args.geometry:
            data = json.loads(args.geometry.read_text(encoding="utf-8-sig"))
            geometry = geometries(data)[args.model] if "clips" in data or "layers" in data else data
        payload = glb_bytes(args.model, geometry)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        if args.replace:
            with tempfile.TemporaryDirectory(dir=args.out.parent) as temp:
                path = Path(temp)/"prop.glb"
                path.write_bytes(payload)
                os.replace(path, args.out)
        else:
            with args.out.open("xb") as file:
                file.write(payload)
    except FileExistsError:
        parser.error("Ziel existiert. Anderen Pfad wählen oder --replace nutzen.")
    except (OSError, ValueError, TypeError, KeyError) as exc:
        parser.error(str(exc))
    print(f"{args.model}   {len(payload):,} Bytes   {args.out}")


if __name__ == "__main__":
    main()
