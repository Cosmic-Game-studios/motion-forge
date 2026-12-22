"""A lateral skater bound, authored in metres, seconds and degrees.

Step right to load the outside foot, push across the body and catch on the
left leg. The trailing foot crosses *behind* the stance leg before recovery.
"""
import math
from gravity import mass_center
from polish import System
from hands import SHAPES, curl_hand
from kinematics import (Clip, SIDES, OFFSET, UPPER, LOWER, add, sub, mul, lerp,
                        curve, ease, mix, euler, rotate, dot, normalized, cross, qmul)
from locomotion import Body, plant, airborne, toe_angle, ankle_speed, solve

# Each of these events is an exact sample, including at 24/25 Hz.
_STEP, _LOAD, _LIFT, _OFF, _LAND, _CLOSE, _END = .265,.55,.695,1.02,1.37,2.35,2.94


def _pose(t,*keys):
    """Sample several coordinates with a shared set of pose times."""
    return tuple(curve([(r[0],v) for r,v in zip(keys,col)],t) for col in list(zip(*keys))[1:])


def _swing(t,t0,t1,a,b,keys,lift=0.,land=0.):
    """Match ankle velocities to both grounded rockers at the active pivot."""
    v=ankle_speed(a.yaw,a.pitch,lift)
    w=ankle_speed(b.yaw,b.pitch,land)
    def channel(j,start,stop,vi=0.,vf=0.):
        return curve([(t0,start,vi),*((r[0],r[j]) for r in keys),(t1,stop,vf)],t)
    x,y,z=(channel(k+1,a.pos[k],b.pos[k],v[k],w[k]) for k in range(3))
    yaw=channel(4,a.yaw,b.yaw)
    pitch=channel(5,a.pitch,b.pitch,lift,land)
    gate=ease((t-t0)/.096)*ease((t1-t)/.107)
    toe=mix(toe_angle(pitch),pitch,gate)
    clearance=.012*gate
    f=airborne((x,y-clearance,z),yaw,pitch,toe)
    f.pos=add(f.pos,(0.,clearance,0.))
    return f


def _feet(t,d):
    delta=d-1.16
    def right(pitch): return plant((-.112,0.,-.012),-6.,pitch)
    def push(pitch): return plant((-.390,0.,.000),-10.,pitch)
    def recover(pitch): return plant((d-.112,0.,-.012),-6.,pitch)
    def left(pitch): return plant((.112,0.,.012),6.,pitch)
    def catch(pitch): return plant((d+.112,0.,.012),6.,pitch)
    if t<=_STEP:
        r=right(14.*ease((t-.155)/(_STEP-.155)))
    elif t<_LOAD:
        r=_swing(t,_STEP,_LOAD,right(14.),push(10.),(
            (.346,-.190,.174,.017,-8.,17.),
            (.414,-.298,.174,.022,-10.,13.),
            (.503,-.379,.136,.028,-10.,13.)),land=-141.)
    elif t<=_OFF:
        r=push(curve(((_LOAD,10.,-141.),(.665,0.),(.852,0.),(_OFF,32.0,313.0)),t))
    elif t<_CLOSE:
        r=_swing(t,_OFF,_CLOSE,push(32.0),recover(10.),(
            (1.102,-.246,.321,-.044,-12.,42.),
            (1.205,.047+.2*delta,.459,-.214,-15.,52.),
            (1.37,.552+.75*delta,.392,-.355,-21.,64.),
            (1.516,d-.073,.291,-.444,-31.,69.),
            (1.708,d+.31,.259,-.415,-36.,68.),
            (1.83,d+.272,.274,-.389,-35.,63.),
            (2.028,d-.041,.231,-.307,-23.,53.),
            (2.213,d-.167,.176,-.101,-10.,25.),
            (2.299,d-.126,.131,-.009,-6.,14.)),lift=313.0,land=-104.)
    else:
        r=recover(curve(((_CLOSE,10.,-104.),(2.475,0.)),t))
    if t<=_LIFT:
        l=left(curve(((.573,0.),(_LIFT,22.,164.)),t))
    elif t<_LAND:
        l=_swing(t,_LIFT,_LAND,left(22.),catch(21.0),(
            (.814,.118,.202,.028,11.,30.),
            (.932,.173,.297,.068,16.,29.),
            (1.033,.328,.408,.110,14.,20.),
            (1.19,.791+.47*delta,.459,.164,10.,11.),
            (1.295,d-.028,.265,.078,6.,20.)),lift=164.,land=-273.0)
    else:
        l=catch(curve(((_LAND,21.0,-273.0),(1.472,0.)),t))
    return {'Left':l,'Right':r}


def _body(t,d,st,rest):
    # The game root carries the main displacement. Anticipation, overtravel,
    # braking and balance corrections live in the pelvis.
    slide=curve(((.83,0.),(_OFF,.123,1.46),(_LAND,.786,1.74),(1.665,1.)),t)
    root=(slide*d,0.,0.)
    x=curve(((0.,0.),(.217,.034),(.354,.014),(.55,-.076),(.693,-.139),
             (_OFF,.058,2.08),(_LAND,.833,2.02),(1.548,1.099),(1.825,1.237),
             (2.009,1.234),(2.173,1.24),(2.553,1.157),(_END,1.16)),t)
    y=curve(((0.,.977),(.152,.960),(.326,.924),(.506,.887),(.758,.685),
             (.865,.735),(_OFF,0.865,1.51),(1.197,1.012),(_LAND,0.879,-1.66),
             (1.567,.713),(1.822,.801),(1.954,.796),(2.304,.924),
             (2.396,.919),(2.67,.978),(_END,.977)),t)
    z=curve(((0.,-.013),(.195,-.042),(.404,-.057),(.596,-.108),(.764,-.184),
             (_OFF,-.042,.07),(1.179,-.036),(_LAND,-.079,-.34),
             (1.568,-.189),(1.819,-.144),(1.951,-.151),(2.421,-.031),
             (2.632,-.005),(_END,-.013)),t)
    hip=(x+(d-1.16)*slide,y,z)
    pelvis=_pose(t,(0.,*rest.pelvis),(.245,-4.,9.,-3.),(.499,5.,12.,1.),
                 (.735,14.,19.,5.),(.864,11.,20.,4.),(1.103,-9.,10.,-4.),
                 (1.307,-16.,13.,-5.),(1.566,-22.,24.,3.),
                 (1.773,-17.,17.,5.),(2.043,-9.,14.,2.),(2.34,2.,9.,1.),
                 (2.67,-2.,5.,-.8),(_END,*rest.pelvis))
    torso=_pose(t,(0.,*rest.torso),(.261,10.,7.,-4.),(.47,-6.,14.,4.),
                (.715,-20.,34.,7.),(.854,-13.,32.,-3.),(1.095,18.,13.,-14.),
                (1.268,24.,17.,-2.),(1.439,27.,28.,8.),
                (1.614,31.,44.,11.),(1.837,15.,35.,3.),
                (2.021,5.,27.,2.),(2.302,-4.,12.,-3.),
                (2.636,4.,1.,.8),(_END,*rest.torso))
    head=_pose(t,(0.,*rest.head),(.186,19.,3.,-1.),(.451,11.,6.,2.),
               (.732,25.,9.,1.),(.951,33.,1.,-5.),(1.187,28.,2.,-4.),
               (1.351,18.,10.,-2.),(1.58,11.,14.,4.),(1.767,6.,8.,3.),
               (2.114,-8.,5.,1.),(2.411,-5.,1.,-.7),(2.685,1.,-.5,-.4),
               (_END,*rest.head))
    weight=ease(t/.45)*ease((_END-t)/.5)
    torso=add(torso,(0.,.46*st.lean*weight,0.))
    clav=curve(((0.,0.),(.38,2.),(.731,-1.),(1.118,6.),(1.401,3.),
                (1.66,-2.),(1.91,3.),(2.426,.7),(_END,0.)),t)
    # Absolute shoulder swing, elbow flexion, lateral opening, inward twist, wrist
    rv,lv=rest.arms['Right'],rest.arms['Left']
    r=_pose(t,(0.,*rv),(.246,-7.,34.,19.,8.,-6.),(.455,18.,45.,25.,3.,-2.),
            (.756,61.,61.,34.,-4.,10.),(.872,41.,67.,30.,1.,7.),
            (1.102,-44.,81.,19.,28.,-8.),(1.305,-40.,66.,19.,31.,-4.),
            (1.487,-21.,40.,9.,30.,8.),(1.665,6.,42.,2.,27.,11.),
            (1.912,8.,32.,29.,12.,-6.),(2.22,-8.,27.,21.,3.,-4.),
            (2.437,12.,24.,16.,5.,3.),(2.704,2.,19.,10.,5.,-.4),(_END,*rv))
    l=_pose(t,(0.,*lv),(.204,13.,34.,15.,-1.,4.),(.442,-9.,49.,21.,8.,2.),
            (.717,-24.,84.,19.,26.,-8.),(.846,-17.,76.,16.,20.,-3.),
            (1.087,43.,42.,39.,6.,8.),(1.32,54.,35.,53.,-4.,7.),
            (1.543,56.,29.,61.,-9.,2.),(1.747,31.,31.,71.,-6.,-4.),
            (1.982,13.,24.,47.,4.,11.),(2.281,-10.,36.,28.,9.,-5.),
            (2.584,15.,21.,15.,6.,1.),(2.754,5.,15.,10.,6.,-.3),(_END,*lv))
    arms={}
    for n,pose in (('Left',l),('Right',r)):
        swing,flex,abd,twist,wrist=pose
        if n=="Left":abd+=2.9*ease((t-.805)/.13)*ease((1.123-t)/.185)
        arms[n]=(swing*(1.+.38*(st.arms-1.)*weight),flex,abd,twist,wrist)
    # Scapular motion carries the reach across the body and lags the ribs.
    roll,reach,palm=_pose(t,(0.,0.,0.,0.),(.332,1.,1.,-5.),(.766,2.1,-3.,7.),
                          (1.121,-2.8,3.8,-11.),(1.524,2.6,4.6,-4.),
                          (1.91,2.1,1.3,9.),(2.42,-.8,-1.,-3.),(_END,0.,0.,0.))
    arc=(.08*(pelvis[0]-torso[0])*weight,-.092*torso[1]*weight,-.35*roll)
    return root,Body(hip,pelvis,torso,head,arms,clavicle=clav,spine_arc=arc,
                     shoulder_roll=roll,shoulder_reach=reach,palm_turn=palm)


def _fingers(frame,t):
    for n,s in SIDES:
        openness=curve(((0.,0.),(.247,.3),(.69,-.38),(1.037,.51),(1.318,.73),
                        (1.543,.19),(1.795,.91),(2.24,.32),(2.529,-.13),
                        (_END,0.)),t+.025*s*ease(t/.1)*ease((_END-t)/.18))
        mode='open' if openness>=0. else 'relaxed'
        curl_hand(frame,n,[mix(a,b,abs(openness)) for a,b in zip(SHAPES['rest'],SHAPES[mode])])


def _recovery(plans,n,fps):
    """Relax swing-ankle acceleration and knee recoil. Pins stay constant."""
    N=len(plans)
    joints=[]
    feet=[]
    indices={}
    minimum={}
    for i,(_,b,legs) in enumerate(plans):
        f=legs[n]
        joints.append(add(b.hip,rotate(euler(*b.pelvis),OFFSET[n+'UpperLeg'])))
        feet.append(f.pos)
        if f.contact:continue
        indices[i]=3*len(indices)
        low=airborne((0.,0.,0.),f.yaw,f.pitch,f.toe).pos[1]
        minimum[i]=low+min(.014,.68*max(0.,f.pos[1]-low))
    initial=feet[:]
    for _ in range(5):
        eq=System(3*len(indices))
        knee=[]
        link=UPPER*LOWER
        for i,(h,p) in enumerate(zip(joints,feet)):
            d=sub(h,p)
            theta=math.acos(min(.996,max(-.999,(dot(d,d)-UPPER**2-LOWER**2)/(2.*link))))
            if i not in indices:
                knee.append((theta,[]))
                continue
            j=indices[i]
            grad=[(j+k,z/(link*math.sin(theta))) for k,z in enumerate(d)]
            knee.append((theta,grad))
            for k in range(3):eq.term(p[k]-initial[i][k],[(j+k,1.)],0.02)
            if p[1]<minimum[i]:eq.term(p[1]-minimum[i],[(j+1,1.)],.0004)
            if theta<.24:eq.term(theta-.24,grad,.023)
        for i in range(1,N-1):
            trio=((i-1,1.),(i,-2.),(i+1,1.))
            cols=[(indices[m],w) for m,w in trio if m in indices]
            if not cols:continue
            for k in range(3):
                value=sum(feet[m][k]*w for m,w in trio)
                eq.term(value,[(j+k,w) for j,w in cols],12.0/fps**2)
            grad=[(j,g*w) for m,w in trio for j,g in knee[m][1]]
            eq.term(sum(knee[m][0]*w for m,w in trio),grad,42.0/fps**2)
        step=eq.step()
        for i,j in indices.items():
            feet[i]=add(feet[i],mul(step[j:j+3],.8))
    for i in indices:
        x,y,z=feet[i]
        plans[i][2][n].pos=(x,max(minimum[i],y),z)


def _balance(plans,frames,off,land,fps):
    """Fit the body mass to the support phase, then restore exact contact IK."""
    count=len(frames)
    center=[mass_center(f) for f in frames]
    support=[[foot for foot in feet.values() if foot.contact] for _,_,feet in plans]
    def trajectory(axis,vertical=None):
        eq=System(count)
        a=[c[axis] for c in center]
        for j in range(count):
            end=min(j,count-1-j)
            sigma=.012 if axis==1 else .029
            eq.term(0.,[(j,1.)],.000003+sigma*ease((end-1)/(.14*fps)))
        for j in range(1,count-1):
            free=off<j<land
            acc=(a[j-1]-2*a[j]+a[j+1])*fps**2
            gradient=[(j-1,1.),(j,-2.),(j+1,1.)]
            if free:
                sigma=.03
                goal=-9.81 if axis==1 else 0.
            elif axis==1:
                sigma=5.
                goal=0.
            else:
                h=vertical[j]
                # Centre-of-pressure estimate. Constrain lateral acceleration
                # to the support interval implied by the vertical impulse.
                load=max(0.,9.81+(vertical[j+1]-2*h+vertical[j-1])*fps**2)/h
                p=[f.pos[axis]+(.046 if axis==2 else 0.) for f in support[j]]
                pivot=min(max(p),max(min(p),a[j]-acc/max(.4,load)))
                gradient[1]=(j,-2.-load/fps**2)
                goal=load*(a[j]-pivot)
                sigma=1.45
            eq.term((acc-goal)/fps**2,gradient,sigma/fps**2)
            if j<count-2:
                jerk=a[j+2]-3*a[j+1]+3*a[j]-a[j-1]
                eq.term(jerk,[(j-1,-1.),(j,3.),(j+1,-3.),(j+2,1.)],
                        (170. if axis==1 else 91.)/fps**3)
        return [v+dv for v,dv in zip(a,eq.step())]
    y=trajectory(1)
    target=list(zip(trajectory(0,y),y,trajectory(2,y)))
    for i,((root,body,feet),goal) in enumerate(zip(plans,target)):
        if i==0 or i==count-1: continue
        mobility={}
        for n,f in feet.items():
            if f.contact:continue
            k=0
            while (k<min(.105*fps,i,count-1-i) and
                   not plans[i-k][2][n].contact and not plans[i+k][2][n].contact):
                k+=1
            mobility[n]=ease(k/(.105*fps))
        for _ in range(4):
            correction=sub(goal,mass_center(frames[i]))
            if max(map(abs,correction))<.00003:break
            body.hip=add(body.hip,correction)
            for n,w in mobility.items():
                f=feet[n]
                f.pos=airborne(add(f.pos,mul(correction,w)),f.yaw,f.pitch,f.toe).pos
            frames[i]=solve(root,body,feet)

    # Refit after smoothing the free leg. The loaded ankle stays pinned.
    for n,_ in SIDES:_recovery(plans,n,fps)
    for i,((root,body,feet),goal) in enumerate(zip(plans,target)):
        if all(f.contact for f in feet.values()):continue
        for attempt in range(4):
            frames[i]=solve(root,body,feet)
            correction=sub(goal,mass_center(frames[i]))
            if max(map(abs,correction))<.00001:break
            if attempt<3:body.hip=add(body.hip,correction)


def _air_turn(frames,fps):
    """Reduce unforced spin changes using the limb centres and a small rotation."""
    def points(frame):
        # Match the segment estimates used by gravity.mass_center.
        p,q=frame.fk()
        c=mass_center(frame)
        out=[(.433,sub(lerp(p['Hips'],p['Neck'],.475),c)),
             (.081,sub(add(p['Head'],rotate(q['Head'],(0.,.094,.018))),c))]
        for n,_ in SIDES:
            for a,b,w in [('UpperLeg','LowerLeg',.125),('LowerLeg','Foot',.05),
                          ('Foot','Toes',.015),('UpperArm','LowerArm',.031),('LowerArm','Hand',.022)]:
                out.append((w,sub(lerp(p[n+a],p[n+b],.446),c)))
        return out
    clouds=[points(f) for f in frames]
    N=len(frames)
    axes=[]
    for k in range(3):
        # The last unknown is a shared angular momentum component for this
        # axis. Keep rotation small and taper its velocity near both contacts.
        eq=System(N+1)
        for i in range(N):
            eq.term(0.,[(i,1.)],.000001 if i in (0,N-1) else 0.05)
            if i==N-1: continue
            momentum=inertia=0.
            for (w,r),(_,s) in zip(clouds[i],clouds[i+1]):
                momentum+=w*cross(r,s)[k]
                inertia+=w*(dot(r,s)-r[k]*s[k])
            eq.term(momentum,[(i,-inertia),(i+1,inertia),(N,-1.)],0.021/fps)
            if i in (0,N-2):
                eq.term(0.,[(i,-1.),(i+1,1.)],0.078/fps)
            if i>0:
                eq.term(0.,[(i-1,1.),(i,-2.),(i+1,1.)],16.0/fps**2)
        axes.append(eq.step())
    for i,frame in enumerate(frames[1:-1],1):
        turn=normalized((*[.5*axis[i] for axis in axes],1.))
        frame.rotations['Hips']=qmul(turn,frame.rotations['Hips'])


def athletic(st,fps):
    """One leftward bound. Tempo changes the stance, gravity sets the flight."""
    from actions import standing
    d=1.16*(1.+.68*(st.stride-1.))
    rate=1.+.32*(st.tempo-1.)
    flight=(_LAND-_OFF)*math.sqrt(st.energy)
    def tick(t):
        return round(fps*(t/rate if t<=_OFF else (_OFF+t-_LAND)/rate+flight))
    markers={tick(t):t for t in (0.,_STEP,_LOAD,_LIFT,_OFF,_LAND,_CLOSE,_END)}
    clock=list(markers.items())
    rest=standing()
    frames=[]
    plans=[]
    times=[]
    for i in range(tick(_END)+1):
        t=markers[i] if i in markers else curve(clock,i)
        root,body=_body(t,d,st,rest)
        plans.append((root,body,_feet(t,d)))
        times.append(t)
        frames.append(solve(*plans[-1]))
    off,land=tick(_OFF),tick(_LAND)
    _balance(plans,frames,off,land,fps)
    for frame,t,(_,_,feet) in zip(frames,times,plans):
        # A free ankle relaxes out of the side load before the next contact.
        for n,f in feet.items():
            if f.contact:continue
            y0=airborne((0.,0.,0.),f.yaw,f.pitch,f.toe).pos[1]
            amount=1.-.56*ease((f.pos[1]-y0-.008)/.090)
            x,y,z,w=frame.rotations[n+'Foot']
            frame.rotations[n+'Foot']=normalized((x,amount*y,amount*z,w))
        _fingers(frame,t)
    _air_turn(frames[off:land+1],fps)
    # Project the final pose onto the ballistic arc after all joint edits.
    c0,c1=mass_center(frames[off]),mass_center(frames[land])
    for i in range(off+1,land):
        u=(i-off)/(land-off)
        c=lerp(c0,c1,u)
        target=add(c,(0.,4.905*((land-off)/fps)**2*u*(1-u),0.))
        frames[i].hips=add(frames[i].hips,sub(target,mass_center(frames[i])))
    return Clip('AN_SkaterBound','Seitwärtssprung mit Gegenbewegung',fps,False,frames,
                metadata={'authored_fingers':True},
                events=[{'event':'takeoff','time':off/fps},{'event':'land','time':land/fps}])
