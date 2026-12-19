(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const find = selector => document.querySelector(selector);
  const root = document.documentElement;
  const settings = $('settings');
  const {label, translate} = window.callUI;
  const watch = (element, update, options = {childList:true, subtree:true, characterData:true}) => {
    new MutationObserver(update).observe(element, options);
    update();
  };

  // Move v1 nodes intact. Its form, media, translation and setting handlers
  // continue to own all session and engine changes.
  const controls = find('.controls');
  find('.identity').prepend($('roleName'));
  const engineWait = document.createElement('span');
  engineWait.id = 'engineWait';
  engineWait.hidden = true;
  find('.status').append($('connection'), $('phase'), engineWait);
  let countdown;
  window.callUI.engineWait = loading => {
    clearInterval(countdown);
    const visible = !!loading && Number.isFinite(loading.elapsed_s) && loading.estimate_s > 0;
    engineWait.hidden = !visible;
    $('phase').hidden = visible;
    if (!visible) return;
    const started = performance.now() - loading.elapsed_s * 1000;
    const tick = () => {
      const elapsed = Math.max(0, Math.floor((performance.now() - started) / 1000));
      const left = loading.estimate_s - elapsed;
      const time = left > 0 ? `≈${left}s` : `${elapsed}s`;
      label(engineWait, left > 0 ? '引擎加载中 ' + time : '引擎加载中 · 已等 ' + time,
        left > 0 ? 'Loading engine ' + time : 'Loading engine · ' + time + ' elapsed',
        'エンジン読込中 ' + time, '엔진 로딩 중 ' + time);
    };
    tick();
    countdown = setInterval(tick, 1000);
  };
  controls.replaceChildren($('redraw'), $('stop'), $('mute'), $('hangup'));
  find('.dock').append(controls, $('chat'));
  find('.language-row').append($('language'));
  // Both restored turns and streaming replies stay inside the modal.
  const title = $('conversationTitle');
  label(title.firstChild, '聊天历史', 'Chat history', 'チャット履歴', '채팅 기록');
  find('#historyPanel summary').append(title);
  $('historyPanel').append($('conversation'));
  const livePrompt = $('livePrompt');
  livePrompt.querySelector('summary').append(find('label[for=prompt]'));
  livePrompt.append($('prompt'), $('apply'), $('change-state'), $('before').closest('details'));
  $('callInfo').append($('networkQuality'), $('networkPath'), $('session'), $('record'), $('recordStatus'));
  find('.sheet-body').append($('audioOptions'), $('debugPanel'), $('enginePanel'), livePrompt,
    $('promptPanel'), $('callInfo'), $('searchPage'), $('sources'), $('embeddedBrowserHint'));
  find('.bottom').prepend($('modelStatus'), $('cancelPreparation'), $('toolStatus'));
  find('header').remove();
  $('input').enterKeyHint = 'send';
  $('input').autocomplete = 'off';

  label($('settingsTitle'), '设置', 'Settings', '設定', '설정');
  label(find('.language-row span'), '对白语言');
  label(find('.caption-row span'), '对白字幕', 'Dialogue captions', '会話の字幕', '대화 자막');
  const toggle = $('showCaptions'), dialogue = $('dialogue'), lines = dialogue.firstElementChild;
  const preference = 'h3-v2-captions';
  try { toggle.checked = localStorage.getItem(preference) !== 'off'; } catch {}
  let speaking;
  // Long segments advance two lines at a time on the player's media clock.
  // This also handles pauses, resumed clips and shared MediaSource offsets.
  function pageCaption() {
    if (!speaking || dialogue.hidden || !lines.clientHeight) return;
    const pages = Math.ceil(lines.scrollHeight / lines.clientHeight);
    const position = window.h3.player.mediaTime(speaking) / speaking.item.duration || 0;
    const page = Math.max(0, Math.min(pages - 1, Math.floor(position * pages)));
    lines.scrollTop = page * lines.clientHeight;
  }
  window.callUI.showCaption = current => {
    speaking?.entry.video.removeEventListener('timeupdate', pageCaption);
    speaking = current;
    lines.textContent = toggle.checked ? current?.item.text?.trim() || '' : '';
    dialogue.hidden = !lines.textContent;
    if (!dialogue.hidden) {
      current.entry.video.addEventListener('timeupdate', pageCaption);
      pageCaption();
    }
  };
  new ResizeObserver(pageCaption).observe(lines);
  toggle.onchange = () => {
    window.callUI.showCaption(speaking);
    try { localStorage.setItem(preference, toggle.checked ? 'on' : 'off'); } catch {}
  };
  label(find('#callInfo summary'), '通话与录制', 'Call & recording', '通話と録画', '통화 및 녹화');
  function localize() {
    $('gear').title = $('gear').ariaLabel = $('settingsTitle').textContent;
    $('closeSettings').title = $('closeSettings').ariaLabel = translate('关闭', 'Close', '閉じる', '닫기');
  }
  watch(root, localize, {attributes:true, attributeFilter:['lang']});

  $('gear').onclick = () => {
    find('.sheet-body').prepend($('error'));
    settings.showModal();
    $('gear').setAttribute('aria-expanded', 'true');
  };
  $('closeSettings').onclick = () => settings.close();
  settings.onclick = event => { if (event.target === settings) settings.close(); };
  settings.onclose = () => {
    $('connectionNotice').append($('error'));
    $('gear').setAttribute('aria-expanded', 'false');
    $('promptPanel').open = false; // stop the v1 prompt inspector while hidden
    $('gear').focus({preventScroll:true});
  };
  const groups = [...find('.sheet-body').children].filter(node => node.tagName === 'DETAILS');
  for (const group of groups) {
    group.addEventListener('toggle', () => {
      if (!group.open) return;
      for (const other of groups) if (other !== group) other.open = false;
      group.querySelector('summary').scrollIntoView({block:'nearest'});
    });
  }

  // The app replaces button text (including for queued redraws). Keep that
  // accessible name and use CSS masks for artwork that survives relabeling.
  const icons = {
    hangup: 'M2 14v-1c0-6 20-6 20 0v1a1 1 0 0 1-1 1h-4l-1-3a17 17 0 0 0-8 0l-1 3H3a1 1 0 0 1-1-1Z',
    redraw: 'M20 10a8.2 8.2 0 1 0-.8 6M20 4v6h-6',
    mute: 'M9 5a3 3 0 0 1 6 0v6a3 3 0 0 1-6 0ZM5 10v1a7 7 0 0 0 14 0v-1M12 18v4M9 22h6',
    muted: 'M3 3l18 18M9 4a3.1 3.1 0 0 1 6 1v6M9 9v2a3 3 0 0 0 4 3M5 10v1a7 7 0 0 0 11 6M19 10v1l-.4 2M12 18v4M9 22h6',
    send: 'M12 20V4m-7 7 7-7 7 7',
    stop: 'M6 6h12v12H6Z'
  };
  for (const [id, path] of Object.entries(icons)) {
    const fill = ['hangup','stop'].includes(id) ? 'black' : 'none';
    const svg = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path stroke="black" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" fill="'+fill+'" d="'+path+'"/></svg>';
    root.style.setProperty('--'+id, 'url("data:image/svg+xml,'+encodeURIComponent(svg)+'")');
    if (id === 'muted') continue;
    const button = $(id);
    button.classList.add('glass');
    button.style.setProperty('--glyph', 'var(--'+id+')');
    watch(button, () => { button.title = button.textContent; });
  }
  function syncCall() {
    $('hangup').hidden = window.h3?.connection.status === 'closed';
    root.dataset.online = String(window.h3?.connection.status === 'online');
  }
  watch($('connection'), syncCall);
  watch($('audioOptions'), syncCall, {attributes:true, attributeFilter:['hidden']});
  const status = $('toolStatus');
  let statusTimer;
  watch(status, () => {
    clearTimeout(statusTimer);
    status.hidden = !status.textContent;
    if (!status.hidden) statusTimer = setTimeout(() => { status.hidden = true; }, 4500);
  });

  // Mirror v1's portrait options. Custom sizes still use v1's validation,
  // autosave and explicit engine restart. Never resize the video buffer here.
  const preset = $('engSize');
  for (const option of [...preset.options]) {
    if (!option.value) continue;
    const [w,h] = option.value.split('x').map(Number);
    if (h > w && !preset.querySelector('[value="'+h+'x'+w+'"]'))
      preset.add(new Option(h+' × '+w, h+'x'+w), preset.options.length-1);
  }
  function layout(w,h) {
    if (w && h) root.dataset.layout = w > h ? 'landscape' : 'portrait';
  }
  function configuredSize() {
    const w = $('engWidth'), h = $('engHeight');
    if (w.validity.valid && h.validity.valid) layout(w.valueAsNumber, h.valueAsNumber);
  }
  for (const field of [preset, $('engWidth'), $('engHeight')])
    field.addEventListener('change', configuredSize);
  // v1 populates these inputs programmatically on load and reset.
  watch(preset, configuredSize, {attributes:true, attributeFilter:['disabled']});
  const scene = $('scene');
  watch(scene, () => {
    // The opening library loop is 512×320 even on a portrait engine. It is
    // letterboxed like any other frame, but does not dictate the UI layout.
    const item = window.h3?.player.current?.item;
    if (item?.kind === 'breathe' || item?.kind === 'listen') return;
    if (scene.style.visibility === 'visible') layout(scene.width, scene.height);
  }, {attributes:true, attributeFilter:['width','height','style']});

  // Lock the stage to the pre-keyboard layout viewport. WebViews can shrink
  // innerHeight, pan the visual viewport, or do both. Only the controls follow.
  const vv = window.visualViewport;
  let fullHeight = innerHeight, fullWidth = innerWidth;
  function fit() {
    const editor = document.activeElement?.matches('input, textarea');
    const keyboard = root.classList.contains('keyboard');
    // Ignore even small intermediate steps of a keyboard resize animation.
    if ((!editor && !keyboard) || innerWidth !== fullWidth || innerHeight > fullHeight) {
      fullWidth = innerWidth;
      fullHeight = innerHeight;
    }
    const visible = vv?.height || innerHeight;
    root.style.setProperty('--stage-h', fullHeight+'px');
    root.style.setProperty('--view-h', visible+'px');
    root.style.setProperty('--view-y', (vv?.offsetTop || 0)+'px');
    root.classList.toggle('keyboard', visible < fullHeight - 80);
    root.classList.toggle('short-view', visible < 190);
    if (editor && settings.open) document.activeElement.scrollIntoView({block:'nearest'});
  }
  window.addEventListener('resize', fit);
  vv?.addEventListener('resize', fit);
  vv?.addEventListener('scroll', fit);
  document.addEventListener('focusin', fit);
  fit();
})();
