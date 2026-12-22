"""Verify contacts on Blender's evaluated deform mesh after keyframe baking.

The solver uses compact linear skin patches. This verification reads the real
deformed vertices, so it can detect modifiers and support errors outside that
model. Mesh topology must remain stable during evaluation.
"""
import math
import bpy
import numpy as np
from retarget_fingers import crossings_at
from retarget_grip import Pieces, object_frame
from retarget_surfaces import ground_cloud


def round_metric(value):
    return round(float(value), 6)


def peak(row, key, value, frame):
    if key not in row or value > row[key]:
        row[key] = round_metric(value)
        row[key.removesuffix("_mm")+"_frame"] = frame


def angular_motion(curves, fps):
    """Local quaternion arcs and frame-to-frame changes of angular velocity."""
    data = {}
    for (name, channel), values in curves.items():
        if channel != "rotation_quaternion" or len(values) < 2:
            continue
        short = name.removeprefix("Left").removeprefix("Right")
        if short.startswith(("Thumb", "Index", "Middle", "Ring", "Little")):
            group = "fingers"
        elif short in ("Shoulder", "UpperArm", "LowerArm", "Hand"):
            group = "arms"
        elif short in ("UpperLeg", "LowerLeg", "Foot", "Toes"):
            group = "legs"
        else:
            group = "body"
        q = np.asarray(values, dtype=float)
        q /= np.linalg.norm(q, axis=1, keepdims=True)
        a, b = q[:-1], q[1:]
        w = (a*b).sum(axis=1)
        v = a[:, :1]*b[:, 1:]-b[:, :1]*a[:, 1:]-np.cross(a[:, 1:], b[:, 1:])
        mag = np.linalg.norm(v, axis=1)
        step = np.degrees(2*np.arctan2(mag, np.abs(w)))
        vector = v*(step/np.maximum(1.e-10, mag)*np.sign(w))[:, None]
        change = np.linalg.norm(np.diff(vector, axis=0), axis=1)
        row = data.setdefault(group, {})
        for key, series in (("step", step), ("change", change)):
            if not len(series):
                continue
            k = int(series.argmax())
            amplitude = float(series[k])
            if amplitude > row.get("max_"+key+"_deg", -1.):
                row["max_"+key+"_deg"] = round_metric(amplitude)
                row[key+"_joint"] = name
                row[key+"_frame"] = k+1
                if key == "step":
                    row["max_deg_per_second"] = round_metric(amplitude*fps)
    return data


class ContactAudit:
    """A frame-local cache shared with the existing evaluated sole check."""

    def __init__(self, contact, clip, surface):
        self.tr, self.geo, self.soles = contact.tr, contact.geo, contact.soles
        self.contact, self.clip, self.surface = contact, clip, surface
        self.units = self.soles.metres*1000.
        self.scale = self.soles.metres*self.soles.scale
        self.bindings, self.cache = {}, {}
        self.buffers = {obj: buf for obj, _, buf in surface.meshes}
        self.events = {}
        for event in clip.get("opposition", []):
            if event["measured"]:
                self.events.setdefault(event["frame"], []).append(event)
        self.results = {}
        self.contacts = []
        self.prop = None
        if clip.get("grip_fit") and any("reference_frame" in g for g in clip["grip_fit"]):
            from interaction_surface import Surface, intervals, required_pads
            self.prop = Pieces(clip["prop"])
            surfaces = {}
            for entry, (mark, section, pieces) in zip(
                    clip["grip_fit"], intervals(clip, clip["last"]/clip["fps"], self.prop.items)):
                if "reference_frame" not in entry:
                    continue
                side = entry["side"]
                patch = self.geo.hands[side]
                if section not in surfaces:
                    surfaces[section] = Surface(pieces)
                labels = np.asarray([n[len(side):].rstrip("123").replace("Hand", "Palm")
                                     for n in patch.names])[patch.owner]
                pads = {}
                for pad in required_pads(mark):
                    mask = np.count_nonzero(labels[patch.faces] == pad, axis=1) >= 2
                    if mask.any():
                        pads[pad] = patch.faces[mask]
                result = entry["mesh"] = dict(locked_samples=0, pad_gap_mm={},
                                              missing_pads=[p for p in required_pads(mark) if p not in pads])
                self.contacts.append((entry, result, surfaces[section], pads, {}))
        self.depth_cache = {}

    def points(self, patch):
        if patch in self.cache:
            return self.cache[patch]
        if patch not in self.bindings:
            items = []
            for obj, offset, length in self.geo.objects:
                used = np.flatnonzero((patch.indices >= offset)&(patch.indices < offset+length))
                if len(used):
                    items.append((obj, used, patch.indices[used]-offset))
            self.bindings[patch] = items
        deps = bpy.context.evaluated_depsgraph_get()
        inv = self.surface.rig.matrix_world.inverted()
        points = np.empty_like(patch.rest)
        for obj, used, ids in self.bindings[patch]:
            evaluated = obj.evaluated_get(deps)
            if obj in self.buffers:
                buf = self.buffers[obj]
            else:
                verts = evaluated.data.vertices
                if len(verts) != len(obj.data.vertices):
                    raise ValueError(f"--check-mesh requires stable vertex indices on {obj.name}.")
                buf = np.empty((len(verts), 3), dtype=np.float32)
                verts.foreach_get("co", buf.ravel())
            m = np.asarray(inv @ evaluated.matrix_world)
            points[used] = buf[ids] @ m[:3, :3].T + m[:3, 3]
        if not np.isfinite(points).all():
            raise ValueError(f"Nonfinite mesh point near {patch.base}.")
        self.cache[patch] = points
        return points

    def support(self, frame, group, side, patch, target):
        points = self.points(patch)
        floor = self.geo.ground+ground_cloud(self.soles, self.clip["terrain"], points,
                                            self.clip["travel"][frame])
        low = float((points @ np.asarray(self.soles.up)-floor).min())
        data = self.results.setdefault(group, {}).setdefault(side, dict(samples=0, locked_samples=0))
        data["samples"] += 1
        peak(data, "max_depth_mm", max(0., -low)*self.units, frame)
        if target <= .002*self.soles.scale:
            data["locked_samples"] += 1
            peak(data, "max_gap_mm", max(0., low)*self.units, frame)
            peak(data, "max_target_error_mm", abs(low-target)*self.units, frame)

    def opposition(self, frame, event):
        side = event["side"]
        patch = self.geo.hands[side]
        points = self.points(patch)
        i, j = [self.geo.tips[side+d+"3"][0] for d in ("Thumb", event["digit"])]
        event["mesh_gap_mm"] = round_metric(np.linalg.norm(points[i]-points[j])*self.units)
        event["mesh_crossing_pairs"] = crossings_at(patch, None, self.soles.metres, points)

    def check_depth(self, frame, side, cloud, patch):
        data = self.results.setdefault("prop", {}).setdefault(side, dict(samples=0, exact_samples=0))
        data["samples"] += 1
        # A convex half-space distance and the maximum over triangles are
        # 1-Lipschitz. Reusing an earlier cloud therefore still gives an
        # upper bound, with at most 5 micrometres of extra clearance error.
        if side in self.depth_cache:
            anchor, previous = self.depth_cache[side]
            diff = (cloud-anchor)*self.scale
            movement = math.sqrt(float(np.einsum("ij,ij->i", diff, diff).max()))
            if movement <= .005:
                peak(data, "max_depth_bound_mm", previous+movement, frame)
                return
        data["exact_samples"] += 1
        measured, hit = self.prop.depth(cloud, patch.faces)
        observed = measured*self.scale
        self.depth_cache[side] = (cloud, observed)
        if hit and observed > data.get("max_depth_mm", 0.):
            data["section"] = hit[2]
        peak(data, "max_depth_mm", observed, frame)
        peak(data, "max_depth_bound_mm", observed, frame)

    def grips(self, frame):
        origin, orientation = object_frame(self.contact, self.clip, frame)
        clouds = {}
        for entry, result, surface, pads, witnesses in self.contacts:
            side = entry["side"]
            row = self.clip["wrists"][frame].get(side)
            patch = self.geo.hands[side]
            if side not in clouds:
                cloud = (self.points(patch)-np.asarray(origin)) @ np.asarray(orientation.to_matrix())
                cloud *= 1000./self.soles.scale
                clouds[side] = cloud
                self.check_depth(frame, side, cloud, patch)
            cloud = clouds[side]
            if not (entry["first"] <= frame <= entry["last"] and row and row["weight"] >= .99999):
                continue
            result["locked_samples"] += 1
            if frame == entry["reference_frame"]:
                result["crossing_pairs"] = crossings_at(patch, None, self.soles.metres, self.points(patch))
            # A failed arm target may leave the entire hand far from the
            # object. Report it as unverified, never as a successful contact.
            if row.get("locked_error_mm", 0.) > 2.:
                result["unreached_samples"] = result.get("unreached_samples", 0)+1
                continue
            for pad, faces in pads.items():
                prior = result["pad_gap_mm"].get(pad)
                if prior is not None:
                    ids, bary, reference = witnesses[pad]
                    upper = float(np.linalg.norm(bary @ cloud[ids]-reference))*self.scale
                    if upper <= prior+.005:
                        continue
                if entry.get("shape") == "press":
                    from interaction_surface import closest_pair
                    # Measure against the specified button, even if a nearby
                    # part of the same housing happens to be closer.
                    point = np.asarray(entry["center_m"])*1000.
                    tri = cloud[faces]
                    gap, face, p, _ = closest_pair(tri, np.broadcast_to(point, tri.shape))
                    a, b, c = tri[face]
                    u, v = np.linalg.lstsq(np.column_stack((b-a, c-a)), p-a, rcond=None)[0]
                    bary = np.array((1.-u-v, u, v))
                else:
                    gap, face, bary, point = surface.nearest(cloud[faces])
                witnesses[pad] = faces[face], bary, point
                if prior is None or gap*self.scale > prior:
                    result["pad_gap_mm"][pad] = round_metric(gap*self.scale)
                    peak(result, "max_gap_mm", gap*self.scale, frame)

    def sample(self, frame):
        self.cache.clear()
        for side, row in self.clip["wrists"][frame].items():
            if row.get("palm") and row["weight"] >= .99999:
                self.support(frame, "palms", side, self.geo.hands[side], 0.)
        for side, target in self.clip.get("_knees", {}).get(frame, {}).items():
            self.support(frame, "knees", side, self.geo.knees[side], target)
        for event in self.events.get(frame, []):
            self.opposition(frame, event)
        if self.contacts:
            self.grips(frame)


def assess(data, limit):
    """One explicit, post-bake decision for requested contacts and residuals."""
    issues = []
    def check(code, value, side=None, threshold=limit):
        if value is not None and value > threshold:
            item = dict(code=code, actual_mm=round_metric(value), limit_mm=threshold)
            if side:
                item["side"] = side
            issues.append(item)
    for metric in ("ankle_error_mm", "slip_mm", "penetration_mm", "mesh_penetration_mm", "mesh_contact_gap_mm"):
        check(metric.removesuffix("_mm"), data.get(metric))
    for side, row in data.get("wrists", {}).items():
        check("wrist_target_unreached", row.get("max_locked_error_mm"), side)
        if row.get("max_locked_error_mm", 0.) <= limit:
            check("weighted_wrist_unreached", row.get("max_blended_error_mm"), side)
        check("bimanual_span", row.get("max_vector_error_mm"), side)
    for group, rows in data.get("surfaces", {}).items():
        for side, row in rows.items():
            check(group+"_penetration", row.get("max_depth_mm"), side)
            check(group+"_support", row.get("max_target_error_mm"), side)
    for row in data.get("opposition", []):
        if not row.get("measured"):
            issues.append(dict(code="missing_distal_surface", side=row["side"], frame=row["frame"]))
        check("opposition_gap", row.get("mesh_gap_mm", row.get("predicted_gap_mm")), row["side"])
        if row.get("mesh_crossing_pairs", row.get("predicted_crossings")):
            issues.append(dict(code="possible_digit_intersection", side=row["side"], frame=row["frame"]))
    for row in data.get("grip_fit", []):
        if "skipped" in row:
            issues.append(dict(code=row["skipped"], side=row.get("side")))
            continue
        mesh = row.get("mesh", {})
        if "mesh" not in row:
            check("predicted_grip_penetration", row.get("predicted_depth_mm"), row["side"])
        check("grip_pad_gap", mesh.get("max_gap_mm"), row["side"])
        if mesh.get("missing_pads", row.get("missing_pads")):
            issues.append(dict(code="missing_grip_pads", side=row["side"]))
        if mesh.get("crossing_pairs", row.get("predicted_crossings")):
            issues.append(dict(code="possible_glove_intersection", side=row["side"], frame=row["reference_frame"]))
    data["contact_issues"] = issues
    data["contact_status"] = "review" if issues else "within_measured_limits"
    return issues
