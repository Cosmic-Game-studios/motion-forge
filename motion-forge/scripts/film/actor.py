"""Read the embedded, synchronously sampled Motion Forge GLB format."""
from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path
import struct
import numpy as np


def parse_glb(source):
    if len(source) < 28:
        raise ValueError("Unvollständige GLB-Datei.")
    magic, version, length, js_size, js_tag = struct.unpack_from("<4sIII4s", source)
    if (magic, version, length, js_tag) != (b"glTF", 2, len(source), b"JSON"):
        raise ValueError("Es wird eine binäre glTF-Datei der Version 2 benötigt.")
    bin_size, bin_tag = struct.unpack_from("<I4s", source, 20 + js_size)
    if bin_tag != b"BIN\0" or 28 + js_size + bin_size != len(source):
        raise ValueError("Die GLB muss die Daten in einem Binärblock enthalten.")
    doc = json.loads(source[20:20 + js_size])
    if len(doc["buffers"]) != 1 or "uri" in doc["buffers"][0]:
        raise ValueError("Externe Puffer werden nicht unterstützt.")
    blob = memoryview(source)[28 + js_size:]

    def array(i):
        desc = doc["accessors"][i]
        view = doc["bufferViews"][desc["bufferView"]]
        dim = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}[desc["type"]]
        fmt = {5121: "u1", 5123: "<u2", 5125: "<u4", 5126: "<f4"}[desc["componentType"]]
        dtype = np.dtype(fmt)
        size = dim * dtype.itemsize
        stride = view.get("byteStride", size)
        local = desc.get("byteOffset", 0)
        count = desc["count"]
        end = local + (count - 1) * stride + size
        if ("sparse" in desc or view.get("buffer", 0) != 0 or count <= 0 or
                stride < size or local < 0 or end > view["byteLength"]):
            raise ValueError("Unzulässige oder nicht unterstützte GLB-Daten.")
        result = np.ndarray((count, dim), dtype=dtype, buffer=blob,
                            offset=view.get("byteOffset", 0) + local,
                            strides=(stride, dtype.itemsize))
        if desc.get("normalized") and desc["componentType"] != 5126:
            return result.astype("f4") / np.iinfo(dtype).max
        return result

    return doc, array


def rotation_matrices(quaternions):
    q = quaternions / np.maximum(np.linalg.norm(quaternions, axis=1, keepdims=True), 1e-14)
    x, y, z, w = q.T
    result = np.array([
        [1 - 2*(y*y + z*z), 2*(x*y - z*w), 2*(x*z + y*w)],
        [2*(x*y + z*w), 1 - 2*(x*x + z*z), 2*(y*z - x*w)],
        [2*(x*z - y*w), 2*(y*z + x*w), 1 - 2*(x*x + y*y)],
    ])
    return result.transpose(2, 0, 1)


def event_intervals(events, duration):
    """Use embedded contact events when no matching JSON report is available."""
    result = {}
    for side in ("left", "right"):
        events_for_side = sorted(
            (float(e["time"]), e["event"]) for e in events
            if e.get("side") == side and e.get("event") in ("foot_down", "foot_up")
        )
        ranges = []
        start = 0. if events_for_side and events_for_side[0][1] == "foot_up" else None
        for t, kind in events_for_side:
            if kind == "foot_down":
                start = t
            elif start is not None:
                ranges.append([start, t])
                start = None
        if start is not None:
            ranges.append([start, duration])
        result[side] = ranges
    return result if any(result.values()) else {}


class Actor:
    """One skinned mesh and its baked local-space translation/rotation tracks."""

    def __init__(self, path, meta=None, no_meta=False):
        self.path = Path(path).resolve()
        source = self.path.read_bytes()
        doc, array = parse_glb(source)
        self.clips = {}
        self.details = {}
        self.has_report = False
        report = Path(meta) if meta else self.path.with_suffix(".json")
        if not no_meta and (meta or report.is_file()):
            data = json.loads(report.read_text(encoding="utf-8-sig"))
            expected = data.get("glb_sha256")
            if expected and hashlib.sha256(source).hexdigest() != expected:
                raise ValueError("GLB und JSON stimmen nicht überein. Passenden Bericht wählen "
                                 "oder ohne Bericht mit --no-meta rendern.")
            self.details = {c["name"]: c for c in data["clips"]}
            self.has_report = True
        self._skeleton(doc, array)
        self._geometry(doc, array)
        self._props(doc)
        self._terrain()
        for i, track in enumerate(doc.get("animations", [])):
            self._animation(i, track, array)
        if not self.clips:
            raise ValueError("Keine Animationen in der GLB-Datei.")

    def _skeleton(self, doc, array):
        nodes = doc["nodes"]
        skin = doc["skins"][0]
        self.joints = np.asarray(skin["joints"], dtype=int)
        self.nj = len(self.joints)
        if self.nj < 1 or self.nj > 64 or min(self.joints) < 0 or max(self.joints) >= len(nodes):
            raise ValueError("Ungültiges Skelett oder mehr als 64 Gelenke.")
        self.invbind = array(skin["inverseBindMatrices"]).reshape(-1, 4, 4).transpose(0, 2, 1)
        if len(self.invbind) != self.nj or not np.isfinite(self.invbind).all():
            raise ValueError("Ungültige Bindematrizen.")
        if any("matrix" in n for n in nodes):
            raise ValueError("Der Renderer benötigt lokale TRS-Transformationen.")
        self.bones = {n.get("name", str(i)): i for i, n in enumerate(nodes)}
        self.root = self.bones.get("Root", self.joints[0])
        self.t0 = np.array([n.get("translation", [0, 0, 0]) for n in nodes], dtype="f8")
        self.q0 = np.array([n.get("rotation", [0, 0, 0, 1]) for n in nodes], dtype="f8")
        self.scale = np.array([n.get("scale", [1, 1, 1]) for n in nodes], dtype="f8")
        self.links = []
        seen = set()

        def children(i):
            if i in seen or not 0 <= i < len(nodes):
                raise ValueError("Ungültige Knochenhierarchie.")
            seen.add(i)
            for child in nodes[i].get("children", []):
                self.links.append((i, child))
                children(child)

        for root in doc["scenes"][doc.get("scene", 0)]["nodes"]:
            children(root)

    def _geometry(self, doc, array):
        meshes = [n["mesh"] for n in doc["nodes"] if n.get("skin") == 0 and "mesh" in n]
        if len(meshes) != 1:
            raise ValueError("Eine Figur mit genau einem skinned Mesh wird benötigt.")
        vertices, indices = [], []
        offset = 0
        for prim in doc["meshes"][meshes[0]]["primitives"]:
            attrs = prim["attributes"]
            p, n, j, w = [array(attrs[k]) for k in ("POSITION", "NORMAL", "JOINTS_0", "WEIGHTS_0")]
            idx = array(prim["indices"]).reshape(-1)
            if (prim.get("mode", 4) != 4 or len(idx) % 3 or idx.dtype.kind != "u" or
                    idx.max() >= len(p) or j.dtype.kind != "u" or j.max() >= self.nj or
                    j.shape[1] != 4 or w.shape != j.shape or p.shape != n.shape or p.shape[1] != 3):
                raise ValueError("Ungültige Geometrie, Indizes oder Gelenkzuordnungen.")
            mat = doc["materials"][prim["material"]]["pbrMetallicRoughness"]
            color = mat.get("baseColorFactor", [1., 1., 1., 1.])[:3]
            props = [*color, mat.get("roughnessFactor", 1.), mat.get("metallicFactor", 1.)]
            vertices.append(np.column_stack([p, n, j, w, np.tile(props, (len(p), 1))]))
            indices.append(idx.astype("u4") + offset)
            offset += len(p)
        self.vertices = np.ascontiguousarray(np.concatenate(vertices), dtype="f4")
        self.triangles = np.ascontiguousarray(np.concatenate(indices), dtype="u4")
        if self.vertices.shape[1] != 19 or not np.isfinite(self.vertices).all():
            raise ValueError("Unvollständige oder ungültige Vertexdaten.")

    def _props(self, doc):
        """One virtual child of Root drives whichever rigid mesh a clip uses."""
        self.body_end = len(self.vertices)
        self.body_indices = len(self.triangles)
        self.prop_meshes = {}
        self.prop_node = None
        models = {}
        for i, item in enumerate(doc.get("animations", [])):
            name = item.get("name") or f"Clip {i+1}"
            prop = self.details.get(name, {}).get("prop")
            if prop is None:
                continue
            if not isinstance(prop, dict) or not isinstance(prop.get("model"), str):
                raise ValueError(f"Unvollständige Objektbeschreibung für {name!r}.")
            model=prop["model"]
            if model in models and prop.get("geometry")!=models[model]:
                raise ValueError(f"Widersprüchliche Geometrie für {model!r}.")
            models[model]=prop.get("geometry")
        if not models:
            return
        if self.nj >= 64:
            raise ValueError("Mit einer Requisite sind höchstens 63 Skelettgelenke möglich.")

        # Always load the generator shipped beside film/, never code from a GLB
        # or metadata directory. Custom props only supply geometric values.
        path = Path(__file__).resolve().parents[1] / "props.py"
        spec = importlib.util.spec_from_file_location("motion_forge_props", path)
        props = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(props)
        vertices, triangles = [self.vertices], [self.triangles]
        v, t = self.body_end, self.body_indices
        for model in models:
            start_v, start_t = v, t
            materials, parts = props.build(model, models[model])
            for part in parts:
                m = materials[part["material"]]
                p = part["positions"]
                attrs = [self.nj, 0, 0, 0, 1., 0., 0., 0., *props.linear_color(m["color"]),
                         m["roughness"], m["metallic"]]
                vertices.append(np.column_stack((p, part["normals"], np.tile(attrs, (len(p), 1)))))
                indices = np.asarray(part["triangles"], dtype="u4").reshape(-1)
                triangles.append(indices + v)
                v += len(p)
                t += len(indices)
            self.prop_meshes[model] = (slice(start_v, v), start_t, t-start_t)
        self.vertices = np.ascontiguousarray(np.concatenate(vertices), dtype="f4")
        self.triangles = np.ascontiguousarray(np.concatenate(triangles), dtype="u4")
        self.prop_node = len(self.t0)
        self.links.append((self.root, self.prop_node))
        self.t0 = np.vstack((self.t0, [0., 0., 0.]))
        self.q0 = np.vstack((self.q0, [0., 0., 0., 1.]))
        self.scale = np.vstack((self.scale, [1., 1., 1.]))
        self.joints = np.append(self.joints, self.prop_node)
        self.invbind = np.concatenate((self.invbind, np.eye(4)[None]))
        self.nj += 1

    def _terrain(self):
        """One identity joint keeps all stage boxes stationary in world space."""
        self.stage_ranges={}
        entries={k:d['terrain'] for k,d in self.details.items() if d.get('terrain',{}).get('boxes')}
        if not entries:return
        if self.nj>=64:raise ValueError('Für das Gelände wird ein freier Platz in der Matrixpalette benötigt.')
        path=Path(__file__).resolve().parents[1]/'stage_mesh.py'
        spec=importlib.util.spec_from_file_location('motion_forge_stage',path)
        stage=importlib.util.module_from_spec(spec)
        spec.loader.exec_module(stage)
        vertices,triangles=[self.vertices],[self.triangles]
        v,t=len(self.vertices),len(self.triangles)
        for clip,terrain in entries.items():
            first=t
            materials,parts=stage.build(terrain)
            for part in parts:
                m=materials[part['material']]
                srgb=[int(m['color'][j:j+2],16)/255. for j in (1,3,5)]
                linear=[x/12.92 if x<=.04045 else ((x+.055)/1.055)**2.4 for x in srgb]
                attrs=[self.nj,0,0,0,1.,0.,0.,0.,*linear,m['roughness'],m['metallic']]
                positions=part['positions']
                vertices.append(np.column_stack((positions,part['normals'],np.tile(attrs,(len(positions),1)))))
                indices=np.asarray(part['triangles'],dtype='u4').reshape(-1)
                triangles.append(indices+v)
                v+=len(positions)
                t+=len(indices)
            self.stage_ranges[clip]=(first,t-first)
        self.vertices=np.ascontiguousarray(np.concatenate(vertices),dtype='f4')
        self.triangles=np.ascontiguousarray(np.concatenate(triangles),dtype='u4')
        self.joints=np.append(self.joints,len(self.t0))
        self.t0=np.vstack((self.t0,[0.,0.,0.]))
        self.q0=np.vstack((self.q0,[0.,0.,0.,1.]))
        self.scale=np.vstack((self.scale,[1.,1.,1.]))
        self.invbind=np.concatenate((self.invbind,np.eye(4)[None]))
        self.nj+=1

    def draw_ranges(self, clip):
        """Index ranges for the body and the active prop, including shadows."""
        yield 0, self.body_indices
        model = self.clips[clip]["model"]
        if model is not None:
            _, first, count = self.prop_meshes[model]
            yield first, count
        if clip in self.stage_ranges:yield self.stage_ranges[clip]

    def visible_vertices(self, model):
        body = self.vertices[:self.body_end]
        if model is None:
            return body
        return np.vstack((body, self.vertices[self.prop_meshes[model][0]]))

    def _animation(self, index, animation, array):
        name = animation.get("name") or f"Clip {index + 1}"
        if name in self.clips:
            raise ValueError(f"Doppelter Animationsname {name!r}.")
        times = array(animation["samplers"][0]["input"])[:, 0].astype("f8")
        if len(times) < 2 or not np.isfinite(times).all() or times[0] != 0 or np.any(np.diff(times) <= 0):
            raise ValueError(f"Unzulässige Zeitstempel in {name!r}.")
        translations = np.tile(self.t0, (len(times), 1, 1))
        rotations = np.tile(self.q0, (len(times), 1, 1))
        for channel in animation["channels"]:
            sampler = animation["samplers"][channel["sampler"]]
            if (sampler.get("interpolation", "LINEAR") != "LINEAR" or
                    not np.array_equal(times, array(sampler["input"])[:, 0])):
                raise ValueError("GLB mit synchron abgetasteten LINEAR-Spuren benötigt.")
            target = channel["target"]
            if target["path"] == "rotation":
                rotations[:, target["node"]] = array(sampler["output"])
            elif target["path"] == "translation":
                translations[:, target["node"]] = array(sampler["output"])
            else:
                raise ValueError("Nur Positions- und Rotationsspuren werden unterstützt.")
        duration = float(times[-1])
        extra = animation.get("extras", {})
        meta = self.details.setdefault(name, {})
        if abs(meta.get("duration", duration) - duration) > .0001:
            raise ValueError(f"Falsche Cliplänge im Bericht für {name!r}.")
        meta.setdefault("loop", bool(extra.get("loop", False)))
        meta.setdefault("in_place", bool(extra.get("inPlace", False)))
        meta.setdefault("duration", duration)
        if "contacts" not in meta:
            meta["contacts"] = event_intervals(extra.get("events", []), duration)
        if meta["contacts"]:
            for side in ("left", "right"):
                for start, end in meta["contacts"][side]:
                    if not 0 <= start <= end <= duration + .0001:
                        raise ValueError(f"Ungültige Kontaktzeit in {name!r}.")
        trajectory = np.asarray(meta.get("trajectory", []))
        if meta["in_place"] and trajectory.shape == (len(times), 3):
            translations[:, self.root] = trajectory
        if meta.get("terrain"):
            translations[:, self.root, 1] -= meta["terrain"].get("base",0.)
        prop = meta.get("prop")
        model = None
        if prop is not None:
            values = np.asarray(prop["transforms"], dtype="f8")
            if (values.shape != (len(times), 7) or not np.isfinite(values).all() or
                    np.any(np.linalg.norm(values[:, 3:], axis=1) < 1.e-9)):
                raise ValueError(f"Ungültige Objektspur für {name!r}.")
            translations[:, self.prop_node] = values[:, :3]
            rotations[:, self.prop_node] = values[:, 3:] / np.linalg.norm(
                values[:, 3:], axis=1, keepdims=True)
            model = prop["model"]
        if not np.isfinite(translations).all() or not np.isfinite(rotations).all():
            raise ValueError(f"Ungültige Transformationen in {name!r}.")
        distance = np.linalg.norm(np.diff(translations[:, self.root], axis=0), axis=1).sum()
        meta.setdefault("speed", distance / duration)
        self.clips[name] = dict(times=times, duration=duration, T=translations, Q=rotations, model=model)

    def pose(self, clip, t, wrap=True):
        """Return skin transforms, joint locations and horizontal camera travel."""
        a = self.clips[clip]
        end = a["duration"]
        t = max(t, 0.)
        cycles, s = divmod(t, end) if wrap and self.details[clip]["loop"] else (0, min(t, end))
        times = a["times"]
        i = min(max(np.searchsorted(times, s, side="right") - 1, 0), len(times) - 2)
        f = (s - times[i]) / (times[i + 1] - times[i])
        tr = a["T"][i] * (1. - f) + a["T"][i + 1] * f
        tr[self.root] += cycles * (a["T"][-1, self.root] - a["T"][0, self.root])
        qa, qb = a["Q"][i:i + 2]
        dot = np.sum(qa * qb, axis=1, keepdims=True)
        qb = qb * np.where(dot < 0, -1., 1.)
        angle = np.arccos(np.clip(abs(dot), 0., 1.))
        norm = np.maximum(np.sin(angle), 1e-14)
        q = np.where(angle < 1e-5, qa * (1. - f) + qb * f,
                     (qa * np.sin(angle * (1. - f)) + qb * np.sin(angle * f)) / norm)
        world = np.tile(np.eye(4), (len(q), 1, 1))
        world[:, :3, 3] = tr
        world[:, :3, :3] = rotation_matrices(q) * self.scale[:, None, :]
        for i, j in self.links:
            world[j] = world[i] @ world[j]
        root = world[self.root, :3, 3].copy()
        root[1] = 0.
        world[:, :3, 3] -= root
        joints = {name: world[i, :3, 3] for name, i in self.bones.items()}
        return world[self.joints] @ self.invbind, joints, root
