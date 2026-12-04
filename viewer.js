const $ = id => document.getElementById(id);
const rows = D.metrics, hasDEM = D.profiles.length > 0;
const footprintEngine = D.backend === 'cugeo' ? 'cuGeo Geometry' : 'GEOS';
$('processing-engine').textContent = 'v2 \u00b7 ' + footprintEngine + ' footprints' +
  (hasDEM ? ' \u00b7 ' + D.rasterEngine + ' elevations. ' : '. ');
const [west,north,east,south] = D.bounds;
const preset = [[D.section[0],D.section[2]],[D.section[1],D.section[2]]];
const phaseNames = ['Post-eruption','Phase 1 · Geldingadalir vents','Phase 2 · New fissures',
  'Phase 3 · Activity at one vent','Phase 4 · Episodic emplacement','Phase 5 · Pause and final activity'];
const phaseBounds = ['After 18 Sep','19 Mar – 5 Apr','5–27 Apr','27 Apr – 28 Jun','28 Jun – 2 Sep','2–18 Sep'];
const stampDay = s => s.slice(0,8);
const shortDate = r => r.date.split(' ').slice(0,2).join(' ');
const labels = rows.map(r => rows.filter(v=>stampDay(v.survey)===stampDay(r.survey)).length>1 ? r.date : shortDate(r));
const fmt = (v,n=1) => v==null ? '—' : v.toLocaleString('en-US',{minimumFractionDigits:n,maximumFractionDigits:n});
const metric = (label,value) => '<div class="metric"><span>'+label+'</span><strong>'+value+'</strong></div>';
const key = (name,color) => '<span class="key"><i class="sw" style="background:'+color+'"></i>'+name+'</span>';
const clamp = (v,lo,hi) => Math.max(lo,Math.min(hi,v));
const time=$('time'), map=$('map'), blendImg=$('blend'), canvas=$('terrain-canvas');
const hasPhotos=Boolean(D.photos?.some(Boolean));
const allStops=rows.map((_,i)=>i), photoStops=allStops.filter(i=>D.photos?.[i]);
let stops=hasPhotos?photoStops:allStops, last=stops.length-1, returnSurvey=null, highlights=true;
let wantPhoto=hasPhotos, current=-1, position=last, playing=false, animation=0, scene=null;
let layer=hasPhotos?'photo':'change', contrast=1, playSpeed=1, clockTime=0;
const speedInput=$('speed'), detailImages=[$('detail-base'),$('detail-next')], maskImages=[$('mask-base'),$('mask-next')];
let in3D=false, dissolving='';
let phaseButtons=[];
function surveyDetails(i) {
  const stop=stops.indexOf(i), prior=stops[stop-1];
  const r=wantPhoto?{...rows[i],...D.photoIntervals[i]}:rows[i], from=prior===undefined?'Pre-eruption':labels[prior];
  $('phase').textContent=phaseNames[r.phase]+' · '+phaseBounds[r.phase];
  $('period').textContent=from+' → '+labels[i];
  $('acquired').textContent=(wantPhoto?'Photo ':'Survey ')+(stop+1)+' of '+stops.length+' · '+r.date+' UTC, 2021';
  phaseButtons.forEach(({btn,phase})=>btn.setAttribute('aria-current',String(phase===r.phase)));
  $('metrics').innerHTML=metric('New ground covered',fmt(r.new_km2,3)+' km²')+
    (hasDEM&&stop?metric('Net change on earlier lava',fmt(r.old_net_volume_Mm3,2)+' million m³'):'')+
    (hasDEM?metric('Volume on new ground',fmt(r.new_volume_Mm3,2)+' million m³'):metric('Mapped area',fmt(r.area_km2,3)+' km²'));
  $('keys').innerHTML=key('New footprint','#f4bb45')+(i?(hasDEM?key('Within threshold','#777771')+key('Lowering','#4e95b4')+key('Missing elevation pair','#9f84a4'):key('Earlier footprint','#777771')):'');
  $('ramp').innerHTML=hasDEM&&i?'Rise on earlier lava <span>'+fmt(r.display_threshold_m)+' m</span><span class="ramp"></span><span>40+ m</span>':'';
  time.setAttribute('aria-valuetext',r.date+' UTC, '+phaseNames[r.phase]);
  chart();
}
function setImage(img,i) {
  const source=layer==='hybrid'?'hybrids':layer==='change'?'maps':highlights?'markedPhotos':'photos';
  const id=source+i;
  if(img.dataset.frameKey===id)return;
  img.dataset.frameKey=id;img.src=D[source][i];
}
function setDetail(slot,i) {
  const detail=detailImages[slot], mask=maskImages[slot];
  detail.hidden=layer!=='photo'||contrast===1||!D.detailMasks?.[i];
  if(detail.hidden)return;
  const key=String(i);
  if(mask.dataset.frameKey!==key){
    mask.dataset.frameKey=key;mask.src=D.detailMasks[i];
    detail.style.maskImage='url("'+D.detailMasks[i]+'")';
  }
  setImage(detail,i);
  detail.style.filter='brightness('+contrast+')';
}
function seek(value,force=false) {
  position=clamp(value,0,last);time.value=position;
  const k=Math.floor(position),i=stops[k],j=stops[Math.min(last,k+1)],fraction=position-k;
  const ease=wantPhoto?fraction*fraction*(3-2*fraction):clamp((fraction-0.15)/0.7,0,1);
  const mix=window.matchMedia('(prefers-reduced-motion: reduce)').matches?0:ease;
  const changed=i!==current||force;
  if(changed){
    current=i;setImage(map,i);setImage(blendImg,j);
    setDetail(0,i);setDetail(1,j);
    map.alt=({photo:'Aerial survey photograph, ',hybrid:'Surface change on aerial photography, ',change:'Mapped lava surface change ending '})[layer]+rows[i].date+' UTC';
    $('map-legend').hidden=layer==='photo';
    $('photo-caption').hidden=!wantPhoto;
    $('photo-options').hidden=layer!=='photo';
    $('contrast-control').hidden=!D.detailMasks?.[i];
    if(layer==='hybrid'){
      $('photo-caption').textContent=k?'Colors show change since the previous flight inside the mapped lava outline.':'Gold marks the first mapped lava footprint above the pre-eruption terrain.';
    }else{
      $('photo-caption').textContent=highlights?'Gold marks newly covered ground. The pale line follows the rest of the mapped lava edge.':'Aerial photograph with terrain relief outside the flight coverage.';
    }
    $('photo-layer').setAttribute('aria-pressed',String(layer==='photo'));
    $('hybrid-layer').setAttribute('aria-pressed',String(layer==='hybrid'));
    $('change-layer').setAttribute('aria-pressed',String(!wantPhoto));
    surveyDetails(i);
  }
  $('blend-frame').style.opacity=mix;
  const transition=fraction>0 && mix>0 ? labels[i]+' → '+labels[j] : '';
  if(transition!==dissolving || changed){dissolving=transition;status();}
  if(in3D)scene.update(current,sections.map(s=>s.points),map,blendImg,mix,wantPhoto?j:i,maskImages,layer==='photo'&&D.detailMasks?contrast-1:0);
  $('prev').disabled=position<=0;$('next').disabled=position>=last;
}
function stop(){
  playing=false;cancelAnimationFrame(animation);$('play').textContent='Play';
}
function stepTo(i){stop();returnSurvey=null;seek(i);}
time.max=last;
time.addEventListener('input',()=>{stop();returnSurvey=null;seek(Number(time.value));});
time.addEventListener('change',()=>stepTo(Math.round(position)));
time.addEventListener('keydown',e=>{
  const actions={ArrowLeft:Math.ceil(position)-1,ArrowRight:Math.floor(position)+1,Home:0,End:last};
  if(e.key in actions){e.preventDefault();stepTo(actions[e.key]);}
});
$('prev').onclick=()=>stepTo(Math.ceil(position)-1);$('next').onclick=()=>stepTo(Math.floor(position)+1);
function advance(now){
  const elapsed=Math.max(0,now-clockTime);
  clockTime=Math.max(now,clockTime);
  if(elapsed>0)seek(position+elapsed/1400*playSpeed);
  if(position>=last)stop();
}
speedInput.addEventListener('input',()=>{
  const value=Number(speedInput.value);
  if(!Number.isFinite(value)||value<=0)return;
  if(playing)advance(performance.now());
  playSpeed=value;
});
speedInput.addEventListener('blur',()=>{speedInput.value=String(playSpeed);});
speedInput.addEventListener('keydown',e=>{if(e.key==='Enter')speedInput.blur();});
$('play').onclick=()=>{
  if(playing){stepTo(Math.round(position));return;}
  returnSurvey=null;if(position>=last)seek(0);
  playing=true;$('play').textContent='Pause';
  clockTime=performance.now();
  function tick(now){if(!playing)return;advance(now);if(playing)animation=requestAnimationFrame(tick);}
  animation=requestAnimationFrame(tick);
};
for(const phase of [...new Set(rows.map(r=>r.phase))]){
  const btn=document.createElement('button');
  btn.type='button';btn.textContent=phase?'Phase '+phase:'After';btn.title=phaseNames[phase]+' · '+phaseBounds[phase];
  btn.onclick=()=>{const k=stops.findIndex(i=>rows[i].phase===phase);if(k>=0)stepTo(k);};$('ticks').appendChild(btn);phaseButtons.push({btn,phase});
}
$('layer-switch').hidden=!hasPhotos;
function selectLayer(nextLayer) {
  if(nextLayer===layer)return;
  layer=nextLayer;
  const photo=layer!=='change';
  if(photo===wantPhoto){seek(position,true);return;}
  stop();
  const target=photo?current:(returnSurvey??current);
  wantPhoto=photo;stops=photo?photoStops:allStops;last=stops.length-1;time.max=last;
  const k=Math.max(0,stops.findLastIndex(i=>i<=target));
  returnSurvey=photo&&stops[k]!==target?target:null;
  seek(k,true);
  if(returnSurvey!==null)$('map-status').textContent='No aerial photo on '+labels[target]+'. Showing the preceding flight on '+labels[current]+'.';
}
$('hybrid-layer').hidden=!D.hybrids?.some(Boolean);
$('photo-layer').onclick=()=>selectLayer('photo');
$('change-layer').onclick=()=>selectLayer('change');
$('hybrid-layer').onclick=()=>selectLayer('hybrid');
$('highlight').addEventListener('change',()=>{highlights=$('highlight').checked;seek(position,true);});
$('contrast').addEventListener('input',()=>{
  contrast=Number($('contrast').value);
  $('contrast-value').textContent=contrast+'×';
  const k=Math.floor(position);
  setDetail(0,stops[k]);setDetail(1,stops[Math.min(last,k+1)]);
  seek(position);
});
$('section').hidden=!hasDEM;$('view-switch').hidden=!D.terrain;$('draw').hidden=!D.terrain;
function status() {
  const label=sectionLetter(nextSectionId);
  $('map-status').textContent=edit?(firstPoint?'Move '+label+'′ to preview the profile. Click or release to finish.':'Drag to draw '+label+'–'+label+'′, or click its two endpoints.'):
    dissolving?'Dissolve: '+dissolving+'. Measurements shown for '+labels[current]+'.':
    in3D?'Drag to orbit · Shift-drag or right-drag to pan · Scroll to zoom · 2× vertical exaggeration.':
    wantPhoto?'Photo timeline · '+photoStops.length+' flights. Shaded relief fills gaps in photographic coverage.':
    'One stop per survey. Playback gives each interval equal screen time.';
}
function view(use3D) {
  if(use3D&&!scene) {
    try {scene=terrainView(canvas,D.terrain,D.bounds,positionHandles,()=>!edit&&!gesture);}
    catch(e){$('map-status').textContent=e.message;return;}
  }
  in3D=use3D;canvas.hidden=!use3D;
  $('camera-tools').hidden=!use3D;
  $('overlay').hidden=use3D;$('north').hidden=use3D;$('scale').hidden=use3D;
  // SVG elements do not implement the HTML hidden property in all browsers.
  $('overlay').style.display=use3D?'none':'';
  $('flat').setAttribute('aria-pressed',String(!use3D));$('three').setAttribute('aria-pressed',String(use3D));
  seek(position);positionHandles();status();
}
$('flat').onclick=()=>{endEdit();view(false);};$('three').onclick=()=>{endEdit();view(true);};
$('pan-camera').onclick=()=>$('pan-camera').setAttribute('aria-pressed',String(scene.togglePan()));
$('reset-camera').onclick=()=>scene.resetCamera();
const shell=$('viewer'), fullscreenButton=$('fullscreen');
let expanded=false;
function setExpanded(active) {
  if(expanded===active)return;
  expanded=active;
  if(active)shell.classList.add('expanded');else shell.classList.remove('expanded');
  fullscreenButton.textContent=active?'Exit fullscreen':'Fullscreen';
  fullscreenButton.setAttribute('aria-pressed',String(active));
  if(!active)fullscreenButton.focus({preventScroll:true});
  if(in3D)scene.schedule();
}
fullscreenButton.onclick=async()=>{
  if(expanded){
    if(document.fullscreenElement===shell)await document.exitFullscreen();
    else setExpanded(false);
    return;
  }
  if(shell.requestFullscreen && document.fullscreenEnabled!==false){
    try {await shell.requestFullscreen();setExpanded(document.fullscreenElement===shell);return;}
    catch { /* Embedded previews can allow a viewport layout but deny native fullscreen. */ }
  }
  setExpanded(true);
};
document.addEventListener('fullscreenchange',()=>setExpanded(document.fullscreenElement===shell));
document.addEventListener('keydown',e=>{
  if(e.key==='Escape'&&expanded&&!document.fullscreenElement)setExpanded(false);
});
for(const img of [map,blendImg,...maskImages])img.addEventListener('load',()=>{if(in3D)scene.schedule();});
setupSections();overlay();status();seek(last,true);
