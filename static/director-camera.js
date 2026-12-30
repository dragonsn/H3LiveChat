// All actions round-trip through the session. The browser never loads an adapter.
const labels={
 keep:['保持当前构图','Keep current framing','現状維持','현재 구도 유지'],
 front:['正面','Front'],side:['侧面','Side'],back:['背面','Rear'],
 high:['俯拍','High angle'],low:['仰拍','Low angle'],default:['恢复默认机位','Reset to default','既定に戻す','기본 구도 복원'],
 push:['推近','Push in'],pull:['拉远','Pull back'],orbit:['环绕','Short orbit'],
 freeze:['冻结姿势','Freeze pose'],release:['解除冻结','Release pose'],
 reset:['重置','Reset'],undo:['撤销','Undo'],off:['关闭特效','Effects off'],
 frozen:['时间冻结','Frozen World'],orbit360:['子弹时间 360','360 Orbit'],
 bullet:['动作子弹时间','Bullet Time'],camera:['运镜增强','Camera Motion'],
};
const focusLabels={
 focus:['对焦','Focus','フォーカス','초점'],
 point:['拍摄焦点','Subject','被写体','대상'],depth:['景深','Depth of field','被写界深度','심도'],
 rack:['拉焦','Rack focus','ピント送り','초점 이동'],none:['无','None','なし','없음'],
 auto:['自动','Auto','自動','자동'],face:['脸','Face','顔','얼굴'],eyes:['眼睛','Eyes','目','눈'],
 hand:['手','Hand','手','손'],feet:['脚','Feet','足','발'],prop:['道具','Prop','小道具','소품'],
 'full-body':['全身','Full body','全身','전신'],head:['头','Head','頭','머리'],
 shallow:['浅景深','Shallow','浅い','얕게'],deep:['深景深','Deep','深い','깊게'],
 next:['下一镜','Next shot','次のカット','다음 장면'],
};
const points=['auto','face','eyes','hand','feet','prop','full-body'];
const racks=['face_hand','head_feet','prop_face'];
const details={
 frozen:['固定机位，只让一人伸手','Locked camera, one actor reaches'],
 orbit360:['同图首尾，完整环绕约 3 秒','Same still at both ends, 3 s loop'],
 bullet:['触发动作、短弧绕拍、恢复','Action, partial arc, release'],
 camera:['绕到侧后方，视线可能变化','Rear angle, gaze may drift'],
};
const reasons={
 camera_pose:['请在双人构图中换机位或先解除构图','Change view in Pair blocking or clear it first.'],
 camera_model:['当前是 Ref2VA。离线特效需要 FL2VA 和一张 768 × 768 PNG 静帧。','Ref2VA session. Offline effects require FL2VA and a 768 × 768 PNG still.'],
 camera_history:['没有可撤销的设置','No pending change to undo.'],
 camera_disabled:['此服务器未启用相机控制。','Camera controls are disabled on this server.'],
 camera_mode:['请在对话或导演模式中使用相机。','Use Camera in Dialogue or Director mode.','会話または監督モードでカメラを使用してください。','대화 또는 감독 모드에서 카메라를 사용하세요.'],
 stale_cast:['镜头已更新，请重新打开相机','Shot changed. Reopen Camera.'],
 prop_busy:['正在拍摄，请稍后再试','A shot is in progress. Try again when it finishes.'],
};
const text=pair=>window.callUI.translate(pair[0],pair[1],pair[2]||pair[1],pair[3]||pair[1]);
function term(id){
 if(Object.hasOwn(focusLabels,id))return text(focusLabels[id]);
 const match=/^(her|his|[FM][12]'s) (face|eyes|hand|feet|prop|head|full-body)$/.exec(id);
 if(!match)return id;
 const owner=match[1]==='her'?text(['她的','her ','彼女の','그녀의 ']):
  match[1]==='his'?text(['他的','his ','彼の','그의 ']):match[1].slice(0,2)+' ';
 return owner+term(match[2]);
}
const focusSummary=state=>{
 const {target,dof,rack_from:from}=state.focus;
 const owner=state.subject&&points.includes(target)&&target!=='auto'&&target!=='prop'?state.subject+' ':'';
 return term('focus')+' · '+owner+(from?term(from)+' → ':'')+term(target)+' / '+term(dof);
};
const label=id=>text(labels[id]||labels.default);
const element=(tag,cls,copy='')=>{
 const el=document.createElement(tag);el.className=cls;el.textContent=copy;return el;
};
function button(id,copy){
 const btn=element('button','',copy);
 btn.type='button';btn.id=id;return btn;
}
export function cameraNotice(event){
 if(!event.ok)return text(reasons[event.error]||['相机设置失败','Camera setting failed.']);
 const state=event.cast.camera;
 if(/^(focus|dof|rack)(_|$)/.test(event.action))return term('next')+' · '+focusSummary(state);
 if(event.offline)return label(event.action)+text([' · 已选择离线配方，未开始生成',' · Offline recipe selected, no render started']);
 return label(event.action)+(state.queued?text([' · 下一镜',' · Next shot']):'');
}
export function installCamera(session,draw){
 const dialog=element('dialog','camera-dialog');
 dialog.id='cameraDialog';dialog.setAttribute('aria-labelledby','cameraTitle');
 document.body.append(dialog);
 let state,busy=false,last='',unavailable='';
 const title=()=>text(['相机','Camera','カメラ','카메라']);
 const choice=()=>state.selected||(state.queued?state.preset:'keep');
 const selected=()=>state.guide?text(['双人构图','Pair blocking']):label(choice());
 const hint=()=>text(['未选机位时，直接关闭即可保持构图。关闭不会取消待拍机位，选「保持当前构图」可取消。','Close without choosing to keep the view. Closing preserves a queued shot. Choose Keep current framing to cancel it.',
  '選択せず閉じると現状維持。予約の取消は「現状維持」を選択。','선택 없이 닫으면 현재 구도가 유지됩니다. 예약 취소는 현재 구도 유지를 선택하세요.']);
 function render(){
  const close=button('cameraClose','×');close.setAttribute('aria-label',text(['关闭','Close']));
  close.onclick=()=>dialog.close();
  const heading=element('h2','',title());heading.id='cameraTitle';
  const row=element('div','cam-row');
  row.append(heading,element('span','cam-badge',state.model.toUpperCase()),close);
  if(unavailable){
   const reason=element('p','cam-note',text(reasons[unavailable]));
   reason.setAttribute('role','alert');
   dialog.replaceChildren(row,reason);
   return;
  }
  const summary=element('div','cam-summary',(state.queued?text(['下一镜 · ','Next shot · ']):text(['当前 · ','Current · ']))+selected()+
   (state.frozen||state.guide_frozen?'  /  '+label('freeze'):''));
  if(state.focus){
   const focusLine=element('div','cam-focus-summary',(state.focus_pending?term('next')+' · ':'')+focusSummary(state));
   focusLine.id='cameraFocusState';summary.append(focusLine);
  }
  summary.id='cameraState';summary.title=state.current+' · '+hint();
  const status=element('div','cam-result',last);
  status.setAttribute('role','status');
  dialog.replaceChildren(row,summary);
  function action(key,active=false){
   const b=button('camera-'+key,label(key));
   b.title=state.blocked[key]?text(reasons[state.blocked[key]]):labels[key][1];
   b.disabled=busy||!!state.blocked[key];
   b.setAttribute('aria-pressed',String(active));
   b.onclick=()=>request(key);
   return b;
  }
  const presets=element('div','cam-presets');
  for(const key of ['keep','front','side','back','high','low','default','push','pull','orbit']){
   const b=action(key,key===choice());
   if(key==='keep')b.title=hint();
   else if(key!=='default'&&b.textContent!==labels[key][1])b.append(element('small','',labels[key][1]));
   presets.append(b);
  }
  const bar=element('div','cam-row cam-tools');
  bar.append(action(state.frozen||state.guide_frozen?'release':'freeze',state.frozen),action('undo'),action('reset'));
  const note=state.guide?text(reasons.camera_pose):hint()+' '+text(['冻结仅提示演员保持姿势。','Pose hold is a prompt cue.']);
  dialog.append(presets);
  if(state.focus){
   const group=element('fieldset','cam-focus');
   group.append(element('legend','',term('focus')));
   const {target,dof,rack_from:from}=state.focus;
   function choice(id,caption,keys,current,describe,command){
    const field=element('label','',term(caption));
    const menu=element('select','');
    menu.id=id;
    if(!keys.includes(current))menu.add(new Option(describe(current),current,true,true));
    menu.title=describe(current);
    for(const key of keys)menu.add(new Option(describe(key),key,false,key===current));
    menu.disabled=busy||state.guide;
    menu.onchange=()=>request(command(menu.value),id);
    field.append(menu);group.append(field);
   }
   choice('cameraFocusTarget','point',points,target,term,k=>'focus_'+k);
   choice('cameraFocusDepth','depth',['auto','shallow','deep'],dof,term,k=>'dof_'+k);
   const rack=from?from+'_'+target:'none';
   choice('cameraFocusRack','rack',['none',...racks],rack,
    k=>k==='none'?term(k):k.split('_').map(term).join(' → '),
    k=>k==='none'?'rack_off':'rack_'+k);
   dialog.append(group);
  }
  dialog.append(bar,element('p','cam-note',note));
  const fx=element('div','cam-row');
  fx.append(element('h3','',text(['特效 · 离线实验','Effects · Offline lab'])));
  const off=action('off',!state.effect);off.disabled=busy||!state.effect;fx.append(off);
  const effects=element('div','cam-effects');
  for(const key of Object.keys(details)){
   const b=action(key,state.effect===key);
   b.append(element('small','',text(details[key])));
   effects.append(b);
  }
  dialog.append(fx);
  if(state.blocked.orbit360)dialog.append(element('p','cam-note',text(reasons.camera_model)));
  dialog.append(effects);
  if(!state.blocked.orbit360)dialog.append(element('p','cam-note',
   text(['仅下载配方，不影响实时镜头。需独立 FL2VA 环境和 768 × 768 PNG。','Recipe only. No live effect. Requires a separate FL2VA bench and 768 × 768 PNG.'])));
  if(state.effect&&!state.blocked[state.effect]){
   const link=element('a','cam-recipe',text(['下载配方','Save recipe'])+' · '+labels[state.effect][1]);
   link.id='cameraRecipe';link.download='camera.json';
   const spec={format:'h3-camera-v1',model:state.model,effect:state.effect};
   link.href='data:application/json;charset=utf-8,'+encodeURIComponent(JSON.stringify(spec));
   const cmd=element('code','cam-cmd','python scripts/camera_insert.py camera.json LAB COMFY still.png OUTPUT');
   dialog.append(link,cmd);
  }
  dialog.append(status);
 }
 async function request(action,control){
  const {sid,attachment}=session();
  if(busy)return;
  if(!sid||!attachment){unavailable='stale_cast';render();return}
  busy=true;last='';
  if(dialog.open)dialog.querySelectorAll('button:not(#cameraClose),select').forEach(b=>b.disabled=true);
  const params=new URLSearchParams({attachment,version:state.version});
  if(action)params.set('action',action);
  try{
   const response=await fetch('/api/sessions/'+sid+'/camera?'+params,{method:action?'POST':'GET',cache:'no-store'});
   const data=await response.json();
   if(session().attachment!==attachment)return;
   if(!response.ok)throw new Error(data.detail);
   if(action)last=cameraNotice(data);
   if(data.cast.camera.version>=state.version)draw(data.cast);
  }catch(error){
   if(['camera_disabled','camera_mode'].includes(error.message)){
    unavailable=error.message;
   }
   last=text(reasons[error.message]||['相机请求失败，请重试','Camera request failed. Try again.']);
  }finally{
   busy=false;
   if(session().attachment===attachment&&dialog.open){
    render();
    if(action)dialog.querySelector('#'+(control||'camera-'+action)+':enabled')?.focus({preventScroll:true});
   }
  }
 }
 return {
  close:()=>{dialog.close();last=''},
  openButton(data){
   state=data;
   if(dialog.open)render();
   const open=button('cameraOpen',title()+(state.queued?' · '+label(state.preset):'')+
    (state.frozen?' ◆':'')+(state.effect?' • FX':''));
   open.className='prop-open';open.title=selected()+' · '+state.current;open.setAttribute('aria-haspopup','dialog');
   open.onclick=()=>{last=unavailable='';render();dialog.showModal();request()};
   return open;
  }
 };
}
