// Offline inspector for the animated rig emitted by Motion Forge.
// The ground follows the original trajectory. The skeleton and mesh always
// use the GLB keyframes, including during scrubbing, fallback and time dilation.
(() => {
  'use strict';
  const T = MF3;
  const $ = id => document.getElementById(id);
  const all = selector => [...document.querySelectorAll(selector)];
  const put = (id, value) => { $(id).textContent = value; };
  const fmt = (n, digits=2) => Number(n).toFixed(digits).replace('.', ',');
  const clamp = (n, low, high) => Math.min(high, Math.max(low, n));
  const pct = x => (clamp(x, 0, 1) * 100).toFixed(5) + '%';
  const inside = (a,b,t) => t>=a-1e-6 && t<=b+1e-6;
  const two = n => String(n).padStart(2, '0');
  const icon = (id, name) => $(id).querySelector('use').setAttribute('href', '#i-' + name);
  const pressed = (element, value) => element.setAttribute('aria-pressed', String(value));
  const report = JSON.parse($('data').textContent);
  const fps = report.fps, clips = report.clips, sole = report.sole;
  const canvas = $('viewport'), overlay = $('overlay'), ctx = overlay.getContext('2d');
  const query = new URLSearchParams(location.search);
  const leftColor = '#4cdac7', rightColor = '#ff754c';
  const rig = new T.Group(), scene = new T.Scene();
  const perspective = new T.PerspectiveCamera(27, 1, .035, 90);
  const orthographic = new T.OrthographicCamera(-1, 1, 1, -1, .035, 90);
  let camera = perspective;
  const feet = [new T.Vector3(), new T.Vector3(), new T.Vector3(), new T.Vector3()];
  const floorOffset = new T.Vector2();
  const skeleton = Object.create(null);
  const edges = [], library = [], bars = [], cache = new Map();
  const views = {orbit:[-.84,.18,.55], front:[0,.066,1], side:[-1,.066,0], back:[0,.066,-1]};
  let renderer, controls, activeAction, mixer, root, glbBuffer;
  let sun, rim, gridUniform, fitDistance=4.5, width=0, height=0, dpr=1;
  let previousTime=0, lastShown=-1, dirty=true, sceneReady=false;
  const state = {
    clip:null, index:-1, seconds:0, speed:1, playing:false, cycles:0, repeat:true,
    view:'orbit', bones:false, trails:false, grid:true, focusMode:false, stats:null,
  };
  const V = (x=0,y=0,z=0) => new T.Vector3(x,y,z);
  const point = (name, x=0, y=0, z=0) => V(x,y,z).applyMatrix4(skeleton[name].matrixWorld);
  function fail(err) {
    $('loading').hidden = false;
    $('loading').classList.add('failed');
    put('loading', 'Die Vorschau konnte nicht geladen werden. ' + (err?.message || String(err)));
    console.error(err);
  }
  function bytesFromModel() {
    const text = $('model').textContent.trim();
    if (Uint8Array.fromBase64) return Uint8Array.fromBase64(text).buffer;
    const raw = atob(text), bytes = new Uint8Array(raw.length);
    for (let i=0; i<raw.length; i++) bytes[i] = raw.charCodeAt(i);
    return bytes.buffer;
  }
  function save() {
    const url = URL.createObjectURL(new Blob([glbBuffer], {type:'model/gltf-binary'}));
    const link = document.createElement('a');
    link.href = url;
    link.download = report.file || 'MotionForge.glb';
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 30000);
  }

  // A small synthetic light tent for the glossy parts of the character.
  function softbox() {
    const w=128, h=64, data=new Float32Array(w*h*4);
    for (let y=0,k=0; y<h; y++) for (let x=0; x<w; x++) {
      const u=x/w, v=y/h;
      const main = (u>.09 && u<.32 && v>.54 && v<.82) ? 3.8 : 0;
      const strip = (u>.66 && u<.71 && v>.36 && v<.85) ? 4.5 : 0;
      const base = .12+.28*v+.22*Math.max(0, v-.4);
      data[k++] = base*.93+main+strip*.69;
      data[k++] = base+main*.98+strip*.9;
      data[k++] = base*1.08+main*.96+strip;
      data[k++] = 1;
    }
    const map = new T.DataTexture(data, w, h, T.RGBAFormat, T.FloatType);
    map.mapping=T.EquirectangularReflectionMapping;
    map.needsUpdate=true;
    return map;
  }
  function ground() {
    const surface = new T.PlaneGeometry(125,125).rotateX(-Math.PI/2);
    const shadow = new T.Mesh(surface, new T.ShadowMaterial({
      color:0x233d4b, opacity:.23, depthWrite:false, transparent:true,
    }));
    shadow.receiveShadow=true;
    shadow.position.y=-.003;
    shadow.renderOrder=1;
    scene.add(shadow);
    // Two continuous contact lobes per shoe. Their extent and strength depend
    // on actual heel/toe height, so they disperse during the flight phase.
    gridUniform = {value:1};
    const material = new T.ShaderMaterial({
      transparent:true, depthWrite:false, toneMapped:false,
      uniforms:{offset:{value:floorOffset}, feet:{value:feet}, showGrid:gridUniform},
      vertexShader:`
        varying vec2 ground;
        void main(){
          ground=position.xz;
          gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.);
        }
      `,
      fragmentShader:`
        varying vec2 ground;
        uniform vec2 offset;
        uniform vec3 feet[4];
        uniform float showGrid;
        float grid(vec2 p,float width){
          vec2 aa=max(fwidth(p),vec2(.0001));
          vec2 dist=abs(fract(p-.5)-.5)/aa;
          vec2 ink=(1.-smoothstep(vec2(.0),vec2(width),dist))*(1.-smoothstep(vec2(.063),vec2(.236),aa));
          return max(ink.x,ink.y);
        }
        float sole(vec3 a,vec3 b){
          vec2 ab=b.xz-a.xz;
          float t=clamp(dot(ground-a.xz,ab)/max(.0001,dot(ab,ab)),0.,1.);
          vec3 center=mix(a,b,t);
          vec2 gap=ground-center.xz;
          float d2=dot(gap,gap), h=max(0.,center.y);
          float r=.052+.28*h, spread=.125+.32*h;
          return .56*exp(-d2/(r*r)-h*24.) + .19*exp(-d2/(spread*spread)-h*7.);
        }
        void main(){
          vec2 uv=ground+offset;
          float fade=1.-smoothstep(1.7,7.5,length(ground));
          float lines=max(.081*grid(uv*4.,1.02),.148*grid(uv,1.22))*fade*showGrid;
          float ao=sole(feet[0],feet[1])+sole(feet[2],feet[3]);
          float pool=.065*exp(-dot(ground*vec2(1.65,1.22),ground*vec2(1.65,1.22)));
          gl_FragColor=vec4(.105,.205,.252,min(.89,lines+ao+pool));
        }
      `,
    });
    const floor = new T.Mesh(surface, material);
    floor.position.y=-.001;
    floor.renderOrder=2;
    scene.add(floor);
  }
  function graphics() {
    // Keep an interactive joint view on machines with WebGL disabled.
    const options={antialias:true, alpha:true, powerPreference:'high-performance'};
    try {
      const gl=canvas.getContext('webgl2',options);
      if (gl) renderer=new T.WebGLRenderer({canvas, context:gl, ...options});
    } catch (e) { console.warn('WebGL 2',e); }
    if (renderer) {
      renderer.outputColorSpace=T.SRGBColorSpace;
      renderer.toneMapping=T.NeutralToneMapping;
      renderer.toneMappingExposure=1.04;
      renderer.shadowMap.enabled=true;
      renderer.shadowMap.type=T.PCFShadowMap;
      renderer.setClearColor(0x000000,0);
      scene.environment=softbox();
      scene.environmentIntensity=.61;
      scene.add(new T.HemisphereLight(0xe4f0ff,0xd1dadf,1.02));
      sun=new T.DirectionalLight(0xfff8ef,2.52);
      sun.castShadow=true;
      sun.shadow.mapSize.set(1024,1024);
      Object.assign(sun.shadow.camera,{near:.15,far:15,left:-1.9,right:1.9,bottom:-1.9,top:1.9});
      sun.shadow.camera.updateProjectionMatrix();
      sun.shadow.radius=4;
      sun.shadow.bias=-.00015;
      sun.shadow.normalBias=.007;
      sun.target.position.y=.87;
      rim=new T.DirectionalLight(0xcde6ff,2.75);
      scene.add(sun,sun.target,rim);
      ground();
      canvas.addEventListener('webglcontextrestored',()=>{ dirty=true; });
    } else {
      $('fallback').hidden=false;
      $('bones').disabled=true;
      pressed($('bones'),true);
      state.bones=true;
    }
    controls=new T.OrbitControls(camera,canvas);
    controls.enablePan=false;
    controls.enableDamping=true;
    controls.dampingFactor=.15;
    controls.rotateSpeed=.75;
    controls.minPolarAngle=.13;
    controls.maxPolarAngle=Math.PI/2-.012;
    controls.minDistance=1.25;
    controls.maxDistance=18;
    controls.minZoom=.42;
    controls.maxZoom=3.6;
    controls.target.set(0,.92,0);
    controls.addEventListener('change',()=>{ dirty=true; });
    canvas.addEventListener('pointermove',event=>{
      if (!event.buttons) return;
      $('hint').style.opacity='0';
      markView('orbit');
    });
  }
  function markView(view) {
    state.view=view;
    all('[data-view]').forEach(b=>pressed(b,b.dataset.view===view));
    $('mobileView').value=view;
  }
  function setView(view) {
    if (!(Object.hasOwn(views,view))) view='orbit';
    markView(view);
    // Flush inertia, then snap exactly to the chosen reference angle.
    controls.enableDamping=false;
    controls.update();
    camera=view==='orbit'?perspective:orthographic;
    controls.object=camera;
    camera.zoom=1;
    camera.updateProjectionMatrix();
    camera.position.copy(V(...views[view]).normalize().multiplyScalar(fitDistance).add(controls.target));
    controls.update();
    controls.enableDamping=true;
    dirty=true;
  }
  function frameSubject() {
    if (!height || !width) return;
    const span=state.stats?.span || 1.84;
    const compact=width<620 && height>480;
    const current=camera.position.clone().sub(controls.target);
    const zoomFactor=clamp(current.length()/fitDistance,.3,3);
    // Frame the entire take once, so a jump never causes a zoom or bob.
    const tan=Math.tan(perspective.fov*Math.PI/360);
    const halfWidth=state.stats?.halfWidth || 1.0;
    const halfHeight=Math.max(span*(compact?.657:.608),halfWidth/perspective.aspect);
    fitDistance=halfHeight/tan;
    // Axis views are orthographic, with a small downward angle to preserve
    // ground visibility while keeping near and far limbs at the same scale.
    orthographic.left=-halfHeight*perspective.aspect;
    orthographic.right=-orthographic.left;
    orthographic.top=halfHeight;
    orthographic.bottom=-halfHeight;
    orthographic.updateProjectionMatrix();
    controls.target.set(0,span*.496,0);
    camera.position.copy(current.normalize().multiplyScalar(fitDistance*zoomFactor).add(controls.target));
    controls.update();
    dirty=true;
  }
  function resize() {
    const w=$('stage').clientWidth, h=$('stage').clientHeight;
    if (!w || !h) return;
    const ratio=Math.min(1.75,window.devicePixelRatio || 1, Math.sqrt(3200000/(w*h)));
    if (w===width && h===height && dpr===ratio) return;
    width=w; height=h; dpr=ratio;
    perspective.aspect=w/h;
    perspective.updateProjectionMatrix();
    if (renderer) {
      renderer.setPixelRatio(ratio);
      renderer.setSize(w,h,false);
    }
    overlay.width=Math.round(width*dpr);
    overlay.height=Math.round(height*dpr);
    ctx.setTransform(dpr,0,0,dpr,0,0);
    frameSubject();
    ruler();
    dirty=true;
  }

  function activate(entry) {
    mixer.stopAllAction();
    activeAction=mixer.clipAction(entry.animation);
    activeAction.reset().setLoop(T.LoopOnce,1).play();
    activeAction.paused=true;
    activeAction.clampWhenFinished=true;
  }
  const items = new Map(), itemQ = new T.Quaternion(), itemP = new T.Vector3();
  const stages = new Map();
  function objectMesh(obj) {
      const g = new T.Group();
      const mats = obj.materials.map(m => new T.MeshStandardMaterial({
        color:m.color,roughness:m.roughness,metalness:m.metallic,side:T.DoubleSide
      }));
      for (const part of obj.parts) {
        const geom = new T.BufferGeometry();
        geom.setAttribute('position',new T.Float32BufferAttribute(part.positions,3));
        geom.setAttribute('normal',new T.Float32BufferAttribute(part.normals,3));
        geom.setIndex(part.triangles);
        const mesh = new T.Mesh(geom,mats[part.material]);
        mesh.castShadow = mesh.receiveShadow = true;
        g.add(mesh);
      }
      g.visible=false;
      return g;
  }
  function makeProps() {
    for (const clip of clips) if (clip.stage) {
      const g=objectMesh(clip.stage);
      scene.add(g);
      stages.set(clip,g);
    }
    for (const [kind,obj] of Object.entries(report.props||{})) {
      const g=objectMesh(obj);
      root.add(g);
      items.set(kind,g);
    }
  }
  function pose(seconds) {
    activeAction.time=clamp(seconds,0,activeAction.getClip().duration);
    mixer.update(0);
    const prop=state.clip?.prop;
    for(const [kind,g] of items) {
      g.visible=kind===prop?.model;
      if(!g.visible) continue;
      const times=prop.transforms,u=clamp(seconds*fps,0,times.length-1);
      const k=Math.floor(u),a=times[k],b=times[Math.min(times.length-1,k+1)];
      g.position.fromArray(a).lerp(itemP.fromArray(b),u-k);
      g.quaternion.fromArray(a,3).slerp(itemQ.fromArray(b,3),u-k);
    }
    // The exported in-place clip stores world travel in its sidecar.
    // Reapply vertical travel here to preview the climb at its original height.
    const clip=state.clip,base=clip?.terrain?.base || 0;
    let rise=0;
    if (clip?.in_place && clip.trajectory?.length) {
      const path=clip.trajectory,u=clamp(seconds/clip.duration,0,1)*(path.length-1);
      const n=Math.floor(u),a=path[n][1],b=path[Math.min(n+1,path.length-1)][1];
      rise=a+(b-a)*(u-n);
    }
    rig.position.set(-root.position.x,rise-base,-root.position.z);
    rig.updateMatrixWorld(true);
  }
  function trajectory(clip, seconds) {
    const p=clip.trajectory;
    if (!p?.length) return V(root.position.x,0,root.position.z);
    const u=clamp(seconds/clip.duration,0,1)*(p.length-1);
    const i=Math.floor(u), j=Math.min(i+1,p.length-1);
    const a=p[i], b=p[j], s=u-i;
    return V(a[0]+(b[0]-a[0])*s,0,a[2]+(b[2]-a[2])*s);
  }
  function inspect(entry) {
    if (cache.has(entry)) return cache.get(entry);
    const clip=entry.clip;
    // Cache one trail and one fixed camera volume per clip. The trajectory
    // is added back for in-place exports when the report provides it.
    const count=Math.max(2,Math.min(240,entry.last));
    const tracks=[[],[]];
    let span=1.83, halfWidth=.83, start, end;
    for (let i=0;i<=count;i++) {
      const t=clip.duration*i/count;
      pose(t);
      const path=trajectory(clip,t);
      if (i===0) start=path.clone();
      if (i===count) end=path.clone();
      span=Math.max(span,point('Head').y+.224);
      for (const [j,side] of ['Left','Right'].entries()) {
        const toe=point(side+'Toes',0,0,sole.tip);
        const wrist=point(side+'Hand',0,-.11,0);
        halfWidth=Math.max(halfWidth,.14+Math.hypot(toe.x,toe.z),.14+Math.hypot(wrist.x,wrist.z));
        span=Math.max(span,wrist.y+.13);
        tracks[j].push(toe.add(path));
      }
    }
    const stats={span,halfWidth,tracks,delta:end.sub(start)};
    cache.set(entry,stats);
    return stats;
  }
  function thumbnail(entry) {
    activate(entry);
    const nodes=['Head','Neck','Hips','LeftUpperArm','LeftLowerArm','LeftHand','RightUpperArm',
      'RightLowerArm','RightHand','LeftUpperLeg','LeftLowerLeg','LeftFoot','LeftToes',
      'RightUpperLeg','RightLowerLeg','RightFoot','RightToes'];
    const lines=[[3,4,5],[6,7,8],[9,10,11,12],[13,14,15,16],[0,1,2],[3,6],[9,2,13]];
    let best=-Infinity, points=[];
    for (let i=0;i<=10;i++) {
      pose(entry.clip.duration*i/10);
      const p=nodes.map(name=>{
        const v=point(name);
        return [.52*v.x+.85*v.z,v.y];
      });
      const value=Math.abs(p[11][0]-p[15][0])+.71*Math.abs(p[5][0]-p[8][0])
        +Math.abs(p[11][1]-p[15][1])+.32*(p[0][1]-.5*(p[11][1]+p[15][1]))
        +Math.max(0,p[5][1]-p[3][1],p[8][1]-p[6][1])+1.3*Math.min(p[11][1],p[15][1]);
      if (value>best) { points=p; best=value; }
    }
    const xs=points.map(p=>p[0]), ys=points.map(p=>p[1]);
    const minX=Math.min(...xs), maxX=Math.max(...xs), minY=Math.min(...ys), maxY=Math.max(...ys);
    const s=Math.min(32/(maxX-minX),33/(maxY-minY)), midX=(minX+maxX)/2;
    const q=points.map(p=>[(19+(p[0]-midX)*s).toFixed(2),(39-(p[1]-minY)*s).toFixed(2)]);
    const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');
    svg.setAttribute('viewBox','0 0 38 44');
    svg.setAttribute('aria-hidden','true');
    svg.classList.add('thumb');
    svg.innerHTML=lines.map((indices,i)=>'<polyline points="'+indices.map(k=>q[k].join(',')).join(' ')+
      '" stroke-width="'+(i===4?3.5:2.25)+'" opacity="'+((i===1||i===3)?.57:1)+'"/>').join('')+
      '<circle cx="'+q[0][0]+'" cy="'+(Number(q[0][1])-1.1)+'" r="2.85" fill="currentColor" stroke="none"/>';
    return svg;
  }
  function addClip(clip, animation, index) {
    const entry={clip,animation,last:Math.round(clip.duration*fps)};
    const label=clip.label || clip.name;
    const button=document.createElement('button');
    entry.button=button;
    button.className='clip';
    button.setAttribute('aria-label',label);
    button.title=label+' · '+(clip.loop?'Zyklus':'Einzelbewegung');
    button.append(thumbnail(entry));
    const info=document.createElement('span'), name=document.createElement('span'), sub=document.createElement('span');
    name.className='label'; name.textContent=label;
    sub.className='sub'; sub.textContent=fmt(clip.duration)+' s';
    if (Number.isFinite(clip.speed) && Math.abs(clip.speed)>.001) {
      sub.append(document.createElement('i'),document.createTextNode(fmt(clip.speed)+' m/s'));
    }
    info.append(name,sub);
    button.append(info);
    button.insertAdjacentHTML('beforeend','<svg class="mode" aria-hidden="true"><use href="#i-'+
      (clip.loop?'repeat':'once')+'"/></svg>');
    button.addEventListener('click',()=>selectClip(index,true));
    $('library').append(button);
    $('mobileClip').add(new Option(label,String(index)));
    library.push(entry);
  }
  function listRange() {
    const list=$('library'), box=list.getBoundingClientRect();
    const first=library.findIndex(c=>c.button.getBoundingClientRect().top>=box.top-1);
    let last=library.length-1;
    while (last>0 && library[last].button.getBoundingClientRect().bottom>box.bottom+1)last--;
    return {box,first:Math.max(0,first),last};
  }
  function showRange() {
    const list=$('library');
    if(!list.clientHeight || !library.length)return;
    const max=list.scrollHeight-list.clientHeight;
    $('listPages').hidden=max<=1;
    if(max<=1) {put('count',two(library.length));return;}
    const {first,last}=listRange();
    const range=first<last?(first+1)+'–'+(last+1):String(first+1);
    put('count',range+'/'+library.length);
    $('listUp').disabled=list.scrollTop<=1;
    $('listDown').disabled=list.scrollTop>=max-1;
  }
  function pageList(direction) {
    const list=$('library');
    if(!list.clientHeight)return;
    const {box,first,last}=listRange();
    const entry=library[direction>0?last+1:first-1];
    let offset=direction*list.clientHeight;
    if(entry) {
      const rect=entry.button.getBoundingClientRect();
      const gap=direction>0?rect.top-box.top:rect.bottom-box.bottom;
      if(gap*direction>4)offset=gap;
    }
    list.scrollBy({top:offset,behavior:matchMedia('(prefers-reduced-motion: reduce)').matches?'auto':'smooth'});
  }
  function metric(n) {
    if (!Number.isFinite(n)) return '–';
    if (n>0 && n<.001) return '< 0,001 mm';
    return fmt(n,n>0 && n<.1?3:2)+' mm';
  }
  function showReport() {
    const clip=state.clip, m=clip.metrics||{}, list=$('readings');
    const label=clip.label||clip.name;
    put('reportTitle','Messwerte · '+label);
    put('reportFile',clip.name+' / '+(clip.in_place?'Auf der Stelle':'Root Motion'));
    list.replaceChildren();
    function row(name,value,main=false) {
      const term=document.createElement('dt'), data=document.createElement('dd');
      term.textContent=name; data.textContent=value;
      if (main) data.className='main';
      list.append(term,data);
    }
    row('Dauer',fmt(clip.duration,3)+' s');
    row('Abtastung',(library[state.index].last+1)+' Bilder · '+fps+' Hz');
    if (Number.isFinite(clip.distance)) row('Zurückgelegter Weg',fmt(clip.distance,3)+' m');
    if (Number.isFinite(clip.speed)) row('Mittleres Tempo',fmt(clip.speed)+' m/s');
    const fields=[
      ['Fußrutschen','slip_mm',true],
      ['Eindringtiefe','penetration_mm',true],
      ['Fußrutschen in Schlüsselbildern','key_slip_mm'],
      ['Eindringtiefe in Schlüsselbildern','key_penetration_mm'],
      ['Höhenfehler beim Kontakt','contact_height_error_mm'],
      ['Handgelenk zum Ziel','wrist_mm'],
      ['Abstand der Griffpunkte','grip_mm'],
      ['Hüftversatz am Übergang','seam_mm'],
    ];
    for (const [title,key,main] of fields) if (Number.isFinite(m[key])) row(title,metric(m[key]),main);
    if (Number.isFinite(m.flight_vertical_rmse_mps2)) row('Freier Fall · RMS',fmt(m.flight_vertical_rmse_mps2,3)+' m/s²');
    if (Number.isFinite(m.seam_deg)) row('Winkel am Übergang',fmt(m.seam_deg,3)+'°');
    if (Number.isFinite(m.max_step_deg)) row('Größte Winkeländerung je Bild',fmt(m.max_step_deg)+'°');
    if (Number.isFinite(m.knee_min_deg) && Number.isFinite(m.knee_max_deg)) {
      row('Bewegungsumfang der Knie',fmt(m.knee_min_deg,1)+'° – '+fmt(m.knee_max_deg,1)+'°');
    }
    const n=report.subdivisions;
    const sub=n>1?' Die Prüfung schließt '+(n-1)+' Zwischenpositionen je Bildintervall ein.':'';
    put('method','Die Messungen beziehen sich auf die Bewegungsdaten der GLB. Für den Bodenkontakt zählen die Messpunkte an Ferse, Ballen und Zehenspitze. Die sichtbare Schuhoberfläche kann davon abweichen.'+sub);
    openDialog($('report'));
  }
  function selectClip(index, play) {
    if (!library[index]) return;
    const entry=library[index], clip=entry.clip;
    state.index=index;
    state.clip=clip;
    state.seconds=state.cycles=0;
    state.repeat=Boolean(clip.loop);
    activeAction=null;
    activate(entry);
    state.stats=inspect(entry);
    pose(0);
    frameSubject();
    library.forEach((c,i)=>c.button.setAttribute('aria-current',String(i===index)));
    entry.button.scrollIntoView({block:'nearest'});
    $('mobileClip').value=String(index);
    put('current',clip.label||clip.name);
    put('clipMeta',two(index+1)+' / '+two(clips.length)+'  ·  '+(clip.in_place?'Auf der Stelle':'Root Motion'));
    put('slip',metric(clip.metrics?.slip_mm));
    put('depth',metric(clip.metrics?.penetration_mm));
    put('duration',fmt(clip.duration));
    put('last',entry.last);
    $('seek').max=String(entry.last);
    pressed($('repeat'),state.repeat);
    lastShown=-1;
    lanes();
    ruler();
    playing(play);
    dirty=true;
  }
  function lanes() {
    bars.length=0;
    const clip=state.clip;
    for (const [side,id] of [['left','laneL'],['right','laneR']]) {
      $(id).replaceChildren();
      for (const [a,b] of clip.contacts?.[side]||[]) {
        const block=document.createElement('i');
        block.style.left=pct(a/clip.duration);
        block.style.right=pct(1-b/clip.duration);
        $(id).append(block);
        bars.push([block,a,b]);
      }
    }
  }
  function ruler() {
    if (!state.clip) return;
    const ruler=$('ruler'), w=Math.max(1,ruler.clientWidth);
    ruler.replaceChildren();
    const duration=state.clip.duration;
    const unit=Math.max(.001,duration*64/w);
    const base=10**Math.floor(Math.log10(unit));
    const step=[1,2,2.5,5,10].find(v=>v*base>=unit)*base;
    const subdivisions=Math.abs(step/base-2.5)<.001?5:4;
    const count=Math.ceil(duration/step*subdivisions-.00001);
    for (let i=0;i<=count;i++) {
      const end=i===count, scale=end?1:i*step/subdivisions/duration, tick=document.createElement('i');
      tick.style.left=pct(scale);
      if (end || i%subdivisions===0) {
        tick.className='major';
        if (end || i===0 || (1-scale)*w>54) {
          const label=document.createElement('span');
          label.style.left=pct(scale);
          label.textContent=fmt(duration*scale)+(end?' s':'');
          if (i===0 || end) label.className=i===0?'start':'end';
          ruler.append(label);
        }
      }
      ruler.append(tick);
    }
  }
  function clock() {
    const seconds=state.seconds, frame=Math.round(seconds*fps);
    $('cursor').style.left=pct(seconds/state.clip.duration);
    if (frame===lastShown) return;
    lastShown=frame;
    $('seek').value=String(frame);
    $('seek').setAttribute('aria-valuetext','Bild '+frame+', '+fmt(seconds)+' Sekunden');
    put('elapsed',fmt(seconds));
    put('frame',frame);
    for (const [block,a,b] of bars) block.classList.toggle('live',inside(a,b,seconds));
  }
  function playing(on) {
    if (on && state.seconds>=state.clip.duration) state.seconds=state.cycles=0;
    state.playing=Boolean(on);
    const label=on?'Pause':'Abspielen';
    $('play').setAttribute('aria-label',label);
    $('play').title=label+' (Leertaste)';
    icon('play',on?'pause':'play');
    previousTime=0;
    dirty=true;
  }
  function seek(frame) {
    playing(false);
    const last=library[state.index].last;
    state.seconds=frame>=last?state.clip.duration:Math.max(0,frame)/fps;
    dirty=true;
  }
  function step(dir) {
    let frame=Math.round(state.seconds*fps)+dir;
    const last=library[state.index].last;
    if (state.repeat && last>1) {
      if (frame>last) { frame=1; state.cycles++; }
      if (frame<0) { frame=last-1; state.cycles--; }
    }
    seek(frame);
  }
  function stepContact(dir) {
    const last=library[state.index].last, frame=Math.round(state.seconds*fps);
    const targets=[0,last];
    for (const [,enter,exit] of bars) targets.push(Math.round(enter*fps),Math.round(exit*fps));
    const next=targets.filter(t=>dir*(t-frame)>0);
    if (next.length) seek(dir===1?Math.min(...next):Math.max(...next));
    else if (state.repeat) seek(dir===1?0:last);
    else playing(false);
  }
  function advance(dt) {
    if (!state.playing) return;
    state.seconds+=dt*state.speed;
    const d=state.clip.duration;
    if (state.seconds>=d) {
      if (state.repeat) {
        state.cycles+=Math.floor(state.seconds/d);
        state.seconds%=d;
      } else {
        state.seconds=d;
        playing(false);
      }
    }
    dirty=true;
  }
  function toggle(key) {
    if ($(key).disabled) return;
    state[key]=!state[key];
    pressed($(key),state[key]);
    if (key==='trails') $('probe').hidden=!state.trails;
    if (key==='focusMode') {
      document.body.classList.toggle('focus',state.focusMode);
      icon(key,state.focusMode?'unfocus':'focus');
      $(key).title=state.focusMode?'Großansicht verlassen (F)':'Großansicht (F)';
      resize();
    }
    dirty=true;
  }
  function setSpeed(n) {
    if (![.25,.5,1,1.5].includes(n)) return;
    state.speed=n;
    all('[data-speed]').forEach(b=>pressed(b,Number(b.dataset.speed)===n));
  }
  function openDialog(dialog) {
    if (state.playing) {
      playing(false);
      dialog.addEventListener('close',()=>playing(true),{once:true});
    }
    dialog.showModal();
  }
  function bind() {
    $('listUp').onclick=()=>pageList(-1);
    $('listDown').onclick=()=>pageList(1);
    $('library').addEventListener('scroll',showRange,{passive:true});
    new ResizeObserver(()=>{
      if($('library').clientHeight)library[state.index]?.button.scrollIntoView({block:'nearest'});
      showRange();
    }).observe($('library'));
    $('save').disabled=false;
    $('save').onclick=save;
    $('measurements').disabled=false;
    $('measurements').onclick=showReport;
    $('help').onclick=()=>openDialog($('guide'));
    $('close').onclick=()=>$('guide').close();
    $('closeReport').onclick=()=>$('report').close();
    for (const dialog of [$('guide'),$('report')]) dialog.addEventListener('click',event=>{
      if (event.target===dialog) {
        const r=dialog.getBoundingClientRect();
        if (event.clientX<r.left || event.clientX>r.right || event.clientY<r.top || event.clientY>r.bottom) dialog.close();
      }
    });
    $('play').onclick=()=>playing(!state.playing);
    $('prev').onclick=()=>step(-1);
    $('next').onclick=()=>step(1);
    for (const key of ['repeat','bones','trails','grid','focusMode']) $(key).onclick=()=>toggle(key);
    all('[data-view]').forEach(b=>b.onclick=()=>setView(b.dataset.view));
    all('[data-speed]').forEach(b=>b.onclick=()=>setSpeed(Number(b.dataset.speed)));
    $('mobileClip').onchange=e=>selectClip(Number(e.target.value),true);
    $('mobileView').onchange=e=>setView(e.target.value);
    $('seek').addEventListener('input',e=>seek(Number(e.target.value)));
    $('seek').addEventListener('pointerdown',()=>playing(false));
    document.addEventListener('keydown',e=>{
      if (e.altKey || e.ctrlKey || e.metaKey || $('guide').open || $('report').open || e.target instanceof HTMLSelectElement) return;
      switch (e.key.toLowerCase()) {
        case ' ': if (!e.repeat) playing(!state.playing); break;
        case 'arrowright': e.shiftKey?stepContact(1):step(1); break;
        case 'arrowleft': e.shiftKey?stepContact(-1):step(-1); break;
        case 'arrowup': selectClip((state.index+library.length-1)%library.length,true); break;
        case 'arrowdown': selectClip((state.index+1)%library.length,true); break;
        case 'pageup': pageList(-1); break;
        case 'pagedown': pageList(1); break;
        case 'home': seek(0); break;
        case 'end': seek(library[state.index].last); break;
        case 'escape': if (state.focusMode) toggle('focusMode'); break;
        case '?': openDialog($('guide')); break;
        case 'm': showReport(); break;
        case 's': toggle('bones'); break;
        case 'b': toggle('trails'); break;
        case 'g': toggle('grid'); break;
        case 'f': toggle('focusMode'); break;
        case 'r': toggle('repeat'); break;
        default:
          if (/^[1-9]$/.test(e.key) && Number(e.key)<=library.length) selectClip(Number(e.key)-1,true);
          else return;
      }
      e.preventDefault();
    });
    document.addEventListener('visibilitychange',()=>{previousTime=0;});
    new ResizeObserver(resize).observe($('stage'));
    window.addEventListener('resize',resize);
  }

  // The analysis overlay is projected through the very same camera as the skin.
  function screen(v) {
    const p=v.clone().project(camera);
    if (!Number.isFinite(p.x) || p.z>1 || p.z< -1) return null;
    return [(1+p.x)*width*.5,(1-p.y)*height*.5,p.z];
  }
  function line(a,b,color,size) {
    if (!a || !b) return;
    ctx.beginPath(); ctx.moveTo(a[0],a[1]); ctx.lineTo(b[0],b[1]);
    ctx.lineWidth=size; ctx.strokeStyle=color; ctx.stroke();
  }
  function disc(p,r,fill,stroke,sw=1) {
    if (!p) return;
    ctx.beginPath(); ctx.arc(p[0],p[1],r,0,Math.PI*2);
    ctx.fillStyle=fill; ctx.fill();
    if (stroke) { ctx.lineWidth=sw; ctx.strokeStyle=stroke; ctx.stroke(); }
  }
  function drawSkeleton() {
    const positions={};
    for (const name in skeleton) if (name!=='Root') positions[name]=screen(point(name));
    const size=clamp(height/580,.7,1.65), base='#11252d', light='#ecf9fa';
    const segments=edges.map(([a,b])=>[positions[a],positions[b],b])
      .filter(e=>e[0]&&e[1]).sort((a,b)=>b[0][2]+b[1][2]-a[0][2]-a[1][2]);
    for (const [a,b,name] of segments) {
      const color=name.startsWith('Left')?leftColor:name.startsWith('Right')?rightColor:light;
      line(a,b,base,renderer?4.8*size:10*size);
      line(a,b,color,renderer?2.3*size:5.7*size);
    }
    for (const [name,p] of Object.entries(positions)) {
      const color=name.startsWith('Left')?leftColor:name.startsWith('Right')?rightColor:light;
      disc(p,(renderer?3.35:5.6)*size,color,base,1.35*size);
    }
    if (!renderer) {
      const center=screen(point('Head',0,.096,0));
      const edge=screen(point('Head',0,.205,0));
      if (center && edge) disc(center,Math.hypot(center[0]-edge[0],center[1]-edge[1]),base,light,2);
    }
  }
  function drawPaths(position) {
    const {tracks,delta}=state.stats;
    const phase=state.seconds/state.clip.duration;
    const adjacent=state.clip.loop && delta.length()>.05;
    for (const [index,points] of tracks.entries()) {
      const color=index?rightColor:leftColor;
      for (let cycle=adjacent?-1:0;cycle<=(adjacent?1:0);cycle++) {
        let last=null;
        const shift=delta.clone().multiplyScalar(cycle).sub(position);
        for (let j=0;j<points.length;j++) {
          const progress=cycle+j/(points.length-1);
          const alpha=adjacent?clamp(1.15-Math.abs(phase-progress)*1.3,0,1):1;
          const p=alpha>0?screen(points[j].clone().add(shift)):null;
          if (p && last) {
            ctx.globalAlpha=alpha*.86;
            line(last,p,'#193946b8',4.1);
            line(last,p,color,2.2);
          }
          last=p;
        }
      }
      ctx.globalAlpha=1;
      const side=index?'Right':'Left', short=side[0];
      // Canonical Motion Forge contact markers. Read the actual FK pose,
      // not the solver's target. Negative values remain visible for diagnosis.
      const heel=point(side+'Foot',0,-sole.height,sole.heel);
      const ball=point(side+'Toes'), tip=point(side+'Toes',0,0,sole.tip);
      const lowest=Math.min(...[heel,ball,tip].map(pt=>pt.y-supportHeight(pt,position)))*1000;
      const key=side.toLowerCase(), markers=state.clip.markers?.[key];
      const active=ranges=>(ranges||[]).some(([a,b])=>inside(a,b,state.seconds));
      const touching=active(state.clip.contacts?.[key]);
      const dots=markers?[active(markers.heel),active(markers.ball),active(markers.tip)]
        :[heel,ball,tip].map(v=>v.y<.001);
      const mark=!touching?'Frei':dots[0]?(dots[1]?'Sohle':'Ferse'):dots[1]?'Ballen':dots[2]?'Spitze':'Wechsel';
      put('phase'+short,mark);
      put('clearance'+short,fmt(Math.abs(lowest)<.05?0:lowest,1)+' mm');
      disc(screen(tip),4.7,color,'#142d37',1.6);
      if (touching) {
        for (const [k,v] of [heel,ball,tip].entries()) if (dots[k]) {
          disc(screen(v),3.6,'#193946',color,2);
        }
      }
    }
  }
  // Show the actual sight line and its authored target while inspecting contacts.
  // Both are evaluated in the current pose, including any root yaw.
  function drawAim() {
    const prop=state.clip?.prop, aim=prop?.aim, model=items.get(prop?.model);
    if (!aim || !model || !aim.targets.length) return;
    const k=clamp(state.seconds*fps,0,aim.targets.length-1);
    const i=Math.floor(k), t=k-i, a=aim.targets[i], b=aim.targets[Math.min(i+1,aim.targets.length-1)];
    const strength=a[3]*(1-t)+b[3]*t;
    if (strength<.01) return;
    const origin=V().fromArray(aim.origin).applyMatrix4(model.matrixWorld);
    const axis=V().fromArray(aim.axis).transformDirection(model.matrixWorld);
    const target=V().fromArray(a).lerp(V().fromArray(b),t).applyMatrix4(root.matrixWorld);
    const end=origin.clone().addScaledVector(axis,Math.max(.05,target.distanceTo(origin)));
    const from=screen(origin), to=screen(end), marker=screen(target);
    ctx.save();
    ctx.globalAlpha=Math.min(1,strength*.90);
    ctx.setLineDash([6,5]);
    line(from,to,'#0e2939',3.3);
    line(from,to,'#e2c858',1.7);
    ctx.setLineDash([]);
    disc(from,3,'#e2c858','#0e2939',1.2);
    disc(marker,7,'#102a38ae','#ffd868',1.7);
    disc(to,2.4,'#fff2cb','#0e2939',1.);
    ctx.restore();
  }
  function supportHeight(point,travel) {
    const land=state.clip.terrain;
    if(!land) return 0;
    let h=0;
    for(const box of land.boxes||[]) {
      const [x,y,z]=box.center,[w,d]=box.size;
      const a=(box.yaw||0)*Math.PI/180,c=Math.cos(a),s=Math.sin(a);
      const dx=point.x+travel.x-x,dz=point.z+travel.z-z;
      if(Math.abs(c*dx-s*dz)<=w*.5+1e-7 && Math.abs(s*dx+c*dz)<=d*.5+1e-7)
        h=Math.max(h,y-(land.base||0));
    }
    return h;
  }
  function drawStageOutline(position) {
    const land=state.clip.terrain;
    for(const box of land?.boxes||[]) {
      const [x,y,z]=box.center,[w,d]=box.size,h=y-(land.base||0);
      const a=(box.yaw||0)*Math.PI/180,c=Math.cos(a),s=Math.sin(a);
      const corners=[[-1,-1],[-1,1],[1,1],[1,-1]].map(([u,v])=>
        V(x-position.x+(u*w*c+v*d*s)*.5,h,z-position.z+(-u*w*s+v*d*c)*.5));
      corners.forEach((v,j)=>{
        line(screen(v),screen(corners[(j+1)%4]),'#5ad6c7',2);
        line(screen(v),screen(V(v.x,0,v.z)),'#6294a5',1);
      });
    }
  }
  function fallbackGrid() {
    if (!state.grid) return;
    for (let axis=0;axis<2;axis++) {
      const shift=axis?floorOffset.y:floorOffset.x;
      for (let j=-24;j<=24;j++) {
        const value=j*.25-shift;
        let last=null;
        for (let k=-24;k<=24;k++) {
          const p=screen(axis?V(k*.25,0,value):V(value,0,k*.25));
          line(last,p,j%4===0?'#384d5d42':'#384d5d20',1);
          last=p;
        }
      }
    }
  }
  function draw() {
    pose(state.seconds);
    const p=trajectory(state.clip,state.seconds);
    const cycles=state.clip.loop?state.cycles:0, delta=state.stats.delta;
    // The grid repeats at exactly 1 m. Modulo keeps shader precision stable
    // after hours of playback while the track crosses a loop boundary.
    floorOffset.set((p.x+cycles*delta.x)%1,(p.z+cycles*delta.z)%1);
    camera.updateMatrixWorld();
    for(const [clip,stage] of stages) {
      stage.visible=clip===state.clip;
      if(stage.visible) stage.position.set(-p.x,0,-p.z);
    }
    if (renderer) {
      const azimuth=controls.getAzimuthalAngle();
      sun.position.set(4.1*Math.sin(azimuth-.83),6,4.1*Math.cos(azimuth-.83));
      rim.position.set(3.2*Math.sin(azimuth+2.35),2.9,3.2*Math.cos(azimuth+2.35));
      gridUniform.value=state.grid?1:0;
      for (const [i,side] of ['Left','Right'].entries()) {
        feet[2*i].copy(point(side+'Foot',0,-sole.height,sole.heel*.84));
        feet[2*i+1].copy(point(side+'Toes',0,0,sole.tip*.72));
      }
      renderer.render(scene,camera);
    }
    ctx.clearRect(0,0,width,height);
    ctx.lineCap=ctx.lineJoin='round';
    if (!renderer) { fallbackGrid(); drawStageOutline(p); }
    if (state.trails) {drawPaths(p);drawAim();}
    if (state.bones) drawSkeleton();
    clock();
  }
  function tick(now) {
    if (!sceneReady) return;
    const dt=previousTime?clamp((now-previousTime)/1000,0,.25):0;
    previousTime=now;
    advance(dt);
    controls.update();
    if (dirty) {
      dirty=false;
      draw();
    }
  }
  async function start() {
    glbBuffer=bytesFromModel();
    const gltf=await new T.GLTFLoader().parseAsync(glbBuffer,'');
    gltf.scene.traverse(node=>{
      if (node.isBone) skeleton[node.name]=node;
      if (node.isMesh) {
        node.castShadow=node.receiveShadow=true;
        node.frustumCulled=false;
      }
    });
    root=skeleton.Root;
    for (const name of ['Root','Hips','Head','LeftFoot','RightFoot','LeftToes','RightToes']) {
      if (!skeleton[name]) throw Error('Gelenk '+name+' fehlt.');
    }
    for (const bone of Object.values(skeleton)) {
      if (bone.parent?.isBone && bone.parent!==root) edges.push([bone.parent.name,bone.name]);
    }
    makeProps();
    rig.add(gltf.scene);
    scene.add(rig);
    mixer=new T.AnimationMixer(gltf.scene);
    graphics();
    for (const [i,clip] of clips.entries()) {
      const animation=gltf.animations.find(item=>item.name===clip.name);
      if (!animation) throw Error('Animation '+clip.name+' fehlt.');
      addClip(clip,animation,i);
    }
    put('rate',fps+' FPS'); put('joints',Object.keys(skeleton).length+' GELENKE');
    put('count',two(clips.length));
    if (query.get('clean')==='1') document.body.classList.add('clean');
    if (query.get('focus')==='1') toggle('focusMode');
    bind();
    resize();
    setView(query.get('view')||'orbit');
    const index=Math.max(0,clips.findIndex(clip=>clip.name===query.get('clip')));
    const autoplay=!matchMedia('(prefers-reduced-motion: reduce)').matches && !query.has('time');
    selectClip(index,autoplay);
    if (query.has('time')) seek(Math.round((Number(query.get('time'))||0)*fps));
    if (query.get('bones')==='1' && renderer) toggle('bones');
    if (query.get('trails')==='1') toggle('trails');
    if (query.get('grid')==='0') toggle('grid');
    if (query.has('speed')) setSpeed(Number(query.get('speed')));
    draw();
    $('loading').hidden=true;
    sceneReady=true;
    // Opt-in same-origin control surface for a motion brief or a frame test.
    // No listener for cross-origin messages and no arbitrary DOM mutation.
    if (query.get('api')==='1') {
      window.motionForge=Object.freeze({
        status() {
          const c=state.clip;
          return {name:c.name, fps, frame:Math.round(fps*state.seconds), last:library[state.index].last,
                  playing:state.playing, trails:state.trails, bones:state.bones, grid:state.grid,
                  speed:state.speed, view:state.view, mesh:Boolean(renderer)};
        },
        play(on=true) {
          if (on && state.seconds>=state.clip.duration) seek(0);
          playing(Boolean(on));
        },
        select(name) {
          const n=library.findIndex(v=>v.clip.name===name);
          if(n<0) throw RangeError('Unknown clip');
          const frame=Math.round(fps*state.seconds);
          selectClip(n,false); seek(frame);
        },
        seek(n) {
          if (!Number.isFinite(n)) throw RangeError('Invalid frame');
          seek(Math.round(n));
        },
        view(name){setView(name);},
        speed(n){if ([.25,.5,1,1.5].includes(n)) setSpeed(n);},
        overlay(name,on){
          if (['grid','trails','bones'].includes(name) && state[name]!==!!on) toggle(name);
        },
      });
    }
    if (renderer) renderer.setAnimationLoop(tick);
    else requestAnimationFrame(function loop(now){tick(now);requestAnimationFrame(loop);});
  }
  start().catch(fail);
})();
