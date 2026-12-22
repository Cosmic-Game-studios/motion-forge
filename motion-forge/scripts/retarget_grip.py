"""Fit an articulated, skinned hand to a rigid prop in its local frame.

All calculations in the optimiser use millimetres of unscaled prop geometry.
Each interval keeps a constant wrist correction in the object's coordinate
frame. The prop and both handles always retain one shared transform.
"""
import math
import numpy as np
from mathutils import Quaternion, Vector
from hand_bind import TIPS
from kinematics import BIND
from retarget_fingers import apply_delta, crossings_at, ease, hand_frame_delta
from retarget_surfaces import DIGITS, xyz

GLTF_TO_BLENDER = Quaternion((1., 0., 0.), math.pi*.5)


def object_frame(contact, clip, i):
    p, q = clip["poses"][i]
    row = clip["prop"]["transforms"][i]
    qa = Quaternion((row[6], *row[3:6])).normalized()
    center = p["Root"] + q["Root"] @ xyz(row)
    tr = contact.tr
    origin = contact.soles.origin + tr.scale*(tr.axis @ center)
    return origin, (tr.axis @ q["Root"] @ GLTF_TO_BLENDER @ qa).normalized()


class Pieces:
    def __init__(self, prop):
        from prop_check import Solid
        from props import collision_parts
        self.items = collision_parts(prop["model"], prop.get("geometry"))
        self.solids = [Solid(i, item) for i, item in enumerate(self.items)]

    def depth(self, points, faces, best=0.):
        """Check whole triangles, not just vertices, against convex pieces."""
        tri = points[faces]
        if not len(tri):
            return best, None
        low, high = tri.min(axis=1), tri.max(axis=1)
        p0, p1 = low.min(axis=0), high.max(axis=0)
        hit = None
        for solid in self.solids:
            if (p0 > solid.high-best).any() or (p1 < solid.low+best).any():
                continue
            mask = np.flatnonzero(((low < solid.high-best) & (high > solid.low+best)).all(axis=1))
            if not len(mask):
                continue
            result = solid.deeper_than(tri[mask], best)
            if result is not None:
                best, index, weights = result
                v = weights @ tri[mask[index]]
                normal = solid.normal[:, (v @ solid.normal-solid.offset).argmax()]
                hit = faces[mask[index]], weights, solid.section, normal
        return best, hit


class Fit:
    """Linearised contact constraints with measured link lengths and skin weights."""

    def __init__(self, contact, clip, mark, section, pieces, index, rot):
        from interaction_surface import required_pads
        self.side = side = mark["side"].title()
        self.hand = side+"Hand"
        self.patch = patch = contact.geo.hands[side]
        self.pieces = pieces
        self.section = section
        self.pads = required_pads(mark)
        self.unit = 1000./contact.tr.scale
        self.metres = contact.soles.metres
        origin, self.frame = object_frame(contact, clip, index)
        self.matrix = np.asarray(self.frame.to_matrix())
        self.wrist = np.asarray(self.frame.inverted() @ (clip["wrists"][index][side]["goal"]-origin))*self.unit
        self.center = center = np.asarray(mark["center"])*1000.
        self.before = {n: rot[n] for n in patch.names}
        self.owners = np.asarray([n[len(side):].rstrip("123").replace("Hand", "Palm")
                                  for n in patch.names])[patch.owner]
        self.available = [pad for pad in self.pads if (self.owners == pad).any()]
        rest = contact.rest
        sizes = [(rest[n]-rest[self.hand]).length/((xyz(BIND[n])-xyz(BIND[self.hand])).length*contact.tr.scale)
                 for n in (side+d+"1" for d in DIGITS[1:]) if n in rest]
        ratio = float(np.clip(np.median(sizes), .68, 1.42)) if sizes else 1.
        self.shift = (self.wrist-center)*(ratio-1.)
        self.dofs = []
        for digit in DIGITS:
            chain = [side+digit+str(i) for i in (1, 2, 3)]
            if any(k not in self.before for k in chain):
                continue
            a, b, c = chain
            first = rot[a] @ (rest[b]-rest[a])
            second = rot[b] @ (rest[c]-rest[b])
            hinge = first.cross(second).normalized()
            if hinge.length_squared < .5:
                toward = self.frame @ Vector(center-self.wrist)
                hinge = first.cross(toward).normalized()
            if hinge.length_squared < .5:
                continue
            for j, (gain, limit) in enumerate(((6., 23.), (9., 32.), (8., 23.))):
                self.dofs.append((chain[j:], hinge, gain, limit))
            other = hinge.cross(first).normalized()
            self.dofs.append((chain, other, 6. if digit == "Thumb" else 1.7,
                              21. if digit == "Thumb" else 5.))
        self.gains = np.asarray([4., 4., 4.]+[math.radians(d[2]) for d in self.dofs])
        self.limit = np.asarray([18., 18., 18.]+[math.radians(d[3]) for d in self.dofs])
        self.faces = patch.faces
        self.extra = []
        self.separators = self.separation_planes()

    def press(self, contact, clip, index, mark):
        """A single fingertip follows the button. Never treat it as a handle."""
        key = self.side+"Index3"
        i, _ = contact.geo.tips[key]
        p, q = clip["poses"][index]
        source_tip = p[key]+q[key] @ (xyz(TIPS[key])-xyz(BIND[key]))
        origin, rotation = object_frame(contact, clip, index)
        desired = contact.soles.origin+(contact.tr.axis @ source_tip)*contact.tr.scale
        point = np.asarray(rotation.inverted() @ (desired-origin))*self.unit
        cloud = self.patch.offsets(self.before) @ self.matrix*self.unit+self.wrist
        shift = point-cloud[i]
        normal = np.asarray(mark.get("normal", (0., 0., 0.)), dtype=float)
        faces = self.faces[np.count_nonzero(self.owners[self.faces] == "Index", axis=1) >= 2]
        if len(faces) and .99 < np.linalg.norm(normal) < 1.01:
            from interaction_surface import closest_pair
            surface = cloud[faces]+shift
            _, _, nearest, _ = closest_pair(surface, np.broadcast_to(self.center, surface.shape))
            # Use the actual pad contour. The small clearance is expressed
            # in object coordinates and scales along with the button.
            shift += self.center+.15*normal-nearest
        # A corrupt marker or a grossly dissimilar hand should be reviewed
        # rather than displacing an unrelated arm by an arbitrary distance.
        shift *= min(1., 75./max(1.e-9, float(np.linalg.norm(shift))))
        depth, _ = self.pieces.depth(cloud+shift, self.faces)
        distance = float(np.linalg.norm(cloud[i]+shift-self.center))
        return Vector(shift)/self.unit, {}, dict(
            predicted_depth_mm=depth, vertex_offsets_mm={"Index": distance},
            predicted_crossings=crossings_at(self.patch, self.before, self.metres), missing_pads=[])

    def separation_planes(self):
        """Opposing fingertips can meet beyond a narrow handle.

        Derive a separating normal from the uncorrected contact frame. Keep
        this constraint independent of the common wrist translation.
        """
        points = self.patch.offsets(self.before) @ self.matrix*self.unit
        groups = {}
        for digit in DIGITS:
            names = [self.side+digit+str(i) for i in (2, 3)]
            select = [self.patch.names.index(n) for n in names if n in self.patch.names]
            indices = np.flatnonzero(np.isin(self.patch.owner, select))
            if len(indices):
                groups[digit] = indices
        out = []
        if "Thumb" not in groups:
            return out
        left = groups["Thumb"]
        a = points[left]
        for name, right in groups.items():
            if name == "Thumb":
                continue
            b = points[right]
            center = a.mean(axis=0)-b.mean(axis=0)
            if np.linalg.norm(center) > 61.:
                continue
            # Maximise the signed separation of both support planes on S².
            normal = center/max(1.e-9, np.linalg.norm(center))
            distance, best = -math.inf, normal
            for j in range(64):
                v = a[(a @ normal).argmin()]-b[(b @ normal).argmax()]
                gap = v @ normal
                if gap > distance:
                    distance, best = gap, normal
                normal = normal + (v-gap*normal)*(.08/(j+4.)**.71)
                normal /= max(1.e-9, np.linalg.norm(normal))
            out.append((left, right, best))
        return out

    def pose(self, state):
        rot = self.before.copy()
        for angle, (chain, axis, _, _) in zip(state[3:], self.dofs):
            turn = Quaternion(axis, float(angle))
            for k in chain:
                rot[k] = (turn @ rot[k]).normalized()
        return rot

    def geometry(self, state):
        rot = self.pose(state)
        matrices = np.asarray([np.asarray(rot[n].to_matrix()).T for n in self.patch.names])
        vectors = np.einsum("ijk,jkl->ijl", self.patch.coeff.reshape(-1, len(matrices), 3),
                            matrices @ self.matrix)*self.unit
        if self.extra:
            vectors = np.concatenate((vectors, [np.einsum("i,ijk->jk", w, vectors[ids])
                                                for ids, w in self.extra]))
        cloud = vectors.sum(axis=1)+(self.wrist+self.shift+state[:3])
        return rot, vectors, cloud

    def distances(self, cloud):
        d = np.full(len(cloud), np.inf)
        handle = d.copy()
        direction = np.zeros_like(cloud)
        hn = np.zeros_like(cloud)
        for solid in self.pieces.solids:
            grip = solid.section == self.section
            extent = 14. if grip else .20
            ids = np.flatnonzero(((cloud < solid.high+extent)&(cloud > solid.low-extent)).all(axis=1))
            if not len(ids):
                continue
            signed = cloud[ids] @ solid.normal-solid.offset
            where = signed.argmax(axis=1)
            gap = signed[np.arange(len(ids)), where]
            use = gap < d[ids]
            d[ids[use]] = gap[use]
            direction[ids[use]] = solid.normal[:, where[use]].T
            if grip:
                use = gap < handle[ids]
                handle[ids[use]] = gap[use]
                hn[ids[use]] = solid.normal[:, where[use]].T
        return d, direction, handle, hn

    def constraints(self, cloud):
        d, direction, handle, hn = self.distances(cloud)
        ids = np.flatnonzero(d < .12)
        if len(ids) > 160:
            ids = ids[np.argsort(d[ids])[:160]]
        indices = list(ids)
        axes = list(direction[ids])
        errors = list(.14-d[ids])
        weights = [1.]*len(ids)
        gaps = {}
        for pad in self.available:
            which = np.flatnonzero(self.owners == pad)
            k = which[handle[which].argmin()]
            if np.isfinite(handle[k]):
                gaps[pad] = float(handle[k])
                indices.append(k)
                axes.append(hn[k])
                errors.append(.16-handle[k])
                weights.append(1.7)
        return np.asarray(indices, int), np.asarray(axes), np.asarray(errors), np.asarray(weights), gaps, float(d.min())

    def jacobian(self, vectors, indices, normals):
        jac = np.zeros((len(indices), len(self.gains)))
        jac[:, :3] = normals
        selected = vectors[indices]
        for j, (chain, axis, _, _) in enumerate(self.dofs, 3):
            lever = selected[:, [self.patch.names.index(n) for n in chain]].sum(axis=1)
            tangent = np.cross(np.asarray(axis) @ self.matrix, lever)
            jac[:, j] = np.einsum("ij,ij->i", tangent, normals)
        return jac

    def bounded_step(self, jac, residual, state):
        x = state/self.gains
        upper = self.limit/self.gains
        low, high = np.maximum(-1.5, -upper-x), np.minimum(1.5, upper-x)
        variable = np.ones(len(x), bool)
        step = np.zeros_like(x)
        for _ in range(len(x)):
            active = jac[:, variable]
            weight = .06
            rhs = residual-jac[:, ~variable] @ step[~variable]
            step[variable] = np.linalg.solve(active.T @ active + weight*np.eye(active.shape[1]),
                                             active.T @ rhs-weight*x[variable])
            excess = np.maximum(step-high, low-step)
            k = excess.argmax()
            if excess[k] <= 0.:
                break
            step[k] = np.clip(step[k], low[k], high[k])
            variable[k] = False
        return step*self.gains

    def optimise(self, state, steps):
        best_score = math.inf
        optimum = state.copy()
        for j in range(steps):
            _, vectors, cloud = self.geometry(state)
            ids, normals, errors, weights, gaps, low = self.constraints(cloud)
            if not len(ids):
                break
            score = max(0., .12-low)*3.+max((abs(.16-x) for x in gaps.values()), default=0.)
            pairs = []
            for left, right, axis in self.separators:
                a = left[(cloud[left] @ axis).argmin()]
                b = right[(cloud[right] @ axis).argmax()]
                error = .18-(cloud[a]-cloud[b]) @ axis
                if error > 0.:
                    score += 4.*error
                    pairs.append((a, b, axis, error))
            if score < best_score:
                best_score = score
                optimum = state.copy()
            if score < .04:
                break
            jac = self.jacobian(vectors, ids, normals)*self.gains
            jac *= weights[:, None]
            errors *= weights
            if pairs:
                first, second, vectors_n, residual = map(np.asarray, zip(*pairs))
                rows = (self.jacobian(vectors, first, vectors_n)-
                        self.jacobian(vectors, second, vectors_n))*self.gains
                jac = np.vstack((jac, rows*5.))
                errors = np.concatenate((errors, residual*5.))
            step = self.bounded_step(jac, errors, state)
            state = state + step*(.85 if j < steps*.6 else .38)
        return optimum

    def fit(self):
        state = np.zeros(len(self.gains))
        before = self.patch.offsets(self.before) @ self.matrix*self.unit+self.wrist
        *_, gaps, low = self.constraints(before)
        if low >= -.03 and len(gaps) == len(self.available) and max(gaps.values(), default=0.) <= .48:
            self.shift[:] = 0.
        else:
            state = self.optimise(state, 24)
        best = None
        for j in range(6):
            rot, _, points = self.geometry(state)
            depth, hit = self.pieces.depth(points, self.faces)
            _, _, _, _, gaps, _ = self.constraints(points)
            error = max(gaps.values(), default=0.)
            score = depth*2.+max(0., error-.30)+10.*len(set(self.available)-set(gaps))
            if best is None or score < best[0]:
                count = crossings_at(self.patch, rot, self.metres)
                score += .5*(count or 0)
                if best is None or score < best[0]:
                    best = score, state, rot, depth, gaps, count
            if best[0] <= .15 or j == 5:
                break
            if hit:
                self.extra.append(hit[:2])
            if j in (1, 3) and best[0] > .55:
                state = np.zeros(len(state))
                state[:3] = np.clip(-self.shift*.56, -10., 10.)
                state[1] = -4. if j == 1 else 4.
            state = self.optimise(state, 18)
        _, state, rot, depth, gaps, count = best
        shape = hand_frame_delta(self.before, rot, self.hand)
        shift = Vector(self.shift+state[:3])/self.unit
        return shift, shape, dict(
            predicted_depth_mm=depth, vertex_offsets_mm=gaps,
            predicted_crossings=count,
            missing_pads=[p for p in self.pads if p not in gaps])


def clear_approach(contact, clip, samples, fps, pieces, fit, indices):
    """Displace the free path around the prop, leaving loaded samples rigid.

    Spread a detected collision over a short compact time kernel. Re-evaluate
    on the shifted trajectory as another piece can become the limiting one.
    """
    rows = []
    for i in indices:
        row = clip["wrists"][i].get(fit.side)
        if not row or row["weight"] < .99999:
            continue
        origin, frame = object_frame(contact, clip, i)
        wrist = np.asarray(frame.inverted() @ (row["goal"]-origin))*fit.unit
        points = fit.patch.offsets(samples[i][1]) @ np.asarray(frame.to_matrix())*fit.unit+wrist
        rows.append((i, row, frame, points))
    if not rows:
        return 0.
    offsets = np.zeros((len(rows), 3))
    radius = max(2, round(.10*fps))
    maximum = 0.
    for sweep in range(3):
        hits = 0
        for k in (range(len(rows)) if sweep != 1 else reversed(range(len(rows)))):
            i, _, _, cloud = rows[k]
            depth, hit = pieces.depth(cloud+offsets[k], fit.faces, best=.16)
            if not hit:
                continue
            hits += 1
            step = min(depth+.06, 8.)*hit[3]
            for j in range(max(0, k-radius), min(len(rows), k+radius+1)):
                d = abs(rows[j][0]-i)
                if d >= radius:
                    continue
                # The correction fades to zero towards the hard grip.
                taper = min(1., (len(rows)-j)/(len(rows)-k))
                new = offsets[j]+step*(taper*math.cos(math.pi*d/(2*radius))**2)
                offsets[j] = new*min(1., 16./max(1.e-9, np.linalg.norm(new)))
        if not hits:
            break
    for (_, row, frame, _), v in zip(rows, offsets):
        maximum = max(maximum, float(np.linalg.norm(v)))
        row["goal"] += (frame @ Vector(v))/fit.unit
    return maximum


def grip(contact, clip, samples, fps, enabled=True):
    """Solve each closed interval, including repeated grabs by one hand."""
    prop = clip.get("prop")
    if not prop:
        return
    from interaction_surface import intervals
    from props import MODELS
    report = clip["grip_fit"] = []
    if not prop.get("model") or not (prop.get("grips") or prop.get("contacts")):
        report.append(dict(skipped="missing_geometry_or_grips"))
        return
    if prop["model"] not in MODELS and not prop.get("geometry"):
        report.append(dict(skipped="unknown_prop_geometry"))
        return
    if len(prop.get("transforms", [])) != len(samples):
        raise ValueError("A prop requires one transform per pose.")
    pieces = Pieces(prop)
    windows = list(intervals(clip, clip["last"]/fps, pieces.items))
    for mark, section, _ in windows:
        side = mark["side"].title()
        press = mark.get("shape") == "press"
        start = max(0, math.ceil(mark["start"]*fps-1.e-5))
        end = min(clip["last"], math.floor(mark["end"]*fps+1.e-5))
        entry = dict(side=side, section=section, first=start, last=end, shape=mark.get("shape", "grip"),
                     fit_enabled=enabled)
        if press:
            entry["center_m"] = mark["center"]
        report.append(entry)
        if side not in contact.geo.hands:
            entry["skipped"] = "missing_hand_surface"
            continue
        patch = contact.geo.hands[side]
        if (not len(patch.faces) or (press and side+"Index3" not in contact.geo.tips) or
                (not press and not any(n.startswith(side+"Thumb") for n in patch.names))):
            entry["skipped"] = "missing_finger_surface"
            continue
        active = [i for i in range(start, end+1) if clip["wrists"][i].get(side, {}).get("weight", 0.) > .99999]
        if not active:
            entry["skipped"] = "no_full_weight_sample"
            continue
        index = active[len(active)//2]
        if not enabled:
            entry.update(reference_frame=index, local_wrist_shift_m=[0., 0., 0.])
            continue
        fit = Fit(contact, clip, mark, section, pieces, index, samples[index][1])
        shift, shape, details = fit.press(contact, clip, index, mark) if press else fit.fit()
        world_scale = contact.tr.scale*contact.soles.metres
        details["predicted_depth_mm"] *= world_scale
        details["vertex_offsets_mm"] = {p: d*world_scale for p, d in details["vertex_offsets_mm"].items()}
        entry.update(details, reference_frame=index,
                     local_wrist_shift_m=[float(x/contact.tr.scale) for x in shift])
        same = [other for other, _, _ in windows if other is not mark and other["side"] == mark["side"]]
        margin = max(1, round(.62*fps))
        left = min([margin]+[max(1, int((start-other["end"]*fps)*.5))
                             for other in same if other["end"] <= mark["start"]])
        right = min([margin]+[max(1, int((other["start"]*fps-end)*.5))
                              for other in same if other["start"] >= mark["end"]])
        for i in range(max(0, start-left), min(len(samples), end+right+1)):
            row = clip["wrists"][i].get(side)
            if not row:
                continue
            u = max(0., (start-i)/left, (i-end)/right)
            factor = 1.-ease((u-.56)/.44)
            _, frame = object_frame(contact, clip, i)
            row.setdefault("requested", row["goal"])
            row["goal"] = row["goal"] + (frame @ shift)*factor
            apply_delta(samples[i][1], fit.hand, shape, 1.-ease((u-.18)/.42))
        pre = range(max(0, start-left), start)
        post = range(min(len(samples)-1, end+right), end, -1)
        correction = max(clear_approach(contact, clip, samples, fps, pieces, fit, path)
                         for path in (pre, post))
        entry["approach_correction_mm"] = round(correction*world_scale, 5)
