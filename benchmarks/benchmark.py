"""Independent, post-export validation. No reference data is used for synthesis."""
from pathlib import Path
import numpy as np, json, csv, re, sys, struct, hashlib, argparse
from scipy.spatial.transform import Rotation
from trials import CASES
HERE=Path(__file__).resolve().parent
DATA=HERE/'data'
def records(path):
    with path.open(encoding='utf-8-sig',newline='') as h:
        return list(csv.DictReader(h,delimiter=',' if path.suffix=='.csv' else '\t'))
def walk_selection(speed):
    best={}
    for r in records(DATA/'WBDSinfo.csv'):
        if not re.fullmatch(r'WBDS\d\dwalkT\d\d\.c3d',r['FileName']) or r['TreadHands']!='No' or r['GaitSpeed(m/s)']=='--':continue
        v=float(r['GaitSpeed(m/s)']); d=abs(v-speed)
        key=int(r['Subject'])
        if d<=.10000001 and (key not in best or d<best[key][0]-1e-8):
            best[key]=(d,r['FileName'][:-4]+'ang.txt',v,r['AgeGroup'])
    return sorted(best.items())
def reference(key,group='dev'):
    gait,v,*_=CASES[key]; walking=gait=='walk'
    if walking:
        pairs=[(i,DATA/r[1],r[2],r[3]) for i,r in walk_selection(v)]
        cols=['HipAngleZ','KneeAngleZ','AnkleAngleZ']
    else:
        pairs=[(int(f.name[4:7]),f,v,'') for f in sorted(DATA.glob('RBDS???processed.txt'))]
        cols=[q+'AngZ'+str(round(v*10)) for q in ('hip','knee','ankle')]
    curves=[];speeds=[];ages=[];skips=[];stance=[]
    for i,f,speed,age in pairs:
        test=(i%3==0)
        if (group=='dev' and test) or (group=='test' and not test):continue
        data=records(f)
        if 'R'+cols[0] not in data[0]:continue
        assert len(data)==101,f
        a=np.array([[[float(r[side+c]) for r in data] for c in cols] for side in 'LR'])
        if not np.all(np.isfinite(a)):
            skips.append('missing')
            continue
        assert [float(r['Time' if walking else 'PercGcycle']) for r in data]==list(range(101))
        curves.append(a.mean(axis=0))
        speeds.append(speed);ages.append(age)
        if not walking:
            legs=[]
            for side in 'LR':
                force=np.array([float(r[side+'grfY'+str(round(v*10))] or 'NaN') for r in data])
                legs.append(np.isfinite(force).sum())
            stance.append(np.mean(legs))
    curves=np.array(curves)
    assert len(curves)>=5,(key,group,len(curves))
    describe=dict(people=len(curves),missing=len(skips),speed=np.round([min(speeds),np.median(speeds),max(speeds)],4).tolist(),
                  young=ages.count('Young'),older=ages.count('Older'))
    if stance:describe['force_samples']=np.percentile(stance,[10,50,90]).tolist()
    return curves,describe
def glb(path,clip):
    data=path.read_bytes()
    assert data[:4]==b'glTF' and struct.unpack_from('<I',data,8)[0]==len(data)
    nj=struct.unpack_from('<I',data,12)[0]
    doc=json.loads(data[20:20+nj])
    a=next(a for a in doc['animations'] if a['name']==clip)
    def array(i):
        acc=doc['accessors'][i];view=doc['bufferViews'][acc['bufferView']]
        cols={'SCALAR':1,'VEC3':3,'VEC4':4}[acc['type']]
        assert acc['componentType']==5126 and 'byteStride' not in view
        off=28+nj+view.get('byteOffset',0)+acc.get('byteOffset',0)
        return np.frombuffer(data,dtype='<f4',count=cols*acc['count'],offset=off).reshape(-1,cols).astype(float)
    frames={};times=None
    for ch in a['channels']:
        samp=a['samplers'][ch['sampler']]
        dest=ch['target']
        nm=doc['nodes'][dest['node']]['name']
        if times is None:times=array(samp['input'])[:,0]
        else: assert np.array_equal(array(samp['input'])[:,0],times)
        frames[nm,dest['path']]=array(samp['output'])
    return frames,a['extras'],times,hashlib.sha256(data).hexdigest()
def get_motion(path,key):
    gait,v,*_=CASES[key];name='AN_'+gait.capitalize()
    json_doc=json.loads(path.with_suffix('.json').read_text('utf-8'))
    c=next(x for x in json_doc['clips'] if x['name']==name)
    f,info,times,sha=glb(path,name)
    assert json_doc['glb_sha256']==sha and info['events']==c['events']
    n=len(times)-1;fps=info['fps']; assert np.max(np.abs(times-np.arange(n+1)/fps))<1e-5
    linear=f['Root','translation'][:,2]
    true_speed=(linear[-1]-linear[0])/times[-1];assert abs(true_speed-v)<1e-5,(key,true_speed)
    rot={name:Rotation.from_quat(values) for (name,k),values in f.items() if k=='rotation'}
    out=[];segs=[];stance=[];diff=[];raw=[];angles_all=[]
    for side in ('Left','Right'):
        contact=np.array([int(round(e['time']*fps)) for e in info['events'] if e['event']=='foot_down' and e['side']==side.lower()])
        assert len(contact)==4 and np.all(np.diff(contact)>0)
        hip,knee,ankle=(rot[side+nm] for nm in ['UpperLeg','LowerLeg','Foot'])
        # The rig has unrotated bind axes. Mediolateral, anteroposterior, long axis.
        a=np.array([-hip.as_euler('XZY',degrees=True)[:,0],knee.as_euler('XZY',degrees=True)[:,0],-ankle.as_euler('XZY',degrees=True)[:,0]])
        # Independent check from the three-dimensional angle between the two leg segments.
        d1=hip.apply([0.,-1.,0.]);d2=(hip*knee).apply([0.,-1.,0.])
        via_fk=np.rad2deg(np.arccos(np.clip(np.einsum('ij,ij->i',d1,d2),-1.,1.)))
        diff.append(np.max(np.abs(via_fk-a[1])))
        assert diff[-1]<.02
        angles_all.append(a)
        raw.append(a.round(3).tolist())
        segs.append(contact.tolist())
        intervals=np.column_stack([contact,np.r_[contact[1:],contact[0]+n]])
        curves=[]
        for start,end in intervals:
            mask=np.array([int(any(a0-1e-6<=(k%n)/fps<=a1+1e-6 for a0,a1 in c['contacts'][side.lower()])) for k in range(start,end)])
            stance.append(np.mean(mask))
            curves.append(np.stack([np.interp(np.linspace(start,end,101),np.arange(n),ch[:-1],period=n) for ch in a]))
        out.extend(curves)
    psi=np.array(out)
    return dict(raw=raw,starts=segs,frameCount=n,fps=fps,metrics=c['metrics'],settings=json_doc['settings'],
                sha=sha,stance=float(np.mean(stance)),check=float(max(diff)),speed=float(true_speed),
                strides=psi,cadence=8*fps*60/n)
def rms(a,axis=-1):return np.sqrt(np.mean(np.square(a),axis=axis))
def score(ref,clip,meta):
    r10,med,r90=np.percentile(ref,[10,50,90],axis=0)
    full=clip['strides'].mean(axis=0)
    # Index 100 repeats the contact phase. Exclude that sample when scoring.
    a=full[:,:100];b=med[:,:100];residual=a-b
    loo=np.stack([rms(r[:,:100]-np.median(np.delete(ref,i,axis=0),axis=0)[:,:100]) for i,r in enumerate(ref)])
    human=np.percentile(loo,[50,90],axis=0)
    err=rms(residual)
    outside=((a<r10[:,:100])|(a>r90[:,:100])).mean(axis=-1)
    centered=rms(residual-residual.mean(axis=-1,keepdims=True))
    peak=np.argmax(abs(residual),axis=1)
    return dict(**meta,rmse=err.round(4).tolist(),centered=centered.round(4).tolist(),bias=residual.mean(axis=-1).round(4).tolist(),
                outside=outside.round(4).tolist(),single_stride=np.mean(rms(clip['strides'][:,:,:100]-b[None]),axis=0).round(4).tolist(),
                worst_phase=peak.tolist(),peak_error=abs(residual).max(axis=-1).round(3).tolist(),
                human_loo_p50=human[0].round(4).tolist(),human_loo_p90=human[1].round(4).tolist(),
                q10=r10.round(4).tolist(),q50=med.round(4).tolist(),q90=r90.round(4).tolist(),
                model=full.round(4).tolist(),between_stride_sd=clip['strides'].std(axis=0).mean(axis=-1).round(3).tolist(),
                gen={k:v for k,v in clip.items() if k not in ('strides','raw')})
def assess(folder,group,keys=CASES,save=True):
    rows={}
    for key in keys:
        model=get_motion(folder/(key+'.glb'),key)
        ref,meta=reference(key,group)
        rows[key]=s=score(ref,model,meta)
        print('%s n=%2d  RMS %s  p90 %s ctr %s  out %s'%(key,s['people'],np.round(s['rmse'],1),np.round(s['human_loo_p90'],1),np.round(s['centered'],1),np.rint(np.array(s['outside'])*100).astype(int)))
    if save:
        dest=folder/('results-'+group+'.json')
        dest.write_text(json.dumps(rows,ensure_ascii=False,allow_nan=False),encoding='utf-8')
    return rows
if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('folder',type=Path);p.add_argument('--group',choices=['dev','test','all'],default='dev')
    args=p.parse_args()
    assess(args.folder,args.group)
