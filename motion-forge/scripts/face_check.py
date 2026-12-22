"""Check opposing lid and lip margins on the Motion Forge 52-shape face.

Read the exported positions (dense or sparse) and additive morph weights.
All probes are fully attached to Head. Rigid head rotation preserves distance.
This measures contacts, not tooth visibility or the realism of a performance.
"""
import argparse
from bisect import bisect_left
import json
import math
import os
from pathlib import Path
import struct
import sys
import tempfile

from face import CHANNELS, check, pairs


PROBES = ("eyeBlinkLeft", "eyeBlinkRight", "mouthClose")
FULL = .99999


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def load(source):
    """Subset reader for the tightly packed arrays written by face_glb.cjs."""
    data = source.read_bytes()
    magic, version, size, n, kind = struct.unpack_from("<4sIII4s", data)
    check((magic, version, size, kind) == (b"glTF", 2, len(data), b"JSON"), "Keine GLB 2.0.")
    length, kind = struct.unpack_from("<I4s", data, n+20)
    check(kind == b"BIN\0" and length+n+28 == size, "Ungültiger GLB-Datenblock.")
    doc = json.loads(data[20:n+20])
    start = n+28

    def values(view, count, component):
        desc = doc["bufferViews"][view["bufferView"]]
        code = {5121:"B", 5123:"H", 5125:"I", 5126:"f"}[component]
        begin = desc.get("byteOffset", 0) + view.get("byteOffset", 0)
        end = begin + struct.calcsize("<"+code)*count
        check(0 <= begin <= end <= length and "byteStride" not in desc
              and end <= desc.get("byteOffset", 0)+desc["byteLength"], "Ungültige GLB-Position.")
        if sys.byteorder == "little":
            return memoryview(data)[start+begin:start+end].cast(code)
        return struct.unpack_from("<"+str(count)+code, data, start+begin)

    def read(index, ids=None):
        a = doc["accessors"][index]
        width = {"SCALAR":1, "VEC3":3, "VEC4":4}[a["type"]]
        count, typ = a["count"], a["componentType"]
        if ids is None:
            check(width == 1 and typ == 5126 and "sparse" not in a, "Reguläre Kurven erwartet.")
            return values(a, count, typ)
        check(min(ids) >= 0 and max(ids) < count, "Messpunkt außerhalb der Geometrie.")
        raw = values(a, count*width, typ) if "bufferView" in a else None
        rows = {k:tuple(raw[k*width:(k+1)*width]) if raw is not None else (0.,)*width for k in ids}
        if "sparse" in a:
            sparse = a["sparse"]
            idx = values(sparse["indices"], sparse["count"], sparse["indices"]["componentType"])
            vec = values(sparse["values"], sparse["count"]*width, typ)
            for k in ids:
                j = bisect_left(idx, k)
                if j < len(idx) and idx[j] == k:
                    rows[k] = tuple(vec[j*width:(j+1)*width])
        return rows
    return doc, read


def margins(doc, read):
    mesh, = doc["meshes"]
    prim, = mesh["primitives"]
    attrs = prim["attributes"]
    check(mesh["name"] == "FaceRig" and tuple(mesh["extras"]["targetNames"]) == CHANNELS
          and len(prim["targets"]) == len(CHANNELS), "Originale FaceRig-GLB mit 52 Formen erwartet.")
    probes = mesh["extras"].get("contactRims")
    if probes is None:
        # The first exporter used these exact strip offsets without metadata.
        check(doc["accessors"][attrs["POSITION"]]["count"] == 47408
              and doc["asset"].get("generator") == "Motion Forge / prozedurale Gesichtsstudie",
              "Die GLB enthält keine bekannten Messpunkte.")
        probes = {k:[[start+i, start+n-i] for i in range(1, n//2)]
                  for k, start, n in zip(PROBES, (17562, 13643, 19433), (72, 72, 94))}
    check([len(probes[k]) for k in PROBES] == [35, 35, 46], "Unvollständige Messpunkte.")
    ids = {i for k in PROBES for a, b in probes[k] for i in (a, b)}
    check(len(ids) == 232, "Doppelte Messpunkte.")
    joints, weights = (read(attrs[name], ids) for name in ("JOINTS_0", "WEIGHTS_0"))
    bones = [doc["nodes"][i]["name"] for i in doc["skins"][0]["joints"]]
    check(all(abs(sum(w for j,w in zip(joints[k],weights[k]) if bones[j]=="Head")-1.)<1e-6
              for k in ids), "Messpunkte müssen vollständig dem Kopf folgen.")
    basis = read(attrs["POSITION"], ids)
    targets = [read(t["POSITION"], ids) for t in prim["targets"]]
    def offset(rows, a, b):
        d = tuple(1000.*(x-y) for x,y in zip(rows[a],rows[b]))
        check(len(d)==3 and all(map(math.isfinite,d)), "Ungültige Messkoordinaten.")
        return d
    result = {}
    for key in PROBES:
        lines = []
        for a,b in probes[key]:
            delta = [offset(rows,a,b) for rows in targets]
            lines.append((offset(basis,a,b), [(i,*d) for i,d in enumerate(delta) if any(d)]))
        check(all(y>0 for (x,y,z),_ in lines), "Vertauschte Messpunkte der neutralen Büste.")
        result[key] = lines
    return result


def tracks(doc, read, curves):
    if curves:
        check(not doc.get("animations"), "--curves nur für eine neutrale FaceRig.glb verwenden.")
        src = read_json(curves)
        fps = src["fps"]
        for clip in src["clips"]:
            n = round(clip["duration"]*fps)+1
            lines = clip["curves"]
            check(set(lines)<=set(CHANNELS) and all(len(v)==n for v in lines.values()),
                  "Ungültige abgetastete Kurven.")
            zero = [0.]*n
            yield clip["name"], fps, n, zip(*(lines.get(k,zero) for k in CHANNELS))
    else:
        check(doc.get("animations"), "Neutrale Büste benötigt --curves mit abgetasteten Kurven.")
        for clip in doc["animations"]:
            channel, = [c for c in clip["channels"] if c["target"]["path"]=="weights"]
            sampler = clip["samplers"][channel["sampler"]]
            times, data = read(sampler["input"]), read(sampler["output"])
            fps, width = clip["extras"]["fps"], len(CHANNELS)
            check(sampler.get("interpolation","LINEAR")=="LINEAR" and len(times)*width==len(data)
                  and fps>0 and all(abs(t-i/fps)<1e-5 for i,t in enumerate(times)), "Ungültiges Zeitraster.")
            yield clip["name"], fps, len(times), (data[i:i+width] for i in range(0,len(data),width))


def expected(spec, n):
    """Recover intended full closures independently of the sampled weights."""
    if not spec:
        return
    duration = spec["duration"]
    def index(t):
        if spec.get("loop"): t %= duration
        return round(t*(n-1)/duration) if 0<=t<=duration else None
    for t,d,strength in spec.get("blinks", []):
        if strength >= 1:
            for k in PROBES[:2]: yield k,index(t+.381*d+.003)
    for event in spec.get("visemes", []):
        if event[1]=="MBP" and (len(event)<3 or event[2]>=1):
            yield "mouthClose",index(max(0.,event[0]-.025))
    for pose in spec.get("poses", []):
        channels = pairs(pose.get("curves", {}))
        for k in PROBES:
            if channels.get(k)==1: yield k,index(pose["t"])


def report(args):
    doc, read = load(args.source)
    model = margins(doc, read)
    recipe = {c["name"]:c for c in read_json(args.recipe)["clips"]} if args.recipe else {}
    clips = []
    for name,fps,n,rows in tracks(doc,read,args.curves):
        if args.clip and name not in args.clip: continue
        check(not args.recipe or name in recipe, f"{name} fehlt im Rezept.")
        check(n>1 and 0<fps<=240, "Ungültige Abtastrate.")
        if args.recipe:
            check(round(recipe[name]["duration"]*fps)==n-1, "Rezept und Clip dauern unterschiedlich lang.")
        wanted = list(expected(recipe.get(name), n))
        seen = set()
        measures = {k:dict(contact_samples=0, gap_mm=None, gap_time_s=None,
                           inversion_mm=0., inversion_time_s=None) for k in PROBES}
        for i,weights in enumerate(rows):
            check(all(0<=w<=1 for w in weights), "Ungültige Morph-Gewichte.")
            for k,lines in model.items():
                contact = weights[CHANNELS.index(k)] >= FULL
                gap = inversion = 0.
                for (x,y,z),deltas in lines:
                    for j,dx,dy,dz in deltas:
                        w = weights[j]
                        if w:
                            y += dy*w
                            if contact:
                                x += dx*w
                                z += dz*w
                    if y < -inversion: inversion = -y
                    if contact: gap = max(gap,math.hypot(x,y,z))
                m = measures[k]
                if contact:
                    seen.add((k,i))
                    m["contact_samples"] += 1
                    if m["gap_mm"] is None or gap>m["gap_mm"]:
                        m.update(gap_mm=gap,gap_time_s=i/fps)
                if inversion>m["inversion_mm"]:
                    m.update(inversion_mm=inversion,inversion_time_s=i/fps)
        missed = [dict(channel=k,frame=i) for k,i in wanted if (k,i) not in seen]
        bad = any(max(m["gap_mm"] or 0.,m["inversion_mm"])>args.tolerance_mm for m in measures.values())
        passed = False if bad or missed else (True if seen else None)
        clips.append(dict(name=name, samples=n, fps=fps, measurements=measures,
                          expected=len(wanted), missed=missed, passed=passed))
    found = {c["name"] for c in clips}
    check(found and (not args.clip or set(args.clip)<=found), "Gewählter Clip fehlt.")
    if args.recipe and not args.clip: check(found==set(recipe), "Rezept und GLB haben unterschiedliche Clips.")
    passed = any(c["passed"] for c in clips) and not any(c["passed"] is False for c in clips)
    return dict(version=1, source=args.source.name, tolerance_mm=args.tolerance_mm, clips=clips, passed=passed)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Lid- und Lippenkontakt der Motion-Forge-Büste prüfen.")
    parser.add_argument("source", type=Path, help="FaceRig-GLB mit 52 Formen")
    parser.add_argument("--curves", type=Path, help="Abgetastete Face.json für eine neutrale GLB")
    parser.add_argument("--recipe", type=Path, help="Quellrezept mit geplanten vollen Verschlüssen")
    parser.add_argument("--clip", action="append", help="Clipname, mehrfach möglich")
    parser.add_argument("--tolerance-mm", type=float, default=.1)
    parser.add_argument("--json", type=Path, help="Prüfbericht")
    parser.add_argument("--replace", action="store_true")
    args = parser.parse_args(argv)
    if not math.isfinite(args.tolerance_mm) or args.tolerance_mm<0:
        parser.error("Endliche nichtnegative Toleranz erforderlich.")
    try:
        result = report(args)
        for clip in result["clips"]:
            marks = clip["measurements"].values()
            status = {True:"OK",False:"PRÜFEN",None:"KEIN VOLLER VERSCHLUSS"}[clip["passed"]]
            gap = max((x["gap_mm"] for x in marks if x["gap_mm"] is not None), default=None)
            text = "–" if gap is None else f"{gap:.5f} mm"
            print(f"{clip['name']}  {status}  Abstand {text}  Umkehr {max(x['inversion_mm'] for x in marks):.5f} mm"
                  f"  Fehlende Kontakte {len(clip['missed'])}")
        if args.json:
            dest = args.json
            sources = [args.source,args.source.with_suffix(".json"),args.curves,args.recipe]
            check(dest.suffix.lower()==".json" and not dest.is_symlink() and not dest.is_dir()
                  and dest.resolve() not in {p.resolve() for p in sources if p}, "Eigenes JSON-Ziel wählen.")
            text = json.dumps(result,indent=2,ensure_ascii=False,allow_nan=False)+"\n"
            dest.parent.mkdir(parents=True,exist_ok=True)
            if args.replace:
                with tempfile.TemporaryDirectory(dir=dest.parent) as temp:
                    path = Path(temp)/"report.json"
                    path.write_text(text,encoding="utf-8")
                    os.replace(path,dest)
            else:
                with dest.open("x",encoding="utf-8") as file: file.write(text)
    except (OSError,ValueError,TypeError,KeyError,AttributeError,IndexError,struct.error,OverflowError) as error:
        parser.error(str(error))
    return 0 if result["passed"] else 1


if __name__=="__main__":
    sys.exit(main())
