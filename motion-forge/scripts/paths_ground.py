"""Support heights and swept foot clearances. Y is up, +90° yaw maps +Z to +X.

The public floor_height function deliberately needs only the Python standard
library. The same compact rectangle data can be used after retargeting.
"""
import math


def _box(box):
    x,y,z=box['center']
    w,d=box['size']
    angle=math.radians(box.get('yaw',0.))
    return x,y,z,w*.5,d*.5,math.cos(angle),math.sin(angle)


def floor_height(terrain,point):
    """Top of the highest support under a world-space XYZ point, in metres."""
    if not terrain:return 0.
    x,_,z=point
    result=terrain.get('base',0.)
    for box in terrain.get('boxes',()):
        u,y,v,a,b,c,s=_box(box)
        if y<=result:continue
        dx,dz=x-u,z-v
        if abs(c*dx-s*dz)<=a+1.e-7 and abs(s*dx+c*dz)<=b+1.e-7:
            result=y
    return result


def _clip(poly,axis,sign,edge):
    """Clip an affine sole panel against a vertical half-plane."""
    out=[]
    prev=poly[-1]
    d0=sign*prev[axis]-edge
    for point in poly:
        d1=sign*point[axis]-edge
        if (d0>0)!=(d1>0):
            u=d0/(d0-d1)
            out.append(tuple(a+(b-a)*u for a,b in zip(prev,point)))
        if d1<=0:out.append(point)
        prev,d0=point,d1
    return out


class Ground:
    """A height field with vertical risers, including rotated platforms."""
    def __init__(self,terrain):
        self.terrain=terrain
        self.base=terrain['base']
        self.boxes=[_box(b) for b in terrain['boxes']]

    def height(self,point):
        return floor_height(self.terrain,point)

    def highest_between(self,start,end):
        """Find narrow obstacles even if no sampled ankle centre is above one."""
        high=max(start[1],end[1])
        for x,y,z,w,d,c,s in self.boxes:
            if y<=high:continue
            x0,z0=start[0]-x,start[2]-z
            dx,dz=end[0]-start[0],end[2]-start[2]
            lo,hi=0.,1.
            for a,b,r in ((c*x0-s*z0,c*dx-s*dz,w+.038),
                          (s*x0+c*z0,s*dx+c*dz,d+.038)):
                if abs(b)<1.e-10:
                    if abs(a)>r:hi=-1.
                    continue
                u,v=(-r-a)/b,(r-a)/b
                lo,hi=max(lo,min(u,v)),min(hi,max(u,v))
            if lo<=hi:high=y
        return high

    def clearance(self,panels,margin=0.):
        """Return the largest required Y translation of any panel vertex.

        Checking only heel and toe centres misses collisions at the edge of a
        rotated tread. A linear panel's lowest overlap lies at a clipped vertex.
        """
        pts=[p for panel in panels for p in panel]
        low=min(p[1] for p in pts)
        correction=self.base-low
        if not self.boxes:return correction
        x0=min(p[0] for p in pts)
        x1=max(p[0] for p in pts)
        z0=min(p[2] for p in pts)
        z1=max(p[2] for p in pts)
        for x,y,z,w,d,c,s in self.boxes:
            if y-low<=correction:continue
            a,b=w+margin,d+margin
            ex,ez=abs(c)*a+abs(s)*b,abs(s)*a+abs(c)*b
            if x+ex<x0 or x-ex>x1 or z+ez<z0 or z-ez>z1:continue
            for panel in panels:
                poly=[(c*(u-x)-s*(v-z),h,s*(u-x)+c*(v-z)) for u,h,v in panel]
                for axis,sign,edge in ((0,1,a),(0,-1,a),(2,1,b),(2,-1,b)):
                    poly=_clip(poly,axis,sign,edge)
                    if not poly:break
                if poly:
                    correction=max(correction,y-min(p[1] for p in poly))
        return correction
