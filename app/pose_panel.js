// Only the gateway injects this script into the two call clients.
(() => {
  const panel = document.getElementById('poseStudioPanel');
  const entry = document.getElementById('poseStudioEntry');
  const frame = document.getElementById('poseWorkspace');
  const recent = document.getElementById('poseHistory');
  const root = '/pose-studio/panel';
  const key = 'h3.pose.history.v1';
  const valid = id => /^[0-9a-f]{32}$/.test(id);
  let observer, player, resume = false, history = [];
  function read() {
    try {
      const rows = JSON.parse(localStorage.getItem(key) || '[]');
      if (Array.isArray(rows)) history = rows.filter(row => row && valid(row.id)).slice(0, 12);
    } catch { /* Storage may be unavailable in private browsing. */ }
  }
  function refresh() {
    recent.replaceChildren(new Option('最近镜头' + (history.length ? ' · ' + history.length : ''), ''));
    for (const item of history) {
      recent.add(new Option([item.label, item.stage, item.id.slice(0, 8)].join(' · '), item.id));
    }
    recent.disabled = !history.length;
  }
  function remember(doc, stage) {
    const id = doc.location.hash.slice(1);
    if (!valid(id) || !stage) return;
    const label = doc.getElementById('source').textContent.split(' · ')[0];
    read();
    const index = history.findIndex(row => row.id === id);
    if (index >= 0 && history[index].stage === stage) return;
    if (index < 0) history.unshift({id, label, stage});
    else history[index] = {id, label, stage};
    history.length = Math.min(history.length, 12);
    try { localStorage.setItem(key, JSON.stringify(history)); } catch { /* Keep this tab's list. */ }
    refresh();
  }
  function close() {
    if (!panel.open) return;
    resume = !!player && !player.paused;
    player?.pause();
    panel.close();
  }
  entry.addEventListener('click', () => {
    read();
    refresh();
    panel.showModal();
    // Keep the child alive across closes, including form state and job polling.
    if (!frame.hasAttribute('src')) frame.src = root;
    else if (resume) player?.play().catch(() => {});
  });
  document.getElementById('poseClose').addEventListener('click', close);
  panel.addEventListener('cancel', event => { event.preventDefault(); close(); });
  recent.addEventListener('change', () => {
    const id = recent.value;
    recent.value = '';
    if (valid(id) && frame.contentWindow.location.hash !== '#' + id) {
      frame.contentWindow.location.replace(root + '#' + id);
    }
  });
  frame.addEventListener('load', () => {
    observer?.disconnect();
    const doc = frame.contentDocument;
    if (!doc) return;
    doc.addEventListener('keydown', event => {
      if (event.key === 'Escape' && !doc.fullscreenElement) {
        event.preventDefault();
        close();
      }
    });
    const stage = doc.getElementById('stage');
    if (!stage) return;
    player = doc.getElementById('player');
    player.addEventListener('play', () => {
      if (!panel.open) { player.pause(); resume = true; }
    });
    let lastState = '';
    function update() {
      const running = doc.body.classList.contains('running');
      const finished = doc.body.classList.contains('finished');
      if (!running && !finished) return;
      remember(doc, stage.textContent);
      if (running) {
        doc.getElementById('info').textContent = '可返回导演，任务会继续。稍后在本机的「最近镜头」中查看。';
      }
      const state = doc.body.className;
      if (frame.clientWidth <= 840 && state !== lastState) doc.documentElement.scrollTop = 0;
      lastState = state;
    }
    observer = new MutationObserver(update);
    observer.observe(stage, {childList:true, subtree:true, characterData:true});
    update();
  });
})();
