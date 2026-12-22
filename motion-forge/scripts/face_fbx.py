"""Convert the original Motion Forge face rig to a UE skeletal mesh in Blender 5.2."""
import argparse
from contextlib import contextmanager
import json
from pathlib import Path
import sys
import tempfile

import bpy
from bpy_extras.io_utils import axis_conversion
from io_scene_fbx import export_fbx_bin, parse_fbx
from mathutils import Matrix
import numpy as np

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from face import CHANNELS
from glb_io import read_glb
from to_fbx import PROFILES, check, coords, inspect_header, one, uv_area, uv_faces

MODEL = "SK_FaceRig.fbx"
PARENTS = {"Root": None, "Head": "Root"}


@contextmanager
def single_bind_pose():
    """Emit the complete armature bind pose once for the single skinned mesh.

    Blender 5.2 also writes a second mesh-only pose for shape keys, which
    Unreal identifies as incomplete. Scope the change to this one export.
    """
    original = export_fbx_bin.fbx_data_bindpose_element
    def skeletal_only(root, obj, mesh, scene_data, arm_obj=None, *args, **kwargs):
        if arm_obj is not None:
            return original(root, obj, mesh, scene_data, arm_obj, *args, **kwargs)
    export_fbx_bin.fbx_data_bindpose_element = skeletal_only
    try:
        yield
    finally:
        export_fbx_bin.fbx_data_bindpose_element = original


def original_data(src, mesh):
    """Read the authored positions, skin and morphs independently of Blender."""
    doc, read = read_glb(src)
    face = doc["meshes"][0]
    primitive = face["primitives"][0]
    attrs = primitive["attributes"]
    rgba = np.asarray(read(attrs["COLOR_0"]), dtype=np.float32)
    xyz = np.asarray(read(attrs["POSITION"]))[:, [0, 2, 1]] * (1., -1., 1.)
    check(rgba.shape == (len(mesh.data.vertices), 4) and np.allclose(xyz, coords(mesh), atol=1e-6),
          "Expected a single, indexed FaceRig mesh with float RGBA colors.")
    # Avoid a round trip through Blender's default 8-bit sRGB color storage.
    layers = mesh.data.color_attributes
    for layer in list(layers):
        layers.remove(layer)
    layer = layers.new(name="COLOR_0", type="FLOAT_COLOR", domain="POINT")
    layer.data.foreach_set("color", rgba.ravel())
    layers.active_color_index = 0
    layers.render_color_index = 0
    mesh.data.update()
    joints = np.asarray(read(attrs["JOINTS_0"]))
    weights = np.asarray(read(attrs["WEIGHTS_0"]))
    names = [doc["nodes"][i]["name"] for i in doc["skins"][0]["joints"]]
    skin = np.column_stack([(weights * (joints == names.index(n))).sum(axis=1) for n in PARENTS])
    check(np.all(np.abs(skin.sum(axis=1) - 1.) < .0001), "Invalid face skin weights.")
    targets = {}
    for label, item in zip(face["extras"]["targetNames"], primitive["targets"]):
        x = np.asarray(read(item["POSITION"]), dtype=np.float32)
        targets[label] = x[:, [0, 2, 1]] * (1., -1., 1.)
    check(set(targets) == set(CHANNELS), "Unexpected face target names.")
    normals = np.asarray(read(attrs["NORMAL"]))[:, [2, 0, 1]]
    check(np.all(np.linalg.norm(normals, axis=1) > .9), "Missing face normals.")
    return xyz, skin, targets, normals


def preserve_details(mesh, normals):
    """Keep the original shading and give tiny collapsed UV triangles their own chart."""
    data = mesh.data
    uv = uv_faces(data)
    bad = np.flatnonzero(np.abs(uv_area(uv)) < 1e-10)
    if len(bad):
        tile = min(1. / 512, .99 / len(bad))
        uv[:, :, 1] *= .99
        pattern = np.asarray([[0., 0.], [1., 0.], [0., 1.]]) * (tile * .5)
        for i, index in enumerate(bad):
            uv[index] = pattern + (i * tile + .0005, .995)
        data.uv_layers.active.uv.foreach_set("vector", uv.ravel())
    data.normals_split_custom_set_from_vertices(normals.tolist())
    data.update()


def skin_weights(mesh):
    columns = {mesh.vertex_groups[n].index: j for j, n in enumerate(PARENTS)}
    weights = np.zeros((len(mesh.data.vertices), len(PARENTS)))
    for vertex in mesh.data.vertices:
        for entry in vertex.groups:
            if entry.group in columns:
                weights[vertex.index, columns[entry.group]] = entry.weight
    return weights


def colors(mesh):
    attr = mesh.data.color_attributes.active_color
    check(attr and attr.domain in ("POINT", "CORNER"), "Face_Vertex needs vertex colors.")
    values = np.empty((len(attr.data), 4), dtype=np.float32)
    attr.data.foreach_get("color", values.ravel())
    if attr.domain == "POINT":
        ids = np.empty(len(mesh.data.loops), dtype=np.int32)
        mesh.data.loops.foreach_get("vertex_index", ids)
        values = values[ids]
    check(np.isfinite(values).all() and len(values) and np.ptp(values[:, :3]) > .01, "Invalid colors.")
    return values


def read_rig():
    scene = bpy.context.scene
    rig, mesh = one(scene.objects, "ARMATURE"), one(scene.objects, "MESH")
    hierarchy = {b.name: b.parent.name if b.parent else None for b in rig.data.bones}
    check(hierarchy == PARENTS and mesh.find_armature() == rig, f"Unexpected face skeleton: {hierarchy}")
    check([m.name for m in mesh.data.materials if m] == ["Face_Vertex"], "Expected Face_Vertex.")
    check(mesh.data.shape_keys and mesh.data.shape_keys.use_relative, "Missing relative morphs")
    keys = mesh.data.shape_keys.key_blocks
    check(len(keys) == len(CHANNELS) + 1 and set(keys.keys()[1:]) == set(CHANNELS),
          f"Expected the 52 face channels. Got {keys.keys()[1:]}")
    return rig, mesh


def shapes(mesh):
    keys = mesh.data.shape_keys.key_blocks
    rotation = np.asarray(mesh.matrix_world.to_3x3())
    def points(key):
        x = np.empty((len(mesh.data.vertices), 3), dtype=np.float32)
        key.points.foreach_get("co", x.ravel())
        return x
    base = points(keys[0])
    return {name: (points(keys[name]) - base) @ rotation.T for name in CHANNELS}


def bind(rig):
    return np.array([tuple(rig.matrix_world @ rig.data.bones[n].head_local) for n in PARENTS])


def convert(src, path):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.fps, scene.render.fps_base = 30, 1.
    bpy.ops.import_scene.gltf(filepath=str(src), bone_heuristic="BLENDER", merge_vertices=False,
                              disable_bone_shape=True, import_scene_as_collection=False)
    rig, mesh = read_rig()
    check(mesh.parent == rig and all(o.matrix_world.is_identity for o in (rig, mesh)),
          "Expected the original face rig without object transforms.")
    check(not bpy.data.actions, "Supply the neutral face rig without animation.")
    points, weights, deltas, normals = original_data(src, mesh)
    tints, rest = colors(mesh), bind(rig)
    tris = len(mesh.data.loop_triangles)
    if not mesh.data.uv_layers:
        bpy.ops.object.select_all(action="DESELECT")
        bpy.context.view_layer.objects.active = mesh
        mesh.select_set(True)
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_all(action="SELECT")
        bpy.ops.uv.smart_project(island_margin=.001, correct_aspect=False, scale_to_bounds=True)
        bpy.ops.object.mode_set(mode="OBJECT")
    profile = PROFILES["unreal"]
    scene.unit_settings.system = "METRIC"
    scene.unit_settings.scale_length = unit = profile["unit_m"]
    basis = axis_conversion(to_forward=profile["forward"], to_up=profile["up"]).to_4x4()
    transform = basis @ Matrix.Scale(1. / unit, 4)
    rig.name, mesh.name = "Armature", "SK_FaceRig"
    rig.data.transform(transform)
    mesh.data.transform(transform, shape_keys=True)
    preserve_details(mesh, normals)
    rig.matrix_world = basis.inverted()
    rig.data.pose_position = "REST"
    bpy.context.view_layer.update()
    with single_bind_pose():
        result = bpy.ops.export_scene.fbx(
            filepath=str(path), check_existing=False, object_types={"ARMATURE", "MESH"},
            axis_forward=profile["forward"], axis_up=profile["up"], global_scale=1.,
            apply_unit_scale=True, apply_scale_options="FBX_SCALE_ALL",
            primary_bone_axis=profile["primary"], secondary_bone_axis=profile["secondary"],
            mesh_smooth_type="FACE", add_leaf_bones=False, path_mode="STRIP",
            use_mesh_modifiers=False, use_armature_deform_only=False, colors_type="LINEAR",
            prioritize_active_color=True, armature_nodetype="NULL", bake_anim=False)
    check("FINISHED" in result and path.is_file(), "FBX export failed.")
    version = inspect_header(path, profile, 30)
    doc, _ = parse_fbx.parse(str(path))
    objects = next(e.elems for e in doc.elems if e.id == b"Objects")
    poses = [e for e in objects if e.id == b"Pose"]
    check(len(poses) == 1 and sum(e.id == b"PoseNode" for e in poses[0].elems) >= 3,
          "Expected one complete face bind pose.")
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.fbx(filepath=str(path), use_anim=False, use_image_search=False, colors_type="LINEAR")
    rig, mesh = read_rig()
    check(len(mesh.data.loop_triangles) == tris and mesh.data.uv_layers, "Geometry or UV layer was lost.")
    check(np.all(np.abs(uv_area(uv_faces(mesh.data))) > 0), "Degenerate face UVs.")
    def mm(a, b):
        check(a.shape == b.shape, "Geometry layout changed.")
        return float(np.linalg.norm(a-b, axis=1).max()) * 1000.
    errors = {n: mm(delta, deltas[n]) for n, delta in shapes(mesh).items()}
    peaks = {n: float(np.linalg.norm(d, axis=1).max()) * 1000. for n, d in deltas.items()}
    weight_error = float(np.max(np.abs(skin_weights(mesh) - weights)))
    base_error, bind_error = mm(coords(mesh), points), mm(bind(rig), rest)
    tint_error = float(np.max(np.abs(colors(mesh)-tints)))
    check(max(*errors.values(), base_error, bind_error) < .02, f"Geometry deviations: {errors}")
    check(min(peaks.values()) > .02, "Empty face morph target.")
    check(weight_error < .0001, f"Skin weight deviations: {weight_error}")
    check(tint_error < .005, f"Color deviations: {tint_error}")
    model = dict(file=path.name, vertices=len(points), triangles=tris, materials=["Face_Vertex"],
                 height_m=round(float(np.ptp(points[:, 2])), 6), bind_error_mm=bind_error,
                 reimport_vertex_mm=base_error, max_color_error=tint_error,
                 max_weight_error=weight_error, morph_peak_mm=peaks, morph_error_mm=errors, morphs=list(CHANNELS))
    return dict(source=src.name, profile="unreal", fbx_version=version, unit_m=.01, forward="+X", up="+Z",
                joints=2, parents=PARENTS, root="Root", motion_bone="Root", model=model, clips={},
                verified_in="Blender " + bpy.app.version_string)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--replace", action="store_true")
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else [])
    if not bpy.app.background or bpy.data.filepath:
        parser.error("Use a fresh Blender process with --background --factory-startup.")
    src, out = args.source.resolve(strict=True), args.output.resolve()
    check(src.suffix.lower() == ".glb", "Expected FaceRig.glb")
    out.mkdir(parents=True, exist_ok=True)
    files = (MODEL, "manifest.json")
    for file in files:
        target = out / file
        check(not target.is_symlink() and (not target.exists() or
              (args.replace and target.is_file() and not target.samefile(src))),
              f"Choose a new directory or use --replace for existing files: {target}")
    with tempfile.TemporaryDirectory(prefix="face-", dir=out) as folder:
        stage = Path(folder)
        report = convert(src, stage / MODEL)
        (stage / "manifest.json").write_text(json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8")
        for file in files:
            (stage / file).replace(out / file)
    print(f"Motion Forge: {len(CHANNELS)} face morphs verified in {out}")


if __name__ == "__main__":
    main()
