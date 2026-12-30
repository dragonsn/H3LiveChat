// Both call layouts share the same session control. SSE also updates other attachments.
export function installPerformanceMode(sessionId,rawApi,report,changed){
 const button=document.getElementById('performanceMode');
 const {label}=window.callUI;
 function showMode(mode){
  const previous=button.dataset.mode;
  button.dataset.mode=mode;
  if(mode==='game')label(button,'游戏模式','Game','ゲームモード','게임 모드');
  else if(mode==='director')label(button,'导演模式','Director','監督モード','감독 모드');
  else label(button,'对话模式','Dialogue','対話モード','대화 모드');
  button.disabled=false;
  if(mode!==previous)changed?.(mode);
 }
 button.onclick=async()=>{
  const session=sessionId();
  if(!session)return;
  const mode={dialogue:'director',director:'game',game:'dialogue'}[button.dataset.mode];
  button.disabled=true;
  try{
   const result=await rawApi('/api/sessions/'+session+'/performance-mode?mode='+mode,{});
   if(session===sessionId())showMode(result.mode);
  }catch(error){
   if(session===sessionId()){button.disabled=false;report(error)}
  }
 };
 return showMode;
}

// Only game mode keeps its microphone gate through playback. A clip change
// resynchronizes the acoustic reference without changing the PCM epoch.
export class GameVoice {
 constructor(){
  this.enabled=false;
  this.badge=document.createElement('span');
  this.badge.id='gameVoice';
  this.badge.setAttribute('role','status');
  this.reset();
  document.getElementById('chat').prepend(this.badge);
 }
 reset(){
  this.badge.hidden=true;
  this.badge.removeAttribute('title');
  this.last=null;
 }
 mode(value){
  const enabled=value==='game';
  if(enabled===this.enabled)return false;
  this.enabled=enabled;
  this.reset();
  return true;
 }
 bufferedTail({item,entry}){
  const {stream,video}=entry;
  if(!item.final_segment||!stream||stream.cancelled||stream.sealed||stream.completed!==item.sequence||
     stream.playable!==item.sequence||stream.source?.readyState!=='ended'||!video||
     video.paused||video.seeking||video.error||video.ended||video.readyState<3)return false;
  const ranges=video.buffered;
  const last=ranges.length-1;
  return last>=0&&ranges.start(last)<=video.currentTime&&
   ranges.end(last)>=item.streamOffset+item.duration-.05;
 }
 observe(socket,epoch,current,cutscene){
  if(!this.enabled||socket?.readyState!==WebSocket.OPEN)return;
  const active=current?.state==='speech'&&!current.held;
  const sequence=active?current.item.sequence:0;
  const wait=!!(active&&(current.entry.stream||cutscene));
  const speech=!cutscene||cutscene.continuous&&cutscene.released&&cutscene.last===sequence;
  const ready=!!(wait&&speech&&(current.item.carryRevision||this.bufferedTail(current)));
  const key=[epoch,sequence,wait,ready].join('/');
  if(key===this.last)return;
  this.last=key;
  socket.send(JSON.stringify({game_clip:sequence,epoch,wait_for_end:wait,...(ready?{tail_ready:true}:{})}));
 }
 display({game,queued,heard}){
  if(!this.enabled)return;
  if(heard)this.badge.title=heard;
  const labels=game==='error'?['请重试','Retry','再試行','재시도']
   :game==='ready'?['已就绪','Ready','準備完了','준비됨']
   :game==='capturing'?['收音中','Hearing','入力中','듣는 중']
   :game==='transcribing'?['识别中','Decoding','認識中','인식 중']
   :queued?['排队中','Queued','待機中','대기 중']
   :['听指令','Listening','受付中','명령 대기'];
  window.callUI.label(this.badge,...labels.map(text=>queued?text+' · '+queued:text));
  this.badge.hidden=false;
 }
}
