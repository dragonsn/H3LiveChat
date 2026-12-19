"""Align the browser viewport to the player's unmodified WebAudio and audit every clip."""
import json
from pathlib import Path
import subprocess
import sys

import cv2
import numpy as np
from scipy.signal import correlate


def read(path):
    return json.loads(path.read_bytes())


def mono(path):
    raw=subprocess.check_output(['ffmpeg','-v','error','-copyts','-i',str(path),'-vn',
        '-af','aresample=async=1:first_pts=0','-ac','1','-ar','16000','-f','f32le','pipe:1'])
    return np.frombuffer(raw,np.float32)


def match(recording, clip):
    # Chromium can stop audio packets at the start of the last silent tail.
    # Pad the analysis buffer only. Output always uses the original Opus packets.
    recording=np.pad(recording,(0,16000))
    peak=correlate(recording,clip,mode='valid',method='fft')
    start=int(np.argmax(peak))
    score=float(peak[start]/(np.linalg.norm(clip)*np.linalg.norm(recording[start:start+len(clip)])))
    return start/16000,round(score,4)


def sync(screen):
    source=cv2.VideoCapture(str(screen))
    seen=False
    for _ in range(700):
        ok,image=source.read()
        if not ok:break
        b,g,r=image[100,10]
        if b>220 and r>220 and g<50:
            seen=True
        elif seen:
            return source.get(cv2.CAP_PROP_POS_MSEC)/1000
    raise ValueError('Missing recording sync frame')


def main(folder, target):
    screen,player=folder/'screen.webm',folder/'evidence/player.webm'
    report=read(folder/'browser.json')
    assert not report['errors'] and not report['jsErrors']
    runtime=folder/'runtime'/report['sid']
    events=runtime/'events.jsonl'
    calls={}
    if events.is_file():
        with events.open(encoding='utf8') as stream:
            calls={e['revision']:e['model_calls'] for e in map(json.loads,stream)
                   if e['event']=='direction' and 'model_calls' in e}
    audio=mono(player)
    start=sync(screen)
    rows=[]
    offsets=[]
    for turn in report['turns']:
        ui=turn['ui']
        for seq in turn['sequences']:
            path=runtime/f'{seq:04d}.mp4'
            clip=mono(path)
            at,score=match(audio,clip)
            mark=next(m for m in report['marks'] if m['name']=='first_frame' and m.get('sequence')==seq)
            t=(mark['at_ms']-report['started'])/1000-mark['media_time']
            offsets.append(t-at)
            quality=read(path.with_suffix('.quality.json'))[0]['asr']
            req=read(path.with_suffix('.attempt0.h3.request.json'))
            sent=read(path.with_suffix('.attempt0.h3.submitted.json'))
            assert req['prompt']==sent['prompt']
            marker={'en':'English','ja':'Japanese','ko':'Korean'}.get(ui['language'].split('-')[0],'Chinese')
            assert f"<d>[{marker}] {quality['expected']}</d>" in sent['prompt']
            if ui['language']=='sc':assert 'Chengdu accent' in sent['prompt']
            if ui['language']=='yue':assert 'Cantonese' in sent['prompt']
            info=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_entries',
                'stream=codec_name,width,height,r_frame_rate,nb_frames,duration','-of','json',str(path)]))['streams']
            assert (info[0]['width'],info[0]['height'],info[0]['r_frame_rate'])==(320,512,'24/1')
            assert not quality['audio_empty'] and req['audio']=='generate'
            rows.append(dict(sequence=seq,screen_s=round(t,3),ui=ui,decision=turn.get('decision'),
                model_calls=calls.get((turn.get('decision') or {}).get('revision')),
                detected_language=quality.get('detected_language'),
                speech=quality['expected'],recognized=quality['recognized'],exact=quality['exact'],
                prompt=sent['prompt'],settings={k:req[k] for k in ['size','steps','frames','sampler','audio','seed']},
                streams=info))
    delta=round(float(np.median(offsets)),4)
    end=max(m['at_ms'] for m in report['marks'] if m['name']=='speech_end' and m.get('sequence'))
    duration=(end-report['started'])/1000+.7
    target.parent.mkdir(exist_ok=True,parents=True)
    print('sync',start,offsets,flush=True)
    subprocess.run(['ffmpeg','-v','error','-n','-copyts','-i',str(screen),'-itsoffset',str(delta),'-i',str(player),
        '-map','0:v','-map','1:a','-vf',f'trim=start={start:.3f},setpts=PTS-STARTPTS',
        '-t',str(duration),'-c:v','libvpx-vp9','-row-mt','1','-threads','6','-speed','4','-crf','16','-b:v','0',
        '-c:a','copy',str(target)],check=True)
    final=mono(target)
    for row in rows:
        at,score=match(final,mono(runtime/("%04d.mp4"%row['sequence'])))
        row.update(audio_s=round(at,3),correlation=score)
        print(row['ui']['language'],row['speech'],row['detected_language'],row['recognized'],row['screen_s'],row['audio_s'],score)
        assert abs(at-row['screen_s'])<.2 and score>.80
    evidence=dict(source=folder.name,chrome=report['chrome'],voice=report['voice'],build=report['build'],
                  errors=report['errors'],page_errors=report['jsErrors'],capture_start_s=start,
                  audio_shift_s=delta,turns=rows)
    target.with_suffix('.json').write_text(json.dumps(evidence,indent=2,ensure_ascii=False),'utf8')



def highlights(source, target):
    """Keep the browser UI and original speech, trimming only the gaps between short turns."""
    record=read(source.with_suffix('.json'))
    turns=record['turns']
    # Chrome may omit silent Opus blocks. Fill timestamp gaps before cutting,
    # otherwise the first audible word can jump to the start of each excerpt.
    filters=[f'[0:a]aresample=async=1:first_pts=0,apad=pad_dur=1,asplit={len(turns)}'+
             ''.join(f'[src{i}]' for i in range(len(turns)))]
    labels=[]
    for i,row in enumerate(turns):
        start=row['screen_s']-.55
        end=start+5
        assert start>=0 and float(row['streams'][0]['duration'])<4.4
        assert i==0 or start>turns[i-1]['screen_s']+4.45
        filters.extend([
            f'[0:v]trim=start={start:.3f}:end={end:.3f},setpts=PTS-STARTPTS[v{i}]',
            f'[src{i}]atrim=start={start:.3f}:end={end:.3f},asetpts=PTS-STARTPTS[a{i}]',
        ])
        labels.append(f'[v{i}][a{i}]')
    filters.append(''.join(labels)+f'concat=n={len(turns)}:v=1:a=1[v][a]')
    subprocess.run(['ffmpeg','-v','error','-n','-i',str(source),'-filter_complex',';'.join(filters),
                    '-map','[v]','-map','[a]','-c:v','libx264','-crf','15','-preset','fast',
                    '-pix_fmt','yuv420p','-c:a','aac','-b:a','160k','-movflags','+faststart',str(target)],check=True)
    audio=mono(target)
    original=mono(source)
    for i,row in enumerate(turns):
        start=round(row['audio_s']*16000)
        at,score=match(audio,original[start:start+64000])
        row.update(screen_s=round(i*5+.55,2),audio_s=round(at,3),correlation=score)
        print(row['ui']['transcript'],row['screen_s'],row['audio_s'],score)
        assert abs(at-row['screen_s'])<.2 and score>.8
    target.with_suffix('.json').write_text(json.dumps(dict(source=source.name,turns=turns),
        ensure_ascii=False,indent=2),'utf8')


if __name__=='__main__':
    if sys.argv[1]=='--highlights':
        highlights(Path(sys.argv[2]),Path(sys.argv[3]))
    else:
        main(Path(sys.argv[1]),Path(sys.argv[2]))
