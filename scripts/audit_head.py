"""Audit finished isolated browser runs from raw marks, requests and MP4 files."""
import json,statistics,sys,shutil
from pathlib import Path
import cv2
from app import media
from scripts.pipeline_lab import INPUT,ROOT

def read(p):
    return json.loads(p.read_text('utf-8'))

def audit(folder):
    runs=read(folder/'results.json')
    assert len(runs)==3
    rows=[]
    for r in runs:
        d=folder/f"run-{r['run']}"
        marks=read(d/'browser-marks.json')
        events=read(d/'events.json')
        turn,=r['turns']
        assert turn['input']==INPUT and not r['failures']
        joint,=[e for e in events if e['event']=='unified_contract']
        assert not joint['degraded'] and joint['model_calls']==len(joint['calls'])==1
        assert joint['output']['reply']==INPUT.split('：',1)[1]
        assert [e['attempt'] for e in events if e['event']=='render_attempt']==[0,0,0]
        def mark(seq,name):
            m,=[m for m in marks if m.get('sequence')==seq and m['name']==name]
            return m
        segments=turn['segments']
        assert len(segments)==3
        assert ''.join(s['text'] for s in segments)==joint['output']['reply']
        info=[];seams=[];gaps=[];last=None
        for i,s in enumerate(segments,1):
            stem=ROOT/'runtime'/r['session']/f'{i:04}'
            req=read(stem.with_suffix('.attempt0.h3.request.json'))
            assert 'No subtitles, no captions, no burned-in text' in req['prompt']
            assert req['audio']=='generate' and req['seed']==43
            if i>1:assert Path(req['first_frame'])==stem.with_name(f'{i-1:04}.tail.png')
            frames=media.frames_from(stem.with_suffix('.mp4'))
            raw=media.frames_from(stem.with_suffix('.attempt0.h3.mp4'))
            assert len(frames)==s['frames']==req['frames'] and len(raw)==s.get('native_frames',len(raw))
            assert len(frames)==124 if i>1 else len(frames) in (100,124)
            sound=mark(i,'first_sound')
            assert sound['rms']>.008 and 'analyser' in sound['method']
            if last is not None:
                window=[*last,*frames[:4]]
                seams.append([media.mae(a,b) for a,b in zip(window,window[1:])])
                gaps.append(max(0,(mark(i,'first_frame')['perf']-mark(i-1,'speech_end')['perf'])/1000))
            last=frames[-4:].copy()
            shutil.copy2(stem.with_suffix('.mp4'),d/f'segment-{i}.mp4')
            shutil.copy2(stem.with_suffix('.attempt0.h3.request.json'),d/f'request-{i}.json')
            info.append(dict(frames=len(frames),native=len(raw),tail_mae=media.mae(raw[-1],frames[-1]),
                        rms=sound['rms'],sound_s=(sound['perf']-turn['sent_perf_ms'])/1000,
                        render_s=s['render_s'],spoken_chars=sum(c.isalnum() for c in s['text'])))
            cv2.imwrite(str(d/f'sample-{i}.jpg'),cv2.hconcat([frames[j] for j in (0,len(frames)//2,-1)]))
        boundaries=[m['peak_mae'] for m in marks if m['name']=='boundary' and m['state']=='speech']
        assert len(boundaries)==3 and 18<=info[0]['spoken_chars']<=20
        call=joint['calls'][0]
        rows.append(dict(session=r['session'],first_sound_s=info[0]['sound_s'],gaps=gaps,segments=info,
                         seams=seams,canvas=boundaries,model_s=call['total_s'],cached=call['engine_timings']['cache_n'],
                         model_calls=1,renders=3,output=joint['output']))
    summary=dict(first_sound_s=[r['first_sound_s'] for r in rows],
                 gap_p50_s=statistics.median(v for r in rows for v in r['gaps']),
                 file_peak=max(max(x) for r in rows for x in r['seams']),
                 canvas_peak=max(max(r['canvas']) for r in rows))
    print(folder.name,summary)
    (folder/'audit.json').write_text(json.dumps(dict(summary=summary,runs=rows),ensure_ascii=False,indent=2),'utf8')

if __name__=='__main__':
    for label in sys.argv[1:]:audit(ROOT/'evidence/head100'/label)
