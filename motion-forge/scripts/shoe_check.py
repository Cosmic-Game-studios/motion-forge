#!/usr/bin/env python3
"""Measure Aero shoe triangles against the declared floor and stair geometry.

Usage: python -B shoe_check.py Motion.glb --substeps 4 --json Shoes.json
Requires NumPy. Reads only a matching Motion Forge GLB and its JSON.
"""
import argparse,json,math,sys
from pathlib import Path
try:
    import numpy as np
    from film.actor import Actor
except ImportError as err:
    if __name__!='__main__':raise
    sys.exit('Für die Schuhprüfung muss NumPy installiert sein. '+str(err))
from paths_ground import _clip
from hand_check import tree_order, _boxes, _pairs, _strict

class Shoes:
    def __init__(self,actor,side):
        v=actor.vertices[:actor.body_end].astype(float)
        j=v[:,6:10].astype(int)
        w=v[:,10:14]
        ids=[int(np.flatnonzero(actor.joints==actor.bones[side+k])[0]) for k in ('Foot','Toes')]
        shoe=np.any(((j==ids[0])|(j==ids[1]))&(w>0.),axis=1)
        tri=actor.triangles[:actor.body_indices].reshape(-1,3)
        tri=tri[shoe[tri].any(axis=1)]
        if len(tri)==0:raise ValueError('Keine Schuhflächen für '+side)
        idx,self.tris=np.unique(tri.reshape(-1),return_inverse=True)
        self.tris=self.tris.reshape(-1,3)
        self.count=len(idx)
        self.order=tree_order(v[idx,:3][self.tris])
        v,j,w=v[idx],j[idx],w[idx]
        self.parts=[]
        for bone in np.unique(j[w>0.]):
            rows,slots=np.nonzero((j==bone)&(w>0))
            h=np.column_stack((v[rows,:3],np.ones(len(rows))))
            self.parts.append((bone,rows,h*w[rows,slots,None]))

    def points(self,matrices,origin):
        data=np.zeros((self.count,3))
        for bone,indices,weighted in self.parts:
            data[indices]+=weighted@matrices[bone,:3].T
        return data+origin

    def surface(self,p):
        tri=p[self.tris]*1000.
        normals=np.cross(tri[:,1]-tri[:,0],tri[:,2]-tri[:,0])
        normals/=np.maximum(np.linalg.norm(normals,axis=1)[:,None],1.e-12)
        return tri,normals,_boxes(tri,self.order)

    def depth(self,p,boxes):
        """For a plane, vertex extrema are exact. Clip partial tread overlaps."""
        height=float(p[:,1].min())
        peak=-height
        if not boxes:return peak
        for x,y,z,a,b,c,s in boxes:
            if y-height<=peak:continue
            u,v=p[:,0]-x,p[:,2]-z
            r=c*u-s*v
            t=s*u+c*v
            if r.max()<-a or r.min()>a or t.max()<-b or t.min()>b:continue
            inside=(abs(r)<=a+1.e-9)&(abs(t)<=b+1.e-9)
            if inside.any():
                peak=max(peak,y-float(p[inside,1].min()))
                if inside.all() or y-height<=peak+1.e-10:continue
            # A sloping triangle may intersect a riser without a vertex inside.
            tri=self.tris
            mask=(p[:,1][tri].min(axis=1)<y-peak-1.e-9)
            for vec,limit in ((r,a),(t,b)):
                coords=vec[tri]
                mask&=(coords.max(axis=1)>=-limit)&(coords.min(axis=1)<=limit)
            for triangle in tri[mask]:
                poly=[(r[i],p[i,1],t[i]) for i in triangle]
                for axis,sgn,bound in ((0,1,a),(0,-1,a),(2,1,b),(2,-1,b)):
                    poly=_clip(poly,axis,sgn,bound)
                    if not poly:break
                if poly:peak=max(peak,y-min(q[1] for q in poly))
        return peak

def cross_count(shoes,points):
    left,right=points.values()
    for i in range(3):
        if left[:,i].min()>right[:,i].max() or right[:,i].min()>left[:,i].max():return 0
    x,nx,bx=shoes['Left'].surface(left)
    y,ny,by=shoes['Right'].surface(right)
    a,b=_pairs(bx,by)
    return len(_strict(x,nx,y,ny,a,b))

def audit(source,names=None,substeps=4,tolerance=1.):
    actor=Actor(source)
    if not actor.has_report: raise ValueError('Zum Prüfen wird der JSON-Bericht neben der GLB benötigt.')
    names=list(names or actor.clips)
    if not names or set(names)-set(actor.clips):raise ValueError('Clipnamen prüfen.')
    if substeps not in (1,2,4,8) or not math.isfinite(tolerance) or tolerance<0.:
        raise ValueError('Ungültige Prüfungseinstellungen.')
    shoes={s:Shoes(actor,s) for s in ('Left','Right')}
    out=[]
    for name in names:
        data=actor.details[name]
        terrain=data.get('terrain',{})
        boxes=[]
        for box in terrain.get('boxes',[]):
            x,y,z=box['center']
            theta=math.radians(box.get('yaw',0.))
            boxes.append((x,y-terrain.get('base',0.),z,box['size'][0]/2,box['size'][1]/2,math.cos(theta),math.sin(theta)))
        count=(len(actor.clips[name]['times'])-1)*substeps
        duration=actor.clips[name]['duration']
        peak=key=gap=(0.,0.,'')
        tracked=bad=worst=0
        when=None
        for i in range(count+1):
            t=duration*i/count
            matrices,_,origin=actor.pose(name,t,False)
            meshes={side:shoe.points(matrices,origin) for side,shoe in shoes.items()}
            hits=cross_count(shoes,meshes)
            bad+=int(hits>0)
            if hits>worst:worst,when=hits,t
            for side,shoe in shoes.items():
                mm=1000.*shoe.depth(meshes[side],boxes)
                rec=(mm,t,side)
                if mm>peak[0]:peak=rec
                if i%substeps==0 and mm>key[0]:key=rec
                if any(a-1.e-6<=t<=b+1.e-6 for a,b in data.get('contacts',{}).get(side.lower(),())):
                    tracked+=1
                    if -mm>gap[0]:gap=(-mm,t,side)
        def fmt(m):return dict(mm=round(m[0],6),time_s=round(m[1],6),side=m[2])
        ok=max(peak[0],gap[0])<=tolerance and not bad
        out.append(dict(name=name,samples=count+1,stance_samples=tracked,mesh_depth=fmt(peak),
                        key_depth=fmt(key),support_gap=fmt(gap),passed=ok,
                        between_shoes=dict(bad_samples=bad,max_pairs=worst,peak_time_s=when)))
        print(f'{name:24s} {count+1:6d}   {peak[0]:7.4f} mm   {gap[0]:7.4f} mm   '+('OK' if ok else 'PRÜFEN'),flush=True)
    return dict(source=Path(source).name,substeps=substeps,tolerance_mm=tolerance,
                geometry={k:dict(vertices=s.count,triangles=len(s.tris)) for k,s in shoes.items()},
                clips=out,passed=all(d['passed'] for d in out))

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source',type=Path)
    parser.add_argument('--clip',action='append')
    parser.add_argument('--substeps',choices=(1,2,4,8),type=int,default=4)
    parser.add_argument('--tolerance-mm',type=float,default=1.)
    parser.add_argument('--json',type=Path)
    args=parser.parse_args()
    try:
        if args.json and (args.json.suffix.lower()!='.json' or args.json.exists() or args.json.is_symlink()):
            raise ValueError('Neuen JSON-Dateinamen angeben.')
        print('Clip                     Posen       Tiefe        Abstand')
        data=audit(args.source,args.clip,args.substeps,args.tolerance_mm)
        if args.json:
            args.json.parent.mkdir(parents=True,exist_ok=True)
            with args.json.open('x',encoding='utf-8') as out:
                json.dump(data,out,allow_nan=False,indent=2,ensure_ascii=False)
        return 0 if data['passed'] else 1
    except (OSError,ValueError,TypeError,KeyError,IndexError) as err:
        parser.error(str(err))
if __name__=='__main__':sys.exit(main())
