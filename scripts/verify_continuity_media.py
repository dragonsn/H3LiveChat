"""Independent timing, handoff and format checks against the recorded and delivered video."""
from pathlib import Path
import csv, json, sys, hashlib
import cv2
from summarize_continuity import DATA, REPORT

def verify(label):
    base=DATA/label
    meta=json.loads((base/'browser.json').read_bytes())
    session=base/'runtime'/meta['sid']
    stream=cv2.VideoCapture(str(base/'evidence/playback.webm'))
    last=last_motion=None
    freezes=[]
    pts_gap=0
    count=0
    while True:
        ok,img=stream.read()
        if not ok:break
        t=stream.get(cv2.CAP_PROP_POS_MSEC)
        count+=1
        if last is not None:
            pts_gap=max(pts_gap,t-previous)
            if cv2.absdiff(last,img).mean()>.0004*255:
                if t-last_motion>200:
                    freezes.append([round(last_motion),round(t)])
                last_motion=t
        else:last_motion=t
        previous=t
        last=img
    stream.release()
    assert count>200
    with (REPORT/(label+'-clips.csv')).open(encoding='utf-8-sig') as f:
        clips=list(csv.DictReader(f))
    formats={}
    seeds=[]
    for item in clips:
        key=item['clip']
        speech=key.startswith('speech:')
        if speech:
            n=int(key.split(':')[1])
            stem=session/f'{n:04d}'
            out=stem.with_suffix('.mp4')
            path=stem.with_suffix('.attempt0.h3')
        else:
            out=base/'runtime/h3idle/archived-cast'/(key+'.mp4')
            path=out.with_suffix('.raw')
            seeds.append(int(item['seed']))
        req=json.loads(Path(str(path)+'.submitted.json').read_bytes())
        assert req['handoff']=='latent' and req['tail_header']=='7'
        stream=cv2.VideoCapture(str(out))
        n=int(stream.get(cv2.CAP_PROP_FRAME_COUNT))
        width,height=[int(stream.get(k)) for k in (cv2.CAP_PROP_FRAME_WIDTH,cv2.CAP_PROP_FRAME_HEIGHT)]
        fps=stream.get(cv2.CAP_PROP_FPS)
        stream.release()
        assert (width,height)==(320,512)
        assert abs(fps-int(item['fps']))<.01
        assert n==int(item['frames'])
        if not speech:
            assert fps==16 and int(item['steps'])==4 and req['prefix_steps']==7
        else:
            assert fps==24 and int(item['steps']) in (3,4)
        if req['canvas']:
            assert req['prefix_steps']==7 and req['skip_frames']==22
            assert req['publish_frames']==n
        kind=f"{width}x{height} {req['frames']}->{n} @ {round(fps)} fps / {item['steps']} steps"
        formats[kind]=formats.get(kind,0)+1
        private=base/'handoff-cache'/out.relative_to(base/'runtime').with_suffix('.tail.safetensors')
        digest=json.loads(out.with_suffix('.tail.handoff').read_bytes())['sha256']
        assert digest==hashlib.sha256(private.read_bytes()).hexdigest()
    assert len(set(seeds))==len(seeds)
    report=dict(build=meta['build'],session=meta['sid'],recorded_frames=count,
             max_recording_pts_gap_ms=pts_gap,low_motion_over_200ms=freezes,formats=formats,
             unique_idle_seeds=len(seeds),playing_clips=len(clips))
    (REPORT/(label+'-media.json')).write_text(json.dumps(report,indent=2),'utf8')
    print(report)

if __name__=='__main__':
    for label in sys.argv[1:]:verify(label)
