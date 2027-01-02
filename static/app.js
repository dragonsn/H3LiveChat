import {installActivity,resetLabels} from '/static/activity-hud.js?v=09113';
const activity=installActivity();
import {installReview} from '/static/director-edit.js?v=20270101-anytime';
let review;
import {installFullscreen,redrawDisplayed} from '/static/fullscreen.js?v=20270101-anytime';
import {installLibrary} from '/static/library.js?v=20270101-continuous';
import {installPortraitTone} from '/static/portrait-tone.js?v=20261228-portrait';
import {CharacterPlayer} from './player.js?v=20270101-live5';
import {GameVoice,installPerformanceMode} from '/static/performance.js?v=20261228-tail';
import {PlaybackClockSender} from '/static/playback-clock.js?v=20270101-playback';
import {installCast} from '/static/director-cast.js?v=20270101-playback';
import {installProduction} from '/static/production.js?v=0910';
let previewPlaying=false;
import {ConnectionState,SessionEvents} from './connection.js?v=20270101-playback';
const {label,translate,setLanguage}=window.callUI;
const $=id=>document.getElementById(id);
const idlePrefetch=new URLSearchParams(location.search).get('idlePrefetch')==='1';
// Keep only verified silent continuations of the visible shot during input.
let continuousIdle=false,rendering=false;
let cutscene=null, cancelledScene=null;
// A cutscene is scoped to one revision, including the time after release.
// Use approved server publication times, not the burst of events on reconnect.
function queueCutscene(clip){
 const plan=cutscene;
 if(!plan||clip.revision!==plan.revision)return;
 if(clip.sequence<=plan.last)return;
 if(clip.sequence!==plan.last+1||clip.segment_index!==plan.ready+1){
  mark('event_dropped',{reason:'cutscene_gap',sequence:clip.sequence});
  stop().catch(report);
  report(Error('过场片段不完整，请重新发起。'));
  return;
 }
 plan.last=clip.sequence;
 plan.ready++;
 if(plan.released){player.enqueue(clip).catch(report);return}
 plan.pending.push(clip);
 const n=plan.ready, count=clip.segment_count;
 plan.released=true;
 mark('cutscene_release',{revision:plan.revision,approved:n,count});
 for(const item of plan.pending.splice(0))player.enqueue(item).catch(report);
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
 if(player.directorMode||player.commandHold)return;
 const item=player.current?.item;
 if(!item?.world_shot&&!(continuousIdle&&item?.scene_shot))return;
 if(item.kind==='tail-breathe'&&item.url)return 'preview';
 return item.id||player.lastEndpoint||undefined;
}
function rolling(){
 if(player.directorMode||player.commandHold)return false;
 const m=player.current?.item;
 return !!(continuousIdle&&m?.shot_version&&
  (m.kind==='h3idle'&&m.audible===false||m.kind==='tail-breathe'||m.final_segment));
}
const phases={listening:'对方正在听',capturing:'对方正在听',transcribing:'正在识别…',thinking:'对方正在想',buffering:'正在准备回应…',speaking:'对方正在说',error:'本轮未完成，可以继续说话'};
let library=null,changingLibrary=false;
let sessionKey='h3-text-session';
function rememberedSession(){
 // Keep earlier preset-based calls archived under their original keys.
 for(const [store,key] of [['localStorage',sessionKey],['sessionStorage',sessionKey]]){
  try{const id=window[store].getItem(key);if(/^[a-f0-9]{12}$/.test(id))return id}catch{}
 }
 return null;
}
function rememberSession(id){
 try{localStorage.setItem(sessionKey,id)}catch{}
 try{sessionStorage.setItem(sessionKey,id)}catch{}
}
let remembered=rememberedSession(),attachment=null;
let sid=null,ws,mic,ctx,node,source,muted=false,locked=false,revision=0,characters=[],recording=false,active=false,capturing=false;
let ended=false,callEpoch=0,resumeOnReturn=false;
let pickEpoch=0;
let ensurePromise,initPromise,initialized=false,lastCaptureSound=null,waiting=null,timer12,timerDeadline,turnToken=0,joining=false;
const gameVoice=new GameVoice();
let voiceEpoch=0,voiceAck=-1,gateBlocked=true,gateTimer,speechPending=false,echoUntil=0;
const voiceStats={sent:0,discarded:0};
const observations={devices:[],errors:[],states:[],marks:[]};window.callDiagnostics=observations;
const mediaTelemetry=[];let telemetryBusy=false;
const rejectedRevisions=new Set();
function mark(name,data={}){const d={...data,name,at_ms:data.at_ms??performance.now(),at_iso:new Date(performance.timeOrigin+(data.at_ms??performance.now())).toISOString()};if(name==='media')d.media_event=data.name;observations.marks.push(d);performance.mark(name,{detail:d});if(['app_build','world_wait_loop','idle_rewind','idle_stock','idle_cache_miss','world_wait_child','cutscene_release','audio_session','input_submit','snapshot_failed','sse_repair','media_grace','played_retry','connection_retry','connection_restored','media','clip_start','speech_end','preparing','buffer_slow','first_frame','first_sound','player_error','enqueue_received','enqueue_dropped','event_received','event_dropped','player_revision','speech_download','speech_reserve','speech_fetch_failed','speech_retry','speech_resume','stream_fallback','stream_repair','speech_route','speech_interrupted','speech_resumed','speech_cancelled','play_deferred','play_abandoned','revision_sync'].includes(name)){mediaTelemetry.push(d);if(mediaTelemetry.length>200)mediaTelemetry.shift()}return d}
// Diagnostic delivery cannot change the call's connection state or block media.
setInterval(async()=>{if(ended||!sid||telemetryBusy||!mediaTelemetry.length)return;telemetryBusy=true;const batch=mediaTelemetry.splice(0,40),controller=new AbortController(),timer=setTimeout(()=>controller.abort(),4000);try{const r=await fetch(`/api/sessions/${sid}/telemetry`,{method:'POST',priority:'low',headers:{'Content-Type':'application/json','X-H3-Background':'1'},body:JSON.stringify({type:'playback',build:CharacterPlayer.build,items:batch}),signal:controller.signal});if(!r.ok)throw Error('telemetry')}catch{mediaTelemetry.unshift(...batch);mediaTelemetry.splice(200)}finally{clearTimeout(timer);telemetryBusy=false}},2000);
const noticeBar=document.createElement('aside');noticeBar.id='connectionNotice';noticeBar.append($('error'));document.querySelector('main').prepend(noticeBar);$('error').setAttribute('role','status');
function chineseError(e){
 const m=e?.message||String(e);
 if(e?.name==='AbortError'||e?.name==='TimeoutError'||/abort|fetch|network|connection|load failed/i.test(m))return '连接暂时中断，正在自动恢复；文字已保留。';
 return /[\u3400-\u9fff]/.test(m)&&!/[a-z]{3}/i.test(m)?m:'本轮暂时未完成，可以继续输入文字或稍后再试。';
}
function report(e,stage){if(ended)return;const message=chineseError(e);observations.errors.push({at:Date.now(),message,detail:e?.message});window.callUI.errorLabel($('error'),message);mark('notice',{message});if(stage==='reply')dismissNotice()}
function phase(p){if(p==='capturing')capturing=true;else if(['transcribing','thinking','speaking','error'].includes(p)||!active)capturing=false;if(p==='listening'&&capturing)return;player.setListening(p==='capturing');label($('phase'),phases[p]||'正在连接…');observations.states.push({at:Date.now(),phase:p});$('stop').disabled=!locked&&player.state!=='speech'}
let enrollingOwner=false;
window.callUI.ownerCapture=value=>{
 enrollingOwner=value;
 syncBlocked();
 return value && mic?.active ? mic.clone() : null;
};
function micBlocked(){
 const quiet=locked||speechPending||player.state==='speech'||performance.now()<echoUntil;
 return !!player.pickEvents||enrollingOwner||previewPlaying||review?.reviewing||player.recordBoundary||
  (changingLibrary&&!capturing)||!active||!mic||reopening||muted||connection.state.voice!=='open'||
  (gameVoice.enabled?!!player.rolePending:quiet);
}
function syncBlocked(force=false){
 if(active)syncCapture();
 const value=micBlocked();
 if(!force&&value===gateBlocked&&ws?.lastBlocked===value){
  if(!value)gameVoice.observe(ws,voiceEpoch,player.current,cutscene);
  return;
 }
 gameVoice.reset();
 gateBlocked=value;voiceEpoch++;voiceAck=-1;lastCaptureSound=null;
 node?.port.postMessage({enabled:false,epoch:voiceEpoch});
 if(ws?.readyState===WebSocket.OPEN){
  ws.lastBlocked=value;
  const reason=muted?'muted':speechPending||player.state==='speech'?'playback':'waiting';
  ws.send(JSON.stringify({blocked:value,epoch:voiceEpoch,screen:screenEndpoint(),reason,
   ...(gameVoice.enabled?{game:true,attachment}:{})}));
  if(!value)gameVoice.observe(ws,voiceEpoch,player.current,cutscene);
 }
 mark('microphone_gate',{blocked:value,epoch:voiceEpoch,sent:voiceStats.sent});
}
function lock(value){locked=value;syncBlocked();$('stop').disabled=!value&&!cutscene&&player.state!=='speech'}
const playbackClock=new PlaybackClockSender(()=>({sid,attachment,revision}));
const player=new CharacterPlayer($('scene'),(type,d)=>{
 if(type==='playhead'){if(!ended)playbackClock.push(d);return;}
 if(ended)return;
 if(['boundary','clip_start','first_frame','first_sound','buffered','heartbeat','world_wait_loop','idle_rewind','idle_stock','idle_cache_miss','player_error','media','speech_end','buffer_slow','preparing','audio_route','enqueue_received','enqueue_dropped','player_revision','speech_download','speech_reserve','speech_fetch_failed','speech_retry','speech_resume','stream_fallback','stream_repair','speech_route','speech_interrupted','speech_resumed','speech_cancelled','play_deferred','play_abandoned','revision_sync','recording_start','held_visual_fallback'].includes(type))mark(type,d);

 if(type==='preparing'){phase('buffering');lock(true);label($('phase'),'正在缓冲画面…','Buffering video…','映像をバッファ中…','영상 버퍼링 중…')}
 if(type==='speech_download'&&d.stream)player.portraitTone?.prepare(player.queue.find(q=>q.sequence===d.sequence));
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
 if(type==='buffer_slow'&&d.sequence)label($('phase'),'正在等待媒体数据…','Waiting for media…','映像データを待機中…','미디어 대기 중…');
 if(type==='media'&&d.name==='waiting'&&d.sequence&&player.buffering?.item.sequence===d.sequence)
  label($('phase'),'正在缓冲画面…','Buffering video…','映像をバッファ中…','영상 버퍼링 중…');
 if(type==='speech_gate'){if(speechPending&&!d.blocked){echoUntil=performance.now()+350;clearTimeout(gateTimer);gateTimer=setTimeout(()=>syncBlocked(),360)}speechPending=d.blocked;syncBlocked()}
 if(type==='clip_start'){
  if(player.directorMode&&d.kind==='speech'&&player.current?.item.role==='head'&&
     (player.current.item.take_seconds||player.current.item.director_preview)&&
     !review?.reviewing&&!document.querySelector('dialog[open]')&&!$('input').value.trim()){
   const stage=$('scene').getBoundingClientRect();
   // Bring a partially visible performance back into view after sending below the stage.
   if(stage.top<0&&stage.bottom>0)$('scene').scrollIntoView({block:'center'});
  }
  if(d.kind==='speech')audioMark('speech',{sequence:d.sequence});
  if(d.id||['breathe','listen'].includes(d.motion))notifyIdle(false,d.id);
  if(d.id||d.kind==='speech'){
   if(idlePool[0]?.item===player.current.item)idlePool.shift();
   else if(idlePool.length)cancelIdle('endpoint');
   queueMicrotask(prefetchIdle);
  }
  if(d.kind!=='speech'&&gateBlocked){echoUntil=performance.now()+350;clearTimeout(gateTimer);gateTimer=setTimeout(()=>syncBlocked(),360)}
  syncBlocked();if(d.kind==='speech'){
   api(`/api/sessions/${sid}/played/${d.sequence}`,{}).catch(report);phase('speaking');
   if(player.performanceMode==='game'&&!d.audible)label($('phase'),'正在播放游戏','Playing game','ゲーム再生中','게임 재생 중');
  }
 }
 if(type==='player_error'){
  player.clearOpeningWait();
  if(cutscene&&d.sequence&&d.revision===revision)stop().catch(report);
  if(player.startingIdle)cancelIdle('play_error',true);
  if(d.sequence&&d.revision===revision&&!player.queue.length){clearWait();lock(false);phase('listening')}
  report(Error(d.message));
 }
 if(gameVoice.enabled&&(type==='heartbeat'||type==='speech_download'&&d.stream))queueMicrotask(()=>syncBlocked());
 if(type==='heartbeat')label($('networkPath'),'本机 H3 · 缓冲 '+d.buffer_s.toFixed(1)+' 秒','Local H3 · buffer '+d.buffer_s.toFixed(1)+' s','ローカル H3 · バッファ '+d.buffer_s.toFixed(1)+' 秒','로컬 H3 · 버퍼 '+d.buffer_s.toFixed(1)+'초');
});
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
 const reconnecting=serviceDown||(s.status==='recovering'&&s.events==='closed');
 const networkMessage='连接暂时中断，正在自动恢复；文字已保留。';
 if(s.status!=='online'&&idlePool.length)cancelIdle('disconnect',true);
 if(!serviceDown&&s.events==='open')clearGrace();
 if(!grace&&!!player.disconnected!==serviceDown)player.setDisconnected(serviceDown);
 if(player.interrupted||cutscene)$('stop').disabled=false;
 label($('connection'),ended?'已挂断':reconnecting?'正在自动重连':s.microphone==='requesting'?'正在接入麦克风':active?(s.voice==='open'?'麦克风已开':'文字可用 · 麦克风重连中'):'文字对话');
 $('join').disabled=joining||active;
 label($('join'),joining?'正在接入…':active?(s.voice==='open'?'已加入通话':'麦克风重连中'):'加入通话');
 if(notice){label($('error'),notice);mark('notice',{message:notice});dismissNotice()}
 else if(serviceDown)label($('error'),networkMessage);
 else if($('error').textContent===translate(networkMessage))label($('error'),'');
 syncBlocked();
}});

window.h3={get language(){return window.callUI.code},idlePrefetch,build:CharacterPlayer.build,player,get session(){return sid},get active(){return active},get connection(){return {...connection.state}},get voiceStats(){return {...voiceStats}},submit};
window.installLiveDLSS?.(player,()=>({sid,attachment,revision}));
installPortraitTone(player,()=>({sid,attachment}));
mark('app_build',{build:window.h3.build,direct_audio:player.directAudio,endpoint:CharacterPlayer.endpoint});
const audioPlatform=/Android/.test(navigator.userAgent)?'android':
 /iPad|iPhone|iPod/.test(navigator.userAgent)||(navigator.platform==='MacIntel'&&navigator.maxTouchPoints>1)?'ios':'other';
// Native iOS playback still shares the audio session with a live mic.
// Use the existing release/reopen path by default and allow opting out.
// Keep the mic open for the whole call by default so iOS shows the microphone banner only once. Tick this option only if playback is too quiet.
audioMark('load',{platform:audioPlatform});
// All server revisions pass through this one monotonic update. Local text
// history is not a session revision; a restored player must adopt the snapshot.
// HTTP and microphone acknowledgements can arrive after the director's SSE event.
const roster=installCast(()=>({sid,attachment}));
let commandRevision=-1,propVersion=-1;
function finishCommand(d){
 const changedProps=d.ok&&['add_prop','remove_prop','pose_view','camera','replace_actor','add_actor','remove_actor'].includes(d.op);
 if(d.render_pending===undefined&&d.revision===commandRevision&&(!changedProps||d.shot_version===propVersion))return;
 propVersion=changedProps?d.shot_version:-1;
 commandRevision=d.revision;
 clearWait();capturing=false;player.thinking=false;
 player.commandHold=d.render_pending??true;
 if(player.commandHold)cancelIdle('system_command');
 // Let the displayed clip finish while the updated view is being generated.
 if(d.render_pending===undefined){
  player.clearStandby();
  if(player.current?.state==='idle'&&!player.current.held)player.hold();
 }
 if(d.ok&&d.op==='language')syncLanguage({...d,code:d.target});
 if(d.ok&&d.character){
  if(player.character!==d.character)activePortrait=null;
  player.character=d.character;player.lastEndpoint=null;
  if(typeof d.prompt==='string')$('prompt').value=appliedPrompt=d.prompt;
  if(d.cast.lead)showRole(d.character,d.role_name);
  else{
   $('prompt').value=appliedPrompt='';
   showRole(null);
  }
 }
 roster.command(d);
 lock(false);phase('listening');syncBlocked(true);
 mark('system_command',{revision:d.revision,op:d.op,ok:d.ok});
}
const showMode=installPerformanceMode(()=>ended?null:sid,rawApi,report,mode=>{
 player.performanceMode=mode;
 player.liveDLSS?.mode?.(mode);
 roster.mode(mode);
 review?.mode(mode==='director');
 const updateRecorder=player.directorMode||mode==='director';
 if(player.directorMode&&mode!=='director')player.commandHold=false;
 player.directorMode=mode==='director';
 if(updateRecorder)production?.paint();
 if(mode==='game')cancelIdle('game');
 if(player.directorMode){
  cancelIdle('director');
  player.clearStandby();
  if(player.current?.state==='idle')player.hold();
 }
 if(gameVoice.mode(mode))syncBlocked(true);
});
let languageRevision=-1;
function syncLanguage(data){
 const version=data.language_revision??data.revision;
 if(!Number.isInteger(version)||version<languageRevision||!(data.code||data.language))return;
 languageRevision=version;
 setLanguage(data.code||data.language,data.ui_language);
 roster.draw();
}
function adoptRevision(next,source,{reset=false,gameTail=0}={}){
 if(!Number.isInteger(next)||next<0){mark('event_dropped',{reason:'invalid_revision',source,next});return false}
 if(!reset&&next<revision){mark('event_dropped',{reason:'stale_acknowledgement',source,event_revision:next,app_revision:revision});return false}
 if(reset){stoppedRevision=-1;languageRevision=-1}
 const changed=revision!==next||player.revision!==next||reset;
 if(changed)review?.stop();
 if(changed&&!reset)window.h3Perf?.({event:'revision',revision:next},sid);
 if(changed){
  cancelledScene=null;
  // Continuous speech shares the ordered publication queue with cutscenes.
  // Retire only that queue when the last player clock belongs to a game handoff.
  if(!reset&&gameTail&&cutscene?.continuous&&cutscene.last===gameTail)cutscene=null;
  else discardCutscene();
  clearGrace();
 }
 // A voice acknowledgement can win the race with SSE and clears the
 // transcribing timer first. It still belongs to the same visible shot.
 const carry=changed&&!reset&&rolling()&&(!!waiting||source==='voice_ack'||capturing);
 if(carry){for(const t of idlePool)t.rev=next}
 else if(changed)cancelIdle('revision');
 if(changed)mark('revision_sync',{source,previous:revision,player_previous:player.revision,next,reset});
 revision=next;player.beginRevision(next,{reset,carry,gameTail});
 if(changed&&['http_ack','voice_ack','temp_ack','poll'].includes(source))events.expect(next);
 if(waiting)waiting.revision=next;
 return true;
}
function closeVoice(){gameVoice.reset();const old=ws;ws=null;voiceAck=-1;node?.port.postMessage({enabled:false,epoch:++voiceEpoch});if(old){old.onclose=old.onerror=old.onmessage=null;old.close()}}
function closeEvents(){events.close();connection.update({events:'closed'})}
function failConnection(channel){
 if(ended)return;
 if(channel!=='voice'){closeEvents();closeVoice();connection.update({voice:active?'connecting':'off'});capturing=false;if(channel!=='sse')clearWait();lock(false)}
 else closeVoice();
 connection.failure(channel);
}
async function rawApi(path,data,method='POST',cache='default'){
 const controller=new AbortController(),timeout=setTimeout(()=>controller.abort(),8000);let r;
 try{
  r=await fetch(path,{method,cache,priority:path.endsWith('/messages')?'high':'auto',headers:{'Content-Type':'application/json'},body:data===undefined?undefined:JSON.stringify(data),signal:controller.signal});
  // A stalled body must not keep the periodic snapshot reader busy forever.
  if(r.ok)return await r.json();
 }catch(e){
  if(e instanceof SyntaxError)throw e;
  const err=Error('连接暂时中断，正在自动恢复；文字已保留。');err.network=true;throw err
 }finally{clearTimeout(timeout)}
 if(r.status===403&&window.h3Account==='guest'){
  const e=Error(path.includes('/messages')||path.includes('/settings')?'访客仅可选择公开预设角色。':'访客无法使用此功能。');
  e.status=403;throw e;
 }
 const e=Error(({400:'请求未能完成，请检查输入。',404:'会话需要恢复。',409:'会话状态已变化，请再试一次。',422:'输入格式不正确，请检查后再试。',429:'当前通话较多，正在等待服务恢复。'})[r.status]||'服务暂时无法连接，正在自动恢复。');e.status=r.status;e.network=r.status>=500||r.status===429;throw e
}
// A closed SID can become live again. Bypass both browser and intermediary
// caches, including negative responses for the previous attachment.
function readSnapshot(id,seen,after){
 const recovery=seen===undefined?'':'&seen='+seen+'&after='+after;
 return rawApi(`/api/sessions/${id}?lite=1${recovery}&_=${Date.now()}`,undefined,'GET','no-store');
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
let character='text-lead';
function emptyRole(){label($('roleName'),'未选角色','No character','未選択','역할 미선택')}
emptyRole();
function showRole(cid,name){
 libraryControl.showRole(cid,name);
 if(!cid){emptyRole();return}
 const role=characters.find(c=>c.id===cid);
 if(role?.temporary){label($('roleName'),'临时角色');return}
 if(!role){
  if(name)label($('roleName'),name,name,name,name);
  else emptyRole();
  return;
 }
 const title=role.prompt_name||role.name;
 label($('roleName'),role.name||title,title,title,title);
}
function receiveRole(cid,name){
 if(!cid||cid===player.character)return;
 // Keep the prefetched speech stream and old frame until the new head plays.
 player.discardIdle();player.lastEndpoint=null;
 activePortrait=null;
 player.character=cid;
 showRole(cid,name);
 mark('role_changed',{character:cid,revision});
}
let activePortrait=null;
function interrupt(libraryChange=false){
 ++pickEpoch;
 player.pickEvents=libraryChange?null:[];
 rejectedRevisions.add(revision);
 player.rolePending=true;
 capturing=speechPending=false;
 cutscene=cancelledScene=null;
 clearWait();clearGrace();turnToken++;
 cancelIdle('switch');
 player.clearRole({keepFrame:!libraryChange});player.thinking=false;
 activePortrait=null;
 lock(false);syncBlocked(true);
 phase('listening');
}
function selected(d){
 if(d?.queued&&d.revision>=revision)activity.update({event:'control',op:'switch_lead',revision:d.revision});
 const buffered=player.pickEvents||[];
 player.pickEvents=null;player.rolePending=false;
 lock(false);syncBlocked(true);
 if(d&&!d.queued)rejectedRevisions.delete(d.revision);
 if(!d||!adoptRevision(d.revision,'temp_ack')){
  phase('listening');return;
 }
 restoreTurns([]);
 $('prompt').value=appliedPrompt=d.prompt??'';
 if(d.performance_mode)showMode(d.performance_mode);
 player.commandHold=false;roster.draw(d.cast);
 if(d.entry){libraryControl.putTemp(d.entry);mark('temp_selected',{revision})}
 activePortrait=d.portrait_hash||null;
 showRole(d.character,d.role_name);
 player.thinking=true;phase('thinking');idleRetryAt=0;
 player.setCharacter(d.character,d.preview,d.shot_version).catch(report);
 for(const event of buffered)if(event.revision===revision&&event.event!=='temp_selected')events.deliver(event,0,'selection');
}
function applyTemp(d,previewOnly=false){
 if(library!=='private'||!(d.entry?.temporary||d.entry?.photo)||d.revision<revision||rejectedRevisions.has(d.revision))return;
 libraryControl.putTemp(d.entry);
 if(player.character===d.character&&activePortrait===d.portrait_hash)return;
 if(!adoptRevision(d.revision,'temp_ack'))return;
 if(!previewOnly){player.commandHold=false;roster.draw(d.cast)}
 activePortrait=d.portrait_hash;
 showRole(d.character,d.role_name);
 // A peer may have changed the photo just before our newer message.
 // Repair only the old preview, without interrupting that turn or its media.
 if(previewOnly&&(player.startedReply||player.buffering||player.queue.length||
                 player.current?.item.revision===revision))return;
 cancelIdle('temp_character');idleRetryAt=0;
 if(!previewOnly){
  clearWait();lock(false);restoreTurns([]);
  player.thinking=true;phase('thinking');
 }
 player.replacePortrait(d.character,d.preview,d.shot_version).catch(report);
 mark(previewOnly?'temp_preview_recovered':'temp_selected',{revision});
}
window.callUI.sceneLoaded=function(d){
 if(d.revision!==revision&&!adoptRevision(d.revision,'snapshot_loaded'))return;
 player.commandHold=false;roster.draw(d.cast);
 finishStop();
 $('prompt').value=appliedPrompt=d.prompt;
 syncLanguage(d);showMode(d.performance_mode);
 idleRetryAt=0;
};
function finishReset(d){
 if(d.revision!==revision&&!adoptRevision(d.revision,'state_reset'))return;
 if(d.kind==='home'){
  clearWait();player.thinking=false;lock(false);phase('listening');
 }else finishStop();
 if(d.kind==='fresh'||d.kind==='all'){
  showMode('dialogue');restoreTurns([]);
  $('prompt').value=appliedPrompt='';
  review?.stop();
  if(d.kind==='fresh'){
   $('input').value='';$('input').dispatchEvent(new Event('input',{bubbles:true}));
  }
 }
 label($('toolStatus'),...(resetLabels[d.kind]||resetLabels.character));
}
window.callUI.fullResetDone=finishReset;
function showTypedTurn(){
 if(waiting?.typedText){
  if(player.directorMode&&waiting.replacing)$('transcript').textContent='';
  showTurn(waiting.typedText);delete waiting.typedText;
 }
}
function showTurn(text){if($('transcript').textContent&&$('transcript').textContent!=='—'){$('conversationPrevious').hidden=false;const ds=$('conversationPrevious').querySelectorAll('dd');ds[0].textContent=$('transcript').textContent;ds[1].textContent=$('reply').textContent;}
 $('conversationCurrent').hidden=false;$('conversationEmpty').hidden=true;$('transcript').textContent=text;$('reply').textContent='';}
function clearWait(){player.deciding=player.worldWaiting=false;rendering=false;clearTimeout(timer12);clearTimeout(timerDeadline);waiting=null}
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
 player.worldWaiting=!!screen;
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
 player.deciding=true;
 const token=++turnToken;waiting={token,revision,started:performance.now()};mark('wait_started',{token,revision});
 timer12=setTimeout(()=>{if(waiting?.token!==token)return;lock(false);player.thinking=true;phase('thinking');mark('wait_released_12s',{revision})},12000);
 timerDeadline=setTimeout(()=>{
  if(waiting?.token!==token)return;
  mark('segment_recheck_160s',{revision});
  events.repair('wait_deadline');
 },160000);
 return child?.id||screen;
}
function serverClosed(reason){
 if(window.h3Account==='guest'&&reason==='profile_changed'){location.reload();return}
 if(window.h3Account && ['admin_takeover','access_ended'].includes(reason)){
  location.replace('/_gate_login?reason='+reason);return;
 }
 // A different page can close our shared SID. Only a command or a real
 // inactivity timeout ends this attachment. Local hangup already stopped it.
 if(ended)return;
 if(reason==='command'||(reason==='timeout'&&!joining)){
  hangup(reason==='timeout'?'timeout':'server');return;
 }
 failConnection('sse');
}
function handleEvent(d,session,origin){
 if(session!==sid){mark('event_dropped',{reason:'obsolete_session',event_session:session,current_session:sid});return;}
 if(d.event==='single_stream')return player.liveDLSS?.update(d);
 // Reset receipts can precede the settings revision which supersedes them.
 if(['clip_reset','visual_reset'].includes(d.event)&&d.revision>=revision-1)activity.update(d);
 if(/^(idle_refresh|retake_|redraw_(queued|ready|continuation_scheduled)|camera_reframed|clip_reset)/.test(d.event)){
  if(d.event==='clip_reset'&&d.reason==='style_change'&&d.revision>=revision)cancelIdle('style_change');
  if(d.event!=='clip_reset'&&d.revision>=revision)activity.update(d);
  return;
 }
 if(!['library','catalog_changed','session_closed'].includes(d.event)){
  if(player.pickEvents){if(d.revision>=revision&&player.pickEvents.length<128)player.pickEvents.push(d);return}
  if(player.rolePending)return;
 }
 if(d.event!=='visual_reset'&&d.revision>=revision&&!rejectedRevisions.has(d.revision))activity.update(d);
 if(d.event==='redraw_started'){
  if(d.revision===revision&&player.displayRedraw?.clip===d.clip)player.displayRedraw.status('drawing');
  return;
 }
 if(d.event==='non_english_visual_warning'||d.event==='voice_error'||d.event==='world_exited')return;
 if(d.event==='performance_mode'){if(d.revision>=revision)showMode(d.mode);return}
 if(d.event==='library'){libraryControl.followLibrary(d);return}
 if(d.event==='catalog_changed'){libraryControl.putTemp(d.character);return}
 if(d.event==='temp_selected'){applyTemp(d);return}
 if(d.event==='quality_diagnostic'){window.h3Perf?.(d,session);return}
 if(d.event==='session_closed'){serverClosed(d.reason);return}
 if(['settings','segment','generating','reply_delta'].includes(d.event))mark('event_received',{origin,event:d.event,sequence:d.sequence,event_revision:d.revision,app_revision:revision,player_revision:player.revision});
 if(d.revision<revision||rejectedRevisions.has(d.revision)){mark('event_dropped',{reason:rejectedRevisions.has(d.revision)?'rejected_revision':'stale_revision',event:d.event,sequence:d.sequence,event_revision:d.revision,app_revision:revision,player_revision:player.revision});return;}
 if(Number.isInteger(d.revision))adoptRevision(d.revision,origin+':'+d.event,{gameTail:d.game_tail});
 if(['game_planning','game_target','game_dispatched'].includes(d.event)){
  mark(d.event,{target:d.target,supersedes:d.supersedes,queued:d.queued});
  if(d.event==='game_planning')label($('phase'),'正在规划操作…','Planning action…','操作を計画中…','동작 계획 중…');
  else if(d.event==='game_dispatched')label($('phase'),'正在生成画面…','Rendering…','映像を生成中…','영상 생성 중…');
  else if(!d.queued)phase('listening');
  else if(d.supersedes)label($('phase'),'已合并上一条操作，等待播放空位','Controls combined · waiting for playback','操作を統合・再生待ち','입력 통합 · 재생 대기');
  else label($('phase'),'已规划，等待播放空位','Planned · waiting for playback','計画済み・再生待ち','계획 완료 · 재생 대기');
  return;
 }
 window.h3Perf?.(d,session);
 if(d.event==='user')review?.clearPlanNotice();
 if(d.event==='system_command'||d.event==='error'||d.event==='segment'&&d.final_segment)review?.update();
 if(d.event==='system_command'){finishCommand(d);return}
 if(d.event==='direction'||d.event==='segment')roster.planned(d.take_seconds||d.requested_seconds);
 if(d.cast)roster.draw(d.cast);
 if(['direction','generating','segment'].includes(d.event))player.commandHold=player.deciding=false;
 if(d.event==='visual_reset'){cancelIdle('visual_reset');return}
 if(d.event==='language')syncLanguage(d);
 if(d.event==='snapshot_loaded')return window.callUI.sceneLoaded(d);
 if(d.event==='state_reset')return finishReset(d);
 if(d.event==='cancelled'&&d.reason==='playback'){finishStop();return}
 if(d.event==='direction'&&waiting&&locked&&d.revision===revision){
  const status={camera:'正在调整镜头',scene:'正在准备画面',action:'正在准备动作',reply:'正在准备回答'}[d.intent];
  if(status){
   label($('phase'),status);
   mark('direction_feedback',{revision,intent:d.intent});
  }
 }
 // A cancelled preview has no segment. Do not lock the next cue or prefetch its URL.
 if(player.directorMode&&d.event==='generating'&&d.director_preview)return true;
 if(d.event==='generating'){
  if(!d.game_target&&!d.take_seconds&&d.role==='head'&&(d.cutscene||(d.continuous_audio&&d.segment_count>1))){
   if(cutscene)return;
   cutscene={revision,continuous:!!d.continuous_audio&&!d.cutscene,first:d.sequence,last:d.sequence-1,ready:0,released:false,pending:[]};
   lock(true);
  }
  if(cutscene&&d.sequence<=cutscene.last)return;
  rendering=true;
  if(!player.directorMode&&!player.buffering)label($('phase'),'正在生成画面…','Rendering…','映像を生成中…','영상 생성 중…');
  if(!rolling()||d.role!=='head')cancelIdle('foreground');
 }
 if(d.event==='segment'){cancelIdle('foreground');receiveRole(d.character,d.role_name)}
 if(d.event==='segment'){
  d.continuousHead=!player.directorMode&&continuousIdle&&d.final_segment&&!!d.shot_version;
  clearWait();mark('segment_received',{sequence:d.sequence,role:d.role,frames:d.frames});
  if(cutscene&&!d.game_target)queueCutscene(d);
  else player.enqueue(d).catch(report);
  return true;
 }
 if(d.event==='generating'){
  const item={...d,adaptiveReserve:$('dbgReserve')?.checked===true,url:`/api/sessions/${sid}/segments/${d.sequence}.mp4?revision=${d.revision}`,duration:124/24};
  // The published segment gets a fresh attempt if speculative loading failed.
  mark('media_prefetch',{sequence:d.sequence});
  player.prepareSegment(item)?.catch(e=>mark('player_error',{sequence:d.sequence,message:e.message,stage:'prefetch'}));
 }
 if(d.event==='generating'&&d.role==='continuation')startWait();
 if(d.event==='reply_delta'){showTypedTurn();$('reply').textContent+=d.text;}
 if(d.event==='transcript'){$('transcript').textContent=d.text;}
 if(d.event==='error'){
  player.clearOpeningWait();
  libraryControl.finishSwitch();
  if(player.directorMode&&player.thinking){
   player.thinking=false;
   if(player.state!=='speech'&&!player.buffering)phase('listening');
  }
  if(cutscene)stop().catch(report);
  else player.speechStream?.finish();
  clearWait();
  if(review&&d.code&&d.stage==='reply'&&d.message){
   clearTimeout(noticeTimer);
   review.rejected(d);
   observations.errors.push({at:Date.now(),message:d.message,code:d.code});
   mark('notice',{message:d.message,code:d.code});
  }else report(Error(d.message),d.stage);
  lock(false);mark('backend_failure',{stage:d.stage,reason:d.message})
 }
 if(d.event==='session_resumed'){mark('session_resumed',{session:sid});clearWait();lock(false);connection.noticePending=true;}
}
const events=new SessionEvents({
 receive:handleEvent,read:readSnapshot,mark,
 opened:()=>connection.update({events:'open',service:'up'}),
 failed:()=>{if(!connection.httpRecovery)bridgeMedia();failConnection('sse')}
});
setInterval(()=>events.watch(),2000);
async function openEvents(){
 if(!ended&&sid)await events.open();
}
async function attachCall(epoch){
 const id=rememberedSession()||remembered;
 let s;
 if(id){
  // A pagehide beacon may still be flushing the previous event log.
  for(let attempt=0;epoch===callEpoch;attempt++){
   try{s=await rawApi('/api/sessions/'+id+'/resume?library='+library,{});break}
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
 if(!s)s=await rawApi('/api/sessions',{library,character,prompt:$('prompt').value,nr_enabled:player.liveDLSS?.initialNR});
 rememberSession(s.id);remembered=s.id;
 if(epoch!==callEpoch){notifyClose(s.id,false,s.attachment);return}
 attachment=s.attachment;events.attach(s);

 label($('toolStatus'),'');
 commandRevision=-1;player.commandHold=!!s.command_hold;roster.attach(s.cast,s.preferred_take);
 adoptRevision(s.revision,'call_attach',{reset:true});syncLanguage(s);
 showMode(s.performance_mode);
 continuousIdle=idlePrefetch&&s.continuous_idle===true;
 $('prompt').value=appliedPrompt=s.prompt;
 restoreTurns(s.turns);
 activePortrait=characters.find(c=>c.id===s.preset&&(c.temporary||c.photo))?.portrait_hash||null;
 if(s.cast&&!s.cast.lead)showRole(null);
 else showRole(s.preset,s.role_name);
 const selecting=library==='private'&&libraryControl.pendingTemp;
 const replacing=selecting&&s.preset!==selecting.id;
 // A large preview is optional. Its decode ticket already yields to
 // newer portraits and video, so the first render can start immediately.
 const deferPreview=!!s.preview?.startsWith('/api/characters/');
 await player.setCharacter(s.preset,replacing?null:s.preview,s.shot_version,!!s.fields?.world,!!s.scene_shot,{deferPreview,dialogueIdle:s.dialogue_idle});
 if(epoch!==callEpoch){notifyClose(s.id,false,s.attachment);return}
 sid=s.id;activity.attach(sid);window.h3Perf?.({event:'revision',revision},sid);
 if(player.directorMode&&s.performance_mode==='director')review.update();
 production.attach();
 player.thinking=false;phase('listening');
 window.callUI.attachReanchor?.(s);
 mark(id===sid?'session_resumed':'session_created',{session:sid});
 // A pending photo selection queues its own opening. Avoid rendering
 // the default private character just to replace it on the same attachment.
 if(replacing||s.command_hold||player.directorMode)return;
 // The attach cursor covers events published before EventSource opens.
 const token=attachment;
 rawApi('/api/sessions/'+sid+'/render-next?attachment='+encodeURIComponent(token),{}).catch(e=>{
  if(epoch===callEpoch&&token===attachment&&e.status!==409)report(e);
 });
}
async function ensure(invalid=null){
 if(ended)throw Error('通话已结束');
 const epoch=callEpoch;
 if(ensurePromise){await ensurePromise;if(!ended&&!sid)return ensure();return}
 ensurePromise=(async()=>{
  if(sid&&invalid!==sid){
   // Joining voice or getting an online event on a live stream needs no reattach.
   if(events.healthy)return;
   try{
    const token=attachment;
    const s=await events.snapshot();
    if(epoch!==callEpoch||token!==attachment||s.id!==sid||!adoptRevision(s.revision,'session_snapshot',{gameTail:s.game_tail}))return;
    syncLanguage(s);
    if(library==='private')receiveRole(s.character,s.role_name);
    // The stop request may have been lost. Only retry against the same
    // attachment and a snapshot that still owns the cancelled revision.
    if(cancelledScene===revision&&rejectedRevisions.has(revision)){
     const old=revision,token=attachment;
     const r=await rawApi('/api/sessions/'+s.id+'/cancel',{revision:old});
     if(epoch===callEpoch&&s.id===sid&&token===attachment&&revision===old){
      adoptRevision(r.revision,'cancel_recovered');
      if(!r.superseded)finishStop();
     }
    }else if(!rejectedRevisions.has(revision)){
     // The HTTP path can serve approved media before SSE is able to open.
     // Restore any paused items first, then append just the missing ones.
     clearGrace();
     connection.update({service:'up'});
     events.reconcile(s,true);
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
function submit(text){
 if(player.directorMode)return review.submit(text,sendText,libraryControl.submit);
 return libraryControl.submit(text);
}
async function sendText(text,retake={}){
 const target=revision, pick=pickEpoch;
 // Plan the next answer during the last approved sentence. Stop and
 // interruptions of longer queues keep their usual semantics.
 player.nextDialogueTail=(!cutscene||cutscene.continuous)?player.dialogueTail():null;
 if(player.nextDialogueTail)cutscene=null;
 if(cutscene&&player.performanceMode!=='game'){rejectedRevisions.add(revision);finishStop()}
 const epoch=callEpoch;player.interrupted=null;const restarting=resumeCall();idleStock();idleInput(true);player.inputAt=mark('input_submit',{source:'typed'}).at_ms;await player.unlock();await restarting;await initialize();if(epoch!==callEpoch)return false;if(!sid||connection.state.service!=='up')await ensure();await openEvents();if(epoch!==callEpoch||pick!==pickEpoch||!sid)return false;
 if(retake.replace_revision!=null&&(!player.directorMode||target!==revision||!review.editing))return false;
 // beginRevision will retire superseded clips. Local controls can keep this revision.
 clearWait();player.thinking=true;lock(true);phase('thinking');const screen=startWait(true);waiting.typedText=text;
 if(retake.replace_revision!=null)waiting.replacing=true;
 const cue=player.directorMode?review.submitted(text):null;
 // SSE may deliver the receipt before fetch resolves. A camera edit can share the speaking revision.
 const submitted=revision+1;
 activity.update({event:'user',text,revision:submitted});
 try{const r=await api(`/api/sessions/${sid}/messages`,{text,...retake,screen,game_receipt:player.performanceMode==='game',base_revision:revision,attachment,idle_anchor:player.current?.item.id,idle_fallback:player.current?.item.kind});
 if(epoch!==callEpoch||pick!==pickEpoch)return;
 if(r.superseded){activity.update({event:'cancelled',revision:submitted});return}
 if(cue)cue.revision=r.revision;
 if(r.control==='camera'){
  activity.update({event:'cancelled',revision:submitted});
  clearWait();player.thinking=false;lock(false);return;
 }
 if(r.control==='state_reset'){
   if(r.kind==='home')activity.update({event:'cancelled',revision:submitted});
   return finishReset(r);
  }
 if(r.control==='performance_mode'){showMode(r.mode);clearWait();player.thinking=false;lock(false);phase('listening');return}
 if(r.control==='hangup')return hangup('server');
 if(adoptRevision(r.revision,'http_ack')){
  syncLanguage(r);
  if(r.control==='playback')return finishStop();
  showTypedTurn();
 }
 if(waiting)waiting.revision=revision}catch(e){if(pick!==pickEpoch)return;clearWait();lock(false);
 if(epoch===callEpoch)activity.update({event:'request_failed',revision:submitted,status:e.status});
 if(player.directorMode&&epoch===callEpoch&&target===revision){player.thinking=false;phase('listening')}
 if(e.network)failConnection('http');throw e}}
const fullscreen = installFullscreen(() => ws,refreshIdle);
function voiceMessage(e){
 if(player.rolePending)return;
 let d;try{d=JSON.parse(e.data)}catch{return}
 if((!d.game||gameVoice.enabled&&d.epoch===voiceEpoch)&&!(d.revision<revision))activity.voice(d);
 if(d.revision===commandRevision&&d.text)return;
 if(d.game){
  if(!gameVoice.enabled||d.epoch!==voiceEpoch)return;
  mark('game_voice',{state:d.game,queued:d.queued,number:d.number,sequence:d.sequence});
  gameVoice.display(d);
  if(d.game==='error'){report(Error('\u8bed\u97f3\u6307\u4ee4\u672a\u5b8c\u6210\uff0c\u8bf7\u91cd\u8bd5\u3002'));return}
  if(d.game==='sent'){
   if(d.revision<revision)return;
   const started=d.revision===revision&&(rendering||player.buffering||player.queue.length||
     player.current?.item.revision===revision&&player.state==='speech');
   if(!adoptRevision(d.revision,'voice_ack',{gameTail:d.game_tail}))return;
   syncLanguage(d);showTurn(d.text);
   if(!started){
    player.thinking=true;lock(true);startWait();
    if(player.state!=='speech')phase('thinking');
   }
   return;
  }
  if(!d.control&&!d.deferred)return;
 }
 if(d.control==='state_reset')return finishReset(d);
 if(d.control==='performance_mode')showMode(d.mode);
 if(d.control==='exit_fullscreen')fullscreen.exit(d.fullscreen);
 if(d.control==='blocked'){
  if(d.epoch===voiceEpoch&&d.game_open&&!d.blocked&&!gateBlocked)gameVoice.display({});
  if(d.epoch===voiceEpoch){voiceAck=d.epoch;node?.port.postMessage({enabled:!gateBlocked&&!micBlocked()&&!d.blocked,epoch:voiceEpoch});mark('microphone_gate_ack',{epoch:d.epoch,blocked:d.blocked})}return;
 }
 if(d.deferred){clearWait();capturing=false;lock(false);libraryControl.deferInput(d.deferred,library);libraryControl.followLibrary();return}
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
  socket.onopen=()=>{clearTimeout(timer);if(ws!==socket)return;connection.update({voice:'open'});fullscreen.sync();syncBlocked(!gameVoice.enabled);mark('ws_open',{session});resolve()};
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
  activity.update({event:'mic_error'});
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
 const release=!gameVoice.enabled&&playing&&isIOS()&&micReleaseEnabled();
 if(release&&!playbackRequested)setSession('playback');
 if(muted||release){
  if(mic||reopening){stopCapture();audioMark(muted?'muted':'released');}
 }else if(!mic&&!reopening&&!document.hidden&&connection.state.voice==='open'&&
   (gameVoice.enabled||(!locked&&!playing&&performance.now()>=echoUntil))){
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
  activity.update({event:'mic_error'});releaseMic();report(Error('麦克风未能恢复，请点“加入通话”重试。文字对话仍可用。'));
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
 if(changingLibrary||!library||active||joining)return;const epoch=callEpoch;const restarting=resumeCall();joining=true;connection.update({microphone:'requesting'});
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
   const d=e.data;if(d?.type==='level'){if(!micBlocked()&&d.epoch===voiceEpoch&&d.rms>.008){lastCaptureSound=performance.now();if(!gameVoice.enabled&&!rolling())idleInput()}return}
   if(d?.type!=='pcm')return;
   if(ws?.readyState!==WebSocket.OPEN||micBlocked()||gateBlocked||voiceAck!==voiceEpoch||d.epoch!==voiceEpoch){voiceStats.discarded++;return}
   const packet=new Uint8Array(d.buffer.byteLength+4);new DataView(packet.buffer).setUint32(0,voiceEpoch,true);packet.set(new Uint8Array(d.buffer),4);ws.send(packet);voiceStats.sent++;
  };
  if(epoch!==callEpoch)return;
  source.connect(node);node.connect(ctx.destination);active=true;$('audioOptions').hidden=false;
  connection.update({microphone:'ready'});
  const connected=await connection.connect();if(epoch!==callEpoch||!active)return;if(!connected)report(Error('麦克风连接未完成，正在自动重连；文字对话仍可使用。'));else{label($('error'),'');label($('joinHint'),'麦克风已接入，也可继续使用文字对话。')}
  phase('listening');
 }catch(e){if(epoch!==callEpoch)return;await releaseMic();activity.update({event:'mic_error'});connection.update({microphone:'failed'});label($('joinHint'),chineseError(e)+' 文字对话仍可使用。','Mic unavailable. You can still type.','マイクなしで文字入力できます。','마이크 없이 채팅할 수 있습니다.');report(e)}
 finally{joining=false;connection.update({})}
}
let stoppedRevision=-1;
function finishStop(){
 player.clearOpeningWait();
 libraryControl.finishSwitch();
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
 const abort=new AbortController(),timer=setTimeout(()=>abort.abort(),3000);
 return fetch(url+query,{method:'DELETE',keepalive:true,signal:abort.signal}).then(r=>{
  if(!r.ok)throw Error('挂断请求失败');
 }).catch(()=>navigator.sendBeacon?.(url+'/hangup'+query)).finally(()=>clearTimeout(timer));
}
async function hangup(reason='manual'){
 review?.stop();
 player.pickEvents=null;player.rolePending=false;
 libraryControl.finishSwitch();
 const old=sid;
 activity.attach('',reason!=='pagehide');
 resumeOnReturn=reason==='timeout'&&document.hidden;
 cutscene=null;cancelledScene=null;clearGrace();ended=true;callEpoch++;sid=null;
 window.h3Perf?.({event:'closed'},null);
 window.callUI.attachReanchor?.(null);
 cancelIdle('hangup');
 label($('toolStatus'),'');
 connection.stop();closeEvents();clearWait();clearTimeout(gateTimer);
 const notification=old&&['manual','pagehide'].includes(reason)?notifyClose(old,reason==='pagehide'):null;
 const cleanup=releaseMic();
 if(recording){
  recording=false;label($('record'),'录制画面');
  player.stopRecording('call-'+Date.now()).catch(report);
 }
 player.hangup();lock(false);speechPending=false;
 production.attach();
 mediaTelemetry.length=0;rejectedRevisions.clear();
 attachment=null;
 connection.update({status:'closed',events:'closed',voice:'off',service:'unknown'});
 label($('phase'),reason==='server'?'通话已结束':'已挂断');
 label($('joinHint'),'重新加入通话或发送文字即可继续。');
 label($('error'),'');
 mark('hangup',{reason});
 await Promise.all([notification,cleanup]);
}
function resumeCall(){
 if(!ended)return;
 ended=false;resumeOnReturn=false;idleSilence=performance.now();idleIndex=0;
 player.resumeCall();phase('listening');
 return connection.connect();
}
// Polling only reconciles playback. Do not feed a stale/missing snapshot into
// api()'s command replay or tear down healthy SSE and voice transports.
let pollBusy=false;setInterval(async()=>{
 if(!sid||pollBusy||connection.state.status!=='online'||connection.running)return;pollBusy=true;
 const session=sid,token=attachment,stream=events.source;
 const pick=pickEpoch;
 const current=()=>!player.rolePending&&pick===pickEpoch&&!ended&&sid===session&&attachment===token&&events.source===stream&&connection.state.status==='online';
 try{
  const snapshot=await events.snapshot();
  if(!current()||snapshot.id!==session)return;
  if(snapshot.library)libraryControl.followLibrary(snapshot.library);
  window.callUI.engineWait?.(snapshot.engine_loading);
  window.callUI.restartAvailability?.(snapshot.restart_blocked);
  if(snapshot.revision>=revision&&!rejectedRevisions.has(snapshot.revision)){syncLanguage(snapshot);receiveRole(snapshot.character,snapshot.role_name)}
  if(snapshot.revision>revision)adoptRevision(snapshot.revision,'poll',{gameTail:snapshot.game_tail});
  if(snapshot.revision!==revision||rejectedRevisions.has(revision))return;
  events.reconcile(snapshot);
  if(!current()||snapshot.revision!==revision)return;
  if(snapshot.active_temp&&(snapshot.active_temp.character!==player.character||
     snapshot.active_temp.portrait_hash!==activePortrait))applyTemp(snapshot.active_temp,true);
  player.drained=snapshot.drained;
  if(!waiting&&snapshot.drained&&!snapshot.pending&&!player.queue.length&&!player.buffering&&player.state!=='speech'){
   libraryControl.finishSwitch();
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
$('chat').onsubmit=async e=>{
 e.preventDefault();
 const field=$('input'),value=field.value;
 try{
  if(player.directorMode){
   if(await submit(value)===false)return;
   if(field.value===value)field.value='';
  }else{
   await submit(value);
   field.value='';
  }
 }catch(e){if(e.network)failConnection('http');report(e)}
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
 const pick=pickEpoch;
 const r=await api(`/api/sessions/${sid}/settings?attachment=${encodeURIComponent(attachment)}`,{prompt:$('prompt').value,base_revision:revision});
 if(pick!==pickEpoch)return;
 adoptRevision(r.revision,'http_ack');

 appliedPrompt=$('prompt').value;
 label($('before'),old||'默认人设',old||'Default persona',old||undefined,old||undefined);
 label($('after'),appliedPrompt||'默认人设',appliedPrompt||'Default persona',appliedPrompt||undefined,appliedPrompt||undefined);
 label($('change-state'),'已应用到下一段');
}
$('apply').onclick=()=>settings().catch(report);
$('record').onclick=async()=>{try{if(!recording){await player.startRecording();recording=true;label($('record'),'停止并保存录制')}else{const r=await player.stopRecording('call-'+Date.now());recording=false;label($('record'),'录制画面');label($('recordStatus'),'已保存 '+r.duration_s.toFixed(1)+' 秒','Saved '+r.duration_s.toFixed(1)+' s',r.duration_s.toFixed(1)+' 秒を保存しました',r.duration_s.toFixed(1)+'초 저장됨')}}catch(e){report(e)}};
document.addEventListener('visibilitychange',()=>{
 if(!document.hidden)events.watch();
 if(document.hidden)cancelIdle('hidden',true);
 else if(ended&&resumeOnReturn)resumeCall();
 else if(active)syncBlocked();
});
window.addEventListener('offline',()=>{cancelIdle('offline',true);bridgeMedia();failConnection('http')});window.addEventListener('online',()=>{if(!ended&&library&&!changingLibrary)connection.connect()});
window.addEventListener('pagehide',()=>hangup('pagehide'));
window.addEventListener('pageshow',e=>{if(e.persisted&&ended)resumeCall()});
async function initialize(){
 if(initialized)return;if(initPromise)return initPromise;
 initPromise=(async()=>{
  await libraryControl.loadCharacters();const assets=await rawApi('/api/assets',undefined,'GET','no-store');
  await player.setup(characters,assets);
  label($('joinHint'),'加入通话后可使用麦克风，也可直接在下方输入文字。');initialized=true;
 })();try{await initPromise}finally{initPromise=null}
}
// Buffer two continuous children and reserve a third slot for render. A slot stays
// occupied through POST, preload and play(), until clip_start confirms it.
const idlePool=[];
let idleEpoch=0,idleIndex=0,idleSilence=performance.now();
let changingSettings=0,idleRetryAt=0;

function notifyIdle(interrupt,anchor,background=!interrupt){
 if(player.directorMode||player.commandHold||player.deciding)return;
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
function idleInput(submitting=false){
 // Input POST and voice onset already interrupt work on the server.
 // Only cancel a pending prefetch while editing a draft.
 const now=performance.now(),keep=rolling();
 if(!keep){cancelIdle('input',!submitting);idleRetryAt=now+300}
 idleSilence=now;
}
function idleAllowed(){
 if(player.directorMode||player.performanceMode==='game'||player.commandHold)return false;
 if(player.recordBoundary)return false;
 const current=player.current?.item;
 if(changingLibrary||ended||!current||!sid||changingSettings||connection.stopped||player.disconnected||player.buffering||player.queue.length||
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
 const deferred=reason==='deferred'||reason==='request_error'||reason==='covered';
 idleRetryAt=performance.now()+(deferred&&player.current?.item.dialogue_idle?1000:250);
 if(index===0)cancelIdle(reason,true);
 else{
  for(const child of idlePool.splice(index)){
   child.controller.abort();
   if(child.item)player.discardIdle(child.item);
  }
  mark('idle_discarded',{reason,parent:t.parent});
 }
}
async function refreshIdle(status,controller){
 const result=await redrawDisplayed(player,()=>({sid,attachment,revision,ended,busy:inReply(),continuous:continuousIdle}),
                                    status,controller,()=>cancelIdle('stage-refresh'));
 if(result==='ready'&&player.current?.redrawRoot){
  idleRetryAt=0;
  prefetchIdle();
 }
 return result;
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
 if(player.directorMode||player.commandHold||player.deciding||capturing)return;
 const cacheOnly=!!(capturing||waiting||player.listen||rendering);
 if(cacheOnly&&(!rolling()||idleProbeParent===parent))return;
 idleProbeParent=cacheOnly?parent:null;
 const beat='auto';
 const t={parent,version,session:sid,rev:revision,cid:player.character,epoch:idleEpoch,
  controller:new AbortController()};
 idlePool.push(t);
 mark('idle_request',{parent,version,lookahead:idlePool.length>1,depth:idlePool.length,cacheOnly});
 try{
  const current=player.current,v=current.entry.video;
  const remaining=current.held||current.breath?0:Math.max(0,(current.item.duration||0)-player.mediaTime(current));
  const lead=remaining+idlePool.slice(0,-1).reduce((sum,x)=>sum+x.item.duration,0);
  const item=await postIdle(t,{beat,beat_index:idleIndex,parent,version,fallback,continuous:rolling(),lead,cache_only:cacheOnly});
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
  await player.preload(item);
  if(!validTicket(t)||t!==idlePool[0]||item.parent!==player.lastEndpoint)return dropIdle(t,'stale');
  player.dynamicIdle=item;
  idleIndex++;
  mark('idle_ready',{id:item.id,parent:t.parent,beat:item.beat});
 }catch(e){
  if(t.controller.signal.aborted)return;
  mark('idle_fallback',{message:e.message});
  dropIdle(t,'preload_error');
 }
}
function prefetchIdle(){
 if(player.displayRedraw||(player.state==='redraw'&&!player.current?.redrawRoot))return;
 if(player.directorMode||player.commandHold||player.deciding)return false;
 const head=idlePool[0];
 if(head&&!validTicket(head))return cancelIdle('stale',true);
 if(!idleAllowed()||player.switching)return;
 const current=player.current.item,version=current.shot_version;
 if(!head){
  if(player.dynamicIdle||performance.now()<idleRetryAt)return;
  const replaying=current.dialogue_idle&&player.current.replay;
  if(!version&&((current.kind==='h3idle'&&!replaying)||performance.now()-idleSilence<10000))return;
  return requestIdle(player.lastEndpoint,version,current.kind);
 }
 if(!head.item)return;
 if(!player.liveDLSS?.deferIdleDownload(head.item,player.current))pumpPlayback(head);
 // A cache hit can arrive even before the final speech frame reaches canvas.
 if(player.state==='speech'&&!player.current.firstFrame)return;
 const second=idlePool[1];
 if(second?.item?.continuous&&!second.preloaded&&validTicket(second)&&!player.liveDLSS?.deferIdleDownload(second.item)){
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
$('input').addEventListener('input',()=>{if(!changingLibrary)idleInput()});
$('chat').addEventListener('input',e=>{if(player.directorMode&&e.target===$('input')&&!changingLibrary)idleInput()});

function inReply(){
 return locked||waiting||rendering||player.state==='speech'||player.queue.length||player.buffering||capturing;
}
async function attachLibrary(state){
 if(library===state.mode&&sid&&!ended&&state.ready)return;
 if(sid||ended){
  await hangup('manual');
  player.resumeCall();
  ended=false;
  $('prompt').value=appliedPrompt='';
 }
 if(library&&library!==state.mode){
  characters.length=0;
  emptyRole();
  restoreTurns([]);
 }
 library=state.mode;
 sessionKey=library==='public'?'h3-text-session':'h3-reference-session';
 remembered=rememberedSession();
 character=state.preset;
 initialized=false;
 if(window.h3Account!=='guest')window.callUI.reloadEngine?.();
 if(!await connection.connect())throw Error(translate('正在重新连接','Reconnecting to the call'));
}

let production;
const libraryControl=installLibrary({
 canPlanDialogue:()=>player.performanceMode==='dialogue'&&!waiting&&!capturing&&
  (!!player.dialogueTail()||(!cutscene&&!player.queue.length&&!player.buffering&&
    !player.startedReply&&player.state!=='speech'&&!locked)),
 player,connection,mark,rawApi,sendText,attachLibrary,inReply,characters,applyTemp,interrupt,selected,
 get connecting(){return joining||!!connection.running},
 get attachment(){return attachment},
 get ended(){return ended},get sid(){return sid},get library(){return library},
 get joining(){return joining||active},
 setChanging(value){changingLibrary=value;if(!value&&!player.pickEvents)player.rolePending=false;syncBlocked();production?.paint()}
});
review=installReview(()=>({sid,revision,restoreTurns,exit:fullscreen.exit,busy:inReply()||previewPlaying||changingLibrary||ended}),()=>syncBlocked(true),report,player.liveDLSS);
production=installProduction({
 get director(){return player.directorMode},
 get sid(){return sid},get changing(){return changingLibrary},get attachment(){return attachment},
 boundary(){
  cancelIdle('recording',true);clearGrace();clearWait();cutscene=null;
  const end=player.finishForRecording();
  lock(true);
  return end;
 },
 adopt(next){adoptRevision(next,'recording');review.update()},
 release(){lock(false);syncBlocked()},
 preview(playing){previewPlaying=playing;syncBlocked()},
 screen(fullscreen){
  if(ws?.readyState===WebSocket.OPEN)ws.send(JSON.stringify({fullscreen}));
 }
});
