#!/usr/bin/env python3
"""Motion Forge | Rückwärtssalto, Liegestütz und Drehsprung im dunklen Studio.

Beispiel: python stunts.py Motion.glb Akrobatik.mp4 --verify
Einrichtung und weitere Optionen unter references/film.md.
"""
import argparse
import os
from pathlib import Path
import struct
import subprocess
import sys

sys.dont_write_bytecode = True

import film

FPS = 60
aerial, floor, turn = "AN_Aerial", "AN_Floorwork", "AN_Aerial360"
BASE_DURATIONS = {aerial: 3.375, floor: 8.4666667, turn: 2.8083333}


def storyboard(actor):
    """Build the six camera paths. Unrelated clips in a library remain unused."""
    from action import _Path, _full_body, _follow
    from shots import Take, dec

    missing = [clip for clip in BASE_DURATIONS if clip not in actor.clips]
    if missing:
        raise ValueError("Für den Akrobatikfilm fehlen " + ", ".join(missing))
    for clip in BASE_DURATIONS:
        meta = actor.details[clip]
        if meta["in_place"] and len(meta.get("trajectory", ())) != len(actor.clips[clip]["times"]):
            raise ValueError(f"{clip} benötigt den JSON-Bericht mit dem Bewegungsweg.")
        if actor.clips[clip]["model"] is not None:
            raise ValueError(f"{clip} darf für diesen Schnitt keine Requisite tragen.")

    takes = []

    def add(clip, title, rows, start=0., end=None, rate=1., shutter=.32):
        length = actor.clips[clip]["duration"]
        # Keep the replay anchored to the same part of a retimed jump.
        if clip != floor and end is not None and abs(length - BASE_DURATIONS[clip]) > .0001:
            stretch = length / BASE_DURATIONS[clip]
            start, end = start * stretch, end * stretch
        end = length if end is None else min(end, length)
        sec = round((end - start) / rate * FPS) / FPS
        if sec < .2:
            raise ValueError(f"{clip} ist zu kurz für die Kamerafahrt.")
        if clip != floor:
            travel = actor.clips[clip]["T"][:, actor.root, 2]
            distance = -1.17 if clip == aerial else .52
            scale = (travel[-1] - travel[0]) / distance
            if abs(scale - 1.) > .0001 or abs(travel[0]) > .0001:
                rows = [(*row[:-1], travel[0] + row[-1] * scale) for row in rows]
        path = _Path(rows, None if clip == floor else _follow(actor, clip))
        caption = "ECHTZEIT" if rate == 1 else f"ZEITLUPE   /   {dec(rate).rstrip('0')}×"
        take = Take(clip, title, sec, path(start, 0.), path(end, 1.), rate=rate, start=start,
                    caption=caption, chapter=title if rate == 1 else title + " · Zeitlupe",
                    path=path, shutter=shutter)
        _full_body(actor, take)
        print(f"{sum(s.seconds for s in takes):6.3f} s   {title:20}   {sec:.3f} s", flush=True)
        takes.append(take)

    # Each camera key stores progress, yaw, tilt, frame height, aim height,
    # focal length, lateral lead and world-space X/Z offsets.
    # Rückwärtssalto. Kamerakran fährt mit der Absprungbewegung nach oben.
    # Beim Seitenwechsel bleibt im zweiten Bild die gestreckte Haltung lesbar.
    add(aerial, "Rückwärtssalto", [
        (0., -38., 6., 2.15, .916, 55., -.14, 0., 0.),
        (.23, -55., 4.5, 2.22, .939, 56., -.15, 0., -.05),
        (.37, -66., 3., 2.85, 1.231, 58., -.10, 0., -.19),
        (.497, -74., 2., 3.19, 1.505, 59., 0., 0., -.57),
        (.645, -82., 3., 2.61, 1.08, 59., .04, 0., -1.02),
        (.795, -88., 5., 2.18, .92, 60., .05, 0., -1.16),
        (1., -95., 6., 2.12, .91, 61., .04, 0., -1.17),
    ], shutter=.30)
    add(aerial, "Flugphase", [
        (0., 127., 12., 2.20, .92, 55., .19, 0., 0.),
        (.235, 107., 5., 2.06, .858, 54., .16, 0., -.04),
        (.35, 96., 1., 2.49, 1.12, 53., .12, 0., -.14),
        (.505, 79., -.5, 2.52, 1.82, 51., .0, 0., -.58),
        (.64, 65., 1., 2.39, 1.04, 51., -.04, 0., -.99),
        (.755, 54., 3., 2.06, .842, 53., -.11, 0., -1.12),
        (1., 33., 8., 2.16, .91, 57., -.08, 0., -1.17),
    ], start=.42, end=2.88, rate=.4, shutter=.32)

    # Der Seitenwechsel erfolgt um den Kopf herum. Die Kamera folgt erst
    # dem rechten und danach dem linken ausgestreckten Arm.
    add(floor, "Liegestütz", [
        (0., -76., 24., 1.56, .35, 61., -.115, 0., .03),
        (.096, -67., 14., 1.52, .23, 59., -.125, 0., .03),
        (.176, -62., 10., 1.64, .35, 58., -.12, 0., .03),
        (.276, -56., 12., 2.16, .79, 57., -.10, 0., .03),
        (.338, -51., 15., 2.16, .789, 56., -.10, 0., .03),
        (.452, -31., 25., 1.75, .32, 54., -.08, 0., .03),
        (.52, -13., 32., 1.72, .29, 54., -.07, 0., .03),
        (.60, 16., 35., 1.73, .23, 55., -.06, 0., .03),
        (.678, 38., 25., 1.68, .35, 57., -.04, 0., .03),
        (.778, 54., 15., 2.21, .797, 58., -.02, 0., .03),
        (.849, 60., 12., 2.19, .788, 60., -.04, 0., .03),
        (1., 77., 10., 1.54, .35, 62., -.10, 0., .03),
    ])
    add(floor, "Seitstütz", [
        (0., -19., 55., 1.90, .24, 54., -.11, 0., .035),
        (.225, -44., 48., 1.72, .199, 56., -.07, 0., .04),
        (.396, -64., 33., 1.69, .355, 60., 0., 0., .04),
        (.571, -83., 14., 2.05, .79, 66., .02, 0., .04),
        (.682, -92., 8., 2.04, .79, 68., .012, 0., .04),
        (.907, -109., 7., 1.65, .353, 66., 0., 0., .04),
        (1., -112., 9., 1.56, .337, 66., 0., 0., .04),
    ], end=actor.clips[floor]["duration"] * .5, rate=.65)

    # Drehsprung. Erst stabil mit dem Boden als Bezugsfläche, dann tiefer
    # entlang des Sprungs für einen klaren Blick auf den angezogenen Fuß.
    add(turn, "360°-Drehsprung", [
        (0., -58., 8., 2.20, .928, 57., .00, 0., .03),
        (.222, -46., 6., 2.28, .942, 59., .01, 0., .08),
        (.417, -36., 4., 2.61, 1.176, 61., .05, 0., .25),
        (.633, -26., 5., 2.28, .924, 62., .03, 0., .44),
        (1., -9., 8., 2.17, .909, 62., .00, 0., .52),
    ], shutter=.30)
    add(turn, "Drehachse", [
        (0., 71., 17., 2.24, .93, 52., -.17, 0., .00),
        (.245, 53., 6., 2.11, .861, 54., -.13, 0., .065),
        (.438, 22., 1., 2.28, 1.28, 57., -.03, 0., .244),
        (.583, 1., 2., 2.23, .95, 59., .03, 0., .438),
        (.75, -16., 3., 2.12, .879, 59., .05, 0., .50),
        (1., -34., 6., 2.11, .91, 59., .03, 0., .52),
    ], start=.15, end=2.50, rate=.35, shutter=.30)
    print(f"{sum(s.seconds for s in takes):.3f} s, {sum(round(s.seconds * FPS) for s in takes)} Bilder")
    return takes


def _kinematics(actor, take):
    """Sample absolute motion for air noise, screen position for stereo panning."""
    import numpy as np

    names = ("LeftHand", "RightHand", "LeftFoot", "RightFoot", "Chest")
    pos, screen = [], []
    for k in range(round(take.seconds * FPS) + 1):
        t, cam = take.at(k / FPS)
        _, joints, root_motion = actor.pose(take.clip, t)
        points = np.array([joints[j] for j in names])
        pos.append(root_motion + points)
        vp = cam.matrices(16/9, (0., 0.))[0]
        proj = points @ vp[:, :3].T + vp[:, 3]
        screen.append(proj[:, 0] / proj[:, 3])
    return np.array(pos), np.array(screen)


def _fabric(rng, pos, screen, take, length):
    """Air displacement follows limb speed. Cloth quiets down in a held pose."""
    import numpy as np
    from scipy.ndimage import gaussian_filter1d
    import footsteps as fx

    velocity = np.gradient(pos, axis=0) * FPS / take.rate
    speed = np.linalg.norm(velocity[:, :4, :], axis=2)
    relative = np.linalg.norm(velocity[:, :4, :] - velocity[:, 4:, :], axis=2)
    pan = (screen[:, :4] * speed).sum(axis=1) / np.maximum(.05, speed.sum(axis=1))
    air = np.sqrt((speed ** 2).mean(axis=1))
    cloth = relative.mean(axis=1)
    steps = len(pos) - 1
    samples = np.arange(length) * FPS / fx.SR
    pitch = take.rate ** .38

    def envelope(values):
        basis = gaussian_filter1d(values, 2.4 / take.rate ** .42)
        return np.interp(samples, np.arange(len(values)), basis)

    def noise(lo, hi):
        return fx.unit_rms(fx.band(rng.standard_normal(length), lo * pitch, hi * pitch))

    # Ease the movement noise in and out at each edit, keeping impacts intact.
    edge = np.minimum(samples, steps - samples)
    fade = np.sin(np.clip(edge / (FPS * .11), 0., 1.) * np.pi / 2) ** 2
    cloth_gain = envelope(np.tanh(cloth / 3.5) ** 1.39)
    air_gain = envelope(np.tanh(air / 7.) ** 1.65)
    count = round(take.seconds * 26)
    texture = np.interp(samples, np.linspace(0, steps, count), rng.uniform(.45, 1.08, count))
    rustle = texture * (.0028 * noise(410., 1940.) + .0013 * noise(2150., 5100.)) * cloth_gain
    whoosh = (.007 * noise(82., 420.) + .0024 * noise(460., 1140.)) * air_gain
    dry = (rustle + whoosh) * fade * (1.72 if take.clip == floor else 1.)
    stereo = envelope(np.clip(pan, -.42, .42))
    return dry[:, None] * np.column_stack((1. - stereo, 1. + stereo)) ** .5


def _gloves(field, rng, pos, screen, take, start):
    """The gloved wrist returns to its own resting height after a clear lift."""
    import numpy as np
    import footsteps as fx

    pitch = take.rate ** .38
    for hand in (0, 1):
        heights = pos[:, hand, 1]
        rest = heights.min()
        lifted = False
        for k, y in enumerate(heights):
            if y > rest + .095:
                lifted = True
            if not lifted or y > rest + .004:
                continue
            lifted = False
            attenuation = .018 * rng.uniform(.85, 1.06)
            contact = fx.thud(rng, 1.27 * pitch, fore=True, soft=True)
            at = fx.samples(start + k / FPS)
            side = np.clip(screen[k, hand], -.38, .38)
            layers = (
                (0, contact, attenuation),
                (-.066, fx.brush(rng, .90 * pitch, .118), .0025),
                (-.052, fx.rasp(rng, pitch, .127), .0042),
            )
            for offset, signal, gain in layers:
                first = at + fx.samples(offset)
                a, b = max(0, first), min(len(field), first + len(signal))
                if b > a:
                    stereo = np.sqrt([1. - side, 1. + side])
                    field[a:b] += gain * signal[a-first:b-first, None] * stereo
            print(f"Handkontakt bei {start + k / FPS:.3f} s", flush=True)


def build_audio(actor, takes, path):
    """Indoor foley from glTF velocities, glove contacts and authored foot markers."""
    import wave
    import numpy as np
    import footsteps as fx

    fx.sound(actor, takes, path)
    with wave.open(str(path), "rb") as wav:
        if wav.getframerate() != fx.SR or wav.getnchannels() != 2 or wav.getsampwidth() != 2:
            raise ValueError("Unerwartetes Audioformat für diese Mischung.")
        data = np.frombuffer(wav.readframes(wav.getnframes()), dtype="<i2")
        mix = data.astype(float).reshape(-1, 2) / 32768.
    rng = np.random.default_rng(8149)
    field = np.zeros_like(mix)
    start = 0.
    for take in takes:
        pos, screen = _kinematics(actor, take)
        left = fx.samples(start)
        right = fx.samples(start + take.seconds)
        field[left:right] += _fabric(rng, pos, screen, take, right - left)
        if take.clip == floor:
            _gloves(field, rng, pos, screen, take, start)
        start += take.seconds
    center = field.mean(axis=1)
    for i in range(2):
        field[:, i] += fx.signal.fftconvolve(center, fx.ambience(rng))[:len(field)]
        field[:, i] = fx.band(field[:, i], 40., 11900.)
    mix += field
    mix *= min(1.42, .77 / max(1.e-9, np.abs(mix).max()))
    peak = 20 * np.log10(max(1.e-9, np.max(np.abs(mix))))
    rms = 10 * np.log10(max(1.e-12, np.mean(mix ** 2)))
    print(f"Mischung {peak:.2f} dBFS Spitze / {rms:.2f} dBFS RMS", flush=True)
    with wave.open(str(path), "wb") as wav:
        wav.setparams((2, 2, fx.SR, 0, "NONE", "not compressed"))
        wav.writeframes(np.rint(mix * 32767.).astype("<i2").tobytes())


def check_framing(actor, takes, clean):
    """Project every vertex at each frame. Measure margins in 1080p coordinates."""
    import numpy as np
    from action import action_card
    from shots import skin_groups

    n, groups = skin_groups(actor)
    points = np.empty((n, 3), dtype="f4")
    frames, border, type_gap = 0, 2000., 2000.
    for i, take in enumerate(takes):
        boxes = []
        if not clean:
            card = action_card(take, i+1, len(takes), (1920, 1080)).getchannel("A")
            for area in [(0, 0, 500, 130), (1560, 0, 1920, 130), (0, 820, 850, 1080)]:
                box = card.crop(area).getbbox()
                if box:
                    boxes.append([area[j % 2] + box[j] for j in range(4)])
        for k in range(round(take.seconds * FPS)):
            t, cam = take.at(k / FPS)
            vp = cam.matrices(16/9, (0., 0.))[0].astype("f4")
            skin = actor.pose(take.clip, t)[0].astype("f4")
            points.fill(0.)
            for joint, indices, weighted in groups:
                points[indices] += weighted @ skin[joint, :3].T
            proj = points @ vp[:, :3].T + vp[:, 3]
            x = (proj[:, 0] / proj[:, 3] + 1.) * 960.
            y = (1. - proj[:, 1] / proj[:, 3]) * 540.
            border = min(border, x.min(), 1920. - x.max(), y.min(), 1080. - y.max())
            if take.rate == 1. or k / FPS < 2.07:
                for x0, y0, x1, y1 in boxes:
                    gap = np.maximum(np.maximum(x0-x, x-x1), np.maximum(y0-y, y-y1))
                    type_gap = min(type_gap, gap.min())
            if border < 8. or type_gap < 8. or proj[:, 3].min() <= 0.:
                raise ValueError(f"{take.title}, Bild {k}: zu nah am Bildrand oder an der Schrift.")
            frames += 1
    text = "" if clean else f", Schriftabstand {type_gap:.1f} px"
    print(f"{frames} Bilder geprüft, Bildrand {border:.1f} px{text} bei 1080p", flush=True)


def parser():
    cli = argparse.ArgumentParser(description="Motion Forge | Akrobatikfilm mit sechs Kapiteln")
    cli.add_argument("source", type=Path, help="GLB mit AN_Aerial, AN_Floorwork und AN_Aerial360")
    cli.add_argument("destination", type=Path, help="Zielvideo.mp4")
    meta = cli.add_mutually_exclusive_group()
    meta.add_argument("--meta", type=Path, help="Abweichender Pfad zum JSON-Bericht")
    meta.add_argument("--no-meta", action="store_true", help="Nur die GLB lesen, außer bei In-Place")
    cli.add_argument("--size", type=film.dimensions, default=(1920, 1080), help="Standard 1920x1080")
    cli.add_argument("--samples", type=int, default=24, help="Abtastungen je Bild, Standard 24")
    cli.add_argument("--ss", type=int, choices=[1, 2], default=2, help="Interne Auflösung je Achse")
    cli.add_argument("--crf", type=int, choices=range(52), default=14, metavar="0–51")
    cli.add_argument("--preset", default="medium", choices=["veryfast", "fast", "medium", "slow"])
    cli.add_argument("--clean", action="store_true", help="Ohne Text, Blenden und Bodenmarkierungen")
    cli.add_argument("--silent", action="store_true", help="Ohne Tonspur")
    cli.add_argument("--verify", action="store_true", help="Bildränder, Zeitstempel, Kapitel und Ton prüfen")
    cli.add_argument("--replace", action="store_true", help="Vorhandene MP4 ersetzen")
    cli.set_defaults(stills=False, action_study=True, font=None, fps=FPS, no_chapters=False)
    return cli


def main(argv=None):
    cli = parser()
    opts = cli.parse_args(argv)
    if opts.samples < 1:
        cli.error("--samples muss positiv sein.")
    try:
        from actor import Actor
        actor = Actor(opts.source, opts.meta, opts.no_meta)
        takes = storyboard(actor)
        if opts.verify:
            check_framing(actor, takes, opts.clean)
        film.render(opts, actor, takes, foley=build_audio)
    except ModuleNotFoundError as e:
        cli.error(f"Fehlendes Python-Paket {e.name}. Installation siehe references/film.md.")
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as e:
        cli.error(str(e))
    except (KeyError, IndexError, TypeError, StopIteration, struct.error, OverflowError) as e:
        cli.error(f"Nicht unterstützte GLB- oder Berichtsstruktur ({e}).")
    return 0


if __name__ == "__main__":
    os.environ["OPENBLAS_NUM_THREADS"] = "1"
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="backslashreplace")
    sys.exit(main())
