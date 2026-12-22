import {CharacterPlayer} from './player.js?v=20261222-micfix1';
import {ConnectionState} from './connection.js?v=20261215-close1';
const {label,translate,setLanguage}=window.callUI;
const $=id=>document.getElementById(id);
const idlePrefetch=new URLSearchParams(location.search).get('idlePrefetch')!=='0';
// Keep only verified silent continuations of the visible shot during input.
let continuousIdle=false,rendering=false;
let cutscene=null, cancelledScene=null;
// The head opens playback. Keep validating the rest of this revision even
// after playback has started, including duplicate deliveries on reconnect.
function queueCutscene(clip){
 const plan=cutscene;
 if(!plan||clip.revision!==plan.revision)return;
 const index=clip.sequence-plan.first+1;
 if(clip.sequence!==plan.last+1||clip.segment_index!==index||clip.segment_count!==plan.count||
    index>plan.count||!!clip.final_segment!==(index===plan.count)){
  mark('event_dropped',{reason:'cutscene_gap',sequence:clip.sequence});
  stop().catch(report);
  report(Error('回复片段不完整，请重新发起。'));
  return;
 }
 plan.last=clip.sequence;
 if(index===1&&plan.directed)mark('cutscene_release',{revision:plan.revision,approved:index,count:plan.count});
 player.enqueue(clip).catch(report);
}
function discardCutscene(){
 const plan=cutscene;
 if(!plan)return;
 cutscene=null;
 clearGrace();
 player.stopPlayback();
 // Native-mode preloads live outside the streaming download queue.
 for(const entry of player.pool.values()){
  if(entry.item.revision===plan.revision&&entry.item.sequence>=plan.first&&
     entry!==player.current?.entry)player.dispose(entry);
 }
}
function screenEndpoint(){
 const item=player.current?.item;
 if(!item?.world_shot&&!(continuousIdle&&item?.scene_shot))return;
 if(item.kind==='tail-breathe'&&item.url)return 'preview';
 return item.id||player.lastEndpoint||undefined;
}
function rolling(){
 const m=player.current?.item;
 return !!(continuousIdle&&m?.shot_version&&
  (m.kind==='h3idle'&&m.audible===false||m.kind==='tail-breathe'||m.final_segment));
}
const phases={listening:'对方正在听',capturing:'对方正在听',transcribing:'正在识别…',thinking:'对方正在想',buffering:'正在准备回应…',speaking:'对方正在说',error:'本轮未完成，可以继续说话'};
const sessionKey='h3-einstein-session';
function rememberedSession(){
 // Migrate an open tab from either earlier client. Never guess another visitor's ID.
 for(const [store,key] of [['localStorage',sessionKey],['sessionStorage',sessionKey],['sessionStorage','h3-session']]){
  try{const id=window[store].getItem(key);if(/^[a-f0-9]{12}$/.test(id))return id}catch{}
 }
 return null;
}
function rememberSession(id){
 try{localStorage.setItem(sessionKey,id)}catch{}
 try{sessionStorage.setItem(sessionKey,id)}catch{}
}
let remembered=rememberedSession(),attachment=null,eventCursor=0;
let sid=null,events,ws,mic,ctx,node,source,muted=false,locked=false,revision=0,characters=[],recording=false,active=false,capturing=false;
let ended=false,callEpoch=0,resumeOnReturn=false;
let ensurePromise,initPromise,initialized=false,lastCaptureSound=null,waiting=null,timer12,timerDeadline,turnToken=0,joining=false;
let voiceEpoch=0,voiceAck=-1,gateBlocked=true,gateTimer,speechPending=false,echoUntil=0;
const voiceStats={sent:0,discarded:0};
const observations={devices:[],errors:[],states:[],marks:[]};window.callDiagnostics=observations;
const mediaTelemetry=[];let telemetryBusy=false;
const rejectedRevisions=new Set();
function mark(name,data={}){const d={...data,name,at_ms:data.at_ms??performance.now(),at_iso:new Date(performance.timeOrigin+(data.at_ms??performance.now())).toISOString()};if(name==='media')d.media_event=data.name;observations.marks.push(d);performance.mark(name,{detail:d});if(['app_build','world_wait_loop','idle_rewind','idle_stock','idle_cache_miss','world_wait_child','cutscene_release','audio_session','input_submit','snapshot_failed','media_grace','played_retry','connection_retry','connection_restored','media','clip_start','speech_end','preparing','buffer_slow','first_frame','first_sound','player_error','enqueue_received','enqueue_dropped','event_received','event_dropped','player_revision','speech_download','speech_reserve','speech_fetch_failed','speech_retry','speech_resume','stream_fallback','stream_repair','speech_route','speech_interrupted','speech_resumed','play_deferred','play_abandoned','revision_sync'].includes(name)){mediaTelemetry.push(d);if(mediaTelemetry.length>200)mediaTelemetry.shift()}return d}
// Diagnostic delivery cannot change the call's connection state or block media.
setInterval(async()=>{if(ended||!sid||telemetryBusy||!mediaTelemetry.length)return;telemetryBusy=true;const batch=mediaTelemetry.splice(0,40),controller=new AbortController(),timer=setTimeout(()=>controller.abort(),4000);try{const r=await fetch(`/api/sessions/${sid}/telemetry`,{method:'POST',headers:{'Content-Type':'application/json','X-H3-Background':'1'},body:JSON.stringify({type:'playback',build:'20261217-reanchor',items:batch}),signal:controller.signal});if(!r.ok)throw Error('telemetry')}catch{mediaTelemetry.unshift(...batch);mediaTelemetry.splice(200)}finally{clearTimeout(timer);telemetryBusy=false}},2000);
const noticeBar=document.createElement('aside');noticeBar.id='connectionNotice';noticeBar.append($('error'));document.querySelector('main').prepend(noticeBar);$('error').setAttribute('role','status');
function chineseError(e){
 const m=e?.message||String(e);
 if(e?.name==='AbortError'||e?.name==='TimeoutError'||/abort|fetch|network|connection|load failed/i.test(m))return '连接暂时中断，正在自动恢复；文字已保留。';
 return /[\u3400-\u9fff]/.test(m)&&!/[a-z]{3}/i.test(m)?m:'本轮暂时未完成，可以继续输入文字或稍后再试。';
}
function report(e,stage){if(ended)return;const message=chineseError(e);observations.errors.push({at:Date.now(),message,detail:e?.message});if(stage==='reply')return;window.callUI.errorLabel($('error'),message);mark('notice',{message})}
function phase(p){if(p==='capturing')capturing=true;else if(['transcribing','thinking','speaking','error'].includes(p)||!active)capturing=false;if(p==='listening'&&capturing)return;player.setListening(p==='capturing');label($('phase'),phases[p]||'正在连接…');observations.states.push({at:Date.now(),phase:p});$('stop').disabled=!locked&&player.state!=='speech'}
function micBlocked(){return !active||!mic||reopening||muted||locked||speechPending||player.state==='speech'||performance.now()<echoUntil||connection.state.voice!=='open'}
function syncBlocked(force=false){
 if(active)syncCapture();
 const value=micBlocked();
 if(!force&&value===gateBlocked&&ws?.lastBlocked===value)return;
 gateBlocked=value;voiceEpoch++;voiceAck=-1;lastCaptureSound=null;
 node?.port.postMessage({enabled:false,epoch:voiceEpoch});
 if(ws?.readyState===WebSocket.OPEN){ws.lastBlocked=value;ws.send(JSON.stringify({blocked:value,epoch:voiceEpoch,screen:screenEndpoint(),reason:speechPending||player.state==='speech'?'playback':muted?'muted':'waiting'}));}
 mark('microphone_gate',{blocked:value,epoch:voiceEpoch,sent:voiceStats.sent});
}
function lock(value){locked=value;syncBlocked();$('stop').disabled=!value&&!cutscene&&player.state!=='speech'}
const player=new CharacterPlayer($('scene'),(type,d)=>{
 if(ended)return;
 if(['boundary','clip_start','first_frame','first_sound','buffered','heartbeat','world_wait_loop','idle_rewind','idle_stock','idle_cache_miss','player_error','media','speech_end','buffer_slow','preparing','audio_route','enqueue_received','enqueue_dropped','player_revision','speech_download','speech_reserve','speech_fetch_failed','speech_retry','speech_resume','stream_fallback','stream_repair','speech_route','speech_interrupted','speech_resumed','play_deferred','play_abandoned','revision_sync','recording_start','held_visual_fallback'].includes(type))mark(type,d);

 if(type==='preparing'){phase('buffering');lock(true)}
 if(type==='speech_reserve'&&player.buffering?.item.sequence===d.sequence){
  if(d.approved)label($('phase'),'正在缓冲长回复，已就绪 '+d.approved+' 段…',
    'Buffering long reply · '+d.approved+' ready','長い返答を準備中 · '+d.approved+' 区間','긴 답변 버퍼링 중 · '+d.approved+'개 준비됨');
  else if(d.extra_ms>2500)label($('phase'),'网速较慢，正在缓冲…');
  else if(d.full)phase('buffering');
 }
 if(type==='first_frame'&&idlePrefetch&&idlePool.length)queueMicrotask(prefetchIdle);
 if(type==='speech_end'&&d.revision===revision&&!player.queue.length){
  if(d.final_segment??player.drained){cutscene=null;lock(false);phase('listening')}
  else{lock(true);phase('thinking')}
 }
 if(type==='buffer_slow'){phase('buffering');label($('error'),'缓冲较慢，正在继续加载。')}
 if(type==='speech_gate'){if(speechPending&&!d.blocked){echoUntil=performance.now()+350;clearTimeout(gateTimer);gateTimer=setTimeout(()=>syncBlocked(),360)}speechPending=d.blocked;syncBlocked()}
 if(type==='clip_start'){
  if(d.kind==='speech')audioMark('speech',{sequence:d.sequence});
  if(d.id||['breathe','listen'].includes(d.motion))notifyIdle(false,d.id);
  if(d.id||d.kind==='speech'){
   if(idlePool[0]?.item===player.current.item)idlePool.shift();
   else if(idlePool.length)cancelIdle('endpoint');
   queueMicrotask(prefetchIdle);
  }
  if(d.kind!=='speech'&&gateBlocked){echoUntil=performance.now()+350;clearTimeout(gateTimer);gateTimer=setTimeout(()=>syncBlocked(),360)}
  syncBlocked();if(d.kind==='speech'){if($('error').textContent===translate('缓冲较慢，正在继续加载。'))label($('error'),'');api(`/api/sessions/${sid}/played/${d.sequence}`,{}).catch(report);phase('speaking')}
 }
 if(type==='player_error'){
  if(cutscene&&d.sequence&&d.revision===revision)stop().catch(report);
  if(player.startingIdle)cancelIdle('play_error',true);
  if(d.sequence&&d.revision===revision&&!player.queue.length){clearWait();lock(false);phase('listening')}
  report(Error(d.message));
 }
 if(type==='heartbeat')label($('networkPath'),'本机 H3 · 缓冲 '+d.buffer_s.toFixed(1)+' 秒','Local H3 · buffer '+d.buffer_s.toFixed(1)+' s','ローカル H3 · バッファ '+d.buffer_s.toFixed(1)+' 秒','로컬 H3 · 버퍼 '+d.buffer_s.toFixed(1)+'초');
});
let redrawBusy=false,redrawQueued=false;
function redrawLabel(pending=false){
 redrawQueued=pending;
 $('redraw').disabled=pending||redrawBusy||ended||!sid||connection.state.status!=='online';
 label($('redraw'),...(pending?['已排队','Queued','予約済み','대기 중']:['立即重绘','Redraw now','今すぐ再描画','다시 그리기']));
}
// A transport reconnect does not invalidate already-approved media.
let grace=null;
function clearGrace(){
  if(grace)clearTimeout(grace.timer);
  grace=null;
}
function bridgeMedia(){
  if(grace||player.disconnected||!player.speechStream||player.speechStream.sealed||
     player.state!=='speech'||player.current?.held||player.current?.entry.stream!==player.speechStream)return;
  const epoch=callEpoch,rev=revision;
  // Preserve the contiguous, approved runway on this exact clock.
  // A gap or a detached SourceBuffer must not extend the deadline.
  let delay=6000;
  try{
    const video=player.current.entry.video, t=video.currentTime, ranges=video.buffered;
    for(let i=0;i<ranges.length;i++){
      if(ranges.start(i)<=t&&t<ranges.end(i)){
        delay=Math.min(15000,Math.max(delay,Math.floor(1000*(ranges.end(i)-t))));
        break;
      }
    }
  }catch{}
  mark('media_grace',{sequence:player.current.item.sequence,revision:rev,delay_ms:delay});
  grace={timer:setTimeout(()=>{
    grace=null;
    if(!ended&&epoch===callEpoch&&revision===rev&&connection.state.events!=='open')
      player.setDisconnected(true);
  },delay)};
}
let noticeTimer=0;
const dismissNotice=()=>{clearTimeout(noticeTimer);noticeTimer=setTimeout(()=>{if(connection.state.status==='online'&&connection.state.service!=='down')label($('error'),'');},4500);};
const connection=new ConnectionState({recover:recoverConnection,mark,changed:(s,notice)=>{
 const serviceDown=s.service==='down';
 $('redraw').disabled=redrawQueued||redrawBusy||ended||!sid||s.status!=='online';
 if(s.status!=='online'&&idlePool.length)cancelIdle('disconnect',true);
 if(!serviceDown&&s.events==='open')clearGrace();
 if(!grace&&!!player.disconnected!==serviceDown)player.setDisconnected(serviceDown);
 if(player.interrupted||cutscene)$('stop').disabled=false;
 label($('connection'),ended?'已挂断':serviceDown?'正在自动重连':s.microphone==='requesting'?'正在接入麦克风':active?(s.voice==='open'?'已加入':'文字可用 · 麦克风重连中'):'文字对话');
 $('join').disabled=joining||active;
 label($('join'),joining?'正在接入…':active?(s.voice==='open'?'已加入通话':'麦克风重连中'):'加入通话');
 if(notice){label($('error'),notice);mark('notice',{message:notice});dismissNotice()}
 else if(serviceDown)label($('error'),'连接暂时中断，正在自动恢复；文字已保留。');
 syncBlocked();
}});
redrawLabel();
window.h3={get language(){return window.callUI.code},idlePrefetch,build:'20261217-reanchor',player,get session(){return sid},get active(){return active},get connection(){return {...connection.state}},get voiceStats(){return {...voiceStats}},submit};
mark('app_build',{build:window.h3.build,direct_audio:player.directAudio});
const audioPlatform=/Android/.test(navigator.userAgent)?'android':
 /iPad|iPhone|iPod/.test(navigator.userAgent)||(navigator.platform==='MacIntel'&&navigator.maxTouchPoints>1)?'ios':'other';
// Native iOS playback still shares the audio session with a live mic.
// Use the existing release/reopen path by default and allow opting out.
// Keep the mic open for the whole call by default so iOS shows the microphone banner only once. Tick this option only if playback is too quiet.
audioMark('load',{platform:audioPlatform});
// All server revisions pass through this one monotonic update. Local text
// history is not a session revision; a restored player must adopt the snapshot.
// HTTP and microphone acknowledgements can arrive after the director's SSE event.
let languageRevision=-1;
function syncLanguage(data){
 const version=data.language_revision??data.revision;
 if(!Number.isInteger(version)||version<languageRevision||!(data.code||data.language))return;
 languageRevision=version;
 setLanguage(data.code||data.language,data.ui_language);
}
function adoptRevision(next,source,{reset=false}={}){
 if(!Number.isInteger(next)||next<0){mark('event_dropped',{reason:'invalid_revision',source,next});return false}
 if(!reset&&next<revision){mark('event_dropped',{reason:'stale_acknowledgement',source,event_revision:next,app_revision:revision});return false}
 if(reset){stoppedRevision=-1;languageRevision=-1}
 const changed=revision!==next||player.revision!==next||reset;
 if(changed&&!reset)window.h3Perf?.({event:'revision',revision:next},sid);
 if(changed){cancelledScene=null;discardCutscene();clearGrace()}
 // A voice acknowledgement can win the race with SSE and clears the
 // transcribing timer first. It still belongs to the same visible shot.
 const carry=changed&&!reset&&rolling()&&(!!waiting||source==='voice_ack'||capturing);
 if(carry){for(const t of idlePool)t.rev=next}
 else if(changed)cancelIdle('revision');
 if(changed)mark('revision_sync',{source,previous:revision,player_previous:player.revision,next,reset});
 revision=next;player.beginRevision(next,{reset,carry});
 if(waiting)waiting.revision=next;
 return true;
}
function closeVoice(){const old=ws;ws=null;voiceAck=-1;node?.port.postMessage({enabled:false,epoch:++voiceEpoch});if(old){old.onclose=old.onerror=old.onmessage=null;old.close()}}
function closeEvents(){events?.close();events=null;connection.update({events:'closed'})}
function failConnection(channel){
 if(ended)return;
 if(channel!=='voice'){closeEvents();closeVoice();connection.update({voice:active?'connecting':'off'});capturing=false;clearWait();lock(false)}
 else closeVoice();
 connection.failure(channel);
}
async function rawApi(path,data,method='POST',cache='default'){
 const controller=new AbortController(),timeout=setTimeout(()=>controller.abort(),8000);let r;
 try{r=await fetch(path,{method,cache,headers:{'Content-Type':'application/json'},body:data===undefined?undefined:JSON.stringify(data),signal:controller.signal});}
 catch(e){const err=Error('连接暂时中断，正在自动恢复；文字已保留。');err.network=true;throw err}
 finally{clearTimeout(timeout)}
 if(!r.ok){const e=Error(({400:'请求未能完成，请检查输入。',404:'会话需要恢复。',409:'会话状态已变化，请再试一次。',422:'输入格式不正确，请检查后再试。',429:'当前通话较多，正在等待服务恢复。'})[r.status]||'服务暂时无法连接，正在自动恢复。');e.status=r.status;e.network=r.status>=500||r.status===429;throw e}
 return r.json();
}
// A closed SID can become live again. Bypass both browser and intermediary
// caches, including negative responses for the previous attachment.
function readSnapshot(id){
 return rawApi(`/api/sessions/${id}?lite=1&_=${Date.now()}`,undefined,'GET','no-store');
}
async function api(path,data,method='POST'){
 const match=path.match(/^\/api\/sessions\/([a-f0-9]{12})(.*)$/);
 const epoch=callEpoch,token=attachment,rev=revision;
 const played=match&&/^\/played\/\d+$/.test(match[2]);
 const current=()=>!ended&&epoch===callEpoch&&token===attachment&&match[1]===sid&&revision===rev;
 let attempt=0;
 for(;;)try{return await rawApi(path,data,method)}catch(e){
  // A played receipt is idempotent. Its timeout says nothing about the
  // SSE or the running decoder. Keep retrying only for the same reply.
  if(played){
   if(!current())return;
   if(e.network||e instanceof SyntaxError){
    const delay=Math.min(10000,500*2**Math.min(attempt++,5));
    mark('played_retry',{sequence:Number(match[2].split('/').pop()),revision:rev,attempt,delay});
    await new Promise(resolve=>setTimeout(resolve,delay));
    if(!current())return;
    continue;
   }
  }
  if([404,410].includes(e.status)&&match&&match[1]===sid&&!ended&&epoch===callEpoch&&token===attachment){
   await ensure(match[1]);connection.noticePending=true;
   if(ended||epoch!==callEpoch||!sid)throw e;
   await connection.connect();
   if(ended||epoch!==callEpoch||!sid)throw e;
   const suffix=match[2];
   // Old reply acknowledgements must never cancel or mutate a new session's reply.
   const result=/^\/(cancel|played\/)/.test(suffix)?{revision,superseded:true}:await rawApi(`/api/sessions/${sid}${suffix}`,data,method);
   return result;
  }
  if(e.network)failConnection('http');throw e;
 }
}
function restoreTurns(turns){
 const latest=turns.at(-1),previous=turns.at(-2);
 $('conversationCurrent').hidden=!latest;$('conversationEmpty').hidden=!!latest;
 $('transcript').textContent=latest?.user||'—';$('reply').textContent=latest?.reply||'';
 $('conversationPrevious').hidden=!previous;
 const ds=$('conversationPrevious').querySelectorAll('dd');
 ds[0].textContent=previous?.user||'';ds[1].textContent=previous?.reply||'';
}
const character='einstein';
function showRole(cid,name){
 const role=characters.find(c=>c.id===cid);
 if(!role){
  const title=(name||'Guest')+' · AI';
  label($('roleName'),title,title,title,title);
  return;
 }
 const title=(cid==='einstein'?'Albert Einstein':role.prompt_name)+' · AI';
 label($('roleName'),role.name,title,title,title);
}
function receiveRole(cid,name){
 if(!cid||cid===player.character)return;
 // Keep the prefetched speech stream and old frame until the new head plays.
 player.discardIdle();player.lastEndpoint=null;
 player.character=cid;
 showRole(cid,name);
 mark('role_changed',{character:cid,revision});
}
function showTurn(text){if($('transcript').textContent&&$('transcript').textContent!=='—'){$('conversationPrevious').hidden=false;const ds=$('conversationPrevious').querySelectorAll('dd');ds[0].textContent=$('transcript').textContent;ds[1].textContent=$('reply').textContent;}
 $('conversationCurrent').hidden=false;$('conversationEmpty').hidden=true;$('transcript').textContent=text;$('reply').textContent='';}
const delayNotice='这一段还没准备好，可以直接说下一句。';
function clearWait(){player.worldWaiting=false;rendering=false;if($('error').textContent===translate(delayNotice))label($('error'),'');clearTimeout(timer12);clearTimeout(timerDeadline);waiting=null}
// Only a fully downloaded, decoded direct child can become part of a
// typed turn. Never wait for a speculative fetch or commit a grandchild.
// Voice already sent its screen token with the microphone gate.
function takeWaitChild(){
 const t=idlePool[0], item=t?.item, current=player.current;
 if(!item||item!==player.dynamicIdle||!item.continuous||!(item.world_shot||item.scene_shot)||
    !validTicket(t)||!validChild(t,item,player.lastEndpoint)||item.session!==sid||
    current.item.kind!=='h3idle'||current.held||player.switching)return;
 const v=player.pool.get(item.url)?.video;
 const remaining=current.item.duration-player.mediaTime(current);
 if(!(remaining>0&&remaining+item.duration<=8.5)||!v||v.error||v.readyState<3||
    v.buffered.length!==1||v.buffered.start(0)>.05||v.buffered.end(0)<item.duration-.08)return;
 item.waitBridge=true;
 return item;
}
function startWait(typed=false){clearWait();
 const screen=screenEndpoint(), child=typed&&screen&&takeWaitChild();
 player.worldWaiting=true;
 if(screen&&!rolling())cancelIdle('world_input');
 // A rolling turn may keep a queued successor, never an orphan from a
 // different scene or shot version.
 if(screen&&rolling()&&player.dynamicIdle){
  const t=idlePool[0];
  if(t?.item!==player.dynamicIdle||!validTicket(t)||!validChild(t,t.item,player.lastEndpoint))
   player.discardIdle();
 }
 if(child){
  player.dynamicIdle=child;
  mark('world_wait_child',{parent:screen,id:child.id});
 }
 const token=++turnToken;waiting={token,revision,started:performance.now()};mark('wait_started',{token,revision});
 timer12=setTimeout(()=>{if(waiting?.token!==token)return;lock(false);player.thinking=true;phase('thinking');mark('wait_released_12s',{revision});report(Error(delayNotice))},12000);
 timerDeadline=setTimeout(async()=>{if(waiting?.token!==token)return;const old=waiting.revision;rejectedRevisions.add(old);clearWait();lock(false);if(cutscene)finishStop();mark('segment_timeout_160s',{revision:old});report(Error('这一段等待超时，可以直接说下一句。'));
  try{const r=await api(`/api/sessions/${sid}/cancel`,{revision:old});if(revision===old){adoptRevision(r.revision,'http_ack')}}catch(e){report(e)}
 },160000);
 return child?.id||screen;
}
function serverClosed(reason){
 // A different page can close our shared SID. Only a command or a real
 // inactivity timeout ends this attachment. Local hangup already stopped it.
 if(ended)return;
 if(reason==='command'||(reason==='timeout'&&!joining)){
  hangup(reason==='timeout'?'timeout':'server');return;
 }
 failConnection('sse');
}
function handleEvent(e,session){
 if(session!==sid){mark('event_dropped',{reason:'obsolete_session',event_session:session,current_session:sid});return;}
 const cursor=Number(e.lastEventId||0);
 if(cursor&&cursor<=eventCursor)return;
 if(cursor)eventCursor=cursor;
 let d;try{d=JSON.parse(e.data)}catch{mark('event_dropped',{reason:'invalid_json'});return;}
 if(d.event==='reanchor'&&d.mode==='manual'){
  redrawLabel();
  label($('toolStatus'),'已重绘，新片段即将播放。','Redrawn. The new clip will play shortly.','再描画しました。まもなく再生します。','다시 그렸습니다. 곧 재생됩니다.');
  return;
 }
 if(d.event==='quality_diagnostic'){window.h3Perf?.(d,session);return}
 if(d.event==='session_closed'){serverClosed(d.reason);return}
 if(['settings','segment','generating','reply_delta'].includes(d.event))mark('event_received',{event:d.event,sequence:d.sequence,event_revision:d.revision,app_revision:revision,player_revision:player.revision});
 if(d.revision<revision||rejectedRevisions.has(d.revision)){mark('event_dropped',{reason:rejectedRevisions.has(d.revision)?'rejected_revision':'stale_revision',event:d.event,sequence:d.sequence,event_revision:d.revision,app_revision:revision,player_revision:player.revision});return;}
 if(Number.isInteger(d.revision))adoptRevision(d.revision,'sse:'+d.event);
 window.h3Perf?.(d,session);
 if(d.event==='language')syncLanguage(d);
 if(d.event==='cancelled'&&d.reason==='playback'){finishStop();return}
 if(d.event==='direction'&&waiting&&locked&&d.revision===revision){
  const status={camera:'正在调整镜头',scene:'正在准备画面',action:'正在准备动作',reply:'正在准备回答'}[d.intent];
  if(status){
   label($('phase'),status);
   mark('direction_feedback',{revision,intent:d.intent});
  }
 }
 if(d.event==='generating'){
  if(d.role==='head'&&(d.cutscene||(d.continuous_audio&&d.segment_count>1))){
   if(cutscene)return;
   cutscene={revision,first:d.sequence,last:d.sequence-1,count:d.segment_count,directed:!!d.cutscene};
   lock(true);
  }
  if(cutscene&&d.sequence<=cutscene.last)return;
  rendering=true;
  if(!rolling()||d.role!=='head')cancelIdle('foreground');
 }
 if(d.event==='segment'){
  // A replayed approval must not clear the next segment's timeout.
  if(cutscene&&d.sequence<=cutscene.last)return;
  cancelIdle('foreground');receiveRole(d.character,d.role_name);
  d.continuousHead=continuousIdle&&d.final_segment&&!!d.shot_version;
  clearWait();mark('segment_received',{sequence:d.sequence,role:d.role,frames:d.frames});
  if(cutscene)queueCutscene(d);
  else player.enqueue(d).catch(report);
 }
 if(d.event==='generating'){
  const item={...d,adaptiveReserve:$('dbgReserve')?.checked===true,url:`/api/sessions/${sid}/segments/${d.sequence}.mp4?revision=${d.revision}`,duration:124/24};
  mark('media_prefetch',{sequence:d.sequence});player.prepareSegment(item)?.catch(e=>{mark('player_error',{sequence:d.sequence,message:e.message,stage:'prefetch'});report(e)});
 }
 if(d.event==='generating'&&d.role==='continuation')startWait();
 if(d.event==='reply_delta'){$('reply').textContent+=d.text;}
 if(d.event==='transcript'){$('transcript').textContent=d.text;}
 if(d.event==='error'){
  if(cutscene)stop().catch(report);
  else player.speechStream?.finish();
  clearWait();report(Error(d.message),d.stage);lock(false);mark('backend_failure',{stage:d.stage,reason:d.message})
 }
 if(d.event==='session_resumed'){mark('session_resumed',{session:sid});clearWait();lock(false);connection.noticePending=true;}
}
async function openEvents(){
 if(ended||!sid)return;
 if(events?.readyState===EventSource.OPEN)return;
 closeEvents();const session=sid,stream=new EventSource(`/api/sessions/${session}/events?after=${eventCursor}`);events=stream;
 await new Promise((resolve,reject)=>{
  const timer=setTimeout(()=>{stream.close();reject(Error('事件连接超时，正在自动恢复。'))},8000);
  stream.onopen=()=>{clearTimeout(timer);if(events!==stream)return;connection.update({events:'open',service:'up'});mark('sse_open',{session});resolve()};
  stream.onerror=()=>{clearTimeout(timer);if(events!==stream)return;bridgeMedia();failConnection('sse');reject(Error('事件连接中断，正在自动恢复。'))};
  stream.onmessage=e=>{if(events===stream)handleEvent(e,session)};
 });
}
async function attachCall(epoch){
 const id=rememberedSession()||remembered;
 let s;
 if(id){
  // A pagehide beacon may still be flushing the previous event log.
  for(let attempt=0;epoch===callEpoch;attempt++){
   try{s=await rawApi('/api/sessions/'+id+'/resume',{});break}
   catch(e){
    if([404,410].includes(e.status))break;
    if(e.status!==409||attempt>=5)throw e;
    await new Promise(resolve=>setTimeout(resolve,100*2**attempt));
   }
  }
 }
 if(epoch!==callEpoch){
  if(s)notifyClose(s.id,false,s.attachment);
  return;
 }
 if(!s)s=await rawApi('/api/sessions',{character,prompt:$('prompt').value});
 rememberSession(s.id);remembered=s.id;
 if(epoch!==callEpoch){notifyClose(s.id,false,s.attachment);return}
 attachment=s.attachment;eventCursor=s.cursor;
 redrawLabel(s.redraw_pending);
 label($('toolStatus'),'');
 adoptRevision(s.revision,'call_attach',{reset:true});syncLanguage(s);
 continuousIdle=idlePrefetch&&s.continuous_idle===true;
 $('prompt').value=appliedPrompt=s.prompt;
 restoreTurns(s.turns);
 showRole(s.preset,s.role_name);
 await player.setCharacter(s.preset,s.preview,s.shot_version,!!s.fields?.world,!!s.scene_shot);
 if(epoch!==callEpoch){notifyClose(s.id,false,s.attachment);return}
 sid=s.id;window.h3Perf?.({event:'revision',revision},sid);
 player.thinking=false;phase('listening');
 window.callUI.attachReanchor?.(s);
 window.callUI.engineWait?.(s.engine_loading);
 mark(id===sid?'session_resumed':'session_created',{session:sid});
}
async function ensure(invalid=null){
 if(ended)throw Error('通话已结束');
 const epoch=callEpoch;
 if(ensurePromise){await ensurePromise;if(!ended&&!sid)return ensure();return}
 ensurePromise=(async()=>{
  if(sid&&invalid!==sid){
   // Joining voice or getting an online event on a live stream needs no reattach.
   if(events?.readyState===EventSource.OPEN)return;
   try{
    const s=await readSnapshot(sid);
    if(epoch!==callEpoch||s.id!==sid||!adoptRevision(s.revision,'session_snapshot'))return;
    syncLanguage(s);
    // The stop request may have been lost. Only retry against the same
    // attachment and a snapshot that still owns the cancelled revision.
    if(cancelledScene===revision&&rejectedRevisions.has(revision)){
     const old=revision,token=attachment;
     const r=await rawApi('/api/sessions/'+s.id+'/cancel',{revision:old});
     if(epoch===callEpoch&&s.id===sid&&token===attachment&&revision===old){
      adoptRevision(r.revision,'cancel_recovered');
      if(!r.superseded)finishStop();
     }
    }
    return;
   }catch(e){if(![404,410].includes(e.status))throw e}
  }
  if(epoch!==callEpoch)return;
  if(sid){
   closeEvents();closeVoice();sid=null;window.h3Perf?.({event:'closed'},null);clearWait();lock(false);rejectedRevisions.clear();
   window.callUI.attachReanchor?.(null);
   player.releaseCurrent();connection.noticePending=true;
  }
  await attachCall(epoch);
 })();try{await ensurePromise}finally{ensurePromise=null}
}
async function recoverConnection(){
 const epoch=callEpoch;
 try{await initialize();if(epoch!==callEpoch)return;await ensure();if(epoch!==callEpoch||ended||!sid)return;connection.update({service:'up'});await openEvents();if(epoch!==callEpoch)return;if(active)await openVoice();else connection.update({voice:'off'});}
 catch(e){if(e.network)failConnection('http');throw e}
}
async function submit(text){if(!text?.trim())return;if(cutscene){rejectedRevisions.add(revision);finishStop()}const epoch=callEpoch;player.interrupted=null;const restarting=resumeCall();idleStock();idleInput(true);player.inputAt=mark('input_submit',{source:'typed'}).at_ms;await player.unlock();await restarting;await initialize();if(epoch!==callEpoch)return;if(!sid||connection.state.service!=='up')await ensure();await openEvents();if(epoch!==callEpoch||!sid)return;clearWait();player.queue=[];player.thinking=true;showTurn(text);lock(true);phase('thinking');const screen=startWait(true);
 try{const r=await api(`/api/sessions/${sid}/messages`,{text,screen,idle_anchor:player.current?.item.id,idle_fallback:player.current?.item.kind});
 if(epoch!==callEpoch)return;
 if(r.control==='hangup')return hangup('server');
 if(adoptRevision(r.revision,'http_ack')){
  syncLanguage(r);
  if(r.control==='playback')return finishStop();
 }
 if(waiting)waiting.revision=revision}catch(e){clearWait();lock(false);if(e.network)failConnection('http');throw e}}
function voiceMessage(e){
 let d;try{d=JSON.parse(e.data)}catch{return}
 if(d.control==='blocked'){
  if(d.epoch===voiceEpoch){voiceAck=d.epoch;node?.port.postMessage({enabled:!gateBlocked&&!micBlocked()&&!d.blocked,epoch:voiceEpoch});mark('microphone_gate_ack',{epoch:d.epoch,blocked:d.blocked})}return;
 }
 if(d.control==='ready')return;
 if(d.ignored&&d.phase==='listening'){
  clearWait();capturing=false;player.thinking=false;lock(false);
  phase('listening');mark('voice_ignored');return;
 }
 if(d.phase==='capturing'){idleStock();idleInput(true)}
 if(d.phase==='transcribing'){player.inputAt=mark('input_submit',{source:'microphone',at_ms:lastCaptureSound??performance.now(),method:'last voiced captured block; includes VAD and ASR wait'}).at_ms;mark('vad_end_received');if(lastCaptureSound!==null)mark('speech_end',{at_ms:lastCaptureSound,method:'last captured 100ms block RMS > 0.008 before server VAD end'});lock(true);startWait()}
 if(d.error){clearWait();report(Error(d.error));lock(false);syncBlocked(true);return}
 if(d.control==='playback'){
  if(adoptRevision(d.revision,'voice_ack'))finishStop();
  return;
 }
 if(d.phase)phase(d.phase);
 if(d.text){
  if(d.revision<revision)return;
  syncLanguage(d);
  const inProgress=d.revision===revision&&(rendering||player.buffering||
    player.current?.item.revision===revision&&player.state==='speech'||player.queue.length);
  showTurn(d.text);
  if(!inProgress){
   lock(true);adoptRevision(d.revision,'voice_ack');player.thinking=true;
   player.acknowledge();startWait();
  }

 }
}
async function openVoice(){
 if(!active||ws?.readyState===WebSocket.OPEN)return;
 closeVoice();connection.update({voice:'connecting'});const session=sid,socket=new WebSocket(`${location.protocol==='https:'?'wss':'ws'}://${location.host}/api/sessions/${session}/voice`);ws=socket;
 await new Promise((resolve,reject)=>{
  const timer=setTimeout(()=>{socket.close();reject(Error('麦克风连接超时，正在自动重连；文字对话可用。'))},8000);
  socket.onopen=()=>{clearTimeout(timer);if(ws!==socket)return;connection.update({voice:'open'});syncBlocked(true);mark('ws_open',{session});resolve()};
  socket.onmessage=e=>{if(ws===socket&&session===sid)voiceMessage(e)};
  socket.onerror=()=>{if(ws===socket)mark('ws_error',{session})};
  socket.onclose=e=>{
   clearTimeout(timer);if(ws!==socket)return;
   mark('ws_closed',{code:e.code,session});
   if(e.code===4000&&session===sid)serverClosed(e.reason);
   // The voice endpoint can detect a lost session before the old SSE stream closes.
   else if(active)failConnection(e.code===4404?'session':'voice');
   reject(Error('麦克风连接中断，正在自动重连；文字对话可用。'));
  };
 });
}
// Session type describes intent. Neither it nor the default sink identifies a physical speaker.
let playbackRequested=false,captureTicket=0,reopening=false,outputScan=0;
function outputTarget(){return player.directAudio?player.directVideo:player.audio}
function audioMark(reason,extra={}){
 let type,state;
 try{type=navigator.audioSession?.type;state=navigator.audioSession?.state}catch{}
 const target=outputTarget();
 mark('audio_session',{reason,type:type??'unavailable',state:state??'unknown',
  mic:mic?.getAudioTracks()[0]?.readyState??'off',input_state:ctx?.state,direct:player.directAudio,
  sink:!target?.setSinkId?'unavailable':target.sinkId?'selected':'default',...extra});
}
function isIOS(){return /iPad|iPhone|iPod/.test(navigator.userAgent)||(navigator.platform==='MacIntel'&&navigator.maxTouchPoints>1)}
function micReleaseEnabled(){try{return localStorage.getItem('h3.releaseMicPlayback')!=='off'}catch{return true}}
function setSession(type){
 // iOS 只有释放麦克风才能把音频类别切回 playback（系统媒体音量，可调到 0）；
 // 这里只切换类别，不写任何音量数值，播放完重开麦前会恢复 auto。
 // 非 iOS 不做任何事，避免影响 Android/桌面。
 if(!isIOS())return;
 try{
  if(!navigator.audioSession)return;
  navigator.audioSession.type=type;
  playbackRequested=type==='playback';
  audioMark('request',{requested:type});
 }catch(e){audioMark('request_failed',{requested:type,error:e.name})}
}
function showMic(){
 $('mute').setAttribute('aria-pressed',String(muted));
 label($('mute'),muted?'麦克风已关':!active?'麦克风未接入':reopening?'正在开麦':mic?'麦克风已开':'麦克风暂停');
}
function stopCapture(){
 ++captureTicket;reopening=false;
 source?.disconnect();source=null;
 mic?.getTracks().forEach(t=>{t.onended=null;t.stop()});mic=null;
}
async function openCapture(input,ticket=++captureTicket){
 // playback 覆盖下 getUserMedia 可能被 WebKit 拒绝，重开麦前先恢复 auto。
 if(playbackRequested)setSession('auto');
 audioMark('opening');
 let stream;
 try{
  stream=await navigator.mediaDevices.getUserMedia({audio:{echoCancellation:true,noiseSuppression:true,autoGainControl:true}});
 }catch(e){
  if(ticket!==captureTicket)return false;
  audioMark('open_failed',{error:e.name});throw deviceError(e);
 }
 if(ticket!==captureTicket||input!==ctx){stream.getTracks().forEach(t=>t.stop());return false}
 mic=stream;
 const track=stream.getAudioTracks()[0];
 if(!track||track.readyState!=='live')throw Error('麦克风已断开，请重新加入通话。');
 if(!active)observations.devices.push({kind:'microphone',permission:'granted',label:track.label,settings:track.getSettings()});
 track.onended=()=>{
  if(mic!==stream)return;
  audioMark('ended');releaseMic();report(Error('麦克风已断开，文字通话仍可继续；连接设备后点击加入通话。'));
 };
 source=input.createMediaStreamSource(stream);
 audioMark('opened');
 refreshOutputs();
 return true;
}
function syncCapture(){
 // Never touch the audio session or player volume. Keep the mic open so the OS
 // volume chosen by the user applies consistently across replies and idle.
 const playing=speechPending||player.state==='speech'||player.state==='buffering';
 // iOS：AI 播放期间必须释放麦克风，音频类别才能回到 playback（系统媒体音量，可静音、可调小）。
 const release=playing&&isIOS()&&micReleaseEnabled();
 if(release&&!playbackRequested)setSession('playback');
 if(muted||release){
  if(mic||reopening){stopCapture();audioMark(muted?'muted':'released');}
 }else if(!mic&&!reopening&&!locked&&!playing&&!document.hidden&&performance.now()>=echoUntil&&connection.state.voice==='open'){
  reopenCapture(ctx);
 }
 showMic();
}
async function reopenCapture(input){
 reopening=true;
 const ticket=++captureTicket;
 let timer;
 try{
  input.resume().catch(()=>{});
  if(!await openCapture(input,ticket)||ticket!==captureTicket)return;
  if(input.state!=='running'){
   await Promise.race([input.resume(),new Promise((resolve,reject)=>{timer=setTimeout(reject,3000)})]);
   if(ticket!==captureTicket)return;
  }
  source.connect(node);reopening=false;
  syncBlocked(true);
  player.resumeOutput?.();
 }catch(e){
  if(ticket!==captureTicket)return;
  releaseMic();report(Error('麦克风未能恢复，请点“加入通话”重试。文字对话仍可用。'));
 }finally{clearTimeout(timer)}
}
// Only list named, exposed outputs. Never infer a speaker from list order or override headphones.
async function refreshOutputs(){
 const target=outputTarget(),scan=++outputScan;
 if(!target?.setSinkId||!navigator.mediaDevices?.enumerateDevices)return;
 try{
  const devices=await navigator.mediaDevices.enumerateDevices();
  if(scan!==outputScan||!mic||target!==outputTarget())return;
  const outputs=devices.filter(d=>d.kind==='audiooutput'&&d.label&&d.deviceId&&d.deviceId!=='default');
  const select=$('audioOutput');
  select.replaceChildren(new Option('系统默认',''),...outputs.map(d=>new Option(d.label,d.deviceId)));
  if(target.sinkId&&!outputs.some(d=>d.deviceId===target.sinkId))select.add(new Option('已选设备暂不可用',target.sinkId));
  label(select.options[0],'系统默认');
  if(select.length>outputs.length+1)label(select.options[select.length-1],'已选设备暂不可用');
  select.value=target.sinkId||'';
  $('outputLabel').hidden=select.length<2;
  audioMark('outputs',{count:outputs.length});
 }catch(e){audioMark('outputs_failed',{error:e.name})}
}
navigator.mediaDevices?.addEventListener?.('devicechange',()=>{
 if(mic){audioMark('devicechange');refreshOutputs()}
});
$('audioOutput').onchange=async()=>{
 const target=outputTarget(),select=$('audioOutput'),epoch=callEpoch;
 if(!target?.setSinkId||!active)return;
 select.disabled=true;
 try{
  await target.setSinkId(select.value);
  if(epoch!==callEpoch)return;
  label($('audioNotice'),'');audioMark('output_selected');
 }catch(e){
  if(epoch!==callEpoch)return;
  label($('audioNotice'),'无法切换输出，请检查系统音频设置。');
  audioMark('output_failed',{error:e.name});
 }finally{
  select.disabled=false;select.value=target.sinkId||'';
 }
};

function deviceError(e){return Error(({NotAllowedError:'麦克风权限被拒绝，请在浏览器及系统设置中允许麦克风。',NotFoundError:'未找到麦克风，请连接录音设备。',NotReadableError:'麦克风被占用或系统无法读取，请检查设备。',OverconstrainedError:'录音设备不支持请求参数，请更换设备。'})[e.name]||'麦克风接入失败，请检查权限和设备；文字对话仍可使用。')}
async function releaseMic(){
 active=false;capturing=false;closeVoice();stopCapture();
 if(playbackRequested)setSession('auto');
 node?.disconnect();const closed=ctx?.close().catch(()=>{});ctx=null;node=null;
 $('audioOptions').hidden=true;label($('audioNotice'),'');
 connection.update({voice:'off',microphone:'off'});label($('mute'),'麦克风未接入');
 await closed;
}
async function join(){
 if(active||joining)return;const epoch=callEpoch;const restarting=resumeCall();joining=true;connection.update({microphone:'requesting'});
 // Renew immediately, before health checks and the microphone permission prompt.
 notifyIdle(false,null,false);
 try{
  player.unlock();
  const InputAudioContext=window.AudioContext||window.webkitAudioContext;
  if(!InputAudioContext)throw Error('当前浏览器不支持麦克风音频处理，请使用文字对话。');
  ctx=new InputAudioContext();ctx.resume().catch(()=>{});
  await restarting;await initialize();if(epoch!==callEpoch)return;await ensure();const health=await api('/api/health',undefined,'GET');if(epoch!==callEpoch)return;if(!health.microphone_enabled)throw Error('麦克风未启用，请先使用文字对话。');
  if(!window.isSecureContext||!navigator.mediaDevices?.getUserMedia)throw Error('当前连接无法访问麦克风，请使用安全连接；文字对话仍可使用。');
  const input=ctx;
  if(!await openCapture(input)||input!==ctx)return;
  if(input.state!=='running')await input.resume();
  if(input!==ctx)return;
  if(!input.audioWorklet||!window.AudioWorkletNode)throw Error('当前浏览器不支持语音采集模块，请使用文字对话。');
  await input.audioWorklet.addModule('/static/pcm-worklet.js?v=20261212d');
  if(input!==ctx)return;
  node=new AudioWorkletNode(input,'pcm');
  node.port.onmessage=e=>{
   if(epoch!==callEpoch)return;
   const d=e.data;if(d?.type==='level'){if(!micBlocked()&&d.epoch===voiceEpoch&&d.rms>.008){lastCaptureSound=performance.now();if(!rolling())idleInput()}return}
   if(d?.type!=='pcm')return;
   if(ws?.readyState!==WebSocket.OPEN||micBlocked()||gateBlocked||voiceAck!==voiceEpoch||d.epoch!==voiceEpoch){voiceStats.discarded++;return}
   const packet=new Uint8Array(d.buffer.byteLength+4);new DataView(packet.buffer).setUint32(0,voiceEpoch,true);packet.set(new Uint8Array(d.buffer),4);ws.send(packet);voiceStats.sent++;
  };
  if(epoch!==callEpoch)return;
  source.connect(node);node.connect(ctx.destination);active=true;$('audioOptions').hidden=false;
  connection.update({microphone:'ready'});
  const connected=await connection.connect();if(epoch!==callEpoch||!active)return;if(!connected)report(Error('麦克风连接未完成，正在自动重连；文字对话仍可使用。'));else{label($('error'),'');label($('joinHint'),'麦克风已接入，也可继续使用文字对话。')}
  phase('listening');
 }catch(e){if(epoch!==callEpoch)return;await releaseMic();connection.update({microphone:'failed'});label($('joinHint'),chineseError(e)+' 文字对话仍可使用。','Mic unavailable. You can still type.','マイクなしで文字入力できます。','마이크 없이 채팅할 수 있습니다.');report(e)}
 finally{joining=false;connection.update({})}
}
let stoppedRevision=-1;
function finishStop(){
 if(stoppedRevision===revision)return;
 stoppedRevision=revision;
 cancelIdle('stop',true);capturing=false;clearWait();clearGrace();turnToken++;
 if(cutscene){cancelledScene=revision;discardCutscene()}
 else player.stopPlayback();
 player.drained=true;lock(false);phase('listening');
}
async function stop(){
 const session=sid,old=revision;
 if(session)rejectedRevisions.add(old);
 finishStop();
 if(session)try{
  const r=await api(`/api/sessions/${session}/cancel`,{revision:old});
  if(sid===session&&revision===old)adoptRevision(r.revision,'http_ack');
 }catch(e){report(e)}
}
function notifyClose(id,leaving=false,token=attachment){
 const url='/api/sessions/'+id,query='?attachment='+encodeURIComponent(token);
 if(leaving&&navigator.sendBeacon?.(url+'/hangup'+query))return;
 return fetch(url+query,{method:'DELETE',keepalive:true}).then(r=>{
  if(!r.ok)throw Error('挂断请求失败');
 }).catch(()=>navigator.sendBeacon?.(url+'/hangup'+query));
}
async function hangup(reason='manual'){
 const old=sid;
 resumeOnReturn=reason==='timeout'&&document.hidden;
 cutscene=null;cancelledScene=null;clearGrace();ended=true;callEpoch++;sid=null;
 window.h3Perf?.({event:'closed'},null);
 window.callUI.attachReanchor?.(null);
 window.callUI.engineWait?.(null);
 cancelIdle('hangup');
 redrawLabel();label($('toolStatus'),'');
 connection.stop();closeEvents();clearWait();clearTimeout(gateTimer);
 const notification=old&&['manual','pagehide'].includes(reason)?notifyClose(old,reason==='pagehide'):null;
 const cleanup=releaseMic();
 if(recording){
  recording=false;label($('record'),'录制画面');
  player.stopRecording('call-'+Date.now()).catch(report);
 }
 player.hangup();lock(false);speechPending=false;
 mediaTelemetry.length=0;rejectedRevisions.clear();
 eventCursor=0;attachment=null;
 connection.update({status:'closed',events:'closed',voice:'off',service:'unknown'});
 label($('phase'),reason==='server'?'通话已结束':'已挂断');
 label($('joinHint'),'重新加入通话或发送文字即可继续。');
 label($('error'),'');
 mark('hangup',{reason});
 await Promise.all([notification,cleanup]);
}
function resumeCall(){
 if(!ended)return;
 ended=false;resumeOnReturn=false;idleSilence=performance.now();idleEgg=false;
 player.resumeCall();phase('listening');
 return connection.connect();
}
// Polling only reconciles playback. Do not feed a stale/missing snapshot into
// api()'s command replay or tear down healthy SSE and voice transports.
let pollBusy=false;setInterval(async()=>{
 if(!sid||pollBusy||connection.state.status!=='online'||connection.running)return;pollBusy=true;
 const session=sid,token=attachment,stream=events;
 const current=()=>!ended&&sid===session&&attachment===token&&events===stream&&connection.state.status==='online';
 try{
  const snapshot=await readSnapshot(session);
  if(!current()||snapshot.id!==session)return;
  window.callUI.engineWait?.(snapshot.engine_loading);
  window.callUI.restartAvailability?.(snapshot.restart_blocked);
  if(snapshot.revision>=revision){syncLanguage(snapshot);receiveRole(snapshot.character,snapshot.role_name)}
  if(snapshot.revision!==revision){
   if(snapshot.revision>revision)adoptRevision(snapshot.revision,'poll');
   return;
  }
  player.drained=snapshot.drained;
  if(!waiting&&snapshot.drained&&!snapshot.pending&&!player.queue.length&&!player.buffering&&player.state!=='speech'){
   lock(false);player.thinking=false;phase('listening');
  }
 }
 catch(e){if(current())mark('snapshot_failed',{status:e.status||0,stream:stream?.readyState})}
 finally{pollBusy=false}
},3000);
$('language').onchange=async e=>{
 const command=e.target.selectedOptions[0].dataset.command;
 try{await submit(command)}catch(error){report(error)}
 finally{e.target.value=window.callUI.code}
};
$('joinForm').onsubmit=e=>{e.preventDefault();join().catch(report)};
$('chat').onsubmit=async e=>{e.preventDefault();try{await submit($('input').value);$('input').value=''}catch(e){if(e.network)failConnection('http');report(e)}};
$('redraw').onclick=async()=>{
 if(!sid||ended||redrawBusy||redrawQueued)return;
 const session=sid,token=attachment;
 redrawBusy=true;$('redraw').disabled=true;
 cancelIdle('redraw');
 try{
  const result=await rawApi('/api/sessions/'+session+'/redraw?attachment='+encodeURIComponent(token),{});
  if(session!==sid||token!==attachment)return;
  redrawLabel(result.queued);
  if(result.queued){
   idleRetryAt=0;
   label($('toolStatus'),'下一段续接时重绘。','Redrawing the next continuation.','次の続きで再描画します。','다음 구간을 다시 그립니다.');
  }else label($('toolStatus'),'当前生成配置不支持重绘。','Redraw unavailable for this configuration.','現在の設定では再描画できません。','현재 설정에서 다시 그릴 수 없습니다.');
 }catch(e){if(session===sid&&token===attachment)report(e)}
 finally{
  redrawBusy=false;
  $('redraw').disabled=redrawQueued||ended||!sid||connection.state.status!=='online';
 }
};
$('stop').onclick=()=>stop().catch(report);$('hangup').onclick=()=>hangup().catch(report);
$('mute').onclick=()=>{muted=!muted;syncBlocked();if(!active)showMic()};
async function settings(){
 changingSettings++;
 cancelIdle('settings',true);
 try{await applySettings()}finally{changingSettings--}
}
let appliedPrompt='';
async function applySettings(){
 await resumeCall();await ensure();if(ended||!sid)return;
 const old=appliedPrompt;
 const r=await api(`/api/sessions/${sid}/settings`,{prompt:$('prompt').value});
 adoptRevision(r.revision,'http_ack');

 appliedPrompt=$('prompt').value;
 label($('before'),old||'默认人设',old||'Default persona',old||undefined,old||undefined);
 label($('after'),appliedPrompt||'默认人设',appliedPrompt||'Default persona',appliedPrompt||undefined,appliedPrompt||undefined);
 label($('change-state'),'已应用到下一段');
}
$('apply').onclick=()=>settings().catch(report);
$('record').onclick=async()=>{try{if(!recording){await player.startRecording();recording=true;label($('record'),'停止并保存录制')}else{const r=await player.stopRecording('call-'+Date.now());recording=false;label($('record'),'录制画面');label($('recordStatus'),'已保存 '+r.duration_s.toFixed(1)+' 秒','Saved '+r.duration_s.toFixed(1)+' s',r.duration_s.toFixed(1)+' 秒を保存しました',r.duration_s.toFixed(1)+'초 저장됨')}}catch(e){report(e)}};
document.addEventListener('visibilitychange',()=>{
 if(document.hidden)cancelIdle('hidden',true);
 else if(ended&&resumeOnReturn)resumeCall();
 else if(active)syncBlocked();
});
window.addEventListener('offline',()=>{cancelIdle('offline',true);bridgeMedia();failConnection('http')});window.addEventListener('online',()=>{if(!ended)connection.connect()});
window.addEventListener('pagehide',()=>hangup('pagehide'));
window.addEventListener('pageshow',e=>{if(e.persisted&&ended)resumeCall()});
async function initialize(){
 if(initialized)return;if(initPromise)return initPromise;
 initPromise=(async()=>{
  characters=await rawApi('/api/characters',undefined,'GET');const assets=await rawApi('/api/assets',undefined,'GET');
  await player.setup(characters,assets);
  label($('joinHint'),'加入通话后可使用麦克风，也可直接在下方输入文字。');initialized=true;
 })();try{await initPromise}finally{initPromise=null}
}
// Buffer two continuous children and reserve a third slot for render. A slot stays
// occupied through POST, preload and play(), until clip_start confirms it.
const idlePool=[];
const idleBeats=['breathe','glance','hum','collar','hair','stretch','cup','smile'];
let idleEpoch=0,idleIndex=0,idleSilence=performance.now(),idleEgg=false;
let changingSettings=0,idleRetryAt=0,idleInputAt=-Infinity;

function notifyIdle(interrupt,anchor,background=!interrupt){
 if(ended||!sid)return;
 return fetch(`/api/sessions/${sid}/idle/activity`,{method:'POST',keepalive:interrupt,
  headers:{'Content-Type':'application/json','X-H3-Background':background?'1':'0'},
  body:JSON.stringify({interrupt,revision,anchor:anchor||player.current?.item.id,fallback:player.current?.item.kind,
   remaining:rolling()&&!player.current.breath?player.current.item.duration-player.mediaTime(player.current):null})}).catch(()=>{});
}
function cancelIdle(reason,yieldServer=false){
 idleEpoch++;idleProbeParent=null;
 const pending=idlePool.splice(0);
 // A published head may arrive before the committed child starts.
 if(reason!=='foreground'||!(player.dynamicIdle?.waitBridge||player.startingIdle?.waitBridge))
  player.interruptIdle(reason==='input'||reason==='settings');
 for(const ticket of pending){
  if(reason==='foreground'&&ticket.item?.waitBridge)continue;
  ticket.controller.abort();
  if(ticket.item)player.discardIdle(ticket.item);
 }
 if(pending.length)mark('idle_discarded',{reason,count:pending.length});
 // Aborting fetch alone cannot stop a server job. The existing activity
 // endpoint checks revision and bumps the server epoch for interruptions.
 if(yieldServer&&pending.some(t=>t.requesting))notifyIdle(true,null,true);
}
function idleInput(force=false){
 // Level samples must not refresh last_seen or defer every prefetch.
 // Confirmed VAD onset and the input field still signal real activity.
 const now=performance.now(),keep=rolling();
 const notify=force||now-idleInputAt>=300||(!keep&&idlePool.length>0);
 if(!keep){cancelIdle('input');idleRetryAt=now+300}
 idleSilence=now;idleEgg=false;
 if(notify){idleInputAt=now;notifyIdle(!keep,null,false)}
}
function idleAllowed(){
 const current=player.current?.item;
 if(redrawBusy||ended||!current||!sid||changingSettings||connection.stopped||player.disconnected||player.buffering||player.queue.length||
    connection.state.status!=='online'||document.hidden||navigator.onLine===false)return false;
 if(rolling())return true;
 if(capturing||waiting||player.listen||$('input').value.trim())return false;
 const finalSpeech=current.shot_version&&player.state==='speech'&&current.final_segment&&current.revision===revision;
 return finalSpeech||(!locked&&!player.thinking&&player.state!=='speech');
}
function validTicket(t){
 const index=idlePool.indexOf(t);
 return index>=0&&t.epoch===idleEpoch&&t.session===sid&&t.rev===revision&&t.rev===player.revision&&
  t.cid===player.character&&t.version===player.current?.item.shot_version&&
  t.parent===(index===0?player.lastEndpoint:idlePool[index-1]?.item?.id)&&idleAllowed();
}
function validChild(t,item,parent){
 return item?.kind==='h3idle'&&!!item.id&&!!item.url&&item.id!==parent&&item.id!==player.lastEndpoint&&
  item.parent===parent&&item.character===t.cid&&
  !idlePool.some(other=>other!==t&&other.item?.id===item.id)&&
  (!t.version||(item.version===t.version&&item.audible===false&&item.session===t.session));
}
function dropIdle(t,reason){
 const index=idlePool.indexOf(t);
 if(index<0)return;
 idleRetryAt=performance.now()+250;
 if(index===0)cancelIdle(reason,true);
 else{
  for(const child of idlePool.splice(index)){
   child.controller.abort();
   if(child.item)player.discardIdle(child.item);
  }
  mark('idle_discarded',{reason,parent:t.parent});
 }
}
async function postIdle(t,body){
 t.requesting=true;
 try{
  const r=await fetch(`/api/sessions/${t.session}/idle/next`,{method:'POST',
   headers:{'Content-Type':'application/json','X-H3-Background':'1'},body:JSON.stringify(body),signal:t.controller.signal});
  if(r.status===410)return null; // Background prefetch never owns call lifetime.
  if(r.status===204)return null;
  if(!r.ok)throw Error('待机片段暂未准备好');
  return await r.json();
 }finally{t.requesting=false}
}
let idleProbeParent=null;
function idleStock(){
 const ids=[];let buffered=0;
 for(const t of idlePool){
  if(!t.item?.continuous||!validTicket(t)||!validChild(t,t.item,t.parent))break;
  ids.push(t.item.id);
  if(player.pool.get(t.item.url)?.video.readyState>=3)buffered++;
 }
 mark('idle_stock',{parent:player.lastEndpoint,ids,ready:ids.length,buffered});
}
async function requestIdle(parent,version,fallback){
 const cacheOnly=!!(capturing||waiting||player.listen||rendering);
 if(cacheOnly&&(!rolling()||idleProbeParent===parent))return;
 idleProbeParent=cacheOnly?parent:null;
 const egg=!version&&!idleEgg&&performance.now()-idleSilence>=30000;
 const beat=version?'breathe':egg?'egg':idleBeats[idleIndex%idleBeats.length];
 const t={parent,version,egg,session:sid,rev:revision,cid:player.character,epoch:idleEpoch,
  controller:new AbortController()};
 idlePool.push(t);
 mark('idle_request',{parent,version,lookahead:idlePool.length>1,depth:idlePool.length,cacheOnly});
 try{
  const current=player.current,v=current.entry.video;
  const remaining=current.held||current.breath?0:Math.max(0,(current.item.duration||0)-player.mediaTime(current));
  const lead=remaining+idlePool.slice(0,-1).reduce((sum,x)=>sum+x.item.duration,0);
  const item=await postIdle(t,{beat,parent,version,fallback,continuous:rolling(),lead,cache_only:cacheOnly});
  if(!item&&cacheOnly&&idlePool.at(-1)===t){
   idlePool.pop();
   mark('idle_cache_miss',{parent});
   return;
  }
  if(!item)return dropIdle(t,'deferred');
  if(!validTicket(t)||!validChild(t,item,parent))return dropIdle(t,'chain');
  onIdleJSON(t,item);
 }catch(e){
  if(t.controller.signal.aborted)return;
  mark('idle_fallback',{message:e.message});
  dropIdle(t,'request_error');
 }
}
function onIdleJSON(t,item){
 if(t.version){item.shot_version=t.version;item.continuous=rolling();item.world_shot=!!item.director_prompt?.state?.world}
 t.item=item;
 mark('idle_json',{id:item.id,parent:t.parent});
 prefetchIdle();
}
async function pumpPlayback(t){
 if(t.loading||!validTicket(t)||t!==idlePool[0])return;
 t.loading=true;
 const item=t.item;
 try{
  if(t.egg){
   // Legacy opening beat pair, outside the versioned lookahead path.
   const follow=await postIdle(t,{beat:'breathe',parent:item.id});
   if(!validTicket(t)||!validChild(t,follow,item.id))return dropIdle(t,'egg');
   item.afterIdle=follow;
   await player.preload(follow);
   if(!validTicket(t))return dropIdle(t,'egg');
  }
  await player.preload(item);
  if(!validTicket(t)||t!==idlePool[0]||item.parent!==player.lastEndpoint)return dropIdle(t,'stale');
  player.dynamicIdle=item;
  if(t.egg){idleEgg=true;idleIndex=0}else if(!t.version)idleIndex++;
  mark('idle_ready',{id:item.id,parent:t.parent,beat:item.beat});
 }catch(e){
  if(t.controller.signal.aborted)return;
  mark('idle_fallback',{message:e.message});
  dropIdle(t,'preload_error');
 }
}
function prefetchIdle(){
 const head=idlePool[0];
 if(head&&!validTicket(head))return cancelIdle('stale',true);
 if(!idleAllowed()||player.switching)return;
 const current=player.current.item,version=current.shot_version;
 if(!head){
  if(player.dynamicIdle||performance.now()<idleRetryAt)return;
  if(!version&&(current.kind==='h3idle'||performance.now()-idleSilence<10000))return;
  return requestIdle(player.lastEndpoint,version,current.kind);
 }
 if(!head.item)return;
 // Start the direct MP4 first, without waiting for its Blob or playback.
 pumpPlayback(head);
 // A cache hit can arrive even before the final speech frame reaches canvas.
 if(player.state==='speech'&&!player.current.firstFrame)return;
 const second=idlePool[1];
 if(second?.item?.continuous&&!second.preloaded&&validTicket(second)){
  second.preloaded=true;
  player.preload(second.item).catch(()=>dropIdle(second,'preload_error'));
 }
 const last=idlePool.at(-1);
 if(idlePrefetch&&version&&idlePool.length<(rolling()?3:2)&&performance.now()>=idleRetryAt&&
    last.item?.audible===false&&validTicket(last)){
  requestIdle(last.item.id,version,last.item.kind);
 }
}
setInterval(prefetchIdle,250);
$('input').addEventListener('input',()=>idleInput());
connection.connect();
