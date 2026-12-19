"""Speech-driven H3 v2 regression. No text submissions, synthetic player events or ASR mocks."""
import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
import time
import wave
from datetime import datetime
from statistics import median
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT / 'docs/voice-regression-20261218'
TABLE = DOC / 'commands.json'
SIZES = {'portrait': '384x640', 'landscape': '640x384', 'back': '384x640'}


def save(path, value):
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2), 'utf8')
    tmp.replace(path)


def synthesize(dest, rate):
    dest.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run(['powershell.exe', '-NoProfile', '-File', str(Path(__file__).with_name('voice_sapi.ps1')),
                        str(TABLE), tmp, str(rate)], check=True)
        for src in Path(tmp).glob('*.wav'):
            with wave.open(str(src)) as inp, wave.open(str(dest/src.name), 'wb') as out:
                if inp.getparams()[:3] != (1, 2, 16000):
                    raise ValueError(inp.getparams())
                out.setparams(inp.getparams())
                out.writeframes(bytes(48000) + inp.readframes(inp.getnframes()) + bytes(54400))


async def check_audio(out):
    """Run the installed CPU microphone stack offline, including its normal VAD."""
    import numpy as np
    from scipy.signal import resample_poly
    sys.path.insert(0,str(ROOT/'releases/latent-20261214-live'))
    from app.voice import MeetingVAD, mic, transcribe
    checks = []
    try:
        await mic.warmup()
        for spec in json.loads(TABLE.read_text('utf8')):
            with wave.open(str(out/'audio'/(spec['id']+'.wav'))) as inp:
                pcm = np.frombuffer(inp.readframes(inp.getnframes()),'<i2').astype(np.float32)/32768
            vad, texts = MeetingVAD(), []
            for i in range(0,len(pcm)-1599,1600):
                sample = vad.feed(resample_poly(pcm[i:i+1600],3,1).astype(np.float32))
                if sample is not None:
                    texts.append(await transcribe(sample))
            ok = len(texts)==1 and bool(re.search(spec['asr'],texts[0],re.I))
            checks.append(dict(id=spec['id'],input=spec['say'],utterances=texts,passed=ok,
                               engine='Qwen3' if mic.worker else 'SenseVoice'))
            print(spec['id'],texts,'PASS' if ok else 'FAIL',flush=True)
    finally:
        await mic.close()
    save(out/'audio-check.json',checks)
    return all(item['passed'] for item in checks)


def gpu():
    try:
        return int(subprocess.check_output(['nvidia-smi', '--query-gpu=memory.used',
                     '--format=csv,noheader,nounits'], timeout=5).splitlines()[0])
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def require(cond, message):
    if not cond:
        raise RuntimeError(message or 'Server error, see logs')


def size(cfg):
    return f"{cfg['width']}x{cfg['height']}"


def dimensions(value):
    w, h = map(int, value.split('x'))
    return dict(width=w, height=h)


# Observe the actual composited image, including idle motion between clips. Keep
# the sampling clock in the page so Playwright polling cannot hide stalls.
OBSERVER = """
window.vr={frames:[],echo:[]};
const probe=document.createElement('canvas');
probe.width=24; probe.height=16;
const cx=probe.getContext('2d',{willReadFrequently:true});
let last,prevValue='';
setInterval(()=>{
 const p=window.h3?.player, c=document.querySelector('#scene');
 if(!p?.hasFrame||!c)return;
 const t=performance.now(),v=document.querySelector('#input').value;
 if(prevValue!==v){vr.echo.push([t,v]);prevValue=v}
 cx.drawImage(c,0,0,24,16);
 const a=cx.getImageData(0,0,24,16).data;
 let delta=0;
 if(last)for(let i=0;i<a.length;i+=4)delta+=Math.abs(a[i+1]-last[i+1]);
 last=a;
 vr.frames.push([Math.round(t),+(delta/384).toFixed(3),p.state,p.current?.item.sequence||0]);
},100);
"""

LAYOUT = """()=>{
 const c=document.querySelector('#scene'),r=c.getBoundingClientRect(),s=getComputedStyle(c);
 return {size:c.width+'x'+c.height,layout:document.documentElement.dataset.layout,
   fit:s.objectFit,bg:s.backgroundColor,full:Math.max(Math.abs(r.width-innerWidth),
   Math.abs(r.height-innerHeight),Math.abs(r.x),Math.abs(r.y))<1,
   viewport:[innerWidth,innerHeight],caption:document.querySelector('#dialogue').innerText,
   hidden:document.querySelector('#dialogue').hidden};
}"""


def continuity(samples):
    gap = jump = sampling = 0
    if samples:
        last = prev = samples[0][0]
        for t, diff, *_ in samples:
            gap = max(gap, t-last)
            sampling = max(sampling, t-prev)
            prev = t
            if diff >= .10:
                last = t
            jump = max(jump, diff)
    return dict(samples=len(samples), freeze_ms=gap, max_delta=jump, sampling_ms=sampling)


def write_report(out, report, name='report'):
    rows = report['cases']
    save(out/(name+'.json'), report)
    lines = ['# H3 Live Chat | Voice regression', '', report['started']+' · '+report['base'], '']
    if report.get('rechecked'):
        lines += ['Offline review of the same capture. Live UI observations are preserved. Only recorded evidence is rescored.', '']
    if report.get('capture_sources'):
        lines += ['This release combines the original landscape call and a portrait retake. '
                  'Elapsed time sums the selected cases. The source captures are listed in the JSON report.', '']
    if report.get('visual_review'):
        lines += ['## Visual review', '', 'Playback checks passed for these requests, but the rendered actions diverged from the plan.',
                  'See the [timestamped frames](screens/continuity.jpg) and [uncut recording](raw/landscape.webm).', '']
        for key,review in report['visual_review'].items():
            lines.append(f"- **{key} · {review['result']}** · {review['note']}")
        lines += ['', '## Automated checks', '']
    lines += ['Case | Spoken request and expectation | Observed | Seconds | First frame (ms) | Longest hold (ms) | Result',
              '---|---|---|---:|---:|---:|---']
    for r in rows:
        key = r['id']
        actual = ' / '.join(str(x) for x in [r.get('heard'), r.get('reply','')[:65],
                  r.get('actual'),r.get('detail'),r.get('error'), ', '.join(r.get('failed',[]))] if x)
        link = f"[{key}](screens/{key}.jpg)" if (out/f'screens/{key}.jpg').exists() else key
        if r.get('audio'):
            link += f" · [WAV]({r['audio']}) · [Log](logs/{key}.json)"
        lines.append(' | '.join([link, r.get('say','')+' '+r['expect'], actual.replace('|','/').replace('\n',' '),
                str(r['seconds']),str(r.get('first_ms','—')),str(r.get('playback',{}).get('freeze_ms','—')),
                'PASS' if r['pass'] else '**FAIL**']))
    lines += ['', f"Automated checks passed {sum(r['pass'] for r in rows)} / {len(rows)} in {report['elapsed_s']} seconds.",
              'First frame is measured from the last voiced mic block and includes VAD and ASR. Holds are estimated from canvas samples.', '']
    latencies = [r['first_ms'] for r in rows if 'first_ms' in r]
    if latencies:
        lines += [f"Median first frame {median(latencies):g} ms, slowest {max(latencies)} ms.", '']
    for g in report['groups']:
        lines.append(f"- [{g['name']} · {g['size']}](raw/{g['name']}.webm) · {g.get('sid','')}")
    counted = [r for r in rows if r.get('word_count')]
    if counted:
        lines += ['', '## Microphone recognition', '',
                  f"{sum(r['word_errors'] for r in counted)} word edits across {sum(r['word_count'] for r in counted)} "
                  f"reference words in {len(counted)} recognized requests. "
                  "Case, punctuation, GTA spacing and the numbers 5, 15 and 20 are normalized."]
    diagnostics = [item for r in rows for item in r.get('output_asr',[])]
    if diagnostics:
        english = sum(item['detected_language']=='en' for item in diagnostics)
        exact = sum(bool(item['exact']) for item in diagnostics)
        lines += ['', '## Generated speech diagnostics', '',
                  f'Independent audio recognition detected English in {english} of {len(diagnostics)} spoken clips. '
                  f'{exact} had an exact normalized transcript match. '
                  'These diagnostics describe the generated voice. Input recognition is checked separately.', '']
    if any(r.get('language')=='ja' for r in rows):
        lines += ['', '## Japanese dialogue', '',
                  'Onset compares the first sound with the first presented frame. Inspect mouth shapes separately.', '']
        for r in rows:
            if r.get('language')=='ja':
                texts=' / '.join(str(a.get('recognized') or 'unrecognized') for a in r.get('output_asr',[]))
                lines.append(f"- {r['id']} · {r.get('reply','')} · Audio transcript {texts} · Onset {r.get('av_start_delta_ms','unknown')} ms")
    lines += ['', 'Settings restored · '+str(report.get('restored','pending')), report.get('fatal','')]
    (out/(name+'.md')).write_text('\n'.join(lines)+'\n','utf8')


def words(text):
    text = re.sub(r"\bg[\s.]*t[\s.]*a\b", "gta", text.lower())
    tokens = re.findall(r"[a-z0-9]+", text.replace("’","").replace("'",""))
    numbers = {"5":"five","15":"fifteen","20":"twenty"}
    return [numbers.get(word,word) for word in tokens]


def word_errors(reference, transcript):
    """Token edit distance after normalizing contractions, digits and GTA."""
    ref, hyp = words(reference), words(transcript)
    prev = list(range(len(hyp)+1))
    for i, token in enumerate(ref,1):
        row = [i]
        for j, other in enumerate(hyp,1):
            row.append(min(prev[j]+1,row[-1]+1,prev[j-1]+(token!=other)))
        prev = row
    return prev[-1],len(ref)


def validate(r,obs,events,before,after,snap,target,typed,errors):
    key, ck = r['id'], r['checks']
    marks = obs['marks']
    def named(name):
        return [m for m in marks if m['name']==name]
    def event(name):
        return [e for e in events if e['event']==name and e['revision']==r['revision']]
    submits = named('input_submit')
    ck['partial'] = any(d.get('partial') for d in obs['packets'])
    ck['ws_final'] = [d['text'] for d in obs['packets'] if d.get('text')]==[r['heard']]
    ck['partial_echo'] = any(d.get('partial') in [v for _,v in obs['echo'] if v] for d in obs['packets'])
    ck['voice_only'] = not typed and [m['source'] for m in submits]==['microphone']
    ck['no_errors'] = not errors and not event('error') and not named('player_error')
    r['word_errors'],r['word_count'] = word_errors(r['say'],r['heard'])
    ck['word_accuracy'] = r['word_errors']*5<=r['word_count']
    ck['english_asr'] = bool(re.search('[a-zA-Z]',r['heard'])) and not re.search(r'[\u3400-\u9fff]',r['heard'])
    if key=='stopvoice':
        ck['control'] = any(p.get('control')=='playback' for p in obs['packets'])
        ck['cancelled'] = bool(event('cancelled')) and not event('direction') and not event('segment') and not named('first_frame')
        r.update(actual='Playback control · '+str(ck['control']),end_ms=obs['end'])
        return
    ck['director'] = bool(event('direction')) and [e['text'] for e in event('user')]==[r['heard']]
    segments = event('segment')
    ids = [s['sequence'] for s in segments]
    frames = named('first_frame')
    ends = [m for m in named('speech_end') if m.get('sequence')]
    ck['segments'] = len(ids)>=r.get('min',1)
    ck['ordered_frames'] = bool(frames) and ([m['sequence'] for m in frames]==ids if key!='stop' else frames[0]['sequence']==ids[0])
    if key=='stop':
        r['stop_latency_ms'] = round(ends[0]['at_ms']-r['stop_ms']) if ends else None
        ck['stop_ack'] = bool(ends and 0<=r['stop_latency_ms']<1000 and len(frames)==1)
        r['detail'] = f"Stop latency {r['stop_latency_ms']} ms"
        ck['cancelled'] = any(e['event']=='cancelled' and e['revision']>r['revision'] for e in events)
    else:
        ck['finished'] = bool(ends and ends[-1].get('final_segment') and [m['sequence'] for m in ends]==ids)
    first = frames[0]['at_ms']
    layout = r['layout']
    ck['layout'] = (layout['fit']=='contain' and layout['full'] and layout['bg']=='rgb(0, 0, 0)' and
                    layout['size']==target and layout['layout']==('landscape' if dimensions(target)['width']>dimensions(target)['height'] else 'portrait'))
    if key in ('hello','ask','long','sing'):
        ck['spoken'] = bool(r['reply'] and not layout['hidden'] and layout['caption'] and named('first_sound'))
    r.update(first_ms=round(first-submits[0]['at_ms']), first_at_ms=first,
             sound_at_ms=next((m['at_ms'] for m in named('first_sound')),None),
             end_ms=obs['end'],sequences=ids, actual=f"{snap['character']} · {layout['size']} · {len(ids)} clip(s)")
    samples=[x for x in obs['frames'] if x[0]>=first]
    r['playback']=continuity(samples)
    r['max_join_ms'] = max([0]+[round(f['at_ms']-e['at_ms']) for f,e in zip(frames[1:],ends)])
    ck['join'] = r['max_join_ms']<500
    if len(ids)>1:
        r['detail'] = f"Longest join {r['max_join_ms']} ms"
    ck['moving'] = len(samples)>6 and r['playback']['freeze_ms']<1200 and r['playback']['sampling_ms']<550
    ck['no_interruption'] = not named('speech_interrupted') and not named('play_abandoned')
    fields = after['fields']
    old = before['fields']
    if 'cast' in r:
        cid = after['preset']
        expected = cid == r['cast']
        if r['cast'] == 'guest':
            expected = cid.startswith('guest-') and bool(re.search(
                r'\b' + re.escape(r['guest_name']) + r'\b', fields.get('identity', ''), re.I))
        ck['character'] = (expected and before['preset'] != cid == snap['character']
            and event('direction')[0]['target_role'] == cid and segments[0]['character'] == cid
            and any(m.get('character') == cid for m in named('clip_start') if m.get('kind') == 'speech'))
    if 'field' in r:
        value = fields.get(r['field'],'')
        ck['visual_edit'] = value!=old.get(r['field']) and bool(re.search(r['match'],value,re.I))
    prompts = [s.get('director_prompt',{}) for s in segments]
    r['languages'] = [e.get('code','') for e in event('language')]
    ck['english_direction'] = bool(r['languages']) and all(v.startswith('en') for v in r['languages'])
    ck['english_prompt'] = bool(prompts) and all(
        p.get('prompt') and not re.search(r'[\u3400-\u9fff]',p['prompt'])
        and (not s.get('text') or '[English]' in p['prompt']) for s,p in zip(segments,prompts))
    ck['english_reply'] = not bool(re.search(r'[\u3400-\u9fff]',r.get('reply','')))
    # This recognizer sees generated audio, independently of microphone ASR.
    # A short sung line may be transcribed imperfectly. Save word-level
    # discrepancies for review without conflating them with input failures.
    r['output_asr'] = [
        {k:e['asr'].get(k) for k in ('expected','recognized','detected_language','exact')}
        for e in event('quality_diagnostic') if (e.get('asr') or {}).get('expected')]
    if key=='scene':
        ck['background_only'] = not fields.get('world') and not named('cutscene_release')
    if key=='sing':
        ck['lyrics'] = 'starsdanceabovethesea' in re.sub(r'[^a-z]','',r['reply'].lower())
        ck['singing'] = any(re.search(r'\b(sings|singing|a cappella)\b',x.get('prompt',''),re.I) for x in prompts)
    if 'world' in r:
        ck['new_world'] = bool(fields.get('world') and fields.get('world_rules') and fields.get('camera_mode')
            and fields.get('world')!=old.get('world') and re.search(r['world'],fields['world']+' '+fields.get('scene',''),re.I))
        if key=='arena':
            ck['side_view'] = bool(re.search(r'side|lateral|horizontal|profile|2[ -]?d',fields.get('camera_mode',''),re.I))
        if key=='city':
            ck['cutscene'] = bool(named('cutscene_release'))
            last = max((m['at_ms'] for m in named('segment_received') if m.get('sequence')==ids[-1]),default=0)
            r['overlap_ms'] = round(last-first)
            ck['streaming'] = last>first
            r['detail'] = f"Playback began {r['overlap_ms']} ms before the final segment arrived"
    if 'motion' in r:
        changed = [v for k,v in fields.items() if old.get(k)!=v]
        action = str(changed)+' '+' '.join(x.get('action','') for x in prompts)
        ck['action'] = bool(re.search(r['motion'],action,re.I) or
            (key=='stand' and 'pose' in old and not fields.get('pose')))
        if key!='wave':
            r['wait_loops'] = len(named('world_wait_loop'))
            r['detail'] = f"Wait loops {r['wait_loops']}, peak image delta {r['playback']['max_delta']}"
            ck['same_world'] = bool(old.get('world') and fields.get('world')==old['world'])
            seq = [x for x in obs['frames'] if x[0]>=first-1500]
            r['transition'] = continuity(seq)
            ck['transition'] = r['transition']['max_delta']<65 and r['transition']['freeze_ms']<1200
        if key=='power':
            ck['ongoing'] = bool(fields.get('active_action') and fields['active_action']!=old.get('active_action'))
            ck['successor'] = any(m['at_ms']>first and m.get('motion')=='h3idle' for m in named('clip_start'))


def recheck(folder):
    """Re-run log assertions only. Keep failures from acquisition and live UI checks."""
    report = json.loads((folder/'report.json').read_text('utf8'))
    table = {s['id']:s for s in json.loads(TABLE.read_text('utf8'))}
    targets = {g['name']:g['size'] for g in report['groups']}
    report['rechecked'] = True
    for r in report['cases']:
        if not r.get('say') or 'error' in r:
            continue
        spec = table[r['id']]
        require(spec['say']==r['say'], 'Voice command changed, new capture required')
        obs = json.loads((folder/'logs'/(r['id']+'.json')).read_text('utf8'))
        r['live_pass'] = r['pass']
        r['live_failed'] = r['failed']
        for k in ('min','cast','guest_name','world','motion','field','match'):
            r.pop(k,None)
        r.update(spec)
        r['checks'] = {k:v for k,v in r['checks'].items() if k in (
            'mic_on','mic_off','echo','caption_off','caption_on','two_turns','stopped','keyboard')}
        r['checks']['asr'] = bool(re.search(r['asr'],r['heard'],re.I))
        validate(r,obs,obs['events'],obs['before'],obs['after'],dict(character=r['actual'].split(' · ')[0]),
                 targets[r['group']],obs['typed'],obs['errors'])
        r['failed'] = [k for k,v in r['checks'].items() if not v]
        r['pass'] = not r['failed']
        print(r['id'],r['failed'] or 'PASS')
    write_report(folder,report,'recheck')
    return bool(report.get('restored') and not report.get('fatal') and all(r['pass'] for r in report['cases']))


class Runner:
    def __init__(self, args, out):
        self.args, self.out = args, out
        self.client = httpx.Client(base_url=args.base, timeout=12, trust_env=False)
        self.rows, self.groups = [], []
        self.report = dict(voice='Microsoft Zira Desktop',locale='en-US',started=datetime.now().isoformat(), base=args.base, groups=self.groups, cases=self.rows)
        self.start = time.monotonic()
        self.changed = None
        for sub in ('screens', 'raw', 'logs', 'cache'):
            (out/sub).mkdir(exist_ok=True, parents=True)

    def api(self, path, body=None):
        url = '/api/'+path
        response = self.client.get(url) if body is None else self.client.post(url, json=body)
        return response.raise_for_status().json()

    def guard(self, n):
        h = self.api('health')
        require(h['active_sessions'] == n, f"active_sessions={h['active_sessions']}, expected {n}")
        require(h['microphone_enabled'] and not h['asr_error'], 'ASR unavailable')
        return h

    def snapshot(self):
        return self.api('sessions/'+self.sid+'?lite=0')

    def director(self):
        return self.api('director?sid='+self.sid)

    def flush(self):
        self.report.update(elapsed_s=round(time.monotonic()-self.start, 2))
        write_report(self.out, self.report)


    def shot(self, key):
        self.page.screenshot(path=self.out/'screens'/(key+'.jpg'), type='jpeg', quality=95, timeout=5000)

    def record(self, spec, fn):
        t = time.monotonic()
        r = dict(spec, checks={})
        print('START', spec['id'], flush=True)
        try:
            fn(r)
        except Exception as exc:
            r['error'] = str(exc)[:650]
            try:
                if not (self.out/'screens'/(spec['id']+'.jpg')).exists():
                    self.shot(spec['id'])
            except Exception:
                pass
        r.update(seconds=round(time.monotonic()-t, 2), failed=[k for k,v in r['checks'].items() if not v])
        r['pass'] = bool(r['checks']) and not r['failed'] and 'error' not in r
        if not r['pass']:
            try:
                self.shot(spec['id']+'-failure')
            except Exception:
                pass
        self.rows.append(r)
        self.flush()
        print('PASS' if r['pass'] else 'FAIL', spec['id'], r['seconds'], r.get('heard'),
              r['failed'], r.get('error',''),flush=True)
        return r

    def restore(self):
        if self.changed:
            cfg = self.api('engine')['config']
            if size(cfg) != self.original:
                require(size(cfg)==self.changed, 'External size change, leaving it alone')
                self.api('engine/config',dimensions(self.original))
            self.changed = None

    def switch(self, target, r):
        p = self.page
        self.guard(1)
        require(self.api('engine')['config']==self.config, 'Concurrent configuration change')
        r['at_ms']=p.evaluate('performance.now()')
        p.click('#gear')
        p.click('#enginePanel summary')
        p.locator('#engSize').scroll_into_view_if_needed()
        p.wait_for_timeout(500)
        self.changed = target
        with p.expect_response('**/api/engine/config') as resp:
            p.select_option('#engSize', target)
        cfg = resp.value.json()['config']
        mode = 'landscape' if target=='640x384' else 'portrait'
        p.wait_for_function('m=>document.documentElement.dataset.layout===m',arg=mode)
        p.wait_for_timeout(900)
        r['actual'] = size(cfg)+' · '+mode
        r['checks']['only_size_changed'] = cfg==dict(self.config,**dimensions(target))
        self.shot(r['id'])
        r['selected_ms']=p.evaluate('performance.now()')
        p.click('#closeSettings')
        p.wait_for_timeout(650)

    def hangup(self, r):
        p = self.page
        before = gpu()
        p.click('#hangup')
        p.wait_for_function("!h3.active && !h3.session && h3.connection.status==='closed' && h3.player.stopped")
        p.wait_for_timeout(700)
        self.shot(r['id'])
        for _ in range(30):
            h = self.api('health')
            if not h['active_sessions'] and h['tela'].get('sleeping') and not self.api('engine')['pid']:
                break
            p.wait_for_timeout(500)
        after = gpu()
        r['actual'] = f"Live sessions {h['active_sessions']}, GPU memory {before} → {after} MiB"
        r['checks'].update(closed=True, sleeping=bool(h['tela'].get('sleeping') and not h['active_sessions']),
                          engine_gone=not self.api('engine')['pid'],
                          vram=before is not None and after is not None and before-after>1024)

    def history(self, r):
        p = self.page
        r['history_ms']=p.evaluate('performance.now()')
        p.click('#gear')
        p.click('#historyPanel summary')
        p.wait_for_timeout(2000)
        self.shot('history')
        turns = p.locator('#conversation .chat-turn:visible dd').all_text_contents()
        r['turns'] = turns
        prev = self.rows[-1]
        r['checks']['two_turns'] = (len(turns)==4 and turns[0]==r['heard'] and bool(turns[1])
                                   and turns[2:]==[prev.get('heard'),prev.get('reply')])
        p.click('#closeSettings')

    def captions(self, r):
        p = self.page
        p.click('#gear')
        p.click('#showCaptions')
        p.wait_for_timeout(400)
        r['checks']['caption_off'] = p.evaluate("dialogue.hidden && !showCaptions.checked")
        self.shot('caption-off')
        p.click('#showCaptions')
        p.click('#closeSettings')
        r['checks']['caption_on'] = p.evaluate("!dialogue.hidden && showCaptions.checked && !!dialogue.innerText")

    def voice(self, r):
        p, key, ck = self.page, r['id'], r['checks']
        self.guard(1)
        start = p.evaluate('performance.now()')
        self.packets, self.typed, self.errors = [], [], []
        r.update(sid=self.sid, audio='audio/'+key+'.wav', start_ms=start)
        before = self.director()
        # Prevent Chrome's looping fake device from repeating an unrecognized
        # command while waiting for a timeout.
        with wave.open(str(self.out/r['audio'])) as audio, wave.open(str(self.mic),'wb') as dest:
            dest.setparams(audio.getparams())
            dest.writeframes(audio.readframes(audio.getnframes())+bytes(32000*30))
        try:
            if key=='hello':
                p.click('#input')
                ck['keyboard'] = p.evaluate("document.activeElement===input && !input.readOnly")
                self.shot('keyboard-focus')
                p.keyboard.press('Escape')
            p.click('#mute')
            p.wait_for_function("h3.active && h3.connection.voice==='open' && input.readOnly && send.disabled")
            ck['mic_on'] = True
            p.wait_for_function('!!input.value',timeout=14500)
            self.shot(key+'-echo')
            until = time.monotonic()+13
            while time.monotonic()<until and not any(d.get('text') for d in self.packets):
                p.wait_for_timeout(80)
            final = next((d for d in self.packets if d.get('text')),None)
            require(final, 'No ASR final via WebSocket')
            r.update(heard=final['text'], revision=final['revision'])
            ck['asr'] = bool(re.search(r['asr'],r['heard'],re.I))
            if key=='stopvoice':
                ck['echo'] = bool(p.locator('#input').input_value() or any(d.get('partial') for d in self.packets))
            else:
                p.wait_for_function('s=>input.value===s && transcript.textContent===s',arg=r['heard'],timeout=3500)
                ck['echo'] = True
            self.shot(key+'-final')
            p.wait_for_timeout(550)
            self.off()
            ck['mic_off'] = True
            until = time.monotonic()+self.args.timeout
            mark = 0
            poll_at = time.monotonic()+5
            while time.monotonic()<until:
                if key=='stopvoice':
                    self.shot(key)
                    break
                status = p.evaluate("""t=>{const a=callDiagnostics.marks.filter(m=>m.at_ms>t);
                  return [a.find(m=>m.name==='first_frame'),a.find(m=>m.name==='speech_end'&&m.sequence&&m.final_segment),
                    a.find(m=>['player_error','backend_failure'].includes(m.name)),document.querySelector('#error').innerText]}""", start)
                first, end, error, message = status
                require(not error, str(error))
                if first and not mark:
                    mark = first['at_ms']
                    p.wait_for_timeout(500)
                    r['layout']=p.evaluate(LAYOUT)
                    self.shot(key)
                    if key=='ask':
                        self.captions(r)
                    if key=='stop':
                        r['stop_ms']=p.evaluate('performance.now()')
                        p.click('#stop')
                        p.wait_for_function("h3.player.state!=='speech' && document.querySelector('#stop').disabled",timeout=4000)
                        p.wait_for_timeout(1400)
                        self.shot('stopped')
                        ck['stopped']=p.evaluate("h3.player.state!=='speech' && !h3.player.queue.length")
                        break
                if end:
                    p.wait_for_timeout(650)
                    break
                if time.monotonic()>=poll_at:
                    poll_at = time.monotonic()+5
                    self.guard(1)
                    if any(e['event']=='error' and e['revision']==r['revision'] for e in self.snapshot()['events']):
                        raise RuntimeError(message or 'Server error, see logs')
                p.wait_for_timeout(140)
            else:
                raise TimeoutError('No final playback event')
            r['reply'] = '' if key=='stopvoice' else p.locator('#reply').text_content()
            if key=='ask':
                self.history(r)
            if r.get('motion') or key=='city':
                p.wait_for_timeout(5800 if key=='power' else 1800)
        finally:
            self.off()
            obs = p.evaluate("""t=>({marks:callDiagnostics.marks.filter(m=>m.at_ms>=t),
               echo:vr.echo.filter(x=>x[0]>=t),frames:vr.frames.filter(x=>x[0]>=t),end:performance.now()})""",start)
            snap = self.snapshot()
            events = [e for e in snap['events'] if e['event']!='browser' and e['revision']>=r.get('revision',snap['revision'])]
            after = self.director()
            save(self.out/'logs'/(key+'.json'),dict(**obs,packets=self.packets,typed=self.typed,
                 errors=self.errors,events=events,before=before,after=after))
            if not p.evaluate("document.querySelector('#stop').disabled"):
                p.click('#stop')
                p.wait_for_timeout(550)
        self.validate(r,dict(obs,packets=self.packets),events,before,after,snap,self.target,self.typed,self.errors)

    validate = staticmethod(validate)

    def off(self):
        p = self.page
        if p.locator('#mute').get_attribute('aria-pressed')=='true':
            p.click('#mute')
        p.wait_for_function("!h3.active && !input.readOnly && !input.disabled && !input.value")

    def group(self, pw, name, cases, next_size):
        target = self.target = SIZES.get(name,self.original)
        self.guard(0)
        current = self.api('engine')['config']
        require(current==dict(self.config,**dimensions(self.changed or self.original)),
                'Concurrent configuration change')
        if size(current)!=target:
            require(current==self.config,'Configuration changed')
            self.changed = target
            self.api('engine/config',dimensions(target))
        g = dict(name=name,size=target)
        self.groups.append(g)
        self.mic = (self.out/'cache'/'mic.wav').resolve()
        initial = cases[0]['id'] if cases else next(iter(self.rows))['id']
        shutil.copyfile(self.out/'audio'/(initial+'.wav'), self.mic)
        wide = dimensions(target)['width']>dimensions(target)['height']
        w,h = (844,390) if wide else (390,844)
        browser = pw.chromium.launch(channel='chrome',headless=True,args=[
            '--force-device-scale-factor=2','--use-fake-device-for-media-stream','--use-fake-ui-for-media-stream',
            '--use-file-for-fake-audio-capture='+str(self.mic),'--autoplay-policy=no-user-gesture-required'])
        ctx = browser.new_context(viewport=dict(width=w,height=h),device_scale_factor=2,
                    record_video_dir=self.out/'raw',record_video_size=dict(width=w*2,height=h*2),
                    locale='en-US',is_mobile=True,has_touch=True)
        p = self.page = ctx.new_page()
        p.set_default_timeout(10000)
        self.packets,self.errors,self.typed = [],[],[]
        p.on('pageerror',lambda e:self.errors.append(str(e)))
        p.on('websocket',lambda ws:ws.on('framereceived',lambda data:self.packets.append(json.loads(data))) if '/voice' in ws.url else None)
        p.on('request',lambda req:self.typed.append(req.url) if req.url.endswith('/messages') else None)
        p.add_init_script(OBSERVER)
        video = p.video
        self.sid = None
        try:
            self.guard(0)
            p.goto(self.args.base+'/v2/',wait_until='domcontentloaded')
            p.wait_for_function("window.h3?.session && h3.connection.status==='online' && h3.player.hasFrame && !engSize.disabled",timeout=40000)
            g['sid'] = self.sid = p.evaluate('h3.session')
            print('READY',name,self.sid,target,flush=True)
            for _ in range(160):
                hlt = self.guard(1)
                if hlt['tela'].get('ok') and hlt['resolution']==target:
                    break
                p.wait_for_timeout(800)
            else:
                raise TimeoutError('Engine startup or size mismatch')
            self.restore()
            for spec in cases:
                self.guard(1)
                self.record(spec,self.voice)
                require(self.api('health')['active_sessions']==1,'Concurrent session, stopping')
            if next_size and next_size!=target and next_size in SIZES.values():
                sw = self.record(dict(id='size-'+name,expect='Select '+next_size+' in Settings and verify saved dimensions and automatic layout.'),
                                 lambda r:self.switch(next_size,r))
                require(sw['pass'],'UI resolution switch failed')
            self.record(dict(id='hangup-'+name,expect='Hang up, stop playback, close the session, exit the engine and release GPU memory.'),self.hangup)
        finally:
            try:
                if not p.is_closed() and p.evaluate('!!window.h3?.session'):
                    p.click('#hangup',timeout=3500)
                    p.wait_for_timeout(900)
            finally:
                ctx.close()
                browser.close()
                video.path().replace(self.out/'raw'/(name+'.webm'))
                save(self.out/'logs'/(name+'-browser.json'),self.errors)

    def run(self, specs):
        h = self.guard(0)
        self.config = self.api('engine')['config']
        self.original = size(self.config)
        self.report.update(original=self.original, release=h['release'],gpu_before=gpu())
        save(self.out/'preflight.json', dict(config=self.config,health=h))
        groups = list(dict.fromkeys(s['group'] for s in specs))
        if SIZES.get(groups[-1],self.original)!=self.original:
            groups.append('restore')
        try:
            with sync_playwright() as pw:
                for i,name in enumerate(groups):
                    following = SIZES.get(groups[i+1]) if i+1<len(groups) else None
                    self.group(pw,name,[s for s in specs if s['group']==name],following)
        except Exception as e:
            self.report['fatal'] = str(e)
            raise
        finally:
            try:
                self.restore()
                final = self.api('health')
                self.report.update(active_sessions=final['active_sessions'],gpu_after=gpu(),
                    resolution_after=final['resolution'],restored=self.config==self.api('engine')['config']
                    and final['resolution']==self.original and not final['active_sessions'])
            finally:
                self.client.close()
                self.flush()
        return self.report['restored'] and all(r['pass'] for r in self.rows)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--base',default='http://127.0.0.1:8870')
    ap.add_argument('--promo',action='store_true',help='After a successful full local run, render both MP4 cuts and the review page')
    ap.add_argument('--suite',choices=['smoke','full','portrait','landscape','story'],default='smoke')
    ap.add_argument('--out',type=Path,default=DOC/'runs'/datetime.now().strftime('%Y%m%d-%H%M%S'))
    ap.add_argument('--recheck',type=Path,help='Audit recorded evidence offline without contacting the service')
    ap.add_argument('--check-audio',action='store_true',help='Synthesize audio, run local CPU VAD/ASR and exit')
    ap.add_argument('--audio-only',action='store_true')
    ap.add_argument('--rate',type=int,default=0)
    ap.add_argument('--timeout',type=float,default=210)
    args = ap.parse_args()
    if args.suite=='story':
        if args.audio_only or args.recheck or args.rate:
            ap.error('Use --check-audio for the fixed-rate story or voice_story.py --audit to recheck a capture')
        cmd=[sys.executable,'-X','utf8',str(Path(__file__).with_name('voice_story.py')),
             '--base',args.base,'--timeout',str(args.timeout)]
        if '--out' in sys.argv or any(a.startswith('--out=') for a in sys.argv):
            cmd.extend(['--out',str(args.out)])
        if args.check_audio:
            cmd.append('--check-audio')
        raise SystemExit(subprocess.call(cmd))
    if args.recheck:
        raise SystemExit(0 if recheck(args.recheck) else 1)
    if args.promo and (args.suite!='full' or args.audio_only or args.check_audio):
        ap.error('--promo needs --suite full and live playback')
    args.base=args.base.rstrip('/')
    specs = json.loads(TABLE.read_text('utf8'))
    if args.suite!='full':
        specs = [s for s in specs if s['group']==('base' if args.suite=='smoke' else args.suite)]
    out=args.out.resolve()
    require(not (out/'report.json').exists(),'Use a fresh output directory')
    print(out,flush=True)
    synthesize(out/'audio',args.rate)
    if out!=DOC:
        shutil.copyfile(TABLE,out/'commands.json')
    if args.check_audio:
        import asyncio
        raise SystemExit(0 if asyncio.run(check_audio(out)) else 1)
    if not args.audio_only:
        if not Runner(args,out).run(specs):
            raise SystemExit(1)
        if args.promo:
            for tool in ('voice_promo.py','voice_review.py'):
                subprocess.run([sys.executable,'-X','utf8',str(Path(__file__).with_name(tool)),str(out)],check=True)


if __name__=='__main__':
    main()
