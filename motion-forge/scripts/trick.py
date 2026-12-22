"""Standing 360 jump. A loaded counterturn becomes a free airborne pirouette.

Metres, seconds, degrees. The actor rotates on a vertical axis through its
estimated mass centre, leaving the game root free of extra winding.
"""
import math
from athletic import _pose, _swing, _balance, _air_turn
from gravity import mass_center
from hands import SHAPES, curl_hand
from kinematics import (Clip, SIDES, add, sub, lerp, curve, ease, mix, ry,
                        rotate, qmul, dot, cross)
from locomotion import Body, plant, solve

_RELEASE, _OFF, _LAND, _CATCH, _END = .829,.86,1.48,1.519,2.81


def _feet(t,d,release,catch):
    delta=d-.52
    def mark(s,z,pitch):
        return plant((.112*s,0.,z+.012*s),6.*s,pitch)
    def swing(s,a,b,p,q,keys):
        return _swing(t,a,b,mark(s,0.,p),mark(s,d,q),
                      tuple((when,x,y,z+delta*(when-a)/(b-a),yaw,theta)
                            for when,x,y,z,yaw,theta in keys),430.,-260.)
    if t<=_OFF:
        l=mark(1,0.,curve(((.414,0.),(.645,10.),(.747,12.),(_OFF,41.,430.)),t))
    elif t<catch:
        l=swing(1,_OFF,catch,41.,37.,(
            (.925,.113,.365,.104,9.,50.),
            (1.037,.123,.817,.189,9.,51.),
            (1.158,.128,.945,.356,7.,38.),
            (1.235,.123,.926,.447,5.,34.),
            (1.355,.111,.649,.527,1.,36.),
            (1.451,.114,.354,.562,3.,48.)))
    else:
        l=mark(1,d,curve(((catch,37.,-260.),(1.668,1.8),(1.835,0.)),t))
    if t<=release:
        r=mark(-1,0.,curve(((.445,0.),(.643,3.),(.707,6.),(release,41.,430.)),t))
    elif t<_LAND:
        r=swing(-1,release,_LAND,41.,36.,(
            (.911,-.12,.366,.022,-10.,62.),
            (1.029,-.124,.645,-.009,-9.,69.),
            (1.161,-.109,.786,-.017,-6.,66.),
            (1.252,-.100,.779,.068,-5.,56.),
            (1.377,-.101,.540,.328,-5.,47.),
            (1.431,-.107,.322,.476,-5.,40.)))
    else:
        r=mark(-1,d,curve(((_LAND,36.,-260.),(1.615,10.),(1.747,8.),(1.957,0.)),t))
    return {'Left':l,'Right':r}


def _body(t,d,st,rest):
    # Preload, drive, spot the landing, absorb the turn, reopen and settle.
    travel=curve(((.56,0.),(_OFF,.178,1.1),(_LAND,.838,1.1),(1.796,1.)),t)
    root=(0.,0.,d*travel)
    x,y,z=_pose(t,(0.,0.,.977,-.013),(.197,-.017,.951,-.043),
                 (.388,-.043,.849,-.106),(.627,-.027,.661,-.187),
                 (.755,-.001,.749,-.076),(_OFF,.012,1.008,.085),
                 (1.05,.003,1.389,.185),(1.198,.001,1.426,.245),
                 (1.354,-.01,1.277,.374),(_LAND,-.031,.926,.471),
                 (1.68,-.042,.686,.389),(1.856,.015,.73,.407),
                 (2.171,.022,.943,.481),(2.372,-.013,.968,.501),
                 (2.534,-.008,.958,.497),(_END,0.,.977,.507))
    hip=(x,y,z+(d-.52)*travel)
    pelvis=_pose(t,(0.,*rest.pelvis),(.245,-9.,8.,1.),(.544,-27.,18.,4.),
                 (.672,-23.,23.,3.),(.781,-11.,15.,-2.),(.922,22.,6.,-3.),
                 (1.047,7.,9.,-4.),(1.225,-1.,13.,-2.),
                 (1.344,-11.,10.,2.),(1.398,-19.,8.,4.),
                 (1.562,11.,17.,2.),(1.807,16.,24.,-3.),(2.121,-4.,11.,-2.),
                 (2.422,2.,5.,1.),(_END,*rest.pelvis))
    torso=_pose(t,(0.,*rest.torso),(.258,-20.,11.,5.),(.534,-59.,33.,10.),
                (.638,-46.,39.,5.),(.779,-7.,24.,-6.),(.937,49.,4.,-7.),
                (1.047,18.,2.,-3.),(1.229,3.,9.,1.),
                (1.387,-17.,9.,5.),(1.561,38.,18.,7.),(1.691,48.,43.,11.),
                (1.87,33.,35.,2.),(2.195,-10.,7.,-4.),
                (2.416,3.,1.,2.),(2.59,6.,3.,1.),(_END,*rest.torso))
    head=_pose(t,(0.,*rest.head),(.192,-26.,1.,2.),(.401,-44.,6.,2.),
               (.568,-13.,8.,-3.),(.778,54.,-2.,-6.),(.893,73.,-3.,-4.),
               (1.081,-7.,3.,1.),(1.172,-21.,4.,2.),(1.355,41.,9.,2.),
               (1.5,35.,11.,4.),(1.72,17.,16.,3.),(1.954,1.,7.,-2.),
               (2.15,-7.,1.,-.8),(2.434,8.,-.5,1.),(_END,*rest.head))
    weight=ease(t/.48)*ease((_END-t)/.55)
    torso=add(torso,(0.,st.lean*.32*weight,0.))
    # A long right-arm sweep initiates the turn. Tuck with one elbow higher.
    l=_pose(t,(0.,*rest.arms['Left']),(.237,-10.,39.,13.,10.,-5.),
            (.472,-29.,64.,22.,24.,-9.),(.613,0.,61.,11.,24.,5.),
            (.777,8.,37.,65.,-10.,9.),(.904,28.,30.,88.,-6.,11.),
            (1.091,-32.,115.,13.,31.,-11.),(1.202,-29.,119.,9.,41.,-4.),
            (1.392,-18.,50.,74.,7.,4.),(1.554,21.,22.,93.,-9.,10.),
            (1.706,40.,28.,68.,-11.,12.),(1.914,32.,36.,37.,4.,2.),
            (2.132,-8.,42.,24.,18.,-7.),(2.404,14.,18.,13.,4.,4.),
            (2.548,11.,21.,9.,4.,-.5),(_END,*rest.arms['Left']))
    r=_pose(t,(0.,*rest.arms['Right']),(.212,16.,38.,25.,8.,-4.),
            (.468,50.,40.,55.,1.,5.),(.577,66.,42.,44.,-10.,11.),
            (.745,16.,62.,41.,9.,-6.),(.923,-72.,36.,25.,19.,-10.),
            (1.066,-4.,102.,14.,36.,7.),(1.212,-3.,107.,11.,42.,5.),
            (1.394,-14.,52.,54.,17.,-3.),(1.572,-36.,30.,62.,5.,5.),
            (1.742,-48.,41.,37.,13.,7.),(1.982,-9.,50.,19.,18.,-7.),
            (2.178,20.,27.,23.,5.,2.),(2.42,-3.,24.,14.,5.,3.),
            (2.637,4.,17.,8.,6.,-1.),(_END,*rest.arms['Right']))
    arms={}
    for n,(swing,flex,abd,twist,wrist) in (('Left',l),('Right',r)):
        arms[n]=(swing*(1.+.21*(st.arms-1.)*weight),flex,abd,twist,wrist)
    clav,roll,reach,palm=_pose(t,(0.,0.,0.,0.,0.),(.402,2.,1.,2.,-5.),
        (.606,-2.,-3.,-6.,6.),(.912,7.,4.,7.,-8.),(1.152,2.,1.,-3.,-5.),
        (1.503,5.,-3.,3.,12.),(1.775,-2.,-4.,6.,7.),(2.171,2.,1.,-2.,-4.),
        (_END,0.,0.,0.,0.))
    arc=(.1*(pelvis[0]-torso[0])*weight,-.11*torso[1]*weight,-.4*roll)
    return root,Body(hip,pelvis,torso,head,arms,clavicle=clav,spine_arc=arc,
                     shoulder_roll=roll,shoulder_reach=reach,palm_turn=palm,
                     knee_track=.32*(pelvis[0]+1.))


def _fingers(frame,t):
    for n,s in SIDES:
        openness=curve(((0.,0.),(.204,-.2),(.56,.59),(.842,.89),
                        (1.131,-.77),(1.442,1.),(1.789,.7),(2.213,-.19),
                        (2.459,.14),(_END,0.)),t+.025*s*ease(t/.1)*ease((_END-t)/.18))
        mode='open' if openness>=0. else 'grip'
        curl_hand(frame,n,[mix(a,b,abs(openness)) for a,b in zip(SHAPES['rest'],SHAPES[mode])])


def _spin(frames,fps):
    """Solve the yaw increment for one revolution with reduced inertia in tuck."""
    def segments(f):
        p,q=f.fk()
        c=mass_center(f)
        # Paired masses retain the same joint-average location and account
        # for the chest and head turning about their own axes.
        pts=[]
        center=sub(lerp(p['Hips'],p['Neck'],.475),c)
        for side in (-1.,1.):
            pts.append((.2165,add(center,rotate(q['Chest'],(.114*side,0.,0.)))))
            pts.append((.0405,add(sub(p['Head'],c),rotate(q['Head'],(.063*side,.094,.018)))))
        for n,_ in SIDES:
            for a,b,w in [('UpperLeg','LowerLeg',.125),('LowerLeg','Foot',.05),
                          ('Foot','Toes',.015),('UpperArm','LowerArm',.031),('LowerArm','Hand',.022)]:
                pts.append((w,sub(lerp(p[n+a],p[n+b],.446),c)))
        return pts
    cloud=[segments(f) for f in frames]
    rows=[]
    for i,(a,b) in enumerate(zip(cloud,cloud[1:])):
        momentum=0.
        inertia=0.
        for (w,r),(_,s) in zip(a,b):
            momentum+=w*cross(r,s)[1]
            inertia+=w*(dot(r,s)-r[1]*s[1])
        gate=ease(min(i+.5,len(frames)-1.5-i)/(.039*fps))
        rows.append((gate/inertia,momentum))
    # For interval i, angular increment = (K - internal momentum) / inertia.
    # Choose one shared K such that the gated increments sum to a full turn.
    k=(math.tau+sum(w*m for w,m in rows))/sum(w for w,_ in rows)
    yaw=0.
    for f,(w,m) in zip(frames[1:-1],rows):
        yaw+=w*(k-m)
        f.rotations['Hips']=qmul(ry(math.degrees(yaw)),f.rotations['Hips'])
    _air_turn(frames,fps)
    begin,end=mass_center(frames[0]),mass_center(frames[-1])
    duration=(len(frames)-1)/fps
    for i,f in enumerate(frames[1:-1],1):
        u=i/(len(frames)-1)
        target=add(lerp(begin,end,u),(0.,4.905*duration**2*u*(1-u),0.))
        f.hips=add(f.hips,sub(target,mass_center(f)))
    return duration*.5+(end[1]-begin[1])/(9.81*duration)


def trick(st,fps):
    from actions import standing
    d=.52*(1.+.6*(st.stride-1.))
    rate=1.+.34*(st.tempo-1.)
    flight=(_LAND-_OFF)*math.sqrt(st.energy)
    def tick(t):
        return round(fps*(t/rate if t<=_OFF else (_OFF+t-_LAND)/rate+flight))
    # Only the support phases are retimed. Keep the two separate toe
    # releases and the two separate landing contacts even at 24 Hz.
    off,land=tick(_OFF),tick(_LAND)
    clock=[(0,0.,rate/fps),(off,_OFF),(land,_LAND),(tick(_END),_END,rate/fps)]
    release=curve(clock,min(off-1,tick(_RELEASE)))
    catch=curve(clock,max(land+1,tick(_CATCH)))
    rest=standing()
    times=[]
    plans=[]
    frames=[]
    gravity_delta=4.905*(((land-off)/fps)**2-(_LAND-_OFF)**2)
    for i in range(tick(_END)+1):
        t=_OFF if i==off else _LAND if i==land else curve(clock,i)
        root,body=_body(t,d,st,rest)
        feet=_feet(t,d,release,catch)
        if off<i<land:
            # Adjust the draft hang height to the actual, quantized flight time.
            u=(i-off)/(land-off)
            rise=(0.,gravity_delta*u*(1-u),0.)
            body.hip=add(body.hip,rise)
            for f in feet.values(): f.pos=add(f.pos,rise)
        plans.append((root,body,feet))
        frames.append(solve(*plans[-1]))
        times.append(t)
    _balance(plans,frames,off,land,fps)
    for f,t in zip(frames,times):_fingers(f,t)
    apex=off/fps+_spin(frames[off:land+1],fps)
    return Clip('AN_Aerial360','Sprung mit 360°-Drehung',fps,False,frames,
                metadata={'authored_fingers':True},
                events=[{'event':'takeoff','time':off/fps},
                        {'event':'apex','time':apex},
                        {'event':'land','time':land/fps}])
