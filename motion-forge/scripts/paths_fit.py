"""Sparse multi-frame fit for a directed walk on level or stepped ground.

Optimise the world pelvis and free ankle height. Stance transforms and the
horizontal routes of the two shoes are fixed before this solve.
"""
import math
from kinematics import (SIDES, OFFSET, UPPER, LOWER, BIND, TIPS, add, sub, dot, lerp, mul,
                        cross, clamp, ease, euler, rotate, mix)
from hands import SHAPES,curl_hand
from locomotion import solve
from paths_feet import forward,across
from polish import System


def _smooth(values,n):
    """Zero-phase triangular moving average with symmetric end padding."""
    for _ in range(2):
        x=[values[0]]*n+list(values)+[values[-1]]*n
        prefix=[0.]
        for v in x:prefix.append(prefix[-1]+v)
        values=[(prefix[i+2*n+1]-prefix[i])/(2*n+1) for i in range(len(values))]
    return values


def _inertia(plans,guides,fps):
    """Approximate inertial loads from the skeleton, never from recordings."""
    centers=[]
    offsets=[]
    local=[]
    for i,plan in enumerate(plans):
        try:p,q=solve(*plan).fk()
        except ValueError as exc:
            raise ValueError(f'{i/fps:.3f}s: Standweite und Stufenhöhe prüfen, Ziel außer Reichweite.') from exc
        masses=[(.433,lerp(p['Hips'],p['Neck'],.475)),
                (.081,add(p['Head'],rotate(q['Head'],(0.,.094,.018))))]
        for n,_ in SIDES:
            for a,b,w in [('UpperLeg','LowerLeg',.125),('LowerLeg','Foot',.05),
                          ('Foot','Toes',.015),('UpperArm','LowerArm',.031),('LowerArm','Hand',.022)]:
                masses.append((w,lerp(p[n+a],p[n+b],.446)))
        c=tuple(sum(w*v[j] for w,v in masses) for j in range(3))
        centers.append(c)
        offsets.append(sub(c,p['Hips']))
        local.append([(w,sub(v,c)) for w,v in masses])
    n=len(centers)
    raw=[[0.]*n for _ in range(3)]
    for i in range(1,n-1):
        tau=(0.,0.,0.)
        for (_,a),(w,b),(_,c) in zip(local[i-1],local[i],local[i+1]):
            tau=add(tau,mul(cross(b,add(a,c)),w*fps*fps))
        raw[0][i]=tau[2]
        raw[1][i]=(centers[i-1][1]-2.*centers[i][1]+centers[i+1][1])*fps**2
        raw[2][i]=-tau[0]
    forces=list(zip(*[_smooth(v,max(1,round(.033*fps))) for v in raw]))
    motion=list(zip(*[_smooth(v,max(1,round(.022*fps))) for v in zip(*offsets)]))
    result=[]
    for c,off,force,g in zip(centers,motion,forces,guides):
        h=clamp(c[1]-g.pivot[1],.72,1.19)
        load=clamp(9.81+force[1],3.,17.)/h
        result.append((off,load,mul(force,1./h)))
    return result


def _limits(d):
    # Continue with the tangent at 10° to keep the solver away from the
    # singularity of an almost straight leg.
    k=math.radians(10.)
    length=math.sqrt(UPPER**2+LOWER**2+2.*UPPER*LOWER*math.cos(k))
    if d<length:
        theta=math.acos(clamp((d*d-UPPER**2-LOWER**2)/(2.*UPPER*LOWER),-.999999,.999999))
        return theta,-d/(UPPER*LOWER*math.sin(theta))
    derivative=-length/(UPPER*LOWER*math.sin(k))
    return k+(d-length)*derivative,derivative


def _leg(eq,record,side,f,hip,offset,h,ankle,y):
    dx,dy,dz=r=sub(add(hip,offset),(f.pos[0],y,f.pos[2]))
    dy=max(.04,dy)
    d=math.sqrt(dx*dx+dy*dy+dz*dz)
    theta,dk=_limits(d)
    axis=forward(f.yaw)
    z=dot(r,axis)
    x=dot(r,across(f.yaw))
    vz=dy*dy+z*z
    vx=dy*dy+x*x
    gk=[]
    gt=[]
    gx=[]
    variables=[(h,1.,0.,0.),(h+1,0.,1.,0.),(h+2,0.,0.,1.)]
    if ankle is not None:variables.append((ankle,0.,-1.,0.))
    for index,a,b,c in variables:
        gk.append((index,dk*(dx*a+dy*b+dz*c)/d))
        gt.append((index,(z*b-dy*(axis[0]*a+axis[2]*c))/vz))
        gx.append((index,(dy*(axis[2]*a-axis[0]*c)-x*b)/vx))
    tilt=math.atan2(-z,dy)
    angle=math.radians(f.pitch)+tilt-.5*theta
    ga=[(j,q-.5*p) for (j,p),(_,q) in zip(gk,gt)]
    record(side+'k',theta,gk,30.)
    record(side+'f',tilt,gt,18.)
    record(side+'x',math.atan2(x,dy),gx,15.)
    record(side+'a',angle,ga,62.)
    if theta<.197:eq.term(theta-.197,gk,.014)
    if theta>2.305:eq.term(theta-2.305,gk,.021)
    if angle<-.504:eq.term(angle+.504,ga,.035)
    if angle>.48:eq.term(angle-.48,ga,.043)


def _fit(plans,guides,style,fps):
    n=len(plans)
    scale=style.tempo**2
    idx={}
    values=[]
    sigmas=[]
    limits={}
    joints={}
    for i,(_,b,feet) in enumerate(plans):
        idx[i]=len(values)
        initial=b.hip
        for side,_ in SIDES:
            f=feet[side]
            joints[i,side]=rotate(euler(*b.pelvis),OFFSET[side+'UpperLeg'])
            if i>=n-2:
                dx,_,dz=sub(add(initial,joints[i,side]),f.pos)
                end=f.pos[1]+math.sqrt(max(0.,.891**2-dx**2-dz**2))-joints[i,side][1]
                initial=(initial[0],min(initial[1],end),initial[2])
        values.extend(initial)
        gate=ease((min(i,n-1-i)-1.)/(.17*fps))
        sigmas.extend(.000001+s*gate for s in (.035,.011,.035))
        for side,low in guides[i].minimum.items():
            idx[i,side]=len(values)
            limits[len(values)]=low
            values.append(feet[side].pos[1])
            sigmas.append(.014)
    prior=values[:]
    def apply():
        for i,(_,b,feet) in enumerate(plans):
            h=idx[i]
            b.hip=tuple(values[h:h+3])
            for side,_ in SIDES:
                j=idx.get((i,side))
                if j is not None:
                    x,_,z=feet[side].pos
                    feet[side].pos=(x,max(values[j],limits[j]),z)
    loads=None
    for iteration in range(6):
        if iteration in (1,3):
            apply()
            loads=_inertia(plans,guides,fps)
        eq=System(len(values))
        for j,v in enumerate(values):
            eq.term(v-prior[j],[(j,1.)],sigmas[j])
            if j in limits and v<limits[j]:
                eq.term(v-limits[j],[(j,1.)],.00016)
        channels={}
        def record(key,value,grad,sigma):
            channels.setdefault((key,sigma),[]).append((value,grad))
        for i,(_,body,feet) in enumerate(plans):
            h=idx[i]
            hip=tuple(values[h:h+3])
            for axis,v in enumerate(hip):
                record(axis,v,[(h+axis,1.)],2.65 if axis==1 else 2.45)
            for side,_ in SIDES:
                f=feet[side]
                j=idx.get((i,side))
                y=f.pos[1] if j is None else values[j]
                record(side+'y',y,[] if j is None else [(j,1.)],31.)
                _leg(eq,record,side,f,hip,joints[i,side],h,j,y)
        for (key,tol),seq in channels.items():
            sigma=tol*scale/fps**2
            for i in range(1,n-1):
                (a,g0),(b,g1),(c,g2)=seq[i-1:i+2]
                if not(g0 or g1 or g2):continue
                acc=a-2.*b+c
                grad=g0+[(k,-2.*v) for k,v in g1]+g2
                eq.term(acc,grad,sigma)
                if key in ('Lefty','Righty','Leftk','Rightk') and i+2<n:
                    d,g3=seq[i+2]
                    smooth=620. if key.endswith('y') else 1350.
                    eq.term(d-3.*c+3.*b-a,[(k,-v) for k,v in g0]+[(k,3.*v) for k,v in g1]
                            +[(k,-3.*v) for k,v in g2]+g3,smooth*scale*style.tempo/fps**3)
                if type(key) is not int:continue
                if i+2<n:
                    d,g3=seq[i+2]
                    jerk=d-3.*c+3.*b-a
                    eq.term(jerk,[(k,-v) for k,v in g0]+[(k,3.*v) for k,v in g1]
                            +[(k,-3.*v) for k,v in g2]+g3,
                            (52. if key==1 else 36.)*scale*style.tempo/fps**3)
                if loads and key!=1:
                    off,load,tau=loads[i]
                    ref=guides[i].pivot[key]
                    delta=loads[i-1][0][key]-2.*off[key]+loads[i+1][0][key]
                    rate=load/fps**2
                    residual=acc+delta-rate*(b+off[key]-ref)-tau[key]/fps**2
                    gradient=[grad[0],(grad[1][0],-2.-rate),grad[2]]
                    eq.term(residual,gradient,.31*scale/fps**2)
        step=eq.step()
        for j,d in enumerate(step):values[j]+=.80*d
        if iteration>=4 and max(map(abs,step))<.000015:break
    apply()


def _hand_space(pos,rot,body,side,s):
    """Local Jacobian of finger-to-thigh clearance under shoulder abduction."""
    shoulder=pos[side+'UpperArm']
    axis=mul(forward(mix(body.heading,body.torso[0],.8)),s)
    start=pos[side+'UpperLeg']
    line=sub(pos[side+'LowerLeg'],start)
    length2=dot(line,line)
    probes=[(pos[side+'Hand'],.032)]
    for digit in ('Thumb','Index','Middle','Ring','Little'):
        chain=side+digit
        probes.extend((pos[chain+str(i)],r) for i,r in enumerate((.013,.011,.010),1))
        end=chain+'3'
        probes.append((add(pos[end],rotate(rot[end],sub(TIPS[end],BIND[end]))),.008))
    angle=0.
    for point,radius in probes:
        t=clamp(dot(sub(point,start),line)/length2)
        normal=sub(point,add(start,mul(line,t)))
        distance=math.sqrt(dot(normal,normal))
        deficit=.095-.031*t+radius+.004-distance
        if deficit<=0.:continue
        gradient=dot(normal,cross(axis,sub(point,shoulder)))/max(.001,distance)
        angle=max(angle,math.degrees(deficit/max(.19,gradient)))
    return min(12.,angle*1.14)


def _anticipate(values,rate):
    """Round the protective motion over the approach and follow-through."""
    n=len(values)
    span=max(2,round(rate*.18))
    out=[0.]*n
    for i,amount in enumerate(values):
        if amount<=0.:continue
        for j in range(max(0,i-span),min(n,i+span+1)):
            out[j]=max(out[j],amount*ease(1.-abs(j-i)/span))
    return _smooth(out,max(1,round(rate*.029)))


def finish(plans,guides,style,fps):
    _fit(plans,guides,style,fps)
    def pose(i):
        g=guides[i]
        try:f=solve(*plans[i])
        except ValueError as exc:
            raise ValueError(f'{i/fps:.3f}s: Standweite und Stufenhöhe prüfen, Ziel außer Reichweite.') from exc
        for side,s in SIDES:
            finger=clamp(g.activity*(.35+.18*math.sin(i/fps*4.2+style.phase()+.6*s))
                         +.09*s*g.balance+.12*g.effort)
            curl_hand(f,side,[mix(a,b,finger) for a,b in zip(SHAPES['rest'],SHAPES['relaxed'])])
        return f
    frames=[]
    motions={n:[] for n,_ in SIDES}
    for i,(_,body,_) in enumerate(plans):
        frame=pose(i)
        frames.append(frame)
        p,q=frame.fk()
        for side,s in SIDES:
            motions[side].append(_hand_space(p,q,body,side,s))
    changes=set()
    for side,values in motions.items():
        if max(values)<.001:continue
        for i,degrees in enumerate(_anticipate(values,fps/style.tempo)):
            if degrees<.0001:continue
            arms=plans[i][1].arms
            swing,flex,abd,inward,wrist=arms[side]
            arms[side]=(swing,flex,abd+degrees,inward,wrist)
            changes.add(i)
    for i in changes:frames[i]=pose(i)
    return frames
