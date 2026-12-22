// Export the local parametric portrait as a linear 52-shape skeletal rig.
// Node only. The same geometry and the bundled three.js subset are used.
'use strict';
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');
const usage=[
  'node scripts/face_glb.cjs Gesicht.json Gesicht.glb [--dense] [--replace]',
  'node scripts/face_glb.cjs --neutral FaceRig.glb [--replace]',
  '',
  'Die Eingabe muss die von face.py abgetastete JSON-Datei sein.',
  'Mit --neutral wird nur die Büste für den FBX-Export erzeugt.',
  'Mit --dense werden alle Positionsdifferenzen ohne Morph-Normalen gespeichert.',
  'Mit --replace kann eine bestehende GLB ersetzt werden.'
].join('\n');

function run(args) {
const files=args.filter(x=>!x.startsWith('--'));
const neutral=args.includes('--neutral'),replace=args.includes('--replace');
const compact=!neutral&&!args.includes('--dense');
if(args.includes('--help')||args.includes('-h')){console.log(usage);return;}
if(files.length!==(neutral?1:2)||args.some(k=>k.startsWith('--')&&!['--neutral','--replace','--dense'].includes(k)))
  throw Error(usage);
const target=path.resolve(files.at(-1));
const source=neutral?null:path.resolve(files[0]);
if(path.extname(target).toLowerCase()!=='.glb'||source===target)throw Error('Separate .glb als Ziel angeben.');
if(fs.existsSync(target)){
  if(!replace)throw Error('Zieldatei existiert. Anderen Pfad oder --replace wählen.');
  if(!fs.lstatSync(target).isFile())throw Error('Ziel muss eine reguläre Datei sein.');
  if(source && fs.statSync(target).ino===fs.statSync(source).ino && fs.statSync(target).dev===fs.statSync(source).dev)
    throw Error('Die Eingabedatei darf nicht überschrieben werden.');
}
const curveSource=neutral?null:JSON.parse(fs.readFileSync(source,'utf8').replace(/^\uFEFF/,''));
if(!neutral&&(!Array.isArray(curveSource?.clips)||!curveSource.clips.length||!Number.isFinite(curveSource.fps)))
  throw Error('Abgetastete JSON-Datei mit fps und clips aus face.py erwartet.');
// Only the packaged renderer runs in this context. User data is read as JSON.
const assetDir=path.resolve(__dirname,'../assets');
const vendor=path.join(assetDir,'studio-three.min.js');
const T=vm.runInNewContext(fs.readFileSync(vendor,'utf8')+'\nMF3;',{AbortController,TextDecoder,TextEncoder},{
  filename:vendor,contextCodeGeneration:{strings:false,wasm:false}
});
const makePortrait=require(path.join(assetDir,'face-model.js'));
const includeNormals=compact;
const pair='eyeBlink eyeLookDown eyeLookIn eyeLookOut eyeLookUp eyeSquint eyeWide mouthSmile mouthFrown mouthDimple mouthStretch mouthPress mouthLowerDown mouthUpperUp browDown browOuterUp cheekSquint noseSneer'.split(' ');
const single='jawForward jawLeft jawRight jawOpen mouthClose mouthFunnel mouthPucker mouthLeft mouthRight mouthRollLower mouthRollUpper mouthShrugLower mouthShrugUpper browInnerUp cheekPuff tongueOut'.split(' ');
const names=single.concat(pair.flatMap(k=>[k+'Left',k+'Right']));
const V=(x=0,y=0,z=0)=>new T.Vector3(x,y,z);
const scene=new T.Scene(),portrait=makePortrait(T,scene,true);
const {neck,skull,eyes,eyeDirection,eyelids,lips,tongueTip,locks,insideMouth}=portrait.parts;
const smooth=(a,b,x)=>{const u=Math.max(0,Math.min(1,(x-a)/(b-a)));return u*u*(3-2*u);};
const tau=2*Math.PI;
const linear=x=>x<=.04045?x/12.92:((x+.055)/1.055)**2.4;
const hue=(a,b,t)=>a.map((x,i)=>x+(b[i]-x)*t);
// The real-time material shades the iris analytically. A polar iris mesh
// carries the same radial colours into programs without custom shaders.
function makeEye() {
  const N=64,angles=[0,.058,.098,.141,.174,.183,.193,.209,.242,.275,.311,.354,.386,.404,.421,.434,.456,.484,.544,.617,.71,.806,.93,1.08,1.23,1.41,1.57,1.82,2.1,2.41,2.71,Math.PI];
  const points=[],normal=[],rgb=[],index=[];
  for(let j=0;j<angles.length;j++)for(let i=0;i<N;i++) {
    const theta=angles[j],a=tau*i/N,d=Math.sin(theta),x=d*Math.cos(a),y=d*Math.sin(a),z=Math.cos(theta);
    normal.push(x,y,z);points.push(1.95*x,1.95*y,1.95*z);
    const white=hue([.97,.927,.866],[.72,.47,.42],smooth(.46,.93,Math.abs(x))*.59);
    const spokes=.5+.24*Math.sin(22*a+9*d)+.15*Math.sin(13*a-13*d)+.12*Math.sin(15*a+11*d);
    let iris=hue([.082,.20,.205],[.24,.62,.56],smooth(-.2,.35,-y));
    iris=hue(iris,[.47,.37,.18],.62*(1-smooth(.185,.3,d))).map(x=>x*(.88+.24*spokes));
    iris=hue(iris,[.052,.098,.112],smooth(.336,.411,d));
    iris=hue([.048,.081,.099],iris,smooth(.177,.19,d));
    let pixel=z>0?hue(iris,white,smooth(.402,.423,d)):white;
    const glow=Math.max(1-smooth(.047,.071,Math.hypot(x+.124,y-.144)),.73*(1-smooth(.023,.037,Math.hypot(x-.089,y-.092))));
    pixel=hue(pixel,[1,.996,.966],glow);
    rgb.push(...pixel.map(linear));
    if(j+1<angles.length) {
      const b=j*N+i,c=j*N+(i+1)%N;
      if(j+2<angles.length)index.push(b,b+N,c+N);
      if(j>0)index.push(b,c+N,c);
    }
  }
  const g=new T.BufferGeometry();
  for(const [name,v] of Object.entries({position:points,normal,color:rgb}))g.setAttribute(name,new T.Float32BufferAttribute(v,3));
  g.setIndex(index);
  return g;
}
// A game engine adds morph offsets, whereas the portrait rotates a spherical
// eye. Summing yaw and pitch offsets can push the globe through the eyelid.
// Bound each vertex at the four diagonal extremes. Split the radial correction
// across both contributing targets, with room for their differing normals.
function fitGaze(eye) {
  const {s,ball}=eye,side=s>0?'Left':'Right';
  ball.geometry=makeEye();
  const pos=ball.geometry.attributes.position;
  const keys=['In','Out','Up','Down'].map(k=>'eyeLook'+k+side);
  const turns=[[0,0],[-s,0],[s,0],[0,1],[0,-1]].map(([x,y])=>
    new T.Quaternion().setFromUnitVectors(V(0,0,1),eyeDirection(s,x,y)));
  const samples=keys.map(()=>pos.array.slice());
  for(let i=0;i<pos.count;i++) {
    const vertex=V().fromBufferAttribute(pos,i), radius=vertex.length();
    const [base,...target]=turns.map(q=>vertex.clone().applyQuaternion(q));
    const correction=[0,0,0,0];
    for(let x=0;x<2;x++)for(let y=2;y<4;y++) {
      const excess=target[x].clone().add(target[y]).sub(base).length()-radius;
      correction[x]=Math.max(correction[x],excess);
      correction[y]=Math.max(correction[y],excess);
    }
    for(let k=0;k<4;k++)vertex.clone().multiplyScalar(1-.60*correction[k]/radius).toArray(samples[k],3*i);
  }
  const rest=pos.array.slice();
  eye.fit=name=>pos.array.set(samples[keys.indexOf(name)]||rest);
}
for(const eye of eyes)fitGaze(eye);
function update(name) {
  portrait.apply(name?{[name]:1}:{});
  for (const {ball,uniforms,fit} of eyes) {
    fit(name);
    ball.quaternion.setFromUnitVectors(V(0,0,1),uniforms.gaze.value);
  }
  scene.updateMatrixWorld(true);
}
function inside(obj,part){
  for(let cursor=obj;cursor;cursor=cursor.parent)if(cursor===part)return true;
  return false;
}
update(null);
const meshes=[];
let count=0;
scene.traverse(o=>{
  if(!o.isMesh)return;
  const geo=o.geometry,attributes=geo.attributes;
  const used=new Set(geo.index.array);
  const ids=Array.from(used).sort((a,b)=>a-b);
  const map=new Map(ids.map((id,i)=>[id,i+count]));
  const idsGlobal=Array.from(geo.index.array,k=>map.get(k));
  const joint=inside(o,skull.pivot)?2:inside(o,neck.pivot)?1:0;
  meshes.push({o,geo,attributes,ids,idsGlobal,joint,offset:count});
  count+=ids.length;
});
const doc={
  asset:{version:'2.0',generator:'Motion Forge / prozedurale Gesichtsstudie'},
  scene:0,scenes:[{name:'Gesicht',nodes:[0,2]}],
  nodes:[
    {name:'Root',children:[1]},
    {name:'Head',translation:[0,.227,-.0116]},
    {name:'FaceRig',mesh:0,skin:0}
  ],
  skins:[{name:'FaceSkeleton',joints:[0,1],skeleton:0}],
  materials:[{name:'Face_Vertex',doubleSided:true,pbrMetallicRoughness:{baseColorFactor:[1,1,1,1],roughnessFactor:.72,metallicFactor:.03}}],
  meshes:[{name:'FaceRig',weights:names.map(()=>0),extras:{targetNames:names},primitives:[]}],
  buffers:[],bufferViews:[],accessors:[]
};
let offset=0;
const blobs=[];
function viewFor(data,targetCode=0) {
  const bufferView=doc.bufferViews.length,len=data.byteLength;
  const view={buffer:0,byteOffset:offset,byteLength:len};
  if(targetCode)view.target=targetCode;
  doc.bufferViews.push(view);
  const pad=(-len)&3;
  blobs.push(Buffer.from(data.buffer,data.byteOffset,len),Buffer.alloc(pad));
  offset+=len+pad;
  return bufferView;
}
function accessor(data,type,bounds=false,targetCode=0) {
  const dim={VEC2:2,VEC3:3,VEC4:4,SCALAR:1,MAT4:16}[type];
  const componentType=data instanceof Float32Array?5126:data instanceof Uint32Array?5125:data instanceof Uint16Array?5123:5121;
  const bufferView=viewFor(data,targetCode);
  const a={bufferView,componentType,count:data.length/dim,type};
  if(bounds) {
    a.min=Array(dim).fill(Infinity);a.max=Array(dim).fill(-Infinity);
    for(let i=0;i<data.length;i++){
      const v=data[i],d=i%dim;
      if(!Number.isFinite(v))throw Error('Non-finite geometry at '+i);
      if(v<a.min[d])a.min[d]=v;
      if(v>a.max[d])a.max[d]=v;
    }
  }
  return doc.accessors.push(a)-1;
}
function shapeAccessor(data,normal=false) {
  if(!compact)return accessor(data,'VEC3',!normal,34962);
  const rows=[],delta=[],min=[0,0,0],max=[0,0,0];
  const eps=normal?1e-6:1e-10;
  for(let i=0;i<data.length;i+=3) {
    if(Math.max(Math.abs(data[i]),Math.abs(data[i+1]),Math.abs(data[i+2]))<=eps)continue;
    rows.push(i/3);
    for(let k=0;k<3;k++){
      const x=data[i+k];
      if(!Number.isFinite(x))throw Error('Non-finite sparse target');
      min[k]=Math.min(min[k],x);max[k]=Math.max(max[k],x);delta.push(x);
    }
  }
  const a={componentType:5126,count:data.length/3,type:'VEC3'};
  if(!normal){a.min=min;a.max=max;}
  if(rows.length){
    const small=data.length/3<=65535;
    a.sparse={
      count:rows.length,
      indices:{bufferView:viewFor(small?new Uint16Array(rows):new Uint32Array(rows)),componentType:small?5123:5125},
      values:{bufferView:viewFor(new Float32Array(delta))}
    };
  }
  return doc.accessors.push(a)-1;
}
const bind=new Float32Array([1,0,0,0,0,1,0,0,0,0,1,0,0,0,0,1, 1,0,0,0,0,1,0,0,0,0,1,0,0,-.227,.0116,1]);
doc.skins[0].inverseBindMatrices=accessor(bind,'MAT4');
const base=new Float32Array(3*count),normals=new Float32Array(3*count);
const colors=new Float32Array(4*count),skin=new Float32Array(4*count),bones=new Uint8Array(4*count);
const triangles=[];
const pos=V(),norm=V();
function capture(dst,initial=false,normDst=null) {
  for (const m of meshes) {
    const {o,attributes:attrs,ids,idsGlobal,offset,joint}=m;
    const N=ids.length,matrix=o.matrixWorld,normalMatrix=initial||normDst?matrix.clone().invert().transpose():null;
    let cx=0,cy=0,cz=0,nz=0,dot=0,nx=0,ny=0;
    for(let j=0;j<N;j++) {
      const id=ids[j],k=offset+j,i=3*k;
      if(!initial&&o===tongueTip&&!o.visible){
        dst[i]=base[i];dst[i+1]=base[i+1];dst[i+2]=base[i+2];
        if(normDst){normDst[i]=normals[i];normDst[i+1]=normals[i+1];normDst[i+2]=normals[i+2];}
        continue;
      }
      pos.fromBufferAttribute(attrs.position,id).applyMatrix4(matrix);
      if(o===tongueTip && !o.visible)pos.z-=1.75;
      if(o.material===insideMouth){
        const n=attrs.position.count;
        const cols=n===113*5?113:n===93*4?93:n===47*8?47:83;
        pos.y+=.008*Math.floor(id/cols);
      }
      dst[i]=.01*pos.x;dst[i+1]=.01*(pos.y+29);dst[i+2]=.01*pos.z;
      if(normDst){
        norm.fromBufferAttribute(attrs.normal,id).transformDirection(normalMatrix);
        if(norm.lengthSq()<.5)norm.fromArray(normals,i);
        else if(m.flip)norm.multiplyScalar(-1);
        norm.toArray(normDst,i);
      }
      if(!initial)continue;
      norm.fromBufferAttribute(attrs.normal,id).transformDirection(normalMatrix);
      if(norm.lengthSq()<.5)norm.set(0,0,1);
      norm.toArray(normals,i);
      cx+=pos.x;cy+=pos.y;cz+=pos.z;
      nx+=norm.x;ny+=norm.y;nz+=norm.z;dot+=norm.dot(pos);
      const q=4*k;
      const col=attrs.color;
      if(col){
        colors[q]=col.getX(id);colors[q+1]=col.getY(id);colors[q+2]=col.getZ(id);
      }else{
        const {r,g,b}=o.material.color;
        colors[q]=r;colors[q+1]=g;colors[q+2]=b;
      }
      colors[q+3]=1;
      const weight=joint===2?1:joint===1?smooth(-13.8,-7.42,pos.y):0;
      bones[q]=0;bones[q+1]=1;skin[q]=1-weight;skin[q+1]=weight;
      if(compact) {
        if(weight===0)bones[q+1]=0;
        if(weight>.5){bones[q]=1;bones[q+1]=0;skin[q]=weight;skin[q+1]=1-weight;}
      }
    }
    if(!initial)continue;
    const orient=dot-(cx*nx+cy*ny+cz*nz)/N;
    const flip=m.flip=joint===0 && Math.abs(ny)>.47*N && Math.abs(cy/N+12.95)<.4?ny<0:
      o.material===locks?orient<0:
      (cz/N>3.1 && Math.abs(nz)>.16*N?nz<0:orient<-.01*N);
    if(flip)for(let k=offset*3;k<(offset+N)*3;k++)normals[k]*=-1;
    for(let i=0;i<idsGlobal.length;i+=3) {
      const a=idsGlobal[i],b=idsGlobal[i+1],c=idsGlobal[i+2];
      // Sphere poles, the tips of the lashes and pigment fans include
      // coincident corners. These faces stay collapsed in all 52 shapes.
      const va=V().fromArray(base,a*3),vb=V().fromArray(base,b*3).sub(va),vc=V().fromArray(base,c*3).sub(va);
      if(vb.cross(vc).lengthSq()<1e-26)continue;
      if(flip)triangles.push(a,c,b);else triangles.push(a,b,c);
    }
  }
}
capture(base,true);
const keep=Array.from(new Set(triangles)).sort((a,b)=>a-b);
const remap=new Uint32Array(count);
keep.forEach((v,i)=>{remap[v]=i;});
for(let i=0;i<triangles.length;i++)triangles[i]=remap[triangles[i]];
// Contact probes use the exported vertex indices of opposing rim samples.
// Both corners are shared by construction, so only pair the interior points.
function rimPairs(part,n) {
  const m=meshes.find(entry=>entry.o===part);
  function id(i) {
    const src=m.offset+m.ids.indexOf(i),dst=remap[src];
    if(src<m.offset||keep[dst]!==src)throw Error('Fehlender Kontaktpunkt');
    return dst;
  }
  return Array.from({length:n/2-1},(_,i)=>[id(i+1),id(n-1-i)]);
}
doc.meshes[0].extras.contactRims={
  eyeBlinkLeft:rimPairs(eyelids.Left,72),eyeBlinkRight:rimPairs(eyelids.Right,72),
  mouthClose:rimPairs(lips,94)
};
function pack(src,width){
  const dst=new src.constructor(width*keep.length);
  for(let i=0;i<keep.length;i++)for(let j=0;j<width;j++)dst[width*i+j]=src[width*keep[i]+j];
  return dst;
}
const vertexColors=compact?Uint16Array.from(pack(colors,4),v=>Math.round(v*65535)):pack(colors,4);
const attrs={POSITION:accessor(pack(base,3),'VEC3',true,34962),NORMAL:accessor(pack(normals,3),'VEC3',false,34962),
  COLOR_0:accessor(vertexColors,'VEC4',false,34962),JOINTS_0:accessor(pack(bones,4),'VEC4',false,34962),
  WEIGHTS_0:accessor(pack(skin,4),'VEC4',false,34962)};
if(compact)doc.accessors[attrs.COLOR_0].normalized=true;
const index=accessor(count<65535?new Uint16Array(triangles):new Uint32Array(triangles),'SCALAR',true,34963);
const targets=[];
doc.meshes[0].primitives.push({attributes:attrs,indices:index,material:0,mode:4,targets});
for(const name of names) {
  update(name);
  const dst=new Float32Array(base.length);
  const n=includeNormals?new Float32Array(normals.length):null;
  capture(dst,false,n);
  let peak=0;
  for(let j=0;j<dst.length;j++){
    dst[j]-=base[j];
    if(n)n[j]-=normals[j];
    peak=Math.max(peak,Math.abs(dst[j]));
  }
  // World positions were rounded to float32 before subtraction. Use exactly
  // equal offsets on the two margins for motions that translate them as one.
  for(const [driver,pairs] of Object.entries(doc.meshes[0].extras.contactRims)) {
    if(name===driver)continue;
    for(const [a,b] of pairs)for(let k=0;k<3;k++){
      const x=3*keep[a]+k,y=3*keep[b]+k;
      if(Math.abs(dst[x]-dst[y])<1e-7)dst[y]=dst[x];
    }
  }
  if(!(peak>0))throw Error('Kein Formunterschied für '+name);
  const entry={POSITION:shapeAccessor(pack(dst,3))};
  if(n)entry.NORMAL=shapeAccessor(pack(n,3),true);
  targets.push(entry);
}
if(curveSource) {
  const rate=Number(curveSource.fps);
  if(!(rate>0&&rate<=240)||!curveSource.clips?.length)throw Error('Ungültige Gesichtsanimation.');
  doc.animations=[];
  const clipNames=new Set();
  for(const clip of curveSource.clips) {
    if(typeof clip?.name!=='string'||!clip.name||clipNames.has(clip.name))throw Error('Eindeutige Clipnamen erforderlich.');
    clipNames.add(clip.name);
    if(!Number.isFinite(clip.duration))throw Error('Ungültige Clipdauer.');
    const last=Math.round(clip.duration*rate);
    if(!Number.isSafeInteger(last)||last<1||last>30000)throw Error('Ungültige Clipdauer.');
    if(Math.abs(last-clip.duration*rate)>1e-5)throw Error('Die Dauer muss zur Abtastrate passen.');
    for(const group of ['head','curves']){
      const tracks=clip[group];
      if(tracks!==undefined && (!tracks || typeof tracks!=='object' || Array.isArray(tracks)))
        throw Error('Ungültige Spuren in '+clip.name+' / '+group);
    }
    const clock=new Float32Array(last+1),rot=new Float32Array(4*(last+1));
    const weights=new Float32Array(names.length*(last+1));
    const check=(key,values,isHead=false)=>{
      if(!isHead && !names.includes(key))throw Error('Unbekannter Morph-Kanal '+key);
      if(isHead&&!['yaw','pitch','roll'].includes(key))throw Error('Unbekannte Kopfachse '+key);
      if(!Array.isArray(values)||values.length!==last+1 || values.some(x=>!Number.isFinite(x)||(isHead?Math.abs(x)>=120:x<0||x>1)))
        throw Error('Ungültige Werte in '+key);
    };
    for(const [k,v] of Object.entries(clip.curves||{}))check(k,v);
    for(const [k,v] of Object.entries(clip.head||{}))check(k,v,true);
    for(let i=0;i<=last;i++) {
      clock[i]=i/rate;
      const angle=k=>(clip.head?.[k]?.[i]||0)*Math.PI/180;
      const q=new T.Quaternion().setFromEuler(new T.Euler(angle('pitch'),angle('yaw'),angle('roll'),'YXZ'));
      q.toArray(rot,4*i);
      const sample={};
      for (const k of names)sample[k]=clip.curves?.[k]?.[i]||0;
      const values=portrait.coordinate(sample);
      for(let j=0;j<names.length;j++)weights[i*names.length+j]=values[names[j]];
    }
    const input=accessor(clock,'SCALAR',true);
    doc.animations.push({name:clip.name,
      extras:{label:clip.label||clip.name,loop:!!clip.loop,fps:rate},
      channels:[
        {sampler:0,target:{node:2,path:'weights'}},
        {sampler:1,target:{node:1,path:'rotation'}}
      ],
      samplers:[
        {input,output:accessor(weights,'SCALAR'),interpolation:'LINEAR'},
        {input,output:accessor(rot,'VEC4'),interpolation:'LINEAR'}
      ]});
  }
}
doc.buffers.push({byteLength:offset});
const raw=Buffer.from(JSON.stringify(doc),'utf8');
const json=Buffer.concat([raw,Buffer.alloc((-raw.length)&3,32)]);
const header=Buffer.alloc(20),bin=Buffer.alloc(8);
header.write('glTF');header.writeUInt32LE(2,4);
header.writeUInt32LE(28+json.length+offset,8);
header.writeUInt32LE(json.length,12);header.write('JSON',16);
bin.writeUInt32LE(offset,0);bin.write('BIN\0',4);
fs.mkdirSync(path.dirname(target),{recursive:true});
fs.writeFileSync(target,Buffer.concat([header,json,bin,...blobs]),{flag:replace?'w':'wx'});
console.log(target);
console.log(keep.length,'Vertices,',triangles.length/3,'Dreiecke,',names.length,'Morphs,',doc.animations?.length||0,'Clips');
}
try{run(process.argv.slice(2));}
catch(error){console.error(error.message);process.exitCode=1;}
