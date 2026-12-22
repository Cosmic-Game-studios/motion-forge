"""Right handed, Y up, +Z forward. Quaternions are always (x,y,z,w).

All joint bind frames use the same axes. A pose is authored as absolute joint
orientations, then converted to local channels once. The validator follows the
opposite path from exported channels and never reuses IK goals as measurements.
"""
import math
from dataclasses import dataclass, field
from hand_bind import HAND_JOINTS, TIPS

ZERO = (0.,0.,0.)
I = (0.,0.,0.,1.)
X,Y,Z = (1.,0.,0.), (0.,1.,0.), (0.,0.,1.)
SIDES = (('Left',1),('Right',-1))
UPPER, LOWER, HEEL, BALL, TIP, FLOOR = .453, .444, -.072, .147, .195, .086

def add(a,b):
    return (a[0]+b[0], a[1]+b[1], a[2]+b[2])

def sub(a,b):
    return (a[0]-b[0], a[1]-b[1], a[2]-b[2])

def mul(a,x):
    return (a[0]*x, a[1]*x, a[2]*x)

def dot(a,b):
    return a[0]*b[0]+a[1]*b[1]+a[2]*b[2]

def cross(a,b):
    return (a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0])

def length(a):
    return math.sqrt(dot(a,a))

def unit(a):
    return mul(a,1/max(length(a),1.e-12))

def mix(a,b,x):
    return a+(b-a)*x

def lerp(a,b,x):
    return add(a,mul(sub(b,a),x))

def clamp(x,a=0.,b=1.):
    return max(a,min(b,x))

def ease(x):
    x=clamp(x)
    return x*x*(3-2*x)

def smoother(x):
    x=clamp(x)
    return clamp(x*x*x*(10+x*(6*x-15)))

def qmul(a,b):
    x,y,z,w=a
    r,s,t,u=b
    return (w*r+x*u+y*t-z*s, w*s+y*u+z*r-x*t, w*t+z*u+x*s-y*r, w*u-x*r-y*s-z*t)

def cat(*qs):
    q=I
    for r in qs:
        q=qmul(q,r)
    return q

def inv(q):
    return (-q[0],-q[1],-q[2],q[3])

def qdot(a,b):
    return dot(a,b)+a[3]*b[3]

def normalized(q):
    m=1/math.sqrt(qdot(q,q))
    return tuple(c*m for c in q)

def rotate(q,v):
    t=mul(cross(q,v),2.)
    return add(v,add(mul(t,q[3]),cross(q,t)))

def slerp(a,b,t):
    cos=qdot(a,b)
    if cos<0:
        b=tuple(-v for v in b)
        cos=-cos
    if cos>.9995:
        return normalized(tuple(mix(x,y,t) for x,y in zip(a,b)))
    k=math.acos(min(1.,cos))
    i=math.sin((1-t)*k)/math.sin(k)
    j=math.sin(t*k)/math.sin(k)
    return tuple(x*i+y*j for x,y in zip(a,b))

def rx(degrees):
    a=math.radians(degrees)*.5
    return (math.sin(a),0.,0.,math.cos(a))

def ry(degrees):
    a=math.radians(degrees)*.5
    return (0.,math.sin(a),0.,math.cos(a))

def rz(degrees):
    a=math.radians(degrees)*.5
    return (0.,0.,math.sin(a),math.cos(a))

def euler(y=0.,x=0.,z=0.):
    return cat(ry(y),rx(x),rz(z))

def herm(a,b,d0,d1,x):
    """Cubic Hermite interpolation; tangents use units per interval."""
    return a+(b-a)*x*x*(3.-2.*x)+x*(1.-x)*((1.-x)*d0-x*d1)

def curve(keys,t,periodic=False):
    """Shape-preserving cubic key curve with optional explicit slope in units/time."""
    lo,hi=keys[0][0],keys[-1][0]
    if hi==lo: return keys[0][1]
    if periodic:
        t=lo+(t-lo)%(hi-lo)
    if t<=lo: return keys[0][1]
    if t>=hi: return keys[-1][1]
    def slope(a,b):
        return (b[1]-a[1])/(b[0]-a[0])
    def deriv(i):
        if len(keys[i])>2: return keys[i][2]
        if i==0 or i==len(keys)-1:
            if not periodic: return 0.
            l,r=slope(keys[-2],keys[-1]),slope(keys[0],keys[1])
        else:
            l,r=slope(keys[i-1],keys[i]),slope(keys[i],keys[i+1])
        return 2*l*r/(l+r) if l*r>0 else 0.
    for i in range(len(keys)-1):
        a,b=keys[i],keys[i+1]
        if t<=b[0]:
            h=b[0]-a[0]
            return herm(a[1],b[1],deriv(i)*h,deriv(i+1)*h,(t-a[0])/h)

PARENT={}
BIND={}
OFFSET={}

def bone(name,parent,p):
    PARENT[name]=parent
    BIND[name]=p
    OFFSET[name]=sub(p,BIND[parent]) if parent else p

bone('Root',None,ZERO)
bone('Hips','Root',(0.,.983,0.))
bone('Spine','Hips',(0.,1.083,0.))
bone('Chest','Spine',(0.,1.245,0.))
bone('UpperChest','Chest',(0.,1.398,0.))
bone('Neck','UpperChest',(0.,1.521,0.))
bone('Head','Neck',(0.,1.607,.012))
for side,s in SIDES:
    bone(side+'Shoulder','UpperChest',(.038*s,1.440,0.))
    bone(side+'UpperArm',side+'Shoulder',(.199*s,1.451,0.))
    bone(side+'LowerArm',side+'UpperArm',(.199*s,1.156,0.))
    bone(side+'Hand',side+'LowerArm',(.199*s,.896,0.))
    bone(side+'UpperLeg','Hips',(.094*s,.983,0.))
    bone(side+'LowerLeg',side+'UpperLeg',(.094*s,.530,0.))
    bone(side+'Foot',side+'LowerLeg',(.094*s,.086,0.))
    bone(side+'Toes',side+'Foot',(.094*s,0.,BALL))
BODY_JOINTS=list(PARENT)
for name,parent,p in HAND_JOINTS:
    bone(name,parent,p)
JOINTS=list(PARENT)

@dataclass
class Sample:
    root: tuple
    hips: tuple
    rotations: dict
    # For each side, geometry markers that must be stationary in world space.
    contacts: dict = field(default_factory=dict)
    travel: tuple = ZERO

    def fk(self):
        p,q={},{}
        for n,parent in PARENT.items():
            if parent:
                v=self.hips if n=='Hips' else OFFSET[n]
                p[n]=add(p[parent],rotate(q[parent],v))
                q[n]=qmul(q[parent],self.rotations[n])
            else:
                p[n]=self.root
                q[n]=self.rotations[n]
        return p,q

def make_sample(root,hip,world,contacts):
    local={n:(normalized(qmul(inv(world[p]),world[n])) if p else world[n])
           if n in world else I for n,p in PARENT.items()}
    return Sample(root,rotate(inv(world['Root']),sub(hip,root)),local,contacts,root)

@dataclass
class Clip:
    name:str
    label:str
    fps:int
    loop:bool
    frames:list
    in_place:bool=False
    events:list=field(default_factory=list)
    metadata:dict=field(default_factory=dict)

    @property
    def duration(self):
        return (len(self.frames)-1)/self.fps

    def immobilize(self):
        for fr in self.frames:
            fr.root=ZERO
        self.in_place=True

def orientation(direction,pole):
    """Map bind -Y onto the bone and +X onto the knee's flexion axis."""
    y=mul(unit(direction),-1)
    x=unit(cross(y,pole))
    z=cross(x,y)
    # Robust orthonormal basis -> quaternion even on a 180 degree turn.
    a,b,c=x[0],y[1],z[2]
    if a+b+c>0.:
        q=(y[2]-z[1],z[0]-x[2],x[1]-y[0],1.+a+b+c)
    elif a>=max(b,c):
        q=(1.+a-b-c,x[1]+y[0],x[2]+z[0],y[2]-z[1])
    elif b>=c:
        q=(x[1]+y[0],1.-a+b-c,y[2]+z[1],z[0]-x[2])
    else:
        q=(x[2]+z[0],y[2]+z[1],1.-a-b+c,x[1]-y[0])
    return normalized(q)

def solve_leg(hip,target,pole):
    axis=sub(target,hip)
    d=length(axis)
    if d>UPPER+LOWER+1e-6 or d<abs(UPPER-LOWER)+1e-6:
        raise ValueError(f'Unreachable ankle {target} from hip {hip}, distance {d:.5f} m')
    u=unit(axis)
    f=unit(sub(pole,mul(u,dot(u,pole))))
    a=(UPPER**2-LOWER**2+d*d)/(2*d)
    b=math.sqrt(max(0.,UPPER**2-a*a))
    thigh=add(mul(u,a),mul(f,b))
    return orientation(thigh,f),orientation(sub(axis,thigh),f)
