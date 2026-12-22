"""Pressure transfer, centre-of-mass preview and coordinated upper-body motion."""
import math
from bisect import bisect_right
from dataclasses import dataclass
from kinematics import SIDES, add, sub, mul, lerp, dot, mix, curve, ease, clamp
from locomotion import Body
from paths_feet import across,forward
from polish import System


def _amount(v):
    """C1 magnitude for motions that reverse in the middle of a stride."""
    x=abs(v)
    return (x*x/.82 if x<.41 else x-.205)/.795


@dataclass
class Guide:
    center:tuple
    pivot:tuple
    minimum:dict
    activity:float
    balance:float
    effort:float


class _Track:
    """Local shape-preserving interpolation with bounded look-ahead cost."""
    def __init__(self,marks):
        table=dict(marks)
        self.times=sorted(table)
        self.rows=[(t,table[t]) for t in self.times]

    def __call__(self,i):
        k=bisect_right(self.times,i)
        return curve(self.rows[max(0,k-2):k+2],i)


def _preview(pressure,start,stop,fps):
    """Invert x'' = g (x - p) / h over the complete finite support sequence."""
    out=[]
    n=len(pressure)
    for axis in (0,2):
        a=[0.]*n
        b=[0.]*n
        b[0]=start[axis]
        b[-1]=stop[axis]
        q=9.81/(.98*fps*fps)
        for i in range(1,n-1):
            a[i]=1./(2.+q-a[i-1])
            b[i]=(b[i-1]+q*pressure[i][axis])*a[i]
        for i in range(n-2,0,-1):b[i]+=a[i]*b[i+1]
        out.append(b)
    return list(zip(out[0],[p[1] for p in pressure],out[1]))


def _smooth_root(rows,first,last,fps):
    """Keep weight shifts in the pelvis and only the broad route on Root."""
    n=len(rows)
    columns=[]
    for axis in range(3):
        eq=System(n)
        data=[v[axis] for v in rows]
        for i,v in enumerate(data):
            eq.term(-v,[(i,1.)],.009)
            if i<2 or i>=n-2:
                eq.term(-(first if i<2 else last)[axis],[(i,1.)],.000001)
            if 0<i<n-1:
                eq.term(0.,[(i-1,1.),(i,-2.),(i+1,1.)],.27/fps**2)
            if 1<i<n-1:
                eq.term(0.,[(i-2,-1.),(i-1,3.),(i,-3.),(i+1,1.)],1.53/fps**3)
        columns.append(eq.step())
    root=list(zip(*columns))
    root[0]=root[1]=first
    root[-1]=root[-2]=last
    return root


def _support(marks,other,left,right,p0,p1,rate):
    """Track heel lift and forefoot loading before the other shoe lands."""
    origin=other.position
    front=forward(other.yaw)
    def adjust(point,i):
        pitch=other.contact(i).pitch
        if abs(pitch)<.05:return point
        z=-.064 if pitch<0. else .150+.042*ease((pitch-28.)/12.)
        return lerp(point,add(origin,mul(front,z)),ease(abs(pitch)/3.35))
    marks.append((left,adjust(p0,left)))
    if other.flat_end<right:
        at=min(right-.02*rate,max(left+.02*rate,other.flat_end+.038*rate))
        if left<at<right:marks.append((at,adjust(p1,at+.035*rate)))
    marks.append((right,adjust(p1,right)))


def _pressure(start,heading,anchors,feet,fps,style):
    """A centre-of-pressure path with one interval per single support."""
    n=len(feet)-1
    rate=fps/style.tempo
    active={a.s:a for a in anchors[:2]}
    cop0=add(start,mul(forward(heading),.016))
    marks=[(0,cop0)]
    levels=[(0,start[1])]
    heights=[(0,start[1]+.977)]
    fore=[(0,0.)]
    lateral=[(0,0.)]
    cross_step=[(0,0.)]
    reverse=[(0,0.)]
    rocker=[(0,0.)]
    slope=[(0,0.)]
    activity=[(0,0.)]
    facing=[(0,heading)]
    effort=[(0,0.)]
    support=[(0,0.)]
    previous=0
    last_floor=start[1]
    last_facing=heading
    for index,b in enumerate(anchors[2:]):
        a=active[b.s]
        other=active[-b.s]
        left=a.off
        right=b.hit
        mid=(left+right)*.5
        start_step=max(0,previous)
        heading_mid=mix(a.facing,b.facing,.5)
        f=forward(heading_mid)
        x=across(heading_mid)
        displacement=sub(b.position,a.position)
        run=max(.03,math.hypot(displacement[0],displacement[2]))
        dx=dot(displacement,x)/run
        dz=dot(displacement,f)/run
        grade=clamp(displacement[1]/.18,-1.,1.)
        crest=max(0.,other.position[1]-max(a.position[1],b.position[1]))
        barrier=ease((b.barrier-max(a.position[1],b.position[1],other.position[1]))/.155)
        if crest:grade=clamp(crest/.18)
        if barrier:grade=max(grade,.63*barrier)
        level=min(b.position[1],other.position[1])
        target_angle=mix(last_facing,b.facing,.69)
        difficult=clamp(abs(grade)+abs(dx)*.73+max(0.,-dz)*.42)
        # A heel-to-ball pressure progression reverses during a back step.
        center=add(other.position,mul(forward(other.yaw),.044))
        line=add(mul(f,.085*dz),mul(x,.028*dx))
        p0=sub(center,mul(line,.68))
        p1=add(center,line)
        lead=dot(sub(b.position,other.position),forward(target_angle))
        amplitude=clamp(lead/.68,-1.15,1.15)
        if index==0:
            prep=add(cop0,add(mul(f,-.047*dz),mul(x,b.s*.033)))
            marks.append((left*.44,prep))
            heights.append((left*.83,last_floor+.954-.012*difficult))
            activity.append((left*.5,.34))
            facing.append((left*.33,heading))
            effort.append((left*.7,difficult*.72))
            fore.append((left*.55,-b.s*.19*amplitude))
        elif left-previous>.28*rate:
            # A scripted dwell comes to rest between both previous marks.
            settle=(previous+left)*.5
            c=lerp(a.position,other.position,.5)
            marks.append((settle,add(c,mul(f,.024))))
            fore.append((settle,0.))
            stable=ease((.54-math.dist(a.position,other.position))/.31)
            heights.append((settle,last_floor+.953+.021*stable))
            activity.append((settle,.12))
            effort.append((settle,.14))
            slope.append((settle,0.))
            lateral.append((settle,0.))
            cross_step.append((settle,0.))
            reverse.append((settle,0.))
            facing.append((settle,last_facing))
            start_step=max(previous,left-.13*rate)
            support.append((start_step,0.))
        _support(marks,other,left,right,p0,p1,rate)
        # On an ascent the hip can rise once the trailing ankle releases.
        # On a descent it must reach the lower plane before heel contact.
        levels.append((right,level))
        middle=mix(last_floor,level,.57 if level>last_floor else .39)
        middle+=.017*barrier
        if crest:
            middle+=.42*crest
            levels.append((mid,middle))
        heights.append((mid,middle+.974-.024*difficult))
        dip=min(.060*rate,(right-left)*.19)
        opened=clamp(b.s*dx)
        heights.append((right+dip,level+.947-.012*abs(amplitude)-.013*difficult-.015*opened))
        load=.70+.30*clamp(run/.87)
        support.extend(((mix(start_step,right,.53),other.s*load),(right,0.)))
        fore.append((right,b.s*amplitude))
        lateral.append((mid,dx))
        cross_step.append((right,b.s*abs(dx)))
        reverse.append((mid,clamp(-dz)))
        rocker.extend(((mid,-.72),(right+dip,.95)))
        slope.append((mid,grade))
        activity.append((mid,1. if not b.collect else .84))
        effort.append((mid,difficult))
        facing.append((right,target_angle))
        previous=right
        active[b.s]=b
        last_floor=level
        last_facing=b.facing
    last=lerp(active[1].position,active[-1].position,.5)
    last=(last[0],last_floor,last[2])
    final_cop=add(last,mul(forward(last_facing),.016))
    rest=min(n,previous+.50*rate)
    marks.extend(((mix(previous,rest,.34),add(final_cop,mul(line,.42))),(rest,final_cop),(n,final_cop)))
    heights.extend(((rest,last_floor+.977),(n,last_floor+.977)))
    levels.append((n,last_floor))
    facing.extend(((rest,last_facing),(n,last_facing)))
    for channel in (support,fore,lateral,rocker,slope,activity,effort,cross_step,reverse):
        channel.extend(((rest,0.),(n,0.)))
    tracks=[_Track(c) for c in (heights,facing,fore,lateral,support,rocker,slope,activity,effort,cross_step,reverse)]
    columns=[_Track([(t,v[j]) for t,v in marks]) for j in range(3)]
    pressure=[tuple(col(i) for col in columns) for i in range(n+1)]
    centroid=_preview(pressure,cop0,final_cop,fps)
    level=_Track(levels)
    route=[(p[0]-.016*forward(tracks[1](i))[0],level(i),
            p[2]-.016*forward(tracks[1](i))[2]) for i,p in enumerate(centroid)]
    return _smooth_root(route,start,last,fps),centroid,pressure,tracks


def _gaze_path(centers,gaze,face,height,rate):
    """A fixed world target can pass directly behind the head or overhead."""
    values=[]
    prev=0.
    for i,c in enumerate(centers):
        h=face(i)
        d=sub(gaze,(c[0],height(i)+.613,c[2]))
        along=dot(d,forward(h))
        side=dot(d,across(h))
        run=math.hypot(side,along)
        raw=math.degrees(math.atan2(side,along)) if run>.03 else prev
        if abs(raw)>115. and prev*raw<0.:
            raw=math.copysign(abs(raw),prev)
        prev=raw
        pitch=-math.degrees(math.atan2(d[1],run))
        values.append((clamp(raw,-57.,57.),clamp(pitch,-35.,42.)))
    def smooth(column):
        row=list(column)
        last=len(row)-1
        for indices,sign in ((range(1,len(row)),1),(range(last-1,-1,-1),-1)):
            for i in indices:
                v=row[i-sign]
                row[i]=clamp(row[i],v-135./rate,v+135./rate)
        eq=System(len(row))
        for i,v in enumerate(row):
            eq.term(-v,[(i,1.)],1.5)
            if 0<i<last:
                eq.term(0.,[(i-1,1.),(i,-2.),(i+1,1.)],280./rate**2)
        return eq.step()
    return list(zip(*[smooth(col) for col in zip(*values)]))


def plan_body(start,heading,anchors,feet,style,fps,gaze):
    root,centers,pivots,tracks=_pressure(start,heading,anchors,feet,fps,style)
    height,face,fore,lateral,support,rocker,slope,activity,effort,cross_step,reverse=tracks
    plans=[]
    guides=[]
    rate=fps/style.tempo
    n=len(feet)-1
    eyes=_gaze_path(centers,gaze,face,height,rate) if gaze is not None else None
    def drive(t):
        return (1.+.23*_amount(slope(t)))*fore(t)+.34*cross_step(t)
    for i,((targets,minimum),center,pivot) in enumerate(zip(feet,centers,pivots)):
        h=face(i)
        env=ease(i/(.35*rate))*ease((n-i)/(.42*rate))
        weight=activity(i)*env
        lateral_step=lateral(i)*weight
        side=_amount(lateral_step)
        back=reverse(i)*weight
        step=slope(i+.08*rate)*weight
        up=_amount(max(0.,step))
        down=_amount(min(0.,step))
        work=effort(i)*weight
        stance=support(i)
        sway=support(i+.078*rate)*env
        beat=rocker(i)*weight
        lead=drive(i+.043*rate)*env
        turn=clamp((face(i+.17*rate)-face(i-.17*rate))/24.,-1.,1.)*env
        p=style.phase()+i/rate*2.15
        slow=math.sin(p)*weight*style.asymmetry
        power=style.energy
        lean=2.+(1.7+style.lean)*weight+up*(8.9-5.*back)+down*2.5+1.5*work+2.5*side+2.*back
        pelvis=(h-1.+weight-5.8*lead*power+.52*slow+2.7*lateral_step,
                6.+1.9*weight+1.2*beat+3.1*work,
                -.5+.5*weight+3.6*sway*power-.8*turn-.38*lateral_step)
        torso=(h+2.-2.*weight+5.4*drive(i+.019*rate)*env*power+5.1*turn+.7*slow+8.8*lateral_step,
               lean+.81*beat-.24*slow+1.45*(up+down)*rocker(i+.06*rate),
               .4-.4*weight-1.85*stance*power-2.9*turn-3.85*lateral_step)
        desired=face(i+.32*rate)-h+24.*lateral(i+.14*rate)*env+.88*lead+1.67*slow
        preview=slope(i+.31*rate)*env
        pitch=1.6*weight+.37*rocker(i-.023*rate)*env+8.8*_amount(max(0.,preview))+16.5*_amount(min(0.,preview))+1.4*side
        if eyes is not None:
            desired,pitch=eyes[i]
            cue=math.copysign(ease((abs(desired)-23.)/34.),desired)
            torso=(torso[0]+7.8*cue,torso[1],torso[2])
            pelvis=(pelvis[0]+1.6*cue,pelvis[1],pelvis[2])
        focus=1. if eyes is not None else env
        head=(h+focus*clamp(desired,-57.,57.),pitch*focus,
              -.25*(1.-weight)-.50*support(i-.025*rate)*env-1.25*turn)
        arms={}
        for limb,s in SIDES:
            a=s*drive(i-.025*rate)*env
            elbow=s*drive(i-.062*rate)*env
            delay=s*drive(i-.109*rate)*env
            asym=style.asymmetry*weight*s
            z=style.arms*(1.+.037*asym+.027*slow)
            swing=mix(7.5 if s>0 else 5.,8.6,weight)+z*(18.6*a+1.17*beat)-2.*turn*s
            swing+=2.1*back+side*(1.9*beat-3.5*s*lateral_step)-1.7*up
            flex=mix(17. if s>0 else 19.5,22.4,weight)-11.*elbow*z+8.9*work+1.2*asym
            flex+=14.*side+9.*back+5.5*up+2.4*work*beat
            abd=mix(8.4 if s>0 else 8.1,11.4,weight)+1.55*a+5.2*work+2.55*_amount(turn)-1.9*s*lateral_step
            abd+=side*(6.+3.7*beat)+4.8*down+2.3*back
            inward=mix(6. if s>0 else 5.,8.4,weight)-4.5*elbow+1.1*asym
            wrist=mix(-1. if s>0 else .8,.15,weight)-6.6*delay+1.5*s*stance*env+.6*asym
            arms[limb]=(swing,flex,abd,inward,wrist)
        offset=.029+.0033*(torso[1]-2.)+.006*weight
        x,_,z=sub(center,mul(forward(h),offset))
        hip=(x,height(i)+.0017*slow,z)
        arc=(1.74*support(i+.06*rate)*env,.77*beat,.75*drive(i-.03*rate)*env)
        body=Body(hip,pelvis,torso,head,arms,heading=h,clavicle=1.19*beat-.46*slow,
                  spine_arc=arc,shoulder_roll=1.32*stance*env,shoulder_reach=1.67*lead,
                  palm_turn=4.23*stance*env,knee_track=.96*lead+1.3*turn,
                  reach=.8964,soften=.0011)
        plans.append((root[i],body,targets))
        guides.append(Guide(center,pivot,minimum,weight,stance,work))
    return plans,guides
