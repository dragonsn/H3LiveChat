// Only the final display canvas consumes enhanced pixels. The MP4 owns the clock.
window.installLiveDLSS = function(player,session){
  const toggle=document.getElementById('liveDLSS5');
  if(!toggle)return;
  const status=document.getElementById('liveDLSS5Status');
  const title=document.createElement('span'),detail=document.createElement('span');
  status.replaceChildren(title,' ',detail);
  const key='h3.liveDLSS5', messages={
    off:'关闭',waiting:'已开启，等待视频',starting:'增强启动中，播放原片',on:'正在增强 · 2×',
    size:'需 384×672 以内的低分辨率原片',tool:'工具或运行库缺失或不匹配',
    gpu:'GPU 不支持或检测失败',memory:'显存不足',busy:'增强器忙',slow:'增强未赶上播放',
    source:'片段已更新或不支持',worker:'增强进程或连接异常',
    options:'增强参数无效',adjusting:'调整中，播放原片'
  };
  let state,socket,owner,ready=false,pending,clip,deadline,retry=0,probe;
  const defaults={intensity:1,local_tone:1,local_struct:1,preserve_tone:true,scale:2,vsr:true};
  const profiles={light:[.6,.8,.75],standard:[1,1,1],strong:[1.5,1.2,1.4]};
  const sliders=['intensity','local_tone','local_struct'];
  let options={...defaults},adjustUntil=0;
  try{
    const saved=JSON.parse(localStorage.getItem(key+'.options'));
    if(saved&&sliders.every(k=>Number.isFinite(saved[k])&&saved[k]>=0&&saved[k]<=5)
        &&[2,4].includes(saved.scale)&&typeof saved.vsr==='boolean'&&typeof saved.preserve_tone==='boolean'){
      for(const k of Object.keys(defaults))options[k]=saved[k];
    }
  }catch{}
  const panel=document.createElement('div'),controls={};
  document.getElementById('liveDLSS5Options')?.remove();
  panel.id='liveDLSS5Options';
  panel.style.cssText='font-size:13px;margin-bottom:12px;overflow-wrap:anywhere';
  status.after(panel);
  function add(parent,name,text,choices){
    const row=document.createElement('label'),caption=document.createElement('span');
    row.className='reserve-line';
    row.style.fontSize='inherit';
    window.callUI.label(caption,text);
    const field=controls[name]=document.createElement(choices?'select':'input');
    field.id='liveDLSS5_'+name;
    field.autocomplete='off';
    field.style.cssText='min-width:0;max-width:52%;width:120px';
    if(choices){
      for(const [value,label] of Object.entries(choices)){
        const option=new Option('',value);
        window.callUI.label(option,label);
        option.disabled=value==='custom';
        field.add(option);
      }
    }else if(sliders.includes(name)){
      Object.assign(field,{type:'range',min:0,max:5,step:.01});
      row.style.display='grid';
      row.style.gridTemplateColumns='minmax(0,1fr) 42% 3em';
      field.style.cssText='width:100%;min-width:0;box-sizing:border-box;margin:0';
    }else{
      field.type='checkbox';
      field.style.width='auto';
    }
    row.append(caption,field);
    if(sliders.includes(name)){
      const output=document.createElement('output');
      output.style.cssText='text-align:right;font-variant-numeric:tabular-nums';
      row.append(output);
    }
    parent.append(row);
  }
  add(panel,'profile','画质预设',{light:'轻',standard:'标准',strong:'强',custom:'自定义'});
  add(panel,'intensity','强度');
  const advanced=document.createElement('div'),summary=document.createElement('button');
  advanced.id='liveDLSS5Advanced';
  advanced.hidden=true;
  summary.type='button';
  summary.setAttribute('aria-controls',advanced.id);
  summary.setAttribute('aria-expanded','false');
  summary.onclick=()=>{
    advanced.hidden=!advanced.hidden;
    summary.setAttribute('aria-expanded',String(!advanced.hidden));
  };
  window.callUI.label(summary,'增强细调');
  panel.append(summary,advanced);
  add(advanced,'local_tone','局部色调');
  add(advanced,'local_struct','局部结构');
  add(advanced,'preserve_tone','保留原色');
  add(advanced,'scale','放大倍率',{2:'2×',4:'4×'});
  add(advanced,'vsr','放大方式',{true:'RTX VSR',false:'Lanczos (CPU)'});
  function sync(){
    controls.profile.value=Object.keys(profiles).find(p=>sliders.every((k,i)=>options[k]===profiles[p][i]))||'custom';
    for(const [k,value] of Object.entries(options)){
      const field=controls[k];
      if(field.type==='checkbox')field.checked=value;
      else field.value=value;
      if(sliders.includes(k))field.nextElementSibling.value=value.toFixed(2);
    }
    try{localStorage.setItem(key+'.options',JSON.stringify(options))}catch{}
  }
  sync();
  panel.onchange=event=>event.stopPropagation();
  panel.oninput=event=>{
    event.stopPropagation();
    const field=event.target,k=field.id.slice('liveDLSS5_'.length);
    if(k==='profile')sliders.forEach((name,i)=>options[name]=profiles[field.value][i]);
    else if(k==='vsr')options.vsr=field.value==='true';
    else if(k==='preserve_tone')options.preserve_tone=field.checked;
    else options[k]=Number(field.value);
    sync();
    discard();
    adjustUntil=performance.now()+100;
    if(retry===Infinity)change();
    else if(socket)show('adjusting');
  };
  function show(code){
    if(state===code)return;
    state=code;
    const issue=!['off','waiting','starting','on','adjusting'].includes(code);
    const label=code==='on'&&options.scale===4?'正在增强 · 4×':messages[code];
    window.callUI.label(title,issue?'不可用，播放原片':label);
    window.callUI.label(detail,issue?messages[code]||messages.worker:'');
  }
  function discard(){
    if(clip)for(const bitmap of clip.frames.values())bitmap.close();
    clip=null;
  }
  function reset(code='waiting'){
    retry=0;
    clearTimeout(deadline);
    const old=socket;
    socket=pending=null;
    ready=false;
    old?.close();
    discard();
    show(toggle.checked?code:'off');
  }
  function fail(code){
    console.info('DLSS 5 playback fallback',code);
    if(code==='tool'){options={...defaults};sync()}
    reset(code);
    retry=['tool','gpu'].includes(code)?Infinity:performance.now()+8000;
  }
  function timeout(ms){
    clearTimeout(deadline);
    deadline=setTimeout(()=>fail('slow'),ms);
  }
  function connect({sid,attachment}){
    owner=attachment;
    show('starting');
    const url=new URL('/api/sessions/'+sid+'/dlss5',location.href);
    url.protocol=location.protocol==='https:'?'wss:':'ws:';
    const ws=socket=new WebSocket(url);
    ws.binaryType='arraybuffer';
    timeout(19000);
    ws.onopen=()=>{if(socket===ws)ws.send(JSON.stringify({attachment,options}))};
    ws.onclose=e=>{if(socket===ws)fail(Object.hasOwn(messages,e.reason)?e.reason:'worker')};
    ws.onmessage=async e=>{
      if(socket!==ws)return;
      try{
        if(typeof e.data==='string'){
          const message=JSON.parse(e.data);
          if(message.rebuilding){
            pending=null;
            ready=false;
            discard();
            show('adjusting');
            timeout(19000);
            return;
          }
          if(!message.ready||ready)throw Error();
          ready=true;
          clearTimeout(deadline);
          return;
        }
        const batch=pending;
        if(!batch)throw Error();
        if(clip===batch.clip){
          const data=new DataView(e.data),first=data.getUint32(0),fps=data.getUint32(4),total=data.getUint32(8);
          if(first!==batch.start||fps!==clip.fps||total!==clip.total)return fail('source');
          let offset=12,index=first;
          while(offset<data.byteLength){
            const length=data.getUint32(offset);
            offset+=4;
            const blob=new Blob([new Uint8Array(e.data,offset,length)],{type:'image/jpeg'});
            const bitmap=await createImageBitmap(blob);
            if(clip!==batch.clip){bitmap.close();break}
            if(bitmap.width!==clip.width*options.scale||bitmap.height!==clip.height*options.scale){bitmap.close();return fail('size')}
            if(index>=clip.index)clip.frames.set(index,bitmap);
            else bitmap.close();
            offset+=length;
            index++;
          }
          if(clip===batch.clip){
            clip.next=index;
            if(index<=clip.index&&++clip.late>=3)return fail('slow');
            if(index>clip.index)clip.late=0;
          }
        }
        if(socket===ws){
          pending=null;
          clearTimeout(deadline);
        }
      }catch{if(socket===ws)fail('worker')}
    };
  }
  function frame(current,now){
    const {sid,attachment}=session();
    if(!toggle.checked||now<retry||now<adjustUntil||probe)return;
    if(!sid||!attachment||player.disconnected||player.refreshTicket||document.hidden||
        (socket&&attachment!==owner)){
      if(socket)reset();
      return;
    }
    const item=current?.item;
    if(!item||(!item.sequence&&!item.id)||current.held||current.breath){
      if(clip&&now-clip.last>1000)reset();
      return;
    }
    const {video,displayTime}=current.entry;
    const width=video.videoWidth,height=video.videoHeight;
    if(width>384||height>672||width<256||height<256||width%32||height%32){
      if(socket)reset('size');else show('size');
      return;
    }
    const fps=item.fps||Math.round(item.frames/item.duration);
    // Never hold an old callback frame over an advancing element clock.
    if(displayTime!=null&&Math.abs(displayTime-video.currentTime)>.12)return;
    const pts=displayTime??video.currentTime;
    const time=pts-(current.entry.stream?item.streamOffset:0);
    const index=displayTime==null?Math.floor(time*fps):Math.round(time*fps);
    if(![16,24].includes(fps)||!Number.isInteger(item.frames))return show('source');
    if(!Number.isInteger(index)||index<0||index>=item.frames)return;
    if(!socket)connect({sid,attachment});
    if(!ready)return;
    if(clip?.current!==current||index<clip.index){
      discard();
      clip={current,fps,total:item.frames,width,height,next:0,frames:new Map(),late:0};
    }
    clip.index=index;
    clip.last=now;
    for(const [n,bitmap] of clip.frames){
      if(n<index){bitmap.close();clip.frames.delete(n)}
    }
    // A single request in flight and at most two six-frame batches in memory.
    if(!pending&&clip.next<item.frames&&clip.next-index<=6){
      const start=clip.next>index?clip.next:Math.min(index+Math.ceil(.16*fps),item.frames-1);
      clip.first??=start;
      pending={clip,start};
      socket.send(JSON.stringify({sequence:item.sequence,idle:item.id,character:item.character,start,options}));
      timeout(1800);
    }
    const bitmap=clip.frames.get(index);
    if(bitmap&&!current.fadeMs)show('on');
    else if(!current.fadeMs&&index>=clip.first)show('slow');
    else show('starting');
    return current.fadeMs?null:bitmap;
  }
  function change(){
    panel.hidden=!toggle.checked;
    probe?.abort();
    probe=null;
    reset();
    if(!toggle.checked)return;
    const controller=probe=new AbortController();
    const timer=setTimeout(()=>controller.abort(),3000);
    fetch('/api/dlss5/live',{signal:controller.signal,cache:'no-store'})
      .then(r=>r.json()).then(({reason})=>{if(probe===controller&&reason)fail(reason)})
      .catch(()=>{if(probe===controller)fail('worker')})
      .finally(()=>{clearTimeout(timer);if(probe===controller)probe=null});
  }
  try{toggle.checked=localStorage.getItem(key)==='on'}catch{toggle.checked=false}
  toggle.onchange=event=>{
    event.stopPropagation(); // This preference must not save generation settings.
    try{localStorage.setItem(key,toggle.checked?'on':'off')}catch{}
    change();
  };
  player.liveDLSS={reset,fail,get scaled(){return clip?.shown?options.scale:0},frame(current,now){
    if(!toggle.checked)return;
    try{
      const image=frame(current,now);
      if(image)clip.shown=true;
      return image;
    }catch{fail('worker')}
  }};
  window.addEventListener('pagehide',()=>reset());
  change();
};
