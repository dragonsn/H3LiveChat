"""Isolated client. Never run the Web app or write an anchor to its storage."""
import asyncio, contextlib, hashlib, httpx, json, os, socket, struct, subprocess, sys, time
from fractions import Fraction
from pathlib import Path
import cv2 as cv, numpy as np

D=Path(__file__).resolve().parent
ROOT=D.parents[1]
LIVE=ROOT/'releases/latent-20261214-live'
TMP=D/'work'
TMP.mkdir(exist_ok=True)
os.environ.update(H3_PIPELINE_TIMELINE=str(TMP/'io.jsonl'),H3_SUBTITLE_REPAIR='0')
sys.path.insert(0,str(LIVE))
from app import media, handoff, timeline, storage
Q='http://127.0.0.1:8766'
LAB='http://127.0.0.1:18785'
clock=time.perf_counter
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def read(p):return json.loads(p.read_bytes())
def save(p,r):p.write_text(json.dumps(r,indent=2,ensure_ascii=False),'utf8')
token='2b47c4d64503eb5cb62faeff'
i4=LIVE/f'handoff-cache/h3idle/archived-cast/{token}.tail.safetensors'
assert sha(i4)=='6f132250f95e44b3308a2a4518593e1ec0f33f39b3b0c4fcee39f6291fab0e68'
src=read(LIVE/f'runtime/h3idle/archived-cast/{token}.request.json')
wire={k:v for k,v in src.items() if not k.startswith('_')}
assert wire['prompt'].startswith('The same person. Fairy, Human, Fairy. Young adult') and wire['audio']=='none'
assert (wire['steps'],wire['seed'],wire['size'])==(4,43,'320x512')
# Native frame count, delivered frames, exact playback rate
modes={'24':(141,119,Fraction(24)),'20':(124,99,Fraction(20)),
       '16':(107,79,Fraction(16)),'14':(90,68,Fraction(96,7))}
handoff.WINDOWS={k:(n,c) for k,(n,c,fps) in modes.items()}
def canvas(data,size,frames,*,speech=False):
    assert not speech and (frames-22)%17==0
    t=7+(frames-22)//17*5
    g=np.zeros((24,t,32,20),'<f4')
    g[:,:7]=handoff.read_tail(data,size)
    h=json.dumps(dict(__metadata__={'h3_live_prefix_v1':'7'},video=dict(dtype='F32',shape=g.shape,data_offsets=[0,g.nbytes]))).encode()
    h+=b' '*(-len(h)%8)
    return struct.pack('<Q',len(h))+h+g.tobytes()
handoff.canvas=canvas
def publish(raw,pub,n,c,fps):
    if fps==24:
        media.publish_video(raw,pub,target=c,skip=22)
        return []
    cap=cv.VideoCapture(str(raw))
    assert int(cap.get(7))==n and cap.get(5)==24
    cap.release()
    fresh=n-22
    drop=[round((j+.5)*fresh/(fresh-c)) for j in range(fresh-c)]
    vf='trim=start_frame=22,'
    if drop:vf+="select='not("+'+'.join(f'eq(n,{i})' for i in drop)+")',"
    vf+=f'settb=expr=1/{fps.numerator},setpts=N*{fps.denominator},scale=320:512:flags=lanczos+accurate_rnd+full_chroma_int'
    subprocess.run(['ffmpeg','-v','error','-y','-i',str(raw),'-an','-vf',vf,'-r',str(fps),
        '-c:v','libx264','-preset','veryfast','-crf','27','-maxrate','480k','-bufsize','480k',
        '-profile:v','main','-pix_fmt','yuv420p','-g','24','-movflags','+faststart',str(pub)],check=True)
    return drop
client=httpx.Client(trust_env=False,timeout=6)
def health(url):return client.get(url+'/health').raise_for_status().json()
def idle():
    for _ in range(120):
        h=health(Q)
        if h['ready'] and not (h['jobs_queued'] or h['jobs_in_progress']):return h
        time.sleep(.5)
    raise RuntimeError('busy')
def segment(tag,num):return TMP/tag/str(num)
async def chain(tag,mode,spark=0,server=Q,dec='int8',warm=False):
    n,c,fps=modes[mode]
    base=tag=='anchor'
    parent=i4 if base else segment('anchor',6).with_suffix('.tail')
    folder=TMP/tag
    folder.mkdir(exist_ok=True)
    log=LIVE/'runtime/tela-current.log' if server==Q else D/f'{dec}.log'
    for j in ([5,6] if base else [7] if warm else range(7,11)):
        stem=segment(tag,j)
        raw,pub,out,receipt=[stem.with_suffix(k) for k in ('.raw.mp4','.mp4','.tail','.json')]
        assert not receipt.exists(),receipt
        live=idle()
        if server!=Q and live['vram_free_mb']<1100:raise RuntimeError('GPU headroom low')
        pos=log.stat().st_size
        epoch=time.time()
        t=clock()
        payload=dict(wire,frames=n,_context=str(parent),_digest=sha(parent),_handoff='latent',_publish_frames=c)
        if spark:payload.update(spark=True,spark_min_rows=spark,spark_topk=.2,spark_warmup=.2)
        t0=clock()
        result=await media.render(server,payload,raw,priority='idle')
        t1=clock()
        drop=publish(raw,pub,n,c,fps)
        cap=cv.VideoCapture(str(pub))
        assert int(cap.get(7))==c and abs(cap.get(5)-float(fps))<.001,(cap.get(7),cap.get(5))
        cap.set(1,c-1)
        ok,b=cap.read()
        cap.release()
        assert ok and cv.imwrite(str(stem.with_suffix('.png')),b)
        data=result.pop('tail_bytes')
        handoff.read_tail(data,payload['size'])
        storage.atomic_bytes(out,data)
        storage.atomic_json(stem.with_suffix('.handoff'),dict(kind='latent',sha256=sha(out)))
        t2=clock()
        with log.open('rb') as f:
            f.seek(pos)
            proof=[v for v in f.read().decode('utf8','replace').splitlines() if v.startswith(('inpaint h3','decode video_vae','[tela:perf]','plan ','cache prompt','schedule ','drift5 '))]
        a=result['job']
        p=a['tela']
        assert a['frames']==n and any('frozen_steps=7' in l and f'frames={n} ' in l for l in proof),proof
        assert any(('w4a4' if dec=='int4' else 'Decoder int8') in l for l in proof),proof
        r=dict(tag=tag,mode=mode,j=j,server=server,dec=dec,spark=spark,epoch=epoch,frames=n,new=c,fps=str(fps),drop=drop,
            loop=t2-t,render=t1-t0,publish=t2-t1,http=result['http_wall_s'],job=a,proof=proof,
            payload={k:v for k,v in payload.items() if k!='_context'},parent=sha(parent),raw=sha(raw),pub=sha(pub),tail=sha(out),
            vram=live['vram_free_mb'],resident=result['health_before']['residency'],queue=result['queue_observation'])
        save(receipt,r)
        print(tag,j,'loop,wall,dit,decode',*[round(x,3) for x in [t2-t,*[p[k]/1000 for k in ('wall_ms','dit_ms','decode_ms')]]],sha(out)[:10],flush=True)
        parent=out
    timeline.flush()
async def initial():
    await chain('anchor','24')
    for mode in modes:
        await chain('q'+mode,mode)
if __name__=='__main__' and sys.argv[1:]==['initial']:asyncio.run(initial())
async def switches():
    for mode in modes:
        await chain('s'+mode,mode,12288)
    for mode in ('20','16','14'):
        await chain('a'+mode,mode,4096)
if __name__=='__main__' and sys.argv[1:]==['switches']:asyncio.run(switches())
