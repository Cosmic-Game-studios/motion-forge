"""Editable world-space footprints and directed routes for the Aero biped.

The planner never scales or moves an explicit footprint. The optional 'to'
shorthand lays out a stride pattern, then uses the very same contact solver.
"""
import json
import math
import re
from pathlib import Path
from kinematics import SIDES, add, sub, rotate, ry, Clip
from paths_ground import Ground
from paths_feet import Footprint, plan_feet, schedule
from paths_body import plan_body
from paths_route import route
from paths_fit import finish


def _require(test,message):
    if not test:raise ValueError(message)


def _keys(obj,allowed,where):
    _require(isinstance(obj,dict),f'{where} muss ein Objekt sein.')
    extra=set(obj)-set(allowed.split())
    _require(not extra,f'{where}: unbekannte Felder {sorted(extra)}.')


def _number(value,label):
    _require(type(value) in (float,int) and math.isfinite(value),f'{label}: endliche Zahl erwartet.')
    return float(value)


def _vector(value,n,label):
    _require(isinstance(value,list) and len(value)==n,f'{label}: Liste mit {n} Zahlen erwartet.')
    return tuple(_number(x,label) for x in value)


def _positive(value,label):
    value=_number(value,label)
    _require(value>0.,f'{label} muss positiv sein.')
    return value


def _ground(data):
    _keys(data,'base boxes','terrain')
    base=_number(data.get('base',0.),'terrain.base')
    boxes=[]
    _require(isinstance(data.get('boxes',[]),list),'terrain.boxes muss eine Liste sein.')
    for i,box in enumerate(data.get('boxes',[]),1):
        context=f'terrain.boxes[{i}]'
        _keys(box,'center size yaw',context)
        p=_vector(box.get('center'),3,context+'.center')
        size=_vector(box.get('size'),2,context+'.size')
        _require(min(size)>0.,f'{context}: Breite und Tiefe müssen positiv sein.')
        _require(p[1]>=base,f'{context}: Oberseite unter der Grundebene.')
        boxes.append(dict(center=list(p),size=list(size),yaw=_number(box.get('yaw',0.),context+'.yaw')))
    return Ground(dict(base=base,boxes=boxes))


def _at(ground,coords,label):
    if isinstance(coords,list) and len(coords)==2:
        x,z=_vector(coords,2,label)
        return x,ground.height((x,0.,z)),z
    p=_vector(coords,3,label)
    height=ground.height(p)
    _require(abs(p[1]-height)<1.e-6,
             f'{label}: Y={p[1]:.4f} weicht von der Oberfläche ({height:.4f} m) ab. terrain prüfen.')
    return p[0],height,p[2]


def _local(yaw,x,z):
    return rotate(ry(yaw),(x,0.,z))


def _open(angle,reference):
    """Unwrap neighbouring headings across +/-180 degrees."""
    return reference+math.remainder(angle-reference,360.)


def _side(value):
    _require(value in ('left','right'),'foot muss left oder right sein.')
    return 1 if value=='left' else -1


def _close(anchors,planted,ground):
    """Gather the trailing foot without moving the preceding landing."""
    last=anchors[-1]
    side=-last.s
    face=last.facing
    center=sub(last.position,_local(face,.112*last.s,.012*last.s))
    p=add(center,_local(face,.112*side,.012*side))
    previous=planted[side]
    _require(abs(ground.height(p)-p[1])<1.e-6,
             'Abschlussfuß liegt nicht auf der letzten Ebene. Standplatz verschieben oder collect deaktivieren.')
    yaw=face+side*6.
    if math.dist(p,previous.position)>.0001 or abs(previous.yaw-yaw)>.1:
        foot=Footprint(side,p,yaw,face,collect=True)
        planted[side]=foot
        anchors.append(foot)
    return -anchors[-1].s


def _expand(spec,ground,style):
    steps=spec.get('steps')
    _require(isinstance(steps,list) and steps,'steps benötigt mindestens ein Ziel.')
    start=_at(ground,spec.get('start',[0.,0.]),'start')
    face=_number(spec.get('heading',0.),'heading')
    first=face
    collect=spec.get('collect',True)
    _require(type(collect) is bool,'collect muss true oder false sein.')
    initial=[]
    for _,s in SIDES:
        initial.append(Footprint(s,add(start,_local(face,s*.112,s*.012)),face+s*6.,face))
    side=_side(spec.get('first','left'))
    planted={a.s:a for a in initial}
    anchors=[]
    center=start
    for index,row in enumerate(steps,1):
        context=f'Schritt {index}'
        auto=isinstance(row,dict) and 'to' in row
        _keys(row,('to facing' if auto else 'at yaw foot facing')+' duration hold clearance',context)
        goal=_at(ground,row.get('to' if auto else 'at'),context)
        heading=row.get('facing',face)
        if heading=='travel':
            dx,_,dz=sub(goal,center)
            heading=math.degrees(math.atan2(dx,dz)) if math.hypot(dx,dz)>1.e-7 else face
        heading=_open(_number(heading,context+'.facing'),face)
        duration=_positive(row['duration'],context+'.duration') if 'duration' in row else None
        clearance=_number(row.get('clearance',0.),context+'.clearance')
        hold=_number(row.get('hold',0.),context+'.hold')
        _require(min(hold,clearance)>=0.,f'{context}: hold und clearance dürfen nicht negativ sein.')
        if auto:
            settle=collect and (index==len(steps) or hold>0.)
            path=route(center,goal,face,heading,side,style,settle,ground,planted)
        else:
            if 'foot' in row:side=_side(row['foot'])
            path=[(side,goal,heading)]
        for j,(s,p,angle) in enumerate(path):
            if auto:p=(p[0],ground.height(p),p[2])
            yaw=_open(_number(row.get('yaw',angle+6.*s),context+'.yaw'),angle)
            anchor=Footprint(s,p,yaw,angle,duration,hold if j==len(path)-1 else 0.,clearance)
            planted[s]=anchor
            anchors.append(anchor)
            side=-s
        if auto and hold and collect:
            anchors[-1].hold=0.
            side=_close(anchors,planted,ground)
            anchors[-1].hold=hold
        center=goal if auto else sub(goal,_local(heading,.087*s,0.))
        face=heading
    if collect:_close(anchors,planted,ground)
    return start,first,initial,anchors


def make_path(spec,style,fps):
    """Generate one non-looping clip. Coordinates and lengths are in metres."""
    _keys(spec,'name label steps start heading first collect step_time lead_in lead_out terrain look_at','Pfad')
    name=spec.get('name')
    _require(isinstance(name,str) and re.fullmatch(r'AN_[A-Za-z0-9_]+',name),
             'name muss mit AN_ beginnen und nur ASCII-Buchstaben, Ziffern und _ enthalten.')
    label=spec.get('label',name[3:])
    _require(isinstance(label,str) and label.strip(),f'{name}: label muss Text enthalten.')
    ground=_ground(spec.get('terrain',{}))
    start,heading,initial,anchors=_expand(spec,ground,style)
    lead_in=_positive(spec.get('lead_in',.405),'lead_in')
    lead_out=_positive(spec.get('lead_out',.600),'lead_out')
    step_time=_positive(spec['step_time'],'step_time') if 'step_time' in spec else None
    gaze=_vector(spec['look_at'],3,'look_at') if 'look_at' in spec else None
    count=schedule(initial,anchors,fps,style,lead_in,lead_out,step_time,ground)
    all_marks=initial+anchors
    feet=plan_feet(all_marks,ground,count,style,fps)
    plans,pressure=plan_body(start,heading,all_marks,feet,style,fps,gaze)
    samples=finish(plans,pressure,style,fps)
    extras={'terrain':ground.terrain,'footprints':[a.report(fps) for a in all_marks],
            'authored_fingers':True}
    return Clip(name,label,fps,False,samples,metadata=extras)


def load_paths(path,style,fps):
    data=json.loads(Path(path).read_text(encoding='utf-8-sig'))
    _keys(data,'clips','Datei')
    _require(isinstance(data.get('clips'),list) and data['clips'],'Keine Pfade angegeben.')
    result=[]
    for i,spec in enumerate(data['clips'],1):
        try:result.append(make_path(spec,style,fps))
        except ValueError as exc:raise ValueError(f'{Path(path).name}, Pfad {i}: {exc}') from exc
    return result
