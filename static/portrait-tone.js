// Playback-only portrait finish. Never alter a media element or the source canvas.
const clamp=(x,lo,hi)=>Math.min(hi,Math.max(lo,x));
function smooth(x){
  x=clamp(x,0,1);
  return x*x*(3-2*x);
}

export function faceAt(track,ms){
  const rows=track?.samples;
  if(!Array.isArray(rows)||!rows.length||!Number.isFinite(ms)||ms<0)return null;
  let i=0;
  while(i+1<rows.length&&rows[i+1][0]<=ms)i++;
  const a=rows[i],b=rows[i+1]||a;
  if(ms<a[0]||ms-a[0]>350||b[0]-a[0]>350)return null;
  const fraction=b===a?0:(ms-a[0])/(b[0]-a[0]);
  let points,weight=1;
  if(a.length===11&&b.length===11){
    // Never slide a mask between unrelated subjects across a cut.
    const d=Math.hypot(a[3]-a[1],a[4]-a[2]);
    if(Math.hypot(a[5]-b[5],a[6]-b[6])>.65*d)return null;
    points=a.slice(1).map((v,j)=>v+(b[j+1]-v)*fraction);
  }else if(a.length===11){
    points=a.slice(1);weight=smooth(1-2*fraction);
  }else if(b.length===11){
    points=b.slice(1);weight=smooth(2*fraction-1);
  }else return null;
  if(!weight||!points.every(Number.isFinite))return null;
  const [ax,ay,bx,by,,,mx,my,nx,ny]=points;
  const d=Math.hypot(bx-ax,by-ay);
  if(d<32||d>track.width*.7||bx-ax<.65*d)return null;
  const cx=(ax+bx)/2,cy=(ay+by)/2;
  const ux=(bx-ax)/(d*d),uy=(by-ay)/(d*d);
  const dx=(mx+nx)/2-cx,dy=(my+ny)/2-cy;
  const yMouth=dy*ux-dx*uy;
  if(yMouth<.4||yMouth>1.7)return null;
  // Eye-aligned frame, units of interocular distance. Pad for filter taps.
  const radius=1.5*d+3;
  const left=Math.max(0,Math.floor(cx-radius)),top=Math.max(0,Math.floor(cy-radius));
  const right=Math.min(track.width,Math.ceil(cx+radius)),bottom=Math.min(track.height,Math.ceil(cy+radius));
  if(right-left<8||bottom-top<8)return null;
  return {left,top,w:right-left,h:bottom-top,cx:cx-left,cy:cy-top,ux,uy,weight,
    xMouth:dx*ux+dy*uy,yMouth,mouthWidth:clamp(.6*Math.hypot(nx-mx,ny-my)/d,.34,.65)};
}

// A compact spatial approximation for mobile playback. An edge gate protects
// high contrast transitions. Use the same offset on all three color channels.
export function tonePixels(data,face,texture,gray){
  const {w,h,cx,cy,ux,uy,weight,xMouth,yMouth,mouthWidth}=face;
  for(let i=0,j=0;i<w*h;i++,j+=4){
    gray[i]=.299*data[j]+.587*data[j+1]+.114*data[j+2];
  }
  for(let y=2;y<h-2;y++)for(let x=2;x<w-2;x++){
    const dx=x-cx,dy=y-cy,X=dx*ux+dy*uy,Y=dy*ux-dx*uy;
    const oval=X*X+.79*(Y-.17)*(Y-.17);
    if(oval>=1||Y>yMouth+.28)continue;
    const eyeX=(Math.abs(X)-.5)*2.8,eyeY=Y*5.2;
    const mouthX=(X-xMouth)/mouthWidth,mouthY=(Y-yMouth)*4;
    const protect=Math.min(eyeX*eyeX+eyeY*eyeY,mouthX*mouthX+mouthY*mouthY);
    if(protect<.85)continue;
    const i=y*w+x,j=i*4,luma=gray[i];
    const near=(gray[i-1]+gray[i+1]+gray[i-w]+gray[i+w])*.25;
    const far=(gray[i-2]+gray[i+2]+gray[i-2*w]+gray[i+2*w])*.25;
    const base=(luma+2*near+far)*.25;
    const detail=luma-base;
    const edge=Math.max(Math.abs(gray[i-2]-gray[i+2]),Math.abs(gray[i-2*w]-gray[i+2*w]),
      3*Math.abs(detail));
    const mask=weight*smooth((1-oval)*3)*smooth((protect-.85)*1.2)*
      smooth((yMouth+.28-Y)*4)*smooth((44-edge)/32);
    // Preserve small bright glints and broad midtones. Limit local contrast
    // gain to existing low-amplitude detail. Never add a noise pattern.
    const excess=Math.max(0,base-178);
    const shoulder=Math.min(17,.44*excess*excess/(excess+15));
    const fine=texture?clamp(.58*detail,-2.5,2.5)*smooth((luma-48)/60):0;
    const delta=clamp(Math.round(mask*(fine-shoulder)),-Math.min(data[j],data[j+1],data[j+2]),
      255-Math.max(data[j],data[j+1],data[j+2]));
    if(!delta)continue;
    data[j]+=delta;data[j+1]+=delta;data[j+2]+=delta;
  }
}

export function installPortraitTone(player,session){
  const field=document.getElementById('portraitTone'),status=document.getElementById('portraitToneStatus');
  if(!field||!status)return;
  const key='h3.portraitTone';
  const labels={
    off:'仅调整通话显示，保留原片',ready:'等待清晰的正面人像',active:'正在调整人像，原片保持不变',
    loading:'正在定位人像，播放原片',source:'人像定位不可用，播放原片',
    enhanced:'实时增强显示期间暂停人像调整',slow:'设备处理较慢，本段播放原片',
    network:'优先缓冲视频，播放原片'
  };
  const jobs=new Map();
  let lastState,identity,context,gray;
  const mode=()=>field.value==='matte'||field.value==='texture'?field.value:'off';
  function show(state){
    if(lastState===state)return;
    lastState=state;
    status.dataset.state=state;
    window.callUI.label(status,labels[state]);
  }
  function reset(){
    for(const job of jobs.values())job.cancel.abort();
    jobs.clear();
    identity=null;
    show(mode()==='off'?'off':'ready');
  }
  function prepare(item){
    if(mode()==='off'||!item?.sequence||item.revision!==player.revision||
       player.stopped||player.disconnected||player.liveDLSS?.scaled)return;
    const {sid,attachment}=session();
    if(!sid||!attachment)return;
    if(identity&&(identity.sid!==sid||identity.attachment!==attachment||identity.revision!==item.revision))reset();
    identity={sid,attachment,revision:item.revision};
    const existing=jobs.get(item.sequence);
    if(existing)return existing;
    const stream=player.speechStream;
    if(stream?.slow||stream?.tight)return {state:'network'};
    // Keep at most two approved clips. No speculative CPU job during
    // inference, media startup on a constrained link or a session change.
    for(const [n,job] of jobs){
      if(n!==player.current?.item.sequence&&!player.queue.some(q=>q.sequence===n)){
        job.cancel.abort();jobs.delete(n);
      }
    }
    if(jobs.size>=2){
      if(player.current?.item!==item)return;
      const last=Math.max(...jobs.keys());
      jobs.get(last).cancel.abort();jobs.delete(last);
    }
    const job={cancel:new AbortController(),state:'loading',slow:0};
    jobs.set(item.sequence,job);
    const {signal}=job.cancel;
    const url='/api/sessions/'+encodeURIComponent(sid)+'/portrait/'+item.sequence+'?revision='+item.revision;
    (async()=>{
      const timer=setTimeout(()=>job.cancel.abort(),2500);
      try{
        for(let n=0;n<2;n++){
          const r=await fetch(url,{signal,priority:'low',cache:'no-store',headers:{'X-H3-Attachment':attachment}});
          if(r.status===429&&!n){await new Promise(resolve=>setTimeout(resolve,250));continue}
          if(!r.ok)break;
          const info=await r.json();
          if(!Array.isArray(info.samples)||info.samples.length>100)break;
          job.track=info;
          job.state='ready';
          return;
        }
      }catch{}finally{clearTimeout(timer)}
      job.state='source';
    })();
    return job;
  }
  function paint(current){
    if(mode()==='off')return;
    if(player.liveDLSS?.scaled)return show('enhanced');
    if(!current?.item.sequence||current.state!=='speech'||current.held||document.hidden){
      return show('ready');
    }
    const job=prepare(current.item);
    if(!job||job.state!=='ready')return show(job?.state||'ready');
    const {track}=job,scene=player.scene;
    if(scene.width!==track.width||scene.height!==track.height||player.canvas.width!==scene.width||
       player.canvas.height!==scene.height)return show('source');
    // The compositor may expose a new frame before its callback fires.
    // Cache geometry only. Every output pixel comes from this very draw.
    const face=faceAt(track,player.mediaTime(current)*1000);
    if(!face)return show('ready');
    const start=performance.now();
    context??=document.createElement('canvas').getContext('2d',{willReadFrequently:true});
    const {w,h,left:x,top:y}=face;
    if(context.canvas.width<w)context.canvas.width=w;
    if(context.canvas.height<h)context.canvas.height=h;
    if(!gray||gray.length<w*h)gray=new Float32Array(w*h);
    context.drawImage(scene,x,y,w,h,0,0,w,h);
    const image=context.getImageData(0,0,w,h);
    tonePixels(image.data,face,mode()==='texture',gray);
    player.ctx.putImageData(image,x,y);
    job.slow=performance.now()-start>16?job.slow+1:0;
    if(job.slow>=3){job.state='slow';return show('slow')}
    show('active');
  }
  try{
    const saved=localStorage.getItem(key);
    if(['off','matte','texture'].includes(saved))field.value=saved;
  }catch{}
  field.addEventListener('change',()=>{
    try{localStorage.setItem(key,mode())}catch{}
    reset();
  });
  player.portraitTone={reset,prepare,paint(current){
    try{paint(current)}
    catch{const job=jobs.get(current?.item.sequence);if(job)job.state='source';show('source')}
  }};
  reset();
}
