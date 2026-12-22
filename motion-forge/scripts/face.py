"""Sparse facial acting, gaze, blink envelopes and timed articulatory poses.

All data is authored. The channel names use a common 52-shape convention.
This module does not listen to audio, access cameras or estimate identity.
"""
import argparse, json, math, re
from pathlib import Path
from kinematics import clamp, curve, ease, mix, smoother

PAIRED=('eyeBlink eyeLookDown eyeLookIn eyeLookOut eyeLookUp eyeSquint eyeWide '
        'mouthSmile mouthFrown mouthDimple mouthStretch mouthPress mouthLowerDown '
        'mouthUpperUp browDown browOuterUp cheekSquint noseSneer').split()
SINGLE=('jawForward jawLeft jawRight jawOpen mouthClose mouthFunnel mouthPucker mouthLeft '
        'mouthRight mouthRollLower mouthRollUpper mouthShrugLower mouthShrugUpper '
        'browInnerUp cheekPuff tongueOut').split()
CHANNELS=tuple(SINGLE+[n+s for n in PAIRED for s in ('Left','Right')])
assert len(CHANNELS)==52

def pairs(values):
    out={}
    for k,v in values.items():
        if k in PAIRED:
            for s in ('Left','Right'): out[k+s]=v
        elif k in CHANNELS: out[k]=v
        else: raise ValueError(f'Unbekannter Gesichtskanal: {k}')
    return out

# These are animator targets, not phoneme recognizer categories.
MOUTH={
    'rest':{'jawOpen':.021},
    'MBP':{'mouthClose':1.,'mouthPress':.63,'mouthRollLower':.26},
    'FV':{'jawOpen':.105,'mouthRollLower':.72,'mouthUpperUp':.23,'mouthClose':.14},
    'AH':{'jawOpen':.62,'mouthLowerDown':.21,'mouthUpperUp':.19},
    'EH':{'jawOpen':.38,'mouthStretch':.36,'mouthUpperUp':.27},
    'EE':{'jawOpen':.18,'mouthStretch':.55,'mouthUpperUp':.3,'mouthSmile':.14},
    'OH':{'jawOpen':.44,'mouthFunnel':.67,'mouthPucker':.35},
    'OO':{'jawOpen':.155,'mouthPucker':.84,'mouthFunnel':.49,'jawForward':.23},
    'L':{'jawOpen':.235,'tongueOut':.14,'mouthUpperUp':.16},
    'TDN':{'jawOpen':.12,'mouthStretch':.18,'mouthShrugLower':.25},
    'SH':{'jawOpen':.14,'mouthFunnel':.49,'mouthPucker':.31,'jawForward':.16},
    'SZ':{'jawOpen':.09,'mouthStretch':.30,'mouthUpperUp':.25},
    'KG':{'jawOpen':.29,'mouthStretch':.09,'mouthLowerDown':.15}}

def check(cond,msg):
    if not cond: raise ValueError(msg)

def finite(x):
    return isinstance(x,(int,float)) and math.isfinite(x)

def coordinate_closures(channels):
    """Share a finite opening between antagonists before baking the 52 tracks.

    The face rig keeps expression and aperture separate. Projecting each track
    into an interval keeps exported poses stable if re-used as recipe keys.
    """
    for i,close in enumerate(channels['mouthClose']):
        lip_open=1.-close
        for key in ('jawOpen','mouthFunnel','tongueOut'):
            channels[key][i]=min(channels[key][i],lip_open)
        for side in ('Left','Right'):
            blink=channels['eyeBlink'+side][i]
            smile=channels['mouthSmile'+side][i]
            cheek=channels['cheekSquint'+side][i]
            # A gaze cue can counter a posed eye. Keep its net direction so a
            # linear rig never sums two opposite rotations on the same axis.
            for a,b in (('eyeLookIn','eyeLookOut'),('eyeLookUp','eyeLookDown')):
                u,v=channels[a+side],channels[b+side]
                common=min(u[i],v[i])
                u[i]-=common
                v[i]-=common
            # Keep the look direction during a blink. Only the opening changes.
            lid_open=1.-blink
            wide=channels['eyeWide'+side]
            wide[i]=min(wide[i],lid_open)
            squeeze=channels['eyeSquint'+side]
            squeeze[i]=min(lid_open,max(squeeze[i],(.44*cheek+.12*smile)*lid_open))
            for key in ('mouthUpperUp','mouthLowerDown'):
                line=channels[key+side]
                lift=.19*smile
                if key=='mouthUpperUp': lift+=.19*channels['noseSneer'+side][i]
                line[i]=min(lip_open,max(line[i],lift*lip_open))

def make(spec,fps):
    extra=set(spec)-{'name','label','duration','loop','poses','blinks','gaze','visemes','micro'}
    check(not extra,f'Unbekannte Felder: {sorted(extra)}')
    name=spec['name']
    T=float(spec['duration'])
    check(.1<=T<=120 and re.fullmatch('AN_[A-Za-z0-9_]+',name),'Ungültige Cliplänge oder Name.')
    num=round(T*fps)
    loop=bool(spec.get('loop',False))
    clock=[T*i/num for i in range(num+1)]
    base=spec.get('poses',[])
    all_times=[p['t'] for p in base]
    check(all(0<=t<=T for t in all_times) and all(a<b for a,b in zip(all_times,all_times[1:])),
          'Zeitmarken müssen aufsteigen und im Clip liegen.')
    frames=[]
    for p in base:
        check(not(set(p)-{'t','curves','head'}),'Unbekannte Felder in Pose')
        vals=pairs(p.get('curves',{}))
        check(all(finite(v) and 0<=v<=1 for v in vals.values()),'Morphwert außerhalb 0..1')
        head=p.get('head',[0,0,0])
        check(len(head)==3 and all(finite(a) and abs(a)<120 for a in head),'Ungültige Kopfwinkel')
        frames.append((p['t'],vals,head))
    if loop and len(frames)>1:
        check(all_times[0]==0 and all_times[-1]==T,'Schleife benötigt Posen bei 0 und am Ende.')
        check(all(abs(x-y)<1.e-6 for x,y in zip(frames[0][2],frames[-1][2])) and
              all(abs(frames[0][1].get(n,0)-frames[-1][1].get(n,0))<1.e-6 for n in CHANNELS),
              'Mimik und Kopf schließen am Ende nicht an den Schleifenanfang an.')
    # Each expression key is a full target. An omitted shape returns to neutral.
    channels={n:[0.]*len(clock) for n in CHANNELS}
    head={}
    for j,key in enumerate(('yaw','pitch','roll')):
        c=[(t,h[j]) for t,_,h in frames]
        head[key]=[round(curve(c,t,loop) if c else 0.,5) for t in clock]
    for n in CHANNELS:
        c=[(t,v.get(n,0.)) for t,v,_ in frames]
        if c: channels[n]=[curve(c,t,loop) if len(c)>1 else c[0][1] for t in clock]
    def put(n,i,v):
        channels[n][i]=max(channels[n][i],clamp(v))
    def peak(n,t,v):
        # A short contact can fall completely between the keys of a 24 Hz take.
        if loop: t%=T
        if not 0<=t<=T: return
        i=round(t*num/T)
        put(n,i,v)
        if loop and i in (0,num): put(n,num-i,v)
    for t,values,_ in frames:
        for key in ('mouthClose','eyeBlinkLeft','eyeBlinkRight'):
            if values.get(key)==1.: peak(key,t,1.)
    for event in spec.get('blinks',[]):
        t0,duration,strength=event
        check(0<=t0<=T and .075<=duration<=.8 and 0<=strength<=1,'Ungültiger Lidschlag')
        for i,t in enumerate(clock):
            for side,lag in [('Left',0.),('Right',.006)]:
                dt=(t-t0-lag)%T if loop else t-t0-lag
                u=dt/duration
                if 0<=u<=1:
                    close=ease(u/.337)*(1.-smoother((u-.425)/.575))
                    put('eyeBlink'+side,i,strength*close)
                    put('cheekSquint'+side,i,strength*.068*close)
        # Midpoint of the common closure window, including the 6 ms offset.
        for side in ('Left','Right'):
            peak('eyeBlink'+side,t0+.381*duration+.003,strength)
    events=spec.get('gaze',[])
    eye=[0.,0.]
    shifts=[]
    for t,x,y in events:
        check(0<=t<=T and max(abs(x),abs(y))<=1 and (not shifts or t>shifts[-1][0]),'Ungültiges Blickziel')
        dt=.042+.065*math.hypot(x-eye[0],y-eye[1])
        shifts.append((t,dt,eye,[x,y]))
        eye=[x,y]
    micro=spec.get('micro',.014)
    check(0<=micro<=.08,'micro außerhalb 0..0.08')
    for i,t in enumerate(clock):
        u=t/T
        x,y=0.,0.
        for start,dt,old,new in shifts:
            if t<start: break
            k=(t-start)/dt
            w=smoother(k)+.055*ease(k/.96)*(1-ease((k-.96)/.57))
            x,y=[mix(a,b,w) for a,b in zip(old,new)]
        x+=micro*math.sin(math.tau*3*u)*math.sin(math.tau*8*u)
        y+=micro*.68*math.sin(math.tau*4*u)
        for side,s in [('Left',1),('Right',-1)]:
            put('eyeLookOut'+side,i,x*s)
            put('eyeLookIn'+side,i,-x*s)
            put('eyeLookUp'+side,i,y)
            put('eyeLookDown'+side,i,-y)
    # Anticipate bilabial closures, let rounded vowels carry into the next cue.
    mouth=[]
    seals=[]
    for v in spec.get('visemes',[]):
        t,n=v[:2]
        gain=v[2] if len(v)>2 else 1.
        check(n in MOUTH and 0<=t<=T and 0<=gain<=1.5,'Ungültiges Visem')
        at=max(0.,t-(.025 if n in ('MBP','FV') else .012 if n in ('OO','OH') else 0.))
        check(not mouth or at>mouth[-1][0],'Mundziele mit mindestens 30 ms Abstand setzen')
        mouth.append((at,{k:x*gain for k,x in pairs(MOUTH[n]).items()}))
        if n=='MBP': seals.append((at,gain))
    for n in set(k for _,vals in mouth for k in vals):
        c=[(t,v.get(n,0.)) for t,v in mouth]
        for i,t in enumerate(clock):
            value=curve(c,t) if len(c)>1 else c[0][1]
            put(n,i,value)
    for at,gain in seals: peak('mouthClose',at,gain)
    coordinate_closures(channels)
    channels={n:[round(clamp(v),5) for v in line] for n,line in channels.items() if max(line)>.00001}
    if loop:
        for n,line in {**head,**channels}.items():
            check(abs(line[0]-line[-1])<.0001,f'Offene Schleife bei {n}')
    return dict(name=name,label=spec.get('label',name[3:]),duration=num/fps,loop=loop,curves=channels,head=head)

def generate(src,dest,fps=60,html=False,replace=False):
    doc=json.loads(Path(src).read_text(encoding='utf-8-sig'))
    check(set(doc)=={'clips'} and doc['clips'],'Liste clips erforderlich')
    check(fps in (24,25,30,48,50,60,90,120),'Ungültige Abtastrate')
    result={'version':1,'fps':fps,'clips':[make(c,fps) for c in doc['clips']]}
    check(len({x['name'] for x in result['clips']})==len(doc['clips']),'Doppelte Clipnamen')
    dst=Path(dest).resolve()
    check(dst!=Path(src).resolve() and dst.suffix.lower()=='.json','Separate Ziel-JSON erforderlich.')
    viewer=dst.with_suffix('.html')
    check(replace or not(dst.exists() or html and viewer.exists()),'Ziel existiert. Anderen Pfad oder --replace wählen.')
    dst.parent.mkdir(parents=True,exist_ok=True)
    dst.write_text(json.dumps(result,ensure_ascii=False,separators=(',',':'),allow_nan=False),encoding='utf-8')
    if html:
        from face_studio import build
        build(dst,viewer)
    return result

if __name__=='__main__':
    p=argparse.ArgumentParser(description='Mimik, Blicke, Lidschläge und Mundformen generieren')
    p.add_argument('source',type=Path)
    p.add_argument('output',type=Path)
    p.add_argument('--fps',type=int,default=60)
    p.add_argument('--html',action='store_true')
    p.add_argument('--replace',action='store_true')
    a=p.parse_args()
    try:
        data=generate(a.source,a.output,a.fps,a.html,a.replace)
        for c in data['clips']: print(c['name'],len(c['curves']),'aktive Kanäle',c['duration'],'s')
    except (OSError,ValueError,TypeError,KeyError) as err: p.error(str(err))
