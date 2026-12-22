"""Plan contacts in object space and solve the corresponding hand choreography.

Only the generator's standard-library rig is required. The optional glTF
surface checker runs afterwards, independently of these kinematic targets.
"""
import math
from dataclasses import dataclass

import props
from hands import wrist_target, align
from interaction_grip import profile, aperture, clearance, index_contact
from kinematics import (ZERO, Y, Z, SIDES, OFFSET, Sample, add, sub, mul, dot,
                        cat, clamp, euler, inv, length, lerp, qdot, qmul, I,
                        normalized, orientation, rotate, ry, rz, slerp, smoother, unit)
from poses import make_pose, check_keys, require, track, valid_num


def _vec(v, label):
    require(isinstance(v, (tuple, list)) and len(v) == 3 and all(valid_num(x) for x in v),
            label+" benötigt drei endliche Zahlen.")
    return tuple(v)


def _mapping(data, keys, label):
    require(isinstance(data, dict), label+" muss ein Objekt sein.")
    check_keys(data, keys)


def _num(v, label, lo=-360., hi=360.):
    require(valid_num(v) and lo <= v <= hi, f"{label} muss zwischen {lo} und {hi} liegen.")
    return v


def _acos(c):
    return math.acos(clamp(c, -1., 1.))


@dataclass
class Contact:
    spec: dict
    hand: tuple
    digits: list
    start: float
    end: float
    reach: float
    withdraw: float
    arc: tuple
    pole: object
    yaw_range: tuple = ()

    def pose(self, pos, rotation, released, root, t):
        """Positions and orientations in world coordinates, fingers local."""
        q = qmul(rotation, self.hand)
        palm = self.spec["palm"]
        side = self.spec["side"].title()
        center = add(pos, rotate(rotation, self.spec["center"]))
        offset = ((0., .043*released, 0.) if self.spec["shape"] == "press"
                  else clearance(side, released))
        goal = add(center, rotate(q, sub(offset, palm)))
        pole = rotate(root, self.pole(t)) if self.pole else None
        return goal, q, pole, dict(aperture(self.digits, released))


def _contacts(data, duration, scale, slots):
    rows = data.get("contacts")
    require(isinstance(rows, list) and 1 <= len(rows) <= 256, "1 bis 256 Griffphasen angeben.")
    out = {"left": [], "right": []}
    common = ("side", "start", "end", "shape", "center", "reach", "withdraw", "pole", "arc")
    for row in rows:
        require(isinstance(row, dict), "Kontakt muss ein Objekt sein.")
        is_press = row.get("shape") == "press"
        _mapping(row, common+(("normal", "up", "twist", "control", "section") if is_press else
                             ("socket", "yaw", "palm", "radius", "slide", "rotation")), "Kontakt")
        side = row.get("side")
        require(side in ("left", "right"), "Griffseite als left oder right angeben.")
        s = 1 if side == "left" else -1
        start = _num(row.get("start", 0.), "start", 0., duration)
        end = _num(row.get("end", duration), "end", 0., duration)
        require(end > start, f"Ungültiges Kontaktfenster {start} .. {end}.")
        reach = _num(row.get("reach", .68/scale), "reach", 1.e-5, 120.)
        withdraw = _num(row.get("withdraw", .72/scale), "withdraw", 1.e-5, 120.)
        default_arc = (s*.016, .006, -.004) if is_press else (s*.054, -.012, -.018)
        arc = _vec(row.get("arc", default_arc), "arc")
        pole = row.get("pole")
        if pole is not None:
            if isinstance(pole, list) and pole and isinstance(pole[0], list):
                pole = track(pole, 3, duration)
            else:
                fixed = _vec(pole, "pole")
                pole = lambda t, value=fixed: value
        if is_press:
            point = _vec(row.get("center"), "center")
            normal = unit(_vec(row.get("normal"), "normal"))
            require(length(normal) > .99999, "Kontaktfläche benötigt eine Richtung.")
            up = unit(_vec(row.get("up", Y if abs(normal[1]) < .95 else Z), "up"))
            require(length(up) > .99999 and abs(dot(normal, up)) < .99999,
                    "up darf nicht parallel zur Flächennormalen verlaufen.")
            hand = qmul(orientation(mul(normal, -1.), up), ry(_num(row.get("twist", 0.), "twist")))
            palm, pairs = index_contact(side.title())
            section = row.get("section", "housing")
            control = row.get("control", "surface")
            require(isinstance(control, str) and control and isinstance(section, str) and
                    section in ({"housing"} | {v["section"] for v in slots.values()}),
                    "Gültige Bedienelement- und Bereichsnamen angeben.")
            spec = dict(side=side, socket=control, start=start*scale, end=end*scale,
                        center=list(point), normal=list(normal), palm=list(palm), hand_xyzw=list(hand),
                        section=section, shape="press", pads=["Index"])
            out[side].append(Contact(spec, hand, pairs, start, end, reach, withdraw, arc, pole))
            continue
        key = row.get("socket", "main")
        require(isinstance(key, str) and key in slots, f"Kein Griff {key!r}. Vorhanden: {list(slots)}.")
        slot = slots[key]
        require(not ("yaw" in row and "rotation" in row), "yaw oder rotation angeben.")
        require(not ("slide" in row and "center" in row), "slide oder center angeben.")
        socket_q = euler(*slot["rotation"])
        shift = _num(row.get("slide", 0.), "slide", -slot["length"]*.5, slot["length"]*.5)
        center = _vec(row.get("center", add(slot["center"], rotate(socket_q, (0., shift, 0.)))), "center")
        search = ()
        if "rotation" in row:
            hand = euler(*_vec(row["rotation"], "rotation"))
        else:
            setting = row.get("yaw", "auto")
            if setting == "auto" or isinstance(setting, list):
                limits = ((-65., -4.) if s == 1 else (4., 65.)) if setting == "auto" else setting
                require(len(limits) == 2, "yaw benötigt zwei Suchgrenzen.")
                low, high = (_num(k, "yaw", -180., 180.) for k in limits)
                require(0. < high-low <= 180., "yaw braucht aufsteigende Grenzen mit höchstens 180° Abstand.")
                search = (low, high, socket_q)
                yaw = (low+high)*.5
            else:
                yaw = _num(setting, "yaw")
            hand = qmul(socket_q, euler(yaw, -90., 0.))
        # The ribbed handles have a 15.6 mm core and 16.1 mm outer rings.
        default_radius = slot["radius"] if data.get("geometry") or data["model"] == "survey" else .01595
        radius = _num(row.get("radius", default_radius), "radius", .011, .022)
        shape = row.get("shape", "grip")
        palm, pairs = profile(side.title(), radius, shape)
        palm = _vec(row.get("palm", palm), "palm")
        spec = dict(side=side, socket=key, start=start*scale, end=end*scale,
                    center=list(center), palm=list(palm), hand_xyzw=list(hand),
                    radius=radius, section=slot["section"], shape=shape)
        if "rotation" not in row:
            spec["yaw"] = yaw
        out[side].append(Contact(spec, hand, pairs, start, end, reach, withdraw, arc, pole, search))
    for side, windows in out.items():
        windows.sort(key=lambda c: c.start)
        for a, b in zip(windows, windows[1:]):
            require((b.start-a.end)*scale >= .12-1.e-7,
                    f"{side}: Zum Umgreifen mindestens 0,12 s zwischen Kontakten einplanen.")
    return {k: v for k, v in out.items() if v}


def _aim_model(data, duration):
    opt = data.get("aim")
    if opt is None:
        return None, None
    _mapping(opt, ("origin", "axis", "target"), "aim")
    at = (.117, .002, .105) if data["model"] == "survey" else ZERO
    at = _vec(opt.get("origin", at), "aim.origin")
    axis = _vec(opt.get("axis", Z), "aim.axis")
    require(length(axis) > 1.e-6, "aim.axis ist ein Nullvektor.")
    target = track(opt.get("target"), 4, duration)
    require(target and all(0. <= key[4] <= 1. for key in opt["target"]),
            "aim.target benötigt [Zeit, X, Y, Z, Gewicht 0…1].")
    return dict(origin=list(at), axis=list(unit(axis)), targets=[]), target


def _aim(q, pivot_pos, target, weight, origin, axis):
    """Align the optical ray through its offset lens, keeping the pivot fixed.

    Solve |origin + d * axis| = |target - pivot_pos| for the forward root.
    Merely rotating the local Z vector towards the subject causes parallax.
    """
    if weight <= 0.:
        return q
    diff = sub(target, pivot_pos)
    along = dot(axis, origin)
    radicand = dot(diff, diff)-dot(origin, origin)+along*along
    require(radicand > 0. and math.sqrt(radicand) > along, "Optisches Ziel liegt zu nah am Gerät.")
    axis_point = add(origin, mul(axis, math.sqrt(radicand)-along))
    ray = rotate(q, axis_point)
    require(dot(unit(ray), unit(diff)) > -.99999,
            "Optisches Ziel liegt direkt hinter dem Gerät. Rotation mitführen.")
    return slerp(q, qmul(align(ray, diff), q), weight)


def _lowpass(values, alpha, loop):
    """Causal one-pole filter, with the exact periodic initial state."""
    state = values[0]
    if loop:
        # A pass from zero contributes the input term of the fixed point.
        state = (0.,)*len(state)
        for sample in values:
            state = tuple(x+alpha*(y-x) for x, y in zip(state, sample))
        coefficient = 1.-(1.-alpha)**len(values)
        state = tuple(x/coefficient for x in state)
    filtered = []
    for sample in values:
        state = tuple(x+alpha*(y-x) for x, y in zip(state, sample))
        filtered.append(state)
    return filtered


def _carry(opt, clip):
    """Follow a damped fraction of torso motion for carried objects.

    Two cascaded first-order sections give a predictable lag, even if the
    animation is exported at another sampling rate. Filtering takes place
    relative to Root so forward motion never falls behind the character.
    """
    _mapping(opt, ("bone", "translation", "rotation", "lag_ms"), "carry")
    bone = opt.get("bone", "UpperChest")
    require(bone in ("UpperChest", "Chest", "Hips"), "carry.bone benötigt UpperChest, Chest oder Hips.")
    gain = _vec(opt.get("translation", (.56, .64, .48)), "carry.translation")
    require(all(0. <= x <= 1. for x in gain), "carry.translation braucht Gewichte in 0…1.")
    strength = _num(opt.get("rotation", .32), "carry.rotation", 0., 1.)
    lag = _num(opt.get("lag_ms", 56.), "carry.lag_ms", 0., 500.)
    samples = []
    for f in clip.frames[:-1] if clip.loop else clip.frames:
        p, q = f.fk()
        local = inv(q["Root"])
        pos = rotate(local, sub(p[bone], f.root))
        r = qmul(local, q[bone])
        if samples and qdot(samples[0][3:], r) < 0.:
            r = tuple(-x for x in r)
        samples.append((*pos, *r))
    center = tuple(sum(axis)/len(samples) for axis in zip(*samples))
    rotation = inv(normalized(center[3:]))
    alpha = 2./(2.+clip.fps*lag*.001)
    for _ in range(2):
        samples = _lowpass(samples, alpha, clip.loop)
    if clip.loop:
        samples.append(samples[0])
    out = []
    for sample in samples:
        delta = tuple(k*(x-y) for k, x, y in zip(gain, sample, center))
        turn = slerp(I, qmul(normalized(sample[3:]), rotation), strength)
        out.append((center[:3], delta, turn))
    return out


def _object_frames(data, clip, prop, windows, duration):
    pos = track(data.get("position"), 3, duration)
    rot = track(data.get("rotation", [[0., 0., 0., 0.]]), 3, duration)
    require(pos and rot, "Position und Rotation des Geräts benötigen gültige Schlüssel.")
    pivot = _vec(data.get("pivot", ZERO), "pivot")
    space = data.get("space", "root")
    require(space in ("world", "root"), "Als Objektraum root oder world angeben.")
    carry = None
    if "carry" in data:
        require(space == "root", "carry benötigt einen körperbezogenen Objektraum (root).")
        carry = _carry(data["carry"], clip)
        prop["carry"] = data["carry"]
    external = data.get("external_support", False)
    require(type(external) is bool, "external_support ist true oder false.")
    aim, subject = _aim_model(data, duration)
    if aim:
        prop["aim"] = aim
    prop.update(space=space, pivot=list(pivot), external_support=external)
    last = None
    for i, frame in enumerate(clip.frames):
        t = i/(len(clip.frames)-1)*duration
        root = frame.rotations["Root"]
        unroot = inv(root)
        pivot_pos = pos(t)
        rot_q = euler(*rot(t))
        if carry:
            anchor, delta, turn = carry[i]
            pivot_pos = add(add(anchor, delta), rotate(turn, sub(pivot_pos, anchor)))
            rot_q = qmul(turn, rot_q)
        if aim:
            x, y, z, w = subject(t)
            v = (x, y, z)
            rot_q = _aim(rot_q, pivot_pos, v, w, sub(aim["origin"], pivot), aim["axis"])
            target = v if space == "root" else rotate(unroot, sub(v, frame.root))
            aim["targets"].append([*target, w])
        obj_pos = sub(pivot_pos, rotate(rot_q, pivot))
        if space == "root":
            p, q = add(frame.root, rotate(root, obj_pos)), qmul(root, rot_q)
            local, r = obj_pos, rot_q
        else:
            p, q = obj_pos, rot_q
            local, r = rotate(unroot, sub(p, frame.root)), qmul(unroot, q)
        prop["transforms"].append([*local, *r])
        if last and not external:
            prev, old_p, old_q = last
            # The first/last interval may be only partly supported when a
            # contact falls between the exported keys.
            supported = any(c.spec["shape"] != "press" and max(prev, c.start) < min(t, c.end)-1.e-10
                            for group in windows.values() for c in group)
            if not supported and (length(sub(old_p, p)) > 1.e-6 or abs(qdot(old_q, q)) < 1.-1.e-10):
                raise ValueError(f"{clip.name} bei {i/clip.fps:.3f} s: Objekt bewegt sich ohne Kontakt. "
                                 "Stützhand oder external_support angeben.")
        last = (t, p, q)
        yield frame, t, root, p, q


def _blend_poles(a, b, u, root, s):
    if a is None and b is None:
        return None
    default = rotate(root, (s*.68, -.94, -.75))
    return lerp(default if a is None else a, default if b is None else b, u)


def _hand_plan(group, t, root, p, q, s):
    """Return wrist goal, hand orientation, pole, fingers, IK mix, thumb arc.

    A short gap connects two contacts directly via their open poses. Longer
    transitions pass through the authored free-hand pose.
    """
    before = next((c for c in reversed(group) if c.start <= t), None)
    if before and t <= before.end:
        return (*before.pose(p, q, 0., root, t), 1., 0.)
    after = next((c for c in group if t < c.start), None)
    if before and after and after.start-before.end < before.withdraw+after.reach:
        gap = after.start-before.end
        v = (t-before.end)/gap
        first = .62*before.withdraw/(before.withdraw+after.reach)
        last = .62-first
        a, b, f, u = before.pose(p, q, smoother(v/first), root, t)
        c, d, g, w = after.pose(p, q, smoother((1.-v)/last), root, t)
        # 6th-degree envelope has zero velocity and acceleration at both ends.
        lo = first*.63
        hi = 1.-last*.63
        z = clamp((v-lo)/(hi-lo))
        h = smoother(z)
        bend = rotate(root, lerp(before.arc, after.arc, h))
        wrist = add(lerp(a, c, h), mul(bend, (4*z*(1-z))**3))
        switching = (before.spec["shape"] == "press") != (after.spec["shape"] == "press")
        thumb_arc = 14.*(4.*h*(1.-h))**2 if switching else 0.
        return (wrist, slerp(b, d, h), _blend_poles(f, g, h, root, s),
                {k: slerp(u[k], w[k], h) for k in u}, 1., thumb_arc)
    if before and t-before.end < before.withdraw:
        event, delta = before, (t-before.end)/before.withdraw
    elif after and after.start-t < after.reach:
        event, delta = after, (after.start-t)/after.reach
    else:
        return None
    release = smoother(delta/.49)
    weight = 1.-smoother((delta-.39)/.61)
    goal, hand, pole, digits = event.pose(p, q, release, root, t)
    z = clamp((delta-.26)/.74)
    goal = add(goal, mul(rotate(root, event.arc), (4*z*(1-z))**3))
    # Curling into the pointing shape takes the middle finger past the
    # thumb tip. Lift the CMC throughout this pass, with locked endpoints.
    arc = 14.*(4.*weight*(1.-weight))**2 if event.spec["shape"] == "press" else 0.
    return goal, hand, pole, digits, weight, arc


def _shoulder(frame, side, goal, weight, maximum):
    """Protract the clavicle a little before the arm reaches its limit.

    Law of cosines on clavicle, arm and shoulder-to-target gives the minimum
    required swing without stretching the limb. Keep some flexion in reserve.
    """
    if not maximum:
        return
    p, q = frame.fk()
    shoulder = side+"Shoulder"
    collar = sub(p[side+"UpperArm"], p[shoulder])
    toward = sub(goal, p[shoulder])
    a, d = length(collar), length(toward)
    if d < 1.e-6:
        return
    theta = _acos(dot(unit(collar), unit(toward)))
    if theta < 1.e-5 or theta > math.pi-1.e-5:
        return
    capacity = length(OFFSET[side+"LowerArm"])+length(OFFSET[side+"Hand"])-.015
    limit = _acos((a*a+d*d-capacity*capacity)/(2*a*d))
    dist = length(sub(goal, p[side+"UpperArm"]))
    natural = math.radians(1.5+10.*smoother((dist-.27)/.33))
    need = theta-limit
    blended = (natural+need+math.hypot(natural-need, .0436))*.5
    amount = min(theta*.75, math.radians(maximum), blended)*weight
    swing = slerp(I, align(collar, toward), amount/theta)
    frame.rotations[shoulder] = cat(inv(q["UpperChest"]), swing, q[shoulder])


def _pole(frame, side, s, goal, qhand):
    """Guide the elbow outwards with a bias towards a straight wrist."""
    p, _ = frame.fk()
    axis = unit(sub(goal, p[side+"UpperArm"]))
    default = rotate(frame.rotations["Root"], (s*.68, -.94, -.75))
    guide = unit(sub(default, mul(axis, dot(default, axis))))
    back = rotate(qhand, Y)
    ideal = sub(back, mul(axis, dot(axis, back)))
    # An almost straight forearm does not define an elbow plane. Retain the
    # torso-relative guide near that singularity and avoid abrupt pole flips.
    return add(guide, mul(ideal, .89))


def _choose_yaw(group, sequence, shoulder, scale, fps):
    """Solve one axial rotation per contact, preserving rigid attachment.

    Sample throughout the hold rather than following the instantaneous
    optimum. Otherwise the closed hand would slide on the handle. The cost
    penalises unreachable targets first, then peak and sustained wrist bend.
    """
    for event in group:
        if not event.yaw_range:
            continue
        low, high, base = event.yaw_range
        side = event.spec["side"].title()
        sign = 1 if side == "Left" else -1
        a = math.ceil(event.start*scale*fps-1.e-7)
        b = math.floor(event.end*scale*fps+1.e-7)
        frames = sorted({round(a+i/20.*(b-a)) for i in range(21)})

        def loss(yaw):
            event.hand = qmul(base, euler(yaw, -90., 0.))
            bends, error = [], 0.
            for idx in frames:
                f, t, root, p, q = sequence[idx]
                trial = Sample(f.root, f.hips, dict(f.rotations))
                goal, hand, pole, _ = event.pose(p, q, 0., root, t)
                _shoulder(trial, side, goal, 1., shoulder)
                if pole is None:
                    pole = _pole(trial, side, sign, goal, hand)
                error = max(error, wrist_target(trial, side, goal, hand, 1., pole))
                bends.append(_acos(rotate(trial.rotations[side+"Hand"], Y)[1]))
            rms = math.sqrt(sum(x*x for x in bends)/len(bends))
            return 500.*error+max(bends)+.52*rms

        step = (high-low)/10.
        score, angle = min((loss(low+k*step), low+k*step) for k in range(11))
        for _ in range(3):
            step *= .5
            score, angle = min((score, angle), *((loss(yaw), yaw)
                               for yaw in (angle-step, angle+step) if low <= yaw <= high))
        event.hand = qmul(base, euler(angle, -90., 0.))
        event.spec.update(yaw=angle, yaw_bounds=[low, high], hand_xyzw=list(event.hand))


def _loads(windows, t, scale, duration):
    weights = []
    for side in ("left", "right"):
        load = 0.
        for c in windows.get(side, ()):
            if c.spec["shape"] != "press" and c.start <= t <= c.end:
                attack = 1. if c.start == 0. else smoother((t-c.start)*scale/.24)
                decay = 1. if c.end == duration else smoother((c.end-t)*scale/.24)
                load = max(.000001, min(attack, decay))
        weights.append(load)
    return [w/(sum(weights) or 1.) for w in weights]


def _events(clip, contacts):
    for c in contacts:
        press = c["shape"] == "press"
        for key, name in (("start", "touch" if press else "grasp"),
                          ("end", "untouch" if press else "release")):
            time = c[key]
            if 1.e-6 < time < clip.duration-1.e-6:
                clip.events.append(dict(event=name, side=c["side"], time=time, socket=c["socket"]))
        if press:
            continue
        for other in contacts:
            if (other["shape"] != "press" and other["side"] != c["side"] and
                    c["start"] < other["start"] < c["end"] < other["end"]):
                clip.events.append(dict(event="handover", side=other["side"], socket=other["socket"],
                                        time=(other["start"]+c["end"])*.5))


def make_interaction(spec, style, fps, *, source=None):
    """Solve a JSON interaction recipe atop a base pose, gait or copied layer."""
    base = dict(spec)
    data = base.pop("interaction")
    _mapping(data, ("model", "geometry", "position", "rotation", "contacts", "pivot",
                    "space", "external_support", "aim", "carry", "shoulder_deg"), "interaction")
    model = data.get("model")
    require(isinstance(model, str), "interaction.model ist erforderlich.")
    slots = props.handles(model, data.get("geometry"))
    require("prop" not in base, "prop und interaction schließen einander aus.")
    shoulder = _num(data.get("shoulder_deg", 29.), "shoulder_deg", 0., 40.)
    allowed = _num(base.get("reach_mm", 2.), "reach_mm", 0., 100.)
    if source is not None:
        require(source.fps == fps and not source.in_place,
                "Für eine Ebene eine Root-Motion-Quelle mit derselben Bildrate verwenden.")
        require(not {"duration", "base", "body", "style"}.intersection(base),
                "Die Quelle bestimmt Körper, Stil und Dauer der Ebene.")
        require(not source.metadata.get("wrist_targets") and not source.metadata.get("prop"),
                "Bestehende Handziele sind geschützt.")
        require(not any(k in source.metadata for k in ("floorwork", "supports", "hand_contacts")),
                "Kontakt einer Stützhand darf nicht überschrieben werden.")
    clip = make_pose(base, style, fps, source=source)
    if clip.metadata.get("gait"):
        clip.metadata["gait"]["balanced"] = False
    duration = 1. if spec.get("time_unit") == "phase" else spec.get("duration", clip.duration)
    scale = clip.duration/duration
    windows = _contacts(data, duration, scale, slots)
    contacts = sorted((c.spec for group in windows.values() for c in group), key=lambda c: c["start"])
    prop = dict(model=model, transforms=[], contacts=contacts, loads=[],
                grips={side: group[0].spec for side, group in windows.items()})
    if "geometry" in data:
        prop["geometry"] = data["geometry"]
    targets = clip.metadata.setdefault("wrist_targets", {})
    for key, group in windows.items():
        require(key not in targets, f"{key}: Handziel und interaction dürfen sich nicht überlagern.")
        for c in group:
            require(math.ceil(c.start*scale*fps-1.e-7) <= math.floor(c.end*scale*fps+1.e-7),
                    f"{key}: Griffphase ist kürzer als ein Abtastschritt.")
        targets[key] = []
    worst = clip.metadata.get("unreachable_mm", 0.)
    _events(clip, contacts)
    sequence = list(_object_frames(data, clip, prop, windows, duration))
    for group in windows.values():
        _choose_yaw(group, sequence, shoulder, scale, fps)
    for frame, t, root, p, q in sequence:
        prop["loads"].append(_loads(windows, t, scale, duration))
        for side, s in SIDES:
            key = side.lower()
            if key not in windows:
                continue
            plan = _hand_plan(windows[key], t, root, p, q, s)
            if plan is None:
                targets[key].append([*rotate(inv(root), sub(frame.fk()[0][side+"Hand"], frame.root)), 0.])
                continue
            goal, hand, pole, fingers, weight, thumb_arc = plan
            _shoulder(frame, side, goal, weight, shoulder)
            if pole is None:
                pole = _pole(frame, side, s, goal, hand)
            require(length(pole) > 1.e-7, f"{key}: Ungültiger Ellenbogenpol.")
            residual = 1000.*wrist_target(frame, side, goal, hand, weight, pole)
            for event in windows[key]:
                if event.start <= t <= event.end:
                    bend = math.degrees(_acos(rotate(frame.rotations[side+"Hand"], Y)[1]))
                    event.spec["max_wrist_bend_deg"] = max(event.spec.get("max_wrist_bend_deg", 0.),
                                                          round(bend, 4))
            worst = max(worst, residual)
            if residual > allowed+1.e-6:
                raise ValueError(f"{clip.name} bei {t*scale:.3f} s, {key}: Ziel um {residual:.2f} mm "
                                 "außer Reichweite. Objekt oder Körper näher führen.")
            for bone, quat in fingers.items():
                frame.rotations[bone] = slerp(frame.rotations[bone], quat, weight)
            if thumb_arc:
                thumb = side+"Thumb1"
                frame.rotations[thumb] = qmul(rz(-s*thumb_arc), frame.rotations[thumb])
            if weight < 1.:
                goal = frame.fk()[0][side+"Hand"]
            local = rotate(inv(root), sub(goal, frame.root))
            targets[key].append([*local, weight])
    clip.metadata.update(prop=prop, authored_fingers=True, unreachable_mm=round(worst, 6))
    return clip
