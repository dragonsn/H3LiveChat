"""Maintenance-window benchmark. Default is a local JSON plan with NO network or GPU access.
Never reuses a process. Only the child started here can be terminated. Only 127.0.0.1:18767 is used.
"""
import argparse, base64, csv, datetime, hashlib, io, json, os, re, secrets, shutil
import socket, statistics, subprocess, tempfile, threading, time
from pathlib import Path
from sample_gpu import Board

OUT=Path(__file__).resolve().parent
ROOT=OUT.parents[1]
EXE=Path(r'C:\AI\ComfyUI_41\ComfyUI-Easy-Install\ComfyUI\custom_nodes\ComfyUI-Mie-Tela\.runtime\tela-v0.5.19\bin\tela.exe')
WEIGHTS=json.loads((OUT/'mem_summary.json').read_text('utf8'))['weight_files']
ANCHOR=ROOT/'releases/mobile-20261213-qa/runtime/2c8abefc479e/0007.tail.png'
TARGETS=['320x512','384x640','448x640','512x640']
HOST='127.0.0.1'
PORT=18767
LINES=['今天我们一起聊聊春天的风景。','公园里的花开了，咱们去走走吧。','窗外的阳光真好，今天想去哪里？','等雨停了，我们再一起去散步吧。']
def check(ok,msg):
    if not ok:raise RuntimeError(msg)
def save(file,data):
    file.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
def plan(arm):
    sampler='euler' if arm=='euler4' else 'euler_ancestral'
    steps=3 if arm=='ancestral3' else 4
    args=[str(EXE),'serve','--listen',f'{HOST}:{PORT}','--checkpoint',WEIGHTS['dit']['path'],
          '--text-encoder',WEIGHTS['text']['path'],'--lora',WEIGHTS['lora4']['path']+':1:fold',
          '--quant','dit=w4a4','--quant','text=w4a8','--quant','vae-video-dec=int8','--quant','vae-video-enc=int8',
          '--steps',str(steps),'--cfg','1','--sampler',sampler,'--shift','6/3','--spark','off',
          '--vram-budget','18gb','--preview','off','--ram-budget','64gb']
    jobs=[]
    for size in TARGETS:
        for index in [0,1,2,3,3,3]:
            role='cold' if index==0 else ('repeat' if len(jobs)%6>=4 else 'change')
            wire=dict(size=size,frames=100,steps=steps,sampler=sampler,cfg=1,audio='generate',
                      seed=20261213+index,
                      prompt='The adult in <Picture 1> wearing a red plaid shirt, steady camera, natural talking head. The person speaks in Chinese: <d>[Chinese] '+LINES[index]+'</d>')
            jobs.append(dict(role=role,wire=wire))
    return dict(arm=arm,args=args,anchor=ANCHOR.relative_to(ROOT).as_posix(),
        anchor_sha256=hashlib.sha256(ANCHOR.read_bytes()).hexdigest(),refs_and_first_frame='same PNG, embedded at runtime',
        design='Separate private instance per size. 1 cold, 3 changed dialogue, 2 identical repeats. Do not pool groups.',jobs=jobs)
def guard():
    table=subprocess.check_output(['tasklist.exe','/FI','IMAGENAME eq tela.exe','/FO','CSV','/NH'],creationflags=subprocess.CREATE_NO_WINDOW)
    check(b'tela.exe' not in table.lower(),'Existing Tela detected. Stop this benchmark, leave all services alone.')
    with socket.socket() as s:
        s.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
        s.bind((HOST,PORT))
def markers(log):
    rows=[s for s in log.splitlines() if '[tela:perf] qkv_chunk=' in s]
    check(len(rows)==1,'No unique perf line, inspect stderr before continuing')
    text=next((v for token,v in [('cache prompt=hit','L1'),('text_encoder prompt_cache=hit','L2'),('text_encoder prefix=hit','prefix'),('text_encoder prefix=miss','full')] if token in log),'unknown')
    def key(k):
        m=re.search(r'\b'+k+r'=([^, ]+)',rows[0])
        return m[1] if m else None
    return dict(text=text,reencoded={'full':True,'prefix':True,'L1':False,'L2':False}.get(text),
                **{k:key(k) for k in ['text_evictions','heap_parks','streamed_blocks','overlap_encode','cuda_graph','peak_mib']})
def get(c,url):
    r=c.get(url); r.raise_for_status()
    return r
def ready(c,child):
    end=time.monotonic()+600
    while time.monotonic()<end:
        check(child.poll() is None,'Private process exited during startup')
        try:h=get(c,'/health').json()
        except Exception:time.sleep(.5);continue
        if h.get('ready'):
            check(h['version']=='0.5.19' and h['gpu']=='RTX 4090' and h['renders']==0,'Unexpected instance or GPU')
            return
        time.sleep(.5)
    raise TimeoutError('Private startup timeout')
def work(c,board,job,folder,stderr,idx,child):
    import av
    h=get(c,'/health').json()
    check(child.poll() is None and h['ready'] and not h['jobs_in_progress'] and not h['jobs_queued'] and not h['residency']['degraded_reason'],'Not idle or degraded')
    anchor='data:image/png;base64,'+base64.b64encode(ANCHOR.read_bytes()).decode()
    wire=dict(job['wire'],refs=[anchor],first_frame=anchor)
    prefix=folder/f"{idx:02d}-{job['role']}"
    offset=stderr.stat().st_size
    samples=[board.sample()]
    done=threading.Event()
    def sample():
        while not done.wait(.05):samples.append(board.sample())
    thread=threading.Thread(target=sample,daemon=True)
    thread.start()
    start=time.perf_counter()
    try:
        r=c.post('/v1/videos',json=wire);r.raise_for_status();v=r.json()
        check(re.fullmatch(r'vid_[0-9a-zA-Z_]+',v['id']),'Unexpected job id')
        endpoint='/v1/videos/'+v['id']
        while v['status'] not in ('completed','failed','cancelled'):
            check(time.perf_counter()-start<180,'Job timed out')
            time.sleep(.02)
            v=get(c,endpoint).json()
        check(v['status']=='completed',str(v.get('error')))
        data=get(c,endpoint+'/content').content
        prefix.with_suffix('.mp4').write_bytes(data)
        client_s=time.perf_counter()-start
    finally:
        done.set();thread.join()
        samples.append(board.sample())
        with prefix.with_suffix('.csv').open('w',newline='') as f:
            w=csv.writer(f);w.writerow(('epoch','total_MiB','used_MiB','free_MiB','gpu_pct','mem_busy_pct'));w.writerows(samples)
    a=get(c,'/health').json()
    save(prefix.with_suffix('.json'),dict(job=v,before=h,after=a,http_submit_to_file_s=client_s))
    check(a['renders']==h['renders']+1 and not a['residency']['degraded_reason'],'Contaminated run or degraded')
    with stderr.open('rb') as f:
        f.seek(offset);section=f.read().decode('utf8','replace')
    m=markers(section)
    schedules=[line for line in section.splitlines() if line.startswith('schedule source=')]
    check(all(f" steps={wire['steps']} " in line and 'shift=6/3' in line for line in schedules),'Schedule mismatch')
    m['schedule_logged']=bool(schedules)
    with av.open(io.BytesIO(data)) as f:
        stream=f.streams.video[0]
        check(f'{stream.width}x{stream.height}'==wire['size'] and stream.frames==107 and v['frames']==107 and stream.average_rate==24 and bool(f.streams.audio),'Invalid video shape or audio')
    timing=v['tela']
    row=dict(size=wire['size'],role=job['role'],trial=idx,wall_s=timing['wall_ms']/1000,http_s=client_s,
        encode_ms=timing['encode_ms'],dit_ms=timing['dit_ms'],decode_ms=timing['decode_ms'],io_ms=timing['io_ms'],
        cache_hit=timing['cache_hit'],before_MiB=samples[0][2],peak_board_MiB=max(x[2] for x in samples),
        peak_delta_MiB=max(x[2] for x in samples)-samples[0][2],min_free_MiB=min(x[3] for x in samples),
        max_sample_interval_ms=round(max(b[0]-a0[0] for a0,b in zip(samples,samples[1:]))*1000,2),
        aux_evictions_delta=a['residency']['aux_evictions']-h['residency']['aux_evictions'],**m)
    row['plan_only_mib']=row.pop('peak_mib')
    return row
def aggregate(rows):
    result=[]
    for size in TARGETS:
        for role in ('cold','change','repeat'):
            group=[r for r in rows if r['size']==size and r['role']==role]
            if not group:continue
            summary=dict(size=size,role=role,n=len(group),text=[r['text'] for r in group],
                peak_board_max_MiB=max(r['peak_board_MiB'] for r in group),review='pending human review')
            if len(group)>=2:
                summary.update({k+'_p50':statistics.median(r[k] for r in group) for k in ('wall_s','http_s','peak_board_MiB','peak_delta_MiB','encode_ms','dit_ms','decode_ms')})
            result.append(summary)
    return result
def execute(spec):
    import httpx
    guard()
    check(EXE.is_file() and shutil.disk_usage(OUT).free>25*2**30,'Check executable and free space (>25 GiB)')
    for k,w in WEIGHTS.items():
        if k!='lora8_candidate':check(Path(w['path']).stat().st_size==w['size_B'],'Weights changed: '+k)
    base=OUT/datetime.datetime.now().strftime('run-%Y%m%d-%H%M%S')
    base.mkdir()
    save(base/'plan.json',spec)
    staged=base/'weights'
    rows=[]
    board=Board()
    try:
        check(board.sample()[3]>=20*1024,'Under 20 GiB free; not a clean window')
        cache=Path(WEIGHTS['w4a4_cache']['path'])
        # Private copy, never hard-link any original weight or cache entry.
        shutil.copyfile(cache,staged)
        for size in TARGETS:
            folder=base/size;folder.mkdir()
            with tempfile.TemporaryDirectory(dir=folder,prefix='sandbox-') as tmp:
                private=Path(tmp)
                d=private/'cache/w4a4';d.mkdir(parents=True)
                os.link(staged,d/cache.name)
                token=secrets.token_hex(24)
                env={k:v for k,v in os.environ.items() if not k.upper().startswith('TELA_')}
                env.update(TELA_API_KEY=token,TELA_MODELS=str(ROOT/'runtime/models'),COMFYUI_MODELS='D:/AI/models',
                    TELA_CACHE=str(private/'cache'),TELA_OUTPUT_DIR=str(folder),TMP=tmp,TEMP=tmp,CUDA_CACHE_PATH=str(private/'cuda'))
                stderr=folder/'server.log'
                guard()
                check(board.sample()[3]>=20*1024,'Not a clean window')
                with stderr.open('wb') as log, httpx.Client(base_url=f'http://{HOST}:{PORT}',headers={'Authorization':'Bearer '+token},trust_env=False,timeout=10) as c:
                    child=subprocess.Popen(spec['args'],env=env,cwd=folder,stdout=log,stderr=log,creationflags=subprocess.CREATE_NO_WINDOW)
                    try:
                        ready(c,child)
                        header=stderr.read_text(encoding='utf8',errors='replace')
                        check(re.search(r'attention\s+dense',header) and '50/50' in header and 'w4a4 cache hit' in header and 'text_w4a8' in header,'Verify private server configuration')
                        check(f" steps={spec['jobs'][0]['wire']['steps']} shift=6/3" in header,'Verify startup schedule')
                        for i,job in enumerate(j for j in spec['jobs'] if j['wire']['size']==size):
                            row=work(c,board,job,folder,stderr,i,child)
                            rows.append(row);save(base/'rows.json',rows);save(base/'summary.json',aggregate(rows))
                            print(row,flush=True)
                            check(row['min_free_MiB']>=2048 and row['text_evictions']=='0' and row['heap_parks']=='0' and row['aux_evictions_delta']==0,'Pressure or evictions, review before continuing')
                    finally:
                        if child.poll() is None:child.terminate()
                        child.wait(timeout=30)
    finally:
        board.close()
        staged.unlink(missing_ok=True)
if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--arm',choices=['euler4','ancestral4','ancestral3'],default='euler4')
    cli.add_argument('--execute-in-maintenance',action='store_true')
    args=cli.parse_args()
    spec=plan(args.arm)
    if not args.execute_in_maintenance:
        save(OUT/('plan_'+args.arm+'.json'),spec)
        print('Plan only. No services or GPU accessed.',len(spec['jobs']),'jobs')
    else: execute(spec)
