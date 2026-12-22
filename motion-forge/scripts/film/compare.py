"""Synchronous split-screen rendering and two matched detail cameras."""
import math
import time

import numpy as np
from PIL import Image, ImageDraw

from render import Camera, Studio
from shots import skin_groups
from titles import system_font


def _measurement(actor, name):
    item = actor.details[name].get("comparison")
    if item is None:
        return None
    if (not isinstance(item, dict) or not isinstance(item.get("label"), str) or
            not isinstance(item.get("unit"), str) or
            type(item.get("value")) not in (int, float) or not math.isfinite(item["value"])):
        raise ValueError(f"{name!r} benötigt comparison mit label, value und unit.")
    return item


def checked_pair(actor, baseline, name):
    """Prevent accidental comparisons of unrelated clips or different metrics."""
    if name not in baseline.clips:
        raise ValueError(f"Clip {name!r} fehlt in der Vergleichsdatei.")
    a, b = actor.clips[name], baseline.clips[name]
    if abs(a["duration"] - b["duration"]) > .0001:
        raise ValueError(f"Abweichende Dauer für {name!r}.")
    if a["model"] != b["model"]:
        raise ValueError(f"Unterschiedliche Requisiten für {name!r}.")
    if actor.details[name]["loop"] != baseline.details[name]["loop"]:
        raise ValueError(f"Unterschiedliche Schleifeneinstellung für {name!r}.")
    ma, mb = _measurement(actor, name), _measurement(baseline, name)
    if bool(ma) != bool(mb) or (ma and any(ma[k] != mb[k] for k in ("label", "unit"))):
        raise ValueError(f"Nicht vergleichbare Messgrößen für {name!r}.")


def choose_focus(actor, name, request):
    if request == "auto":
        default = "hands" if actor.clips[name]["model"] else "feet"
        request = (_measurement(actor, name) or {}).get("focus", default)
    if request and request not in ("hands", "feet", "left-hand", "right-hand"):
        raise ValueError(f"Ungültiger Detailbereich für {name!r}.")
    return request


def _detail_sides(actor, clip, focus):
    meta = actor.details[clip]
    if focus in ("left-hand", "right-hand"):
        return [focus.split("-")[0].capitalize()]
    if focus == "hands":
        side_names = (meta.get("prop") or {}).get("grips") or meta.get("wrist_targets")
        if side_names:
            return [side.capitalize() for side in side_names]
    return ["Left", "Right"]


def _targets(actor, name, focus, sides, times):
    """Low-pass only the viewing target. The two performances remain untouched."""
    if not focus:
        return np.zeros((len(times), 3))
    result = []
    for t in times:
        skin, joints, root = actor.pose(name, t)
        if focus == "feet":
            target = np.mean([joints[s + part] for s in sides for part in ("Foot", "Toes")], axis=0)
            target[1] = max(.13, target[1]+.067)
        elif focus in ("left-hand", "right-hand"):
            side = sides[0]
            wrist = joints[side+"Hand"]
            palm = joints.get(side+"Middle1", wrist)
            target = wrist*.22 + palm*.78 + (joints.get(side+"Middle2", palm)-palm)*.35
        elif actor.clips[name]["model"]:
            grips = actor.details[name]["prop"]["grips"]
            points = [grip["center"] for grip in grips.values()]
            center = np.mean(points, axis=0) + np.array((0., .023, .008))
            target = skin[-1, :3, :3] @ center + skin[-1, :3, 3]
        else:
            target = np.mean([joints.get(s+"Middle1", joints[s+"Hand"]) for s in sides], axis=0)
        result.append(target)
    result = np.asarray(result)
    sigma = .13 if focus == "feet" else (.095 if focus == "hands" else .064)
    distances = abs(times[:, None] - times[None, :])
    if actor.details[name]["loop"]:
        distances = np.minimum(distances, times[-1]-distances)
    kernel = np.exp(-.5 * (distances/sigma)**2)
    if actor.details[name]["loop"]:
        kernel[:, -1] = 0.
    return (kernel / kernel.sum(axis=1, keepdims=True)) @ result


def _cloud(actor, name, focus, sides):
    """Envelope vertices with an optional hand/foot mask, retaining all weights."""
    model = actor.clips[name]["model"]
    count, groups = skin_groups(actor, model)
    if not focus:
        return count, groups
    parts = ("Foot", "Toes") if focus == "feet" else (
        "Hand", "Thumb", "Index", "Middle", "Ring", "Little")
    ids = {i for bone, i in actor.bones.items()
           if any(bone.startswith(side+part) for side in sides for part in parts)}
    vertices = actor.visible_vertices(model)
    dominant = np.argmax(vertices[:, 10:14], axis=1)
    joint = vertices[np.arange(count), 6+dominant].astype(int)
    keep = np.isin(actor.joints[joint], list(ids))
    if not keep.any():
        raise ValueError(f"Keine passenden Hand- oder Fußknochen für {name!r}.")
    mapping = np.cumsum(keep)-1
    groups = [(j, mapping[index[keep[index]]], p[keep[index]])
              for j, index, p in groups if keep[index].any()]
    return int(keep.sum()), groups


def _palm_angles(actor, name, side, surface):
    """Choose one stable direction from the wrist basis of the reference take."""
    wrist = actor.bones[side+"Hand"]
    index = list(actor.joints).index(wrist)
    samples = np.linspace(0., actor.clips[name]["duration"], 31)
    vectors = np.array([actor.pose(name, t)[0][index, :3, 0] for t in samples])
    direction = vectors.mean(axis=0)
    if np.linalg.norm(direction) < .15:
        direction = vectors[len(vectors)//2]
    direction /= np.linalg.norm(direction)
    if (surface == "inside") == (side == "Left"):
        direction = -direction
    x, y, z = direction
    return (math.degrees(math.atan2(x, z)),
            float(np.clip(math.degrees(math.asin(np.clip(y, -1., 1.))), -80., 80.)))


def matched_camera(actor, baseline, name, focus, options):
    """Fit one fixed lens to the union of both actors' whole movement envelopes."""
    split = baseline is not None
    aspect = 8/9 if split else 16/9
    angle = options.angle
    sides = _detail_sides(actor, name, focus)
    single = focus in ("right-hand", "left-hand")
    tilt = 7. if focus else 5.5
    if single:
        yaw, pitch = _palm_angles(actor, name, sides[0], options.palm or "outside")
        if angle is None:
            angle, tilt = yaw, pitch
        elif options.palm:
            tilt = pitch
    if angle is None:
        angle = -70. if focus == "feet" else -57.
        if sides == ["Left"]:
            angle *= -1.
        # A turn needs room to rotate through the lens rather than away from it.
        turn = actor.pose(name, actor.clips[name]["duration"]*.5)[0][0]
        heading = math.degrees(math.atan2(turn[0, 2], turn[2, 2]))
        if abs(heading) > 26.:
            angle = heading - math.copysign(12., heading)
    if focus and options.tilt is not None:
        tilt = options.tilt
    arc = options.arc if focus and options.arc is not None else (14. if single else 0.)
    cam = Camera(angle=angle, tilt=tilt, lens=116. if split else (72. if single else 62.))
    _, view, _, (tx, ty), _ = cam.matrices(aspect, (0., 0.))
    xmax = .86 if split else .85
    ymax = .89 if options.clean else (.75 if split else .80)
    info = actor.clips[name]
    count = min(len(info["times"]), 200)
    times = np.linspace(0., info["duration"], count)
    target = _targets(actor, name, focus, sides, times)
    reference = np.array([actor.pose(name, t)[2] for t in times])
    # Include the entire orbit in the fit, even on repeated action cycles.
    angles = np.linspace(angle-arc*.5, angle+arc*.5, max(1, math.ceil(abs(arc)/10.)+1))
    views = [Camera(angle=float(a), tilt=tilt, lens=cam.lens).matrices(aspect, (0., 0.))[1]
             for a in angles]
    bounds = np.full((len(views), 8), -np.inf)
    scale_x, scale_y = 1./(tx*xmax), 1./(ty*ymax)
    for source in (actor, baseline) if split else (actor,):
        vertex_count, groups = _cloud(source, name, focus, sides)
        points = np.empty((vertex_count, 3), dtype="f4")
        for i, t in enumerate(times):
            skin, _, root = source.pose(name, t)
            points.fill(0.)
            skin = skin.astype("f4")
            for joint, indices, weighted in groups:
                points[indices] += weighted @ skin[joint, :3].T
            points += root-reference[i]-target[i]
            for j, basis in enumerate(views):
                x, y, z = (points @ basis.T).T
                bounds[j] = np.maximum(bounds[j], [
                    x.max(), -x.min(), y.max(), -y.min(),
                    (z+scale_x*x).max(), (z-scale_x*x).max(),
                    (z+scale_y*y).max(), (z-scale_y*y).max(),
                ])
    extent = bounds.max(axis=0)
    dx, dy = .5*(extent[0]-extent[1]), .5*(extent[2]-extent[3])
    shift = view[0]*dx + view[1]*dy
    dist = 0.
    for row, basis in zip(bounds, views):
        x, y, z = basis @ shift
        dist = max(dist, max(row[4]-scale_x*x, row[5]+scale_x*x,
                             row[6]-scale_y*y, row[7]+scale_y*y) - z)
    # Keep a constant scale for the entire take so the comparison never pumps.
    minimum = .105 if single else (.37 if focus == "hands" else .50)
    cam.height = max(minimum, 2.*ty*dist*1.03)/(options.zoom if focus else 1.)
    if not options.clean and split:
        shift += view[1]*(cam.height*.013)
    elif not options.clean:
        shift -= view[1]*(cam.height*.035)
    target += shift
    cam.x, cam.target, cam.z = target[0]
    if not focus:
        return cam, None

    def track(t):
        if actor.details[name]["loop"]:
            t %= times[-1]
        return tuple(np.interp(t, times, col) for col in target.T)

    return cam, track


def _number(measure):
    value = measure["value"]
    if 0 < abs(value) < .005:
        digits = "< 0,01" if value > 0 else "> −0,01"
    else:
        digits = f"{value:.2f}".replace(".", ",")
    return f"{digits} {measure['unit']}".strip()


def _cards(actors, take, number, total, opts):
    """A pinned legend leaves the action in the middle completely unobstructed."""
    scale = 2
    img = Image.new("RGBA", (1920*scale, 1080*scale))
    draw = ImageDraw.Draw(img)
    ink, ivory, gray = "#111D24", "#F2F7F9", "#B6C7CF"
    draw.rectangle((0, 0, 1920*scale, 115*scale), fill=ink)
    draw.rectangle((0, 1012*scale, 1920*scale, 1080*scale), fill=ink)
    draw.line((960*scale, 0, 960*scale, 1080*scale), fill="#657984", width=2*scale)

    def words(value, x, y, width, size, family="ui", color=ivory, anchor="ms"):
        font = system_font(family, round(size*scale))
        actual = font.getlength(value)/scale
        if actual > width:
            size = max(17, int(size*width/actual))
            font = system_font(family, round(size*scale))
            if font.getlength(value) > width*scale:
                value = value[:120]
                while value and font.getlength(value+"…") > width*scale:
                    value = value[:-1]
                value += "…"
        draw.text((x*scale, y*scale), value, font=font, fill=color, anchor=anchor)

    for k, actor in enumerate(actors):
        center = 480+960*k
        label = ("Nur Schlüsselposen", "Mit Motion Forge")[k]
        value = _measurement(actor, take.clip)
        words(label, center, 53 if value else 73, 780, 40)
        if value:
            words(value["label"] + "   " + _number(value), center, 94, 840, 28,
                  "mono", "#63E4D2" if k else "#D2DDE2")
    for i in range(3):
        corners = [(0, 26), (9, 2), (16, 2), (7, 26)]
        draw.polygon([((54+10*i+x)*scale, (1032+y)*scale) for x, y in corners], fill="#FF754C")
    words(take.title, 112, 1057, 745, 30, str(opts.font) if opts.font else "ui", anchor="ls")
    words(take.caption, 1008, 1056, 580, 25, "mono", gray, "ls")
    words(f"{number:02d}/{total:02d}", 1865, 1056, 180, 25, "mono", gray, "rs")
    w, h = opts.size
    img = img.resize((w, h), Image.Resampling.LANCZOS)
    return img.crop((0, 0, w//2, h)), img.crop((w//2, 0, w, h))


def split_stream(baseline, actor, film, opts):
    """Sample both sides at exactly the same instants with one camera and ground."""
    w, h = opts.size
    size = (w//2, h)
    right = Studio(actor, size, ss=opts.ss, track=not opts.clean)
    left = Studio(baseline, size, ss=opts.ss, track=not opts.clean, context=right.ctx)
    result = np.empty((h, w, 3), dtype="u1")
    start = time.perf_counter()
    for index, shot in enumerate(film):
        if not opts.clean:
            cards = _cards((baseline, actor), shot, index+1, len(film), opts)
            left.set_overlay(cards[0])
            right.set_overlay(cards[1])
        print(f"{time.perf_counter() - start:6.1f} s   {shot.title}", flush=True)
        count = round(shot.seconds*opts.fps)
        frames = [round(p*(count-1)) for p in (.12, .52, .86)] if opts.stills else range(count)
        for k in frames:
            left.begin()
            right.begin()
            for i in range(opts.samples):
                u = (i+.5)/opts.samples-.5
                t, cam = shot.at(max(0., (k+u*shot.shutter)/opts.fps))
                jitter = ((i*.7548776662+.5) % 1.-.5, (i*.569840296+.5) % 1.-.5)
                args = (shot.clip, t, cam, 1./opts.samples, i*.61803398875, jitter, shot.offset)
                _, reference = right.sample(*args)
                left.sample(*args, follow=reference)
            alpha = 0. if opts.clean else 1.
            for side, studio in enumerate((left, right)):
                pixels = np.frombuffer(studio.finish(alpha), dtype="u1").reshape(h, w//2, 3)
                result[:, side*(w//2):(side+1)*(w//2)] = pixels
            yield result.tobytes()
