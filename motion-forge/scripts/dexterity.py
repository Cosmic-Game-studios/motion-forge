"""A travelling opposition exercise on the Aero rig. Times are in seconds."""
import math
from hands import DIGITS, SHAPES, curl_hand
from kinematics import BIND, OFFSET, TIPS, cat, clamp, euler, inv, mix, qmul, rx, ry, rz, slerp, smoother, sub

DURATION = 5.0
CONTACTS = ((.58, "Index"), (1.20, "Middle"), (1.82, "Ring"), (2.51, "Little"),
            (3.16, "Ring"), (3.75, "Middle"), (4.34, "Index"))

# Flexion of the three finger joints, correction for the natural finger fan,
# metacarpal yaw, then all three local thumb orientations (yaw, pitch, roll).
# Fitted in the glove's bind coordinates with the opposing pads face to face.
_TOUCH = {
    "Index": ((30.243, 62.335, 60.401), .076, 1.834,
              ((-24.022, -13.743, -15.565), (-7.135, 18.165, 20.338), (-2.498, 26.682, 14.948))),
    "Middle": ((32.289, 59.721, 59.968), .554, 2.140,
               ((-51.477, -4.448, -17.381), (-17.165, 15.210, 15.510), (-3.853, 25.426, 13.654))),
    "Ring": ((26.971, 64.666, 57.524), 1.108, 4.853,
             ((-68.111, -1.881, -22.042), (-19.157, 18.080, 8.584), (-4.571, 20.387, 18.830))),
    "Little": ((20.555, 59.109, 59.653), 1.541, 6.772,
               ((-75.340, -1.004, -27.575), (-16.039, 18.756, 4.413), (-3.866, 23.952, 18.425))),
}


def _touch(side, name):
    sign = 1 if side == "Left" else -1
    bends, fan, yaw, thumb = _TOUCH[name]
    points = {}
    prev = (0., 0., 0., 1.)
    angle = 0.
    for j, bend in enumerate(bends, 1):
        bone = side+name+str(j)
        vector = OFFSET[side+name+str(j+1)] if j < 3 else sub(TIPS[bone], BIND[bone])
        roll = math.degrees(math.atan2(vector[2], -vector[1]))
        angle += bend
        q = cat(ry(sign*yaw), rz(-sign*angle), rx(fan*roll))
        points[bone] = qmul(inv(prev), q)
        prev = q
        y, x, z = thumb[j-1]
        points[side+"Thumb"+str(j)] = euler(sign*y, x, sign*z)
    return points


_POSE = {(s, n): _touch(s, n) for s in ("Left", "Right") for n in _TOUCH}


def oppose(sample, side, progress):
    """Set only the selected hand's 15 finger channels. Both ends are open."""
    t = DURATION*clamp(progress)
    sign = 1 if side == "Left" else -1
    active = smoother(t/.52)*smoother((DURATION-t)/.57)
    base = (.13, .08, .105, .155, .19, .32)
    curl_hand(sample, side, [mix(a, b, active) for a, b in zip(SHAPES["open"], base)])
    rotations = sample.rotations
    # Adjacent fingers move aside as the little finger approaches the thumb.
    turn = smoother((t-1.94)/.42)*smoother((3.05-t)/.42)
    for name, shift in zip(DIGITS[1:4], (-3.2, -6., -8.)):
        bone = side+name+"1"
        rotations[bone] = qmul(rx(turn*shift), rotations[bone])
    keys = ((0., None),)+CONTACTS+((DURATION, None),)
    for (a, old), (b, new) in zip(keys, keys[1:]):
        if t > b:
            continue
        prev = _POSE.get((side, old), {})
        target = _POSE.get((side, new), {})
        u = clamp((t-a-.062)/(b-a-.124))
        for j in range(1, 4):
            bone = side+"Thumb"+str(j)
            q = slerp(prev.get(bone, rotations[bone]), target.get(bone, rotations[bone]), smoother(u))
            if j == 1:
                q = qmul(rz(-sign*5.2*math.sin(math.pi*u)**2), q)
            rotations[bone] = q
            if old:
                bone = side+old+str(j)
                w = smoother((u-.04*(3-j))/.78)
                rotations[bone] = slerp(prev[bone], rotations[bone], w)
            if new:
                bone = side+new+str(j)
                w = smoother((u-.12-.04*(j-1))/.80)
                rotations[bone] = slerp(rotations[bone], target[bone], w)
        break


def preserve_contacts(clip, side, track, duration):
    """Keep marked pad contacts when their short dwell falls between keys.

    Only the six involved channels can move. Both neighbouring keys approach
    the same calibrated pad pose, so neither overshoots it on the next frame.
    """
    from finger_geometry import glove
    from kinematics import curve, length

    changed = 0
    for event in clip.events:
        if event.get("event") != "opposition" or str(event.get("side", "")).lower() != side.lower():
            continue
        t = event["time"]
        digit = event.get("digit")
        phase = DURATION*curve(track, t*duration/clip.duration)
        if not any(d == digit and abs(at-phase) <= .06201 for at, d in CONTACTS):
            continue  # An unrelated marker must not silently change the motion.
        index = t*clip.fps
        i = min(int(index), len(clip.frames)-2)
        u = clamp(index-i)
        first, second = clip.frames[i:i+2]
        geometry = glove(side)
        rotations = {n: slerp(first.rotations[n], second.rotations[n], u)
                     for chain in geometry.names.values() for n in chain}
        _, centers = geometry.palette(rotations)
        gap = length(sub(centers["Thumb"][-1], centers[digit][-1]))
        if gap <= .45:
            continue
        weight = 1.-.38/gap
        for sample in (first, second):
            for name, target in _POSE[side, digit].items():
                sample.rotations[name] = slerp(sample.rotations[name], target, weight)
        changed += 1
    return changed
