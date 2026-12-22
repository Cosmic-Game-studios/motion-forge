"""Step clocks, world-space shoe constraints and leg IK for sequence joins.

The inputs are sampled Clips. No gait name, pose recipe or capture data is
needed. Distances are in metres, headings in degrees, times in sample ticks.
"""
import bisect
import math
from dataclasses import dataclass
from types import SimpleNamespace

from kinematics import (
    BALL, FLOOR, HEEL, I, JOINTS, LOWER, OFFSET, SIDES, TIP, UPPER,
    X, Y, Z, ZERO, Sample, add, clamp, cross, ease, herm, inv, length,
    lerp, mix, mul, normalized, qmul, rotate, rx, ry, rz, slerp, smoother,
    solve_leg, sub,
)
from locomotion import Foot, plant
from measure import angle, interpolate
from polish import refine
from sequence_balance import loads, correct
from stride import shoe_floor


def heading(q):
    x, _, z = rotate(q, Z)
    return math.degrees(math.atan2(x, z))


def pitch(q):
    return -math.degrees(math.asin(clamp(rotate(q, Z)[1], -1., 1.)))


def wrap(deg):
    return (deg + 180.) % 360. - 180.


def horizontal(v):
    return (v[0], 0., v[2])


def flat_distance(a, b):
    return math.hypot(a[0] - b[0], a[2] - b[2])


def transformed(frame, yaw=0., offset=ZERO):
    """Apply one rigid ground-plane transform, preserving all relative channels."""
    turn = ry(yaw)
    root = add(rotate(turn, frame.root), offset)
    rot = dict(frame.rotations)
    rot["Root"] = qmul(turn, rot["Root"])
    return Sample(root, frame.hips, rot, dict(frame.contacts), root)


def toe_floor(rot, toe_rot):
    """Required ankle height, also valid for banked recovering feet."""
    heel = rotate(rot, (0., -FLOOR, HEEL))[1]
    ball = rotate(rot, (0., -FLOOR, BALL))[1]
    tip = ball + rotate(toe_rot, (0., 0., TIP - BALL))[1]
    return -min(heel, ball, tip)


@dataclass(frozen=True)
class Shoe:
    pos: tuple
    rot: tuple
    toes: tuple
    contact: tuple = ()

    def move(self, yaw, offset=ZERO):
        q = ry(yaw)
        return Shoe(add(offset, rotate(q, self.pos)),
                    qmul(q, self.rot), qmul(q, self.toes), self.contact)

    def marker(self, key):
        if key == "heel":
            return add(self.pos, rotate(self.rot, (0., -FLOOR, HEEL)))
        ball = add(self.pos, rotate(self.rot, (0., -FLOOR, BALL)))
        return ball if key == "ball" else add(ball, rotate(self.toes, (0., 0., TIP - BALL)))

    def base(self):
        """Recover the flat support centre from the active rocker pivot."""
        key = self.contact[0]
        z = {"heel": HEEL, "ball": BALL, "tip": TIP}[key]
        return horizontal(sub(self.marker(key), rotate(ry(heading(self.rot)), (0., 0., z))))


def on_ground(center, yaw, tilt):
    f = plant(center, yaw, tilt)
    return Shoe(f.pos, f.rot, f.toe_rot, f.contact)


def shoe(frame, side):
    """FK limited to one leg. No authoring targets are reused."""
    r = frame.rotations
    p = add(frame.root, rotate(r["Root"], frame.hips))
    q = qmul(r["Root"], r["Hips"])
    for bone in ("UpperLeg", "LowerLeg", "Foot"):
        key = side + bone
        p = add(p, rotate(q, OFFSET[key]))
        q = qmul(q, r[key])
    return Shoe(p, q, qmul(q, r[side+"Toes"]), tuple(frame.contacts[side]))


def constrain(frame, feet, tracking=0.):
    """Solve both legs jointly, first lowering the pelvis if reach requires it."""
    r, root = frame.rotations, frame.root
    hip = add(root, rotate(r["Root"], frame.hips))
    pelvis = qmul(r["Root"], r["Hips"])
    offsets = {n: rotate(pelvis, OFFSET[n+"UpperLeg"]) for n, _ in SIDES}
    y = hip[1]
    for n, _ in SIDES:
        p, off = feet[n].pos, offsets[n]
        d = flat_distance(p, add(hip, off))
        limit = UPPER + LOWER - .00001
        if d >= limit:
            raise ValueError(f"{n}: horizontaler Abstand zur Hüfte {d:.3f} m über Beinlänge.")
        y = min(y, p[1] + math.sqrt(limit**2 - d**2) - off[1])
    reduction = hip[1] - y
    if reduction > .098:
        raise ValueError(f"Bein außer Reichweite, Beckenabsenkung {reduction*1000:.0f} mm nötig.")
    hip = (hip[0], y, hip[2])
    frame.hips = rotate(inv(r["Root"]), sub(hip, root))
    for n, _ in SIDES:
        foot = feet[n]
        start = add(hip, offsets[n])
        axis = rotate(qmul(pelvis, r[n+"UpperLeg"]), X)
        if tracking:
            heel_axis = rotate(foot.rot, X)
            a = math.degrees(math.atan2(-axis[2], axis[0]))
            b = math.degrees(math.atan2(-heel_axis[2], heel_axis[0]))
            axis = rotate(ry(tracking*wrap(b-a)), axis)
        pole = cross(axis, sub(start, foot.pos))
        if length(pole) < .02:
            raise ValueError(f"{n}: Kniebeugeebene nicht eindeutig.")
        thigh, shank = solve_leg(start, foot.pos, pole)
        r[n+"UpperLeg"] = normalized(qmul(inv(pelvis), thigh))
        r[n+"LowerLeg"] = normalized(qmul(inv(thigh), shank))
        r[n+"Foot"] = normalized(qmul(inv(shank), foot.rot))
        r[n+"Toes"] = normalized(qmul(inv(foot.rot), foot.toes))
        frame.contacts[n] = foot.contact
    return reduction


def _interpolated_floor(a, b, side):
    """Evaluate the same translation lerp and quaternion slerp as the player."""
    limb = ("Root", "Hips", side+"UpperLeg", side+"LowerLeg", side+"Foot", side+"Toes")
    rot = {k: slerp(a.rotations[k], b.rotations[k], .5) for k in limb}
    f = Sample(lerp(a.root, b.root, .5), lerp(a.hips, b.hips, .5), rot, {side: ()})
    foot = shoe(f, side)
    return foot.pos[1] - toe_floor(foot.rot, foot.toes)


def _sole_constraints(frames, feet, fps):
    """Keep rapid roll-over between keys close to the floor as well.

    Interpolating two valid contact poses can push the sole below its anchor.
    Add those high-curvature links to the same sparse system that enforces
    the flight dynamics. The stance targets themselves never move.
    """
    limit = .00282*(60./fps)**2
    pairs = [(i, s) for i, (a, b) in enumerate(zip(frames, frames[1:]))
             for s, _ in SIDES if a.contacts[s] and b.contacts[s]
             and _interpolated_floor(a, b, s) < -.55*limit]
    if not pairs:
        return None
    active = set()
    h = .000002
    offsets = [(h, 0., 0.), (0., h, 0.), (0., 0., h)]
    def apply(eq, hips):
        cache = {}
        def pose(i, d=None):
            key = i, d
            if key not in cache:
                src = frames[i]
                hip = hips[i] if d is None else add(hips[i], offsets[d])
                loc = rotate(inv(src.rotations["Root"]), sub(hip, src.root))
                f = Sample(src.root, loc, dict(src.rotations))
                constrain(f, feet[i])
                cache[key] = f
            return cache[key]
        for i, s in pairs:
            a, b = pose(i), pose(i+1)
            y = _interpolated_floor(a, b, s)
            if y >= -limit and (i, s) not in active:
                continue
            active.add((i, s))
            grad = []
            for d in range(3):
                ya = _interpolated_floor(pose(i, d), b, s)
                yb = _interpolated_floor(a, pose(i+1, d), s)
                grad.extend(((3*i+d, (ya-y)/h), (3*(i+1)+d, (yb-y)/h)))
            eq.term(y+limit, grad, limit*.006)
    return apply


def _shoe_gap(pair, root):
    """Conservative separating planes of two articulated shoe envelopes."""
    def profile(foot):
        points = []
        q = qmul(root, foot.rot)
        p = rotate(root, foot.pos)
        for z, width, height in ((-.072, .048, .11), (.016, .054, .123),
                                 (.105, .055, .094), (.147, .058, .07), (.195, .046, .047)):
            if z > BALL:
                p = add(p, rotate(q, (0., -FLOOR, BALL)))
                q = qmul(root, foot.toes)
                z -= BALL
                floor = 0.
            else:
                floor = -FLOOR
            for x in (-width, width):
                for y in (floor, floor+height):
                    points.append(add(p, rotate(q, (x, y, z))))
        return points
    left = profile(pair["Left"])
    right = profile(pair["Right"])
    gap = min(left)[0] - max(right)[0]
    for scale in (.3, .7, 1.4, 3.):
        if gap >= .007:
            break
        for y, z in ((scale, 0.), (-scale, 0.), (0., scale), (0., -scale)):
            a = min(p[0]+y*p[1]+z*p[2] for p in left)
            b = max(p[0]+y*p[1]+z*p[2] for p in right)
            gap = max(gap, a-b)
    return gap


@dataclass(frozen=True)
class Strike:
    tick: int
    release: int
    side: str


class Cycle:
    """An infinite periodic source with unwrapped root position and step indices."""
    def __init__(self, clip):
        self.clip = clip
        self.size = len(clip.frames) - 1
        self.shift = sub(clip.frames[-1].root, clip.frames[0].root)
        self.marks = []
        if not clip.loop or flat_distance(self.shift, ZERO) < .04:
            return
        for side, _ in SIDES:
            active = [bool(f.contacts[side]) for f in clip.frames[:-1]]
            for i, flag in enumerate(active):
                if flag and not active[i-1]:
                    j = i
                    while active[(j+1) % self.size]:
                        j += 1
                    self.marks.append(Strike(i, j, side))
        self.marks.sort(key=lambda hit: hit.tick)
        if len(self.marks) < 2:
            raise ValueError(f"{clip.name} hat keine vollständige Folge von Fußaufsätzen.")
        for i, strike in enumerate(self.marks):
            step = self.hit(i+1).tick - strike.tick
            if self.hit(i-1).side == strike.side or step < 3 or strike.release <= strike.tick:
                raise ValueError(f"{clip.name}: keine abwechselnden Stützphasen bei "
                                 f"{strike.tick/clip.fps:.3f} s.")
        first, last = clip.frames[0], clip.frames[-1]
        if length(sub(first.hips, last.hips)) > .0001 or any(
                angle(first.rotations[k], last.rotations[k]) > .05 for k in JOINTS):
            raise ValueError(f"{clip.name}: Gangschleife endet in einer anderen Haltung.")

    def hit(self, index):
        j, i = divmod(index, len(self.marks))
        item = self.marks[i]
        return Strike(item.tick + j*self.size, item.release + j*self.size, item.side)

    def frame(self, tick):
        cycles, i = divmod(tick, self.size)
        lo = int(i)
        f = self.clip.frames[lo]
        if i > lo:
            f = interpolate(f, self.clip.frames[lo+1], i-lo)
        if not cycles:
            return f
        root = add(f.root, mul(self.shift, cycles))
        return Sample(root, f.hips, f.rotations, f.contacts, root)

    def speed(self):
        return flat_distance(self.shift, ZERO) / self.clip.duration


@dataclass
class Port:
    """A phase in a moving cycle, or a full-support boundary pose."""
    frame: Sample
    yaw: float = 0.
    cycle: object = None
    event: int = 0
    origin: tuple = ZERO
    neighbor: object = None

    @property
    def moving(self):
        return self.cycle is not None

    @property
    def speed(self):
        return self.cycle.speed() if self.moving else 0.

    def hit(self, index):
        return self.cycle.hit(self.event + index)


def step_count(a, b, turn, requested):
    """Reserve intact first/last dynamic steps; allow time for braking and turns."""
    left = a.hit(0).side if a.moving else None
    right = b.hit(0).side if b.moving else None
    same = left == right
    minimum = 4 if left and right else 3
    if requested is not None:
        count = requested
        if count < minimum:
            raise ValueError(f"Mindestens {minimum} Schritte für diesen Wechsel erforderlich.")
        if left and right and (count % 2 == 0) != same:
            parity = "gerade" if same else "ungerade"
            raise ValueError(f"Stützfolge {left} nach {right} braucht eine {parity} Schrittzahl.")
        return count
    cadence = []
    for port in (a, b):
        cadence.append(port.cycle.clip.duration / len(port.cycle.marks) if port.moving else .5)
    mean_step = sum(cadence) * .5
    dv, speed = abs(a.speed - b.speed), max(a.speed, b.speed)
    transition = max(dv / 2.45, abs(turn) / 68., abs(math.radians(turn)) * speed / 3.2)
    count = max(minimum, math.ceil(transition / mean_step) + minimum - 2)
    if left and right and (count % 2 == 0) != same:
        count += 1
    if not left and abs(turn) > 25.:
        # A first step crossing the standing foot is unsafe on tight bends.
        hold = "Right" if turn > 0. else "Left"
        if b.hit(-count).side != hold:
            count += 1
    return count


class Clock:
    """Monotone cubic mapping between output ticks and source step phases."""
    def __init__(self, ticks, marks, incoming):
        self.x, self.y = ticks, marks
        slope = [(b-a)/(v-u) for u, v, a, b in zip(ticks, ticks[1:], marks, marks[1:])]
        d = [slope[0]]
        d.extend(2*a*b/(a+b) for a, b in zip(slope, slope[1:]))
        d.append(slope[-1])
        if incoming:
            d[-2] = d[-1] = 1.
        else:
            d[0] = d[1] = 1.
        self.d = d

    def at(self, k):
        i = min(len(self.x)-2, bisect.bisect_right(self.x, k)-1)
        t = self.x[i]
        span = self.x[i+1] - t
        if self.d[i] == 1. == self.d[i+1] and span == self.y[i+1]-self.y[i]:
            return self.y[i]+k-t
        return herm(self.y[i], self.y[i+1], self.d[i]*span,
                    self.d[i+1]*span, (k-t)/span)


class Neutral:
    """A free half-stride on each side of one strike, without replaying a gesture."""
    joints = tuple(k for k in JOINTS if k not in ("Root", "Hips") and
                   not k.endswith(("UpperLeg", "LowerLeg", "Foot", "Toes")))

    def __init__(self, cycle):
        self.cycle = cycle
        tracks = cycle.clip.metadata["wrist_targets"].values()
        active = [any(t[k][3] > .00001 for t in tracks) for k in range(cycle.size)]
        for i in range(len(cycle.marks)):
            self.a, self.b, self.c = (cycle.hit(i+j).tick for j in (-1, 0, 1))
            if not any(active[j % cycle.size] for j in range(self.a, self.c+1)):
                self.index = i
                break
        else:
            raise ValueError(f"{cycle.clip.name}: Für einen Gangwechsel mit Handzielen "
                             "eine freie Doppelschrittphase lassen oder --layers verwenden.")
        q, r = cycle.frame(self.a).rotations, cycle.frame(self.c).rotations
        goal = {k: slerp(q[k], r[k], .5) for k in self.joints}
        self.ends = [{k: qmul(goal[k], inv(raw[k])) for k in self.joints} for raw in (q, r)]

    def apply(self, frame, phase, gain):
        phase = (phase-self.index+1.)%2.-1.
        tick = mix(self.a, self.b, phase+1.) if phase < 0 else mix(self.b, self.c, phase)
        weight = smoother((abs(phase)-.64)/.36)
        correction = self.ends[int(phase >= 0.)]
        source = self.cycle.frame(tick).rotations
        result = dict(frame.rotations)
        for k in self.joints:
            q = qmul(slerp(I, correction[k], weight), source[k])
            result[k] = slerp(result[k], q, gain)
        return result


def _carry(port, fps):
    """Continue a standing gesture into a gait without freezing on the cut.

    The static rail is only a pose reference. The final legs are rebuilt
    with the original anchors. Very slow postural sway is held still, while
    intentional motion decays with an integrated cubic velocity envelope.
    """
    a, b = port.frame, port.neighbor
    if b is None:
        return None
    delta = add(sub(a.hips, b.hips), rotate(inv(a.rotations["Root"]), sub(a.root, b.root)))
    peak = max(angle(a.rotations[k], b.rotations[k]) for k in JOINTS)*fps
    speed = length(delta)*fps
    # Compare angular and linear motion at a representative 25 cm radius.
    gain = smoother((max(speed, math.radians(peak)*.25)-.04)/.05)
    if not gain:
        return None
    span = max(2, round(fps*min(.24, 36./max(peak, .01), .05/max(speed, .01))))
    def integral(u):
        return u - u**3 + .5*u**4
    scale = gain/integral(1./span)
    next_q = {k: qmul(q, qmul(inv(b.rotations[k]), q)) for k, q in a.rotations.items()}
    cache = {}
    def at(k):
        d = min(span, k)
        if d not in cache:
            amount = scale*integral(d/span)
            rot = {k: slerp(q, next_q[k], amount) for k, q in a.rotations.items()}
            cache[d] = Sample(a.root, add(a.hips, mul(delta, amount)), rot, a.contacts, a.root)
        return cache[d]
    return at


class Rail:
    """Clock and support references for one side of the blend."""
    def __init__(self, port, index, ticks, fps):
        self.port = port
        self.index = index
        self.static = not port.moving
        self.cache = {}
        self.neutral = None
        self.end = ticks[-1]
        self.carry = _carry(port, fps) if self.static else None
        if not self.static:
            self.clock = Clock(ticks, [self.hit(i).tick for i in range(len(ticks))], index != 0)
            if port.cycle.clip.metadata.get("wrist_targets"):
                self.neutral = Neutral(port.cycle)

    def hit(self, i):
        return self.port.hit(i + self.index)

    def tick(self, i):
        return 0 if self.static else self.hit(i).tick

    def source(self, tick):
        return self.port.frame if self.static else self.port.cycle.frame(tick)

    def frame(self, k):
        if self.carry:
            return self.carry(k if not self.index else self.end-k)
        return self.port.frame if self.static else self.source(self.clock.at(k))

    def rotations(self, frame, k):
        if self.neutral is None:
            return frame.rotations
        j = min(len(self.clock.x)-2, bisect.bisect_right(self.clock.x, k)-1)
        start, end = self.clock.y[j:j+2]
        phase = self.port.event + self.index + j + (self.clock.at(k)-start)/(end-start)
        t = k if not self.index else self.clock.x[-1]-k
        gain = smoother((t-1)/(.14*self.port.cycle.clip.fps))
        return self.neutral.apply(frame, phase, gain)

    def foot(self, tick, side):
        key = tick, side
        if key not in self.cache:
            self.cache[key] = shoe(self.source(tick), side)
        return self.cache[key]

    def placement(self, i, side):
        t = self.tick(i)
        f, foot = self.source(t), self.foot(t, side)
        if not foot.contact:
            raise ValueError(f"{side}: Stützpunkt nicht gefunden.")
        yaw = heading(f.rotations["Root"])
        loc = rotate(ry(-yaw), sub(foot.base(), f.root))
        return horizontal(loc), wrap(heading(foot.rot) - yaw)

    def stance_pitch(self, i, u, side):
        if self.static:
            return -7.*(1.-ease(u/.18)) + 27.*ease((u-.61)/.39)
        hit = self.hit(i)
        return pitch(self.foot(mix(hit.tick, hit.release, u), side).rot)

    def span(self, i):
        if self.static:
            return 0.
        hit = self.hit(i)
        return flat_distance(self.source(hit.tick).root, self.source(hit.release).root)


@dataclass
class Contact:
    side: str
    tick: int
    release: int
    center: tuple
    yaw: float
    weight: float
    shoes: list


def _ticks(a, b, fps, n):
    ticks = [0]
    for i in range(n):
        left = a.hit(i+1).tick - a.hit(i).tick if a.moving else fps * (.70 if not i else .49)
        right = b.hit(i+1-n).tick - b.hit(i-n).tick if b.moving else fps * (.70 if i == n-1 else .49)
        u = smoother((i-.5)/(n-2))
        ticks.append(ticks[-1] + round(mix(left, right, u)))
    if a.moving and b.moving:
        # Match the stride distance to the speed at the same physical time.
        # A linear cadence crossfade makes the middle steps of a decelerating
        # sprint *longer* than the original sprint. Iterate the common clock.
        for _ in range(8):
            revised = [0]
            for i in range(n):
                left = a.hit(i+1).tick - a.hit(i).tick
                right = b.hit(i+1-n).tick - b.hit(i-n).tick
                t = (ticks[i]+ticks[i+1])*.5
                u = smoother((t-ticks[1])/(ticks[-2]-ticks[1]))
                step = mix(left*a.speed, right*b.speed, u)/mix(a.speed, b.speed, u)
                revised.append(revised[-1] + round(step))
            if ticks == revised:
                break
            ticks = revised
    elif max(a.speed, b.speed) > 1.65:
        # A runner coming to a halt does not take strides longer than their
        # top-speed stride at half-speed. Solve the intermediate cadence by
        # interpolating stride length from a short walk to the source cycle.
        moving = a if a.moving else b
        v = moving.speed
        for _ in range(8):
            start = ticks[1] if a.moving else round(.18*fps)
            end = ticks[-2] if b.moving else ticks[-1] - round(.18*fps)
            revised = [0, ticks[1]]
            for i in range(1, n-1):
                j = i if a.moving else i-n
                span = moving.hit(j+1).tick - moving.hit(j).tick
                mid = .5*(ticks[i]+ticks[i+1])
                w = smoother((mid-start)/(end-start))
                speed = v*(1.-w if a.moving else w)
                u = clamp((speed-1.42)/(v-1.42))
                length = mix(.49*fps*1.42, span*v, u)
                step = length/max(speed, 1.42)
                revised.append(revised[-1] + round(step))
            revised.append(revised[-1]+ticks[-1]-ticks[-2])
            if ticks == revised:
                break
            ticks = revised
    return ticks


class Bridge:
    """Continuous root-velocity blend with planned heel strikes and leg reconstruction."""
    def __init__(self, a, b, fps, n, turn):
        self.a, self.b, self.fps, self.n, self.turn = a, b, fps, n, turn
        self.ticks = _ticks(a, b, fps, n)
        self.end = self.ticks[-1]
        self.first = self.ticks[1] if a.moving else round(.18 * fps)
        self.last = self.ticks[-2] if b.moving else self.end - round(.18 * fps)
        self.entry = a.hit(0).side if a.moving else b.hit(-n).side
        self.A = Rail(a, 0, self.ticks, fps)
        self.B = Rail(b, -n, self.ticks, fps)
        self.grounded = all(any(f.contacts.values()) for p in (a, b) if p.moving
                            for f in p.cycle.clip.frames)
        self.frames = []
        self.feet = [{} for _ in range(self.end+1)]
        self.distance = [0.]
        self.tracking = [0.] * (self.end+1)

    def side(self, i):
        return self.entry if i % 2 == 0 else ("Left" if self.entry == "Right" else "Right")

    def weight(self, t):
        return smoother((t - self.first)/(self.last - self.first))

    def body(self):
        a, b = self.a, self.b
        f, g = self.A.frame(0), self.B.frame(0)
        root = a.origin
        qa, qb = ry(a.yaw), ry(b.yaw)
        for k in range(self.end+1):
            if k:
                previous_f, previous_g = f, g
                f, g = self.A.frame(k), self.B.frame(k)
                w = self.weight(k-.5)
                def delta(rail, old, new, rot):
                    if rail.static:
                        return ZERO
                    dt = rail.clock.at(k) - rail.clock.at(k-1)
                    return rotate(rot, mul(sub(new.root, old.root), 1./dt))
                move = lerp(delta(self.A, previous_f, f, qa), delta(self.B, previous_g, g, qb), w)
                move = rotate(ry(self.turn*w), horizontal(move))
                self.distance.append(self.distance[-1] + length(move))
                root = add(root, move)
            w = self.weight(k)
            F, G = self.A.rotations(f, k), self.B.rotations(g, k)
            r = {key: slerp(F[key], G[key], w) for key in JOINTS}
            aligned = slerp(qmul(qa, f.rotations["Root"]), qmul(qb, g.rotations["Root"]), w)
            r["Root"] = qmul(ry(self.turn*w), aligned)
            hips = lerp(f.hips, g.hips, w)
            self.frames.append(Sample(root, hips, r, {}, root))
        velocity = [mul(sub(b.root, a.root), self.fps) for a, b in zip(self.frames, self.frames[1:])]
        self.acceleration = max(length(sub(b, a))*self.fps for a, b in zip(velocity, velocity[1:]))
        self.yaw_speed = max(angle(a.rotations["Root"], b.rotations["Root"])*self.fps
                             for a, b in zip(self.frames, self.frames[1:]))
        if self.acceleration > 8.5 or self.yaw_speed > 135.:
            raise ValueError(f"{self.n} Schritte erfordern {self.acceleration:.1f} m/s² "
                             f"und {self.yaw_speed:.1f}°/s. Mehr Schritte oder kleinere Drehung wählen.")
        if self.turn:
            for k in range(self.end+1):
                a = self.weight(max(0, k - .26*self.fps))
                b = self.weight(min(self.end, k + .26*self.fps))
                self.tracking[k] = .57*ease(abs((b-a)*self.turn)/22.)

    def bend(self, frame, start, offset, side):
        """Plant ahead on the actual arc; point the shoe along the local tangent."""
        so = self.distance[start] + max(0., offset[2])
        j = min(self.end, max(start+1, bisect.bisect_left(self.distance, so)))
        step = self.distance[j] - self.distance[j-1]
        u = clamp((so-self.distance[j-1])/max(1e-8, step))
        center = lerp(self.frames[j-1].root, self.frames[j].root, u)
        yaw = self.turn*(self.weight(j-1+u)-self.weight(start))
        ahead = qmul(ry(yaw), frame.rotations["Root"])
        sign = 1. if side == "Left" else -1.
        width = .024*ease(abs(yaw)/18.)
        track = (offset[0]+width*sign, 0., offset[2]+self.distance[start]-min(so, self.distance[j]))
        return add(center, rotate(ahead, track)), yaw

    def plan(self, i):
        """Choose the release by distance travelled during support, not by frame count."""
        side = self.side(i)
        start = self.ticks[i]
        end = self.ticks[i+2]
        w = self.weight(start)
        left, la = self.A.placement(i, side)
        right, ra = self.B.placement(i, side)
        def forefoot(x):
            return clamp(math.sqrt(x) + .35*math.sin(math.pi*x)*(1.-x))
        lead = forefoot(w) if not self.a.moving else 1.-forefoot(1.-w) if not self.b.moving else w
        offset = lerp(left, right, lead)
        frame = self.frames[start]
        center = add(frame.root, rotate(frame.rotations["Root"], offset))
        yaw = heading(frame.rotations["Root"]) + la + wrap(ra-la)*lead
        if self.turn and i > 0 and offset[2] > 0.:
            center, adjustment = self.bend(frame, start, offset, side)
            yaw += adjustment
        if i == 0 and not self.a.moving:
            release = self.ticks[1] + round(.105*self.fps)
        elif i == 0:
            release = self.A.hit(0).release - self.A.hit(0).tick
        else:
            # A support anchor only travels from front to back once, even as
            # cadence changes. Match the traversed distance of the source shoes.
            span_a, span_b = self.A.span(i), self.B.span(i)
            span = mix(span_a, span_b, w)
            if not (self.a.moving and self.b.moving):
                # The full stride of a sprint cannot fit a short inaugural
                # step. Bound the rear extension of the loaded leg and limit
                # early double support.
                speed = mix(self.a.speed, self.b.speed, w)
                stride = span_a + span_b
                trail = .285 + .14*ease(speed/3.1)
                span = min(stride, max(0., offset[2]) + trail)
                span = mix(span, stride, ease((speed-2.6)/1.8))
            release = bisect.bisect_left(self.distance, self.distance[start] + span)
            release = min(max(release, start+2), end-2)
            if release > start+2 and abs(self.distance[release-1] - self.distance[start] - span) < abs(
                                          self.distance[release] - self.distance[start] - span):
                release -= 1
            if not (self.a.moving and self.b.moving):
                release = min(release, self.ticks[i+1] + round(.092*self.fps))
            if self.grounded:
                release = max(release, self.ticks[i+1] + 1)
        # A long terminal hold belongs to the final two stance poses.
        finish = self.last if i == self.n-2 and not self.b.moving else end
        release = min(release, finish - round(max(3., .19*self.fps)))
        if release <= start + 1:
            raise ValueError("Keine Zeit für Abrollen und Schwungphase.")
        contact = Contact(side, start, release, center, yaw, w, [])
        for k in range(start, release+1):
            u = (k - start)/(release-start)
            distance = self.distance[release] - self.distance[start]
            if i and distance > .03:
                u = (self.distance[k] - self.distance[start])/distance
            tilt = mix(self.A.stance_pitch(i, u, side), self.B.stance_pitch(i, u, side), self.weight(k))
            if i == 0 and not self.a.moving:
                tilt = 27. * ease((u-.66)/.34)
            foot = on_ground(center, yaw, tilt)
            contact.shoes.append(foot)
            self.feet[k][side] = foot
        return contact

    def boundary(self, first):
        """Unmodified trailing limb at each dynamic boundary, or a collecting step."""
        side = self.side(-1 if first else self.n-1)
        rail = self.A if first else self.B
        t = self.ticks[1] if first else self.ticks[-2]
        if rail.static:
            start = 0 if first else t
            end = round(.27*self.fps) if first else self.end
            f = self.frames[0 if first else -1]
            loc, relative = rail.placement(0, side)
            center = add(f.root, rotate(f.rotations["Root"], loc))
            yaw = heading(f.rotations["Root"]) + relative
            shoes = []
            for k in range(start, end+1):
                u = (k-start)/(end-start)
                tilt = 17.*ease((u-.56)/.44) if first else -7.*(1.-ease(u/.16))
                foot = on_ground(center, yaw, tilt)
                shoes.append(foot)
                self.feet[k][side] = foot
            return Contact(side, start, end, center, yaw, 0. if first else 1., shoes)
        start, end = (0, t) if first else (t, self.end)
        yaw = rail.port.yaw + (0. if first else self.turn)
        offset = sub(self.frames[start].root, rotate(ry(yaw), rail.frame(start).root))
        for k in range(start, end+1):
            self.feet[k][side] = shoe(rail.frame(k), side).move(yaw, offset)

    def final(self):
        side = self.side(self.n)
        rail = self.B
        f = self.frames[-1]
        loc, relative = rail.placement(self.n, side)
        center = add(f.root, rotate(f.rotations["Root"], loc))
        yaw = heading(f.rotations["Root"]) + relative
        start = self.last if rail.static else self.end
        for k in range(start, self.end+1):
            foot = on_ground(center, yaw, 0. if rail.static else rail.stance_pitch(self.n, 0., side))
            self.feet[k][side] = foot
        return start

    def aim_first(self, original):
        """Transport the first recovering foot onto a possibly rotated target."""
        side, end = self.side(1), self.ticks[1]
        goal = self.feet[end][side]
        delta = sub(goal.pos, original.pos)
        change = qmul(goal.rot, inv(original.rot))
        toes = qmul(goal.toes, inv(original.toes))
        if length(delta) < .000001 and angle(I, change) < .0001 and angle(I, toes) < .0001:
            return
        start = max((i for i in range(end) if self.feet[i][side].contact), default=0)
        for i in range(start+1, end):
            w = smoother((i-start)/(end-start))
            f = self.feet[i][side]
            x, y, z = add(f.pos, mul(delta, w))
            r = qmul(slerp(I, change, w), f.rot)
            t = qmul(slerp(I, toes, w), f.toes)
            self.feet[i][side] = Shoe((x, max(y, toe_floor(r, t)), z), r, t)

    def swing(self, i, start, end):
        """Transport the swing between *actual* stance anchors.

        For each source, subtract a smooth chord between its ankle endpoints,
        rotate the residual into the new path frame, then restore the common
        chord. Endpoint velocities survive this operation. Roll and toe flexion
        use separate quaternion corrections so the toe can unroll in flight.
        """
        side = self.side(i)
        a = self.feet[start][side]
        b = self.feet[end][side]
        span = end - start
        if span < 3:
            raise ValueError(f"{side}: Schwungphase zu kurz.")

        def template(rail):
            if rail.static:
                # A stationary reference supplies no swing. Use a short
                # collecting step with a rounded lift and a level touchdown.
                turn_a, turn_b = heading(a.rot), heading(b.rot)
                relative_a = turn_a - heading(self.frames[start].rotations["Root"])
                relative_b = turn_b - heading(self.frames[end].rotations["Root"])
                def rest(u, h, line, k):
                    yaw = turn_a + wrap(turn_b - turn_a)*h
                    body = self.frames[k]
                    sign = 1. if side == "Left" else -1.
                    arc = math.sin(math.pi*u)**2
                    if self.turn:
                        # The chord cuts through the inside of a tight bend.
                        # Carry the free shoe alongside the pelvis mid-swing.
                        q = body.rotations["Root"]
                        gain = smoother(min(u, 1.-u)/.33)
                        desired = heading(q) + relative_a + wrap(relative_b-relative_a)*h
                        yaw += wrap(desired-yaw)*gain
                        loc = rotate(inv(q), sub(line, body.root))
                        x = sign*mix(.082, .112, h)
                        line = add(line, rotate(q, ((x-loc[0])*gain, 0., 0.)))
                    tilt = mix(pitch(a.rot), pitch(b.rot), h) + 13.*math.sin(math.tau*u)*math.sin(math.pi*u)
                    foot = qmul(ry(yaw), rx(tilt))
                    toe = slerp(a.toes, b.toes, h)
                    toe = slerp(toe, foot, arc)
                    clearance = .062*arc
                    offset = rotate(ry(yaw), (.023*sign*arc, 0., 0.))
                    return Shoe((line[0]+offset[0], toe_floor(foot, toe)+clearance, line[2]+offset[2]),
                                foot, toe)
                return rest

            takeoff = rail.hit(i).release
            landing = rail.hit(i+2).tick
            source_a = rail.foot(takeoff, side)
            source_b = rail.foot(landing, side)
            yaw_a = wrap(heading(a.rot) - heading(source_a.rot))
            yaw_b = wrap(heading(b.rot) - heading(source_b.rot))
            correction = [tuple(qmul(getattr(out, key), inv(getattr(src, key))) for key in ("rot", "toes"))
                          for out, src in ((a, source_a), (b, source_b))]
            slope = clamp(span/(landing-takeoff), .55, 1.65)

            def fly(u, h, line, k):
                p = herm(0., 1., slope, slope, u)
                tick = mix(takeoff, landing, p)
                source = rail.foot(tick, side)
                residual = sub(source.pos, lerp(source_a.pos, source_b.pos, smoother(p)))
                yaw = yaw_a + wrap(yaw_b-yaw_a)*h
                c = [slerp(x, y, h) for x, y in zip(*correction)]
                world = add(line, rotate(ry(yaw), residual))
                # The free limb is carried by the moving pelvis. Retain the
                # original recovery arc in body space away from the endpoints.
                frame = rail.source(tick)
                local = rotate(inv(frame.rotations["Root"]), sub(source.pos, frame.root))
                out = self.frames[k]
                carried = add(out.root, rotate(out.rotations["Root"], local))
                pos = lerp(world, carried, smoother(min(u, 1.-u)/.31))
                rot, toes = qmul(c[0], source.rot), qmul(c[1], source.toes)
                if self.turn:
                    # The next anchor may be well around the corner. Keep
                    # the recovering shoe aligned with the trunk while it
                    # passes the loaded leg, then prepare the new heading.
                    align = qmul(out.rotations["Root"], inv(frame.rotations["Root"]))
                    gain = smoother(min(u, 1.-u)/.38)
                    rot = slerp(rot, qmul(align, source.rot), gain)
                    toes = slerp(toes, qmul(align, source.toes), gain)
                return Shoe(pos, rot, toes)
            return fly

        left, right = template(self.A), template(self.B)
        for k in range(start+1, end):
            u = (k-start)/span
            h = smoother(u)
            line = lerp(a.pos, b.pos, h)
            x, y = left(u, h, line, k), right(u, h, line, k)
            w = self.weight(k)
            pos = lerp(x.pos, y.pos, w)
            rot = slerp(x.rot, y.rot, w)
            toes = slerp(x.toes, y.toes, w)
            floor = toe_floor(rot, toes) + .008*math.sin(math.pi*u)**2
            height = max(pos[1], floor)
            self.feet[k][side] = Shoe((pos[0], height, pos[2]), rot, toes)

    def attitude(self):
        """Small anticipatory trunk pitch, inward lean and initial weight transfer."""
        dt = (self.last - self.first)/self.fps
        accel = (self.b.speed - self.a.speed)/dt
        lateral = math.radians(self.turn)*.5*(self.b.speed+self.a.speed)/dt
        for k, f in enumerate(self.frames):
            w = self.weight(k)
            u = clamp((k-self.first)/(self.last-self.first))
            bell = 16.*u*u*(1.-u)**2
            f.rotations["Spine"] = qmul(f.rotations["Spine"],
                qmul(rx(clamp(1.75*accel, -6.5, 6.5)*bell), rz(-clamp(2.1*lateral, -8., 8.)*bell)))
            f.rotations["Neck"] = qmul(f.rotations["Neck"], rx(-clamp(accel, -4., 4.)*bell))
            shift = 0.
            if not self.a.moving:
                d = 1. if self.entry == "Left" else -1.
                shift = .054*d*smoother(k/(.33*self.fps))*(1.-smoother((k-.35*self.fps)/(.49*self.fps)))
            if not self.b.moving:
                d = 1. if self.side(self.n-1) == "Left" else -1.
                h = self.end-k
                shift += .045*d*smoother(h/(.31*self.fps))*(1.-smoother((h-.32*self.fps)/(.55*self.fps)))
            f.hips = add(f.hips, (shift, -.007*bell, .006*accel*bell))

    def smooth(self):
        """Flatten the path into a sagittal strip for the sparse leg optimizer.

        Horizontal world-space anchors remain immutable. Only the airborne
        ankle and pelvis corrections are transported back to the curved path.
        """
        plans = []
        def slope(q):
            # A large yaw relative to the root does not steepen the sole.
            return math.degrees(math.atan2(-rotate(q, Z)[1], rotate(q, Y)[1]))
        for f, feet, s in zip(self.frames, self.feet, self.distance):
            offset = (0., 0., s)
            root = inv(f.rotations["Root"])
            q = f.rotations["Hips"]
            roll = math.degrees(math.atan2(rotate(q, X)[1], rotate(q, Y)[1]))
            body = SimpleNamespace(hip=add(f.hips, offset), pelvis=(heading(q), pitch(q), roll))
            shoes = {}
            for name, foot in feet.items():
                loc = add(offset, rotate(root, sub(foot.pos, f.root)))
                plan = Foot(loc, heading(qmul(root, foot.rot)), slope(foot.rot),
                            slope(foot.toes), foot.contact)
                if not foot.contact:
                    bank = max(abs(rotate(q, X)[1]) for q in (foot.rot, foot.toes))
                    plan.surface = max(toe_floor(foot.rot, foot.toes), shoe_floor(plan)+.062*bank)
                shoes[name] = plan
            plans.append((offset, body, shoes))
        speed = max(self.a.speed, self.b.speed)
        self.loads = loads(self.frames, self.feet, self.distance, self.fps)
        refine(plans, self.fps, False, clamp(.70*speed, 1., 3.8), walking=speed < 1.7,
               dynamics=self.loads)
        for i, (f, feet, plan) in enumerate(zip(self.frames, self.feet, plans)):
            offset, body, shoes = plan
            left = (i/self.ticks[1]-.48)/.54 if self.a.moving else i/(.22*self.fps)
            right = ((self.end-i)/(self.end-self.ticks[-2])-.48)/.54 if self.b.moving else (self.end-i)/(.22*self.fps)
            gain = smoother(min(left, right))
            f.hips = lerp(f.hips, sub(body.hip, offset), gain)
            for n, foot in feet.items():
                if foot.contact:
                    continue
                goal = add(f.root, rotate(f.rotations["Root"], sub(shoes[n].pos, offset)))
                x, y, z = lerp(foot.pos, goal, gain)
                feet[n] = Shoe((x, max(y, shoes[n].surface), z), foot.rot, foot.toes)

    def preserve_velocity(self):
        """Match a source's first angular and translational difference at each cut."""
        for rail, start, sign in ((self.A, 0, 1), (self.B, self.end, -1)):
            if rail.static:
                continue
            yaw = rail.port.yaw + (0. if sign > 0 else self.turn)
            offset = sub(self.frames[start].root, rotate(ry(yaw), rail.frame(start).root))
            count = max(2, round(.065*self.fps))
            for step in range(1, count):
                k = start + step*sign
                src = rail.frame(k)
                w = smoother((step-1)/(count-1))
                f = self.frames[k]
                f.hips = lerp(src.hips, f.hips, w)
                for side, _ in SIDES:
                    old = shoe(src, side).move(yaw, offset)
                    new = self.feet[k][side]
                    if new.contact or old.contact:
                        continue
                    x, y, z = lerp(old.pos, new.pos, w)
                    r, t = slerp(old.rot, new.rot, w), slerp(old.toes, new.toes, w)
                    self.feet[k][side] = Shoe((x, max(y, toe_floor(r, t)), z), r, t)

    def soften(self):
        """Anticipate reach limits instead of clamping a straight knee in one frame."""
        envelope = [0.] * (self.end+1)
        radius = max(3, round(.105*self.fps))
        kernel = [(1.-smoother(abs(j)/radius))**8 for j in range(-radius, radius+1)]
        for i, (f, feet) in enumerate(zip(self.frames, self.feet)):
            q = f.rotations["Root"]
            hip = add(f.root, rotate(q, f.hips))
            pelvis = qmul(q, f.rotations["Hips"])
            limit = .89698 - .00088*smoother(min(i, self.end-i)/(.22*self.fps))
            for side, _ in SIDES:
                upper = add(hip, rotate(pelvis, OFFSET[side+"UpperLeg"]))
                foot = feet[side].pos
                d = flat_distance(upper, foot)
                required = upper[1] - foot[1] - math.sqrt(max(0., limit**2-d**2))
                if required > 0.:
                    for j in range(max(0, i-radius), min(self.end, i+radius)+1):
                        envelope[j] += kernel[j-i+radius]*required**8
        maximum = 0.
        for i, (f, v) in enumerate(zip(self.frames, envelope)):
            if v > 0.:
                drop = v**.125*smoother(min(i, self.end-i)/(.085*self.fps))
                maximum = max(maximum, drop)
                f.hips = sub(f.hips, (0., drop, 0.))
        if maximum > .045:
            raise ValueError(f"Bein außer Reichweite, Beckenabsenkung {maximum*1000:.0f} mm nötig.")
        return maximum

    def separate(self):
        """Transport the swing laterally when the two soles pass too close."""
        radius = max(3, round(.135*self.fps))
        kernel = [(1.-smoother(abs(j)/radius))**8 for j in range(-radius, radius+1)]
        gaps = [_shoe_gap(pair, inv(f.rotations["Root"])) for f, pair in zip(self.frames, self.feet)]
        if any(gap < -.003 and all(f.contact for f in pair.values())
               for gap, pair in zip(gaps, self.feet)):
            raise ValueError("Überkreuzen der Sohlen im Doppelstütz. Mehr Schritte oder "
                             "den anderen Stützfuß wählen.")
        max_shift = 0.
        for side, sign in SIDES:
            envelope = [0.] * (self.end+1)
            for i, gap in enumerate(gaps):
                if gap >= .007 or self.feet[i][side].contact:
                    continue
                amount = (.007-gap)/sum(not x.contact for x in self.feet[i].values())
                for j in range(max(0, i-radius), min(self.end, i+radius)+1):
                    envelope[j] += kernel[j-i+radius]*amount**8
            boundary = [i for i, feet in enumerate(self.feet)
                        if feet[side].contact or i in (0, self.end)]
            for i, v in enumerate(envelope):
                if not v or self.feet[i][side].contact:
                    continue
                k = bisect.bisect_left(boundary, i)
                t = min(i-boundary[k-1], boundary[k]-i)
                shift = v**.125*smoother(t/(.095*self.fps))
                max_shift = max(max_shift, shift)
                direction = rotate(self.frames[i].rotations["Root"], (sign*shift, 0., 0.))
                f = self.feet[i][side]
                self.feet[i][side] = Shoe(add(f.pos, direction), f.rot, f.toes)
        if max_shift > .075:
            raise ValueError(f"Überkreuzen der Füße um {max_shift*1000:.0f} mm. "
                             "Mehr Schritte oder eine kleinere Drehung wählen.")
        return max_shift

    def solve(self):
        self.body()
        self.attitude()
        leading = self.boundary(True)
        if not leading:
            original = self.feet[self.ticks[1]][self.side(1)]
        self.boundary(False)
        finish = self.final()
        contacts = [self.plan(i) for i in range(self.n-1)]
        if leading:
            self.swing(-1, leading.release, self.ticks[1])
        else:
            self.aim_first(original)
        for i, support in enumerate(contacts):
            end = self.ticks[i+2] if i < self.n-2 else finish
            self.swing(i, support.release, end)
        self.smooth()
        width = self.separate()
        peak = self.soften()
        self.preserve_velocity()
        for k, (f, feet) in enumerate(zip(self.frames, self.feet)):
            try:
                peak = max(peak, constrain(f, feet, self.tracking[k]))
            except ValueError as exc:
                raise ValueError(f"Bei {k/self.fps:.3f} s im Übergang: {exc}") from exc
        constraints = _sole_constraints(self.frames, self.feet, self.fps) if self.loads else None
        correction = correct(self.frames, self.loads, self.fps, constraints)
        if correction:
            for f, feet in zip(self.frames, self.feet):
                peak = max(peak, constrain(f, feet))
        seam = 0.
        for rail, i in ((self.A, 1), (self.B, self.end-1)):
            if not rail.static:
                source = rail.frame(i)
                seam = max(seam, max(angle(source.rotations[k], self.frames[i].rotations[k])
                                     for k in JOINTS if k != "Root"))
        return self.frames, {
            "steps": self.n,
            "turn_deg": self.turn,
            "support": self.entry.lower(),
            "pelvis_margin_mm": round(1000.*peak, 3),
            "swing_lateral_mm": round(1000.*width, 3),
            "balance_adjustment_mm": round(1000.*correction, 3),
            "adjacent_pose_error_deg": round(seam, 6),
            "peak_root_acceleration_mps2": round(self.acceleration, 4),
            "peak_yaw_speed_deg_s": round(self.yaw_speed, 4),
            "step_times": [round((finish if i == self.n else t)/self.fps, 6)
                           for i, t in enumerate(self.ticks)],
        }

