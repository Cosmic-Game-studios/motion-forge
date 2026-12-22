"""Coordinated full-body actions. Distances are in metres, angles in degrees."""
from dataclasses import replace
from locomotion import *
from gravity import mass_center

def standing(root=ZERO,heading=0.):
    return Body(add(root,rotate(ry(heading),(0.,.977,-.013))),
                (heading-1.,6.,-.5),(heading+2.,2.,.4),(heading,0.,-.25),
                {'Left':(7.5,17.,8.4,6.,-1.),'Right':(5.,19.5,8.1,5.,.8)},heading)

def stance_location(s,root=ZERO,heading=0.):
    return add(root,rotate(ry(heading),(s*.112,0.,s*.012)))

def resting_foot(s,root=ZERO,heading=0.,pitch=0.):
    return plant(stance_location(s,root,heading),heading+s*6.,pitch)

def idle_clip(st,fps):
    """Two unequal breaths, a transfer of support and a short look to the side."""
    count=round(6.4*fps/st.tempo)
    samples=[]
    for i in range(count+1):
        u=i/count
        t=tau*u
        gate=sin(t*.5)**2
        breath=sin(t*2-.42*sin(t))*.77+.23*sin(t*4-.48)
        inhale=breath*st.energy*min(1.,gate*4)
        shift=curve([(0,0),(.173,.64),(.324,.87),(.538,-.83),(.78,-.62),(.953,.04),(1,0)],u)
        glance=curve([(0,0),(.286,0),(.353,12),(.447,10),(.518,-2),(.664,-3),(.77,0),(1,0)],u)
        base=standing()
        a=st.asymmetry
        base.hip=add(base.hip,(.037*shift,.0029*inhale-.003*shift**2,.004*gate*sin(t*3+.74)))
        base.pelvis=add(base.pelvis,(shift*3.1,-.38*inhale,shift*2.35))
        base.torso=add(base.torso,(glance*.24*a-2.8*shift,-1.34*inhale,-1.83*shift))
        base.head=add(base.head,(glance*a+.77*sin(3*t)*gate,1.43*sin(2*t-.36)*gate-.12*glance,-.8*shift))
        base.clavicle=1.27*inhale
        for n,s in SIDES:
            swing,flex,abd,twist,wrist=base.arms[n]
            base.arms[n]=(swing+1.93*s*shift-1.09*inhale,flex+.94*inhale+1.3*s*shift,
                          abd+.93*inhale-.32*s*shift,twist+1.1*s*shift,wrist+1.6*gate*sin(t*3+s*.66))
        samples.append(solve(ZERO,base,{n:resting_foot(s) for n,s in SIDES}))
    return Clip('AN_Idle','Stand',fps,True,samples)

def swing_between(a,b,u,height,release,land,outside,extra=0.,*,lift_rate=0.,land_rate=0.):
    """Move a released ankle; touchdown and lift use the supplied planted poses."""
    v=curve([(0,0),(.23,.092),(.56,.602),(.86,.95),(1,1)],u)
    x,y,z=lerp(a.pos,b.pos,v)
    f=sin(math.pi*u)**2
    yaw=mix(a.yaw,b.yaw,ease(u))+4*outside*sin(tau*u)*f
    pitch=curve([(0,a.pitch,lift_rate),(.23,release),(.61,land),(.90,b.pitch-2.),(1,b.pitch,land_rate)],u)
    toe=mix(toe_angle(pitch),pitch,ease(u/.28))
    y+=height*f*(1.+.38*cos(math.pi*u))
    foot=airborne((x+outside*f,y,z+extra*f),yaw,pitch,toe)
    # Keep the swing toe clear when the metatarsal straightens after push-off.
    foot.pos=add(foot.pos,(0.,.019*sin(math.pi*u)**1.5,0.))
    return foot

def start_stop_clip(st,fps):
    """Ramp velocity, take six traveling steps, brake and collect the feet."""
    g=GAITS['walk']
    strides=3
    begin,end=-.46,strides+.97
    count=round((end-begin)*g.frames*fps/60/st.tempo)
    D=g.distance*st.stride
    finish=(0.,0.,strides*D)
    plans=[]
    def ramp(x):
        T=2*(g.lead-.016)
        u=clamp((x-.016)/T)
        return T*u**3*(1.-.5*u)+max(0.,x-.016-T)
    def foot(n,s,t):
        if s==1:
            if t<=g.lift: return resting_foot(s)
            if t>=strides:
                return resting_foot(s,finish,pitch=ground_pitch(g,min(g.flat,t-strides)))
            if t<=g.stance: return resting_foot(s,pitch=ground_pitch(g,t))
        elif t<=.5:
            off=g.stance-.5
            pitch=26*ease((t+.055)/(off+.055))
            if t<=off: return resting_foot(s,pitch=pitch)
            a=resting_foot(s,pitch=26)
            b=plant((s*g.track,0.,.5*D),s*g.toe_out+.6*st.asymmetry,g.heel)
            return swing_between(a,b,(t-off)/(.5-off),.055,33.,-4.,-.022,
                                 land_rate=strike_rate(g)*(.5-off))
        elif t>=strides-.5+g.stance:
            if t>=strides+.5: return resting_foot(s,finish)
            u=(t-strides+.5-g.stance)/(1.-g.stance)
            a=plant((s*g.track,0.,(strides-.5)*D),s*g.toe_out+.6*st.asymmetry,g.push)
            b=resting_foot(s,finish)
            return swing_between(a,b,u,.095,52.,14.,-.026,
                                 lift_rate=g.push_rate*(1.-g.stance))
        phase=(t if s==1 else t-.5)%1
        f=stride_foot(g,st,phase,s,D,(0.,0.,(t-g.lead)*D))
        if s==1 and (t<1 or t>strides-1+g.stance):
            w=ease((phase-g.stance)/(1-g.stance))
            blend=1.-w if t<1 else w
            # Both anchors move only during swing, including any yaw adjustment.
            ya=s*g.toe_out+.6*st.asymmetry
            k=g.push if t<1 else g.heel
            delta=sub(resting_foot(s,pitch=k).pos,plant((s*g.track,0.,0.),ya,k).pos)
            f=airborne(add(f.pos,mul(delta,blend)),f.yaw+(s*6.-ya)*blend,f.pitch,f.toe)
        return f
    for i in range(count+1):
        t=mix(begin,end,i/count)
        root=(0.,0.,D*(ramp(t)-ramp(t-strides)))
        walk=gait_body(g,st,t,root)
        base=standing(root)
        motion=ease((t+.11)/.66)*(1-ease((t-strides-.045)/.608))
        body=mix_body(base,walk,motion)
        prep=ease((t+.40)/.52)*(1.-ease((t-.12)/.35))
        brake=ease((t-strides+.25)/.31)*(1.-ease((t-strides-.07)/.32))
        collect=ease((t-strides+.02)/.20)*(1.-ease((t-strides-.28)/.43))
        body.hip=add(body.hip,(.046*prep+.039*collect,-.018*prep-.009*brake,.029*prep-.018*brake))
        body.torso=add(body.torso,(0.,5.3*prep-4.1*brake,-2.0*prep-1.4*collect))
        body.head=add(body.head,(0.,-1.22*prep+.82*brake,0.))
        clearance=1.05*(1.-(1.-prep)*(1.-motion)*(1.-collect))
        for n,s in SIDES:
            a,b,c,d,e=body.arms[n]
            body.arms[n]=(a,b,c+clearance+2.25*(prep+collect),d,e)
        feet={n:foot(n,s,t) for n,s in SIDES}
        plans.append((root,body,feet))
    refine(plans,fps,False,st.tempo**2,walking=True)
    return Clip('AN_StopGo','Angehen und Bremsen',fps,False,[solve(*x) for x in plans])

def turn_clip(st,fps):
    """Two steps through 90 degrees: gaze, shoulders, pelvis, trailing foot."""
    count=round(1.70*fps/st.tempo)
    frames=[]
    final=(.225,0.,.140)
    for i in range(count+1):
        t=1.70*i/count
        def move(a,b): return smoother((t-a)/(b-a))
        def step(s,on,off):
            if t<=on: return resting_foot(s,pitch=16.*move(on-.15,on))
            if t>=off: return resting_foot(s,final,90.,-6.*(1.-move(off,off+.105)))
            a=resting_foot(s,pitch=16.)
            b=resting_foot(s,final,90.,-6.)
            return swing_between(a,b,(t-on)/(off-on),.092,23.,3.,.077*s,.058 if s<0 else -.019)
        feet={'Left':step(1,.314,.675),'Right':step(-1,.789,1.151)}
        root=mul(final,ease((t-.275)/.925))
        heading=90*ease((t-.235)/.924)
        lead=move(.09,.456)*(1.-move(.472,.958))
        lag=move(.581,.922)*(1.-move(1.023,1.497))
        twist=move(.115,.62)*(1.-move(.674,1.19))
        counter=move(.51,.852)*(1.-move(.88,1.33))
        v=move(.116,.464)*(1.-move(.952,1.407))
        b=standing(root,heading)
        b.hip=add(b.hip,(-.042*lead+.041*counter,-.036*v+.013*sin(2*tau*(t-.35)/.92)*v,-.047*lag))
        b.pelvis=(heading-1.+8*twist-6*lag,6.+2.7*v,-.5-2.65*lead+2.88*lag)
        b.torso=(2.+90*ease((t-.167)/.82)+11*twist-5*lag,2.+5*v,.4+3.1*lead-3.1*lag)
        b.head=(90*ease((t-.092)/.64)+8*twist-2*lag,-3*lead+1*lag,.87*lead-1.25*lag-.25)
        for n,s in SIDES:
            swing,flex,abd,twist0,wrist=b.arms[n]
            b.arms[n]=(swing+s*st.arms*(22*lead-15*lag),flex+21*v,abd+5*v,twist0,wrist+4*lag)
        frames.append(solve(root,b,feet))
    return Clip('AN_Turn','Linksdrehung 90°',fps,False,frames)

def jump_clip(st,fps):
    """Countermovement, toe drive, free flight, landing and a delayed recovery."""
    count=round(2.16*fps)
    off,land=round(.65*fps),round(1.13*fps)
    frames=[]
    for i in range(count+1):
        # Pin the physical events to whole samples even at non-60-Hz rates.
        t=(.65*i/off if i<=off else .65+.48*(i-off)/(land-off) if i<=land else
           1.13+1.03*(i-land)/(count-land))
        def keys(*values): return curve(values,t)
        dip=keys((0,0),(.13,-.065),(.435,1),(.653,-.055),(.95,.03),(1.128,.101),(1.31,1.04),(1.78,-.04),(2.16,0))
        y=keys((0,.977),(.126,.980),(.431,.680),(.525,.754),(.65,1.026,2.29),
               (.89,1.265),(1.13,.992,-2.4),(1.31,.665),(1.771,.979),(2.16,.977))
        z=keys((0,-.013),(.12,-.009),(.423,-.165),(.65,.069),(.83,.071),(1.13,.055),
               (1.317,-.153),(1.826,-.01),(2.16,-.013))
        drive=keys((0,0),(.328,0),(.64,1),(.885,.96),(1.167,.37),(1.52,0),(2.16,0))
        pitch=keys((0,0),(.508,0),(.65,40,141),(.76,49),(.985,35),(1.13,32,-189),(1.235,0),(2.16,0))
        arms=keys((0,0),(.124,-6),(.389,46),(.495,30),(.651,-94),(.776,-132),(.945,-105),
                  (1.14,-61),(1.325,-50),(1.592,14),(1.825,-6),(2.16,0))
        b=standing()
        b.hip=(.005*dip,y,z)
        b.pelvis=add(b.pelvis,(1.6*dip,22*dip,-.53*dip))
        b.torso=add(b.torso,(-3*dip,31*dip+4*drive,.32*dip))
        b.head=add(b.head,(-2*dip,12*dip-10*drive,.83*dip))
        b.clavicle=8*drive
        feet={}
        for n,s in SIDES:
            a,flex,abd,inward,wrist=b.arms[n]
            b.arms[n]=(a+arms+2.2*s*drive,flex+14*dip+6*drive,
                       abd+11*dip+3*drive,inward-18*drive-4*dip,wrist+8*dip-6*drive)
            f=resting_foot(s,pitch=pitch)
            if off<i<land:
                u=(i-off)/(land-off)
                k=sin(math.pi*u)
                toe=mix(toe_angle(pitch),pitch,ease(u/.28)*ease((1-u)/.28))
                ankle=add(f.pos,(s*.014*k,.063*k+.302*k**1.25,-.155*k**2+s*.026*k**2))
                f=airborne(ankle,f.yaw,pitch,toe)
            feet[n]=f
        frames.append(solve(ZERO,b,feet))
    c0,c1=mass_center(frames[off]),mass_center(frames[land])
    duration=(land-off)/fps
    for i in range(off+1,land):
        k=(i-off)/(land-off)
        target=add(lerp(c0,c1,k),(0.,4.905*duration**2*k*(1.-k),0.))
        f=frames[i]
        f.hips=add(f.hips,sub(target,mass_center(f)))
    return Clip('AN_Jump','Sprung',fps,False,frames,
                events=[{'event':'takeoff','time':off/fps},{'event':'land','time':land/fps}])

ACTIONS={'idle':idle_clip,'stopgo':start_stop_clip,'turn':turn_clip,'jump':jump_clip}

from athletic import athletic
from handstudy import fingers
ACTIONS.update(skater=athletic,fingers=fingers)
from handstudy import opposition
ACTIONS.update(opposition=opposition)
from burst import burst
ACTIONS.update(burst=burst)
from aerial import aerial
from trick import trick
from floorwork import floorwork
ACTIONS.update(aerial=aerial,trick=trick,floorwork=floorwork)
