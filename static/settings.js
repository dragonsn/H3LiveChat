(() => {
  const $ = id => document.getElementById(id);
  const {translate:t,label} = window.callUI;
  const preset=$('engSize'), width=$('engWidth'), height=$('engHeight');
  const base=$('engBase'), baseStatus=$('engBaseStatus');
  let baseDefs=[];
  function localTitles(item){
    return ['zh','en','ja','ko'].map(code=>item.labels?.[code]||item.label);
  }
  function localOption(item,recipe=false){
    const option=new Option('',item.id);
    option.disabled=!item.available;
    const {width,height,steps}=item.preset;
    const units=[' 步',' steps',' ステップ','단계'];
    const missing=['权重文件缺失','Weights missing','重みファイルなし','가중치 파일 없음'];
    label(option,...localTitles(item).map((title,i)=>title+
      (recipe?' · '+width+'×'+height+' · '+steps+units[i]:'')+
      (option.disabled?' · '+missing[i]:'')));
    return option;
  }
  function unsupportedOption(item){
    const option=new Option('',item.id);
    option.disabled=true;
    option.title=item.unsupported_reason||'';
    const suffixes=['（不可用）',' (unavailable)','（利用不可）','(사용 불가)'];
    label(option,...suffixes.map(suffix=>item.label+suffix));
    return option;
  }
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
  const engine = {base_model:'engBase',shift:'engShift',width:'engWidth',height:'engHeight',video_decoder:'engDecoder',vae_dec:'engVae',cuda_graph:'engGraph',spark:'engSpark',
    spark_min_rows:'engRows',spark_topk:'engTopk',spark_warmup:'engWarm'};
  function baseLabel(id){
    const item=baseDefs.find(x=>x.id===id);
    return item?.preset?t(...localTitles(item)):item?.label||id||'';
  }
  function showBaseStatus(cfg,state){
    if(!baseStatus)return;
    const saved=(cfg&&cfg.base_model)||base?.value||'';
    const active=state?.active_base_model;
    if(!state?.ready){
      label(baseStatus,'下次启动使用：'+baseLabel(saved),'Next start · '+baseLabel(saved),'次回起動時：'+baseLabel(saved),'다음 시작: '+baseLabel(saved));
    }else if(active&&active!==saved){
      label(baseStatus,'当前生效：'+baseLabel(active)+' · 已保存 '+baseLabel(saved)+'，重启引擎后生效',
        'Active · '+baseLabel(active)+' · Saved '+baseLabel(saved)+', restart the engine to apply',
        '適用中：'+baseLabel(active)+' · 保存済み '+baseLabel(saved)+'、エンジン再起動後に適用',
        '적용 중: '+baseLabel(active)+' · 저장됨 '+baseLabel(saved)+', 엔진 재시작 후 적용');
    }else{
      label(baseStatus,'当前生效：'+baseLabel(active||saved),'Active · '+baseLabel(active||saved),'適用中：'+baseLabel(active||saved),'적용 중: '+baseLabel(active||saved));
    }
  }
  function updateBaseOptions(list){
    if(base && JSON.stringify(list)!==JSON.stringify(baseDefs)){
      baseDefs=list;
      base.replaceChildren(...baseDefs.map(item=>{
        if(item.preset)return localOption(item);
        if(item.unsupported)return unsupportedOption(item);
        return new Option((item.default?'默认 · ':'')+item.label+(item.available===false?'（权重文件缺失）':''), item.id);
      }));
      if(loaded)renderPresetRefresh(true);
      return true;
    }
    return false;
  }
  function syncBase(cfg,state){
    if(!base)return;
    updateBaseOptions(state?.base_models||[]);
    const selected=(cfg&&cfg.base_model)||state?.base_default||(baseDefs.find(x=>x.default)||{}).id||'';
    base.value=selected;
    showBaseStatus(cfg,state);
  }
  const debug = {step_cache:'dbgStep',ref_cache:'dbgRef',steps:'dbgSteps',sampler:'dbgSampler',
    world_cutscene_seconds:'dbgWorldSeconds',crf:'dbgCrf',swiglu_quant:'dbgSwiglu',cfg:'dbgCfg','prompt-neg':'dbgNegative',encode_quality:'dbgEncodeQuality'};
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
  const dialogMode=$('dialogRefresh'), dialogSeconds=$('dialogSeconds');
  function showDialogRefresh({mode='timed',seconds=180}={}){
    dialogMode.value=mode;
    dialogSeconds.value=seconds;
    $('dialogSecondsRow').hidden=mode==='every_turn';
    dialogSeconds.disabled=mode==='every_turn';
  }
  function saveDialogRefresh(){
    if(!dialogSeconds.validity.valid){
      const seconds=Math.round(dialogSeconds.valueAsNumber);
      dialogSeconds.value=Number.isFinite(seconds)?Math.min(300,Math.max(30,seconds)):180;
    }
    const policy={mode:dialogMode.value,seconds:dialogSeconds.valueAsNumber};
    showDialogRefresh(policy);
    save({dialog_refresh:policy},dbgStatus);
  }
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
  let anchorAuto=true;
  const historyDefault=()=>configLibrary==='private'?'two':'plain';
  const toggle = $('dbgAnchor'), strength = $('dbgAnchorStrength');
  const panels = [$('debugPanel'),$('enginePanel')];
  const record=$('ownerRecord'), remove=$('ownerDelete'), state=$('ownerStatus');
  label($('ownerTitle'),'语音命令 · 主人声纹','Voice commands · Owner voiceprint','音声コマンド・本人の声紋','음성 명령 · 소유자 성문');
  label(remove,'删除','Delete','削除','삭제');
  let ownerBusy=false, enrolled=false;
  async function ownerSample(){
    const ctx=new AudioContext();
    let stream;
    try{
      await ctx.resume();
      stream=window.callUI.ownerCapture(true) || await navigator.mediaDevices.getUserMedia({audio:true});
      await ctx.audioWorklet.addModule('/static/pcm-worklet.js?v=20261212d');
      const worklet=new AudioWorkletNode(ctx,'pcm');
      ctx.createMediaStreamSource(stream).connect(worklet).connect(ctx.destination);
      label(state,'录音中，请连续说话 4 秒…','Recording · Speak for 4 seconds…','録音中・4秒間話してください…','녹음 중 · 4초간 말씀하세요…');
      return await new Promise((resolve,reject)=>{
        const blocks=[];
        const timer=setTimeout(()=>reject(Error('Capture timeout')),7000);
        worklet.port.onmessage=({data})=>{
          if(data.type!=='pcm')return;
          blocks.push(data.buffer);
          if(blocks.length===40){
            clearTimeout(timer);
            resolve(new Blob(blocks,{type:'application/octet-stream'}));
          }
        };
        worklet.port.postMessage({enabled:true,epoch:1});
      });
    }finally{
      stream?.getTracks().forEach(track=>track.stop());
      ctx.close();
      window.callUI.ownerCapture(false);
    }
  }
  async function ownerAction(method){
    if(ownerBusy)return;
    ownerBusy=record.disabled=remove.disabled=true;
    try{
      const body=method==='PUT'?await ownerSample():undefined;
      const res=await fetch('/api/command-voiceprint',{method,body,cache:'no-store'});
      if(!res.ok)throw Error(String(res.status));
      enrolled=(await res.json()).enrolled;
      if(enrolled)label(state,'已录入 · 命令验证已开启','Enrolled · Verification on','登録済み・照合オン','등록됨 · 인증 켜짐');
      else label(state,'未录入 · 命令验证关闭','Not enrolled · Verification off','未登録・照合オフ','미등록 · 인증 꺼짐');
    }catch(e){
      if(e.message==='422')label(state,'清晰语音不足，请重新录入','Too little clear speech · Try again','音声が短すぎます・再登録してください','음성이 너무 짧습니다 · 다시 녹음하세요');
      else label(state,'操作失败，请检查麦克风和声纹模型后重试','Failed · Check microphone and speaker model, then retry','失敗・マイクと声紋モデルを確認してください','실패 · 마이크와 성문 모델을 확인하세요');
    }finally{
      if(enrolled)label(record,'重新录入（4 秒）','Re-enroll (4s)','再登録（4秒）','재등록 (4초)');
      else label(record,'录入（4 秒）','Enroll (4s)','登録（4秒）','등록 (4초)');
      remove.hidden=!enrolled;
      ownerBusy=record.disabled=remove.disabled=false;
    }
  }
  panels[0].addEventListener('toggle',()=>{if(panels[0].open)ownerAction('GET');});
  record.onclick=()=>ownerAction('PUT');
  remove.onclick=()=>ownerAction('DELETE');
  const comfy = $('comfyPath'), choices = $('comfyChoices'), pathStatus = $('comfyStatus');
  let roots=[], pending=Promise.resolve(), loaded=false, loading=false;
  let decoderOverride=null;
  const reanchor=$('reanchor'), reanchorStatus=$('reanchorStatus');
  const talkAnchor=$('dbgTalkAnchor'), talkAnchorStatus=$('talkAnchorStatus');
  const balance=$('dbgDialogueBalance'), balanceStatus=$('dialogueBalanceStatus');
  let call=null, savingReanchor=false;
  const resetButton=document.createElement('button'), resetStatus=document.createElement('div');
  resetButton.id='fullReset';
  resetButton.type='button';
  resetStatus.id='fullResetStatus';
  resetStatus.style.marginBottom='10px';
  resetStatus.setAttribute('role','status');
  label(resetButton,'一键清空到初始状态','Full reset','完全リセット','전체 초기화');
  $('quickSettingsTitle').after(resetButton,resetStatus);
  resetButton.onclick=async()=>{
    const session=call;
    if(!session?.attachment)return label(resetStatus,'请先开始通话','Start a call first','先に通話を開始してください','먼저 통화를 시작하세요');
    if(!confirm(t('保留当前角色，清空对话和场景并回到对话模式？',
      'Keep this character, clear chat and scene, and return to dialogue?',
      'このキャラクターを残し、履歴と場面を消去して会話に戻りますか？',
      '현재 캐릭터를 유지하고 대화와 장면을 지운 뒤 대화 모드로 돌아갈까요?')))return;
    resetButton.disabled=true;
    try{
      const path='/api/sessions/'+session.id+'/full-reset?attachment='+encodeURIComponent(session.attachment);
      const response=await fetch(path,{method:'POST'});
      const data=await response.json();
      if(call!==session)return;
      if(data.detail==='reset_busy')return label(resetStatus,'请在生成、重绘或录制结束后重试',
        'Retry after generation, redraw or recording ends.','生成・再描画・録画の終了後に再試行してください','생성, 다시 그리기 또는 녹화가 끝나면 다시 시도하세요');
      if(!response.ok||data.kind!=='fresh')throw Error('reset_failed');
      window.callUI.fullResetDone(data);
      label(resetStatus,'已清空，保留当前角色','Reset complete. Character retained.','リセット完了・キャラクターは保持','초기화 완료 · 캐릭터 유지');
    }catch{
      if(call===session)label(resetStatus,'未能确认重置，请检查连接后重试','Reset unconfirmed. Check the connection and retry.',
        'リセットを確認できません。接続を確認して再試行してください','초기화를 확인할 수 없습니다. 연결 확인 후 다시 시도하세요');
    }finally{resetButton.disabled=false}
  };
  const gamePanel=document.createElement('section');
  gamePanel.id='gameAccel';
  gamePanel.hidden=true;
  gamePanel.className='anchor-control';
  $('quickSettingsPanel').append(gamePanel);
  const gameControls={}, gameNotes={};
  const gameMessages={
    backend:['不可用 · 需要兼容的 Tela','Unavailable · compatible Tela required','利用不可 · 対応する Tela が必要です','사용 불가 · 호환 Tela 필요'],
    sidecar:['不可用 · 解码服务未就绪','Unavailable · decoder offline','利用不可 · デコーダー未起動','사용 불가 · 디코더 준비 안 됨'],
    handoff:['不可用 · 需要 latent 续接','Unavailable · latent handoff required','利用不可 · latent 引き継ぎが必要です','사용 불가 · latent 연결 필요'],
    unsupported:['不可用 · 不支持此画幅或帧数','Unavailable · unsupported size or length','利用不可 · サイズまたは長さが未対応','사용 불가 · 지원하지 않는 크기 또는 길이'],
    vram:['不可用 · 显存不足','Unavailable · low VRAM','利用不可 · VRAM 不足','사용 불가 · VRAM 부족'],
    no_split_sampler:['不可用 · Tela 不支持分辨率分段采样','Unavailable · no split-resolution sampler','利用不可 · 解像度切替サンプリング未対応','사용 불가 · 해상도 전환 샘플링 미지원'],
    no_liteca:['不可用 · Tela 没有 LiteCa 缓存','Unavailable · no LiteCa cache in Tela','利用不可 · Tela に LiteCa キャッシュなし','사용 불가 · Tela에 LiteCa 캐시 없음'],
    ready:['已就绪 · 下一段尝试','Ready for next segment','次の区間で試行','다음 구간에 적용 시도'],
    off:['已关闭','Off','オフ','꺼짐'],
    applied:['已使用 CrispVAE','CrispVAE applied','CrispVAE 適用済み','CrispVAE 적용됨'],
    changed:['设置已改变','Settings changed','設定変更あり','설정 변경됨'],
    decode_failed:['解码失败，已回退','Decode failed · native fallback','デコード失敗 · 標準に復帰','디코딩 실패 · 기본 경로로 복귀'],
    unconfirmed:['未收到解码回执','Decoder unconfirmed','デコード結果未確認','디코딩 결과 미확인']
  };
  for(const [key,title] of Object.entries({
    enabled:['游戏模式加速预设','Game acceleration preset','ゲーム高速化プリセット','게임 가속 프리셋'],
    crispvae:['CrispVAE · 视频解码','CrispVAE · video decoder','CrispVAE · 映像デコード','CrispVAE · 영상 디코딩'],
    selflift:['SelfLift · 分段采样','SelfLift · split sampling','SelfLift · 分割サンプリング','SelfLift · 분할 샘플링'],
    liteca:['LiteCa · 步间缓存','LiteCa · step cache','LiteCa · ステップキャッシュ','LiteCa · 단계 캐시']
  })){
    const row=document.createElement('label'),name=document.createElement('strong');
    const control=gameControls[key]=document.createElement('input');
    const note=gameNotes[key]=document.createElement('small');
    row.className='reserve-line';
    label(name,...title);
    control.id='gameAccel-'+key;
    control.type='checkbox';
    control.autocomplete='off';
    control.disabled=true;
    control.setAttribute('role','switch');
    note.id=control.id+'-note';
    control.setAttribute('aria-describedby',note.id);
    control.onchange=()=>refreshGame({[key]:control.checked});
    row.append(name,control);
    gamePanel.append(row,note);
  }
  label(gameNotes.enabled,'本机自动保存。不可用时沿用原路径。实测 CrispVAE 比 fast8 慢。',
    'Saved on this device. Unavailable options use the native path. CrispVAE tested slower than fast8.',
    'この端末に保存。利用不可の場合は標準処理を使用。実測では CrispVAE は fast8 より低速です。',
    '이 기기에 저장됩니다. 사용 불가 시 기본 경로를 사용합니다. 실측에서 CrispVAE가 fast8보다 느렸습니다.');
  const gameReport=document.createElement('p');
  gameReport.setAttribute('role','status');
  gamePanel.append(gameReport);
  let gameRequest=0, gameBusy=false;
  function syncGame(){
    gameRequest++;
    gameBusy=false;
    gamePanel.hidden=!call?.attachment || $('performanceMode')?.dataset.mode!=='game';
    if(!gamePanel.hidden)refreshGame();
  }
  async function refreshGame(change){
    if((gameBusy&&!change) || gamePanel.hidden || !call)return;
    const token=++gameRequest;
    gameBusy=true;
    const base='/api/sessions/'+call.id;
    if(change)for(const input of Object.values(gameControls))input.disabled=true;
    try{
      const path=change?'/settings?attachment='+encodeURIComponent(call.attachment):'/game-accel';
      const response=await fetch(base+path,{cache:'no-store',signal:AbortSignal.timeout?.(4000),
        ...(change?{method:'PATCH',headers:{'Content-Type':'application/json'},
          body:JSON.stringify({game_accel:change})}:{})});
      if(!response.ok)throw Error();
      const data=await response.json();
      if(token!==gameRequest)return;
      if(data.mode!=='game'){gamePanel.hidden=true;return}
      for(const [key,control] of Object.entries(gameControls)){
        control.checked=data.settings[key];
        control.disabled=key!=='enabled'&&!data.settings.enabled;
        if(key==='enabled')continue;
        const item=data.items[key];
        label(gameNotes[key],...gameMessages[item.reason||(item.requested?'ready':'off')]);
      }
      const last=data.last?.results.crispvae;
      const prefix=['上次解码 · ','Last decode · ','前回のデコード · ','최근 디코딩 · '];
      if(last)label(gameReport,...gameMessages[last].map((v,i)=>prefix[i]+v));
      else label(gameReport,'');
    }catch{
      if(token!==gameRequest)return;
      for(const input of Object.values(gameControls))input.disabled=true;
      label(gameReport,'状态未确认，正在重试','Status unknown. Retrying…','状態を再確認中…','상태 확인 중…');
    }finally{
      if(token===gameRequest)gameBusy=false;
    }
  }
  document.addEventListener('DOMContentLoaded',()=>{
    new MutationObserver(syncGame).observe($('performanceMode'),{attributes:true,attributeFilter:['data-mode']});
    $('gear')?.addEventListener('click',()=>refreshGame());
    syncGame();
  });
  setInterval(()=>{
    if(!document.hidden&&!gamePanel.hidden&&gamePanel.getClientRects().length)refreshGame();
  },5000);
  label($('dialogueBalanceTitle'),'长回答音量平衡','Balance long replies','長い返答の音量調整','긴 답변 음량 보정');
  label($('dialogueBalanceHint'),'仅本次通话，从下一条单人长回答起减小分段音量差。唱歌和运镜不受影响。',
    'Smooth volume changes from the next long solo reply in this call. Excludes singing and camera moves.',
    'この通話で次の長い単独の返答から音量差を抑えます。歌唱とカメラ移動は対象外です。',
    '이번 통화의 다음 긴 1인 답변부터 구간별 음량 차이를 줄입니다. 노래와 카메라 이동은 제외됩니다.');
  label($('talkAnchorTitle'),'Talk Mode 待机照片锚点（实验）','Talk Mode idle photo anchor (experimental)',
    'Talk Mode 待機写真アンカー（実験）','Talk Mode 대기 사진 앵커(실험)');
  label($('talkAnchorHint'),'仅对临时单图角色的普通 Talk 待机（Idle）生效（无世界、无动作、无运镜）；不改变语音段，默认关闭。',
    'Temporary single-photo characters only, for ordinary Talk idle with no world, action or camera motion; speech segments are unchanged. Off by default.',
    '一時的な単一画像キャラクターの通常 Talk 待機（Idle）のみ有効（世界・動作・カメラ移動なし）。音声区間は変わりません。既定はオフ。',
    '임시 단일 사진 캐릭터의 일반 Talk 대기(Idle)에만 적용(세계·동작·카메라 이동 없음). 음성 구간은 변경되지 않음. 기본 꺼짐.');
  window.callUI.attachReanchor=session=>{
    call=session && {id:session.id, attachment:session.attachment, reanchor:session.reanchor,
                     talk_photo_anchor:!!session.talk_photo_anchor, dialogue_balance:!!session.dialogue_balance};
    syncGame();
    savingReanchor=false;
    reanchor.value=call?.reanchor ?? historyDefault();
    reanchor.disabled=!call;
    talkAnchor.checked=call?.talk_photo_anchor ?? false;
    talkAnchor.disabled=!call;
    balance.checked=call?.dialogue_balance ?? false;
    balance.disabled=!call?.attachment;
    label(balanceStatus,'');
    label(reanchorStatus,'');
    label(talkAnchorStatus,'');
  };
  async function saveCallSwitch(key,control,status){
    const session=call;
    if(!session || control.disabled)return;
    control.disabled=true;
    label(status,'保存中…','Saving…','保存中…','저장 중…');
    try{
      const res=await fetch('/api/sessions/'+session.id+'/settings?attachment='+encodeURIComponent(session.attachment),{
        method:'PATCH',headers:{'Content-Type':'application/json'},keepalive:true,
        body:JSON.stringify({[key]:control.checked}),signal:AbortSignal.timeout?.(8000)
      });
      if(!res.ok)throw Error();
      const data=await res.json();
      if(call!==session)return;
      if(typeof data[key]!=='boolean')throw Error();
      control.checked=session[key]=data[key];
      label(status,'已保存到本次通话','Saved for this call','この通話に保存しました','이 통화에 저장됨');
    }catch{
      if(call!==session)return;
      control.checked=session[key];
      label(status,'保存未确认，请重试','Save unconfirmed. Please retry.',
        '保存を確認できません。再試行してください','저장 확인 안 됨. 다시 시도하세요');
    }finally{
      if(call===session)control.disabled=false;
    }
  }
  talkAnchor.onchange=()=>saveCallSwitch('talk_photo_anchor',talkAnchor,talkAnchorStatus);
  balance.onchange=()=>saveCallSwitch('dialogue_balance',balance,balanceStatus);
  const paste=$('snapshotText'), file=$('snapshotFile'), notice=$('snapshotStatus');
  const actions=[$('snapshotSave'),$('snapshotCopy'),$('snapshotLoad')];
  label(actions[0],'保存 Snapshot','Save Snapshot','Snapshot を保存','Snapshot 저장');
  label(actions[1],'拷贝 Snapshot','Copy Snapshot','Snapshot をコピー','Snapshot 복사');
  label(actions[2],'加载 Snapshot','Load Snapshot','Snapshot を読み込む','Snapshot 불러오기');
  label(paste.getAttributeNode('placeholder'),'粘贴 Snapshot JSON','Paste Snapshot JSON','Snapshot JSON を貼り付け','Snapshot JSON 붙여넣기');
  async function snapshot(action, selected){
    const session=call;
    if(!session)return label(notice,'请先开始通话','Start a call first','先に通話を開始してください','먼저 통화를 시작하세요');
    if(action==='load'&&!selected&&!paste.value.trim()){
      file.value='';
      file.click();
      return;
    }
    actions.forEach(button=>button.disabled=true);
    label(notice,'处理中…','Working…','処理中…','처리 중…');
    try{
      const url='/api/sessions/'+session.id+'/scene-snapshot';
      const options={cache:'no-store'};
      if(action==='load'){
        if((selected?.size??new Blob([paste.value]).size)>262144)throw Error(t('快照不能超过 256 KiB','Snapshot exceeds 256 KiB'));
        const raw=selected?await selected.text():paste.value;
        try{JSON.parse(raw)}catch{throw Error(t('快照 JSON 无效','Invalid Snapshot JSON'))}
        if(call!==session)return;
        Object.assign(options,{method:'POST',headers:{'Content-Type':'application/json'},body:raw});
      }
      const res=await fetch(url+'?attachment='+encodeURIComponent(session.attachment),options);
      const data=await res.json();
      if(call!==session)return;
      if(!res.ok)throw Error(data.detail||res.statusText);
      if(action==='load'){
        window.callUI.sceneLoaded(data);
        if(data.queued)label(notice,'已加载，正在重绘','Loaded · redrawing','読み込み済み・再描画中','불러옴 · 다시 그리는 중');
        else label(notice,'已加载，下一段生效','Loaded · applies next segment','次の区間から適用','다음 구간부터 적용');
        return;
      }
      const json=JSON.stringify(data,null,2);
      if(action==='copy'){
        try{
          await navigator.clipboard.writeText(json);
          label(notice,'已拷贝','Copied','コピーしました','복사됨');
        }catch{
          paste.value=json;paste.focus();paste.select();
          label(notice,'已选中，请手动复制','Selected · copy manually','選択済み・手動でコピー','선택됨 · 직접 복사하세요');
        }
        return;
      }
      const link=document.createElement('a');
      link.href=URL.createObjectURL(new Blob([json],{type:'application/json'}));
      link.download='h3-snapshot-'+data.character.cid+'-'+Date.now()+'.json';
      link.click();
      setTimeout(()=>URL.revokeObjectURL(link.href),1000);
      label(notice,'已保存','Saved','保存しました','저장됨');
    }catch(error){
      if(call===session)label(notice,error.message);
    }finally{actions.forEach(button=>button.disabled=false)}
  }
  actions[0].onclick=()=>snapshot('save');
  actions[1].onclick=()=>snapshot('copy');
  actions[2].onclick=()=>snapshot('load');
  file.onchange=()=>{if(file.files.length)snapshot('load',file.files[0])};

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
      reanchor.value=session.reanchor ?? historyDefault();
      label(reanchorStatus,'保存未确认，请重试','Save unconfirmed. Please retry.');
    }finally{
      if(call===session){
        savingReanchor=false;
        reanchor.disabled=false;
      }
    }
  }
  function lock(value) {
    const quickRestart=$('engRestart');
    if(quickRestart)quickRestart.disabled=value;
    for(const panel of panels) for(const input of panel.querySelectorAll('button,input,select')){
      if(input.id==='portraitTone'||input.id==='liveDLSS5'||input.closest('#liveDLSS5Options'))continue;
      if(input===dialogSeconds && dialogMode.value==='every_turn')continue;
      if(input===baseRefresh){input.disabled=value||scanning;continue}
      if(input===talkAnchor||input===balance||input===reanchor)continue;
      if(input.id!=='dbgPerf' && !input.closest('#ownerVoice'))input.disabled=value||(input.id==='engDecoder' && !!decoderOverride)||input.dataset.required==='true';
    }
  }
  const keep=$('engKeep');
  keep.onchange=()=>save({keep_warm_enabled:keep.checked},status);
  let configLibrary, layerRevision=0;
  async function request(path='',body,library=configLibrary,signal) {
    if(body!==undefined&&!library)throw Error(t('请先加载引擎配置','Load engine settings first'));
    if(library)path+=(path.includes('?')?'&':'?')+'library='+library;
    const json=JSON.stringify(body);
    const res=await fetch('/api/engine'+path,body===undefined?{cache:'no-store',signal}:{
      method:'POST',headers:{'Content-Type':'application/json'},body:json,keepalive:new Blob([json]).size<60000
    });
    if(!res.ok){
      const plain=res.headers?.get('content-type')?.startsWith('text/plain');
      const error=plain?{detail:await res.text()}:await res.json().catch(()=>({}));
      throw Object.assign(Error(error?.detail || error?.message || 'HTTP '+res.status),{status:res.status});
    }
    return res.json();
  }
  function collect(map) {
    const data={};
    for(const [key,id] of Object.entries(map)){
      if(key==='video_decoder' && decoderOverride)continue;
      const field=$(id);
      if(!field.reportValidity()) throw Error(t('请检查参数','Check the values'));
      if(field.value!=='') data[key]=field===width||field===height?field.valueAsNumber:field.value;
    }
    return data;
  }
  function anchorState(){
    const el=$('dbgAnchorState');
    if(anchorAuto && toggle.checked)label(el,'自动 · 按分辨率','Auto · by resolution','自動・解像度別','자동 · 해상도별');
    else label(el,toggle.checked?'开启':'关闭',toggle.checked?'On':'Off',toggle.checked?'オン':'オフ',toggle.checked?'켜짐':'꺼짐');
    el.classList.toggle('on',toggle.checked);
  }
  function defaultLabel(select,on){
    const option=select.options[0];
    if(on)label(option,'开（默认）','On (default)','オン（既定）','켜짐 (기본값)');
    else label(option,'关（默认）','Off (default)','オフ（既定）','꺼짐 (기본값)');
  }
  defaultLabel($('dbgSwiglu'),true);
  defaultLabel(rtx,false);
  function showGeneration(data){
    const sizeStatus=$('engSizeStatus');
    if(sizeStatus&&data.resolution&&data.saved_resolution){
      const active=data.resolution.replace('x',' × '),saved=data.saved_resolution.replace('x',' × ');
      if(!data.ready)label(sizeStatus,'下次启动 '+saved,'Next start · '+saved,'次回起動時 '+saved,'다음 시작 시 '+saved);
      else if(active===saved)label(sizeStatus,'当前分辨率 '+active,'Active resolution · '+active,'現在の解像度 '+active,'현재 해상도 '+active);
      else label(sizeStatus,'当前分辨率 '+active+' · 已保存，重启引擎后生效',
        'Active resolution · '+active+' · Saved, restart the engine to apply',
        '現在の解像度 '+active+' · 保存済み、エンジン再起動後に適用',
        '현재 해상도 '+active+' · 저장됨, 엔진 재시작 후 적용');
    }
    decoderOverride=data.decoder_override || null;
    if(decoderOverride)label($('engDecoderHint'),
      '解码器由 H3_VIDEO_DECODER 指定。移除该变量并重启 Web 后可修改。',
      'H3_VIDEO_DECODER sets the decoder. Remove it and restart Web to edit.',
      'デコーダーは H3_VIDEO_DECODER で指定中です。変数を削除して Web を再起動すると変更できます。',
      'H3_VIDEO_DECODER로 디코더를 지정했습니다. 변수를 제거하고 Web을 다시 시작하면 변경할 수 있습니다.');
    else label($('engDecoderHint'),'解码器和精度可自由组合，重启引擎后生效。');
    const caches=data.cache_defaults || data.config || defaults;
    defaultLabel($('dbgRef'),caches.ref_cache==='on');
    const step=caches.step_cache;
    if(step==='reuse'||step==='tea')
      label($('dbgStep').options[0],step+'（默认）',step+' (default)',step+'（既定）',step+' (기본값)');
    else defaultLabel($('dbgStep'),false);
    const {values:v,pending:changed}=data.spark;
    const values='Spark '+v.spark.toUpperCase()+' · min-rows '+v.spark_min_rows+' · topk '+v.spark_topk+' · warmup '+v.spark_warmup;
    const sources=!data.ready
      ? ['启动设置 · 下次启动','Startup settings · next start','起動設定 · 次回起動時','시작 설정 · 다음 시작']
      : changed
        ? ['启动设置 · 当前生效（更改待重启）','Startup settings · active (restart pending)','起動設定 · 適用中（再起動待ち）','시작 설정 · 적용 중 (재시작 대기)']
        : ['启动设置 · 当前生效','Startup settings · active','起動設定 · 適用中','시작 설정 · 적용 중'];
    for(const id of ['dbgSparkStatus','engSparkStatus'])
      label($(id),...sources.map(source=>source+' · '+values));
    $('dbgSteps').placeholder=String(data.default_steps);
  }
  function save(body,el,applied){
    const library=configLibrary, revision=layerRevision;
    label(el,'保存中…','Saving…','保存中…','저장 중…');
    pending=pending.then(()=>request('/config',body,library)).then(async data=>{
      if(library!==configLibrary)return;
      if(!applied && body.loras && revision===layerRevision && data.config.loras.length!==body.loras.length)
        displayLayers(data.config,data.status);
      $('loraNotice').textContent=data.status.config_warnings.join(' ');
      if(body.debug)rememberRtx(body.debug.rtx_upscale);
      if(data.status?.base_models)syncBase(data.config,data.status);
      showGeneration(data.status);
      if(data.config.anchor_auto && (anchorAuto || 'width' in body || 'height' in body))showAnchor(data.config);
      if(applied){
        await applied(data.config,data.status);
        if(library!==configLibrary)return;
      }
      if(body.dialog_refresh && !body.debug)label(el,'已保存，下一轮对话生效','Saved · applies next dialogue turn','保存済み・次の対話ターンから有効','저장됨 · 다음 대화 턴부터 적용');
      else if(!applied && 'keep_warm_enabled' in body) label(el,'保温设置已生效','Warm standby updated','待機設定を変更しました','대기 설정 적용됨');
      else if(el===status || 'keep_warm_enabled' in body || body.startup_preset) label(el,'已保存，重启引擎后生效','Saved · restart to apply','保存済み・再起動で適用','저장됨 · 재시작 후 적용');
      else label(el,'已保存，下一段生效','Saved · applies to next clip','保存済み・次の区間から有効','저장됨 · 다음 구간부터 적용');
    }).catch(e=>{if(library===configLibrary)label(el,e.message);});
    return pending;
  }
  function generationSettings(){
    if(!strength.reportValidity())throw Error(t('请检查参数','Check the values'));
    const options=collect(debug);
    options.prompt_version=$('dbgPromptVersion').value;
    if(rtx.value!=='off')options.rtx_upscale=rtx.value;
    if(volume)options.output_volume=volume.valueAsNumber;
    if(worldSeconds.value===worldSeconds.defaultValue) delete options.world_cutscene_seconds;
    return {debug:options,anchor_auto:anchorAuto,anchor:{enabled:toggle.checked,strength:strength.valueAsNumber}};
  }
  function saveDebug(anchorChanged=false){
    anchorState();
    try{
      const body=generationSettings();
      if(!anchorChanged){
        delete body.anchor;
        delete body.anchor_auto;
      }
      save(body,dbgStatus);
    }catch(e){label(dbgStatus,e.message);}
  }
  function layers(){
    return [...grid.children].filter(row=>row.dataset.path).map(row=>{
      const num=row.querySelector('[type=number]');
      if(!num.reportValidity()) throw Error(t('强度范围为 -10 到 10','Strength must be between -10 and 10'));
      return {path:row.dataset.path,strength:num.valueAsNumber,mode:row.querySelector('select').value,
        enabled:row.querySelector('[type=checkbox]').checked};
    });
  }
  function saveLayers(){
    ++layerRevision;
    try{save({loras:layers()},status);}catch(e){label(status,e.message);}
  }
  function showPath(path){
    comfy.value=path;
    comfy.title=path;
    comfy.removeAttribute('aria-invalid');
    label(pathStatus,'扫描底模和 LoRA，修改后自动保存','Scans base models and LoRAs · changes save automatically',
      'ベースモデルと LoRA を検索・変更は自動保存','기본 모델 및 LoRA 검색 · 변경 시 자동 저장');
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
  let scanEpoch=0, scanning=false;
  const baseRefresh=$('engBaseRefresh');
  baseRefresh.onclick=()=>refreshBases(true);
  function refreshBases(manual=false){
    const epoch=++scanEpoch, note=$('engBaseScan'), library=configLibrary;
    if(!note||!base)return;
    const current=()=>epoch===scanEpoch && library===configLibrary;
    function busy(value){
      scanning=value;
      baseRefresh.disabled=value||base.disabled;
      baseRefresh.setAttribute('aria-busy',String(value));
    }
    function progress(count=''){
      note.hidden=false;
      label(note,'正在检测新底模…'+count,'Checking new base models…'+count,
        '新しいベースモデルを確認中…'+count,'새 기본 모델 확인 중…'+count);
    }
    busy(true);
    if(manual)progress();
    let deadline=0;
    function timedOut(){
      busy(false);
      note.hidden=false;
      label(note,'等待角色库切换超时，请重新打开引擎设置','Library switch timed out. Reopen engine settings.',
        'ライブラリ切替がタイムアウトしました。設定を開き直してください','라이브러리 전환 시간 초과. 엔진 설정을 다시 여세요');
    }
    async function poll(path){
      if(!current())return;
      const left=deadline-performance.now();
      if(deadline && left<=0)return timedOut();
      let data;
      try{
        data=await request(path,undefined,library,deadline?AbortSignal.timeout?.(Math.ceil(left)):undefined);
        if(data.scan?.failed)throw Error(data.scan.detail || data.scan.error || data.detail ||
          t('底模扫描失败，请查看服务器日志','Base scan failed. Check server logs.',
            'スキャンに失敗しました。サーバーログを確認してください','기본 모델 검색 실패. 서버 로그를 확인하세요'));
      }catch(e){
        if(!current())return;
        const switching=e.status===409 || /switching/i.test(e.message);
        const transient=e instanceof TypeError || [502,503,504].includes(e.status) || e.name==='TimeoutError';
        if(switching || (transient && (deadline || $('enginePanel').inert))){
          deadline ||= performance.now()+75000;
          const remaining=deadline-performance.now();
          if(remaining<=0 || e.name==='TimeoutError')return timedOut();
          note.hidden=false;
          label(note,'正在等待角色库切换，稍后自动重试…','Waiting for library switch. Retrying automatically…',
            'ライブラリ切替を待っています。自動で再試行します…','라이브러리 전환 대기 중. 자동으로 다시 시도합니다…');
          setTimeout(()=>poll(path),Math.min(1500,remaining));
          return;
        }
        busy(false);
        note.hidden=false;
        label(note,e.message);
        return;
      }
      if(!current())return;
      deadline=0;
      if(data.scan?.running){
        const s=data.scan;
        progress(s.total?' '+s.done+'/'+s.total:'');
        setTimeout(()=>poll('/bases'),1000);
        return;
      }
      try{
        note.hidden=true;
        const selected=base.value, previous=base.selectedOptions[0];
        if(updateBaseOptions(data.base_models)){
          // A removed file must not silently select a different checkpoint.
          if(previous && !baseDefs.some(item=>item.id===selected)){
            previous.disabled=true;
            base.add(previous);
          }
          base.value=selected||data.base_model;
        }
      }catch(e){
        note.hidden=false;
        label(note,e.message);
      }finally{
        busy(false);
      }
    }
    poll('/bases?refresh=1');
  }
  function changePath(){
    const path=comfy.value, library=configLibrary;
    label(pathStatus,'扫描中…','Scanning…','検索中…','검색 중…');
    pending=pending.then(async()=>{
      const data=await request('/config',{comfyui_path:path},library);
      if(library!==configLibrary)return;
      if(comfy.value===path)showPath(data.config.comfyui_path);
      refreshBases();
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
  function addLayer(item,required=false){
    const row=$('loraTemplate').content.firstElementChild.cloneNode(true);
    const [input,num]=row.querySelectorAll('input'), mode=row.querySelector('select');
    const menu=row.querySelector('.lora-menu'), remove=row.querySelector('.remove-layer');
    const enabled=row.querySelector('[type=checkbox]');
    enabled.checked=item?.enabled??true;
    enabled.onchange=saveLayers;
    enabled.disabled=remove.disabled=required;
    enabled.dataset.required=remove.dataset.required=String(required);
    if(required)label(row.querySelector('.layer-state'),'必需加速 LoRA','Required accelerator','必須の高速化 LoRA','필수 가속 LoRA');
    else label(row.querySelector('.layer-state'),'启用','Enabled','有効','사용');
    const up=row.querySelector('.layer-up'), down=row.querySelector('.layer-down');
    up.setAttribute('aria-label',t('上移','Move up','上へ','위로'));
    down.setAttribute('aria-label',t('下移','Move down','下へ','아래로'));
    up.onclick=()=>{
      if(row.previousElementSibling){grid.insertBefore(row,row.previousElementSibling);saveLayers();}
    };
    down.onclick=()=>{
      if(row.nextElementSibling){grid.insertBefore(row.nextElementSibling,row);saveLayers();}
    };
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
        const filter=configLibrary==='private'?'&accelerator='+required:'';
        const data=await request('/loras?limit=32&offset='+offset+'&q='+encodeURIComponent(q)+filter);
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
  function displayLayers(cfg,state){
    ++layerRevision;
    grid.replaceChildren();
    const baked=baseDefs.some(item=>item.id===cfg.base_model && item.baked);
    for(const id of ['loraAdd','dbgSteps']){
      $(id).dataset.required=String(baked);
      $(id).disabled=baked||loading;
    }
    cfg.loras.forEach(item=>addLayer(item,item.path===state.required_lora));
  }
  function displayGeneration(cfg){
    // The server wins over a stale browser cache, including after reset.
    $('dbgPromptVersion').value=cfg.debug.prompt_version||'v2';
    rtx.value=cfg.debug.rtx_upscale===true?'ultra':cfg.debug.rtx_upscale||'off';
    rememberRtx(rtx.value);
    if(volume){ volume.value=cfg.debug.output_volume??50; volumeState(); }
    for(const [k,id] of Object.entries(debug))$(id).value=cfg.debug[k]??'';
    showDialogRefresh(cfg.dialog_refresh);
    worldSeconds.value=cfg.debug.world_cutscene_seconds??worldSeconds.defaultValue;
    syncCrf();
    if(!call)reanchor.value=historyDefault();
    showAnchor(cfg);
  }
  function showAnchor(cfg){
    anchorAuto=!!cfg.anchor_auto;
    toggle.checked=cfg.anchor.enabled;
    strength.value=cfg.anchor.strength;
    anchorState();
  }
  function displayEngine(cfg,state){
    syncBase(cfg,state);
    showPath(cfg.comfyui_path);
    for(const [k,id] of Object.entries(engine))$(id).value=cfg[k]??'';
    syncSize();
    keep.checked=cfg.keep_warm_enabled!==false;
    $('loraProfile').textContent=configLibrary==='private'?'Ref2VA':'FL2VA';
    $('loraNotice').textContent=state.config_warnings.join(' ');
    displayLayers(cfg,state);
    savedEngine=snapshotEngine(cfg);
    renderPresetRefresh(true);
  }
  function display(cfg,state){
    displayGeneration(cfg);
    displayEngine(cfg,state);
  }
  function startupSettings(){
    if(grid.querySelector('.lora-row:not([data-path])'))throw Error(t('请先选择 LoRA 或删除空行','Select a LoRA or remove the empty row'));
    return {...collect(engine),loras:layers(),comfyui_path:comfy.value};
  }
  let defaults;
  let renderPresetRefresh=()=>{};
  let savedEngine=null;
  let activeEngine=null;
  let presetRestartPending=false;

  function snapshotEngine(cfg){
    const o={};
    for(const k of Object.keys(engine))o[k]=cfg?.[k];
    o.loras=(cfg?.loras||[]).map(x=>({path:x.path,strength:x.strength,mode:x.mode,enabled:x.enabled!==false}));
    o.comfyui_path=cfg?.comfyui_path||'';
    o.keep_warm_enabled=cfg?.keep_warm_enabled!==false;
    return o;
  }
  function renderPresetSnapshot(){
    return {...generationSettings(),reserve:reserve.checked,releaseMic:releaseMic.checked,
      perf:$('dbgPerf').checked,engine:{...startupSettings(),keep_warm_enabled:keep.checked}};
  }
  function hdPresetValue(){
    const value=renderPresetSnapshot();
    value.engine.width=768;
    value.engine.height=1024;
    if(!decoderOverride)value.engine.video_decoder='standard';
    value.debug={...value.debug,crf:'15'};
    return value;
  }
  function normalizePreset(value,isDefault){
    if(isDefault || !value || typeof value!=='object' || !('engine' in value)){
      const base=value||defaults||{};
      return {debug:{...(base.debug||{})},anchor_auto:!!base.anchor_auto,anchor:{...(base.anchor||{enabled:false,strength:0.25})},
        reserve:false,releaseMic:base.releaseMic!==false,perf:false,engine:base};
    }
    return value;
  }
  function needsRestart(engineCfg){
    if(!engineCfg || !activeEngine)return false;
    const num=v=>(typeof v==='string' && v.trim()!=='' && Number.isFinite(Number(v)))?Number(v):v;
    const normPath=v=>String(v??'').replace(/\\/g,'/').replace(/\/+$/,'').toLowerCase();
    for(const k of Object.keys(engine)){
      if(k==='video_decoder' && decoderOverride)continue;
      if(k==='comfyui_path')continue;
      if(num(engineCfg[k]??null)!==num(activeEngine[k]??null))return true;
    }
    if(normPath(engineCfg.comfyui_path)!==normPath(activeEngine.comfyui_path))return true;
    const normLoras=xs=>(xs||[]).map(x=>({path:normPath(x.path),strength:num(x.strength),mode:x.mode,enabled:x.enabled!==false}));
    if(JSON.stringify(normLoras(engineCfg.loras))!==JSON.stringify(normLoras(activeEngine.loras)))return true;
    return false;
  }
  function engineBody(engineCfg){
    const body={};
    for(const k of Object.keys(engine))body[k]=engineCfg?.[k];
    if(decoderOverride)delete body.video_decoder;
    body.loras=(engineCfg?.loras||[]).map(x=>({path:x.path,strength:x.strength,mode:x.mode,enabled:x.enabled!==false}));
    body.comfyui_path=engineCfg?.comfyui_path||'';
    return body;
  }
  function buildRenderPresetUI(){
    const quickTitle=$('quickSettingsTitle'), quickRestart=$('engRestart'), quickQuality=$('dbgEncodeQuality');
    if(quickTitle)label(quickTitle,'常用设置','Quick settings','よく使う設定','자주 쓰는 설정');
    if(quickRestart)label(quickRestart,'应用并重启引擎','Apply & restart engine','適用して再起動','적용 후 재시작');
    if(quickQuality){
      label($('dbgEncodeQualityLabel'),'视频压缩编码','Video encoding','動画エンコード','영상 인코딩');
      label(quickQuality.options[0],'快速省流（默认）','Fast / low bitrate (default)','高速・省容量（既定）','빠름·저용량 (기본값)');
      label(quickQuality.options[1],'高质量（1M 带宽）','High quality (1M link)','高画質（1M 回線）','고화질 (1M 회선)');
      label($('encodeQualityHint'),'快速省流：480k 上限、veryfast；高质量：850k 上限、x264 medium，适配网站 1M 带宽，较慢但马赛克更少。下一段生效。',
        'Fast: 480k cap + veryfast. High quality: 850k cap + x264 medium, fits a 1M website link; slower, fewer block artifacts. Applies to the next clip.',
        '高速：480k 上限・veryfast。高画質：850k 上限・x264 medium（1M 回線向け）。やや遅いがブロックノイズが少ない。次の区間から有効。',
        '빠름: 480k 제한·veryfast. 고화질: 850k 제한·x264 medium(1M 회선용). 느리지만 블록 노이즈가 적음. 다음 구간부터 적용.');
      quickQuality.onchange=()=>{try{saveDebug();}catch(e){label($('dbgStatus'),e.message);}};
    }
    const panel=$('renderPresetPanel'), box=$('renderPresetControls');
    if(!panel || !box)return ()=>{};
    const summary=panel.querySelector('summary');
    if(summary)label(summary,'渲染设置预设','Render settings preset','レンダリング設定プリセット','렌더링 설정 프리셋');
    const bar=document.createElement('div');
    bar.className='settings-presets';
    bar.style.cssText='display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin:8px 0';
    const menu=document.createElement('select');
    menu.id='renderPresetMenu';
    menu.autocomplete='off';
    menu.style.cssText='flex:1 1 45%;min-width:0';
    const feedback=document.createElement('span');
    feedback.id='renderPresetFeedback';
    feedback.setAttribute('role','status');
    feedback.style.cssText='flex-basis:100%;overflow-wrap:anywhere';
    const restartNotice=document.createElement('span');
    restartNotice.id='renderPresetRestart';
    restartNotice.setAttribute('role','status');
    restartNotice.style.cssText='flex-basis:100%;overflow-wrap:anywhere';
    let items=[], storageKey='';
    const restartWord=()=>t('需重启','Restart required','再起動が必要','재시작 필요');
    const currentType=()=>configLibrary==='private'?'r2v':'t2v';
    const typeName=type=>type==='mixed'?t('混合','Mixed','混合','혼합'):
      type==='r2v'?'R2V':type==='t2v'?'T2V':t('其他','Other','その他','기타');
    const allowedType=type=>!type||type==='mixed'||type===currentType();
    function valueType(value){
      const def=baseDefs.find(x=>x.id===value?.engine?.base_model);
      return def?.model_type||currentType();
    }
    const itemType=item=>item?.type||valueType(item?.value);
    const reservedNames=['default','hd','默认（只读）','高清特写（毛孔）','default (read-only)','hd close-up (pores)'];
    function legacyRead(part){
      try{
        const saved=JSON.parse(localStorage.getItem('h3.presets.v1.'+configLibrary+'.'+part));
        return Array.isArray(saved)?saved.filter(x=>typeof x?.name==='string' && x.value).slice(0,5):[];
      }catch{return [];}
    }
    function migrateLegacy(){
      const oldGen=legacyRead('generation'), oldStart=legacyRead('startup');
      if(!oldGen.length && !oldStart.length)return [];
      let current;
      try{current=renderPresetSnapshot();}
      catch{
        current={debug:{...(defaults?.debug||{})},anchor_auto:!!defaults?.anchor_auto,anchor:{...(defaults?.anchor||{enabled:false,strength:0.25})},
          reserve:false,releaseMic:true,perf:false,engine:{...(savedEngine||defaults||{})}};
      }
      const names=[...new Set([...oldGen,...oldStart].map(x=>x.name))];
      return names.slice(0,10).map(name=>{
        const gen=oldGen.find(x=>x.name===name), start=oldStart.find(x=>x.name===name);
        const generation=gen?.value||current;
        const startup=start?.value||current.engine;
        const value={...generation,engine:{...startup}};
        return {name,value,type:valueType(value)};
      });
    }
    function normalizeItems(list){
      return list.map(item=>({...item,type:item.type||valueType(item.value)}));
    }
    function readItems(){
      try{
        const saved=JSON.parse(localStorage.getItem(storageKey));
        if(Array.isArray(saved)){
          const raw=saved.filter(x=>typeof x?.name==='string' && x.value).slice(0,10);
          const normalized=normalizeItems(raw);
          if(normalized.some((x,i)=>raw[i]?.type!==x.type))try{localStorage.setItem(storageKey,JSON.stringify(normalized));}catch{}
          return normalized;
        }
      }catch{}
      const migrated=normalizeItems(migrateLegacy());
      if(migrated.length)try{localStorage.setItem(storageKey,JSON.stringify(migrated));}catch{}
      return migrated;
    }
    function selectedPreset(){
      if(menu.value==='default')return {value:defaults,isDefault:true};
      if(menu.value==='hd')return {value:hdPresetValue(),isDefault:false};
      if(menu.value.startsWith('local:'))return {local:true,id:menu.value.slice(6)};
      if(!menu.value.startsWith('item-'))return null;
      const index=Number(menu.value.slice(5));
      return items[index]?{value:items[index].value,isDefault:false}:null;
    }
    function localPresetOption(model){
      const option=new Option('','local:'+model.id);
      option.disabled=!model.available;
      const {width,height,steps}=model.preset;
      const units=[' 步',' steps',' ステップ','단계'];
      const missing=['权重文件缺失','Weights missing','重みファイルなし','가중치 파일 없음'];
      const restarts=['需重启','Restart required','再起動が必要','재시작 필요'];
      const types=['zh','en','ja','ko'].map(()=>typeName(model.model_type||currentType()));
      label(option,...['zh','en','ja','ko'].map((code,i)=>{
        const title=model.labels?.[code]||model.label;
        return title+' · '+types[i]+' · '+width+'×'+height+' · '+steps+units[i]+
          (option.disabled?' · '+missing[i]:' · '+restarts[i]);
      }));
      return option;
    }
    function updateRestart(){
      let restart=presetRestartPending;
      try{
        const sel=selectedPreset();
        if(sel?.local)restart=true;
        else if(sel && needsRestart(normalizePreset(sel.value,sel.isDefault).engine))restart=true;
      }catch{}
      if(restart)label(restartNotice,'所选预设包含启动设置改动：应用后需重启引擎',
        'Selected preset changes startup settings · restart the engine to apply',
        '選択したプリセットは起動設定を含みます：適用後にエンジン再起動が必要です',
        '선택한 프리셋은 시작 설정을 포함합니다: 적용 후 엔진 재시작 필요');
      else label(restartNotice,'');
    }
    function render(selected='default'){
      const options=[];
      const add=(name,value,isDefault,key,type)=>{
        let restart=false;
        try{restart=needsRestart(normalizePreset(value,isDefault).engine);}catch{}
        if(presetRestartPending && key===selected)restart=true;
        options.push(new Option(name+' · '+typeName(type||currentType())+(restart?' · '+restartWord():''),key));
      };
      const defaultName=t('默认（只读）','Default (read-only)','既定（読み取り専用）','기본값 (읽기 전용)');
      const hdName=t('高清特写（毛孔）','HD close-up (pores)','高精細クローズアップ（毛穴）','고해상도 클로즈업(모공)');
      add(defaultName,defaults,true,'default',currentType());
      try{add(hdName,hdPresetValue(),false,'hd',currentType());}catch{}
      items.forEach((item,i)=>{
        const type=itemType(item);
        if(allowedType(type))add(item.name,item.value,false,'item-'+i,type);
      });
      for(const model of baseDefs)if(model.preset){
        const type=model.model_type||currentType();
        if(allowedType(type))options.push(localPresetOption(model));
      }
      menu.replaceChildren(...options);
      menu.value=options.some(o=>o.value===selected && !o.disabled)?selected:'default';
      updateButtons();
      updateRestart();
    }
    function updateButtons(){
      create.hidden=items.length>=5;
      const custom=menu.value.startsWith('item-');
      overwrite.hidden=rename.hidden=remove.hidden=!custom;
    }
    function button(action,...title){
      const btn=document.createElement('button');
      btn.type='button';
      btn.style.cssText='font-size:13px;padding:6px 10px;width:auto';
      label(btn,...title);
      btn.onclick=async()=>{try{await action();}catch(e){label(feedback,e.message);}};
      bar.append(btn);
      return btn;
    }
    function store(next,selected){
      next=normalizeItems(next);
      localStorage.setItem(storageKey,JSON.stringify(next));
      items=next;
      render(selected||'default');
      const picked=next.find((_,i)=>'item-'+i===selected);
      label(feedback,t('预设已更新（本机）','Presets updated locally','この端末のプリセットを更新しました','이 기기의 프리셋을 업데이트했습니다')+
        (picked?' · '+typeName(itemType(picked)):''));
    }
    function nameItem(index){
      const value=items[index]?.value??renderPresetSnapshot();
      const type=valueType(value);
      const name=prompt(t('预设名称','Preset name','プリセット名','프리셋 이름')+' · '+typeName(type),items[index]?.name||'')?.trim();
      if(!name)return;
      if(reservedNames.includes(name.toLowerCase()) || items.some((item,i)=>i!==index && item.name.toLowerCase()===name.toLowerCase()))
        throw Error(t('名称已占用','Name already in use','使用中の名前です','이미 사용 중인 이름입니다'));
      const next=items.slice();
      next[index]={name,value,type};
      store(next,'item-'+index);
    }
    async function applySelected(){
      const sel=selectedPreset();
      if(!sel)return;
      if(sel.local){
        lock(true);
        try{
          const willRestart=true;
          await save({startup_preset:sel.id},feedback,(saved,state)=>{
            display(saved,state);
            refreshBases();
            refreshCatalog();
            if(willRestart)presetRestartPending=true;
            renderPresetRefresh(true);
          });
        }finally{if(!loading)lock(false);}
        return;
      }
      const value=normalizePreset(sel.value,sel.isDefault);
      const body=engineBody(value.engine);
      if((value.engine.keep_warm_enabled!==false)!==(savedEngine?.keep_warm_enabled!==false))
        body.keep_warm_enabled=value.engine.keep_warm_enabled!==false;
      if(sel.isDefault)body.restore_default_adapters=true;
      body.debug={...value.debug};
      body.anchor={...value.anchor};
      body.anchor_auto=!!value.anchor_auto;
      const willRestart=needsRestart(value.engine);
      await save(body,feedback,(saved,state)=>{
        display(saved,state);
        refreshBases();
        refreshCatalog();
        setReserve(!!value.reserve);
        releaseMic.checked=value.releaseMic!==false;
        releaseMic.onchange?.();
        $('dbgPerf').checked=!!value.perf;
        $('dbgPerf').dispatchEvent(new Event('change'));
        presetRestartPending=willRestart;
        renderPresetRefresh(true);
      });
    }
    const applyBtn=button(applySelected,'应用预设','Apply preset','プリセットを適用','프리셋 적용');
    applyBtn.id='renderPresetApply';
    menu.setAttribute('aria-labelledby',applyBtn.id);
    const create=button(()=>{if(items.length<5)nameItem(items.length);},
      '另存为','Save as','名前を付けて保存','다른 이름으로 저장');
    const overwrite=button(()=>{
      if(!menu.value.startsWith('item-'))return;
      const i=Number(menu.value.slice(5));
      if(items[i] && confirm(t('覆盖预设？','Overwrite preset?','上書きしますか？','덮어쓸까요?')+' '+items[i].name)){
        const snapshot=renderPresetSnapshot();
        store(items.map((item,j)=>j===i?{name:item.name,value:snapshot,type:valueType(snapshot)}:item),'item-'+i);
      }
    },'覆盖','Overwrite','上書き','덮어쓰기');
    const rename=button(()=>{
      if(menu.value.startsWith('item-'))nameItem(Number(menu.value.slice(5)));
    },'重命名','Rename','名前を変更','이름 변경');
    const remove=button(()=>{
      if(!menu.value.startsWith('item-'))return;
      const i=Number(menu.value.slice(5));
      if(items[i] && confirm(t('删除预设？','Delete preset?','削除しますか？','삭제할까요?')+' '+items[i].name))
        store(items.filter((_,j)=>j!==i));
    },'删除','Delete','削除','삭제');
    bar.prepend(menu);
    bar.append(feedback,restartNotice);
    box.replaceChildren(bar);
    menu.onchange=()=>{label(feedback,'');render(menu.value);};
    return (preserve=false)=>{
      const selected=preserve?menu.value:null;
      storageKey='h3.presets.v2.'+configLibrary+'.render';
      items=readItems();
      label(feedback,'');
      render(selected||'default');
    };
  }
  renderPresetRefresh=buildRenderPresetUI();
  async function restart(reset){
    const library=configLibrary;
    let body={};
    try{
      window.callUI.engineNotice?.('restarting');
      if(!reset)body=startupSettings();
      lock(true);
      await pending;
      if(reset){
        const data=await request('/reset',{},library);
        if(library!==configLibrary)return;
        await refreshCatalog();
        if(library!==configLibrary)return;
        display(data.config,data.status);lock(true);
        activeEngine=snapshotEngine(data.config);
        label(dbgStatus,'');
      }
      if(baseDefs.some(item=>item.id===body.base_model && item.preset))
        label(status,'重启中…首次加载可能需要几分钟','Restarting… first load may take several minutes',
          '再起動中…初回は数分かかる場合があります','재시작 중… 첫 로드에 몇 분이 걸릴 수 있습니다');
      else label(status,'重启中…（约 40 秒）');
      const d=await request('/restart',body,library);
      if(library!==configLibrary)return;
      if(d.base_models)syncBase(d.config,d);
      showGeneration(d);
      previewSize(d.resolution);
      if(!d.ready)throw Error(t('重启失败，看日志'));
      activeEngine=snapshotEngine({...savedEngine,...body});
      presetRestartPending=false;
      renderPresetRefresh(true);
      label(status,reset?'已重置为默认并重启':'已重启',reset?'Defaults restored · restarted':'Restarted',
        reset?'リセットして再起動しました':'再起動しました',reset?'초기화 및 재시작 완료':'재시작 완료');
      window.callUI.engineNotice?.('ready');
    }catch(e){
      label(status,e.message);
      window.callUI.engineNotice?.('error',{message:e.message});
    }finally{
      if(library!==configLibrary)window.callUI.engineNotice?.('hide');
      if(!loading)lock(false);
    }
  }
  $('loraAdd').onclick=()=>{++layerRevision;addLayer();};
  $('dbgApply').onclick=()=>saveDebug(true);
  $('dbgReset').onclick=()=>{
    setReserve(false);
    if(call && !savingReanchor && reanchor.value!==historyDefault()){
      reanchor.value=historyDefault();
      saveReanchor();
    }
    for(const id of Object.values(debug))$(id).value='';
    worldSeconds.value=worldSeconds.defaultValue;
    syncCrf();
    rtx.value='off';
    $('dbgPromptVersion').value='v2';
    showDialogRefresh();
    save({debug:{},dialog_refresh:{mode:'timed',seconds:180}},dbgStatus);
  };
  $('dbgAnchorReset').onclick=()=>save({anchor_auto:true},dbgStatus,showAnchor);
  $('debugPanel').onchange=event=>{
    if(event.target===toggle||event.target===strength)anchorAuto=false;
    if(event.target.id==='dbgPerf'||event.target===talkAnchor||event.target===balance)return;
    if(event.target===dialogMode||event.target===dialogSeconds)saveDialogRefresh();
    else if(event.target===reanchor)saveReanchor();
    else if(event.target===reserve)setReserve(reserve.checked);
    else saveDebug(event.target===toggle||event.target===strength);
  };
  // Switching to or from a standalone model also replaces the adapter stack.
  async function selectBase(id){
    lock(true);
    try{
      const item=baseDefs.find(model=>model.id===id);
      await save(item?.baked?{startup_preset:id}:{base_model:id},status,display);
    }finally{if(!loading)lock(false);}
  }
  if(base)base.onchange=()=>selectBase(base.value);
  for(const [key,id] of Object.entries(engine))if(!$(id).onchange)$(id).onchange=()=>{
    if($(id).reportValidity())save({[key]:$(id).value},status);
  };
  $('engRestart').onclick=()=>restart(false);
  $('engReset').onclick=()=>restart(true);
  async function load(){
    if(loading)return;
    ++scanEpoch;
    loading=true;
    loaded=false;
    lock(true);
    try{
      await pending;
      grid.replaceChildren();
      $('loraNotice').textContent=$('loraProfile').textContent=$('engShift').value='';
      const data=await request('',undefined,null);
      configLibrary=data.config.ref_mode==='ref2va'?'private':'public';
      await refreshCatalog();
      choices.length=1;
      for(const path of data.comfyui_paths)choices.add(new Option(path,path));
      defaults=data.defaults;
      display(data.config,data);
      activeEngine=snapshotEngine(data.config);
      presetRestartPending=false;
      renderPresetRefresh();
      refreshBases();
      const seconds=data.engine_keep_s;
      $('engKeepRow').hidden=!(seconds>0);
      if(seconds>0)label($('engKeepLabel'),'空闲保温 '+seconds+' 秒','Keep warm for '+seconds+'s of inactivity',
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
    try{
      const data=await request('/generation');
      if((data.decoder_override || null)!==decoderOverride)await load();
      else showGeneration(data);
    }
    catch(e){for(const id of ['dbgSparkStatus','engSparkStatus'])label($(id),'Spark · '+e.message);}
  }
  for(const panel of panels)panel.ontoggle=()=>{
    if(!panel.open)return;
    if(!loaded)return load();
    if(panel===panels[1])refreshBases();
    refreshGeneration();
  };
  setInterval(refreshGeneration,5000);
  window.callUI.reloadEngine=async()=>{
    while(loading)await new Promise(resolve=>setTimeout(resolve,100));
    return load();
  };
  // The library selector loads the settings for the selected engine.
})();
