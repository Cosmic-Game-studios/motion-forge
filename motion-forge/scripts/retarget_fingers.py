"""Local fingertip constraints on a retargeted humanoid. No bone stretching."""
import math
import numpy as np
from mathutils import Quaternion, Vector
from hand_bind import TIPS
from kinematics import BIND
from retarget_surfaces import DIGITS, xyz


def ease(t):
    a = min(1., max(0., t))
    return a*a*a*(10.-15.*a+6.*a*a)


def hand_frame_delta(old, new, hand):
    return {n: (old[hand].inverted() @ new[n] @ old[n].inverted() @ old[hand]).normalized()
            for n in new if n != hand}


def apply_delta(rot, hand, correction, blend):
    if blend <= 0.:
        return
    turn = rot[hand]
    inv = turn.inverted()
    for joint, offset in correction.items():
        rot[joint] = turn @ Quaternion().slerp(offset, min(1., blend)) @ inv @ rot[joint]


def crossings_at(patch, rot, metres, points=None):
    from hand_check import tree_order, crossings
    if not len(patch.faces):
        return None
    points = (patch.offsets(rot) if points is None else points)*1000*metres
    faces = patch.faces
    tri = points[faces]
    normals = np.cross(tri[:, 1]-tri[:, 0], tri[:, 2]-tri[:, 0])
    normals /= np.maximum(1.e-12, np.linalg.norm(normals, axis=1, keepdims=True))
    hits = crossings(tri, normals, tree_order(tri))
    if not len(hits):
        return 0
    # Split normals or material seams duplicate a vertex. Adjacent triangles
    # are not evidence of one glove surface passing through a separate one.
    seam = patch.rest[faces[hits[:, 0]]][:, :, None] - patch.rest[faces[hits[:, 1]]][:, None]
    return int(np.count_nonzero(np.linalg.norm(seam, axis=-1).min(axis=(1, 2))*metres > 1.e-6))


class Opposition:
    """Solve both articulated chains with small base swings and hinge corrections.

    Follow the distal phalanges with the curl where needed. A weak diagonal
    regularizer bounds the solve when two digits approach straight extension.
    """
    def __init__(self, contact, side, digit):
        self.tr, self.geo = contact.tr, contact.geo
        self.metres, self.scale = contact.soles.metres, self.tr.scale
        self.side = side
        self.hand = side+"Hand"
        self.chains = [tuple(side+d+str(i) for i in (1, 2, 3)) for d in ("Thumb", digit)]
        self.ready = all(chain[2] in self.geo.tips and all(j in self.tr.names for j in chain)
                         for chain in self.chains)

    def point(self, rot, chain):
        a, b, c = chain
        rest = self.tr.rest
        p = rot[self.hand] @ (rest[a] - rest[self.hand])
        first = rot[a] @ (rest[b] - rest[a])
        middle = rot[b] @ (rest[c] - rest[b])
        tip = self.geo.tips[c][1]
        return p + first + middle + rot[c] @ tip, first, middle

    def source_gap(self, original):
        p, q = original
        def tip(n):
            return p[n] + q[n] @ (xyz(TIPS[n])-xyz(BIND[n]))
        return self.tr.axis @ (tip(self.chains[0][2])-tip(self.chains[1][2])) * self.scale

    def solve(self, rot, desired, middle_gain, pad_gain, finger_gain, lateral):
        """Keep both distal pads opposed while their shared contact frame turns.

        A common rotation preserves the authored pad normals relative to each
        other. Solving each fingertip independently can hit both landmarks
        exactly while one fleshy pad cuts through the side of the other.
        """
        angles = {self.hand: rot[self.hand]}
        basis = {}
        for index, chain in enumerate(self.chains):
            angles.update({n: rot[n] for n in chain})
            _, first, middle = self.point(rot, chain)
            hinge = first.cross(middle).normalized()
            if hinge.length_squared < .5:
                hinge = first.orthogonal().normalized()
            for j, (n, lever) in enumerate(zip(chain, (first, middle))):
                weight = (middle_gain if j else 1.) * (finger_gain if index else 1.)
                transverse = hinge.cross(lever).normalized()
                basis[n] = ((hinge, weight), (transverse, weight*(lateral if index else 1.)))
        x, y = [chain[2] for chain in self.chains]
        shared = Quaternion()
        for _ in range(25):
            columns, dofs = [], []
            error = shared @ desired
            for index, chain in enumerate(self.chains):
                sign = 1 if not index else -1
                p, first, middle = self.point(angles, chain)
                error -= p*sign
                for j, (n, lever) in enumerate(zip(chain, (first, middle))):
                    for axis, weight in basis[n]:
                        dofs.append((axis, weight, n, j))
                        columns.append(tuple(axis.cross(lever)*(sign*weight/self.scale)))
            pair = angles[x] @ self.geo.tips[x][1] - angles[y] @ self.geo.tips[y][1] - shared @ desired
            for axis in (Vector((1, 0, 0)), Vector((0, 1, 0)), Vector((0, 0, 1))):
                dofs.append((axis, pad_gain, None, 2))
                columns.append(tuple(axis.cross(pair)*(pad_gain/self.scale)))
            if error.length < .000005*self.scale:
                break
            jac = np.asarray(columns).T
            step = jac.T @ np.linalg.solve(jac @ jac.T + np.eye(3)*.000003,
                                          np.asarray(error)/self.scale)
            for angle, (axis, weight, n, j) in zip(step, dofs):
                delta = Quaternion(axis, float(max(-.16, min(.16, angle*weight))))
                limit = math.radians((24., 34., 31.)[j])
                if n is None:
                    shared = (delta @ shared).normalized()
                    if shared.angle > limit:
                        shared = Quaternion().slerp(shared, limit/shared.angle)
                    angles[x], angles[y] = shared @ rot[x], shared @ rot[y]
                    continue
                target = (delta @ angles[n]).normalized()
                difference = (target @ rot[n].inverted()).normalized()
                if difference.w < 0:
                    difference.negate()
                angles[n] = (rot[n].slerp(target, limit/difference.angle)
                             if difference.angle > limit else target)
        p, q = [self.point(angles, chain)[0] for chain in self.chains]
        return angles, (p-q).length

    def fit(self, rot, original):
        target = self.source_gap(original)
        patch = self.geo.hands[self.side]
        p, q = [self.point(rot, c)[0] for c in self.chains]
        if (p-q-target).length < .00010*self.scale:
            return {}, (p-q).length, None
        # A tiny positive pad separation accommodates independently triangulated
        # tips. Keep the candidate with the fewest crossings, then the least gap.
        normal = target.normalized()
        if normal.length_squared < .5:
            normal = (p-q).normalized()
        best = None
        for clearance, *weights in (
            (.00011, .65, .35, .8, .14), (.00015, .95, .75, .9, .06),
            (.00024, 1.3, 1.3, .75, .14), (.00024, .5, 1.3, 1.2, 0.),
            (.00031, 1.3, 2.1, 1.2, 0.), (.0004, 2.4, 1.3, .75, .14)):
            angles, gap = self.solve(rot, normal*max(target.length, clearance*self.scale), *weights)
            count = crossings_at(patch, {**rot, **angles}, self.metres)
            score = (count or 0, gap)
            if best is None or score < best[0]:
                best = (score, hand_frame_delta(rot, angles, self.hand))
            if not count and gap < .00045*self.scale:
                break
        return best[1], best[0][1], best[0][0]


def oppose(contact, clip, samples, fps, enabled=True):
    events = [v for v in clip.get("events", []) if v.get("event") == "opposition"]
    if not events:
        return
    records = []
    for event in events:
        side, digit = event.get("side", "").title(), event.get("digit", "")
        frame = round(float(event.get("time", -1.))*fps)
        if side not in ("Left", "Right") or digit not in DIGITS[1:] or not 0 <= frame < len(samples):
            raise ValueError(f"Bad opposition marker {event}")
        solver = Opposition(contact, side, digit)
        row = dict(side=side, digit=digit, frame=frame, measured=solver.ready)
        records.append(row)
        if not solver.ready:
            continue
        anchor = samples[frame][1]
        if enabled:
            correction, gap, count = solver.fit(anchor, clip["poses"][frame])
        else:
            p, q = [solver.point(anchor, chain)[0] for chain in solver.chains]
            correction, gap, count = {}, (p-q).length, None
        row.update(corrected=bool(correction), predicted_gap_mm=round(gap*solver.metres*1000., 6),
                   predicted_crossings=count)
        if not correction:
            continue
        other = [abs(float(e["time"])-float(event["time"])) for e in events
                 if e is not event and e.get("side", "").title() == side]
        radius = max(1., min(.39, min(other, default=1.)*.5)*fps)
        for j in range(max(0, frame-math.ceil(radius)), min(len(samples), frame+math.ceil(radius)+1)):
            u = abs(j-frame)/radius
            blend = 1.-ease((u-.58)/.42)
            apply_delta(samples[j][1], solver.hand, correction, blend)
    clip["opposition"] = records
