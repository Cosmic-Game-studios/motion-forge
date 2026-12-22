#!/usr/bin/env python3
"""Verify skinned body triangles against the actual convex pieces of a prop.

Requires NumPy. Neither an OpenGL context nor the film dependencies are used.
The reported depth is the maximum interior distance to a piece boundary at
any point of a body triangle, over the sampled times. This is not a continuous
collision solver or a measure of how far an object must move to separate it.
"""
import argparse
from functools import lru_cache
from itertools import combinations
import json
import math
import os
from pathlib import Path
import struct
import sys
import tempfile

sys.dont_write_bytecode = True
try:
    import numpy as np
    from film.actor import Actor
    from props import collision_parts
    from interaction_surface import TouchCheck, glove_patches
except ModuleNotFoundError as missing:
    if __name__ != "__main__":
        raise
    _missing_module = missing.name
else:
    _missing_module = None


@lru_cache(maxsize=256)
def _sets(size, count):
    return np.asarray(list(combinations(range(size), count)), dtype=int).reshape(-1, count).T


def triangle_peak(vertex_depths):
    """Maximise the lower envelope of plane depths on a barycentric simplex.

    An optimum lies at a vertex, a crossing of two planes on an edge, or a
    crossing of three planes inside the triangle. Checking only the vertices
    misses narrow handles passing through a face between two fingertips.
    """
    planes = vertex_depths.T
    upper = planes.max(axis=1).min()
    planes = planes[planes.min(axis=1) <= upper+1.e-8]
    if len(planes) > 5:
        # A plane strictly above another one throughout the triangle cannot
        # determine the distance to the boundary.
        dominated = (planes[:, None, :] > planes[None, :, :]+1.e-8).all(axis=2).any(axis=1)
        planes = planes[~dominated]
    weights = [np.eye(3)]
    if len(planes) >= 2:
        a, b = _sets(len(planes), 2)
        delta = planes[a]-planes[b]
        for i, j in ((0, 1), (1, 2), (2, 0)):
            opposite = delta[:, i]*delta[:, j] < 0.
            if opposite.any():
                w = np.zeros((int(opposite.sum()), 3))
                w[:, i] = abs(delta[opposite, j])
                w[:, j] = abs(delta[opposite, i])
                weights.append(w/w.sum(axis=1, keepdims=True))
    if len(planes) >= 3:
        a, b, c = _sets(len(planes), 3)
        w = np.cross(planes[a]-planes[b], planes[a]-planes[c])
        w = w[(w.min(axis=1) > 0.) | (w.max(axis=1) < 0.)]
        if len(w):
            weights.append(w/w.sum(axis=1, keepdims=True))
    w = np.vstack(weights)
    depths = (w @ planes.T).min(axis=1)
    best = depths.argmax()
    return float(depths[best]), w[best]


class Solid:
    def __init__(self, number, item):
        self.number = number
        self.section = item["section"]
        xyz = np.asarray(item["positions"])*1000.
        self.low, self.high = xyz.min(axis=0), xyz.max(axis=0)
        a, b, c = xyz[np.asarray(item["triangles"]).T]
        normals = np.cross(b-a, c-a)
        length = np.linalg.norm(normals, axis=1)
        if np.any(length < 1.e-10):
            raise ValueError(f"Entartete Fläche in Objektteil {number}.")
        normals /= length[:, None]
        offset = (normals*a).sum(axis=1)
        if np.max(xyz @ normals.T-offset) > 1.e-6:
            raise ValueError(f"Objektteil {number} ist nicht konvex.")
        _, index = np.unique(np.column_stack((normals, offset)).round(8), axis=0, return_index=True)
        self.normal, self.offset = normals[index].T, offset[index]

    def deeper_than(self, surface, threshold):
        """Find the depth and barycentric coordinates of the deepest triangle."""
        if not len(surface):
            return None
        distances = self.offset - surface.reshape(-1, 3) @ self.normal
        distances = distances.reshape(len(surface), 3, -1)
        # The smallest of the per-plane maxima is a conservative upper bound.
        upper = distances.max(axis=1).min(axis=1)
        best, found = max(threshold, 1.e-6), None
        for index in np.flatnonzero(upper > best + 1.e-7):
            if upper[index] <= best + 1.e-7:
                continue
            depth, bary = triangle_peak(distances[index])
            if depth > best:
                best, found = depth, (depth, index, bary)
        return found


def skin_groups(actor):
    vertices = actor.vertices[:actor.body_end].astype("f8")
    points = np.column_stack((vertices[:, :3], np.ones(len(vertices))))
    joints = vertices[:, 6:10].astype(int)
    weights = vertices[:, 10:14]
    # Quantised GLB weights may not sum to exactly one.
    weights = weights/weights.sum(axis=1, keepdims=True)
    groups = []
    for joint in np.unique(joints):
        rows, slot = np.where((joints == joint) & (weights > 0.))
        if len(rows):
            groups.append((joint, rows, points[rows]*weights[rows, slot, None]))
    return groups, joints, weights


def sample_times(times, step, substeps):
    for i in range(0, len(times)-1, step):
        for j in range(substeps):
            f = j/substeps
            yield i+f, (1.-f)*times[i] + f*times[i+1]
    yield len(times)-1, times[-1]


def check_clip(actor, name, model, geometry, pieces, args, touch=None):
    groups, joints, weights = geometry
    names = {node: bone for bone, node in actor.bones.items()}
    faces = actor.triangles[:actor.body_indices].reshape(-1, 3)
    cloud = np.empty((actor.body_end, 3))
    low = np.min([p.low for p in pieces], axis=0)
    high = np.max([p.high for p in pieces], axis=0)
    results = {part.section: {"max_depth_mm": 0.} for part in pieces}
    # A terrain node can follow the object node in mixed libraries.
    prop_id = int(np.flatnonzero(actor.joints == actor.prop_node)[0])
    root_id = int(np.flatnonzero(actor.joints == actor.root)[0])
    aim = actor.details[name]["prop"].get("aim")
    if aim:
        targets = np.asarray(aim["targets"], dtype=float)
        if targets.shape != (len(actor.clips[name]["times"]), 4) or not np.isfinite(targets).all():
            raise ValueError(f"{name}: ungültige optische Zielspur.")
        aim_result = dict(samples=0, max_deg=0., max_lateral_mm=0.)
    if args.floor_mm is not None:
        if actor.details[name].get("terrain"):
            raise ValueError("--floor-mm prüft nur einen ebenen Boden bei Y = 0.")
        prop_vertices = actor.vertices[actor.prop_meshes[model][0], :3].astype(float)
        floor = dict(body=dict(max_depth_mm=0.), prop=dict(max_depth_mm=0.))
    samples = 0
    for frame, t in sample_times(actor.clips[name]["times"], args.step, args.substeps):
        samples += 1
        skin = actor.pose(name, t, wrap=False)[0]
        prop = skin[prop_id]
        if aim:
            i = int(frame)
            target = targets[i]
            if frame > i:
                target = target+(frame-i)*(targets[i+1]-target)
            if target[3] >= 1.-1.e-7:
                root = skin[root_id]
                lens = prop[:3, 3]+prop[:3, :3] @ aim["origin"]
                axis = prop[:3, :3] @ aim["axis"]
                to = root[:3, 3]+root[:3, :3] @ target[:3]-lens
                if np.linalg.norm(axis) < 1.e-9 or np.linalg.norm(to) < 1.e-9:
                    raise ValueError(f"{name}: ungültige optische Achse.")
                lateral = np.linalg.norm(np.cross(axis, to))/np.linalg.norm(axis)
                angle = math.degrees(math.atan2(lateral, (axis @ to)/np.linalg.norm(axis)))
                if angle > aim_result["max_deg"]:
                    aim_result.update(max_deg=float(angle), time_s=round(float(t), 7))
                aim_result["max_lateral_mm"] = max(aim_result["max_lateral_mm"], float(lateral*1000.))
                aim_result["samples"] += 1
        # Work in the rigid prop's local frame in millimetres. Keep skinning
        # linear and retain all four weights, including on finger webbing.
        transforms = skin[:, :3, :].copy()
        transforms[:, :, 3] -= prop[:3, 3]
        transforms = (prop[:3, :3].T @ transforms)*1000.
        cloud.fill(0.)
        for joint, rows, data in groups:
            cloud[rows] += data @ transforms[joint].T
        if args.floor_mm is not None:
            # A plane attains its minimum over a triangle at a vertex.
            h = prop[1, 3]*1000.
            for label, heights in (("body", cloud @ prop[1, :3]),
                                   ("prop", prop_vertices @ prop[1, :3]*1000.)):
                depth = float(-heights.min()-h)
                if depth > floor[label]["max_depth_mm"]:
                    floor[label].update(max_depth_mm=depth, vertex=int(heights.argmin()),
                                        time_s=round(float(t), 7))
        if touch:
            touch.sample(cloud, frame, t)

        # Reject only triangles that lie wholly outside one half-space of the
        # prop bounds. A triangle can enter a grip with all three corners out.
        codes = np.zeros(len(cloud), dtype="u1")
        for i in range(3):
            codes |= (cloud[:, i] < low[i]).astype("u1") << (2*i)
            codes |= (cloud[:, i] > high[i]).astype("u1") << (2*i+1)
        a, b, c = faces.T
        candidates = np.flatnonzero((codes[a] & codes[b] & codes[c]) == 0)
        if not len(candidates):
            continue
        triangles = cloud[faces[candidates]]
        minimum, maximum = triangles.min(axis=1), triangles.max(axis=1)
        for part in pieces:
            record = results[part.section]
            depth = record["max_depth_mm"]
            mask = ((minimum < part.high-depth) & (maximum > part.low+depth)).all(axis=1)
            if not mask.any():
                continue
            hit = part.deeper_than(triangles[mask], depth)
            if hit is None:
                continue
            d, index, bary = hit
            face = int(candidates[mask][index])
            vertices = faces[face]
            influence = np.bincount(joints[vertices].ravel(),
                                    weights=(weights[vertices]*bary[:, None]).ravel())
            bone = names[actor.joints[influence.argmax()]]
            point = bary @ cloud[vertices]
            record.update(max_depth_mm=d, frame=frame, time_s=round(float(t), 7), bone=bone,
                          triangle=face, part=part.number, point_mm=point.round(4).tolist())
    peak = max(row["max_depth_mm"] for row in results.values())
    for row in results.values():
        row["max_depth_mm"] = round(row["max_depth_mm"], 6)
    row = dict(name=name, model=model, samples=samples, max_depth_mm=round(peak, 6),
               passed=peak <= args.tolerance_mm, sections=results)
    if aim:
        row["aim"] = aim_result
        if args.aim_deg is not None:
            row["passed"] &= aim_result["samples"] > 0 and aim_result["max_deg"] <= args.aim_deg
    if args.floor_mm is not None:
        row["floor"] = floor
        row["passed"] &= all(item["max_depth_mm"] <= args.floor_mm for item in floor.values())
    if touch:
        windows = touch.finish()
        row.update(contacts=windows, gap_resolution_mm=touch.epsilon_mm)
        if args.touch_mm is not None:
            row["passed"] &= bool(windows) and all(window["passed"] for window in windows)
    return row


def report(args):
    actor = Actor(args.source, args.meta)
    if not actor.has_report:
        raise ValueError("JSON-Bericht neben der GLB oder über --meta erforderlich.")
    names = args.clip or [k for k, c in actor.clips.items() if c["model"]]
    if not names:
        raise ValueError("Der Bericht enthält keine Clips mit Objektspur.")
    for name in names:
        if name not in actor.clips or not actor.clips[name]["model"]:
            raise ValueError(f"{name!r} fehlt oder hat keine Objektspur.")
    if args.aim_deg is not None and not any(actor.details[k]["prop"].get("aim") for k in names):
        raise ValueError("Kein ausgewählter Clip enthält eine optische Zielspur.")
    geometry = skin_groups(actor)
    patches = glove_patches(actor, *geometry[1:]) if args.contacts or args.touch_mm is not None else None
    models, results = {}, []
    for name in names:
        model = actor.clips[name]["model"]
        if model not in models:
            parts = collision_parts(model, actor.details[name]["prop"].get("geometry"))
            models[model] = parts, [Solid(i, p) for i, p in enumerate(parts)]
        parts, solids = models[model]
        touch = TouchCheck(actor.details[name], actor.clips[name]["duration"], parts, patches,
                           args.touch_mm) if patches else None
        row = check_clip(actor, name, model, geometry, solids, args, touch)
        results.append(row)
        print(f"{name}   {model}   {row['samples']} Zeitpunkte   "
              f"{row['max_depth_mm']:.4f} mm   {'OK' if row['passed'] else 'ÜBERSCHRITTEN'}")
        for section, entry in row["sections"].items():
            if "bone" in entry:
                print(f"  {section}   {entry['bone']}   {entry['max_depth_mm']:.4f} mm"
                      f"   bei {entry['time_s']:.5f} s")
        for window in row.get("contacts", []):
            gaps = window["gaps"]
            values = "  ".join(f"{k} {gaps[k]['max_gap_mm']:.3f}" for k in window["required"] if k in gaps)
            print(f"  {window['side']}  {window['section']}  {window['samples']} Kontakte  "
                  f"Abstand in mm  {values or 'nicht abgetastet'}")
        if "aim" in row:
            aim = row["aim"]
            print(f"  Optik   {aim['samples']} Ausrichtungen   {aim['max_deg']:.6f} Grad   "
                  f"{aim['max_lateral_mm']:.5f} mm quer")
        if "floor" in row:
            print(f"  Boden   Figur {row['floor']['body']['max_depth_mm']:.4f} mm   "
                  f"Gerät {row['floor']['prop']['max_depth_mm']:.4f} mm")
    return dict(version=1, source=args.source.name, tolerance_mm=args.tolerance_mm, step=args.step,
                touch_mm=args.touch_mm, floor_mm=args.floor_mm, aim_deg=args.aim_deg,
                substeps=args.substeps, clips=results,
                passed=all(row["passed"] for row in results))


def main(argv=None):
    p = argparse.ArgumentParser(description="Eindringtiefe von Figur und Motion-Forge-Requisite prüfen")
    p.add_argument("source", type=Path, help="Animierte GLB mit passender JSON-Datei")
    p.add_argument("--meta", type=Path, help="Separater JSON-Bericht mit Objektspur")
    p.add_argument("--clip", action="append", help="Zu prüfender Clip, mehrfach möglich")
    p.add_argument("--tolerance-mm", type=float, default=1., help="Grenzwert in mm, Standard 1")
    p.add_argument("--contacts", action="store_true", help="Auflage von Handfläche und Fingern messen")
    p.add_argument("--touch-mm", type=float, help="Zusätzliche Höchstgrenze für den Spalt je belasteter Fläche")
    p.add_argument("--aim-deg", type=float, help="Fehler der optischen Achse bei Zielgewicht 1 in Grad")
    p.add_argument("--floor-mm", type=float, help="Eindringtiefe von Figur und Gerät unter Y = 0 in mm")
    rate = p.add_mutually_exclusive_group()
    rate.add_argument("--step", type=int, default=1, help="Nur jeden n-ten Abtastwert prüfen")
    rate.add_argument("--substeps", type=int, default=1, help="Intervalle in n Schritte unterteilen")
    p.add_argument("--json", type=Path, help="Separaten Prüfbericht schreiben")
    p.add_argument("--replace", action="store_true", help="Vorhandenen Prüfbericht ersetzen")
    args = p.parse_args(argv)
    if not math.isfinite(args.tolerance_mm) or args.tolerance_mm < 0 or min(args.step, args.substeps) < 1:
        p.error("Grenzwert muss endlich und nichtnegativ sein. Schrittzahlen müssen positiv sein.")
    for flag, limit in (("--touch-mm", args.touch_mm), ("--aim-deg", args.aim_deg), ("--floor-mm", args.floor_mm)):
        if limit is not None and (not math.isfinite(limit) or limit < 0):
            p.error(f"{flag} muss endlich und nichtnegativ sein.")
    if args.json:
        sidecar = args.source.with_suffix(".json")
        inputs = {args.source.resolve(), sidecar.resolve(), (args.meta or sidecar).resolve()}
        if (args.json.suffix.lower() != ".json" or args.json.resolve() in inputs or
                args.json.is_symlink() or args.json.is_dir()):
            p.error("Ein eigenes JSON-Ziel für den Prüfbericht wählen.")
        if args.json.exists() and not args.replace:
            p.error("Ziel vorhanden. Anderen Pfad wählen oder --replace nutzen.")
    if _missing_module:
        p.error(f"Fehlendes Modul {_missing_module}. Siehe references/props.md.")
    try:
        data = report(args)
        if args.json:
            output = json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False)+"\n"
            args.json.parent.mkdir(parents=True, exist_ok=True)
            if args.replace:
                with tempfile.TemporaryDirectory(dir=args.json.parent) as temp:
                    path = Path(temp)/"report.json"
                    path.write_text(output, encoding="utf-8")
                    os.replace(path, args.json)
            else:
                with args.json.open("x", encoding="utf-8") as file:
                    file.write(output)
    except (OSError, ValueError, KeyError, TypeError, IndexError, OverflowError, struct.error) as e:
        p.error(str(e))
    return 0 if data["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
