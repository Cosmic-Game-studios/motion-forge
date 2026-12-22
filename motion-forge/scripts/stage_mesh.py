"""Static step surfaces for the offline viewer and the film renderer."""
from math import sin,cos,radians,isfinite

def build(terrain):
    base=terrain.get('base',0.)
    materials=[dict(color=c,roughness=r,metallic=m) for c,r,m in [
        ('#526875',.63,.18),('#263d4a',.56,.20),('#a2e3d8',.43,.25),('#172c36',.62,.08)]]
    parts=[dict(material=i,positions=[],normals=[],triangles=[]) for i in range(len(materials))]
    for box in terrain.get('boxes',[]):
        x,y,z=box['center']
        w,d=box['size']
        yaw=radians(box.get('yaw',0.))
        if not all(map(isfinite,(x,y,z,w,d,yaw,base))) or w<=0. or d<=0. or y<base:
            raise ValueError('Ungültige Stufengeometrie.')
        if y==base:continue
        a,b=w/2,d/2
        c,s=cos(yaw),sin(yaw)
        h=y-base
        def quad(material,n,*points):
            part=parts[material]
            i=len(part['positions'])
            part['positions'].extend((x+c*u+s*v,t,z-s*u+c*v) for u,t,v in points)
            nx,ny,nz=n
            part['normals'].extend([(c*nx+s*nz,ny,-s*nx+c*nz)]*4)
            part['triangles'].extend([(i,i+1,i+2),(i,i+2,i+3)])
        quad(0,(0,1,0),(-a,h,-b),(-a,h,b),(a,h,b),(a,h,-b))
        lip=min(h*.15,.021)
        for t0,t1,m in [(0,h-lip,1),(h-lip,h,3)]:
            quad(m,(0,0,-1),(-a,t0,-b),(-a,t1,-b),(a,t1,-b),(a,t0,-b))
            quad(m,(0,0,1),(a,t0,b),(a,t1,b),(-a,t1,b),(-a,t0,b))
            quad(m,(1,0,0),(a,t0,-b),(a,t1,-b),(a,t1,b),(a,t0,b))
            quad(m,(-1,0,0),(-a,t0,b),(-a,t1,b),(-a,t1,-b),(-a,t0,-b))
        # A flush contrast stripe locates the edge without extending the collision box.
        t=h+.00014
        r=min(.018,.075*d)
        quad(2,(0,1,0),(-a,t,-b+r),(-a,t,-b+1.55*r),(a,t,-b+1.55*r),(a,t,-b+r))
    return materials,parts
