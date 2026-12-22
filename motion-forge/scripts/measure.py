"""Reconstruct the exported transforms, then measure active support and loop seams."""
import math
from kinematics import *

def intervals(mask,fps):
    result=[]
    start=None
    for i,flag in enumerate([*mask,False]):
        if flag and start is None: start=i
        if not flag and start is not None:
            result.append([round(start/fps,7),round((i-1)/fps,7)])
            start=None
    return result

def contacts(clip):
    return {n.lower():intervals([bool(f.contacts[n]) for f in clip.frames],clip.fps) for n,_ in SIDES}

def mark_events(clip):
    table=contacts(clip)
    for n,_ in SIDES:
        for t0,t1 in table[n.lower()]:
            if t0>0 or (clip.loop and not clip.frames[-2].contacts[n]):
                if t0<clip.duration-1.e-6:
                    clip.events.append({'time':t0,'event':'foot_down','side':n.lower()})
            if t1<clip.duration-1.e-6:
                clip.events.append({'time':t1,'event':'foot_up','side':n.lower()})
    clip.events.sort(key=lambda e:e['time'])

def interpolate(a,b,u):
    return Sample(lerp(a.root,b.root,u),lerp(a.hips,b.hips,u),
        {n:slerp(a.rotations[n],b.rotations[n],u) for n in JOINTS},
        {n:tuple(set(a.contacts[n]).intersection(b.contacts[n])) for n,_ in SIDES},
        lerp(a.travel,b.travel,u))

def sole(p,q,n):
    return {'heel':add(p[n+'Foot'],rotate(q[n+'Foot'],(0.,-FLOOR,HEEL))),
            'ball':p[n+'Toes'],
            'tip':add(p[n+'Toes'],rotate(q[n+'Toes'],(0.,0.,TIP-BALL)))}

def angle(a,b):
    return math.degrees(2*math.acos(clamp(abs(qdot(normalized(a),normalized(b))))))

def measure(clip,subdivisions=4):
    """Track heel/ball/tip only while each is stationary; inspect all between keys."""
    frames=clip.frames
    fps=clip.fps
    ref={}
    slip=key_slip=penetration=key_pen=gap=peak=0.
    seam=None
    lowest=180.
    highest=0.
    dt=0
    goals=clip.metadata.get('wrist_targets',{})
    obj=clip.metadata.get('prop')
    terrain=clip.metadata.get('terrain')
    if terrain:
        from paths_ground import floor_height
    wrist_peak=grip_peak=grip_key=0.
    grip_count=wrist_count=0
    if clip.loop:
        seam=max(angle(frames[0].rotations[n],frames[-1].rotations[n]) for n in JOINTS)
        dt=length(sub(frames[0].hips,frames[-1].hips))*1000
    for i,a in enumerate(frames):
        if i<len(frames)-1:
            b=frames[i+1]
            peak=max(peak,max(angle(a.rotations[n],b.rotations[n]) for n in JOINTS))
        for subframe in range(subdivisions if i<len(frames)-1 else 1):
            f=a if subframe==0 else interpolate(a,b,subframe/subdivisions)
            p,q=f.fk()
            for n,_ in SIDES:
                side=n.lower()
                if side in goals:
                    track=goals[side]
                    u=subframe/subdivisions
                    target=tuple(mix(x,y,u) for x,y in zip(track[i],track[i+1])) if subframe else track[i]
                    if target[3]>=1.-1.e-7:
                        w=p[n+'Hand']
                        local=rotate(inv(q['Root']),sub(w,f.root))
                        wrist_peak=max(wrist_peak,1000*length(sub(local,target[:3])))
                        wrist_count+=1
                        limits=obj.get('attached') if obj else None
                        attached=not limits or limits[0]-1.e-6<=(i+u)/fps<=limits[1]+1.e-6
                        g=obj['grips'].get(side) if obj and attached else None
                        if g and 'contacts' in obj:
                            g=next((c for c in obj['contacts'] if c['side']==side and
                                    c['start']-1.e-6<=(i+u)/fps<=c['end']+1.e-6),None)
                        if g:
                            a0=obj['transforms'][i]
                            x,r=a0[:3],a0[3:]
                            if subframe:
                                a1=obj['transforms'][i+1]
                                x=lerp(x,a1[:3],u)
                                r=slerp(r,a1[3:],u)
                            target_center=add(x,rotate(r,g['center']))
                            palm=g.get('palm',[(-1 if n=='Left' else 1)*.031,-.076,0.])
                            center=add(local,rotate(qmul(inv(q['Root']),q[n+'Hand']),palm))
                            err=1000*length(sub(center,target_center))
                            grip_peak=max(grip_peak,err)
                            if not subframe: grip_key=max(grip_key,err)
                            grip_count+=1
                knee=angle(I,f.rotations[n+'LowerLeg'])
                lowest=min(lowest,knee)
                highest=max(highest,knee)
                for which,point in sole(p,q,n).items():
                    if clip.in_place: point=add(point,f.travel)
                    height=point[1]-(floor_height(terrain,point) if terrain else 0.)
                    penetration=max(penetration,-height*1000)
                    if not subframe: key_pen=max(key_pen,-height*1000)
                    key=n,which
                    if which not in f.contacts[n]:
                        ref.pop(key,None)
                        continue
                    gap=max(gap,abs(height)*1000)
                    anchor=ref.setdefault(key,point)
                    err=1000*math.hypot(anchor[0]-point[0],anchor[2]-point[2])
                    slip=max(slip,err)
                    if not subframe: key_slip=max(key_slip,err)
    markers={n.lower():{m:intervals([m in f.contacts[n] for f in frames],fps)
                         for m in ['heel','ball','tip']} for n,_ in SIDES}
    distance=sum(length(sub(b.travel,a.travel)) for a,b in zip(frames,frames[1:]))
    metrics=dict(slip_mm=round(slip,5),penetration_mm=round(penetration,5),
                 key_slip_mm=round(key_slip,5),key_penetration_mm=round(key_pen,5),
                 contact_height_error_mm=round(gap,5),max_step_deg=round(peak,4),
                 knee_min_deg=round(lowest,2),knee_max_deg=round(highest,2),
                 seam_deg=None if seam is None else round(seam,6),
                 seam_mm=None if seam is None else round(dt,6))
    # Reconstruct the centre of mass from the exported skeleton. Vertical
    # acceleration is measured only at keys with both feet off the ground.
    # Aerial and support poses may have other contacts, so the metric is
    # attached only to cycles that explicitly declare free flight.
    if clip.metadata.get('gait',{}).get('free_flight'):
        from gravity import mass_center
        y=[mass_center(f)[1]+(f.travel[1] if clip.in_place else 0.) for f in frames]
        errors=[(y[i-1]-2.*y[i]+y[i+1])*fps**2+9.81
                for i in range(1,len(frames)-1) if not any(frames[i].contacts.values())]
        if errors:
            metrics.update(flight_samples=len(errors),
                         flight_vertical_rmse_mps2=round(math.sqrt(sum(e*e for e in errors)/len(errors)),5),
                         flight_vertical_max_mps2=round(max(map(abs,errors)),5))
    if wrist_count:
        metrics.update(wrist_mm=round(wrist_peak,5),wrist_samples=wrist_count)
    if grip_count:
        metrics.update(grip_mm=round(grip_peak,5),key_grip_mm=round(grip_key,5),grip_samples=grip_count)
    metric='grip_mm' if grip_count else 'slip_mm'
    cmp={'label':('Griffabweichung' if grip_count else 'Fußdrift'),'value':metrics[metric],
         'unit':'mm','focus':'hands' if grip_count else 'feet'}
    return dict(name=clip.name,label=clip.label,duration=clip.duration,comparison=cmp,
                frames=len(frames),loop=clip.loop,in_place=clip.in_place,
                speed=round(distance/clip.duration,6),distance=round(distance,6),
                trajectory=[[round(v,8) for v in f.travel] for f in frames],
                contacts=contacts(clip),markers=markers,events=clip.events,metrics=metrics,
                **clip.metadata)

def violations(report):
    """Detect broken exports. Interpolation tolerance is relative to sample rate."""
    for c in report['clips']:
        m=c['metrics']
        budget=(60/report['fps'])**2
        for name,limit in [('key_slip_mm',.05),('key_penetration_mm',.05),
                           ('slip_mm',3.*budget),('penetration_mm',3.*budget),
                           ('seam_mm',.01),('seam_deg',.01),('max_step_deg',55.)]:
            if m.get(name) is not None and m[name]>limit:
                yield f"{c['name']}: {name} = {m[name]} > {limit:.4f}"
        if m.get('flight_vertical_rmse_mps2',0)>.30 and c.get('gait',{}).get('balanced'):
            yield f"{c['name']}: Schwerpunkt im Flug weicht um {m['flight_vertical_rmse_mps2']} m/s² ab."
        if m.get('key_grip_mm',0)>max(.1,c.get('unreachable_mm',0)+.05):
            yield f"{c['name']}: Griffziel nach dem Export verfehlt ({m['key_grip_mm']} mm)"
