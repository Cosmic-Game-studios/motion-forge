// Original procedural portrait. Local coordinates are centimetres, +Y up,
// +Z forward. Right and left always refer to the performer's own sides.
function makePortrait(T, scene, linearRig) {
  'use strict';
  const {sin,cos,sqrt,exp,abs,max,min,pow,PI}=Math, TAU=2*PI;
  const V=(x=0,y=0,z=0)=>new T.Vector3(x,y,z);
  const mix=(a,b,t)=>a+(b-a)*t;
  const clamp=(a,b=0,c=1)=>max(b,min(c,a));
  const smooth=(a,b,v)=>{const t=clamp((v-a)/(b-a));return t*t*(3-2*t);};
  const G=(x,y,w,h)=>exp(-x*x/(w*w)-y*y/(h*h));
  const gaussian=(v,s)=>exp(-(v*v)/(s*s));
  const hue=(a,b,t)=>[mix(a[0],b[0],t),mix(a[1],b[1],t),mix(a[2],b[2],t)];
  const shade=(a,f)=>[a[0]*f,a[1]*f,a[2]*f];
  const linear=Array.from({length:256},(_,i)=>i<11?i/3294.6:((i/255+.055)/1.055)**2.4);
  const updates=[],eyes=[],eyelids={};
  let c={},jaw=0,jawShift=0,jawProj=0,pout=0,funnel=0,lipX=0,sides=[],cheekVolume=0,tongue=0;
  const skinTone=[207,147,117], blush=[218,105,98], lidTone=[170,95,78];
  const hairDark=[39,27,31],hairBase=[52,32,34],hairLight=[88,52,43];
  const bySide=x=>sides[x>0?1:0];
  const number=key=>clamp(Number(c[key])||0);
  function feature(s) {
    const side=s>0?'Left':'Right', f=name=>number(name+side);
    const smile=f('mouthSmile'), frown=f('mouthFrown'), cheek=f('cheekSquint');
    const squint=f('eyeSquint'), wide=f('eyeWide'), blink=f('eyeBlink');
    const up=f('eyeLookUp')-f('eyeLookDown');
    const gaze=(f('eyeLookOut')-f('eyeLookIn'))*s;
    const down=f('browDown'), outer=f('browOuterUp'), inner=number('browInnerUp');
    const upper=f('mouthUpperUp'),lower=f('mouthLowerDown'),stretch=f('mouthStretch');
    const press=f('mouthPress'), dimple=f('mouthDimple'), sneeze=f('noseSneer');
    return {s,smile,frown,cheek,squint,wide,blink,up,gaze,down,outer,inner,upper,lower,
      stretch,press,dimple,sneeze,
      browRise:.8*outer+.74*inner-.76*down,
      lift:.25*smile+.29*cheek+.23*squint+.15*sneeze,
      lipWidth:max(1.09,2.52+.58*smile+.56*stretch+.19*dimple-.19*frown-.93*pout-.72*funnel),
      corner:.87*smile-.78*frown+.14*dimple-.10*stretch,
    };
  }
  // The Python sampler already coordinates these tracks. The same bounds
  // keep manually edited sliders and older curve files safe at full closure.
  function coordinate(values) {
    const out={...values},room=1-clamp(out.mouthClose||0);
    function bound(k,v,floor=0){
      if(out[k]>v)out[k]=v;
      else if((out[k]||0)+1e-5<floor)out[k]=floor;
    }
    for (const key of ['jawOpen','mouthFunnel','tongueOut'])bound(key,room);
    for (const side of ['Left','Right']) {
      const open=1-clamp(out['eyeBlink'+side]||0);
      const smile=out['mouthSmile'+side]||0,cheek=out['cheekSquint'+side]||0;
      bound('eyeWide'+side,open);
      bound('eyeSquint'+side,open,(.44*cheek+.12*smile)*open);
      bound('mouthLowerDown'+side,room,.19*smile*room);
      bound('mouthUpperUp'+side,room,.19*(smile+(out['noseSneer'+side]||0))*room);
      for (const [a,b] of [['eyeLookIn','eyeLookOut'],['eyeLookUp','eyeLookDown']]) {
        const common=min(out[a+side]||0,out[b+side]||0);
        if(common>0){out[a+side]-=common;out[b+side]-=common;}
      }
    }
    return out;
  }
  function read(values) {
    // Export isolated unit shapes without the coupled animation tracks.
    c=linearRig?values:coordinate(values);
    jaw=number('jawOpen');
    jawShift=.76*(number('jawLeft')-number('jawRight'));
    jawProj=.62*number('jawForward')-.75*jaw;
    pout=number('mouthPucker');funnel=number('mouthFunnel');
    lipX=.89*(number('mouthLeft')-number('mouthRight'))+.39*jawShift;
    cheekVolume=number('cheekPuff');
    tongue=smooth(.15,1,number('tongueOut'))*(1-smooth(.5,.8,number('mouthClose')));
    sides=[feature(-1),feature(1)];
    for (const p of sides) p.lids=lidParams(p);
  }
  read({});
  function group(parent,xyz=[0,0,0]){
    const g=new T.Group();
    g.position.set(...xyz);
    parent.add(g);
    return g;
  }
  function joint(parent,x,y,z) {
    const pivot=group(parent,[x,y,z]), geometry=group(pivot,[-x,-y,-z]);
    return {pivot,geometry};
  }
  const torso=joint(scene,0,-20,-1.2);
  const neck=joint(torso.geometry,0,-13.6,-1.16);
  const skull=joint(neck.geometry,0,-6.3,-1.16);
  const head=skull.geometry;
  const material=(color,rough=.7,metal=0)=>new T.MeshStandardMaterial({
    color:color||0xffffff,roughness:rough,metalness:metal,vertexColors:!color,side:T.DoubleSide,
  });
  const skin=material(null,.76),lip=material(null,.67);
  const insideMouth=new T.MeshBasicMaterial({vertexColors:true,side:T.DoubleSide});
  const locks=material(null,.59), browMat=material(null,.8);
  const trim=material(0xff6a38,.39,.2),shell=material(0x1d3946,.56,.14);
  const fabric=material(0x11232f,.82),gold=material(0xf2bb70,.32,.6);
  const dark=material(0x2a1921,.81);
  // Fine, tapered filaments in strand space. The same procedurally painted
  // texture contributes a very shallow relief under the two rim lights.
  function groom(){
    const sheet=document.createElement('canvas');
    sheet.width=1024;sheet.height=256;
    const ctx=sheet.getContext('2d');
    ctx.fillStyle='#bababa';ctx.fillRect(0,0,1024,256);
    for(let i=0;i<264;i++){
      const x=1024*((i*.618034)%1),bias=2.8*sin(16.785*i);
      const w=i<26?8+3*sin(i):1.6+1.35*cos(i*24);
      ctx.lineWidth=w;
      ctx.strokeStyle=i%3?'rgba(22,16,19,.25)':'rgba(255,235,216,.60)';
      ctx.beginPath();ctx.moveTo(x,0);
      ctx.bezierCurveTo(x+bias-12,112,x-bias+9,175,x+3*bias,256);
      ctx.stroke();
    }
    return new T.CanvasTexture(sheet);
  }
  if(typeof document!=='undefined'){
    locks.map=groom();locks.bumpMap=locks.map;locks.bumpScale=.022;
    locks.color.setRGB(1.48,1.48,1.48);
  }
  function mesh(parent,geo,mat) {
    const obj=new T.Mesh(geo,mat);
    obj.frustumCulled=false;
    parent.add(obj);
    return obj;
  }
  function oval(parent,x,y,z,sx,sy,sz,mat,segments=16) {
    const o=mesh(parent,new T.SphereGeometry(1,segments,segments*.75),mat);
    o.position.set(x,y,z);
    o.scale.set(sx,sy,sz);
    return o;
  }
  // Parametric strips use shared indexed vertices and curved normals. Adjacent
  // rows at the eyelid and lip margins deform together while keeping the rim.
  function strip(parent,n,m,surface,mat,dynamic=false,wrap=false,skip=null) {
    const data=new T.BufferGeometry(),indices=[];
    const N=(n+1)*(m+1);
    const p=new T.Float32BufferAttribute(new Float32Array(3*N),3);
    const color=mat.vertexColors?new T.Float32BufferAttribute(new Float32Array(3*N),3):null;
    const recess=skip?new Float32Array(N):null;
    if (dynamic) {
      p.setUsage(T.DynamicDrawUsage);
      if (color) color.setUsage(T.DynamicDrawUsage);
    }
    data.setAttribute('position',p);
    if(color)data.setAttribute('color',color);
    if(mat===locks){
      const uv=[];
      for(let j=0;j<=m;j++)for(let i=0;i<=n;i++)uv.push(i/n,j/m);
      data.setAttribute('uv',new T.Float32BufferAttribute(uv,2));
    }
    for(let j=0;j<m;j++)for(let i=0;i<n;i++){
      if (skip && skip((i+.5)/n,(j+.5)/m,i+.5,j+.5)) continue;
      const a=i+(n+1)*j,b=a+n+1;
      indices.push(a,a+1,b,a+1,b+1,b);
    }
    data.setIndex(indices);
    function update() {
      for(let j=0,k=0;j<=m;j++)for(let i=0;i<=n;i++,k++){
        const v=surface(i/n,j/m,i,j);
        p.setXYZ(k,v[0],v[1],v[2]);
        if(recess)recess[k]=v[4]||0;
        if (color) {
          const rgb=v[3];
          color.setXYZ(k,linear[clamp(rgb[0]+.5,0,255)|0],
                         linear[clamp(rgb[1]+.5,0,255)|0],linear[clamp(rgb[2]+.5,0,255)|0]);
        }
      }
      p.needsUpdate=true;
      if (color)color.needsUpdate=true;
      data.computeVertexNormals();
      // Recesses only hide intersections. Keep lighting tangent to the
      // uninterrupted skin as the lids and lip surfaces blend into it.
      if(recess)for(let k=0;k<N;k++)p.array[k*3+2]-=recess[k];
      if (wrap) {
        const norm=data.attributes.normal.array;
        for(let j=0;j<=m;j++){
          const index=j*(n+1)*3;
          for(let k=0;k<3;k++){
            const a=index+k,b=a+3*n;
            norm[a]=norm[b]=(norm[a]+norm[b])*.5;
          }
        }
      }
    }
    update();
    const obj=mesh(parent,data,mat);
    if(dynamic)updates.push(()=>{if(obj.visible)update();});
    return obj;
  }
  function tube(parent,points,r,mat) {
    const curve=new T.CatmullRomCurve3(points.map(p=>V(...p)));
    return mesh(parent,new T.TubeGeometry(curve,max(12,points.length+3),r,6,false),mat);
  }
  // C1 interpolation along unequal-height profile rings.
  function profile(rows,y) {
    const last=rows.length-1;
    let k=0;
    while(k<last-1 && y>rows[k+1][0])k++;
    const a=rows[max(0,k-1)], b=rows[k], d=rows[k+1],e=rows[min(last,k+2)];
    const span=d[0]-b[0], t=clamp((y-b[0])/span), u=1-t, out=[];
    for(let j=1;j<b.length;j++){
      out.push((1+2*t)*u*u*b[j]+t*t*(3-2*t)*d[j]
        +t*u*u*span*(d[j]-a[j])/(d[0]-a[0])-t*t*u*span*(e[j]-b[j])/(e[0]-b[0]));
    }
    return out;
  }
  // Half-width, face plane and occiput. A slight flattening at the front
  // gives a continuous temporal plane behind the orbital sockets.
  const skullRows=[
    [-11.03,.024,6.09,6.02],[-10.86,1.66,7.23,4.54],[-10.40,2.89,7.73,2.71],
    [-9.55,4.12,7.90,-.82],[-8.23,5.55,7.68,-4.55],[-6.74,6.49,7.85,-6.84],
    [-5.02,7.02,8.04,-8.13],[-3.04,7.52,8.06,-9.41],[-1.28,7.79,8.05,-10.07],
    [.04,7.77,8.03,-10.43],[2.12,7.71,8.32,-10.73],[4.32,7.95,8.17,-10.58],
    [6.91,7.76,7.36,-9.87],[8.95,6.84,5.96,-8.46],[10.61,5.22,4.31,-6.88],
    [11.77,3.04,1.99,-4.32],[12.35,.025,-1.04,-1.12],
  ];
  const rawY=y=>y< -4?-4+(y+4)/(1+jaw*.334):y;
  const worldY=y=>y< -4?-4+(y+4)*(1+jaw*.334):y;
  const jawWeight=y=>smooth(-3.8,-10.2,y);
  const eyeX=3.24,orbX=3.09,eyeY=-.12,eyeZ=5.955,eyeRadius=1.95,eyeHalf=1.59;
  const skullLut=Array.from({length:1201},(_,i)=>profile(skullRows,i/50-11.12));
  function lipShape(t) {
    const lt=sides[0],rt=sides[1], blend=smooth(-.32,.32,t);
    const k=abs(t), arch=sqrt(max(0,1-t*t));
    const width=mix(lt.lipWidth,rt.lipWidth,blend);
    const smile=mix(lt.smile,rt.smile,blend), press=mix(lt.press,rt.press,blend);
    const up=mix(lt.upper,rt.upper,blend),down=mix(lt.lower,rt.lower,blend);
    const corner=mix(lt.corner,rt.corner,blend);
    const shrugUpper=number('mouthShrugUpper'),shrugLower=number('mouthShrugLower');
    // Only the opening channels separate the lips. A smile, pucker, press or
    // lateral shift moves both edges together, including in an additive rig.
    const gap=.044*(1-number('mouthClose'))+2.42*jaw+.43*(up+down)+.54*funnel+.87*tongue;
    const center=-6.065-jaw*(1.09-.32*k*k)+(corner+.125)*(1-.52*funnel-.38*pout)*pow(k,1.8)
      +(.22*up-.21*down+.12*shrugUpper+.12*shrugLower)*arch
      -.055*gaussian(t,.21)+.026*cos(PI*t);
    const half=.5*arch*(gap*(1-.32*k*k)+.54*funnel*.32*k*k);
    return {width,x:lipX+t*width,smile,press,center,half,upper:center+half,lower:center-half};
  }
  function detailZ(x,y,p=bySide(x)) {
    const ax=abs(x), lift=p.lift, sneer=p.sneeze;
    if(y>4.8)return 0;
    const cheek=y<2?G(ax-3.74,y+2.66-lift,2.09,1.61):0;
    const mouthSide=y< -.55?G(ax-3.37,y+5.88-p.corner,1.9,1.64):0;
    const noseLift=sneer*.36;
    let z=(.61+lift*.62)*cheek + (.13+cheekVolume*.81)*mouthSide;
    if (y> -2.6) {
      z+=.36*G(ax-3.06,y-1.42-.37*p.browRise,2.29,.84);
      z+=.36*G(x,y-1.37,1.07,1.32);
    }
    if(ax<3.12 && y> -7.5) {
      z+=.87*G(x,y+1.27,.81,2.02)+.82*G(x,y+2.70-noseLift,.74,1.27);
      if(y< -.74) {
        z+=1.25*G(x,y+3.26-noseLift,.97,.74);
        z+=(.72+.20*sneer)*G(ax-1.,y+3.67-noseLift,.49,.5);
        z+=.45*G(x,y+3.97,.34,.47);
        z-=.15*G(ax-1.58,y+3.72-noseLift,.22,.52);
        z+=.1*G(ax-.32,y+4.94,.18,.7)-.087*G(x,y+4.91,.24,.68);
      }
    }
    if(y< -1.02) {
      z+=.32*G(x,y+5.98,2.81,1.55);
      if(y< -4.1)z+=.38*G(x,y+9.32,1.99,1.13)-.15*G(x,y+7.61,1.78,.44);
      z-=.17*p.dimple*G(ax-3.08,y+5.63-p.corner,.28,.37);
    }
    return z;
  }
  function faceZ(x,y) {
    const yn=rawY(y),index=clamp((yn+11.12)*50,0,1199),k=index|0;
    const a=skullLut[k], next=skullLut[k+1];
    const w=mix(a[0],next[0],index-k),f=mix(a[1],next[1],index-k),b=mix(a[2],next[2],index-k);
    const q=jawWeight(yn), dx=(x-jawShift*q)/w;
    const co=sqrt(max(.0001,1-dx*dx)),mid=(f+b)*.5;
    return mid+(f-mid)*pow(co,.81)+detailZ(x,yn)*smooth(0,.52,co)+jawProj*q;
  }
  function skinAt(x,y) {
    const ax=abs(x), p=bySide(x);
    const rouge=(.31+.12*p.cheek)*G(ax-3.96,y+2.79-p.lift,2.07,1.49)
      +.22*G(x,y+3.39,1.38,.83);
    let rgb=hue(skinTone,blush,rouge);
    const socket=G(ax-eyeX,y-.24,2.04,1.20);
    const upper=G(ax-3.12,y-1.22-p.browRise*.44,2.15,.66);
    const ao=1-.085*socket-.032*upper-.065*G(x,y+4.18,1.36,.52)
      -.029*G(x,y+7.67,1.8,.76)-.060*smooth(4.3,7.55,ax)
      -.076*smooth(-8.57,-11,y)-.075*G(ax-7.5,y+1.86,.97,2.77);
    return shade(rgb,ao);
  }
  function hollows(x,y) {
    let cut=0;
    if (y< -3.2 && y> -10.8 && abs(x-lipX)<4.95) {
      const side=bySide(x-lipX);
      const slack=linearRig?(.50*jaw+.19*side.smile+.25*side.stretch+.11*cheekVolume):0;
      const t=(x-lipX)/(side.lipWidth+slack);
      const rim=lipShape(clamp(t,-1,1));
      const r=(t*.9)**2+((y-rim.center)/(rim.half+.51+.46*slack))**2;
      cut+=1.97*(1-smooth(.66,1.08,r));
      // The corner of a wide vowel can move farther than any isolated shape
      // when a smile and a sideways jaw coincide. Leave a shallow pocket
      // beneath that moving edge only while the lip margins are apart.
      if(linearRig)cut+=(.23*jaw+.26*side.upper+.09*side.lower)*G(abs(x)-3.17,y+5.76,.55,.49);
    }
    if(linearRig && y< -4.85 && y> -7.21) {
      // Separate shape deltas are added by game engines. Preserve the rest
      // cavity under every pose so concurrent lip shapes cannot push it out.
      const t=x/2.52,base=-6.065+.125*pow(abs(t),1.8)-.055*gaussian(t,.21)+.026*cos(PI*t);
      const r=(t*.9)**2+((y-base)/.533)**2;
      cut=max(cut,1.98*(1-smooth(.64,1.13,r)));
    }
    return cut;
  }
  const headTable=[];
  const headAngle=u=>(u-.5)*TAU-.59*sin((u-.5)*TAU);
  const headY=j=>j<12?mix(-11.03,-8.25,j/12):j<81?mix(-8.25,2.52,(j-12)/69):mix(2.52,12.35,(j-81)/19);
  // Open sockets let the eyelids join the cheek and brow tangentially.
  function socket(u,v,i,j) {
    const a=headAngle(u),y=headY(j);
    if(y< -2 || y>1.8 || abs(a)>1.17) return false;
    const x=profile(skullRows,y)[0]*sin(a);
    return ((abs(x)-eyeX)/2.07)**2+((y-eyeY)/1.55)**2<1;
  }
  strip(head,102,100,(u,v,i,j)=>{
    const a=headAngle(u), yn=headY(j);
    const [w,f,b]=headTable[j]||(headTable[j]=profile(skullRows,yn));
    const co=cos(a), q=jawWeight(yn),mid=(f+b)*.5;
    let x=w*sin(a)+jawShift*q;
    if(cheekVolume && abs(x)>3.8) {
      x+=Math.sign(x)*.76*cheekVolume*G(abs(x)-6.52,yn+5.73,1.8,1.5)*smooth(-.36,.27,co);
    }
    const y=worldY(yn);
    let z=mid+(f-mid)*(co>0?pow(co,.81):co)+jawProj*q;
    let color,recess=0;
    if(co>0) {
      z+=detailZ(x,yn)*smooth(0,.52,co);
      recess=hollows(x,y)*smooth(0,.52,co);
      if (abs(y)<2.57) {
        const rim=((abs(x)-eyeX)/2.58)**2+((y-eyeY)/2.13)**2;
        recess+=.84*(1-smooth(.68,.90,rim));
      }
      color=skinAt(x,yn);
    }else color=shade(skinTone,.89);
    return [x,y,z,color,recess];
  },skin,true,true,socket);

  // Sparse pigment on the cheek plane follows the cheek raise and nose.
  const marks=[];
  for(const s of [-1,1])for(let i=0;i<23;i++){
    const seed=17.51*i+3.07*s;
    const x=i<4?.32+.36*i+.16*sin(seed):2.17+3.16*((i*.618034+.07*s)%1);
    const y=-2.89+.44*sin(3.21*seed)+.26*cos(seed)+.16*gaussian(x-3.5,1.19);
    marks.push({x:s*x,y,r:.048+.024*sin(seed),tone:.892+.044*cos(seed)});
  }
  strip(head,8,marks.length*4-1,(u,v,i,j)=>{
    const mark=marks[j>>2],q=(j%4)/3,a=u*TAU;
    const {x:cx,y:cy,r,tone}=mark;
    const lift=smooth(.6,3,abs(cx))*.42*bySide(cx).lift;
    const x=cx+cos(a)*r*q,y=cy+lift+sin(a)*r*q*.92;
    const tint=shade(skinAt(x,y),mix(tone,.98,q*q));
    return [x,y,faceZ(x,y)+.017,tint];
  },skin,true,true,(u,v,i,j)=>Math.floor(j)%4===3);

  // The cornea is spherical. Independent lid rings fit the sphere through a
  // full blink. The iris rotates on it; a subtle lid shadow moves with the rim.
  function eyeDirection(s,gaze,up) {
    return V(gaze*.52+s*.018,up*.374+.036,1).normalize();
  }
  function eyeBall(s) {
    const uniforms={
      gaze:{value:V(0,0,1)},upper:{value:.41},lower:{value:-.29},side:{value:s},
    };
    const m=new T.ShaderMaterial({
      uniforms,toneMapped:false,
      vertexShader:`
        varying vec3 localN;
        varying vec3 viewN;
        void main(){
          localN=normal;
          viewN=normalMatrix*normal;
          gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.);
        }
      `,
      fragmentShader:`
        varying vec3 localN;
        varying vec3 viewN;
        uniform vec3 gaze;
        uniform float upper,lower,side;
        float blob(vec2 uv,vec2 c,float r){return 1.-smoothstep(.72*r,r,length(uv-c));}
        void main(){
          vec3 n=normalize(localN),view=normalize(viewN);
          vec3 forward=normalize(gaze), right=normalize(cross(vec3(0.,1.,0.),forward));
          vec2 uv=vec2(dot(n,right),dot(n,cross(forward,right)));
          float d=length(uv),a=atan(uv.y,uv.x);
          float rim=sqrt(max(0.,1.-pow(abs(n.x-side*.077)/.815,2.)));
          float v=n.y-.066*n.x*side;
          float lid=clamp((upper*rim-v)*4.,0.,1.);
          float low=clamp((v-lower*rim)*6.,0.,1.);
          vec3 white=mix(vec3(.97,.927,.866),vec3(.70,.40,.37),smoothstep(.41,.90,abs(n.x))*.72);
          float spokes=.5+.24*sin(49.*a+9.*d)+.15*sin(81.*a-13.*d)+.12*sin(23.*a+11.*d);
          vec3 iris=mix(vec3(.082,.20,.205),vec3(.24,.62,.56),clamp(.42-uv.y*1.52,0.,1.));
          iris=mix(iris,vec3(.47,.37,.18),.64*(1.-smoothstep(.19,.30,d)));
          iris*=.84+.28*spokes;
          iris=mix(iris,vec3(.052,.098,.112),smoothstep(.336,.411,d));
          iris=mix(vec3(.042,.057,.071),iris,smoothstep(.177,.19,d));
          vec3 color=mix(iris,white,smoothstep(.402,.423,d));
          color*=.62+.30*lid+.08*low;
          color+=vec3(.064,.073,.088)*exp(-9.*dot(uv-vec2(0.,.16),uv-vec2(0.,.16)));
          float glow=blob(view.xy,vec2(-.124,.142),.062)+.8*blob(view.xy,vec2(.082,.083),.026);
          color=mix(color,vec3(1.,.992,.93),glow);
          gl_FragColor=vec4(color,1.);
        }
      `,
    });
    const ball=mesh(head,new T.SphereGeometry(eyeRadius,32,24),m);
    ball.position.set(orbX*s,eyeY,eyeZ);
    eyes.push({uniforms,s,ball});
  }
  function lidParams(p) {
    // Looking up or lifting the cheek shifts the seam as a unit. The aperture
    // is linear in eyeBlink, eyeWide and eyeSquint for both render paths.
    const shift=(p.up<0?.34:.28)*p.up+.04*p.cheek+.045*p.smile;
    return [.72-1.014*p.blink+.42*p.wide-.36*p.squint+shift,
           -.50+.206*p.blink-.19*p.wide+.28*p.squint+shift];
  }
  function lidCoord(s,a,r) {
    const p=bySide(s),[high,low]=p.lids;
    const t=cos(a),vv=sin(a), top=vv>=0;
    // Let the final two rows tuck under the bridge of the nose. A shallow
    // join can leave a fine gap over the recessed eye socket in profile.
    const tail=smooth(.74,1,r),outer=2.62+.19*tail;
    const q=t*mix(eyeHalf,outer,r), x=s*(eyeX+q);
    const bow=top?high:low;
    const inner=.108*t+pow(abs(vv),1.19)*(bow-.097*t*(1-p.blink))+.016*t*t;
    const y=eyeY+mix(inner,((top?2.16:2.12)+.16*tail)*vv+.12*t,r);
    const inside=eyeRadius*eyeRadius-(q+eyeX-orbX)**2-(y-eyeY)**2;
    const globe=eyeZ+(inside>0?sqrt(inside):-sqrt(-inside));
    const skinZ=faceZ(x,y);
    // Measure the displacement once on the eye rim. Fade it across the lid,
    // independently of the steep curvature near the equator of the sphere.
    const ix=eyeX+t*eyeHalf;
    const rim=eyeZ+sqrt(max(0,eyeRadius**2-(ix-orbX)**2-inner**2));
    const offset=rim+.048-faceZ(s*ix,eyeY+inner);
    const fold=smooth(0,.065,r)*(top?.086*gaussian(r-.15,.138)-.018*gaussian(r-.32,.084)
      :.039*gaussian(r-.143,.159));
    const depth=skinZ+offset*(1-smooth(-.04,.82,r))+fold*vv*vv;
    const extra=max(0,.18-abs(depth-globe-.029));
    const cover=max(globe+.029,depth)+extra*extra/.72;
    // A common corneal envelope at the seam keeps upper and lower margins
    // at identical depth even when gaze and blink targets are added linearly.
    const seam=eyeZ+sqrt(max(0,eyeRadius**2-(ix-orbX)**2))+.067;
    const z=mix(seam,mix(cover,skinZ,smooth(.71,.91,r)),smooth(0,.16,r))
            +.014-.030*smooth(.73,.97,r)-.065*smooth(.90,1,r);
    return [x,y,z];
  }
  for(const s of [-1,1]) {
    eyeBall(s);
    eyelids[s>0?'Left':'Right']=strip(head,72,16,(u,r)=>{
      const a=u*TAU, top=sin(a)>0;
      const [x,y,z]=lidCoord(s,a,r);
      const tint=(top?.49:.12)*gaussian(r-.08,.37)+.18*gaussian(cos(a)+1,.24)*gaussian(r,.38);
      const shadow=top?.13*gaussian(r-.312,.052)*sin(a)**2:0;
      return [x,y,z,shade(hue(skinAt(x,y),lidTone,tint),1-shadow)];
    },skin,true,true);
    for(const upper of [true,false]){
      strip(head,40,2,(u,v)=>{
        const a=PI*(upper?u:1+u), t=cos(a);
        const width=(upper?.071:.026)*(.62+.38*t)*pow(max(0,sin(u*PI)),.39);
        const [x,y,z]=lidCoord(s,a,v*width);
        const tint=upper?hue([40,21,24],[99,48,41],.8*smooth(-.5,-1,t))
          :hue([116,57,51],[65,31,34],smooth(-.1,.9,t));
        return [x,y,z+.016+.012*sin(PI*v),tint];
      },browMat,true);
    }
    // Tapered outer lashes share the exact lid position.
    for(let k=0;k<7;k++){
      strip(head,5,2,(u,v)=>{
        const a=.13+.116*k+.026*(v-.5)*(1-u), [x,y,z]=lidCoord(s,a,.018);
        const curl=.19-.015*k;
        return [x+s*u*curl,y+u*curl*.36+u*u*curl*.4,z+.012+.16*u];
      },dark,true);
    }
    strip(head,34,4,(u,v)=>{
      const p=bySide(s);
      const x=s*(1.22+4.51*u-.185*p.down*(1-u)+.04*sin(PI*u));
      const arc=1.50+.435*sin(PI*(u*.90))+.21*u-.32*u**4;
      const y=arc+.94*p.inner*(1-u)**1.37+.97*p.outer*u-.84*p.down*(1-u*.86)
        +(.5-v)*(.56-.29*u)*pow(max(0,sin(PI*u)),.27);
      const z=faceZ(x,y)+.095+.085*sin(PI*v)*sin(PI*u);
      const charcoal=hue([43,24,28],[83,44,37],.32*v+.29*(1-u));
      return [x,y,z,shade(charcoal,.96+.04*cos(73*u+2*v))];
    },browMat,true);
    // Paired alar openings follow the nose as it wrinkles.
    strip(head,22,3,(u,v)=>{
      const p=bySide(s), a=u*TAU;
      const x=s*(.748+.342*cos(a)*v);
      const y=-3.937+.098*sin(a)*v+.046*cos(a)*v+.36*p.sneeze-.031*cos(a)**2*v;
      return [x,y,faceZ(x,y)+.017,hue([71,32,27],[139,70,53],v*v)];
    },skin,true,true);
  }
  // A continuous vermilion border surrounds the opening. The upper and lower
  // lip surfaces share their corners, and blend into the moving jaw and cheek.
  function rimZ(t,rim,y) {
    const surface=mix(rim.center,y,smooth(.025,.16,rim.half));
    return faceZ(rim.x,surface)+(.26+.53*pout+.34*funnel)*(1-.74*t*t)-.066*rim.smile*t*t;
  }
  const lipRings=[];
  const lips=strip(head,94,17,(u,r,i,j)=>{
    const a=u*TAU,t=cos(a),v=sin(a),top=v>=0;
    if (!j) {
      const rim=lipShape(t);
      lipRings[i]={rim,edge:rimZ(t,rim,top?rim.upper:rim.lower)};
    }
    const {rim,edge}=lipRings[i];
    const roll=top?number('mouthRollUpper'):number('mouthRollLower');
    const arch=top?.96+.24*gaussian(abs(t)-.29,.22)-.08*gaussian(t,.14):1.23;
    const extent=arch*(1-.36*rim.press-.30*roll);
    // The thin tail underneath the cheek overlaps the recessed skin even
    // under lip compression, so a side view cannot peek behind the lip.
    const tail=smooth(.68,1,r);
    const pad=.48+.82*pout+.64*funnel+.19*bySide(t).frown;
    const x=rim.x+t*(.82*r+pad*tail)-tail*(lipX-.39*jawShift);
    const y=(top?rim.upper:rim.lower)+v*(extent*r+.63*tail);
    const base=faceZ(x,y);
    const swelling=sin(PI*smooth(0,.77,r))*(top?.146:.187)*(1-.55*rim.press-.45*roll);
    // At either corner the upper and lower rolls must meet at the same
    // depth. Even a narrow mismatch here exposes the teeth in profile.
    // Sink the outer strip below the cheek so the two surfaces still
    // intersect when viewed tangentially from above the mouth corner.
    const z=mix(edge,base,smooth(0,.85,r)) + swelling*abs(v)+.014
            -.029*smooth(.69,1,r)-.60*smooth(.92,1,r);
    const natural=skinAt(x,rawY(y));
    const pigment=top?[155,66,63]:[190,84,86];
    const color=hue(shade(pigment,.68+.32*smooth(.01,.17,r)),natural,smooth(.39,.61,r));
    return [x,y,z,color];
  },lip,true,true);
  // Match shading at the overlapping margins to the moving cheek and brow.
  function skinNormals(part,columns,rows,start,sign) {
    const {position,normal}=part.geometry.attributes;
    const n=normal.array,p=position.array,e=.047;
    for(let j=start;j<=rows;j++) {
      const blend=smooth((start-1)/rows,.82,j/rows);
      for(let i=0;i<=columns;i++){
        const k=(j*(columns+1)+i)*3;
        const x=p[k],y=p[k+1];
        const nx=faceZ(x+e,y)-faceZ(x-e,y),ny=faceZ(x,y+e)-faceZ(x,y-e);
        const inv=sign/sqrt(nx*nx+ny*ny+4*e*e);
        n[k]=mix(n[k],nx*inv,blend);n[k+1]=mix(n[k+1],ny*inv,blend);
        n[k+2]=mix(n[k+2],-2*e*inv,blend);
      }
    }
    normal.needsUpdate=true;
  }
  updates.push(()=>{
    skinNormals(lips,94,17,8,1);
    skinNormals(eyelids.Left,72,16,10,1);
    skinNormals(eyelids.Right,72,16,10,-1);
  });
  function mouthPanel(kind,cols,rows,mat) {
    const columns=[];
    strip(head,cols,rows,(u,v,i,j)=>{
      const t=kind==='cavity'?-cos(u*PI):(u*2-1)*.9994;
      if (!j) {
        const rim=lipShape(t);
        columns[i]={rim,edgeU:rimZ(t,rim,rim.upper),edgeL:rimZ(t,rim,rim.lower)};
      }
      const {rim,edgeU,edgeL}=columns[i];
      let hi=rim.upper, lo=rim.lower;
      const x=rim.x;
      const fx=abs(x-.17*jawShift);
      const groove=pow(abs(cos(fx*PI/.818)),16);
      let rgb,depth;
      if(kind==='cavity') {
        hi+=.084*(1-t*t);lo-=.086*(1-t*t);
        rgb=hue([39,12,20],[94,31,38],(1-v)*.46);
        const hollow=linearRig?.09+1.16*smooth(.025,.35,rim.half):.99;
        depth=.031+.075*number('mouthClose')+hollow*(1-t*t)*sin(v*PI);
      } else if (kind==='upper') {
        const bottom=-6.33+.045*fx*fx+.042*groove;
        const fade=smooth(.088,.21,rim.half)*smooth(2.6,2.08,fx)*(1-.83*max(funnel,pout));
        lo=mix(hi,clamp(bottom,lo,hi),fade);
        rgb=shade([249,240,220],(.99-.11*groove-.14*v-.24*t*t));
        depth=.10+.13*sqrt(max(0,1-t*t));
        if(linearRig) {
          // A complete dental arch can remain hidden behind the moving lip.
          // Clipping it at each individual pose would collapse its rest mesh.
          hi=-5.77+.013*fx*fx;
          lo=mix(hi-.018,bottom,smooth(2.40,1.95,fx));
          depth=.224+.48*max(pout,funnel)+.04*t*t;
        }
      } else if(kind==='lower') {
        const top=-6.74-2.23*jaw+.033*fx*fx-.041*groove;
        hi=mix(lo,clamp(top,lo,hi),smooth(.14,.28,rim.half)*smooth(2.34,1.73,fx));
        rgb=shade([225,205,185],.86-.12*groove-.1*(1-v)-.19*t*t);
        depth=.13+.15*sqrt(max(0,1-t*t));
      } else {
        const lift=number('tongueOut');
        hi=lo+rim.half*(.64+1.04*smooth(0,.27,lift)*(1-tongue)-.32*tongue)*(1-t*t)*smooth(.08,.27,rim.half);
        rgb=shade([178,61,72],.58+.21*v+.35*lift-.11*gaussian(t,.13));
        depth=.21+.28*sqrt(max(0,1-t*t))-.34*lift;
      }
      const y=mix(lo,hi,v), f=clamp((y-rim.lower)/max(.0001,2*rim.half));
      const z=mix(edgeL,edgeU,f)-depth;
      return [x,y,z,rgb];
    },mat,true);
  }
  mouthPanel('cavity',82,8,insideMouth);
  mouthPanel('tongue',46,7,insideMouth);
  mouthPanel('upper',112,4,insideMouth);
  mouthPanel('lower',92,3,insideMouth);
  // Keep the tongue behind the incisors during speech. High tongueOut
  // values move a rounded, grooved tip through the aperture.
  const tongueTip=strip(head,28,12,(u,v)=>{
    const a=TAU*u,t=sin(v*PI*.5),w=.52*sqrt(1-t*t);
    const x=w*cos(a),rim=lipShape(x);
    const y=rim.center-.48*rim.half-.82*t*t*tongue
      +sin(a)*min(.32,.54*rim.half)*sqrt(1-t*t)-.044*gaussian(x,.087);
    const z=rimZ(x,rim,rim.lower)-.48+t*(.49+1.67*tongue);
    const tint=shade([186,78,87],.69+.22*v+.12*sin(a)-.08*gaussian(x,.087));
    return [rim.x,y,z,tint];
  },lip,true,true);
  // Ear helix, concha and a small enamel stud, mirrored at the skull.
  for(const s of [-1,1]) {
    oval(head,s*7.52,-1.64,.01,1.14,2.23,.69,material(0xb8755b)).rotation.z=-.135*s;
    strip(head,36,16,(u,r)=>{
      const a=u*TAU,h=sin(a)*r;
      const w=cos(a)*r*(1.17+.24*h)+.19*h;
      const rim=.47*gaussian(r-.81,.152)+.31*gaussian(r-.43,.12)*smooth(-.6,.19,h);
      const depth=.47+.61*(1-r*r)+rim-.31*G(w+.13,h+.04,.62,.49);
      const tint=hue([151,71,53],skinTone,clamp(.24+rim*1.72+.36*r));
      return [s*(7.47+.93*w+.49*depth),-1.64+2.25*h,.08-.61*w+.94*depth,tint];
    },skin,false,true);
    oval(head,s*7.57,-1.98,1.19,.33,.51,.22,material(0xbf7c5e));
    oval(head,s*7.96,-3.04,1.03,.31,.31,.24,gold);
    oval(head,s*8.01,-3.04,1.18,.21,.21,.18,material(0x18928b,.23,.18));
    oval(head,s*8.30,-2.61,.80,.125,.125,.12,gold);
  }
  // A shaped undercut supports several swept, tapered locks. The fine grooves
  // follow the length of each clump, rather than a texture in screen space.
  function cap(a,v) {
    const b=abs(a), front=.34*gaussian(a-.42,.14)-.21*gaussian(a+.14,.26);
    const edge=6.78-1.69*smooth(.0,.89,b)-5.41*smooth(.80,1.26,b)
      +.64*gaussian(b-1.51,.21)-7.56*smooth(1.45,2.55,b)+front;
    const q=sin(v*PI*.5), k=cos(v*PI*.5),yn=mix(edge,12.35,q);
    const [w,f,back]=profile(skullRows,yn), mid=(f+back)*.5;
    const co=cos(a), out=(.38+.51*q+.48*q*gaussian(a+.37,1.2))*k;
    const x=(w+out)*sin(a)-.36*q;
    const y=yn+.16+1.21*q+.23*k*q*gaussian(a+.73,.83);
    const z=mid+(f-mid)*(co>0?pow(co,.81):co)+out*co;
    return [x,y,z];
  }
  strip(head,62,24,(u,v)=>{
    const a=TAU*(u-.5),b=cap(a,v);
    const stripe=.92+.072*sin(23*a+8*v)+.023*sin(63*a-7*v);
    return [...b,shade(hue(hairDark,hairBase,.32+.44*v),stripe)];
  },locks,false,true);
  function lock(points,width,height,tone,seed=0) {
    const path=new T.CatmullRomCurve3(points.map(p=>V(...p)));
    const frames=[];
    const segments=height>.45?34:20;
    for(let i=0;i<=segments;i++){
      const t=i/segments, center=path.getPoint(t), tangent=path.getTangent(t).normalize();
      const radial=center.clone().sub(V(0,2.3,-1.1)).normalize();
      const across=V().crossVectors(tangent,radial).normalize();
      const normal=V().crossVectors(across,tangent).normalize();
      const size=.012+.988*pow(max(0,sin(PI*t)),.53)*(.91+.17*(1-t));
      frames.push({center,across,normal,size});
    }
    strip(head,height>.45?24:14,segments,(u,t,i,j)=>{
      const a=TAU*u, ac=cos(a),sn=sin(a),{center,across,normal,size}=frames[j];
      const groove=.982+.018*cos(18*a+seed+2.4*t);
      const w=width*ac*size,h=height*sn*size*groove;
      const p=center.clone().addScaledVector(across,w).addScaledVector(normal,h);
      const strand=.88+.123*max(0,sn)+.055*sin(6*a+seed+.93*t)+.042*sin(16*a+seed);
      const shine=.10*gaussian(ac-.33,.12)+.073*gaussian(ac+.45,.15);
      return [p.x,p.y,p.z,shade(tone,.92*strand+shine)];
    },locks,false,true);
  }
  for(const s of [-1,1]) {
    for(let k=0;k<6;k++){
      const a=1.07+k*.278;
      const points=[[a,.71],[a+.08,.50],[a+.23,.30],[a+.31,.13],[a+.34,.006]].map(([theta,r])=>cap(s*theta,r));
      lock(points,1.41,.29,k%2?[50,31,34]:[58,36,36],k);
    }
  }
  lock([[4.91,8.38,1.65],[3.12,11.51,2.78],[-.52,12.93,2.02],[-5.31,11.48,1.58],
        [-7.63,8.76,.48],[-8.31,4.68,-.54],[-8.26,2.18,-1.13]],2.03,1.06,[64,39,39],2);
  lock([[4.88,8.14,3.92],[2.66,11.03,5.23],[-1.54,11.61,5.14],[-5.84,9.79,4.23],
        [-7.91,6.52,2.92],[-8.29,3.21,1.41],[-8.12,1.75,.89]],2.05,1.02,[80,45,38],3);
  lock([[3.77,7.34,5.78],[2.98,9.57,6.66],[-.42,10.37,7.16],[-4.42,8.69,6.49],
        [-7.41,6.11,4.67],[-8.13,3.58,2.75],[-8.02,.52,1.39]],1.91,.91,[72,41,38],4);
  lock([[3.63,6.64,6.72],[2.46,7.56,7.89],[-.79,7.34,8.36],[-4.39,6.09,7.53],
        [-6.65,4.40,5.83],[-7.53,2.25,3.56],[-7.31,-.85,3.11]],1.29,.74,[78,43,38],1);
  lock([[2.93,7.67,7.69],[1.26,7.27,8.34],[-.95,6.36,8.58],[-3.63,5.18,7.98],
        [-5.59,4.83,6.61],[-6.79,4.12,5.33]],.37,.19,[116,61,44],.2);
  lock([[2.98,7.42,7.64],[1.64,6.96,8.16],[-1.28,5.89,8.8],[-3.65,4.93,8.06],
        [-5.61,4.48,6.54],[-6.57,3.54,5.53]],.105,.078,[94,50,37],.28);
  lock([[3.44,7.31,7.27],[2.12,6.93,7.94],[-.86,5.66,8.82],[-2.63,4.84,8.61],
        [-4.47,4.63,7.34]],.044,.032,[118,64,46],1.22);
  lock([[3.65,7.35,6.54],[5.21,7.08,6.75],[6.63,5.66,5.71],[7.62,3.44,4.25],
        [7.56,1.14,3.23],[7.10,-1.34,3.63]],.91,.55,[56,34,32],1.7);
  lock([[3.68,6.92,6.74],[4.66,8.29,6.02],[6.52,7.14,4.64],[7.83,5.24,2.64],
        [8.04,3.06,1.59],[8.01,1.17,.54]],1.29,.65,[67,39,36],1.3);
  lock([[4.15,8.,4.57],[5.15,9.25,3.54],[7.19,7.95,2.22],[8.01,5.66,.25],
        [8.11,3.55,-.77],[7.89,1.4,-1.68]],1.38,.69,[65,36,34],3);
  for (const s of [-1,1]) {
    lock([[s*7.67,3.74,2.14],[s*7.93,2.48,2.51],[s*7.51,.37,2.95],
          [s*7.33,-1.27,2.85],[s*7.12,-2.46,2.36]],.53,.39,[48,31,33],2.7);
  }
  // Neck, high collar, zipper and a two-tone fitted training jacket.
  function ring(rows,a,y,offset=0) {
    const [w,front,back]=profile(rows,y), mid=(front+back)*.5;
    return [(w+offset)*sin(a),y,mid+((front-back)*.5+offset)*cos(a)];
  }
  const neckRows=[[-19.8,7.2,4.6,-7.3],[-16,4.92,3.85,-6.56],[-12.4,3.95,3.41,-5.69],
                  [-10.2,3.68,3.61,-5.19],[-7.3,4.31,4.78,-5.1],[-5.34,4.96,5.1,-5.29]];
  strip(neck.geometry,40,14,(u,v)=>{
    const a=TAU*(u-.5),y=mix(-19.8,-5.34,v);
    const tendon=.16*gaussian(abs(a)-.61-.049*(y+13),.125);
    const shadow=.79-.10*smooth(-14,-9,y)+.085*abs(sin(a));
    return [...ring(neckRows,a,y,tendon),shade(skinTone,shadow)];
  },skin,false,true);
  const jacket=[
    [-29,23.7,10.4,-11.8],[-23.2,22.96,9.33,-11.04],[-20.3,21.21,8.32,-10.07],
    [-18.2,18.33,7.39,-9.41],[-16.72,12.21,6.45,-8.23],[-15.28,7.49,5.21,-6.88],
    [-14.14,5.14,4.13,-6.32],
  ];
  const knit=material(null,.72,.06);
  strip(torso.geometry,124,32,(u,v)=>{
    const y=mix(-29,-14.14,v),a=TAU*(u-.5),k=clamp((y+27)/11.92);
    const d=abs(a)-.47*(1-k);
    const insert=smooth(.08,.14,d)*(1-smooth(.94,1,d));
    return [...ring(jacket,a,y),hue([30,57,70],[17,35,47],insert)];
  },knit,false,true);
  for(const s of [-1,1]) {
    for (const [k,r,mat] of [[.096,.034,trim],[.126,.044,shell],[.939,.043,shell]]) {
      const pts=Array.from({length:20},(_,i)=>{
        const v=i/19,y=mix(-27,-15.07,v),a=s*(k+.47*(1-v));
        return ring(jacket,a,y,.066);
      });
      tube(torso.geometry,pts,r,mat);
    }
  }
  const collar=[[-16.49,6.51,6.72,-8.28],[-15.2,6.03,5.79,-7.74],
                [-13.84,5.73,5.2,-7.52],[-12.95,5.61,5.03,-7.33]];
  strip(torso.geometry,48,10,(u,v)=>ring(collar,TAU*(u-.5),mix(-16.49,-12.95,v)),fabric,false,true);
  strip(torso.geometry,48,4,(u,v)=>{
    const a=TAU*(u-.5),q=ring(collar,a,-12.95);
    return [q[0]*(1-.29*v),-12.95-.17*v+.07*sin(PI*v),q[2]*(1-.29*v)-.29*v];
  },shell,false,true);
  strip(torso.geometry,48,2,(u,v)=>ring(collar,TAU*(u-.5),mix(-13.36,-13.19,v),.036),trim,false,true);
  for(const s of [-1,1]) {
    const pts=Array.from({length:16},(_,i)=>{
      const v=i/15,y=mix(-25,-13.07,v);
      const p=ring(y< -16.49?jacket:collar,0,y,.10);
      return [s*.15,p[1],p[2]];
    });
    tube(torso.geometry,pts,.104,shell);
  }
  oval(torso.geometry,0,-14.27,5.51,.24,.63,.18,gold);
  for(let k=0;k<3;k++){
    strip(torso.geometry,4,9,(u,v)=>{
      const x=5.4+k*.62+u*.41+.57*v,y=-18.88+1.42*v;
      const [radius]=profile(jacket,y);
      return ring(jacket,Math.asin(x/radius),y,.161);
    },trim);
  }
  function apply(values,angles=[0,0,0],follow=angles,body=follow) {
    read(values);
    tongueTip.visible=tongue>.018;
    const rad=PI/180,rot=(group,arr)=>group.rotation.set(arr[1]*rad,arr[0]*rad,arr[2]*rad,'YXZ');
    const torsoAngles=body.map((n,i)=>n*(i===0?.12:.083));
    const neckAngles=follow.map((n,i)=>n*(i===0?.27:.22));
    rot(torso.pivot,torsoAngles);rot(neck.pivot,neckAngles);
    rot(skull.pivot,angles.map((n,i)=>n-torsoAngles[i]-neckAngles[i]));
    for (const {uniforms,s,ball} of eyes) {
      const p=bySide(s),[high,low]=lidParams(p);
      uniforms.gaze.value.copy(eyeDirection(s,p.gaze,p.up));
      ball.position.z=eyeZ-.08*p.blink;
      uniforms.upper.value=high/eyeRadius;
      uniforms.lower.value=low/eyeRadius;
    }
    for(const update of updates)update();
  }
  apply({});
  return {apply,coordinate,face:head,parts:{torso,neck,skull,eyes,eyeDirection,eyelids,lips,tongueTip,locks,insideMouth}};
}
if(typeof window==='undefined' && typeof module==='object')module.exports=makePortrait;
