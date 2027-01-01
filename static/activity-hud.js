// Only explicit input, public operation codes and publication receipts feed this view.
export const resetLabels={
 mode:['切换模式：仅重设构图','Mode change · framing only','モード切替・構図のみ変更','모드 전환 · 구도만 변경'],
 action:['已重置动作','Action reset','動作をリセット','동작 초기화'],
 clothes:['已重置服装','Outfit reset','衣装をリセット','의상 초기화'],
 camera:['已重置相机','Camera reset','カメラをリセット','카메라 초기화'],
 character:['已重置角色','Character reset','キャラクターをリセット','캐릭터 초기화'],
 style:['已重置风格、灯光和调色','Style, lighting and grade reset','スタイル・照明・色調をリセット','스타일, 조명 및 색감 초기화'],
 world:['世界环境已重置','World settings reset','世界の環境をリセット','세계 환경 초기화'],
 exit:['退出世界：现实','Exited world · back to reality','世界を退出・現実に戻りました','세계 종료 · 현실로 복귀'],
 home:['已在现实世界','Already in reality','すでに現実にいます','이미 현실입니다'],
 all:['全部重置：角色+世界','Reset · character + world','全リセット・キャラクターと世界','모두 초기화 · 캐릭터와 세계'],
 fresh:['已清空到初始状态','Full reset complete','完全リセットしました','전체 초기화 완료']
};
const copy = {
 ...Object.fromEntries(Object.entries(resetLabels).map(([key,value])=>['scope_'+key,value])),
 said:['你说：','You: ','あなた：','나: '],
 command:['指令：','Command: ','指示：','명령: '],
 action:['动作','Action','動作','동작'],
 reply:['对话','Dialogue','会話','대화'],
 scene:['布景','Scene','シーン','장면'],
 camera:['调整镜头','Camera','カメラ','카메라'],
 front:['正面','Front','正面','정면'],side:['侧面','Side','側面','측면'],back:['背面','Rear','背面','후면'],
 high:['俯拍','High angle','俯瞰','하이 앵글'],low:['仰拍','Low angle','あおり','로우 앵글'],
 push:['推近','Push in','寄る','다가가기'],pull:['拉远','Pull back','引く','멀어지기'],
 orbit:['环绕','Orbit','周回','회전'],keep:['保持构图','Keep framing','現状維持','구도 유지'],
 default:['默认机位','Default view','既定の画角','기본 구도'],
 undo:['撤销','Undo','元に戻す','실행 취소'],reset:['重置','Reset','リセット','초기화'],
 focus:['对焦','Focus','フォーカス','초점'],dof:['景深','Depth of field','被写界深度','피사계 심도'],
 rack:['拉焦','Rack focus','ピント送り','초점 이동'],
 add_actor:['添加演员','Add actor','俳優を追加','배우 추가'],
 remove_actor:['移除演员','Remove actor','俳優を外す','배우 제거'],
 replace_actor:['替换演员','Replace actor','俳優を交代','배우 교체'],
 add_prop:['添加道具','Add prop','小道具を追加','소품 추가'],
 remove_prop:['移除道具','Remove prop','小道具を外す','소품 제거'],
 switch_lead:['更换主角','Switch lead','主役を交代','주연 변경'],
 volume:['音量','Volume','音量','음량'],language:['切换语言','Change language','言語を変更','언어 변경'],
 director:['导演模式','Director mode','監督モード','감독 모드'],
 dialogue:['对话模式','Dialogue mode','会話モード','대화 모드'],
 game:['游戏模式','Game mode','ゲームモード','게임 모드'],
 playback:['停止播放','Stop playback','再生停止','재생 중지'],
 visual:['已保留非英文提示并执行','Using non-English prompt','英語以外の指示を保持して続行','비영어 프롬프트 그대로 사용'],
 mic:['麦克风不可用，请检查设备','Check microphone access','マイクを確認してください','마이크를 확인하세요'],
 voice:['语音未识别，请再说一次','Voice missed. Please repeat','音声を再入力してください','다시 말씀해 주세요'],
 rejected:['镜头计划未通过，请简化','Shot rejected. Simplify it','撮影指示を短くしてください','촬영 지시를 줄여 주세요'],
 duration:['时长不足，请延长镜头','Extend the shot duration','撮影時間を延ばしてください','촬영 시간을 늘려 주세요'],
 plan:['未能生成回复，请重试','Reply failed. Retry','応答できません。再試行してください','응답 실패. 다시 시도하세요'],
 render:['画面生成失败，请重试','Render failed. Retry','映像の生成に失敗','영상 생성 실패'],
 audio:['未生成语音，请重试','No audio. Retry','音声を生成できません','음성 생성 실패'],
 failed:['指令未执行','Command failed','指示の実行に失敗','명령 실행 실패'],
 cast:['请检查演员和槽位','Check actor and slot','俳優と配役を確認','배우 및 배역 확인'],
 access:['仅可使用公开角色','Public presets only','公開キャストのみ','공개 배역만 가능'],
 context:['上下文重置：','Context reset: ','履歴リセット：','맥락 초기화: '],
 camera_reset:['重置相机','Camera reset','カメラ初期化','카메라 초기화'],
 camera_kept:['相机已重置，沿用原画面','Camera reset · frame retained','カメラ初期化・映像を維持','카메라 초기화 · 화면 유지'],
 explicit_cut:['切镜头','Shot change','カット切替','샷 전환'],
 scene_or_reset:['场景或世界变化','Scene or world','場面・世界の変更','장면 또는 세계 변경'],
 lead_recast:['角色切换','Lead change','主役変更','주인공 변경'],
 style_change:['渲染风格变化','Rendering style changed','描画スタイルの変更','렌더링 스타일 변경'],
 timed_refresh:['定时刷新','Timed refresh','定期更新','예약 새로 고침'],
 manual_redraw:['手动重绘','Manual redraw','手動再描画','수동 다시 그리기'],
 mode_change:['模式切换','Mode change','モード切替','모드 변경'],
 continuity:['画面连续性变化','Continuity change','映像の連続性変更','화면 연속성 변경'],
 state_reset:['重置状态','State reset','状態初期化','상태 초기화'],
 wardrobe:['服装变化','Wardrobe','衣装変更','의상 변경'],
 appearance:['外观变化','Appearance','外見変更','외모 변경'],
 props:['道具变化','Prop change','小道具変更','소품 변경'],
 pose:['姿势变化','Pose change','ポーズ変更','자세 변경'],
 snapshot:['恢复快照','Snapshot restored','保存状態を復元','저장 상태 복원'],
 requested:['已请求手动重绘','Redraw requested','再描画をリクエスト','다시 그리기 요청'],
 queued:['手动重绘已排队','Redraw queued','再描画待ち','다시 그리기 대기 중'],
 drawing:['重绘开始','Redrawing','再描画中','다시 그리는 중'],
 ready:['重绘完成','Redraw complete','再描画完了','다시 그리기 완료'],
 applied:['系统指令已生效，已重新渲染画面','Control applied, view updated','操作を反映し、映像を更新しました','명령을 적용하고 화면을 갱신했습니다'],
 resumed:['重绘完成，已恢复续播','Redraw complete, continuous playback resumed','再描画完了、連続再生を再開しました','다시 그리기 완료, 연속 재생 재개'],
 busy:['刷新被占用','Refresh busy','更新処理中','새로 고침 사용 중'],
 reanchorBusy:['刷新被占用：重新锚定','Refresh busy: reanchor','更新待ち：再固定中','새로 고침 대기: 기준점 갱신 중'],
 missed:['重绘未完成，请重试','Redraw failed. Retry','再描画に失敗。再試行してください','다시 그리기 실패. 재시도하세요'],
 retaking:['正在重新生成上一段','Retaking last clip','前のシーンを再生成中','이전 클립 재생성 중'],
 retaken:['上一段已替换','Retake complete','再生成完了','재생성 완료'],
 retakeFailed:['重新生成失败','Retake failed','再生成に失敗','재생성 실패'],
 warning:['请检查本次操作','Check this action','操作を確認してください','작업을 확인하세요']
};

const sensitive = /h3k[_-]|__Host-h3gate|(?:api[\s_-]*key|bearer|authorization|password|secret|token|session[_-]?id|cookie|system[\s_-]*prompt)\b|(?:sk|ghp|gho|xox[baprs])[-_]|[a-z0-9_-]{28,}|eyJ[\w-]+\.[\w-]+|\b(?:system|developer)\s*:|<\|(?:im_start|system)|["']role["']\s*:\s*["']system|\u5bc6\u94a5|\u5bc6\u7801|\u7cfb\u7edf\u63d0\u793a/i;
const graphemes = typeof Intl.Segmenter==='function' && new Intl.Segmenter(undefined,{granularity:'grapheme'});

export function prefix(value){
 if(typeof value!=='string')return '';
 const text=value.replace(/[\u0000-\u001f\u007f-\u009f\s]+/gu,' ').replace(/[\u200b\u202a-\u202e\u2066-\u2069\ufeff]/gu,'').trim();
 if(!text || sensitive.test(text.normalize('NFKC')))return '';
 const words=text.split(' ',9).slice(0,8).join(' ');
 let out='',n=0;
 for(const g of graphemes?graphemes.segment(words):words){
  if(++n>36)break;
  out+=graphemes?g.segment:g;
 }
 if(out===text)return text;
 const last=out.lastIndexOf(' ');
 if(last>=23&&out!==words&&![' ','…'].includes(words[out.length]))out=out.slice(0,last);
 return out.trimEnd()+'…';
}

const known=(key,fallback)=>typeof key==='string'&&Object.hasOwn(copy,key)?key:fallback;
function operation(d){
 const op=known(d.op,'action');
 const extra=op==='camera'?known(d.action,known(String(d.action).split('_')[0],'')):
   /^[MF][12]$/.test(d.slot)?d.slot:op==='volume'&&Number.isFinite(d.percent)?d.percent+'%':'';
 return {op,extra:extra!==op?extra:''};
}

function issue(d){
 if(d.event==='voice_error')return 'voice';
 if(d.event==='mic_error')return 'mic';
 if(d.code==='director_duration')return 'duration';
 if(['director_scene_length','director_plan_rejected'].includes(d.code))return 'rejected';
 if(d.error==='restricted_actor'||d.status===403)return 'access';
 if(['add_actor','remove_actor','replace_actor'].includes(d.op))return 'cast';
 if(d.stage==='reply')return 'plan';
 if(d.stage==='temp_character')return 'cast';
 if(d.stage==='audio_empty')return 'audio';
 if(['native_render','visual_reset','gpu_guard','generation'].includes(d.stage))return 'render';
 return 'failed';
}

const resetReasons=new Set(['camera_reset','add_actor','remove_actor','replace_actor','explicit_cut','scene_or_reset',
 'lead_recast','style_change','timed_refresh','manual_redraw','mode_change','continuity','state_reset','wardrobe','appearance','props','pose','snapshot']);
const progress={
 control_rendered:'applied',
 idle_refresh_requested:'requested',idle_refresh_queued:'queued',redraw_queued:'queued',
 idle_refresh_started:'drawing',redraw_started:'drawing',idle_refreshed:'ready',redraw_ready:'ready',redraw_continuation_scheduled:'resumed',
 retake_requested:'retaking',retake_ready:'retaken',retake_failed:'retakeFailed',camera_reframed:'camera_kept'
};
function notice(state,{event,reason,trigger}){
 const reset=event==='visual_reset'||event==='clip_reset';
 let key=reset?(resetReasons.has(reason)?reason:'continuity'):Object.hasOwn(progress,event)?progress[event]:null;
 if(event==='idle_refresh_rejected'){
  key=trigger==='reanchor'||reason==='reanchor'?'reanchorBusy':reason==='busy'?'busy':'missed';
 }
 if(!key)return null;
 const group=reset?'reset':event.startsWith('retake_')?'retake':event==='control_rendered'?'scope':event==='camera_reframed'?'camera':'refresh';
 const prev=state.notices.at(-1);
 if(prev?.group===group&&prev.key===key)return false;
 if(group==='refresh'||group==='retake')state.notices=state.notices.filter(row=>row.group!==group);
 state.notices.push({group,key});
 state.notices=state.notices.slice(-3);
 return true;
}

export function activityState(saved){
 const state={said:'',history:[],older:[],alerts:[],notices:[],pending:null,done:-1};
 if(!saved)return state;
 state.said=prefix(saved.said);
 if(Array.isArray(saved.notices))for(const row of saved.notices.slice(-3)){
  if(row&&['reset','refresh','retake','camera','scope'].includes(row.group)&&Object.hasOwn(copy,row.key))
   state.notices.push({group:row.group,key:row.key});
 }
 state.done=Number.isSafeInteger(saved.done)?saved.done:-1;
 for(const [key,limit] of [['history',5],['older',25]]){
  if(!Array.isArray(saved[key]))continue;
  for(const row of saved[key].slice(-limit)){
   if(!row)continue;
   const extra=/^(?:[MF][12]|\d{1,3}%)$/.test(row.extra)?row.extra:known(row.extra,'');
   state[key].push({op:known(row.op,'action'),text:prefix(row.text),extra});
  }
 }
 if(Array.isArray(saved.alerts))for(const a of saved.alerts.slice(-2)){
  if(a&&!['orientation','noReference'].includes(a.key))state.alerts.push({kind:a.kind==='warning'?'warning':'error',key:known(a.key,'failed')});
 }
 if(Number.isSafeInteger(saved.pending?.revision)&&saved.pending.revision>state.done){
  const {revision,text,intent}=saved.pending;
  if(!saved.pending.switching)state.pending={revision,text:prefix(text),intent:known(intent,'')};
 }
 return state;
}

// A plan and generation_done acknowledge planning, not successful publication.
export function applyActivity(state,d){
 const {event,revision}=d;
 // Ignore old server receipts replayed from a pre-0.9.1.9 session.
 if(d.stage==='orientation'||d.reason==='orientation')return false;
 const reframed=event==='visual_reset'&&d.reason==='mode_reframe';
 if(event==='state_reset'||event==='world_exited'||reframed){
  const scope=reframed?'mode':event==='world_exited'?'exit':d.kind;
  if(!Object.hasOwn(resetLabels,scope))return false;
  if(scope==='fresh'||scope==='all')Object.assign(state,activityState(),{lateTranscript:null,done:revision});
  if(event==='state_reset')state.pending=null;
  state.notices=[...state.notices.filter(row=>row.group!=='scope'),{group:'scope',key:'scope_'+scope}].slice(-3);
  return true;
 }
 if(event==='visual_reset'&&['all','fresh','world_exit','character','action','clothes','style'].includes(d.reason))return false;
 const noted=notice(state,d);
 if(noted!==null)return noted;
 const pending=state.pending?.revision===revision?state.pending:null;
 function finish(row){
  // Direct voice controls can publish their receipt before the ASR transcript.
  state.lateTranscript=!pending&&event==='system_command'?revision:null;
  state.history.push(row);
  if(state.history.length>5){
   state.older.push(state.history.shift());
   state.older=state.older.slice(-25);
  }
  if(pending)state.pending=null;
  if(Number.isSafeInteger(revision))state.done=Math.max(state.done,revision);
 }
 function alert(kind,key){
  state.alerts.push({kind,key});
  state.alerts=state.alerts.slice(-2);
 }
 switch(event){
 case 'heard':
 case 'user':
 case 'transcript': {
  const text=prefix(d.text);
  if(!d.newerQueued)state.said=text;
  if(event==='transcript'&&Number.isSafeInteger(revision)&&state.lateTranscript===revision){
   state.history.at(-1).text=text;
   state.lateTranscript=null;
  }
  if(event!=='heard'&&revision>state.done){
   state.pending={revision,text,intent:pending?.intent||''};
  }
  break;
 }
 case 'direction':
  if(revision<=state.done)return false;
  state.pending={revision,text:pending?.text||'',intent:known(d.intent,'action')};
  break;
 case 'segment':
  if(!pending||pending.switching||!d.final_segment||d.director_preview)return false;
  finish({text:pending.text,op:pending.intent||'action'});
  break;
 case 'system_command':
  if(d.ok===true){
   finish({...operation(d),text:pending?.text||''});
   break;
  }
  if(d.ok!==false)return false;
  // Failed commands share the rejection path and never enter history.
 case 'error':
  state.lateTranscript=null;
  if(pending)state.pending=null;
  if(Number.isSafeInteger(revision))state.done=Math.max(state.done,revision);
  alert('error',issue(d));
  break;
 case 'request_failed':
  if(!pending)return false;
  state.pending=null;
  alert('error',issue(d));
  break;
 case 'performance_mode':
  if(pending?.intent)return false;
  finish({op:known(d.mode,'action')});
  state.pending=null;
  break;
 case 'voice_error':
 case 'mic_error':
  alert('error',issue(d));
  break;
 case 'warning':
 case 'non_english_visual_warning':
  alert('warning',event==='non_english_visual_warning'||d.code==='non_english_visual_warning'?'visual':'warning');
  break;
 case 'control':
  finish({op:known(d.op,'action'),text:pending?.text||''});
  break;
 case 'cancelled':
  if(d.reason==='playback')finish({op:'playback',text:pending?.text||''});
  else if(state.pending&&revision>=state.pending.revision){
   // A lead switch interrupts old work before acknowledging the new control.
   if(d.reason==='switch'&&pending&&!pending.intent){pending.switching=true;break}
   state.pending=null;
  }
  else return false;
  break;
 default:return false;
 }
 return true;
}

export function lines(state,lang,expanded=false){
 const index={zh:0,en:1,ja:2,ko:3}[lang.split('-')[0]]??1;
 const t=key=>copy[key][index];
 const rows=[];
 if(state.said&&(!expanded||!state.history.length))rows.push(['said',t('said')+state.said]);
 const history=expanded?[...state.older,...state.history]:state.history;
 history.forEach(({op,text,extra},i)=>{
  const latest=i===history.length-1;
  if(expanded&&latest&&state.said)rows.push(['said',t('said')+state.said]);
  const suffix=extra?' · '+(Object.hasOwn(copy,extra)?t(extra):extra):'';
  rows.push([latest?'command':'past',(latest?t('command'):'› ')+(text||t(op)+suffix)]);
 });
 for(const {group,key} of state.notices.slice(expanded?-3:-2)){
  const kind=['missed','retakeFailed'].includes(key)?'error':['busy','reanchorBusy'].includes(key)?'warning':'context';
  rows.push([kind,(group==='reset'?t('context'):'')+t(key)]);
 }
 for(const {kind,key} of state.alerts)rows.push([kind,(kind==='warning'?'⚠ ':'! ')+t(key)]);
 return rows;
}
// Only external controls compete for space with the history panel.
const avoid='#callTools,#stageActions,#takeStatus,#stageRefreshStatus,#stageSwitchStatus,#toolHint,#engineNotice,'+
 '#perfFloat,#directorCast,#systemCommand,#characterPanel,#libraryBar #productionTools,#callStatus,'+
 '#overlay .bottom,#chat,.controls,#joinForm,#connectionNotice #error:not(:empty),#roomWait,'+
 '#phase,#networkQuality,#dialogue,dialog[open]';

const layoutKey='h3-activity-layout-v1';
const clamp=(value,min,max)=>Math.max(min,Math.min(value,max));
function position(box,layout){
 const {x,y,w,h,fold}=layout;
 const stage=document.querySelector('.stage').getBoundingClientRect();
 const view=window.visualViewport;
 const css=getComputedStyle(box);
 const inset=side=>parseFloat(css.getPropertyValue('--hud-'+side))||0;
 if(Number.isFinite(x)&&Number.isFinite(y)){
  const left=(view?.offsetLeft||0)+inset('left')+6,top=(view?.offsetTop||0)+inset('top')+6;
  const width=(view?.width||innerWidth)-inset('left')-inset('right')-12;
  const height=(view?.height||innerHeight)-inset('top')-inset('bottom')-12;
  box.classList.remove('constrained');
  box.style.width=Math.min(width,fold?102:clamp(w,156,720))+'px';
  box.style.height=fold?'':Math.min(height,clamp(h,86,660))+'px';
  box.style.left=(left+clamp(x-left,0,width-box.offsetWidth))+'px';
  box.style.top=(top+clamp(y-top,0,height-box.offsetHeight))+'px';
  box.style.visibility='visible';
  return;
 }
 const x0=Math.max(stage.left,(view?.offsetLeft||0)+inset('left'))+13;
 const row=document.getElementById('callStatus')?.getBoundingClientRect();
 const y0=Math.max(Math.max(stage.top,(view?.offsetTop||0)+inset('top'))+12,(row?.bottom||0)+7);
 const right=Math.min(stage.right,(view?.offsetLeft||0)+(view?.width||innerWidth)-inset('right'))-12;
 const bottom=Math.min(stage.bottom,(view?.offsetTop||0)+(view?.height||innerHeight)-inset('bottom'))-10;
 const limit=Math.min(right-x0,innerWidth*(innerWidth<=640?.62:.38),fold?102:box.classList.contains('empty')?210:360);
 const height=fold?30:35+box.querySelector('#hudHistory').scrollHeight;
 const rects=Array.from(document.querySelectorAll(avoid),el=>el.getBoundingClientRect())
  .filter(r=>r.width&&r.height&&r.bottom>y0&&r.top<bottom&&r.right>x0&&r.left<right);
 // Prefer the full history. With little room between floating controls,
 // allow a shorter scrollable window that still exposes the latest entries.
 let best;
 for(const x of [x0,...rects.map(r=>r.right+7)]){
  for(const y of [y0,...rects.map(r=>r.bottom+7)]){
   if(x<x0||y<y0)continue;
   for(const available of [height,bottom-y,...rects.map(r=>r.top-7-y)]){
    if(available>height||available<Math.min(height,78)||y+available>bottom)continue;
    let width=Math.min(limit,right-x);
    for(const r of rects){
     if(r.bottom+6>y&&r.top-6<y+available&&r.right+6>x)width=Math.min(width,r.left-x-7);
    }
    if(width<Math.min(145,limit)||width<72)continue;
    const score=y-y0+2*(x-x0)+1.5*(limit-width)+6*(height-available);
    if(!best||score<best.score)best={x,y,width,available,score};
   }
  }
 }
 box.style.visibility=best?'visible':'hidden';
 if(best){
  box.style.left=best.x+'px';
  box.style.top=best.y+'px';
  box.style.width=best.width+'px';
  box.style.height=best.available+'px';
  box.classList.toggle('constrained',best.available<height);
 }
}

export function installActivity(){
 const box=document.createElement('div');
 box.id='activityHud';
 box.hidden=true;
 box.setAttribute('translate','no');
 const header=document.createElement('div'),body=document.createElement('div');
 header.className='hudHead';
 body.id='hudHistory';
 function button(id,parent){
  const el=document.createElement('button');
  el.type='button';
  el.id=id;
  parent.append(el);
  return el;
 }
 const grip=button('hudGrip',header),fold=button('hudFold',header);
 fold.setAttribute('aria-controls',body.id);
 box.append(header,body);
 const resizeGrip=button('hudResize',box);
 document.body.append(box);
 let layout={};
 try{
  const saved=JSON.parse(localStorage.getItem(layoutKey));
  if(saved?.fold===true)layout.fold=true;
  if(['x','y','w','h'].every(k=>Number.isFinite(saved?.[k]))){
   const {x,y,w,h}=saved;
   Object.assign(layout,{x,y,w,h,expanded:saved.expanded===true});
  }
 }catch{}
 function save(){
  try{localStorage.setItem(layoutKey,JSON.stringify(layout))}catch{}
 }
 function move(rect,dx,dy,resizing){
  const {x,y,width:w,height:h}=rect;
  if(resizing){
   Object.assign(layout,{x,y,w:w+dx,h:h+dy,expanded:true});
  }else{
   if(!layout.fold)Object.assign(layout,{w,h});
   else if(!layout.w)Object.assign(layout,{w:240,h:184});
   Object.assign(layout,{x:x+dx,y:y+dy});
  }
  position(box,layout);
 }
 for(const handle of [grip,resizeGrip]){
  const resizing=handle===resizeGrip;
  let drag;
  handle.addEventListener('touchstart',e=>{
   if(e.cancelable&&e.touches.length===1)e.preventDefault();
  },{passive:false});
  handle.addEventListener('pointerdown',e=>{
   if(!e.isPrimary||e.button!==0)return;
   handle.setPointerCapture(e.pointerId);
   drag={id:e.pointerId,x:e.clientX,y:e.clientY,rect:box.getBoundingClientRect()};
  });
  handle.addEventListener('pointermove',e=>{
   if(e.pointerId!==drag?.id)return;
   const dx=e.clientX-drag.x,dy=e.clientY-drag.y;
   if(!drag.moved&&Math.hypot(dx,dy)<4)return;
   drag.moved=true;
   move(drag.rect,dx,dy,resizing);
  });
  function settle(){
   const rect=box.getBoundingClientRect();
   layout.x=rect.x;layout.y=rect.y;
   if(!layout.fold){layout.w=rect.width;layout.h=rect.height}
   save();
   paint();
  }
  handle.addEventListener('lostpointercapture',e=>{
   if(e.pointerId!==drag?.id)return;
   if(drag.moved)settle();
   drag=null;
  });
  handle.addEventListener('keydown',e=>{
   const delta={ArrowLeft:[-12,0],ArrowRight:[12,0],ArrowUp:[0,-12],ArrowDown:[0,12]}[e.key];
   if(!delta)return;
   e.preventDefault();e.stopPropagation();
   move(box.getBoundingClientRect(),...delta,resizing);
   settle();
  });
 }
 // Handle a touch tap directly, including browsers suppressing synthesized
 // clicks immediately after a resize gesture. Keep keyboard activation native.
 fold.addEventListener('touchstart',e=>{
  if(e.cancelable&&e.touches.length===1)e.preventDefault();
 },{passive:false});
 fold.addEventListener('pointerup',e=>{
  if(e.pointerType==='touch'&&e.isPrimary&&document.elementFromPoint(e.clientX,e.clientY)===fold)fold.click();
 });
 fold.addEventListener('click',()=>{
  layout.fold=!layout.fold;
  save();paint();
 });
 let state=activityState(),session='',frame=0;
 const storageKey=()=> 'h3-activity-v1:'+session;
 function schedule(){
  if(frame||box.hidden)return;
  frame=requestAnimationFrame(()=>{
   frame=0;
   const atEnd=body.scrollTop+body.clientHeight>=body.scrollHeight-1;
   position(box,layout);
   if(scrollEnd||atEnd)body.scrollTop=body.scrollHeight;
   scrollEnd=false;
  });
 }
 let scrollEnd=false;
 function paint(){
  const lang=document.documentElement.lang;
  const t=(...labels)=>labels[{zh:0,en:1,ja:2,ko:3}[lang.split('-')[0]]??1];
  const rows=lines(state,lang,layout.expanded);
  box.classList.toggle('folded',!!layout.fold);
  box.classList.toggle('expanded',!!layout.expanded);
  grip.textContent=t('历史','History','履歴','기록');
  fold.textContent=layout.fold?'+':'−';
  fold.setAttribute('aria-expanded',String(!layout.fold));
  for(const [control,title] of [
   [grip,t('移动对话历史','Move activity history','履歴を移動','기록 이동')],
   [resizeGrip,t('调整历史面板大小','Resize history','履歴のサイズを変更','기록 크기 조절')],
   [fold,layout.fold?t('展开历史','Expand history','履歴を展開','기록 펼치기'):t('收起历史','Collapse history','履歴を折りたたむ','기록 접기')]
  ]){
   control.title=title;
   control.setAttribute('aria-label',title);
  }
  scrollEnd=true;
  // The v2 workbar can start a recording before the first history entry.
  box.hidden=!rows.length&&!(session&&document.getElementById('historyPanel'));
  box.classList.toggle('empty',!rows.length);
  resizeGrip.hidden=!rows.length;
  body.replaceChildren(...rows.map(([kind,text])=>{
   const line=document.createElement('div');
   line.dataset.kind=kind;
   line.dir='auto';
   line.textContent=text;
   return line;
  }));
  schedule();
 }
 const resize=new ResizeObserver(schedule);
 const changes=new MutationObserver(schedule);
 const watched=new WeakSet();
 function watch(){
  for(const el of document.querySelectorAll(avoid+',.stage,dialog,#connectionNotice,header,#call')){
   if(watched.has(el))continue;
   watched.add(el);
   changes.observe(el,{attributes:true,attributeFilter:['style','class','open','hidden']});
   resize.observe(el);
  }
  schedule();
 }
 watch();
 new MutationObserver(watch).observe(document.body,{childList:true});
 new MutationObserver(paint).observe(document.documentElement,{attributes:true,attributeFilter:['lang']});
 changes.observe(document.documentElement,{attributes:true,attributeFilter:['class','style']});
 for(const target of [window,window.visualViewport])for(const name of ['resize','scroll']){
  target?.addEventListener(name,schedule,{passive:true});
 }

 function attach(id,forget=false){
  if(id===session&&!forget)return;
  let saved;
  try{
   if(session&&(forget||id))sessionStorage.removeItem(storageKey());
   session=id;
   if(id)saved=JSON.parse(sessionStorage.getItem(storageKey()));
  }catch{session=id}
  lastVoiceError=0;
  state=activityState(saved);
  paint();
 }
 let lastVoiceError=0;
 function update(d){
  if(d.event==='voice_error'){
   const now=performance.now();
   if(lastVoiceError&&now-lastVoiceError<800)return;
   lastVoiceError=now;
  }
  if(!applyActivity(state,d))return;
  if(session)try{sessionStorage.setItem(storageKey(),JSON.stringify(state))}catch{}
  paint();
 }
 function voice(d){
  if(d.error||d.game==='error')update({event:'voice_error'});
  else if(d.game==='queued')update({event:'heard',text:d.heard});
  else if(d.deferred)update({event:'heard',text:d.deferred});
  else if(d.text&&!d.ignored){
   // The command at the head of the game queue can be older than the latest speech.
   update({event:'transcript',text:d.text,revision:d.revision,newerQueued:d.game==='sent'&&d.queued>0});
  }
  if(d.control==='state_reset'&&d.kind==='home')update({event:'cancelled',revision:d.revision});
 }
 return {attach,update,voice};
}
