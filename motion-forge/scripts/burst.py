"""Standing launch, progressive foot placement, running and a two-step brake."""
from dataclasses import replace
from locomotion import *
from gravity import mass_center
from hands import SHAPES,curl_hand

def _travel(t):
    def ramp(x,T):
        u=clamp(x/T)
        return T*u*u*u*(1.-.5*u)+max(0.,x-T)
    return (2.32/.7)*(ramp(t-.247,.91)-ramp(t-2.9,1.08))

def _targets():
    # side, strike, lift, flat shoe reference, yaw, landing angle, push angle
    # Toe roll precedes take-off, and the final two steps never push off again.
    table={1:[(-2.,.785,(.112,0.,.012),6.,0.,55.)],
          -1:[(-2.,.427,(-.112,0.,-.012),-6.,0.,30.)]}
    for i in range(10):
        s=-1 if i%2==0 else 1
        t=.76+.35*i
        c=_travel(t)
        x=s*(.039+.0031*sin(i*1.95))
        z=c+.251+.004*cos(i*2.15+.62)
        yaw=s*4.1+.63*cos(i*1.53)
        off=t+.7*.338
        heel,push=-8.5,48.
        if i==0: off=1.028;x=-.063;z=c+.245;heel=-3.6;push=50.
        if i==7: off=t+.278;x=.063;z=c+.292;heel=-13.;push=41.
        if i==8: off=10.;x=-.115;z=_travel(4.)-.017;heel=-14.;push=0.;yaw=-7.
        if i==9: t=3.973;off=10.;x=.11;z=_travel(4.)+.012;heel=-4.5;push=0.;yaw=6.
        table[s].append((t,off,(x,0.,z),yaw,heel,push))
    return table

def _pitch(row,t):
    hit,off,_,_,heel,push=row
    if hit<0:
        begin=.231 if off<.5 else .538
        return herm(0.,push,0.,(off-begin)*(241. if off<.5 else 432.),clamp((t-begin)/(off-begin)))
    u=(t-hit)/(off-hit)
    if off>5.: return herm(heel,0.,-1.6*heel,0.,clamp((t-hit)/.102))
    if u<.19: return herm(heel,0.,-1.76*heel,0.,clamp(u/.19))
    return herm(0.,push,0.,405.*(off-hit)*.56/.7,clamp((u-.44)/.56))

def _step(table,s,t,st):
    from actions import swing_between
    g=GAITS['run']
    row=table[s][0]
    for next_row in table[s][1:]:
        if t<next_row[0]: break
        row=next_row
    hit,off,pos,yaw,heel,push=row
    if t<=off: return plant(pos,yaw,_pitch(row,t))
    land=next_row[0]
    a=plant(pos,yaw,push)
    b=plant(next_row[2],next_row[3],next_row[4])
    dt=land-off
    u=clamp((t-off)/dt)
    if hit<0 and s<0 or land>3.9:
        return swing_between(a,b,u,.069 if hit<0 else .094,42 if hit<0 else 49,1.2,s*.026,-.036,
                            lift_rate=(241. if hit<0 else 405./.7)*dt,
                            land_rate=-1.6*b.pitch*dt/(.102 if land>3.9 else .051))
    # Use a relative recovery arc and transport both endpoints to their actual
    # footholds. Corrections enter with zero velocity at each planted end.
    v=g.stance+(1.-g.stance)*u
    d=g.distance
    lead=d*g.lead
    std=plant((s*g.track,0.,lead),s*g.toe_out+.6*st.asymmetry,g.push)
    end=plant((s*g.track,0.,lead+d),s*g.toe_out+.6*st.asymmetry,g.heel)
    f=stride_foot(g,st,v,s,d,(0.,0.,d*v))
    k=smoother(u)
    f.pos=add(f.pos,lerp(sub(a.pos,std.pos),sub(b.pos,end.pos),k))
    f.yaw+=mix(a.yaw-std.yaw,b.yaw-end.yaw,k)
    a0=a.pitch-std.pitch
    a1=b.pitch-end.pitch
    f.pitch+=mix(a0,a1,k)
    f.toe+=mix(toe_angle(a.pitch)-std.toe,a1,k)
    if hit<0:
        # Match toe-off on the shorter first recovery.
        adjust=(432.*dt-g.push_rate*(1.-g.stance))*u*max(0.,1.-u/.17)**2
        f.pitch+=adjust
        f.toe+=adjust
    f.pos=add(f.pos,(0.,-.118*sin(math.pi*u)**2 if land>3.5 or hit<0 else 0.,0.))
    return f

def burst(st,fps):
    from actions import standing
    T=4.77
    # The travelled distance and spacings define this take. Retiming changes
    # the number of simulation frames and gravitational loading is solved again.
    n=round(T*fps/st.tempo)
    table=_targets()
    plans=[]
    g=GAITS['run']
    st=replace(st,cycles=5)
    for i in range(n+1):
        t=i*T/n
        root=(0.,0.,_travel(t))
        w=smoother((t-.18)/.77)*(1.-smoother((t-3.10)/.906))
        phase=(t-.76)/.7+.5
        moving=running_body(g,st,phase,root)
        body=mix_body(standing(root),moving,w)
        # Preload the left side, let the shoulders go first, then resist the
        # final forward impulse over the right shoe and exhale into the settle.
        lean=curve([(0,0),(.15,2),(.42,16.7),(.678,14.4),(1.02,6.8),(1.68,0.),
                    (2.83,0.),(3.21,-6.),(3.44,-9.6),(3.68,-3.9),(3.99,3.8),(4.33,1.2),(T,0)],t)
        yaw=curve([(0,0),(.18,-4),(.38,2),(.65,5.),(1.13,0.),(2.46,0.),(2.86,3.2),
                   (3.4,1.2),(3.77,-4.3),(4.25,4.7),(T,0)],t)
        roll=curve([(0,0),(.34,-3.35),(.68,-1.7),(.94,0.),(3.1,0.),(3.65,3.6),(4.13,-1.1),(T,0)],t)
        body.torso=add(body.torso,(yaw,lean,roll))
        body.pelvis=add(body.pelvis,(-.32*yaw,.4*lean,-.69*roll))
        body.head=add(body.head,(curve([(0,0),(.186,-9.),(.51,-2.),(.81,0),(2.6,0),
                                        (2.95,9.3),(3.19,7.8),(3.74,-2.5),(4.15,14.25),(4.38,11),(T,0)],t),
                                .096*lean+1.6*sin(t*4)*w,.21*roll))
        sway=curve([(0,0),(.32,.058),(.52,.048),(.71,.004),(.96,0),(3.3,0),(3.71,-.049),(4.,-.026),(4.25,.011),(T,0)],t)
        dip=curve([(0,0),(.169,-.012),(.356,-.068),(.56,-.058),(.73,-.032),(1.005,0),
                   (3.26,0),(3.61,-.028),(3.73,-.045),(4.06,-.019),(4.23,-.025),(4.49,-.003),(T,0)],t)
        surge=curve([(0,0),(.228,-.028),(.591,.047),(.815,.018),(1.19,0),
                     (3.07,0),(3.55,-.03),(3.94,.027),(4.28,-.016),(T,0)],t)
        body.hip=add(body.hip,(sway,dip,surge))
        for side,s in SIDES:
            swing,flex,abd,twist,wrist=body.arms[side]
            ready=curve([(0,0),(.225,.52),(.473,1.),(.86,0.),(3.14,0.),(3.52,.47),(3.89,.63),(4.33,.12),(T,0)],t)
            drift=curve([(0,0),(.19,3.5),(.422,-9.4),(.75,0.),(3.15,0.),(3.63,-8.6),(3.99,6.9),(4.31,-3.2),(T,0)],t)
            body.arms[side]=(swing+s*drift,flex+24*ready,abd+6*ready+2*w,twist-3*ready,wrist+.38*s*drift)
        feet={side:_step(table,s,t,st) for side,s in SIDES}
        plans.append((root,body,feet))
    fixed,targets=support_loads(plans+[plans[-1]],solve)
    for i,(_,_,feet) in enumerate(plans):
        t=i*T/n
        if t<.755 or t>3.551: targets[i]=(0.,0.,45.)
        elif t<1.10 or t>3.205:
            in_air=not any(f.contact for f in feet.values())
            targets[i]=(-9.81,0.,.45) if in_air else (0.,0.,19.)
    refine(plans,fps,False,2.4*st.tempo**2,dynamics=(fixed,targets))
    frames=[]
    for i,plan in enumerate(plans):
        f=solve(*plan)
        t=T*i/n
        w=smoother((t-.11)/.66)*(1.-smoother((t-3.18)/.94))
        for side,s in SIDES:
            values=[mix(a,b+.046*sin(t*tau/.7-.19*j)*s,w) for j,(a,b) in enumerate(zip(SHAPES['rest'],SHAPES['relaxed']))]
            curl_hand(f,side,values)
        frames.append(f)
    return Clip('AN_Burst','Antritt und Abbremsen',fps,False,frames,
                events=[dict(event='accelerate',time=.247*n/T/fps),dict(event='brake',time=2.90*n/T/fps)],
                metadata={'authored_fingers':True})
