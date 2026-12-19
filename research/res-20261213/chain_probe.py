"""Separate three-utterance probe with raw tail feedback and same-size CPU publication."""
import argparse
import concurrent.futures
import hashlib
from statistics import median
import subprocess
import time
import cv2
import numpy as np
import bench
import exclusive
import publish_ab
from audio_audit import measure_track

def ffmpeg(*args):
    return subprocess.check_output(['ffmpeg','-nostdin','-loglevel','error','-y',*args],
                                   creationflags=subprocess.CREATE_NO_WINDOW)

def audio(src):
    samples=np.frombuffer(ffmpeg('-i',src,'-vn','-ac','1','-ar','16000','-f','f32le','pipe:1'),np.float32)
    energy=np.sqrt(np.mean(samples[:len(samples)//160*160].reshape(-1,160)**2,axis=1))
    return float(np.flatnonzero(energy>.004)[0])*.01

def publish(src,dst,size):
    cap=cv2.VideoCapture(str(src))
    n=int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    cap.release()
    assert n==107
    w,h=size.split('x')
    ffmpeg('-i',src,'-af',f'atempo=1.07,apad,atrim=duration={100/24}',
           '-vf',publish_ab.vf+f'scale={w}:{h}:flags=lanczos+accurate_rnd+full_chroma_int',
           '-c:v','libx264','-preset','veryfast','-crf','27','-maxrate','480k','-bufsize','480k',
           '-profile:v','main','-pix_fmt','yuv420p','-g','24','-c:a','aac','-b:a','48k','-ac','1',
           '-movflags','+faststart',dst)

def chained(c,board,job,folder,stderr,idx,child):
    orig=bench.ANCHOR
    if idx>1:
        bench.ANCHOR=folder/f'{idx-1:02d}.tail.png'
    try:
        anchor_hash=hashlib.sha256(bench.ANCHOR.read_bytes()).hexdigest()
        row=exclusive.measured(c,board,job,folder,stderr,idx,child)
    finally:
        bench.ANCHOR=orig
    src=folder/f"{idx:02d}-{job['role']}.mp4"
    dst=folder/f'{idx:02d}.published.mp4'
    tail=folder/f'{idx:02d}.tail.png'
    start=time.perf_counter()
    cap=cv2.VideoCapture(str(src))
    cap.set(cv2.CAP_PROP_POS_FRAMES,106)
    ok,image=cap.read()
    cap.release()
    assert ok and image.shape[1]*512<=image.shape[0]*320
    if not cv2.imwrite(str(tail),image): raise IOError('tail')
    t=time.perf_counter()
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        check=pool.submit(audio,src)
        publish(src,dst,row['size'])
        quiet=check.result()
    end=time.perf_counter()
    cap=cv2.VideoCapture(str(src))
    ok,image=cap.read()
    cap.release()
    assert ok and cv2.imwrite(str(folder/f'{idx:02d}.first.png'),image)
    info=publish_ab.decode(dst)[0]
    assert info['n']==100 and info['fps']=='24' and info['size']==row['size']
    assert abs(info['audio_s']-100/24)<.002
    lead,_,trail=measure_track(dst)
    row.update(anchor_sha256=anchor_hash,tail_sha256=hashlib.sha256(tail.read_bytes()).hexdigest(),
               tail_s=t-start,publish_and_audio_s=end-t,http_plus_post_s=row['http_s']+(end-start),
               quiet_s=quiet,published_onset_ms=lead,published_trail_ms=trail)
    return row

def chain_summary(rows):
    result=[]
    for name,indices in [('cold',(0,)),('head',(1,)),('continuation',(2,3))]:
        selected=[r for r in rows if r['trial'] in indices]
        for item in exclusive.grouped(selected):
            item['role']=name
            group=[r for r in selected if r['size']==item['size']]
            if len(group)>1:
                item['http_plus_post_s_p50']=median(r['http_plus_post_s'] for r in group)
            result.append(item)
    return result

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--execute-in-maintenance',action='store_true',required=True)
    p.parse_args()
    bench.TARGETS=bench.TARGETS[:2]
    spec=bench.plan('ancestral3')
    spec['jobs']=[j for i,j in enumerate(spec['jobs']) if i%6<4]
    spec['design']='Separate probe. Cold and #1 use initial PNG. #2 and #3 condition refs and first_frame on the immediately preceding native tail. Same-size CPU publish in parallel with audio check. No player or LLM.'
    bench.work=chained
    bench.aggregate=chain_summary
    bench.execute(spec)
