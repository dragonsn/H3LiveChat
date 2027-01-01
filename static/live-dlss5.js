// The MP4 owns the clock. Single-stream files never use the Live overlay.
window.installLiveDLSS = function(player,session){
  const toggle=document.getElementById('liveDLSS5');
  if(!toggle)return;
  const status=document.getElementById('liveDLSS5Status');
  const title=document.createElement('span'),reason=document.createElement('span'),detail=document.createElement('span');
  const pipeline=document.createTextNode(''),values=document.createTextNode(''),tone=document.createElement('span');
  status.replaceChildren(title,pipeline,' ',reason,' ',detail,values,' ',tone);
  const maxSourceWidth=384;
  const key='h3.liveDLSS5', messages={
    off:'关闭',waiting:'已开启，等待视频',starting:'增强启动中，播放原片',on:'正在增强 · 2×',
    singleVsr:'单流播放 · RTX VSR 2×',singleNr:'单流播放 · DLSS 5 NR',singleRelay:'实验性串行 · Tela RelayVSR 2×（较慢）',singleRaw:'单流播放 · 原片',
    singleWaiting:'单流播放 · 等待视频',processing:'增强处理中',pending_full:'增强队列已满',
    render_interrupted:'渲染中断，等待下一段完成后恢复增强',
    deadline:'增强任务超时',error:'增强失败',fallback:'增强文件未就绪',changed:'增强设置已更改',
    readyNr:'增强版已就绪，可用于下次播放',
    readyVsr:'RTX VSR 2× 已就绪，可用于下次播放',
    no_attachment:'页面尚未连接到会话',not_current:'会话或片段已更新',unsupported:'片段格式不支持增强',
    size:'需 384×672 以内的低分辨率原片',tool:'工具或运行库缺失或不匹配',
    gpu:'GPU 不支持或检测失败',memory:'显存不足',busy:'增强器忙',slow:'增强未赶上播放',
    source:'片段已更新或不支持',worker:'增强进程或连接异常',
    options:'增强参数无效',adjusting:'调整中，播放原片'
  };
  let state,socket,owner,ready=false,pending,clip,deadline,retry=0,probe;
  const defaults={intensity:1,local_tone:1,local_struct:1,preserve_tone:true,scale:2,vsr:true};
  const profiles={light:[.6,.8,.75],standard:[1,1,1],strong:[1.5,1.2,1.4]};
  const natural={...defaults,local_struct:0,preserve_tone:false};
  const nrProfiles={light:[.6,.8,0],natural:[1,1,0],strong:profiles.strong};
  const presetLabels={light:'轻',natural:'自然',strong:'强',custom:'自定义'};
  const sliders=['intensity','local_tone','local_struct'];
  let options={...defaults},adjustUntil=0;
  let replaying,singleProfile,job,jobTimer,outcome,results={},fileOptions;
  const serialWaiting=new Map();
  let selectionEpoch=0;
  let nrKey=key+'.nr2x';
  const relayDefaults={detail:1,interval:15,seed:42};
  const relayProfiles={light:{detail:.5,interval:15,seed:42},standard:{...relayDefaults},strong:{detail:1,interval:8,seed:42}};
  function isSerial(profile){return profile==='nr2x'||profile==='relayvsr'}
  function serialProfile(){return isSerial(singleProfile)}
  let preferred,nrPreference,confirmedEnabled=true,syncedPage,enabledPage,files={},cancelledJob,reconciled,settingsSource;
  function validOptions(saved){
    return saved&&Object.keys(saved).length===Object.keys(defaults).length
      &&sliders.every(k=>Number.isFinite(saved[k])&&saved[k]>=0&&saved[k]<=5)
      &&[2,4].includes(saved.scale)&&typeof saved.vsr==='boolean'&&typeof saved.preserve_tone==='boolean';
  }
  try{
    const saved=JSON.parse(localStorage.getItem(nrKey+'.options'));
    if(validOptions(saved))nrPreference={...saved};
  }catch{}
  try{
    const saved=localStorage.getItem(nrKey);
    if(saved==='on'||saved==='off')preferred=saved==='on';
  }catch{}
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
    row.style.cssText='font-size:inherit;display:flex;align-items:center;justify-content:space-between;gap:6px;margin-bottom:6px';
    window.callUI.label(caption,text);
    const field=controls[name]=document.createElement(choices?'select':'input');
    field.id='liveDLSS5_'+name;
    field.autocomplete='off';
    field.style.cssText='min-width:0;max-width:52%;width:150px';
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
  add(advanced,'detail','RelayVSR 细节（0–1）');
  Object.assign(controls.detail,{type:'number',min:0,max:1,step:.05});
  add(advanced,'interval','RelayVSR 关键帧间隔');
  Object.assign(controls.interval,{type:'number',min:1,max:120,step:1});
  add(advanced,'seed','RelayVSR 种子');
  Object.assign(controls.seed,{type:'number',min:0,max:2147483647,step:1});
  for(const k of Object.keys(relayDefaults))controls[k].closest('label').style.display='none';
  const tips=document.createElement('p'),notice=document.createElement('p');
  tips.id='liveDLSS5Tips';
  controls.profile.setAttribute('aria-describedby',tips.id);
  tips.hidden=notice.hidden=true;
  notice.setAttribute('role','status');
  window.callUI.label(tips,'适用于实时播放和回放。默认自然（强度 / 局部色调 / 局部结构为 1.0 / 1.0 / 0.0）。调低通常更快、更省资源。调高、选 4×、保留原色或切换 VSR 可能增加 GPU 耗时或显存占用。Tela 与增强互斥。实验性串行模式较慢，每段增强完成后才播放。失败时等待并重试，可关闭总开关播放原片。');
  panel.append(tips,notice);
  function preset(config,choices){
    if(choices===nrProfiles&&(config.preserve_tone||!config.vsr||config.scale!==2))return 'custom';
    return Object.keys(choices).find(p=>sliders.every((k,i)=>config[k]===choices[p][i]))||'custom';
  }
  function sync(){
    if(singleProfile==='relayvsr'){
      for(const k of Object.keys(relayDefaults))controls[k].value=options[k];
      controls.profile.value=Object.keys(relayProfiles).find(k=>Object.keys(relayDefaults).every(n=>options[n]===relayProfiles[k][n]))||'custom';
      return;
    }
    controls.profile.value=preset(options,serialProfile()?nrProfiles:profiles);
    for(const [k,value] of Object.entries(options)){
      const field=controls[k];
      if(field.type==='checkbox')field.checked=value;
      else field.value=value;
      if(sliders.includes(k))field.nextElementSibling.value=value.toFixed(2);
    }
    if(!singleProfile)try{localStorage.setItem(key+'.options',JSON.stringify(options))}catch{}
  }
  sync();
  // Keep one request in flight and coalesce slider movement to the most recent snapshot.
  let queued,saving,saveTimer;
  function samePage(change){
    const {sid,attachment}=session();
    return change&&change.sid===sid&&change.attachment===attachment;
  }
  function nrOff(){
    return serialProfile()&&!toggle.checked;
  }
  function gameOutput(item){
    return player.performanceMode==='game'||(!player.performanceMode&&item?.enhancement_disabled==='game');
  }
  function original(item){
    return {url:item.original_url||item.url,single_status:'off',single_required:false,enhancement_disabled:'game'};
  }
  function preferRaw(item){
    if(gameOutput(item))return true;
    // A recovery snapshot may beat the first profile event. Do not treat a
    // selected file's settings as the session's current control state.
    if(!singleProfile&&(item.single_stream||item.rendition)){
      update({profile:item.single_profile||item.rendition||true});
      if(serialProfile()&&item.single_status==='off')setEnabled(false);
    }
    return nrOff()||staleOptions(item.single_options);
  }
  function setEnabled(enabled){
    toggle.checked=enabled;
    panel.hidden=!enabled;
    if(enabled&&notice.parentElement!==panel)panel.append(notice);
    if(!enabled){
      results={};
      files={};
      if(job)cancelledJob=job;
      clearTimeout(jobTimer);
      job=outcome=fileOptions=null;
      show('off');
    }else if(state?.code==='off')show('singleWaiting');
  }
  function remember(enabled){
    preferred=enabled;
    try{localStorage.setItem(nrKey,enabled?'on':'off')}catch{}
  }
  function controlPage(){
    const page=session();
    // The opening render can advance the revision before its settings event.
    if(samePage(syncedPage)&&syncedPage.revision>page.revision)return syncedPage;
    return page;
  }
  function saveToggle(){
    const page=controlPage();
    if(!page.sid||!page.attachment)return;
    notice.hidden=true;
    queued={...page,enabled:toggle.checked,options:{...options}};
    save();
  }
  async function save(){
    clearTimeout(saveTimer);
    if(saving||!queued)return;
    saving=queued;
    queued=null;
    const {sid,attachment,revision,options:next,enabled}=saving;
    const controller=new AbortController();
    const timeout=setTimeout(()=>controller.abort(),5000);
    try{
      if(!samePage(saving)||!sid||!attachment||!Number.isInteger(revision))throw Error();
      const response=await fetch('/api/sessions/'+sid+'/renditions/options',{
        method:'POST',signal:controller.signal,headers:{'Content-Type':'application/json'},
        body:JSON.stringify({attachment,revision,options:next,enabled})
      });
      if(response.status===409&&enabled!==undefined&&!queued&&samePage(saving)
          &&!saving.retried&&controlPage().revision>revision){
        queued={...saving,revision:controlPage().revision,retried:true};
        return;
      }
      if(!response.ok)throw Error();
      if(samePage(saving)){
        window.callUI.label(notice,'设置已确认，下一段将使用新参数；实验性串行增强较慢');
        notice.hidden=false;
        if(enabled!==undefined)confirmedEnabled=enabled;
      }
    }catch{
      if(samePage(saving)&&!queued){
        // A failed confirmation never erases the browser's chosen NR settings.
        if(enabled!==undefined){
          remember(confirmedEnabled);
          setEnabled(confirmedEnabled);
        }
        sync();
        window.callUI.label(notice,'未能确认单流设置，请重试');
        if(nrOff())panel.after(notice);
        notice.hidden=false;
      }
    }finally{
      clearTimeout(timeout);
      saving=null;
      if(queued)save();
      else player.primeLoop?.(true);
    }
  }
  panel.onchange=event=>{event.stopPropagation();if(queued)save()};
  panel.oninput=event=>{
    event.stopPropagation();
    if(singleProfile&&!serialProfile())return;
    const field=event.target,k=field.id.slice('liveDLSS5_'.length);
    if(singleProfile==='relayvsr'){
      if(k==='profile')options={...relayProfiles[field.value]};
      else options[k]=Number(field.value);
    }else if(k==='profile'){
      const choices=singleProfile?nrProfiles:profiles;
      if(singleProfile)options={...natural};
      sliders.forEach((name,i)=>options[name]=choices[field.value][i]);
    }
    else if(k==='vsr')options.vsr=field.value==='true';
    else if(k==='preserve_tone')options.preserve_tone=field.checked;
    else options[k]=Number(field.value);
    sync();
    if(singleProfile){
      nrPreference={...options};
      try{localStorage.setItem(nrKey+'.options',JSON.stringify(nrPreference))}catch{}
      notice.hidden=true;
      const pendingToggle=samePage(queued)?queued:samePage(saving)?saving:null;
      queued={...controlPage(),options:{...options},enabled:pendingToggle?.enabled};
      clearTimeout(saveTimer);
      if(field.type==='range')saveTimer=setTimeout(save,100);
      else save();
      return;
    }
    discard();
    adjustUntil=performance.now()+100;
    if(retry===Infinity)change();
    else if(socket)show('adjusting');
  };
  let restored;
  function update({profile,results:recent,options:settings,enabled,revision,files:grants,playback_token,settingsConnection}){
    // A new SSE transport permits another confirmation after a failed save,
    // even when the attachment, revision and server defaults are unchanged.
    if(settingsConnection&&settingsConnection!==settingsSource){
      settingsSource=settingsConnection;
      reconciled=undefined;
    }
    if(recent){
      restored=playback_token?{...session(),token:playback_token}:null;
      results=recent;
      files=grants||{};
    }
    if(profile!==singleProfile){
      singleProfile=profile;
      probe?.abort();
      probe=null;
      toggle.disabled=!isSerial(profile);
      panel.hidden=tips.hidden=!isSerial(profile);
      if(isSerial(profile)){
        nrKey=key+'.'+profile;
        if(profile==='relayvsr'){
          nrPreference=null;preferred=undefined;
          try{
            const saved=JSON.parse(localStorage.getItem(nrKey+'.options'));
            if(saved&&Object.keys(saved).length===3&&Number.isFinite(saved.detail)&&saved.detail>=0&&saved.detail<=1
                &&Number.isInteger(saved.interval)&&saved.interval>=1&&saved.interval<=120
                &&Number.isInteger(saved.seed)&&saved.seed>=0&&saved.seed<=2147483647)nrPreference=saved;
            const enabled=localStorage.getItem(nrKey);
            if(enabled==='on'||enabled==='off')preferred=enabled==='on';
          }catch{}
        }
        const row=toggle.closest('label'),heading=row?.querySelector('strong');
        if(heading)window.callUI.label(heading,profile==='relayvsr'?'Tela RelayVSR · 实验性、串行、较慢':'单流播放增强 · DLSS 5 NR（实验性串行）');
        for(const k of [...sliders,'preserve_tone','scale','vsr'])controls[k].closest('label').style.display=profile==='relayvsr'?'none':sliders.includes(k)?'grid':'flex';
        for(const k of Object.keys(relayDefaults))controls[k].closest('label').style.display=profile==='relayvsr'?'flex':'none';
        if(profile==='relayvsr'){
          window.callUI.label(tips,'实验性、串行、较慢。每段由 Tela 原生 RelayVSR 完成 2× 增强和编码后才播放并开始下一段。失败时暂停并重试；关闭总开关可播放原片。修改参数后下一段重新增强，旧参数文件不会冒充新结果。');
          advanced.hidden=false;
        }
        // Guests can tune their own playback while generation settings stay hidden.
        if(window.h3Account==='guest'&&row){
          document.getElementById('quickSettingsPanel')?.append(row,status,panel);
        }
        toggle.hidden=false;
        toggle.checked=preferred??enabled??true;
        panel.hidden=!toggle.checked;
        const middle=controls.profile.options[1];
        middle.value=profile==='relayvsr'?'standard':'natural';
        window.callUI.label(middle,profile==='relayvsr'?'标准':presetLabels.natural);
        options={...(nrPreference||(profile==='relayvsr'?relayDefaults:natural))};
        sync();
      }
      reset();
    }
    if(isSerial(profile)){
      if(typeof enabled==='boolean')confirmedEnabled=enabled;
      const first=!samePage(syncedPage);
      if(first||Number.isInteger(revision)){
        syncedPage={...session(),revision:Math.max(Number.isInteger(revision)?revision:session().revision,
          first?0:syncedPage.revision||0)};
      }
      if(!samePage(queued)&&!samePage(saving)){
        if(settings){
          options={...(nrPreference||settings)};
          notice.hidden=true;
          sync();
        }
        if(typeof enabled==='boolean'){
          // Reapply this browser's preference once per attachment. Subsequent
          // status events describe the current session, including remote edits.
          setEnabled(!samePage(enabledPage)?(preferred??enabled):enabled);
          enabledPage={...session()};
        }
        const page=controlPage();
        const mismatch=nrPreference&&settings&&staleOptions(settings);
        const toggleMismatch=typeof enabled==='boolean'&&toggle.checked!==enabled;
        // Retry on a new authoritative snapshot, never loop on one failed save.
        const signature=JSON.stringify([page,settings,enabled]);
        if((mismatch||toggleMismatch)&&page.sid&&page.attachment&&Number.isInteger(page.revision)
            &&signature!==reconciled){
          reconciled=signature;
          queued={...page,options:{...options},enabled:toggleMismatch?toggle.checked:undefined};
          save();
        }
      }
    }
    if(recent)player.primeLoop?.();
    if(gameOutput())mode('game');
    if(job&&staleOptions(fileOptions)){
      clearTimeout(jobTimer);
      outcome='changed';
      show('singleRaw',outcome);
    }else if(job&&results[job]){
      clearTimeout(jobTimer);
      outcome=results[job];
      show('singleRaw',outcome);
    }
  }
  function staleOptions(config){
    return serialProfile()&&config&&Object.keys(singleProfile==='relayvsr'?relayDefaults:natural).some(k=>config[k]!==options[k]);
  }
  function deferIdleDownload(item,parent){
    if(gameOutput(item))return false;
    if(!singleProfile||nrOff()||staleOptions(item.single_options)||!item.single_job||results[item.single_job])return false;
    // Leave more distant lookahead JSON-only. The next beat can wait only
    // while its parent is playing smoothly with time to fetch the original.
    if(!parent)return true;
    const video=parent.entry?.video;
    return !parent.held&&!parent.breath&&video&&!video.paused&&video.readyState>=3&&
      parent.item.duration-player.mediaTime(parent)>1.5;
  }
  function reference(item,sid){
    // Send IDs only. A saved /media URL is never a filesystem argument.
    const raw=item.original_url||item.url||'';
    const segment=/^\/media\/([^/]+)\/(\d+)\.mp4(?:\?.*)?$/.exec(raw);
    const beat=/^\/media\/einstein-idle\/([^/]+)\/([a-f0-9]{24})\.mp4$/.exec(raw);
    if(segment&&segment[1]!==sid)return;
    if(item.sequence||segment){
      return {sequence:item.sequence||Number(segment[2]),revision:item.revision};
    }
    if(item.kind==='h3idle'||beat){
      return {idle:item.id||beat?.[2],character:item.character||beat?.[1],redraw:item.redraw};
    }
  }
  // The server has already selected live SSE, idle and snapshot items. Reuse that
  // decision until a new play, a settings change or an unread completion.
  function resolveOnce(item,again=false){
    if(gameOutput(item))return original(item);
    preferRaw(item);
    if(!singleProfile||nrOff())return;
    const page=session(),ref=reference(item,page.sid);
    if(!page.sid||!ref)return;
    const stale=staleOptions(item.single_options)||item.single_status==='off';
    const file=!stale&&files[item.single_job];
    if(file)return {...file,single_options:item.single_options,original_url:item.original_url||item.url};
    if(!again&&!stale&&(item.rendition||item.single_status))return;
    const attachment=samePage(restored)?restored.token:page.attachment;
    if(!attachment)return;
    const controller=new AbortController();
    // Bound a metadata lookup on a broken link. No request waits for a build.
    const timer=setTimeout(()=>controller.abort(),400);
    return fetch('/api/sessions/'+page.sid+'/renditions/resolve',{
      method:'POST',signal:controller.signal,cache:'no-store',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({attachment,...ref})
    }).then(async response=>{
      if(!response.ok)throw Error();
      const selected=await response.json();
      if(!samePage(page)||nrOff()||staleOptions(selected.single_options))return;
      return selected;
    }).catch(()=>null).finally(()=>clearTimeout(timer));
  }
  function required(item){
    if(gameOutput(item))return false;
    preferRaw(item);
    return serialProfile()&&!nrOff()&&item.single_status!=='unsupported'&&
      (item.single_required!==false||(!!player.performanceMode&&item.enhancement_disabled==='game'))&&!!reference(item,session().sid);
  }
  function resolve(item,again=false){
    if(gameOutput(item))return original(item);
    if(!required(item))return resolveOnce(item,again);
    const page={...session()},epoch=selectionEpoch;
    return (async()=>{
      let selected=item;
      serialWaiting.set(item,'processing');
      try{
        while(epoch===selectionEpoch&&samePage(page)&&!player.stopped&&!player.disconnected&&!nrOff()){
          const file=await resolveOnce(selected,again);
          if(gameOutput(item))return original(item);
          if(epoch!==selectionEpoch||!samePage(page)||player.stopped||player.disconnected)
            throw new DOMException('Serial NR selection cancelled','AbortError');
          if(nrOff())break;
          if(file){
            selected={...selected};
            for(const key of ['rendition','bytes','original_url','single_job','single_status','single_options','single_required'])delete selected[key];
            Object.assign(selected,file);
          }
          if(selected.rendition&&!staleOptions(selected.single_options))return selected;
          if(selected.single_status==='unsupported')return selected;
          serialWaiting.set(item,selected.single_status||'processing');
          show('singleWaiting',selected.single_status||'processing');
          await new Promise(done=>setTimeout(done,250));
          again=true;
        }
        if(gameOutput(item))return original(item);
        if(nrOff())return {...item,url:item.original_url||item.url,rendition:undefined,single_status:'off'};
        throw new DOMException('Serial NR selection cancelled','AbortError');
      }finally{serialWaiting.delete(item)}
    })();
  }
  function apply(item,file){
    if(gameOutput(item))return;
    if(!file||nrOff()||staleOptions(file.single_options))return;
    file={...file};
    for(const key of ['original_url','rendition','bytes','single_job','single_status','single_options','enhancement_disabled'])delete item[key];
    Object.assign(item,file);
  }
  function singleStatus(profile,video){
    // An authorized rendition URL may serve raw after eviction. Originals are
    // at most 384 px wide and 2× outputs start at 512 px.
    if(video.videoWidth<=maxSourceWidth)return 'singleRaw';
    return profile==='relayvsr'?'singleRelay':profile==='nr2x'?'singleNr':profile==='vsr2x'?'singleVsr':'singleRaw';
  }
  function show(code,why=''){
    if(gameOutput()||nrOff()){code='off';why=''}
    else if(singleProfile&&!code.startsWith('single'))code='singleWaiting';
    if(serialProfile()&&code==='singleRaw'&&!nrOff())code='singleWaiting';
    if(why==='ready')why=(fileOptions||serialProfile())?'readyNr':'readyVsr';
    if(state?.code===code&&state.why===why&&state.config===fileOptions)return;
    state={code,why,config:fileOptions};
    const single=code.startsWith('single');
    const issue=!single&&!['off','waiting','starting','on','adjusting'].includes(code);
    const label=code==='on'&&options.scale===4?'正在增强 · 4×':messages[code];
    window.callUI.label(title,issue?'不可用，播放原片':label);
    window.callUI.label(reason,messages[why]||'');
    const config=single&&fileOptions;
    const relay=singleProfile==='relayvsr';
    const scaler=config&&!relay?(config.vsr?'RTX VSR':'Lanczos (CPU)')+' '+config.scale+'×':'';
    pipeline.data=code==='singleNr'?' + '+(scaler||'RTX VSR 2×'):'';
    window.callUI.label(detail,config&&!relay?presetLabels[preset(config,nrProfiles)]:issue?messages[code]||messages.worker:'');
    values.data=config?(relay?' · '+['detail','interval','seed'].map(k=>config[k]).join(' / '):' · '+sliders.map(k=>config[k]).join(' / '))+(code==='singleRaw'?' · NR + '+scaler:''):'';
    window.callUI.label(tone,config?.preserve_tone?'保留原色':'');
  }
  function showFile(video,profile,item){
    if(nrOff())return show('off');
    const {single_status:why,single_job:id,single_options:config}=item||{};
    if(why==='off'||(id&&id===cancelledJob)){
      clearTimeout(jobTimer);
      job=outcome=fileOptions=null;
      return show('singleRaw');
    }
    fileOptions=config;
    const code=singleStatus(profile,video);
    if(job!==id){
      clearTimeout(jobTimer);
      job=id;
      outcome=results[id];
      // A missed SSE completion must not leave a held frame processing forever.
      if(job&&!outcome)jobTimer=setTimeout(()=>{
        outcome='fallback';
        show('singleRaw',outcome);
      },26000);
    }
    const reason=staleOptions(config)?'changed':outcome||why||'fallback';
    show(code,code==='singleRaw'?reason:'');
  }
  function discard(){
    if(clip)for(const bitmap of clip.frames.values())bitmap.close();
    clip=null;
  }
  function reset(code='waiting'){
    selectionEpoch++;
    serialWaiting.clear();
    retry=0;
    clearTimeout(deadline);
    const old=socket;
    socket=pending=null;
    ready=false;
    old?.close();
    discard();
    if(!replaying){
      clearTimeout(jobTimer);
      job=outcome=null;
      fileOptions=null;
      show(toggle.checked?code:'off');
    }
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
    if(gameOutput(current?.item))return;
    if(singleProfile||current?.item.single_stream||current?.item.rendition){
      if(!current)return;
      const item=current.item;
      if(!singleProfile)preferRaw(item);
      if(serialWaiting.size&&!nrOff())show('singleWaiting',serialWaiting.values().next().value);
      else showFile(current.entry.video,item.rendition,item);
      return;
    }
    if(!toggle.checked||now<retry||now<adjustUntil||probe)return;
    const {sid,attachment}=session();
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
    if(width>maxSourceWidth||height>672||width<256||height<256||width%32||height%32){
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
    if(singleProfile)return;
    panel.hidden=!toggle.checked;
    probe?.abort();
    probe=null;
    reset();
    if(!toggle.checked)return;
    const controller=probe=new AbortController();
    const timer=setTimeout(()=>controller.abort(),3000);
    fetch('/api/dlss5/live',{signal:controller.signal,cache:'no-store'})
      .then(r=>r.json()).then(({reason,single_stream})=>{
        if(probe!==controller)return;
        if(single_stream)update({profile:single_stream});
        else if(reason)fail(reason);
      })
      .catch(()=>{if(probe===controller)fail('worker')})
      .finally(()=>{clearTimeout(timer);if(probe===controller)probe=null});
  }
  try{toggle.checked=localStorage.getItem(key)==='on'}catch{toggle.checked=false}
  toggle.onchange=event=>{
    event.stopPropagation(); // This preference must not save generation settings.
    if(serialProfile()){
      remember(toggle.checked);
      setEnabled(toggle.checked);
      saveToggle();
      return;
    }
    try{localStorage.setItem(key,toggle.checked?'on':'off')}catch{}
    change();
  };
  function replay(video,profile,status){
    replaying=!!video;
    if(video)showFile(video,profile,status);
    else reset();
  }
  let gameControls;
  function mode(value){
    if(value==='game'){
      const entered=!gameControls;
      if(!gameControls)gameControls=[toggle,...Object.values(controls)].map(field=>[field,field.disabled]);
      for(const [field] of gameControls)field.disabled=true;
      probe?.abort();probe=null;
      reset('off');
      panel.hidden=false;notice.hidden=false;
      window.callUI.label(notice,'游戏模式直接播放原片，后处理增强已关闭。','Game mode plays original output; post-processing enhancement is off.');
      if(entered){
        const waiting=player.buffering?.item;
        const retry=waiting&&(waiting.rendition||waiting.single_required||waiting.single_job);
        if(retry)player.cancelPending();
        for(const item of player.queue){
          player.checkRendition(item);
          item.single_required=false;item.single_status='off';item.enhancement_disabled='game';
        }
        if(!player.stopped&&!player.disconnected&&!player.commandHold){
          if(retry&&player.queue[0])player.play(player.queue[0],'speech').catch(error=>player.emit('player_error',{message:error.message}));
          else if(player.current?.enhancementPaused){
            delete player.current.enhancementPaused;
            player.current.held=false;
            player.recoverRendition(player.current);
          }
        }
      }
    }else if(gameControls){
      for(const [field,disabled] of gameControls)field.disabled=disabled;
      gameControls=null;notice.hidden=true;panel.hidden=!toggle.checked;
      reset();change();
    }
  }
  player.liveDLSS={reset,fail,replay,update,resolve,apply,deferIdleDownload,preferRaw,required,mode,
    download:(item,controller)=>player.fetchSpeech({item,controller}),
    get singleStream(){return !gameOutput()&&!!singleProfile},
    // Serial NR takes longer than a live window. New browsers opt in. Keep
    // existing toggles and older installations with saved custom NR settings.
    get initialNR(){return preferred??!!nrPreference},
    get nrOff(){return gameOutput()||nrOff()},
    get scaled(){return gameOutput()?0:clip?.shown?options.scale:0},
    frame(current,now){
      if(replaying)return;
      try{
        const image=frame(current,now);
        if(image)clip.shown=true;
        return image;
      }catch{fail('worker')}
    }
  };
  window.addEventListener('pagehide',()=>reset());
  change();
};
