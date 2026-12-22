"""Shaders for a contained, offscreen OpenGL 3.3 virtual studio."""
skin = """
#version 330
uniform mat4 joints[64];
uniform mat4 vp;
in vec3 position;
in vec3 normal;
in vec4 joint;
in vec4 weight;
in vec3 color;
in vec2 material;
out vec3 p;
out vec3 N;
out vec3 base;
out vec2 rm;
void main() {
    ivec4 j=ivec4(joint);
    mat4 m = joints[j.x]*weight.x + joints[j.y]*weight.y
           + joints[j.z]*weight.z + joints[j.w]*weight.w;
    p = vec3(m*vec4(position,1.));
    N = normalize(mat3(m)*normal);
    base = color;
    rm = material;
    gl_Position=vp*vec4(p,1.);
}
"""

depth_only = """
#version 330
void main() {}
"""

mirror = """
#version 330
in vec3 N;
in vec3 base;
uniform vec3 key;
out vec4 reflection;
void main() {
    float diffuse = max(dot(normalize(N), key), 0.);
    reflection = vec4(base * (.37 + diffuse*.84), 1.);
}
"""

quad = """
#version 330
out vec2 uv;
void main() {
    uv=vec2((gl_VertexID << 1) & 2, gl_VertexID & 2);
    gl_Position=vec4(uv*2.-1.,0.,1.);
}
"""

noise = """
float rand(vec2 p) {
    return fract(52.9829189*fract(dot(p,vec2(.06711056,.00583715))));
}
vec2 disk(int i, int count, float angle) {
    float r=sqrt((float(i)+.5)/float(count));
    float a=angle+float(i)*2.39996323;
    return r*vec2(cos(a),sin(a));
}
"""

shadows = noise + """
uniform mat4 lightVP;
uniform sampler2D shadowTex;
uniform float seed;
uniform vec3 key;
float shadow(vec3 p, vec3 n, float size, int count) {
    float ndl=dot(n,key);
    vec3 proj=(lightVP*vec4(p+n*.0014,1.)).xyz*.5+.5;
    if(max(abs(proj.x-.5),abs(proj.y-.5))>.496 || proj.z>=.9999 || proj.z<=0.) return 1.;
    float depth=proj.z-(.00016+.00040*(1.-max(0.,ndl)));
    float angle=6.283185*(rand(gl_FragCoord.xy)+seed);
    float range=0., total=0.;
    const int search=12;
    float spread=size*.25;
    for (int i=0;i<search;++i) {
        vec2 q=proj.xy+disk(i,search,angle)*spread;
        float s=texture(shadowTex,q).r;
        if (s<depth) {
            range+=depth-s;
            total+=1.;
        }
    }
    float center=texture(shadowTex,proj.xy).r;
    if (center<depth) { range+=depth-center; total+=1.; }
    if (total==0.) return 1.;
    float rad=.00044 + size*min(range/total,.58);
    float occ=0.;
    for (int i=0;i<count;++i) {
        vec2 q=proj.xy+disk(i,count,angle+1.71)*rad;
        occ+=step(texture(shadowTex,q).r,depth);
    }
    return 1.-occ/float(count);
}
"""

character = """
#version 330
uniform vec3 eye;
uniform vec3 fill;
uniform vec3 rim;
uniform mat3 vrot;
in vec3 p;
in vec3 N;
in vec3 base;
in vec2 rm;
layout(location=0) out vec4 paint;
layout(location=1) out vec4 normals;
""" + shadows + """
float fifth(float a) { return a*a*a*a*a; }
vec3 fresnel(float d, vec3 f0) { return f0+(1.-f0)*fifth(1.-clamp(d,0.,1.)); }
vec3 illuminate(vec3 l,vec3 e,vec3 n,vec3 v,vec3 diff,vec3 f0,float rough,float rad) {
    vec3 h=normalize(v+l);
    float nl=max(0.,dot(n,l));
    float nv=max(.03,dot(n,v));
    float nh=max(0.,dot(n,h));
    float vh=max(0.,dot(v,h));
    float a=rough*rough;
    float effective=clamp(sqrt(a*a+rad*rad),.03,1.);
    float m2=effective*effective;
    float denom=(nh*nh*(m2-1.)+1.);
    float distribution=m2/max(denom*denom,.000015);
    float smoothness=.5*effective;
    float visibility=.25/max(mix(nv,1.,smoothness)*mix(nl,1.,smoothness),.001);
    float diffuse=clamp((dot(n,l)+rad*.4)/(1.+rad*.4),0.,1.);
    vec3 spec=distribution*visibility*fresnel(vh,f0);
    return e*(nl*spec+diffuse*diff);
}
// Analytic reflections of the studio sweep, two luminous strips and flag.
float softbox(vec3 r, vec3 dir, vec3 right, vec2 extent, float blur) {
    vec3 axis=normalize(dir);
    vec3 up=normalize(cross(axis,right));
    vec3 side=cross(up,axis);
    float d=dot(axis,r);
    vec2 uv=abs(vec2(dot(side,r),dot(up,r)))/max(.001,d);
    vec2 box=smoothstep(extent-vec2(blur),extent+vec2(blur),uv);
    return (1.-box.x)*(1.-box.y)*smoothstep(.0,.45,d);
}
vec3 studio(vec3 r, float k) {
    float h=max(r.y,0.);
    vec3 env=mix(vec3(.09,.12,.17),vec3(.47,.56,.67),h);
    env+=vec3(.37,.40,.43)*smoothstep(.05,.45,-r.y);
    float blur=.014+k*k*.86;
    env+=vec3(3.8,3.8,3.7)*softbox(r,key,vec3(1.,0.,.07),vec2(.78,.11),blur);
    env+=vec3(1.7,2.4,2.8)*softbox(r,fill,vec3(1.,0.,.2),vec2(.065,1.18),blur);
    env+=vec3(2.4,2.6,2.9)*softbox(r,rim,vec3(.1,0.,1.),vec2(.45,.84),blur);
    return mix(env,vec3(.28,.31,.36),k*k*.68);
}
void main() {
    vec3 n=normalize(N);
    vec3 v=normalize(eye-p);
    vec3 r=reflect(-v,n);
    float k=clamp(rm.x,.095,.99);
    float m=clamp(rm.y,0.,1.);
    float nv=clamp(dot(n,v),.001,1.);
    vec3 f0=mix(vec3(.032),base,m);
    vec3 diff=base*(1.-m);
    float shadowing=shadow(p,n,.135,22);
    float light=.06+.94*shadowing;
    #ifdef ACTION
    vec3 color=diff*mix(vec3(.066,.085,.112),vec3(.194,.256,.312),n.y*.5+.5);
    color+=illuminate(key,vec3(1.48,1.31,1.09)*light,n,v,diff,f0,k,.19);
    color+=illuminate(fill,vec3(.145,.228,.325),n,v,diff,f0,k,.38);
    color+=illuminate(rim,vec3(.83,1.54,2.13),n,v,diff,f0,k,.125);
    vec3 bounce=normalize(-rim+vec3(0.,-.45,0.)-1.6*vec3(vrot[0].z,0.,vrot[2].z));
    color+=illuminate(bounce,vec3(.61,.20,.076),n,v,diff,f0,k,.25);
    color+=pow(1.-nv,3.)*vec3(.035,.061,.092)*smoothstep(-.4,.4,dot(n,rim));
    #else
    vec3 color=diff*mix(vec3(.14,.155,.18),vec3(.29,.335,.385),n.y*.5+.5);
    color+=illuminate(key,vec3(1.08,1.02,.96)*light,n,v,diff,f0,k,.22);
    color+=illuminate(fill,vec3(.18,.235,.30),n,v,diff,f0,k,.37);
    color+=illuminate(rim,vec3(1.05,1.17,1.31),n,v,diff,f0,k,.145);
    #endif
    vec3 env=studio(r,k);
    vec3 envf=fresnel(nv,f0);
    color+=env*envf*(1.-k*.64)*mix(.44,.9,m);
    color*=.72+.28*smoothstep(-.01,.14,p.y);
    paint=vec4(color,1.);
    normals=vec4(vrot*n,1.);
}
"""

composite = """
#version 330
in vec2 uv;
out vec4 outColor;
uniform sampler2D colorTex;
uniform sampler2D normalTex;
uniform sampler2D depthTex;
uniform sampler2D soleTex;
uniform vec3 eye;
uniform vec3 origin;
uniform mat3 vrot;
uniform vec2 lens;
uniform vec2 depthAB;
uniform vec2 jitter;
uniform float weight;
uniform float track;
#ifdef ACTION
uniform sampler2D reflected;
uniform float reflectionWidth;
#endif
""" + shadows + """
vec3 viewPos(vec2 at) {
    float z=texture(depthTex,at).x;
    float d=depthAB.y/(z-depthAB.x);
    return vec3(((at*2.-1.)-jitter)*lens,-1.)*d;
}
float ambient(vec3 here,vec3 n) {
    const int samples=20;
    float angle=6.283185*(rand(gl_FragCoord.xy)+seed);
    float occ=0.;
    for(int i=0;i<samples;++i) {
        vec2 off=disk(i,samples,angle);
        float radius=.085*dot(off,off)+.004;
        vec2 uv2=uv+off*radius/(-2.*lens*here.z);
        vec3 delta=viewPos(uv2)-here;
        float d=length(delta);
        float occlusion=max(dot(delta,n)/max(.0001,d)-.105,0.);
        occ+=occlusion*(1.-smoothstep(.01,.106,d))*smoothstep(.0005,.002,d);
    }
    return clamp(1.-2.17*occ/float(samples),.39,1.);
}
float contact(vec2 at) {
    if(max(abs(at.x),abs(at.y))>1.43) return 1.;
    vec2 pt=at/3.+.5;
    float angle=6.283185*(rand(gl_FragCoord.xy)+seed);
    const int count=24;
    float a=0.;
    for(int i=0;i<count;++i) {
        vec2 d=disk(i,count,angle);
        float r=.003+.25*pow(dot(d,d),2.);
        float s=texture(soleTex,pt+d*(r/3.)).x*3.-.05;
        a+=1.-smoothstep(.002,.018+r*1.35,s);
    }
    return 1.-.77*a/float(count);
}
float line(float dist,float width,float aa) {
    return min(width/max(.5*aa,.00001),1.)*(1.-smoothstep(max(width-.6*aa,0.),width+.6*aa,dist));
}
float squ(float x) {return x*x;}
#ifdef ACTION
vec3 stage(vec3 ray) {
    vec2 delta=(uv-vec2(.55,.54))*vec2(1.55,1.);
    float pool=exp(-2.10*dot(delta,delta));
    vec3 air=mix(vec3(.008,.015,.028),vec3(.087,.161,.219),pool);
    air+=vec3(.121,.065,.037)*exp(-9.*dot(uv-vec2(.20,.40),uv-vec2(.20,.40)));
    air+=vec3(.015,.082,.130)*exp(-14.*dot(uv-vec2(.80,.51),uv-vec2(.80,.51)));
    air+=vec3(.013,.032,.050)*exp(-squ(5.*(uv.x-.76+.16*uv.y))-squ(1.7*(uv.y-.64)));
    air*=.70+.30*smoothstep(.04,.31,uv.y);
    if(ray.y>=-.00001) return air;
    float dist=eye.y/(-ray.y);
    vec3 p=eye+dist*ray;
    vec2 pos=p.xz+origin.xz;
    float radius=length(p.xz);
    if(radius>13.) return air;
    float fade=smoothstep(2.4,12.,radius);
    vec2 aa=max(fwidth(pos),vec2(.0001));
    vec2 grid=abs(fract(pos*.5+.5)-.5)*2.;
    vec2 halfStep=abs(fract(pos+.5)-.5);
    float seam=max(line(grid.x,.0015,aa.x),line(grid.y,.0015,aa.y));
    float ticks=line(abs(abs(pos.x)-.78),.052,aa.x)*line(halfStep.y,.006,aa.y);
    float tape=line(abs(abs(pos.x)-.78),.0042,aa.x);
    float inner=line(abs(abs(pos.x)-.734),.0014,aa.x);
    float shortTicks=line(abs(abs(pos.x)-.764),.015,aa.x)
                       *line(abs(fract(pos.y*5.+.5)-.5)*.2,.0023,aa.y);
    float plus=max(line(halfStep.x,.031,aa.x)*line(halfStep.y,.002,aa.y),
                   line(halfStep.x,.002,aa.x)*line(halfStep.y,.031,aa.y));
    float central=exp(-.30*dot(p.xz,p.xz));
    vec3 floorLight=vec3(.015,.030,.044)+vec3(.070,.110,.136)*central;
    floorLight+=vec3(.020,.036,.053)*exp(-squ((uv.x-.69)*6.));
    floorLight+=vec3(.043,.027,.014)*exp(-squ((uv.x-.29)*5.));
    floorLight*=1.-seam*.36;
    floorLight+=vec3(.14,.16,.17)*track*max(plus*.54,inner*.78);
    floorLight+=vec3(.46,.19,.073)*track*max(ticks,max(tape,shortTicks))*.66;
    float contactShadow=contact(p.xz);
    float vis=shadow(p,vec3(0.,1.,0.),.154,32);
    floorLight*=mix(vec3(.355,.454,.538),vec3(1.),vis);
    floorLight*=contactShadow*(1.-.17*exp(-squ(p.x*1.52)-squ(p.z*1.19)));
    float lod=clamp(log2(max(.001,reflectionWidth*(.0028+.018*radius))),.8,5.);
    vec4 mirror=textureLod(reflected,uv,lod);
    float mixFactor=.35*exp(-1.03*radius);
    floorLight=floorLight*(1.-mirror.a*mixFactor)+mirror.rgb*mixFactor;
    return mix(floorLight,air,fade);
}
#else
vec3 stage(vec3 ray) {
    vec3 air=mix(vec3(.810,.854,.885),vec3(.575,.655,.718),smoothstep(.2,1.2,uv.y));
    air+=vec3(.045,.037,.028)*(.55-uv.x);
    if(ray.y>=-.00001) return air;
    float dist=eye.y/(-ray.y);
    vec3 p=eye+dist*ray;
    vec2 pos=p.xz+origin.xz;
    float radius=length(p.xz);
    float fade=smoothstep(1.2,11.,radius);
    if (radius>11.) return air;
    vec3 ground=mix(vec3(.596,.668,.714),vec3(.783,.812,.817),smoothstep(.0,.58,uv.y));
    ground+=.045*exp(-.43*dot(p.xz,p.xz));
    vec2 aa=max(fwidth(pos),vec2(.0001));
    vec2 grid=abs(fract(pos+.5)-.5);
    vec2 minor=abs(fract(pos*2.+.5)-.5)*.5;
    float lines=max(line(grid.x,.00165,aa.x),line(grid.y,.00165,aa.y));
    float fine=max(line(minor.x,.0011,aa.x),line(minor.y,.0011,aa.y));
    vec2 xy=abs(pos);
    float band=line(abs(xy.x-.75),.004,aa.x);
    float longtick=line(grid.y,.003,aa.y)*line(abs(xy.x-.78),.064,aa.x);
    float shorttick=line(abs(fract(pos.y*5.+.5)-.5)*.2,.0018,aa.y)*line(abs(xy.x-.782),.018,aa.x);
    float tape=max(longtick,max(shorttick,band));
    float crossMark=max(line(grid.x,.028,aa.x)*line(grid.y,.0025,aa.y),
                         line(grid.x,.0025,aa.x)*line(grid.y,.028,aa.y));
    float lowerCorner=(1.-smoothstep(.19,.27,uv.y))*smoothstep(.14,.28,abs(uv.x-.5));
    float paint=track*(1.-.94*lowerCorner);
    ground*=1.-paint*(.118*lines+.15*crossMark+.075*fine)*exp(-.21*radius);
    ground=mix(ground,vec3(.27,.34,.38),paint*.63*tape*exp(-.17*radius));
    float vis=shadow(p,vec3(0.,1.,0.),.162,32);
    float ao=contact(p.xz);
    float floorOcclusion=exp(-squ(p.x*1.68)-squ(p.z*1.23));
    ground*=mix(vec3(.614,.67,.724),vec3(1.),vis);
    ground*=ao*(1.-.117*floorOcclusion);
    return mix(ground,air,fade);
}
#endif
vec3 tone(vec3 c) {
    vec3 shoulder=max(c-.48,vec3(0.));
    return min(c,vec3(.48))+shoulder/(1.+shoulder*(1./.52));
}
void main() {
    vec4 c=texture(colorTex,uv);
    vec3 col;
    if(c.a>.5) {
        vec3 vp=viewPos(uv);
        vec3 n=normalize(texture(normalTex,uv).rgb);
        float occlusion=ambient(vp,n);
        col=tone(max(vec3(0.),c.rgb)*occlusion);
    } else {
        vec3 ray=transpose(vrot)*vec3(((uv*2.-1.)-jitter)*lens,-1.);
        col=stage(ray);
    }
    vec2 off=uv-.5;
    #ifdef ACTION
    col*=1.-.58*dot(off,off);
    col*=1.-.53*(1.-smoothstep(.0,.30,uv.y))*(1.-smoothstep(.08,.38,uv.x));
    col*=1.-.21*smoothstep(.72,1.,uv.y);
    #else
    col*=1.-.155*dot(off,off);
    #endif
    outColor=vec4(col,1.)*weight;
}
"""

resolve = """
#version 330
in vec2 uv;
uniform sampler2D accum;
uniform sampler2D overlay;
uniform sampler2D footprints;
uniform float beats;
uniform float playhead;
uniform float label;
uniform float perf;
uniform float repeating;
uniform float overlayAlpha;
uniform float fade;
out vec4 outColor;
""" + noise + """
vec3 linearToSRGB(vec3 v) {
    return mix(v*12.92,1.055*pow(max(v,vec3(0.)),vec3(1./2.4))-.055,step(vec3(.0031308),v));
}
float rect(vec2 px,vec2 center,vec2 halfspan) {
    vec2 d=abs(px-center)-halfspan;
    return 1.-smoothstep(-.65,.65,max(d.x,d.y));
}
vec3 contacts(vec2 px,vec3 color) {
    vec2 at=px-vec2(1706.,951.);
    if(abs(at.x)>129. || abs(at.y)>44.)return color;
    float time=playhead+at.x/256.*beats;
    float inRange=repeating>.5?1.:step(0.,time)*step(time,1.);
    vec2 activeTime=texture(footprints,vec2(fract(time),.5)).rg*inRange;
    float bars=rect(px,vec2(1706.,934.),vec2(128.,5.))+rect(px,vec2(1706.,968.),vec2(128.,5.));
    vec3 mute=vec3(.39,.46,.49);
    vec3 tint=at.y<0.?vec3(.024,.516,.486):vec3(.941,.306,.102);
    float filled=at.y<0.?activeTime.r:activeTime.g;
    vec3 tape=mix(mix(color,mute,.33),tint,filled);
    color=mix(color,tape,bars);
    float pin=rect(px,vec2(1706.,951.),vec2(1.3,30.));
    float arrow=1.-smoothstep(-.7,.7,max(abs(at.x)+at.y+34.,-at.y-40.));
    return mix(color,vec3(.077,.125,.15),max(pin,arrow));
}
void main() {
    vec2 q=vec2(uv.x,1.-uv.y);
    vec3 c=linearToSRGB(texture(accum,q).rgb);
    c+=(rand(gl_FragCoord.xy)-.5)*.0046;
    vec2 px=uv*vec2(1920.,1080.);
    float anim=px.y>180.?label:1.;
    vec2 place=uv;
    if(px.x<880. && px.y>180.) place.x+=(1.-anim)*.008;
    vec4 o=texture(overlay,place);
    c=mix(c,o.rgb,o.a*overlayAlpha*anim);
    if (beats>0.) c=mix(c,contacts(px,c),overlayAlpha*anim);
    if(perf>=0. && px.y<122. && px.x>1623.) {
        float u=clamp(perf,0.,1.);
        float trail=rect(px,vec2(1690.,84.),vec2(66.,1.4));
        float now=rect(px,vec2(1624.+66.*u,84.),vec2(66.*u,1.4));
        c=mix(c,vec3(.4,.45,.48),trail*.42*overlayAlpha);
        c=mix(c,vec3(.131,.176,.198),now*overlayAlpha);
    }
    outColor=vec4(mix(vec3(.054,.084,.093),c,fade),1.);
}
"""
