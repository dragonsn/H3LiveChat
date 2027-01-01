// Keep the original buttons, translations, fullscreen transitions and telemetry handlers.
const $ = id => document.getElementById(id);
const icons = {
  dialogue:'M10 20h2 M15 17v3a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h8a2 2 0 0 1 2 2 M6 16q2-4 6 0 M11 10a2 2 0 1 1-4 0 2 2 0 1 1 4 0 M15 7h7v6h-4l-3 2Z',
  director:'M3 10h18v10H3z M3 10 2 5l18-4 1 5z M7 4l3 4m4-5 3 4 M3 14h18 M9 10l-3 4m10-4-3 4',
  game:'M9 6h6c4-2 6 1 7 9 1 6-2 7-6 2H8c-4 5-7 4-6-2C3 7 5 4 9 6Z M6 12h4m-2-2v4 M15 13h.4m2.2-2h.4',
  library:'M3 4h4v16H3z M10 4v16 M13 5l4-1 4 15-4 1z',
  account:'M14 8a4 4 0 1 1-8 0 4 4 0 0 1 8 0 M2 20a8 6 0 0 1 10-5.8 M18 12l4 1.5v3q0 3-4 5-4-2-4-5v-3Z',
  signOut:'M10 4H4v16h6 M9 12h12m-5-5 5 5-5 5',
  shrink:'M9 4v5H4m11-5v5h5M4 15h5v5m11-5h-5v5',
  expand:'M4 9V4h5m6 0h5v5m0 6v5h-5m-6 0H4v-5',
  refresh:'M19 9a8 8 0 1 0 .4 5 M19 3v6h-6',
  replay:'M4 9a9 9 0 1 1 0 7 M4 4v5h5 M10 9l5 3-5 3z',
  stop:'M5 5h14v14H5z',
  retake:'M4 14 16 2l5 5L9 19l-6 1z M13 5l5 5 M13 21h8',
  cancel:'M5 5l14 14M5 19 19 5',
  camera:'M3 6h4l2-3h6l2 3h4a1 1 0 0 1 1 1v12a1 1 0 0 1-1 1H3a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1Z M16 13a4 4 0 1 1-8 0 4 4 0 1 1 8 0',
  perf:'M3 17a10 10 0 1 1 18 0 M12 15l5-6 M6 13h1m5-6v1 M10 17a2 2 0 1 0 4 0 2 2 0 1 0-4 0',
  resize:'M10 20 20 10m-4 10 4-4'
};
function svg(name) {
  return `<svg aria-hidden="true" viewBox="0 0 24 24" data-icon="${name}"><path d="${icons[name]}"/></svg>`;
}
function title(el, value) {
  el.title = value;
  el.setAttribute('aria-label', value);
}
function control(id, icon) {
  const button = document.createElement('button');
  button.id = id;
  button.type = 'button';
  if (icon) button.innerHTML = svg(icon);
  return button;
}
// Touch devices do not reliably show native button titles.
function explain(tools,badge) {
  const hint=document.createElement('div');
  hint.id='toolHint';
  hint.hidden=true;
  hint.setAttribute('role','status');
  let delay,hide,held;
  function show(el) {
    clearTimeout(hide);
    const host=el.closest('.stage') ? $('stageActions') : document.body;
    host.append(hint);
    const r=el.getBoundingClientRect();
    hint.textContent=el===badge ? window.callUI.translate('H3LiveChat 版本','H3LiveChat version',
      'H3LiveChat バージョン','H3LiveChat 버전')+' '+badge.textContent : el.title;
    hint.hidden=false;
    hint.style.left=Math.max(6,Math.min(r.left,innerWidth-hint.offsetWidth-6))+'px';
    hint.style.top=(r.bottom+hint.offsetHeight+8<innerHeight?r.bottom+6:r.top-hint.offsetHeight-6)+'px';
    hide=setTimeout(()=>hint.hidden=true,2300);
  }
  badge.setAttribute('role','button');
  badge.tabIndex=0;
  badge.onclick=()=>show(badge);
  badge.onkeydown=e=>{
    if(['Enter',' '].includes(e.key)){e.preventDefault();show(badge)}
  };
  tools.addEventListener('pointerdown',e=>{
    clearTimeout(delay);
    held=null;
    hint.hidden=true;
    const button=e.target.closest('button');
    if(e.pointerType==='touch'&&button?.title&&button.id!=='toolsGrip'){
      delay=setTimeout(()=>{held=button;show(button)},480);
    }
  });
  for(const type of ['pointerup','pointercancel','pointermove'])tools.addEventListener(type,()=>clearTimeout(delay));
  tools.addEventListener('click',e=>{
    if(held&&held.contains(e.target)&&e.detail){
      e.preventDefault();e.stopPropagation();
    }
    held=null;
  },true);
}
function install() {
  const stage = $('stageActions'), panel = $('perfPanel');
  const character = $('characterButton');
  const v2 = !!$('overlay'), root = document.documentElement;
  const tools = document.createElement('div');
  tools.id = 'callTools';
  tools.setAttribute('role','group');
  const grip = control('toolsGrip'), perf = control('perfToggle','perf');
  const badge = $('appVersion'), mode = $('performanceMode'), library = $('libraryButton');
  const toggle = $('dbgPerf'), replay = $('stageRefresh'), edit = $('regenerateTake');
  grip.setAttribute('aria-expanded','true');
  perf.setAttribute('aria-controls','perfPanel');
  stage.before(tools);
  // Reparent the picker itself so its status, name and event bindings stay live.
  const shortName = document.createElement('span');
  shortName.className = 'toolCharacter';
  shortName.setAttribute('aria-hidden','true');
  character.prepend(shortName);
  const camera=$('dialogueCamera');
  camera.insertAdjacentHTML('beforeend',svg('camera'));
  tools.append(grip, mode, library, character, camera, perf, stage);
  // Keep call status mounted while the scene fills the viewport.
  const lead=$('roleName'), identity=lead.closest('.identity');
  const status=identity.querySelector('.status') || document.createElement('div');
  status.id='callStatus';
  status.className='status';
  status.append($('connection'), lead, $('phase'), badge);
  identity.append(status);
  const describeLead=()=>{lead.title=lead.textContent};
  new MutationObserver(describeLead).observe(lead,{childList:true,characterData:true,subtree:true});
  describeLead();
  const account=$('accountMenu');
  if (account) tools.append(account);
  if (v2) tools.append($('gear'));
  explain(tools,badge);
  // Translation and the Director timer own button.textContent. Paint icons beside it.
  function decorate(el, getIcon, describe=false) {
    const slot = document.createElement('span');
    slot.className = 'toolSlot';
    el.before(slot);
    slot.append(el);
    let icon;
    function update() {
      const next = getIcon();
      if (next !== icon) {
        slot.querySelector('svg')?.remove();
        slot.insertAdjacentHTML('beforeend',svg(next));
        icon = next;
      }
      if (describe) title(el,el.textContent.trim());
    }
    new MutationObserver(update).observe(el,{childList:true,characterData:true,subtree:true,
      attributes:true,attributeFilter:['data-mode','aria-pressed']});
    update();
  }
  decorate(mode,()=>mode.dataset.mode || 'dialogue',true);
  decorate(library,()=>'library',true);
  if (account) decorate(account,()=>window.h3Account==='guest'?'signOut':'account',true);
  decorate(replay,()=>replay.ariaPressed==='true'?'stop':mode.dataset.mode==='director'?'replay':'refresh');
  decorate(edit,()=>edit.ariaPressed==='true'?'cancel':'retake');
  decorate($('stageFullscreen'),()=>root.classList.contains('stage-only')?'shrink':'expand',true);

  const frame = document.createElement('div');
  frame.id = 'perfFloat';
  const move = control('perfGrip'), resize = control('perfResize','resize');
  move.setAttribute('aria-controls','perfPanel');
  const chip = document.createElement('span');
  chip.setAttribute('aria-hidden','true');
  move.append(chip);
  document.body.append(frame);
  frame.append(panel,move,resize);
  // Mobile browsers may omit the synthetic click immediately after resizing.
  const summary=panel.querySelector('summary');
  let tap;
  summary.addEventListener('touchstart',e=>{
    tap=e.touches.length===1 ? e.touches[0] : null;
  },{passive:true});
  summary.addEventListener('touchend',e=>{
    const point=e.changedTouches[0];
    if(tap && e.cancelable && Math.hypot(tap.clientX-point.clientX,tap.clientY-point.clientY)<6){
      e.preventDefault();
      panel.open=!panel.open;
    }
    tap=null;
  },{passive:false});
  function labels() {
    const t = window.callUI.translate;
    title(tools,t('通话工具栏','Call tools','通話ツール','통화 도구'));
    title(grip,t('拖动工具栏，点按折叠或展开','Drag toolbar, tap to fold or expand','ドラッグで移動、タップで開閉','드래그로 이동, 탭으로 접기 또는 펼치기'));
    title(perf,t('性能数据','Performance metrics','パフォーマンス','성능 정보'));
    shortName.textContent=t('角色','Cast','キャスト','역할');
    chip.textContent=t('性能','Perf','性能','성능');
    const mini=frame.classList.contains('minimized');
    move.setAttribute('aria-expanded',String(!mini));
    title(move,mini
      ? t('拖动性能面板，点按展开','Drag performance panel, tap to expand','ドラッグで移動、タップで展開','드래그로 이동, 탭으로 펼치기')
      : t('拖动性能面板，点按折叠','Drag performance panel, tap to collapse','ドラッグで移動、タップで折りたたむ','드래그로 이동, 탭으로 접기'));
    title(resize,t('调整面板大小','Resize performance panel','サイズ変更','크기 조절'));
  }
  labels();
  new MutationObserver(labels).observe(root,{attributes:true,attributeFilter:['lang']});
  perf.onclick = ()=>toggle.click();
  function syncPanel() {
    frame.hidden = panel.hidden;
    perf.setAttribute('aria-pressed',String(!panel.hidden));
    schedule();
  }

  let saved, key, drag, pending;
  const clamp = (x,lo,hi)=>Math.max(lo,Math.min(x,hi));
  function limits() {
    const v = window.visualViewport, css = getComputedStyle(tools);
    const edge = k=>Math.max(6,parseFloat(css.getPropertyValue('--inset-'+k))||0);
    const x=v?.offsetLeft||0, y=v?.offsetTop||0;
    return {l:x+edge('left'),t:y+edge('top'),r:x+(v?.width||innerWidth)-edge('right'),
      b:y+(v?.height||innerHeight)-edge('bottom')};
  }
  function restore() {
    const next = 'h3.tools.'+(v2?'v2':'standard')+'.'+(innerWidth<600?'phone':innerHeight<500?'wide':'desktop');
    if (key===next) return;
    key=next;
    saved={};
    try {
      const data=JSON.parse(localStorage.getItem(key));
      saved.minimized=data?.minimized===true;
      for (const k of ['bar','panel','size']) {
        if (Array.isArray(data?.[k]) && data[k].length===2 &&
            data[k].every(n=>Number.isFinite(n)&&n>=0&&n<10000)) saved[k]=data[k];
      }
    } catch {}
    frame.classList.toggle('minimized',!!saved.minimized);
    labels();
  }
  function store() {
    try { localStorage.setItem(key,JSON.stringify(saved)); } catch {}
  }
  function place(el,x,y,bounds,avoid='') {
    const w=el.offsetWidth,h=el.offsetHeight;
    const {l,t,r,b}=bounds;
    const left=n=>clamp(n,l,r-w), top=n=>clamp(n,t,b-h);
    x=left(x); y=top(y);
    let clear=true;
    if (avoid) {
      const boxes=Array.from(document.querySelectorAll(avoid),n=>n.getBoundingClientRect())
        .filter(a=>a.width&&a.height&&a.bottom>t&&a.top<b);
      // Prefer the nearest clear edge when releasing a grip beside another control.
      const xs=[x],ys=[y];
      for (const a of boxes) {
        xs.push(left(a.left-w-5),left(a.right+5));
        ys.push(top(a.top-h-5),top(a.bottom+5));
      }
      let best=Infinity,px=x,py=y;
      for (const i of xs) for (const j of ys) {
        const cost=(i-x)**2+(j-y)**2;
        if(cost<best && !boxes.some(a=>a.left<i+w&&a.right>i&&a.top<j+h&&a.bottom>j)){
          best=cost;px=i;py=j;
        }
      }
      clear=Number.isFinite(best);
      x=px;y=py;
    }
    el.style.left=x+'px'; el.style.top=y+'px';
    return clear;
  }
  function size(w,h,b) {
    const height=clamp(h,Math.min(34,b.b-b.t),b.b-b.t);
    frame.style.setProperty('--panel-width',clamp(w,Math.min(96,b.r-b.l),b.r-b.l)+'px');
    frame.classList.toggle('shallow',height<94);
    panel.style.setProperty('--panel-height',height+'px');
  }
  const core='#callStatus,#directorCast,#libraryBar #productionTools,#chat,.controls,#mute,#joinForm,#connection,#language,header h1,.mark';
  function layout() {
    pending=0;
    if (drag||root.classList.contains('stage-only')) return;
    restore();
    const b=limits();
    tools.classList.toggle('moved',!!saved.bar);
    if (saved.bar) {
      const note=$('takeStatus');
      const extra=v2||note.hidden||tools.classList.contains('compact')?0:note.offsetHeight+5;
      place(tools,...saved.bar,{...b,b:b.b-extra},core+(v2?',#takeStatus':''));
    } else tools.style.left=tools.style.top='';
    if (frame.hidden) return;
    size(...(saved.size||[Math.min(272,innerWidth*.7),Math.min(266,innerHeight * (innerHeight<480 ? .245 : .31))]),b);
    const origin=saved.panel||[b.r-frame.offsetWidth-8,Math.max(b.t+60,tools.getBoundingClientRect().bottom+10)];
    const avoid=core+',#callTools,#takeStatus';
    // If rotation or opening the keyboard leaves no space, temporarily fit the panel.
    if(!place(frame,...origin,b,avoid)&&panel.open&&!saved.minimized){
      const w=frame.offsetWidth,h=frame.offsetHeight;
      for(const [width,height] of [[Math.min(w,272),Math.min(h,180)],[Math.min(w,226),96]]){
        size(width,height,b);
        if(place(frame,...origin,b,avoid))break;
      }
    }
  }
  function schedule() {
    if (!pending) pending=requestAnimationFrame(layout);
  }
  function bind(handle,box,kind,tap) {
    let moved=false;
    function adjust(x,y) {
      if(kind==='size'){
        const a=frame.getBoundingClientRect();
        const b=limits();
        size(x,y,{...b,l:a.left,t:a.top});
      }else{
        box.classList.add('moved');
        place(box,x,y,limits());
      }
    }
    function commit() {
      const r=box.getBoundingClientRect();
      if(kind==='size' && r.width<=106 && r.height<=40){
        // Preserve the last useful open size when the corner reaches the chip.
        minimize();
        return;
      }
      saved[kind]=kind==='size'?[r.width,r.height]:[r.x,r.y];
      store();layout();
    }
    // Pointer capture handles the gesture. Suppress synthetic taps and flings after a drag.
    handle.addEventListener('touchstart',e=>{
      if(e.cancelable && e.touches.length===1)e.preventDefault();
    },{passive:false});
    handle.onpointerdown=e=>{
      if (drag||!e.isPrimary||e.button!==0) return;
      moved=false;
      handle.setPointerCapture(e.pointerId);
      const r=box.getBoundingClientRect();
      drag={handle,id:e.pointerId,x:e.clientX,y:e.clientY,
        a:kind==='size'?r.width:r.left,b:kind==='size'?r.height:r.top};
    };
    handle.onpointermove=e=>{
      if(drag?.id!==e.pointerId||drag.handle!==handle)return;
      const dx=e.clientX-drag.x,dy=e.clientY-drag.y;
      if(!moved&&Math.hypot(dx,dy)<5)return;
      moved=true;
      adjust(drag.a+dx,drag.b+dy);
    };
    handle.onpointerup=handle.onpointercancel=handle.onlostpointercapture=e=>{
      if(drag?.id!==e.pointerId||drag.handle!==handle)return;
      drag=null;
      if(moved)commit();
      else if(e.type==='pointerup'&&e.pointerType==='touch'&&tap){
        moved=true;tap();
      }else schedule();
    };
    handle.onclick=e=>{
      if(tap&&(!moved||!e.detail))tap();
      moved=false;
    };
    handle.onkeydown=e=>{
      const dx=(e.key==='ArrowRight')-(e.key==='ArrowLeft'),dy=(e.key==='ArrowDown')-(e.key==='ArrowUp');
      if(!dx&&!dy)return;
      e.preventDefault();
      const r=box.getBoundingClientRect();
      adjust((kind==='size'?r.width:r.x)+dx*16,(kind==='size'?r.height:r.y)+dy*16);
      commit();
    };
  }
  function fold() {
    const folded=tools.classList.toggle('compact');
    grip.setAttribute('aria-expanded',String(!folded));
    layout();
  }
  function minimize() {
    saved.minimized=frame.classList.toggle('minimized');
    labels();
    store();
    layout();
  }
  bind(grip,tools,'bar',fold);
  bind(move,frame,'panel',minimize);
  bind(resize,frame,'size');
  const observer=new ResizeObserver(schedule);
  for(const node of [tools,frame,status,$('directorCast'),$('characterButton'),$('chat'),document.querySelector('.controls')])if(node)observer.observe(node);
  new MutationObserver(syncPanel).observe(panel,{attributes:true,attributeFilter:['hidden','open']});
  new MutationObserver(schedule).observe(root,{attributes:true,attributeFilter:['class']});
  document.addEventListener('pointerup',e=>{
    if(e.target.closest?.('.directorGrip'))schedule();
  });
  for(const event of ['resize','scroll'])window.visualViewport?.addEventListener(event,schedule);
  window.addEventListener('resize',schedule);
  syncPanel();
  layout();
}
// The library, stage and telemetry modules can finish in either order.
function mount() {
  if ($('callTools')) return;
  const ready=()=>(!window.h3Account || $('accountMenu')) &&
    ['stageActions','perfPanel','libraryButton','characterButton','regenerateTake','dialogueCamera'].every($);
  if(ready())return install();
  const observer=new MutationObserver(()=>{
    if(!ready())return;
    observer.disconnect();
    install();
  });
  observer.observe(document.body,{childList:true,subtree:true});
}
if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',mount,{once:true});
else mount();
