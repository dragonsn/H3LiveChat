(() => {
 'use strict';
 const role=window.h3Account=document.querySelector('meta[name=h3-role]').content;
 document.documentElement.dataset.access=role;
 const guest=role==='guest';
 async function check(){
  try{
   const response=await fetch('/api/account',{cache:'no-store'});
   if(response.status===401)location.replace('/_gate_login?reason=access_ended');
   else if(response.ok&&(await response.json()).role!==role)location.reload();
  }catch{/* Retry after connectivity returns. */}
 }
 setInterval(check,8000);
 window.addEventListener('pageshow',event=>{if(event.persisted)location.reload()});
 document.addEventListener('DOMContentLoaded',()=>{
  const {label,translate}=window.callUI;
  const t=(cn,en)=>translate(cn,en,en,en);
  const signOut=['退出','Sign out','サインアウト','로그아웃'];
  const manager=['访问管理','Access manager','アクセス管理','접근 관리'];
  const make=(tag,text='')=>{
   const el=document.createElement(tag);el.textContent=text;return el;
  };
  const notice=make('div');notice.setAttribute('role','status');
  const action=(text,run)=>{
   const el=make('button',text);el.type='button';
   el.onclick=async()=>{
    el.disabled=true;
    try{await run()}catch{notice.textContent=t('操作失败，请检查设置或重试。','Request failed. Check settings and retry.')}
    finally{el.disabled=false}
   };
   return el;
  };
  const logout=()=>location.assign('/_gate_logout');
  const open=action('',async()=>{
   if(guest){
    if(confirm(translate('退出将结束访问并开始冷却。','Sign out and start the cooldown?',
     'サインアウトしてクールダウンを開始しますか？','로그아웃하고 대기 시간을 시작할까요?')))logout();
    return;
   }
   modal.showModal();await refresh();
  });
  open.id='accountMenu';
  label(open,...(guest?signOut:manager));
  document.body.append(open);
  if(guest)return;
  open.setAttribute('aria-haspopup','dialog');
  open.setAttribute('aria-controls','accountAdmin');
  const modal=make('dialog');modal.id='accountAdmin';modal.setAttribute('aria-labelledby','adminHeading');
  document.body.append(modal);
  const header=make('header'),heading=make('strong');
  heading.id='adminHeading';
  label(heading,...manager);
  header.append(heading);
  for(const [names,run] of [
   [['刷新','Refresh','更新','새로고침'],refresh],[signOut,logout],
   [['关闭','Close','閉じる','닫기'],()=>modal.close()]
  ]){
   const button=action('',run);
   label(button,...names);
   header.append(button);
  }
  const once=make('section');once.hidden=true;
  function clear(){once.hidden=true;once.replaceChildren()}
  modal.onclose=clear;
  const section=title=>{
   const el=make('section');el.append(make('h3',title));return el;
  };
  const api=async(path,method='GET',data)=>{
   const res=await fetch('/api/admin/'+path,{method,headers:{'Content-Type':'application/json'},body:JSON.stringify(data)});
   if(!res.ok)throw Error();
   return res.json();
  };
  const input=(type,value='')=>{
   const el=make('input');el.type=type;el.value=value;return el;
  };
  const field=(label,control)=>{
   const el=make('label',label);el.append(control);return el;
  };
  const select=options=>{
   const el=make('select');
   for(const [value,label] of options)el.add(new Option(label,value));
   return el;
  };
  const date=value=>value?new Date(value*1000).toLocaleString():'—';
  const roles={guest:t('访客','Guest'),admin:t('管理员','Admin')};
  const states={active:t('有效','Active'),expired:t('已过期','Expired'),revoked:t('已撤销','Revoked')};
  function editor(parent,key){
   const row=make('div');row.className='keyEditor';
   const expiry=select([...(key?[['keep',t('不更改','Keep')]]:[]),['0',t('永不过期','Never')],
    ['1','1h'],['24','1d'],['168','7d'],['720','30d'],['custom',t('自定义','Custom')]]);
   const time=input('datetime-local'),minutes=input('number',key?.minutes??'');
   minutes.placeholder=t('全局','Global');minutes.min=1;minutes.max=1440;
   const windowField=field(t('访问分钟','Minutes'),minutes);
   const custom=field(t('本地时间','Local time'),time);
   expiry.onchange=()=>{custom.hidden=expiry.value!=='custom'};expiry.onchange();
   const type=select(Object.entries(roles)),label=input('text');label.maxLength=100;
   if(!key){
    type.onchange=()=>{expiry.value=type.value==='guest'?'168':'0';expiry.onchange();windowField.hidden=type.value==='admin'};
    type.onchange();
    row.append(field(t('备注','Label'),label),field(t('角色','Role'),type));
   }else windowField.hidden=key.role!=='guest';
   row.append(field(t('到期','Expiry'),expiry),custom,windowField);
   const save=action(key?t('保存','Save'):t('创建密钥','Create key'),async()=>{
    const data={guest_session_minutes:windowField.hidden||!minutes.value?null:Number(minutes.value)};
    if(expiry.value!=='keep'){
     data.expires=expiry.value==='custom'?new Date(time.value).getTime()/1000:
       Number(expiry.value)?Math.floor(Date.now()/1000)+3600*Number(expiry.value):null;
     if(data.expires!==null&&!Number.isFinite(data.expires))throw Error();
    }
    if(key)await api('keys/'+key.id,'PATCH',data);
    else{
     const result=await api('keys','POST',{...data,label:label.value,role:type.value});
     clear();
     if(modal.open){
      const secret=input('text',result.key);secret.readOnly=true;secret.autocomplete='off';
      secret.onclick=()=>secret.select();
      once.append(field(t('仅显示一次，请立即保存','Shown once. Save now.'),secret),
        action(t('复制','Copy'),async()=>{secret.select();await navigator.clipboard.writeText(secret.value)}),
        action(t('隐藏','Dismiss'),clear));
      once.hidden=false;modal.scrollTop=0;
     }
     label.value='';
    }
    await refresh();
   });
   if(!key)save.id='adminCreate';
   row.append(save);parent.append(row);
   if(key)row.append(action(t('撤销','Revoke'),async()=>{
    if(!confirm(t('立即撤销此密钥？','Revoke this key now?')))return;
    await api('keys/'+key.id,'DELETE');await refresh();
   }));
  }
  const create=section(t('新密钥','New key'));editor(create);
  const sessions=section(t('在线会话','Active calls')),list=make('div');
  sessions.append(list,action(t('终止当前对话','End guest calls'),async()=>{
   await api('terminate','POST');await refresh();
  }),action(t('接管并创建我的会话','Take over and start my call'),async()=>{
   const call=await api('takeover','POST');
   if(window.h3?.session===call.id){modal.close();return}
   const name=call.library==='public'?'h3-text-session':'h3-reference-session';
   localStorage.setItem(name,call.id);sessionStorage.setItem(name,call.id);location.reload();
  }));
  const settings=section(t('访客规则','Guest policy')),fields=make('div');fields.className='keyEditor';
  const values={};
  for(const [key,title] of Object.entries({guest_session_minutes:t('访问分钟','Window (min)'),cooldown_base:t('冷却分钟','Base (min)'),
    cooldown_multiplier:t('倍率','Multiplier'),cooldown_max:t('上限分钟','Cap (min)'),timezone:t('时区','Time zone')})){
   values[key]=input(key==='timezone'?'text':'number');fields.append(field(title,values[key]));
  }
  fields.append(action(t('保存规则','Save policy'),async()=>{
   await api('settings','PATCH',Object.fromEntries(Object.entries(values).map(([k,el])=>[k,k==='timezone'?el.value:Number(el.value)])));
   await refresh();
  }));
  settings.append(fields);
  const keys=section(t('密钥列表','Keys')),rows=make('div');keys.append(rows);
  modal.append(header,notice,once,sessions,create,settings,keys);
  async function refresh(){
   const [cfg,all,live]=await Promise.all(['settings','keys','sessions'].map(path=>api(path)));
   notice.textContent='';list.replaceChildren();rows.replaceChildren();
   for(const [k,el] of Object.entries(values))el.value=cfg[k];
   if(!live.length)list.append(make('p',t('暂无通话','No calls')));
   for(const call of live){
    const row=make('p',roles[call.role]+' · '+call.id+' · '+call.mode+' · '+call.key_id.slice(0,8));
    if(call.role==='guest')row.append(action(t('终止','End'),async()=>{
     await api('terminate?sid='+call.id,'POST');await refresh();
    }));
    list.append(row);
   }
   for(const key of all){
    const el=make('article');
    el.append(make('strong',[key.label||key.id.slice(0,8),roles[key.role],states[key.status]].join(' · ')),
     make('p',[key.id.slice(0,8),t('创建 ','Created ')+date(key.created),t('上次访问 ','Last used ')+date(key.last_used),
               t('访问次数 ','Uses ')+key.uses,t('到期 ','Expires ')+date(key.expires)].join(' · ')));
    if(key.status!=='revoked')editor(el,key);
    rows.append(el);
   }
  }
 });
})();
