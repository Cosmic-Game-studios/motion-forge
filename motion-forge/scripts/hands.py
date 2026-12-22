"""Anatomical finger controls and wrist targets in the canonical rig."""
from kinematics import *

DIGITS=('Thumb','Index','Middle','Ring','Little')
# Curl fractions in radial to ulnar order and signed spread (-1..1).
SHAPES={
    'rest':(.29,.21,.29,.34,.40,.09),
    'open':(.06,.03,.045,.06,.085,.68),
    'spread':(.0,.015,.0,.01,.025,1.),
    'fist':(1.,1.,1.,1.,1.,0.),
    'grip':(.74,.68,.71,.65,.53,0.),
    'ready':(.74,.04,.71,.65,.53,0.),
    'point':(.93,.015,.95,.97,.96,.04),
    'pinch':(.62,.49,.22,.31,.38,-.75),
    'relaxed':(.45,.37,.45,.52,.56,.05),
    'two':(.94,.025,.02,.94,.96,.56),
    'thumbs_up':(0.,.91,.96,.97,.95,0.)}

def shape(v):
    if isinstance(v,str):
        if v not in SHAPES: raise ValueError(f'Unbekannte Handpose {v!r}')
        return SHAPES[v]
    if not isinstance(v,(tuple,list)) or len(v)!=6 or not all(isinstance(k,(int,float)) and
            math.isfinite(k) and (-1 if i==5 else 0)<=k<=1 for i,k in enumerate(v)):
        raise ValueError('Erwartet [Daumen, Zeige-, Mittel-, Ring-, Kleinfinger, Spreizung] in 0..1, Spreizung in -1..1.')
    return tuple(v)

def curl_hand(sample,side,value):
    """Blend curl, abduction and thumb opposition without switching pose modes.

    The middle key of each curve fits a 32 mm handle along hand-local Z.
    Negative spread brings thumb and index together for a precision pinch.
    """
    s=1 if side=='Left' else -1
    amounts=shape(value)
    t,idx,_,_,_,spread=amounts
    pinch=ease(-spread/.75)*ease((t-.3)/.3)*ease((idx-.18)/.25)*ease((.88-idx)/.31)*ease((.69-amounts[2])/.27)
    up=ease((max(sum(amounts[1:5])*.25,idx*.88)-.35)/.48)*ease((.35-t)/.35)
    # Thumb CMC, MCP and IP in parent-local yaw, pitch and roll.
    power=(-7.55,1.87,-24.39, -8.58,53.66,-13.63, -.60,39.45,-2.25)
    closed=(-12.09,-8.63,-25.77, -17.15,40.96,-6.54, -3.41,47.93,4.91)
    opposed=(-22.62,-13.01,-15.93, -4.06,18.97,22.14, -.43,24.38,14.13)
    extended=(5.13,-14.76,-11.21, 5.15,-33.48,1.36, 3.10,-24.42,-.27)
    thumb=[]
    for a,b,p,u in zip(power,closed,opposed,extended):
        x=curve(((0.,0.,a*.75),(SHAPES['grip'][0],a),(1.,b)),t)
        thumb.append(mix(mix(x,p,pinch),u,up))
    thumb[2]+=5*smoother(max(0.,spread))*(1-t)*ease((.66-max(idx,amounts[2]))/.31)
    for j in range(3):
        y,x,z=thumb[j*3:j*3+3]
        sample.rotations[side+'Thumb'+str(j+1)]=euler(s*y,x,s*z)

    # As a fingertip sweeps past the thumb, abduct the base of the thumb
    # before bringing it down. The overlapping arcs have a smooth maximum
    # and vanish at the calibrated grip, pinch and closed-fist endpoints.
    middle=amounts[2]
    index_arc=curve(((.68,0),(.73,3.8),(.82,9.8),(.87,9.),(.94,5.6),(.98,1.2),(1.,0)),idx)
    closing=ease((t-.74)/.2)
    opening=ease((.74-t)/.17)
    depth=middle+(.059*closing+.071*opening)*ease((1.-middle)/.21)
    middle_arc=curve(((.71,0),(.718,2.3),(.75,7.5),(.815,10.9),(.91,4.9),
                      (.975,.66),(1.,0)),depth)*(1+.26*closing)
    release=curve(((0.,0),(.17,13.),(.285,21.),(.4,20.),(.55,14.5),
                   (.7,10.8),(.8,8.5),(.95,2.4),(1.,0.)),t)
    release*=ease((idx-.42)/.24)*(1.-(1.-ease((idx-.68)/.13))*ease((t-.58)/.16))
    release*=(1.-.08*ease((idx-.87)/.09))*(1.-pinch*pinch)
    pinch_arc=23.*pinch*(1.-pinch)
    lift=(index_arc**6+middle_arc**6+release**6+pinch_arc**6)**(1/6)
    base=side+'Thumb1'
    sample.rotations[base]=qmul(rz(-s*lift),sample.rotations[base])

    # MCP, PIP and DIP flexion. The short fifth digit wraps less far around
    # a handle. Unlike a fist, a relaxed hand retains the bind pose's fan.
    bends=(((49.88,56.07,33.41),(70.6,86.4,49.8)),
           ((58.69,54.31,37.74),(71.2,89.3,52.7)),
           ((51.06,51.01,36.78),(72.,88.,54.)),
           ((32.87,40.51,33.04),(66.,86.8,50.)))
    for i,name in enumerate(DIGITS[1:],1):
        c=amounts[i]
        if i==1: c-=.094*ease((.90-t)/.59)*ease((idx-.74)/.26)
        g=SHAPES['grip'][i]
        power,closed=bends[i-1]
        flex=[curve(((0.,0.,v),(g,a),(1.,b)),c)
              for a,b,v in zip(power,closed,(54.,62.,18.))]
        straighten=ease(c/g)
        fan=(0,-11,-1,7,17)[i]*max(0.,spread)*(1-straighten)
        yaw=0.
        if i==1:
            flex=[mix(a,b,pinch) for a,b in zip(flex,(28.14,63.98,60.69))]
            straighten=mix(straighten,.09,pinch)
            yaw=2.3*pinch
        prefix=side+name
        prev=I
        bend=0.
        for j,angle in enumerate(flex,1):
            bone=prefix+str(j)
            offset=OFFSET[prefix+str(j+1)] if j<3 else sub(TIPS[bone],BIND[bone])
            roll=math.degrees(math.atan2(offset[2],-offset[1]))
            bend+=angle
            q=cat(rx(fan),ry(s*yaw),rz(-s*bend),rx(straighten*roll))
            sample.rotations[bone]=qmul(inv(prev),q)
            prev=q

def articulate(clip,style):
    """Successive tension and release, phase delayed across the knuckles."""
    if clip.name=='AN_SkaterBound' or clip.metadata.get('authored_fingers'): return
    spec={'AN_Walk':(.285,.049),'AN_Run':(.49,.067),'AN_Sprint':(.575,.083),
          'AN_Sneak':(.35,.052),'AN_Idle':(.24,.023)}
    for i,f in enumerate(clip.frames):
        u=i/(len(clip.frames)-1)
        p=math.tau*u*(style.cycles if clip.name in ('AN_Walk','AN_Run','AN_Sprint','AN_Sneak') else 1)
        for n,s in SIDES:
            if clip.name=='AN_Jump':
                w=curve([(0,0),(.18,.42),(.324,1),(.591,.92),(.805,.16),(1,0)],u)
                curl_hand(f,n,[mix(x,y,w) for x,y in zip(SHAPES['rest'],SHAPES['open'])])
                continue
            base,amp=spec.get(clip.name,(.276,.039))
            phase=p+(0. if s==1 else math.pi)
            gate=1. if clip.loop else math.sin(math.pi*u)**2
            values=[clamp(mix(SHAPES['rest'][j],base+k+amp*math.cos(phase-1.05-.12*j)
                          +.011*style.asymmetry*s*math.sin(2*phase-.21*j),gate))
                    for j,k in enumerate((.05,-.095,-.005,.047,.085))]
            curl_hand(f,n,values+[.09-.045*gate*math.sin(phase-.4)])

def align(a,b):
    """Shortest arc between two nonzero vectors."""
    a,b=unit(a),unit(b)
    if dot(a,b)<-.9999999:
        return (*unit(cross(a,X if abs(a[0])<.9 else Z)),0.)
    return normalized((*cross(a,b),1.+dot(a,b)))

def wrist_target(sample,side,pos,rot,weight=1.,pole=None):
    """Analytic arm IK, no limb scaling. Return residual in metres."""
    if weight<=0.: return 0.
    p,q=sample.fk()
    shoulder,arm,fore,hand=(side+k for k in ('Shoulder','UpperArm','LowerArm','Hand'))
    s=1 if side=='Left' else -1
    h=p[arm]
    goal=lerp(p[hand],pos,weight)
    axis=sub(goal,h)
    if length(axis)<1e-5: raise ValueError('Handziel liegt im Schultergelenk.')
    u=unit(axis)
    A,B=length(OFFSET[fore]),length(OFFSET[hand])
    d=clamp(length(axis),abs(A-B)+.02*weight,A+B-.0018*weight)
    old=sub(p[fore],h)
    if pole is None: pole=rotate(q['Root'],(s*.69,-.94,-.75))
    def projected(v): return unit(sub(v,mul(u,dot(u,v))))
    guide=projected(pole)
    if length(guide)<.5: guide=projected(X if abs(u[0])<.9 else Z)
    f=guide
    if weight<1.:
        # Carry the FK bend plane along the swing first. Projecting the old
        # elbow on a changing axis can swap sides when the arm straightens.
        original=projected(rotate(align(sub(p[hand],h),u),old))
        if length(original)>.5:
            a=math.atan2(dot(u,cross(original,guide)),dot(original,guide))*weight
            f=add(mul(original,math.cos(a)),mul(cross(u,original),math.sin(a)))
    line=(A*A-B*B+d*d)/(2*d)
    upper=add(mul(u,line),mul(f,math.sqrt(max(0.,A*A-line*line))))
    lower=sub(mul(u,d),upper)
    # The elbow points away from local +Z, unlike the knee.
    q1=orientation(upper,mul(f,-1))
    q2=orientation(lower,mul(f,-1))
    q3=slerp(q[hand],rot,weight) if rot is not None else qmul(align(sub(p[hand],p[fore]),lower),q[hand])
    # Share wrist pronation along the forearm, preserving the wrist location.
    rel=qmul(inv(q2),q3)
    if math.hypot(rel[1],rel[3])>1.e-6:
        twist=normalized((0.,rel[1],0.,rel[3]))
        q2=qmul(q2,slerp(I,twist,.72))
    if weight<1.:
        q1=slerp(qmul(align(old,upper),q[arm]),q1,weight)
        q2=slerp(qmul(align(sub(p[hand],p[fore]),lower),q[fore]),q2,weight)
    sample.rotations[arm]=qmul(inv(q[shoulder]),q1)
    sample.rotations[fore]=qmul(inv(q1),q2)
    sample.rotations[hand]=qmul(inv(q2),q3)
    return abs(length(axis)-d)

def fingertip(sample,side,digit):
    n=side+digit+'3'
    p,q=sample.fk()
    return add(p[n],rotate(q[n],sub(TIPS[n],BIND[n])))
