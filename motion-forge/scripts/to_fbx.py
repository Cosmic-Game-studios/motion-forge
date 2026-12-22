"""Export an Aero GLB or a Motion Forge .blend as one FBX per take in Blender 5.2.

All files are checked by importing them into a fresh scene. When a mesh is
included, every animation is evaluated on the separately reimported mesh rig.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path
import re
import sys
import tempfile

import bpy
from bpy_extras.io_utils import axis_conversion
from io_scene_fbx import parse_fbx
from io_scene_fbx.fbx_utils import RIGHT_HAND_AXES
from mathutils import Matrix, Vector, Quaternion
import numpy as np

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from glb_io import read_glb
from kinematics import BIND, BODY_JOINTS, JOINTS, PARENT, Sample


PROFILES = {
    # Blender treats +Y as forward for axis conversion. Aero actually faces -Y.
    # The bone axes make Root's rest rotation identity in both files.
    "unreal": dict(unit_m=.01, forward="-X", up="Z", primary="Z", secondary="Y"),
    "unity": dict(unit_m=1., forward="-Z", up="Y", primary="Y", secondary="X"),
}
MODEL = "SK_Aero.fbx"


def import_target_fbx(path):
    """Keep Autodesk eRoot skeleton nodes as bones during a model import.

    Blender 5.2's Python importer treats an FBX Model of type Root as the
    armature object. UE exports a real skeleton bone with this type. Match
    both its model and its attached skeleton attribute, leaving Null nodes
    and ordinary Armature objects alone. Only the in-memory parse is changed.
    """
    parse = parse_fbx.parse

    def preserve_roots(*args, **kwargs):
        data, version = parse(*args, **kwargs)
        objects = next((e.elems for e in data.elems if e.id == b"Objects"), ())
        links = next((e.elems for e in data.elems if e.id == b"Connections"), ())
        attrs = {e.props[0] for e in objects if e.id == b"NodeAttribute"
                 and len(e.props) >= 3 and e.props[2] == b"Root"}
        if attrs:
            models = {e.props[2] for e in links if len(e.props) >= 3
                      and e.props[0] == b"OO" and e.props[1] in attrs}
            for e in objects:
                if (e.id == b"Model" and len(e.props) >= 3
                        and e.props[0] in models and e.props[2] == b"Root"):
                    e.props[2] = b"LimbNode"
        return data, version

    parse_fbx.parse = preserve_roots
    try:
        return bpy.ops.import_scene.fbx(filepath=str(Path(path).resolve()), use_anim=False,
                                        use_image_search=False, automatic_bone_orientation=False)
    finally:
        parse_fbx.parse = parse


def source_axes(path):
    """Keep the original FBX coordinate system when reusing an existing rig."""
    data, _version = parse_fbx.parse(str(Path(path).resolve()))
    try:
        settings = next(e for e in data.elems if e.id == b"GlobalSettings")
        props = next(e for e in settings.elems if e.id == b"Properties70")
        # UE 5.9 includes empty property records alongside the axis metadata.
        values = {e.props[0]: e.props[4] for e in props.elems if len(e.props) >= 5}
        axes = tuple((values[axis], values[axis + b"Sign"])
                     for axis in (b"UpAxis", b"FrontAxis", b"CoordAxis"))
    except (StopIteration, KeyError, IndexError):
        return None
    for (up, forward), directions in RIGHT_HAND_AXES.items():
        if directions == axes:
            unit = float(values.get(b"UnitScaleFactor", 1.)) / 100
            check(math.isfinite(unit) and unit > 0, "Invalid source FBX units.")
            return dict(forward=forward, up=up, unit_m=unit)
    return None


def parse_args():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("source", type=Path, help="Aero GLB or .blend created by to_blender.py")
    p.add_argument("output", type=Path, help="Destination directory")
    p.add_argument("--profile", choices=PROFILES, default="unreal")
    p.add_argument("--metadata", type=Path, help="Sidecar, defaults to <source>.json")
    p.add_argument("--clips", nargs="+", help="Only these animation names, e.g. AN_Run AN_Walk")
    p.add_argument("--with-model", action="store_true", help="Also export the skinned mesh from a .blend")
    p.add_argument("--verify-target", type=Path,
                   help="Also evaluate every take on a fresh import of the original target .fbx")
    p.add_argument("--armature", help="Rig name if the .blend contains multiple Motion Forge rigs")
    p.add_argument("--deform-only", action="store_true", help="Only deform bones and their ancestors in .blend")
    p.add_argument("--force-profile", action="store_true",
                   help="Realign a retargeted FBX to the profile axes and units for a new skeleton")
    p.add_argument("--overwrite", "--replace", action="store_true",
                   help="Replace same-named results after verification")
    args = p.parse_args(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else [])
    if not bpy.app.background or bpy.data.filepath:
        p.error("Start a separate Blender process with --background --factory-startup.")
    if args.source.suffix.lower() not in (".glb", ".blend") or not args.source.is_file():
        p.error("Supply an existing Motion Forge .glb or .blend.")
    args.source = args.source.resolve()
    args.custom = args.source.suffix.lower() == ".blend"
    if args.custom and args.metadata:
        p.error("The .blend already contains its own data. Omit --metadata.")
    if not args.custom and (args.armature or args.deform_only or args.force_profile or args.verify_target):
        p.error("Rig options apply only to .blend files.")
    if args.verify_target:
        if args.verify_target.suffix.lower() != ".fbx" or not args.verify_target.is_file():
            p.error("--verify-target requires the original target .fbx")
        args.verify_target = args.verify_target.resolve()
    if not args.custom and not args.metadata and args.source.with_suffix(".json").is_file():
        args.metadata = args.source.with_suffix(".json")
    if args.metadata:
        args.metadata = args.metadata.resolve(strict=True)
    args.output = args.output.resolve()
    return args


def check(condition, message):
    if not condition:
        raise ValueError(message)


def read_source(args):
    doc, read = read_glb(args.source)
    joints = [doc["nodes"][i]["name"] for i in doc["skins"][0]["joints"]]
    check(joints in (BODY_JOINTS, JOINTS),
          "This exporter expects the original Motion Forge skeleton.")
    info = {}
    if args.metadata:
        data = json.loads(args.metadata.read_text(encoding="utf-8-sig"))
        digest = data.get("glb_sha256")
        check(not digest or digest == hashlib.sha256(args.source.read_bytes()).hexdigest(),
              "The supplied JSON does not belong to this GLB.")
        info = {clip["name"]: clip for clip in data["clips"]}
    clips, names, rates = {}, set(), set()
    for animation in doc["animations"]:
        name = animation["name"]
        check(re.fullmatch(r"AN_[A-Za-z0-9_-]{1,55}", name) and name.casefold() not in names,
              f"Invalid or duplicate FBX clip name {name!r}")
        names.add(name.casefold())
        if args.clips and name not in args.clips:
            continue
        samplers = animation["samplers"]
        times = read(samplers[0]["input"])
        last = len(times) - 1
        check(last > 0 and times[-1][0] > 0, f"{name} has no duration.")
        fps = round(last / times[-1][0])
        check(fps > 0 and all(abs(t[0] * fps - i) < .001 for i, t in enumerate(times)),
              f"{name} must be uniformly sampled from zero.")
        rates.add(fps)
        channels = {}
        for ch in animation["channels"]:
            sampler = samplers[ch["sampler"]]
            values = read(sampler["output"])
            check(sampler["input"] == samplers[0]["input"] and len(values) == len(times)
                  and sampler.get("interpolation", "LINEAR") == "LINEAR",
                  f"{name} requires one set of synchronously baked samples.")
            target = ch["target"]
            channels[doc["nodes"][target["node"]]["name"], target["path"]] = values
        if joints == BODY_JOINTS:
            for n in JOINTS[len(BODY_JOINTS):]:
                channels[n, "rotation"] = [(0., 0., 0., 1.)] * len(times)
        extra, side = animation.get("extras", {}), info.get(name, {})
        loop = extra.get("loop", False)
        in_place = extra.get("inPlace", False)
        if args.metadata:
            check(side and abs(side["duration"] * fps - last) < .05
                  and side.get("in_place", in_place) == in_place and side.get("loop", loop) == loop,
                  f"Sidecar does not match {name}.")
        notes = dict(file=name + ".fbx", loop=loop, in_place=in_place, samples=last + 1,
                     duration_s=last / fps, events=extra.get("events", []))
        for key in ("label", "contacts", "markers"):
            if key in side:
                notes[key] = side[key]
        if in_place and "trajectory" in side:
            notes["trajectory_glTF_m"] = side["trajectory"]
        clips[name] = (channels, notes)
    if args.clips:
        missing = set(args.clips) - clips.keys()
        check(not missing, f"Unknown clips {sorted(missing)}")
    check(len(rates) == 1, "Expected one common sampling rate and at least one clip.")
    ctx = dict(parents={n: PARENT[n] for n in joints}, rest={n: xyz(BIND[n]) for n in joints},
               root="Root", mapping={n: n for n in joints})
    return clips, rates.pop(), ctx


def xyz(v):
    """Motion Forge metres to Blender metres."""
    return Vector((v[0], -v[2], v[1]))


def source_pose(ch, i):
    f = Sample(ch["Root", "translation"][i], ch["Hips", "translation"][i],
               {n: ch[n, "rotation"][i] for n in JOINTS})
    p, q = f.fk()
    return ({n: xyz(v) for n, v in p.items()},
            {n: Quaternion((w, x, -z, y)).normalized() for n, (x, y, z, w) in q.items()})


def read_target(args, profile):
    """Load only the explicit Motion Forge action set, even in a busy user scene."""
    bpy.ops.wm.open_mainfile(filepath=str(args.source), load_ui=False, use_scripts=False)
    scene = bpy.context.scene
    rigs = [ob for ob in bpy.context.view_layer.objects if ob.type == "ARMATURE" and "MF_export" in ob
            and (not args.armature or ob.name == args.armature)]
    check(len(rigs) == 1, "Use a .blend generated by to_blender.py. Select one rig with --armature.")
    rig = rigs[0]
    info = json.loads(rig["MF_export"])
    check(info["version"] == 1, "Unsupported Motion Forge rig metadata")
    fps = info["fps"]
    check(abs(scene.render.fps / scene.render.fps_base - fps) < .001, "Scene rate differs from the bake.")
    axes = info.get("fbx_axes") if not args.force_profile else None
    if axes:
        check((axes["up"], axes["forward"]) in RIGHT_HAND_AXES, "Invalid source FBX axes.")
        profile.update(forward=axes["forward"], up=axes["up"])
        if "unit_m" in axes:
            unit = float(axes["unit_m"])
            check(math.isfinite(unit) and unit > 0, "Invalid FBX unit in rig metadata.")
            profile["unit_m"] = round(unit, 8) if unit >= .0001 else unit
    profile.update(custom=True, deform_only=args.deform_only, primary="Y", secondary="X",
                   preserve_fbx=bool(axes))

    scale = rig.matrix_world.to_scale()
    check(min(scale) > 0 and max(scale) / min(scale) < 1.0001 and rig.matrix_world.determinant() > 0,
          "Use a positive, uniform armature scale.")
    metres = scale.x * scene.unit_settings.scale_length
    if axes:
        rotation = rig.matrix_world.to_quaternion()
    else:
        # Match the character frame used by the retargeter, including Y-up rigs.
        from to_blender import basis
        mapped = {k: rig.data.bones[n].head_local.copy() for k, n in info["mapping"].items()}
        rotation = basis(rig, mapped).inverted()
    bones = set()
    for b in rig.data.bones:
        if not args.deform_only or b.use_deform:
            bones.update([b, *b.parent_recursive])
    parents = {b.name: b.parent.name if b.parent else None for b in rig.data.bones if b in bones}
    roots = [n for n, p in parents.items() if not p]
    check(len(roots) == 1, f"Expected one skeletal root, got {roots}. Check --deform-only or the rig.")
    check(len({n.casefold() for n in parents}) == len(parents), "Bone names differ only by case.")
    rest = {n: (rotation @ rig.data.bones[n].head_local) * metres for n in parents}
    clips, actions, seen = {}, {}, set()
    for name, action_name in info["actions"].items():
        check(re.fullmatch(r"AN_[A-Za-z0-9_-]{1,55}", name) and name.casefold() not in seen,
              f"Invalid or duplicate FBX clip name {name!r}")
        seen.add(name.casefold())
        if args.clips and name not in args.clips:
            continue
        action = bpy.data.actions.get(action_name)
        check(action and len(action.slots) == 1, f"Missing or ambiguous action {action_name!r}")
        first, end = action.frame_range
        check(abs(first) < .001 and end >= 1 and abs(end - round(end)) < .001,
              f"Expected the Motion Forge bake starting at frame 0 for {name}.")
        frame_count = round(end) + 1
        side = info["clips"][name]
        notes = dict(file=name + ".fbx", samples=frame_count, duration_s=round(end) / fps)
        for key in ("label", "loop", "in_place", "events", "contacts", "markers"):
            if key in side:
                notes[key] = side[key]
        if side.get("in_place") and side.get("trajectory"):
            notes["trajectory_glTF_m"] = [[x * info["world_scale"] for x in v] for v in side["trajectory"]]
        clips[name] = (np.empty((frame_count, len(parents), 7), dtype=np.float32), notes)
        actions[name] = (action, action.slots[0])
    missing = set(args.clips or []) - clips.keys()
    check(clips and not missing, f"No matching clips or unknown names {sorted(missing)}")
    context = dict(rig=rig, rig_name=rig.name, metres=metres, rotation=rotation, actions=actions,
                   parents=parents, rest=rest, root=roots[0], mapping=info["mapping"])
    moving = {fc.data_path for a, slot in actions.values()
              for fc in a.layers[0].strips[0].channelbag(slot).fcurves if fc.data_path.endswith(".location")}
    context["translated"] = {b.name for b in rig.pose.bones if not b.bone.use_connect and
                             b.path_from_id("location") in moving}
    return clips, fps, context


def record_target(ctx, clips):
    """Record the evaluated input before touching the units or axes of the export copy."""
    rig, metres, rot = ctx["rig"], ctx["metres"], ctx["rotation"]
    scene, ad = bpy.context.scene, rig.animation_data
    ad.use_nla = False
    ad.action_blend_type = "REPLACE"
    ad.action_influence = 1.
    ctx["bind_axes"] = {n: rot @ rig.data.bones[n].matrix_local.to_quaternion() for n in ctx["parents"]}
    joints = [(rig.pose.bones[n], q.inverted()) for n, q in ctx["bind_axes"].items()]
    for name, (poses, _) in clips.items():
        ad.action, ad.action_slot = ctx["actions"][name]
        for i in range(len(poses)):
            scene.frame_set(i)
            for j, (b, inv) in enumerate(joints):
                position = (rot @ b.head) * metres
                rotation = rot @ b.matrix.to_quaternion() @ inv
                poses[i, j] = (*position, *rotation)
        check(np.isfinite(poses).all(), f"Non-finite pose in {name}")
    ad.action = None


def bake_target(stage, profile, clips, ctx, include_model):
    record_target(ctx, clips)
    scene, source = bpy.context.scene, ctx["rig"]
    components = [o for o in bpy.context.view_layer.objects if o.type == "MESH" and
                  o.visible_get() and o.find_armature() == source] if include_model else []
    check(components or not include_model, "--with-model needs a visible skinned mesh.")
    # Export an isolated FK copy. No scene objects or original actions are saved.
    bpy.ops.object.select_all(action="DESELECT")
    scene.unit_settings.system = "METRIC"
    scene.unit_settings.scale_length = unit = profile["unit_m"]
    scene.frame_start = 0
    scene.use_preview_range = False
    source_name = source.name
    source.name = "MF_InputRig"
    wrapper = source_name if profile["preserve_fbx"] else "Armature"
    old = bpy.data.objects.get(wrapper)
    if old:
        old.name = "MF_OtherRig"
    rig = bpy.data.objects.new(wrapper, source.data.copy())
    scene.collection.objects.link(rig)
    basis = axis_conversion(to_forward=profile["forward"], to_up=profile["up"]).to_4x4()
    factor = ctx["metres"] / unit
    rotation = ctx["rotation"].to_matrix().to_4x4()
    if profile["preserve_fbx"]:
        # A take for an existing FBX must keep its bone-local distance units.
        # Preserve any uniform scale on the wrapper object, not on the bones.
        transform = Matrix.Identity(4)
        rig.matrix_world = rotation @ Matrix.Scale(factor, 4)
        factor = 1.
    else:
        transform = basis @ rotation @ Matrix.Scale(factor, 4)
        rig.matrix_world = basis.inverted()
    rig.data.transform(transform)
    rig.data.pose_position = "REST"
    bpy.context.view_layer.update()
    for b in rig.pose.bones:
        b.rotation_mode = "QUATERNION"
    rig.select_set(True)
    bpy.context.view_layer.objects.active = rig
    bpy.context.view_layer.update()
    meshes, stats, skins = [], {}, {}
    for index, obj in enumerate(components):
        check(all(m.type == "ARMATURE" or not m.show_viewport for m in obj.modifiers),
              f"Bake extra mesh modifiers on a copy of {obj.name} or omit --with-model.")
        relative = source.matrix_world.inverted() @ obj.matrix_world
        clone = obj.copy()
        clone.data = obj.data.copy()
        clone.name = f"SK_Target_{index:03}"
        clone.animation_data_clear()
        clone.constraints.clear()
        clone.modifiers.clear()
        clone.parent = rig
        clone.matrix_parent_inverse = Matrix.Identity(4)
        clone.matrix_basis = Matrix.Identity(4)
        clone.data.transform(transform @ relative, shape_keys=True)
        if clone.data.shape_keys:
            clone.data.shape_keys.animation_data_clear()
            for key in clone.data.shape_keys.key_blocks:
                key.value = 0.
        clone.modifiers.new("Skin", "ARMATURE").object = rig
        scene.collection.objects.link(clone)
        clone.hide_select = False
        clone.select_set(True)
        meshes.append(clone)
    report = None
    if meshes:
        scene.frame_set(0)
        for mesh in meshes:
            stats[mesh.name], skins[mesh.name] = audit_mesh(mesh, rig, True, unit)
        heights = np.concatenate([skin[0][:, 2] for skin in skins.values()])
        report = dict(file="SK_Target.fbx", meshes=stats, height_m=round(float(np.ptp(heights)), 6))
        export_file(stage / report["file"], profile, False)
    bake_actions(rig, ctx["actions"], stage, profile, clips, factor)
    return report, skins


def one(objects, kind):
    matches = [o for o in objects if o.type == kind]
    check(len(matches) == 1, f"Expected exactly one {kind}, found {len(matches)}")
    return matches[0]


def angular_error(reference, observed):
    err = reference.rotation_difference(observed)
    return math.degrees(2 * math.atan2(math.hypot(err.x, err.y, err.z), abs(err.w)))


def check_rig(rig, ctx):
    hierarchy = {b.name: b.parent.name if b.parent else None for b in rig.data.bones}
    check(hierarchy == ctx["parents"], "Unexpected joint hierarchy, renamed bones or extra leaf bones")
    error = max((rig.matrix_world @ b.head_local - ctx["rest"][b.name]).length
                for b in rig.data.bones)
    check(error < .0001, f"Bind pose deviates by {error * 1000:.5f} mm")
    stats = dict(bind_error_mm=round(error * 1000, 6))
    if "bind_axes" in ctx:
        # A static helper can be rolled about its own axis without moving its
        # head. Check the original rest axes as well as all animated deltas.
        angle, name = max((angular_error(ctx["bind_axes"][b.name],
                                        (rig.matrix_world @ b.matrix_local).to_quaternion()), b.name)
                          for b in rig.data.bones)
        check(angle < .05, f"Bind axes of {name} deviate by {angle:.5f} degrees")
        stats.update(bind_rotation_deg=round(angle, 6))
    return stats


def coords(obj):
    values = np.empty((len(obj.data.vertices), 3), dtype=np.float32)
    obj.data.vertices.foreach_get("co", values.ravel())
    m = np.asarray(obj.matrix_world)
    return values @ m[:3, :3].T + m[:3, 3]


def uv_area(x):
    a, b = x[:, 1] - x[:, 0], x[:, 2] - x[:, 0]
    return .5 * (a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0])


def uv_faces(data):
    check(data.uv_layers.active, "Aero UVs are missing")
    values = np.empty((len(data.loops), 2), dtype=np.float32)
    data.uv_layers.active.uv.foreach_get("vector", values.ravel())
    return values.reshape(-1, 3, 2)


def protect_small_uvs(uv):
    """Keep thin glove, sole and lace faces valid even with half-precision UVs."""
    points, indices = np.unique(uv.reshape(-1, 2), axis=0, return_inverse=True)
    corners = indices.reshape(-1, 3)
    quantized = points.astype(np.float16).astype(np.float64)
    for _ in range(4):
        broken = np.flatnonzero(uv_area(quantized[corners]) <= 0)
        if not len(broken):
            break
        for t in broken:
            best = None
            for k in corners[t]:
                adjacent = corners[np.where(corners == k)[0]]
                old = quantized[k].copy()
                before = np.count_nonzero(uv_area(quantized[adjacent]) <= 0)
                if not before:
                    continue
                # Move all corners at one shared UV together by one representable
                # step. Keep the candidate closest to the original coordinates.
                for dx in (-1, 0, 1):
                    for dy in (-1, 0, 1):
                        toward = (old + (dx, dy)).astype(np.float16)
                        v = np.nextafter(old.astype(np.float16), toward).astype(np.float64)
                        if min(v) <= 0 or max(v) >= 1:
                            continue
                        quantized[k] = v
                        after = np.count_nonzero(uv_area(quantized[adjacent]) <= 0)
                        cost = (after - before, np.linalg.norm(v - points[k]))
                        if after < before and (best is None or cost < best[0]):
                            test = points[adjacent].copy()
                            test[adjacent == k] = v
                            if np.all(uv_area(test) > 0):
                                best = cost, k, v
                quantized[k] = old
            if best:
                _, k, v = best
                points[k] = quantized[k] = v
    return points[corners]


def add_aero_uv(mesh):
    """Project connected panels along their best axis, then pack the real outlines."""
    data = mesh.data
    if data.uv_layers:
        return
    points = coords(mesh)
    indices = np.empty(len(data.loops), dtype=np.int32)
    data.loops.foreach_get("vertex_index", indices)
    faces = points[indices].reshape(-1, 3, 3)
    normals = np.cross(faces[:, 1] - faces[:, 0], faces[:, 2] - faces[:, 0])
    axis = np.argmax(np.abs(normals), axis=1)
    sign = np.sign(normals[np.arange(len(axis)), axis])
    uv = np.empty((len(faces), 3, 2), dtype=np.float32)
    for i in range(3):
        mask = axis == i
        uv[mask, :, 0] = faces[mask, :, (i+1) % 3] * sign[mask, None] + i*5 + sign[mask, None]
        uv[mask, :, 1] = faces[mask, :, (i+2) % 3]
    layer = data.uv_layers.new(name="Atlas", do_init=False)
    layer.uv.foreach_set("vector", uv.ravel())
    data.update()
    bpy.ops.object.select_all(action="DESELECT")
    bpy.context.view_layer.objects.active = mesh
    mesh.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.select_all(action="SELECT")
    bpy.ops.uv.pack_islands(rotate=True, scale=True, rotate_method="ANY",
                            margin_method="ADD", margin=.001, shape_method="CONCAVE")
    bpy.ops.object.mode_set(mode="OBJECT")
    mapped = protect_small_uvs(uv_faces(data))
    data.uv_layers.active.uv.foreach_set("vector", mapped.ravel())
    data.update()


def audit_mesh(mesh, rig, custom=False, unit=1.):
    check(mesh.find_armature() == rig, "Mesh lost its skin")
    points = coords(mesh) * unit
    check(np.isfinite(points).all() and len(points) > 0, "Empty or invalid mesh")
    parts = {b.name: [] for b in rig.data.bones if b.use_deform}
    groups = {g.index: g.name for g in mesh.vertex_groups if g.name in parts}
    influences = 0
    for v in mesh.data.vertices:
        weights = [(groups[w.group], w.weight) for w in v.groups if w.group in groups and w.weight > 0]
        total = sum(w for _, w in weights)
        check(total > 0 and (custom or len(weights) <= 4 and abs(total - 1) < .0001),
              f"Invalid skin weights on {mesh.name}, vertex {v.index}")
        influences = max(influences, len(weights))
        for n, w in weights:
            parts[n].append((v.index, w / total))
    packed = {}
    for n, pairs in parts.items():
        if pairs:
            ids, weights = zip(*pairs)
            packed[n] = (np.array(ids), np.array(weights)[:, None])
    materials = [m.name for m in mesh.data.materials if m]
    tris = len(mesh.data.loop_triangles)
    check(tris > 0 and (custom or tris == len(mesh.data.polygons)), "Mesh has no usable triangles")
    check(custom or len({face.material_index for face in mesh.data.polygons}) == len(materials),
          "A material slot is empty or unused")
    report = dict(file="SK_Target.fbx" if custom else MODEL, vertices=len(points), triangles=tris, materials=materials,
                  max_influences=influences, height_m=round(float(np.ptp(points[:, 2])), 6))
    if not custom:
        uv = uv_faces(mesh.data)
        areas = uv_area(uv)
        half = uv_area(uv.astype(np.float16).astype(np.float64))
        check(uv.min() >= 0 and uv.max() <= 1 and areas.min() > 0 and half.min() > 0,
              "Generated UVs contain an invalid triangle or leave the atlas")
        report["uv"] = dict(layer=mesh.data.uv_layers.active.name, fraction=round(float(areas.sum()), 6),
                            valid_triangles=int(np.sum(areas > 0)), valid_half_uv_triangles=int(np.sum(half > 0)))
    return report, (points, packed)


def export_file(path, profile, animated):
    result = bpy.ops.export_scene.fbx(
        filepath=str(path), check_existing=False, use_selection=profile.get("custom", False),
        object_types={"ARMATURE"} if animated else {"ARMATURE", "MESH"},
        axis_forward=profile["forward"], axis_up=profile["up"], global_scale=1.,
        apply_unit_scale=True, apply_scale_options="FBX_SCALE_ALL",
        primary_bone_axis=profile["primary"], secondary_bone_axis=profile["secondary"],
        mesh_smooth_type="FACE", add_leaf_bones=False, path_mode="STRIP",
        use_armature_deform_only=profile.get("deform_only", True),
        armature_nodetype="NULL", bake_anim=animated, bake_anim_use_all_bones=True,
        bake_anim_use_nla_strips=False, bake_anim_use_all_actions=False,
        bake_anim_force_startend_keying=True, bake_anim_step=1., bake_anim_simplify_factor=0.)
    check("FINISHED" in result and path.is_file(), f"Export failed for {path.name}")


def bake(source, stage, profile, clips, fps, ctx):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.fps, scene.render.fps_base = fps, 1.
    bpy.ops.import_scene.gltf(filepath=str(source), bone_heuristic="FORTUNE",
                              disable_bone_shape=True, import_scene_as_collection=False)
    rig, mesh = one(scene.objects, "ARMATURE"), one(scene.objects, "MESH")
    check_rig(rig, ctx)
    check(all(b.use_deform for b in rig.data.bones), "Aero has non-deforming bones")
    check(mesh.parent == rig and all(o.matrix_world.is_identity for o in (rig, mesh)),
          "Unexpected source transforms")
    add_aero_uv(mesh)
    report, skin = audit_mesh(mesh, rig)
    ad = rig.animation_data
    actions = {}
    if ad.action:
        actions[ad.action.name] = (ad.action, ad.action_slot)
    for track in ad.nla_tracks:
        track.is_solo = False
        track.mute = True
        if len(track.strips) == 1:
            strip = track.strips[0]
            actions[track.name] = (strip.action, strip.action_slot)
    ad.action = None
    ad.use_nla = False
    rig.name, mesh.name = "Armature", "SK_Aero"
    for b in rig.pose.bones:
        b.matrix_basis = Matrix.Identity(4)
    # Store units in the data itself and compensate the exporter's scene basis.
    # The Armature container and Root both reach the FBX in neutral bind space.
    scene.unit_settings.system = "METRIC"
    unit = scene.unit_settings.scale_length = profile["unit_m"]
    basis = axis_conversion(to_forward=profile["forward"], to_up=profile["up"]).to_4x4()
    transform = basis @ Matrix.Scale(1 / unit, 4)
    rig.data.transform(transform)
    mesh.data.transform(transform)
    rig.matrix_world = basis.inverted()
    rig.data.pose_position = "REST"
    scene.name = "SK_Aero"
    scene.frame_start = 0
    scene.frame_set(0)
    export_file(stage / MODEL, profile, False)
    bake_actions(rig, actions, stage, profile, clips, 1 / unit)
    return report, skin


def bake_actions(rig, actions, stage, profile, clips, factor):
    ad = rig.animation_data_create()
    scene = bpy.context.scene
    rig.data.pose_position = "POSE"
    for name, (_, notes) in clips.items():
        action, slot = actions[name]
        curves = action.layers[0].strips[0].channelbag(slot).fcurves
        for fc in curves:
            if fc.data_path.endswith(".location"):
                for key in fc.keyframe_points:
                    key.co[1] *= factor
                default = 0.
            elif fc.data_path.endswith(".rotation_quaternion"):
                default = float(fc.array_index == 0)
            else:
                raise ValueError(f"Unexpected animation channel {fc.data_path}")
            # FBX stores the current static transforms as well as the take.
            # Keep a bind key outside the range so the clip-only file shares
            # the model's rest pose. Frame zero stays the exact first sample.
            fc.keyframe_points.insert(-1, default)
            fc.update()
        ad.action, ad.action_slot = action, slot
        scene.name = name
        scene.frame_end = notes["samples"] - 1
        scene.frame_set(-1)
        export_file(stage / notes["file"], profile, True)


def inspect_header(path, profile, fps, take=None):
    data, version = parse_fbx.parse(str(path))
    settings = next(e for e in data.elems if e.id == b"GlobalSettings")
    props = next(e for e in settings.elems if e.id == b"Properties70")
    values = {e.props[0]: e.props[4] for e in props.elems}
    check(abs(values[b"UnitScaleFactor"] - profile["unit_m"] * 100) < .0001,
          f"Wrong unit in {path.name}")
    directions = RIGHT_HAND_AXES[profile["up"], profile["forward"]]
    check(all(values[key] == i and values[key + b"Sign"] == sign
              for key, (i, sign) in zip((b"UpAxis", b"FrontAxis", b"CoordAxis"), directions)),
          f"Wrong axis declaration in {path.name}")
    check(abs(values[b"CustomFrameRate"] - fps) < .001, f"Wrong sampling rate in {path.name}")
    objects = next(e for e in data.elems if e.id == b"Objects").elems
    takes = [e.props[1].split(b"\0")[0].decode() for e in objects if e.id == b"AnimationStack"]
    check(takes == ([take] if take else []), f"Wrong animation stack in {path.name}")
    return version


def reload_fbx(path):
    old = set(bpy.context.scene.objects)
    bpy.ops.import_scene.fbx(filepath=str(path), use_anim=True, anim_offset=0.,
                             use_image_search=False, automatic_bone_orientation=False)
    return set(bpy.context.scene.objects) - old


def release_auto_connections(rig, ctx):
    """Blender may infer a connected child from coincident endpoints on FBX import.

    Such children ignore their own keyed translations in Blender. Restore the
    independent translation flag only on joints already free in the input rig.
    No coordinates, curves, hierarchy or FBX file are changed by this check.
    """
    joined = [b.name for b in rig.data.bones if b.use_connect and b.name in ctx.get("translated", ())]
    if joined:
        bpy.ops.object.select_all(action="DESELECT")
        rig.select_set(True)
        bpy.context.view_layer.objects.active = rig
        bpy.ops.object.mode_set(mode="EDIT")
        for n in joined:
            rig.data.edit_bones[n].use_connect = False
        bpy.ops.object.mode_set(mode="OBJECT")
    return joined


def skin_error(mesh, skin, positions, quats, rest):
    points, packed = skin
    predicted = np.zeros_like(points)
    for n, (ids, weights) in packed.items():
        relative = points[ids] - np.asarray(rest[n])
        motion = relative @ np.asarray(quats[n].to_matrix()).T + np.asarray(positions[n])
        predicted[ids] += motion * weights
    evaluated = mesh.evaluated_get(bpy.context.evaluated_depsgraph_get())
    return float(np.linalg.norm(coords(evaluated) - predicted, axis=1).max())


def verify(stage, profile, clips, fps, report, skin, ctx, original=None):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.fps, scene.render.fps_base = fps, 1.
    custom = bool(profile.get("custom"))
    parents, rest = ctx["parents"], ctx["rest"]
    model_rig, meshes = None, []
    if original:
        # A second, independent import of the supplied model catches a mismatch
        # in local axes even if the new mesh and all the new takes agree.
        import_target_fbx(original)
        rigs = [ob for ob in scene.objects if ob.type == "ARMATURE"]
        model_rig = next((ob for ob in rigs if ob.name == ctx["rig_name"]), None)
        if model_rig is None:
            model_rig = one(scene.objects, "ARMATURE")
        matrix = model_rig.matrix_world.copy()
        matrix.translation = Vector((0, 0, 0))
        model_rig.matrix_world = matrix
        bpy.context.view_layer.update()
        ctx["target_check"] = dict(file=original.name, armature=model_rig.name,
                                  blender_auto_connections_released=release_auto_connections(model_rig, ctx),
                                  **check_rig(model_rig, ctx))
        target = model_rig.animation_data_create()
    elif report:
        path = stage / report["file"]
        inspect_header(path, profile, fps)
        objects = reload_fbx(path)
        model_rig = one(objects, "ARMATURE")
        check(not bpy.data.actions, "The model FBX must not contain a take.")
        expected = report["meshes"] if custom else {"SK_Aero": report}
        check({ob.name for ob in objects if ob.type == "MESH"} == expected.keys(),
              "Model meshes changed on reimport")
        heights = []
        for mesh_name, stats in expected.items():
            mesh = scene.objects[mesh_name]
            loaded, _ = audit_mesh(mesh, model_rig, custom)
            keys = ("triangles", "vertices", "max_influences") if custom else (
                "triangles", "vertices", "materials", "max_influences")
            check(all(loaded[k] == stats[k] for k in keys)
                  and abs(loaded["height_m"] - stats["height_m"]) < .0001,
                  f"Mesh or materials changed on reimport: {loaded}")
            heights.append(coords(mesh)[:, 2])
            meshes.append((mesh, skin[mesh_name] if custom else skin))
        report.update(blender_auto_connections_released=release_auto_connections(model_rig, ctx),
                      **check_rig(model_rig, ctx),
                      reimport_height_m=round(float(np.ptp(np.concatenate(heights))), 6))
        target = model_rig.animation_data_create()
    for name, (ch, notes) in clips.items():
        path = stage / notes["file"]
        version = inspect_header(path, profile, fps, name)
        objects = reload_fbx(path)
        anim = one(objects, "ARMATURE")
        check(len(objects) == 1, f"{name} contains additional scene objects.")
        if not model_rig:
            notes["blender_auto_connections_released"] = release_auto_connections(anim, ctx)
        notes.update(check_rig(anim, ctx))
        ad = anim.animation_data
        check(ad and ad.action, f"No animation in {name}")
        first, end = ad.action.frame_range
        last = notes["samples"] - 1
        check(abs(first) < .001 and abs(end - last) < .001
              and abs(scene.render.fps / scene.render.fps_base - fps) < .001,
              f"{name} duration or rate changed")
        # Test the separate animation on the separately reimported, skinned model.
        if model_rig:
            target.action, target.action_slot = ad.action, ad.action_slot
        rig = model_rig or anim
        worst_pos = worst_angle = worst_skin = distance = 0.
        samples = {round(last * t / 4) for t in range(5)} if meshes else set()
        previous = None
        for i in range(last + 1):
            scene.frame_set(i)
            if custom:
                p = {n: Vector(row[:3]) for n, row in zip(parents, ch[i])}
                q = {n: Quaternion(row[3:]) for n, row in zip(parents, ch[i])}
            else:
                p, q = source_pose(ch, i)
            m = rig.matrix_world.copy()
            for b in rig.pose.bones:
                n = b.name
                world = m @ b.matrix
                pos_error = (world.translation - p[n]).length
                bind_q = (m @ b.bone.matrix_local).to_quaternion()
                delta = world.to_quaternion() @ bind_q.inverted()
                angle = angular_error(q[n], delta)
                check(math.isfinite(pos_error + angle), f"Invalid transform {name} {n} frame {i}")
                worst_pos, worst_angle = max(worst_pos, pos_error), max(worst_angle, angle)
            root = m @ rig.pose.bones[ctx["root"]].head
            if previous is not None:
                distance += (root - previous).length
            previous = root
            if i in samples:
                for mesh, weights in meshes:
                    err = skin_error(mesh, weights, p, q, rest)
                    check(math.isfinite(err), f"Invalid vertex in {name} at frame {i}")
                    worst_skin = max(worst_skin, err)
        check(worst_pos < .0001 and worst_angle < .05 and worst_skin < .0002,
              f"{name} exceeded tolerance: joints {worst_pos} m, {worst_angle} deg, skin {worst_skin} m")
        if original:
            notes.update(original_joint_mm=round(worst_pos * 1000, 6), original_rotation_deg=round(worst_angle, 6))
        else:
            notes.update(reimport_frames=[round(first), round(end)], root_path_m=round(distance, 6),
                         max_joint_mm=round(worst_pos * 1000, 6), max_rotation_deg=round(worst_angle, 6),
                         skin_frames=sorted(samples), max_skin_mm=round(worst_skin * 1000, 6) if samples else None)
        if model_rig:
            target.action = None
        bpy.data.objects.remove(anim, do_unlink=True)
    return version


def main():
    args = parse_args()
    profile = PROFILES[args.profile].copy()
    if args.custom:
        clips, fps, ctx = read_target(args, profile)
        files = ["SK_Target.fbx"] if args.with_model else []
    else:
        clips, fps, ctx = read_source(args)
        files = [MODEL]
    files.extend([*(notes["file"] for _, notes in clips.values()), "manifest.json"])
    for filename in files:
        path = args.output / filename
        check(not path.is_symlink() and (not path.exists() or (args.overwrite and path.is_file())),
              f"Choose a new directory or use --overwrite for existing files: {path}")
        if path.exists():
            check(not any(p and path.samefile(p) for p in (args.source, args.metadata, args.verify_target)),
                  f"Cannot overwrite an input file: {path}")
    args.output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="mf-", dir=args.output) as tmp:
        stage = Path(tmp)
        if args.custom:
            report, skin = bake_target(stage, profile, clips, ctx, args.with_model)
        else:
            report, skin = bake(args.source, stage, profile, clips, fps, ctx)
        version = verify(stage, profile, clips, fps, report, skin, ctx)
        if args.verify_target:
            verify(stage, profile, clips, fps, None, None, ctx, args.verify_target)
        directions = RIGHT_HAND_AXES[profile["up"], profile["forward"]]
        up, forward, _right = [("+" if sign > 0 else "-") + "XYZ"[axis] for axis, sign in directions]
        result = dict(source=args.source.name, profile=args.profile, fbx_version=version, fps=fps,
                      unit_m=profile["unit_m"], forward=forward, up=up,
                      preserve_source_axes=profile.get("preserve_fbx", False),
                      joints=len(ctx["parents"]), root=ctx["root"], parents=ctx["parents"],
                      motion_bone=ctx["mapping"].get("Root", ctx["mapping"]["Hips"]), model=report,
                      verified_in="Blender " + bpy.app.version_string, target_check=ctx.get("target_check"),
                      clips={name: notes for name, (_, notes) in clips.items()})
        (stage / "manifest.json").write_text(json.dumps(result, indent=2, ensure_ascii=False,
                                                        allow_nan=False) + "\n", encoding="utf-8")
        for filename in files:
            (stage / filename).replace(args.output / filename)
    print(f"Motion Forge FBX: {len(clips)} clips checked at {fps} fps, {args.profile}, {args.output}")


if __name__ == "__main__":
    main()
