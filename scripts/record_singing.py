"""Record both seeds, or seed 43 and three live phrases if a browser run is supplied."""
import argparse
import base64
import json
from pathlib import Path
import subprocess
import tempfile

from playwright.sync_api import sync_playwright


REPLAY = """async clips => {
  const canvas = document.querySelector('canvas'), ctx = canvas.getContext('2d');
  const ac = new AudioContext(), dest = ac.createMediaStreamDestination();
  await ac.resume();
  const videos = await Promise.all(clips.map(async item => {
    const video = document.createElement('video');
    video.preload = 'auto';
    await new Promise((ok, fail) => {
      video.oncanplay = ok; video.onerror = fail; video.src = item.src;
    });
    if (video.videoWidth !== 320 || video.videoHeight !== 512) throw Error('wrong source size');
    ac.createMediaElementSource(video).connect(dest);
    return video;
  }));
  const stream = canvas.captureStream(30);
  stream.addTrack(dest.stream.getAudioTracks()[0]);
  const rec = new MediaRecorder(stream, {mimeType:'video/webm;codecs=vp9,opus',videoBitsPerSecond:2500000});
  const chunks = [], marks = [];
  rec.ondataavailable = e => chunks.push(e.data);
  const ink = '#122535', accent = '#097568', gray = '#536675';
  function text(str, x, y, size, color=ink, weight=400) {
    ctx.fillStyle = color;
    ctx.font = weight+' '+size+'px "Microsoft YaHei", sans-serif';
    ctx.fillText(str, x, y);
  }
  const start = performance.now();
  rec.start(1000);
  for (const [i, video] of videos.entries()) {
    const item = clips[i];
    const draw = () => {
      ctx.fillStyle = '#f6f5ef'; ctx.fillRect(0,0,736,512);
      ctx.drawImage(video,416,0);
      text('H3   /   歌唱对比',32,49,17,accent,700);
      text(String(i+1).padStart(2,'0')+'   /   '+String(clips.length).padStart(2,'0'),300,49,16,gray);
      text(item.group,32,112,18,gray);
      text(item.title,30,174,39,ink,700);
      text(item.cue,32,214,19,accent,600);
      text(item.text,31,308,26,ink,600);
      text(item.note,32,352,17,gray);
      text('H3 原生音轨     320 × 512     24 fps',32,455,15,gray);
      const step = 360/clips.length;
      for (let j=0; j<clips.length; j++) {
        ctx.fillStyle = '#dbe0db'; ctx.fillRect(32+j*step,477,step-6,4);
        ctx.fillStyle = accent;
        ctx.fillRect(32+j*step,477,(step-6)*(j<i?1:j===i?video.currentTime/video.duration:0),4);
      }
    };
    draw();
    await video.play();
    const t = performance.now();
    while (!video.ended) {
      if (performance.now()-t > 8000) throw Error('playback stalled');
      await new Promise(requestAnimationFrame);
      draw();
    }
    marks.push({start_s:(t-start)/1000,group:item.group,title:item.title,dropped:video.getVideoPlaybackQuality().droppedVideoFrames});
  }
  await new Promise(ok => {rec.onstop = ok; rec.stop()});
  const url = await new Promise(ok => {
    const reader = new FileReader(); reader.onload=()=>ok(reader.result);
    reader.readAsDataURL(new Blob(chunks,{type:'video/webm'}));
  });
  await ac.close();
  return {marks, data:url.split(',')[1]};
}"""


def record(ab, browser, output):
    folder = ab/'runtime/comparison'
    if browser:
        sid = json.loads((browser/'browser.json').read_bytes())['sid']
        runtime = browser/'runtime'/sid
    rows = [
        ('speech', '普通对白', 'speaks in Chinese', '原有的对白提示'),
        ('bare', '只改一个词', 'sings in Chinese', '只把 speaks 改为 sings'),
        ('sing', '普通清唱', 'sing   /   pop song', '听旋律起伏和尾字的长度'),
        ('aria', '咏叹调', 'aria   /   bel canto', '听高音、连音和颤音'),
        ('folk', '民歌唱腔', 'folk   /   mountain song', '听滑音和装饰音'),
    ]
    clips = []
    for i, (mode, title, cue, note) in enumerate(rows + (rows[2:] if browser else rows)):
        if not browser or i < len(rows):
            seed = 43 + i // len(rows)
            src = folder/f'{seed}-{mode}.mp4'
            data = json.loads(src.with_suffix('.json').read_bytes())
            assert data['request']['seed'] == seed
            text = data['asr']['expected']
            group = f'同一句话  ·  固定种子 {seed}'
        else:
            src = runtime/f'{i-4:04}.mp4'
            req = json.loads(src.with_suffix('.attempt0.h3.request.json').read_bytes())
            assert {'sing':'pop song', 'aria':'operatic aria', 'folk':'Chinese folk song'}[mode] in req['prompt']
            text = req['prompt'].split('<d>[Chinese] ')[1].split('</d>')[0]
            group = '实际通话  ·  逐轮点唱'
        clips.append(dict(group=group, title=title, cue=cue, note=note, text=text,
                          src='data:video/mp4;base64,' + base64.b64encode(src.read_bytes()).decode()))
    with sync_playwright() as pw:
        chrome = pw.chromium.launch(channel='chrome', headless=True,
            args=['--mute-audio','--autoplay-policy=no-user-gesture-required'])
        page = chrome.new_page()
        page.set_content('<canvas width="736" height="512"></canvas>')
        result = page.evaluate(REPLAY, clips)
        chrome.close()
    # Add the WebM seek index without transcoding either recorded track.
    with tempfile.TemporaryDirectory() as tmp:
        raw = Path(tmp)/'capture.webm'
        raw.write_bytes(base64.b64decode(result['data']))
        subprocess.run(['ffmpeg', '-v', 'error', '-n', '-i', str(raw), '-c', 'copy', str(output)], check=True)
    print(json.dumps(result['marks'], ensure_ascii=False, indent=2))


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('ab', type=Path)
    cli.add_argument('browser', type=Path, nargs='?', help='optional --phrases or --commands run')
    cli.add_argument('output', type=Path)
    record(**vars(cli.parse_args()))
