"""Support loading for non-looping motion with variable speed and heading.

The root is a game control trajectory. During free flight only the mass
centre should be ballistic. The pelvis carries the correction while planted
ankles and the path of the root stay fixed.
"""
import math

from gravity import mass_center
from kinematics import (
    SIDES, X, UPPER, LOWER, add, sub, mul, dot, length, rotate, inv, cross, unit, smoother,
)
from polish import System


def loads(frames, feet, distances, fps):
    """Approximate ground reaction impulses from the actual output contacts.

    An isolated stance has to support the preceding half-flight and following
    half-flight in addition to its own duration. Do not join the ends together.
    """
    count = len(frames)
    loaded = [any(foot.contact for foot in pair.values()) for pair in feet]
    if all(loaded):
        return None
    fixed = []
    for frame in frames:
        p, _ = frame.fk()
        hip = p["Hips"]
        c = sub(mass_center(frame), hip)
        for side, _ in SIDES:
            c = sub(c, mul(sub(p[side+"LowerLeg"], hip), .08345))
            c = sub(c, mul(sub(p[side+"Foot"], hip), .0373))
        fixed.append(rotate(inv(frame.rotations["Root"]), c))

    accel = [0.] + [(distances[i-1] - 2*distances[i] + distances[i+1])*fps**2
                     for i in range(1, count-1)] + [0.]
    targets = [(0., accel[i], 9.) if flag else (-9.81, 0., .45) for i, flag in enumerate(loaded)]
    spans = []
    i = 0
    while i < count:
        end = i+1
        while end < count and loaded[end] == loaded[i]:
            end += 1
        spans.append((i, end, loaded[i]))
        i = end
    for j, (first, last, support) in enumerate(spans):
        if not support:
            continue
        n = last-first
        duration_left = first - spans[j-1][0] if j else 0
        duration_right = spans[j+1][1] - last if j+1 < len(spans) else 0
        if n > .46*fps:
            # At the boundary of a sustained stance, absorb or generate the
            # half-flight impulse in a finite loading window. Spreading it
            # across a whole walk would leave a large spike at touchdown.
            span = min(n//2, max(3, round(.21*fps)))
            for gap, start, sign in ((duration_left, first, 1), (duration_right, last-1, -1)):
                if not gap:
                    continue
                scale = .5*gap*math.sin(math.pi/(2.*span))
                for k in range(span):
                    t = start + sign*k
                    pulse = scale*math.sin(math.pi*(k+.5)/span)
                    targets[t] = (9.81*pulse, (1.+pulse)*accel[t]-sign*1.6*pulse, 3.)
            continue
        if not j:
            duration_left = duration_right
        if j+1 == len(spans):
            duration_right = duration_left
        covered = n + .5*(duration_left+duration_right)
        scale = covered*math.sin(math.pi/(2.*n))
        for t in range(first, last):
            u = (t-first+.5)/n
            pulse = scale*math.sin(math.pi*u)
            targets[t] = (9.81*(pulse-1.), pulse*accel[t]-2.55*math.sin(math.tau*u), 3.)
    return fixed, targets


def _mobile(hip, legs):
    """Mass terms that are free to move when the planted ankles do not.

    The weighted thigh/shank system assigns .08345 to each knee and .0373
    to each ankle. Upper-body orientations and all shoe transforms are held.
    """
    c = mul(hip, 1.-2.*(.08345+.0373))
    for offset, ankle, axis in legs:
        start = add(hip, offset)
        line = sub(ankle, start)
        d = length(line)
        forward = unit(cross(line, axis))
        along = (UPPER**2 - LOWER**2 + d*d)/(2.*d)
        flex = math.sqrt(max(0., UPPER**2 - along**2))
        knee = add(start, add(mul(line, along/d), mul(forward, flex)))
        c = add(c, mul(knee, .08345))
    return c


def correct(frames, dynamics, fps, additional=None):
    """Refine the actual centre of mass on a finite strip with fixed boundaries.

    A sprint on a bend can require substantial centripetal force. Apply it in
    contact, never by rotating the mass trajectory in midair.
    """
    if not dynamics:
        return 0.
    n = len(frames)
    legs, hips, frozen = [], [], []
    for frame in frames:
        p, q = frame.fk()
        hip = p["Hips"]
        row = [(sub(p[side+"UpperLeg"], hip), p[side+"Foot"], rotate(q[side+"UpperLeg"], X))
               for side, _ in SIDES]
        legs.append(row)
        hips.append(hip)
        frozen.append(sub(mass_center(frame), _mobile(hip, row)))
    initial = hips[:]
    reference = []
    for i, f in enumerate(frames):
        ay, az, tol = dynamics[1][i]
        if tol < .75:
            reference.append(((0., -9.81, 0.), (.125, .075, .125)))
            continue
        acc = mul(sub(add(frames[max(0, i-1)].root, frames[min(n-1, i+1)].root),
                      mul(f.root, 2.)), fps**2)
        ax = dot(acc, rotate(f.rotations["Root"], X)) * (1. + ay/9.81)
        target = rotate(f.rotations["Root"], (ax, ay, az))
        reference.append((target, (2.5, max(tol, 3.8), 2.5)))

    h = 1.e-6
    offsets = [(h, 0., 0.), (0., h, 0.), (0., 0., h)]
    for _ in range(4):
        eq = System(n*3)
        centers = []
        for i, hip in enumerate(hips):
            base = _mobile(hip, legs[i])
            jac = [mul(sub(_mobile(add(hip, step), legs[i]), base), 1./h) for step in offsets]
            centers.append((add(frozen[i], base), jac))
            fade = smoother((min(i, n-1-i)-1)/(.095*fps))
            for k, sigma in enumerate((.0018, .0020, .0020)):
                eq.term(hip[k]-initial[i][k], [(3*i+k, 1.)], sigma*fade + .0000001)
            for off, ankle, axis in legs[i]:
                vec = sub(add(hip, off), ankle)
                d = length(vec)
                limit = min(.89613, max(.8931, length(sub(add(initial[i], off), ankle))+.0001))
                if d > limit:
                    eq.term(d-limit, [(3*i+k, vec[k]/d) for k in range(3)], .00009)
        for i in range(1, n-1):
            target, scale = reference[i]
            for k in range(3):
                residual, grad = -target[k]/fps**2, []
                for j, weight in ((i-1, 1.), (i, -2.), (i+1, 1.)):
                    p, jac = centers[j]
                    residual += p[k]*weight
                    grad.extend((3*j+dim, column[k]*weight) for dim, column in enumerate(jac))
                eq.term(residual, grad, scale[k]/fps**2)
        if additional is not None:
            additional(eq, hips)
        change = eq.step()
        for i in range(1, n-1):
            hips[i] = add(hips[i], change[3*i:3*i+3])
        if max(map(abs, change)) < .000003:
            break
    for f, hip in zip(frames[1:-1], hips[1:-1]):
        f.hips = rotate(inv(f.rotations["Root"]), sub(hip, f.root))
    return max(length(sub(h, p)) for h, p in zip(hips, initial))
