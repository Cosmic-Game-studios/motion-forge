"""UE 5.9 editor materials for newly imported Motion Forge demo meshes.

Call apply(mesh, folder) only during a fresh demo import with the explicit
demo_palette job flag. The importer owns that decision. The module never
looks up a mesh by asset path, edits an existing material or writes a texture.
"""
import re
import unreal as ue

import figure
import props


_assets = ue.get_editor_subsystem(ue.EditorAssetSubsystem)
_tools = ue.AssetToolsHelpers.get_asset_tools()
_edit = ue.MaterialEditingLibrary
_grid = "/Engine/EngineMaterials/WorldGridMaterial.WorldGridMaterial"


def _check(condition, reason):
    if not condition:
        raise ValueError(reason)


def _swatches(skeletal):
    # The source generators use different column orders for metal and roughness.
    rows = (figure._SWATCHES if skeletal else
            [(n, rgb, metal, rough) for n, rgb, rough, metal in props.PALETTE.values()])
    return {name: dict(base_color_linear=props.linear_color(rgb), metallic=metal, roughness=rough)
            for name, rgb, metal, rough in rows}


def _create(folder, name, kind, factory):
    path = folder + "/" + name
    _check(not _assets.does_asset_exist(path), f"Material already exists: {path}")
    obj = _tools.create_asset(name, folder, kind, factory)
    _check(obj and obj.get_path_name().split(".")[0] == path, f"Could not create {path}")
    return obj


def _save(asset):
    _check(_assets.save_loaded_asset(asset, False), f"Failed to save {asset.get_name()}")


def _master(folder, name, skeletal, vertex=False):
    mat = _create(folder, name, ue.Material, ue.MaterialFactoryNew())
    inputs = [
        ("BaseColor", ue.MaterialProperty.MP_BASE_COLOR, ue.LinearColor(.18, .18, .18, 1.)),
        ("Metallic", ue.MaterialProperty.MP_METALLIC, 0.),
        ("Roughness", ue.MaterialProperty.MP_ROUGHNESS, .5),
    ]
    for i, (label, prop, default) in enumerate(inputs):
        kind = ue.MaterialExpressionScalarParameter if i else ue.MaterialExpressionVectorParameter
        if vertex and not i:
            kind = ue.MaterialExpressionVertexColor
        node = _edit.create_material_expression(mat, kind, -420, i * 230 - 150)
        _check(node, f"Parameter creation failed: {label}")
        if not vertex or i:
            node.set_editor_property("parameter_name", label)
            node.set_editor_property("default_value", default)
        _check(_edit.connect_material_property(node, "", prop), f"Missing material input: {label}")
    # PostEditChange updates the parameter cache. Calling recompile_material
    # under -nullrhi raises a script error in UE 5.9. Shaders build in the editor.
    mat.set_editor_property("blend_mode", ue.BlendMode.BLEND_OPAQUE)
    if vertex:
        mat.set_editor_property("two_sided", True)
        _edit.set_base_material_usage(mat, ue.MaterialUsage.MATUSAGE_MORPH_TARGETS)
        _check(_edit.has_material_usage(mat, ue.MaterialUsage.MATUSAGE_MORPH_TARGETS),
               f"Morph target usage missing on {name}")
    if skeletal:
        _edit.set_base_material_usage(mat, ue.MaterialUsage.MATUSAGE_SKELETAL_MESH)
        _check(_edit.has_material_usage(mat, ue.MaterialUsage.MATUSAGE_SKELETAL_MESH),
               f"Skeletal mesh usage missing on {name}")
    for label, prop, _ in inputs:
        node = _edit.get_material_property_input_node(mat, prop)
        if vertex and label == "BaseColor":
            _check(isinstance(node, ue.MaterialExpressionVertexColor), "Missing face vertex color input")
        else:
            _check(node and str(node.get_editor_property("parameter_name")) == label,
                   f"Incorrect {label} connection on {name}")
    _save(mat)
    return mat


def _instance(folder, name, master, values):
    inst = _create(folder, name, ue.MaterialInstanceConstant, ue.MaterialInstanceConstantFactoryNew())
    _edit.set_material_instance_parent(inst, master)
    if not values.get("vertex_colors"):
        color = ue.LinearColor(*values["base_color_linear"], 1.)
        _check(_edit.set_material_instance_vector_parameter_value(inst, "BaseColor", color),
               f"Missing BaseColor parameter on {name}")
    for label in ("Metallic", "Roughness"):
        _check(_edit.set_material_instance_scalar_parameter_value(inst, label, values[label.lower()]),
               f"Missing {label} parameter on {name}")
    _edit.update_material_instance(inst)
    values_in_ue = (_edit.get_material_instance_scalar_parameter_value(inst, "Metallic"),
                    _edit.get_material_instance_scalar_parameter_value(inst, "Roughness"))
    expected = (values["metallic"], values["roughness"])
    if not values.get("vertex_colors"):
        observed = _edit.get_material_instance_vector_parameter_value(inst, "BaseColor")
        values_in_ue += (observed.r, observed.g, observed.b, observed.a)
        expected += (*values["base_color_linear"], 1.)
    _check(all(abs(a - b) <= 1e-6 for a, b in zip(values_in_ue, expected)),
           f"PBR values differ from the demo palette on {name}")
    _save(inst)
    return inst


def apply(mesh, folder, prop_slots=None):
    """Assign the original linear PBR colors to a freshly imported demo mesh."""
    name = mesh.get_name()
    skeletal = isinstance(mesh, ue.SkeletalMesh)
    vertex = name == "SK_FaceRig"
    _check((skeletal and name in ("SK_Aero", "SK_FaceRig")) or
           (isinstance(mesh, ue.StaticMesh) and re.fullmatch(r"SM_[A-Z][a-z0-9_]{0,39}",name)
            and (name in ("SM_Device", "SM_Carbine", "SM_Survey") or prop_slots)),
           "Use a fresh Motion Forge mesh with its exported palette.")
    _check(re.fullmatch(r"/Game(/[A-Za-z0-9_]+)+", folder), "Invalid material folder")
    field = "materials" if skeletal else "static_materials"
    slots = list(mesh.get_editor_property(field))
    if vertex:
        from face import CHANNELS
        _check(set(map(str, mesh.get_all_morph_target_names())) == set(CHANNELS),
               "The face rig needs all 52 original morph targets.")
        colors = {"Face_Vertex": dict(vertex_colors=True, metallic=.03, roughness=.72)}
    else:
        colors = _swatches(skeletal)
    if not skeletal and prop_slots is not None:
        # A custom prop can use just a subset of the shared swatches. Require
        # exactly the distinct material names from its verified FBX manifest.
        _check(isinstance(prop_slots, list) and prop_slots and len(prop_slots)==len(set(prop_slots))
               and set(prop_slots).issubset(colors), f"Invalid prop swatches for {name}")
        colors = {key: colors[key] for key in prop_slots}
    labels = [str(s.get_editor_property("imported_material_slot_name")) for s in slots]
    _check(len(labels) == len(colors) and set(labels) == set(colors),
           f"Unexpected demo material slots on {name}: {labels}")
    for label, slot in zip(labels, slots):
        assigned = slot.get_editor_property("material_interface")
        _check(str(slot.get_editor_property("material_slot_name")) == label
               and (assigned is None or assigned.get_path_name() == _grid),
               f"Existing material assignment or renamed slot on {name}: {label}")

    stem = "MF_" + name.split("_", 1)[1]
    parent_name = "M_" + stem
    names = ["MI_" + stem + "_" + s.replace(" ", "_") for s in labels]
    for asset in [parent_name, *names]:
        path = folder + "/" + asset
        _check(not _assets.does_asset_exist(path), f"Choose a fresh material folder: {path}")
    master = _master(folder, parent_name, skeletal, vertex)
    instances = [_instance(folder, asset, master, colors[label]) for asset, label in zip(names, labels)]
    report = []
    for i, (slot, label, instance) in enumerate(zip(slots, labels, instances)):
        slot.set_editor_property("material_interface", instance)
        report.append(dict(index=i, slot=label, material=instance.get_path_name(), **colors[label]))
    mesh.set_editor_property(field, slots)
    assigned = [s.get_editor_property("material_interface") for s in mesh.get_editor_property(field)]
    seen = [m.get_path_name() if m else None for m in assigned]
    _check(seen == [s["material"] for s in report], f"Material assignment failed on {name}: {seen}")
    _save(mesh)
    return dict(asset=mesh.get_path_name(), master=master.get_path_name(), slots=report)
