// Run once before submitting one typed turn. Read h3SmoothResult() after playback.
// Sample the scene before UI overlays. Never count a warped still as new footage.
(() => {
  window.h3SmoothResult?.();
  const player = h3.player, marks = callDiagnostics.marks;
  const begin = marks.length, changes = [];
  const canvas = document.createElement('canvas');
  canvas.width = canvas.height = 96;
  const ctx = canvas.getContext('2d', {willReadFrequently:true});
  let prev, frame;
  function watch(t) {
    const q = player.current;
    ctx.drawImage(player.scene, 0, 0, 96, 96);
    const rgb = ctx.getImageData(0, 0, 96, 96).data;
    let delta = 0;
    if (prev) for (let i=0; i<rgb.length; i++) delta += Math.abs(rgb[i]-prev[i]);
    const still = (q?.breath || q?.held) && !player.standby;
    if (!still && delta/(96*96*3*255) > .0004) changes.push(t);
    prev = rgb;
    frame = requestAnimationFrame(watch);
  }
  frame = requestAnimationFrame(watch);
  window.h3SmoothResult = () => {
    cancelAnimationFrame(frame);
    const log = marks.slice(begin);
    const submit = log.find(m=>m.name==='input_submit')?.at_ms;
    const starts = log.filter(m=>m.name==='clip_start' && m.kind==='speech');
    const firsts = log.filter(m=>m.name==='first_frame');
    const ends = log.filter(m=>m.name==='speech_end');
    const first = firsts[0]?.at_ms, last = ends.find(m=>m.final_segment)?.at_ms;
    if (submit == null || first == null || last == null)
      return {complete:false, error:'Missing submission, first frame or final speech end'};
    function gaps(a,b) {
      const points = [a,...changes.filter(t=>t>a && t<b),b];
      const dt = points.slice(1).map((x,i)=>x-points[i]);
      return {updates:points.length-2, stops:dt.filter(d=>d>300).length,
              maxGapMs:Math.max(...dt)};
    }
    // MSE can stall before both speech_end and clip_start fire in the same
    // animation frame. Excess over the previous clip duration includes that wait.
    const seams = starts.slice(1).map((m,i)=>{
      const end = ends.find(e=>e.sequence===starts[i].sequence);
      return {to:m.sequence, startGapMs:m.at_ms-starts[i].at_ms, gapMs:end ? Math.max(0,m.at_ms-end.at_ms) : null,
        excessMs:Math.max(0,m.at_ms-starts[i].at_ms-1000*starts[i].duration)};
    });
    return {
      complete:starts.length===ends.length && starts.length===firsts.length &&
        starts.every((m,i)=>m.sequence===ends[i].sequence && m.sequence===firsts[i].sequence),
      sequences:starts.map(m=>m.sequence), firstMs:first-submit,
      wait:gaps(submit,first), speech:gaps(first,last), total:gaps(submit,last),
      seams, maxStartGapMs:Math.max(0,...seams.map(m=>m.startGapMs)),
      maxExcessMs:Math.max(0,...seams.map(m=>m.excessMs)),
      maxSeamMs:Math.max(0,...seams.map(m=>m.gapMs)),
      waiting:log.filter(m=>m.name==='media' && m.media_event==='waiting' &&
        m.sequence && m.at_ms>=first && m.at_ms<last).length,
      failures:log.filter(m=>['player_error','stream_fallback','speech_interrupted',
        'play_abandoned','backend_failure'].includes(m.name)).map(m=>m.name)
    };
  };
})();
