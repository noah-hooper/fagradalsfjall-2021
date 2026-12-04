// The plan view and the mesh use the same projected metre coordinates.
function terrainView(canvas, grid, bounds, afterDraw, canNavigate) {
  const gl = canvas.getContext('webgl', {alpha:false, antialias:true});
  if (!gl) throw Error('3D requires WebGL. The map and cross-section remain available.');
  const vs = `attribute vec3 world;
attribute vec2 texcoord;
attribute vec2 illumination;
attribute float nextHeightDelta;
uniform float terrainBlend;
uniform vec4 camera;
uniform vec3 focus;
uniform vec2 scale;
varying vec2 uv;
varying float shade;
void main() {
  float x = dot(world.xy, vec2(camera.x, -camera.y));
  float y = dot(world.xy, camera.yx);
  float z = world.z + nextHeightDelta * terrainBlend;
  float up = y * camera.w + z * camera.z;
  float depth = y * camera.z - z * camera.w;
  float focusX = dot(focus.xy, vec2(camera.x, -camera.y));
  float focusUp = dot(focus.xy, camera.yx) * camera.w + focus.z * camera.z;
  gl_Position = vec4((x-focusX) * scale.x, (up-focusUp) * scale.y, depth * 0.42, 1.0);
  uv = texcoord;
  shade = mix(illumination.x, illumination.y, terrainBlend);
}`;
  const fs = `precision mediump float;
uniform sampler2D base;
uniform sampler2D nextImage;
uniform sampler2D baseMask;
uniform sampler2D nextMask;
uniform vec2 lift;
uniform float blend;
uniform float line;
varying vec2 uv;
varying float shade;
void main() {
  vec3 a = texture2D(base, uv).rgb, b = texture2D(nextImage, uv).rgb;
  a = mix(a, min(a * (1.0 + lift.x), 1.0), texture2D(baseMask, uv).a);
  b = mix(b, min(b * (1.0 + lift.y), 1.0), texture2D(nextMask, uv).a);
  gl_FragColor = line > 0.5 ? vec4(1.0,0.96,0.81,1.0) :
      vec4(mix(a, b, blend) * shade, 1.0);
}`;
  function shader(type, source) {
    const s = gl.createShader(type);
    gl.shaderSource(s,source); gl.compileShader(s);
    if (!gl.getShaderParameter(s,gl.COMPILE_STATUS)) throw Error(gl.getShaderInfoLog(s));
    return s;
  }
  const program=gl.createProgram();
  gl.attachShader(program,shader(gl.VERTEX_SHADER,vs));
  gl.attachShader(program,shader(gl.FRAGMENT_SHADER,fs)); gl.linkProgram(program);
  if (!gl.getProgramParameter(program,gl.LINK_STATUS)) throw Error(gl.getProgramInfoLog(program));
  gl.useProgram(program);
  const world=gl.getAttribLocation(program,'world'), uv=gl.getAttribLocation(program,'texcoord');
  const illumination=gl.getAttribLocation(program,'illumination');
  const heightDelta=gl.getAttribLocation(program,'nextHeightDelta');
  const uniform=name=>gl.getUniformLocation(program,name);
  const camera=uniform('camera'),scale=uniform('scale'),blend=uniform('blend'),line=uniform('line');
  const terrainBlend=uniform('terrainBlend');
  const focusUniform=uniform('focus');
  gl.uniform1i(uniform('base'),0); gl.uniform1i(uniform('nextImage'),1);
  gl.uniform1i(uniform('baseMask'),2); gl.uniform1i(uniform('nextMask'),3);
  const lift=uniform('lift');
  const textures=[0,1,2,3].map(k=>{
    const tx=gl.createTexture(); gl.activeTexture(gl.TEXTURE0+k); gl.bindTexture(gl.TEXTURE_2D,tx);
    for(const wrap of [gl.TEXTURE_WRAP_S,gl.TEXTURE_WRAP_T]) gl.texParameteri(gl.TEXTURE_2D,wrap,gl.CLAMP_TO_EDGE);
    for(const filter of [gl.TEXTURE_MIN_FILTER,gl.TEXTURE_MAG_FILTER]) gl.texParameteri(gl.TEXTURE_2D,filter,gl.LINEAR);
    gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA,1,1,0,gl.RGBA,gl.UNSIGNED_BYTE,new Uint8Array([36,43,45,255]));
    return tx;
  });
  const mesh=gl.createBuffer(), triangles=gl.createBuffer(), trace=gl.createBuffer();
  const [west,north,east,south]=bounds, unit=(east-west)/2, cx=(east+west)/2, cy=(north+south)/2;
  const nil=-32768;
  let meshHeights, targetHeights, nextSurvey=-1;
  let positions,faces,projected,pickKey='',drawnBlend=0;
  const home={heading:-0.35,tilt:0.8,zoom:0.92};
  let {heading,tilt,zoom}=home;
  let focus=[0,0,0], panMode=false;
  let lastSurvey=-1, count=0, lastSection=null, lineCount=0;
  let images=[], opacity=0, needsDraw=false, pointer=null;
  const uploaded=['','','',''];
  let strength=0;
  function vertex(x,y,h,light=1,nextLight=light,delta=0) {
    return [(x-cx)/unit,(y-cy)/unit,2*(h/10-220)/unit,(x-west)/(east-west),(north-y)/(north-south),light,nextLight,2*delta/(10*unit)];
  }
  const axis=n=>Array.from({length:Math.ceil((n-1)/3)+1},(_,i)=>Math.min(3*i,n-1));
  const xs=axis(grid.cols), ys=axis(grid.rows);
  const heights=i=>new Int16Array(Uint8Array.from(atob(grid.mesh[i]), c=>c.charCodeAt(0)).buffer);
  function lighting(frame,k,eastIndex,southIndex) {
    const h=frame[k], side=frame[eastIndex], down=frame[southIndex];
    if(h===nil||side===nil||down===nil)return 1;
    const dx=(side-h)/(30*grid.spacing),dy=(down-h)/(30*grid.spacing);
    return 0.65+0.53*Math.max(0,(0.7+0.62*dx+0.42*dy)/Math.hypot(1,dx,dy));
  }
  function rebuild(index,next) {
    meshHeights=index===nextSurvey?targetHeights:heights(index);
    targetHeights=next===index?meshHeights:heights(next);
    nextSurvey=next;
    const vertices=[], valid=[], indices=[];
    for(let r=0;r<ys.length;r++) for(let c=0;c<xs.length;c++) {
      const row=ys[r],col=xs[c],k=r*xs.length+c;
      const h=meshHeights[k];
      const eastIndex=c+1<xs.length?k+1:k, southIndex=r+1<ys.length?k+xs.length:k;
      const light=lighting(meshHeights,k,eastIndex,southIndex);
      const nextLight=index===next?light:lighting(targetHeights,k,eastIndex,southIndex);
      valid.push(h!==nil);
      const dh=h===nil||targetHeights[k]===nil?0:targetHeights[k]-h;
      vertices.push(...vertex(grid.x0+col*grid.spacing,grid.y0-row*grid.spacing,h===nil?0:h,light,nextLight,dh));
    }
    for(let r=0;r<ys.length-1;r++) for(let c=0;c<xs.length-1;c++) {
      const a=r*xs.length+c,b=a+1,d=a+xs.length,e=d+1;
      if(valid[a]&&valid[b]&&valid[d]) indices.push(a,b,d);
      if(valid[d]&&valid[b]&&valid[e]) indices.push(d,b,e);
    }
    positions=new Float32Array(vertices);faces=new Uint16Array(indices);pickKey='';
    gl.bindBuffer(gl.ARRAY_BUFFER,mesh); gl.bufferData(gl.ARRAY_BUFFER,positions,gl.STATIC_DRAW);
    gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER,triangles); gl.bufferData(gl.ELEMENT_ARRAY_BUFFER,faces,gl.STATIC_DRAW);
    count=indices.length; lastSurvey=index; lastSection=null;
  }
  function surfacePoint(x,y,raise=10) {
      const gx=(x-grid.x0)/grid.spacing,gy=(grid.y0-y)/grid.spacing;
      const c=Math.min(xs.length-2,Math.floor(gx/3)),r=Math.min(ys.length-2,Math.floor(gy/3));
      let point=null;
      if(c>=0&&r>=0&&gx<=xs[c+1]&&gy<=ys[r+1]){
        const u=(gx-xs[c])/(xs[c+1]-xs[c]),v=(gy-ys[r])/(ys[r+1]-ys[r]);
        const k=r*xs.length+c, s=xs.length;
        const above=u+v<=1;
        const tri=above?[k,k+1,k+s]:[k+s+1,k+s,k+1], w=above?[1-u-v,u,v]:[u+v-1,1-u,1-v];
        if(tri.every(idx=>meshHeights[idx]!==nil)){
          const h=tri.reduce((sum,idx,j)=>sum+w[j]*meshHeights[idx],0);
          const delta=tri.reduce((sum,idx,j)=>sum+w[j]*(targetHeights[idx]===nil?0:targetHeights[idx]-meshHeights[idx]),0);
          point=vertex(x,y,h+raise,1,1,delta);
        }
      }
      return point;
  }
  function updateTrace(sections) {
    const signature=sections.map(points=>points.join(',')).join('|');
    if(signature===lastSection)return;
    const vertices=[];
    for(const [a,b] of sections){
      const steps=Math.max(1,Math.ceil(Math.hypot(b[0]-a[0],b[1]-a[1])/grid.spacing));
      let prev=null;
      for(let i=0;i<=steps;i++){
        const t=i/steps;
        const point=surfacePoint(a[0]+(b[0]-a[0])*t,a[1]+(b[1]-a[1])*t);
        if(prev&&point)vertices.push(...prev,...point);
        prev=point;
      }
    }
    gl.bindBuffer(gl.ARRAY_BUFFER,trace); gl.bufferData(gl.ARRAY_BUFFER,new Float32Array(vertices),gl.STATIC_DRAW);
    lineCount=vertices.length/8; lastSection=signature;
  }
  // Orthographic projection shared by endpoint labels and frontmost-triangle picking.
  function projector(){
    const ch=Math.cos(heading), sh=Math.sin(heading), ct=Math.cos(tilt), st=Math.sin(tilt);
    const aspect=canvas.clientWidth/canvas.clientHeight;
    const sx=.5*zoom*Math.min(1,1/aspect),sy=.5*zoom*Math.min(1,aspect);
    const focusX=focus[0]*ch-focus[1]*sh, focusUp=(focus[0]*sh+focus[1]*ch)*st+focus[2]*ct;
    return (wx,wy,wz,out,k)=>{
      const row=wx*sh+wy*ch;
      out[k]=.5+sx*(wx*ch-wy*sh-focusX);out[k+1]=.5-sy*(row*st+wz*ct-focusUp);
      out[k+2]=row*ct-wz*st;
    };
  }
  function screen(point){
    if(!positions)return null;
    const p=surfacePoint(...point);
    if(!p)return null;
    const out=[];
    projector()(p[0],p[1],p[2]+p[7]*drawnBlend,out,0);
    return out;
  }
  function pick(u,v){
    if(!positions)return null;
    const key=[heading,tilt,zoom,...focus,canvas.clientWidth,canvas.clientHeight,drawnBlend,lastSurvey,nextSurvey].join(',');
    if(key!==pickKey){
      const project=projector();
      projected=new Float64Array(positions.length/8*3);
      for(let i=0,k=0;i<positions.length;i+=8,k+=3){
        project(positions[i],positions[i+1],positions[i+2]+drawnBlend*positions[i+7],projected,k);
      }
      pickKey=key;
    }
    let hit=null,nearest=Infinity;
    for(let i=0;i<faces.length;i+=3){
      const ai=faces[i],bi=faces[i+1],ci=faces[i+2],a=3*ai,b=3*bi,c=3*ci;
      const ax=projected[a],ay=projected[a+1],bx=projected[b],by=projected[b+1],cx2=projected[c],cy2=projected[c+1];
      if(u<Math.min(ax,bx,cx2)||u>Math.max(ax,bx,cx2)||v<Math.min(ay,by,cy2)||v>Math.max(ay,by,cy2))continue;
      const det=(bx-ax)*(cy2-ay)-(by-ay)*(cx2-ax);
      if(Math.abs(det)<1e-14)continue;
      const wb=((u-ax)*(cy2-ay)-(v-ay)*(cx2-ax))/det,wc=((bx-ax)*(v-ay)-(by-ay)*(u-ax))/det,wa=1-wb-wc;
      if(Math.min(wa,wb,wc)<-1e-8)continue;
      const depth=wa*projected[a+2]+wb*projected[b+2]+wc*projected[c+2];
      if(depth>=nearest)continue;
      nearest=depth;
      hit=[cx+unit*(wa*positions[ai*8]+wb*positions[bi*8]+wc*positions[ci*8]),
           cy+unit*(wa*positions[ai*8+1]+wb*positions[bi*8+1]+wc*positions[ci*8+1])];
    }
    return hit;
  }
  function useBuffer(buffer) {
    gl.bindBuffer(gl.ARRAY_BUFFER,buffer);
    gl.enableVertexAttribArray(world); gl.vertexAttribPointer(world,3,gl.FLOAT,false,32,0);
    gl.enableVertexAttribArray(uv); gl.vertexAttribPointer(uv,2,gl.FLOAT,false,32,12);
    gl.enableVertexAttribArray(illumination); gl.vertexAttribPointer(illumination,2,gl.FLOAT,false,32,20);
    gl.enableVertexAttribArray(heightDelta); gl.vertexAttribPointer(heightDelta,1,gl.FLOAT,false,32,28);
  }
  function draw() {
    needsDraw=false;
    if(canvas.hidden || lastSurvey<0) return;
    const ratio=Math.min(window.devicePixelRatio||1,2);
    const w=Math.max(1,Math.round(canvas.clientWidth*ratio)),h=Math.max(1,Math.round(canvas.clientHeight*ratio));
    if(canvas.width!==w || canvas.height!==h) {canvas.width=w; canvas.height=h;}
    gl.viewport(0,0,w,h); gl.enable(gl.DEPTH_TEST);
    gl.uniform4f(camera,Math.cos(heading),Math.sin(heading),Math.cos(tilt),Math.sin(tilt));
    gl.uniform3f(focusUniform,...focus);
    gl.uniform2f(scale,zoom*Math.min(1,h/w),zoom*Math.min(1,w/h));
    // The previous dissolve already uploaded the next photo. Reuse it immediately
    // when the slider reaches that stop, even while the DOM image is decoding.
    for(const slot of [0,2]){
      if(!images[slot] || uploaded[slot]===images[slot].dataset.frameKey || uploaded[slot+1]!==images[slot].dataset.frameKey)continue;
      [textures[slot],textures[slot+1]]=[textures[slot+1],textures[slot]];
      [uploaded[slot],uploaded[slot+1]]=[uploaded[slot+1],uploaded[slot]];
      for(let k=slot;k<=slot+1;k++){gl.activeTexture(gl.TEXTURE0+k);gl.bindTexture(gl.TEXTURE_2D,textures[k]);}
    }
    for(let k=0;k<images.length;k++) {
      const img=images[k];
      if(!img || !img.complete || !img.naturalWidth || uploaded[k]===img.dataset.frameKey) continue;
      gl.activeTexture(gl.TEXTURE0+k); gl.bindTexture(gl.TEXTURE_2D,textures[k]);
      gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA,gl.RGBA,gl.UNSIGNED_BYTE,img); uploaded[k]=img.dataset.frameKey;
    }
    if(!images[0] || uploaded[0]!==images[0].dataset.frameKey)return;
    gl.clearColor(.105,.135,.145,1);gl.clear(gl.COLOR_BUFFER_BIT|gl.DEPTH_BUFFER_BIT);
    const visualBlend=images[1]&&uploaded[1]===images[1].dataset.frameKey?opacity:0;
    drawnBlend=visualBlend;
    gl.uniform2f(lift,images[2]&&uploaded[2]===images[2].dataset.frameKey?strength:0,
                      images[3]&&uploaded[3]===images[3].dataset.frameKey?strength:0);
    gl.uniform1f(blend,visualBlend);gl.uniform1f(terrainBlend,visualBlend);
    gl.uniform1f(line,0); useBuffer(mesh); gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER,triangles);
    gl.drawElements(gl.TRIANGLES,count,gl.UNSIGNED_SHORT,0);
    gl.uniform1f(line,1); useBuffer(trace); gl.drawArrays(gl.LINES,0,lineCount);
    if(afterDraw)afterDraw();
  }
  function schedule(){if(!needsDraw){needsDraw=true;requestAnimationFrame(draw);}}
  function pan(dx,dy){
    const perPixel=2/(Math.min(canvas.clientWidth,canvas.clientHeight)*zoom);
    const right=-dx*perPixel, up=dy*perPixel;
    const ch=Math.cos(heading),sh=Math.sin(heading),forward=up*Math.sin(tilt);
    focus[0]+=right*ch+forward*sh;
    focus[1]+=-right*sh+forward*ch;
    focus[2]+=up*Math.cos(tilt);
  }
  function anchorOrbit(){
    // A point on the centre ray can become the pivot without moving the image.
    const xy=pick(.5,.5);
    const p=xy&&surfacePoint(...xy,0);
    if(p)focus=[p[0],p[1],p[2]+p[7]*drawnBlend];
  }
  function resetCamera(){
    ({heading,tilt,zoom}=home);focus=[0,0,0];schedule();
  }
  canvas.addEventListener('pointerdown',e=>{
    if(pointer||!canNavigate()||e.button<0||e.button>2)return;
    e.preventDefault();
    const panning=panMode||e.shiftKey||e.button!==0;
    if(!panning)anchorOrbit();
    pointer={id:e.pointerId,x:e.clientX,y:e.clientY,panning};
    canvas.setPointerCapture(e.pointerId);
  });
  canvas.addEventListener('pointermove',e=>{
    if(!pointer||pointer.id!==e.pointerId)return;
    const dx=e.clientX-pointer.x,dy=e.clientY-pointer.y;
    if(pointer.panning)pan(dx,dy);
    else{heading+=dx*.008;tilt=Math.max(.16,Math.min(1.49,tilt+dy*.007));}
    pointer.x=e.clientX;pointer.y=e.clientY;schedule();
  });
  for(const event of ['pointerup','pointercancel','lostpointercapture']){
    canvas.addEventListener(event,e=>{if(pointer?.id===e.pointerId)pointer=null;});
  }
  canvas.addEventListener('contextmenu',e=>e.preventDefault());
  canvas.addEventListener('wheel',e=>{e.preventDefault();zoom=Math.max(.55,Math.min(3,zoom*Math.exp(-e.deltaY*.001)));schedule();},{passive:false});
  window.addEventListener('resize',schedule);
  return {schedule,screen,pick,resetCamera,togglePan(){return panMode=!panMode;},update(index,sections,first,second,mix,next=index,masks=[],liftStrength=0) {
    if(index!==lastSurvey || next!==nextSurvey) rebuild(index,next);
    updateTrace(sections); images=liftStrength?[first,second,...masks]:[first,second];
    strength=liftStrength;opacity=mix;schedule();
  }};
}
