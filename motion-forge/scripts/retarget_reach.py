"""Coordinated reach for body, wrist and floor contacts. Blender 5.2.

The six unknowns are a translation of the pelvis and a body swing distributed
along the spine. Inequality projections only activate near limits. Actual limb
lengths, authored elbow/knee planes and root tracks remain unchanged.
"""
import math
import numpy as np
from mathutils import Quaternion, Vector
from retarget_surfaces import ContactGeometry, SIDES, ground_point, ground_cloud, source_knee, xyz
from retarget_fingers import ease

UP = Vector((0., 0., 1.))
AXES = tuple(Vector(row) for row in ((1., 0., 0.), (0., 1., 0.), (0., 0., 1.)))


def cap(v, limit):
    if v.length_squared > limit*limit:
        return v.normalized()*limit
    return v


def rotation(vector, amount=1.):
    a = vector.length
    return Quaternion(vector/a, a*amount) if a > 1.e-7 and amount else Quaternion()


def smooth(xs, fps, loop):
    # Keep the two end samples of cyclic clips identical. The second projection
    # restores exact contacts after filtering the slowly varying compensation.
    half = max(1, round(.055*fps))
    weights = [math.cos(i*math.pi/(2*half+2))**2 for i in range(-half, half+1)]
    last = len(xs)-1
    norm = sum(weights)
    def index(i):
        return i % last if loop else min(last, max(i, 0))
    return [sum((xs[index(i+j-half)] * w for j, w in enumerate(weights)), Vector())/norm
            for i in range(last+1)]


class ContactSolver:
    def __init__(self, rig, transfer, soles, source):
        self.tr, self.soles, self.source = transfer, soles, source
        self.rest, self.scale, self.up = transfer.rest, transfer.scale, transfer.up
        self.geo = ContactGeometry(rig, transfer, soles)
        soles.surfaces = self.geo.feet
        self.reference_knees = {}
        self.spine = [n for n in ("Spine", "Chest", "UpperChest") if n in transfer.names]
        self.lean = {n: (i+1)/len(self.spine) for i, n in enumerate(self.spine)}
        for key, (a, b, fraction) in transfer.blends.items():
            self.lean[key] = (1.-fraction)*self.lean.get(a, 0.)+fraction*self.lean.get(b, 0.)
        self.arm_data = {}
        self.leg_data = {}
        for side in SIDES:
            limb = [side+n for n in ("UpperArm", "LowerArm", "Hand")]
            leg = [side+n for n in ("UpperLeg", "LowerLeg", "Foot")]
            def lengths(names):
                return [(self.rest[k]-self.rest[j]).length for j, k in zip(names, names[1:])]
            self.arm_data[side] = (limb, sum(lengths(limb)))
            self.leg_data[side] = (leg, sum(lengths(leg)))

    def _palm(self, clip, i, rot, side, row):
        """Ground contact is defined by the visible support, not a generic wrist height."""
        if clip.get("prop") or side not in self.geo.hands:
            return
        requested = row["goal"]
        travel = clip["travel"][i]
        ground = self.geo.ground + ground_point(self.soles, clip["terrain"], requested, travel)
        z = requested.dot(self.up)-ground
        if not -.002 < z/self.scale < .065:
            return
        # A low wrist by itself could be a free gesture. Require an authored
        # planted palm: fixed target, closed support interval and horizontal hand.
        p = clip["poses"][i][0]
        fingers = [p[side+d+"1"] for d in ("Index", "Middle", "Ring", "Little")]
        if abs(sum(x.z for x in fingers)*.25-p[side+"Hand"].z) > .032:
            return
        if max(x.z for x in fingers)-min(x.z for x in fingers) > .035:
            return
        near = clip["wrists"][min(i+1, clip["last"]) if i == 0 else i-1].get(side)
        if not near or (near.get("requested", near["goal"])-requested).length > .003*self.scale:
            near = clip["wrists"][min(i+1, clip["last"])].get(side)
            if not near or (near.get("requested", near["goal"])-requested).length > .003*self.scale:
                return
        patch = self.geo.palms[side]
        low = patch.lowest(rot, self.up)
        correction = -low-z
        if abs(correction) > .045*self.scale:
            return
        row["palm"] = True
        row["palm_ground"] = ground
        if abs(correction) > .0002*self.scale:
            row.setdefault("requested", requested)
            row["goal"] = requested+self.up*correction

    def _transitions(self, clip, samples, fps):
        """A contact flag can switch from 0 to 1 in a single sample.

        For a hand that actually approaches its goal in the source clip,
        prepare the arm on the free side of this edge. Carry the trajectory
        of the animated wrist, never the dormant zero-weight target values.
        Smoothly keyed weights and deliberate spatial cuts are left alone.
        """
        paths = clip["wrists"]
        span = max(3, round(.37*fps))
        for side in SIDES:
            hand = side+"Hand"
            active = [side in rows for rows in paths]
            for i, enabled in enumerate(active):
                if not enabled:
                    continue
                row = paths[i][side]
                if row["weight"] < .99999:
                    continue
                for step in (-1, 1):
                    if not 0 <= i+step < len(paths) or active[i+step]:
                        continue
                    p = clip["poses"][i][0][hand]
                    source = self.soles.origin+(self.tr.axis @ p)*self.scale
                    if (source-row.get("requested", row["goal"])).length > .008*self.scale:
                        continue
                    self._palm(clip, i, samples[i][1], side, row)
                    offset = row["goal"]-source
                    for d in range(1, span):
                        k = i+d*step
                        if not 0 <= k < len(paths) or active[k]:
                            break
                        weight = 1.-ease((d/span-.12)/.88)
                        if paths[k].get(side, {}).get("weight", 0.) >= weight:
                            continue
                        wrist = clip["poses"][k][0][hand]
                        goal = self.soles.origin+(self.tr.axis @ wrist)*self.scale+offset
                        if row.get("palm") and side in self.geo.hands:
                            low = self.geo.hands[side].lowest(samples[k][1], self.up)
                            floor = self.geo.ground+ground_point(self.soles, clip["terrain"], goal,
                                                               clip["travel"][k])
                            goal += self.up*max(0., floor-goal.dot(self.up)-low)
                        paths[k][side] = dict(goal=goal, weight=weight, transition=True)

    def _knee_contact(self, clip, i, side):
        if side not in self.geo.knees:
            return None
        p, q = clip["poses"][i]
        knee = p[side+"LowerLeg"]
        travel = clip["travel"][i]
        floor = ground_point(self.soles, clip["terrain"],
                             self.soles.origin+(self.tr.axis @ knee)*self.scale, travel)
        if knee.z-floor/self.scale > .27:
            return None
        if side not in self.reference_knees:
            self.reference_knees[side] = source_knee(self.source, side)
        source = self.reference_knees[side]
        if source is None:
            return None
        gap = knee.z + source.lowest(q, UP)-floor/self.scale
        if gap > .18:
            return None
        # Preserve a true kneeling contact and smoothly relinquish the soft
        # equality as the pad rises. A collision constraint stays active.
        clip.setdefault("_knees", {}).setdefault(i, {})[side] = max(0., gap)*self.scale
        return max(0., gap)*self.scale, self.geo.ground+floor

    def _shoulder(self, side, rot):
        n = side+"UpperArm"
        parts = []
        while n != "Hips":
            parent = self.tr.parents[n]
            weight = self.lean.get(parent, 1. if parent == side+"Shoulder" else 0.)
            parts.append((weight, rot[parent] @ (self.rest[n]-self.rest[parent])))
            n = parent
        return parts

    def _frame(self, clip, i, pos, rot, use_wrists):
        arms, legs, pads = [], [], []
        for key, (a, b, fraction) in self.tr.blends.items():
            rot[key] = rot[a].slerp(rot[b], fraction)
        for side in SIDES:
            (thigh, shin, foot), length = self.leg_data[side]
            center = pos["Hips"] + rot["Hips"] @ (self.rest[thigh]-self.rest["Hips"])
            aim = pos[foot]-center
            natural = (rot[thigh] @ (self.rest[shin]-self.rest[thigh]) +
                       rot[shin] @ (self.rest[foot]-self.rest[shin]))
            # A correction near full extension otherwise produces a sharp
            # square-root cusp in the knee angle. Retain the source bend
            # unchanged for an already matching chain.
            reserve = .0018*self.scale*ease((aim-natural).length/(.003*self.scale))
            legs.append((aim, length, reserve))
            pad = self._knee_contact(clip, i, side)
            if pad:
                pads.append((side, center, pad))
            row = clip["wrists"][i].get(side) if use_wrists else None
            if not row:
                continue
            if not row.get("transition") and not row.get("palm"):
                self._palm(clip, i, rot, side, row)
            (a, b, c), length = self.arm_data[side]
            fk = rot[a] @ (self.rest[b]-self.rest[a]) + rot[b] @ (self.rest[c]-self.rest[b])
            parts = self._shoulder(side, rot)
            pivot = self.tr.parents[a] == side+"Shoulder"
            arms.append((parts, pivot, row["goal"]-pos["Hips"], fk, row["weight"], length))
        return legs, arms, pads

    def _pad_height(self, side, center, pos, rot, move):
        names, _ = self.leg_data[side]
        thigh, shin, foot = names
        temp = {k: rot[k] for k in ("Hips", thigh, shin)}
        self.tr.solve_leg(side, {"Hips": pos["Hips"]+move, foot: pos[foot]}, temp)
        knee = center + move + temp[thigh] @ (self.rest[shin]-self.rest[thigh])
        return knee.dot(self.up) + self.geo.knees[side].lowest(temp, self.up)

    def _project(self, frame, pos, rot, move, swing, repeat):
        legs, arms, pads = frame
        s = self.scale
        epsilon = .00001*s
        iterations = (22 if repeat else 12) if pads and arms else (10 if repeat else 7)
        # A hand that is physically out of reach must not force a supporting
        # knee through the floor. Finish at the lower-body constraints.
        for iteration in range(iterations+(7 if pads and arms else 0)):
            change = 0.
            for parts, pivot, goal, fk, weight, length in (arms if iteration < iterations else ()):
                shoulder, arm = move.copy(), Vector()
                for j, (factor, rest) in enumerate(parts):
                    delta = rotation(swing, factor) @ rest
                    if j == 0:
                        clavicle = delta
                    shoulder += delta
                    arm += factor*delta
                v = fk.lerp(goal-shoulder, weight)
                distance = v.length
                reserve = (.003 if repeat else .007)*s
                if distance < length-reserve or (v-fk).length < .00004*s:
                    continue
                credit = 0.
                if pivot and clavicle.length > epsilon and v.length > epsilon:
                    axis = clavicle.cross(v)
                    if axis.length > epsilon*epsilon:
                        # The remaining clavicle range absorbs small errors and
                        # stabilizes the elbow near the boundary of its reach.
                        shift = Quaternion(axis.normalized(), math.radians(7)*weight) @ clavicle
                        credit = max(0., distance-(v+clavicle-shift).length)
                deficit = distance-length+reserve-credit
                if deficit <= epsilon:
                    continue
                normal = v.normalized()
                torque = arm.cross(normal)
                lean_limit = math.radians(26.)
                # As the spine reaches its cap, the blocked direction no
                # longer contributes to the arm Jacobian. Let the pelvis
                # cover the remainder within its own support constraints.
                if swing.length > .90*lean_limit and torque.dot(swing) > 0.:
                    u = swing.normalized()
                    torque -= u*torque.dot(u)*ease((swing.length/lean_limit-.90)/.10)
                compliance = (4.8/s)**2
                step = deficit*min(1., weight*2.) / (1. + compliance*torque.length_squared)
                move += normal*step
                swing += torque*(step*compliance)
                swing = cap(swing, lean_limit)
                change = max(change, deficit)
            for side, center, (desired, ground) in pads:
                low = self._pad_height(side, center, pos, rot, move)
                correction = desired+ground-low
                if low >= ground:
                    f = min(1., max(0., (desired/s-.002)/.036))
                    correction *= 1.-f*f*(3.-2.*f)
                if abs(correction) <= epsilon:
                    continue
                h = .00035*s
                grad = Vector([(self._pad_height(side, center, pos, rot, move+axis*h)-low)/h
                               for axis in AXES])
                if grad.length_squared > .015:
                    move += cap(grad * (correction/grad.length_squared), .024*s)
                    change = max(change, abs(correction))
            move = cap(move, .15*s)
            # Orthogonal projection onto both leg-reach balls also works for
            # horizontal floor poses in which lowering the pelvis cannot help.
            for ankle, length, reserve in legs:
                v = ankle-move
                excess = v.length-length+reserve*(1. if repeat else 2.)
                if excess > epsilon:
                    move += v.normalized()*(excess+.00008*s)
                    change = max(change, excess)
            move = cap(move, .15*s)
            if change <= epsilon:
                break
        return move, swing

    def _apply(self, rot, wrists, move, swing, pos):
        pos["Hips"] += move
        if swing.length < 1.e-7:
            return
        for joint in self.spine:
            rot[joint] = rotation(swing, self.lean[joint]) @ rot[joint]
        # Preserve the authored gaze. Free arms follow the chest while
        # constrained hands keep their world orientation.
        if "Neck" in rot:
            rot["Neck"] = rotation(swing, .42) @ rot["Neck"]
        for side in SIDES:
            weight = wrists.get(side, {}).get("weight", 0.)
            for n in self.tr.names:
                if n.startswith(side) and n[len(side):] not in ("UpperLeg", "LowerLeg", "Foot", "Toes"):
                    factor = 1. if n.endswith(("Shoulder", "UpperArm", "LowerArm")) else 1.-weight
                    rot[n] = rotation(swing, factor) @ rot[n]

    def _steps(self, clip, samples, fps):
        """Anticipate each riser before the toe crosses its vertical plane.

        A downward point probe at integer keys alone can miss the leading edge
        as well as producing an abrupt correction. Sweep each free interval
        with a narrow edge margin, then spread the lift into the free swing.
        """
        terrain = clip["terrain"]
        if not terrain or not terrain.get("boxes"):
            return
        width = max(2, round(.095*fps))
        max_lift = 0.
        for side, patch in self.geo.feet.items():
            foot = side+"Foot"
            mask = clip["support"][side]
            free = [not support for support in mask]
            original = clip["_lifts"][side]
            heights = [v if free[j] else 0. for j, v in enumerate(original)]
            def surface(j):
                pos, rot, _ = samples[j]
                return patch.offsets(rot)+np.asarray(pos[foot]+clip["travel"][j])
            previous = None
            for j in range(1, len(samples)):
                if not free[j-1] and not free[j]:
                    previous = None
                    continue
                p = surface(j-1) if previous is None else previous
                previous = q = surface(j)
                step = q-p
                margin = .0006 + np.sqrt((step*step).sum(axis=1).max())/(8.*self.scale)
                for u in (.25, .50, .75):
                    points = p+step*u
                    ground = ground_cloud(self.soles, terrain, points, Vector(), margin)
                    need = float((ground+patch.ground-points @ np.asarray(self.up)).max())
                    if need < .00004*self.scale:
                        continue
                    fraction = (1.-u)*free[j-1]+u*free[j]
                    correction = min(.08*self.scale, need/fraction+.0003*self.scale)
                    for k in (j-1, j):
                        if free[k]:
                            heights[k] = max(heights[k], original[k]+correction)
            for i, h in enumerate(heights):
                if not free[i]:
                    continue
                for sign in (-1, 1):
                    for j in range(1, width):
                        k = i+sign*j
                        if not 0 <= k < len(samples) or not free[k]:
                            break
                        h = max(h, heights[k]*math.cos(j*math.pi/(2*width))**2)
                samples[i][0][foot] += self.up*(h-original[i])
                max_lift = max(max_lift, h)
        clip["step_lift_mm"] = round(max_lift*self.soles.metres*1000., 5)

    def balance(self, clip, samples, fps, use_wrists):
        self._steps(clip, samples, fps)
        if use_wrists:
            self._transitions(clip, samples, fps)
        plans, moves, swings = [], [], []
        for i, (pos, rot, _) in enumerate(samples):
            frame = self._frame(clip, i, pos, rot, use_wrists)
            move, swing = self._project(frame, pos, rot, Vector(), Vector(), False)
            plans.append(frame)
            moves.append(move)
            swings.append(swing)
        filtered = smooth(moves, fps, clip["loop"]), smooth(swings, fps, clip["loop"])
        translated, rotated = 0., 0.
        for i, (pos, rot, _) in enumerate(samples):
            move, swing = self._project(plans[i], pos, rot, filtered[0][i], filtered[1][i], True)
            translated = max(translated, move.length*self.soles.metres*1000.)
            rotated = max(rotated, math.degrees(swing.length))
            self._apply(rot, clip["wrists"][i] if use_wrists else {}, move, swing, pos)
        clip["balance"] = {"max_pelvis_shift_mm": round(translated, 5),
                           "max_spine_correction_deg": round(rotated, 5)}
        if "step_lift_mm" in clip:
            clip["balance"]["max_step_lift_mm"] = clip["step_lift_mm"]
