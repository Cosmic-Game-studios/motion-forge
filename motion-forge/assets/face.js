// Sampled facial performance and isolated single-pose editing.
(() => {
  'use strict';
  const $=id=>document.getElementById(id);
  const all=selector=>[...document.querySelectorAll(selector)];
  const put=(id,t)=>{$(id).textContent=t;};
  const fmt=(n,dec=2)=>Number(n).toFixed(dec).replace('.',',');
  const num=n=>String(n).padStart(2,'0');
  const clamp=(n,lo,hi)=>Math.min(hi,Math.max(lo,n));
  const pressed=(el,on)=>el.setAttribute('aria-pressed',String(on));
  const {fps,clips}=JSON.parse($('data').textContent);
  const query=new URLSearchParams(location.search);
  const compact=matchMedia('(max-width:940px)');
  const headings=['yaw','pitch','roll'];
  const angles={front:0,angle:-.69,profile:-1.38};
  const colors=['#4cdac7','#8eb9ff','#ff754c'];
  const state={index:0,clip:null,last:0,seconds:0,playing:false,repeat:true,speed:1,
    changed:{}, memory:null,editor:false,frame:-1,ready:false};
  let prev=0,dirty=true,portrait,controls=[],buttons=[];
  // The number attached to a head control is its comfortable editing range.
  // Larger source rotations are preserved and widen that range automatically.
  const labels={
    eyeBlink:'Lidschluss',eyeSquint:'Augen verengen',eyeWide:'Augen weiten',
    eyeLookIn:'Blick nach innen',eyeLookOut:'Blick nach außen',
    eyeLookUp:'Blick nach oben',eyeLookDown:'Blick nach unten',
    browInnerUp:'Innere Brauen heben',browOuterUp:'Äußere Brauen heben',browDown:'Brauen senken',
    cheekSquint:'Wangen heben',cheekPuff:'Wangen aufblasen',noseSneer:'Nase rümpfen',
    jawOpen:'Kiefer öffnen',jawForward:'Kiefer vorschieben',jawLeft:'Kiefer nach links',jawRight:'Kiefer nach rechts',
    mouthSmile:'Lächeln',mouthFrown:'Mundwinkel senken',mouthDimple:'Grübchen',mouthPucker:'Lippen spitzen',
    mouthFunnel:'Lippen runden',mouthPress:'Lippen pressen',mouthStretch:'Mund breit ziehen',
    mouthUpperUp:'Oberlippe heben',mouthLowerDown:'Unterlippe senken',mouthClose:'Mund schließen',
    mouthLeft:'Mund nach links',mouthRight:'Mund nach rechts',mouthRollLower:'Unterlippe einrollen',
    mouthRollUpper:'Oberlippe einrollen',mouthShrugLower:'Unterlippe anheben',mouthShrugUpper:'Oberlippe anheben',
    tongueOut:'Zunge vorschieben',yaw:'Kopf drehen',pitch:'Kopf nicken',roll:'Kopf neigen',
  };
  const bilateral=new Set('eyeBlink eyeSquint eyeWide eyeLookIn eyeLookOut eyeLookUp eyeLookDown browOuterUp browDown cheekSquint noseSneer mouthSmile mouthFrown mouthDimple mouthPress mouthStretch mouthUpperUp mouthLowerDown'.split(' '));
  const categories=[
    ['Überblick','jawOpen mouthSmile eyeBlink browInnerUp cheekSquint mouthFunnel'],
    ['Augen und Blick','eyeBlink eyeWide eyeSquint eyeLookUp eyeLookDown eyeLookOut eyeLookIn'],
    ['Brauen, Wangen und Nase','browInnerUp browOuterUp browDown cheekSquint cheekPuff noseSneer'],
    ['Mund und Ausdruck','mouthSmile mouthFrown mouthDimple mouthStretch mouthLeft mouthRight'],
    ['Lippen und Sprache','mouthClose mouthFunnel mouthPucker mouthPress mouthUpperUp mouthLowerDown mouthRollLower mouthRollUpper mouthShrugLower mouthShrugUpper tongueOut'],
    ['Kiefer und Kopf','jawOpen jawForward jawLeft jawRight yaw pitch roll'],
  ];
  const angleRanges={yaw:45,pitch:32,roll:30};
  for(const clip of clips)for(const k of headings)for(const x of clip.head[k]||[]) {
    angleRanges[k]=Math.min(119.9,Math.max(angleRanges[k],Math.ceil(Math.abs(x))));
  }
  const currentFrame=()=>Math.round(state.seconds/state.clip.duration*state.last);
  const editing=()=>Object.keys(state.changed).length!==0;
  const has=k=>Object.prototype.hasOwnProperty.call(state.changed,k);
  function sample(track,frame) {
    if (!track?.length) return 0;
    const a=clamp(frame,0,track.length-1);
    const i=Math.floor(a),u=a-i;
    return track[i]+(track[Math.min(i+1,track.length-1)]-track[i])*u;
  }
  function readAt(frame,edited=true) {
    const clip=state.clip,curves=Object.create(null);
    for (const [k,v] of Object.entries(clip.curves)) curves[k]=sample(v,frame);
    const head=headings.map(k=>sample(clip.head[k],frame));
    if (edited)for (const [k,v] of Object.entries(state.changed)) {
      const axis=headings.indexOf(k);
      if (axis<0) curves[k]=v;
      else head[axis]=v;
    }
    return {curves,head};
  }
  function sampleHead(frame,delay) {
    let f=frame-delay*fps;
    if (state.clip.loop) f=(f%state.last+state.last)%state.last;
    return headings.map(k=>has(k)?state.changed[k]:sample(state.clip.head[k],f));
  }
  function save() {
    if (state.playing) seek(currentFrame());
    const value=readAt(currentFrame());
    const rounded=n=>Math.round(n*1e5)/1e5;
    const pose={curves:{},head:value.head.map(n=>clamp(rounded(n),-119.99999,119.99999))};
    for(const [k,v] of Object.entries(value.curves)) if (rounded(v)!==0) pose.curves[k]=rounded(v);
    const url=URL.createObjectURL(new Blob([JSON.stringify(pose,null,2)+'\n'],{type:'application/json'}));
    const link=document.createElement('a');
    link.href=url;
    link.download=state.clip.name.replace(/[^A-Za-z0-9_-]/g,'_')+'_Pose_'+String(currentFrame()).padStart(4,'0')+'.json';
    link.click();
    setTimeout(()=>URL.revokeObjectURL(url),30000);
  }
  function showEditor(on) {
    state.editor=Boolean(on);
    document.body.classList.toggle('noEditor',!on);
    if (on && compact.matches && state.ready && state.playing) seek(currentFrame());
    pressed($('editorBtn'),Boolean(on));
    if (on) syncSliders(readAt(currentFrame()));
    requestAnimationFrame(()=>{portrait?.resize();chart();});
  }
  function editStatus() {
    const active=editing();
    document.body.classList.toggle('editing',active);
    put('editMode',active?'Eigene Pose · Bild '+currentFrame():state.playing?'Regler folgen dem Clip':'Clip pausiert · Bild '+currentFrame());
    $('original').disabled=!active;
    $('recall').disabled=!state.memory || active;
    put('editNote',active?'Speichere die Pose als JSON. Beim Abspielen läuft wieder der ursprüngliche Clip.':
      'Ein Regler pausiert den Clip. Links und rechts beziehen sich auf die Figur.');
    if ($('detail')) put('takeName',active?'Eigene Pose · Bild '+currentFrame():Object.keys(state.clip.curves).length+' aktive Kanäle');
  }
  function remember() {
    if (editing()) state.memory={index:state.index,frame:currentFrame(),changed:{...state.changed}};
    editStatus();dirty=true;
  }
  function change(key,name,value) {
    if (!editing()) seek(currentFrame());
    state.changed[key]=value;
    const paired=$('paired').checked && bilateral.has(name);
    if (paired) {
      const side=key.endsWith('Left')?'Left':'Right',other=side==='Left'?'Right':'Left';
      const opposite=name==='eyeLookIn'?'eyeLookOut':name==='eyeLookOut'?'eyeLookIn':null;
      state.changed[(opposite||name)+other]=value;
      if(opposite) {
        state.changed[name+other]=0;
        state.changed[opposite+side]=0;
      }
    }
    remember();
  }
  function clearControl(name,keys) {
    for(const key of keys) delete state.changed[key];
    if ($('paired').checked && (name==='eyeLookIn' || name==='eyeLookOut')) {
      for (const key of ['eyeLookInLeft','eyeLookOutLeft','eyeLookInRight','eyeLookOutRight'])delete state.changed[key];
    }
    remember();
  }
  function neutral() {
    seek(currentFrame());
    const source=readAt(currentFrame(),false);
    for (const [k,v] of Object.entries(source.curves))if(v)state.changed[k]=0;
    headings.forEach(k=>{state.changed[k]=0;});
    remember();
  }
  function buildControls() {
    const box=$('sliders');
    box.replaceChildren(); controls=[];
    for(const name of categories[Number($('region').value)][1].split(' ')) {
      const keys=bilateral.has(name)?[name+'Left',name+'Right']:[name];
      const angle=headings.indexOf(name);
      const section=document.createElement('section'),title=document.createElement('div'),label=document.createElement('span');
      const reset=document.createElement('button');
      section.className='control';
      title.className='title';label.textContent=labels[name];label.title=keys.join(' / ');
      reset.innerHTML='<svg><use href="#i-reset"/></svg>';
      reset.setAttribute('aria-label',labels[name]+' zurücksetzen');
      reset.title='Zum Clipwert zurückkehren';reset.disabled=true;
      reset.onclick=()=>clearControl(name,keys);
      title.append(label,reset);section.append(title);
      for (const [i,key] of keys.entries()) {
        const row=document.createElement('div'),input=document.createElement('input'),out=document.createElement('span');
        row.className='valueRow'+(keys.length===1?' single':'');
        input.type='range';input.id='control-'+key;input.title=key;
        const side=keys.length>1?(i?' rechts':' links'):'';
        input.setAttribute('aria-label',labels[name]+side);
        input.min=angle<0?'0':String(-angleRanges[key]);
        input.max=angle<0?'1':String(angleRanges[key]);
        input.step=angle<0?'.01':'.1';
        input.addEventListener('input',()=>change(key,name,Number(input.value)));
        if(keys.length>1) {
          const tag=document.createElement('label');
          tag.htmlFor=input.id;tag.textContent=i?'R':'L';row.append(tag);
        }
        row.append(input,out);section.append(row);
        controls.push({key,keys,input,out,row,angle,reset,last:null});
      }
      box.append(section);
    }
    box.scrollTop=0;
    syncSliders(readAt(currentFrame()));
  }
  function syncSliders(pose) {
    for(const r of controls){
      const n=r.angle<0?(pose.curves[r.key]||0):pose.head[r.angle];
      const val=fmt(n,r.angle<0?2:1)+(r.angle<0?'':'°');
      const touched=has(r.key);
      const tag=val+'-'+touched;
      r.reset.disabled=!r.keys.some(has);
      if (r.last===tag) continue;
      r.last=tag;
      r.out.textContent=val;
      if (!r.input.matches(':active')) r.input.value=String(n);
      r.row.classList.toggle('changed',touched);
      const fraction=clamp((n-Number(r.input.min))/(Number(r.input.max)-Number(r.input.min)),0,1);
      const color=touched?'#ff8b67':'#5ec8bd';
      const pos=(fraction*100).toFixed(2)+'%';
      r.input.style.setProperty('--fill','linear-gradient(to right,'+color+' 0% '+pos+',#3b505a '+pos+' 100%)');
    }
  }
  function addClip(clip,index) {
    const b=document.createElement('button'),id=document.createElement('span'),txt=document.createElement('span'),seconds=document.createElement('span');
    b.className='clip';b.setAttribute('aria-label',clip.label);
    b.title=clip.name;
    b.onclick=()=>select(index,true);
    id.className='mono';id.textContent=num(index+1);
    txt.className='label';txt.textContent=clip.label;
    seconds.className='sub';seconds.textContent=fmt(clip.duration)+' s';
    txt.append(seconds);b.append(id,txt);$('library').append(b);
    $('mobileClip').add(new Option(clip.label,String(index)));
    buttons.push(b);
  }
  function select(index,autoplay) {
    if (!clips[index]) return;
    state.index=index;state.clip=clips[index];
    state.seconds=0;state.frame=-1;state.changed={};
    state.last=state.clip.last??Math.round(fps*state.clip.duration);
    state.repeat=Boolean(state.clip.loop);
    pressed($('repeat'),state.repeat);
    put('clipMeta',state.clip.name);put('duration',fmt(state.clip.duration));put('last',state.last);
    $('seek').max=String(state.last);
    $('mobileClip').value=String(index);
    buttons.forEach((b,i)=>b.setAttribute('aria-current',String(i===index)));
    buttons[index].scrollIntoView({block:'nearest'});
    play(autoplay);chart();dirty=true;
  }
  function play(on) {
    if (on) {
      state.changed={};
      if (state.seconds>=state.clip.duration)state.seconds=0;
    } else {
      // The sampled pose, its timecode and the JSON export share one frame.
      state.seconds=state.clip.duration*currentFrame()/state.last;
      state.frame=-1;
    }
    state.playing=Boolean(on);
    $('play').querySelector('use').setAttribute('href',on?'#i-pause':'#i-play');
    const title=on?'Pause':'Abspielen';
    $('play').title=title+' (Leertaste)';$('play').setAttribute('aria-label',title);
    editStatus();prev=0;dirty=true;
  }
  function seek(frame) {
    state.seconds=state.clip.duration*clamp(frame,0,state.last)/state.last;
    state.changed={};
    play(false);
  }
  function step(dir) {
    let frame=currentFrame()+dir;
    if (state.repeat && state.last>1) {
      if (frame>state.last) frame=1;
      if (frame<0) frame=state.last-1;
    }
    seek(frame);
  }
  function speed(v) {
    if (![.25,.5,1,1.5].includes(v))return;
    state.speed=v;
    all('[data-speed]').forEach(b=>pressed(b,Number(b.dataset.speed)===v));
  }
  function setView(name) {
    if(!Object.hasOwn(angles,name))name='front';
    portrait?.view(angles[name]);
    all('[data-view]').forEach(b=>pressed(b,b.dataset.view===name));
    $('mobileView').value=name;
  }
  function chart() {
    const el=$('graph'),w=el.clientWidth,h=el.clientHeight;
    if (!w || !h || !state.clip) return;
    const dpr=Math.min(2,Math.max(1.25,devicePixelRatio||1));
    el.width=Math.round(w*dpr);el.height=Math.round(h*dpr);
    const g=el.getContext('2d');
    g.setTransform(dpr,0,0,dpr,0,0);
    const bottom=h<40?h-2:h-17,top=4;
    g.lineWidth=1;g.font='11px Consolas, monospace';g.fillStyle='#9fb7c3';g.strokeStyle='#34464e';
    const bars=clamp(Math.floor(w/86),3,14);
    for(let i=0;i<=bars;i++){
      const u=i/bars,x=u*w;
      g.beginPath();g.moveTo(x,top);g.lineTo(x,bottom);g.stroke();
      if(h>=40){
        g.textAlign=i===0?'left':i===bars?'right':'center';
        g.fillText(fmt(u*state.clip.duration)+' s',x,h-1);
      }
    }
    for(let i=0;i<3;i++){
      const y=top+(bottom-top)*i/2;
      g.beginPath();g.moveTo(0,y);g.lineTo(w,y);g.stroke();
    }
    const curves=state.clip.curves;
    for (const [j,key] of ['eyeBlink','mouthSmile','jawOpen'].entries()) {
      g.strokeStyle=colors[j];g.lineWidth=1.75;g.lineJoin='round';g.beginPath();
      for(let i=0;i<=state.last;i++){
        const v=key==='jawOpen'?curves.jawOpen?.[i]||0:
          ((curves[key+'Left']?.[i]||0)+(curves[key+'Right']?.[i]||0))*.5;
        const x=i/state.last*w,y=bottom-v*(bottom-top);
        if(i)g.lineTo(x,y);else g.moveTo(x,y);
      }
      g.stroke();
    }
  }
  function draw() {
    const phase=state.seconds/state.clip.duration,frame=phase*state.last,nearest=Math.round(frame);
    const pose=readAt(frame);
    portrait?.pose(pose.curves,pose.head,sampleHead(frame,.061),sampleHead(frame,.152));
    if (state.editor)syncSliders(pose);
    $('cursor').style.left=(100*phase).toFixed(4)+'%';
    if (state.frame!==nearest) {
      state.frame=nearest;
      $('seek').value=String(nearest);
      $('seek').setAttribute('aria-valuetext','Bild '+nearest+', '+fmt(state.seconds)+' Sekunden');
      put('elapsed',fmt(state.seconds));put('frame',nearest);
    }
  }
  function tick(now) {
    const dt=prev?clamp((now-prev)/1000,0,.2):0;
    prev=now;
    if(state.playing) {
      state.seconds+=state.speed*dt;
      if(state.seconds>=state.clip.duration){
        if(state.repeat)state.seconds%=state.clip.duration;
        else {state.seconds=state.clip.duration;play(false);}
      }
      dirty=true;
    }
    if(query.get('clean')!=='1')portrait?.quality(state.playing,dt);
    if (dirty) {draw();dirty=false;}
    portrait?.draw();
    requestAnimationFrame(tick);
  }
  function help() {
    if(state.playing){
      play(false);
      $('guide').addEventListener('close',()=>play(true),{once:true});
    }
    $('guide').showModal();
  }
  function bind() {
    $('save').onclick=save;$('save').disabled=false;
    $('guideBtn').onclick=help;
    $('close').onclick=()=>$('guide').close();
    $('guide').onclick=e=>{
      if (e.target===$('guide')){
        const r=$('guide').getBoundingClientRect();
        if (e.clientX<r.left || e.clientX>r.right || e.clientY<r.top || e.clientY>r.bottom)$('guide').close();
      }
    };
    $('editorBtn').onclick=()=>showEditor(!state.editor);
    $('hide').onclick=()=>showEditor(false);
    $('original').onclick=()=>seek(currentFrame());
    $('neutral').onclick=neutral;
    $('recall').onclick=()=>{
      const memo=state.memory;
      if (!memo)return;
      select(memo.index,false);seek(memo.frame);
      state.changed={...memo.changed};
      editStatus();dirty=true;
    };
    $('region').onchange=buildControls;
    $('play').onclick=()=>play(!state.playing);
    $('repeat').onclick=()=>{state.repeat=!state.repeat;pressed($('repeat'),state.repeat);};
    $('prev').onclick=()=>step(-1);$('next').onclick=()=>step(1);
    $('seek').oninput=e=>seek(Number(e.target.value));
    $('seek').onpointerdown=()=>play(false);
    $('mobileView').onchange=e=>setView(e.target.value);
    $('mobileClip').onchange=e=>select(Number(e.target.value),true);
    all('[data-speed]').forEach(b=>b.onclick=()=>speed(Number(b.dataset.speed)));
    all('[data-view]').forEach(b=>b.onclick=()=>setView(b.dataset.view));
    $('viewport').addEventListener('pointermove',e=>{
      if (e.buttons) all('[data-view]').forEach(b=>pressed(b,false));
    });
    document.addEventListener('keydown',e=>{
      if (e.altKey || e.ctrlKey || e.metaKey || $('guide').open || e.target instanceof HTMLSelectElement) return;
      if (e.target instanceof HTMLInputElement && e.target!==$('seek') && ['ArrowLeft','ArrowRight','ArrowUp','ArrowDown','Home','End'].includes(e.key))return;
      if (e.key===' ' && e.target===$('paired')) return;
      switch(e.key.toLowerCase()){
        case ' ': if(!e.repeat)play(!state.playing);break;
        case 'arrowright': step(1);break;
        case 'arrowleft': step(-1);break;
        case 'home':seek(0);break;
        case 'end':seek(state.last);break;
        case 'escape':showEditor(false);break;
        case '?':help();break;
        case 'e':showEditor(!state.editor);break;
        case 'r':$('repeat').click();break;
        default:
          if (/^[1-9]$/.test(e.key) && Number(e.key)<=clips.length) select(Number(e.key)-1,true);
          else return;
      }
      e.preventDefault();
    });
    document.addEventListener('visibilitychange',()=>{prev=0;});
    compact.addEventListener('change',()=>showEditor(!compact.matches));
    new ResizeObserver(chart).observe($('track'));
  }
  function start() {
    if (query.get('clean')==='1')document.body.classList.add('clean');
    const visible=!compact.matches && query.get('focus')!=='1' && query.get('clean')!=='1';
    document.body.classList.toggle('noEditor',!visible);
    put('rate',fps+' FPS');
    for (const [i,[name]] of categories.entries()) $('region').add(new Option(name,String(i)));
    clips.forEach(addClip);
    try {
      if(!$('viewport').getContext('webgl2',{alpha:true,antialias:true,powerPreference:'high-performance'})) throw Error('WebGL 2 ist inaktiv.');
      portrait=makePortraitView($('viewport'));
    } catch (e) {
      $('error').hidden=false;
      put('error','Für die 3D-Büste wird WebGL 2 benötigt. Regler, Zeitachse und Pose-Export bleiben verfügbar.');
      console.warn('3D',e);
    }
    bind();setView(query.get('view')||'front');
    const index=Math.max(0,clips.findIndex(clip=>clip.name===query.get('clip')));
    const autoplay=!matchMedia('(prefers-reduced-motion: reduce)').matches && !query.has('time');
    select(index,autoplay);
    if(query.has('time'))seek(Math.round((Number(query.get('time'))||0)*fps));
    if(query.has('speed'))speed(Number(query.get('speed')));
    showEditor(visible);buildControls();draw();portrait?.draw();
    $('loading').hidden=true;state.ready=true;
    requestAnimationFrame(tick);
  }
  try {start();} catch(err) {
    $('loading').classList.add('failed');
    put('loading','Die Vorschau konnte nicht geladen werden. '+err.message);
    console.error(err);
  }
})();
