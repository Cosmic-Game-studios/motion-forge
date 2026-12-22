"""Velocity-dependent support, elastic recovery and landing geometry.

All parameters are procedural design choices in rig space. No captured joint
samples, motion clips, network calls or reference tables are used here.
"""
import math
from math import sin, cos, radians
from dataclasses import replace
from kinematics import clamp, mix, smoother, ease, UPPER, LOWER, FLOOR, BALL, HEEL

# Conservative envelope of the toe bumper, not just its last flat marker.
# Stations describe forward distance, underside and upper in millimetres.
_NOSE=((147,0,70),(195,0,58),(197,.6,57),(199,1.5,56),(202,3.,55),
       (207,5.6,53),(213,8.8,50),(218,11.6,47),(222,13.6,44),(224,15,40))

def shoe_floor(foot):
    """Minimum ankle height over a plane for the rolled and banked Aero shoe."""
    a,b,r=map(radians,(foot.pitch,foot.toe,foot.bank))
    ca,sa,cb,sb,cr,sr=cos(a),sin(a),cos(b),sin(b),cos(r),abs(sin(r))
    # Bound horizontal distance from the local centreline, including the
    # asymmetric overhang at the outer edge. Yaw does not change height.
    heel=FLOOR*ca*cr+HEEL*sa+.051*sr*abs(ca)
    ball=FLOOR*ca*cr+BALL*sa
    extra=max((z*.001-BALL)*sb-(lo if cb>=0. else hi)*.001*cb*cr for z,lo,hi in _NOSE)
    return max(heel,ball+extra+.062*sr*abs(cb))

def load_target(g,phase,v):
    """Preferred bend of the load-bearing leg in radians, with compliant transitions."""
    p=phase%1.
    if g.key=='walk':
        drive=clamp((v-1.35)/.5,-1.,1.)
        bend=4.3+(11.4+5.3*drive)*sin(math.pi*clamp((p-.022)/.246))**2
        bend+=29.*ease((p-(g.stance-.127))/.142)
        if p<=g.stance: return radians(bend),radians(2.2+3.1*ease((p-.36)/.12))
        u=(p-g.stance)/(1.-g.stance)
        if u>.675:
            w=ease((u-.675)/.24)
            return radians(4.3+40.*(1.-ease((u-.659)/.286))),radians(2.65)/max(w,.01)
    if g.key in ('run','sprint'):
        start=12.8+1.6*clamp(v-3.5,-1.,2.)
        if p<=g.stance:
            u=p/g.stance
            pulse=sin(math.pi*(u+(.025-.015*clamp(v-3.5,-1.,1.5))*sin(math.pi*u)))**2
            return radians(mix(start,14.,u)+(44.-start)*pulse),radians(1.4+1.25*ease(u/.32))
        # Recover by folding the knee, then brake the shin in terminal swing.
        # Timing follows support length. Peak folding scales with effort.
        speed=clamp(v-3.5,-1.5,1.825)
        crest=.677-.007*speed
        tuck=105.+15.*speed
        release=.28+.30*g.stance
        if p<crest:
            bend=mix(14.,tuck,ease((p-release)/(crest-release)))
        else:
            bend=mix(tuck,start,ease((p-crest)/(.979-crest)))
        return radians(bend),radians(3.45)
    return None

def recovery(g,phase,v):
    """Prefer a passive extension followed by a smooth thigh drive and braking."""
    p=phase%1.
    if g.key in ('run','sprint') and p>g.stance:
        speed=clamp(v-3.5,-1.5,2.)
        tail=-14.8-2.4*speed
        top=45.+7.*speed
        launch=.288+.36*g.stance
        if p<.846:
            femur=mix(tail,top,smoother((p-launch)/(.846-launch)))
        else:
            femur=mix(top,26.+3.4*speed,ease((p-.846)/.154))
        return radians(femur),radians(4.0)
    return None

def profile(g,style,hz,frames):
    """Preserve the planted distance, not just a fixed percentage of a stride."""
    d=g.distance*style.stride
    v=d*hz/frames
    if g.key=='walk':
        drive=clamp((v-1.35)/.50,-1.,1.)
        width=clamp(d/1.445,.80,1.10)
        stance=.610-.029*drive
        # A longer forward step consumes some of the pelvis' vertical reach.
        reach=.078*(1.-width)
        heights=((0,.946+reach),(.061,.938+reach),(.143,.952+.42*reach),
                 (.270,.978),(.342,.975),(.45,.952+.72*reach),(.5,.946+reach))
        # Heel release, the free pendulum, then braking into heel strike.
        swing=((.115,-.393,.231,66.),(.26,-.349,.274,63.),(.415,-.224,.242,45.),
               (.575,-.020,.164,22.),(.727,.161,.112,3.8),
               (.866,.292,.121,-14.5),(.946,.335,.119,-21.))
        return replace(g,stance=stance,heel=-18.1-2.0*drive,lead=.243-.003*drive,
                       flat=.094-.009*drive,lift=.383-.003*drive,push=51.+1.6*drive,push_rate=554.+24.*drive,
                       heights=heights,swing=swing,
                       arm=(26.+5.*drive,-10.-4.7*drive,12.-.8*drive,34.+5.*drive),
                       twist=5.9+1.5*drive,lean=3.45+1.20*drive,
                       tilt=3.25+.3*drive,sway=.019-.003*drive)
    if g.key not in ('run','sprint'):return g
    # Shorter steps provide less leverage. Lengthen support through jogging
    # and move the strike towards the forefoot as the character accelerates.
    speed=clamp(v-3.5,-1.45,3.1)
    power=clamp((v-4.05)/1.95)
    speed_gain=clamp(.65*speed+.35*(d-2.33)/.55,-1.27,1.80)
    travel=.813+.063*math.tanh(2.4*(d-2.33))-.008*speed
    stance=clamp(travel/d,.202,.438)
    land=.368+.098*min(0.,d-2.33)+.023*math.tanh(2.7*max(0.,d-2.33))-.035*power
    heel=-17.5-.48*speed+20.5*power**2
    toe=43.+1.5*speed
    lift=stance*(.426+.089*clamp(speed))
    dip=.910-.001*speed
    high=.986+.003*speed
    contact=.940-.012*speed-.009*power
    heights=((0.,contact),(.195*stance,.927-.008*speed),(.43*stance,dip),
             (.62*stance,dip+.007),(.88*stance,.960),((stance+.5)*.49,high),(.5,contact))
    # Recovery is determined by the length of the two links and by the
    # delayed heel return. Angles below describe the *world* thigh.
    def knee_to_foot(u,h,femur,fold,pitch):
        femur=radians(femur)
        shin=femur-radians(fold)
        x=UPPER*sin(femur)+LOWER*sin(shin)
        y=h-UPPER*cos(femur)-LOWER*cos(shin)
        u+=.87*(.358-stance)*sin(math.pi*u)
        return u,x*g.distance/d,y,pitch
    s=speed_gain
    swing=(knee_to_foot(.081,high,-14.5-2.*s,20.+2.*s,58.+4.*s),
           knee_to_foot(.196,contact+.005,-9.6-1.6*s,41.+5.5*s,75.+10.*s),
           knee_to_foot(.337,.898,-2.-s,83.+13.*s,98.+17.*s),
           knee_to_foot(.478,.889,19.+2.9*s,107.+15.*s,92.+16.*s),
           knee_to_foot(.622,.921,39.+6.*s,94.+12.*s,57.+8.*s),
           knee_to_foot(.754,.964,47.+7.*s,64.+6.*s,17.+1.5*s),
           knee_to_foot(.875,high-.006,41.+4.5*s,30.+5.*s,-16.+4.*power),
           knee_to_foot(.94,high-.012,34.+3.6*s,17.+3.*s,heel-2.))
    return replace(g,stance=stance,lead=land/d,heel=heel,
                   flat=stance*.269,lift=lift,push=toe,push_rate=341.+38.*speed,
                   heights=heights,swing=swing,
                   lean=8.1+2.35*speed,twist=7.7+1.2*speed,
                   sway=.014-.0019*speed,arm=(46.+8.*speed,-16.5-6.2*speed,73.+3.*speed,100.+6.2*speed))
