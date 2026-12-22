"""Local GPU preview. Off-screen, no window, network or browser required."""
from dataclasses import dataclass
import math
import sys
import numpy as np

import moderngl as gl
import shaders

def unit(v):
    a=np.asarray(v,dtype='f8')
    return a/np.linalg.norm(a)

def as_matrix(m):
    return np.ascontiguousarray(m.T,dtype='f4').tobytes()

def view_axes(behind):
    right=unit(np.cross([0,1,0],behind))
    up=np.cross(behind,right)
    return np.array([right,up,behind])

@dataclass
class Camera:
    angle: float = -38.
    tilt: float = 6.
    height: float = 2.15
    target: float = .905
    x: float = 0.
    z: float = 0.
    lens: float = 60.
    lead: float = 0.

    def matrices(self,aspect,jitter,lens_offset=None):
        a,b=math.radians(self.angle),math.radians(self.tilt)
        behind=np.array([math.cos(b)*math.sin(a),math.sin(b),math.cos(b)*math.cos(a)])
        basis=view_axes(behind)
        tx=18/self.lens
        ty=tx/aspect
        radius=self.height/(2.*ty)
        center=np.array([self.x,self.target,self.z])+basis[0]*self.lead
        eye=center+behind*radius
        if lens_offset is not None:
            eye += basis[0]*lens_offset[0]+basis[1]*lens_offset[1]
        view=np.eye(4)
        view[:3,:3]=basis
        view[:3,3]=-basis@eye
        near,far=max(.06,radius-3.0),radius+4.5
        A=far/(far-near)
        B=-near*A
        proj=np.array([[1./tx,0.,-jitter[0],0.],[0.,1./ty,-jitter[1],0.],
                       [0.,0.,1.-2.*A,2.*B],[0.,0.,-1.,0.]])
        return proj@view,basis,eye,(tx,ty),(A,B)

def ortho(light,extent=3.0):
    axes=view_axes(light)
    vp=np.eye(4)
    vp[:3,:3]=axes
    vp[:3,3]=-axes@np.array([0.,.98,0.])
    vp[:3]*=np.array([2./extent,2./extent,-2./4.2])[:,None]
    return vp

def offscreen_context():
    backends = [{}, {"backend": "egl"}] if sys.platform.startswith("linux") else [{}]
    errors = []
    for opts in backends:
        try:
            return gl.create_standalone_context(require=330, **opts)
        except Exception as exc:
            errors.append(str(exc))
    raise RuntimeError("Kein OpenGL-3.3-Kontext verfügbar. " + " / ".join(errors))


class Studio:
    """Render the skinned mesh, shadow and contact passes into one RGB frame."""

    def __init__(self,actor,size,ss=2,track=True,context=None,action=False):
        self.ctx = ctx = context or offscreen_context()
        self.actor=actor
        self.action=action
        self.size=tuple(size)
        self.ss=ss
        self.internal=(size[0]*ss,size[1]*ss)
        if actor.nj>64:
            raise ValueError('Bis zu 64 Gelenke werden unterstützt.')
        if max(self.internal)>ctx.info["GL_MAX_TEXTURE_SIZE"]:
            raise ValueError("Textur zu groß für diese GPU. --ss 1 oder kleinere Ausgabe wählen.")
        print(f"{ctx.info['GL_RENDERER']}  {size[0]}×{size[1]}  {ss**2}× SSAA  "
              f"{len(actor.triangles)//3} Dreiecke",flush=True)
        # Allocate exactly the required number of matrices. This also keeps
        # the 53-joint rig within the OpenGL 3.3 minimum vertex uniform limit.
        joint_count = max(2, actor.nj)
        self.joints=np.tile(np.eye(4,dtype='f4'),(joint_count,1,1))
        skin = shaders.skin.replace("joints[64]", f"joints[{joint_count}]")
        def variant(source):
            return source.replace("#version 330", "#version 330\n#define ACTION") if action else source
        self.main=ctx.program(vertex_shader=skin,fragment_shader=variant(shaders.character))
        self.depth=ctx.program(vertex_shader=skin,fragment_shader=shaders.depth_only)
        self.composite=ctx.program(vertex_shader=shaders.quad,fragment_shader=variant(shaders.composite))
        self.resolve=ctx.program(vertex_shader=shaders.quad,fragment_shader=shaders.resolve)
        self.vbo=ctx.buffer(actor.vertices.tobytes())
        self.ibo=ctx.buffer(actor.triangles.tobytes())
        self.mesh=ctx.vertex_array(self.main,[(self.vbo,'3f 3f 4f 4f 3f 2f',
            'position','normal','joint','weight','color','material')],self.ibo)
        self.zmesh=ctx.vertex_array(self.depth,[(self.vbo,'3f 12x 4f 4f 20x',
            'position','joint','weight')],self.ibo)
        self.compose_vao=ctx.vertex_array(self.composite,[])
        self.resolve_vao=ctx.vertex_array(self.resolve,[])
        def tex(n=4,dtype='f2',extent=None,depth=False,linear=False):
            dims=extent or self.internal
            t=ctx.depth_texture(dims) if depth else ctx.texture(dims,n,dtype=dtype)
            t.filter=(gl.LINEAR,gl.LINEAR) if linear else (gl.NEAREST,gl.NEAREST)
            t.repeat_x=t.repeat_y=False
            if depth: t.compare_func=''
            return t
        self.dshadow=tex(depth=True,extent=(2048,2048))
        self.shadow=ctx.framebuffer(depth_attachment=self.dshadow)
        self.dsole=tex(depth=True,extent=(1024,1024))
        self.sole=ctx.framebuffer(depth_attachment=self.dsole)
        self.color=tex()
        self.normal=tex()
        self.z=tex(depth=True)
        self.geometry=ctx.framebuffer([self.color,self.normal],self.z)
        self.accum=tex(linear=True)
        self.accum_fbo=ctx.framebuffer([self.accum])
        self.overlay=tex(dtype='f1',extent=self.size,linear=True)
        self.overlay.write(bytes(size[0]*size[1]*4))
        self.footprints=tex(n=2,dtype='f1',extent=(2048,1),linear=True)
        self.footprints.repeat_x=True
        self.footprints.write(bytes(4096))
        self.contact_width=0.
        self.output=ctx.framebuffer([tex(dtype='f1',extent=self.size)])
        if action:
            # A second, mirrored projection into the studio floor. Different
            # mip levels represent a broadening reflection on brushed resin.
            extent = (max(80,size[0]//2), max(45,size[1]//2))
            self.reflection=tex(extent=extent,linear=True)
            self.mirror_fbo=ctx.framebuffer([self.reflection],tex(extent=extent,depth=True))
            self.mirror=ctx.program(vertex_shader=skin,fragment_shader=shaders.mirror)
            self.mirror_mesh=ctx.vertex_array(self.mirror,[(self.vbo,'3f 3f 4f 4f 3f 8x',
                'position','normal','joint','weight','color')],self.ibo)
            self.composite['reflected']=8
            self.composite['reflectionWidth']=float(extent[0])
        self.main['shadowTex']=0
        for i,k in enumerate(['shadowTex','soleTex','colorTex','normalTex','depthTex']):
            self.composite[k]=i
        self.composite['track']=float(track)
        self.resolve['accum']=5
        self.resolve['overlay']=6
        self.resolve['footprints']=7
        # The upward depth pass measures the actual gap between ground and skin.
        self.bottomVP=as_matrix(np.array([[2/3,0.,0.,0.],[0.,0.,2./3.,0.],
                     [0.,2./3.,0.,.1/3.-1.],[0.,0.,0.,1.]]))

    def set_overlay(self,image):
        if image.size!=self.size: raise ValueError('Falsches Format für die Einblendung.')
        self.overlay.write(image.convert('RGBA').tobytes())

    def set_contacts(self,meta):
        length=float(meta['duration'])
        self.contact_width=0.
        self.resolve['repeating']=float(meta.get('loop',False))
        if not meta.get('contacts'): return
        bitmap=np.zeros((2048,2),dtype='u1')
        time=(np.arange(2048)+.5)*length/2048.
        for i,k in enumerate(['left','right']):
            for a,b in meta['contacts'][k]:
                bitmap[(time>=a)&(time<b),i]=255
        self.footprints.write(bitmap.tobytes())
        self.contact_width=min(1.,1.10/length)

    def begin(self):
        self.accum_fbo.use()
        self.accum_fbo.clear()

    def sample(self,clip,t,cam,weight=1.,seed=0.,jitter=(0.,0.),offset=(0.,0.,0.),follow=None):
        """One shutter sub-sample. Accumulate in linear light before display conversion."""
        skin,bones,origin=self.actor.pose(clip,t)
        ranges=tuple(self.actor.draw_ranges(clip))
        origin=origin+offset
        if follow is not None:
            # Both sides of a comparison share the reference camera path.
            skin[:,:3,3] += origin-follow
            origin=follow
        self.joints[:len(skin)]=skin.transpose(0,2,1)
        mats=self.joints.tobytes()
        aspect=self.size[0]/self.size[1]
        jit=(jitter[0]*2./self.internal[0],jitter[1]*2./self.internal[1])
        lens_offset=None
        if self.action and seed:
            # Integrate a thin lens over the shutter samples. Off-axis
            # projection holds the focus plane fixed as the pupil shifts.
            aperture=.0105 if cam.height<.5 else (.0115 if cam.height<1.6 else .017)
            radius=aperture*math.sqrt((seed*1.2214201+.39)%1.)
            angle=math.tau*seed
            dx,dy=radius*math.cos(angle),radius*math.sin(angle)
            lens_offset=(dx,dy)
            jit=(jit[0]+2.*dx/(cam.height*aspect),jit[1]+2.*dy/cam.height)
        vp,view,eye,lens,ab=cam.matrices(aspect,jit,lens_offset)
        # The stage's softboxes are tied to the camera dolly. This keeps the
        # soft key and contour readable during an arc and the shadow coherent.
        front=unit(np.array([view[2,0],0.,view[2,2]]))
        right=view[0]
        key=unit(-.86*right+[0.,1.32,0.]+.68*front)
        fill=unit(1.0*right+[0.,.39,0.]+.84*front)
        rim=unit(.64*right+[0.,.98,0.]-1.12*front)
        if self.action:
            key=unit(-1.16*right+[0.,1.44,0.]+.62*front)
            rim=unit(.79*right+[0.,.54,0.]-1.06*front)
        lvp=as_matrix(ortho(key))
        self.ctx.enable_only(gl.DEPTH_TEST)
        if self.action:
            self.mirror_fbo.use()
            self.mirror_fbo.clear()
            self.mirror['vp'].write(as_matrix(vp@np.diag([1.,-1.,1.,1.])))
            self.mirror['joints'].write(mats)
            self.mirror['key']=tuple(key)
            for first,count in ranges:
                self.mirror_mesh.render(first=first,vertices=count)
            self.reflection.build_mipmaps(max_level=5)
            self.reflection.use(8)
        self.depth['joints'].write(mats)
        for fbo,proj in ((self.shadow,lvp),(self.sole,self.bottomVP)):
            fbo.use()
            fbo.clear(depth=1.)
            self.depth['vp'].write(proj)
            for first,count in ranges:
                self.zmesh.render(first=first,vertices=count)
        for prog in (self.main,self.composite):
            prog['lightVP'].write(lvp)
            prog['vrot'].write(as_matrix(view))
            prog['eye']=tuple(eye)
            prog['key']=tuple(key)
            prog['seed']=seed
        self.geometry.use()
        self.geometry.clear(depth=1.)
        self.dshadow.use(0)
        self.main['vp'].write(as_matrix(vp))
        self.main['joints'].write(mats)
        self.main['fill']=tuple(fill)
        self.main['rim']=tuple(rim)
        for first,count in ranges:
            self.mesh.render(first=first,vertices=count)
        self.accum_fbo.use()
        self.dsole.use(1)
        self.color.use(2)
        self.normal.use(3)
        self.z.use(4)
        self.ctx.enable_only(gl.BLEND)
        self.ctx.blend_func=gl.ONE,gl.ONE
        self.composite['origin']=tuple(origin)
        self.composite['weight']=weight
        self.composite['lens']=lens
        self.composite['depthAB']=ab
        self.composite['jitter']=jit
        self.compose_vao.render(vertices=3)
        return bones,origin

    def finish(self,alpha=0.,fade=1.,label=1.,phase=0.,progress=-1.):
        self.output.use()
        self.ctx.enable_only(0)
        self.accum.use(5)
        self.overlay.use(6)
        self.footprints.use(7)
        self.resolve['label']=label
        self.resolve['playhead']=phase
        self.resolve['perf']=progress
        self.resolve['beats']=self.contact_width
        self.resolve['overlayAlpha']=alpha
        self.resolve['fade']=fade
        self.resolve_vao.render(vertices=3)
        return self.output.read(components=3,alignment=1)
