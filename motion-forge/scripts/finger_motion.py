"""Contact-aware finger planning on the canonical Motion Forge glove.

Runs after wrist IK. All edits stay in local finger channels. The final GLB
can be independently tested on its deformed triangle mesh with hand_check.py.
"""
import math
from functools import lru_cache

from finger_geometry import glove, touching
from hands import DIGITS, SHAPES, curl_hand
from kinematics import (
    BIND, Sample, SIDES, ZERO, add, clamp, dot, length, mul, qdot, qmul, rz,
    slerp, smoother, sub,
)

# Authoring resolution budget for the 120 Hz master, in local joint degrees.
MAX_DEG_PER_SECOND = 20.*120


def _bones(side):
    return tuple(side+d+str(j) for d in DIGITS for j in (1, 2, 3))


def _angle(a, b):
    return 2*math.degrees(math.acos(min(1., abs(qdot(a, b)))))


def _check_speed(clip, side):
    names = _bones(side)
    for i, (f, g) in enumerate(zip(clip.frames, clip.frames[1:])):
        for n in names:
            step = _angle(f.rotations[n], g.rotations[n])
            speed = step*clip.fps
            if speed > MAX_DEG_PER_SECOND:
                raise ValueError(f"{clip.name} bei {i/clip.fps:.4f} s, {n} bewegt sich mit "
                                 f"{speed:.0f} Grad/s. Grenze für Fingerspuren "
                                 f"{MAX_DEG_PER_SECOND:.0f} Grad/s. Mehr Zeit zwischen den Gesten lassen.")
            if step > 55.00005:
                raise ValueError(f"{clip.name} bei {i/clip.fps:.4f} s, {n} springt um "
                                 f"{step:.1f} Grad pro Bild. Abtastrate erhöhen oder Wechsel verlängern.")


def _blend(a, b, bones, t):
    return {n: slerp(a[n], b[n], t) for n in bones}


@lru_cache(maxsize=8)
def _named(side, name):
    sample = Sample(ZERO, BIND["Hips"], {})
    curl_hand(sample, side, name)
    return sample.rotations


def _protect_contacts(clip, side, spec, track, geometry):
    """Keep authored pad contact on the actual export grid."""
    frames = clip.frames
    last = len(frames)-1
    duration = 1. if spec.get("time_unit") == "phase" else spec.get("duration", clip.duration)
    locked = set()
    adjusted = 0
    bones = _bones(side)
    for row in track:
        shape = row[1] if len(row) == 2 else row[1:]
        if shape != "pinch" and (isinstance(shape, str) or tuple(shape) != SHAPES["pinch"]):
            continue
        x = clamp(row[0]/duration)*last
        i, j = math.floor(x+1.e-7), math.ceil(x-1.e-7)
        i, j = min(i, last), max(j, 0)
        locked.update((i, j))
        pose = _blend(frames[i].rotations, frames[j].rotations, bones, clamp(x-i))
        _, centers = geometry.palette(pose)
        if length(sub(centers["Thumb"][-1], centers["Index"][-1])) > .4:
            # A brief dwell prevents an off-grid pinch from missing entirely.
            target = _named(side, "pinch")
            for frame in (frames[i], frames[j]):
                for n in bones[:6]:
                    frame.rotations[n] = target[n]
            adjusted += 1
    return locked, adjusted


def _near(a, b):
    # Broad phase on phalanx joints and midpoints. The guard extends well
    # past the combined glove radii to cover bending and the gaps between them.
    def samples(chain):
        return chain+[mul(add(x, y), .5) for x, y in zip(chain, chain[1:])]
    left, right = samples(a), samples(b)
    return any((ax-bx)**2+(ay-by)**2+(az-bz)**2 < 33.**2
               for ax, ay, az in left for bx, by, bz in right)


def _raise_thumb(vertices, root, angle):
    """Rotate the rigid part of the thumb around the CMC in palm space."""
    x, y, _ = root
    c, s = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    return [(x+c*(a-x)-s*(b-y), y+s*(a-x)+c*(b-y), z) for a, b, z in vertices]


def _required_lift(rotations, geometry, sign):
    matrices, centers = geometry.palette(rotations)
    others = [d for d in DIGITS[1:] if _near(centers["Thumb"], centers[d])]
    if not others:
        return 0.
    thumb = geometry.points(matrices, "Thumb")
    fingers = [patch for d in others for patch in geometry.patches(geometry.points(matrices, d), d)]

    def blocked(angle, margin):
        p = _raise_thumb(thumb, geometry.roots["Thumb"], -sign*angle) if angle else thumb
        return touching(geometry.patches(p, "Thumb"), fingers, margin)

    if not blocked(0., .045):
        return 0.
    # Solve the smallest lift with a little headroom for the curved trajectory
    # between samples. A bounded search avoids folding the thumb into the wrist.
    low, high = 0., 1.
    while high < 20. and blocked(high, .38):
        low, high = high, min(high*2, 20.)
    if high == 20. and blocked(high, .38):
        return None
    while high-low > .125:
        mid = (low+high)*.5
        if blocked(mid, .38):
            low = mid
        else:
            high = mid
    return high


def _envelope(required, fps, loop, locked=()):
    """Lift in anticipation and release gently across nearby frames."""
    width = max(2, round(.10*fps))
    n = len(required)
    out = list(required)
    for i, value in enumerate(required):
        if value <= 0.:
            continue
        for direction in (-1, 1):
            for k in range(1, width):
                j = i+direction*k
                if loop:
                    j %= n-1
                if not 0 <= j < n or j in locked:
                    break
                out[j] = max(out[j], value*smoother(1.-k/width))
    if loop:
        out[0] = out[-1] = max(out[0], out[-1])
    return out


def _plan_shape(clip, side, sign, spec, track):
    if len(track) == 1 and isinstance(track[0][1], str):
        return None
    frames = clip.frames
    geometry = glove(side)
    locked, adjusted = _protect_contacts(clip, side, spec, track, geometry)
    names = _bones(side)
    qs = [f.rotations for f in frames]
    fist = _named(side, "fist")
    for i, pose in enumerate(qs):
        if all(abs(qdot(pose[n], fist[n])) > 1.-1.e-10 for n in names):
            locked.add(i)
    required = [0.]*len(frames)
    previous_pose, previous_lift = None, 0.
    for i, (a, b) in enumerate(zip(qs, qs[1:])):
        angle = max(_angle(a[n], b[n]) for n in names)
        count = max(1, min(24, math.ceil(angle/3.)))
        # Inspect the same quaternion interpolation as the eventual GLB, not
        # the source curl curve. The closest pass often falls between keys.
        for k in range(count+(i == len(frames)-2)):
            u = k/count
            weight = (0. if i in locked else 1.-u)+(0. if i+1 in locked else u)
            if weight < 1.e-6:
                continue
            q = a if k == 0 else b if k == count else _blend(a, b, names, u)
            # Avoid solving a long dwell repeatedly. Compare the finger
            # channels alone, as wrist motion cannot change their separation.
            signature = tuple(q[n] for n in names)
            if signature == previous_pose:
                lift = previous_lift
            else:
                lift = _required_lift(q, geometry, sign)
                previous_pose, previous_lift = signature, lift
            if lift is None:
                raise ValueError(f"{clip.name} bei {(i+u)/clip.fps:.4f} s, {side}Thumb1 hat "
                                 "keinen freien Weg. Finger zeitlich versetzt schließen.")
            if lift > 0.:
                for j in (i, i+1):
                    if j not in locked:
                        required[j] = max(required[j], min(20., lift/weight))
    correction = _envelope(required, clip.fps, clip.loop, locked)
    for frame, angle in zip(frames, correction):
        if angle:
            n = side+"Thumb1"
            frame.rotations[n] = qmul(rz(-sign*angle), frame.rotations[n])
    stats = {}
    if any(correction):
        stats.update(max_thumb_lift_deg=round(max(correction), 4),
                     frames_lifted=sum(a > 0. for a in correction))
    if adjusted:
        stats["pinch_holds"] = adjusted
    return stats


def plan_hands(clip, spec):
    """Plan a recipe's hand transitions in place, keeping wrist targets fixed."""
    hands = spec.get("hands", {})
    grips = (spec.get("prop") or {}).get("grips", {})
    overrides = set(spec.get("joints", {}))
    report = {}
    for side, sign in SIDES:
        key = side.lower()
        track = hands.get(key, {})
        if key in grips or not ("shape" in track or "opposition" in track):
            continue
        _check_speed(clip, side)
        if overrides.intersection(_bones(side)):
            continue
        if "opposition" in track:
            from dexterity import preserve_contacts
            duration = 1. if spec.get("time_unit") == "phase" else spec.get("duration", clip.duration)
            changed = preserve_contacts(clip, side, track["opposition"], duration)
            if changed:
                report[key] = dict(opposition_holds=changed)
                _check_speed(clip, side)
        elif "shape" in track:
            stats = _plan_shape(clip, side, sign, spec, track["shape"])
            if stats:
                report[key] = stats
            _check_speed(clip, side)
    if (not grips and not clip.metadata.get("authored_fingers") and
            all("position" in hands.get(k, {}) and "opposition" not in hands[k]
                for k in ("left", "right")) and
            not overrides.intersection(_bones("Left")+_bones("Right"))):
        from finger_pair import plan_pair
        adjusted = plan_pair(clip, _envelope)
        if adjusted:
            report["open_contact_frames"] = adjusted
            for side, _ in SIDES:
                _check_speed(clip, side)
    if report:
        clip.metadata["finger_plan"] = report
    return clip
