"""Glove contact on the deformed Aero mesh. All distances in this file are mm.

The verifier uses the generated triangles, including ridges, caps and bevels.
No grip axis, IK targets or finger capsules stand in for the actual surface.
"""
import math
import numpy as np


PADS = ("Palm", "Thumb", "Index", "Middle", "Ring", "Little")


def _dot(a, b):
    return np.einsum("...i,...i->...", a, b)


def _ratio(a, b):
    return np.divide(a, b, where=b > 1e-18, out=np.zeros_like(a))


def _face_projection(triangles, point):
    """Unconstrained barycentric projection onto a triangle's plane."""
    origin = triangles[:, 0]
    b, c = triangles[:, 1]-origin, triangles[:, 2]-origin
    r = point-origin
    u, v, w = _dot(b, b), _dot(b, c), _dot(c, c)
    d, e = _dot(b, r), _dot(c, r)
    det = u*w-v*v
    i, j = _ratio(w*d-v*e, det), _ratio(u*e-v*d, det)
    projected = origin+i[:, None]*b+j[:, None]*c
    return projected, (det > 1.e-18) & (i >= 0.) & (j >= 0.) & (i+j <= 1.)


def closest_pair(a, b):
    """Closest points on A and B for the closest pair of aligned triangles.

    Closed triangles attain their minimum on a vertex and a face, an edge
    and an edge, or intersect. Parallel cases reduce to vertex-edge distance.
    """
    best = [math.inf, None, None, None]

    def update(x, y, valid, reverse=False):
        diff = x-y
        score = np.where(valid, _dot(diff, diff), np.inf)
        i = score.argmin()
        if score[i] < best[0]:
            p, q = (y, x) if reverse else (x, y)
            best[:] = [float(score[i]), int(i), p[i].copy(), q[i].copy()]

    for src, dst, swap in ((a, b, False), (b, a, True)):
        base = dst[:, 0]
        normal = np.cross(dst[:, 1]-base, dst[:, 2]-base)
        for i in range(3):
            p = src[:, i]
            q, inside = _face_projection(dst, p)
            update(p, q, inside, swap)
            # A segment through a triangle's interior gives distance zero.
            r = src[:, (i+1) % 3]
            d, e = _dot(p-base, normal), _dot(r-base, normal)
            cross = (d*e <= 0.) & (np.abs(d-e) > 1.e-13)
            if cross.any():
                u = np.divide(d, d-e, where=cross, out=np.zeros_like(d))
                x = p+u[:, None]*(r-p)
                _, inside = _face_projection(dst, x)
                hits = np.flatnonzero(cross & inside)
                if len(hits):
                    k = int(hits[0])
                    return 0., k, x[k].copy(), x[k].copy()

            for j in range(3):
                q = dst[:, j]
                edge = dst[:, (j+1) % 3]-q
                t = np.clip(_ratio(_dot(p-q, edge), _dot(edge, edge)), 0., 1.)
                update(p, q+t[:, None]*edge, True, swap)

    for i in range(3):
        p = a[:, i]
        u = a[:, (i+1) % 3]-p
        uu = _dot(u, u)
        for j in range(3):
            q = b[:, j]
            v = b[:, (j+1) % 3]-q
            vv, uv = _dot(v, v), _dot(u, v)
            d, e = _dot(u, q-p), _dot(v, q-p)
            det = uu*vv-uv*uv
            s, t = _ratio(d*vv-e*uv, det), _ratio(d*uv-e*uu, det)
            valid = (det > 1.e-18) & (s >= 0.) & (s <= 1.) & (t >= 0.) & (t <= 1.)
            update(p+s[:, None]*u, q+t[:, None]*v, valid)
    return math.sqrt(best[0]), *best[1:]


def _barycentric(triangle, point):
    m = (triangle[1:]-triangle[0]).T
    b, c = np.linalg.lstsq(m, point-triangle[0], rcond=None)[0]
    v = np.maximum(0., np.array((1.-b-c, b, c)))
    return v/v.sum()


class Surface:
    """A union of chosen prop surfaces. AABBs eliminate impossible pairs."""

    def __init__(self, pieces):
        self.tri = np.concatenate([
            1000.*np.asarray(p["positions"], dtype=float)[p["triangles"]] for p in pieces
        ])
        self.low = self.tri.min(axis=1)
        self.high = self.tri.max(axis=1)
        self.lo, self.hi = self.low.min(axis=0), self.high.max(axis=0)
        self.points = np.unique(self.tri.reshape(-1, 3), axis=0)

    def nearest(self, hand):
        low, high = hand.min(axis=1), hand.max(axis=1)
        # A true vertex pair gives a safe initial upper bound. This is purely
        # an optimisation. The final feature pair may be far from any vertex.
        center = (self.lo+self.hi)*.5
        d = hand.mean(axis=1)-center
        likely = hand[_dot(d, d).argsort()[:16]].reshape(-1, 3)
        bound = np.inf
        for start in range(0, len(self.points), 512):
            dx = likely[:, None]-self.points[None, start:start+512]
            bound = min(bound, _dot(dx, dx).min())
        bound = math.sqrt(bound)+1.e-7
        where = np.flatnonzero(((high+bound >= self.lo) & (low-bound <= self.hi)).all(axis=1))
        best = math.inf
        answer = None
        for start in range(0, len(where), 48):
            rows = where[start:start+48]
            for at in range(0, len(self.tri), 512):
                span = slice(at, at+512)
                delta = np.maximum(0., np.maximum(low[rows, None]-self.high[span],
                                                  self.low[span]-high[rows, None]))
                u, v = np.nonzero(_dot(delta, delta) <= bound*bound)
                if not len(u):
                    continue
                distance, i, p, q = closest_pair(hand[rows[u]], self.tri[v+at])
                if distance < best:
                    best = distance
                    bound = distance+1.e-7
                    face = int(rows[u[i]])
                    answer = (distance, face, _barycentric(hand[face], p), q)
                    if not distance:
                        return answer
        if answer is None:
            raise ValueError("Keine gültigen Dreiecke für die Auflageprüfung.")
        return answer


def glove_patches(actor, joints, weights):
    """Assign guard-free skin triangles by the strongest averaged influence."""
    faces = actor.triangles[:actor.body_indices].reshape(-1, 3)
    assigned = np.zeros((len(faces), actor.nj))
    for v in range(3):
        np.add.at(assigned, (np.arange(len(faces))[:, None], joints[faces[:, v]]), weights[faces[:, v]])
    owner = actor.joints[assigned.argmax(axis=1)]
    result = {}
    for side in ("left", "right"):
        patches = {}
        for pad in PADS:
            key = side.title()+("Hand" if pad == "Palm" else pad)
            ids = [idx for name, idx in actor.bones.items() if name.startswith(key)]
            patches[pad] = faces[np.isin(owner, ids)]
        result[side] = patches
    return result


def required_pads(grip):
    if "pads" in grip:
        return tuple(grip["pads"])
    return tuple(p for p in PADS if not (p == "Index" and grip.get("shape") == "ready"))


def intervals(clip, duration, pieces):
    prop = clip["prop"]
    start, end = prop.get("attached", (0., duration))
    contacts = prop.get("contacts")
    if contacts is None:
        contacts = [dict(g, side=side, start=start, end=end) for side, g in prop["grips"].items()]
    # Older recipes contain only a grip centre. Select the corresponding
    # handle by distance to its actual pieces, never by the hand's side.
    table = {}
    for p in pieces:
        table.setdefault(p["section"], []).append(p)
    for c in contacts:
        if c.get("section"):
            key = c["section"]
        else:
            handles = [k for k in table if k.endswith("_grip")] or list(table)
            center = np.asarray(c["center"])
            def distance(k):
                return min(np.linalg.norm(np.mean(p["positions"], axis=0)-center) for p in table[k])
            key = min(handles, key=distance)
        if key not in table:
            raise ValueError(f"Unbekannter Kontaktbereich {key!r}.")
        yield c, key, table[key]


class TouchCheck:
    """Maximum true surface gap of each loaded pad throughout every grip."""

    # A previous pair of points is still a valid upper bound at the next
    # sample, even as the mesh bends. Re-solve when it could change the max.
    epsilon_mm = .0005

    def __init__(self, clip, duration, pieces, patches, tolerance_mm):
        self.clip = clip
        self.patches = patches
        self.tolerance = tolerance_mm
        self.rows = []
        surfaces = {}
        for c, section, parts in intervals(clip, duration, pieces):
            if section not in surfaces:
                surfaces[section] = Surface(parts)
            side = c["side"]
            pads = required_pads(c)
            if not pads or any(k not in PADS for k in pads):
                raise ValueError(f"Ungültige Auflageflächen für {side}: {pads}.")
            row = dict(side=side, start=float(c["start"]), end=float(c["end"]),
                       shape=c.get("shape", "grip"), section=section,
                       samples=0, required=list(pads), gaps={})
            if c.get("socket"):
                row["socket"] = c["socket"]
            self.rows.append((row, surfaces[section], {}))

    def sample(self, cloud, frame, time):
        for row, surface, witnesses in self.rows:
            if not row["start"]-1.e-6 <= time <= row["end"]+1.e-6:
                continue
            side = row["side"]
            track = self.clip["wrist_targets"][side]
            i = int(frame)
            weight = track[i][3]
            if frame > i:
                weight += (frame-i)*(track[i+1][3]-weight)
            if weight < 1.-1.e-7:
                continue
            row["samples"] += 1
            for pad, faces in self.patches[side].items():
                if row["shape"] == "press" and pad not in row["required"]:
                    continue
                if not len(faces):
                    raise ValueError(f"Keine Oberflächen für {side} {pad}.")
                prior = row["gaps"].get(pad)
                if prior:
                    indices, bary, point = witnesses[pad]
                    upper = float(np.linalg.norm(bary @ cloud[indices]-point))
                    if upper <= prior["max_gap_mm"]+self.epsilon_mm and (
                            self.tolerance is None or upper <= self.tolerance or
                            prior["max_gap_mm"] > self.tolerance):
                        continue
                gap, face, bary, point = surface.nearest(cloud[faces])
                witnesses[pad] = faces[face], bary, point
                if not prior or gap > prior["max_gap_mm"]:
                    row["gaps"][pad] = dict(max_gap_mm=gap, time_s=round(float(time), 7),
                        hand_mm=(bary @ cloud[faces[face]]).round(5).tolist(), prop_mm=point.round(5).tolist())

    def finish(self):
        rows = []
        for row, _, _ in self.rows:
            checked = row["samples"] > 0
            value = max((row["gaps"][pad]["max_gap_mm"] for pad in row["required"]), default=0.) if checked else None
            row["max_required_gap_mm"] = round(value, 6) if checked else None
            row["passed"] = None if self.tolerance is None else checked and value <= self.tolerance
            for gap in row["gaps"].values():
                gap["max_gap_mm"] = round(gap["max_gap_mm"], 6)
            rows.append(row)
        return rows
