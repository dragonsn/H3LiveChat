import {CharacterPlayer} from './player.js';
const $=id=>document.getElementById(id), sleep=ms=>new Promise(r=>setTimeout(r,ms));
let characters=[],assets={},sid=null,events=null,revision=0,oldPrompt='',replyEl=null;
let submittedAt=0,firstAck=null,firstReply=null,latestRender=null,recording=false,qaRunning=false;
let clipCount=0,log=[],telemetryBatch=[],sending=false;
const player=new CharacterPlayer($('scene'),onPlayerEvent);
window.h3={player,get session(){return sid},get log(){return log}};
async function api(path,data,method='POST'){
  const r=await fetch(path,{method,headers:{'Content-Type':'application/json'},body:data===undefined?undefined:JSON.stringify(data)});
  if(!r.ok)throw Error(await r.text());return r.json();
}
function status(text){$('status').textContent=text}
function message(name,text,cls=''){
  $('messages').querySelector('.empty')?.remove();const div=document.createElement('div');div.className='msg '+cls;
  const label=document.createElement('strong');label.textContent=name+'　';div.append(label,document.createTextNode(text));
  $('messages').append(div);$('messages').scrollTop=1e8;return div;
}
function latency(){
  $('latency').textContent=`首声（预热应答）：${firstAck===null?'未测':firstAck.toFixed(2)+' 秒'} · 新回答首声：${firstReply===null?'未测':firstReply.toFixed(2)+' 秒'} · 最近生成：${latestRender===null?'未测':latestRender.toFixed(2)+' 秒'}`;
}
function onPlayerEvent(type,data){
  const ev={type,client_at:Date.now()/1000,perf_ms:performance.now(),...data};log.push(ev);telemetryBatch.push(ev);
  if(type==='clip_start'){
    if(data.kind==='speech'){
      clipCount++;
      if(sid)api(`/api/sessions/${sid}/played/${data.sequence}`,{}).catch(e=>status(e.message));
      status('正在回应你');
    }else if(data.kind==='ack'){
      status('听到了，让我想一想');
    }else status(({listening:'在听你说',thinking:'正在思考',idle:'等你开口'})[data.kind]||'已连接');
  }
  if(type==='first_sound'&&submittedAt){
    if(data.kind==='ack'&&firstAck===null)firstAck=(performance.now()-submittedAt)/1000+(data.output_latency_s||0);
    if(data.kind==='speech'&&firstReply===null)firstReply=(performance.now()-submittedAt)/1000+(data.output_latency_s||0);
    latency();
  }
  if(type==='heartbeat')$('buffer').textContent=`缓冲 ${data.buffer_s.toFixed(1)} 秒`;
  if(type==='player_error')status(data.message);
  if(type==='recording_saved')$('qa-status').textContent=`已保存 ${data.name}.webm · ${data.duration_s.toFixed(1)} 秒`;
}
async function flushTelemetry(){
  if(!sid||!telemetryBatch.length||sending)return;sending=true;const batch=telemetryBatch.splice(0);
  try{await api(`/api/sessions/${sid}/telemetry`,{type:'batch',items:batch})}catch{telemetryBatch.unshift(...batch)}finally{sending=false}
}
setInterval(flushTelemetry,1500);
async function ensureSession(){
  if(sid)return;
  const s=await api('/api/sessions',{character:$('character').value,prompt:$('prompt').value});sid=s.id;revision=s.revision;
  events=new EventSource(`/api/sessions/${sid}/events`);
  events.onmessage=e=>{
    const data=JSON.parse(e.data);
    if(data.event==='settings'&&data.revision>revision){revision=data.revision;player.beginRevision(revision)}
    if(data.revision!==revision)return;
    if(data.event==='segment'){
      latestRender=data.render_s;latency();player.enqueue(data).catch(e=>status(e.message));
    }else if(data.event==='reply_delta'){
      if(!replyEl)replyEl=message('角色','');replyEl.append(document.createTextNode(data.text));$('messages').scrollTop=1e8;
    }else if(data.event==='reply'&&data.source==='verbatim')message('台词',data.text);
    else if(data.event==='error'){status(data.message);message('提示',data.message);player.thinking=false}
    else if(data.event==='quality_retry')status('正在调整表情与衔接');
  };
}
setInterval(async()=>{
  if(!sid)return;
  try{const s=await(await fetch(`/api/sessions/${sid}`)).json();if(s.revision===revision)player.drained=s.drained}catch{}
},1000);
async function characterInfo(){
  const c=characters.find(c=>c.id===$('character').value);
  $('persona').textContent=c.persona;$('voice').textContent=`本机通用合成音色 ${c.voice} · 音高 ${c.pitch} · 语速 ${c.rate}`;
  await player.setCharacter(c.id);
}
async function submit(text,verbatim=false){
  if(!text.trim())return;
  submittedAt=performance.now();firstAck=firstReply=null;
  await player.unlock();await ensureSession();
  replyEl=null;player.listen=false;player.thinking=true;
  onPlayerEvent('submitted',{text,revision:revision+1});
  player.acknowledge();
  const r=await api(`/api/sessions/${sid}/messages`,{text,verbatim});revision=r.revision;player.beginRevision(revision);
  message('你',text,'user');latency();
}
async function applySettings(){
  await player.unlock();await ensureSession();
  const before=oldPrompt;oldPrompt=$('prompt').value;
  const r=await api(`/api/sessions/${sid}/settings`,{character:$('character').value,prompt:oldPrompt});
  revision=r.revision;player.beginRevision(revision);replyEl=null;
  $('before').textContent=before||'默认人设';$('after').textContent=oldPrompt||'默认人设';
  $('change-state').textContent=`已应用 · 修订 ${revision} · 下一段采用新设定`;
  await characterInfo();status('新设定已生效');
}
$('chat').onsubmit=async e=>{e.preventDefault();const text=$('input').value;$('send').disabled=true;
  try{await submit(text,$('verbatim').checked);$('input').value=''}catch(e){status(e.message)}finally{$('send').disabled=false}};
$('input').onkeydown=e=>{if(e.key==='Enter'&&!e.shiftKey){e.preventDefault();$('chat').requestSubmit()}};
$('input').onfocus=()=>player.setListening(true);
$('input').oninput=()=>player.setListening(true);
$('input').onblur=()=>player.setListening(false);
$('prompt').oninput=()=>$('change-state').textContent='有未应用的修改';
$('apply').onclick=async()=>{try{$('apply').disabled=true;await applySettings()}catch(e){status(e.message)}finally{$('apply').disabled=false}};
$('character').onchange=async()=>{try{if(sid)await applySettings();else await characterInfo()}catch(e){status(e.message)}};
$('stop').onclick=async()=>{
  if(sid){await flushTelemetry();await api(`/api/sessions/${sid}`,undefined,'DELETE');events.close();sid=null}
  player.queue=[];player.thinking=false;player.drained=true;player.listen=false;await player.playIdle();status('本次对话已结束');
};
let microphone=null;
$('mic').onclick=async()=>{
  if(microphone){microphone.getTracks().forEach(t=>t.stop());microphone=null;player.setListening(false);$('mic').textContent='麦克风倾听';return}
  try{
    await player.unlock();microphone=await navigator.mediaDevices.getUserMedia({audio:true});
    const analyser=player.audio.createAnalyser();analyser.fftSize=512;
    player.audio.createMediaStreamSource(microphone).connect(analyser);const data=new Uint8Array(512);let lastSpeech=0;
    $('mic').textContent='关闭麦克风';status('麦克风仅在本机检测是否说话；台词仍从输入框发送');
    const vad=()=>{if(!microphone)return;analyser.getByteTimeDomainData(data);
      const rms=Math.sqrt(data.reduce((s,v)=>s+((v-128)/128)**2,0)/data.length);
      if(rms>.025)lastSpeech=performance.now();player.setListening(performance.now()-lastSpeech<1100);setTimeout(vad,100)};vad();
  }catch(e){status('未启用麦克风：'+e.message)}
};
$('record').onclick=async()=>{
  if(!recording){await player.startRecording();recording=true;$('record').textContent='停止并保存录制'}
  else{await player.stopRecording('manual-'+Date.now());recording=false;$('record').textContent='开始录制画面'}
};
// Acceptance mode drives the same submit/settings/player functions as normal UI.
// It waits on real events, uses no substitute media, and stores browser telemetry.
$('qa-run').onclick=async()=>{
  if(qaRunning)return;qaRunning=true;$('qa-run').disabled=true;
  try{
    await player.unlock();await ensureSession();clipCount=0;log=[];
    await player.startRecording();const start=performance.now();
    player.setListening(true);$('input').value='讲一个关于小猫和星星的温柔童话。';
    await sleep(2500);player.setListening(false);
    const story='请用中文讲一个关于小猫和星星的温柔童话，至少四百字。分成二十五句短句，每句约十六字。不要标题和列表，直接把故事讲完。';
    $('input').value='';await submit(story);
    let switched=false,shot=false,afterShot=false;
    while(performance.now()-start<320000){
      const elapsed=(performance.now()-start)/1000;
      $('qa-status').textContent=`现场录制 ${elapsed.toFixed(1)} 秒 · 已播放 ${clipCount} 个新生成分段`;
      if(!shot&&clipCount>=3){await player.snapshot('character-before');shot=true}
      if(!switched&&elapsed>55&&clipCount>=5){$('character').value='arthur-finch';await applySettings();switched=true}
      if(switched&&!afterShot&&player.current?.item.character==='arthur-finch'&&player.state==='speech'){await player.snapshot('character-after');afterShot=true}
      if(elapsed>=95&&clipCount>=12&&switched)break;
      await sleep(250);
    }
    const report=await player.stopRecording('conversation-90s');await flushTelemetry();
    const session=await(await fetch(`/api/sessions/${sid}`)).json();
    await api('/api/evidence/browser-acceptance.json',{session:sid,report,client_events:log,server:session});
    $('qa-status').textContent=`已保存现场录屏：${report.duration_s.toFixed(1)} 秒，${clipCount} 个新生成分段`;
  }catch(e){status('验收中断：'+e.message);$('qa-status').textContent=e.stack;if(player.recording)await player.stopRecording('interrupted-test')}
  finally{qaRunning=false;$('qa-run').disabled=false}
};
window.addEventListener('pagehide',()=>{if(sid)fetch(`/api/sessions/${sid}`,{method:'DELETE',keepalive:true})});
async function init(){
  try{
    [characters,assets]=await Promise.all(['/api/characters','/api/assets'].map(u=>fetch(u).then(r=>r.json())));
    for(const c of characters){const o=document.createElement('option');o.value=c.id;o.textContent=c.name;$('character').append(o)}
    await player.setup(characters,assets);await characterInfo();
    const health=await(await fetch('/api/health')).json();$('format').textContent=`${health.resolution} · ${health.frames} 帧 / ${health.duration.toFixed(2)} 秒`;
    status(health.tela.ready?'本机就绪，等你开口':'模型正在准备，角色陪你稍等');
    $('qa').hidden=!new URLSearchParams(location.search).has('qa');
    if(Object.keys(assets).length<20)status('动作库尚在准备，请先运行 prepare_motion.py');
    for(const c of characters.slice(1))await player.warmCharacter(c.id);
  }catch(e){status('连接失败：'+e.message)}
}
init();
