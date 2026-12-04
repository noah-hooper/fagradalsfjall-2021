// Each transect owns its endpoints, sampled elevations and plot.
const sections=[];
let nextSectionId=1, draft=null, dragged=null, savedPoints=null;
let edit=false, firstPoint=null, gesture=null, previewJob=0, pendingPoint=null;
const gridCache=new Map();
const plotLeft=43,plotRight=453,plotTop=13,plotBottom=137;
const lineColors=['#c4cbc7','#e7bc5e','#ee795f'];
const hoverHint='<span class="profile-hint">Move over the profile to read elevations. Gaps mark missing survey coverage.</span>';

function sectionLetter(id){
  let name='';
  for(let n=id+1;n>0;n=Math.floor((n-1)/26))name=String.fromCharCode(65+(n-1)%26)+name;
  return name;
}
function sectionNode(s,part){return $(part+'-'+s.id);}
function getGrid(i){
  if(!gridCache.has(i)){
    const packed=D.terrain.frames[i];
    const bytes=Uint8Array.fromBase64?Uint8Array.fromBase64(packed):Uint8Array.from(atob(packed),c=>c.charCodeAt(0));
    gridCache.set(i,new Int16Array(bytes.buffer,bytes.byteOffset,bytes.byteLength/2));
  }
  return gridCache.get(i);
}
function sampleSection(s){
  const [a,b]=s.points,g=D.terrain;
  s.length=Math.hypot(b[0]-a[0],b[1]-a[1]);
  if(s.points===preset)s.profiles=D.profiles;
  else{
    const steps=Math.max(1,Math.ceil(s.length/g.spacing));
    const cells=Array.from({length:steps+1},(_,j)=>{
      const t=j/steps,col=Math.round((a[0]+t*(b[0]-a[0])-g.x0)/g.spacing);
      const row=Math.round((g.y0-a[1]-t*(b[1]-a[1]))/g.spacing);
      return col<0||row<0||col>=g.cols||row>=g.rows?-1:row*g.cols+col;
    });
    s.profiles=g.frames.map((_,i)=>{
      const heights=getGrid(i);
      return cells.map(k=>k<0||heights[k]===-32768?null:heights[k]/10);
    });
  }
  let min=Infinity,max=-Infinity;
  for(const curve of s.profiles)for(const v of curve)if(v!==null){min=Math.min(min,v);max=Math.max(max,v);}
  s.lo=Number.isFinite(min)?Math.floor(min/25)*25:0;
  s.hi=Number.isFinite(max)?Math.max(s.lo+25,Math.ceil(max/25)*25):100;
  sectionNode(s,'title').textContent=s.name+'–'+s.name+'′'+(s.points===preset?' · Geldingadalir':'');
  if(s.id===0)sectionNode(s,'reset').hidden=s.points===preset;
}
function drawProfile(s){
  const previous=stops[stops.indexOf(current)-1];
  const indices=previous===undefined?[0,current+1]:[0,previous+1,current+1];
  s.plotted=indices.map(i=>s.profiles[i]);s.names=indices.map(i=>i===0?'Pre-eruption':labels[i-1]);
  const yp=y=>plotBottom-(plotBottom-plotTop)*(y-s.lo)/(s.hi-s.lo);
  const text=(x,y,str,align='start')=>'<text x="'+x+'" y="'+y+'" text-anchor="'+align+'" fill="#b6bfbd" font-size="12">'+str+'</text>';
  let svg='';
  const interval=Math.max(25,25*Math.ceil((s.hi-s.lo)/125));
  for(let y=s.lo;y<=s.hi;y+=interval)svg+='<path d="M'+plotLeft+' '+yp(y)+'H'+plotRight+'" stroke="#374244"/>'+text(plotLeft-6,yp(y)+4,y,'end');
  for(let i=0;i<=4;i++)svg+=text(plotLeft+i*(plotRight-plotLeft)/4,155,Math.round(i*s.length/4),'middle');
  svg+=text((plotLeft+plotRight)/2,174,'Distance from '+s.name+' (m)','middle');
  const colors=indices.map((_,j)=>j===indices.length-1?lineColors[2]:lineColors[j]);
  s.plotted.forEach((curve,j)=>{
    let path='',pen=false;
    curve.forEach((v,k)=>{
      if(v===null){pen=false;return;}
      path+=(pen?'L':'M')+(plotLeft+(plotRight-plotLeft)*k/(curve.length-1)).toFixed(1)+' '+yp(v).toFixed(1);
      pen=true;
    });
    svg+='<path fill="none" stroke="'+colors[j]+'" stroke-width="'+(j===indices.length-1?2.4:1.6)+'" '+(j===0?'stroke-dasharray="4 3"':'')+' d="'+path+'"/>';
  });
  sectionNode(s,'profile').innerHTML=svg+'<path id="cursor-'+s.id+'" stroke="#e9e9df" stroke-dasharray="3 3" visibility="hidden"/>';
  sectionNode(s,'lines').innerHTML=s.names.map((name,j)=>'<span><i class="linemark" style="background:'+colors[j]+'"></i>'+name+'</span>').join('');
  if(s.hover==null)sectionNode(s,'readout').innerHTML=hoverHint;else readProfile(s,s.hover);
}
function chart(){for(const s of sections)drawProfile(s);}
function readProfile(s,fraction){
  const idx=Math.round(clamp(fraction,0,1)*(s.plotted[0].length-1)),t=idx/(s.plotted[0].length-1);
  const x=plotLeft+t*(plotRight-plotLeft),cursor=sectionNode(s,'cursor');
  cursor.setAttribute('d','M'+x+' '+plotTop+'V'+plotBottom);cursor.setAttribute('visibility','visible');
  sectionNode(s,'readout').textContent=fmt(t*s.length,0)+' m from '+s.name+' · '+s.plotted.map((c,k)=>s.names[k]+' '+(c[idx]==null?'no data':fmt(c[idx])+' m')).join(' · ');
}
function addSection(id,points){
  const s={id,name:sectionLetter(id),points},n=s.name,range=n+'–'+n+'′';
  $('section-list').insertAdjacentHTML('beforeend',
    '<section class="section-card" id="card-'+id+'" aria-labelledby="title-'+id+'"><div class="profile-heading"><h4 class="sectionhead" id="title-'+id+'"></h4>'+
    (id===0?'<button type="button" id="reset-0" aria-label="Reset '+range+'">Reset</button>':'')+
    '<button type="button" id="action-'+id+'" aria-label="Remove '+range+'">Remove</button></div>'+
    '<div class="note">Ellipsoidal elevation (m)</div><svg class="profile" id="profile-'+id+'" viewBox="0 0 470 177" role="img" aria-label="Elevation along '+range+'"></svg>'+
    '<div class="lines" id="lines-'+id+'"></div><div class="readout" id="readout-'+id+'"></div></section>');
  for(const k of [0,1]){
    const label=n+(k?'′':'');
    $('frame').insertAdjacentHTML('beforeend','<button type="button" hidden class="section-handle" id="end'+k+'-'+id+'" data-section="'+id+'" data-endpoint="'+k+'" aria-label="Move endpoint '+label+'" title="Drag '+label+' or use arrow keys">'+label+'</button>');
    sectionNode(s,'end'+k).addEventListener('keydown',e=>{
      const dir={ArrowLeft:[-1,0],ArrowRight:[1,0],ArrowUp:[0,1],ArrowDown:[0,-1]}[e.key];
      if(!dir||edit||gesture)return;
      e.preventDefault();
      const step=D.terrain.spacing*(e.shiftKey?5:1),p=s.points[k],next=s.points.slice();
      next[k]=[clamp(p[0]+dir[0]*step,west,east),clamp(p[1]+dir[1]*step,south,north)];
      if(validLength(next))moveSection(s,next);
    });
  }
  const plot=sectionNode(s,'profile');
  plot.addEventListener('pointermove',e=>{
    const m=plot.getScreenCTM?.(),r=plot.getBoundingClientRect();
    const x=m?new DOMPoint(e.clientX,e.clientY).matrixTransform(m.inverse()).x:(e.clientX-r.left)*470/r.width;
    s.hover=(x-plotLeft)/(plotRight-plotLeft);readProfile(s,s.hover);
  });
  plot.addEventListener('pointerleave',()=>{s.hover=null;sectionNode(s,'cursor')?.setAttribute('visibility','hidden');sectionNode(s,'readout').innerHTML=hoverHint;});
  sectionNode(s,'action').onclick=()=>{
    if(s===draft||s===dragged)endEdit();
    if(!sections.includes(s))return;
    removeSection(s);refreshTraces();
  };
  if(id===0)sectionNode(s,'reset').onclick=()=>{if(s===dragged)endEdit();moveSection(s,preset);};
  sections.push(s);sampleSection(s);
  if(current>=0)drawProfile(s);
  return s;
}
function removeSection(s){
  sections.splice(sections.indexOf(s),1);
  for(const key of ['card','end0','end1'])sectionNode(s,key).remove();
}
function moveSection(s,points){
  s.points=points;sampleSection(s);drawProfile(s);refreshTraces();
}
function positionHandle(node,p){
  const uv=p&&(in3D?scene?.screen(p):[(p[0]-west)/(east-west),(north-p[1])/(north-south)]);
  node.hidden=!uv||Math.min(uv[0],uv[1])<0||Math.max(uv[0],uv[1])>1;
  if(!node.hidden){node.style.left=100*uv[0]+'%';node.style.top=100*uv[1]+'%';}
}
function positionHandles(){
  for(const s of sections)s.points.forEach((p,k)=>positionHandle(sectionNode(s,'end'+k),p));
  positionHandle($('section-origin'),draft?null:firstPoint);
}
function overlay(){
  $('overlay').innerHTML=sections.map(s=>{
    const d='M'+s.points.map(([x,y])=>(x-west)+' '+(north-y)).join('L');
    return '<path d="'+d+'" stroke="#202628" stroke-width="18"/><path d="'+d+'" stroke="white" stroke-width="7" stroke-dasharray="28 16"/>';
  }).join('');
  positionHandles();
}
function refreshTraces(){overlay();if(in3D)seek(position);}
function validLength([a,b]){return a&&b&&Math.hypot(a[0]-b[0],a[1]-b[1])>=D.terrain.spacing;}
function groundAt(x,y){
  const rect=(in3D?canvas:$('frame')).getBoundingClientRect(),u=(x-rect.left)/rect.width,v=(y-rect.top)/rect.height;
  if(!Number.isFinite(u+v)||Math.min(u,v)<0||Math.max(u,v)>1)return null;
  return in3D?scene.pick(u,v):[west+u*(east-west),north-v*(north-south)];
}
function previewSection(x,y){
  const p=groundAt(x,y);
  if(!p)return false;
  const points=edit?[firstPoint,p]:dragged.points.slice();
  if(!edit)points[gesture.endpoint]=p;
  if(!validLength(points))return false;
  if(edit&&!draft){draft=addSection(nextSectionId,points);refreshTraces();}
  else moveSection(edit?draft:dragged,points);
  return true;
}
function clearPreview(){
  if(previewJob)cancelAnimationFrame(previewJob);
  previewJob=0;pendingPoint=null;
}
function endEdit(restore=true){
  clearPreview();
  if(draft){if(restore)removeSection(draft);else nextSectionId++;}
  if(restore&&dragged&&savedPoints&&dragged.points!==savedPoints)moveSection(dragged,savedPoints);
  const id=gesture?.id;
  gesture=null;dragged=null;savedPoints=null;draft=null;edit=false;firstPoint=null;
  const frame=$('frame');
  if(id!==undefined&&frame.hasPointerCapture?.(id))frame.releasePointerCapture(id);
  $('draw').textContent='Draw section';frame.classList.remove('drawing');
  refreshTraces();status();
}
function setupSections(){
  if(hasDEM)addSection(0,preset);
  const frame=$('frame');
  $('draw').onclick=()=>{
    if(edit){endEdit();return;}
    edit=true;$('draw').textContent='Cancel';frame.classList.add('drawing');status();
  };
  document.addEventListener('keydown',e=>{if(e.key==='Escape'&&(edit||gesture))endEdit();});
  frame.addEventListener('pointerdown',e=>{
    const handle=e.target.closest?.('[data-endpoint]');
    if((!edit&&!handle)||!D.terrain||e.button!==0||gesture)return;
    e.preventDefault();e.stopPropagation();
    const second=Boolean(firstPoint);
    if(edit&&!second){
      firstPoint=groundAt(e.clientX,e.clientY);if(!firstPoint)return;
      positionHandles();status();
    }
    if(!edit){
      dragged=sections.find(s=>s.id===Number(handle.dataset.section));
      if(!dragged)return;
      savedPoints=dragged.points;
    }
    gesture={id:e.pointerId,x:e.clientX,y:e.clientY,second,endpoint:edit?1:Number(handle.dataset.endpoint)};
    frame.setPointerCapture(e.pointerId);
  },true);
  frame.addEventListener('pointermove',e=>{
    if(gesture&&gesture.id!==e.pointerId)return;
    if(!gesture&&!(edit&&firstPoint))return;
    pendingPoint=[e.clientX,e.clientY];
    if(!previewJob)previewJob=requestAnimationFrame(()=>{previewJob=0;if(pendingPoint)previewSection(...pendingPoint);pendingPoint=null;});
  },true);
  frame.addEventListener('pointerup',e=>{
    if(!gesture||gesture.id!==e.pointerId)return;
    e.preventDefault();e.stopPropagation();clearPreview();
    const moved=Math.hypot(e.clientX-gesture.x,e.clientY-gesture.y)>=3;
    if(!edit||gesture.second||moved){
      const valid=previewSection(e.clientX,e.clientY);
      if(valid||!edit){endEdit(!valid);return;}
    }
    gesture=null;
    if(frame.hasPointerCapture(e.pointerId))frame.releasePointerCapture(e.pointerId);
  },true);
  for(const event of ['pointercancel','lostpointercapture'])frame.addEventListener(event,e=>{
    if(gesture?.id===e.pointerId&&e.target===frame)endEdit();
  });
}
