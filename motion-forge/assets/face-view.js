// One portrait camera with art-directed lights and bounded inspection angles.
function makePortraitView(canvas) {
  'use strict';
  const T=MF3;
  const scene=new T.Scene(),camera=new T.PerspectiveCamera(26,1,.25,300);
  const renderer=new T.WebGLRenderer({canvas,alpha:true,antialias:true,powerPreference:'high-performance'});
  renderer.setClearColor(0,0);
  renderer.outputColorSpace=T.SRGBColorSpace;
  renderer.toneMapping=T.NeutralToneMapping;
  renderer.toneMappingExposure=1.02;
  scene.add(new T.HemisphereLight(0xfff5e8,0xe5ccdd,1.30));
  function light(color,power,x,y,z) {
    const source=new T.DirectionalLight(color,power);
    source.position.set(x,y,z);
    scene.add(source);
  }
  light(0xfff8ee,2.24,-3.3,4.6,5.6);
  light(0xc9e6ff,.69,4.2,.9,4.8);
  light(0xd0eaff,3.8,3.3,2.4,-4.2);
  light(0xffcca2,1.82,-4.8,3.7,-2.8);
  const model=makePortrait(T,scene);
  const controls=new T.OrbitControls(camera,canvas);
  controls.enablePan=false;
  controls.enableDamping=true;
  controls.dampingFactor=.18;
  controls.rotateSpeed=.64;
  controls.minPolarAngle=1.05;
  controls.maxPolarAngle=1.91;
  controls.minAzimuthAngle=-1.52;
  controls.maxAzimuthAngle=1.52;
  controls.target.set(0,-2.04,0);
  let distance=80,dirty=true,basePixelRatio=1,scale=1;
  let playbackScale=1,elapsed=0,frames=0;
  // Change only raster resolution on slower devices. Source samples and
  // playback time stay intact. Paused frames always use full resolution.
  function quality(playing,dt) {
    if(playing && dt>0 && dt<.18) {
      elapsed+=dt;frames++;
      if(frames>=32) {
        const average=elapsed/frames;
        if(average>.029)playbackScale=Math.max(.72,playbackScale-.14);
        else if(average<.018 && frames>=180)playbackScale=Math.min(1,playbackScale+.14);
        if(average>=.018 || frames>=180){elapsed=0;frames=0;}
      }
    } else if(!playing) {elapsed=0;frames=0;}
    const next=playing?playbackScale:1;
    if(Math.abs(scale-next)>.01) {
      scale=next;
      renderer.setPixelRatio(basePixelRatio*scale);
      dirty=true;
    }
  }
  function resize() {
    const w=canvas.clientWidth,h=canvas.clientHeight;
    if (!w || !h) return;
    basePixelRatio=Math.min(1.7,Math.max(1.18,window.devicePixelRatio || 1),Math.sqrt(2350000/(w*h)));
    const factor=basePixelRatio*scale;
    renderer.setPixelRatio(factor);
    renderer.setSize(w,h,false);
    camera.aspect=w/h;
    camera.updateProjectionMatrix();
    const old=camera.position.clone().sub(controls.target);
    const ratio=old.length()/distance;
    const span=Math.max(36.8,22.4/camera.aspect);
    distance=span/(2*Math.tan(camera.fov*Math.PI/360));
    controls.minDistance=.53*distance;
    controls.maxDistance=distance*1.52;
    if (ratio>.05) camera.position.copy(old.normalize().multiplyScalar(distance*ratio).add(controls.target));
    controls.update();
    dirty=true;
  }
  function view(angle=-.10,pitch=.038) {
    controls.enableDamping=false;
    controls.update();
    camera.position.set(Math.sin(angle)*Math.cos(pitch),Math.sin(pitch),Math.cos(angle)*Math.cos(pitch));
    camera.position.multiplyScalar(distance).add(controls.target);
    controls.update();
    controls.enableDamping=true;
    dirty=true;
  }
  function draw() {
    controls.update();
    if (!dirty) return;
    renderer.render(scene,camera);
    dirty=false;
  }
  function pose(curves,head,neck,body) {
    model.apply(curves,head,neck,body);
    dirty=true;
  }
  controls.addEventListener('change',()=>{dirty=true;});
  canvas.addEventListener('webglcontextrestored',()=>{dirty=true;});
  new ResizeObserver(resize).observe(canvas);
  resize();
  view();
  return {draw,pose,view,resize,quality};
}
