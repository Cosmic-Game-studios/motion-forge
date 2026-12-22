"""Articulated finger studies. The wrist follows a gentle arc independently of digits."""
from kinematics import *
from hands import curl_hand,wrist_target,SHAPES

def pulse(t,start,stop,attack,release):
    return smoother((t-start)/attack)*smoother((stop-t)/release)

def hand_wave(t):
    """Two overlapping cascades with delayed closing of the thumb."""
    base=SHAPES['open']
    if t<2.77:
        bends=[]
        for i in range(5):
            delay=(.61,.0,.13,.245,.35)[i]
            delay2=(.5,.51,.345,.175,0.)[i]
            amp=(.78,.93,.97,.99,.96)[i]
            wave=pulse(t,.17+delay,1.58-.116*(4-i) if i else 1.33,.38,.36)
            ripple=pulse(t,1.54+delay2,2.18+delay2,.306,.32)
            bends.append(mix(base[i],amp,min(1.,wave+.82*ripple)))
        return bends+[.68-.56*pulse(t,.14,1.58,.29,.31)-.48*pulse(t,1.52,2.72,.32,.38)]
    keys=((2.77,'open'),(3.12,'fist'),(3.38,'fist'),(3.66,'thumbs_up'),(4.05,'thumbs_up'),
          (4.38,'point'),(4.62,'point'),(4.88,'two'),(5.14,'two'),
          (5.43,(.08,.03,.05,.97,.96,.58)),(5.72,(.09,.04,.05,.92,.89,.54)),
          (6.07,'open'),(6.41,'pinch'),(6.81,'pinch'),(7.23,'spread'),(7.6,'open'))
    for (a,x),(b,y) in zip(keys,keys[1:]):
        if t<=b:
            x,y=[SHAPES.get(s,s) for s in (x,y)]
            u=(t-a)/(b-a)
            out=[]
            for j,(f,g) in enumerate(zip(x,y)):
                lag=((.16,.0,.07,.155,.20,.02) if g>f else (.01,.05,.12,.17,.22,.0))[j]
                out.append(mix(f,g,smoother((u-lag)/(1.-lag))))
            return out
    return base

def _wave_rotations(frames, duration):
    """Filter the gesture on a fixed time grid so export rate cannot shift the arcs."""
    hz=120
    count=round(hz*duration)
    raw=[]
    for i in range(count):
        pose=Sample(ZERO,BIND['Hips'],{})
        curl_hand(pose,'Right',hand_wave(i/hz))
        raw.append(pose.rotations)
    for i,f in enumerate(frames):
        t=duration*i/(len(frames)-1)
        center=round(t*hz)
        window=[(math.exp(-.5*((j/hz-t)/.040)**2),raw[j%count])
                for j in range(center-20,center+21)]
        for bone in raw[0]:
            # All local finger rotations in this study use the same hemisphere.
            values=[(w,r[bone]) for w,r in window]
            f.rotations[bone]=normalized(tuple(sum(w*q[k] for w,q in values) for k in range(4)))
        # Clear the moving index and middle fingers during the three closest passes.
        lift=sum(angle*math.exp(-.5*((t-at)/.046)**2)
                 for at,angle in ((1.115,4.),(3.015,3.),(4.710,6.)))
        f.rotations['RightThumb1']=qmul(rz(lift),f.rotations['RightThumb1'])

def hand_study(st,fps,opposition=False):
    from actions import idle_clip
    T=5.0 if opposition else 7.6
    from dataclasses import replace
    n=round(T*fps)
    source=idle_clip(replace(st,tempo=6.4*fps/n),fps)
    name='AN_Opposition' if opposition else 'AN_FingerWave'
    label='Daumen und Fingerspitzen' if opposition else 'Fingerwelle und Handzeichen'
    if opposition:
        from dexterity import oppose
    events=[]
    keys=[(.58,'Index'),(1.2,'Middle'),(1.82,'Ring'),(2.51,'Little'),(3.16,'Ring'),(3.75,'Middle'),(4.34,'Index')]
    if opposition:
        events=[dict(time=round(t*fps)/fps,event='opposition',side='right',digit=d) for t,d in keys]
    for i,f in enumerate(source.frames):
        u=i/n
        p=math.tau*u
        t=T*u
        # The arm supports the wrist, which changes orientation ahead of each sign.
        if opposition:
            turn=curve([(0,3.),(.5,8.),(1.42,14.),(2.46,21.),(3.2,16.),(4.36,5.),(5,3.)],t,True)
            accent=sum(math.exp(-((t-a+.06)/.14)**2) for a,_ in keys)
        else:
            turn=curve([(0,7.),(.97,18.),(1.64,11.),(2.61,-7.),(3.27,-12.),(3.85,-23.),
                        (4.5,-8.),(5.08,9.),(5.7,17.),(6.63,23.),(7.6,7.)],t,True)
            accent=sum(math.exp(-((t-a+.03)/.145)**2) for a in (.96,1.87,2.25,3.2,3.73,4.41,4.91,5.46,6.53,7.23))
        pos=(-.312+.021*math.sin(1*p-.35)+.003*accent,
             1.451+.015*math.sin(2*p+.6)-.0047*accent,
             .321+.012*math.sin(3*p-.71)+.011*math.cos(p+.52)+.004*accent)
        q=cat(ry(turn),rx(18+3.1*math.sin(2*p+.17)-2.4*accent),
              rz(-6+5.6*math.cos(3*p+.34)+2.3*accent),ry(-90),rx(-180))
        err=wrist_target(f,'Right',pos,q,1.,(-.38+.065*math.sin(p),-1.2,-.12))
        if err>.00005: raise ValueError('Unreachable wrist')
        curl_hand(f,'Left',tuple(a+(.018*math.sin(2*p-.18*j) if j<5 else 0.)
                             for j,a in enumerate(SHAPES['rest'])))
        if opposition: oppose(f,'Right',u)
        f.rotations['Head']=cat(f.rotations['Head'],ry(-17.+3.6*math.sin(p+.32)),rx(6.8+1.6*math.sin(2*p)),rz(2.))
    if not opposition: _wave_rotations(source.frames,T)
    return Clip(name,label,fps,True,source.frames,events=events,metadata={'authored_fingers':True})

def fingers(st,fps):
    return hand_study(st,fps)

def opposition(st,fps):
    return hand_study(st,fps,True)
