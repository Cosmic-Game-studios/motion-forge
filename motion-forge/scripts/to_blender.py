"""Import a Motion Forge GLB, or bake its actions onto an FK humanoid.

Run in a fresh Blender 5.2 background process. See references/blender.md.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory

import bpy
from mathutils import Matrix, Quaternion, Vector

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from glb_io import read_glb
from kinematics import BALL, BIND, BODY_JOINTS, FLOOR, HEEL, JOINTS, PARENT, TIP, Sample
from hand_bind import HAND_JOINTS
from retarget_surfaces import ground_point, ground_cloud
from retarget_reach import ContactSolver
from retarget_fingers import ease, oppose
from retarget_grip import GLTF_TO_BLENDER, grip
from retarget_quality import ContactAudit, angular_motion, assess

SIDES = ("Left", "Right")
DIGITS = ("Thumb", "Index", "Middle", "Ring", "Little")
FINGERS = {n for n, _, _ in HAND_JOINTS}
UP = Vector((0, 0, 1))
FORWARD = Vector((0, -1, 0))
SOLE = {k: Vector((0, -v, -FLOOR)) for k, v in (("heel", HEEL), ("ball", BALL), ("tip", TIP))}


def xyz(v):
    """glTF Y-up -> Blender Z-up."""
    return Vector((v[0], -v[2], v[1]))


REST = {key: xyz(v) for key, v in BIND.items()}


def arguments():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Motion Forge GLB, or a target model for --inspect")
    parser.add_argument("output", type=Path, help="New .blend file, or an inventory JSON for --inspect")
    parser.add_argument("--inspect", action="store_true", help="Inspect a character rig and save a mapping inventory")
    parser.add_argument("--target", type=Path, help="FK character (.blend, .glb or .fbx)")
    parser.add_argument("--armature", help="Target armature object name if there are several")
    parser.add_argument("--mapping", type=Path, help="JSON with source -> target bone names")
    parser.add_argument("--feet", type=Path, help="Override shoe calibration in metres (JSON)")
    parser.add_argument("--no-foot-lock", action="store_true", help="Keep scaled ankle targets uncorrected")
    parser.add_argument("--no-hand-ik", action="store_true", help="Keep arm FK and only measure wrist goals")
    parser.add_argument("--no-grip-fit", action="store_true", help="Use the original prop wrist offsets and finger poses")
    parser.add_argument("--no-helpers", action="store_true", help="Skip automatic extra spine, neck and IK channels")
    parser.add_argument("--metadata", type=Path, help="Contact data, default <source>.json")
    parser.add_argument("--active", help="Initial action, default first action")
    parser.add_argument("--report", type=Path, help="Evaluate all samples and save a JSON report")
    parser.add_argument("--subframes", type=int, choices=(1, 2, 4, 8), default=1,
                        help="Checks per interval for foot contacts (requires --report)")
    parser.add_argument("--check-mesh", action="store_true", help="Measure the evaluated contact surfaces")
    parser.add_argument("--contact-limit-mm", type=float, default=1., help="Post-bake contact warning threshold in mm")
    parser.add_argument("--strict-contacts", action="store_true", help="Fail after writing the report if contacts need review")
    parser.add_argument("--export-glb", type=Path, help="Also export the skinned character, then verify by reimport")
    parser.add_argument("--no-camera", action="store_true", help="Skip the preview camera")
    parser.add_argument("--replace", "--overwrite", action="store_true", help="Replace existing output files")
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else [])
    if not bpy.app.background:
        parser.error("Use --background in a separate Blender process.")
    if args.inspect:
        if args.source.suffix.lower() not in (".fbx", ".glb", ".blend") or args.output.suffix.lower() != ".json":
            parser.error("--inspect expects an .fbx, .glb or .blend character and a .json output.")
        if (args.target or args.metadata or args.report or args.no_foot_lock or args.no_hand_ik or
                args.active or args.no_camera or args.export_glb or args.check_mesh or args.subframes != 1
                or args.no_grip_fit or args.strict_contacts or args.contact_limit_mm != 1.):
            parser.error("--inspect accepts only --armature, --mapping, --feet, --no-helpers and --replace.")
    elif args.source.suffix.lower() != ".glb" or args.output.suffix.lower() != ".blend":
        parser.error("Expected a .glb source and a .blend output.")
    elif not args.target and (args.mapping or args.armature or args.feet or args.no_foot_lock
                              or args.no_hand_ik or args.no_helpers or args.no_grip_fit):
        parser.error("Retargeting options require --target.")
    if args.report and args.report.suffix.lower() != ".json":
        parser.error("--report must end in .json")
    if not math.isfinite(args.contact_limit_mm) or args.contact_limit_mm <= 0.:
        parser.error("--contact-limit-mm requires a finite, positive number.")
    if not args.report and (args.subframes > 1 or args.check_mesh or args.strict_contacts or args.contact_limit_mm != 1.):
        parser.error("Contact checks require --report.")
    if args.export_glb and args.export_glb.suffix.lower() != ".glb":
        parser.error("--export-glb must end in .glb")
    if not args.inspect and not args.metadata and args.source.with_suffix(".json").is_file():
        args.metadata = args.source.with_suffix(".json")
    inputs = [p.resolve(strict=True) for p in (args.source, args.target, args.mapping, args.metadata, args.feet) if p]
    for path in (args.output, args.report, args.export_glb):
        if path and (path.is_symlink() or (path.exists() and (not args.replace or not path.is_file()))):
            parser.error(f"Choose a new file, or use --replace for an existing result: {path}")
        if path and any(path.resolve() == p or (path.exists() and path.samefile(p)) for p in inputs):
            parser.error("Use separate output paths. Inputs cannot be overwritten.")
    return args


def read_source(args):
    doc, read = read_glb(args.source)
    source_joints = [doc["nodes"][i]["name"] for i in doc["skins"][0]["joints"]]
    if source_joints not in (JOINTS, BODY_JOINTS):
        raise ValueError("Source must use the Motion Forge skeleton. Use --target for a custom rig.")
    metadata = {}
    if args.metadata:
        data = json.loads(args.metadata.read_text(encoding="utf-8-sig"))
        digest = data.get("glb_sha256")
        if digest and digest != hashlib.sha256(args.source.read_bytes()).hexdigest():
            raise ValueError("The supplied motion metadata belongs to a different GLB.")
        metadata = {c["name"]: c for c in data["clips"]}
    clips = {}
    rates = set()
    for animation in doc["animations"]:
        name = animation["name"]
        if name in clips:
            raise ValueError(f"Duplicated source clip {name}")
        extra = animation.get("extras", {})
        times = read(animation["samplers"][0]["input"])
        last = len(times) - 1
        if last < 1 or times[-1][0] <= 0:
            raise ValueError(f"{name} requires at least two samples over a positive duration.")
        fps = round(last / times[-1][0])
        if fps <= 0 or any(abs(t[0] * fps - i) > .001 for i, t in enumerate(times)):
            raise ValueError(f"{name} requires a regular sampling grid starting at frame 0.")
        rates.add(fps)
        info = metadata.get(name, {})
        if args.metadata and (not info or abs(info["duration"] * fps - last) > .05):
            raise ValueError(f"Missing clip or mismatched duration in sidecar for {name}.")
        channels = {}
        for ch in animation["channels"]:
            key = ch["target"]
            sampler = animation["samplers"][ch["sampler"]]
            values = read(sampler["output"])
            if (len(values) != len(times) or sampler["input"] != animation["samplers"][0]["input"]
                    or sampler.get("interpolation", "LINEAR") != "LINEAR"):
                raise ValueError(f"{name} requires uniformly baked channels.")
            channels[doc["nodes"][key["node"]]["name"], key["path"]] = values
        if source_joints == BODY_JOINTS:
            identity = [(0., 0., 0., 1.)] * len(times)
            for n in FINGERS:
                channels[n, "rotation"] = identity
        clips[name] = dict(last=last, fps=fps, channels=channels, source_joints=source_joints,
                           loop=extra.get("loop", info.get("loop", False)),
                           in_place=extra.get("inPlace", info.get("in_place", False)),
                           trajectory=info.get("trajectory"), markers=info.get("markers"),
                           events=extra.get("events", info.get("events", [])),
                           wrist_targets=info.get("wrist_targets") or {},
                           wrist_space=info.get("wrist_space", "root"),
                           terrain=info.get("terrain"), prop=info.get("prop"),
                           contacts=info.get("contacts", {}))
        if clips[name]["trajectory"] and len(clips[name]["trajectory"]) != last + 1:
            raise ValueError(f"{name} requires one trajectory point per sample.")
    if len(rates) != 1:
        raise ValueError("Use a single frame rate for all source clips.")
    if args.active not in (None, *clips):
        raise ValueError(f"Unknown --active. Choose one of {list(clips)}")
    return clips, rates.pop()


def sample_pose(clip, i):
    ch = clip["channels"]
    sample = Sample(ch["Root", "translation"][i], ch["Hips", "translation"][i],
                    {n: ch[n, "rotation"][i] for n in JOINTS})
    pos, rot = sample.fk()
    return ({n: xyz(v) for n, v in pos.items()},
            {n: Quaternion((w, x, -z, y)).normalized() for n, (x, y, z, w) in rot.items()})


def import_rig(path, fps, name):
    ext = path.suffix.lower()
    if ext == ".blend":
        bpy.ops.wm.open_mainfile(filepath=str(path.resolve()), load_ui=False, use_scripts=False)
    else:
        bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.fps = fps
    scene.render.fps_base = 1
    scene.frame_start = 0
    scene.use_preview_range = False
    if ext == ".glb":
        bpy.ops.import_scene.gltf(filepath=str(path.resolve()), bone_heuristic="FORTUNE",
                                  disable_bone_shape=True, import_scene_as_collection=False)
    elif ext == ".fbx":
        from to_fbx import import_target_fbx
        import_target_fbx(path)
        # FBX restores the target's authoring rate even with use_anim=False.
        scene.render.fps = fps
        scene.render.fps_base = 1
    elif ext != ".blend":
        raise ValueError("Supported target types are .blend, .glb and .fbx.")
    rigs = {obj.name: obj for obj in bpy.context.view_layer.objects if obj.type == "ARMATURE"}
    if name not in rigs and (name or len(rigs) != 1):
        raise ValueError(f"Select an armature with --armature. Available objects {list(rigs)}")
    rig = rigs[name] if name else next(iter(rigs.values()))
    if rig.library or rig.data.library:
        raise ValueError("Make a local, editable copy of the target armature first.")
    if bpy.context.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    bpy.ops.object.select_all(action="DESELECT")
    rig.hide_viewport = False
    rig.hide_set(False)
    rig.select_set(True)
    bpy.context.view_layer.objects.active = rig
    rig.data.pose_position = "POSE"
    rig.animation_data_create()
    for track in rig.animation_data.nla_tracks:
        track.is_solo = False
        track.mute = True
    if rig.animation_data.action:
        rig.animation_data.action.use_fake_user = True
    rig.animation_data.action = None
    scene.frame_set(0)
    return rig


def token(name):
    key = re.sub("[^a-z0-9]", "", name.lower().split(":")[-1])
    return re.sub(r"^(mixamorig\d*|bip0*1|def|ccbase|jbip)", "", key)


def aliases(keys):
    names = {
        "Root": ("root", "rootmotion"),
        "Hips": ("hips", "pelvis", "hip"),
        "Neck": ("neck", "neck01", "neck1"),
        "Head": ("head", "head01"),
    }
    start = 0 if "spine" in keys or "spine00" in keys else 1
    for i, key in enumerate(("Spine", "Chest", "UpperChest"), start):
        names[key] = (key.lower(), f"spine{i}", f"spine{i:02}")
    if all(f"spine{i:02}" in keys for i in range(1, 6)):
        names["Spine"], names["Chest"], names["UpperChest"] = ("spine01",), ("spine03",), ("spine05",)
    parts = {
        "UpperLeg": ("upperleg", "upleg", "thigh"),
        "LowerLeg": ("lowerleg", "leg", "calf", "shin"),
        "Foot": ("foot", "ankle"),
        "Toes": ("toes", "toebase", "toe", "ball"),
        "Shoulder": ("shoulder", "clavicle", "collar"),
        "UpperArm": ("upperarm", "arm"),
        "LowerArm": ("lowerarm", "forearm"),
        "Hand": ("hand", "wrist"),
    }
    for side in SIDES:
        for part, words in parts.items():
            names[side + part] = [alias for word in words for s in (side.lower(), side[0].lower())
                                  for alias in (s + word, word + s)]
        for digit in DIGITS:
            words = ("little", "pinky", "pinkie") if digit == "Little" else (digit.lower(),)
            for i in (1, 2, 3):
                names[side + digit + str(i)] = [
                    alias for word in words for num in (str(i), f"{i:02}")
                    for s in (side.lower(), side[0].lower())
                    for alias in (s + "hand" + word + num, s + word + num, word + num + s, "f" + word + num + s)]
    return names


def resolve_names(rig, path, source_joints, issues=None):
    def problem(message):
        if issues is None:
            raise ValueError(message)
        issues.append(message)

    explicit = json.loads(path.read_text(encoding="utf-8-sig")) if path else {}
    if isinstance(explicit, dict) and explicit.get("schema") == "motion-forge-rig-v1":
        explicit = explicit["mapping"]
    if not isinstance(explicit, dict) or set(explicit) - set(JOINTS):
        raise ValueError(f"Mapping must be a JSON object with source keys from {JOINTS}.")
    keys = {}
    for b in rig.data.bones:
        keys.setdefault(token(b.name), []).append(b.name)
    lookup = aliases(keys)
    result = {}
    for n in source_joints:
        if n in explicit:
            name = explicit[n]
            if name is None:
                continue
            if not isinstance(name, str) or name not in rig.data.bones:
                problem(f"{n} maps to missing target bone {name!r}")
                continue
        elif n in rig.data.bones:
            name = n
        else:
            matches = next((keys[k] for k in lookup[n] if k in keys), [])
            if len(matches) > 1:
                problem(f"Ambiguous {n} matches {matches}. Use --mapping.")
                continue
            if not matches:
                continue
            name = matches[0]
        if name in result.values():
            problem(f"Duplicate mapping to {name}. Correct it with --mapping.")
            continue
        result[n] = name
    required = {"Hips", "Head"} | {s + k for s in SIDES for k in
                                    ("UpperArm", "LowerArm", "Hand", "UpperLeg", "LowerLeg", "Foot")}
    if required - result.keys():
        problem(f"Missing target bones {sorted(required - result.keys())}. Use --mapping.")
    if not {"Spine", "Chest", "UpperChest"}.intersection(result):
        problem("Map at least one torso bone, e.g. Spine.")
    return result


def prepare_target(rig, names):
    scale = rig.matrix_world.to_scale()
    if min(scale) <= 0 or max(scale) / min(scale) > 1.0001:
        raise ValueError("Use positive uniform object scales on the armature and its parents.")
    if rig.animation_data.drivers or any(not c.mute for c in rig.constraints):
        raise ValueError("Bake or remove armature drivers and constraints on an FK copy first.")
    parent = rig.parent
    while parent:
        if parent.animation_data or any(not c.mute for c in parent.constraints):
            raise ValueError(f"Use a static armature parent. Check {parent.name}.")
        parent = parent.parent
    inverse = {v: k for k, v in names.items()}
    for n, target in names.items():
        bone = rig.data.bones[target]
        expected = PARENT[n]
        while expected and expected not in names:
            expected = PARENT[expected]
        nearest = next((inverse[b.name] for b in bone.parent_recursive if b.name in inverse), None)
        if nearest != expected:
            raise ValueError(f"{target}: expected mapped parent {expected}, found {nearest}.")
        for item in [bone, *bone.parent_recursive]:
            pb = rig.pose.bones[item.name]
            if not item.use_inherit_rotation or any(not c.mute for c in pb.constraints):
                raise ValueError(f"Use a plain FK hierarchy. Check rotation inheritance and constraints on {item.name}.")
            pb.matrix_basis = Matrix.Identity(4)
        rig.pose.bones[target].rotation_mode = "QUATERNION"
    moving = [names[n] for n in ("Root", "Hips") if n in names]
    changed = [n for n in moving if rig.data.bones[n].use_connect]
    if changed:
        if rig.data.users > 1:
            rig.data = rig.data.copy()
        bpy.ops.object.mode_set(mode="EDIT")
        for n in changed:
            rig.data.edit_bones[n].use_connect = False
        bpy.ops.object.mode_set(mode="OBJECT")
    for n in moving:
        rig.data.bones[n].use_local_location = True
    return changed


def basis(rig, rest):
    """Body axes in armature coordinates. Distinguish Y-up rigs from Z-up rigs."""
    x = (rest["LeftUpperLeg"] - rest["RightUpperLeg"]).normalized()
    z = (rest.get("Neck", rest["Head"]) - rest["Hips"]).normalized()
    world_up = rig.matrix_world.to_quaternion().inverted() @ UP
    if z.dot(world_up) > .95:
        z = world_up
    y = z.cross(x).normalized()
    if y.length < .99:
        raise ValueError("Degenerate body axes. Check the hip, neck and thigh mapping.")
    return Matrix((y.cross(z), y, z)).transposed().to_quaternion()


def leg_length(rest, side):
    thigh, knee, ankle = [rest[side + k] for k in ("UpperLeg", "LowerLeg", "Foot")]
    return (thigh - knee).length + (knee - ankle).length


def pelvis(rest):
    return (rest["LeftUpperLeg"] + rest["RightUpperLeg"]) * .5


def source_offset(rot, side, marker):
    ankle = rot[side + "Foot"]
    if marker == "tip":
        return ankle @ SOLE["ball"] + rot[side + "Toes"] @ (SOLE["tip"] - SOLE["ball"])
    return ankle @ SOLE[marker]


def contact_masks(clip, poses, fps):
    """Inclusive support intervals, or a floor-height test if only the GLB was supplied."""
    masks = {s: [set() for _ in poses] for s in SIDES}
    for s in SIDES:
        if clip["markers"] and s.lower() in clip["markers"]:
            for key, spans in clip["markers"][s.lower()].items():
                if key not in SOLE:
                    continue
                for start, stop in spans:
                    a, b = round(start * fps), round(stop * fps)
                    if not 0 <= a <= b <= clip["last"]:
                        raise ValueError(f"Invalid contact interval {s} {key} {start}–{stop}")
                    for j in range(a, b + 1):
                        masks[s][j].add(key)
        else:
            for j, (p, q) in enumerate(poses):
                travel = xyz(clip["trajectory"][j]) if clip["in_place"] and clip["trajectory"] else Vector()
                for marker in SOLE:
                    point = p[s+"Foot"] + source_offset(q, s, marker) + travel
                    height = 0.
                    if clip["terrain"]:
                        from paths_ground import floor_height
                        height = floor_height(clip["terrain"], (point.x, point.z, -point.y))
                    if abs(point.z-height) < .00005:
                        masks[s][j].add(marker)
    return masks


def shoe_extent(rig, names, side, axis, scale):
    """Estimate sole length and ankle height from foot-weighted rest vertices."""
    foot = rig.data.bones[names[side + "Foot"]]
    joints = {foot.name} | {b.name for b in foot.children_recursive}
    points = []
    for obj in bpy.context.view_layer.objects:
        if obj.type != "MESH" or obj.find_armature() != rig:
            continue
        indices = {g.index for g in obj.vertex_groups if g.name in joints}
        if not indices:
            continue
        transform = rig.matrix_world.inverted() @ obj.matrix_world
        inv = axis.inverted()
        for v in obj.data.vertices:
            if not any(g.group in indices and g.weight > .2 for g in v.groups):
                continue
            x, y, z = (inv @ (transform @ v.co - foot.head_local)) / scale
            if abs(x) < .13 and -.42 < y < .20 and -.23 < z < .015:
                points.append((-y, z))
    if len(points) < 20:
        return {}
    floor = sorted(p[1] for p in points)[len(points) // 100]
    sole = [(y, max(0., z - floor)) for y, z in points if z < floor + .035]
    if not -.2 < floor < -.015 or len(sole) < 12:
        return {}
    # Estimate the rolling support, not the overhanging tip of a rounded shoe.
    heel = max(-y - z / math.tan(math.radians(18)) for y, z in sole)
    tip = max(y - z / math.tan(math.radians(14)) for y, z in sole)
    result = {"height": -floor * scale}
    if .012 < heel < .16:
        result["heel"] = heel * scale
    if .09 < tip < .39:
        result["tip"] = tip * scale
    return result


class Soles:
    """Virtual heel, ball and toe-tip landmarks, all expressed in armature rest space."""

    def __init__(self, rig, names, axis, scale, calibrated=None, estimate=False):
        self.axis, self.scale, self.up = axis, scale, axis @ UP
        self.rest = {n: rig.data.bones[b].head_local.copy() for n, b in names.items()}
        self.origin = self.rest.get("Root", pelvis(self.rest) - (axis @ pelvis(REST)) * scale)
        self.surfaces = {}
        self.inv_bind = {n: rig.data.bones[b].matrix_local.to_quaternion().inverted()
                         for n, b in names.items() if n.endswith(("Foot", "Toes"))}
        self.metres = rig.matrix_world.to_scale().x * bpy.context.scene.unit_settings.scale_length
        self.pivot, self.offsets, self.profile = {}, {}, {}
        custom = json.loads(calibrated.read_text(encoding="utf-8-sig")) if calibrated else {}
        if not isinstance(custom, dict) or set(custom) - {"left", "right"}:
            raise ValueError("--feet expects a JSON object with left and/or right entries.")
        for s in SIDES:
            foot, toes = s + "Foot", s + "Toes"
            dims = {"heel": -HEEL * scale, "height": FLOOR * scale,
                    "ball": BALL * scale, "tip": TIP * scale}
            if toes in names:
                self.pivot[s] = self.rest[toes] - self.rest[foot]
                length = self.pivot[s].dot(axis @ FORWARD)
                if .055 < length / scale < .30:
                    dims["ball"] = length
                    dims["tip"] = length + (TIP - BALL) * scale
            measured = shoe_extent(rig, names, s, axis, scale) if estimate else {}
            dims.update(measured)
            if dims["tip"] <= dims["ball"]:
                dims["tip"] = dims["ball"] + (TIP - BALL) * scale
            override = custom.get(s.lower(), {})
            if not isinstance(override, dict) or set(override) - set(dims):
                raise ValueError(f"Use only height, heel, ball and tip for the {s} shoe.")
            dims.update({k: float(v) / self.metres for k, v in override.items()})
            if not all(math.isfinite(v) and v > 0 for v in dims.values()) or dims["ball"] >= dims["tip"]:
                raise ValueError(f"Invalid shoe calibration at {s}. Use positive metres and ball < tip.")
            self.offsets[s] = {m: axis @ Vector((0, y, -dims["height"])) for m, y in
                               (("heel", dims["heel"]), ("ball", -dims["ball"]), ("tip", -dims["tip"]))}
            self.profile[s.lower()] = {
                "metres": {k: round(v * self.metres, 6) for k, v in dims.items()},
                "toe_joint": s in self.pivot, "mesh_estimates": sorted(set(measured) - set(override)),
                "overrides": sorted(override)}

    def offset(self, rot, side, marker):
        v = self.offsets[side][marker]
        if side in self.pivot and marker != "heel":
            pivot = self.pivot[side]
            return rot[side + "Foot"] @ pivot + rot[side + "Toes"] @ (v - pivot)
        return rot[side + "Foot"] @ v

    def correct(self, side, ankle, q, rot, support, blend, terrain, travel):
        """Adjust for the new shoe's rocker radius. Fade into free swing in the air."""
        foot = side + "Foot"
        if blend:
            first = (q[foot] @ FORWARD).z > 0
            tip_only = "tip" in support and "ball" not in support
            if not support:
                tip_only = (q[side + "Toes"] @ FORWARD).z < -.001
            if "heel" in support or (not support and first):
                marker = "heel"
            else:
                marker = "tip" if side not in self.pivot or tip_only else "ball"
            lateral = q[foot] @ Vector((1, 0, 0))
            yaw = Quaternion(self.up, math.atan2(lateral.y, lateral.x))
            # Subtract pitched marker offsets, keeping the flat-foot stance width
            # and target sole plane. Works through toe-off even for rigid shoes.
            flat = self.offsets[side][marker] - (self.axis @ SOLE[marker]) * self.scale
            desired = (self.axis @ source_offset(q, side, marker)) * self.scale + yaw @ flat
            ankle += (desired - self.offset(rot, side, marker)) * blend
        points = {m: ankle+self.offset(rot, side, m) for m in SOLE}
        clearance = min((points[m]-self.rest[foot]-self.offsets[side][m]).dot(self.up) -
                        ground_point(self, terrain, points[m], travel) for m in SOLE)
        if side in self.surfaces:
            gap = self.surfaces[side].clearance(self, ankle, rot, terrain, travel)
            clearance = min(clearance, gap)
            if support and clearance > .00002*self.scale:
                # Bring an airborne marker and its skin down together, without
                # sacrificing the horizontal contact anchor.
                ankle -= self.up*min(clearance, .035*self.scale)
        if clearance < 0:
            ankle -= self.up * clearance
        return max(0., -clearance)

    def observed(self, rig, names, side):
        """Read evaluated Blender poses independently of commanded IK targets."""
        foot, toes = side + "Foot", side + "Toes"
        for m, v in self.offsets[side].items():
            bone = foot
            if side in self.pivot and m != "heel":
                bone, v = toes, v - self.pivot[side]
            pb = rig.pose.bones[names[bone]]
            yield m, pb.head + (pb.matrix.to_quaternion() @ self.inv_bind[bone]) @ v


def contact_blend(mask, frame, loop, fps):
    fade = max(1, round(.085 * fps))
    for k in range(fade):
        for j in (frame-k, frame+k):
            if loop:
                j %= len(mask)-1
            if 0 <= j < len(mask) and mask[j]:
                return .5 + .5 * math.cos(k * math.pi / fade)
    return 0.


def extra_joints(rig, names):
    """Recognize plain export joints, not IK control rigs or corrective drivers."""
    bones = rig.data.bones
    available = {}
    for b in bones:
        available.setdefault(token(b.name), []).append(b)
    extra, blends, followers = {}, {}, {}
    def candidate(key):
        hits = available.get(key, [])
        if len(hits) != 1 or hits[0].name in names.values():
            return None
        b = hits[0]
        for item in (b, *b.parent_recursive):
            if not item.use_inherit_rotation or any(not c.mute for c in rig.pose.bones[item.name].constraints):
                return None
        return b
    for key, a, b in (("spine02", "Spine", "Chest"), ("spine04", "Chest", "UpperChest"),
                      ("neck02", "Neck", "Head")):
        joint = candidate(key)
        if not joint or a not in names or b not in names:
            continue
        start, end = bones[names[a]], bones[names[b]]
        if start not in joint.parent_recursive or joint not in end.parent_recursive:
            continue
        length = (joint.head_local - start.head_local).length
        total = length + (joint.head_local - end.head_local).length
        if total > 1e-8:
            extra[key] = joint.name
            blends[key] = (a, b, length / total)
    for key, source in (("ikfootl", "LeftFoot"), ("ikfootr", "RightFoot"),
                        ("ikhandgun", "RightHand"), ("ikhandl", "LeftHand"), ("ikhandr", "RightHand")):
        joint = candidate(key)
        if not joint or joint.use_connect or not joint.use_local_location:
            continue
        # A separate auxiliary branch under Root. A child of a hand or foot
        # would already inherit that joint's motion and must not be driven twice.
        mapped = [p.name for p in joint.parent_recursive if p.name in names.values()]
        if mapped != [names.get("Root")]:
            continue
        extra[key] = joint.name
        followers[key] = source
    for target in extra.values():
        for item in (bones[target], *bones[target].parent_recursive):
            rig.pose.bones[item.name].matrix_basis = Matrix.Identity(4)
        rig.pose.bones[target].rotation_mode = "QUATERNION"
    return extra, blends, followers


def palm_frame(rest, wrist, knuckles):
    """Axes across the knuckles, along the hand and normal to the palm."""
    center = sum((rest[n] for n in knuckles), Vector()) / len(knuckles)
    forward = (center - rest[wrist]).normalized()
    radial = (rest[knuckles[0]] - rest[knuckles[-1]]).normalized()
    normal = radial.cross(forward)
    if normal.length < .15:
        return None
    normal.normalize()
    return Matrix((forward.cross(normal), forward, normal)).transposed().to_quaternion()


def phalanx_frame(direction, palm):
    """Use the phalanx tangent and palm normal, independent of the file's bone roll."""
    tangent = direction.normalized()
    radial = tangent.cross(palm @ UP)
    if radial.length < .15:
        return palm
    radial.normalize()
    return Matrix((radial, tangent, radial.cross(tangent))).transposed().to_quaternion()


def align_hand(side, rest, axis, align):
    hand = side + "Hand"
    knuckles = [side + d + "1" for d in DIGITS[1:] if side + d + "1" in rest]
    source = palm_frame(REST, hand, knuckles) if len(knuckles) >= 2 else None
    target = palm_frame(rest, hand, knuckles) if len(knuckles) >= 2 else None
    if source and target:
        align[hand] = axis @ source @ target.inverted()
    for digit in DIGITS:
        chain = [side + digit + str(i) for i in (1, 2, 3) if side + digit + str(i) in rest]
        for i, n in enumerate(chain):
            align[n] = align[hand]
            if not (source and target) or len(chain) < 2:
                continue
            # Use matching landmarks on both rigs. A terminal edit-bone tail is
            # often synthetic, so use the incoming tangent at the last segment.
            a, b = chain[min(i, len(chain)-2):min(i, len(chain)-2)+2]
            if (rest[b] - rest[a]).length < 1e-7:
                continue
            src = phalanx_frame(REST[b] - REST[a], source)
            dst = phalanx_frame(rest[b] - rest[a], target)
            align[n] = axis @ src @ dst.inverted()
    return "palm" if source and target else "forearm"


def wrist_paths(clip, soles):
    """Apply one rigid coordinate conversion and one common scale to both wrists."""
    data = clip["wrist_targets"]
    if not isinstance(data, dict) or set(data) - {"left", "right"}:
        raise ValueError("wrist_targets must contain left and/or right arrays.")
    if clip["wrist_space"] not in ("root", "world"):
        raise ValueError("wrist_space must be root or world.")
    axis, scale, rest = soles.axis, soles.scale, soles.rest
    origin = rest.get("Root", pelvis(rest) - (axis @ pelvis(REST)) * scale)
    paths = [{} for _ in clip["poses"]]
    for key, rows in data.items():
        if not isinstance(rows, list) or len(rows) != len(paths):
            raise ValueError(f"{key} wrist requires {len(paths)} samples.")
        for i, row in enumerate(rows):
            if (not isinstance(row, list) or len(row) != 4 or
                    not all(isinstance(x, (int, float)) and math.isfinite(x) for x in row) or not 0 <= row[3] <= 1):
                raise ValueError(f"Invalid {key} wrist sample {i}. Expected [x, y, z, weight 0..1].")
            if row[3] == 0:
                continue
            p, q = clip["poses"][i]
            v = xyz(row)
            if clip["wrist_space"] == "root":
                v = p["Root"] + q["Root"] @ v
            elif clip["in_place"] and clip["trajectory"]:
                v -= xyz(clip["trajectory"][i])
            paths[i][key.capitalize()] = {"goal": origin + (axis @ v) * scale, "weight": row[3]}
    return paths


class Transfer:
    """Rest-axis compensation plus analytic two-link correction for each leg."""

    def __init__(self, rig, names, helpers):
        self.names = names
        extra, self.blends, self.followers = extra_joints(rig, names) if helpers else ({}, {}, {})
        self.dest = {**names, **extra}
        inverse = {v: k for k, v in self.dest.items()}
        bones = rig.data.bones
        self.parents = {n: next((inverse[a.name] for a in bones[b].parent_recursive if a.name in inverse), None)
                        for n, b in self.dest.items()}
        self.rest = t = {n: bones[b].head_local.copy() for n, b in self.dest.items()}
        self.bind = {n: bones[b].matrix_local.to_quaternion() for n, b in self.dest.items()}
        self.axis = basis(rig, t)
        self.up = self.axis @ UP
        self.scale = sum(leg_length(t, s) for s in SIDES) / sum(leg_length(REST, s) for s in SIDES)
        if self.scale <= 1e-8:
            raise ValueError("Degenerate leg lengths.")
        self.align = {n: Quaternion() for n in names}
        self.hand_frames = {}
        for s in SIDES:
            for part, child in (("UpperLeg", "LowerLeg"), ("LowerLeg", "Foot"),
                                ("UpperArm", "LowerArm"), ("LowerArm", "Hand")):
                n, k = s + part, s + child
                vec = t[k] - t[n]
                if vec.length < self.scale * .001:
                    raise ValueError(f"Zero-length limb at {n}. Check --mapping.")
                self.align[n] = vec.rotation_difference(self.axis @ (REST[k] - REST[n]))
            self.align[s + "Hand"] = self.align[s + "LowerArm"]
            self.hand_frames[s] = align_hand(s, t, self.axis, self.align)

    def targets(self, p, q, soles, clip, i, fps):
        t, scale = self.rest, self.scale
        # Delta rotations are in armature space, independent of the edit-bone roll.
        rot = {n: self.axis @ q[n] @ self.axis.inverted() @ self.align[n] for n in self.names}
        center = pelvis(t) + (self.axis @ (pelvis(p) - pelvis(REST))) * scale
        pos = {"Hips": center - rot["Hips"] @ (pelvis(t) - t["Hips"])}
        if "Root" in t:
            pos["Root"] = t["Root"] + (self.axis @ (p["Root"] - REST["Root"])) * scale
        drop = 0.
        for side in SIDES:
            thigh, foot = side + "UpperLeg", side + "Foot"
            h = pos["Hips"] + rot["Hips"] @ (t[thigh] - t["Hips"])
            pos[foot] = t[foot] + (self.axis @ (p[foot] - REST[foot])) * scale
            stance = t[foot] - pelvis(t) - (self.axis @ (REST[foot] - pelvis(REST))) * scale
            lateral = q[foot] @ Vector((1, 0, 0))
            yaw = Quaternion(self.up, math.atan2(lateral.y, lateral.x))
            pos[foot] += yaw @ stance - stance
            if soles:
                mask = clip["support"][side]
                blend = contact_blend(mask, i, clip["loop"], fps)
                lift = soles.correct(side, pos[foot], q, rot, mask[i], blend, clip["terrain"], clip["travel"][i])
                if clip["terrain"]:
                    clip.setdefault("_lifts", {}).setdefault(side, []).append(lift)
            v = h - pos[foot]
            z = v.dot(self.up)
            reach = leg_length(t, side)
            if v.length > reach + scale * 1e-5:
                # Lower the pelvis slightly if an ankle exceeds the new leg's reach.
                drop = max(drop, z - math.sqrt(max(0., reach**2 - (v - self.up*z).length_squared)))
        return pos, rot, min(.06 * scale, drop)

    def solve_leg(self, side, pos, rot):
        a, b, c = [side + k for k in ("UpperLeg", "LowerLeg", "Foot")]
        t = self.rest
        hip = pos["Hips"] + rot["Hips"] @ (t[a] - t["Hips"])
        upper = rot[a] @ (t[b] - t[a])
        lower = rot[b] @ (t[c] - t[b])
        v = pos[c] - hip
        if (upper + lower - v).length < self.scale * 1e-5:
            return
        axis = v.normalized()
        d = min(upper.length + lower.length, max(abs(upper.length - lower.length) + 1e-7, v.length))
        along = (upper.length_squared - lower.length_squared + d*d) / (2*d)
        bend = math.sqrt(max(0., upper.length_squared - along**2))
        # Recover the source bend plane from the thigh and shin. The foot goal
        # can move sideways on a wider rig, so project this pole onto the new plane.
        source_axis = (upper + lower).normalized()
        pole = upper - source_axis * upper.dot(source_axis)
        if pole.length < self.scale * 1e-5:
            pole = rot[a] @ self.align[a].inverted() @ self.axis @ FORWARD
        pole = (pole - axis * pole.dot(axis)).normalized()
        knee = axis * along + pole * bend
        rot[a] = upper.rotation_difference(knee) @ rot[a]
        rot[b] = lower.rotation_difference(axis * d - knee) @ rot[b]

    def solve_arm(self, side, head, rot, row, enabled):
        """Transport the authored elbow plane to the target. Leave the wrist orientation intact."""
        shoulder, arm, fore, hand = [side + k for k in ("Shoulder", "UpperArm", "LowerArm", "Hand")]
        t = self.rest
        upper = rot[arm] @ (t[fore] - t[arm])
        lower = rot[fore] @ (t[hand] - t[fore])
        start, wrist = head(arm), head(hand)
        aim = row["blended"] = wrist.lerp(row["goal"], row["weight"])
        if not enabled or (aim - wrist).length < 1e-6 * self.scale:
            return
        reach = upper.length + lower.length
        # Recruit at most 12 degrees of clavicle reach before clamping. The
        # elbow stays slightly bent as the target approaches full extension.
        if shoulder in t and self.parents[arm] == shoulder:
            base = head(shoulder)
            c, v = start - base, aim - base
            d = (aim - start).length
            # A soft maximum on the remaining elbow bend avoids a reversal
            # as the clavicle starts contributing near full arm extension.
            amount = ease((aim-wrist).length/(.016*self.scale))*self.scale
            reserve = .005*amount
            half_width = .029*amount
            x = d-reach+reserve
            correction = (0. if x <= -half_width else x if x >= half_width else
                          (x+half_width)**2/(4.*half_width))
            if correction > self.scale*1.e-6 and c.length * v.length > 1e-10:
                cosine = (c.length_squared + v.length_squared - (d-correction)**2) / (2*c.length*v.length)
                angle = c.angle(v) - math.acos(max(-1., min(1., cosine)))
                angle = min(math.radians(12) * row["weight"], max(0., angle))
                if angle > 0 and c.cross(v).length > 1e-9:
                    rot[shoulder] = Quaternion(c.cross(v).normalized(), angle) @ rot[shoulder]
                    row["clavicle_deg"] = math.degrees(angle)
                    start = head(arm)
        v = aim - start
        old = upper + lower
        axis = v.normalized() if v.length > 1e-8 else old.normalized()
        if old.length < 1e-8:
            old = upper
        source_axis = old.normalized()
        move = source_axis.rotation_difference(axis)
        pole = upper - source_axis * upper.dot(source_axis)
        if pole.length < self.scale * .0001:
            guide = rot[arm] @ self.align[arm].inverted() @ self.axis @ (-FORWARD)
            pole = guide - source_axis * guide.dot(source_axis)
        pole = move @ pole.normalized()
        slack = reach-v.length
        soft = .002*self.scale
        if slack < soft:
            slack = max(0., slack+soft)**2/(4.*soft)
        d = min(reach - 1e-6*self.scale, max(abs(upper.length - lower.length) + .002*self.scale, reach-slack))
        along = (upper.length_squared - lower.length_squared + d*d) / (2*d)
        elbow = axis * along + pole * math.sqrt(max(0., upper.length_squared - along**2))
        rot[arm] = (move @ upper).rotation_difference(elbow) @ move @ rot[arm]
        rot[fore] = (move @ lower).rotation_difference(axis*d - elbow) @ move @ rot[fore]

    def local_channels(self, pos, rot, wrists, hand_ik):
        for key, (a, b, fraction) in self.blends.items():
            rot[key] = rot[a].slerp(rot[b], fraction)

        def head(n):
            if n in ("Root", "Hips"):
                return pos[n]
            parent = self.parents[n]
            return head(parent) + rot[parent] @ (self.rest[n] - self.rest[parent])

        for side, row in wrists.items():
            refine = hand_ik and row.get("palm") and row["weight"] >= .99999
            if refine:
                original = {side+key: rot[side+key] for key in ("Shoulder", "UpperArm", "LowerArm")
                            if side+key in rot}
            self.solve_arm(side, head, rot, row, hand_ik)
            if refine:
                # Forearm influences along a weighted sleeve change the
                # visible palm height once the final elbow plane is known.
                patch = self.contacts.geo.palms[side]
                for _ in range(3):
                    low = patch.lowest(rot, self.up)
                    gap = row["goal"].dot(self.up)+low-row["palm_ground"]
                    if abs(gap) <= .00012*self.scale or abs(gap) > .012*self.scale:
                        break
                    row.setdefault("requested", row["goal"])
                    row["goal"] = row["goal"]-self.up*gap
                    row.pop("clavicle_deg", None)
                    rot.update(original)
                    self.solve_arm(side, head, rot, row, hand_ik)
        for key, driver in self.followers.items():
            rot[key] = rot[driver]
            pos[key] = head(driver) + rot[key] @ (self.rest[key] - self.rest[driver])
        # Unmapped intermediate joints retain identity pose and inherit their
        # nearest mapped ancestor's delta. Auxiliary goals carry position as well.
        values = {}
        for n, parent in self.parents.items():
            inv = rot[parent].inverted() if parent else Quaternion()
            bind = self.bind[n]
            values[n, "rotation_quaternion"] = (bind.inverted() @ inv @ rot[n] @ bind).normalized()
            if n in ("Hips", "Root") or n in self.followers:
                offset = pos[n] - self.rest[n]
                if parent:
                    offset = inv @ (pos[n] - pos[parent]) - (self.rest[n] - self.rest[parent])
                values[n, "location"] = bind.inverted() @ offset
        return values


def bake_action(rig, transfer, name, clip, fps, soles, hand_ik, fit_grip=True):
    samples = [transfer.targets(p, q, soles, clip, i, fps) for i, (p, q) in enumerate(clip["poses"])]
    oppose(transfer.contacts, clip, samples, fps, hand_ik)
    grip(transfer.contacts, clip, samples, fps, hand_ik and fit_grip)
    if soles:
        transfer.contacts.balance(clip, samples, fps, hand_ik)
    curves = {}
    goals = []
    for i, (pos, rot, _drop) in enumerate(samples):
        # A short envelope avoids a sharp knee pop as a leg approaches full reach.
        margin = max(1, round(.045 * fps))
        drop = 0.
        for j in range(-margin, margin + 1) if not soles else ():
            k = (i+j) % clip["last"] if clip["loop"] else min(clip["last"], max(0, i+j))
            drop = max(drop, samples[k][2] * math.cos(j * math.pi / (2 * (margin+1)))**2)
        pos["Hips"] -= transfer.up * drop
        for s in SIDES:
            transfer.solve_leg(s, pos, rot)
        channels = transfer.local_channels(pos, rot, clip["wrists"][i], hand_ik)
        goals.append((pos, rot))
        for key, value in channels.items():
            series = curves.setdefault(key, [])
            if key[1] == "rotation_quaternion" and series and value.dot(series[-1]) < 0:
                value.negate()
            series.append(value)
    clip["angular_motion"] = angular_motion(curves, fps)
    action = bpy.data.actions.new(name)
    slot = action.slots.new("OBJECT", rig.name)
    strip = action.layers.new("Motion").strips.new(type="KEYFRAME")
    bag = strip.channelbags.new(slot)
    linear = bpy.types.Keyframe.bl_rna.properties["interpolation"].enum_items["LINEAR"].value
    for (n, prop), values in curves.items():
        target = transfer.dest[n]
        path = rig.pose.bones[target].path_from_id(prop)
        group = bag.groups.get(target) or bag.groups.new(target)
        for axis in range(len(values[0])):
            curve = bag.fcurves.new(data_path=path, index=axis)
            curve.group = group
            curve.keyframe_points.add(len(values))
            curve.keyframe_points.foreach_set("co", [z for i, v in enumerate(values) for z in (i, v[axis])])
            curve.keyframe_points.foreach_set("interpolation", [linear] * len(values))
            curve.update()
    track = rig.animation_data.nla_tracks.new()
    track.name = action.name
    track.strips.new(action.name, 0, action).action_slot = slot
    track.lock = track.mute = True
    return action, slot, goals


def describe_action(action, clip, fps):
    action.use_fake_user = True
    action.use_frame_range = True
    action.frame_start, action.frame_end = 0, clip["last"]
    action.use_cyclic = clip["loop"] and clip["in_place"]
    action["MF_loop"] = clip["loop"]
    action["MF_in_place"] = clip["in_place"]
    action["MF_fps"] = fps
    labels = {"takeoff": "Absprung", "land": "Landung"}
    for event in clip["events"]:
        if isinstance(event, dict) and "event" in event and "time" in event:
            what = event["event"]
            if what in ("foot_down", "foot_up"):
                if clip["contacts"]:
                    continue
                label = event.get("side", "?")[0].upper() + (" Stand" if what == "foot_down" else " Ende")
            else:
                label = labels.get(what, what)
            action.pose_markers.new(label).frame = round(event["time"] * fps)
    for side, intervals in clip["contacts"].items():
        for start, stop in intervals:
            for t, label in ((start, "Stand"), (stop, "Ende")):
                mark = action.pose_markers.new(side[0].upper() + " " + label)
                mark.frame = round(t * fps)


def activate(rig, action, slot, clip):
    scene = bpy.context.scene
    rig.animation_data.action = action
    rig.animation_data.action_slot = slot
    rig.animation_data.action_blend_type = "REPLACE"
    rig.animation_data.action_influence = 1
    scene.frame_end = max(1, clip["last"] - int(clip["loop"]))
    scene.frame_set(0)


def rotation_error(a, b):
    delta = a.inverted() @ b
    return math.degrees(2 * math.atan2(Vector(delta[1:]).length, abs(delta.w)))


def wrist_metrics(rig, names, rows, unit, stats, frame, contact):
    contacts = {}
    for side, row in rows.items():
        s = stats.setdefault(side.lower(), dict(active_samples=0, locked_samples=0,
                                                  max_clavicle_deg=0.))
        observed = rig.pose.bones[names[side + "Hand"]].head.copy()
        if row.get("transition"):
            s["transition_samples"] = s.get("transition_samples", 0)+1
            continue
        s["active_samples"] += 1
        s["max_clavicle_deg"] = max(s["max_clavicle_deg"], row.get("clavicle_deg", 0.))
        if "blended" in row:
            error = (observed - row["blended"]).length * unit
            s["max_blended_error_mm"] = max(s.get("max_blended_error_mm", 0.), error)
        if row["weight"] >= .999999:
            contacts[side] = (observed, row["goal"])
            error = (observed - row["goal"]).length * unit
            row["locked_error_mm"] = error
            requested = row.get("requested", row["goal"])
            s["max_requested_error_mm"] = max(s.get("max_requested_error_mm", 0.),
                                                (observed-requested).length*unit)
            s["max_adaptation_mm"] = max(s.get("max_adaptation_mm", 0.),
                                         (row["goal"]-requested).length*unit)
            s["locked_samples"] += 1
            if error > s.get("max_locked_error_mm", -1.):
                s["worst_locked_frame"] = frame
            if contact:
                # Compare material hand and forearm axes after removing their
                # rest-pose correction. Edit-bone roll need not be anatomical.
                calibration = contact.tr
                def along(part):
                    bone = side+part
                    delta = rig.pose.bones[names[bone]].matrix.to_quaternion() @ calibration.bind[bone].inverted()
                    return delta @ calibration.align[bone].inverted() @ calibration.up
                bend = math.degrees(along("LowerArm").angle(along("Hand")))
                if bend > s.get("max_wrist_bend_deg", -1.):
                    s["max_wrist_bend_deg"] = bend
                    s["worst_bend_frame"] = frame
            s["max_locked_error_mm"] = max(s.get("max_locked_error_mm", 0.), error)
    if len(contacts) == 2:
        both = stats.setdefault("both", dict(locked_samples=0, max_span_error_mm=0., max_vector_error_mm=0.))
        delta = contacts["Left"][0] - contacts["Right"][0]
        goal = contacts["Left"][1] - contacts["Right"][1]
        both["locked_samples"] += 1
        both["max_span_error_mm"] = max(both["max_span_error_mm"], abs(delta.length - goal.length) * unit)
        both["max_vector_error_mm"] = max(both["max_vector_error_mm"], (delta - goal).length * unit)


class ShoeSurface:
    """Measure foot-weighted vertices after Blender skinning, including subframes."""

    def __init__(self, rig, names, soles):
        import numpy as np
        self.rig, self.up = rig, soles.up
        self.soles = soles
        self.meshes = []
        sets = {}
        for side in SIDES:
            b = rig.data.bones[names[side + "Foot"]]
            sets[side] = {b.name} | {child.name for child in b.children_recursive}
        for obj in bpy.context.view_layer.objects:
            if obj.type != "MESH" or not obj.visible_get() or obj.find_armature() != rig:
                continue
            indices = {}
            for side in SIDES:
                valid = {g.index for g in obj.vertex_groups if g.name in sets[side]}
                if valid:
                    ids = [v.index for v in obj.data.vertices if any(
                        g.group in valid and g.weight > .2 for g in v.groups)]
                    if ids:
                        indices[side] = np.asarray(ids)
            if indices:
                buf = np.empty((len(obj.data.vertices), 3), dtype=np.float32)
                self.meshes.append((obj, indices, buf))
        self.ground = self.lowest(False)
        if set(self.ground) != set(SIDES):
            raise ValueError("--check-mesh requires a visible, foot-weighted mesh for both feet.")

    def lowest(self, evaluated, terrain=None, travel=None):
        import numpy as np
        deps = bpy.context.evaluated_depsgraph_get() if evaluated else None
        inv = self.rig.matrix_world.inverted()
        low = {}
        for obj, indices, buf in self.meshes:
            sample = obj.evaluated_get(deps) if evaluated else obj
            verts = sample.data.vertices
            if len(verts) != len(buf):
                raise ValueError(f"--check-mesh requires stable vertex indices. Check modifiers on {obj.name}.")
            verts.foreach_get("co", buf.ravel())
            m = inv @ sample.matrix_world
            direction = m.to_3x3().transposed() @ self.up
            heights = buf @ tuple(direction) + m.translation.dot(self.up)
            for side, ids in indices.items():
                sample_heights = heights[ids]
                if terrain:
                    points = buf[ids] @ np.asarray(m.to_3x3()).T + np.asarray(m.translation)
                    sample_heights -= ground_cloud(self.soles, terrain, points, travel)
                elif travel is not None:
                    sample_heights += travel.dot(self.up)
                z = float(sample_heights.min())
                if not math.isfinite(z):
                    raise ValueError(f"Invalid surface on {obj.name}")
                low[side] = min(z, low.get(side, z))
        return low


def verify(rig, names, clip, goals, thorough, soles, subdivisions, surface, contact=None):
    scene = bpy.context.scene
    thorough = thorough or bool(clip["wrist_targets"])
    frames = range(clip["last"] + 1) if thorough else [0, clip["last"] // 2, clip["last"]]
    worst = {"ankle_error_mm": 0., "joint_error_mm": 0., "rotation_error_deg": 0.}
    inv_bind = {n: rig.data.bones[b].matrix_local.to_quaternion().inverted() for n, b in names.items()}
    wrists = {}
    unit = soles.metres * 1000
    can_track = not clip["in_place"] or bool(clip["trajectory"])
    anchors = {}
    drift = penetration = count = key_drift = key_pen = 0
    mesh_depth = mesh_gap = 0.
    audit = ContactAudit(contact, clip, surface) if surface and contact else None
    for i in frames:
        scene.frame_set(i)
        goal, rotations = goals[i] if goals else clip["poses"][i]
        for n, b in names.items():
            observed = rig.pose.bones[b].matrix.to_quaternion() @ inv_bind[n]
            angle = rotation_error(rotations[n], observed)
            if not math.isfinite(angle):
                raise ValueError(f"Invalid rotation {n} at frame {i}")
            worst["rotation_error_deg"] = max(worst["rotation_error_deg"], angle)
        for n, target in goal.items():
            if n not in names:
                continue
            error = (rig.pose.bones[names[n]].head - target).length * unit
            key = "ankle_error_mm" if n.endswith("Foot") else "joint_error_mm"
            if not math.isfinite(error):
                raise ValueError(f"Invalid transform {n} at frame {i}")
            worst[key] = max(error, worst[key])
        if not thorough:
            continue
        wrist_metrics(rig, names, clip["wrists"][i], unit, wrists, i, contact)
        for j in range(subdivisions if i < clip["last"] else 1):
            u = j / subdivisions
            if j:
                scene.frame_set(i, subframe=u)
            travel = Vector((0, 0, 0))
            if clip["in_place"] and can_track:
                v = xyz(clip["trajectory"][i])
                if j:
                    v = v.lerp(xyz(clip["trajectory"][i+1]), u)
                travel = (soles.axis @ v) * soles.scale
            low = surface.lowest(True, clip["terrain"], travel) if surface else {}
            if audit and not j:
                audit.sample(i)
            for side in SIDES:
                mask = clip["support"][side]
                active = mask[i] & mask[i+1] if j else mask[i]
                if surface:
                    height = (low[side] - surface.ground[side]) * unit
                    mesh_depth = max(mesh_depth, -height)
                    if mask[i] and (not j or mask[i+1]):
                        mesh_gap = max(mesh_gap, height)
                for marker, point in soles.observed(rig, names, side):
                    neutral = soles.rest[side + "Foot"] + soles.offsets[side][marker]
                    depth = ((neutral-point).dot(soles.up) +
                             ground_point(soles, clip["terrain"], point, travel))*unit
                    penetration = max(penetration, depth)
                    if not j:
                        key_pen = max(key_pen, depth)
                    key = (side, marker)
                    if marker not in active or (side not in soles.pivot and marker == "ball"):
                        anchors.pop(key, None)
                        continue
                    if key in anchors:
                        displacement = point + travel - anchors[key]
                        planar = displacement - soles.up * displacement.dot(soles.up)
                        drift = max(drift, planar.length * unit)
                        if not j:
                            key_drift = max(key_drift, planar.length * unit)
                        count += 1
                    else:
                        anchors[key] = point + travel
    if (worst["joint_error_mm"] > .5 or worst["rotation_error_deg"] > .1
            or (not goals and worst["ankle_error_mm"] > .5)):
        raise ValueError(f"Unexpected joint displacement {worst}. Check the rig or its constraints.")
    if worst["ankle_error_mm"] > 5.:
        print("Motion Forge: ankle target out of reach, inspect legs.", worst)
    data = {"checked_samples": len(frames), **{k: round(v, 5) for k, v in worst.items()}}
    if "balance" in clip:
        data["balance"] = clip["balance"]
    if "angular_motion" in clip:
        data["angular_motion"] = clip["angular_motion"]
    if "opposition" in clip:
        data["opposition"] = clip["opposition"]
    if "grip_fit" in clip:
        data["grip_fit"] = clip["grip_fit"]
    if audit and audit.results:
        data["surfaces"] = audit.results
    if wrists:
        data["wrists"] = {s: {k: round(v, 5) for k, v in row.items()} for s, row in wrists.items()}
        data["wrist_space"] = clip["wrist_space"]
        if any(row.get("max_locked_error_mm", 0) > 1 for row in wrists.values()):
            print(f"Motion Forge: wrist residual exceeds 1 mm in {rig.animation_data.action.name}.",
                  data["wrists"])
    if thorough:
        data.update(contact_comparisons=count, slip_mm=round(drift, 5) if count and can_track else None,
                    penetration_mm=round(penetration, 5), contact_source="markers" if clip["markers"] else "height",
                    key_slip_mm=round(key_drift, 5) if count and can_track else None,
                    key_penetration_mm=round(key_pen, 5), contact_samples=clip["last"]*subdivisions + 1)
        if surface:
            data.update(mesh_penetration_mm=round(mesh_depth, 5), mesh_contact_gap_mm=round(mesh_gap, 5))
    return data


def setup_preview(rig, names, camera, fresh):
    scene = bpy.context.scene
    rest = {n: rig.data.bones[t].head_local.copy() for n, t in names.items()}
    size = rig.matrix_world.to_scale().x * leg_length(rest, "Left") / leg_length(REST, "Left")
    follow = names.get("Root", names["Hips"])
    center = rig.matrix_world @ rig.pose.bones[follow].head
    center.z = (rig.matrix_world @ pelvis(rest)).z
    facing = rig.matrix_world.to_quaternion() @ basis(rig, rest)
    offset = facing @ Vector((.82, -.57, .105)).normalized() * (4.7 * size)
    look = (-offset).to_track_quat("-Z", "Y")
    if fresh:
        scene.render.engine = "BLENDER_WORKBENCH"
        scene.render.resolution_x, scene.render.resolution_y = 1920, 1080
        scene.render.resolution_percentage = 100
        scene.display.shading.color_type = "MATERIAL"
        scene.display.shading.show_cavity = True
        scene.display.shading.cavity_type = "WORLD"
        scene.display.shading.show_specular_highlight = True
        scene.world = scene.world or bpy.data.worlds.new("Studio")
        scene.world.color = (.105, .13, .16)
        scene.display.shading.background_type = "WORLD"
        rig.data.display_type = "STICK"
    add_camera = camera and not scene.camera
    if add_camera:
        data = bpy.data.cameras.new("MF • Verfolgung")
        cam = bpy.data.objects.new(data.name, data)
        scene.collection.objects.link(cam)
        cam.location = offset + Vector((0, 0, center.z))
        cam.rotation_euler = look.to_euler()
        data.type = "ORTHO"
        data.ortho_scale = 4.7 * size
        data.clip_start, data.clip_end = .01 * size, 100 * size
        follow_xy = cam.constraints.new("COPY_LOCATION")
        follow_xy.target, follow_xy.subtarget = rig, follow
        follow_xy.use_z, follow_xy.use_offset = False, True
        scene.camera = cam
    for area in bpy.context.screen.areas:
        if area.type == "VIEW_3D":
            space = area.spaces.active
            space.shading.color_type = "MATERIAL"
            space.overlay.show_bones = False
            space.overlay.show_extras = False
            space.overlay.show_outline_selected = False
            space.region_3d.view_distance = 3.8 * size
            space.region_3d.view_location = center
            space.region_3d.view_rotation = look
            if add_camera:
                space.region_3d.view_perspective = "CAMERA"
                space.region_3d.view_camera_zoom = 18
        if area.type == "DOPESHEET_EDITOR":
            area.ui_type = "DOPESHEET"
            area.spaces.active.mode = "ACTION"
            area.spaces.active.show_pose_markers = True
    scene.frame_set(0)


def world_samples(rig, names, clips, actions, thorough):
    """Track joint heads and world-space rotations relative to each bind pose."""
    scene = bpy.context.scene
    result = {}
    for name, clip in clips.items():
        activate(rig, *actions[name], clip)
        frames = range(clip["last"] + 1) if thorough else [0, clip["last"] // 2, clip["last"]]
        for i in frames:
            scene.frame_set(i)
            world = rig.matrix_world
            q = world.to_quaternion()
            pose = {}
            for n, target in names.items():
                pb = rig.pose.bones[target]
                p = (world @ pb.head) * scene.unit_settings.scale_length
                rot = (q @ pb.matrix.to_quaternion()) @ (q @ pb.bone.matrix_local.to_quaternion()).inverted()
                pose[n] = (p, rot)
            result[name, i] = pose
    return result


def export_game(args, rig, names, clips, fps, actions):
    """Only modify the transient scene after the editable .blend has been saved."""
    expected = world_samples(rig, names, clips, actions, bool(args.report))
    rig.animation_data.action = None
    generated = {a for a, _ in actions.values()}
    tracks = rig.animation_data.nla_tracks
    for track in list(tracks):
        if len(track.strips) != 1 or track.strips[0].action not in generated:
            tracks.remove(track)
    for name, (action, _) in actions.items():
        old = bpy.data.actions.get(name)
        if old and old != action:
            old.name = "Original " + name
        action.name = name
    bpy.ops.object.select_all(action="DESELECT")
    rig.select_set(True)
    meshes = [obj for obj in bpy.context.view_layer.objects
              if obj.type == "MESH" and obj.find_armature() == rig and obj.visible_get()]
    if not meshes:
        raise ValueError("--export-glb needs a visible, skinned mesh bound to the target armature.")
    for mesh in meshes:
        mesh.select_set(True)
        mesh.animation_data_clear()
        if mesh.data.shape_keys:
            mesh.data.shape_keys.animation_data_clear()
    # Blender's glTF exporter encodes Blender units. Preserve the project's physical size.
    unit = bpy.context.scene.unit_settings.scale_length
    if abs(unit - 1) > 1e-7:
        roots = set()
        for obj in [rig, *meshes]:
            while obj.parent:
                obj = obj.parent
            roots.add(obj)
        for obj in roots:
            obj.matrix_world = Matrix.Scale(unit, 4) @ obj.matrix_world
        bpy.context.scene.unit_settings.scale_length = 1
        bpy.context.view_layer.update()
    output = args.export_glb.resolve()
    output.parent.mkdir(exist_ok=True, parents=True)
    with TemporaryDirectory(dir=output.parent, prefix=".mf-") as directory:
        path = Path(directory) / output.name
        bpy.ops.export_scene.gltf(
            filepath=str(path), export_format="GLB", use_selection=True,
            export_animation_mode="ACTIONS", export_anim_single_armature=False,
            export_animations=True, export_force_sampling=True, export_frame_step=1,
            export_frame_range=False, export_reset_pose_bones=True, export_current_frame=False,
            export_optimize_animation_size=False, export_optimize_animation_keep_anim_armature=False,
            export_all_influences=True)
        doc, _ = read_glb(path)
        if not doc.get("skins") or sorted(a["name"] for a in doc.get("animations", ())) != sorted(clips):
            raise ValueError("GLB export lost a skin or has an unexpected action set.")
        if any(c["target"]["path"] == "scale" for a in doc["animations"] for c in a["channels"]):
            raise ValueError("Unexpected scale animation. Check object scale and constraints.")
        imported = import_rig(path, fps, None)
        takes = {t.name: (t.strips[0].action, t.strips[0].action_slot)
                 for t in imported.animation_data.nla_tracks if t.strips}
        actual = world_samples(imported, names, clips, takes, bool(args.report))
        distance = angle = 0.
        for frame, joints in expected.items():
            for n, (p, q) in joints.items():
                p2, q2 = actual[frame][n]
                distance = max(distance, (p - p2).length * 1000)
                angle = max(angle, rotation_error(q, q2))
        if distance > .5 or angle > .1:
            raise ValueError(f"GLB reimport mismatch {distance:.3f} mm, {angle:.4f} degrees.")
        path.replace(output)
    print(f"Motion Forge: reimport verified {distance:.5f} mm, {angle:.5f} deg. Saved {output}")
    return {"samples": len(actual), "max_joint_error_mm": round(distance, 5),
            "max_rotation_error_deg": round(angle, 5)}


def configure_target(args, rig, names, report):
    report["disconnected_for_translation"] = prepare_target(rig, names)
    transfer = Transfer(rig, names, not args.no_helpers)
    report["hand_frames"] = transfer.hand_frames
    report["auxiliary"] = {k: v for k, v in transfer.dest.items() if k not in names}
    report["translation_scale_local"] = transfer.scale
    soles = Soles(rig, names, transfer.axis, transfer.scale, args.feet, estimate=True)
    canonical = transfer.axis @ GLTF_TO_BLENDER
    inverse = canonical.inverted()
    report["rest_m"] = {
        n: list((inverse @ (transfer.rest[n]-soles.origin))*soles.metres) for n in names
    }
    report["hand_alignment_xyzw"] = {}
    for side in SIDES:
        bone = side+"Hand"
        align = (inverse @ transfer.align[bone] @ canonical).normalized()
        report["hand_alignment_xyzw"][bone] = [align.x, align.y, align.z, align.w]
    return transfer, soles


def inspect_target(args):
    """Run the same FK and fitting checks on a disposable, unanimated copy."""
    rig = import_rig(args.source, 60, args.armature)
    issues = []
    names = resolve_names(rig, args.mapping, JOINTS, issues)
    unit = bpy.context.scene.unit_settings.scale_length

    def location(point):
        return [round(x * unit, 7) for x in rig.matrix_world @ point]

    report = {
        "schema": "motion-forge-rig-v1", "armature": rig.name,
        "mapping": {n: names.get(n) for n in JOINTS},
        "issues": issues, "finger_joints": len(FINGERS.intersection(names)),
        "bones": [
            {"name": b.name, "parent": b.parent.name if b.parent else None,
             "head_world_m": location(b.head_local), "tail_world_m": location(b.tail_local),
             "deform": b.use_deform, "connected": b.use_connect,
             "constraints": [c.name for c in rig.pose.bones[b.name].constraints if not c.mute]}
            for b in rig.data.bones],
    }
    if not issues:
        try:
            _, soles = configure_target(args, rig, names, report)
            report["world_scale"] = soles.scale * soles.metres
            report["foot_profile"] = soles.profile
        except ValueError as exc:
            issues.append(str(exc))
    report["fk_checks_passed"] = not issues
    args.output.parent.mkdir(exist_ok=True, parents=True)
    args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False), encoding="utf-8")
    for issue in issues:
        print(f"Motion Forge: {issue}")
    print(f"Motion Forge: {len(names)} joints mapped. Issues: {len(issues)}. Saved {args.output}")


def main():
    args = arguments()
    if args.inspect:
        inspect_target(args)
        return
    clips, fps = read_source(args)
    active = args.active or next(iter(clips))
    rig = import_rig(args.target or args.source, fps, args.armature)
    source_joints = clips[active]["source_joints"]
    names = resolve_names(rig, args.mapping, source_joints) if args.target else {n: n for n in source_joints}
    report = {"fps": fps, "armature": rig.name, "active": active, "mapping": names, "clips": {}}
    report["finger_joints"] = len(FINGERS.intersection(names))
    if args.target:
        transfer, soles = configure_target(args, rig, names, report)
        transfer.contacts = ContactSolver(rig, transfer, soles, args.source)
        report["surface_prediction"] = transfer.contacts.geo.info
    else:
        soles = Soles(rig, names, Quaternion(), 1.)
        imported = {t.name: (t.strips[0].action, t.strips[0].action_slot)
                    for t in rig.animation_data.nla_tracks if t.strips}
    report["foot_profile"] = soles.profile
    report["foot_lock"] = (not args.no_foot_lock) if args.target else None
    report["hand_ik"] = (not args.no_hand_ik) if args.target else None
    report["world_scale"] = soles.scale * soles.metres
    report["contact_samples_per_interval"] = args.subframes
    report["contact_limit_mm"] = args.contact_limit_mm
    report["grip_fit_enabled"] = bool(args.target and not args.no_hand_ik and not args.no_grip_fit)
    review = []
    surface = ShoeSurface(rig, names, soles) if args.check_mesh else None
    actions = {}
    for name, clip in clips.items():
        clip["poses"] = [sample_pose(clip, i) for i in range(clip["last"] + 1)]
        clip["support"] = contact_masks(clip, clip["poses"], fps)
        clip["travel"] = ([(soles.axis @ xyz(v))*soles.scale for v in clip["trajectory"]]
                          if clip["in_place"] and clip["trajectory"]
                          else [Vector()]*(clip["last"]+1))
        clip["wrists"] = wrist_paths(clip, soles)
        if args.target:
            action, slot, goals = bake_action(rig, transfer, name, clip, fps,
                                              None if args.no_foot_lock else soles, not args.no_hand_ik,
                                              not args.no_grip_fit)
        else:
            action, slot = imported[name]
            goals = None
        actions[name] = (action, slot)
        describe_action(action, clip, fps)
        activate(rig, action, slot, clip)
        stats = verify(rig, transfer.dest if args.target else names, clip, goals, bool(args.report),
                       soles, args.subframes, surface, transfer.contacts if args.target else None)
        if args.report and assess(stats, args.contact_limit_mm):
            review.append(name)
            print(f"Motion Forge: review {name}: {stats['contact_issues']}")
        del clip["poses"], clip["wrists"], clip["travel"]
        report["clips"][name] = dict(action=action.name, end=clip["last"], **stats)
    report["contact_review"] = review
    activate(rig, *actions[active], clips[active])
    target_format = args.target.suffix.lower() if args.target else None
    axes = None
    if target_format == ".fbx":
        from to_fbx import source_axes
        axes = source_axes(args.target)
    rig["MF_export"] = json.dumps({
        "version": 1, "fps": fps, "mapping": names, "world_scale": soles.scale * soles.metres,
        "target_format": target_format, "fbx_axes": axes,
        "actions": {n: a.name for n, (a, _) in actions.items()},
        "clips": {n: {key: c[key] for key in ("loop", "in_place", "events", "contacts", "markers", "trajectory",
                                              "grip_fit", "terrain") if key in c}
                  for n, c in clips.items()},
    }, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    if any(not t.mute for t in rig.animation_data.nla_tracks):
        raise ValueError("An NLA stack would affect the active pose.")
    setup_preview(rig, names, not args.no_camera, not args.target or args.target.suffix.lower() != ".blend")
    args.output.parent.mkdir(exist_ok=True, parents=True)
    # This is an isolated background run. Avoid a thumbnail write in the user profile.
    bpy.context.preferences.filepaths.file_preview_type = "NONE"
    bpy.context.preferences.filepaths.save_version = 0
    if "FINISHED" not in bpy.ops.wm.save_as_mainfile(filepath=str(args.output.resolve()), compress=True):
        raise RuntimeError(f"Failed to write {args.output}")
    if args.export_glb:
        report["reimport"] = export_game(args, rig, transfer.dest if args.target else names, clips, fps, actions)
    if args.report:
        args.report.parent.mkdir(exist_ok=True, parents=True)
        args.report.write_text(json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False), encoding="utf-8")
    if args.strict_contacts and review:
        raise ValueError(f"Unresolved contacts in {', '.join(review)}. See {args.report}.")
    print(f"Motion Forge: {len(clips)} actions at {fps} fps, active {active}. Saved {args.output}")


if __name__ == "__main__":
    main()
