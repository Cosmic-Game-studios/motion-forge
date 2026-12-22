"""Alternating push-ups with a single-arm reach on the Motion Forge body.

The feet straddle the Z axis. +Z points from the feet towards the head.
Support is +1 for the left palm and -1 for the right. All lengths are metres.
"""
from math import asin, degrees, pi, sin, sqrt
from kinematics import (
    BALL, FLOOR, I, OFFSET, SIDES, TIP, X, Z, ZERO, Clip, add, cat, cross,
    dot, ease, euler, inv, length, make_sample, mix, mul, orientation, qmul,
    rotate, rx, ry, rz, slerp, smoother, solve_leg, sub, unit,
)
from hands import curl_hand


_REACH=.55
_TRACK=.214
_FOOT=rx(74.)
_TOE=rx(15.)
# Place the toe tips at y = 0. Pitch changes later rotate around the ball.
_ANKLE=(0.,-rotate(_FOOT,(0.,-FLOOR,BALL))[1]-rotate(_TOE,(0.,0.,TIP-BALL))[1],-.72)


def _palm(s):
    return (s*.227,.025,.58),cat(ry(s*11.),rx(5.),orientation(Z,(-s,0.,0.)))


def _body(height, support, turn, shift, low, ankle):
    # Solve both hip-to-ankle lengths together while transferring the load.
    # The pelvis tilts and yaws around the longitudinal axis of the body.
    x=support*(.124*shift+.012*turn)
    dy=height-ankle[1]
    extension=.894+.0014*low-.0013*shift+.0007*turn
    stagger=support*(.00045*shift+.00065*turn)
    d=.889
    for _ in range(4):
        axis=(x,dy,sqrt(d*d-x*x-dy*dy))
        along=unit(axis)
        across=unit(sub(X,mul(along,along[0])))
        basis=orientation(mul(along,-1),cross(across,along))
        adjust=degrees(asin((_TRACK*x+extension*stagger)/(.094*d)))
        qhip=cat(basis,ry(-support*43*turn),rz(adjust))
        spread=sub(rotate(qhip,(.094,0.,0.)),(_TRACK,0.,0.))
        d=sqrt(extension**2+stagger**2-dot(spread,spread))
    hip=add(ankle,axis)
    world={'Root':I,'Hips':qhip}
    for name,degrees_ in [('Spine',57),('Chest',71),('UpperChest',79),
                          ('Neck',94),('Head',120)]:
        world[name]=cat(basis,ry(-support*degrees_*turn))
    world['Neck']=qmul(world['Neck'],rx(-4))
    world['Head']=qmul(world['Head'],rx(-10+8*turn))
    collar=hip
    for parent,child in [('Hips','Spine'),('Spine','Chest'),('Chest','UpperChest')]:
        collar=add(collar,rotate(world[parent],OFFSET[child]))
    joints={}
    for side,s in SIDES:
        root=add(collar,rotate(world['UpperChest'],OFFSET[side+'Shoulder']))
        protract=3.-9.*low+turn*(2. if s==support else -6.)
        elevate=1.+2.*low+turn*(-2. if s==support else 4.)
        world[side+'Shoulder']=cat(world['UpperChest'],ry(-s*protract),rz(s*elevate))
        joints[side]=add(root,rotate(world[side+'Shoulder'],OFFSET[side+'UpperArm']))
    return hip,world,joints,basis


def _pose(support, turn, reach, shift, low=0., ankle=_ANKLE):
    # A bent elbow shortens the shoulder-to-palm line. Solve the height of the
    # whole plank while keeping the forefoot and palm in place.
    target,_=_palm(support)
    which='Left' if support==1 else 'Right'
    lo,hi=.135,.685
    for _ in range(20):
        body=_body((lo+hi)*.5,support,turn,shift,low,ankle)
        if length(sub(body[2][which],target))<reach:
            lo=body[0][1]
        else:
            hi=body[0][1]
    return body


def _arm(shoulder,s):
    hand,q=_palm(s)
    axis=sub(hand,shoulder)
    d=length(axis)
    if not .035 < d < .555:
        raise ValueError(f'Unreachable palm {hand} from shoulder {shoulder}, distance {d:.5f} m')
    along=unit(axis)
    pole=(s*.69,0.,-1.)
    bend=unit(sub(pole,mul(along,dot(pole,along))))
    a=(.295**2-.260**2+d*d)/(2*d)
    b=sqrt(max(0.,.295**2-a*a))
    upper=add(mul(along,a),mul(bend,b))
    lower=sub(axis,upper)
    return orientation(upper,mul(bend,-1)),orientation(lower,rotate(q,Z)),q


def _sample(support,low,turn,sweep,shift,look,neutral):
    reach=mix(_REACH-.038*shift*(1-turn),.245,low)
    foot=rx(74.+2.*low)
    ankle_center=add(_ANKLE,sub(rotate(_FOOT,(0.,-FLOOR,BALL)),rotate(foot,(0.,-FLOOR,BALL))))
    hip,world,shoulders,basis=_pose(support,turn,reach,shift,low,ankle_center)
    world['Neck']=cat(world['Neck'],ry(-support*7.*(look-turn)),rx(-2.*low))
    world['Head']=cat(world['Head'],ry(-support*35.*(look-turn)),rx(-5.*low))
    contacts={}
    for side,s in SIDES:
        joint=add(hip,rotate(world['Hips'],OFFSET[side+'UpperLeg']))
        ankle=add(ankle_center,(s*_TRACK,0.,0.))
        pole=rotate(cat(basis,ry(-support*25*turn)),Z)
        thigh,shin=solve_leg(joint,ankle,pole)
        world[side+'UpperLeg']=thigh
        world[side+'LowerLeg']=shin
        world[side+'Foot']=foot
        world[side+'Toes']=_TOE
        contacts[side]=('tip',)
        if s==support or not (turn or sweep):
            upper,lower,hand=_arm(shoulders[side],s)
        else:
            # Start from the exact release pose. Lead with the elbow, open the
            # wrist later and reverse the sequence on the way back to the floor.
            u,l,h=neutral[side]
            lead=sin(pi*sweep)
            swing=cat(rx(-2*sweep+6.*lead),rz(s*(157*sweep-5.*lead)))
            upper=cat(rx(-2*sweep-5.*lead),rz(s*(157*sweep+7.*lead)),u)
            lower=qmul(swing,l)
            hand=qmul(swing,slerp(h,l,ease(sweep*1.55)))
        world[side+'UpperArm']=upper
        world[side+'LowerArm']=lower
        world[side+'Hand']=hand
    f=make_sample(ZERO,hip,world,contacts)
    for side,s in SIDES:
        lift=sweep if s!=support else 0.
        tension=.085*sin(pi*lift)
        curl_hand(f,side,(.04,.02+tension,.025+tension,.03+1.25*tension,.045+1.6*tension,.67))
        # Contact orientations are measured relative to the palm. Convert to
        # local rotations down each chain before blending into the free hand.
        for digit in ('Thumb','Index','Middle','Ring','Little'):
            prev=I
            for j in (1,2,3):
                n=side+digit+str(j)
                if digit=='Thumb':
                    a,b,d=((28.36,-14.47,11.54),(21.68,-4.26,8.01),(16.02,0,2.51))[j-1]
                    rot=euler(s*a,b,s*d)
                else:
                    rot=rz(s*{'Index':.45,'Middle':1.,'Ring':2.95,'Little':5.95}[digit])
                f.rotations[n]=slerp(qmul(inv(prev),rot),f.rotations[n],smoother(lift*2.2))
                prev=rot
    return f


def floorwork(st,fps):
    """One seamless left/right cycle. Timing follows tempo and asymmetry."""
    duration=4.23
    count=round(duration*fps/st.tempo)
    neutral={n:_arm(_pose(-s,0.,_REACH-.038,1.)[2][n],s) for n,s in SIDES}
    frames=[]
    wrists={'left':[],'right':[]}
    for i in range(2*count+1):
        t=i%count/count*duration
        support=1 if i<count else -1
        skew=.025*support*st.asymmetry
        # Shift the body towards the supporting hand before releasing the other.
        # The eyes anticipate the turn, the free hand lags the shoulder.
        low=smoother(t/(.8+skew))*smoother((1.46-t)/(.66-skew))
        turn=smoother((t-1.46)/(1.11+skew))*smoother((3.68-t)/(1.11-skew))
        sweep=smoother((t-1.49)/(1.11+skew))*smoother((3.65-t)/(1.05-skew))
        look=smoother((t-1.32)/1.07)*smoother((3.51-t)/1.01)
        shift=smoother((t-.72)/.74)*smoother((duration-t)/(duration-3.68))
        f=_sample(support,low,turn,sweep,shift,look,neutral)
        frames.append(f)
        for side,s in SIDES:
            wrists[side.lower()].append([*_palm(s)[0],float(s==support or not (turn or sweep))])
    return Clip('AN_Floorwork','Liegestütz mit Rotation',fps,True,frames,
                metadata={'authored_fingers':True,'wrist_targets':wrists})
