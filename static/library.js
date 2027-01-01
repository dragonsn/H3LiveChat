// Shared by the standard and full-screen layouts on the same service.
export async function resizePhoto(file){
 if(!file.size||!['image/jpeg','image/png','image/webp'].includes(file.type))throw Error('invalid_photo');
 if(file.size>10*1024*1024)throw Error('photo_too_large');
 const url=URL.createObjectURL(file),image=new Image();
 try{
  image.src=url;
  await image.decode().catch(()=>{throw Error('invalid_photo')});
  // Browser natural dimensions and drawImage both honor EXIF orientation.
  const w=image.naturalWidth,h=image.naturalHeight;
  if(!w||!h||Math.max(w,h)>4096)throw Error('invalid_photo');
  const scale=Math.min(1920/Math.max(w,h),1080/Math.min(w,h));
  if(scale>=1)return file;
  // Do not turn an animated or mislabeled upload into a valid still by resizing it.
  const bytes=new DataView(await file.arrayBuffer());
  if(file.type==='image/png'){
   if(bytes.getUint32(0)!==0x89504e47)throw Error('invalid_photo');
   for(let i=8;i+12<=bytes.byteLength;i+=12+bytes.getUint32(i)){
    const chunk=bytes.getUint32(i+4);
    if(chunk===0x6163544c)throw Error('invalid_photo'); // acTL
    if(chunk===0x49444154)break; // IDAT
   }
  }else if(file.type==='image/webp'){
   if(bytes.getUint32(8)!==0x57454250||
      (bytes.getUint32(12)===0x56503858&&(bytes.getUint8(20)&2)))throw Error('invalid_photo');
  }else if(bytes.getUint16(0)!==0xffd8)throw Error('invalid_photo');
  const canvas=document.createElement('canvas');
  canvas.width=Math.max(1,Math.round(w*scale));
  canvas.height=Math.max(1,Math.round(h*scale));
  const ctx=canvas.getContext('2d');
  ctx.imageSmoothingQuality='high';
  ctx.drawImage(image,0,0,canvas.width,canvas.height);
  const png=await new Promise(resolve=>canvas.toBlob(resolve,'image/png'));
  if(!png||png.size>10*1024*1024)throw Error('invalid_photo');
  return new File([png],'portrait.png',{type:png.type});
 }finally{URL.revokeObjectURL(url)}
}

export function installLibrary(call){
 const {player,connection,mark,rawApi,sendText,attachLibrary,inReply}=call;
 const {label,translate}=window.callUI;
 const $=id=>document.getElementById(id);
 const top=document.querySelector('#overlay .top');
 document.body.insertAdjacentHTML('beforeend', `  <dialog id="libraryChooser" aria-labelledby="libraryTitle" aria-describedby="libraryHelp">
    <h2 id="libraryTitle">Choose a character library</h2>
    <p id="libraryHelp">This browser remembers your choice. Switching changes the engine for everyone on this service.</p>
    <button id="choosePublic" type="button" autofocus><strong>Public characters</strong><small>Default library · FL2VA</small></button>
    <button id="choosePrivate" type="button"><strong>Custom characters</strong><small>Portrait and voice references · Ref2VA</small></button>
    <section id="photoLibrary" hidden aria-labelledby="photoTitle">
      <h3 id="photoTitle"></h3>
      <div id="photoList"></div>
      <details id="photoCreate">
        <summary id="photoNew"></summary>
        <form id="photoForm">
          <label><span id="photoImageLabel"></span>
            <input type="file" id="photoImage" required accept="image/jpeg,image/png,image/webp">
          </label>
          <label><span id="photoNameLabel"></span>
            <input type="text" id="photoName" required autocomplete="off" maxlength="80">
          </label>
          <label><span id="photoVoiceLabel"></span>
            <input type="file" id="photoVoice" accept=".mp3,.wav,.m4a,.ogg,audio/mpeg,audio/wav,audio/mp4,audio/ogg">
          </label>
          <button type="button" id="photoClear" hidden></button>
          <small id="photoInfo"></small>
          <button type="submit" id="photoSave"></button>
        </form>
      </details>
      <p id="photoStatus" role="status" aria-live="polite"></p>
    </section>
    <section id="tempCharacter" aria-labelledby="tempTitle">
      <h3 id="tempTitle"></h3>
      <p id="tempHelp"></p>
      <button id="tempSelect" type="button" hidden>
        <img id="tempPortrait" loading="lazy" alt="" width="42" height="50">
        <strong id="tempName"></strong><small id="tempAction"></small>
      </button>
      <input type="file" id="tempFile" accept="image/jpeg,image/png,image/webp" hidden>
      <button id="tempUpload" type="button" aria-describedby="tempHelp tempFormats">
        <svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
          <path d="M12 16V4m-5 5 5-5 5 5M4 15v4a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-4"/>
        </svg><span></span>
      </button>
      <small id="tempFormats">JPG · PNG · WebP &nbsp; ≤ 10 MB &nbsp; ≤ 4096 × 4096</small>
      <p id="tempStatus" role="status" aria-live="polite"></p>
      <button id="tempRetry" type="button" hidden></button>
    </section>
    <button id="libraryCancel" type="button" hidden>Cancel</button>
  </dialog>
  <section id="libraryBar">
    <button type="button" id="libraryButton" aria-haspopup="dialog">Choose library</button>
    <div id="libraryFeedback"><span id="libraryStatus" role="status" aria-live="polite"></span>
    <span id="queueCount" hidden></span>
    <button type="button" id="libraryRetry" hidden>Retry</button></div>
  </section>
`);
 if(top)top.insertBefore($('libraryBar'),$('gear'));
 else document.querySelector('main header').after($('libraryBar'));
 let engineReady=false,queuePaused=false,changingLibrary=false;
 let tempBusy=false,pendingTemp=null,retryTemp=null,catalogVersion=0;
 // The browser remembers a preference, while the server owns the live library.
 // A peer's transition is followed once, without writing back our preference.
 async function submit(text){
  if(!text?.trim())return;
  const mode=destination||(pendingTemp?'private':call.library);
  if(!mode)return;
  if(call.ended&&!changingLibrary){
   player.unlock();
   deferInput(text,mode);
   await selectLibrary(mode);return;
  }
  if(pending||changingLibrary||tempBusy||!engineReady||dispatching||queued[mode].length){
   player.unlock();
   deferInput(text,mode);return;
  }
  try{await sendText(text)}
  catch(e){
   if(e.status!==409)throw e;
   deferInput(text,mode);
   await followLibrary();
  }
 }
 const chooser=$('libraryChooser'), preferenceKey='h3.library';
 const pause=ms=>new Promise(resolve=>setTimeout(resolve,ms));
 let wakeSwitch=null;
 function waitForLibrary(serial){
  // A completion event can advance the next check. Only HTTP commits the switch.
  return new Promise(resolve=>{
   const finish=()=>{clearTimeout(timer);wakeSwitch=null;resolve()};
   const timer=setTimeout(finish,350);
   wakeSwitch=state=>{if(state&&state.serial===serial&&!state.target)finish()};
  });
 }
 const validMode=mode=>mode==='public'||mode==='private';
 let destination=null, retryMode=null, serial=-1, dispatching=false;
 const queued={public:[],private:[]};
 for(const mode of Object.keys(queued)){
  try{
   const saved=JSON.parse(sessionStorage.getItem('h3.pending.'+mode));
   if(Array.isArray(saved))queued[mode]=saved.filter(t=>typeof t==='string');
  }catch{}
 }
 let pending=null,catalogRequest=0,pickOrder=0;
 const picker=installCharacterPicker({top,selectRole,refresh:refreshCharacters,rawApi});
 // Fullscreen hides the normal header. Keep the same chooser and picker.
 const stageLibrary=document.createElement('button'),stageRole=document.createElement('button');
 stageLibrary.type=stageRole.type='button';
 stageLibrary.id='stageLibrary';stageRole.id='stageRole';
 label(stageLibrary,'库','Cast','一覧','목록');
 label(stageRole,'角色','Role','役','역할');
 stageLibrary.onclick=()=> $('libraryButton').click();
 stageRole.onclick=()=> $('characterButton').click();
 const stageStatus=document.createElement('span');
 stageStatus.id='stageSwitchStatus';
 stageStatus.setAttribute('role','status');
 $('stageActions')?.prepend(stageLibrary,stageRole,stageStatus);
 new MutationObserver(()=>{stageStatus.textContent=$('libraryStatus').textContent})
   .observe($('libraryStatus'),{childList:true,characterData:true,subtree:true});
 new MutationObserver(()=>{
  picker.update();
  paintPhotos();
  if(!call.library||changingLibrary)return;
  queueStatus(call.library);
 }).observe(document.documentElement,{attributes:true,attributeFilter:['lang']});
 function switchStatus(){
  picker.status(pending?'pending':'');
 }
 function showRole(id,name){
  picker.role(id,name);

  if(id&&!call.characters.some(c=>c.id===id))refreshCharacters();
 }
 function finishSwitch(){
  if(!pending)return;
  pending=null;
  switchStatus();
 }
 async function loadCharacters(){
  const request=++catalogRequest;
  try{
   const data=await rawApi('/api/characters',undefined,'GET','no-store');
   if(request!==catalogRequest)return;
   if(!Array.isArray(data))throw Error('Invalid character catalog');
   // Keep the same array used for role labels and player setup.
   if(call.library==='public'&&data.some(c=>c.reference_mode))throw Error('Character library changed');
   call.characters.splice(0,call.characters.length,...data);
   picker.catalog(data);
   paintTemp();
  }catch(e){
   if(request===catalogRequest)picker.catalog(null);
   throw e;
  }
 }
 function refreshCharacters(){
  if(call.library&&!changingLibrary&&connection.state.status==='online'){
   loadCharacters().catch(()=>mark('character_refresh_failed'));
  }
 }
 const names={private:['定制角色','Custom','カスタム','커스텀'],public:['公共角色','Public characters','公開キャラクター','공개 캐릭터']};
 const shortNames={private:['定制','Custom','カスタム','커스텀'],public:['公共','Public','公開','공개']};
 function libraryName(mode){return translate(...(names[mode]||names.public))}
 function showLibraryButton(mode){
  stageRole.hidden=!validMode(mode);
  const variants=top?shortNames:names;
  label($('libraryButton'),...(variants[mode]||variants.public).map(name=>name+' ▾'));
 }
 function queueStatus(mode){
  try{sessionStorage.setItem('h3.pending.'+mode,JSON.stringify(queued[mode]))}catch{}
  switchStatus();
  const waiting=Object.keys(queued).filter(key=>queued[key].length);
  $('queueCount').hidden=!waiting.length;
  $('queueCount').textContent=translate('已排队','Queued','待機中','대기 중')+' · '+
   waiting.map(key=>libraryName(key)+' '+queued[key].length).join(' / ');
 }
 function deferInput(text,mode){
  queued[mode].push(text);
  queueStatus(mode);
  mark('library_queued',{mode,count:queued[mode].length});
 }
 async function flushInput(){
  // An autonomous game never becomes idle. Once attached, send queued
  // controls through the same serial planner as newly typed controls.
  if(pending||dispatching||changingLibrary||tempBusy||!call.sid||call.ended||connection.state.status!=='online')return;
  const mode=call.library,list=queued[mode];
  if(!list?.length||!engineReady||queuePaused)return;
  if(player.performanceMode!=='game'&&inReply()&&!call.canPlanDialogue?.())return;
  const item=list[0];
  const order=pickOrder;
  dispatching=true;
  try{
   const result=await sendText(item);
   if(order!==pickOrder)return;
   if(result===false)return; // Attachment changed before the POST.
   list.shift();queueStatus(mode);
  }catch(e){
   if(e.status===409){
    try{await followLibrary()}catch(error){queuePaused=true;libraryError(mode,error.message)}
   }
   else{queuePaused=true;libraryError(mode,e.message)}
  }finally{
   dispatching=false;
  }
 }
 const file=$('tempFile'),tempButton=$('tempSelect');
 const currentTemp=()=>call.library==='private'&&player.characters.find(c=>c.temporary);
 const invalidPhoto='请选择一张 JPG、PNG 或 WebP 静态图片，长宽均不超过 4096 像素。';
 label($('tempTitle'),'单图临时角色');
 label($('tempName'),'临时角色');
 label($('tempRetry'),'重试','Retry','再試行','다시 시도');
 label($('tempHelp'),'只保留一位临时角色。再次上传会替换原照片，并切换到定制角色库（Ref Mode）。');
 function tempStatus(message='',error=false){
  $('tempStatus').classList.toggle('failed',error);
  label($('tempStatus'),message);
 }
 const t=(zh,en)=>translate(zh,en,en,en);
 const photoForm=$('photoForm');
 label($('photoTitle'),'图片角色','Photo characters','写真キャラクター','사진 캐릭터');
 label($('photoNew'),'新建图片角色','Create a photo character','写真から作成','사진으로 만들기');
 label($('photoImageLabel'),'照片 · JPG / PNG / WebP，最长边 4096 像素','Photo · JPG / PNG / WebP, up to 4096 px');
 label($('photoNameLabel'),'名字 · 1–40 个字符','Name · 1–40 characters');
 label($('photoVoiceLabel'),'参考声音（可选）· MP3 / WAV / M4A / OGG','Optional voice · MP3 / WAV / M4A / OGG');
 label($('photoInfo'),'不上传音频则只用图片，无参考声音。音频需为单人说话 5–30 秒，有效语音至少 3 秒。每个文件不超过 10 MB。保存到服务器，同一服务的定制库用户可见。','Without audio only the picture is used. One speaker, 5–30 seconds, at least 3 seconds of speech. Up to 10 MB each. Saved on this server for all Custom library users.');
 label($('photoClear'),'移除音频','Remove audio','音声を削除','오디오 제거');
 $('photoVoice').onchange=()=>{$('photoClear').hidden=!$('photoVoice').files.length};
 $('photoClear').onclick=()=>{$('photoVoice').value='';$('photoClear').hidden=true;photoStatus()};
 label($('photoSave'),'保存角色','Save character','保存','저장');
 function photoStatus(text='',failed=false){
  $('photoStatus').textContent=text;
  $('photoStatus').classList.toggle('failed',failed);
 }
 function paintPhotos(){
  const visible=call.library==='private',list=$('photoList');
  $('photoLibrary').hidden=!visible;
  list.replaceChildren();
  if(!visible){
   photoForm.reset();photoStatus();$('photoCreate').open=false;
   return;
  }
  $('photoClear').hidden=!$('photoVoice').files.length;
  for(const input of photoForm.elements)input.disabled=tempBusy;
  const entries=call.characters.filter(c=>c.photo).reverse();
  for(const entry of entries){
   const row=document.createElement('button'),img=new Image(42,50);
   const name=document.createElement('strong'),state=document.createElement('small');
   const selected=player.character===entry.id;
   row.type='button';row.disabled=tempBusy||selected;
   row.setAttribute('aria-pressed',String(selected));
   img.alt='';img.loading='lazy';
   img.src='/api/characters/'+encodeURIComponent(entry.id)+'/portrait?thumb=1&v='+entry.portrait_hash;
   name.textContent=entry.name;
   state.textContent=(entry.has_voice?t('有参考声音','Voice'):t('仅图片','Photo only'))+' · '+
    (selected?t('当前角色','Selected'):t('选择','Select'));
   row.append(img,name,state);list.append(row);
   row.onclick=()=>selectTemp(entry);
  }
 }
 photoForm.onsubmit=async event=>{
  event.preventDefault();
  if(tempBusy||changingLibrary||call.library!=='private')return;
  const name=$('photoName').value.trim(),voice=$('photoVoice').files[0],image=$('photoImage').files[0];
  if(!name||[...name].length>40)return photoStatus(t('请输入 1–40 个字符的名字。','Enter a name of 1–40 characters.'),true);
  if(voice?.size>10*1024*1024)return photoStatus(t('音频不能超过 10 MB。','Audio exceeds 10 MB.'),true);
  tempBusy=true;paintTemp();photoStatus(t('正在处理照片并保存…','Preparing photo and saving…'));
  const controller=new AbortController(),timer=setTimeout(()=>controller.abort(),60000);
  try{
   const form=new FormData();
   form.append('file',await resizePhoto(image));form.append('name',name);
   if(voice)form.append('voice',voice);
   if(call.library!=='private'||changingLibrary)return;
   const res=await fetch('/api/characters/photos',{method:'POST',body:form,signal:controller.signal});
   const item=await res.json();
   if(!res.ok||!item.photo)throw Error(item.detail);
   if(call.library!=='private')return;
   putTemp(item);photoForm.reset();$('photoCreate').open=false;
   $('photoList').scrollTop=0;
   photoStatus(t('已保存。点击角色即可切换。','Saved. Select the character to switch.'));
  }catch(e){
   const errors={
    invalid_name:t('名字无效，请使用 1–40 个可见字符。','Use 1–40 visible characters.'),
    duplicate_name:t('这个名字已被使用，请换一个。','Name already in use.'),
    photo_limit:t('图片角色已达到 64 个上限。','Limit of 64 photo characters reached.'),
    photo_too_large:t('照片不能超过 10 MB。','Photo exceeds 10 MB.'),
    invalid_photo:t(invalidPhoto,'Use a still JPG, PNG or WebP up to 4096 px.'),
    invalid_voice:t('音频无法解码，请更换文件。','Could not decode this audio.'),
    unsupported_voice:t('请选择 MP3、WAV、M4A 或 OGG 音频。','Choose MP3, WAV, M4A or OGG.'),
    voice_duration:t('音频时长需为 5–30 秒。','Audio must be 5–30 seconds long.'),
    voice_speech:t('需要清晰的单人录音，至少 3 秒有效语音。','Use a clear recording with at least 3 seconds of speech from one person.'),
    voice_unavailable:t('服务器暂时无法验证声音，可移除音频后保存。','Voice validation unavailable. Remove audio to save without it.'),
    photo_save_failed:t('服务器无法保存，请检查存储路径和剩余空间。','Check server storage path and free space.')
   };
   photoStatus(errors[e.message]||t('保存未确认，请重新打开角色库检查。','Save not confirmed. Reopen the library to check.'),true);
  }finally{clearTimeout(timer);tempBusy=false;paintTemp()}
 };
 function paintTemp(){
  paintPhotos();
  const entry=currentTemp(),selected=entry&&player.character===entry.id;
  tempButton.hidden=!entry;
  if(entry){
   const image=$('tempPortrait'),url='/api/characters/'+encodeURIComponent(entry.id)+'/portrait?preview=1&v='+entry.portrait_hash;
   if(image.getAttribute('src')!==url)image.src=url;
   tempButton.setAttribute('aria-pressed',String(selected));
   label($('tempAction'),selected?'当前角色':'选择此角色');
  }else $('tempPortrait').removeAttribute('src');
  label($('tempUpload').querySelector('span'),entry?'更换照片':'上传照片创建临时角色');
  $('tempRetry').hidden=!retryTemp;
  for(const id of ['choosePublic','choosePrivate','tempSelect','tempUpload','tempRetry','libraryCancel'])$(id).disabled=tempBusy;
  $('tempCharacter').setAttribute('aria-busy',String(tempBusy));
 }
 function putTemp(entry){
  if(!(entry?.temporary||entry?.photo)||call.library!=='private')return;
  const cast=player.characters,idx=cast.findIndex(c=>c.id===entry.id);
  if(idx<0)cast.push(entry);
  else cast[idx]=entry;
  catalogVersion++;catalogRequest++;
  picker.catalog(cast);
  paintTemp();
 }
 async function refreshTemp(){
  if(call.library!=='private')return;
  const version=catalogVersion,session=call.sid;
  try{
   const cast=await rawApi('/api/characters',undefined,'GET','no-store');
   if(version===catalogVersion&&call.sid===session&&call.library==='private'&&Array.isArray(cast)&&
      cast.every(c=>c.reference_mode)&&JSON.stringify(call.characters)!==JSON.stringify(cast)){
    call.characters.splice(0,call.characters.length,...cast);
    picker.catalog(cast);paintTemp();
   }
  }catch{/* A live catalog event or a later opening can still refresh the card. */}
 }
 async function uploadPhoto(photo){
  if(!photo||tempBusy||changingLibrary)return;
  if(!file.accept.split(',').includes(photo.type)||!photo.size)return tempStatus(invalidPhoto,true);
  if(photo.size>10*1024*1024)return tempStatus('照片不能超过 10 MB。',true);
  tempBusy=true;paintTemp();tempStatus('正在上传照片…');
  const form=new FormData(),controller=new AbortController();
  try{form.append('file',await resizePhoto(photo))}
  catch{tempBusy=false;paintTemp();return tempStatus(invalidPhoto,true)}
  const timer=setTimeout(()=>controller.abort(),60000);
  let entry;
  try{
   const res=await fetch('/api/characters/temp',{method:'POST',body:form,signal:controller.signal});
   if(!res.ok){
    tempStatus(({400:invalidPhoto,415:invalidPhoto,413:'照片不能超过 10 MB。',409:'角色库正在切换，请稍后重试。'})[res.status]||'照片上传失败，请重试。',true);
    return;
   }
   entry=await res.json();
   if(!entry?.temporary||!entry.portrait_hash)throw Error('Invalid catalog entry');
  }catch{tempStatus('照片上传失败，请重试。',true);return}
  finally{clearTimeout(timer);tempBusy=false;paintTemp()}
  await selectTemp(entry);
 }
 async function selectRole(entry){
  if(!entry||changingLibrary)return;
  if(!call.sid||call.ended){
   if(entry.temporary||entry.photo)return selectTemp(entry);
   const mode=call.library;
   if(!mode||!await selectLibrary(mode)||call.library!==mode)return;
  }
  if(entry.photo&&$('performanceMode')?.dataset.mode!=='dialogue'){
   showChooser();photoStatus(t('请先切回对话模式。','Switch to dialogue mode first.'),true);return;
  }
  const order=++pickOrder, id=call.sid, token=call.attachment;
  const current=()=>order===pickOrder&&id===call.sid&&token===call.attachment&&!call.ended;
  pending=entry;
  chooser.close();
  queued[call.library].length=0;queueStatus(call.library);
  $('libraryRetry').hidden=true;
  $('libraryStatus').textContent=t('正在切换','Switching')+' · '+entry.name;
  try{player.unlock()}catch{}
  try{
   call.interrupt();
   const endpoint=entry.photo||entry.temporary?'select-temp':'settings';
   const result=await rawApi('/api/sessions/'+id+'/'+endpoint+'?attachment='+encodeURIComponent(token),
     {library:call.library,portrait_hash:entry.portrait_hash,character:entry.id,character_name:entry.typed,order});
   if(!current())return;
   call.selected(result);
   $('libraryStatus').textContent='';
  }catch(e){
   if(!current())return;
   call.selected(null);
   $('libraryStatus').textContent=entry.typed&&e.status===404?t('未找到角色','Character not found'):
    entry.typed&&e.status===409?t('角色不明确或会话已变化，请重新选择','Ambiguous name or session changed. Choose again.'):
    t('角色切换失败，请重新选择','Switch failed. Choose again.');
   mark('character_failed',{status:e.status});
   refreshCharacters();
  }finally{
   if(order===pickOrder){
    if(!current()&&player.rolePending)call.selected(null);
    finishSwitch();paintTemp();
   }
  }
 }
 async function selectTemp(entry){
  if(!entry||tempBusy||changingLibrary)return;
  if(entry.photo&&call.library!=='private')return;
  if(entry.photo&&$('performanceMode')?.dataset.mode!=='dialogue'){
   showChooser();photoStatus(t('请先切回对话模式。','Switch to dialogue mode first.'),true);return;
  }
  if(call.library==='private'&&call.sid&&!call.ended)return selectRole(entry);
  tempBusy=true;pendingTemp=entry;retryTemp=null;paintTemp();
  try{
   if(call.library!=='private'||!engineReady||call.ended||!call.sid){
    tempStatus('照片已保存，正在切换到定制角色库…');
    if(!await selectLibrary('private')){
     retryTemp=entry;
     showChooser();tempStatus('照片已保存，Ref Mode 尚未就绪。请重试切换。',true);
     return;
    }
   }
   tempBusy=false;paintTemp();
   await selectRole(entry);
  }catch(e){
   showChooser();
   if(entry.photo)photoStatus(t('请确认处于普通对话模式，并重新选择角色。','Check dialogue mode and select again.'),true);
   else tempStatus([404,409].includes(e.status)?'照片或通话已更换，请重新选择临时角色。':'暂时无法选择临时角色，请重试。',true);
  }finally{pendingTemp=null;tempBusy=false;paintTemp()}
 }
 $('tempUpload').onclick=()=>file.click();
 $('tempRetry').onclick=()=>selectTemp(retryTemp);
 file.onchange=()=>{const photo=file.files[0];file.value='';uploadPhoto(photo)};
 tempButton.onclick=()=>selectTemp(currentTemp());
 function showChooser(){
  if(window.h3Account==='guest')return libraryError('public',translate('请重试','Please retry'));
  picker.close(false);
  tempStatus();photoStatus();paintTemp();refreshTemp();
  $('libraryCancel').hidden=!call.library;
  label($('libraryCancel'),'取消','Cancel','キャンセル','취소');
  label($('choosePublic').querySelector('small'),'默认角色库 · FL2VA','Default library · FL2VA','標準ライブラリ · FL2VA','기본 라이브러리 · FL2VA');
  label($('choosePrivate').querySelector('small'),'肖像和声音参考 · Ref2VA','Portrait and voice references · Ref2VA','画像と音声を参照 · Ref2VA','이미지 및 음성 참조 · Ref2VA');
  label($('libraryTitle'),'选择角色库','Choose a character library','キャラクターを選択','캐릭터 선택');
  label($('libraryHelp'),'浏览器会记住你的选择。切换引擎会影响所有在线用户。',
   'This browser remembers your choice. Switching changes the engine for everyone on this service.',
   '選択をブラウザに保存します。エンジンは全員で共有します。','이 브라우저가 선택을 기억합니다. 모든 사용자가 엔진을 공유합니다.');
  for(const [id,zh,en,ja,ko] of [['choosePublic','公共角色','Public characters','公開キャラクター','공개 캐릭터'],['choosePrivate','定制角色','Custom characters','カスタムキャラクター','커스텀 캐릭터']]){
   label($(id).querySelector('strong'),zh,en,ja,ko);
  }
  if(!chooser.open)chooser.showModal();
 }
 function libraryError(mode,detail){
  retryMode=mode;
  label($('libraryRetry'),'重试','Retry','再試行','다시 시도');
  $('libraryRetry').hidden=false;
  $('libraryStatus').textContent=libraryName(mode)+' · '+detail;
  mark('library_error',{mode,detail});
 }
 function progress(state={}){
  const labels={
   cancelling:translate('正在取消当前任务','Cancelling current work'),
   validating:translate('正在校验模型','Checking model files'),
   releasing:translate('正在释放渲染资源','Releasing render resources'),
   stopping:translate('正在释放引擎','Releasing the current engine'),
   restoring:translate('正在恢复原引擎','Restoring the previous engine'),
   loading:translate('正在加载引擎','Loading engine')
  };
  const step=labels[state.phase]||translate('正在切换角色库','Switching libraries');
  const seconds=Math.floor(state.loading?.elapsed_s??state.elapsed_s??0);
  const message=step+' · '+libraryName(state.target||destination)+' · '+seconds+'s';
  $('libraryStatus').textContent=message;
  $('roomWaitTitle').textContent=step;
  $('roomWaitElapsed').textContent=libraryName(state.target||destination)+' · '+seconds+'s';
  $('roomWait').hidden=!!player.hasFrame||!!call.sid;
 }
 async function selectLibrary(choice,observed=null){
  if(changingLibrary)return false;
  const wasVacant=picker.current===null;
  retryTemp=null;
  changingLibrary=true;destination=choice;queuePaused=false;
  ++catalogRequest;
  picker.close(false);
  if(choice!==call.library)picker.reset();
  chooser.close();
  $('libraryButton').disabled=true;
  $('libraryRetry').hidden=true;
  $('enginePanel').inert=$('debugPanel').inert=true;
  if($('join'))$('join').disabled=true;
  call.setChanging(changingLibrary);
  progress();
  try{
   if(call.sid&&!call.ended&&call.library!==choice){
    ++pickOrder;finishSwitch();call.interrupt(true);
   }
   const deadline=performance.now()+155000;
   function checkDeadline(){
    if(performance.now()>deadline)throw Error(t('引擎切换超时，请重试','Engine switch timed out. Retry.'));
   }
   let state=observed||await rawApi('/api/library',{mode:choice});
   if(window.h3Account==='guest'&&state.startup_error){
    throw Error(state.startup_error==='Administrator in session'?
     translate('管理员正在通话，请稍后重试。','An administrator is in a call. Try again later.'):
     translate('公共模型暂不可用，请稍后重试。','Public model unavailable. Try again later.'));
   }
   while(state.target){
    checkDeadline();
    progress(state);
    await waitForLibrary(state.serial);
    state=await rawApi('/api/library',undefined,'GET','no-store');
   }
   serial=state.serial;
   const failed=state.mode!==choice;
   if(window.h3Account!=='guest'&&!observed&&!failed){
    try{localStorage.setItem(preferenceKey,choice)}catch{}
   }
   if(!observed&&failed&&!call.library&&state.error){
    try{localStorage.setItem(preferenceKey,state.mode)}catch{}
   }
   showLibraryButton(state.mode);
   engineReady=state.ready;
   const reuse=state.mode===call.library&&call.sid&&!call.ended&&state.ready;
   if(!reuse){
    pending=null;
    picker.reset(state.preset);
    switchStatus();
   }
   let timer;
   try{
    await Promise.race([attachLibrary(state),new Promise((_,reject)=>{
     timer=setTimeout(()=>reject(Error(t('通话连接超时，请重试','Call connection timed out. Retry.'))),25000);
    })]);
   }finally{clearTimeout(timer)}
   if(reuse){
    picker.reset(player.character||state.preset,wasVacant);
    picker.catalog(call.characters);
    switchStatus();
    await loadCharacters().catch(()=>mark('character_refresh_failed'));
   }
   $('roomWait').hidden=true;
   // A cold public session loads in the background while its idle clip plays.
   while(!engineReady&&call.sid&&!call.ended){
    checkDeadline();
    state=await rawApi('/api/library',undefined,'GET','no-store');
    if(state.target||state.mode!==call.library)break;
    if(state.startup_error&&!state.loading)throw Error(state.startup_error);
    engineReady=state.ready;
    if(!engineReady){progress({...state,phase:'loading'});await pause(450)}
   }
   showLibraryButton(call.library);
   $('libraryStatus').textContent='';
   if(failed&&!observed)libraryError(choice,state.error||translate('其他用户已切换角色库','Another caller changed the library.'));
   mark('library_attached',{mode:call.library,serial});
   queueStatus(call.library);
   paintTemp();
   return !failed&&engineReady&&call.library===choice&&!!call.sid&&!call.ended;
  }catch(e){
   if(call.library&&choice!==call.library){
    picker.reset(player.character,wasVacant);
    picker.catalog(call.characters);
    switchStatus();
   }
   libraryError(choice,e.message);
   return false;
  }finally{
   changingLibrary=false;destination=null;
   $('roomWait').hidden=true;
   $('libraryButton').disabled=false;
   $('enginePanel').inert=$('debugPanel').inert=false;
   if($('join'))$('join').disabled=call.joining||!call.library;
   call.setChanging(changingLibrary);
   flushInput();
  }
 }
 async function followLibrary(state){
  if(changingLibrary){wakeSwitch?.(state);return}
  if(call.ended||!call.library)return;
  state??=await rawApi('/api/library',undefined,'GET','no-store');
  if(changingLibrary||state.serial<serial)return;
  if(state.target||state.mode!==call.library)selectLibrary(state.target||state.mode,state);
  else if(state.ready)engineReady=true;
 }
 chooser.oncancel=e=>{if(!call.library||tempBusy)e.preventDefault()};
 $('libraryCancel').onclick=()=>chooser.close();
 $('libraryButton').onclick=showChooser;
 $('libraryRetry').onclick=()=>retryTemp?selectTemp(retryTemp):selectLibrary(retryMode);
 $('choosePublic').onclick=()=>selectLibrary('public');
 $('choosePrivate').onclick=()=>selectLibrary('private');
 setInterval(flushInput,200);
 let preferred;
 try{preferred=localStorage.getItem(preferenceKey)}catch{}
 if(window.h3Account==='guest')preferred='public';
 if(validMode(preferred))selectLibrary(preferred);
 else {
  // A first visit follows the running library without switching other calls.
  rawApi('/api/library',undefined,'GET','no-store').then(state=>{
   if(!call.library&&!changingLibrary)selectLibrary(state.target||state.mode,state);
  }).catch(showChooser);
 }
 return {submit,followLibrary,deferInput,loadCharacters,showRole,finishSwitch,putTemp,get pendingTemp(){return pendingTemp}};
}

// Presentation only. The library owns the queue and the session owns the role.
function installCharacterPicker({top,selectRole,refresh,rawApi}){
 const $=id=>document.getElementById(id);
 const t=(zh,en)=>window.callUI.translate(zh,en,en,en);
 $('libraryButton').insertAdjacentHTML('afterend',`
  <button type="button" id="characterButton" hidden aria-haspopup="dialog"
          aria-controls="characterPanel" aria-expanded="false">
   <span id="characterCaption"></span><span id="characterStatus" role="status"></span>
   <span id="characterName"></span><span aria-hidden="true">▾</span>
  </button>`);
 document.body.insertAdjacentHTML('beforeend',`
  <div id="characterPanel" role="dialog" hidden>
   <div class="characterSearch">
    <input id="characterFilter" role="combobox" aria-autocomplete="list" aria-expanded="false"
           aria-controls="characterList" autocomplete="off" autocapitalize="off" spellcheck="false">
    <button type="button" id="characterClose">×</button>
   </div>
   <div id="characterList" role="listbox"></div>
   <label id="tierSetting" hidden>
    <span id="tierLabel"></span>
    <select id="expressionTier">
     <option value="reserved"></option><option value="natural" selected></option><option value="expressive"></option>
    </select>
   </label>
   <div id="tierFeedback" role="status"></div>
   <div id="characterHint" role="status"></div>
  </div>`);
 const button=$('characterButton'),panel=$('characterPanel'),input=$('characterFilter'),list=$('characterList');
 if(top){
  $('roleName').before(button);
  panel.classList.add('onVideo');
 }
 let entries=[],matches=[],cursor=-1,current='',fallback='',status='',loaded=false,failed=false;
 const tier=$('expressionTier');
 let savingTier=false;
 tier.onchange=async()=>{
  const id=current,value=tier.value;
  if(savingTier||status||$('tierSetting').hidden)return;
  savingTier=tier.disabled=true;
  $('tierFeedback').textContent='';
  try{
   const result=await rawApi('/api/characters/'+encodeURIComponent(id)+'/expression',{expression_tier:value});
   const role=entries.find(c=>c.id===id);
   if(role)role.expression_tier=result.expression_tier;
   if(id===current)$('tierFeedback').textContent=t('已保存','Saved');
  }catch{
   if(id===current)$('tierFeedback').textContent=t('保存失败，请重试','Save failed. Try again.');
  }finally{
   savingTier=false;
   update();
   refresh();
  }
 };
 const display=c=>c.temporary?window.callUI.translate('\u4e34\u65f6\u89d2\u8272'):t(c.name||c.prompt_name,c.prompt_name||c.name);
 function update(){
  if(button.hidden)return;
  const title=window.callUI.translate('选择角色','Choose character','キャラクターを選択','캐릭터 선택');
  const role=entries.find(c=>c.id===current);
  // A vacant lead keeps the picker available, with no selected pack or tier.
  const name=current===null?window.callUI.translate('主角空缺','No lead','主役不在','주연 미지정'):
   role?display(role):fallback||current||'…';
  $('tierSetting').hidden=!role?.expression_tier||!!role.temporary||!!role.photo;
  $('tierLabel').textContent=t('表情','Expression')+' · '+name;
  tier.options[0].textContent=t('内敛','Reserved');
  tier.options[1].textContent=t('自然','Natural');
  tier.options[2].textContent=t('张扬','Expressive');
  tier.disabled=savingTier||!!status;
  tier.value=role?.expression_tier||'natural';
  const hint=status==='pending'?t('切换中','Switching'):
   failed?t('重试','Retry'):!loaded?t('加载中','Loading'):!entries.length?t('暂无可切换角色','No characters'):'';
  $('characterName').textContent=name;
  $('characterCaption').textContent=title;
  $('characterStatus').textContent=hint;
  button.title=[title,name,hint].filter(Boolean).join(' · ');
  button.setAttribute('aria-label',button.title);
  button.setAttribute('aria-disabled',String(!loaded&&!failed));
  panel.setAttribute('aria-label',title);
  list.setAttribute('aria-label',title);
  input.placeholder=t('搜索姓名、别名或 ID','Search name, alias or ID');
  input.setAttribute('aria-label',input.placeholder);
  $('characterClose').setAttribute('aria-label',t('关闭','Close'));
  if(!panel.hidden)render(true);
 }
 function highlight(index){
  list.children[cursor]?.classList.remove('highlight');
  cursor=index;
  const row=list.children[cursor];
  if(!row){input.removeAttribute('aria-activedescendant');return}
  row.classList.add('highlight');
  input.setAttribute('aria-activedescendant',row.id);
  row.scrollIntoView({block:'nearest'});
 }
 const normalize=value=>value.normalize('NFKC').trim().replace(/\s+/g,' ').toLowerCase();
 const directorInput=()=>window.h3Account!=='guest'&&$('performanceMode')?.dataset.mode==='director';
 const keys=c=>[c.id,c.name,c.name?.split('·')[0],c.prompt_name,...(c.aliases||[])].filter(Boolean).map(normalize);
 let navigated=false;
 function render(keep=false){
  if(!keep)navigated=false;
  const query=normalize(input.value);
  const previous=keep?matches[cursor]?.id:null;
  matches=entries.filter(c=>keys(c).some(value=>value.includes(query)));
  list.replaceChildren();
  for(const [i,c] of matches.entries()){
   const row=document.createElement('div');
   row.id='characterOption'+i;
   row.setAttribute('role','option');
   row.setAttribute('aria-selected',String(c.id===current));
   const name=document.createElement('strong'),detail=document.createElement('small');
   name.textContent=display(c);
   const base=!c.reference_mode||c.reference_mode==='text';
   const kind=base?t('公共 · 文字','Public · text'):t('参考','Reference');
   detail.textContent=[...new Set([kind,c.name,c.prompt_name,...(c.aliases||[]),c.id])]
    .filter(value=>value&&value!==name.textContent).join(' · ');
   row.title=name.textContent+' · '+detail.textContent;
   row.append(name,detail);
   row.onclick=()=>select(c);
   list.append(row);
  }
  $('characterHint').textContent=failed?t('刷新失败，重新打开可重试','Refresh failed. Reopen to retry.'):
   directorInput()&&query&&!matches.some(c=>keys(c).includes(query))?
    t('按回车使用输入的名字，或点选列表中的角色','Press Enter to use the typed name or choose a listed role'):
   matches.length?'':query?t('输入完整姓名、别名或 ID，按回车选择','Enter a full name, alias or ID and press Enter'):
   t('暂无可切换角色','No characters available');
  position();
  const index=matches.findIndex(c=>c.id===(previous||current));
  highlight(matches.length?Math.max(0,index):-1);
 }
 function position(){
  if(panel.hidden)return;
  const anchor=document.documentElement.classList.contains('stage-only')?$('stageRole'):button;
  const rect=anchor.getBoundingClientRect(),view=window.visualViewport;
  const height=view?.height||innerHeight,y=view?.offsetTop||0;
  const width=view?.width||innerWidth,x=view?.offsetLeft||0;
  const sheet=width<540||rect.bottom-y>height-200;
  const start=sheet?y+10:Math.max(y+10,rect.bottom+6);
  panel.style.setProperty('--panel-width',(width<540?width-20:360)+'px');
  panel.style.setProperty('--panel-left',Math.max(x+10,Math.min(rect.left,x+width-panel.offsetWidth-10))+'px');
  panel.style.setProperty('--panel-top',start+'px');
  panel.style.setProperty('--panel-bottom',(y+height-10)+'px');
  list.querySelector('.highlight')?.scrollIntoView({block:'nearest'});
 }
 function close(focus=true){
  if(panel.hidden)return;
  panel.hidden=true;
  $('tierFeedback').textContent='';
  button.setAttribute('aria-expanded','false');
  input.setAttribute('aria-expanded','false');
  input.removeAttribute('aria-activedescendant');
  input.value='';
  list.replaceChildren();
  matches=[];
  cursor=-1;
  if(focus)button.focus({preventScroll:true});
 }
 function select(entry){
  close();
  if(entry&&(entry.id!==current||status||$('libraryStatus').textContent))selectRole(entry);
 }
 function open(){
  if(button.hidden||button.getAttribute('aria-disabled')==='true')return;
  panel.hidden=false;
  button.setAttribute('aria-expanded','true');
  input.setAttribute('aria-expanded','true');
  render();
  input.focus({preventScroll:true});
  refresh();
 }
 button.onclick=()=>panel.hidden?open():close();
 button.onkeydown=e=>{
  if(['ArrowDown','ArrowUp'].includes(e.key)){e.preventDefault();open()}
 };
 input.oninput=()=>render();
 panel.onkeydown=e=>{
  if(e.isComposing)return;
  if(e.key==='Escape'){e.preventDefault();close();return}
  if(e.target!==input)return;
  if(e.key==='Enter'){
   e.preventDefault();
   const query=normalize(input.value);
   const literal=directorInput()&&!matches.some(c=>(c.photo||c.temporary)&&keys(c).includes(query));
   if(window.h3Account!=='guest'&&!navigated&&query&&(literal||!matches.length||matches.some(c=>!c.photo&&!c.temporary&&keys(c).includes(query)))){
    return select({typed:input.value.trim(),name:input.value.trim()});
   }
   if(!matches.length)return;
   if(query&&!navigated&&matches.length>1){
    const exact=matches.filter(c=>keys(c).includes(query));
    if(exact.length===1)return select(exact[0]);
    $('characterHint').textContent=t('匹配到多个角色，请输入唯一 ID 或选择一行','Multiple matches. Enter a unique ID or select a row.');
    return;
   }
   select(matches[cursor]);
  }
  if(['ArrowDown','ArrowUp'].includes(e.key)&&matches.length){
   e.preventDefault();
   navigated=true;
   highlight((cursor+(e.key==='ArrowDown'?1:-1)+matches.length)%matches.length);
  }
 };
 $('characterClose').onclick=()=>close();
 document.addEventListener('click',e=>{
  if(!panel.hidden&&!panel.contains(e.target)&&!button.contains(e.target))close();
 },true);
 document.addEventListener('focusin',e=>{
  if(!panel.hidden&&!panel.contains(e.target)&&!button.contains(e.target))close(false);
 });
 for(const target of [window,window.visualViewport]){
  target?.addEventListener('resize',position);
  target?.addEventListener('scroll',position);
 }
 return {
  close,update,
  reset(preset,vacant=false){
   close(false);
   button.hidden=!preset;
   current=vacant?null:preset||'';fallback=status='';
   loaded=failed=false;entries=[];
   button.title='';
   button.removeAttribute('aria-label');
   $('characterName').textContent=$('characterStatus').textContent=$('characterHint').textContent='';
   update();
  },
  catalog(data){
   if(button.hidden)return;
   if(data){
    const next=data.filter(c=>c.id&&(c.prompt_name||c.name));
    // A late refresh must not reset scroll, focus or a pointer press.
    if(loaded&&!failed&&JSON.stringify(next)===JSON.stringify(entries))return;
    loaded=true;
    entries=next;
   }
   failed=!data;
   update();
  },
  role(id,name){
   if(id!==current)$('tierFeedback').textContent='';
   current=id;fallback=name;update();
  },
  get current(){return current},
  status(value){if(status!==value){status=value;update()}}
 };
}
