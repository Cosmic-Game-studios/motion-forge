"""Recheck world targets and terrain directly from an exported Motion Forge GLB.

No motion generator, IK solver or measure routine participates. Use
shoe_check.py separately for the triangle-level geometry audit.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path

from glb_io import read_glb
from kinematics import add, lerp, normalized, qmul, rotate, slerp


_Z={'heel':-.072,'ball':.147,'tip':.195}
_FEET=('left','right')


def _require(test,message):
    if not test:raise ValueError(message)


def _surface(data):
    base=data['base']
    boxes=[]
    for box in data['boxes']:
        x,y,z=box['center']
        w,d=box['size']
        a=math.radians(box['yaw'])
        boxes.append((x,y,z,math.cos(a),math.sin(a),w/2,d/2))
    def height(point):
        x,_,z=point
        top=base
        for u,y,v,c,s,w,d in boxes:
            if y>top and abs(c*(x-u)-s*(z-v))<=w+1e-8 and abs(s*(x-u)+c*(z-v))<=d+1e-8:
                top=y
        return top
    return height


def _poses(doc,read,anim,meta,subframes):
    """Reconstruct the exported leg hierarchy from local GLB transforms."""
    nodes=doc['nodes']
    parents={child:i for i,row in enumerate(nodes) for child in row.get('children',())}
    ids={node['name']:i for i,node in enumerate(nodes)}
    chain=['Root','Hips']+[s.title()+k for s in _FEET for k in ('UpperLeg','LowerLeg','Foot','Toes')]
    tracks={}
    count=meta['frames']
    fps=anim['extras']['fps']
    times=set()
    for c in anim['channels']:
        target=c['target']
        node=nodes[target['node']]['name']
        if node not in chain:continue
        data=anim['samplers'][c['sampler']]
        _require(data.get('interpolation','LINEAR')=='LINEAR','Unerwartete GLB-Interpolation.')
        values=read(data['output'])
        _require(len(values)==count,'Anzahl der Keys stimmt nicht mit dem Bericht überein.')
        times.add(data['input'])
        tracks[node,target['path']]=values
    for index in times:
        grid=read(index)
        _require(len(grid)==count and all(abs(v[0]-i/fps)<1.e-5 for i,v in enumerate(grid)),
                 'Unerwartetes Zeitraster der GLB.')
    for k in range((count-1)*subframes+1):
        i,phase=divmod(k,subframes)
        j=min(i+1,count-1)
        u=phase/subframes
        pos={}
        rot={}
        for name in chain:
            node=ids[name]
            row=nodes[node]
            _require('matrix' not in row and row.get('scale',[1,1,1])==[1,1,1],'Unerwartete Knochenskalierung.')
            loc=tracks.get((name,'translation'))
            p=lerp(loc[i],loc[j],u) if loc else row['translation']
            q=tracks[name,'rotation']
            orientation=normalized(slerp(q[i],q[j],u))
            if name=='Root':
                if meta['in_place']:
                    route=meta['trajectory']
                    p=add(p,lerp(route[i],route[j],u))
            else:
                parent=nodes[parents[node]]['name']
                p=add(pos[parent],rotate(rot[parent],p))
                orientation=qmul(rot[parent],orientation)
            pos[name],rot[name]=p,orientation
        yield pos,rot


def _recipe(spec,meta):
    """Match authored world markings independently of automatically added steps."""
    terrain=spec.get('terrain',{})
    boxes=[dict(box,yaw=box.get('yaw',0.)) for box in terrain.get('boxes',[])]
    _require(dict(base=terrain.get('base',0.),boxes=boxes)==meta['terrain'],
             f"{meta['name']}: Gelände weicht von der Eingabe ab.")
    rows=iter(meta['footprints'][2:])
    count=0
    for step in spec['steps']:
        if 'at' not in step:continue
        point=step['at']
        for row in rows:
            x,y,z=row['position']
            target=(x,z) if len(point)==2 else (x,y,z)
            if math.dist(point,target)>1e-6:continue
            if step.get('foot',row['side'])!=row['side']:continue
            if abs(math.remainder(step.get('yaw',row['yaw'])-row['yaw'],360.))>1.e-6:continue
            break
        else:raise ValueError(f"{meta['name']}: vorgegebene Position fehlt bei {point}.")
        count+=1
    last=spec['steps'][-1]
    if 'to' in last and spec.get('collect',True):
        x,y,z=meta['trajectory'][-1]
        goal=last['to']
        _require(math.dist(goal,(x,z) if len(goal)==2 else (x,y,z))<1.e-5,
                 f"{meta['name']}: Endposition stimmt nicht mit Wegziel überein.")
    return count


def _references(meta,fps,subframes):
    count=(meta['frames']-1)*subframes+1
    result={}
    for side in _FEET:
        marks=[p for p in meta['footprints'] if p['side']==side]
        contacts=meta['contacts'][side]
        _require(len(contacts)==len(marks),f'{side}: Anzahl der Abdrücke und Kontakte weicht ab.')
        goals=[None]*count
        swing=[False]*count
        index=lambda t:round(t*fps)*subframes
        previous=None
        for row,(a,b) in zip(marks,contacts):
            _require(max(abs(a-row['start']),abs(b-row['end']))<1e-6,
                     f'{side}: Kontaktzeit stimmt nicht mit Abdruck überein.')
            x,y,z=row['position']
            heading=math.radians(row['yaw'])
            ref={m:(x+v*math.sin(heading),y,z+v*math.cos(heading)) for m,v in _Z.items()}
            begin,end=index(a),index(b)
            if previous is not None:
                _require(begin>previous,f'{side}: überlagerte Kontaktzeiten.')
                for i in range(previous+1,begin):
                    swing[i]=.25<=(i-previous)/(begin-previous)<=.79
            for i in range(begin,end+1):goals[i]={}
            for marker,ranges in meta['markers'][side].items():
                for t0,t1 in ranges:
                    for i in range(max(begin,index(t0)),min(end,index(t1))+1):
                        goals[i][marker]=ref[marker]
            for i in range(begin,end+1):
                _require(bool(goals[i]),f'{side}: Marker im Kontakt fehlen.')
                if index(row['flat_start'])<=i<=index(row['flat_end']):
                    _require(set(goals[i])==set(_Z),f'{side}: unvollständiger Sohlenkontakt.')
            previous=end
        result[side]=goals,swing
    return result


def check(path,subframes=4,recipes=(),only=None,tolerance_mm=1.):
    """Return one audit row per path in a GLB/report pair."""
    path=Path(path)
    _require(type(subframes) is int and 1<=subframes<=32,'Teilung zwischen 1 und 32 wählen.')
    _require(math.isfinite(tolerance_mm) and tolerance_mm>=0.,'Ungültige Toleranz.')
    report=json.loads(path.with_suffix('.json').read_text(encoding='utf-8-sig'))
    _require(hashlib.sha256(path.read_bytes()).hexdigest()==report['glb_sha256'],
             'GLB und Ergebnisbericht gehören nicht zusammen.')
    doc,read=read_glb(path)
    clips={a['name']:a for a in doc['animations']}
    source={c['name']:c for p in recipes for c in json.loads(Path(p).read_text(encoding='utf-8-sig'))['clips']}
    output=[]
    for meta in report['clips']:
        name=meta['name']
        if 'footprints' not in meta or (only and name not in only):continue
        animation=clips[name]
        fps=animation['extras']['fps']
        _require(animation['extras']['inPlace']==meta['in_place'],'In-Place-Flag weicht ab.')
        heights=_surface(meta['terrain'])
        refs=_references(meta,fps,subframes)
        result=dict(name=name,footprints=len(meta['footprints']),fps=fps,subframes=subframes)
        if name in source:result['explicit_targets']=_recipe(source[name],meta)
        key=peak=penetration=hover=root_error=0.
        swing=math.inf
        tested=0
        last=(meta['frames']-1)*subframes
        ends={}
        for k,(p,q) in enumerate(_poses(doc,read,animation,meta,subframes)):
            if k%subframes==0:
                root_error=max(root_error,math.dist(p['Root'],meta['trajectory'][k//subframes]))
            if k in (0,subframes,last-subframes,last):ends[k]=p['Root']
            _require(any(refs[s][0][k] for s in _FEET),f'{name}: ungeplanter Flug zwischen Abdrücken.')
            for side in _FEET:
                goals,moving=refs[side]
                stem=side.title()
                heel=add(p[stem+'Foot'],rotate(q[stem+'Foot'],(0.,-.086,-.072)))
                ball=p[stem+'Toes']
                tip=add(ball,rotate(q[stem+'Toes'],(0.,0.,.048)))
                actual={'heel':heel,'ball':ball,'tip':tip}
                gap=min(v[1]-heights(v) for v in actual.values())
                penetration=max(penetration,-gap)
                if goals[k]:
                    for marker,target in goals[k].items():
                        error=math.dist(actual[marker],target)
                        tested+=1
                        peak=max(peak,error)
                        if k%subframes==0:key=max(key,error)
                    hover=max(hover,gap)
                if moving[k]:swing=min(swing,gap)
        mm=lambda v:round(v*1000.,5)
        boundary=max(math.dist(ends[0],ends[subframes]),math.dist(ends[last],ends[last-subframes]))*fps
        result.update(marker_samples=tested,key_target_mm=mm(key),target_mm=mm(peak),
                      root_track_mm=mm(root_error),root_boundary_mm_s=mm(boundary),
                      marker_depth_mm=mm(penetration),hover_mm=mm(hover),
                      min_mid_swing_mm=mm(swing) if math.isfinite(swing) else None)
        result['tolerance_mm']=tolerance_mm
        result['ok']=bool(tested and mm(max(key,root_error))<=.05 and mm(boundary)<=.1 and
                          mm(max(peak,penetration,hover))<=tolerance_mm)
        output.append(result)
    _require(output,'Keine Pfadclips mit Fußabdrücken gefunden.')
    names={c['name'] for c in output}
    if only:_require(set(only)<=names,'Nicht alle angeforderten Pfadclips gefunden.')
    if source:_require(names<=set(source),'Für jeden geprüften Pfad das passende Rezept angeben oder --only wählen.')
    return output


def main():
    cli=argparse.ArgumentParser(description='Prüfe Welt-Fußabdrücke und Boden aus GLB und JSON.')
    cli.add_argument('glb',type=Path)
    cli.add_argument('--subframes','--substeps',type=int,default=4,metavar='N')
    cli.add_argument('--tolerance-mm',type=float,default=1.)
    cli.add_argument('--recipe',type=Path,action='append',default=[])
    cli.add_argument('--only',nargs='+')
    args=cli.parse_args()
    try:
        rows=check(args.glb,args.subframes,args.recipe,args.only,args.tolerance_mm)
    except (ValueError,OSError,KeyError,ImportError,IndexError,TypeError) as exc:cli.error(str(exc))
    print(json.dumps(rows,indent=2))
    return 0 if all(row['ok'] for row in rows) else 1


if __name__=='__main__':raise SystemExit(main())
