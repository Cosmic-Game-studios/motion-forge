"""Sparse pose tracks, world-space constraints and two-handed rigid props.

Pose mode uses metres and seconds. Y is vertical; forward is +Z. Positive X
is the actor's left. Angles are [yaw,pitch,roll] in degrees unless specified.
"""
import json, math, re
from pathlib import Path
from dataclasses import replace
from actions import ACTIONS, standing, resting_foot
from locomotion import *
from hands import articulate, shape, curl_hand, wrist_target

def require(cond,text):
    if not cond: raise ValueError(text)

def valid_num(x):
    return type(x) in (float,int) and math.isfinite(x)

def track(keys,size,duration,convert=None):
    if not keys: return None
    require(isinstance(keys,list),'Eine Spur muss aus einer Liste von Schlüsseln bestehen.')
    rows=[]
    for row in keys:
        require(isinstance(row,list) and len(row)>1 and valid_num(row[0]),f'Ungültiger Schlüssel {row}')
        t=row[0]
        require(0<=t<=duration+.00001 and (not rows or t>rows[-1][0]),f'Zeit {t} außerhalb des Clips oder nicht aufsteigend.')
        val=convert(row[1]) if convert and len(row)==2 else row[1:]
        require(len(val)==size and all(valid_num(x) for x in val),f'Erwartet Zeit plus {size} Werte, erhalten {row}')
        rows.append((t,*val))
    cols=[[(row[0],row[i]) for row in rows] for i in range(1,size+1)]
    return lambda t:tuple(curve(col,t) for col in cols)

def check_keys(spec,valid):
    extra=set(spec)-set(valid)
    require(not extra,f'Unbekannte Felder: {sorted(extra)}')

def body_frames(spec,st,fps):
    if spec.get('base'):
        require(not spec.get('body') and not spec.get('duration'),'Basisclip bestimmt Körper und Dauer.')
        k=spec['base']
        require(k in GAITS or k in ACTIONS,'Unbekannte Basisanimation '+str(k))
        anim=gait_clip(k,st,fps) if k in GAITS else ACTIONS[k](st,fps)
        articulate(anim,st)
        anim.name=spec['name']
        anim.label=spec.get('label',spec['name'][3:])
        if 'loop' in spec: anim.loop=bool(spec['loop'])
        return anim
    T=spec.get('duration',1.)
    require(valid_num(T) and .04<=T<=120.,'Dauer muss zwischen 0,04 und 120 s liegen.')
    data=spec.get('body',{})
    n=round(T*fps)
    fields={'root':3,'hips':3,'pelvis':3,'chest':3,'head':3,'left_arm':5,'right_arm':5,'left_foot':5,'right_foot':5}
    fields.update(left_shoulder=3,right_shoulder=3)
    check_keys(data,fields)
    for k in ('left_foot','right_foot'):
        if data.get(k) and len(data[k][0])==7: fields[k]=6
    channels={k:track(data[k],fields[k],T) for k in data}
    frames=[]
    for i in range(n+1):
        t=i/n*T
        x,z,heading=channels['root'](t) if 'root' in channels else (0.,0.,0.)
        root=(x,0.,z)
        b=standing(root,heading)
        for key,attr in [('hips','hip'),('pelvis','pelvis'),('chest','torso'),('head','head')]:
            if key in data: setattr(b,attr,channels[key](t))
        feet={}
        for side,s in SIDES:
            arm,shoe=side.lower()+'_arm',side.lower()+'_foot'
            if arm in data: b.arms[side]=channels[arm](t)
            if shoe in data:
                # The last coordinate is vertical clearance under the pivot.
                fx,fz,yaw,pitch,lift,*toe_spec=channels[shoe](t)
                require(lift>=-1e-8,'Negativer Fußabstand')
                f=plant((fx,0.,fz),yaw,pitch)
                if toe_spec:
                    toe=toe_spec[0]
                    require(0<=toe<=pitch<=100 or abs(toe-pitch)<1.e-6,'Zehenwinkel für Ballenstütze ungültig')
                    a,r=radians(max(f.toe,0.)),radians(max(toe,0.))
                    shift=rotate(ry(yaw),(0.,(TIP-BALL)*(sin(r)-sin(a)),(TIP-BALL)*(cos(a)-cos(r))))
                    f.pos=add(f.pos,shift)
                    f.toe=toe
                    if pitch>1.e-5: f.contact=('tip',) if toe>1.e-5 else ('ball','tip')
                if lift>1.e-7:
                    toe=f.toe if toe_spec else mix(f.toe,pitch,ease(lift/.065))
                    f=airborne(add(f.pos,(0.,lift,0.)),yaw,pitch,toe)
                feet[side]=f
            else: feet[side]=resting_foot(s)
        f=solve(root,b,feet)
        for side,_ in SIDES:
            key=side.lower()+'_shoulder'
            if key in channels:
                joint=side+'Shoulder'
                f.rotations[joint]=qmul(f.rotations[joint],euler(*channels[key](t)))
        if b.hip[1]-f.hips[1]>.075:
            raise ValueError(f"{spec['name']} bei {t:.3f}s: Beine überstreckt, Becken oder Füße versetzen.")
        for side,s in SIDES: curl_hand(f,side,'rest')
        frames.append(f)
    return Clip(spec['name'],spec.get('label',spec['name'][3:]),fps,bool(spec.get('loop',False)),frames)

def make_pose(spec,style,fps,*,source=None):
    if 'interaction' in spec:
        from interaction import make_interaction
        return make_interaction(spec,style,fps,source=source)
    check_keys(spec,('name','label','duration','loop','base','body','hands','gaze','prop','joints','events','reach_mm','style','time_unit'))
    require(re.fullmatch(r'AN_[A-Za-z0-9_]+',spec['name']),'Clipnamen als AN_Name schreiben.')
    if 'style' in spec:
        from forge import checked_style
        style=checked_style(style,spec['style'])
    c=body_frames(spec,style,fps) if source is None else source
    # Upper body acting can change whole-body inertia after the gait pass.
    # Keep the new diagnostic, without treating it as unmodified locomotion.
    if c.metadata.get('gait') and any(spec.get(k) for k in ('hands','prop','gaze','joints')):
        c.metadata['gait']['balanced']=False
    unit=spec.get('time_unit','seconds')
    require(unit in ('seconds','phase') and (unit!='phase' or spec.get('base') or source is not None),
            'time_unit ist seconds oder bei Basisclip phase für 0..1.')
    T=1. if unit=='phase' else spec.get('duration',c.duration)
    events=spec.get('events',[])
    require(all(isinstance(e.get('event'),str) and 0<=e['time']<=T for e in events),'Ereignis außerhalb des Clips.')
    c.events.extend(dict(e,time=e['time']*c.duration/T) for e in events)
    gaze=track(spec.get('gaze'),4,T)
    joints={n:track(rows,3,T) for n,rows in spec.get('joints',{}).items()}
    require(not (set(joints)-set(JOINTS)),f'Unbekannte Gelenke: {set(joints)-set(JOINTS)}')
    hands,targets={},{}
    info=spec.get('hands',{})
    check_keys(info,('left','right'))
    prop=spec.get('prop')
    if prop:
        check_keys(prop,('model','position','rotation','grips','attached'))
        pos=track(prop['position'],3,T)
        rot=track(prop['rotation'],3,T)
        check_keys(prop['grips'],('left','right'))
        require(prop['grips'],'Mindestens ein Griff erforderlich.')
        c.metadata['prop']={'model':prop.get('model','device'),'transforms':[],'grips':prop['grips']}
        if 'attached' in prop:
            interval=prop['attached']
            require(len(interval)==2 and all(valid_num(x) for x in interval) and 0<=interval[0]<interval[1]<=T,
                    'Kontaktfenster muss innerhalb des Clips liegen.')
            c.metadata['prop']['attached']=[v*c.duration/T for v in interval]
    for n,s in SIDES:
        k=n.lower()
        h=info.get(k,{})
        check_keys(h,('shape','position','rotation','pole','weight','approach','opposition'))
        grip=prop and prop['grips'].get(k)
        require(not grip or ('position' not in h and 'rotation' not in h),'Handziel und Objektgriff schließen einander aus.')
        require(grip or 'approach' not in h,'Annäherung nur für die Hand am Objekt.')
        if grip:
            check_keys(grip,('center','rotation','shape','palm'))
            for v in ('center','rotation','palm'):
                if v in grip: require(len(grip[v])==3 and all(valid_num(x) for x in grip[v]),'Griffvektor mit drei Werten erwartet.')
        hands[n]={key:track(rows,{'shape':6,'weight':1,'opposition':1}.get(key,3),T,shape if key=='shape' else None)
                  for key,rows in h.items()}
        require(not ('shape' in h and 'opposition' in h),'Nur eine Fingerspur pro Hand zulässig.')
        if 'position' in h or grip: targets[k]=[]
        require(k in targets or not {'pole','weight','rotation'}.intersection(h),'Handposition fehlt.')
    worst=0.
    for i,f in enumerate(c.frames):
        t=T*i/(len(c.frames)-1)
        root=f.rotations['Root']
        def world(v): return add(f.root,rotate(root,v))
        if gaze:
            x,y,z,w=gaze(t)
            p,q=f.fk()
            delta=rotate(inv(root),sub(world((x,y,z)),p['Head']))
            yaw=clamp(math.degrees(math.atan2(delta[0],delta[2])),-76,76)
            pitch=clamp(-math.degrees(math.atan2(delta[1],math.hypot(delta[0],delta[2]))),-55,61)
            look=qmul(root,euler(yaw,pitch))
            new_neck=slerp(q['Neck'],look,.40*clamp(w))
            f.rotations['Neck']=qmul(inv(q['UpperChest']),new_neck)
            f.rotations['Head']=qmul(inv(new_neck),slerp(q['Head'],look,clamp(w)))
        if prop:
            pt=pos(t)
            pq=euler(*rot(t))
            c.metadata['prop']['transforms'].append([*pt,*pq])
        for n,s in SIDES:
            k=n.lower()
            h=hands[n]
            grip=prop and prop['grips'].get(k)
            if 'opposition' in h:
                from dexterity import oppose
                oppose(f,n,h['opposition'](t)[0])
            elif 'shape' in h: curl_hand(f,n,h['shape'](t))
            elif grip: curl_hand(f,n,grip.get('shape','grip'))
            if k not in targets: continue
            if grip:
                r=qmul(pq,euler(*grip.get('rotation',[0.,-90.,0.])))
                offset=grip.get('palm',[-s*.031,-.076,0.])
                goal=sub(add(pt,rotate(pq,grip['center'])),rotate(r,offset))
                if 'approach' in h: goal=add(goal,h['approach'](t))
                qhand=qmul(root,r)
            else:
                goal=h['position'](t)
                qhand=qmul(root,euler(*h['rotation'](t))) if 'rotation' in h else None
            pole=rotate(root,h['pole'](t)) if 'pole' in h else None
            weight=clamp(h['weight'](t)[0]) if 'weight' in h else 1.
            if weight>0.:
                residual=wrist_target(f,n,world(goal),qhand,weight,pole)
                worst=max(worst,residual*1000)
                if residual*1000>spec.get('reach_mm',2.):
                    raise ValueError(f'{c.name} {t:.3f}s, {n}: Ziel um {1000*residual:.1f} mm außer Reichweite. Oberkörper oder Ziel versetzen.')
            # A partial reach is already blended in the GLB. The retargeter
            # uses this realised wrist, otherwise the approach is applied twice.
            if 0.<weight<1.:
                goal=rotate(inv(root),sub(f.fk()[0][n+'Hand'],f.root))
            targets[k].append([*goal,weight])
        for n,fn in joints.items():
            f.rotations[n]=qmul(f.rotations[n],euler(*fn(t)))
    if targets:
        c.metadata['wrist_targets']=targets
        c.metadata['unreachable_mm']=round(worst,6)
    from finger_motion import plan_hands
    plan_hands(c,spec)
    return c

def load_poses(path,style,fps):
    data=json.loads(Path(path).read_text(encoding='utf-8-sig'))
    check_keys(data,('clips',))
    require(isinstance(data['clips'],list) and data['clips'],'Keine Posen angegeben.')
    return [make_pose(spec,style,fps) for spec in data['clips']]
