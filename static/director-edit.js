// A review player never enters the publication queue or acknowledges a turn.
const $ = id => document.getElementById(id);
const text = (zh,en) => window.callUI.translate(zh,en,en,en);

function grow(field,signal) {
  const chat=$('chat'), standard=!chat.closest('#overlay');
  const measure=document.createElement('canvas').getContext('2d');
  const fit=()=>{
    if(!field.clientWidth)return;
    const viewport=window.visualViewport;
    const limit=Math.max(68,Math.min(164,(viewport?.height||innerHeight)*.23));
    if(!standard)field.classList.toggle('shortKeyboard',(viewport?.height||innerHeight)<390);
    const bottom=standard&&document.activeElement===field?field.getBoundingClientRect().bottom:0;
    const scroll=field.scrollTop;
    field.style.overflowY='hidden';
    field.style.height='auto';
    let height=field.scrollHeight+field.offsetHeight-field.clientHeight;
    // Reserve the second line before the final few glyphs wrap. Measure only
    // short, single-line content and let the browser wrap longer directions.
    if(measure&&height<=48&&field.value&&field.value.length<256&&!field.value.includes('\n')){
      const css=getComputedStyle(field);
      const width=field.clientWidth-parseFloat(css.paddingLeft)-parseFloat(css.paddingRight);
      measure.font=css.fontSize+' '+css.fontFamily;
      if(measure.measureText(field.value).width>=width*.92)height+=Math.ceil(parseFloat(css.lineHeight));
    }
    field.style.height=Math.min(limit,height)+'px';
    field.style.overflowY=height>limit?'auto':'hidden';
    if(height>limit&&scroll)field.scrollTop=scroll;
    chat.classList.toggle('multiline',height>48);
    // v2 is bottom aligned. On the scrolling page keep the visible typing
    // edge stable without moving the stage for background updates.
    if(bottom>0&&bottom<=innerHeight+1){
      const delta=field.getBoundingClientRect().bottom-bottom;
      if(Math.abs(delta)>1)window.scrollBy({top:delta,behavior:'instant'});
    }
  };
  // Dictation, restoring a draft and loading a take also set value directly.
  const value=Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype,'value');
  Object.defineProperty(field,'value',{...value,set(v){value.set.call(this,v);fit()}});
  let composing=false;
  field.addEventListener('compositionstart',()=>composing=true);
  field.addEventListener('compositionend',()=>composing=false);
  field.addEventListener('keydown',e=>{
    if(e.key!=='Enter'||e.shiftKey||composing||e.isComposing||e.keyCode===229)return;
    e.preventDefault();
    if(!e.repeat&&!field.readOnly&&!$('send').disabled)$('chat').requestSubmit();
  });
  field.addEventListener('input',fit);
  let width;
  const observer=new ResizeObserver(()=>{
    if(field.clientWidth!==width){width=field.clientWidth;fit()}
  });
  observer.observe(field);
  signal.addEventListener('abort',()=>observer.disconnect(),{once:true});
  window.addEventListener('resize',fit,{signal});
  window.visualViewport?.addEventListener('resize',fit,{signal});
  fit();
}

export function floating(box,heading,close,{compact=false}={}) {
  if(heading.dataset.handle)return;
  heading.dataset.handle='true';
  const modal=box.tagName==='DIALOG';
  if(!compact)box.classList.add('actorFloat');
  heading.classList.add(compact?'directorGrip':'dragTitle');
  heading.tabIndex=0;
  heading.setAttribute('role','button');
  heading.setAttribute('aria-expanded','true');
  heading.title=text('拖动标题移动，点击折叠或展开','Drag to move, click to collapse or expand');
  let start,dragged=false,tapped=false;
  function place(x,y){
    const v=window.visualViewport;
    const css=getComputedStyle(box);
    const edge=side=>Math.max(6,parseFloat(css.getPropertyValue('--drag-'+side))||0);
    const left=(v?.offsetLeft||0)+edge('left'),top=(v?.offsetTop||0)+edge('top');
    const w=(v?.width||innerWidth)-edge('left')-edge('right');
    const h=(v?.height||innerHeight)-edge('top')-edge('bottom');
    if(compact){
      box.style.setProperty('--drag-width',w+'px');
      box.style.setProperty('--drag-height',h+'px');
    }
    box.style.left=Math.max(left,Math.min(x,left+w-box.offsetWidth))+'px';
    box.style.top=Math.max(top,Math.min(y,top+h-box.offsetHeight))+'px';
  }
  function clamp(){
    if(compact&&!box.classList.contains('directorMoved'))return;
    if(box.getClientRects().length){
      const r=box.getBoundingClientRect();
      place(r.left,r.top);
    }
  }
  function toggle(){
    const folded=box.classList.toggle(compact?'directorFolded':'folded');
    heading.setAttribute('aria-expanded',String(!folded));
    if(folded)box.scrollTop=0;
    clamp();
  }
  heading.onpointerdown=e=>{
    if(e.button!==0||!e.isPrimary)return;
    const r=box.getBoundingClientRect();
    dragged=tapped=false;
    start={id:e.pointerId,x:e.clientX,y:e.clientY,left:r.left,top:r.top,width:r.width};
    heading.setPointerCapture(e.pointerId);
  };
  heading.onpointermove=e=>{
    if(!start||e.pointerId!==start.id)return;
    const dx=e.clientX-start.x,dy=e.clientY-start.y;
    if(!start.moved&&Math.hypot(dx,dy)<5)return;
    if(compact&&!box.classList.contains('directorMoved')){
      if(!box.classList.contains('directorFolded'))box.style.setProperty('--drag-start',start.width+'px');
      box.classList.add('directorMoved');
    }
    dragged=start.moved=true;place(start.left+dx,start.top+dy);
  };
  heading.onpointerup=heading.onpointercancel=heading.onlostpointercapture=e=>{
    if(e.pointerId!==start?.id)return;
    start=null;
    // A touch immediately after dragging can end without a compatibility click.
    if(e.type==='pointerup'&&e.pointerType==='touch'&&!dragged){
      tapped=true;
      toggle();
    }
  };
  heading.onclick=e=>{
    e.stopPropagation();
    if(!e.detail||(!dragged&&!tapped))toggle();
    dragged=tapped=false;
  };
  heading.onkeydown=e=>{
    if(['Enter',' '].includes(e.key)&&!e.isComposing){e.preventDefault();e.stopPropagation();if(!e.repeat)toggle()}
  };
  const observer=new ResizeObserver(clamp);
  observer.observe(box);
  const life=new AbortController();
  for(const view of [window,window.visualViewport])view?.addEventListener('resize',clamp,{signal:life.signal});
  window.visualViewport?.addEventListener('scroll',clamp,{signal:life.signal});
  function release(){
    life.abort();observer.disconnect();
    heading.onpointerdown=heading.onpointermove=heading.onpointerup=heading.onpointercancel=null;
    heading.onlostpointercapture=heading.onclick=heading.onkeydown=null;
    delete heading.dataset.handle;
    heading.classList.remove('dragTitle','directorGrip');
    if(compact){
      box.classList.remove('directorMoved','directorFolded');
      for(const key of ['left','top','--drag-width','--drag-height','--drag-start'])box.style.removeProperty(key);
      for(const key of ['title','tabindex','role','aria-expanded'])heading.removeAttribute(key);
      return;
    }
    if(!modal||box.contains(heading)||!box.querySelector('.dragTitle')){
      box.classList.remove('actorFloat','folded');
      box.style.left=box.style.top='';
    }
  }
  if(modal){
    box.addEventListener('keydown',e=>{if(e.key==='Escape'&&!e.isComposing)close.click()},{signal:life.signal});
    // close is queued. A retry may already have opened a new editor.
    box.addEventListener('close',()=>{
      if(!box.open||!box.contains(heading))release();
    },{signal:life.signal});
  }
  return release;
}

export function installReview(state,changed,report,liveDLSS){
  const original=$('input'),replay=$('stageRefresh'),bar=$('stageActions');
  const picker=$('characterPanel');
  let field,life,directions,submission,planNotice='';
  function clearPlanNotice(){
    if(planNotice&&$('error').textContent===planNotice)window.callUI.label($('error'),'');
    planNotice='';
  }
  function enter(){
    document.documentElement.classList.add('director');
    life=new AbortController();
    const {signal}=life;
    directions=new Map();
    // Keep the original input connected for the call client's locale bindings.
    field=document.createElement('textarea');
    for(const attr of original.attributes)field.setAttribute(attr.name,attr.value);
    field.rows=1;
    const focused=document.activeElement===original;
    original.removeAttribute('id');
    original.disabled=original.hidden=true;
    original.after(field);
    field.value=original.value;
    // The shared label registry retains nodes until the next language change.
    // Keep this short-lived field and its measuring canvas local to Director.
    const {translate}=window.callUI;
    function describe(){
      field.setAttribute('aria-label',translate('导演指令','Direction','演出指示','연출 지시'));
      field.title=translate(
        '相机环绕向右 20 度，向上环绕 20 度 · 推进 1.5 米 · 镜头拉远 2 米 · 相机距离人物 2.5 米',
        'Orbit right 20 degrees, then up 20 degrees · Push in by 1 meter · Pull back 3m · Camera distance 2.5 meters');
      field.placeholder=translate('输入导演指令…','Enter a direction…','演出指示を入力…','연출 지시 입력…');
    }
    describe();
    const language=new MutationObserver(describe);
    language.observe(document.documentElement,{attributes:true,attributeFilter:['lang','data-speech']});
    signal.addEventListener('abort',()=>language.disconnect(),{once:true});
    grow(field,signal);
    if(focused)field.focus({preventScroll:true});
    if(picker){
      const head=document.createElement('div');
      head.textContent=text('选择演员','Choose actor');
      picker.prepend(head);
      const release=floating(picker,head);
      signal.addEventListener('abort',()=>{release();head.remove()},{once:true});
    }
    const timer=setInterval(paint,350);
    signal.addEventListener('abort',()=>clearInterval(timer),{once:true});
  }
  function leave(){
    life.abort();
    const focused=document.activeElement===field;
    original.value=field.value.replace(/\r?\n/g,' ');
    original.disabled=field.disabled;
    original.readOnly=field.readOnly;
    if(field.inputMode)original.inputMode=field.inputMode;
    else original.removeAttribute('inputmode');
    field.remove();
    field=null;
    original.id='input';
    original.hidden=false;
    $('chat').classList.remove('multiline');
    document.documentElement.classList.remove('director');
    if(focused)original.focus({preventScroll:true});
  }
  const edit=document.createElement('button');
  edit.type='button';edit.id='regenerateTake';edit.hidden=true;
  edit.className=replay.className;
  replay.after(edit);
  const status=document.createElement('div');
  status.id='takeStatus';status.hidden=true;status.setAttribute('role','status');
  bar.append(status);
  const cancel=document.createElement('button');
  cancel.type='button';cancel.id='cancelEdit';cancel.hidden=true;
  cancel.onclick=()=>stop();
  $('chat').before(cancel);
  const video=document.createElement('video');
  video.id='takeReview';video.hidden=true;video.playsInline=true;
  video.preload='auto';
  $('scene').after(video);
  let director=false, take=null, editable=false, count=0, editing=false, draft,playing=false,index=0,session=null;
  let request=null,failed=false,sending=null,mediaFailed=false,editNotice='',frameTimer;
  function clearEditNotice(){
    if(editNotice&&$('error').textContent===editNotice)window.callUI.label($('error'),'');
    editNotice='';
  }
  const label=(el,value)=>{
    if(el.title!==value)el.title=value;
    if(el.getAttribute('aria-label')!==value)el.setAttribute('aria-label',value);
  };
  function paint(){
    if(!director)return;
    const locked=state().busy;
    const reason=sending?text('正在发送…','Sending…'):
      locked?text('正在生成或播放，请稍候','Generating or playing, please wait'):
      request?text('正在获取上一段…','Loading last take…'):
      failed?text('加载失败 · 点圆箭头重试','Load failed · click arrow to retry'):
      editing&&frameTimer?text('正在加载首帧…','Loading first frame…'):
      !take?text('暂无上一段，请先生成','Generate a take first'):'';
    const noReplay=!playing&&!!reason&&!(failed&&!request&&!sending&&!locked);
    const noEdit=!!sending||(!editing&&(!!reason||!editable));
    if(replay.disabled!==noReplay)replay.disabled=noReplay;
    if(edit.disabled!==noEdit)edit.disabled=noEdit;
    const replayText=editing&&mediaFailed?text('重新加载首帧','Reload first frame'):text('重新播放上一段片段','Replay last take');
    label(replay,playing?text('停止回放','Stop replay'):failed?reason:replayText+(reason?' · '+reason:''));
    if(replay.ariaPressed!==String(playing))replay.setAttribute('aria-pressed',String(playing));
    if(edit.ariaPressed!==String(editing))edit.setAttribute('aria-pressed',String(editing));
    const caption=editing?text('取消编辑','Cancel'):text('重新生成','Retake');
    if(edit.textContent!==caption)edit.textContent=caption;
    label(edit,caption+(edit.disabled?' · '+(reason||text('镜头已变化，无法替换','Take changed')):''));
    const info=sending?reason:
      editing&&failed?text('编辑已保留 · 点圆箭头重试','Edit kept · click arrow to retry'):
      editing&&(request||frameTimer)?reason:
      editing&&mediaFailed?text('首帧加载失败 · 点圆箭头重试','No first frame · tap arrow to retry'):
      editing?text('编辑上一段 · 发送后替换','Editing · Send to replace last take'):
      playing?text('回放中 · 点击停止','Replay · tap to stop'):
      $('hdRecord')?.hasAttribute('data-director-preview')?text('预览不保存 · 下条指令开录','Preview only · next cue records'):
      reason?reason:mediaFailed?text('视频加载失败 · 点圆箭头重试','Video failed · click arrow to retry'):
      !editable?text('仅可回放 · 起始画面已变化','Replay only · starting frame changed'):text('第 '+count+' 段 · '+take.seconds+' 秒','Take '+count+' · '+take.seconds+' s');
    if(status.textContent!==info)status.textContent=info;
    if(status.hidden)status.hidden=false;
    status.classList.toggle('editing',editing);
    const hideCancel=!editing||!!bar.closest('#overlay,.stage');
    if(cancel.hidden!==hideCancel)cancel.hidden=hideCancel;
    if(cancel.disabled!==!!sending)cancel.disabled=!!sending;
    const cancelLabel=mediaFailed?text('首帧加载失败　× 取消编辑','First frame unavailable　× Cancel edit'):
      text('编辑上一段 · 发送后替换　× 取消','Replace last take　× Cancel');
    if(!cancel.hidden&&cancel.textContent!==cancelLabel)cancel.textContent=cancelLabel;
  }
  function stop(restore=true){
    if(!playing&&!editing)return;
    ++selection;
    releaseFile();
    const prior=editing;
    clearTimeout(frameTimer);frameTimer=null;
    if(prior)mediaFailed=false;
    if(playing)window.callUI.showCaption?.(null);
    if(playing&&replayItem)liveDLSS?.replay(null);
    replayItem=null;
    playing=editing=false;
    clearEditNotice();
    video.pause();video.hidden=true;video.removeAttribute('src');video.load();
    if(prior&&restore){
      field.value=draft.value;
      field.setSelectionRange(draft.start,draft.end,draft.direction);
      field.scrollTop=draft.scroll;
    }
    draft=null;
    changed();paint();
  }
  async function update(reselect=false){
    const id=state().sid;
    if(!director||!id)return;
    if(id!==session){stop();take=null;editable=false;session=id;sending=null}
    request?.abort();
    const active=request=new AbortController();
    failed=false;
    if(!editing)mediaFailed=false;
    paint();
    const timeout=setTimeout(()=>active.abort(),reselect?1500:10000);
    try{
      const res=await fetch('/api/sessions/'+id+'/director-takes',{cache:'no-store',signal:active.signal});
      if(!res.ok)throw Error();
      const data=await res.json();
      if(active!==request||id!==state().sid)return;
      if(take?.revision!==data.take?.revision||(editing&&!data.editable))stop();
      take=data.take;editable=data.editable;count=data.count;
      if(data.recovery&&data.recovery.revision===state().revision)state().restoreTurns(data.recovery.turns);
    }catch{
      if(active===request){
        if(reselect&&take){take.renditions={};take.rendition_status={};return}
        // A failed read says nothing about whether the shot changed.
        if(!editing){stop();take=null;editable=false}
        failed=true;
      }
    }finally{
      clearTimeout(timeout);
      if(active===request){request=null;paint()}
    }
  }
  let selection=0,replayItem,selectedFile,transfer,blobUrl;
  function releaseFile(){
    transfer?.abort();
    transfer=null;
    if(blobUrl)URL.revokeObjectURL(blobUrl);
    blobUrl=selectedFile=null;
  }
  async function show(raw=false,position=0){
    const attempt=++selection;
    releaseFile();
    mediaFailed=false;
    const seq=take.sequences[index];
    const url='/api/sessions/'+session+'/segments/'+seq+'.mp4?revision='+take.revision;
    const item={sequence:seq,revision:take.revision,url};
    if(['nr2x','relayvsr'].includes(take.single_profile))liveDLSS?.update({profile:take.single_profile});
    if(raw&&liveDLSS?.required?.(item)){
      stop();
      report(Error('Experimental serial NR paused; retry playback or disable NR'));
      return;
    }
    if(!raw&&liveDLSS?.singleStream){
      // Each window is a separate selection, including older reviewed takes.
      const file=await liveDLSS.resolve(item,true);
      if(attempt!==selection||session!==state().sid)return;
      liveDLSS.apply(item,file);
    }else if(!raw&&playing&&take.renditions){
      // The review can arrive before the first single-stream event.
      Object.assign(item,take.rendition_status?.[seq]);
      if(take.renditions[seq]&&!liveDLSS?.nrOff){
        item.url=take.renditions[seq];
        item.rendition=take.rendition_profiles?.[seq];
      }
    }
    if(item.rendition&&liveDLSS?.download){
      // Keep every byte range on one representation across tuning changes.
      const blob=await liveDLSS.download(item,transfer=new AbortController());
      if(attempt!==selection||session!==state().sid)return;
      if(!blob||(liveDLSS.singleStream&&liveDLSS.preferRaw(item)))return show(true,position);
      blobUrl=URL.createObjectURL(blob);
    }
    replayItem=playing&&(take.renditions||liveDLSS?.singleStream)?item:null;
    if(editing)frameTimer=setTimeout(missingFrame,10000);
    video.classList.toggle('playing',playing);
    video.title=playing?text('点击画面停止回放','Click to stop replay'):'';
    const selected=selectedFile=item.rendition&&item.url;
    video.src=blobUrl||item.url;
    if(position>0)video.currentTime=position;
    video.hidden=false;
    const caption=take.captions?.[index];
    if(playing)window.callUI.showCaption?.(caption?{item:caption,entry:{video}}:null);
    video.volume=Math.min(1,Math.max(0,Number($('dbgVolume')?.value??100)/100));
    if(playing)video.play().catch(e=>{
      if(e.name==='AbortError'||!playing||attempt!==selection)return;
      if(selected&&e.name!=='NotAllowedError')return show(true,video.currentTime);
      stop();report(e);
    });
  }
  video.onended=()=>{
    if(!playing)return;
    if(++index<take.sequences.length)show();
    else stop();
  };
  function missingFrame(){
    // The correction and original draft are independent of the video download.
    clearTimeout(frameTimer);frameTimer=null;
    mediaFailed=true;video.hidden=true;video.removeAttribute('src');video.load();paint();
  }
  video.onloadeddata=()=>{
    if(editing&&frameTimer){clearTimeout(frameTimer);frameTimer=null;paint()}
    if(playing&&replayItem)liveDLSS?.replay(video,replayItem.rendition,replayItem);
  };
  video.onerror=()=>{
    if((playing||editing)&&selectedFile){clearTimeout(frameTimer);show(true,video.currentTime)}
    else if(editing)missingFrame();
    else if(playing){mediaFailed=true;stop()}
  };
  video.onclick=()=>{if(director&&playing)stop()};
  replay.addEventListener('click',async e=>{
    if(!director)return;
    e.preventDefault();e.stopImmediatePropagation();
    if(playing){stop();return}
    if(failed){update();return}
    if(!take||session!==state().sid||state().busy)return;
    if(editing&&mediaFailed){show();paint();return}
    if(take.renditions&&!liveDLSS?.singleStream){
      const revision=take.revision,id=session;
      await update(true);
      if(!director||request||playing||state().busy||id!==state().sid||take?.revision!==revision)return;
    }
    stop();
    playing=true;index=0;changed();show();paint();
    if(bar.closest('header'))video.scrollIntoView({block:'nearest'});
  },true);
  edit.onclick=async()=>{
    if(document.documentElement.classList.contains('stage-only'))await state().exit();
    if(editing){stop();return}
    if(!take||session!==state().sid||state().busy||!editable)return;
    stop();
    // On v2 the mic gate returns the typed draft when editing starts.
    editing=true;index=0;changed();
    draft={value:field.value,start:field.selectionStart,end:field.selectionEnd,
      direction:field.selectionDirection,scroll:field.scrollTop};
    field.value=take.text;show();paint();
    field.focus({preventScroll:true});field.setSelectionRange(field.value.length,field.value.length);
    field.scrollTop=field.scrollHeight;
    if(bar.closest('header')){
      const stage=video.getBoundingClientRect(),bottom=field.getBoundingClientRect().bottom;
      if(bottom-stage.top<innerHeight-8)window.scrollBy({top:stage.top-4,behavior:'instant'});
      else field.scrollIntoView({block:'nearest'});
    }
  };
  document.addEventListener('keydown',e=>{
    if(director&&!sending&&e.key==='Escape'&&!e.isComposing&&!document.querySelector('dialog[open]')&&picker?.hidden!==false)stop();
  });
  return {
    // SSE may reject a turn either before or after the HTTP acknowledgement.
    clearPlanNotice,
    submitted(value){
      clearPlanNotice();
      const {sid,revision}=state();
      return submission=Object.assign(directions.get(value)||{},{sid,revision:revision+1,value});
    },
    rejected(event){
      planNotice=event.message;
      window.callUI.label($('error'),...Array(4).fill(planNotice));
      if(!director||submission?.sid!==state().sid||submission.revision!==event.revision)return;
      submission.failed=true;
      if(!field.value&&!field.readOnly)field.value=submission.value;
    },
    get editing(){return editing},
    get reviewing(){return editing||playing},
    mode(active){
      if(active===director)return;
      if(active)enter();
      else{
        clearPlanNotice();
        director=false;submission=null;request?.abort();request=sending=null;
        stop();take=null;session=null;cancel.hidden=true;
        replay.removeAttribute('aria-pressed');
        leave();
      }
      director=active;
      edit.hidden=status.hidden=!active;
      if(active){paint();update()}
    },
    update,stop,
    async submit(value,send,normal){
      if(!director)return normal(value);
      if(sending||!value.trim())return false;
      if(!editing){
        // Preserve distinct queued cues while a double tap waits for its acknowledgement.
        const pending=directions;
        if(pending.has(value))return false;
        const turn={};
        pending.set(value,turn);
        stop();
        try{
          const result=await normal(value);
          return turn.failed?false:result;
        }finally{pending.delete(value)}
      }
      if(request)return false;
      if(failed){
        const pending=draft;
        await update();
        if(request||failed||pending!==draft||value.trim()!==field.value.trim())return false;
      }
      if(!editable||session!==state().sid||state().busy)return false;
      // Keep the edit and original draft until the server acknowledges the request.
      clearEditNotice();
      const token=sending={replace_revision:take.revision,verbatim:take.verbatim};
      paint();
      try{
        const result=await send(value,token);
        if(token!==sending||result===false)return false;
        stop();
        return true;
      }catch(error){
        if(token===sending&&error.status===409)await update();
        if(token===sending&&editing&&!error.network){
          report(error);
          editNotice=$('error').textContent;
          return false;
        }
        throw error;
      }finally{
        if(token===sending){sending=null;paint()}
      }
    }
  };
}
