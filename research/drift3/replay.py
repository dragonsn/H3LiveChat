"""Read-only archive. One request in flight. Use --run to submit."""
from common import *
import sys,os,asyncio,shutil
sys.dont_write_bytecode=True
sys.path.insert(0,str(REL))
from app import media, handoff,timeline
import cv2 as cv
URL='http://127.0.0.1:8766'
os.environ.update(H3_SUBTITLE_REPAIR='0',H3_TRANSCODE='1',H3_PUBLISH_WIDTH='320',
                  H3_PUBLISH_HEIGHT='512',H3_PUBLISH_CRF='27',H3_PUBLISH_MAXRATE='480k')
def extract(src,dest):
    cap=cv.VideoCapture(str(src))
    cap.set(cv.CAP_PROP_POS_FRAMES,123)
    ok,b=cap.read();cap.release()
    assert ok and b.shape[:2]==(512,320)
    assert cv.imwrite(str(dest),b)
async def run(label):
    assert label in ('latent','off','neutral','literal','seed44','nobloom','pixel7','light','scene')
    start,end=(5,10) if label in ('latent','off') else (7,7)
    out=BASE/label
    out.mkdir(exist_ok=False)
    os.environ.update(H3_PIPELINE_TIMELINE=str(out/'io.jsonl'), H3_HANDOFF='off' if label in ('off','literal','pixel7') else 'latent')
    mode=handoff.mode()
    ext='.tail.png' if mode=='off' else '.tail.safetensors'
    parent=out/(str(start-1)+ext)
    shutil.copyfile(live(start-1,ext) if mode=='off' else tail(start-1),parent)
    for n in range(start,end+1):
        p=request(n)
        assert p['_digest']==sha(tail(n-1)) and Path(p['_context'])==tail(n-1)
        assert p['prompt']==request(1)['prompt']==read(live(n,'.raw.submitted.json'))['prompt']
        assert p['seed']==43 and p['steps']==4 and p['frames']==124
        if mode=='latent':
            p.update(_context=str(parent),_digest=sha(parent))
            if label=='seed44':p['seed']=44
            if label=='nobloom':p['prompt']=p['prompt'].replace('gentle bloom effect, ','')
            if label=='light':
                a=p['prompt'].index('Soft diffused lighting')
                b=p['prompt'].index('Japanese drama aesthetic, soft focus')
                p['prompt']=p['prompt'][:a]+'Even diffuse daylight, matte skin, stable exposure. '+p['prompt'][b:]
            if label=='scene':
                a=p['prompt'].index('Cinematic set')
                b=p['prompt'].index('Soft diffused lighting')
                p['prompt']=p['prompt'][:a]+p['prompt'][b:]
            if label=='neutral':
                a=p['prompt'].index('Cinematic set')
                b=p['prompt'].index('Chinese. Asian.')
                p['prompt']=p['prompt'][:a]+'Plain background. Even diffuse daylight, matte skin, stable exposure. '+p['prompt'][b:]
        else:
            p={k:v for k,v in p.items() if not k.startswith('_')}
            if label!='literal':
                p['prompt']=p['prompt'].replace('The same person.', 'The person in <Picture 1>.')
            p.update(refs=[str(parent)],first_frame=str(parent))
        raw=out/f'{n}.raw.mp4';dest=out/f'{n}.mp4'
        (out/f'{n}.request.json').write_text(json.dumps(p,indent=2))
        result=await media.render(URL,p,raw,priority='idle')
        info=media.publish_video(raw,dest,plate=parent if mode=='off' else None)
        parent=out/(str(n)+ext)
        if mode=='latent':
            data=result.pop('tail_bytes')
            handoff.read_tail(data,p['size'])
            parent.write_bytes(data)
        else: extract(dest,parent)
        obs=result['queue_observation']
        row=dict(mode=mode,label=label,n=n,id=result['job']['id'],seconds=result['http_wall_s'],
                 engine=result['health_before']['version'],tela=result['job'].get('tela'),
                 busy=obs['before_jobs_in_progress'],queued=obs['before_jobs_queued'],
                 source=K[n],prompt_sha=hashlib.sha256(p['prompt'].encode()).hexdigest(),publish=info,
                 raw=sha(raw),online_raw=sha(live(n,'.raw.mp4')),published=sha(dest),online=sha(live(n)),
                 tail=sha(parent),online_tail=sha(tail(n)) if mode=='latent' else sha(live(n,ext)))
        print(label,n,row['id'],round(row['seconds'],2),row['raw']==row['online_raw'],row['published']==row['online'],row['tail']==row['online_tail'],flush=True)
        with (out/'jobs.jsonl').open('a') as f:print(json.dumps(row),file=f)
        timeline.flush()
        if n<end:await asyncio.sleep(1.5)
if __name__=='__main__' and sys.argv[1:2]==['--run']:
    BASE=W
    if any((W/label).exists() for label in sys.argv[2:]):
        import tempfile
        BASE=Path(tempfile.mkdtemp(prefix='repeat-',dir=W))
        print('New run',BASE)
    for label in sys.argv[2:]:
        asyncio.run(run(label))


