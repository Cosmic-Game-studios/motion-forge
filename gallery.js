'use strict';
const list=[
 ['gait','Six speeds, two builds',49.67,'The previous build and Motion Forge 1.1 move at half speed. White shows the human median. The final table includes both regressions.',[[0,'Walk'],[25.6,'Run'],[37.33,'Fast run'],[42.67,'Results']]],
 ['ascent','One climb, three takes',24,'Compare the same steps with a relaxed arm swing, a stop signal and a two-handed carry.',[[0,'Climb'],[4.8,'Signal'],[9.6,'Carry'],[14.4,'All three']]],
 ['cadence','Claps and fingertip contact',17.78,'A full-speed take followed by close-ups of individual fingers, palm contact and release.',[[0,'Cadence'],[6.67,'Palms'],[9.07,'Fingers'],[12.17,'Pinch']]],
 ['recognition','Recognition',8,'An original studio render of the separate facial rig. Look for the timing of the eyes, eyelids and mouth.',[[0,'Start'],[4,'Expression']]],
 ['panel','Operating a device',11.43,'One hand holds the device while a fingertip touches three controls.',[[0,'Device'],[4.3,'Finger detail']]],
 ['handling','From hand to hand',38.12,'Watch the two hands trade support, then follow the grip as the character climbs.',[[0,'Hand-off'],[11.8,'Pick up'],[21.25,'Carry'],[29.1,'Stairs']]],
 ['transitions','From walking to running',41.98,'Speed changes, bends, a greeting and a pivot into a jump.',[[0,'Speed'],[9.82,'Bend'],[20.38,'Greeting'],[31.7,'Pivot']]],
 ['joins','Where the foot lands',29.22,'Compare a simple pose blend with a transition planned around the support foot.',[[0,'Accelerate'],[7.05,'Slow down'],[14.02,'Bend'],[22.03,'Start']]],
 ['akrobatik','Aerials and floorwork',34.03,'A backward flip, a one-handed support and a twisting jump.',[[0,'Backflip'],[9.52,'Push-up'],[17.98,'Side support'],[24.5,'Twist']]],
 ['unreal','Inside Unreal Engine 5.9',11.7,'An earlier editor capture with separate body, face and prop takes.',[[0,'In game'],[2.35,'Smile'],[3.4,'Grip']]],
 ['aktionen','Sprint and retrieve',30.58,'Acceleration, a single-leg landing and a pickup from the floor.',[[0,'Start'],[7.9,'Landing'],[14.83,'Pick up'],[24.28,'Grip']]],
 ['lauf','Original gait study',31,'The earlier walk, run and sprint study, retained for comparison.',[[0,'Run'],[5.6,'Slow motion'],[11.2,'Sprint'],[18.2,'Walk']]],
 ['finger','Finger articulation',37.8,'Thumb opposition and a staggered finger wave from two angles.',[[0,'Touch'],[5,'Detail'],[15,'Wave'],[22.6,'Gesture']]],
 ['mimik','Gaze and facial motion',25.2,'An earlier facial performance on the separate bust.',[[0,'Listen'],[5.2,'Smile'],[10.4,'React'],[18,'Mouth shapes']]],
 ['vergleich','Foot and grip comparison',61.33,'Sparse keyframes and event poses on the left. The contact solver at 120 Hz on the right.',[[0,'Braking'],[14.73,'Jump'],[24,'Kneel'],[40.78,'Scanner'],[51.73,'Grip']]]
];
const movie=byId('movie'),playlist=byId('playlist');
function showFilm(id,play=false,scroll=false){
 const f=list.find(item=>item[0]===id)||list[0];
 id=f[0];movie.pause();movie.dataset.id=id;movie.poster='media/'+id+'.webp';
 movie.src=byId('downloadFilm').href='media/'+id+'.mp4';
 byId('movieTitle').textContent=f[1];byId('description').textContent=f[3];
 movie.onloadedmetadata=()=>movie.playbackRate=Number(byId('speed').value);
 const chapters=byId('chapters');chapters.replaceChildren();
 for(const [t,name] of f[4]){
  const b=document.createElement('button');b.textContent=name;
  b.onclick=()=>{movie.currentTime=t;movie.play().catch(()=>{})};chapters.appendChild(b);
 }
 movie.ontimeupdate=()=>{let index=0;f[4].forEach(([t],i)=>{if(movie.currentTime>=t-.005)index=i});
   Array.from(chapters.children).forEach((el,i)=>el.toggleAttribute('aria-current',i===index))};
 for(const a of playlist.querySelectorAll('a')){
   if(a.dataset.filmLink===id){a.setAttribute('aria-current','true');playlist.scrollTop=a.offsetTop-playlist.offsetTop-30}
   else a.removeAttribute('aria-current');
 }
 if(scroll)byId('films').scrollIntoView({behavior:'instant'});
 if(play){pauseStudio();movie.play().catch(()=>{})}
}
for(const [i,[id,name,t]] of list.entries()){
 if(i===0||i===8){const h=document.createElement('h4');h.textContent=i?'Original studies':'Motion Forge 1.1';playlist.appendChild(h)}
 const a=document.createElement('a');a.href='?film='+id+'#films';a.dataset.filmLink=id;
 const img=new Image();img.loading='lazy';img.src='media/'+id+'-klein.webp';img.alt='';
 const text=document.createElement('div'),detail=document.createElement('small');
 text.textContent=name;detail.textContent=Math.floor(Math.round(t)/60)+':'+String(Math.round(t)%60).padStart(2,'0')+'  ·  60 fps';
 text.appendChild(detail);a.append(img,text);playlist.appendChild(a);
}
selectAll('[data-film-link]').forEach(a=>a.onclick=e=>{
 if(e.ctrlKey||e.metaKey||e.shiftKey)return;
 e.preventDefault();history.pushState(null,'',a.href);showFilm(a.dataset.filmLink,true,true);
});
byId('speed').onchange=e=>movie.playbackRate=Number(e.target.value);
function stepVideo(n){
 movie.pause();const t=Math.max(0,Math.round(movie.currentTime*60)+n)/60;
 movie.currentTime=Math.min(t,Number.isFinite(movie.duration)?movie.duration:t);
}
byId('prev').onclick=()=>stepVideo(-1);byId('next').onclick=()=>stepVideo(1);
document.addEventListener('keydown',e=>{
 if(e.target.matches('input,select,textarea')||e.metaKey||e.ctrlKey||e.altKey||!['.',','].includes(e.key))return;
 const r=movie.getBoundingClientRect();if(r.bottom>0&&r.top<innerHeight)stepVideo(e.key==='.'?1:-1);
});
function currentFilm(){
 const id=new URL(location.href).searchParams.get('film');showFilm(id,false,!!id&&!location.hash);
}
currentFilm();window.addEventListener('popstate',currentFilm);

async function drawStudy(){
 const data=await getData('benchmarks/angles.json'),chart=byId('curves'),v=byId('velocity');
 let j=1;
 function paint(){
  const row=data[v.value],a=row.previous,b=row.current;
  const [w,h]=[chart.clientWidth,chart.clientHeight],x=k=>46+k*(w-62)/100;
  const series=[row.q10[j],row.q90[j],a.angle[j],row.median[j],b.angle[j]];
  const hi=Math.ceil(Math.max(...series.flat())/10)*10,lo=Math.floor(Math.min(...series.flat())/10)*10;
  const y=k=>14+(hi-k)*(h-44)/(hi-lo);
  function node(tag,attrs,t=''){
    const n=document.createElementNS('http://www.w3.org/2000/svg',tag);
    for(const [name,value] of Object.entries(attrs))n.setAttribute(name,value);n.textContent=t;chart.appendChild(n);
  }
  chart.replaceChildren();chart.setAttribute('viewBox','0 0 '+w+' '+h);
  for(let i=0;i<=4;i++){
    const deg=lo+i*(hi-lo)/4;
    node('line',{x1:x(0),x2:x(100),y1:y(deg),y2:y(deg),stroke:'#344650'});
    node('text',{x:38,y:y(deg)+4,fill:'#c8d6dd','text-anchor':'end'},deg+'°');
    node('line',{x1:x(25*i),x2:x(25*i),y1:y(hi),y2:y(lo),stroke:'#344650'});
    node('text',{x:x(25*i),y:h-5,fill:'#c8d6dd','text-anchor':i===4?'end':'middle'},25*i+'%');
  }
  const lines=series.map(s=>s.map((n,i)=>x(i).toFixed(2)+','+y(n).toFixed(2)));
  node('polygon',{points:lines[0].concat(lines[1].slice().reverse()).join(' '),fill:'#40576a'});
  ['#ff875a','#f7f9fb','#65e1ca'].forEach((c,i)=>node('polyline',{points:lines[i+2].join(' '),fill:'none',stroke:c,'stroke-width':i===2?3:2.2}));
  const text=['Hip','Knee','Ankle'][j]+' error   '+a.rmse[j].toFixed(2)+'° → '+b.rmse[j].toFixed(2)+'°';
  byId('reading').textContent=text;byId('sample').textContent=row.people+' held-out '+(v.value[0]==='W'?'walkers':'runners');
  byId('plot').setAttribute('aria-label',v.selectedOptions[0].textContent+'. '+text+'. Joint angle over one stride.');
  selectAll('[data-joint]').forEach(e=>pressed(e,Number(e.dataset.joint)===j));
 }
 v.onchange=paint;
 selectAll('[data-joint]').forEach(e=>e.onclick=()=>{j=Number(e.dataset.joint);paint()});
 selectAll('[data-test]').forEach(e=>e.onclick=()=>{v.value=e.dataset.test;j=0;paint();byId('plot').scrollIntoView({block:'center'})});
 new ResizeObserver(paint).observe(byId('plot'));paint();
}
if(location.protocol!=='file:')drawStudy().catch(()=>{byId('plot').textContent='The curves could not load. All 18 results are in the linked study.'});
else byId('plot').textContent='Open the published page or serve the folder over HTTP to view interactive charts.';
