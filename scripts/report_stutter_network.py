"""Compact browser/server evidence for isolated, generated multi-turn tests."""
import json
import sys
from pathlib import Path
import av
import numpy as np
from scipy.signal import correlate
from analyze_phone_stutter import audio, edges

ROOT = Path(__file__).resolve().parents[1]


def load(path):
    return json.loads(path.read_bytes())


def summarize(label):
    folder=ROOT/'qa-records/long-dialogue'/label
    assert (folder/'state/selftest.json').exists()
    browser=load(folder/'browser.json')
    session=folder/'runtime'/browser['sid']
    events=[json.loads(s) for s in (session/'events.jsonl').read_bytes().splitlines()]
    marks=browser['marks']
    recording=load(folder/'evidence/playback.json')
    captured=audio(folder/'evidence/playback.webm')
    origin=next(m['at_ms'] for m in marks if m['name']=='recording_start')
    turns=[]
    inputs=[m['at_ms'] for m in marks if m['name']=='input_submit']
    for d in (e for e in events if e['event']=='direction'):
        begin=inputs[len(turns)]
        rev=d['revision']
        wait=next((round(e['wait_s']*1000) for e in events
                   if e['event']=='playout' and e['revision']==rev),0)
        rows=[]
        previous_audio_end=None
        for e in events:
            if e['event']!='segment' or e['revision']!=rev:continue
            n=e['sequence']
            group=[m for m in marks if m.get('sequence')==n]
            def mark(name):
                return next(m for m in group if m['name']==name)
            def ms(name):
                return round(mark(name)['at_ms']-begin,1)
            end=mark('speech_end')
            start=mark('clip_start')
            sound=next((m for m in group if m['name']=='first_sound'),None)
            quality=load(session/f'{n:04d}.quality.json')[0]
            job=load(session/f'{n:04d}.attempt0.h3.submitted.json')
            if e['segment_index']>1 and job.get('parent_sha256'):
                assert job['parent_sha256']==load(session/f'{n-1:04d}.tail.handoff')['sha256']
            with av.open(session/f'{n:04d}.mp4') as src:
                v=src.streams.video[0]
                assert (v.width,v.height,v.average_rate)==(320,512,24)
                assert sum(1 for f in src.decode(video=0))==e['frames']
            transfers=[dict(start=round(t-begin),headers=round(h-begin),finish=round(f-begin),bytes=size)
                       for path,t,h,f,size in browser['network'] if path.endswith(f'/segments/{n}.mp4')]
            play=ms('clip_start')
            finish=ms('speech_end')
            first=ms('first_sound') if sound else None
            last=round(end['last_sound_ms']-begin,1) if end.get('last_sound_ms') else None
            original=audio(session/f'{n:04d}.mp4')
            head,tail=edges(original)
            # Match two seconds of speech in the actual recorded audio.
            # Phase errors or a repeated stale clip will lower the correlation.
            ref_start=max(head+50,round(start.get('media_time',0)*1000)+80)
            ref=original[ref_start*16:(ref_start+2000)*16]
            expected=round(start['at_ms']-origin-start.get('media_time',0)*1000)
            lo=max(0,expected+ref_start-850)*16
            search=captured[lo:lo+len(ref)+1700*16]
            corr=correlate(search,ref,mode='valid',method='fft')
            k=int(np.argmax(corr))
            match=float(corr[k]/(np.linalg.norm(ref)*np.linalg.norm(search[k:k+len(ref)])))
            aligned=round((k+lo)/16-ref_start)
            # AAC padding and 10 ms RMS blocks can extend past the last frame.
            source_tail=max(0,round(e['duration']*1000)-tail)
            extra=round(aligned-previous_audio_end,1) if previous_audio_end is not None else None
            previous_audio_end=aligned+e['duration']*1000
            rows.append(dict(seq=n,text=e['text'],recognized=quality['asr'].get('recognized'),
                        render=round(e['render_s']*1000),render_and_publish=round(e['total_s']*1000),
                        request_to_publish=round(e['request_latency_s']*1000),
                        received=ms('segment_received'),transfers=transfers,play=play,frame=ms('first_frame'),
                        voice=first,last=last,end=finish,frames=e['frames'],prefix=job.get('prefix_steps'),
                        source_head=head,source_tail=source_tail,
                        source_gap=rows[-1]['source_tail']+head if rows else None,
                        audio_match=round(match,3),aligned_minus_expected=aligned-expected,
                        audio_extra_ms=extra,
                        steps=load(session/f'{n:04d}.attempt0.h3.request.json')['steps'],
                        handoff=round(play-rows[-1]['end'],1) if rows else None,
                        gap=round(first-rows[-1]['last'],1) if rows and first and rows[-1]['last'] else None,
                        wall_excess=round(finish-play-1000*(e['duration']-start.get('media_time',0)),1),
                        waits_after_start=[round(m['at_ms']-begin,1) for m in group
                           if m.get('media_event')=='waiting' and start['at_ms']<m['at_ms']<end['at_ms']]))
        assert len(rows)==d['segment_count']
        assert mark('speech_end')['final_segment']
        reserve=next((m for m in marks if m['name']=='speech_reserve' and m['sequence']==rows[0]['seq']),{})
        turns.append(dict(director=round(d['parse_s']*1000),calls=d['model_calls'],idle_wait=wait,
                     requested_s=d.get('requested_seconds'),reserve_extra_ms=reserve.get('extra_ms'),
                     play_excess_ms=round(rows[-1]['end']-rows[0]['play']-sum(m['frames'] for m in rows)*1000/24,1),
                     first_voice=rows[0]['voice'],playing=round(rows[-1]['end']-rows[0]['play'],1),segments=rows))
    failures=[m for m in marks if m['name']=='backend_failure']
    assert len(turns)+len(failures)==len(inputs)
    result={k:browser[k] for k in ('chrome','build','direct','latency_ms','down_bps','errors')}
    result['voice_input']=browser.get('voice',False)
    result.update(turns=turns,fallback_s=round(recording['fallback_seconds'],3),
                  max_static_s=round(recording['max_static_s'],3),
                  dropped=max(x[4] or 0 for x in browser['samples']),
                  issues=[m for m in marks if m['name'] in ('stream_fallback','speech_fetch_failed',
                         'backend_failure','player_error','wait_released_12s')])
    (ROOT/'docs/stutter-network'/f'{label}.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n','utf8')
    print(label, result['fallback_s'],result['max_static_s'],result['dropped'],result['issues'])
    for t in turns:
        print(t['director'],t['calls'],t['idle_wait'],t['first_voice'],t['playing'],
              [s['handoff'] for s in t['segments']], [s['gap'] for s in t['segments']],
              [s['wall_excess'] for s in t['segments']])


if __name__=='__main__':
    for name in sys.argv[1:]:
        summarize(name)
