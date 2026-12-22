"""Footstep planner, ground constraints and full-body locomotion synthesis.

All authored angles are in degrees. Phase 0 is left initial contact. An authored
curve is a low-count set of poses/tangents, never a set of recorded samples.
"""
import math
from math import sin,cos,tau,radians
from dataclasses import dataclass
from kinematics import *
from polish import refine
from gravity import support_loads
from stride import profile,load_target,recovery,shoe_floor

@dataclass(frozen=True)
class Gait:
    key:str
    label:str
    frames:int            # per stride at 60 Hz
    distance:float        # per stride, metres
    stance:float          # fraction of one full stride
    track:float           # half of step width
    toe_out:float
    lead:float            # flat ankle offset / stride
    heel:float            # pitch at initial contact
    flat:float
    lift:float
    push:float
    push_rate:float
    sway:float
    tilt:float
    twist:float
    lean:float
    roll:float
    arm:tuple             # back, front, elbow at back and front
    heights:tuple         # pelvis height keys, one step
    swing:tuple           # swing fraction, relative Z, ankle Y, pitch

GAITS={
    'walk':Gait('walk','Gehen',64,1.445,.608,.056,5.5,.243,-20.,.089,.372,53.,462.,
        .0182,3.46,5.8,3.5,1.55,(26.4,-9.4,11.4,33.4),
        ((0,.947),(.055,.934),(.132,.9465),(.275,.976),(.357,.9735),(.438,.952),(.5,.947)),
        ((.13,-.367,.240,60),(.28,-.286,.294,46),(.48,-.043,.158,20),
         (.62,.136,.104,3),(.775,.259,.143,-12),(.89,.322,.122,-22.1))),
    'run':Gait('run','Laufen',42,2.32,.338,.039,4.1,.109,-8.5,.064,.149,48.,405.,
        .0136,4.8,8.15,8.1,2.55,(47,-17,77,102),
        ((0,.941),(.071,.906),(.151,.895),(.207,.90),(.309,.939),(.414,.963),(.5,.941)),
        ((.096,-.493,.253,70),(.224,-.504,.407,84),(.342,-.432,.486,83),
         (.468,-.265,.415,60),(.606,-.023,.289,26),(.74,.204,.195,2),
         (.877,.305,.137,-10))),
    'sprint':Gait('sprint','Sprint',35,3.30,.228,.033,1.8,.074,5.,.052,.086,53.,429.,
        .008,4.6,9.3,15.,2.25,(70,-43,80,116),
        ((0,.942),(.065,.911),(.122,.896),(.18,.906),(.262,.941),(.378,.965),(.5,.942)),
        ((.125,-.503,.355,89),(.245,-.458,.548,100),(.347,-.325,.610,97),
         (.48,-.090,.571,78),(.616,.145,.439,34),(.756,.322,.283,2),
         (.861,.395,.185,4))),
    'sneak':Gait('sneak','Schleichen',86,1.224,.663,.095,6.,.282,10.,.128,.208,49.,121.,
        .047,3.5,7.1,19.,3.7,(40,0,45,79),
        ((0,.804),(.084,.796),(.226,.817),(.321,.822),(.439,.811),(.5,.804)),
        ((.175,-.258,.249,54),(.34,-.150,.249,46),(.536,.050,.208,32),
         (.702,.224,.183,18),(.887,.349,.144,8)))}

@dataclass(frozen=True)
class Style:
    stride:float=1.
    tempo:float=1.
    arms:float=1.
    energy:float=1.
    asymmetry:float=1.
    cycles:int=1
    seed:int=7
    lean:float=0.
    def phase(self):
        return (self.seed*.618033988749895%1.)*tau

@dataclass
class Foot:
    pos:tuple
    yaw:float
    pitch:float
    toe:float
    contact:tuple=()
    bank:float=0.
    compliance:tuple=None
    recovery:tuple=None
    surface:float=0.

    @property
    def rot(self): return euler(self.yaw,self.pitch,self.bank)
    @property
    def toe_rot(self): return euler(self.yaw,self.toe,self.bank)

def toe_angle(pitch):
    """Share the last 22 degrees of push-off with the rounded toe.

    The parabolic shoulder avoids a velocity step when pressure leaves the ball.
    """
    if pitch<=0: return pitch
    excess=pitch-31.
    if excess>=6.: return excess
    return max(0.,excess+6.)**2/24.

def rocker(pitch):
    a=radians(pitch)
    pivot=HEEL if pitch<0 else BALL
    tip=max(0.,radians(toe_angle(pitch)))
    return (0.,FLOOR*cos(a)+pivot*sin(a)+(TIP-BALL)*sin(tip),
            FLOOR*sin(a)+pivot*(1-cos(a))+(TIP-BALL)*(1-cos(tip)))

def plant(center,yaw,pitch=0.):
    """Keep the active heel or ball fixed through weight acceptance/push-off."""
    toe=toe_angle(pitch)
    m=('heel',) if pitch<-.00001 else ('tip',) if toe>.00001 else ('ball','tip') if pitch>.00001 else ('heel','ball','tip')
    return Foot(add(center,rotate(ry(yaw),rocker(pitch))),yaw,pitch,toe,m)

def soft_min(a,b,width):
    d=max(0.,width-abs(a-b))
    return min(a,b)-d*d/(4*width)

def airborne(pos,yaw,pitch,toe):
    # Height of the three support points relative to the ankle, independent of yaw.
    a=radians(pitch)
    required=FLOOR*cos(a)+max(HEEL*sin(a),BALL*sin(a)+max(0.,(TIP-BALL)*sin(radians(toe))))
    return Foot((pos[0],max(pos[1],required),pos[2]),yaw,pitch,toe)

def strike_rate(g):
    # During walking the toe is already lowering at heel impact.
    if g.key=='sprint': return -1.15*g.heel/g.flat
    return -1.76*g.heel/g.flat if g.key in ('walk','run') else 0.

def ground_pitch(g,p):
    if p<g.flat:
        return herm(g.heel,0.,strike_rate(g)*g.flat,0.,p/g.flat)
    if p<=g.lift: return 0.
    return herm(0.,g.push,0.,g.push_rate*(g.stance-g.lift),(p-g.lift)/(g.stance-g.lift))

def ankle_speed(yaw,pitch,rate):
    eps=1.e-4
    return rotate(ry(yaw),mul(sub(rocker(pitch+eps),rocker(pitch-eps)),.5*rate/eps))

def stride_foot(g,style,p,side,distance,origin):
    """Plan a stance with two rockers and a C1 swing between adjacent plants."""
    turn=side*g.toe_out+.6*style.asymmetry
    lead=distance*g.lead
    start=(side*g.track,0.,lead)
    if p<=g.stance:
        return plant(add(origin,sub(start,(0.,0.,p*distance))),turn,ground_pitch(g,p))
    end=plant(start,turn,g.heel)
    begin=plant(sub(start,(0.,0.,g.stance*distance)),turn,g.push)
    span=1-g.stance
    u=(p-g.stance)/span
    initial=mul(sub(ankle_speed(turn,g.push,g.push_rate),(0,0,distance)),span)
    final=mul(sub(ankle_speed(turn,g.heel,strike_rate(g)),(0,0,distance)),span)
    arc=style.energy*(1.+.014*side*style.asymmetry)
    zkeys=[(0,begin.pos[2],initial[2])]
    ykeys=[(0,begin.pos[1],initial[1])]
    akeys=[(0,g.push,g.push_rate*span)]
    for k,z,y,a in g.swing:
        # Preserve step height and attack angle when changing step length.
        zkeys.append((k,z*distance/g.distance))
        ykeys.append((k,y+(y-.127)*(arc-1)*sin(math.pi*k)))
        akeys.append((k,a))
    zkeys.append((1,end.pos[2],final[2]))
    ykeys.append((1,end.pos[1],final[1]))
    akeys.append((1,g.heel,strike_rate(g)*span))
    x=herm(begin.pos[0],end.pos[0],initial[0],0.,u)
    # Keep the recovering sprint toe clear of the supporting calf.
    # Short running steps leave the airborne shoe close to the stance ankle.
    # Allocate lateral room during passing only. Never slide a planted foot.
    sweep={ 'sprint':.049, 'run':.036+.012*clamp((1.-style.stride)/.18),
            'sneak':.033 }.get(g.key,.020)
    x+=side*sweep*sin(math.pi*u)**2
    y,z=curve(ykeys,u),curve(zkeys,u)
    pitch=curve(akeys,u)
    toe=mix(toe_angle(pitch),pitch,ease(u/(.32 if g.key in ('walk','sneak') else .24)))
    if g.heel>0: toe=mix(toe,toe_angle(pitch),ease((u-.76)/.24))
    turn+=side*(3.7 if g.key=='walk' else 6.5)*sin(tau*u)*sin(math.pi*u)
    f=airborne(add(origin,(x,y,z)),turn,pitch,toe)
    if g.key in ('run','sprint','walk'):
        # A small recovery roll disappears before the sole takes any weight.
        f.bank=side*(-2.6 if g.key=='walk' else -5.3)*sin(math.pi*u)**2*cos(math.pi*(u-.21))
    return f

@dataclass
class Body:
    hip:tuple                       # world position
    pelvis:tuple                    # absolute yaw, pitch, roll (degrees)
    torso:tuple
    head:tuple
    arms:dict                       # absolute swing, elbow flex, abduction, shoulder yaw, wrist
    heading:float=0.
    clavicle:float=0.
    spine_arc:tuple=ZERO
    shoulder_roll:float=0.
    shoulder_reach:float=0.
    palm_turn:float=0.
    knee_track:float=0.
    reach:float=.8956
    soften:float=.009

def mix_body(a,b,w):
    return Body(lerp(a.hip,b.hip,w),lerp(a.pelvis,b.pelvis,w),
                lerp(a.torso,b.torso,w),lerp(a.head,b.head,w),
                {s:tuple(mix(x,y,w) for x,y in zip(a.arms[s],b.arms[s])) for s,_ in SIDES},
                mix(a.heading,b.heading,w),mix(a.clavicle,b.clavicle,w),
                lerp(a.spine_arc,b.spine_arc,w),mix(a.shoulder_roll,b.shoulder_roll,w),
                mix(a.shoulder_reach,b.shoulder_reach,w),mix(a.palm_turn,b.palm_turn,w),
                mix(a.knee_track,b.knee_track,w))

def walking_body(g,st,phase,root):
    """Shift weight through the support foot and let the arms trail the ribs."""
    p=phase*tau
    f=p/st.cycles+st.phase()
    e,a=st.energy,st.asymmetry
    slow=sin(f)*a
    sway=g.sway*e*(sin(p-.24)+.027*sin(3*p-.51))+.00075*slow
    height=curve(g.heights,phase%.5,True)+.0018*a*sin(p+.33)+.0008*slow
    surge=e*(.001+.0064*sin(2*p)+.0011*sin(4*p)-.0028*cos(4*p))
    pelvis=(-g.twist*e*cos(p+.26)+.56*slow+.45*e*sin(3*p-.1),
            7.8+1.18*e*sin(2*p-.48)+.22*slow+.18*sin(p+.54)*a,
            e*(g.tilt*sin(p+.45)+.39*sin(3*p+.34))+.22*slow)
    torso=(e*(5.2*cos(p+.18)+.58*sin(2*p-.23))+.77*slow,
           g.lean+st.lean+e*(.99*sin(2*p-.2)+.32*sin(4*p-.88))-.27*cos(f)*a,
           -e*(g.roll*sin(p+.13)+.17*sin(3*p-.84))+.18*slow)
    head=(.8*e*cos(p-.26)+(.7 if st.cycles==1 else 3.1)*a*sin(f-.39)+.35*sin(p+.54)*a,
          1.65+.46*sin(2*p-.9)*e+.51*a*sin(f+.72)+.16*e*sin(4*p-1.6),
          -.53*e*sin(p-.1)+.26*a*sin(f-.22))
    arms={}
    back,front,eb,ef=g.arm
    for n,s in SIDES:
        h=p+(0 if s==1 else math.pi)+s*.047*a
        # The shoulder reverses first, then the elbow and finally the hand.
        power=st.arms*(1+.042*s*a+.027*slow)
        swing=(back+front)*.5+power*((back-front)*.5*cos(h-.125)+.81*sin(2*h-.57)-.36*cos(3*h+.52))
        flex=(ef+eb)*.5-(ef-eb)*.5*cos(h-.33)+2.25*sin(2*h-.64)+1.55*s*a+.7*slow
        abd=10.63+1.63*cos(h-.13)+.48*sin(2*h-.70)+.25*s*a
        inward=8.7-4.9*cos(h-.37)+1.26*s*a+1.45*sin(2*h-.17)
        wrist=.45+7.25*sin(h-1.18)+1.85*sin(2*h-.93)+s*a
        arms[n]=(swing,flex,abd,inward,wrist)
    return Body(add(root,(sway,height,surge)),pelvis,torso,head,arms,
                clavicle=1.28*e*cos(2*p-.69)-.43*slow,
                spine_arc=(1.75*sin(p+.41),-.83*cos(2*p-.35),.86*sin(p-.65)),
                shoulder_roll=1.44*sin(p-.48),shoulder_reach=1.48*cos(p-.21),
                palm_turn=4.2*sin(p+.24),knee_track=.96*cos(p-.45))

def running_body(g,st,phase,root):
    """Absorb the strike in the trunk, then carry momentum through the arms."""
    p=phase*tau
    a,e=st.asymmetry,st.energy
    fast=g.key=='sprint'
    flow=p/st.cycles+st.phase()
    breath=a*sin(flow-.24)
    drift=a*cos(flow+.42)
    effort=1.+.037*breath+.024*a*sin(2*flow+.08)
    swing_clock=p+.055*math.sin(2*p-.8)+.051*drift
    sway=g.sway*e*(sin(p+.49)+.12*sin(2*p+.45)*a+.045*cos(3*p))
    y=curve(g.heights,phase%.5,True)+.0023*a*sin(p+.23)+.0018*breath
    surge=e*(.0075*sin(2*p-.36)+.0024*sin(p+.16)*a+.0014*sin(4*p-.63))
    hip=(sway+.0013*breath,y,surge)
    # The pelvis advances on the recovering side. The lumbar curve flexes
    # during loading while the upper chest carries through to the next step.
    pelvis=(-g.twist*e*effort*cos(p+.43)+1.08*breath+.9*sin(3*p-.28),
            6.7+.35*g.lean+1.92*sin(2*p-.21)*e+.51*drift+.4*a*cos(p-.5),
            g.tilt*e*sin(p+.81)+.62*sin(3*p-.52)+.62*breath)
    yaw=(8.5 if fast else 7.9)*e*effort*cos(swing_clock-.19)+.82*sin(2*p+.5)*a
    torso=(yaw+.95*drift+.61*sin(3*p-.52),
           g.lean+st.lean+e*(2.08*sin(2*p-.77)+.47*sin(4*p-1.11))+.79*breath,
           -e*(g.roll*sin(p+.16)+.45*sin(3*p-.86))+.62*drift+.34*a*sin(2*p+.65))
    look=(2.65 if st.cycles>1 else .78)*a*sin(flow+.76)
    head=(yaw*.115+look+.63*sin(p-.38),
          1.15+.207*g.lean+.95*sin(2*p-1.18)*e+.26*sin(4*p-1.67)+.68*drift,
          -.71*e*sin(p-.32)+.49*breath+.22*sin(2*p-.26))
    arms={}
    for side,s in SIDES:
        back,front,eb,ef=g.arm
        h=swing_clock+(.34 if fast else .21)+(0. if s==1 else math.pi)+s*.053*a
        power=st.arms*effort*(1+.043*s*a+.023*drift*s)
        swing=(back+front)*.5+(back-front)*.5*power*(.978*cos(h)+.05*cos(3*h-.8))
        swing+=1.36*sin(2*h-.51)+.95*s*a+.83*drift
        # An arm opening on its way back and folding after reversal gives
        # the hand its own trajectory instead of a locked elbow bracket.
        flex=(ef+eb)*.5-(ef-eb)*.5*cos(h-.82)+5.2*sin(2*h-.97)+1.8*s*a-1.42*breath
        retract=.5+.5*cos(h+.68)
        abd=(12.7 if fast else 11.7)+2.5*cos(h-.66)+1.05*sin(2*h-.21)+.74*s*a+(2.6 if fast else .75)*retract
        inward=9.6-10.1*cos(h-.24)+2.36*sin(2*h-1.)+1.64*s*a+.84*drift-(3.5 if fast else 1.2)*retract
        wrist=1.68+6.6*sin(h-1.23)+2.8*sin(2*h-1.35)+1.2*drift
        arms[side]=(swing,flex,abd,inward,wrist)
    return Body(add(root,hip),pelvis,torso,head,arms,
                clavicle=1.94*e*cos(2*p-.64)-.81*breath,
                spine_arc=(2.43*sin(p+.03),1.46*sin(2*p+.32)-.83,1.12*sin(p-.27)),
                shoulder_roll=2.1*sin(swing_clock-.47)+.4*drift,
                shoulder_reach=2.15*cos(swing_clock-.43),
                palm_turn=6.9*sin(swing_clock-.31)+2.3*drift,knee_track=1.71*cos(p-.36))

def gait_body(g,st,phase,root):
    """Pelvis, rib cage, clavicles, elbows, wrists and head have separate clocks."""
    if g.key=='walk':return walking_body(g,st,phase,root)
    if g.key in ('run','sprint'):return running_body(g,st,phase,root)
    p=phase*tau
    flow=p/st.cycles+st.phase()
    a=st.asymmetry
    e=st.energy
    running=g.key in ('run','sprint')
    soft=sin(flow)*a
    breathe=cos(flow-.42)*a
    sway=g.sway*e*sin(p+(.67 if running else -.06))
    height=curve(g.heights,phase%.5,True)
    hip=(sway+(.00085 if running else .0017)*soft,height+.0018*a*sin(p+.33),.009*e*sin(2*p+.6)-(.036 if g.key=='sneak' else 0.))
    pelvis=(-g.twist*cos(p+.28)*e+.55*soft, 6.+.42*g.lean+1.6*sin(2*p-.48)*e,
            g.tilt*sin(p+.72)*e+.51*soft)
    twist=g.twist*(.92 if running else 1.07)*cos(p-.12)*e
    torso=(twist+.60*breathe,g.lean+st.lean+(.85 if not running else 1.9)*sin(2*p-.41)*e+.38*soft,
           -g.roll*sin(p+(.49 if running else .30))*e+(.29 if running else .44)*breathe)
    head=(twist*.18+1.15*sin(flow+.66)*a,1.2+.22*g.lean+.72*sin(2*p-.85)*e+.35*soft,
          -.62*sin(p+.22)*e+.31*breathe)
    arms={}
    for side,s in SIDES:
        back,front,eb,ef=g.arm
        h=p+(.26 if running else .09)+(0 if s==1 else math.pi)+s*.029*a
        power=st.arms*(1+.024*s*a+.023*soft)
        swing=(back+front)*.5+(back-front)*.5*power*(.956*cos(h)+.044*cos(3*h-.46))
        flex=(ef+eb)*.5-(ef-eb)*.5*cos(h-.49)+3.6*sin(2*h-.18)+1.4*s*a
        abd=(12.7 if running else 9.9)+(1.8 if running else 1.35)*cos(h-.35)
        if g.key=='sneak': abd+=5.8
        # Angle the elbow axis inward, particularly on the forward swing.
        inward=(6.1 if running else 8.2)-(9.2 if running else 3.)*cos(h)+1.2*s*a
        arms[side]=(swing,flex,abd,inward,4.8*sin(h-.95)+1.5*sin(2*h-.5))
    return Body(add(root,hip),pelvis,torso,head,arms,clavicle=.83*e*cos(2*p-.54))

def solve(root,body,feet):
    """Resolve pelvis reach before IK to avoid a stretch clamp or knee flip."""
    world={'Root':ry(body.heading),'Hips':euler(*body.pelvis)}
    hip=body.hip
    y=hip[1]
    for n,s in SIDES:
        off=rotate(world['Hips'],OFFSET[n+'UpperLeg'])
        foot=feet[n].pos
        x,_,z=sub(add(hip,off),foot)
        max_y=foot[1]+math.sqrt(max(0.,body.reach**2-x*x-z*z))-off[1]
        y=soft_min(y,max_y,body.soften)
    hip=(hip[0],y,hip[2])
    for joint,k in (('Spine',.42),('Chest',.83),('UpperChest',1.)):
        world[joint]=euler(*add(lerp(body.pelvis,body.torso,k),mul(body.spine_arc,4*k*(1.-k))))
    world['Neck']=euler(*lerp(body.torso,body.head,.67))
    world['Head']=euler(*body.head)
    for n,s in SIDES:
        f=feet[n]
        h=add(hip,rotate(world['Hips'],OFFSET[n+'UpperLeg']))
        pole=rotate(ry(mix(f.yaw,body.heading,.37)+s*1.1+body.knee_track),Z)
        world[n+'UpperLeg'],world[n+'LowerLeg']=solve_leg(h,f.pos,pole)
        world[n+'Foot'],world[n+'Toes']=f.rot,f.toe_rot
        swing,flex,abd,inward,wrist=body.arms[n]
        shrug=body.clavicle+.05*(math.hypot(swing,2.) if body.spine_arc!=ZERO else abs(swing))
        clav=cat(world['UpperChest'],ry(s*.108*(swing-8)+body.shoulder_reach),rz(s*shrug+body.shoulder_roll))
        world[n+'Shoulder']=clav
        # Compound the elbow-axis rotation independently of shoulder protraction.
        arm=cat(ry(body.torso[0]*.80+.20*body.heading),rz(s*abd),rx(swing),ry(-s*inward))
        forearm=cat(arm,rx(-flex),rz(-s*3.2),ry(-s*(6.+.10*flex)+.71*body.palm_turn))
        world[n+'UpperArm']=arm
        world[n+'LowerArm']=forearm
        world[n+'Hand']=cat(forearm,rx(wrist-3.1),rz(-s*3.6+.24*body.palm_turn),ry(.29*body.palm_turn))
    return make_sample(root,hip,world,{n:feet[n].contact for n,_ in SIDES})

def step_delay(phase,st):
    """Time shift in strides, periodic and zero at both loop endpoints."""
    seed=st.phase()
    h=tau*phase/st.cycles
    return st.asymmetry*(.008*(sin(h+seed)-sin(seed))+.0029*(cos(2*h+seed)-cos(seed))
                         +.0011*(1.-cos(phase*tau)))

def varied_foot(g,st,phase,s,distance):
    # Adjust the next foothold in swing only. Timing changes are compensated
    # at each anchor, so a game can still move the root at constant speed.
    start=phase-((phase+(0. if s==1 else .5))%1)
    p=phase-start
    h=st.phase()+tau*start/st.cycles
    u=clamp((p-g.stance)/(1.-g.stance))
    rank=smoother(u)
    amount=st.asymmetry
    def goal(k):
        a=h+tau*k/st.cycles
        return (.0045*amount*sin(a+.88*s),
                amount*(.73*sin(2*a+.41*s)+.39*cos(a)),
                distance*step_delay(start+k,st)+.004*amount*cos(a+.42*s))
    x,dyaw,z=lerp(goal(0),goal(1),rank)
    f=stride_foot(g,st,p,s,distance,(x,0.,phase*distance+z))
    pivot=rocker(f.pitch)
    f.pos=add(f.pos,sub(rotate(ry(f.yaw+dyaw),pivot),rotate(ry(f.yaw),pivot)))
    f.yaw+=dyaw
    if u>0.:
        f.pos=add(f.pos,(0.,.004*amount*sin(h+.34*s)*sin(math.pi*u)**2,0.))
    return f

def gait_clip(key,style,fps):
    g=GAITS[key]
    count=round(g.frames*fps/60/style.tempo)*style.cycles
    g=profile(g,style,fps,count//style.cycles)
    distance=g.distance*style.stride
    plans=[]
    for i in range(count+1):
        phase=i*style.cycles/count
        root=(0.,0.,phase*distance)
        if style.cycles>1 and style.asymmetry>0.:
            # Invert the small smooth clock offset; derivatives stay below 0.1.
            t=phase
            if 0<i<count:
                for _ in range(8): phase=t-step_delay(phase,style)
            feet={n:varied_foot(g,style,phase,s,distance) for n,s in SIDES}
        else:
            feet={n:stride_foot(g,style,(phase+(0. if s==1 else .5))%1,s,distance,root) for n,s in SIDES}
        body=gait_body(g,style,phase,root)
        for n,s in SIDES:
            p=phase+(0. if s==1 else .5)
            speed=distance*fps*style.cycles/count
            feet[n].compliance=load_target(g,p,speed)
            feet[n].recovery=recovery(g,p,speed)
            if not feet[n].contact:
                u=clamp((p%1.-g.stance)/(1.-g.stance))
                reserve=.007*ease(u/.135)*ease((1.-u)/.14)
                feet[n].surface=shoe_floor(feet[n])+reserve
        if key=='walk':
            body.reach=.89655
            body.soften=.0011
        elif key in ("run","sprint"):
            body.reach=.8962
            body.soften=.0015
        plans.append((root,body,feet))
    dynamics=support_loads(plans,solve) if key in ('run','sprint') else None
    refine(plans,fps,True,{'walk':1.,'sneak':.73,'run':2.35,'sprint':3.7}[key]*style.tempo**2,walking=(key=='walk'),
           dynamics=dynamics)
    if key in ('walk','run','sprint'):
        from balance import reconcile
        reconcile(plans,solve,fps,dynamics)
    samples=[solve(*p) for p in plans]
    clip=Clip('AN_'+key.capitalize(),g.label,fps,True,samples)
    clip.metadata['gait']=dict(kind=key,strides=style.cycles,stride_m=distance,
        cadence_spm=120*fps*style.cycles/count,nominal_stance=g.stance,
        free_flight=dynamics is not None,balanced=key in ('walk','run','sprint'))
    return clip
