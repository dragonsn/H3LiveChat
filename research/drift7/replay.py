"""Quantitative replay confined to the source clips of the supplied recording."""
from source import *
import sys,subprocess,hashlib,time,asyncio,httpx,socket,cv2 as cv
sys.path.insert(0,str(L))
os.environ.update(H3_PIPELINE_TIMELINE=str(W/'io.jsonl'),H3_SUBTITLE_REPAIR='0')
from app import media,handoff,timeline
port=18797
lab=f'http://127.0.0.1:{port}'
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def save(p,v):p.write_text(json.dumps(v,indent=2),'utf8')
def tail(n):return L/'handoff-cache/h3idle/archived-cast'/(K[n]+'.tail.safetensors')
client=httpx.Client(timeout=4,trust_env=False)
def check(minimum):
    h=client.get('http://127.0.0.1:8766/health').raise_for_status().json()
    assert h['ready'] and not (h['jobs_in_progress'] or h['jobs_queued']) and h['vram_free_mb']>minimum,h
async def run():
    assert MOV.exists() and (W/'alignment.csv').exists()
    check(7700)
    with socket.socket() as s:s.bind(('127.0.0.1',port))
    exe=L/'bin/tela-live7.exe'
    args=read(W.parent/'drift5/int8.json')['args']
    args[2]=f'127.0.0.1:{port}'
    (W/'models').mkdir(exist_ok=True)
    env=dict(os.environ,COMFYUI_MODELS='D:/AI/models',TELA_MODELS=str(W/'models'),TELA_OUTPUT_DIR=str(W))
    log=(W/'lab.log').open('ab')
    p=subprocess.Popen([str(exe),*args],cwd=W,env=env,stdout=log,stderr=log,creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        save(W/'lab.json',dict(args=args,pid=p.pid,exe=str(exe),sha256=sha(exe)))
        for i in range(120):
            assert p.poll() is None
            try:
                if client.get(lab+'/health').json()['ready']:break
            except httpx.HTTPError:pass
            time.sleep(.75)
        else:raise TimeoutError()
        print('ready',p.pid,flush=True)
        for mode in ['off','latent']:
            os.environ['H3_HANDOFF']=mode
            folder=W/mode
            folder.mkdir(exist_ok=True)
            parent=live(2,'.tail.png') if mode=='off' else tail(2)
            for n in range(3,10):
                if time.time()>dt.datetime(2026,12,14,23,0,40).timestamp():return
                check(1000)
                r=read(live(n,'.request.json'))
                assert r['prompt']==read(live(2,'.request.json'))['prompt'] and r['seed']==43 and r['size']=='320x512'
                if handoff.mode()=='off':
                    r={k:v for k,v in r.items() if not k.startswith('_')}
                    r.update(frames=124,refs=[str(parent)],first_frame=str(parent),prompt=r['prompt'].replace('The same person.','The person in <Picture 1>.'))
                else:r.update(_context=str(parent),_digest=sha(parent))
                raw=folder/f'{n}.raw.mp4'
                pub=folder/f'{n}.mp4'
                out=folder/(f'{n}.tail.png' if mode=='off' else f'{n}.tail.safetensors')
                receipt=folder/f'{n}.json'
                if not receipt.exists():
                    res=await media.render(lab,r,raw,priority='idle')
                    if mode=='off':
                        media.publish_video(raw,pub,plate=parent)
                        c=cv.VideoCapture(str(pub));assert c.get(7)==124
                        c.set(1,123);ok,b=c.read();c.release()
                        assert ok and cv.imwrite(str(out),b)
                    else:
                        media.publish_video(raw,pub,target=119,skip=22)
                        handoff.read_tail(res['tail_bytes'],r['size'])
                        out.write_bytes(res['tail_bytes'])
                    save(receipt,dict(mode=mode,n=n,job=res['job']['id'],request=r,parent=sha(parent),tail=sha(out),raw=sha(raw),published=sha(pub),same_tail=sha(out)==sha(tail(n)),seconds=res['http_wall_s']))
                a=read(receipt)
                assert a['parent']==sha(parent) and a['tail']==sha(out)
                print(mode,n,a['same_tail'],a['seconds'],flush=True)
                parent=out
    finally:
        if p.poll() is None:p.terminate()
        p.wait(timeout=12)
        log.close()
        print('closed',p.pid,flush=True)
        timeline.flush()
if __name__=='__main__':asyncio.run(run())
