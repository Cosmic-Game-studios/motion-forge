"""Build the sparse-FK control case for reproducible side-by-side studies.

Only local bone transforms between retained keys change. No noise or extra
offsets. The same contacts, prop motion, signal grid and rig are retained.
"""
import argparse, json, hashlib, struct
from pathlib import Path
from glb_io import read_glb, decode_clips
from kinematics import Clip,Sample,SIDES,JOINTS,ZERO
from measure import interpolate,measure

def restore(src,doc):
    fps=doc['fps']
    clips=[]
    for c in doc['clips']:
        frames=[]
        for i,v in enumerate(c['trajectory']):
            contacts={n:tuple(m for m,ranges in c['markers'][n.lower()].items()
                              if any(round(a*fps)<=i<=round(b*fps) for a,b in ranges)) for n,_ in SIDES}
            frames.append(Sample(ZERO,ZERO,{},contacts,tuple(v)))
        clips.append(Clip(c['name'],c['label'],fps,c['loop'],frames,c['in_place'],c['events'],
                     {k:c[k] for k in ('prop','wrist_targets','unreachable_mm','terrain','footprints','gait','sequence','layers') if k in c}))
    decode_clips(src,clips)
    return clips

def sparse(clip,hz):
    idx=set(round(k*clip.fps/hz) for k in range(int(clip.duration*hz)+1))
    idx.update((0,len(clip.frames)-1))
    idx.update(round(e['time']*clip.fps) for e in clip.events)
    keys=sorted(idx)
    for i,j in zip(keys,keys[1:]):
        for n in range(i+1,j):
            x=interpolate(clip.frames[i],clip.frames[j],(n-i)/(j-i))
            x.contacts=clip.frames[n].contacts
            clip.frames[n]=x
    clip.metadata.update(retained_keys=keys)
    return len(keys)

def compare(src,out,hz=5.,replace=False):
    if not src.is_file() or src.suffix.lower()!='.glb' or out.suffix.lower()!='.glb' or src.resolve()==out.resolve():
        raise ValueError('Original und Ziel müssen verschiedene GLB-Dateien sein.')
    sidecar=out.with_suffix('.json')
    if not replace and (out.exists() or sidecar.exists()): raise FileExistsError(out)
    b=bytearray(src.read_bytes())
    doc=json.loads(src.with_suffix('.json').read_text(encoding='utf-8-sig'))
    if hashlib.sha256(b).hexdigest()!=doc['glb_sha256']: raise ValueError('GLB und JSON stimmen nicht überein.')
    if not 1<=hz<=doc['fps']: raise ValueError('Ungültige Schlüsselfrequenz')
    clips=restore(src,doc)
    model,_=read_glb(src)
    start=28+struct.unpack_from('<I',b,12)[0]
    for c,anim in zip(clips,model['animations']):
        sparse(c,hz)
        for channel in anim['channels']:
            target=channel['target']
            samp=anim['samplers'][channel['sampler']]
            ac=model['accessors'][samp['output']]
            view=model['bufferViews'][ac['bufferView']]
            offset=start+view.get('byteOffset',0)+ac.get('byteOffset',0)
            rot=target['path']=='rotation'
            fmt='<4f' if rot else '<3f'
            n=JOINTS[target['node']]
            for i,f in enumerate(c.frames):
                values=f.rotations[n] if rot else f.root if n=='Root' else f.hips
                struct.pack_into(fmt,b,offset+i*view.get('byteStride',struct.calcsize(fmt)),*values)
    out.parent.mkdir(parents=True,exist_ok=True)
    out.write_bytes(b)
    decode_clips(out,clips)
    doc.update(control={'keys_per_second':hz,'extra_keys':'endpoints + events','source':doc['glb_sha256']},
               clips=[measure(c) for c in clips],glb_sha256=hashlib.sha256(b).hexdigest())
    sidecar.write_text(json.dumps(doc,ensure_ascii=False,allow_nan=False,separators=(',',':')),encoding='utf-8')
    for c in doc['clips']:
        m=c['comparison']
        print(c['name'],len(c['retained_keys']),m['label'],m['value'],m['unit'])

if __name__=='__main__':
    p=argparse.ArgumentParser(description='FK-Kontrollgruppe ohne Kontaktkorrektur für die Vorschau')
    p.add_argument('source',type=Path)
    p.add_argument('out',type=Path)
    p.add_argument('--hz',type=float,default=5.)
    p.add_argument('--replace',action='store_true')
    a=p.parse_args()
    compare(a.source,a.out,a.hz,a.replace)
