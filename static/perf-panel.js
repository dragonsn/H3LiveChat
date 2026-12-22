(() => {
  const toggle = document.getElementById('dbgPerf');
  const key = 'h3-perf-panel';
  const t = window.callUI.translate;
  const panel = document.createElement('details');
  panel.id = 'perfPanel';
  panel.open = true;
  panel.innerHTML = '<summary><span></span><span></span><span></span></summary><div tabindex="0"></div>';
  const [header, list] = panel.children;
  const [timing, turnGpu, turnMemory] = header.children;
  const dock = document.querySelector('#overlay .bottom');
  if (dock) dock.before(panel);
  else document.querySelector('.stage').append(panel);

  let session, revision, pending, timer, sum, count, missing, gpu;
  const recent = [];
  const ms = n => Number.isFinite(n) ? (n >= 1000 ? (n/1000).toFixed(2)+' s' : +n.toFixed(1)+' ms') : '—';
  const seconds = n => Number.isFinite(n) ? ms(n*1000) : '—';
  const percent = n => Number.isFinite(n) ? Math.round(n)+'%' : '—';
  const gb = n => Number.isFinite(n) ? (n/1024).toFixed(1)+' GB' : '—';
  const utilization = (avg, peak, label = t('（峰 ',' (peak ')) => percent(avg)+(Number.isFinite(peak)
    ? label+percent(peak)+t('）',')') : '');
  function segmentGpu(p) {
    const stats = document.createElement('p');
    const memory = document.createElement('span');
    const used = Number.isFinite(p.gpu_mem_peak_mb) ? (p.gpu_mem_peak_mb/1024).toFixed(1) : '—';
    const available = [p.gpu_mem_peak_mb, p.gpu_mem_total_mb, p.gpu_mem_min_free_mb].some(Number.isFinite);
    memory.textContent = t('显存 ','VRAM ')+(available
      ? used+'/'+gb(p.gpu_mem_total_mb)+t('（空闲 ',' (free ')+gb(p.gpu_mem_min_free_mb)+t('）',')') : '—');
    stats.append('GPU '+utilization(p.gpu_util_avg, p.gpu_util_peak), memory);
    return stats;
  }

  function addGpu(p) {
    if (Number.isFinite(p.gpu_util_avg)) {
      gpu.sum += p.gpu_util_avg;
      gpu.count++;
    }
    if (Number.isFinite(p.gpu_util_peak)) gpu.peak = Math.max(gpu.peak ?? 0, p.gpu_util_peak);
    if (Number.isFinite(p.gpu_mem_peak_mb)) gpu.used = Math.max(gpu.used ?? 0, p.gpu_mem_peak_mb);
    if (Number.isFinite(p.gpu_mem_min_free_mb)) gpu.free = Math.min(gpu.free ?? Infinity, p.gpu_mem_min_free_mb);
  }

  function resetTurn() {
    pending = null;
    sum = count = 0;
    missing = false;
    gpu = {sum:0, count:0};
  }
  resetTurn();

  function updateHeader() {
    const last = recent[0];
    const time = Number.isFinite(last?.at) ? new Date(last.at*1000).toTimeString().slice(0,8) : '—';
    const total = t('本轮段耗时合计','Turn sum')+' '+seconds(count && !missing ? sum : undefined);
    const status = pending
      ? t('生成中','Generating')+' seq='+pending.sequence+' · '+t('已等','Waited')+' '+Math.max(0, Date.now()/1000-pending.at).toFixed(1)+' s'
      : t('最新完成','Latest')+' '+time;
    timing.textContent = total+' · '+status;
    turnGpu.textContent = t('本轮 GPU 均值 ','Turn GPU avg ')+
      utilization(gpu.count ? gpu.sum/gpu.count : null, gpu.peak, t('（最差峰 ',' (highest peak '));
    turnMemory.textContent = t('显存峰值 ','Peak VRAM ')+gb(gpu.used)+t(' / 最低空闲 ',' / Min free ')+gb(gpu.free);
  }

  function row({sequence, role, text, perf:p}) {
    const block = document.createElement('article');
    const title = document.createElement('div');
    const kind = ['idle','standby','breath'].includes(role) ? t('待机','Idle')
      : ['head','continuation','speech','dialogue'].includes(role) ? t('对白','Speech') : role || '—';
    title.textContent = '#'+sequence+' · '+kind+' · '+(text || '—');
    const main = document.createElement('strong');
    main.textContent = [t('总耗时','Total')+' '+seconds(p.total_s), t('渲染','Render')+' '+seconds(p.render_s),
      'DiT '+ms(p.dit_ms)].join(' · ');
    block.append(title, main, segmentGpu(p));
    const metrics = [];
    if (p.output_size) metrics.push(t('输出','Output')+' '+p.output_size.replace('x','×'));
    if (p.upscaled || p.upscale_fallback) {
      const names = {bicubic:'Bicubic（基线）', low:'RTX VSR 低', medium:'RTX VSR 中', high:'RTX VSR 高', ultra:'RTX VSR 极高',
        highbitrate_low:'RTX VSR 高码率 · 低', highbitrate_medium:'RTX VSR 高码率 · 中', highbitrate_high:'RTX VSR 高码率 · 高', highbitrate_ultra:'RTX VSR 高码率 · 极高',
        dlss_reset:'DLSS（每帧重置）', dlss_history:'DLSS（段内保留历史）'};
      const name = names[p.upscale_mode] ? t(names[p.upscale_mode], p.upscale_mode) : (p.upscale_mode || '');
      const label = p.upscaled ? (name ? name+' 2×' : t('超分','Upscale')) : t('超分回退','Upscale fallback')+(name?' · '+name:'');
      metrics.push(label+' '+ms(p.upscale_ms));
    }
    if (p.steps != null) metrics.push(p.steps+t(' 步',' steps'));
    if (Array.isArray(p.sparse_steps)) metrics.push(t('稀疏步','Sparse steps')+' '+(p.sparse_steps.join(',') || t('无','none')));
    if (p.rows != null) metrics.push('rows '+p.rows);
    if (typeof p.cache_hit === 'boolean') metrics.push(p.cache_hit ? t('缓存命中','Cache hit') : t('缓存未命中','Cache miss'));
    if (Number.isFinite(p.request_latency_s)) metrics.push(t('请求至就绪','Request to ready')+' '+seconds(p.request_latency_s));
    for (const [label,value] of [
      [t('编码','Encode'),p.encode_ms], [t('VAE解码','VAE decode'),p.decode_ms],
      ['I/O',p.io_ms], [t('早期 I/O','Early I/O'),p.early_io_ms], ['Tela',p.wall_ms],
      ['Tela HTTP',p.tela_http_total_ms], [t('发布转码','Publish transcode'),p.publish_transcode_ms],
      [t('Writer 等待','Writer wait'),p.native_writer_wait_ms], [t('锚帧解码','Anchor decode'),p.anchor_decode_ms],
      [t('GPU 排队','GPU queue'),p.app_gpu_queue_ms], [t('GPU 预检','GPU preflight'),p.gpu_guard_preflight_ms],
      [t('提示词组装','Prompt assembly'),p.h3_prompt_assembly_ms], [t('音频检查','Audio check'),p.audio_presence_check_ms],
      ['ASR',p.asr_total_ms], [t('视觉检查','Visual QC'),p.visual_qc_ms],
      [t('本轮 LLM','Turn LLM'),p.llm_total_ms ?? p.unified_model_ms], [t('首 token','First token'),p.first_token_ms]
    ]) if (Number.isFinite(value)) metrics.push(label+' '+ms(value));
    for (const metric of metrics) {
      const span = document.createElement('span');
      span.textContent = metric;
      block.append(span);
    }
    return block;
  }

  function refresh() {
    clearInterval(timer);
    panel.hidden = !toggle.checked;
    if (panel.hidden) return;
    updateHeader();
    if (pending) timer = setInterval(updateHeader, 200);
    list.replaceChildren(...(recent.length ? recent.map(row) : ['—']));
  }

  window.h3Perf = (d, sid) => {
    if (session !== sid) {
      session = sid;
      recent.length = 0;
      revision = undefined;
      resetTurn();
    }
    if (d.event === 'quality_diagnostic') {
      const item = recent.find(r => r.sequence === d.sequence && r.revision === d.revision);
      if (!item) return;
      Object.assign(item.perf, d.perf);
    } else {
      if (d.revision != null && d.revision !== revision) {
        revision = d.revision;
        resetTurn();
      }
      if (d.event === 'generating') {
        pending = {sequence:d.sequence, at:Number.isFinite(d.at) ? d.at : Date.now()/1000};
      } else if (d.event === 'segment') {
        if (pending?.sequence === d.sequence) pending = null;
        const perf = {...d.perf};
        addGpu(perf);
        if (Number.isFinite(perf.total_s)) sum += perf.total_s;
        else missing = true;
        count++;
        recent.unshift({revision, sequence:d.sequence, at:d.at, role:d.role, text:String(d.text ?? '').slice(0,80), perf});
        if (recent.length > 6) recent.pop();
      } else if (['error','closed','cancelled'].includes(d.event)) pending = null;
      else if (d.event !== 'revision') return;
    }
    if (toggle.checked) queueMicrotask(() => {
      refresh();
      if (d.event === 'segment') panel.scrollTop = 0;
    });
  };
  try { toggle.checked = localStorage.getItem(key) === '1'; } catch {}
  toggle.addEventListener('change', () => {
    try { localStorage.setItem(key, toggle.checked ? '1' : '0'); } catch {}
    refresh();
  });
  new MutationObserver(refresh).observe(document.documentElement, {attributes:true, attributeFilter:['lang']});
  refresh();
})();
