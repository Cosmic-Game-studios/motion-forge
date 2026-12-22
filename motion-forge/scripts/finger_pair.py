"""Fit two approaching open hands to a shared plane without moving either wrist."""
import math
from functools import lru_cache

from finger_geometry import Patch, glove, too_close, touching
from hands import DIGITS, curl_hand
from kinematics import (
    BIND, Sample, SIDES, X, Y, ZERO, add, clamp, dot, euler, inv, length, lerp,
    mul, qdot, qmul, rotate, rz, slerp, sub, unit,
)


@lru_cache(maxsize=2)
def _flat(side, sign):
    """Uncup the glove, preserving the fan and the natural thumb web."""
    pose = Sample(ZERO, BIND["Hips"], {})
    curl_hand(pose, side, "open")
    rotations = pose.rotations
    rotations[side+"Thumb1"] = euler(sign*27., -10., sign*11.)
    for digit, extension in zip(DIGITS[1:], (1., 1., 2.5, 7.)):
        base = side+digit+"1"
        rotations[base] = qmul(rz(sign*extension), rotations[base])
    return rotations


def _pose(a, b, t):
    return Sample(lerp(a.root, b.root, t), lerp(a.hips, b.hips, t),
                  {n: slerp(q, b.rotations[n], t) for n, q in a.rotations.items()})


class ContactHand:
    def __init__(self, side, sign, sample, p, q, normal):
        self.geometry = glove(side)
        self.q = q[side+"Hand"]
        self.origin = mul(p[side+"Hand"], 1000.)
        self.axis = rotate(inv(self.q), mul(normal, sign))
        self.start = sample.rotations
        self.end = _flat(side, sign)
        self.matrices = self.geometry.palette(self.start)[0]
        self.support = self.geometry.support(self.matrices, self.axis, (*DIGITS, "Palm"))
        self.reach = max(self.support.values())
        self._hulls = {}

    def hull(self, part):
        if part not in self._hulls:
            p = self.geometry.points(self.matrices, part)
            self._hulls[part] = Patch([add(self.origin, rotate(self.q, point)) for point in p])
        return self._hulls[part]

    def minimum(self):
        # Keep the existing wrist pose. Only finger channels can change.
        pose = dict(self.start, **self.end)
        matrices = self.geometry.palette(pose)[0]
        other = self.geometry.support(matrices, self.axis, (*DIGITS, "Palm"))
        return max(self.support["Palm"], other["Palm"],
                   *(min(self.support[d], other[d]) for d in DIGITS))

    def fit(self, bound):
        output = {}
        for d in DIGITS:
            if self.support[d] <= bound:
                continue
            names = self.geometry.names[d]
            lo, hi = 0., 1.
            pose = self.start.copy()
            for _ in range(11):
                u = (lo+hi)*.5
                for n in names:
                    pose[n] = slerp(self.start[n], self.end[n], u)
                matrices = self.geometry.palette(pose)[0]
                if self.geometry.support(matrices, self.axis, (d,))[d] > bound:
                    lo = u
                else:
                    hi = u
            output[d] = hi
        return output

    def patches(self, amounts, ratio, parts):
        pose = self.start.copy()
        for d, amount in amounts.items():
            for n in self.geometry.names[d]:
                pose[n] = slerp(self.start[n], self.end[n], ratio*amount)
        matrices = self.geometry.palette(pose)[0]
        result = {}
        for part in parts:
            p = self.geometry.points(matrices, part)
            world = [add(self.origin, rotate(self.q, point)) for point in p]
            result[part] = ([Patch(world)] if part == "Palm" else self.geometry.patches(world, part))
        return result


def _intersect(a, b, distance):
    # A tilted or staggered pair can have overlapping support planes without
    # meeting at corresponding places. Remove such candidates before fitting.
    for i, x in a.support.items():
        for j, y in b.support.items():
            if x+y > distance+.0001 and too_close(a.hull(i), b.hull(j), 0.):
                return True
    return False


def _staggered(a, b, distance, fit):
    """Recover a light contact when the two palms do not line up exactly."""
    candidates = [(i, j) for i, x in a.support.items() for j, y in b.support.items()
                  if x+y > distance-.4]
    left = {i for i, _ in candidates}
    right = {j for _, j in candidates}

    def close(t, gap):
        l = a.patches(fit[0], t, left)
        r = b.patches(fit[1], t, right)
        return any(touching(l[i], r[j], gap) for i, j in candidates)

    if not close(0., 0.):
        return None
    low, high = 0., 1.
    for _ in range(10):
        mid = (low+high)*.5
        if close(mid, .14):
            low = mid
        else:
            high = mid
    return tuple({k: v*high for k, v in hand.items()} for hand in fit)


def _fit_pair(clip, sample, t, fk):
    p, q = fk
    delta = sub(p["RightHand"], p["LeftHand"])
    if length(delta) > .235:
        return None
    left, right = q["LeftHand"], q["RightHand"]
    inward_l, inward_r = mul(rotate(left, X), -1.), rotate(right, X)
    if dot(inward_l, inward_r) > -.85 or dot(rotate(left, Y), rotate(right, Y)) < .70:
        return None
    normal = unit(sub(inward_l, inward_r))
    separation = dot(delta, normal)
    stagger = length(sub(delta, mul(normal, separation)))
    if separation < 0. or stagger > .145:
        return None
    for side, sign in SIDES:
        # A fist, an opposing fingertip or an explicit grip is not a clap.
        # Keep articulated poses intact for the independent surface check.
        for n, goal in _flat(side, sign).items():
            minimum = .85 if "Thumb" in n else .925
            if abs(qdot(sample.rotations[n], goal)) < minimum:
                return None
    distance = 1000.*separation
    a, b = [ContactHand(side, sign, sample, p, q, normal) for side, sign in SIDES]
    if a.reach+b.reach <= distance or not _intersect(a, b, distance):
        return None
    low_a, low_b = a.minimum(), b.minimum()
    free = distance-low_a-low_b
    if free < .025:
        raise ValueError(f"{clip.name} bei {t:.4f} s, überlappende Hände. "
                         f"Abstand der Handgelenke in Richtung der Handflächen {distance:.2f} mm. "
                         f"Für diese Ausrichtung mindestens {low_a+low_b+.25:.2f} mm vorsehen "
                         "oder Hände anders ausrichten.")
    available = distance-min(.18, .5*free)
    target_a = clamp(.5*(available+a.reach-b.reach), low_a, available-low_b)
    # When the palms themselves nearly meet, leave some space at the tips.
    reserve = .12 if free < .4 else 0.
    fit = a.fit(target_a-reserve), b.fit(available-target_a-reserve)
    return _staggered(a, b, distance, fit) if stagger > .0005 else fit


def plan_pair(clip, envelope):
    """Solve open palms along the exported path and ease into each contact."""
    frames = clip.frames
    locked = set()
    for event in clip.events:
        if event.get("event") == "opposition":
            i = int(event["time"]*clip.fps)
            locked.update((i, i+1))
    required = [{d: [0.]*len(frames) for d in DIGITS} for _ in SIDES]
    fk = frames[0].fk()
    for i, frame in enumerate(frames):
        current = fk
        if i+1 < len(frames):
            fk = frames[i+1].fk()
        if i in locked:
            continue
        steps = 1
        if i+1 < len(frames) and i+1 not in locked:
            steps = 2
            # Wrists can exchange sides before the midpoint. Sample the
            # approach too, at about half a palm's thickness per step.
            a = sub(current[0]["RightHand"], current[0]["LeftHand"])
            b = sub(fk[0]["RightHand"], fk[0]["LeftHand"])
            if dot(a, b) <= 0.:
                steps = min(24, max(4, math.ceil(length(sub(a, b))/.018)))
        for k in range(steps):
            u = k/steps
            pose = _pose(frame, frames[i+1], u) if k else frame
            fit = _fit_pair(clip, pose, (i+u)/clip.fps, pose.fk() if k else current)
            if not fit:
                continue
            for amounts, side in zip(required, fit):
                for d, correction in side.items():
                    amounts[d][i] = max(amounts[d][i], correction)
                    if u:
                        amounts[d][i+1] = max(amounts[d][i+1], correction)
    report = {}
    for (side, sign), values in zip(SIDES, required):
        flat = _flat(side, sign)
        for digit, raw in values.items():
            if not any(raw):
                continue
            weights = envelope(raw, clip.fps, clip.loop, locked)
            report.setdefault(side.lower(), {})[digit] = sum(v > 0. for v in weights)
            for sample, u in zip(frames, weights):
                if u:
                    for n in glove(side).names[digit]:
                        sample.rotations[n] = slerp(sample.rotations[n], flat[n], u)
    return report
