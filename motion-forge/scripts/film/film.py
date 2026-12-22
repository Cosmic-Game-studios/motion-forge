#!/usr/bin/env python3
"""Motion Forge – optionaler, lokal arbeitender GLB-Filmrenderer.

Das Hauptwerkzeug forge.py bleibt unabhängig von allen Film-Abhängigkeiten.
Aufruf und Beispiele sind unter references/film.md beschrieben.
"""
from __future__ import annotations

import argparse
import json
import math
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import time

sys.dont_write_bytecode = True


def dimensions(value):
    try:
        w, h = map(int, value.lower().split("x"))
    except ValueError as exc:
        raise argparse.ArgumentTypeError("Größe z. B. als 1920x1080 angeben.") from exc
    if w < 320 or w % 2 or h % 2 or w * 9 != h * 16:
        raise argparse.ArgumentTypeError("Gerades 16:9-Format ab 320x180 benötigt.")
    return w, h


def parser():
    p = argparse.ArgumentParser(description="Motion Forge | 3D-Studiofilm aus einer animierten GLB")
    p.add_argument("source", type=Path, help="Motion-Forge-GLB mit Figur und Clips")
    p.add_argument("destination", type=Path, nargs="?", help="Ziel.mp4 oder Bildordner für --stills")
    m = p.add_mutually_exclusive_group()
    m.add_argument("--meta", type=Path, help="Passender JSON-Bericht, sonst neben der GLB")
    m.add_argument("--no-meta", action="store_true", help="Nur die GLB und ihre Ereignisse lesen")
    p.add_argument("--list", action="store_true", help="Verfügbare Clipnamen und Längen anzeigen")
    p.add_argument("--compare", type=Path, metavar="BASIS.glb",
                   help="Basisfassung links und Quelle rechts mit synchroner Kamera zeigen")
    p.add_argument("--compare-meta", type=Path, help="Bericht für die linke Vergleichsseite")
    p.add_argument("--detail", nargs="?", const="auto",
                   choices=("auto", "hands", "feet", "left-hand", "right-hand"),
                   help="Ausschnitt auf Hände oder Schuhe konzentrieren")
    p.add_argument("--replay", action="store_true",
                   help="Je Clip zusätzlich einen Detailausschnitt mit halbem Tempo zeigen")
    p.add_argument("--replay-angle", type=float, help="Blickwinkel der Detailwiederholung")
    p.add_argument("--replay-tilt", type=float, help="Neigung der Detailwiederholung")
    choices = p.add_mutually_exclusive_group()
    choices.add_argument("--clip", action="append", metavar="NAME",
                         help="Exakter Clipname. Für mehrere Einstellungen wiederholen")
    choices.add_argument("--all", action="store_true", help="Je eine Aufnahme in Dateireihenfolge")
    choices.add_argument("--showcase", action="store_true", help="Regieschnitt der acht Standardclips")
    choices.add_argument("--run-study", action="store_true",
                         help="Laufstudie mit Profil, Dreiviertelansicht und halbem Tempo")
    choices.add_argument("--action-study", action="store_true",
                         help="Filmschnitt mit Antritt, Seitwärtssprung, Aufheben und Zweihandgriff")
    p.add_argument("--title", action="append", help="Eigener Titel je Aufnahme. Reihenfolge wie --clip")
    p.add_argument("--repeats", type=int, help="Wiederholungen pro Schleife im individuellen Schnitt")
    p.add_argument("--angle", type=float, help="Blickwinkel in Grad, 0 frontal, -90 seitlich")
    p.add_argument("--palm", choices=("inside", "outside"),
                   help="Einzelhand aus Sicht der Handfläche oder des Handrückens")
    p.add_argument("--tilt", type=float, help="Neigung der Detailkamera in Grad, positiv von oben")
    p.add_argument("--arc", type=float, help="Gesamter Kameraschwenk um das Detail in Grad")
    p.add_argument("--zoom", type=float, default=1., help="Vergrößerung des Bilddetails, Standard 1")
    p.add_argument("--rate", type=float, default=1., help="Abspieltempo, z. B. 0.25 für Zeitlupe")
    p.add_argument("--size", type=dimensions, default=(1920, 1080), help="Standard 1920x1080")
    p.add_argument("--fps", type=int, choices=[24, 25, 30, 48, 50, 60, 90, 120], default=60)
    p.add_argument("--samples", type=int, default=16, help="Zeitliche Abtastungen pro Bild")
    p.add_argument("--ss", type=int, choices=[1, 2], default=2, help="Interne Auflösung je Achse")
    p.add_argument("--crf", type=int, choices=range(0, 52), default=14, metavar="0–51")
    p.add_argument("--preset", default="medium", choices=["veryfast", "fast", "medium", "slow"])
    p.add_argument("--font", type=Path, help="Eigene lokale Schriftdatei für die Cliptitel")
    p.add_argument("--clean", action="store_true", help="Ohne Text, Anzeigen, Blenden und Bodenlinien")
    p.add_argument("--stills", action="store_true", help="Drei PNG-Proben je Aufnahme erzeugen")
    p.add_argument("--silent", action="store_true", help="Keine Schrittgeräusche erzeugen")
    p.add_argument("--no-chapters", action="store_true", help="Keine Kapitelmarken in der MP4")
    p.add_argument("--verify", action="store_true", help="Bildzahl, Streams und Kapitel vor Ausgabe prüfen")
    p.add_argument("--replace", action="store_true", help="Vorhandene Zieldatei ersetzen")
    return p


def chapter_file(path, film, fps):
    start = 0
    lines = [";FFMETADATA1"]
    for shot in film:
        end = start + round(shot.seconds * fps)
        title = "".join(("\\" + c if c in "\\#;=" else c)
                        for c in (shot.chapter or shot.title) if c.isprintable())
        lines.extend(("[CHAPTER]", f"TIMEBASE=1/{fps}", f"START={start}", f"END={end}", f"title={title}"))
        start = end
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def encoding_command(opts, target, film, audio_path):
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "rawvideo",
           "-pix_fmt", "rgb24", "-s:v", f"{opts.size[0]}x{opts.size[1]}",
           "-r", str(opts.fps), "-i", "pipe:0"]
    if audio_path:
        cmd += ["-i", str(audio_path)]
    if not opts.no_chapters:
        chapters = target.with_suffix(".ffmeta")
        chapter_file(chapters, film, opts.fps)
        cmd += ["-f", "ffmetadata", "-i", str(chapters), "-map_chapters", "2" if audio_path else "1"]
        # Explicit frame boundaries prevent decimal time rounding from moving
        # a forced keyframe one frame past the actual chapter cut.
        at, expressions = 0, []
        for shot in film:
            expressions.append(f"eq(n,{at})")
            at += round(shot.seconds * opts.fps)
        cmd += ["-force_key_frames", "expr:" + "+".join(expressions)]
    if audio_path:
        cmd += ["-c:a", "aac", "-b:a", "192k"]
    cmd += ["-vf", "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p",
            "-c:v", "libx264", "-preset", opts.preset, "-crf", str(opts.crf),
            "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709",
            "-g", str(opts.fps * 2), "-threads", "8", "-movflags", "+faststart",
            "-metadata", "title=Motion Forge | Prozedurale Spielanimation", str(target)]
    return cmd


def verify(opts, path, film, audio):
    """Decode the video and check timestamps, forced keys, audio length and chapters."""
    def probe(*args):
        return json.loads(subprocess.check_output(
            ["ffprobe", "-v", "error", *args, "-of", "json", str(path)], encoding="utf-8"))

    doc = probe("-show_streams", "-show_chapters")
    video = next(s for s in doc["streams"] if s["codec_type"] == "video")
    tracks = [s for s in doc["streams"] if s["codec_type"] == "audio"]
    count = sum(round(shot.seconds * opts.fps) for shot in film)
    if (video["width"], video["height"]) != opts.size or video["codec_name"] != "h264":
        raise ValueError("Unpassendes Videoformat nach dem Export.")
    if bool(tracks) != audio or any(abs(float(t["duration"]) - count / opts.fps) > .024 for t in tracks):
        raise ValueError("Die Tonspur passt nicht zur Videolänge.")
    frames = probe("-select_streams", "v:0", "-show_frames", "-show_entries",
                   "frame=pts_time,key_frame")["frames"]
    if len(frames) != count or any(abs(float(f["pts_time"]) - i / opts.fps) > .0001
                                   for i, f in enumerate(frames)):
        raise ValueError("Eine Bildnummer oder ein Zeitstempel stimmt nicht.")
    if not opts.no_chapters:
        if len(doc["chapters"]) != len(film):
            raise ValueError("Unvollständige Kapitelmarken.")
        at = 0
        for chapter, shot in zip(doc["chapters"], film):
            if not frames[at]["key_frame"] or abs(float(chapter["start_time"]) - at / opts.fps) > .001:
                raise ValueError(f"Ungültige Kapitelgrenze für {shot.title}.")
            at += round(shot.seconds * opts.fps)
    print(f"Geprüft  {count} Bilder  {len(doc.get('chapters', []))} Kapitel  {len(tracks)} Tonspuren")


def render_frame(studio, shot, k, n, opts, first, last):
    from shots import ease
    t = k / opts.fps
    instant, _ = shot.at(t)
    meta = studio.actor.details[shot.clip]
    duration = studio.actor.clips[shot.clip]["duration"]
    if not meta["loop"]:
        instant = min(instant, duration)
    studio.begin()
    for i in range(opts.samples):
        u = (i + .5) / opts.samples - .5
        scene, camera = shot.at(max(0., t + u * shot.shutter / opts.fps))
        jitter = ((i * .7548776662 + .5) % 1. - .5, (i * .569840296 + .5) % 1. - .5)
        studio.sample(shot.clip, scene, camera, 1. / opts.samples, i * .61803398875,
                      jitter, shot.offset)
    if opts.clean:
        return studio.finish()
    if opts.action_study:
        remaining = (n-1-k)/opts.fps
        alpha = 1. if opts.stills else ease(t/.18)*ease(remaining/.15)
        if shot.rate < 1.:
            alpha *= ease((min(shot.seconds, 2.07)-t)/.31)
        fade = ease(remaining/.42) if last and not opts.stills else 1.
        return studio.finish(alpha=alpha, fade=fade)
    if shot.focus:
        return studio.finish(alpha=1.)
    remaining = (n - 1 - k) / opts.fps
    edge = min(shot.seconds / 6., .22)
    fade = ease(remaining / edge) if last and not opts.stills else 1.
    alpha = ease(t / min(.18, edge)) if first and not opts.stills else 1.
    label = 1. if opts.stills else ease(t / min(.16, edge)) * ease(remaining / min(.12, edge))
    return studio.finish(alpha, fade, label, instant / duration, k / max(n - 1, 1))


def frame_stream(studio, film, opts):
    from titles import title_card, detail_card
    start = time.perf_counter()
    for i, take in enumerate(film):
        meta = studio.actor.details[take.clip]
        n = round(take.seconds * opts.fps)
        if not opts.clean:
            if opts.action_study:
                from action import action_card
                card = action_card(take, i+1, len(film), opts.size)
            elif take.focus:
                studio.contact_width = 0.
                card = detail_card(take, i + 1, len(film), opts.size, opts.font)
            else:
                studio.set_contacts(meta)
                card = title_card(take, i + 1, len(film), opts.size, studio.contact_width > 0., opts.font)
            studio.set_overlay(card)
        print(f"{time.perf_counter() - start:6.1f} s   {take.title}", flush=True)
        if opts.stills:
            middle = .39 if take.clip == "AN_Jump" else .52
            if opts.action_study:
                from action import action_preview
                middle = action_preview(studio.actor, take)
            frames = [round(p * (n - 1)) for p in (.12, middle, .86)]
        else:
            frames = range(n)
        for k in frames:
            yield render_frame(studio, take, k, n, opts, i == 0, i == len(film) - 1)


def render(opts, actor, film, baseline=None, *, foley=None):
    from render import Studio
    from PIL import Image

    dst = opts.destination.absolute()
    if opts.stills:
        folder = dst
        targets = [dst / f"{i+1:02d}-{j+1}.png" for i in range(len(film)) for j in range(3)]
    else:
        if dst.suffix.lower() != ".mp4":
            raise ValueError("Bitte eine MP4 als Ziel verwenden.")
        if not shutil.which("ffmpeg") or (opts.verify and not shutil.which("ffprobe")):
            raise ValueError("FFmpeg und für --verify auch ffprobe im Suchpfad erforderlich.")
        folder, targets = dst.parent, [dst]
    inputs = {actor.path, (opts.meta or actor.path.with_suffix(".json")).resolve()}
    if baseline:
        inputs.update((baseline.path, (opts.compare_meta or baseline.path.with_suffix(".json")).resolve()))
    if opts.font:
        inputs.add(opts.font.resolve())
    for path in targets:
        if path.resolve() in inputs or path.is_symlink() or path.is_dir():
            raise ValueError(f"Ungeeignetes Ziel {path}.")
        if path.exists() and not opts.replace:
            raise FileExistsError(f"{path} ist vorhanden. Anderen Namen wählen oder --replace angeben.")

    folder.mkdir(exist_ok=True, parents=True)
    # Write only the requested results. WAVs, cue logs and partial videos stay
    # inside the temporary folder until successful encoding and verification.
    start = time.perf_counter()
    with tempfile.TemporaryDirectory(dir=folder, prefix=".mf-film-") as root:
        scratch = Path(root)
        temporary = [scratch / f.name for f in targets]
        audio = None
        if not opts.silent and not opts.stills:
            from footsteps import sound, events
            if any(True for _ in events(actor, film)):
                audio = scratch / "steps.wav"
                (foley or sound)(actor, film, audio)
            else:
                print("Keine Fußereignisse vorhanden. Ausgabe ohne Ton.")
        if baseline:
            from compare import split_stream
            stream = split_stream(baseline, actor, film, opts)
        else:
            studio = Studio(actor, opts.size, ss=opts.ss, track=not opts.clean, action=opts.action_study)
            stream = frame_stream(studio, film, opts)
        if opts.stills:
            for path, pixels in zip(temporary, stream):
                im = Image.frombytes("RGB", opts.size, pixels)
                im.save(path)
                if opts.verify:
                    with Image.open(path) as check:
                        check.verify()
        else:
            movie = temporary[0]
            cmd = encoding_command(opts, movie, film, audio)
            with subprocess.Popen(cmd, stdin=subprocess.PIPE) as encoder:
                try:
                    for pixels in stream:
                        encoder.stdin.write(pixels)
                    encoder.stdin.close()
                except BaseException:
                    if encoder.poll() is None:
                        encoder.terminate()
                    raise
                if encoder.wait() != 0:
                    raise RuntimeError("Die Videokodierung mit FFmpeg ist fehlgeschlagen.")
            if opts.verify:
                verify(opts, movie, film, bool(audio))
        for src, dst in zip(temporary, targets):
            if opts.replace:
                os.replace(src, dst)
            else:
                # The destination may have appeared while the GPU was working.
                with src.open("rb") as source, dst.open("xb") as target:
                    shutil.copyfileobj(source, target)
    print(f"Fertig in {time.perf_counter() - start:.1f} s   {opts.destination}")


def main(argv=None):
    cli = parser()
    opts = cli.parse_args(argv)
    if not opts.destination and not opts.list:
        cli.error("Ziel oder --list angeben.")
    if not (0 < opts.rate and math.isfinite(opts.rate)) or opts.samples < 1:
        cli.error("Abspieltempo und Sampleanzahl müssen positiv sein.")
    if any(v is not None and not math.isfinite(v) for v in (opts.angle, opts.replay_angle)):
        cli.error("Der Kamerawinkel muss endlich sein.")
    if not opts.replay and (opts.replay_angle is not None or opts.replay_tilt is not None):
        cli.error("--replay-angle und --replay-tilt benötigen --replay.")
    if (opts.arc is not None or opts.tilt is not None or opts.zoom != 1. or opts.palm) and not (
            opts.detail or opts.replay):
        cli.error("--tilt, --arc, --zoom und --palm benötigen --detail oder --replay.")
    if any(v is not None and not -85. <= v <= 85. for v in (opts.tilt, opts.replay_tilt)):
        cli.error("Kameraneigungen müssen zwischen -85 und 85 Grad liegen.")
    if opts.arc is not None and not -180. <= opts.arc <= 180.:
        cli.error("--arc muss zwischen -180 und 180 Grad liegen.")
    if not .25 <= opts.zoom <= 4.:
        cli.error("--zoom muss zwischen 0.25 und 4 liegen.")
    if opts.palm and opts.detail not in ("left-hand", "right-hand") and not opts.replay:
        cli.error("--palm benötigt --detail right-hand oder --detail left-hand.")
    if opts.repeats is not None and opts.repeats <= 0:
        cli.error("--repeats muss positiv sein.")
    if opts.compare_meta and not opts.compare:
        cli.error("--compare-meta benötigt --compare.")
    if opts.compare and opts.no_meta:
        cli.error("Für den Vergleich die passenden JSON-Berichte beider Clips bereitstellen.")
    try:
        from actor import Actor
        actor = Actor(opts.source, opts.meta, opts.no_meta)
        if opts.list:
            for name, info in actor.clips.items():
                mode = "Schleife" if actor.details[name]["loop"] else "Einmal"
                print(f"{name!r}  {info['duration']:.3f} s   {mode}")
            return 0
        from shots import select
        baseline = Actor(opts.compare, opts.compare_meta) if opts.compare else None
        film = select(actor, opts, baseline)
        print(f"{len(film)} Aufnahmen   {sum(s.seconds for s in film):.3f} s", flush=True)
        render(opts, actor, film, baseline)
    except ModuleNotFoundError as e:
        cli.error(f"Fehlendes Python-Paket {e.name}. Installation siehe references/film.md.")
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as e:
        cli.error(str(e))
    except (KeyError, IndexError, TypeError, StopIteration, struct.error, OverflowError) as e:
        cli.error(f"Nicht unterstützte GLB- oder Berichtsstruktur ({e}).")
    return 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="backslashreplace")
    sys.exit(main())
