"""Segment-weighted center of mass and smooth support impulses for running."""
from kinematics import SIDES, lerp, rotate, add, mul, sub
import math

def mass_center(sample):
    """Approximate inertial center from a fixed game-rig mass distribution."""
    p,q=sample.fk()
    c=add(mul(lerp(p['Hips'],p['Neck'],.475),.433),
          mul(add(p['Head'],rotate(q['Head'],(0.,.094,.018))),.081))
    for n,_ in SIDES:
        for a,b,w in [('UpperLeg','LowerLeg',.125),('LowerLeg','Foot',.05),
                      ('Foot','Toes',.015),('UpperArm','LowerArm',.031),('LowerArm','Hand',.022)]:
            c=add(c,mul(lerp(p[n+a],p[n+b],.446),w))
    return c

def support_loads(plans,solve):
    # The upper-body pose is fixed during leg refinement. Subtract the dynamic
    # knee and ankle terms to get its constant contribution in pelvis space.
    fixed=[]
    for plan in plans[:-1]:
        frame=solve(*plan)
        p,_=frame.fk()
        c=sub(mass_center(frame),p['Hips'])
        for n,_ in SIDES:
            c=sub(c,mul(sub(p[n+'LowerLeg'],p['Hips']),.08345))
            c=sub(c,mul(sub(p[n+'Foot'],p['Hips']),.0373))
        fixed.append(c)
    N=len(fixed)
    support=[any(f.contact for f in feet.values()) for root,body,feet in plans[:-1]]
    if not any(support) or all(support): return None
    target=[(-9.81,0.,.50)]*N
    for start in range(N):
        if not support[start] or support[start-1]: continue
        end=start
        while support[end%N]: end+=1
        finish=end
        while not support[finish%N]: finish+=1
        n=end-start
        # The integral of the vertical strike pulse supports a full step.
        # Sum of sin(pi * (j+.5)/n), j=0..n-1, equals 1/sin(pi/(2*n)).
        # Its integral over support must balance gravity over the entire step.
        k=(finish-start)*math.sin(.5*math.pi/n)
        for i in range(n):
            u=(i+.5)/n
            # Keep the first and last light contact close to free fall.
            ay=9.81*(k*math.sin(math.pi*u)-1.)
            target[(start+i)%N]=(ay,-2.55*math.sin(math.tau*u),1.5 if ay<0. else 3.)
    return fixed,target
