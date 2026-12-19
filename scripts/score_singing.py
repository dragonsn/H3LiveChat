"""Compare Chrome's actual recording to each delivered A/V clip without changing either."""
import argparse
import hashlib
import json
from pathlib import Path

import av
import cv2
import numpy as np
from scipy.signal import correlate


def read(path):
    return json.loads(path.read_bytes())


def decode(path, *, labelled=False):
    pictures, times, audio = [], [], []
    with av.open(str(path)) as movie:
        v, a = movie.streams.video[0], movie.streams.audio[0]
        assert (v.width, v.height) == (736 if labelled else 320, 512)
        info = dict(size=[v.width,v.height], fps=float(v.average_rate or 0), hz=a.rate)
        if path.suffix == '.mp4':
            assert v.average_rate == 24 and a.start_time == v.start_time == 0
            info['duration_delta_ms'] = round(float(a.duration*a.time_base-v.duration*v.time_base)*1000,3)
        for f in movie.decode():
            if isinstance(f, av.VideoFrame):
                times.append(f.time)
                pictures.append(cv2.resize(f.to_ndarray(format='gray')[:, -320:],(40,64),interpolation=cv2.INTER_AREA))
            else:
                audio.append((round(f.time*16000), f.to_ndarray().mean(axis=0)[::a.rate//16000]))
    # Chrome packet timestamps jitter by ~10 ms. Decode contiguous packets
    # gaplessly, only re-anchor at a real idle gap, as a player would.
    samples = np.zeros(max(t+len(x) for t,x in audio)+16000, np.float32)
    end = -16000
    for t,x in audio:
        if abs(t-end) > 1600:
            end = t
        samples[max(end,0):end+len(x)] = x[max(0,-end):]
        end += len(x)
    info.update(frames=len(pictures), video_end_s=round(times[-1],3))
    if path.suffix == '.webm':
        # MediaRecorder uses variable frame timing. The container may report
        # the monitor refresh rate instead of the captured canvas cadence.
        info['container_fps'] = info.pop('fps')
        info['observed_fps'] = round((len(times)-1)/(times[-1]-times[0]), 2)
    return np.array(times),np.array(pictures,np.float32),samples[:end],info


def compare(run, movie):
    """Verify each fixed-seed H3 source against the corresponding Chrome replay."""
    _, _, audio, capture = decode(movie, labelled=True)
    report = dict(run=run.name, sha256=hashlib.sha256(movie.read_bytes()).hexdigest(),
                  recording=capture, clips=[])
    parent = lyric = None
    for seed in (43, 44):
        for style in ('speech', 'bare', 'sing', 'aria', 'folk'):
            path = run/'runtime/comparison'/f'{seed}-{style}.mp4'
            data = read(path.with_suffix('.json'))
            wire = read(path.with_suffix('.raw.submitted.json'))
            req, asr = data['request'], data['asr']
            assert req['seed'] == seed and req['sampler'] == 'euler_ancestral'
            assert req['audio'] == 'generate' and not asr['tts_calls'] and not asr['audio_empty']
            assert req['steps'] == 3 and req['prompt'] == wire['prompt']
            assert wire['frames'] == 124 and wire['skip_frames'] == 22 and wire['prefix_steps'] == 7
            assert data['publication']['crf'] == 27
            if not parent:
                parent, lyric = wire['parent_sha256'], asr['expected']
            assert parent == wire['parent_sha256'] and lyric == asr['expected']
            t, _, pcm, info = decode(path)
            assert len(t) == wire['publish_frames'] == 100 and np.allclose(t, np.arange(100)/24)
            pcm = pcm[:64000]
            # Restrict the search to this pass, as two prompts may sound very similar.
            start = int(max(0, len(report['clips'])*100/24 - .5)*16000)
            corr = correlate(audio[start:start+96000], pcm, mode='valid', method='fft')
            index = int(corr.argmax())
            pos = start+index
            score = float(corr[index]/(np.linalg.norm(pcm)*np.linalg.norm(audio[pos:pos+len(pcm)])))
            assert np.isfinite(score) and score > .8, (path, score)
            report['clips'].append(dict(seed=seed, style=style, job=wire['job_id'], prompt=wire['prompt'],
                asr=asr['recognized'], audio_start_s=round(pos/16000,3), audio_correlation=round(score,3), **info))
    return dict(report, parent=parent, lyric=lyric)


def measure(run):
    browser = read(run/'browser.json')
    marks = browser['marks']
    events = [json.loads(x) for x in (run/'runtime'/browser['sid']/'events.jsonl').read_bytes().splitlines()]
    clips = [e for e in events if e['event']=='segment']
    inputs = {e['revision']:e['text'] for e in events if e['event']=='user'}
    calls = {e['revision']:e['model_calls'] for e in events if e['event']=='direction'}
    screen, pixels, recording, _ = decode(run/'evidence/playback.webm')
    report = dict(run=run.name, chrome=browser['chrome'], errors=browser['errors'], duration_s=float(screen[-1]),
                  dropped=max(x[4] or 0 for x in browser['samples'] if x[2]=='speech'),
                  fallback_s=read(run/'evidence/playback.json')['fallback_seconds'], segments=[])
    report['turns'] = [dict(turn=k, user=msg, model_calls=calls.get(k)) for k,msg in inputs.items()]
    previous = None
    for e in clips:
        seq = e['sequence']
        def mark(name):
            return next(m['at_ms'] for m in marks if m['name']==name and m.get('sequence')==seq)
        source = run/'runtime'/browser['sid']/f'{seq:04}.mp4'
        t, frames, pcm, info = decode(source)
        assert len(t)==e['frames'] and np.max(np.abs(t-np.arange(len(t))/24))<.0001
        assert e['audio']=='generate' and e['attempts']==1 and not e['tts_calls']
        assert e['skip_frames']==22 and e['postprocess']['frames']==len(t)
        # Align audio by waveform, preserving idle gaps.
        # The final Opus packet may not contain the AAC padding at the tail.
        pcm = pcm[:int((t[-1]-.10)*16000)]
        corr = correlate(recording, pcm, mode='valid', method='fft')
        pos = int(corr.argmax())
        score = float(corr[pos]/(np.linalg.norm(pcm)*np.linalg.norm(recording[pos:pos+len(pcm)])))
        # Find the visual offset independently within +/- 250 ms. Ignore fades at both ends.
        voice = pos/16000
        mask = (screen>voice+.5) & (screen<voice+t[-1]-.4)
        region = pixels[mask]
        def loss(offset):
            idx = np.floor((screen[mask]-voice-offset/1000)*24).astype(int)
            return np.mean(np.abs(region-frames[idx]))
        delay = min(range(-250,251,5),key=loss)
        req = read(source.with_suffix('.attempt0.h3.request.json'))
        wire = read(source.with_suffix('.attempt0.h3.submitted.json'))
        assert req['prompt']==wire['prompt'] and req['steps']==3 and req['size']=='320x512'
        asr = read(source.with_suffix('.quality.json'))[0]['asr']
        row = dict(sequence=seq,turn=e['revision'],text=e['text'],asr=asr['recognized'],job=wire['job_id'],
                   seed=req['seed'],steps=req['steps'],sampler=req['sampler'],prompt=wire['prompt'],
                   render_frames=e['render_frames'],skip_frames=e['skip_frames'],audio=e['audio'],**info,
                   screen_audio_start_s=round(voice,3),audio_correlation=round(score,3),
                   approx_screen_video_minus_audio_ms=delay,
                   first_sound_after_frame_ms=round(mark('first_sound')-mark('first_frame'),1),
                   switch_ms=round(mark('first_frame')-previous,1) if e['segment_index']>1 else None)
        previous = mark('speech_end')
        report['segments'].append(row)
        print(seq, row['text'],row['screen_audio_start_s'],row['audio_correlation'],delay,
              row['duration_delta_ms'],row['switch_ms'],flush=True)
    assert len(clips)==sum(m['name']=='speech_end' and bool(m.get('sequence')) for m in marks)
    assert set(inputs) == {e['revision'] for e in clips}
    return report


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('run', type=Path)
    cli.add_argument('output', type=Path)
    cli.add_argument('--comparison', type=Path, help='two-seed labelled replay, instead of a browser call')
    args = cli.parse_args()
    result = compare(args.run, args.comparison) if args.comparison else measure(args.run)
    args.output.write_text(json.dumps(result,indent=2,ensure_ascii=False),'utf8')
