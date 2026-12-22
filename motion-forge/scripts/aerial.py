"""A two-foot back layout with planted support and a free-flight mass model.

The root carries horizontal travel. The pelvis carries the revolution. A
changing articulated shape is spun about its instantaneous centre of mass.
"""
import math
from kinematics import (
    I, Z, ZERO, JOINTS, OFFSET, SIDES, UPPER, LOWER, Clip, Sample, add, sub, lerp,
    mix, clamp, curve, rx, ry, rz, cat, qdot, normalized, rotate, make_sample, solve_leg,
)
from locomotion import plant
from gravity import mass_center
from hands import SHAPES, curl_hand


_PREP = 1.27
_SETTLE = 1.37
_PROBE = .004


def _support_path(keys, t):
    """Quintic segments. Each key sets time, position, velocity and acceleration."""
    for (t0,y0,v0,a0),(t1,y1,v1,a1) in zip(keys,keys[1:]):
        if t <= t1:
            dt = t1-t0
            u = clamp((t-t0)/dt)
            p = (v1+v0)*dt
            h = (a1-a0)*dt*dt
            d = y1-y0
            k3 = 10.*d-4.*p-2.*dt*v0+.5*h-dt*dt*a0
            k4 = -15.*d+7.*p+dt*v0-h+.5*dt*dt*a0
            k5 = 6.*d-3.*p+.5*h
            return y0+u*(v0*dt+u*(.5*a0*dt*dt+u*(k3+u*(k4+u*k5))))
    return keys[-1][1]


def _channels(rows, t):
    slopes = (-558., -750., -711., -1450., -93., -25., -55., 92., -.7, 0.) if rows is _PUSH else (
        -294., -180., -131., -365., 29., 80., -31., 8., .2, 0.)
    return tuple(curve([(r[0], r[i], slopes[i-1]) if r[0] == 0. else (r[0],r[i])
                        for r in rows], t) for i in range(1, len(rows[0])))


# Time relative to release or touch, pelvis, ribs, gaze, upper arm pitch,
# elbow flexion, lateral reach, wrist, shoulder lift, hand opening, twist.
_PUSH = (
    (-_PREP,   5.,   2.,   0.,    6., 18.,  9.,  -2.,  0.,  .00,  1.4),
    (-1.116,   4.,   1.,  -3.,   -5., 22., 10.,   1.,  1.,  .12,  1.1),
    (-.899,    1.,  -3.,  -5.,  -71., 13., 13.,   8.,  6.,  .61, -.9),
    (-.762,    3.,   3.,  -1.,  -78., 10., 14.,   4.,  7.,  .74, -1.2),
    (-.515,   12.,  29.,   7.,   10., 18., 19.,  -9.,  3.,  .47,  .4),
    (-.331,   15.,  48.,  15.,   85., 13., 21.,   7.,  0.,  .81,  2.1),
    (-.248,   14.,  45.,  11.,   86., 10., 22.,  10.,  1.,  .92,  1.7),
    (-.155,   11.,  23.,   3.,   27., 25., 19.,   8.,  3.,  .73,  .3),
    (-.081,    6.,   9.,  -2.,  -58., 26., 14.,  11.,  8.,  .84, -.3),
    (-.033,   -2.,  -2.,  -6., -114., 15., 11.,   8., 15.,  .92, -.2),
    (0.,     -16., -21., -23., -159.,  8.,  9.,   3., 21.,  .86,  0.),
)

_CATCH = (
    (0.,       21.,  35.,  19.,  -59., 21., 33.,  -4.,  4.,  .83,  0.),
    (.060,     14.,  38.,  18.,  -60., 26., 41.,  -9.,  5.,  .85, -.9),
    (.155,     16.,  52.,  24.,  -45., 23., 54., -10.,  8.,  .93, -2.1),
    (.251,     15.,  50.,  19.,  -54., 14., 58.,  -6.,  9.,  .97, -2.6),
    (.437,     12.,  32.,   7.,  -64., 13., 49.,   4.,  6.,  .86, -1.3),
    (.665,      8.,   7.,  -3.,  -30., 15., 38.,   7.,  3.,  .64,  1.6),
    (.870,      3.,  -1.,  -3.,    4., 18., 23.,   1.,  1.,  .40,  2.4),
    (1.048,     4.,   1.,  -1.,   13., 19., 14.,  -5.,  0.,  .19,  1.6),
    (1.224,     5.,   3.,   1.,    5., 21., 10.,  -2.,  0.,  .06,   .8),
    (_SETTLE,   5.,   2.,   0.,    6., 18.,  9.,  -2.,  0.,  .00,  1.4),
)


def _upper(pose):
    pelvis, chest, head, arm, elbow, reach, wrist, lift, opening, twist = pose
    rotations = {"Root": I, "Hips": rx(pelvis)}
    for joint, k in (("Spine", .36), ("Chest", .74), ("UpperChest", 1.)):
        rotations[joint] = cat(ry(k*twist), rx(mix(pelvis, chest, k)), rz(.27*k*twist))
    rotations["Neck"] = cat(ry(.55*twist), rx(mix(chest, head, .58)))
    rotations["Head"] = cat(ry(.18*twist), rx(head), rz(-.22*twist))
    for n, s in SIDES:
        rotations[n+"Shoulder"] = cat(rotations["UpperChest"], rz(s*lift), ry(-s*lift*.38))
        upper = cat(ry(twist), rx(arm+1.6*s*twist), rz(s*reach+twist), ry(-s*7.))
        fore = cat(upper, rx(-elbow), rz(-s*2.7), ry(-s*(5.+elbow*.19)))
        rotations[n+"UpperArm"] = upper
        rotations[n+"LowerArm"] = fore
        rotations[n+"Hand"] = cat(fore, rx(wrist), rz(-s*2.1), ry(-s*3.))
    return rotations


def _hands(frame, pose):
    for n, s in SIDES:
        openness = clamp(pose[8]+.027*s*pose[9])
        values = [mix(a, b, openness) for a, b in zip(SHAPES["rest"], SHAPES["open"])]
        values[5] *= .76
        curl_hand(frame, n, values)


def _support(pose, pitch, hip, goal=None):
    """Solve exact toe pivots after fitting the mass path, never stretch a bone."""
    world = _upper(pose)
    feet = {n: plant((s*.115, 0., 0.), s*4., pitch) for n, s in SIDES}
    contacts = {n: f.contact for n, f in feet.items()}
    for _ in range(7 if goal is not None else 1):
        _, y, z = hip
        centre = feet["Left"].pos
        radius = UPPER+LOWER-.0009
        span = centre[0]-OFFSET["LeftUpperLeg"][0]
        limit = centre[1]+math.sqrt(max(0., radius**2-span**2-(centre[2]-z)**2))
        hip = (0., min(y, limit), z)
        for n, s in SIDES:
            f = feet[n]
            hip_joint = add(hip, rotate(world["Hips"], OFFSET[n+"UpperLeg"]))
            thigh, shin = solve_leg(hip_joint, f.pos, rotate(ry(6.*s), Z))
            world[n+"UpperLeg"], world[n+"LowerLeg"] = thigh, shin
            world[n+"Foot"], world[n+"Toes"] = f.rot, f.toe_rot
        frame = make_sample(ZERO, hip, world, contacts)
        if goal is None:
            break
        _, dy, dz = sub(goal, mass_center(frame))
        if max(abs(dy), abs(dz)) < .000003:
            break
        hip = add(hip, (0., 1.16*dy, 1.16*dz))
    _hands(frame, pose)
    return frame


def _shape(pose, leg, knee, point, spread):
    """A flight shape in the non-spinning pelvis frame."""
    world = _upper(pose)
    for n, s in SIDES:
        thigh = cat(rx(leg-knee*.5), rz(s*spread))
        world[n+"UpperLeg"] = thigh
        world[n+"LowerLeg"] = cat(thigh, rx(knee))
        world[n+"Foot"] = cat(thigh, rx(knee+point), ry(3.*s))
        world[n+"Toes"] = world[n+"Foot"]
    frame = make_sample(ZERO, ZERO, world, {n: () for n, _ in SIDES})
    _hands(frame, pose)
    return frame


def _neutral(frame):
    rotations = dict(frame.rotations)
    rotations["Hips"] = I
    return Sample(ZERO, ZERO, rotations, {n: () for n, _ in SIDES})


def _intermediates(first, last, steps, duration, velocity):
    # The shoulders complete the set before the hands sweep out to the sides.
    # Keep the hip open through inversion. Spot the ground ahead of the feet.
    keys = (
        (0., _neutral(first)),
        (.105, _shape((0.,-9.,-13.,-171.,  5.,  8.,  0., 25., .82, 0.),  2., 13., 38.,  -.5)),
        (.239, _shape((0.,-12.,-14.,-153., 6., 20., -3., 22., .76, 0.),  5.,  6., 43., -1.5)),
        (.413, _shape((0.,-6.,  -6.,-102., 8., 42., -5., 12., .71, 0.),  3.,  5., 43., -1.9)),
        (.564, _shape((0., 2.,   8., -40.,10., 31., -7.,  6., .62, 0.), -3.,  6., 42., -1.8)),
        (.687, _shape((0., 7.,  15., -14.,13., 22., -3.,  3., .53, 0.), -9.,  9., 39., -1.3)),
        (.806, _shape((0.,12.,  16., -31.,18., 26.,  6.,  4., .63, 0.),-16., 14., 31.,  -.5)),
        (.925, _shape((0.,15.,   7., -69.,20., 31.,  2.,  5., .83, 0.),-19., 21., 18.,1.4)),
        (1., _neutral(last)),
    )
    curves = {}
    for n in JOINTS:
        values = []
        for t, f in keys:
            q = f.rotations[n]
            if values and qdot(values[-1][1], q) < 0.:
                q = tuple(-x for x in q)
            values.append((t, q))
        # Borrow the support velocities on either side of the airborne phase.
        # Relax the hip and foot rates as pressure leaves the shoe.
        slopes = {}
        for i in (0,-1):
            t, q = values[i]
            v = velocity[i].rotations[n]
            v = v if qdot(v,q) >= 0. else tuple(-x for x in v)
            rate = (.91 if i==0 else -.86)*duration/_PROBE
            if n.endswith('UpperLeg') and i==0: rate *= .78
            if n.endswith('Foot') and i==0: rate *= .79
            if n.endswith('Toes') and i==-1: rate *= .16
            slopes[t] = tuple((x-y)*rate for x,y in zip(q,v))
        curves[n] = [tuple((t,q[k],slopes[t][k]) if t in slopes else (t,q[k])
                            for t,q in values) for k in range(4)]
    shapes = []
    for i in range(steps+1):
        t = i/steps
        q = {n: normalized(tuple(curve(c, t) for c in rows)) for n, rows in curves.items()}
        shapes.append(Sample(ZERO, ZERO, q, {n: () for n, _ in SIDES}))
    return shapes


def _cloud(frame):
    """Segment masses match gravity.mass_center. Two points add rod inertia."""
    p, q = frame.fk()
    centre = mass_center(frame)
    result = []
    def rod(a, b, fraction, weight):
        for u in (fraction-.285, fraction+.285):
            result.append((weight*.5, sub(lerp(a, b, u), centre)))
    rod(p["Hips"], p["Neck"], .475, .433)
    result.append((.081, sub(add(p["Head"], rotate(q["Head"], (0.,.094,.018))), centre)))
    for n, _ in SIDES:
        for a,b,w in (("UpperLeg","LowerLeg",.125), ("LowerLeg","Foot",.05),
                      ("Foot","Toes",.015), ("UpperArm","LowerArm",.031),
                      ("LowerArm","Hand",.022)):
            rod(p[n+a],p[n+b],.446,w)
    return result


def _spin(shapes, first, last):
    """Shoot for constant discrete angular momentum about the transverse axis."""
    clouds = [_cloud(f) for f in shapes]
    inertia, internal = [], []
    for a, b in zip(clouds, clouds[1:]):
        x = sum(w*(u[1]*v[1]+u[2]*v[2]) for (w,u),(_,v) in zip(a,b))
        y = sum(w*(u[1]*v[2]-u[2]*v[1]) for (w,u),(_,v) in zip(a,b))
        inertia.append(math.hypot(x, y))
        internal.append(math.atan2(y, x))
    target = math.radians(last-first) + sum(internal)
    lo, hi = -.999*min(inertia), 0.
    for _ in range(42):
        h = (lo+hi)*.5
        if sum(math.asin(h/j) for j in inertia) < target:
            lo = h
        else:
            hi = h
    angle = math.radians(first)
    for i, shape in enumerate(shapes):
        if i:
            angle += math.asin(h/inertia[i-1])-internal[i-1]
        shape.rotations["Hips"] = rx(math.degrees(angle))


def aerial(st, fps):
    """Build the complete action. The flight time determines launch velocity."""
    before = round(_PREP*fps)
    steps = round(.742*fps)
    after = round(_SETTLE*fps)
    duration = steps/fps
    distance = 1.17
    start = _support(_PUSH[-1][1:], 40., (0., .979, -.046))
    finish = _support(_CATCH[0][1:], 31., (0., .959, .124))
    a, b = mass_center(start), mass_center(finish)
    vz = (b[2]-distance-a[2])/duration
    vy = (b[1]-a[1])/duration + 4.905*duration
    def boundary(frame, pose, pitch, at, speed):
        _,y,z = mass_center(frame)
        goal = (0.,y+at*speed,z+at*vz)
        return _neutral(_support(_channels(pose,at),pitch,frame.hips,goal))
    velocity = (boundary(start,_PUSH,40.-_PROBE*755.,-_PROBE,vy),
                boundary(finish,_CATCH,31.-_PROBE*640.,_PROBE,vy-9.81*duration))
    shapes = _intermediates(start, finish, steps, duration, velocity)
    _spin(shapes, _PUSH[-1][1], _CATCH[0][1]-360.)
    frames = []
    # Keep horizontal root velocity constant in flight as well. Split the
    # remaining travel between the acceleration and deceleration ramps.
    run_in, run_out = .40*(b[2]-a[2]), .60*(b[2]-a[2])
    root_keys = ((2.*run_in/vz,0.), (0.,-run_in,vz),
                 (duration,-distance+run_out,vz), (duration-2.*run_out/vz,-distance))
    push_scale, catch_scale = before/(fps*_PREP), after/(fps*_SETTLE)
    push_y = ((-_PREP,1.018,0.,0.), (-.855,1.045,0.,-2.3), (-.275,.676,0.,7.),
              (0.,a[1],vy*push_scale,-9.81*push_scale**2))
    push_z = ((-_PREP,.028,0.,0.), (-.893,.048,0.,-.18), (-.310,.034,-.05,-.2),
              (-.125,.015,-.14,-.65), (0.,a[2],vz*push_scale,0.))
    catch_y = ((0.,b[1],(vy-9.81*duration)*catch_scale,26.), (.210,.684,0.,5.8),
               (.835,1.025,0.,-2.5), (1.144,1.014,0.,.6), (_SETTLE,1.018,0.,0.))
    catch_z = ((0.,b[2],vz*catch_scale,-3.), (.236,.044,-.2,2.), (.418,.017,0.,1.),
               (.924,.057,0.,-1.), (_SETTLE,.028,0.,0.))
    for index in range(-before, steps+after+1):
        t = index/fps
        offset = 0.
        if index < 0:
            u = index*_PREP/before
            pose = _channels(_PUSH, u)
            height, z = _support_path(push_y,u), _support_path(push_z,u)
            pitch = curve(((-_PREP,0.),(-.078,0.),(0.,40.,755.)),u)
            frame = _support(pose, pitch, (0., height-.035, z), (0.,height,z))
        elif index == 0:
            frame = start
        elif index < steps:
            frame = shapes[index]
            goal = (0., a[1]+vy*t-4.905*t*t, a[2]+vz*t)
            frame.hips = sub(goal, mass_center(frame))
        else:
            offset = -distance
            if index == steps:
                frame = finish
            else:
                u = (index-steps)*_SETTLE/after
                pose = _channels(_CATCH,u)
                height, z = _support_path(catch_y,u), _support_path(catch_z,u)
                pitch = curve(((0.,31.,-640.),(.076,0.),(_SETTLE,0.)),u)
                frame = _support(pose,pitch,(0.,height-.05,z),(0.,height,z))
        root = (0.,0.,curve(root_keys,t))
        frame.hips = add(frame.hips,(0.,0.,offset-root[2]))
        frame.root = frame.travel = root
        frames.append(frame)
    return Clip("AN_Aerial", "Gestreckter Rückwärtssalto", fps, False, frames,
                events=[{"event":"takeoff","time":before/fps},
                        {"event":"land","time":(before+steps)/fps}],
                metadata={"authored_fingers":True})
