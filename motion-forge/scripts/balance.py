"""Post-IK centre-of-mass reconciliation for cyclic locomotion.

The initial trajectory solver uses a planar approximation. This pass accounts
for the actual bend plane and three-dimensional upper-body inertia. Only the
pelvis is varied. Ground anchors, ankle roll and the game root remain fixed.
"""
import math
from gravity import mass_center
from kinematics import SIDES, OFFSET, UPPER, LOWER, euler, rotate, ry, Z, add, sub, mul, dot, length, unit, mix
from polish import System

def _leg_terms(plan):
    root,body,feet=plan
    basis=euler(*body.pelvis)
    return [(rotate(basis,OFFSET[n+'UpperLeg']),feet[n].pos,
            rotate(ry(mix(feet[n].yaw,body.heading,.37)+s*1.1+body.knee_track),Z))
            for n,s in SIDES]

def _leg_mass(hip,legs):
    # The knee carries 0.125 * .446 + .05 * .554 of total body mass.
    # Ankle/foot position is constant throughout the correction.
    center=mul(hip,1.-2.*(.08345+.0373))
    for offset,foot,pole in legs:
        start=add(hip,offset)
        axis=sub(foot,start)
        d=length(axis)
        along=mul(axis,1./d)
        forward=unit(sub(pole,mul(along,dot(along,pole))))
        a=(UPPER**2-LOWER**2+d*d)/(2.*d)
        b=math.sqrt(max(0.,UPPER**2-a*a))
        knee=add(add(start,mul(along,a)),mul(forward,b))
        center=add(center,mul(knee,.08345))
    return center

def reconcile(plans,solve,hz,dynamics):
    rows=plans[:-1]
    count=len(rows)
    if count<8:return
    # Fold time round the cycle seam to keep the normal equations banded.
    order=sorted(range(count),key=lambda j:min(j,count-1-j))
    block={j:3*i for i,j in enumerate(order)}
    legs=[_leg_terms(p) for p in rows]
    frozen=[]
    initial=[]
    for i,plan in enumerate(rows):
        root,body,_=plan
        pose=solve(*plan)
        # Reconstruct the realised hip first, including any reach correction.
        body.hip=add(root,pose.hips)
        initial.append(body.hip)
        frozen.append(sub(sub(mass_center(pose),root),_leg_mass(body.hip,legs[i])))
    running=dynamics is not None
    h=1.e-6
    for _ in range(4):
        eq=System(3*count)
        centers=[]
        for i,(root,body,feet) in enumerate(rows):
            base=block[i]
            hip=body.hip
            p=_leg_mass(hip,legs[i])
            jac=[]
            for j in range(3):
                delta=tuple(h if a==j else 0. for a in range(3))
                jac.append(mul(sub(_leg_mass(add(hip,delta),legs[i]),p),1./h))
                sigma=(.0015,.0020,.0020)[j] if running else (.0008,.0008,.0011)[j]
                eq.term(hip[j]-initial[i][j],[(base+j,1.)],sigma)
            centers.append((add(p,frozen[i]),jac))
            for offset,foot,pole in legs[i]:
                vec=sub(add(hip,offset),foot)
                d=length(vec)
                margin=.8936 if running else .89543
                if d>margin:
                    eq.term(d-margin,[(base+j,vec[j]/d) for j in range(3)],.00008)
        for i in range(count):
            if running:
                ay,az,tol=dynamics[1][i]
                flight=tol<.75
                target=(0.,ay,az)
                sigma=(.18,.085,.12) if flight else (2.1,3.8,2.4)
            else:
                target=(0.,0.,0.)
                sigma=(1.9,2.0,1.35)
            for k in range(3):
                value=-target[k]/(hz*hz)
                grad=[]
                for j,a in (((i-1)%count,1.),(i,-2.),((i+1)%count,1.)):
                    c,g=centers[j]
                    value+=a*c[k]
                    grad.extend((block[j]+q,a*g[q][k]) for q in range(3))
                eq.term(value,grad,sigma[k]/(hz*hz))
        step=eq.step()
        for i,(root,body,feet) in enumerate(rows):
            j=block[i]
            body.hip=add(body.hip,tuple(step[j:j+3]))
        if max(map(abs,step))<.000003:break
    plans[-1][1].hip=add(plans[-1][0],sub(rows[0][1].hip,rows[0][0]))
