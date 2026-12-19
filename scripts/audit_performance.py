"""Validate one-shot evidence and independently transcribe published audio."""
import asyncio,json,hashlib,subprocess
from pathlib import Path
from app import native_asr
from scripts.accept_unified_actions import CASES,ROOT
from scripts.pipeline_lab import INPUT
BASE=ROOT/'evidence/head100'

def read(p):return json.loads(p.read_text('utf8'))

def verify(path):
    desc=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_entries',
        'stream=codec_type,nb_frames,duration','-of','json',str(path)]))
    streams={s['codec_type']:s for s in desc['streams']}
    assert set(streams)=={'video','audio'}
    assert int(streams['video']['nb_frames'])==100
    assert abs(float(streams['audio']['duration'])-100/24)<.05
    return dict(sha256=hashlib.sha256(path.read_bytes()).hexdigest(),streams=streams)

async def main():
    rows=[]
    for name,text in CASES:
        d,=[p.parent for p in BASE.glob('*/'+name+'/case.json')]
        r=read(d/'case.json');joint=r['joint'];req=r['request']
        assert r['user']==text and not joint['degraded'] and joint['model_calls']==1
        assert json.loads(joint['raw_json'])==joint['output']
        assert [e['attempt'] for e in r['events'] if e['event']=='render_attempt']==[0]
        assert req['seed']==43 and req['audio']=='generate' and req['frames']==100
        assert 'No subtitles, no captions, no burned-in text' in req['prompt']
        line=joint['output']['reply']
        assert '<d>[Chinese] '+line+'</d>' in req['prompt'] and r['segment']['text']==line
        if text.startswith('请说'):assert line==text.split('“')[1].rstrip('”')
        else:assert 18<=sum(c.isalnum() for c in line)<=20
        v=d/'video.mp4'
        row=dict(name=name,user=text,directory=d.relative_to(BASE).as_posix(),reply=line,
                 model_calls=joint['model_calls'],attempt=0,**verify(v),asr=await native_asr.verify(v,[line]))
        if 'jump' in name:
            data=read(d/'feet.json')
            assert data['min_inliers']>=50 and data['max_residual']<1 and data['five_frame_min']>10
        if name=='08-wide':
            assert joint['output']['camera']['instruction']=='wide' and '镜头现在慢慢拉远' in line
            assert read(d/'measurements.json')['face_change']<-.5
        rows.append(row)
        print(name,line,row['asr']['recognized'],row['asr']['exact'])
    (BASE/'actions.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2),'utf8')
    for folder in ('ab124','ab100','fast100','chain100'):
        for d in (BASE/folder).glob('run-*'):
            if not (d/'segment-1.mp4').exists():continue
            words=INPUT.split('：',1)[1].split('。')[:3]
            checks=[await native_asr.verify(d/f'segment-{i}.mp4',[word]) for i,word in enumerate(words,1)]
            print(d.parent.name,d.name,[c['exact'] for c in checks])
            (d/'asr-published.json').write_text(json.dumps(checks,ensure_ascii=False,indent=2),'utf8')
if __name__=='__main__':asyncio.run(main())
