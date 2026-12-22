"""Support sequencing, rocker kinematics and terrain-aware swing trajectories."""
import math
from dataclasses import dataclass
from kinematics import (BALL, FLOOR, HEEL, TIP, add, sub, mul,
                        dot, rotate, ry, curve, clamp, ease, mix, herm)
from locomotion import Foot, plant, toe_angle, ankle_speed
from polish import System


@dataclass
class Footprint:
    s:int
    position:tuple
    yaw:float
    facing:float
    duration:float|None=None
    hold:float=0.
    clearance:float=0.
    collect:bool=False
    hit:int=0
    off:int=0
    flat_start:int=0
    flat_end:int=0
    strike:float=0.
    push:float=0.
    strike_rate:float=0.
    push_rate:float=0.
    release:float=0.
    drive:float=1.98
    attack:float=0.
    acceptance:float=1.68
    barrier:float=-math.inf

    @property
    def side(self):
        return 'Left' if self.s==1 else 'Right'

    def report(self,fps):
        return dict(side=self.side.lower(),position=list(self.position),
                    yaw=self.yaw,facing=self.facing,
                    start=self.hit/fps,end=self.off/fps,
                    flat_start=self.flat_start/fps,flat_end=self.flat_end/fps)

    def contact(self,i):
        if i<self.flat_start:
            p=herm(self.strike,0.,-self.acceptance*self.strike,0.,(i-self.hit)/(self.flat_start-self.hit))
        elif i>self.flat_end:
            p=herm(0.,self.push,0.,self.drive*self.push,(i-self.flat_end)/(self.off-self.flat_end))
        else:p=0.
        return plant(self.position,self.yaw,p)


def forward(yaw):
    a=math.radians(yaw)
    return math.sin(a),0.,math.cos(a)


def across(yaw):
    a=math.radians(yaw)
    return math.cos(a),0.,-math.sin(a)


def _roll(a,b,stance):
    delta=sub(b.position,a.position)
    run=math.hypot(delta[0],delta[2])
    heading=mix(a.facing,b.facing,.5)
    direction=dot(delta,forward(heading))/max(.05,run)
    trail=dot(sub(stance.position,a.position),forward(a.facing))
    lead=dot(sub(b.position,stance.position),forward(b.facing))
    forward_weight=ease((direction-.03)/.74)
    backward=ease((-direction-.03)/.74)
    push=mix(10.4,22.+31.*clamp(trail/.68),forward_weight)
    push=mix(push,-8.-10.*clamp(-trail/.55),backward)
    strike=mix(2.4,-3.-16.8*clamp(lead/.68),forward_weight)
    strike=mix(strike,9.+10.*clamp(-lead/.55),backward)
    dy=delta[1]
    crest=max(stance.position[1],b.barrier)-max(a.position[1],b.position[1])
    if crest>.001:
        # A single raised tread has to be cleared on both sides.
        push=36.+4.*clamp(trail/.42)
        strike=10.+3.*clamp(crest/.24)
        a.drive=1.14
        a.release=.21
    elif dy>.001:
        # A short forefoot rocker leaves space in front of the upper riser.
        push=mix(push,34.+5.*clamp(trail/.40),ease(dy/.135))
        strike=mix(strike,3.8,ease(dy/.105))
        a.drive=mix(1.98,1.14,ease(dy/.135))
        a.release=.21
    elif dy<-.001:
        push=mix(push,42.+7.*clamp(trail/.38),ease(-dy/.135))
        strike=mix(strike,10.+3.*clamp(-dy/.24),ease(-dy/.105))
        a.drive=mix(1.98,.91,ease(-dy/.135))
        a.release=.424
    if backward>.5 and (abs(dy)>.001 or crest>.001):
        # In reverse the heel leaves last. Keep the receiving heel raised
        # until the pelvis has caught up with a higher tread.
        push=-8.-8.*clamp(-trail/.50)
        a.drive=1.85
        a.release=.168
        high=ease((b.position[1]-stance.position[1])/.14)
        strike=mix(13.5+5.*clamp(-lead/.5),37.,high)
        b.attack=mix(.129,.426,high)
        b.acceptance=mix(1.58,.5,high)
    if run<.27:
        # A small adjustment or pivot needs a short, low rocker.
        amount=ease(run/.27)
        push=mix(2.8,push,amount)
        strike=mix(1.65,strike,amount)
    if b.collect:strike=3.4 if dy>=-.001 else 9.
    a.push=push
    b.strike=strike
    return run,abs(direction)


def schedule(initial,anchors,fps,style,lead_in,lead_out,step_time,ground=None):
    """Assign the moments of fixed support first. Time quantization is global."""
    by_side={a.s:a for a in initial}
    now=lead_in/style.tempo
    for j,b in enumerate(anchors):
        a,other=by_side[b.s],by_side[-b.s]
        if ground is not None:b.barrier=ground.highest_between(a.position,b.position)
        run,direction=_roll(a,b,other)
        height=abs(b.position[1]-a.position[1])
        crest=max(0.,max(other.position[1],b.barrier)-max(a.position[1],b.position[1]))
        height+=2.*crest
        turn=abs(b.facing-a.facing)
        seconds=(.38+.126*min(1.48,run)+.061*(1.-direction)
                 +.39*height+.045*ease(height/.145)+.066*clamp(turn/75.)+.063*ease(crest/.16))
        if a.push<0.:seconds+=.118*ease(height/.14)
        seconds*=1.+.014*style.asymmetry*math.sin(1.74*j+style.phase())
        period=(b.duration or step_time or seconds)/style.tempo
        # Double support takes longer when accepting weight on a different level.
        ds=period*(.21+.047*clamp(height/.19)+.034*(1.-direction))
        transfer=ds
        if j and a is anchors[j-1]:
            # A change in the leading side can demand a second step with
            # the same foot. Allow a short replant before the next release.
            transfer=max(ds,.236/style.tempo)
            a.strike*=.41
            a.push*=.54
            a.release=.122
            a.drive=1.53
        off=now+(transfer if j else 0.)
        now=off+(period-ds)
        a.off=round(off*fps)
        b.hit=round(now*fps)
        if a.off<=a.hit+2 or b.hit<=a.off+2 or (j and a.off<=anchors[j-1].hit):
            raise ValueError(f'Schritt {j+1}: mehr Zeit für Übernahme und Schwung vorsehen.')
        by_side[b.s]=b
        now+=b.hold/style.tempo
    count=round((now+lead_out/style.tempo)*fps)
    for a in by_side.values():a.off=count
    for a in initial+anchors:
        slots=a.off-a.hit
        if slots<2:raise ValueError('Zu wenig Zeit zum Aufsetzen des letzten Fußes.')
        attack=round(fps*(a.attack or .082+.031*clamp(abs(a.strike)/20.))/style.tempo) if a.strike else 0
        release=round(fps*(a.release or .122+.118*clamp(abs(a.push)/52.))/style.tempo) if a.push else 0
        scale=min(1.,(slots-1)/max(1,attack+release))
        attack=max(1,int(attack*scale)) if attack else 0
        release=max(1,int(release*scale)) if release else 0
        a.flat_start=a.hit+attack
        a.flat_end=a.off-release
        a.strike_rate=-a.acceptance*a.strike*fps/max(1,attack)
        a.push_rate=a.drive*a.push*fps/max(1,release)
    return count


def sole_panels(foot):
    """Conservative lower envelope of Aero's split shoe in world coordinates."""
    q=foot.rot
    tq=foot.toe_rot
    ball=add(foot.pos,rotate(q,(0.,-FLOOR,BALL)))
    def ring(z,w,h=0.,toe=False):
        if toe:return [add(ball,rotate(tq,(x,h,z-BALL))) for x in (-w,w)]
        return [add(foot.pos,rotate(q,(x,h-FLOOR,z))) for x in (-w,w)]
    rows=[ring(-.086,.034,.014),ring(HEEL,.048),ring(.018,.056),
          ring(BALL,.063),ring(TIP,.054,0.,True),ring(.225,.028,.014,True),
          ring(.225,.025,.048,True)]
    return [(u[0],u[1],v[1],v[0]) for u,v in zip(rows,rows[1:])]


def _check_anchor(ground,a):
    p=a.position
    for z in (HEEL,BALL,TIP):
        v=add(p,mul(forward(a.yaw),z))
        if abs(ground.height(v)-p[1])>1.e-6:
            raise ValueError(f'{a.side} bei {p}: Ferse und Vorfuß müssen auf derselben Trittfläche liegen.')
    if ground.clearance(sole_panels(plant(p,a.yaw)),.001)>.0005:
        raise ValueError(f'{a.side} bei {p}: Schuh schneidet eine höhere Stufenkante.')


def _check_pair(a,b):
    """Separating-axis test of the two flat shoe outlines at a transfer."""
    dx,dy,dz=sub(a.position,b.position)
    if abs(dy)>.105 or math.hypot(dx,dz)>.41:return
    def outline(foot):
        half=((.036,-.080),(.054,-.02),(.062,.13),(.057,.186),(.023,.221))
        hull=half+tuple((-x,z) for x,z in reversed(half))
        return [add(foot.position,rotate(ry(foot.yaw),(x,0.,z))) for x,z in hull]
    u,v=outline(a),outline(b)
    for own,other in ((u,v),(v,u)):
        for i,k in enumerate(own):
            x,_,z=sub(k,own[i-1])
            if all(z*(p[0]-k[0])-x*(p[2]-k[2])>.002*math.hypot(x,z) for p in other):
                return
    raise ValueError(f'Abdrücke bei {a.position} und {b.position} überlappen sich. Stand verbreitern.')


def _smooth(values,fps,prior,acceleration,jerk,start,stop,minimum=None):
    """Fit a smooth free segment with fixed endpoints and rocker velocities."""
    last=len(values)-1
    out=values[:]
    for _ in range(6 if minimum is not None else 1):
        eq=System(last-1)
        for i in range(1,last):
            eq.term(out[i]-values[i],[(i-1,1.)],prior)
            if minimum is not None and out[i]<minimum[i]:
                eq.term(out[i]-minimum[i],[(i-1,1.)],.00016)
        extended={-1:values[0]-start/fps,last+1:values[-1]+stop/fps}
        def diff(i,weights,sigma):
            val=0.
            grad=[]
            for k,w in enumerate(weights,i):
                val+=w*(out[k] if 0<=k<=last else extended[k])
                if 0<k<last:grad.append((k-1,w))
            eq.term(val,grad,sigma)
        for i in range(-1,last):diff(i,(1.,-2.,1.),acceleration/fps**2)
        for i in range(-1,last-1):diff(i,(-1.,3.,-3.,1.),jerk/fps**3)
        step=eq.step()
        for i,d in enumerate(step,1):out[i]+=d
        if max(map(abs,step))<.00002:break
    if minimum is not None:
        for i in range(1,last):out[i]=max(out[i],minimum[i])
    return out


def _angles(a,b,u,span,forwardness,up,down):
    p=a.push
    q=b.strike
    peak=p+mix(6.,10.,forwardness)
    mid=mix(7.,20.,forwardness)
    early=mix(2.,-7.,forwardness)
    if p<0.:
        peak=p-2.
        mid=2.
        early=12.
    if (up or down) and p<0.:
        peak=p-1.5
        mid=4.+.3*q
        early=q-2.
    elif up or down:
        peak=p+8.
        mid=17.+3.*up-10.*min(up,down)
        early=5.+7.*down
    angle=curve(((0.,p,a.push_rate*span),(.14,peak),(.30,mix(peak,mid,.33)),
                 (.49,mid),(.705,early),(.878,q+(-2. if q<0. else 2.)),
                 (1.,q,b.strike_rate*span)),u)
    if p>0.:angle+=7.8*up*ease((u-.29)/.30)*ease((.88-u)/.225)
    if p<0.:angle+=9.7*down*ease((u-.19)/.39)*ease((.90-u)/.19)
    toe=mix(toe_angle(angle),angle,ease(u/.30)*ease((1.-u)/.24))
    yaw=mix(a.yaw,b.yaw,ease(u))
    wave=math.sin(math.pi*u)**2
    yaw+=a.s*3.1*math.sin(2.*math.pi*u)*wave
    bank=-a.s*2.35*wave*math.cos(math.pi*(u-.21))
    return yaw,angle,toe,bank


def _riser(out,ground,delta,vi,vf,fps,style,up):
    """Keep the shoe on the low side until it can clear the lip smoothly.

    Height-only clipping can require an entire stair rise within two frames.
    Bound the achievable height from the low plant and solve for horizontal
    travel as well. Reverse time on descent so the heel leads the transition.
    """
    run=math.hypot(delta[0],delta[2])
    if run<.015:return 0.
    start=out[0] if up else out[-1]
    sign=-1. if up else 1.
    axis=(sign*delta[0]/run,0.,sign*delta[2]/run)
    velocity=vi[1] if up else -vf[1]
    projected=[dot(f.pos,axis) for f in out]
    lower=[-math.inf]*len(out)
    pace=style.tempo**2
    changed=False
    edge=0.
    k=len(out)-1
    floor=min(v[1] for poly in sole_panels(start) for v in poly)
    for i,f in enumerate(out[1:-1],1):
        j=i if up else k-i
        t=j/fps
        if t*style.tempo>.226:continue
        gate=ease(j/k/.2)
        allowance=start.pos[1]+velocity*t+(7.6 if up else 9.)*pace*t*t-.021*gate
        panels=sole_panels(f)
        # Ignore the departing stance plane itself. This constraint only
        # concerns a higher surface close to the swing path.
        base=floor-min(v[1] for poly in panels for v in poly)
        bound=max(base+.0001,allowance)
        margin=.005*gate
        def clears(offset):
            moved=[[add(v,mul(axis,offset)) for v in poly] for poly in panels]
            return ground.clearance(moved,margin)<=bound
        if ground.clearance(panels,margin)<=bound:continue
        lo,hi=0.,.018
        while hi<.23 and not clears(hi):lo,hi=hi,hi+.033
        if hi>=.23:continue
        for _ in range(9):
            mid=(lo+hi)*.5
            if clears(mid):hi=mid
            else:lo=mid
        lower[i]=projected[i]+hi+.0007
        changed=True
        edge=max(edge,t)
    if changed:
        smooth=_smooth(projected,fps,.039,18.*pace,510.*pace*style.tempo,
                       dot(vi,axis),dot(vf,axis),lower)
        for f,v,w in zip(out,smooth,projected):
            f.pos=add(f.pos,mul(axis,v-w))
    return edge


def _swing(a,b,other,ground,style,fps):
    k=b.hit-a.off
    span=k/fps
    begin=a.contact(a.off)
    end=b.contact(b.hit)
    vi=ankle_speed(a.yaw,a.push,a.push_rate)
    vf=ankle_speed(b.yaw,b.strike,b.strike_rate)
    delta=sub(b.position,a.position)
    heading=mix(a.facing,b.facing,.5)
    distance=math.hypot(delta[0],delta[2])
    fwd=clamp(dot(delta,forward(heading))/max(distance,.1))
    peak=max(a.position[1],other.position[1],b.position[1],b.barrier)
    up=ease((peak-a.position[1])/.135)
    down=ease((peak-b.position[1])/.135)
    crest=min(up,down)
    lift=clamp(distance/1.26)
    keys=[(u,v+(climb-v)*up+(drop-v)*down) for u,v,climb,drop in (
        (.14,.085,.025,.113),(.32,.273,.113,.371),(.56,.612,.462,.762),
        (.796,.889,.846,.959),(.922,.975,.967,.997))]
    axis=across(heading)
    side=across(other.yaw)
    front=forward(other.yaw)
    out=[]
    for i in range(k+1):
        u=i/k
        coords=[]
        for j in (0,2):
            start,stop=begin.pos[j],end.pos[j]
            row=[(0.,start,vi[j]*span),*((h,mix(start,stop,v)) for h,v in keys),
                 (1.,stop,vf[j]*span)]
            coords.append(curve(row,u))
        pos=(coords[0],0.,coords[1])
        wave=math.sin(math.pi*u)**2
        # Steer the recovering shoe around the other leg, also during turns.
        pos=add(pos,mul(axis,a.s*wave*(.016+.015*lift+.014*(up+down))))
        local=sub(pos,other.position)
        yaw,pitch,toe,bank=_angles(a,b,u,span,fwd,up,down)
        inside=max(0.,-a.s*dot(forward(yaw),side))
        opening=max(0.,.159+.167*inside-a.s*dot(local,side))
        steer=ease((.46-abs(dot(local,front)))/.31)*ease(u/.26)*ease((1.-u)/.26)
        pos=add(pos,mul(side,a.s*steer*opening))
        out.append(Foot(pos,yaw,pitch,toe,bank=bank))
    out[0],out[-1]=begin,end
    pace=style.tempo**2
    for j in (0,2):
        vals=_smooth([f.pos[j] for f in out],fps,.010,29.*pace,1180.*pace*style.tempo,vi[j],vf[j])
        for f,v in zip(out[1:-1],vals[1:-1]):
            f.pos=(v,0.,f.pos[2]) if j==0 else (f.pos[0],0.,v)
    pitch=_smooth([f.pitch for f in out],fps,1.3,6300.*pace,140000.*pace*style.tempo,
                  a.push_rate,b.strike_rate)
    for i,f in enumerate(out[1:-1],1):
        f.pitch=pitch[i]
        f.toe=mix(toe_angle(f.pitch),f.pitch,ease(i/k/.30)*ease((1.-i/k)/.24))
    edge=_riser(out,ground,delta,vi,vf,fps,style,True) if up else 0.
    if down:_riser(out,ground,delta,vi,vf,fps,style,False)
    heights=[begin.pos[1]]
    lower=[begin.pos[1]]
    for i,f in enumerate(out[1:-1],1):
        u=i/k
        panels=sole_panels(f)
        required=-min(v[1] for poly in panels for v in poly)
        gate=ease(u/.21)*ease((1.-u)/.20)
        floor=ground.clearance(panels,.004*gate)
        lower.append(floor+gate*(.011+.009*max(up,down)))
        grade=ease((u-.06-.27*down)/(.61+.23*(1.-up-down)))
        plane=mix(a.position[1],b.position[1],grade)
        if crest:
            plane=a.position[1]+(peak-a.position[1])*ease((u+.016)/.34)-(peak-b.position[1])*ease((u-.65)/.36)
        elif up and edge:
            ledge=min(delta[1],.18)
            plane=max(plane,a.position[1]+ledge*ease((u+.016)/.386))
        clearance=curve(((0.,0.),(.214,.035+.018*lift),(.51,.014),
                         (.752,.029),(.887,.017),(1.,0.)),u)
        clearance*=style.energy
        clearance+=(.040*max(up,down)-.012*crest+b.clearance+.018*(1.-fwd))*math.sin(math.pi*u)**2
        heights.append(max(plane+required+clearance,lower[-1]))
    heights.append(end.pos[1])
    lower.append(end.pos[1])
    values=_smooth(heights,fps,.014,28.*pace,1280.*pace*style.tempo,vi[1],vf[1],lower)
    for f,h in zip(out,values):f.pos=(f.pos[0],h,f.pos[2])
    return out,lower


def plan_feet(anchors,ground,count,style,fps):
    rows=[({}, {}) for _ in range(count+1)]
    last={}
    for a in anchors:
        _check_anchor(ground,a)
        if -a.s in last:_check_pair(a,last[-a.s])
        for i in range(a.hit,a.off+1):
            f=a.contact(i)
            if ground.boxes and f.pitch and ground.clearance(sole_panels(f))>.0005:
                raise ValueError(f'{a.side} bei {a.position}: Abrollen schneidet eine höhere Stufe.')
            rows[i][0][a.side]=f
        if a.s in last:
            old=last[a.s]
            out,low=_swing(old,a,last[-a.s],ground,style,fps)
            for i in range(old.off+1,a.hit):
                rows[i][0][a.side]=out[i-old.off]
                rows[i][1][a.side]=low[i-old.off]
        last[a.s]=a
    return rows
