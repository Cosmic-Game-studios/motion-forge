"""Convert legacy vertical handle recipes without changing the source files.

The body, gaze, object trajectory and event names are kept. Grip-hand
approach, release and finger keys are replanned. Check the resulting motion
on the actual skinned mesh before replacing a bespoke choreography.
"""
import argparse
import copy
import json
import math
from pathlib import Path

from kinematics import Y, Z, dot, euler, inv, length, mul, rotate, sub
from poses import check_keys, require, valid_num
from props import handles


def _socket(slots, grip):
    center = grip["center"]
    require(isinstance(center, (list, tuple)) and len(center) == 3 and all(valid_num(x) for x in center),
            "Ungültiger Griffmittelpunkt.")
    key = min(slots, key=lambda k: length(sub(slots[k]["center"], center)))
    slot = slots[key]
    relative = sub(center, slot["center"])
    axis = rotate(euler(*slot["rotation"]), Y)
    shift = dot(relative, axis)
    require(length(sub(relative, mul(axis, shift))) < .001 and abs(shift) <= slot["length"]*.5,
            "Griff liegt abseits des Zylinders. Position und Handhaltung selbst anpassen.")
    angles = grip.get("rotation", [0., -90., 0.])
    require(len(angles) == 3 and all(valid_num(x) for x in angles), "Ungültige Handrotation.")
    frame = euler(*angles)
    require(dot(rotate(frame, Z), axis) >= math.cos(math.radians(15.)),
            "Spezielle Grifforientierung bitte als eigenen interaction-Kontakt definieren.")
    direction = rotate(inv(euler(*slot["rotation"])), rotate(frame, (0., -1., 0.)))
    yaw = math.degrees(math.atan2(direction[0], direction[2]))
    return key, round(shift, 8), round(yaw, 6)


def upgrade_pose(source):
    """Copy one recipe. Rebuild legacy grip-hand constraints only."""
    row = copy.deepcopy(source)
    if "prop" not in row:
        return row
    require("interaction" not in row, "Doppelte Objektspuren.")
    p = row.pop("prop")
    check_keys(p, ("position", "rotation", "model", "grips", "attached"))
    model = p.get("model", "device")
    slots = handles(model)
    hands = row.get("hands", {})
    data = dict(model=model, position=p["position"], rotation=p["rotation"], contacts=[],
                shoulder_deg=0.)
    for side, grip in p["grips"].items():
        require(side in ("left", "right"), "Unbekannte Hand.")
        shape = grip.get("shape", "grip")
        require(shape in ("grip", "ready"), "Greifhand benötigt grip oder ready.")
        old = hands.pop(side, {})
        key, slide, yaw = _socket(slots, grip)
        contact = dict(side=side, socket=key, yaw=yaw, shape=shape)
        if slide:
            contact["slide"] = slide
        if "pole" in old:
            contact["pole"] = old["pole"]
        if "attached" in p:
            start, end = p["attached"]
            contact.update(start=start, end=end)
            if start > 0:
                data["shoulder_deg"] = 26.
                # A low pickup needs a lifted approach to clear the support.
                if p["position"][0][2] < .20:
                    contact["arc"] = [-.009 if side == "right" else .009, .095, -.024]
                    if row.get("time_unit") != "phase":
                        contact["reach"] = min(start, .65)
        else:
            require(not ("weight" in old or "approach" in old),
                    "Für Schlüssel der Annäherung erst ein prop.attached-Fenster festlegen.")
        data["contacts"].append(contact)
    if not hands:
        row.pop("hands", None)
    row["interaction"] = data
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sources", type=Path, nargs="+", help="Eine oder mehrere Pose-JSON-Dateien.")
    parser.add_argument("--out", type=Path, required=True, help="Neue Pose-JSON, keine bestehende Datei.")
    args = parser.parse_args()
    clips, names = [], set()
    try:
        for path in args.sources:
            document = json.loads(path.read_text(encoding="utf-8-sig"))
            check_keys(document, ("clips",))
            for source in document["clips"]:
                row = upgrade_pose(source)
                require(row["name"] not in names, f"Doppelter Clipname {row['name']!r}.")
                names.add(row["name"])
                clips.append(row)
        require(clips and args.out.suffix.lower() == ".json", "Clips und eine neue .json-Datei angeben.")
        text = json.dumps(dict(clips=clips), indent=2, ensure_ascii=False, allow_nan=False)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with args.out.open("x", encoding="utf-8") as stream:
            stream.write(text+"\n")
    except (OSError, KeyError, TypeError, IndexError, ValueError) as exc:
        parser.error(str(exc))
    print(f"{len(clips)} Rezepte in {args.out}. Geänderte Griffbewegungen mit prop_check.py prüfen.")


if __name__ == "__main__":
    main()
