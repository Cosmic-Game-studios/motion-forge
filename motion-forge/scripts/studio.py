"""Bundle a Motion Forge GLB and matching contact report for offline inspection.

    python studio.py Motion.glb Motion.json Vorschau.html

The browser opens the standalone HTML via file://. The generator needs the
standard library, the rig dimensions in kinematics.py and the adjacent
assets/studio* files, including the licensed three.js r180 subset.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import math
import re
import struct
from pathlib import Path

if __package__:
    from .kinematics import BALL, FLOOR, HEEL, TIP
else:
    from kinematics import BALL, FLOOR, HEEL, TIP


_ASSETS = Path(__file__).resolve().parents[1] / "assets"


def _read_animations(data: bytes) -> dict:
    if len(data) < 20:
        raise ValueError("Die GLB-Datei ist unvollständig.")
    magic, version, size, n, chunk = struct.unpack_from("<4sIII4s", data)
    if (magic, version, size, chunk) != (b"glTF", 2, len(data), b"JSON"):
        raise ValueError("Eine binäre glTF-Datei in Version 2.0 wird benötigt.")
    doc = json.loads(data[20 : 20 + n])
    if any("uri" in entry for key in ("buffers", "images") for entry in doc.get(key, [])):
        raise ValueError("Die Offline-Vorschau erwartet eine GLB ohne externe Ressourcen.")
    return {
        anim["name"]: (anim.get("extras", {}), doc["accessors"][anim["samplers"][0]["input"]])
        for anim in doc.get("animations", [])
    }


def _for_player(report: dict, animations: dict, filename: str) -> dict:
    fps = float(report["fps"])
    if not math.isfinite(fps) or fps <= 0:
        raise ValueError("Ungültige Bildrate im Bericht.")
    clips = []
    props = {}
    for source in report["clips"]:
        name = source["name"]
        if name not in animations:
            raise ValueError(f"{name} fehlt in {filename}. Stimmen GLB und Bericht überein?")
        duration = float(source["duration"])
        if not math.isfinite(duration) or duration <= 0:
            raise ValueError(f"Ungültige Dauer für {name}.")
        # Older reports may lack a digest. Check the sample grid and motion
        # mode as well, so unrelated data cannot be presented as measurements.
        extras, times = animations[name]
        count = times["count"]
        if count != round(duration * fps) + 1 or (
            "max" in times and abs(times["max"][0] - duration) > .25 / fps
        ) or ("fps" in extras and extras["fps"] != fps):
            raise ValueError(f"Zeitachse von {name} stimmt nicht mit der GLB überein.")
        if "inPlace" in extras and "in_place" in source and extras["inPlace"] != source["in_place"]:
            raise ValueError(f"Bewegungsmodus von {name} stimmt nicht mit der GLB überein.")
        if "trajectory" in source and (
            len(source["trajectory"]) != count or any(
                len(p) != 3 or not all(math.isfinite(x) for x in p) for p in source["trajectory"]
            )
        ):
            raise ValueError(f"Unvollständige oder ungültige Bewegungsbahn für {name}.")
        for side in ("left", "right"):
            for start, end in source.get("contacts", {}).get(side, []):
                if not 0 <= start <= end <= duration + 1e-6:
                    raise ValueError(f"Ungültiges Kontaktintervall in {name}.")
        # Restrict the HTML to data used in playback, keeping local paths and
        # other unrelated fields from a larger QA report out of the web page.
        clip = {key: source[key] for key in (
            "name", "label", "duration", "loop", "in_place", "speed", "distance",
            "contacts", "trajectory", "markers", "terrain",
        ) if key in source}
        if source.get("terrain",{}).get("boxes"):
            import stage_mesh
            mats,parts=stage_mesh.build(source["terrain"])
            clip["stage"]={"materials":mats, "parts":[
                {"material":obj["material"],"triangles":[i for t in obj["triangles"] for i in t],
                 **{k:[round(x,6) for p in obj[k] for x in p] for k in ("positions","normals")}}
                for obj in parts]}
        if source.get("prop"):
            from props import build as prop_build
            kind = source["prop"]["model"]
            values = source["prop"]["transforms"]
            if len(values) != count or any(len(w) != 7 or not all(math.isfinite(x) for x in w) for w in values):
                raise ValueError(f"Ungültige Objektbahn für {name}")
            if kind not in props:
                mats, parts = prop_build(kind, source["prop"].get("geometry"))
                props[kind] = {"materials": mats, "parts": [
                    {"material": obj["material"], "triangles": [i for t in obj["triangles"] for i in t],
                     **{k: [round(x,6) for p in obj[k] for x in p] for k in ("positions","normals")}}
                    for obj in parts]}
            clip["prop"] = {"model":kind,"transforms":values}
            if "aim" in source["prop"]: clip["prop"]["aim"]=source["prop"]["aim"]
        metrics = source.get("metrics", {})
        clip["metrics"] = {key: metrics[key] for key in (
            "slip_mm", "penetration_mm", "key_slip_mm", "key_penetration_mm",
            "contact_height_error_mm", "seam_mm", "seam_deg", "max_step_deg",
            "knee_min_deg", "knee_max_deg", "wrist_mm", "grip_mm", "flight_vertical_rmse_mps2",
        ) if key in metrics}
        clips.append(clip)
    if not clips:
        raise ValueError("Der Bericht enthält keine Animationen.")
    return {
        "fps": fps, "clips": clips, "file": filename, "props":props,
        "subdivisions": report.get("samples_per_interval"),
        "sole": {"heel": HEEL, "height": FLOOR, "tip": TIP - BALL},
    }


def build(glb_path: str | Path, report_path: str | Path | dict, output_path: str | Path) -> Path:
    """Create one portable HTML file. The report can be a file path or a dict."""
    glb = Path(glb_path)
    out = Path(output_path)
    report_is_dict = isinstance(report_path, dict)
    if out.resolve() == glb.resolve() or (
        not report_is_dict and out.resolve() == Path(report_path).resolve()
    ):
        raise ValueError("Die Vorschau benötigt einen eigenen Dateinamen.")
    data = glb.read_bytes()
    report = report_path if report_is_dict else json.loads(
        Path(report_path).read_text(encoding="utf-8-sig")
    )
    if "glb_sha256" in report and (
        str(report["glb_sha256"]).lower() != hashlib.sha256(data).hexdigest()
    ):
        raise ValueError("Die GLB-Prüfsumme weicht vom JSON-Bericht ab. Bitte das passende Dateipaar verwenden.")
    info = _for_player(report, _read_animations(data), glb.name)
    info_str = json.dumps(info, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    # Keep embedded metadata inert even for labels containing HTML end tags.
    info_str = info_str.replace("<", r"\u003c").replace(">", r"\u003e").replace("&", r"\u0026")
    template = (_ASSETS / "studio.html").read_text(encoding="utf-8")
    replacements = {
        "VENDOR": (_ASSETS / "studio-three.min.js").read_text(encoding="utf-8"),
        "PLAYER": (_ASSETS / "studio.js").read_text(encoding="utf-8"),
        "REPORT": info_str,
        "GLB": base64.b64encode(data).decode("ascii"),
    }
    html = re.sub(r"@@MF_(VENDOR|PLAYER|REPORT|GLB)@@", lambda m: replacements[m[1]], template)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html, encoding="utf-8", newline="\n")
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description="Offline-Vorschau für Motion Forge erstellen.")
    parser.add_argument("glb", type=Path, help="Animiertes Modell im GLB-Format")
    parser.add_argument("report", type=Path, help="Zugehöriger JSON-Bericht mit Fußkontakten")
    parser.add_argument("output", type=Path, help="Zielpfad für die HTML-Datei")
    args = parser.parse_args()
    try:
        path = build(args.glb, args.report, args.output)
    except (OSError, KeyError, IndexError, ValueError, TypeError) as exc:
        parser.error(str(exc))
    print(path)


if __name__ == "__main__":
    main()
