"""Package a sampled Motion Forge face take as a private offline pose editor.

    python face_studio.py Gesicht.json Gesicht.html

The viewer embeds its own original procedural portrait and the licensed
three.js subset. It never needs a local web server, a camera or a microphone.
"""
from __future__ import annotations

import argparse
import json
import math
import re
from pathlib import Path


_ASSETS = Path(__file__).resolve().parents[1] / "assets"


def _validate(source: dict) -> dict:
    fps = source["fps"]
    if type(fps) not in (int, float) or not math.isfinite(fps) or fps <= 0:
        raise ValueError("Die Abtastrate muss positiv sein.")
    if not source.get("clips"):
        raise ValueError("Mindestens eine Mimikanimation wird benötigt.")
    clips = []
    seen = set()
    for raw in source["clips"]:
        name, duration = raw["name"], raw["duration"]
        if not isinstance(name, str) or not name or name in seen:
            raise ValueError("Clips brauchen eindeutige Namen.")
        seen.add(name)
        if type(duration) not in (int,float) or not math.isfinite(duration) or duration <= 0 or duration * fps < 1:
            raise ValueError(f"{name} hat keine gültige Dauer.")
        count = round(duration * fps) + 1
        clip = {"name": name, "label": str(raw.get("label") or name), "duration": duration,
                "loop": bool(raw.get("loop")), "last": count - 1, "head": {}, "curves": {}}
        for group in ("curves", "head"):
            tracks = raw.get(group, {})
            if not isinstance(tracks, dict):
                raise ValueError(f"{name} benötigt ein Objekt für {group}.")
            for key, values in tracks.items():
                if (group == "head" and key not in ("yaw", "pitch", "roll")) or (
                    not re.fullmatch(r"[a-z][A-Za-z0-9_]*", key) or key in ("constructor", "prototype")
                ):
                    raise ValueError(f"Unbekannter Kanal {name} / {key}.")
                if not isinstance(values, (list, tuple)) or len(values) != count:
                    raise ValueError(f"{name} / {key} benötigt {count} Werte einschließlich Endbild.")
                if any(type(x) not in (float, int) or not math.isfinite(x) or (
                    not 0 <= x <= 1 if group == "curves" else abs(x) >= 120
                ) for x in values):
                    raise ValueError(f"Ungültiger Wert in {name} / {key}.")
                clip[group][key] = values
        clips.append(clip)
    return {"version": source.get("version", 1), "fps": fps, "clips": clips}


def build(face_json_path: str | Path | dict, output_path: str | Path) -> Path:
    """Write a single HTML. Accept either the generated JSON path or its data."""
    out = Path(output_path)
    if isinstance(face_json_path, dict):
        source = face_json_path
    else:
        path = Path(face_json_path)
        if path.resolve() == out.resolve():
            raise ValueError("Die Eingabedatei darf nicht überschrieben werden.")
        source = json.loads(path.read_text(encoding="utf-8-sig"))
    data = json.dumps(_validate(source), ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    data = data.replace("<", r"\u003c").replace(">", r"\u003e").replace("&", r"\u0026")
    scripts = {
        "VENDOR": "studio-three.min.js",
        "MODEL": "face-model.js",
        "VIEW": "face-view.js",
        "PLAYER": "face.js",
    }
    parts = {key: (_ASSETS / file).read_text(encoding="utf-8") for key, file in scripts.items()}
    parts["DATA"] = data
    template = (_ASSETS / "face.html").read_text(encoding="utf-8")
    html = re.sub(r"@@FACE_([A-Z]+)@@", lambda m: parts[m[1]], template)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html, encoding="utf-8", newline="\n")
    return out


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Offline-Editor für Gesichtsposen erzeugen.")
    parser.add_argument("json", type=Path, help="Abgetastete JSON-Datei aus face.py")
    parser.add_argument("html", type=Path, help="Eigenständige HTML-Datei")
    args = parser.parse_args()
    try:
        print(build(args.json, args.html))
    except (OSError, KeyError, ValueError, TypeError) as exc:
        parser.error(str(exc))
