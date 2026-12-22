#!/usr/bin/env python3
"""Check AERO glove geometry on exported GLB frames. Requires NumPy only."""
import argparse
import json
import math
import os
from pathlib import Path
import struct
import sys
import tempfile

sys.dont_write_bytecode = True
from kinematics import JOINTS, BIND, TIPS
from hands import DIGITS

try:
    import numpy as np
    from film.actor import Actor, parse_glb
except ModuleNotFoundError as error:
    if __name__ != "__main__":
        raise
    missing_module = error.name
else:
    missing_module = None


def tree_order(triangles):
    """Split bind-pose centroids along the longest axis at each tree level."""
    count = len(triangles)
    order = np.arange(1 << (count-1).bit_length(), dtype=np.intp)
    centers = triangles.mean(axis=1)
    # Padding leaves get empty boxes in overlaps().
    for level in range(len(order).bit_length()-1):
        ids = order.reshape(1 << level, -1)
        p = centers[ids % count]
        axis = np.ptp(p, axis=1).argmax(axis=1)
        key = p[np.arange(len(ids)), :, axis]
        order = np.take_along_axis(ids, key.argsort(axis=1), axis=1).ravel()
    return order


def _boxes(triangles, order):
    """Refit the tree from the leaves upwards on the posed surface."""
    lo = np.full((3, len(order)), np.inf)
    hi = -lo
    valid = order < len(triangles)
    lo[:, valid] = triangles.min(axis=1)[order[valid]].T
    hi[:, valid] = triangles.max(axis=1)[order[valid]].T
    levels = []
    while lo.shape[1] > 1:
        levels.append((lo, hi))
        lo = np.minimum(lo[:, ::2], lo[:, 1::2])
        hi = np.maximum(hi[:, ::2], hi[:, 1::2])
    levels.append((lo, hi))
    return order, levels


def _pairs(left, right, nearest=False):
    """Self or cross-tree search. Different trees may have unequal depths."""
    same = left is right
    order_a, levels_a = left
    order_b, levels_b = right
    a = b = np.array([0], np.intp)
    if same and not nearest:
        # A self traversal has equal depth on both sides. Expand each
        # surviving parent pair once and keep only the upper triangle.
        for low, high in reversed(levels_a[:-1]):
            i, j = 2*a, 2*b
            a = np.concatenate((i, i, i+1, i+1))
            b = np.concatenate((j, j+1, j, j+1))
            keep = a <= b
            for lo, hi in zip(low, high):
                keep &= (lo[a] <= hi[b]) & (lo[b] <= hi[a])
            a, b = a[keep], b[keep]
        keep = a != b
        return order_a[a[keep]], order_b[b[keep]]
    depth = max(len(levels_a), len(levels_b))
    for level in reversed(range(depth)):
        if level+1 < len(levels_a):
            i = 2*a
            a, b = np.concatenate((i, i+1)), np.concatenate((b, b))
        if level+1 < len(levels_b):
            j = 2*b
            a, b = np.concatenate((a, a)), np.concatenate((j, j+1))
        lo_a, hi_a = levels_a[min(level, len(levels_a)-1)]
        lo_b, hi_b = levels_b[min(level, len(levels_b)-1)]
        keep = a <= b if same else np.ones(len(a), dtype=bool)
        if nearest:
            # The smallest farthest-corner bound gives an upper limit for the
            # true minimum. Discard boxes farther away even at their closest.
            low, high = lo_a[:, a]-hi_b[:, b], lo_b[:, b]-hi_a[:, a]
            lower = np.sum(np.maximum(0., np.maximum(low, high))**2, axis=0)
            upper = np.sum(np.maximum(np.abs(low), np.abs(high))**2, axis=0)
            keep &= (lower <= upper.min()+1.e-10) & np.isfinite(lower)
        else:
            for axis in range(3):
                keep &= (lo_a[axis, a] <= hi_b[axis, b]) & (lo_b[axis, b] <= hi_a[axis, a])
        a, b = a[keep], b[keep]
        if not len(a):
            break
    if same:
        distinct = a != b
        a, b = a[distinct], b[distinct]
    return order_a[a], order_b[b]


def overlaps(triangles, order):
    """Return unique candidate face pairs within one posed surface."""
    boxes = _boxes(triangles, order)
    return _pairs(boxes, boxes)


def crossings(triangles, normals, order):
    """Strict transverse penetrations only. Glove seams and touches are legal."""
    a, b = overlaps(triangles, order)
    return _strict(triangles, normals, triangles, normals, a, b)


def _strict(left, na, right, nb, a, b):
    if not len(a):
        return np.empty((0, 2), dtype=np.int32)
    eps = 1.e-6  # mm
    def straddles(source, target, normals, i, j):
        offsets = np.einsum("ij,ij->i", target[:, 0], normals)
        d = np.einsum("ijk,ik->ij", source[i], normals[j])-offsets[j, None]
        r, s, t = d.T
        return d, (((r < -eps) | (s < -eps) | (t < -eps)) &
                   ((r > eps) | (s > eps) | (t > eps)))

    x, valid = straddles(left, right, nb, a, b)
    a, b, x = a[valid], b[valid], x[valid]
    y, keep = straddles(right, left, na, b, a)
    a, b = a[keep], b[keep]
    if not len(a):
        return np.empty((0, 2), dtype=np.int32)
    hits = np.zeros(len(a), bool)
    for src, dst, normal, source, target, d in (
            (left, right, nb, a, b, x[keep]), (right, left, na, b, a, y[keep])):
        # Test all three segments against the opposite face, in both directions.
        end = np.roll(d, -1, axis=1)
        i, j = np.nonzero(((d < -eps) & (end > eps)) | ((d > eps) & (end < -eps)))
        p = src[source[i], j]
        q = src[source[i], (j+1) % 3]
        fraction = d[i, j]/(d[i, j]-end[i, j])
        point = p+(q-p)*fraction[:, None]
        other = dst[target[i]]
        edges = np.roll(other, -1, axis=1)-other
        cross = np.cross(edges, point[:, None]-other)
        inside = np.all(np.einsum("ivc,ic->iv", cross, normal[target[i]]) > 1.e-7, axis=1)
        hits[i[inside]] = True
    return np.column_stack((a[hits], b[hits]))


def _face_distances(a, n, b, m):
    """Squared distances for candidate pairs of disjoint triangles in mm."""
    best = np.full(len(a), np.inf)
    dot = lambda p, q: np.einsum("...i,...i->...", p, q)
    for vertices, other, normal in ((a, b, m), (b, a, n)):
        inside = np.ones(vertices.shape[:2], dtype=bool)
        # Test all vertices against the face interior and the three edges.
        for i in range(3):
            edge = (other[:, (i+1) % 3]-other[:, i])[:, None]
            offset = vertices-other[:, i:i+1]
            inside &= dot(np.cross(edge, offset), normal[:, None]) >= -1.e-10
            u = np.clip(dot(offset, edge)/np.maximum(dot(edge, edge), 1.e-20), 0., 1.)
            delta = offset-u[:, :, None]*edge
            best = np.minimum(best, dot(delta, delta).min(axis=1))
        distance = dot(vertices-other[:, :1], normal[:, None])
        best = np.minimum(best, np.where(inside, distance**2, np.inf).min(axis=1))
    # Non-parallel edge interiors can be closest without a vertex projection.
    for i in range(3):
        x = a[:, (i+1) % 3]-a[:, i]
        xx = dot(x, x)
        for j in range(3):
            y = b[:, (j+1) % 3]-b[:, j]
            z = b[:, j]-a[:, i]
            xy, xz, yy, yz = dot(x, y), dot(x, z), dot(y, y), dot(y, z)
            denominator = xx*yy-xy*xy
            inv = 1./np.maximum(denominator, 1.e-20)
            u, v = (yy*xz-xy*yz)*inv, (xy*xz-xx*yz)*inv
            use = (denominator > 1.e-20) & (u > 0) & (u < 1) & (v > 0) & (v < 1)
            delta = z+v[:, None]*y-u[:, None]*x
            best = np.minimum(best, np.where(use, dot(delta, delta), np.inf))
    return best


def between_hands(left, right, t, result, measure_gap=False):
    """Find intersections between the left and right skinned gloves."""
    l, x, nx, boxes_x = left
    r, y, ny, boxes_y = right
    a, b = _pairs(boxes_x, boxes_y)
    hits = _strict(x, nx, y, ny, a, b)

    def description(i, j):
        return [l.face_info(i), r.face_info(j)]

    if result is not None:
        result["bad_samples"] += int(bool(len(hits)))
        if len(hits) > result["max_pairs"]:
            result.update(max_pairs=len(hits), peak_time_s=t,
                          example_pair=description(*hits[0]))
    if measure_gap:
        if len(hits):
            return 0., description(*hits[0]), len(hits)
        a, b = _pairs(boxes_x, boxes_y, nearest=True)
        values = _face_distances(x[a], nx[a], y[b], ny[b])
        i = values.argmin()
        return math.sqrt(values[i]), description(a[i], b[i]), 0


class Region:
    def __init__(self, actor, side, elbow):
        self.name = side+("Elbow" if elbow else "Hand")
        vertices = actor.vertices[:actor.body_end, :14].astype(float)
        ids = vertices[:, 6:10].astype(int)
        weights = vertices[:, 10:14]
        if np.any(weights < 0) or not np.allclose(weights.sum(axis=1), 1., atol=1.e-5):
            raise ValueError("Ungültige Hautgewichte.")
        weights /= weights.sum(axis=1, keepdims=True)
        owner = ids[np.arange(len(ids)), weights.argmax(axis=1)]
        if elbow:
            parts = ("UpperArm", "LowerArm")
            mask = abs(vertices[:, 1]-BIND[side+"LowerArm"][1]) < .162
        else:
            parts = ("LowerArm", "Hand")+DIGITS
            mask = vertices[:, 1] < .929
        allowed = [i for i, n in enumerate(JOINTS) if n.startswith(tuple(side+p for p in parts))]
        mask &= np.isin(owner, allowed)
        faces = actor.triangles[:actor.body_indices].reshape(-1, 3)
        self.global_ids = np.flatnonzero(mask[faces].all(axis=1))
        if not len(self.global_ids):
            raise ValueError(f"Keine AERO-Flächen für {self.name}.")
        self.faces = (np.cumsum(mask, dtype=int)-1)[faces[self.global_ids]]
        self.p, self.n = vertices[mask, :3], vertices[mask, 3:6]
        self.ids, self.w = ids[mask], weights[mask]
        self.order = tree_order(self.p[self.faces])
        self.tips = {}
        if not elbow:
            for digit in DIGITS:
                delta = np.linalg.norm(self.p-TIPS[side+digit+"3"], axis=1)
                if delta.min() > 1.e-6:
                    raise ValueError(f"AERO-Fingerkuppe {side}{digit} fehlt.")
                self.tips[digit] = int(delta.argmin())

    def pose(self, skin):
        matrix = np.einsum("vi,vijk->vjk", self.w, skin[self.ids])
        p = np.einsum("vij,vj->vi", matrix[:, :3, :3], self.p)+matrix[:, :3, 3]
        n = np.einsum("vij,vj->vi", matrix[:, :3, :3], self.n)
        n /= np.maximum(1.e-12, np.linalg.norm(n, axis=1, keepdims=True))
        return p*1000., n

    def face_info(self, face):
        verts = self.faces[face]
        weights = np.bincount(self.ids[verts].ravel(), weights=self.w[verts].ravel())
        return dict(triangle=int(self.global_ids[face]), bone=JOINTS[weights.argmax()])

    def surface(self, skin):
        p, n = self.pose(skin)
        tri = p[self.faces]
        normals = np.cross(tri[:, 1]-tri[:, 0], tri[:, 2]-tri[:, 0])
        areas = np.linalg.norm(normals, axis=1)
        normals /= np.maximum(1.e-12, areas[:, None])
        return (self, tri, normals, _boxes(tri, self.order)), areas, n

    def inspect(self, skin, t, result):
        state, areas, n = self.surface(skin)
        _, tri, normals, boxes = state
        dots = np.einsum("ij,ij->i", normals, n[self.faces].mean(axis=1))
        dots[areas < 1.e-8] = 0.
        bad = int(np.count_nonzero(dots <= 0.))
        a, b = _pairs(boxes, boxes)
        hits = _strict(tri, normals, tri, normals, a, b)
        result["bad_samples"] += int(bool(bad or len(hits)))
        if dots.min() < result["min_dot"]:
            result.update(min_dot=float(dots.min()), min_dot_time_s=t,
                          min_dot_face=self.face_info(dots.argmin()))
        if len(hits) > result["max_pairs"]:
            result.update(max_pairs=len(hits), peak_time_s=t,
                          example_pair=[self.face_info(i) for i in hits[0]])
        result["max_flipped"] = max(result["max_flipped"], bad)
        return state


def sample_times(times, step, substeps):
    for i in range(0, len(times)-1, step):
        count = int(substeps if np.isscalar(substeps) else substeps[i])
        for j in range(count):
            yield float(times[i]+(times[i+1]-times[i])*j/count)
    yield float(times[-1])


def _region_score():
    return dict(min_dot=2., max_flipped=0, max_pairs=0, bad_samples=0)


def _marked_surfaces(hands, skin, t):
    """A small contact gap may hide a simultaneous fold or penetration."""
    surfaces, errors = [], {}
    for hand in hands:
        score = _region_score()
        surfaces.append(hand.inspect(skin, t, score))
        if score["bad_samples"]:
            errors[hand.name] = score
    return surfaces, errors


def adaptive_steps(actor, name, sides, elbows):
    """Increase sample density when a glove joint or opposed hands move fast."""
    data = actor.clips[name]
    parts = ("Hand",)+DIGITS+(("LowerArm",) if elbows else ())
    names = tuple(s+p for s in sides for p in parts)
    q = data["Q"][:, [actor.bones[n] for n in JOINTS if n.startswith(names)], :]
    q = q/np.maximum(np.linalg.norm(q, axis=2, keepdims=True), 1.e-12)
    dots = np.abs(np.sum(q[1:]*q[:-1], axis=2))
    angle = 2*np.degrees(np.arccos(np.clip(dots.min(axis=1), 0., 1.)))
    rate = angle/3.5
    if len(sides) == 2:
        # A clap can be fast even with completely still finger channels.
        # Use relative motion so translating the whole character has no cost.
        def offsets(t):
            p = actor.pose(name, t, wrap=False)[1]
            return [p["Left"+j]-p["Right"+j] for j in ("Hand", "Thumb3", "Middle3", "Little3")]
        delta = np.asarray([offsets(t) for t in data["times"]])
        travel = np.linalg.norm(delta[1:]-delta[:-1], axis=2).max(axis=1)
        distance = np.linalg.norm(delta, axis=2).min(axis=1)
        close = np.minimum(distance[1:], distance[:-1]) < .26+travel
        rate = np.maximum(rate, np.where(close, travel/.006, 0.))
    return np.clip(np.ceil(rate), 1, 16).astype(int)


def report(args):
    actor = Actor(args.source, no_meta=True)
    if (actor.nj != len(JOINTS) or [actor.bones.get(n) for n in JOINTS] != list(actor.joints)
            or not np.allclose(actor.invbind[:, :3, :3], np.eye(3), atol=1.e-6, rtol=0.)
            or not np.allclose(-actor.invbind[:, :3, 3], [BIND[n] for n in JOINTS], atol=1.e-6, rtol=0.)):
        raise ValueError("Aktuelle AERO-Bindepose und Gelenkreihenfolge erforderlich.")
    doc, _ = parse_glb(args.source.read_bytes())
    events = {a["name"]: a.get("extras", {}).get("events", []) for a in doc["animations"]}
    sides = ("Left", "Right") if args.side == "both" else (args.side.title(),)
    patches = [Region(actor, s, e) for s in sides for e in ([False, True] if args.elbows else [False])]
    hands = [r for r in patches if r.name.endswith("Hand")]
    names = args.clip or list(actor.clips)
    if not set(names) <= actor.clips.keys():
        raise ValueError("Unbekannter Clip. Verfügbar sind "+", ".join(actor.clips))
    clips = []
    sampling = "uniform" if args.substeps is not None else "keys" if args.step is not None else "adaptive"
    for name in names:
        times = actor.clips[name]["times"]
        rows = {r.name: _region_score() for r in patches}
        pair = dict(max_pairs=0, bad_samples=0) if len(hands) == 2 else None
        divisions = (adaptive_steps(actor, name, sides, args.elbows)
                     if sampling == "adaptive" else args.substeps or 1)
        samples = 0
        for t in sample_times(times, args.step or 1, divisions):
            skin = actor.pose(name, t, wrap=False)[0]
            surfaces = []
            for patch in patches:
                state = patch.inspect(skin, t, rows[patch.name])
                if patch in hands:
                    surfaces.append(state)
            if pair is not None:
                between_hands(*surfaces, t, pair)
            samples += 1
        touches = []
        for event in events[name]:
            if event.get("event") == "hand_contact" and pair is not None:
                t = float(event["time"])
                if not 0 <= t <= times[-1]+1.e-6:
                    raise ValueError(f"Fehlerhafter Handkontakt in {name}.")
                skin = actor.pose(name, t, wrap=False)[0]
                surfaces, errors = _marked_surfaces(hands, skin, t)
                gap, nearest, hits = between_hands(*surfaces, t, None, measure_gap=True)
                touches.append(dict(event="hand_contact", time_s=t, gap_mm=gap, pair=nearest,
                                    crossings=hits, surface_errors=errors,
                                    passed=not hits and not errors and gap <= args.tolerance_mm))
            if event.get("event") != "opposition":
                continue
            side, digit, t = event["side"].title(), event["digit"], float(event["time"])
            if side not in ("Left", "Right") or digit not in DIGITS[1:] or not 0 <= t <= times[-1]+1.e-6:
                raise ValueError(f"Fehlerhafter Kontakt in {name}.")
            if side in sides:
                hand = next(r for r in patches if r.name == side+"Hand")
                skin = actor.pose(name, t, wrap=False)[0]
                _, errors = _marked_surfaces((hand,), skin, t)
                p = hand.pose(skin)[0]
                gap = float(np.linalg.norm(p[hand.tips[digit]]-p[hand.tips["Thumb"]]))
                touches.append(dict(event="opposition", side=side, digit=digit, time_s=t,
                                    gap_mm=gap, surface_errors=errors,
                                    passed=not errors and gap <= args.tolerance_mm))
        passed = (not any(r["bad_samples"] for r in rows.values()) and
                  (pair is None or not pair["bad_samples"]) and all(c["passed"] for c in touches))
        print(f"{name}   {samples} Zeitpunkte   {'OK' if passed else 'PRÜFEN'}", flush=True)
        for region, row in rows.items():
            print(f"  {region}   min. Skalarprodukt {row['min_dot']:.4f}   "
                  f"Umkehrungen {row['max_flipped']}   Schnittpaare {row['max_pairs']}")
            if row["max_flipped"]:
                print(f"    {row['min_dot_face']['bone']} bei {row['min_dot_time_s']:.5f} s")
            if row["max_pairs"]:
                print("    "+" / ".join(r["bone"] for r in row["example_pair"])+f" bei {row['peak_time_s']:.5f} s")
        if pair is not None:
            print(f"  Hand-Hand   Schnittpaare {pair['max_pairs']}")
            if pair["max_pairs"]:
                print("    "+" / ".join(r["bone"] for r in pair["example_pair"])+f" bei {pair['peak_time_s']:.5f} s")
        for c in touches:
            label = "Hand-Hand" if c["event"] == "hand_contact" else c["side"]+c["digit"]
            status = "OK" if c["passed"] else "PRÜFEN"
            print(f"  {c['time_s']:.5f} s   {label}   Abstand {c['gap_mm']:.4f} mm   {status}")
            if c.get("crossings"):
                print(f"    Hand-Hand   Schnittpaare {c['crossings']}")
            for name_at_mark, row in c["surface_errors"].items():
                print(f"    {name_at_mark}   Umkehrungen {row['max_flipped']}   Schnittpaare {row['max_pairs']}")
        clips.append(dict(name=name, samples=samples, regions=rows, contacts=touches,
                          between_hands=pair, passed=passed))
    return dict(version=2, source=args.source.name, sampling=sampling, step=args.step, substeps=args.substeps,
                tolerance_mm=args.tolerance_mm, clips=clips, passed=all(c["passed"] for c in clips))


def main(argv=None):
    parser = argparse.ArgumentParser(description="AERO-Hände, Finger und Kontakte mit bewegungsabhängiger Abtastung prüfen")
    parser.add_argument("source", type=Path, help="Animierte Motion-Forge-GLB")
    parser.add_argument("--clip", action="append", help="Clipname, mehrfach möglich")
    parser.add_argument("--side", type=str.lower, choices=("left", "right", "both"), default="both")
    parser.add_argument("--elbows", action="store_true", help="Auch Ellenbogen prüfen")
    parser.add_argument("--tolerance-mm", type=float, default=.5, help="Grenze für markierte Kontakte in mm")
    rate = parser.add_mutually_exclusive_group()
    rate.add_argument("--step", type=int, help="Nur jeden n-ten Schlüssel und den letzten prüfen")
    rate.add_argument("--substeps", type=int, help="Jedes Intervall in n gleich große Schritte teilen")
    parser.add_argument("--json", type=Path, help="Separaten Prüfbericht schreiben")
    parser.add_argument("--replace", action="store_true", help="Vorhandenen Prüfbericht ersetzen")
    args = parser.parse_args(argv)
    if missing_module:
        parser.error(f"Fehlendes Modul {missing_module}. Siehe references/hands-check.md.")
    if (any(k is not None and k < 1 for k in (args.step, args.substeps))
            or not math.isfinite(args.tolerance_mm) or args.tolerance_mm < 0):
        parser.error("Positive Schrittzahlen und endliche nichtnegative Toleranz erforderlich.")
    if args.json:
        dest = args.json
        if (dest.suffix.lower() != ".json" or dest.is_symlink() or dest.is_dir() or
                dest.resolve() in (args.source.resolve(), args.source.with_suffix(".json").resolve())):
            parser.error("Eigenes JSON-Ziel für den Prüfbericht wählen.")
        if dest.exists() and not args.replace:
            parser.error("Ziel vorhanden. Anderen Pfad wählen oder --replace nutzen.")
    try:
        result = report(args)
        if args.json:
            text = json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False)+"\n"
            dest.parent.mkdir(parents=True, exist_ok=True)
            if args.replace:
                with tempfile.TemporaryDirectory(dir=dest.parent) as temp:
                    path = Path(temp)/"report.json"
                    path.write_text(text, encoding="utf-8")
                    os.replace(path, dest)
            else:
                with dest.open("x", encoding="utf-8") as file:
                    file.write(text)
    except (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError, OverflowError, struct.error) as error:
        parser.error(str(error))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
