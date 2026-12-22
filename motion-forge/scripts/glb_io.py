"""Dependency-free GLB 2.0 writer and strict reader for Motion Forge output."""
from pathlib import Path
from array import array
import sys, json, struct, math
from kinematics import JOINTS, PARENT, BIND, OFFSET, Sample, qdot

TYPES={'SCALAR':1,'VEC2':2,'VEC3':3,'VEC4':4,'MAT4':16}
FORMATS={5126:'f',5125:'I',5123:'H',5121:'B'}

def linear_color(h):
    a=[int(h[i:i+2],16)/255 for i in [1,3,5]]
    return [v/12.92 if v<=.04045 else ((v+.055)/1.055)**2.4 for v in a]+[1.]

def write_glb(path,clips,figure):
    data=bytearray()
    nodes=[dict(name=n,translation=OFFSET[n]) for n in JOINTS]
    for i,n in enumerate(JOINTS):
        if PARENT[n]:
            nodes[JOINTS.index(PARENT[n])].setdefault('children',[]).append(i)
    doc={'asset':{'version':'2.0','generator':'Motion Forge 1.1.0'},
         'scenes':[{'nodes':[0,len(nodes)],'name':'Motion Forge'}],'scene':0,
         'nodes':nodes,'bufferViews':[],'accessors':[],'animations':[]}
    def acc(values,kind,component=5126,bounds=False,target=None):
        if len(data)%4: data.extend(bytes(4-len(data)%4))
        flat=values if kind=='SCALAR' else (x for v in values for x in v)
        xs=array(FORMATS[component],flat)
        if len(xs)!=TYPES[kind]*len(values):
            raise ValueError('Incorrect shape for '+kind)
        if sys.byteorder!='little': xs.byteswap()
        view={'buffer':0,'byteOffset':len(data),'byteLength':len(xs)*xs.itemsize}
        if target: view['target']=target
        desc={'bufferView':len(doc['bufferViews']),'componentType':component,
              'count':len(values),'type':kind}
        if bounds:
            cols=[values] if kind=='SCALAR' else list(zip(*values))
            desc.update(min=[min(c) for c in cols],max=[max(c) for c in cols])
        doc['bufferViews'].append(view)
        doc['accessors'].append(desc)
        data.extend(xs.tobytes())
        return len(doc['accessors'])-1

    bindm=[(1,0,0,0,0,1,0,0,0,0,1,0,-x,-y,-z,1) for x,y,z in BIND.values()]
    doc['skins']=[dict(name='Aero',joints=list(range(len(nodes))),skeleton=0,
                       inverseBindMatrices=acc(bindm,'MAT4'))]
    nodes.append({'name':'Aero','mesh':0,'skin':0})
    materials,primitives=figure
    doc['materials']=[{'name':m['name'],'pbrMetallicRoughness':{
        'baseColorFactor':linear_color(m['color']), 'metallicFactor':m['metallic'],
        'roughnessFactor':m['roughness']}} for m in materials]
    mesh={'name':'Aero','primitives':[]}
    for obj in primitives:
        weights,joints=[],[]
        for w in obj['weights']:
            if not 1<=len(w)<=4 or abs(sum(w.values())-1)>1.e-4 or min(w.values())<0:
                raise ValueError(f'Bad weights: {w}')
            pairs=sorted(w.items(),key=lambda kv:-kv[1])
            joints.append([JOINTS.index(n) for n,_ in pairs]+[0]*(4-len(pairs)))
            weights.append([v/sum(w.values()) for _,v in pairs]+[0.]*(4-len(pairs)))
        n=len(obj['positions'])
        idx=[v for tri in obj['triangles'] for v in tri]
        if len(obj['normals'])!=n or len(joints)!=n or min(idx)<0 or max(idx)>=n:
            raise ValueError('Inconsistent primitive')
        attrs={'POSITION':acc(obj['positions'],'VEC3',bounds=True,target=34962),
               'NORMAL':acc(obj['normals'],'VEC3',target=34962),
               'JOINTS_0':acc(joints,'VEC4',5123,target=34962),
               'WEIGHTS_0':acc(weights,'VEC4',target=34962)}
        mesh['primitives'].append({'attributes':attrs,
            'indices':acc(idx,'SCALAR',5125,target=34963),'material':obj['material']})
    doc['meshes']=[mesh]
    for clip in clips:
        times=acc([i/clip.fps for i,_ in enumerate(clip.frames)],'SCALAR',bounds=True)
        channels,samplers=[],[]
        def channel(i,prop,vs):
            if prop=='rotation':
                for k in range(1,len(vs)):
                    if qdot(vs[k-1],vs[k])<0: vs[k]=tuple(-v for v in vs[k])
            if not all(math.isfinite(x) for v in vs for x in v):
                raise ArithmeticError('Non-finite animation sample')
            pos=prop=='translation'
            channels.append({'sampler':len(samplers),'target':{'node':i,'path':prop}})
            samplers.append({'input':times,'output':acc(vs,'VEC3' if pos else 'VEC4'),
                             'interpolation':'LINEAR'})
        channel(0,'translation',[f.root for f in clip.frames])
        channel(1,'translation',[f.hips for f in clip.frames])
        for i,n in enumerate(JOINTS):
            channel(i,'rotation',[f.rotations[n] for f in clip.frames])
        doc['animations'].append({'name':clip.name,'channels':channels,'samplers':samplers,
            'extras':{'loop':clip.loop,'inPlace':clip.in_place,'fps':clip.fps,
                      'events':clip.events}})
    doc['buffers']=[{'byteLength':len(data)}]
    js=json.dumps(doc,separators=(',',':'),allow_nan=False).encode()
    js+=b' '*(-len(js)%4)
    data.extend(bytes(-len(data)%4))
    with Path(path).open('wb') as file:
        file.write(struct.pack('<4sIII4s',b'glTF',2,28+len(js)+len(data),len(js),b'JSON'))
        file.write(js)
        file.write(struct.pack('<I4s',len(data),b'BIN\x00'))
        file.write(data)

def read_glb(path):
    b=Path(path).read_bytes()
    magic,v,size,js,kind=struct.unpack_from('<4sIII4s',b)
    if (magic,v,size,kind)!=(b'glTF',2,len(b),b'JSON'): raise ValueError('Invalid GLB')
    d=json.loads(b[20:20+js])
    start=28+js
    def read(index):
        a=d['accessors'][index]
        view=d['bufferViews'][a['bufferView']]
        fmt='<'+str(TYPES[a['type']])+FORMATS[a['componentType']]
        offset=start+view.get('byteOffset',0)+a.get('byteOffset',0)
        stride=view.get('byteStride',struct.calcsize(fmt))
        return [struct.unpack_from(fmt,b,offset+i*stride) for i in range(a['count'])]
    return d,read

def decode_clips(path,clips):
    d,read=read_glb(path)
    if [n['name'] for n in d['nodes'][:len(JOINTS)]]!=JOINTS:
        raise ValueError('Joint order mismatch')
    if len(clips)!=len(d['animations']): raise ValueError('Clip count mismatch')
    for clip,anim in zip(clips,d['animations']):
        if anim['name']!=clip.name: raise ValueError('Clip mismatch')
        data={}
        for channel in anim['channels']:
            target=channel['target']
            samp=anim['samplers'][channel['sampler']]
            data[target['node'],target['path']]=read(samp['output'])
        times=read(samp['input'])
        if len(times)!=len(clip.frames) or any(abs(t[0]-i/clip.fps)>1e-5 for i,t in enumerate(times)):
            raise ValueError('Invalid sampling grid')
        for i,f in enumerate(clip.frames):
            rot={n:data[j,'rotation'][i] for j,n in enumerate(JOINTS)}
            clip.frames[i]=Sample(data[0,'translation'][i],data[1,'translation'][i],
                                  rot,f.contacts,f.travel)
