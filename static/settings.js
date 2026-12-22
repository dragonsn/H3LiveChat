(() => {
  const $ = id => document.getElementById(id);
  const {translate:t,label} = window.callUI;
  const preset=$('engSize'), width=$('engWidth'), height=$('engHeight');
  function syncSize(){
    const value=width.value+'x'+height.value;
    preset.value=[...preset.options].some(o=>o.value===value)?value:'';
  }
  function saveSize(){
    syncSize();
    if(width.reportValidity() && height.reportValidity())
      save({width:width.valueAsNumber,height:height.valueAsNumber},status);
    else label(status,'未保存，请检查宽高','Not saved · check dimensions','未保存・サイズを確認','저장 안 됨 · 크기 확인');
  }
  preset.onchange=()=>{
    if(!preset.value){width.focus();width.select();return;}
    [width.value,height.value]=preset.value.split('x');
    saveSize();
  };
  width.onchange=height.onchange=saveSize;
  const engine = {width:'engWidth',height:'engHeight',video_decoder:'engDecoder',vae_dec:'engVae',cuda_graph:'engGraph',spark:'engSpark',
    spark_min_rows:'engRows',spark_topk:'engTopk',spark_warmup:'engWarm'};
  const debug = {step_cache:'dbgStep',ref_cache:'dbgRef',steps:'dbgSteps',sampler:'dbgSampler',
    world_cutscene_seconds:'dbgWorldSeconds',crf:'dbgCrf',swiglu_quant:'dbgSwiglu',cfg:'dbgCfg','prompt-neg':'dbgNegative'};
  const rtx=$('dbgRtx'), rtxKey='h3.rtxUpscale';
  const volume=$('dbgVolume'), volumeOut=$('dbgVolumeValue');
  function volumeState(){ if(volume && volumeOut) volumeOut.textContent=volume.value+'%'; }
  if(volume){ volume.addEventListener('input',volumeState); volumeState(); }
  try {
    const old=localStorage.getItem(rtxKey);
    rtx.value=old==='on'?'ultra':old||'off';
    if(!rtx.value)rtx.value='off';
  } catch {}
  function rememberRtx(mode){
    try { localStorage.setItem(rtxKey,mode||'off'); } catch {}
  }
  const worldSeconds=$('dbgWorldSeconds');
  // This preference belongs to the browser. Never send it to /api/engine.
  const reserve=$('dbgReserve'), reserveKey='h3.longReplyReserve';
  function setReserve(enabled){
    if(!reserve)return;
    reserve.checked=enabled;
    try { localStorage.setItem(reserveKey,enabled?'on':'off'); } catch {}
  }
  if(reserve){
    try { reserve.checked=localStorage.getItem(reserveKey)==='on'; } catch { reserve.checked=false; }
    window.addEventListener('storage',event=>{
      if(event.key===reserveKey||event.key===null)reserve.checked=event.newValue==='on';
    });
  }
  const releaseMic=$('dbgReleaseMic'), releaseMicKey='h3.releaseMicPlayback';
  if(releaseMic){
    try { releaseMic.checked=localStorage.getItem(releaseMicKey)!=='off'; } catch { releaseMic.checked=true; }
    releaseMic.onchange=()=>{try{localStorage.setItem(releaseMicKey,releaseMic.checked?'on':'off')}catch{}};
    window.addEventListener('storage',event=>{if(event.key===releaseMicKey||event.key===null)releaseMic.checked=event.newValue!=='off';});
  }
  const crf=$('dbgCrf'), crfPreset=$('dbgCrfPreset');
  function syncCrf(){
    const value=crf.value || '27';
    crfPreset.value=['27','23','20'].includes(value)?value:'custom';
    crf.hidden=crfPreset.value!=='custom';
  }
  crfPreset.onchange=e=>{
    crf.hidden=crfPreset.value!=='custom';
    if(!crf.hidden){
      e.stopPropagation();
      crf.focus();crf.select();
    }else crf.value=crfPreset.value==='27'?'':crfPreset.value;
  };
  crf.onchange=()=>{if(crf.validity.valid)syncCrf();};
  const grid = $('loraRows'), status = $('engStatus'), dbgStatus = $('dbgStatus');
  const toggle = $('dbgAnchor'), strength = $('dbgAnchorStrength');
  const panels = [$('debugPanel'),$('enginePanel')];
  const comfy = $('comfyPath'), choices = $('comfyChoices'), pathStatus = $('comfyStatus');
  let roots=[], pending=Promise.resolve(), loaded=false, loading=false;
  const fixedDwd = new Set(['dbgSteps','dbgSampler','dbgCfg','dbgNegative','dbgAnchor','dbgAnchorStrength',
    'dbgAnchorReset','engSpark','engDecoder','engVae','loraAdd','comfyPath','comfyChoices']);
  let dwd=false;
  const reanchor=$('reanchor'), reanchorStatus=$('reanchorStatus');
  let call=null, savingReanchor=false;
  window.callUI.attachReanchor=session=>{
    call=session && {id:session.id, attachment:session.attachment, reanchor:session.reanchor};
    savingReanchor=false;
    reanchor.value=call?.reanchor ?? 'near80';
    reanchor.disabled=!call;
    label(reanchorStatus,'');
  };
  async function saveReanchor(){
    const session=call;
    if(!session || savingReanchor)return;
    savingReanchor=true;
    reanchor.disabled=true;
    label(reanchorStatus,'保存中…','Saving…');
    try{
      const res=await fetch('/api/sessions/'+session.id+'/settings?attachment='+encodeURIComponent(session.attachment),{
        method:'PATCH',headers:{'Content-Type':'application/json'},keepalive:true,
        body:JSON.stringify({reanchor:reanchor.value}),signal:AbortSignal.timeout?.(8000)
      });
      if(!res.ok)throw Error();
      const data=await res.json();
      if(call!==session)return;
      session.reanchor=data.reanchor;
      label(reanchorStatus,'已保存到本次通话','Saved for this call');
    }catch{
      if(call!==session)return;
      reanchor.value=session.reanchor ?? 'near80';
      label(reanchorStatus,'保存未确认，请重试','Save unconfirmed. Please retry.');
    }finally{
      if(call===session){
        savingReanchor=false;
        reanchor.disabled=false;
      }
    }
  }
  function lock(value) {
    for(const panel of panels) for(const input of panel.querySelectorAll('button,input,select'))
      if(input!==reanchor && input.id!=='dbgPerf')input.disabled=value || (dwd && fixedDwd.has(input.id));
  }
  async function request(path='',body) {
    const json=JSON.stringify(body);
    const res=await fetch('/api/engine'+path,body===undefined?{cache:'no-store'}:{
      method:'POST',headers:{'Content-Type':'application/json'},body:json,keepalive:new Blob([json]).size<60000
    });
    if(!res.ok){
      const message=(await res.json().catch(()=>({}))).detail || 'HTTP '+res.status;
      throw Object.assign(Error(message),{status:res.status});
    }
    return res.json();
  }
  function collect(map) {
    const data={};
    for(const [key,id] of Object.entries(map)){
      const field=$(id);
      if(!field.reportValidity()) throw Error(t('请检查参数','Check the values'));
      if(field.value!=='') data[key]=field===width||field===height?field.valueAsNumber:field.value;
    }
    return data;
  }
  function anchorState(){
    const el=$('dbgAnchorState');
    label(el,toggle.checked?'开启':'关闭',toggle.checked?'On':'Off',toggle.checked?'オン':'オフ',toggle.checked?'켜짐':'꺼짐');
    el.classList.toggle('on',toggle.checked);
  }
  const keep=$('engKeep');
  let blockedMessage=null;
  window.callUI.restartAvailability=blocked=>{
    if(blockedMessage===null || blocked!==false)return;
    if(status.textContent===blockedMessage)label(status,'');
    blockedMessage=null;
  };
  function showGeneration(data){
    window.callUI.restartAvailability(data.restart_blocked);
    dwd=!!data.dwd;
    const {values:v,pending:changed}=data.spark;
    const values='Spark '+v.spark.toUpperCase()+' · min-rows '+v.spark_min_rows+' · topk '+v.spark_topk+' · warmup '+v.spark_warmup;
    const sources=!data.ready
      ? ['启动设置 · 下次启动','Startup settings · next start','起動設定 · 次回起動時','시작 설정 · 다음 시작']
      : changed
        ? ['启动设置 · 当前生效（更改待重启）','Startup settings · active (restart pending)','起動設定 · 適用中（再起動待ち）','시작 설정 · 적용 중 (재시작 대기)']
        : ['启动设置 · 当前生效','Startup settings · active','起動設定 · 適用中','시작 설정 · 적용 중'];
    const note=[
      '实验性 DWD 单遍 · piflow 2 步 · shift 12/3 · CFG 1 · 无 LoRA、分窗或 latent 重锚。普通镜头用末帧续接，可能跳变。',
      'Experimental single-pass DWD · piflow 2 steps · shift 12/3 · CFG 1 · No LoRA, windows or latent reanchoring. Last-frame cuts may jump.',
      '実験版 DWD 単一パス · piflow 2 ステップ · shift 12/3 · CFG 1 · LoRA、分割、潜在再固定なし。最終フレーム接続でずれが生じる場合があります。',
      '실험용 DWD 단일 패스 · piflow 2단계 · shift 12/3 · CFG 1 · LoRA, 창 분할, 잠재 재고정 없음. 마지막 프레임 연결 시 장면이 튈 수 있습니다.'
    ];
    for(const id of ['dbgSparkStatus','engSparkStatus'])
      label($(id),...sources.map((source,i)=>(dwd ? note[i]+' ' : '')+source+' · '+values));
    $('dbgSteps').placeholder=String(data.default_steps);
    if(dwd) $('dbgSampler').value='piflow';
  }
  function save(body,el){
    label(el,'保存中…','Saving…','保存中…','저장 중…');
    pending=pending.then(()=>request('/config',body)).then(data=>{
      if(body.debug)rememberRtx(body.debug.rtx_upscale);
      showGeneration(data.status);
      if('keep_warm_enabled' in body) label(el,'保温设置已生效','Warm standby updated','待機設定を変更しました','대기 설정 적용됨');
      else if(el===status) label(el,'已保存，重启引擎后生效','Saved · restart to apply','保存済み・再起動で適用','저장됨 · 재시작 후 적용');
      else label(el,'已保存，下一段生效','Saved · applies to next clip','保存済み・次の区間から有効','저장됨 · 다음 구간부터 적용');
    }).catch(e=>label(el,e.message));
  }
  function saveDebug(){
    anchorState();
    if(!strength.reportValidity()) return;
    try {
      const options=collect(debug);
      options.prompt_version=$('dbgPromptVersion').value;
      if(rtx.value!=='off')options.rtx_upscale=rtx.value;
      if(volume)options.output_volume=volume.valueAsNumber;
      if(worldSeconds.value===worldSeconds.defaultValue) delete options.world_cutscene_seconds;
      save({debug:options,anchor:{enabled:toggle.checked,strength:strength.valueAsNumber}},dbgStatus);
    } catch(e){label(dbgStatus,e.message);}
  }
  function layers(){
    return [...grid.children].filter(row=>row.dataset.path).map(row=>{
      const num=row.querySelector('[type=number]');
      if(!num.reportValidity()) throw Error(t('强度范围为 -10 到 10','Strength must be between -10 and 10'));
      return {path:row.dataset.path,strength:num.valueAsNumber,mode:row.querySelector('select').value};
    });
  }
  function saveLayers(){
    try{save({loras:layers()},status);}catch(e){label(status,e.message);}
  }
  function showPath(path){
    comfy.value=path;
    comfy.title=path;
    comfy.removeAttribute('aria-invalid');
    label(pathStatus,'仅用于扫描 LoRA，修改后自动保存','LoRA scan only · changes save automatically',
      'LoRA 検索専用・変更は自動保存','LoRA 검색 전용 · 변경 시 자동 저장');
  }
  async function refreshCatalog(){
    const source=$('loraSource'), count=$('loraCount'), missing=$('loraMissing');
    try{
      const data=await request('/loras?limit=1');
      roots=data.scanned;
      count.textContent=data.count.toLocaleString();
      source.textContent=roots.join('   ·   ') || '—';
      source.title=data.source;
      const paths=data.missing.join('   ·   ');
      if(paths)label(missing,'目录不存在或无法访问 · '+paths,'Missing or inaccessible · '+paths,
        'フォルダが見つかりません · '+paths,'폴더를 찾을 수 없음 · '+paths);
      else label(missing,'');
    }catch(e){
      roots=[];
      count.textContent=source.textContent='—';
      source.title='';
      label(missing,e.message);
    }
  }
  function changePath(){
    const path=comfy.value;
    label(pathStatus,'扫描中…','Scanning…','検索中…','검색 중…');
    pending=pending.then(async()=>{
      const data=await request('/config',{comfyui_path:path});
      if(comfy.value===path)showPath(data.config.comfyui_path);
      await refreshCatalog();
    }).catch(e=>{
      if(comfy.value!==path)return;
      comfy.setAttribute('aria-invalid','true');
      label(pathStatus,t('未保存，仍使用原目录','Not saved · previous folder retained',
        '未保存・元のフォルダを使用','저장 안 됨 · 기존 폴더 유지')+' · '+e.message);
    });
  }
  choices.onchange=()=>{
    if(!choices.value)return;
    comfy.value=choices.value;
    choices.value='';
    changePath();
  };
  comfy.onchange=changePath;
  comfy.onkeydown=e=>{
    if(e.key==='Enter'&&!e.isComposing){e.preventDefault();comfy.blur();}
  };
  function addLayer(item){
    const row=$('loraTemplate').content.firstElementChild.cloneNode(true);
    const [input,num]=row.querySelectorAll('input'), mode=row.querySelector('select');
    const menu=row.querySelector('.lora-menu'), remove=row.querySelector('.remove-layer');
    let selected='', timer, generation=0;
    input.placeholder=t('搜索文件名或目录','Search files or folders','ファイル名やフォルダを検索','파일 또는 폴더 검색');
    input.setAttribute('aria-label',input.placeholder);
    num.setAttribute('aria-label',t('强度'));
    mode.setAttribute('aria-label',t('模式','Mode','モード','모드'));
    remove.setAttribute('aria-label',t('删除 LoRA','Remove LoRA','LoRA を削除','LoRA 삭제'));
    function choose({path,name}){
      const root=roots.find(r=>path.startsWith(r+'/'));
      selected=name || (root ? path.slice(root.length+1) : path);
      input.title=path;
      row.dataset.path=path;
      close();
    }
    function close(){
      clearTimeout(timer);
      ++generation;
      menu.hidden=true;
      menu.replaceChildren();
      input.value=selected;
      input.setAttribute('aria-expanded','false');
    }
    function button(text,action){
      const b=document.createElement('button');
      b.type='button'; b.textContent=text;
      b.onclick=action;
      return b;
    }
    async function search(offset=0){
      const token=++generation, q=input.value===selected?'':input.value;
      try{
        await pending;
        if(token!==generation || !row.isConnected)return;
        const data=await request('/loras?limit=32&offset='+offset+'&q='+encodeURIComponent(q));
        if(token!==generation || !row.isConnected)return;
        menu.replaceChildren();
        menu.hidden=false;
        input.setAttribute('aria-expanded','true');
        const bar=document.createElement('div');
        bar.className='lora-page';
        bar.textContent=data.total?(offset+1)+'–'+(offset+data.items.length)+' / '+data.total:t('没有匹配项','No matches','一致なし','검색 결과 없음');
        if(offset)bar.append(button('‹',()=>search(offset-32)));
        if(offset+32<data.total)bar.append(button('›',()=>search(offset+32)));
        menu.append(bar);
        for(const file of data.items){
          const b=button(file.name,()=>{choose(file);saveLayers();});
          b.title=file.path;
          b.className='lora-result';
          menu.append(b);
        }
        menu.scrollTop=0;
      }catch(e){if(token===generation)label(status,e.message);}
    }
    input.onfocus=()=>{input.select();search();};
    input.onclick=()=>{if(menu.hidden && input.value===selected){input.select();search();}};
    input.oninput=()=>{
      ++generation;clearTimeout(timer);menu.hidden=true;
      timer=setTimeout(()=>search(),120);
    };
    row.onfocusout=e=>{if(!row.contains(e.relatedTarget))close();};
    menu.onmousedown=e=>e.preventDefault();
    row.onkeydown=e=>{
      if(e.key==='Escape'){input.focus();close();return;}
      if(menu.hidden || (e.target!==input && !menu.contains(e.target)))return;
      const results=[...menu.querySelectorAll('.lora-result')];
      const index=results.indexOf(e.target);
      if(e.key==='Enter' && e.target===input){e.preventDefault();results[0]?.click();}
      if(e.key==='ArrowDown'||e.key==='ArrowUp'){
        e.preventDefault();
        (results[index+(e.key==='ArrowDown'?1:-1)]||input).focus();
      }
    };
    num.value=item?.strength??'1.0';mode.value=item?.mode??'fold';
    num.onchange=mode.onchange=saveLayers;
    num.onfocus=mode.onfocus=close;
    remove.onclick=()=>{close();row.remove();saveLayers();};
    grid.append(row);
    if(item)choose(item);else input.focus();
  }
  function previewSize(size){
    if(!size)return;
    const [w,h]=size.split('x').map(Number);
    const canvas=$('scene');
    if(canvas && canvas.style.visibility==='hidden' && w && h)
      canvas.parentElement.style.setProperty('--video-ratio',String(w/h));
  }
  function display(cfg){
    // The server wins over a stale browser cache, including after reset.
    $('dbgPromptVersion').value=cfg.debug.prompt_version||'v2';
    rtx.value=cfg.debug.rtx_upscale===true?'ultra':cfg.debug.rtx_upscale||'off';
    rememberRtx(rtx.value);
    if(volume){ volume.value=cfg.debug.output_volume??50; volumeState(); }
    showPath(cfg.comfyui_path);
    for(const [map,source] of [[engine,cfg],[debug,cfg.debug]]){
      for(const [k,id] of Object.entries(map))$(id).value=source[k]??'';
    }
    worldSeconds.value=cfg.debug.world_cutscene_seconds??worldSeconds.defaultValue;
    syncSize();
    syncCrf();
    keep.checked=cfg.keep_warm_enabled!==false;
    toggle.checked=cfg.anchor.enabled;
    strength.value=cfg.anchor.strength;
    anchorState();
    grid.replaceChildren();
    cfg.loras.forEach(addLayer);
  }
  async function restart(reset){
    blockedMessage=null;
    let body={};
    try{
      if(!reset){
        if(grid.querySelector('.lora-row:not([data-path])'))throw Error(t('请先选择 LoRA 或删除空行','Select a LoRA or remove the empty row'));
        body={...collect(engine),loras:layers(),comfyui_path:comfy.value};
      }
      lock(true);
      await pending;
      if(reset){
        const data=await request('/reset',{});
        await refreshCatalog();
        display(data.config);lock(true);
        label(dbgStatus,'');
      }
      label(status,'重启中…','Restarting…','再起動中…','재시작 중…');
      const d=await request('/restart',body);
      showGeneration(d);
      previewSize(d.resolution);
      if(!d.ready)throw Error(t('重启失败，看日志'));
      label(status,reset?'已重置为默认并重启':'已重启',reset?'Defaults restored · restarted':'Restarted',
        reset?'リセットして再起動しました':'再起動しました',reset?'초기화 및 재시작 완료':'재시작 완료');
    }catch(e){
      label(status,e.message);
      if(e.status===409){
        blockedMessage=e.message;
        status.scrollIntoView({block:'nearest'});
      }
    }finally{lock(false);}
  }
  $('loraAdd').onclick=()=>addLayer();
  $('dbgApply').onclick=saveDebug;
  $('dbgReset').onclick=()=>{
    setReserve(false);
    if(call && !savingReanchor && reanchor.value!=='current'){
      reanchor.value='current';
      saveReanchor();
    }
    for(const id of Object.values(debug))if(!dwd || !fixedDwd.has(id))$(id).value='';
    worldSeconds.value=worldSeconds.defaultValue;
    syncCrf();
    rtx.value='off';
    $('dbgPromptVersion').value='v2';
    save({debug:{}},dbgStatus);
  };
  $('dbgAnchorReset').onclick=()=>{toggle.checked=false;strength.value=0.25;saveDebug();};
  $('debugPanel').onchange=event=>{
    if(event.target.id==='dbgPerf')return;
    if(event.target===reanchor)saveReanchor();
    else if(event.target===reserve)setReserve(reserve.checked);
    else saveDebug();
  };
  for(const [key,id] of Object.entries(engine))if(!$(id).onchange)$(id).onchange=()=>{
    if($(id).reportValidity())save({[key]:$(id).value},status);
  };
  keep.onchange=()=>save({keep_warm_enabled:keep.checked},status);
  $('engRestart').onclick=()=>restart(false);
  $('engReset').onclick=()=>restart(true);
  async function load(){
    if(loading)return;
    loading=true;
    lock(true);
    try{
      const [data]=await Promise.all([request(),refreshCatalog()]);
      choices.length=1;
      for(const path of data.comfyui_paths)choices.add(new Option(path,path));
      display(data.config);
      const seconds=data.engine_keep_s;
      $('engKeepRow').hidden=!(seconds>0);
      if(seconds>0)label($('engKeepLabel'),'挂断后保温 '+seconds+' 秒','Keep warm for '+seconds+'s after hangup',
        '通話終了後 '+seconds+' 秒間待機','통화 종료 후 '+seconds+'초 대기');
      showGeneration(data);
      previewSize(data.resolution);
      loaded=true;lock(false);
      if(data.ready)label(status,'运行中 PID '+data.pid,'Running · PID '+data.pid,'実行中 · PID '+data.pid,'실행 중 · PID '+data.pid);
      else label(status,'未运行');
    }catch(e){label(status,e.message);label(dbgStatus,e.message);}
    finally{loading=false;}
  }
  async function refreshGeneration(){
    if(loading || !loaded || document.hidden || !panels.some(p=>p.open && p.getClientRects().length))return;
    try{showGeneration(await request('/generation'));}
    catch(e){for(const id of ['dbgSparkStatus','engSparkStatus'])label($(id),'Spark · '+e.message);}
  }
  for(const panel of panels)panel.ontoggle=()=>{if(panel.open)loaded?refreshGeneration():load();};
  setInterval(refreshGeneration,5000);
  load();
})();
