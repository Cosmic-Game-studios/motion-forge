"""Spatiotemporal refinement of biped contact and recovery poses.

Sparse Gauss-Newton in the sagittal plane, without a numerical dependency.
Optimize pelvis and airborne ankle paths against trajectory, reach, knee and
acceleration costs. Supporting ankles are excluded from the variable set. The
3-D IK pass following this step enforces exact lengths and the bend plane.
"""
import math
from kinematics import SIDES, OFFSET, UPPER, LOWER, FLOOR, HEEL, BALL, TIP, rotate, euler

class System:
    """Normal equations with a sparse upper triangle and positive diagonal."""
    def __init__(self,size):
        self.b=[0.]*size
        self.rows=[{} for _ in range(size)]

    def term(self,value,grad,sigma):
        if not grad: return
        w=1/(sigma*sigma)
        for i,x in grad:
            row=self.rows[i]
            self.b[i]-=value*w*x
            for j,y in grad:
                if j>=i:
                    row[j]=row.get(j,0.)+w*x*y

    def step(self):
        b=self.b
        for i,row in enumerate(self.rows):
            pivot=row.pop(i)
            for j,x in row.items():
                f=x/pivot
                b[j]-=f*b[i]
                dest=self.rows[j]
                for k,v in row.items():
                    if k>=j:
                        dest[k]=dest.get(k,0.)-v*f
            row[i]=pivot
        for i in reversed(range(len(b))):
            row=self.rows[i]
            pivot=row.pop(i)
            b[i]=(b[i]-sum(v*b[j] for j,v in row.items()))/pivot
        return b

def refine(plans,fps,loop,pace=1.,iterations=6,walking=False,dynamics=None):
    """In-place optimization. plans is a list of (root, Body, feet) tuples."""
    rows=plans[:-1] if loop else plans
    N=len(rows)
    if N<5: return
    idx={}
    sigma=[]
    x=[]
    def variable(key,val,tolerance):
        idx[key]=len(x)
        x.append(val)
        sigma.append(tolerance)

    # Interleave samples from the beginning and the end. This keeps the normal
    # matrix banded even with cyclic differences across a seamless loop.
    order=sorted(range(N),key=lambda t:min(t,N-1-t)) if loop else range(N)
    for i in order:
        root,body,feet=rows[i]
        variable((i,'H',1),body.hip[1],.0035 if walking else .010)
        variable((i,'H',2),body.hip[2],.004 if walking else .009)
        for n,_ in SIDES:
            if not feet[n].contact:
                for k in (1,2): variable((i,n,k),feet[n].pos[k],.019)
    x0=x[:]
    limits={}
    offsets={}
    for i,(_,body,feet) in enumerate(rows):
        for n,_ in SIDES:
            offsets[i,n]=rotate(euler(*body.pelvis),OFFSET[n+'UpperLeg'])
            if feet[n].contact: continue
            f=feet[n]
            a,b=map(math.radians,(f.pitch,f.toe))
            needed=FLOOR*math.cos(a)+max(HEEL*math.sin(a),BALL*math.sin(a)+max(0.,(TIP-BALL)*math.sin(b)))
            margin=max(.0002,f.pos[1]-needed)
            lift=.018*margin/(.022+margin)
            if walking and loop:
                # Reserve sole clearance in passing even on shorter steps.
                lift=max(lift,0.012*max(0.,min(1.,f.pitch/9.,(46.-f.pitch)/14.)))
            limits[idx[i,n,1]]=max(needed+lift,f.surface)
    stride=rows[-1][0][2]-rows[0][0][2]+(rows[1][0][2]-rows[0][0][2]) if loop else 0
    link=UPPER*LOWER
    extended=walking and loop and rows[0][1].reach>.896
    guided=bool(loop and rows[0][1].reach>.896)
    kc=math.radians(8. if extended else 10. if guided else 15.)
    min_angle=.092 if extended else .152
    dc=math.sqrt(UPPER**2+LOWER**2+2*link*math.cos(kc))

    controlled=any(f.compliance for _,_,feet in rows for f in feet.values())
    for iteration in range(iterations+(7 if controlled else 0)):
        eq=System(len(x))
        for j,v in enumerate(x):
            eq.term(v-x0[j],[(j,1.)],sigma[j])
        channels={}
        limbs={}
        def observable(key,value,grad,tol,drift=0.):
            channels.setdefault((key,tol,drift),[]).append((value,grad))
        for i,(root,body,feet) in enumerate(rows):
            hy,hz=idx[i,'H',1],idx[i,'H',2]
            observable('hy',x[hy],[(hy,1.)],2.65)
            observable('hz',x[hz],[(hz,1.)],2.1,stride)
            if dynamics:
                fixed=dynamics[0][i]
                cy,cz=x[hy]+fixed[1],x[hz]+fixed[2]
                gy,gz={hy:1.},{hz:1.}
            for n,_ in SIDES:
                f=feet[n]
                sy,sz=idx.get((i,n,1)),idx.get((i,n,2))
                fy,fz=(x[sy],x[sz]) if sy is not None else f.pos[1:]
                if sy is not None and fy<limits[sy]:
                    eq.term(fy-limits[sy],[(sy,1.)],.00065)
                observable(n+'y',fy,[] if sy is None else [(sy,1.)],32.)
                observable(n+'z',fz,[] if sz is None else [(sz,1.)],36.,stride)
                ox,oy,oz=offsets[i,n]
                dx=body.hip[0]+ox-f.pos[0]
                dy=x[hy]+oy-fy
                dz=x[hz]+oz-fz
                d=math.sqrt(dx*dx+dy*dy+dz*dz)
                # Linear continuation, not a hard clamp, gives the optimizer a
                # useful gradient even if the draft leg exceeds its reach.
                if d>=dc:
                    dk=-dc/(link*math.sin(kc))
                    knee=kc+dk*(d-dc)
                else:
                    knee=math.acos(max(-.999999,(d*d-UPPER**2-LOWER**2)/(2*link)))
                    dk=-d/(link*math.sin(knee))
                vec=[(hy,1.,0.),(hz,0.,1.)]
                if sy is not None: vec.extend([(sy,-1.,0.),(sz,0.,-1.)])
                head=math.atan2(-dz,dy)
                gk=[(j,(dy*a+dz*b)*dk/d) for j,a,b in vec]
                if guided:
                    margin=.89575 if extended else .89295
                    if d>margin:
                        eq.term(d-margin,[(j,(dy*a+dz*b)/d) for j,a,b in vec],.00012)
                if f.compliance:
                    preferred,tolerance=f.compliance
                    eq.term(knee-preferred,gk,tolerance)
                gh=[(j,(dz*a-dy*b)/(dy*dy+dz*dz)) for j,a,b in vec]
                if f.recovery:
                    preferred,tolerance=f.recovery
                    eq.term(head+.5*knee-preferred,[(j,m+.5*p) for (j,m),(_,p) in zip(gh,gk)],tolerance)
                if dynamics:
                    # Approximate sagittal knee position and differentiate the
                    # corresponding center of mass alongside the IK residuals.
                    beta=head+.5*knee
                    if f.contact:
                        limbs[i,n]=(beta,head-.5*knee,gh,gk,f)
                    dy_k=.08345*UPPER*math.sin(beta)
                    dz_k=.08345*UPPER*math.cos(beta)
                    cy+=.08345*oy-dz_k+.0373*(oy-dy)
                    cz+=.08345*oz+dy_k+.0373*(oz-dz)
                    for (j,a,b),(_,p),(_,q) in zip(vec,gh,gk):
                        gy[j]=gy.get(j,0.)+dy_k*(p+.5*q)-.0373*a
                        gz[j]=gz.get(j,0.)+dz_k*(p+.5*q)-.0373*b
                observable(n+'k',knee,gk,43.)
                observable(n+'h',head,gh,20.)
                # Residual heel-to-shank angle in local space.
                ankle=math.radians(f.pitch)+head-.5*knee
                ga=[(j,u-.5*v) for ((j,u),(_,v)) in zip(gh,gk)]
                observable(n+'a',ankle,ga,80.)
                # Keep the trailing heel clear of the thigh on deep recoveries.
                if dynamics and sy is not None and knee>2.37:
                    eq.term(knee-2.37,gk,.014)
                if knee<min_angle: eq.term(knee-min_angle,gk,.018)
                if ankle<-.51: eq.term(ankle+.51,ga,.048)
                if ankle>.42: eq.term(ankle-.42,ga,.07)
            if dynamics:
                observable('com_y',cy,list(gy.items()),1.)
                observable('com_z',cz,list(gz.items()),1.,stride)
        # A rotating segment follows an arc between FK keys. Penalize the
        # vertical midpoint sag of an interpolated leg in stance.
        for (i,n),(a,b,gh,gk,f) in limbs.items():
            if not loop and i==N-1:continue
            pair=limbs.get(((i+1)%N,n))
            if not pair:continue
            u,v,gp,gq,h=pair
            w,r=UPPER*math.cos(.5*(a+u)),LOWER*math.cos(.5*(b+v))
            pitch=math.radians(.5*(f.pitch+h.pitch))
            tip=math.radians(.5*(f.toe+h.toe))
            sole=FLOOR*math.cos(pitch)+(BALL if pitch>0 else HEEL)*math.sin(pitch)
            foot=sole*math.radians(f.pitch-h.pitch)**2
            foot+=(TIP-BALL)*max(0.,math.sin(tip))*math.radians(f.toe-h.toe)**2
            loss=w*(u-a)**2+r*(v-b)**2+foot-(63. if guided else 75.)/fps**2
            if loss<=0: continue
            t,s=2*w*(u-a),2*r*(v-b)
            grad=[(j,k*((t+s)*m+.5*(t-s)*p)) for k,gh0,gk0 in
                  ((-1,gh,gk),(1,gp,gq)) for (j,m),(_,p) in zip(gh0,gk0)]
            eq.term(loss,grad,.55/fps**2)
        for (channel,tol,drift),seq in channels.items():
            s=tol*pace/(fps*fps)
            for i in range(0 if loop else 1,N if loop else N-1):
                (a,g1),(b,g2),(c,g3)=seq[i-1],seq[i],seq[(i+1)%N]
                if not(g1 or g2 or g3): continue
                r=a-2*b+c+(-drift if i==0 else drift if i==N-1 else 0.)
                if channel in ('com_y','com_z'):
                    ay,az,tolerance=dynamics[1][i]
                    r-=(ay if channel=='com_y' else az)/(fps*fps)
                    s=tolerance/(fps*fps)
                eq.term(r,g1+[(k,-2*v) for k,v in g2]+g3,s)
                if channel in ('hy','hz') and (loop or i<N-2):
                    d,g4=seq[(i+2)%N]
                    r=d-3*c+3*b-a+drift*(int(i>=N-2)-3*int(i==N-1)+int(i==0))
                    eq.term(r,[(k,-v) for k,v in g1]+[(k,3*v) for k,v in g2]
                            +[(k,-3*v) for k,v in g3]+g4,s*22.*math.sqrt(pace)/fps)
        change=eq.step()
        factor=min(.8,.020/max(1e-8,max(map(abs,change)))) if controlled else .8
        for j,d in enumerate(change): x[j]+=factor*d
        if max(map(abs,change))<.000015: break
    for i,(_,body,feet) in enumerate(rows):
        body.hip=(body.hip[0],x[idx[i,'H',1]],x[idx[i,'H',2]])
        for n,_ in SIDES:
            f=feet[n]
            if f.contact: continue
            sy,sz=idx[i,n,1],idx[i,n,2]
            f.pos=(f.pos[0],max(limits[sy],x[sy]),x[sz])
    if loop:
        _,a,fa=plans[0]
        _,b,fb=plans[-1]
        b.hip=(a.hip[0],a.hip[1],a.hip[2]+stride)
        for n,_ in SIDES:
            x1,y1,z1=fa[n].pos
            fb[n].pos=(x1,y1,z1+stride)
