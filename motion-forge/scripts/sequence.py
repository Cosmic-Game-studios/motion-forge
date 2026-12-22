"""Compose authored Motion Forge clips before in-place conversion or GLB export.

Use load_sequences(path, clips) or compose(spec, clips). The result owns every
sample and contains non-foot events. Call measure.mark_events once afterwards
to derive fresh foot markers from the final contact intervals.
"""
import copy
import json
import math
import re
import struct
from dataclasses import dataclass, replace
from pathlib import Path

from kinematics import (
    Clip, Sample, SIDES, JOINTS, ZERO, add, sub, length, rotate, qmul,
    slerp, clamp, herm, rx, ry, rz, lerp, smoother,
)
from measure import angle
from sequence_gait import (
    Bridge, Cycle, Port, step_count, transformed, heading,
    Shoe, flat_distance, shoe, constrain, toe_floor, wrap,
)


def _require(test, message):
    if not test:
        raise ValueError(message)


def _keys(data, allowed):
    _require(isinstance(data, dict), "Ein JSON-Objekt wird erwartet.")
    extra = set(data) - set(allowed)
    if extra:
        raise ValueError("Unbekannte Felder: " + ", ".join(sorted(extra)))


def _number(x):
    if type(x) not in (float, int):
        return False
    try:
        return math.isfinite(x)
    except OverflowError:
        return False


def _grid(last, fps):
    """Check the GLB time precision before allocating a repeated sequence.

    At 256 seconds, single-precision spacing exceeds the exported time-grid
    tolerance for some ticks. Every supported rate repeats its fractional
    spacing pattern within the following second.
    """
    _require(last < 2**24, "Zu viele Samples für eine eindeutige GLB-Zeitspur. Folge aufteilen.")
    for i in range(256*fps, min(last, 257*fps)+1):
        time = i / fps
        decoded, = struct.unpack("<f", struct.pack("<f", time))
        _require(abs(decoded-time) <= 1.e-5,
                 "Die Zeitspur der GLB verliert bei über 256 s die nötige Genauigkeit. "
                 "Folge aufteilen oder repeat verkleinern.")


@dataclass
class Segment:
    clip: Clip
    cycle: object
    phase: int
    repeat: int
    start: int
    end: int
    join: dict

    @property
    def span(self):
        return self.end - self.start

    def index(self, tick):
        i = self.start + tick
        n = len(self.clip.frames) - 1
        return i if i <= n else i % n

    def frame(self, tick):
        if self.cycle:
            return self.cycle.frame(tick + self.start)
        return self.clip.frames[self.index(tick)]

    def port(self, outgoing, yaw, origin=ZERO):
        index = self.phase
        if self.cycle and outgoing:
            index += self.repeat*len(self.cycle.marks)
        edge = self.frame(self.span if outgoing else 0)
        neighbor = None if self.cycle else self.frame(self.span-1 if outgoing else 1)
        return Port(edge, yaw, self.cycle, index, origin, neighbor)


def _segment(data, library, first):
    _keys(data, ("clip", "repeat", "phase", "support", "start", "end", "join"))
    name = data.get("clip")
    _require(isinstance(name, str) and name in library,
             f"Quellclip {name!r} fehlt. Den genauen Namen aus --clips oder --poses verwenden.")
    clip = library[name]
    _require(not clip.in_place, f"{name}: Sequenzen vor der In-Place-Ausleitung bilden.")
    _require(not clip.metadata.get("terrain"),
             f"{name}: Höhenprofile benötigen eigene Bodenkontakte. Eine ebene Gangschleife verwenden.")
    _require(not clip.metadata.get("prop"),
             f"{name}: Requisiten erfordern eine gemeinsame Objektspur. Ohne Requisite exportieren.")
    _require(len(clip.frames) > 1 and type(clip.fps) is int and clip.fps > 0,
             f"{name}: ungültige Abtastrate oder Länge.")
    repeat = data.get("repeat", 1)
    _require(type(repeat) is int and repeat >= 1, "repeat muss eine positive ganze Zahl sein.")
    _require(repeat == 1 or clip.loop, f"{name}: repeat benötigt eine geschlossene Schleife.")
    join = data.get("join", {})
    _keys(join, ("steps", "turn", "duration"))
    _require(not first or not join, "join beschreibt den Wechsel zum aktuellen Abschnitt und entfällt am Anfang.")
    if "steps" in join:
        _require(type(join["steps"]) is int and 3 <= join["steps"] <= 24,
                 "join.steps muss ganzzahlig zwischen 3 und 24 liegen.")
    if "turn" in join:
        _require(_number(join["turn"]) and abs(join["turn"]) <= 90.,
                 "join.turn muss zwischen −90 und +90 Grad liegen.")
    if "duration" in join:
        _require(_number(join["duration"]) and .1 <= join["duration"] <= 3.,
                 "join.duration muss zwischen 0,1 und 3 Sekunden liegen.")
    cycle = Cycle(clip)
    n = len(clip.frames)-1
    if cycle.marks:
        _require(not {"start", "end"}.intersection(data),
                 f"{name}: Zum Schnitt einer Gangschleife phase oder support verwenden.")
        support = data.get("support", "auto")
        _require(support in ("left", "right", "auto"), "support muss left, right oder auto sein.")
        phase = data.get("phase", 0.)
        _require(_number(phase) and 0 <= phase < 1., "phase muss von 0 bis unter 1 liegen.")
        def distance(index):
            position = cycle.marks[index].tick / n
            return abs((position - phase + .5) % 1. - .5), position
        available = [i for i, hit in enumerate(cycle.marks)
                     if support in ("auto", hit.side.lower())]
        selected = min(available, key=distance)
        start = cycle.hit(selected).tick
        return Segment(clip, cycle, selected, repeat, start, start + repeat*n, join)
    _require(not {"phase", "support"}.intersection(data),
             f"{name}: phase und support benötigen eine bewegte Gangschleife.")
    start, end = data.get("start", 0.), data.get("end", clip.duration)
    _require(_number(start) and _number(end) and 0. <= start < end <= clip.duration + .00001,
             f"{name}: start und end in Sekunden zwischen 0 und {clip.duration:.4f} angeben.")
    i, j = round(start*clip.fps), round(end*clip.fps)
    _require(j > i, f"{name}: gewählter Zeitbereich ist kürzer als ein Sample.")
    _require(repeat == 1 or (i == 0 and j == n), f"{name}: angeschnittene Schleifen nicht wiederholen.")
    if repeat > 1:
        a, b = clip.frames[0], clip.frames[-1]
        _require(length(sub(a.root, b.root)) < .00001 and length(sub(a.hips, b.hips)) < .00001
                 and all(angle(a.rotations[k], b.rotations[k]) < .05 for k in JOINTS),
                 f"{name}: Standhaltung am Schleifenende passt nicht zum Anfang.")
    return Segment(clip, None, 0, repeat, i, j + n*(repeat-1), join)


def _choices(stage, row):
    """Keep requested phases. Otherwise offer the nearest free strike of each side."""
    cycle = stage.cycle
    if not cycle or "phase" in row:
        return [stage]
    allowed = row.get("support", "auto")
    tracks = stage.clip.metadata.get("wrist_targets", {}).values()
    options = {}
    def rank(i):
        k = cycle.marks[i].tick
        return min(k, cycle.size-k), k
    for i in sorted(range(len(cycle.marks)), key=rank):
        hit = cycle.marks[i]
        if allowed not in ("auto", hit.side.lower()) or hit.side in options:
            continue
        if any(track[hit.tick][3] > .00001 for track in tracks):
            continue
        options[hit.side] = replace(stage, phase=i, start=hit.tick, end=hit.tick+stage.span)
    return list(options.values()) or [stage]


def _phases(stages, rows, name):
    """Find a compatible support sequence, including constraints later in the recipe."""
    # Each retained route finishes on a distinct side. Prefer fewer changes
    # from the nearest phases and preserve earlier decisions on equal cost.
    routes = [(0, 0, [])]
    for i, stage in enumerate(stages):
        requested = stage.join.get("steps")
        candidates = []
        for rank, option in enumerate(_choices(stage, rows[i])):
            feasible = []
            for count, tie, path in routes:
                if requested and path and option.cycle and path[-1].cycle:
                    prior = path[-1]
                    a = prior.cycle.marks[prior.phase].side
                    b = option.cycle.marks[option.phase].side
                    if (a == b) != (requested % 2 == 0):
                        continue
                feasible.append((count+rank, 2*tie+rank, path+[option]))
            if feasible:
                candidates.append(min(feasible, key=lambda route: route[:2]))
        if not candidates:
            raise ValueError(f"{name}, Wechsel {i} ({stages[i-1].clip.name} → {stage.clip.name}): "
                             f"{requested} Schritte passen nicht zu den festgelegten Stützfüßen. "
                             "Gleiche Seiten brauchen eine gerade, wechselnde eine ungerade Zahl. "
                             "Alternativ phase weglassen und support auf auto setzen.")
        routes = candidates
    return min(routes, key=lambda route: route[:2])[2]


def _full_support(frame, label):
    for n, _ in SIDES:
        _require({"heel", "ball", "tip"}.issubset(frame.contacts[n]),
                 f"{label}: kein flacher Doppelstütz ({n}). start/end so wählen, "
                 "dass beide Füße vollständig stehen, oder eine Gangschleife verwenden.")
        sole = shoe(frame, n)
        _require(all(abs(sole.marker(k)[1]) < .00005 for k in ("heel", "ball", "tip")),
                 f"{label}: Fußmarker von {n} liegen nicht auf der Bodenebene.")


def _placement(fixed, candidate):
    """Keep either one or both soles exactly aligned if their yaw allows it."""
    shifts, errors = {}, {}
    def miss(n, shift):
        return max(length(sub(fixed[n].marker(key), add(candidate[n].marker(key), shift)))
                   for key in ("heel", "ball", "tip"))
    for n, _ in SIDES:
        shifts[n] = sub(fixed[n].base(), candidate[n].base())
        errors[n] = miss(n, shifts[n])
    middle = lerp(shifts["Left"], shifts["Right"], .5)
    if max(miss(n, middle) for n, _ in SIDES) < .00001:
        return middle, []
    anchors = [n for n, _ in SIDES if errors[n] < .00001]
    if anchors:
        # Matching one existing shoe avoids a superfluous step.
        hold = min(anchors, key=lambda n: length(shifts[n]))
        return shifts[hold], ["Right" if hold == "Left" else "Left"]
    return middle, ["Right", "Left"]


def _transfer(pose, fixed, targets, support, u):
    """Short unweighted collecting steps for two different standing footprints."""
    feet = dict(fixed)
    for index, n in enumerate(support):
        start, release, land, end = ((.0, .26, .71, 1.) if len(support) == 1 else
                                     ((0., .18, .42, .56), (.44, .58, .82, 1.))[index])
        sign = -1. if n == "Left" else 1.
        shift = smoother((u-start)/(release-start)) * smoother((end-u)/(end-land))
        pose.hips = add(pose.hips, (.052*sign*shift, -.013*shift, .004*shift))
        pose.rotations["Spine"] = qmul(pose.rotations["Spine"], rz(-2.2*sign*shift))
        if u <= release:
            continue
        if u >= land:
            feet[n] = targets[n]
            continue
        a, b = fixed[n], targets[n]
        t = (u-release)/(land-release)
        h = smoother(t)
        arc = math.sin(math.pi*t)**2
        distance = flat_distance(a.pos, b.pos)
        tilt = 8.*math.sin(math.tau*t)*arc
        q = qmul(slerp(a.rot, b.rot, h), rx(tilt))
        x, _, z = lerp(a.pos, b.pos, h)
        lift = (.023+min(.048, .22*distance))*arc
        side = rotate(pose.rotations["Root"], (-.009*sign*arc, 0., 0.))
        pos = add((x, toe_floor(q, q)+lift, z), side)
        feet[n] = Shoe(pos, q, q)
    return feet


def _stationary(left, previous, b, following, duration, fps):
    """Match both soles rigidly and transport endpoint velocities in pose space."""
    incoming = transformed(b.frame, b.yaw)
    fixed = {s: shoe(left, s) for s, _ in SIDES}
    candidate = {s: shoe(incoming, s) for s, _ in SIDES}
    offset, releases = _placement(fixed, candidate)
    right = transformed(b.frame, b.yaw, offset)
    future = transformed(following, b.yaw, offset)
    targets = {s: shoe(right, s) for s, _ in SIDES}
    step = max(flat_distance(fixed[n].pos, targets[n].pos) for n, _ in SIDES)
    yaw = max(angle(fixed[n].rot, targets[n].rot) for n, _ in SIDES)
    _require(step <= .32 and yaw <= 32., "Standpositionen liegen zu weit auseinander. "
             "Eine zusätzliche Geh- oder Drehbewegung einfügen.")
    highest = max(angle(left.rotations[k], right.rotations[k]) for k in JOINTS)
    distance = length(sub(left.hips, right.hips))
    minimum = (.55 if len(releases) == 1 else .91) + step if releases else .1
    if duration is None:
        duration = max(minimum*1.14, clamp(max(highest/128., distance/.36), .16, 1.20))
    _require(duration >= minimum, f"Für das Umsetzen der Füße mindestens {minimum:.3f} s vorsehen.")
    count = max(3, round(duration*fps))
    def handles(key):
        q0, q1 = left.rotations[key], right.rotations[key]
        before, after = previous.rotations[key], future.rotations[key]
        p = min(count/3., 20./max(.0001, angle(before, q0)))
        q = min(count/3., 20./max(.0001, angle(q1, after)))
        return q0, slerp(q0, before, -p), slerp(q1, after, -q), q1
    curves = {k: handles(k) for k in JOINTS}
    def evaluate(c, t):
        q0, q1, q2, q3 = c
        m = slerp(q1, q2, t)
        return slerp(slerp(slerp(q0, q1, t), m, t), slerp(m, slerp(q2, q3, t), t), t)
    def path(attr, u):
        x, y = getattr(left, attr), getattr(right, attr)
        v, w = sub(x, getattr(previous, attr)), sub(getattr(future, attr), y)
        return tuple(herm(x[j], y[j], v[j]*count, w[j]*count, u) for j in range(3))
    frames = [left]
    for i in range(1, count):
        t = i/count
        root = path("root", t)
        pose = Sample(root, path("hips", t), {k: evaluate(c, t) for k, c in curves.items()}, {}, root)
        feet = _transfer(pose, fixed, targets, releases, t) if releases else fixed
        constrain(pose, feet)
        frames.append(pose)
    frames.append(right)
    return frames, {"kind": "replant" if releases else "planted", "steps": len(releases),
                    "turn_deg": 0., "replanted": [s.lower() for s in releases],
                    "largest_step_mm": round(step*1000., 3)}


def _guard(frame, source):
    error = max(angle(frame.rotations[n], source.rotations[n]) for n in JOINTS)
    displacement = length(sub(frame.hips, source.hips))
    _require(error < .08 and displacement < .00003, "Zu große Nahtabweichung "
             f"({error:.3f}°, {displacement*1000.:.3f} mm). Phase wechseln.")
    return error


def _connect(stage, next_stage, active, yaw):
    fps = stage.clip.fps
    a = stage.port(True, yaw, active[-1].root)
    next_frame = next_stage.frame(0)
    b = next_stage.port(False, heading(active[-1].rotations["Root"])-heading(next_frame.rotations["Root"]))
    opts = next_stage.join
    for section, tick in ((stage, stage.span), (next_stage, 0)):
        for side, samples in section.clip.metadata.get("wrist_targets", {}).items():
            _require(samples[section.index(tick)][3] <= .00001,
                     f"{section.clip.name}: aktives Handziel ({side}) an der Naht. "
                     "Eine freie Phase wählen oder die Geste nachträglich mit --layers hinzufügen.")
    if not a.moving:
        _full_support(active[-1], "Ausgang")
    if not b.moving:
        _full_support(next_frame, "Einstieg")
    if not (a.moving or b.moving):
        _require("steps" not in opts and "turn" not in opts,
                 "Zwischen zwei Standphasen nur join.duration verwenden. Für eine Drehung AN_Turn einfügen.")
        frames, info = _stationary(active[-1], active[-2], b, next_stage.frame(1),
                                   opts.get("duration"), fps)
    else:
        _require("duration" not in opts, "Beim Gangwechsel join.steps statt join.duration verwenden.")
        turn = opts.get("turn", 0.)
        n = step_count(a, b, turn, opts.get("steps"))
        # A longer bridge may be required for a non-uniform cadence or
        # tight bend. Never override an explicit step count.
        for attempt in range(4):
            try:
                frames, info = Bridge(a, b, fps, n, turn).solve()
                break
            except ValueError:
                if "steps" in opts or attempt == 3:
                    raise
                n += 2 if a.moving and b.moving else 1
        info["planning_attempts"] = attempt+1
        info["kind"] = "gait" if a.moving and b.moving else "start" if b.moving else "stop"
    rotation = wrap(b.yaw + info["turn_deg"])
    offset = sub(frames[-1].root, rotate(ry(rotation), next_frame.root))
    final = transformed(next_frame, rotation, offset)
    info["seam_deg"] = round(max(_guard(frames[0], active[-1]), _guard(frames[-1], final)), 6)
    return frames, info, rotation, offset


def _events(stage, base, fps):
    """Keep authored non-foot events on the intact spans only."""
    n = len(stage.clip.frames)-1
    for e in stage.clip.events:
        if e.get("event") in ("foot_down", "foot_up"):
            continue
        tick = e["time"] * fps
        for i in range(stage.repeat+1 if stage.cycle else stage.repeat):
            x = tick + n*i - stage.start
            if x < -1e-6 or x > stage.span + 1e-6:
                continue
            if stage.clip.loop and abs(x-stage.span) < 1e-6 and tick < n:
                continue
            yield dict(copy.deepcopy(e), time=(base+clamp(x, 0., stage.span))/fps)


def compose(spec, clips):
    """Create one independent, non-looping Clip from a sequence JSON object."""
    _keys(spec, ("name", "label", "segments", "origin", "heading"))
    name = spec.get("name")
    _require(isinstance(name, str) and re.fullmatch(r"AN_[A-Za-z0-9_]+", name),
             "Sequenznamen als AN_Name angeben.")
    label = spec.get("label", name[3:])
    _require(isinstance(label, str) and label.strip(), "label muss ein Text sein.")
    library = {}
    for c in clips:
        _require(c.name not in library, f"Quellname {c.name} mehrfach vorhanden.")
        library[c.name] = c
    _require(name not in library, f"Name {name} bereits vergeben.")
    rows = spec.get("segments")
    _require(isinstance(rows, list) and len(rows) >= 2, "Mindestens zwei segments angeben.")
    stages = []
    for i, row in enumerate(rows):
        try:
            stages.append(_segment(row, library, i == 0))
        except ValueError as exc:
            raise ValueError(f"{name}, Abschnitt {i+1}: {exc}") from exc
    fps = stages[0].clip.fps
    _require(all(s.clip.fps == fps for s in stages), "Alle Quellclips müssen dieselbe Abtastrate haben.")
    _grid(sum(stage.span for stage in stages), fps)
    stages = _phases(stages, rows, name)
    origin = spec.get("origin", [0., 0.])
    _require(isinstance(origin, list) and len(origin) == 2 and all(_number(v) for v in origin),
             "origin als [x, z] in Metern angeben.")
    frame = stages[0].frame(0)
    start_heading = heading(frame.rotations["Root"])
    direction = spec.get("heading", start_heading)
    _require(_number(direction), "heading muss ein Winkel in Grad sein.")
    rotation = wrap(direction - start_heading)
    offset = sub((origin[0], 0., origin[1]), rotate(ry(rotation), frame.root))
    frames, events = [], []
    details = {"segments": [], "transitions": []}
    wrists = {k: [] for stage in stages for k in stage.clip.metadata.get("wrist_targets", {})}
    for i, stage in enumerate(stages):
        if i:
            previous = stages[i-1]
            try:
                middle, info, rotation, offset = _connect(previous, stage, frames, rotation)
            except ValueError as exc:
                raise ValueError(f"{name}, Wechsel {i} ({previous.clip.name} → {stage.clip.name}): {exc}") from exc
            start = (len(frames)-1)/fps
            frames.extend(middle[1:-1])
            for samples in wrists.values():
                samples.extend([[0., 0., 0., 0.] for _ in middle[1:-1]])
            details["transitions"].append({
                "from": previous.clip.name, "to": stage.clip.name,
                "start": start, "end": len(frames)/fps, **info,
            })
        base = len(frames)
        _grid(base + stage.span, fps)
        segment = {"clip": stage.clip.name, "repeat": stage.repeat, "start": base/fps,
                   "end": (base+stage.span)/fps, "source_start": stage.start/fps}
        if stage.cycle:
            segment.update(phase=stage.start / stage.cycle.size,
                           support=stage.cycle.hit(stage.phase).side.lower())
        details["segments"].append(segment)
        events.extend(_events(stage, base, fps))
        for k in range(stage.span+1):
            frames.append(transformed(stage.frame(k), rotation, offset))
            for side, samples in wrists.items():
                track = stage.clip.metadata.get("wrist_targets", {}).get(side)
                samples.append(list(track[stage.index(k)]) if track else [0., 0., 0., 0.])
    metadata = {"sequence": details}
    if wrists:
        metadata["wrist_targets"] = wrists
        metadata["unreachable_mm"] = max(s.clip.metadata.get("unreachable_mm", 0.) for s in stages)
    return Clip(name, label, fps, False, frames, events=sorted(events, key=lambda e: e["time"]),
                metadata=metadata)


def load_sequences(path, clips):
    """Return all named sequences in one JSON recipe without mutating sources."""
    def checked(pairs):
        data = {}
        for key, value in pairs:
            _require(key not in data, f"Feld {key} doppelt angegeben.")
            data[key] = value
        return data
    data = json.loads(Path(path).read_text(encoding="utf-8-sig"), object_pairs_hook=checked)
    _keys(data, ("sequences",))
    rows = data.get("sequences")
    _require(isinstance(rows, list) and rows, "sequences muss eine Liste von Sequenzen enthalten.")
    clips = list(clips)
    results = []
    for row in rows:
        results.append(compose(row, [*clips, *results]))
    return results
