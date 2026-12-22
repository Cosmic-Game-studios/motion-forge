'use strict';
const byId=id=>document.getElementById(id);
const selectAll=s=>[...document.querySelectorAll(s)];
const pressed=(button,active)=>button.setAttribute('aria-pressed',String(active));
const playIcon=(button,running,label)=>{
  button.setAttribute('aria-label',(running?'Pause ':'Play ')+label);
  button.title=button.getAttribute('aria-label');
  button.querySelector('use').setAttribute('href',running?'#pause':'#play');
};
const reduced=matchMedia('(prefers-reduced-motion: reduce)');
let toast;
function notify(text){
  clearTimeout(toast);
  byId('notice').textContent=text;
  toast=setTimeout(()=>byId('notice').textContent='',3200);
}
function getData(url){
  return fetch(url).then(response=>{
    if(!response.ok)throw Error('Missing file '+url);
    return response.json();
  });
}
byId('navButton').onclick=function(){
  this.setAttribute('aria-expanded',String(this.getAttribute('aria-expanded')!=='true'));
};
byId('navigation').onclick=()=>byId('navButton').setAttribute('aria-expanded','false');
window.addEventListener('keydown',e=>{if(e.key==='Escape')byId('navButton').setAttribute('aria-expanded','false')});
function setUpHero(){
  const video=byId('sprint'),canvas=byId('trace'),brush=canvas.getContext('2d');
  const toggle=byId('motion'),traces=byId('traces');
  let automatic=!reduced.matches,shown=false,traceData=null,trail=true,scheduled=false,frame=0;
  video.muted=true;
  function draw(t){
    if(!traceData)return;
    const i=Math.round(t*60)%traceData.length;
    brush.clearRect(0,0,1440,1080);
    if(!trail)return;
    ['#6be6d0','#ff8758'].forEach((color,index)=>{
      const points=traceData[i][index];
      brush.lineCap='round';
      for(let j=2;j<points.length;j+=2){
        const pct=j/(points.length-2);
        brush.globalAlpha=pct*pct*.95;
        brush.strokeStyle=color;brush.lineWidth=2.2+2.5*pct;
        brush.beginPath();brush.moveTo(points[j-2],points[j-1]);brush.lineTo(points[j],points[j+1]);brush.stroke();
      }
      const x=points[points.length-2],y=points[points.length-1];
      brush.globalAlpha=1;
      brush.strokeStyle=color;
      brush.lineWidth=3.5;
      brush.fillStyle='#0a161c88';
      brush.beginPath();brush.arc(x,y,10,0,Math.PI*2);brush.fill();brush.stroke();
      brush.fillStyle='white';brush.beginPath();brush.arc(x,y,3.8,0,Math.PI*2);brush.fill();
    });
  }
  function next(){
    if(scheduled||video.paused||!shown||!trail)return;
    scheduled=true;
    const callback=(_,m)=>{scheduled=false;frame=m?m.mediaTime:video.currentTime;draw(frame);next()};
    if(video.requestVideoFrameCallback)video.requestVideoFrameCallback(callback);
    else requestAnimationFrame(callback);
  }
  function sync(){
    if(automatic&&shown&&!document.hidden)video.play().catch(()=>playIcon(toggle,false,'sprint'));
    else video.pause();
  }
  toggle.onclick=()=>{automatic=video.paused;sync()};
  traces.onclick=()=>{trail=!trail;pressed(traces,trail);draw(frame);next()};
  video.onplay=()=>{playIcon(toggle,true,'sprint');next()};
  video.onpause=()=>playIcon(toggle,false,'sprint');
  video.onerror=()=>{toggle.hidden=true;traces.hidden=true;canvas.hidden=true};
  if(location.protocol!=='file:')getData('media/projection.json').then(data=>{traceData=data;draw(frame);next()}).catch(()=>traces.hidden=true);
  else traces.hidden=true;
  new IntersectionObserver(([entry])=>{shown=entry.isIntersecting;sync();next()},{threshold:.03}).observe(video);
  reduced.addEventListener('change',()=>{automatic=!reduced.matches;sync()});
  document.addEventListener('visibilitychange',sync);
}
setUpHero();

const takes={
  AN_ThreeSteps:{
    brief:'Have Aero climb three 16 cm steps and settle on the landing. Keep each planted foot fixed. Deliver a 120 Hz root-motion GLB, a preview and a contact report.',
    help:'The first foot lands on the lower tread at frame 160. Try a side view to inspect the space between the swinging toe and the next step.',
    layer:'This is the base take. The solver coordinates the opposite arm with each step and balances the chest over the support leg. The same lower body drives all three takes.',
    cues:[[0,'Start'],[160,'First step'],[316,'Top step'],[503,'Settle']],recipe:''
  },
  AN_Summit:{
    brief:byId('brief').textContent,help:byId('help').textContent,layer:byId('layerText').textContent,
    cues:[[0,'Start'],[236,'Look left'],[429,'Open palm'],[503,'Settle']],recipe:'summit'
  },
  AN_StairsCell:{
    brief:'Have Aero carry a power cell up three 16 cm steps. Keep both hands on the angled grips and look down to check the second step. Deliver a 120 Hz root-motion GLB with prop transforms, a preview and a contact report.',
    help:'Both hands follow separate handles on the same rigid object. Turn the camera to see the thumbs curl around the grips.',
    layer:'The wrist targets come from the two handles. The solver bends each finger around its handle and keeps both palms attached as the object moves. The rigid prop travels in the JSON file.',
    cues:[[0,'Both grips'],[237,'Second step'],[316,'Landing'],[503,'Settle']],recipe:'interaction_stairs'
  }
};
let pauseStudio=()=>{};
function setupScene(){
  const frame=byId('studio'),slider=byId('slider'),play=byId('stagePlay');
  let rig=null,last=null,raf=0,intersects=false,active='AN_Summit';
  const actions=selectAll('.viewer button,.viewer select,.viewer input,[data-take]');
  const names={orbit:'Orbit',side:'Side',front:'Front',back:'Back'};
  const enable=v=>{for(const element of actions)element.disabled=!v};
  function help(text){byId('viewerInfo').hidden=!text;byId('viewerInfo').textContent=text}
  function update(){
    raf=0;
    if(!rig)return;
    const s=rig.status();
    if(!last||last.frame!==s.frame||last.name!==s.name){
      byId('frame').value=s.frame+' / '+s.last;
      slider.value=s.frame;slider.max=s.last;
      slider.setAttribute('aria-valuetext','Frame '+s.frame+' of '+s.last);
    }
    if(!last||last.playing!==s.playing)playIcon(play,s.playing,'scene');
    if(!last||last.view!==s.view)byId('view').querySelector('span').textContent=names[s.view];
    if(!last||last.trails!==s.trails)pressed(byId('track'),s.trails);
    if(!last||last.bones!==s.bones)pressed(byId('bones'),s.bones);
    if(!last||last.speed!==s.speed)byId('rate').value=String(s.speed);
    if(s.name!==active&&takes[s.name])direct(s.name);
    last=s;
    if(intersects&&!document.hidden)raf=requestAnimationFrame(update);
  }
  function refresh(){if(raf)cancelAnimationFrame(raf);update()}
  function jump(n){if(rig){rig.seek(Number(n));refresh()}}
  function direct(name){
    active=name;
    const chosen=takes[name];
    for(const button of selectAll('[data-take]'))pressed(button,button.dataset.take===name);
    byId('brief').textContent=chosen.brief;
    byId('help').textContent=chosen.help;
    byId('layerText').textContent=chosen.layer;
    const file=chosen.recipe?' --layers motion-forge/assets/examples/'+chosen.recipe+'.json':'';
    byId('command').textContent='python -B motion-forge/scripts/pipeline.py --out work/'+name.slice(3).toLowerCase()+' --paths motion-forge/assets/examples/paths_stairs.json'+file+' --only '+name+' --fps 120';
    const cues=byId('cues');cues.replaceChildren();
    for(const [n,title] of chosen.cues){
      const b=document.createElement('button');b.textContent=title;b.title='Frame '+n;b.onclick=()=>jump(n);b.disabled=!rig;cues.appendChild(b);
    }
  }
  function setup(){
    let timer=setInterval(()=>{
      try{rig=frame.contentWindow.motionForge}catch{rig=null}
      if(!rig)return;
      clearInterval(timer);clearTimeout(timeout);
      frame.classList.add('ready');enable(true);direct(active);
      const status=rig.status();
      if(!status.mesh){byId('bones').disabled=true;help('Joint view · enable WebGL 2 for the mesh.')}
      else help('');
      const meta=JSON.parse(frame.contentDocument.getElementById('data').textContent);
      const clip=meta.clips.find(c=>c.name===active);
      byId('slip').textContent=clip.metrics.slip_mm.toFixed(4)+' mm';
      for(const side of ['left','right']){
        const lane=byId(side);
        lane.replaceChildren();
        for(const [a,b] of clip.contacts[side]){
          const block=document.createElement('i');
          block.style.left=(100*a/clip.duration)+'%';
          block.style.width=(100*(b-a)/clip.duration)+'%';
          lane.appendChild(block);
        }
      }
      refresh();
    },75);
    const timeout=setTimeout(()=>{
      if(rig)return;
      clearInterval(timer);fallback();
    },30000);
    frame.src=frame.dataset.src;
  }
  function fallback(){
    help('Preview unavailable. Watch the three takes in the film library.');
    byId('viewerInfo').onclick=()=>byId('films').scrollIntoView();
    frame.hidden=true;enable(false);
    for(const b of selectAll('[data-take]'))b.disabled=false;
  }
  pauseStudio=()=>{if(rig&&rig.status().playing)rig.play(false)};
  play.onclick=()=>{if(rig){rig.play(!rig.status().playing);refresh()}};
  byId('view').onclick=()=>{const order=Object.keys(names);rig.view(order[(order.indexOf(rig.status().view)+1)%order.length]);refresh()};
  byId('bones').onclick=()=>{rig.overlay('bones',!rig.status().bones);refresh()};
  byId('track').onclick=()=>{rig.overlay('trails',!rig.status().trails);refresh()};
  byId('rate').onchange=e=>{rig.speed(Number(e.target.value));refresh()};
  byId('back').onclick=()=>jump(rig.status().frame-1);
  byId('forward').onclick=()=>jump(rig.status().frame+1);
  slider.oninput=()=>jump(slider.value);
  for(const button of selectAll('[data-take]')){
    button.onclick=()=>{
      const name=button.dataset.take;
      if(rig)rig.select(name);
      direct(name);refresh();
    };
  }
  direct(active);enable(false);
  let init=false;
  new IntersectionObserver(([e])=>{
    if(!e.isIntersecting||init)return;
    init=true;
    if(location.protocol==='file:')fallback();
    else setup();
  },{rootMargin:'500px'}).observe(frame);
  new IntersectionObserver(([e])=>{
    intersects=e.isIntersecting;
    if(!intersects)pauseStudio();
    refresh();
  }).observe(frame);
  document.addEventListener('visibilitychange',()=>{if(document.hidden)pauseStudio();refresh()});
}
setupScene();

for(const b of selectAll('[data-copy]'))b.onclick=async()=>{
  const text=b.dataset.copy==='brief'?'$motion-forge '+byId('brief').textContent
    :b.dataset.copy==='film'?new URL('?film='+byId('movie').dataset.id+'#films',location.href).href
    :byId('command').textContent;
  try{
    await navigator.clipboard.writeText(text);
    notify(b.dataset.copy==='film'?'Film link copied.':'Copied to clipboard.');
  }catch{
    const area=document.createElement('textarea');area.value=text;
    area.setAttribute('aria-label','Copy this text');
    document.body.appendChild(area);area.select();
    const ok=document.execCommand('copy');area.remove();b.focus();
    if(ok)notify('Copied to clipboard.');
    else window.prompt('Copy this text',text);
  }
};
