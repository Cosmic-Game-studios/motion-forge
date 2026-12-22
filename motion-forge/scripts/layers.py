"""Compose gaze, clavicles, spine, arm IK and finger acting on existing clips."""
from copy import deepcopy
from pathlib import Path
import json
from kinematics import euler, qmul, SIDES, JOINTS
from poses import make_pose, check_keys, require, track

# Lower-body channels and the game root can only be changed by planning a new
# base. A layer cannot invalidate an existing contact with a translated foot.
TORSO={'Spine','Chest','UpperChest','Neck','Head'}
ARM={s:{n for n in JOINTS if n.startswith(s) and not n.endswith(('Leg','Foot','Toes'))}
     for s,_ in SIDES}

def apply_layer(spec,sources,style,fps):
    check_keys(spec,('source','name','label','time_unit','loop','upper','hands','gaze','prop','interaction','reach_mm','events'))
    base=spec['source']
    matches=[c for c in sources if c.name==base]
    require(len(matches)==1,'Ebene benötigt genau einen vorhandenen Quellclip '+str(base))
    source=matches[0]
    require(source.fps==fps and not source.in_place,'Quelle muss Root Motion mit derselben Abtastrate enthalten.')
    name=spec['name']
    require(not any(c.name==name for c in sources),'Doppelter Clipname '+str(name))
    clip=deepcopy(source)
    clip.name=name
    clip.label=spec.get('label',name[3:])
    if 'gait' in clip.metadata:clip.metadata['gait']['balanced']=False
    clip.loop=bool(spec.get('loop',source.loop))
    clip.events=[e for e in clip.events if e.get('event') not in ('foot_up','foot_down')]
    clip.metadata.setdefault('layers',[]).append({'source':base,'name':name})
    known=TORSO|ARM['Left']|ARM['Right']
    upper=spec.get('upper',{})
    check_keys(upper,known)
    if clip.metadata.get('wrist_targets') or clip.metadata.get('prop'):
        require(not (set(upper)-{'Neck','Head'} or spec.get('hands') or spec.get('prop') or spec.get('interaction')),
                'Bestehende Handziele sind geschützt. Nur Kopf, Nacken oder Blick darüberlegen.')
    if any(k in clip.metadata for k in ('floorwork','supports','hand_contacts')) or base=='AN_Floorwork':
        require(not (set(upper)-{'Neck','Head'} or spec.get('hands') or spec.get('prop') or spec.get('interaction')),
                'Handstützen benötigen eine eigene Kontaktplanung.')
    unit=spec.get('time_unit','phase')
    duration=1. if unit=='phase' else clip.duration
    edits={n:track(rows,3,duration) for n,rows in upper.items()}
    for n,fn in edits.items():
        require(fn is not None,'Leere Spur für '+n)
    for i,frame in enumerate(clip.frames):
        t=duration*i/(len(clip.frames)-1)
        for n,fn in edits.items():
            frame.rotations[n]=qmul(frame.rotations[n],euler(*fn(t)))
    body={k:v for k,v in spec.items() if k not in ('upper','source')}
    body['time_unit']=unit
    clip=make_pose(body,style,fps,source=clip)
    # Check every frame before export. These values must remain bit-identical.
    fixed=set(JOINTS)-known
    for a,b in zip(source.frames,clip.frames):
        require((a.root,a.hips,a.contacts,a.travel)==(b.root,b.hips,b.contacts,b.travel)
                and all(a.rotations[n]==b.rotations[n] for n in fixed),
                'Eine Ebene hat die Standkontakte verändert.')
    return clip

def load_layers(path,motions,style,fps):
    data=json.loads(Path(path).read_text(encoding='utf-8-sig'))
    check_keys(data,('layers',))
    require(isinstance(data['layers'],list) and data['layers'],'Keine Ebenen angegeben.')
    built=[]
    for spec in data['layers']:
        built.append(apply_layer(spec,[*motions,*built],style,fps))
    return built
