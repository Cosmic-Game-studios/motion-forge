"""Export rigid Motion Forge props as UE static meshes, preserving their grip origin."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import tempfile

import bpy
from bpy_extras.io_utils import axis_conversion
from io_scene_fbx import parse_fbx
from mathutils import Matrix
import numpy as np

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import props
from glb_io import read_glb
from kinematics import BIND, BODY_JOINTS, JOINTS, Sample
from to_fbx import PROFILES, add_aero_uv, check, coords, inspect_header, one, uv_area, uv_faces


def rotation(q):
    """Convert a glTF/Unreal XYZW quaternion without rounding tiny hand rotations."""
    q = np.asarray(q, dtype=float)
    norm = np.linalg.norm(q)
    check(abs(norm - 1.) < .001, "Invalid rotation in a socket pose.")
    x, y, z, w = q / norm
    return np.array([[1-2*(y*y+z*z), 2*(x*y-z*w), 2*(x*z+y*w)],
                     [2*(x*y+z*w), 1-2*(x*x+z*z), 2*(y*z-x*w)],
                     [2*(x*z-y*w), 2*(y*z+x*w), 1-2*(x*x+y*y)]])


def socket_window(frames, translations, rotations, fps):
    """Fit one rigid hand attachment and report its largest contact residual."""
    loc = translations.mean(axis=0)
    u, _, vt = np.linalg.svd(rotations.mean(axis=0))
    average = u @ vt
    angle = np.degrees(np.arccos(np.clip((np.trace(rotations @ average.T, axis1=1, axis2=2)-1)/2, -1, 1)))
    distance = np.linalg.norm(translations - loc, axis=1) * 10
    rigid = distance.max() <= .1 and angle.max() <= .05 and np.linalg.det(average) > 0
    result = dict(frame_range=[int(frames[0]), int(frames[-1])],
                  time_s=[float(frames[0])/fps, float(frames[-1])/fps],
                  samples=len(frames), rigid=bool(rigid), max_mm=round(float(distance.max()), 6),
                  max_deg=round(float(angle.max()), 6))
    if rigid:
        q = Matrix(average.tolist()).to_quaternion().normalized()
        result.update(translation_cm=loc.round(7).tolist(), quat_xyzw=[q.x, q.y, q.z, q.w])
    return result


def target_basis(retarget, rest):
    """Fit the handedness-changing basis from paired target bind positions.

    The world translation cancels in a local transform. Scale is deliberately
    not fitted here. A scale mismatch means the UE reference and Blender
    target disagree on physical dimensions, so do not emit guessed sockets.
    """
    check(retarget.get("hand_ik"), "A target report with wrist IK is required.")
    check(retarget.get("rest_m") and retarget.get("hand_alignment_xyzw"),
          "A current Blender report with rest_m and hand_alignment_xyzw is required.")
    def key(name):
        return name.replace(":", "_").replace(" ", "_").replace(".", "_").casefold()
    lookup = {}
    for name in rest:
        lookup.setdefault(key(name), []).append(name)
    names = {}
    for bone, dst in retarget["mapping"].items():
        hits = lookup.get(key(dst), [])
        if dst in rest:
            names[bone] = dst
        elif len(hits) == 1:
            names[bone] = hits[0]
    paired = [k for k in BODY_JOINTS if k in names and k in retarget["rest_m"]]
    check(len(paired) >= 5, "Not enough paired target bones to identify the UE reference basis.")
    xyz = np.asarray([retarget["rest_m"][k] for k in paired], dtype=float)*100.
    ue = np.asarray([rest[names[k]]["world_cm"] for k in paired], dtype=float)
    xyz -= xyz.mean(axis=0)
    ue -= ue.mean(axis=0)
    u, values, vt = np.linalg.svd(ue.T @ xyz)
    check(values[1] > .01, "Degenerate target rest pose.")
    correction = np.diag([1., 1., -np.linalg.det(u @ vt)])
    basis = u @ correction @ vt
    max_mm = float(np.linalg.norm(ue - xyz @ basis.T, axis=1).max())*10.
    check(max_mm <= 1., f"Blender and UE target bind poses differ by {max_mm:.3f} mm.")
    return basis, names, max_mm


def target_shift(baked, side, window, block):
    """Use exactly one object-local wrist adjustment for the entire contact."""
    fits = baked.get("grip_fit") or []
    if not fits:
        return np.zeros(3), False
    rows = [r for r in fits if r["side"].casefold() == side and
            r["first"] <= block[0] and r["last"] >= block[-1] and
            ("section" not in window or window["section"] == r["section"])]
    check(len(rows) == 1, f"No unique retarget fit for {side} frames {block[0]}-{block[-1]}.")
    shift = np.asarray(rows[0].get("local_wrist_shift_m", (0., 0., 0.)), dtype=float)
    check(shift.shape == (3,) and np.isfinite(shift).all(), "Invalid retarget wrist shift.")
    return shift, "local_wrist_shift_m" in rows[0]


def sockets(motion, reference, models, target_report=None):
    """Measure hand-local prop transforms for Aero or a retargeted UE skeleton."""
    sidecar = json.loads(motion.with_suffix(".json").read_text(encoding="utf-8-sig"))
    check(sidecar.get("glb_sha256") == hashlib.sha256(motion.read_bytes()).hexdigest(),
          "The motion requires its matching Motion Forge .json sidecar.")
    ue = json.loads(reference.read_text(encoding="utf-8-sig"))
    rest = ue["reference"]
    # Default UE 5.9 import. GLB actor-left / up / forward -> UE X / Z / Y.
    # The reflected basis converts both rotations and positions. The rest
    # quaternion includes the 90-degree root rotation from the UE reference.
    asset = np.array([[1., 0., 0.], [0., 0., 1.], [0., 1., 0.]])
    target = None
    mapping = {k: k for k in BIND}
    basis, scale = asset, 1.
    if target_report:
        target = json.loads(target_report.read_text(encoding="utf-8-sig"))
        check(target["fps"] == sidecar["fps"], "The Blender report has a different frame rate.")
        scale = float(target["world_scale"])
        check(np.isfinite(scale) and scale > 0., "Invalid target world_scale.")
        basis, mapping, max_mm = target_basis(target, rest)
    else:
        for bone in ("Root", "Hips", "RightHand", "LeftHand", "LeftToes"):
            expected = basis @ BIND[bone] * 100
            check(bone in rest and np.linalg.norm(expected - rest[bone]["world_cm"]) < .01,
                  "Supply the Aero reference pose or --retarget-report for a target skeleton.")
    doc, read = read_glb(motion)
    clips = {c["name"]: c for c in sidecar["clips"]}
    fps = sidecar["fps"]
    result = {}
    for animation in doc["animations"]:
        name = animation["name"]
        clip = clips[name]
        prop = clip.get("prop")
        if not prop or prop["model"] not in models:
            continue
        values = prop["transforms"]
        if target:
            baked = target["clips"].get(name)
            check(baked and baked["end"] == len(values)-1, f"Mismatched Blender clip for {name}.")
        channels = {(doc["nodes"][c["target"]["node"]]["name"], c["target"]["path"]):
                    read(animation["samplers"][c["sampler"]]["output"]) for c in animation["channels"]}
        check(len(values) == len(channels["Root", "translation"]), f"Unexpected prop sample count in {name}")
        check(all((n, "rotation") in channels for n in BODY_JOINTS), f"Incomplete Aero body in {name}")
        for n in JOINTS[len(BODY_JOINTS):]:
            if (n, "rotation") not in channels:
                channels[n, "rotation"] = [(0., 0., 0., 1.)] * len(values)
        start, end = prop.get("attached") or (0., (len(values)-1)/fps)
        hands = {}
        for side in ("right", "left"):
            if side not in prop["grips"]:
                continue
            bone = side.capitalize() + "Hand"
            check(bone in mapping, f"Could not identify the target bone for {bone}.")
            dst = mapping[bone]
            wrist = clip["wrist_targets"][side]
            check(len(wrist) == len(values), f"Unexpected {bone} target count in {name}")
            windows = [c for c in prop.get("contacts", [])
                       if c["side"] == side and c.get("shape") != "press"]
            if "contacts" not in prop:
                windows = [dict(start=start, end=end)]
            blocks = []
            for window in windows:
                frames = np.asarray([i for i, row in enumerate(wrist)
                                     if abs(row[3]-1.) < 1e-7 and
                                     window["start"]-1e-7 <= i/fps <= window["end"]+1e-7])
                if len(frames):
                    blocks.extend((window, block) for block in np.split(
                        frames, np.flatnonzero(np.diff(frames) != 1)+1))
            if not blocks:
                continue
            hands[dst] = []
            local = rotation(rest[dst]["world_quat"]).T @ basis
            if target:
                local = local @ rotation(target["hand_alignment_xyzw"][bone]).T
            for window, block in blocks:
                locations, angles = [], []
                shift, fitted = (target_shift(baked, side, window, block)
                                 if target else (np.zeros(3), False))
                for i in block:
                    pose = Sample(channels["Root", "translation"][i], channels["Hips", "translation"][i],
                                  {n: channels[n, "rotation"][i] for n in JOINTS})
                    pos, rot = pose.fk()
                    hand = local @ rotation(rot[bone]).T
                    # Prop keys live under Root, while FK returns world poses.
                    root = rotation(rot["Root"])
                    position = np.asarray(pos["Root"]) + root @ values[i][:3]
                    object_rot = root @ rotation(values[i][3:])
                    locations.append(hand @ (position - pos[bone] - object_rot @ shift) * (100.*scale))
                    angles.append(hand @ object_rot @ asset.T)
                socket = socket_window(block, np.array(locations), np.array(angles), fps)
                if target:
                    socket.update(side=side, local_wrist_shift_m=shift.tolist(),
                                  surface_fit=fitted, scale_xyz=[scale]*3,
                                  locked_wrist_mm=baked.get("wrists", {}).get(side, {}).get("max_locked_error_mm"))
                if "section" in window:
                    socket["section"] = window["section"]
                hands[dst].append(socket)
        result[name] = dict(model=prop["model"], hands=hands)
    check(result, "The motion has no matching prop tracks.")
    report = dict(motion=motion.name, reference=reference.name, fps=fps, clips=result)
    if target:
        report.update(retarget_report=target_report.name, world_scale=scale,
                      target_basis=basis.tolist(), max_bind_error_mm=round(max_mm, 6))
    return report


def atlas(mesh):
    """Keep narrow bevels valid on the half-precision grid used for game UVs."""
    add_aero_uv(mesh)
    uv = uv_faces(mesh.data)
    def good(x):
        return uv_area(x.astype(np.float16).astype(np.float64)) > 0
    broken = np.flatnonzero(~good(uv))
    if not len(broken):
        return
    _, indices = np.unique(uv.reshape(-1, 2), axis=0, return_inverse=True)
    corners = indices.reshape(-1, 3)
    steps = sorted(((u, v) for u in range(-8, 9) for v in range(-8, 9)),
                   key=lambda s: s[0] ** 2 + s[1] ** 2)
    steps = np.asarray(steps)/32768.
    done = set()
    for seed in broken:
        if int(seed) in done:
            continue
        group = np.array([seed])
        while True:
            more = np.flatnonzero(np.isin(corners, corners[group]).any(axis=1))
            if len(more) == len(group):
                break
            group = more
        done.update(group.tolist())
        # Keep each island continuous. Very small screw or lens highlights
        # may span fewer half-precision grid cells than they have bevels.
        # Grow these islands inside the .001 padding before quantising.
        base = uv[group].astype(np.float64)
        center = base.mean(axis=(0, 1))
        radius = max(np.abs(base-center).max(), 1.e-9)
        for extra in np.arange(0., .00075, .000025):
            trial = base+extra/radius*(base-center)
            candidates = (trial[None]+steps[:, None, None, :]).astype(np.float32)
            valid = np.max(abs(candidates-base), axis=(1, 2, 3)) < .00075
            valid &= np.min(candidates, axis=(1, 2, 3)) > 0.
            valid &= np.max(candidates, axis=(1, 2, 3)) < 1.
            valid &= good(candidates.reshape(-1, 3, 2)).reshape(len(steps), -1).all(axis=1)
            if valid.any():
                uv[group] = candidates[valid.argmax()]
                break
    check(good(uv).all() and (uv_area(uv) > 0.).all(),
          "UVs on a very small detail cannot survive half precision. Enlarge the smallest bevel.")
    mesh.data.uv_layers.active.uv.foreach_set("vector", uv.ravel())
    mesh.data.update()


def source(path):
    doc, read = read_glb(path)
    check(len(doc["nodes"]) == len(doc["meshes"]) == 1 and not doc.get("animations")
          and not doc.get("skins"), "Supply a single rigid GLB generated by props.py.")
    node = doc["nodes"][0]
    model = node["name"].removeprefix("MF_").lower()
    expected = props.handles(model, node["extras"].get("geometry"))
    check(node.get("mesh") == 0 and
          not {"translation", "rotation", "scale", "matrix"}.intersection(node), "Expected an identity prop node.")
    grips = np.asarray(node["extras"]["grips"], dtype=float).reshape(-1, 3)
    centers = np.asarray([g["center"] for g in expected.values()], dtype=float).reshape(-1, 3)
    check(grips.shape == (len(expected), 3) and np.isfinite(grips).all()
          and np.allclose(grips, centers, atol=1e-7, rtol=0.),
          "Grip locations do not match the model.")
    primitives = doc["meshes"][0]["primitives"]
    points = np.concatenate([np.asarray(read(p["attributes"]["POSITION"])) for p in primitives])
    triangles = sum(doc["accessors"][p["indices"]]["count"] // 3 for p in primitives)
    check(np.isfinite(points).all() and triangles > 0, "Invalid source geometry.")
    return model, grips, points, triangles


def export(path, destination, profile):
    model, grips, points, triangles = source(path)
    name = "SM_" + model.capitalize()
    target = destination / (name + ".fbx")
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.fps, scene.render.fps_base = 30, 1.
    bpy.ops.import_scene.gltf(filepath=str(path), merge_vertices=False, import_shading="NORMALS",
                              import_scene_as_collection=False)
    mesh = one(scene.objects, "MESH")
    check(len(scene.objects) == 1 and not mesh.parent, "Unexpected prop hierarchy.")
    atlas(mesh)
    mesh.name = mesh.data.name = name
    materials = [m.name for m in mesh.data.materials if m]
    # Match the raw coordinates, FBX axis declaration and unit of the Aero
    # reference mesh. Preserve the authored object origin and local grip offsets.
    scene.unit_settings.system = "METRIC"
    scene.unit_settings.scale_length = unit = profile["unit_m"]
    basis = axis_conversion(to_forward=profile["forward"], to_up=profile["up"]).to_4x4()
    mesh.data.transform(basis @ Matrix.Scale(1. / unit, 4) @ mesh.matrix_world)
    mesh.matrix_world = basis.inverted()
    bpy.context.view_layer.update()
    result = bpy.ops.export_scene.fbx(
        filepath=str(target), check_existing=False, object_types={"MESH"},
        axis_forward=profile["forward"], axis_up=profile["up"], global_scale=1.,
        apply_unit_scale=True, apply_scale_options="FBX_SCALE_ALL", bake_anim=False,
        path_mode="STRIP", mesh_smooth_type="FACE", use_custom_props=False)
    check("FINISHED" in result and target.is_file(), f"Export failed for {target.name}.")
    version = inspect_header(target, profile, 30)
    # Check the stored vertex buffer independently from Blender's axis import.
    doc, _ = parse_fbx.parse(str(target))
    objects = next(e.elems for e in doc.elems if e.id == b"Objects")
    geo = [e for e in objects if e.id == b"Geometry"]
    models = [e for e in objects if e.id == b"Model"]
    check(len(geo) == len(models) == 1 and models[0].props[2] == b"Mesh", "Expected one static mesh.")
    raw = np.asarray(next(e.props[0] for e in geo[0].elems if e.id == b"Vertices")).reshape(-1, 3)
    raw_cm = points[:, [2, 0, 1]] * 100.
    check(raw.shape == raw_cm.shape, "Vertex count changed.")
    raw_error = float(np.max(np.linalg.norm(raw - raw_cm, axis=1))) * 10.
    check(raw_error < .01, f"FBX vertex or pivot error {raw_error:.5f} mm.")
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.fbx(filepath=str(target), use_anim=False, use_image_search=False)
    mesh = one(bpy.context.scene.objects, "MESH")
    check(len(bpy.context.scene.objects) == 1 and not mesh.parent and mesh.name == name
          and not bpy.data.actions and not bpy.data.armatures, "Reimported an unexpected hierarchy.")
    check(mesh.matrix_world.translation.length < 1e-7, "The grip origin moved.")
    check(len(mesh.data.loop_triangles) == triangles, "Triangle count changed.")
    check([m.name for m in mesh.data.materials if m] == materials, "Material slots changed.")
    reference = points[:, [0, 2, 1]] * (1., -1., 1.)
    error = float(np.max(np.linalg.norm(coords(mesh) - reference, axis=1))) * 1000.
    check(error < .01, f"Reimported vertices deviate by {error:.5f} mm.")
    uv = uv_faces(mesh.data)
    half = uv.astype(np.float16).astype(np.float64)
    check(uv.min() >= 0 and uv.max() <= 1 and uv_area(uv).min() > 0 and uv_area(half).min() > 0,
          "UVs must preserve every triangle at full and half precision.")
    return dict(model=model, file=target.name, fbx_version=version, source_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                grips_glTF_m=grips.tolist(), grips_fbx_cm=(grips[:, [2, 0, 1]] * 100).round(6).tolist(),
                grips_ue_cm=(grips[:, [0, 2, 1]] * 100).round(6).tolist(),
                bounds_fbx_cm=[raw_cm.min(axis=0).round(5).tolist(), raw_cm.max(axis=0).round(5).tolist()],
                vertices=len(points), triangles=triangles, materials=materials, uv=mesh.data.uv_layers.active.name,
                raw_vertex_mm=round(raw_error, 7), reimport_vertex_mm=round(error, 7))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    inputs = parser.add_mutually_exclusive_group()
    inputs.add_argument("--glb", type=Path, nargs="+", help="One or several props.py GLBs.")
    inputs.add_argument("--geometry", type=Path, help="Motion JSON containing the prop geometry definitions.")
    parser.add_argument("--motion", type=Path, help="Aero motion GLB with prop tracks in the adjacent .json")
    parser.add_argument("--reference", type=Path, help="ue_motion.py result with the UE skeleton reference pose")
    parser.add_argument("--retarget-report", type=Path, help="to_blender.py --report for the same target skeleton")
    parser.add_argument("--replace", action="store_true")
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else [])
    if not bpy.app.background or bpy.data.filepath:
        parser.error("Use a fresh Blender process with --background --factory-startup.")
    if bool(args.motion) != bool(args.reference):
        parser.error("Use --motion and --reference together.")
    if args.retarget_report and not args.motion:
        parser.error("--retarget-report requires --motion and --reference.")
    profile = PROFILES["unreal"]
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="props-", dir=out) as folder:
        stage = Path(folder)
        paths = [p.resolve(strict=True) for p in args.glb] if args.glb else []
        recipe = args.geometry or (args.motion.with_suffix(".json") if args.motion else None)
        if not paths:
            models = (props.geometries(json.loads(recipe.read_text(encoding="utf-8-sig"))) if recipe
                      else dict.fromkeys(props.MODELS))
            check(models, "No prop tracks in motion report.")
            for i, (model, geometry) in enumerate(models.items()):
                path = stage / f"part_{i}.glb"
                path.write_bytes(props.glb_bytes(model, geometry))
                paths.append(path)
        models = [source(p)[0] for p in paths]
        check(len(set(models)) == len(models), "Duplicate prop.")
        files = [f"SM_{m.capitalize()}.fbx" for m in models] + ["props.json"]
        inputs = list(paths)
        if recipe:
            inputs.append(recipe)
        if args.motion:
            inputs += [args.motion, args.motion.with_suffix(".json"), args.reference]
        if args.retarget_report:
            inputs.append(args.retarget_report)
        for file in files:
            target = out / file
            check(not target.is_symlink() and (not target.exists() or
                  (args.replace and target.is_file() and not any(target.samefile(p) for p in inputs))),
                  f"Choose a new directory or use --replace for existing files: {target}")
        report = dict(verified_in="Blender " + bpy.app.version_string, unit_m=.01, forward="+X", up="+Z",
                      props=[export(path, stage, profile) for path in paths])
        if args.motion:
            report["sockets"] = sockets(args.motion, args.reference, models, args.retarget_report)
        (stage / "props.json").write_text(json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8")
        for file in files:
            (stage / file).replace(out / file)
    print(f"Motion Forge: {len(models)} static meshes verified in {out}")


if __name__ == "__main__":
    main()
