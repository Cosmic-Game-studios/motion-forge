"""Small skin patches for contact-aware transfer in Blender armature space.

The linear coefficients are built from the target's actual bind positions,
not from an assumed bone roll. The solver predicts surfaces with LBS. Blender's
evaluated mesh remains the independent check, including foreign modifiers.
"""
import math
import bpy
import numpy as np
from mathutils import Vector
from hand_bind import TIPS
from kinematics import BIND

SIDES = ("Left", "Right")
DIGITS = ("Thumb", "Index", "Middle", "Ring", "Little")


def xyz(v):
    return Vector((v[0], -v[2], v[1]))


def ground_point(soles, terrain, point, travel):
    """Terrain, hands and steps follow the same uniform scale as the root."""
    # In-place removes the complete translation, including vertical travel.
    # Express world heights back in the current armature coordinate frame.
    vertical = travel.dot(soles.up)
    if not terrain:
        return -vertical
    from paths_ground import floor_height
    p = soles.axis.inverted() @ (point + travel - soles.origin)
    return soles.scale * floor_height(terrain, (p.x/soles.scale, 0., -p.y/soles.scale))-vertical


def ground_cloud(soles, terrain, points, travel, margin=0.):
    vertical = travel.dot(soles.up)
    if not terrain:
        return -vertical
    v = (points + np.asarray(travel - soles.origin)) @ np.asarray(soles.axis.to_matrix())
    x, z = v[:, 0]/soles.scale, -v[:, 1]/soles.scale
    heights = np.full(len(v), float(terrain.get("base", 0.)))
    for box in terrain.get("boxes", ()):
        u, y, w = box["center"]
        width, depth = box["size"]
        angle = math.radians(box.get("yaw", 0.))
        c, s = math.cos(angle), math.sin(angle)
        dx, dz = x-u, z-w
        inside = ((np.abs(c*dx-s*dz) <= width*.5 + 1.e-7 + margin) &
                  (np.abs(s*dx+c*dz) <= depth*.5 + 1.e-7 + margin))
        heights[inside] = np.maximum(heights[inside], y)
    return heights * soles.scale-vertical


class Patch:
    """Relative vertex positions as a linear combination of global joint rotations."""

    def __init__(self, base, names, rest, parents, points, weights, faces=None, knee=False):
        self.base = base
        self.names = tuple(names)
        self.rest = points
        self.faces = faces
        self.owner = np.argmax(weights, axis=1)
        coeff = np.zeros((len(points), len(names), 3))
        for i, n in enumerate(names):
            w = weights[:, i:i+1]
            if knee or parents.get(base) == n:
                # Both participating bones share the same hinge in pose space.
                coeff[:, i] = w * (points - np.asarray(rest[base]))
                continue
            coeff[:, i] += w * (points - np.asarray(rest[n]))
            while n != base:
                parent = parents[n]
                coeff[:, names.index(parent)] += w * np.asarray(rest[n]-rest[parent])
                n = parent
        self.coeff = coeff.reshape(len(points), -1)

    def offsets(self, rot):
        m = np.asarray([tuple(row) for n in self.names for row in rot[n].to_matrix().transposed()])
        return np.einsum("ij,jk->ik", self.coeff, m, optimize=False)

    def lowest(self, rot, up):
        projections = np.asarray([tuple(rot[n].inverted() @ up) for n in self.names]).ravel()
        return float(np.einsum("ij,j->i", self.coeff, projections, optimize=False).min())

    def clearance(self, soles, ankle, rot, terrain, travel, margin=0.):
        if not terrain:
            return (ankle+travel).dot(soles.up) + self.lowest(rot, soles.up) - self.ground
        points = self.offsets(rot) + np.asarray(ankle)
        return float((points @ np.asarray(soles.up) - self.ground -
                      ground_cloud(soles, terrain, points, travel, margin)).min())


def target_mesh(rig, transfer):
    """Unmapped twist helpers inherit the nearest animated joint for prediction."""
    inverse = {v: k for k, v in transfer.names.items()}
    joints = tuple(transfer.names)
    pieces, weights, triangles, objects = [], [], [], []
    count = 0
    for obj in bpy.context.view_layer.objects:
        if obj.type != "MESH" or not obj.visible_get() or obj.find_armature() != rig:
            continue
        indices = {}
        for group in obj.vertex_groups:
            bone = rig.data.bones.get(group.name)
            if not bone or not bone.use_deform:
                continue
            target = next((inverse[b.name] for b in (bone, *bone.parent_recursive)
                           if b.name in inverse), None)
            if target:
                indices[group.index] = joints.index(target)
        if not indices:
            continue
        verts = obj.data.vertices
        data = np.zeros((len(verts), len(joints)), dtype=np.float32)
        for vertex in verts:
            for group in vertex.groups:
                if group.group in indices and group.weight > .00001:
                    data[vertex.index, indices[group.group]] += group.weight
        select = np.flatnonzero(data.max(axis=1) > 0) if len(verts) else []
        if not len(select):
            continue
        p = np.empty((len(verts), 3), dtype=np.float32)
        verts.foreach_get("co", p.ravel())
        matrix = np.asarray(rig.matrix_world.inverted() @ obj.matrix_world)
        pieces.append(p @ matrix[:3, :3].T + matrix[:3, 3])
        weights.append(data)
        obj.data.calc_loop_triangles()
        tri = np.empty((len(obj.data.loop_triangles), 3), dtype=np.int32)
        obj.data.loop_triangles.foreach_get("vertices", tri.ravel())
        triangles.append(tri + count)
        objects.append((obj, count, len(verts)))
        count += len(verts)
    if not pieces:
        return None
    return np.vstack(pieces), np.vstack(weights), np.vstack(triangles), joints, objects


class ContactGeometry:
    def __init__(self, rig, transfer, soles):
        self.feet, self.knees, self.hands, self.palms, self.tips = {}, {}, {}, {}, {}
        self.ground = soles.origin.dot(soles.up)
        self.info = {}
        self.objects = []
        mesh = target_mesh(rig, transfer)
        if not mesh:
            return
        p, w, tri, joints, self.objects = mesh
        rest, scale = transfer.rest, transfer.scale
        floor = []

        def patch(base, candidates, radius, knee=False, hinge=None):
            names = tuple(n for n in candidates if n in joints)
            weight = np.asarray(w[:, [joints.index(n) for n in names]], dtype=float)
            total = weight.sum(axis=1)
            close = np.linalg.norm(p-np.asarray(rest[base]), axis=1) <= radius*scale
            active = (total > .5) & close
            if np.count_nonzero(active) < 10:
                return None
            if hinge and hinge in joints:
                # Preserve the actual forearm influences along the wrist
                # seam without adding vertices outside the hand patch.
                names += (hinge,)
                weight = np.column_stack((weight, w[:, joints.index(hinge)]))
                total = weight.sum(axis=1)
            indices = np.cumsum(active, dtype=np.int32)-1
            faces = indices[tri[active[tri].all(axis=1)]]
            result = Patch(base, names, rest, transfer.parents, p[active],
                           weight[active]/total[active, None], faces, knee=knee)
            result.indices = np.flatnonzero(active)
            return result

        for side in SIDES:
            ankle = side+"Foot"
            shoe = patch(ankle, [ankle, side+"Toes"], .5)
            if shoe:
                shoe.ground = float((shoe.rest @ np.asarray(soles.up)).min())
                if .008 < (rest[ankle].dot(soles.up)-shoe.ground)/scale < .3:
                    self.feet[side] = shoe
                    floor.append(shoe.ground)
            knee = side+"LowerLeg"
            pad = patch(knee, [side+"UpperLeg", knee], .135, knee=True)
            if pad:
                self.knees[side] = pad
            wrist = side+"Hand"
            fingers = [side+d+str(i) for d in DIGITS for i in (1, 2, 3)]
            hand = patch(wrist, [wrist, *fingers], .36)
            if hand:
                self.hands[side] = hand
                self.palms[side] = patch(wrist, [wrist, *fingers], .36, hinge=side+"LowerArm")
            for digit in DIGITS:
                n, prev = side+digit+"3", side+digit+"2"
                if not hand or n not in joints or prev not in joints:
                    continue
                # Predict a terminal landmark using the preceding measured
                # segment, then snap it to the actual distal skin.
                length = (rest[n]-rest[prev]).length
                ratio = length/(xyz(BIND[n])-xyz(BIND[prev])).length
                tangent = transfer.align[n].inverted() @ transfer.axis @ (xyz(TIPS[n])-xyz(BIND[n]))
                predicted = tangent * ratio
                selected = np.flatnonzero(hand.owner == hand.names.index(n))
                if not len(selected):
                    continue
                delta = hand.rest[selected]-np.asarray(rest[n]+predicted)
                index = int(selected[np.argmin(np.einsum("ij,ij->i", delta, delta))])
                tip = Vector(hand.rest[index])-rest[n]
                if .25*length <= tip.length <= 1.8*length and tip.dot(predicted) > 0:
                    self.tips[n] = (index, tip)
            self.info[side.lower()] = {
                "shoe_vertices": len(shoe.rest) if side in self.feet else 0,
                "knee_vertices": len(pad.rest) if pad else 0,
                "hand_vertices": len(hand.rest) if hand else 0,
                "distal_landmarks": [d for d in DIGITS if side+d+"3" in self.tips],
            }
        if floor:
            self.ground = min(floor)


def source_knee(path, side):
    """Use the precise authored pad clearance for low kneeling motions."""
    from glb_io import read_glb
    doc, arrays = read_glb(path)
    if not doc.get("skins") or not doc.get("meshes"):
        return None
    joints = [doc["nodes"][k]["name"] for k in doc["skins"][0]["joints"]]
    names = (side+"UpperLeg", side+"LowerLeg")
    if any(n not in joints for n in names):
        return None
    base = side+"LowerLeg"
    rest = {n: xyz(BIND[n]) for n in names}
    points, weights = [], []
    for model in doc.get("meshes", []):
        for primitive in model["primitives"]:
            attr = primitive["attributes"]
            if not all(key in attr for key in ("POSITION", "JOINTS_0", "WEIGHTS_0")):
                continue
            p = np.array(arrays(attr["POSITION"]))[:, [0, 2, 1]] * (1., -1., 1.)
            ids, w = np.asarray(arrays(attr["JOINTS_0"])), np.asarray(arrays(attr["WEIGHTS_0"]))
            data = np.column_stack([(w*(ids == joints.index(n))).sum(axis=1) for n in names])
            total = data.sum(axis=1)
            active = (total > .5) & (np.linalg.norm(p-np.asarray(rest[base]), axis=1) <= .135)
            if active.any():
                points.append(p[active])
                weights.append(data[active]/total[active, None])
    return Patch(base, names, rest, {}, np.vstack(points), np.vstack(weights), knee=True) if points else None
