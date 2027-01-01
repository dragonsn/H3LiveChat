// One display job per tab. Snapshot the actual playout item, not a speculative
// download or the first item of a multi-segment MediaSource stream.
export async function redrawDisplayed(player,read,status,controller,stopIdle) {
  const {signal}=controller;
  const {sid,attachment,revision,continuous}=read();
  if (!sid||!attachment||read().ended) return 'unavailable';
  const target=()=>{
    const current=player.current;
    const item=current?.redrawSource||current?.item;
    return item?.sequence||item?.kind==='h3idle'?item:null;
  };
  let clip=target();
  const stale=()=>{
    const now=read();
    return now.ended||now.sid!==sid||now.attachment!==attachment||now.revision!==revision||
           player.directorMode||player.stopped||(clip?.character&&clip.character!==player.character);
  };
  const pending=()=>read().busy||player.switching||player.queue.length||player.disconnected||
    player.state==='redraw'||(player.current?.item?.audible&&!player.current.held);
  const job=player.displayRedraw={status,controller};
  try {
    status('queued');
    while(pending()) {
      if(signal.aborted)return 'cancelled';
      if(stale())return 'stale_clip';
      // A call may still be showing a stock preview during its first generation.
      clip??=target();
      await new Promise(resolve=>setTimeout(resolve,100));
    }
    if(stale())return 'stale_clip';
    clip??=target();
    if(!clip)return 'no_clip';
    stopIdle();
    const parent=clip.sequence?'speech:'+clip.sequence:clip.id;
    job.clip=job.parent=parent;
    player.refreshTicket=job;
    const response=await fetch('/api/sessions/'+sid+'/redraw?attachment='+encodeURIComponent(attachment),{
      method:'POST', headers:{'Content-Type':'application/json'}, signal,
      body:JSON.stringify({revision,version:clip.recipeVersion??clip.shot_version??clip.version??0,clip:parent,displayed:true,continuous})
    });
    if(response.status===409)return 'stale_clip';
    if(!response.ok)return 'failed';
    const result=await response.json();
    if(!result.queued)return result.reason;
    if(result.pending)return 'pending';
    if(signal.aborted)return 'cancelled';
    if(stale()||pending()||result.clip!==parent||!result.url)return 'stale_clip';
    const next={...clip,url:result.url,seed:result.seed,streamOffset:undefined,
                audible:clip.sequence?clip.audio!=='none':clip.audible};
    // A redraw is a new source, even when the speech filename is reused.
    for(const key of ['original_url','rendition','bytes','single_job','single_status','single_options','redraw'])delete next[key];
    const fresh=result.item?.full_refresh;
    if(fresh)Object.assign(next,result.item,{shot_version:result.item.version});
    else if(!clip.sequence)next.redraw=result.seed;
    if(result.root_version){
      next.recipeVersion=clip.recipeVersion??clip.shot_version;
      next.shot_version=result.root_version;
    }
    if(fresh||result.root_version)player.retireVisualHistory();
    await player.play(next,'redraw');
    if(player.current?.item!==next)return 'failed';
    if(fresh||result.root_version){
      // Only a committed replacement owns a new continuation branch.
      player.lastEndpoint=fresh?next.id:parent;
      player.current.redrawRoot=true;
    }
    if(fresh){
      player.emit('clip_start',{kind:'idle',motion:next.kind,id:next.id,character:next.character,
                  beat:next.beat,duration:next.duration,audible:false,idle_source:'fresh'});
    }
    return player.current?.item===next?'ready':'failed';
  } finally {
    if(player.refreshTicket===job)player.refreshTicket=null;
    if(player.displayRedraw===job)player.displayRedraw=null;
  }
}

export function installFullscreen(getSocket, refreshIdle) {
  const root = document.documentElement;
  const button = document.createElement('button');
  button.id = 'stageFullscreen';
  button.type = 'button';
  window.callUI.label(button, '全屏', 'Fullscreen', '全画面', '전체 화면');
  const gear = document.getElementById('gear');
  const controls = document.querySelector('#overlay .dock .controls');
  const dock = controls?.parentElement;
  const bar = gear?.parentElement || document.querySelector('header');
  const actions = document.createElement('div');
  actions.id = 'stageActions';
  const refresh = document.createElement('button');
  refresh.id = 'stageRefresh';
  refresh.type = 'button';
  refresh.textContent = '↻';
  const {label} = window.callUI;
  for (const key of ['title','aria-label']) {
    refresh.setAttribute(key,'');
    label(refresh.getAttributeNode(key),'重绘这一帧','Redraw this frame','このフレームを再描画','이 프레임 다시 그리기');
  }
  const note = document.createElement('span');
  note.id = 'stageRefreshStatus';
  note.setAttribute('role','status');
  note.hidden = true;
  actions.append(refresh,button,note);
  if (gear) button.className = refresh.className = 'glass';
  bar.insertBefore(actions,gear);
  let hide;
  refresh.onclick = async () => {
    if(refresh.disabled)return;
    clearTimeout(hide);
    refresh.disabled=true;
    note.hidden=false;
    const controller=new AbortController();
    const status=value=>{
      note.dataset.state=value;
      if(value==='queued')label(note,'已排队，当前片段完成后重绘 · 点击取消','Queued after this clip · Tap to cancel',
        '再生後に再描画 · タップで取消','재생 후 다시 그리기 · 탭하여 취소');
      if(value==='drawing')label(note,'正在重绘这一帧…','Redrawing this frame…','再描画中…','다시 그리는 중…');
      note.tabIndex=value==='queued'?0:-1;
      if(value==='queued')note.setAttribute('role','button');
      else note.setAttribute('role','status');
    };
    note.onclick=()=>{if(note.dataset.state==='queued')controller.abort()};
    note.onkeydown=e=>{if(['Enter',' '].includes(e.key)){e.preventDefault();note.click()}};
    let result;
    const deadline=setTimeout(()=>controller.abort('timeout'),360000);
    try { result=await refreshIdle(status,controller); }
    catch { result=controller.signal.aborted?'cancelled':'failed'; }
    finally { clearTimeout(deadline); }
    if(controller.signal.reason==='timeout')result='failed';
    if(!root.classList.contains('director'))refresh.disabled=false;
    status(result);
    if(result==='ready')label(note,'新画面已就绪','New clip ready','更新完了','새 영상 준비 완료');
    else if(result==='cancelled')label(note,'已取消重绘','Redraw cancelled','再描画をキャンセルしました','다시 그리기 취소됨');
    else if(result==='pending')label(note,'已有重绘任务在队列中','A redraw is already queued','再描画は予約済みです','이미 다시 그리기 대기 중');
    else if(result==='no_clip')label(note,'请等生成的视频开始播放','Wait for a generated clip to start.','生成動画の再生をお待ちください','생성된 영상을 기다려 주세요');
    else if(result==='stale_clip')label(note,'当前片段已切换，请重试','Clip changed. Try again.','動画が切り替わりました。再試行してください','영상이 변경되었습니다. 다시 시도하세요');
    else if(result==='switching')label(note,'角色库正在切换，请稍后再试','Library switching. Try again shortly.','ライブラリ切替中です','라이브러리 전환 중입니다');
    else if(result==='reference_changed')label(note,'原角色或参考图已不可用','Original character or reference unavailable.','元のキャラクターまたは参照画像がありません','원래 캐릭터 또는 참조 이미지를 사용할 수 없습니다');
    else if(result==='grid_changed')label(note,'分辨率已切换，请等新视频播放后再试','Resolution changed. Wait for a new clip.','解像度が変わりました。次の動画をお待ちください','해상도가 변경되었습니다. 다음 영상을 기다려 주세요');
    else if(result==='geometry')label(note,'暂不支持该片段的帧数或帧率','Unsupported frame count or frame rate.','非対応のフレーム数またはフレームレートです','지원되지 않는 프레임 수 또는 프레임 속도입니다');
    else if(result==='recipe_missing'||result==='invalid_recipe')label(note,'缺少生成记录，请生成新片段后重绘','Recipe unavailable. Generate a new clip first.','生成記録がありません。新しい動画を生成してください','생성 기록이 없습니다. 새 영상을 먼저 생성하세요');
    else if(result==='failed')label(note,'生成失败，原视频继续播放，可重试','Render failed. Original still playing. Try again.','再試行してください','다시 시도하세요');
    else label(note,'当前画面暂时无法刷新','Refresh unavailable','更新できません','새로고침 불가');
    hide=setTimeout(()=>{note.hidden=true},3000);
  };

  // The fixed performance panel must clear the controls even when the header wraps.
  function placePanel() {
    if (bar.getClientRects().length)
      root.style.setProperty('--call-bar-bottom', Math.ceil(bar.getBoundingClientRect().bottom) + 'px');
  }
  if (window.ResizeObserver) new ResizeObserver(placePanel).observe(bar);
  window.addEventListener('resize', placePanel);
  placePanel();

  let serial = 0, current = 0, focus, scroll;
  function sync() {
    const socket = getSocket();
    if (socket?.readyState === WebSocket.OPEN)
      socket.send(JSON.stringify({fullscreen:current}));
  }
  function restore() {
    if (!current) return;
    current = 0;
    sync();
    root.classList.remove('stage-only');
    if (controls) dock.prepend(controls);
    if (history.state?.h3Stage === serial) history.back();
    label(button,'全屏','Fullscreen','全画面','전체 화면');
    placePanel();
    window.scrollTo(...scroll);
    focus?.focus({preventScroll:true});
  }
  async function exit(id = current) {
    if (!current || current !== id) return;
    if (document.fullscreenElement === root) {
      try { await document.exitFullscreen(); }
      catch { if (document.fullscreenElement === root) return; }
    }
    if (current === id) restore();
  }
  button.addEventListener('mousedown', e => e.preventDefault());
  button.onclick = async () => {
    if (current) return exit();
    focus = document.activeElement;
    scroll = [scrollX, scrollY];
    focus?.blur();
    current = ++serial;
    label(button,'退出全屏','Exit fullscreen','全画面解除','전체 화면 종료');
    try { history.pushState({...history.state,h3Stage:current},''); }
    catch { /* Embedded browsers may forbid history entries. */ }
    root.classList.add('stage-only');
    if (controls) document.querySelector('#call .stage').append(controls);
    sync();
    try {
      await root.requestFullscreen?.();
      if (!current && document.fullscreenElement === root) await document.exitFullscreen();
    } catch { /* Keep the viewport layout when native fullscreen is denied. */ }
  };
  document.addEventListener('fullscreenchange', () => {
    if (!document.fullscreenElement) restore();
  });
  window.addEventListener('popstate', () => { if(current) exit(); });
  window.addEventListener('click', e => {
    if (!current) return;
    if (controls?.contains(e.target)) {
      if (e.target.closest('#hangup')) exit();
      return;
    }
    e.preventDefault();
    e.stopImmediatePropagation();
    exit();
  }, true);
  window.addEventListener('keydown', e => {
    if (current && e.key === 'Escape') {
      e.preventDefault();
      e.stopImmediatePropagation();
      exit();
    }
  }, true);
  return {sync, exit};
}
