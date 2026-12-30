// Appended to the loopback client's script only on the Web gateway.
;(() => {
  stages.waitGenerating = '当前正在生成，完成后自动开始';
  stages.waitRecording = '当前正在录制，完成后自动开始';
  stages.waitUpload = '当前正在上传，完成后自动开始';
  stages.releaseGpu = '正在释放通话引擎，随后开始摆位';
  const notice = document.createElement('p');
  notice.id = 'gpuState';
  notice.setAttribute('role', 'status');
  notice.style.order = '2';
  const label = document.createElement('span');
  const retry = document.createElement('button');
  retry.type = 'button';
  retry.textContent = '重新检查';
  retry.style.marginLeft = '6px';
  notice.append(label, retry);
  $('go').before(notice);
  const reasons = {
    live:'当前有通话或录制占用 GPU，结束后请重试。',
    recording:'正在录制，提交后会在录制结束时自动开始。',
    generating:'正在生成，提交后会在当前任务结束时自动开始。',
    upload:'正在上传，提交后会在上传完成时自动开始。',
    offlineBusy:'GPU 正忙，提交后会自动排队。',
    export:'正在导出，完成后请再点生成。',
    engine:'引擎忙或无法安全释放，请稍后重试。若持续占用，请联系管理员。',
    releasing:'正在释放待机引擎，请稍候。',
    restoring:'正在恢复通话引擎，请稍候。',
    pose:'姿势任务正在使用 GPU，请稍后重试。'
  };
  Object.assign(messages, reasons);
  let checking = false;
  async function check(){
    if(checking) return;
    checking = true;
    retry.disabled = true;
    try {
      const {blocked, pending, recovery_failed} = await api('/health');
      const reason = blocked || (pending ? 'pose' : '');
      const busy = reasons[reason];
      const refresh = reason === 'check'
        ? '检测到通话引擎。点生成时将核验状态，只释放已确认空闲的本机引擎。'
        : reason === 'standby'
        ? '引擎待机中，点生成会自动释放显存，无需等待。'
        : '可以提交镜头。';
      const text = recovery_failed && !busy ? '通话引擎恢复失败，请联系管理员检查。' : busy || refresh;
      notice.classList.toggle('recovery', recovery_failed || reason === 'restoring');
      notice.hidden = !recovery_failed && document.body.classList.contains('running') && reason !== 'restoring';
      if(label.textContent !== text) label.textContent = text;
      label.style.color = busy || recovery_failed ? '#ffcd9b' : 'var(--mint)';
      retry.hidden = !busy && !recovery_failed;
      if([reasons.export, reasons.pose, reasons.restoring, reasons.releasing].includes($('error').textContent)) error();
    } catch {
      notice.hidden = retry.hidden = false;
      label.textContent = messages.offline;
    } finally {
      retry.disabled = checking = false;
    }
  }
  retry.onclick = check;
  document.addEventListener('visibilitychange', () => { if(!document.hidden) check(); });
  setInterval(() => { if(!document.hidden) check(); }, 4000);
  check();
})();
