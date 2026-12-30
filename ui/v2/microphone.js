// Included inside v2's copy of the call module. Capture, playback gating,
// voice acknowledgements and submission all remain owned by the call client.
const field = $('input');
const micButton = $('mute');
let micAttempt = 0;
let typedDraft = '';
let clearTimer;
let recognitionPending = false;

function renderMic() {
  const enabled = active || joining;
  const starting = joining && !active;
  if (field.readOnly !== enabled) {
    if (enabled) {
      typedDraft = field.value;
      field.blur();
    }
    clearTimeout(clearTimer);
    field.value = enabled ? '' : typedDraft;
    field.disabled = field.readOnly = enabled;
    if (enabled) field.inputMode = 'none';
    else field.removeAttribute('inputmode');
    $('send').disabled = $('send').hidden = enabled;
    $('chat').classList.toggle('dictating', enabled);
  }
  micButton.setAttribute('aria-pressed', String(enabled));
  micButton.setAttribute('aria-busy', String(starting));
  const name = enabled
    ? ['关闭麦克风','Turn microphone off','マイクをオフにする','마이크 끄기']
    : ['开启麦克风','Turn microphone on','マイクをオンにする','마이크 켜기'];
  if (micButton.textContent !== translate(...name)) label(micButton, ...name);
  const hint = !enabled ? translate('说点什么…','Message…','メッセージ…','메시지…')
    : starting ? translate('正在接入麦克风')
    : connection.state.voice !== 'open' ? translate('麦克风重连中')
    : recognitionPending ? translate('正在识别…')
    : micBlocked() ? translate('麦克风暂停')
    : gameVoice.enabled ? translate('说出指令…','Say a command…','指示をどうぞ…','명령을 말하세요…')
    : translate('正在听…','Listening…','聞いています…','듣고 있어요…');
  if (field.placeholder !== hint) field.placeholder = hint;
}
new MutationObserver(renderMic).observe(document.documentElement, {attributes:true, attributeFilter:['lang']});

function echoDictation(text, final = false) {
  if (!active) return;
  clearTimeout(clearTimer);
  field.value = text;
  field.scrollLeft = field.scrollWidth;
  if (final) clearTimer = setTimeout(() => { field.value = ''; }, 4000);
}

// Disconnecting a microphone must not cancel an already submitted reply.
function abandonRecognition() {
  if (recognitionPending) {
    recognitionPending = false;
    clearWait();
    player.thinking = false;
    lock(false);
  }
  if (capturing) capturing = false;
  if (!ended && !locked && player.state !== 'speech') phase('listening');
  echoDictation('');
}

micButton.onclick = () => {
  if (joining || active) releaseMic().catch(report);
  else join().catch(report);
};

$('chat').onsubmit = async event => {
  event.preventDefault();
  if (field.readOnly) return;
  const text = field.value;
  try {
    await submit(text);
    // A slow HTTP acknowledgement must not clear a later dictation or edit.
    if (field.readOnly) {
      if (typedDraft === text) typedDraft = '';
    } else if (field.value === text) field.value = '';
  } catch (e) {
    if (e.network) failConnection('http');
    report(e);
  }
};
renderMic();
