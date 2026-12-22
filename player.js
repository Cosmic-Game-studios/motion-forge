'use strict';
const films = [
  {id:'akrobatik', title:'Salto, Seitstütz und Drehsprung', duration:34.033333, sound:true,
    text:'Aero springt rückwärts, stützt sich abwechselnd auf eine Hand und zieht beim Drehsprung die Arme an. Achte auf den Moment, in dem die Füße nacheinander aufsetzen.',
    chapters:[[0,'Rückwärtssalto'],[3.367,'Flugphase'],[9.517,'Liegestütz'],[17.984,'Seitstütz'],[24.5,'360°-Sprung'],[27.317,'Drehachse']]},
  {id:'unreal', title:'In Unreal Engine 5.9', duration:11.7, sound:false,
    text:'Direkt im Spielmodus aufgenommen. Links liest Aero den Scanner ab, in der Mitte wechseln Blick und Mimik, rechts folgt die zweite Hand dem vorderen Griff. Die drei Sequenzen laufen unabhängig voneinander und ohne Ton.',
    chapters:[[0,'Spielansicht'],[1.2,'Scanner'],[2.35,'Lächeln'],[3.4,'Zweihandgriff'],[7.7,'Blickwechsel']]},
  {id:'aktionen', title:'Antritt und Gerätegriff', duration:30.58333, sound:true,
    text:'Nach dem Sprint federt Aero die Landung auf einem Bein ab, kniet nieder und hebt einen Scanner auf. Am Ende greifen beide Hände an verschiedene Stellen eines Spielrequisits.',
    chapters:[[0,'Antritt'],[7.9,'Seitwärtssprung'],[14.834,'Aufheben'],[20.284,'Zugreifen'],[24.284,'Zweihandgriff']]},
  {id:'lauf', title:'Gehen, Laufen, Sprint', duration:31, sound:true,
    text:'Sieh im Profil, wie sich die Stützphase beim Sprint verkürzt. Die schräge Ansicht zeigt, wie Schultern und Becken gegeneinander schwingen.',
    chapters:[[0,'Laufen'],[2.8,'Perspektivwechsel'],[5.6,'Zeitlupe'],[11.2,'Sprint'],[18.2,'Gehen']]},
  {id:'finger', title:'Spiel der Finger', duration:37.8, sound:false,
    text:'Der Daumen trifft nacheinander die Fingerkuppen. Dann rollen die Finger zeitlich versetzt ein und lösen sich wieder. Zwei Kamerawinkel zeigen die Bewegung ohne Ton.',
    chapters:[[0,'Fingerspitzen'],[5,'Kontakt in Zeitlupe'],[15,'Fingerwelle'],[22.6,'Handzeichen in Zeitlupe']]},
  {id:'mimik', title:'Blick und Mimik', duration:25.2, sound:false,
    text:'Die Augen wechseln die Richtung, kurz darauf folgt der Kopf. Für das Lächeln und die stumme Artikulation arbeiten Mundwinkel, Brauen und Lider zusammen. Die Büste besitzt 52 Gesichtskanäle.',
    chapters:[[0,'Zuhören'],[5.2,'Lächeln'],[10.4,'Aufhorchen'],[14.2,'Skepsis'],[18,'Mundformen']]},
  {id:'vergleich', title:'Fuß und Griff im Vergleich', duration:61.33333, sound:true,
    text:'Links werden fünf Posen pro Sekunde und zusätzliche Ereignisposen interpoliert. Rechts korrigiert Motion Forge die Kontakte bei 120 Abtastungen pro Sekunde. Beide Seiten zeigen dieselbe Choreografie.',
    chapters:[[0,'Bremsen'],[14.734,'Sprung'],[24,'Knien'],[40.784,'Scanner'],[51.734,'Zweihandgriff']]}
];
const $ = id => document.getElementById(id);
const video = $('video'), range = $('seek'), player = $('player');
const canFull = document.fullscreenEnabled && player.requestFullscreen;
const seconds = t => Math.floor(t/60)+':'+String(Math.floor(t)%60).padStart(2,'0');
const src = (f,ext) => 'media/'+f.id+'.'+ext;
const current = () => films.find(f=>f.id===new URL(location.href).searchParams.get('film')) || films[0];
let film, timer, tick, pending = null, loadNumber = 0;
function label(el,name,icon) {
  el.title=name;
  el.setAttribute('aria-label',name);
  if(icon) el.querySelector('use').setAttribute('href','#'+icon);
}
function report(text) {
  clearTimeout(timer);
  $('message').textContent=text;
  timer=setTimeout(()=>$('message').textContent='',5000);
}
function draw() {
  const pos = pending===null ? video.currentTime : pending;
  const total = Number.isFinite(video.duration) ? video.duration : film.duration;
  range.max=total;
  range.value=pos;
  range.style.setProperty('--p',100*pos/total+'%');
  const stamp=seconds(pos)+' / '+seconds(Math.round(total));
  if($('time').textContent!==stamp) {
    $('time').textContent=stamp;
    range.setAttribute('aria-valuetext',stamp);
  }
  let active=0;
  for(let i=1;i<film.chapters.length;i++) if(pos+.001>=film.chapters[i][0]) active=i;
  const buttons=$('chapters').children;
  for(let i=0;i<buttons.length;i++) {
    if((i===active)!==buttons[i].hasAttribute('aria-current')){
      if(i===active)buttons[i].setAttribute('aria-current','true');
      else buttons[i].removeAttribute('aria-current');
    }
  }
}
function update() {
  draw();
  if(!video.paused&&!video.ended)tick=requestAnimationFrame(update);
}
function sync() {
  cancelAnimationFrame(tick);
  const stopped=video.paused||video.ended;
  $('start').hidden=!stopped||!!video.error||(!video.ended&&video.currentTime>0);
  label($('toggle'),stopped?(video.ended?'Noch einmal abspielen':'Abspielen'):'Pause',stopped?'play':'pause');
  update();
}
function prepare() {
  if(!video.hasAttribute('src')) video.src=src(film,'mp4');
}
async function play() {
  const n=loadNumber;
  prepare();
  try { await video.play(); }
  catch(e) { if(n===loadNumber&&e.name!=='AbortError'&&!video.error)report('Bitte noch einmal auf Abspielen drücken.'); }
}
function toggle(){ if(video.paused||video.ended)play();else video.pause(); }
function seek(time) {
  const pos=Math.max(0,Math.min(time,Number.isFinite(video.duration)?video.duration:film.duration));
  if(video.readyState<1){pending=pos;video.preload='metadata';prepare();}
  else{pending=null;video.currentTime=pos;}
  draw();
}
function frame(d) {
  video.pause();
  const t = pending===null ? video.currentTime : pending;
  seek((Math.floor(t*60+.002)+d+.001)/60);
}
function audio() {
  $('sound').disabled=!film.sound;
  label($('sound'),!film.sound?'Film ohne Ton':video.muted?'Ton an':'Ton aus',video.muted||!film.sound?'quiet':'loud');
}
function select(f,autoplay=false) {
  if(f===film){ if(autoplay)play();return; }
  film=f;
  loadNumber++;
  pending=null;
  video.pause();
  video.preload='none';
  $('error').hidden=true;
  $('message').textContent='';
  video.poster=src(f,'webp');
  video.removeAttribute('src');
  video.setAttribute('aria-label',f.title);
  video.load();
  video.playbackRate=Number($('speed').value);
  $('title').textContent=f.title;
  $('description').textContent=f.text;
  $('open').href=src(f,'mp4');
  $('open').download='Motion-Forge-'+f.id+'.mp4';
  document.title=f.title+' · Motion Forge';
  for(const a of $('films').children){
    if(a.dataset.id===f.id)a.setAttribute('aria-current','true');
    else a.removeAttribute('aria-current');
  }
  $('chapters').replaceChildren(...f.chapters.map(([t,name])=>{
    const button=document.createElement('button'), stamp=document.createElement('span');
    button.type='button';
    stamp.textContent=seconds(t);
    button.append(stamp,document.createTextNode(name));
    button.onclick=()=>{seek(t);play();};
    return button;
  }));
  sync();audio();
  if(autoplay)play();
}
function go(f) {
  if(location.protocol!=='file:'&&current()!==f)history.pushState(null,'','?film='+f.id);
  select(f,true);
  const rect=player.getBoundingClientRect();
  if(rect.top<0||rect.bottom>window.innerHeight) $('film').scrollIntoView({block:'start'});
}
for(const f of films){
  const a=document.createElement('a');
  a.className='film';
  a.dataset.id=f.id;
  a.href='?film='+f.id;
  a.innerHTML='<span class="still"><img alt="" loading="lazy" width="256" height="144" src="media/'+f.id+'-klein.webp"></span><span><strong>'+f.title+'</strong><small>'+seconds(Math.round(f.duration))+'</small></span>';
  a.onclick=e=>{if(e.metaKey||e.ctrlKey||e.shiftKey||e.altKey)return;e.preventDefault();go(f);};
  $('films').append(a);
}
$('contrast').onclick=e=>{if(e.metaKey||e.ctrlKey||e.shiftKey)return;e.preventDefault();go(films.find(f=>f.id==='vergleich'));};
window.addEventListener('popstate',()=>select(current()));
$('start').onclick=$('toggle').onclick=video.onclick=toggle;
$('sound').onclick=()=>{video.muted=!video.muted;};
$('speed').onchange=()=>{video.defaultPlaybackRate=video.playbackRate=Number($('speed').value);};
$('prev').onclick=()=>frame(-1);
$('next').onclick=()=>frame(1);
$('copy').hidden=location.protocol==='file:';
$('copy').onclick=async()=>{
  const url=new URL('?film='+film.id,location.href).href;
  try{await navigator.clipboard.writeText(url);report('Filmlink kopiert.');}catch{report(url);}
};
$('fullscreen').hidden=!(canFull||video.webkitEnterFullscreen);
$('fullscreen').onclick=async()=>{
  try{
    if(document.fullscreenElement)await document.exitFullscreen();
    else if(canFull)await player.requestFullscreen();
    else video.webkitEnterFullscreen();
  }catch{report('Vollbild ist hier nicht verfügbar.');}
};
document.addEventListener('fullscreenchange',()=>label($('fullscreen'),document.fullscreenElement?'Vollbild beenden':'Vollbild'));
range.oninput=()=>seek(Number(range.value));
video.onloadedmetadata=()=>{
  if(pending!==null)seek(pending);
  video.playbackRate=Number($('speed').value);
  draw();
};
video.onplay=video.onpause=video.onended=video.onseeked=sync;
video.onvolumechange=audio;
video.onerror=()=>{$('error').hidden=false;$('start').hidden=true;};
document.addEventListener('keydown',e=>{
  if(e.ctrlKey||e.metaKey||e.altKey||e.target.matches('input,select,textarea'))return;
  if(e.key===','||e.key==='.'){e.preventDefault();frame(e.key===','?-1:1);}
  if(e.key===' '&&!e.target.closest('button,a')){e.preventDefault();toggle();}
  if(e.key==='ArrowRight'||e.key==='ArrowLeft'){e.preventDefault();seek(video.currentTime+(e.key==='ArrowRight'?5:-5));}
});
select(current());
video.controls=false;
player.querySelector('.controls').hidden=false;
