import {installCamera,cameraNotice} from './director-camera.js?v=0912';
import {floating} from './director-edit.js?v=20270101-playback';
// Session events own the roster. This view never requests a picture or changes media.
const labels={
 M1:['男一','M1','男性1','남1'], M2:['男二','M2','男性2','남2'],
 F1:['女一','F1','女性1','여1'], F2:['女二','F2','女性2','여2'],
 lead:['主演','Lead','主役','주연'],
};
const errors={
 cast_busy:['请等当前镜头播放完再调整演员','Wait for the take to finish','再生終了後に変更してください','재생 후 변경하세요'],
 pose_cast:['需要两位带照片的演员，换演员前请解除构图','Use two portrait actors. Clear blocking before recasting.','写真付きの二人が必要です。変更前に解除してください','사진이 있는 두 배우가 필요합니다. 변경 전 해제하세요'],
 pose_people:['请用两人清晰可见的图片','Use a clear view of both actors','二人が見える画像を選択','두 배우가 보이는 사진을 선택하세요'],
 pose_missing:['请先导入构图并冻结姿势','Load blocking and freeze the pose first','先にポーズを固定してください','먼저 포즈를 고정하세요'],
 pose_input:['无法提取姿势，请检查图片和本机模型','Check the image and local pose model','画像とモデルを確認してください','이미지와 모델을 확인하세요'],
 prop_crop:['无法可靠截取，请上传道具照片','No clear object. Upload a photo.','小道具の写真を追加してください','소품 사진을 올려 주세요'],
 prop_missing:['未找到道具','Prop not found','小道具がありません','소품을 찾지 못했습니다'],
 prop_limit:['演员及道具最多共 4 张参考图','Up to 4 actor and prop images combined','参照画像は合計4枚まで','참조 이미지 합계 최대 4장'],
 prop_duplicate:['道具名称或图片重复','Duplicate prop name or image','小道具が重複しています','중복된 소품입니다'],
 prop_model:['道具图片需要 Ref2VA','Prop images require Ref2VA','画像には Ref2VA が必要です','Ref2VA가 필요합니다'],
 prop_busy:['请在本次拍摄完成后添加','Finish this take first','撮影の完了をお待ちください','촬영이 끝난 후 시도하세요'],
 invalid_image:['请上传 6 MB 以内的清晰图片','Choose a clear image under 6 MB','6 MB 以下の画像を選択','6 MB 이하 이미지를 선택하세요'],
 restricted_actor:['仅可选择公开预设','Choose a public preset','公開キャストを選択','공개 배역 선택'],
 actor_not_found:['未找到角色','Character not found','キャラクターが見つかりません','캐릭터를 찾을 수 없습니다'],
 invalid_actor:['请输入有效的演员名','Enter a valid actor name','有効な名前を入力してください','유효한 이름을 입력하세요'],
 ambiguous_actor:['角色名不唯一，请使用角色 ID','Ambiguous name. Use the character ID.','同名の候補があります。ID で指定してください','이름이 중복됩니다. ID를 사용하세요'],
 missing_pack:['当前模型没有此角色的参考包','No reference pack for this model','このモデル用の参照素材がありません','이 모델용 참조 팩이 없습니다'],
 slot_occupied:['该角色位已有演员','Slot already occupied','配役済みです','이미 배정된 배역입니다'],
 duplicate_actor:['该演员已在场','Actor already in the cast','すでに出演中です','이미 출연 중입니다'],
 gender_mismatch:['演员性别与角色位不匹配或未确定','Actor does not match the slot or gender is unspecified','性別が不一致または未指定です','배역과 성별이 다르거나 지정되지 않았습니다'],
 cast_full:['演员已满，最多 4 人','Cast full, maximum 4','定員は4名です','최대 4명입니다'],
 invalid_slot:['请指定男一、男二、女一或女二','Choose M1, M2, F1 or F2','男性1・2、女性1・2を指定してください','남1, 남2, 여1, 여2 중 지정하세요'],
 empty_slot:['该角色位为空','Empty slot','空き枠です','빈 배역입니다'],
 no_lead:['主角空缺，请添加男一或女一，或重新选角','No lead. Add M1 or F1, or choose a character.','主役不在。男性1か女性1を追加してください','주연이 없습니다. 남1 또는 여1을 추가하세요'],
 invalid_volume:['音量应为 0–100 的整数','Enter a whole percent from 0 to 100','音量は0～100の整数です','음량은 0~100 사이의 정수입니다'],
 invalid_language:['无法切换到该语言','Unsupported language','未対応の言語です','지원하지 않는 언어입니다'],
 invalid_description:['未能解析演员外观','Could not resolve the actor’s appearance','外見を特定できません','외모를 확인할 수 없습니다'],
 stale_cast:['演员表已更新，请重试','Cast changed. Please retry.','配役が変わりました。再試行してください','배역이 바뀌었습니다. 다시 시도하세요'],
 duration_failed:['未能确认段落时长，请重试','Could not confirm take duration. Please retry.','カットの長さを確認できません。もう一度お試しください。','장면 길이를 확인할 수 없습니다. 다시 시도하세요.'],
};
function element(tag,className,text=''){
 const el=document.createElement(tag);
 el.className=className;el.textContent=text;
 return el;
}
export function installCast(session=()=>({})){
 const $=id=>document.getElementById(id);
 const {translate:t}=window.callUI;
 const panel=element('section','director-cast'), notice=element('div','command-notice');
 panel.id='directorCast';panel.hidden=true;
 notice.id='systemCommand';notice.hidden=true;
 notice.setAttribute('role','status');notice.setAttribute('aria-live','polite');
 notice.setAttribute('aria-atomic','true');
 const overlay=$('overlay');
 if(overlay){
  overlay.querySelector('.top').after(panel);
  overlay.querySelector('.bottom').prepend(notice);
 }else{
  $('call').before(panel);
  document.body.append(notice);
 }
 // The toolbar takes this slot when both modules are ready. Keep the actor strip director-only.
 const lensSlot=element('span','toolSlot');
 lensSlot.id='dialogueCamera';
 lensSlot.hidden=true;
 panel.before(lensSlot);
 let cast, timer, director=false, dialogue=true;
 const title=element('div','cast-title');
 let releaseGrip;
 let preferred=null, planned=null, pendingLength=null, durationError=false;
 function lengthState(select){
  select.disabled=!!pendingLength;
  select.value=pendingLength?.value??(preferred||0);
  select.title=pendingLength?t('正在保存段落时长…','Saving take duration…','長さを保存中…','장면 길이 저장 중…'):'';
 }
 function durationControl(){
  const select=element('select','take-length');
  select.id='takeLength';
  select.setAttribute('aria-label',t('段落时长','Take duration','カットの長さ','장면 길이'));
  for(const n of [0,5,10,15,20,25,30]){
   const option=element('option','',n?n+t(' 秒',' s',' 秒',' 초'):t('导演决定','Auto','自動','자동'));
   option.value=n;select.append(option);
  }
  lengthState(select);
  select.onchange=async()=>{
   const {sid,attachment}=session();
   if(!director||!sid||!attachment||pendingLength)return;
   if(durationError)notice.hidden=true;
   // A cast refresh can rebuild the selector before this request finishes.
   const pending=pendingLength={value:select.value};
   lengthState(select);
   const controller=new AbortController(),timer=setTimeout(()=>controller.abort(),10000);
   let failed=false;
   try{
    const res=await fetch('/api/sessions/'+sid+'/director-duration?'+new URLSearchParams({attachment}),{
     method:'POST',headers:{'Content-Type':'application/json'},signal:controller.signal,
     body:JSON.stringify({take_seconds:Number(pending.value)||null})
    });
    if(!res.ok)throw Error();
    const data=await res.json();
    if(pendingLength===pending&&session().attachment===attachment)preferred=data.take_seconds;
   }catch{
    failed=true;
   }finally{
    clearTimeout(timer);
    if(pendingLength===pending){
     pendingLength=null;
     if(director&&session().attachment===attachment){
      if(failed)command({ok:false,error:'duration_failed'});
      else if($('takeLength'))lengthState($('takeLength'));
     }
    }
   }
  };
  return select;
 }
 let camera;
 const dialog=element('dialog','prop-dialog');
 dialog.id='propDialog';
 document.body.append(dialog);
 const views={
  upload:['对齐构图','Match photo','構図を合わせる','구도 맞추기'],
  freeze:['冻结姿势','Freeze pose','ポーズを固定','포즈 고정'],
  match:['原机位','Original view','元の視点','원래 시점'],
  wide:['拉远','Wide','引き','와이드'],close:['推近','Closer','寄り','가까이'],
  side:['斜侧','Side','斜め横','측면'],high:['俯拍','High','俯瞰','하이 앵글'],low:['仰拍','Low','あおり','로우 앵글'],
  clear:['解除构图','Clear blocking','解除','해제']
 };
 const poseTitle=()=>t('双人构图 · 试验','Pair blocking · Beta','二人の構図 · 試験','두 사람 구도 · 실험');
 function editPose(){
  if(dialog.open)dialog.close();
  const {sid,attachment}=session(), state=cast.pose_view;
  if(!sid||!attachment||!state)return;
  const url='/api/sessions/'+sid+'/pose-view?'+new URLSearchParams({attachment});
  const status=element('p','prop-error'), photo=element('input','');
  status.setAttribute('role','status');
  photo.type='file';photo.accept='image/png,image/jpeg,image/webp';photo.id='poseFile';
  async function submit(view){
   const controls=dialog.querySelectorAll('button,input');
   controls.forEach(b=>b.disabled=true);
   try{
    const result=await fetch(url+'&view='+view,{method:'POST',body:view==='upload'?photo.files[0]:null});
    const data=await result.json();
    if(session().attachment!==attachment)return;
    if(!result.ok)throw new Error(data.detail);
    draw(data.cast);
    if(dialog.open && dialog.contains(photo)){
     if(view==='clear')dialog.close();
     else editPose();
    }
   }catch(err){status.textContent=t(...(errors[err.message]||errors.pose_input))}
   finally{controls.forEach(b=>b.disabled=false);upload.disabled=!photo.files.length}
  }
  function action(id,view){
   const btn=element('button','',t(...views[view]));
   btn.id=id;btn.type='button';btn.onclick=()=>submit(view);
   return btn;
  }
  const close=element('button','prop-close','×');
  close.type='button';close.onclick=()=>dialog.close();
  const hint=t('需要两位照片演员。冻结上一镜末帧或导入的姿势。下一镜近似跟随白模，机位和姿势可能偏移。','Use two portrait actors. Freeze the last frame or imported pose. The next take follows the guide approximately.','写真付きの二人が必要です。最終フレームまたは画像を固定。次の撮影ではずれが生じます。','두 배우의 사진이 필요합니다. 마지막 프레임이나 사진을 고정하세요. 다음 촬영은 다를 수 있습니다.');
  dialog.replaceChildren(close,element('h2','',poseTitle()),element('p','',hint));
  if(state.view){
   const img=element('img','pose-preview');
   img.src=url;img.alt=t(...views[state.view]);dialog.append(img);
  }
  const upload=action('poseApply','upload');upload.disabled=true;
  photo.onchange=()=>{upload.disabled=!photo.files.length};
  photo.setAttribute('aria-label',t(...views.upload));
  close.setAttribute('aria-label',t('关闭','Close','閉じる','닫기'));
  dialog.append(photo,upload,action('poseFreeze','freeze'));
  if(state.frozen){
   const group=element('div','pose-angles');
   for(const key of ['match','wide','close','side','high','low']){
    const button=action('pose-'+key,key);
    button.setAttribute('aria-pressed',String(state.view===key));group.append(button);
   }
   dialog.append(group);
  }
  if(state.view)dialog.append(action('poseClear','clear'));
  dialog.append(status);
  if(!dialog.open)dialog.showModal();
 }
 async function editCast(initial){
  if(!director)return;
  if(dialog.open){
   const currentSlot=dialog.querySelector('#actorSlot');
   if(initial&&currentSlot){
    if(currentSlot.disabled)return;
    if(initial!==currentSlot.value){
     currentSlot.value=initial;
     currentSlot.dispatchEvent(new Event('change'));
    }
    if(dialog.classList.contains('folded'))dialog.querySelector('.dragTitle').click();
    dialog.scrollTop=0;
    currentSlot.focus({preventScroll:true});
    return;
   }
   dialog.close();return;
  }
  const {sid,attachment}=session();
  if(!sid||!attachment)return;
  const url='/api/sessions/'+sid+'/director-cast?'+new URLSearchParams({attachment});
  const close=element('button','prop-close','×');
  close.type='button';close.onclick=()=>dialog.close();
  close.setAttribute('aria-label',t('关闭','Close','閉じる','닫기'));
  const header=element('h2','',t('安排演员','Manage cast','配役','배우 관리'));
  header.id='actorTitle';
  const lookup=new AbortController();
  dialog.setAttribute('aria-labelledby',header.id);
  function clearTitle(){
   if(dialog.open&&dialog.contains(header))return;
   lookup.abort();
   dialog.removeEventListener('close',clearTitle);
   // A retry can reuse the title ID before this queued close event arrives.
   if(dialog.open&&dialog.querySelector('#actorTitle'))return;
   if(dialog.getAttribute('aria-labelledby')===header.id)dialog.removeAttribute('aria-labelledby');
  }
  dialog.addEventListener('close',clearTitle);
  const status=element('p','',t('正在加载演员…','Loading cast…','配役を読み込み中…','배우 불러오는 중…'));
  status.setAttribute('role','status');
  const bar=element('div','actorBar');
  bar.append(close,header);
  dialog.replaceChildren(bar,status);
  // Position before show() focuses the close button, or the page jumps to the footer.
  floating(dialog,header,close);
  dialog.show();
  const current=()=>dialog.open&&dialog.contains(header)&&session().attachment===attachment;
  async function request(body){
   const res=await fetch(url,body?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:{signal:lookup.signal});
   const data=await res.json();
   if(!res.ok)throw Error(data.detail);
   return data;
  }
  const fail=err=>{
   if(!current())return;
   status.className='prop-error';
   status.textContent=t(...(errors[err.message]||errors.stale_cast));
  };
  let snapshot;
  const deadline=setTimeout(()=>lookup.abort(),10000);
  try{snapshot=await request()}catch(err){
   if(!current())return;
   status.className='prop-error';
   status.textContent=t('未能加载演员，请重试','Could not load cast. Please retry.','配役を読み込めません。再試行してください。','배우를 불러오지 못했습니다. 다시 시도하세요.');
   const retry=element('button','actor-choice',t('重新加载演员','Reload cast','配役を再読み込み','배우 새로고침'));
   retry.type='button';retry.id='actorRetry';
   retry.onclick=()=>{dialog.close();editCast(initial)};
   dialog.append(retry);
   return;
  }finally{clearTimeout(deadline)}
  if(!current())return;
  status.textContent='';
  // Voice commands can change the roster before this lookup returns.
  if(cast.version>snapshot.cast.version)snapshot.cast=cast;
  else draw(snapshot.cast);
  const slots=snapshot.cast.slots;
  const slot=element('select','actor-field'), name=element('input','actor-field');
  const presetsOnly=window.h3Account==='guest';
  name.readOnly=presetsOnly;
  slot.id='actorSlot';name.id='actorName';name.maxLength=80;name.autocomplete='off';
  for(const key of ['M1','M2','F1','F2']){
   const row=slots[key], opt=element('option','',t(...labels[key])+' · '+(row?display(row):t('空位','Open','空き','비어 있음'))+(row?.lead?' · '+t(...labels.lead):''));
   opt.value=key;slot.append(opt);
  }
  slot.value=initial||[...slot.options].find(o=>!slots[o.value])?.value||'M1';
  name.placeholder=presetsOnly?t('请从下方选择','Choose below','下から選択','아래에서 선택'):t('输入角色名、别名或 ID','Name, alias or ID','名前、別名、ID','이름, 별명 또는 ID');
  const choices=element('div','actor-examples');
  const save=element('button','prop-save'),remove=element('button','actor-remove',t('移除演员','Remove actor','外す','삭제'));
  save.id='actorSave';remove.id='actorRemove';
  function refresh(){
   const occupied=!!slots[slot.value];
   remove.hidden=!occupied;
   save.textContent=name.value.trim()?(occupied?t('替换演员','Replace actor','交代','교체'):t('添加演员','Add actor','追加','추가')):
    (occupied?t('换成临时演员','Replace with guest','ゲストと交代','게스트로 교체'):t('添加临时演员','Add guest','ゲストを追加','게스트 추가'));
   if(presetsOnly){
    save.disabled=!name.value;
    if(!name.value)save.textContent=t('请选择演员','Choose actor','俳優を選択','배우 선택');
   }
   choices.replaceChildren();
   for(const row of snapshot.examples){
    if(!presetsOnly&&![row.id,row.name,...row.aliases].some(x=>x.toLowerCase().includes(name.value.trim().toLowerCase())))continue;
    const pick=element('button','actor-choice',row.name);
    pick.type='button';pick.onclick=()=>{name.value=row.id;refresh()};
    choices.append(pick);
   }
  }
  async function submit(op){
   if(save.disabled&&op!=='remove_actor')return;
   for(const item of [slot,name,save,remove])item.disabled=true;
   try{
    const data=await request({op,slot:slot.value,name:op==='remove_actor'?'':name.value.trim(),version:snapshot.cast.version});
    if(!current())return;
    if(data.cast.version>=cast.version)draw(data.cast);
    if(!data.ok)throw Error(data.error);
    dialog.close();
   }catch(err){fail(err)}
   finally{for(const item of [slot,name,save,remove])item.disabled=false}
  }
  save.onclick=()=>submit(slots[slot.value]?'replace_actor':'add_actor');
  remove.onclick=()=>submit('remove_actor');
  slot.onchange=()=>{name.value='';status.textContent='';refresh()};
  name.oninput=()=>{status.textContent='';refresh()};
  for(const [label,input] of [[t('角色位','Slot','配役','배역'),slot],[t('查找角色','Find actor','役者を検索','배우 검색'),name]]){
   const field=element('label','',label);field.append(input);dialog.append(field);
  }
 dialog.append(choices,element('p','',presetsOnly?'':t('可输入任意名字。优先使用角色库，留空添加临时演员。','Enter any name. Exact matches use the library. Leave blank for a guest.','任意の名前を入力。空欄ならゲストを使用。','이름을 입력하세요. 비워 두면 게스트로 설정됩니다.')),status,save,remove);
  if(!presetsOnly&&$('photoLibrary')&&!$('photoLibrary').hidden){
   const photo=element('button','actor-choice',t('上传照片主角','Upload a photo lead','主役の写真を登録','주연 사진 등록'));
   photo.type='button';photo.id='actorPhoto';
   photo.onclick=()=>{
    dialog.close();
    $('libraryButton').click();
    $('photoCreate').open=true;
    $('photoImage').focus();
   };
   dialog.append(document.createElement('hr'),photo,element('p','',t(
    '照片角色请在对话模式选作主角，再进入导演模式。','Select the photo lead in Dialogue, then return to Director.',
    '対話モードで写真の主役を選択してから監督モードに戻ります。','대화 모드에서 사진 주연을 선택한 다음 감독 모드로 돌아오세요.')));
  }
  refresh();
 }
 function propView(){
  const rows=cast.props||[], wrap=element('div','prop-list');
  const btn=element('button','prop-open',t('道具','Props','小道具','소품')+' '+rows.length+'  ＋');
  btn.type='button';btn.id='propOpen';btn.onclick=editProps;
  const add=element('button','prop-open',t('＋ 演员','＋ Actor','＋ 出演者','＋ 배우'));
  add.type='button';add.id='actorOpen';add.onclick=()=>editCast();
  wrap.append(add,btn);
  wrap.append(durationControl());
  if(planned)wrap.append(element('small','take-plan',t('本段 ','Take ','今回 ','현재 ')+planned+'s'));
  if(cast.camera){
   camera??=installCamera(session,draw);
   wrap.append(camera.openButton(cast.camera));
  }
  if(cast.pose_view){
   const state=cast.pose_view;
   const open=element('button','prop-open',state.view?(state.frozen?'◆ ':'◇ ')+t(...views[state.view]):poseTitle());
   open.type='button';open.id='poseOpen';open.onclick=editPose;wrap.append(open);
  }
  for(const row of rows){
   const item=element('button','prop-item',row.name);
   item.type='button';item.onclick=editProps;item.title=row.name;
   wrap.append(item);
  }
  return wrap;
 }
 function editProps(){
  if(!director)return;
  if(dialog.open)dialog.close();
  const {sid,attachment}=session();
  if(!sid||!attachment)return;
  const url='/api/sessions/'+sid+'/props';
  const heading=element('h2','',t('道具参考','Prop references','小道具の参照','소품 참조'));
  const close=element('button','prop-close','×');
  close.type='button';close.setAttribute('aria-label',t('关闭','Close','閉じる','닫기'));
  close.onclick=()=>dialog.close();
  const used=Object.values(cast.slots).filter(actor=>actor.source==='reference').length+
   (cast.props?.length||0)+(cast.pose_view?.view?1:0);
  const hint=element('p','',t('演员和道具共用参考图','Shared cast and prop images','配役と小道具の参照画像','배우 및 소품 참조 이미지')+' · '+used+'/4');
  hint.id='propCapacity';
  heading.id='propTitle';
  dialog.setAttribute('aria-labelledby',heading.id);
  dialog.addEventListener('close',()=>{
   if(!dialog.open&&dialog.getAttribute('aria-labelledby')===heading.id)dialog.removeAttribute('aria-labelledby');
  },{once:true});
  dialog.replaceChildren(close,heading,hint);
  const name=element('input',''), desc=element('input',''), photo=element('input','');
  name.id='propName';name.maxLength=64;name.required=true;
  desc.id='propDescription';desc.maxLength=220;
  photo.id='propFile';photo.type='file';photo.accept='image/png,image/jpeg,image/webp';
  const status=element('p','prop-error');status.setAttribute('role','status');
  const invalid=t('请输入道具名，避免使用 < > |','Enter a prop name without < > |','< > | を使わずに名前を入力してください','< > | 없이 소품 이름을 입력하세요');
  const current=()=>director&&dialog.open&&dialog.contains(heading)&&session().attachment===attachment;
  async function submit(op,value){
   if(save.disabled||!current())return;
   if(!value.trim()){status.textContent=invalid;name.focus();return}
   const q=new URLSearchParams({attachment,op,name:value.trim(),description:op==='remove'?'':desc.value.trim()});
   const controls=dialog.querySelectorAll('input,button:not(.prop-close)');
   controls.forEach(b=>b.disabled=true);
   status.className='';
   status.textContent=t('正在更新道具…','Updating props…','小道具を更新中…','소품 업데이트 중…');
   try{
    const r=await fetch(url+'?'+q,{method:'POST',body:op==='upload'?photo.files[0]:null});
    const data=await r.json();
    // The shared dialog may already be showing a different actor or prop draft.
    if(!current())return;
    if(!r.ok)throw new Error(data.detail);
    if(data.cast.version>=cast.version)draw(data.cast);
    dialog.close();
   }catch(err){
    if(!current())return;
    status.className='prop-error';
    if(err.message==='invalid_prop')status.textContent=invalid;
    else if(err.message==='prop_limit')status.textContent=t('参考图已满（4/4），请先移除一张','All 4 images are in use. Remove one first.','参照画像は4枚までです。先に1枚削除してください','참조 이미지 4장이 모두 사용 중입니다. 먼저 한 장을 삭제하세요');
    else if(err.message==='invalid_description')status.textContent=t('请检查道具外观描述','Check the prop description','小道具の説明を確認してください','소품 설명을 확인하세요');
    else status.textContent=t(...(errors[err.message]||['道具操作失败，请重试','Could not update props. Please retry.','変更できません。再試行してください','수정 실패. 다시 시도하세요']));
   }finally{controls.forEach(b=>b.disabled=false)}
  }
  for(const row of cast.props||[]){
   const card=element('div','prop-card'), thumb=element('img','');
   thumb.src=url+'/'+row.sha256+'?'+new URLSearchParams({attachment});thumb.alt=row.name;
   const remove=element('button','',t('移除','Remove','削除','삭제'));
   remove.type='button';remove.onclick=()=>submit('remove',row.name);
   card.append(thumb,element('span','',row.name),remove);dialog.append(card);
  }
  for(const [label,input] of [[t('道具名称','Name','名前','이름'),name],[t('外观描述（英文）','Visual description in English','外観（英語）','외형 (영어)'),desc],[t('参考图片（可选）','Optional photo','画像（任意）','사진 (선택)'),photo]]){
   if(input===photo&&window.h3Account==='guest')continue;
   const field=element('label','',label);field.append(input);dialog.append(field);
  }
  const save=element('button','prop-save');
  save.type='button';
  name.oninput=desc.oninput=()=>{status.textContent=''};
  photo.onchange=()=>{status.textContent='';save.textContent=photo.files.length?t('使用上传图片','Use uploaded photo','画像を使用','업로드 사용'):t('自动截取上一镜道具','Extract from last shot','前のカットから抽出','이전 장면에서 추출')};
  photo.onchange();
  save.onclick=()=>submit(photo.files.length?'upload':'frame',name.value);
  dialog.append(status,save);dialog.showModal();
 }
 function count(){return t('演员','Cast','出演者','배우')+' '+cast.count+'/4'}
 function display(actor){
  if(actor.id==='text-lead')return t('自定义','Text Lead','カスタム','사용자');
  if(actor.unnamed)return t('临时演员','Guest actor','ゲスト','게스트');
  return t(actor.zh_name||actor.name,actor.en_name||actor.name,actor.name,actor.name).replace(/\s*·\s*AI\b.*$/i,'');
 }
 function draw(data){
  if(data)cast=data;
  panel.hidden=!director||!cast;
  lensSlot.hidden=!cast?.camera||!(dialogue||(!director&&cast.camera.vehicle));
  lensSlot.querySelector('button')?.remove();
  if(panel.hidden){
   panel.querySelector('#cameraOpen')?.remove();
   if(!lensSlot.hidden){
    camera??=installCamera(session,draw);
    const open=camera.openButton(cast.camera);
    open.title=open.textContent+' · '+open.title;
    open.setAttribute('aria-label',open.title);
    open.setAttribute('aria-controls','cameraDialog');
    open.dataset.queued=String(cast.camera.queued||cast.camera.focus_pending);
    lensSlot.prepend(open);
   }else camera?.close();
   return;
  }
  title.textContent=count();
  panel.setAttribute('aria-label',count());
  const list=element('ul','cast-list');
  if(cast.slots.lead){
   title.append(element('div','cast-name',t(...labels.lead)+' · '+display(cast.slots.lead)),
                element('span','cast-you',t('你','You','あなた','나')));
  }
  for(const slot of ['M1','M2','F1','F2']){
   const actor=cast.slots[slot];
   const item=element('li',actor?.lead?'cast-primary':actor?'cast-filled':'cast-empty');
   item.dataset.slot=slot;
   const name=actor?display(actor):t('空位','Open','空き','비어 있음');
   const text=element('span','cast-name',name);
   item.title=name;
   item.append(element('b','cast-slot',t(...labels[slot])),text);
   if(actor?.lead)item.append(element('span','cast-you',t('你','You','あなた','나')));
   item.tabIndex=0;item.setAttribute('role','button');
   item.onclick=()=>editCast(slot);
   item.onkeydown=e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();editCast(slot)}};
   list.append(item);
  }
  // Keep the grip connected through roster refreshes and voice commands.
  if(!title.isConnected)panel.prepend(title);
  while(title.nextSibling)title.nextSibling.remove();
  panel.append(list,propView());
  if(!cast.lead)panel.append(element('p','cast-vacant',t(...errors.no_lead)));
 }
 function command(event){
  durationError=event.error==='duration_failed';
  draw(event.cast);
  const {slot,op}=event, role=labels[slot]?t(...labels[slot]):'';
  let message;
  if(op==='camera'){
   message=cameraNotice(event);
  }else if(!event.ok){
   message=t(...(errors[event.error]||['无法执行此指令','Could not apply command','指示を実行できません','명령을 실행할 수 없습니다']));
   if(event.name||role)message+=' · '+(event.name||role);
  }else if(op==='switch_lead'){
   message=t('已切换主角','Lead changed','主役を変更','주연 변경')+' · '+event.role_name;
  }else if(op==='pose_view'){
   message=t(...views[event.view]);
  }else if(op==='add_prop'||op==='remove_prop'){
   message=(op==='add_prop'?t('已添加道具','Added prop','小道具追加','소품 추가'):t('已移除道具','Removed prop','小道具削除','소품 제거'))+' · '+event.name;
  }else if(op==='volume'){
   const volume=$('dbgVolume');
   if(volume){volume.value=event.percent;volume.dispatchEvent(new Event('input'))}
   message=t('调整音量至','Volume','音量','음량')+' '+event.percent+'%';
  }else if(op==='language'){
   message=t('切换语言','Language','言語','언어')+' · '+($('language')?.selectedOptions[0]?.textContent||event.target);
  }else{
   const add=op==='add_actor'||op==='replace_actor';
   const name=add?display(cast.slots[slot]):event.removed?display(event.removed):event.name;
   message=add?t('添加 '+name+' 为'+role+'号','Added '+name+' as '+role,role+' に '+name+' を追加',role+'에 '+name+' 추가'):
               t('移除'+role+(slot==='lead'?' ':'号 ')+name,'Removed '+role+' · '+name,role+' を解除',role+' 해제');
   if(op==='replace_actor')message=t('替换','Replaced','交代','교체')+' '+role+' · '+name;
   message+=' · '+count();
  }
  const prefix=event.ok?t('已执行系统指令','Command applied','指示を実行しました','명령 실행 완료'):
                        t('系统指令失败','Command failed','指示を実行できません','명령 실패');
  notice.textContent=prefix+t('：',' · ','：',' · ')+message;
  notice.dataset.result=event.ok?'ok':'error';
  notice.hidden=false;
  clearTimeout(timer);
  timer=setTimeout(()=>{notice.hidden=true},event.ok?4600:7000);
 }
 function mode(value){
  if(director&&value!=='director'&&durationError)notice.hidden=true;
  if(director!==(value==='director'))camera?.close();
  director=value==='director';
  dialogue=value==='dialogue';
  if(!director){
   releaseGrip?.();releaseGrip=null;
   planned=null;dialog.close();
  }else if(!releaseGrip)releaseGrip=floating(panel,title,null,{compact:true});
  const refresh=$('stageRefresh');
  if(refresh&&(director||refresh.hasAttribute('data-held'))){
   refresh.toggleAttribute('data-held',director);
   refresh.disabled=director;
   const labels=director?['导演模式保留末帧，请发下一条指令','Director holds the last frame until your next cue',
                          '次の指示まで最終フレームを保持します','다음 지시까지 마지막 프레임을 유지합니다']:
                         ['重绘这一帧','Redraw this frame','このフレームを再描画','이 프레임 다시 그리기'];
   for(const attr of ['title','aria-label'])window.callUI.label(refresh.getAttributeNode(attr),...labels);
  }
  draw();
 }
 new MutationObserver(()=>{if(!lensSlot.hidden)draw()})
  .observe(document.documentElement,{attributes:true,attributeFilter:['lang']});
 return {draw,command,mode,
         planned(seconds){if(director&&seconds){planned=seconds;draw()}},
         attach(data,length){preferred=length;pendingLength=planned=null;dialog.close();camera?.close();notice.hidden=true;cast=data;draw()}};
}
