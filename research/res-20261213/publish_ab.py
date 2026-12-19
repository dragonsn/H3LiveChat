"""Offline software-only tests on a past 107-frame clip. No H3 inference or app import.
Use low-priority FFmpeg children. Files generated for the test are temporary.
"""
from pathlib import Path
import hashlib, math, subprocess as sp, time, tempfile, statistics, csv, json, os
import av, numpy as np
here=Path(__file__).resolve().parent
source=here.parents[1]/'releases/mobile-20261213-qa/runtime/2c8abefc479e/0007.attempt0.h3.mp4'
sizes=['320x512','384x640','448x640','512x640']
drop=[round((i+.5)*107/7) for i in range(7)]
keep=[i for i in range(107) if i not in drop]
vf="select='not("+'+'.join(f'eq(n,{i})' for i in drop)+")',setpts=N/(24*TB),"
methods=['cap','fast','retime']
def run(args):
    cmd=['ffmpeg','-nostdin','-hide_banner','-loglevel','error','-y','-threads','2','-filter_threads','1',*args]
    sp.run(cmd,check=True,creationflags=sp.BELOW_NORMAL_PRIORITY_CLASS|sp.CREATE_NO_WINDOW)
def publish(src,dst,size,mode):
    # mode=retime assumes 107 @24fps CFR with no start offset, compatible AVC.
    w,h=size.split('x')
    args=['-i',src,'-af','atempo=1.07,apad,atrim=duration=4.166666666666667']
    if mode=='retime':
        args+=['-c:v','copy','-bsf:v','setts=time_base=1/64200:prescale=1:pts=round(PTS*100/107):dts=round(DTS*100/107):duration=2500','-video_track_timescale','64200']
    else:
        args+=['-vf',vf+f'scale={w}:{h}:flags=lanczos+accurate_rnd+full_chroma_int','-c:v','libx264','-threads:v','4']
        if mode=='cap':
            args+=['-preset','veryfast','-crf','27','-maxrate','480k','-bufsize','480k']
        else:
            args+=['-preset','ultrafast','-crf','18']
        args+=['-profile:v','main','-pix_fmt','yuv420p','-g','24']
    run(args+['-c:a','aac','-b:a','48k','-ac','1','-movflags','+faststart',dst])
def decode(path):
    with av.open(str(path)) as src:
        v=src.streams.video[0];a=src.streams.audio[0]
        v.thread_count=2
        y=[];hashes=[];pts=[]
        for frame in src.decode(v):
            img=frame.to_ndarray(format='yuv420p')
            pts.append(float(frame.pts*frame.time_base))
            hashes.append(hashlib.sha256(img.tobytes()).digest())
            y.append(img[:v.height].copy())
        info=dict(n=len(pts),size=f'{v.width}x{v.height}',fps=str(v.average_rate),profile=v.profile,video_s=float(v.duration*v.time_base),audio_s=float(a.duration*a.time_base),a_start=float(a.start_time*a.time_base),v_start=pts[0])
    with av.open(str(path)) as src:
        audio=hashlib.sha256(b''.join(bytes(p) for p in src.demux(audio=0))).hexdigest()
    return info,hashes,y,pts,audio
def validate(original,dst,size,mode):
    info,hashes,y,pts,audio=decode(dst)
    expected=list(range(107)) if mode=='retime' else keep
    assert info['size']==size and len(hashes)==len(expected) and max(abs(info[k]-100/24) for k in ('video_s','audio_s'))<.002,info
    info['max_timestamp_error_ms']=max(abs(t-i*(100/24)/len(pts)) for i,t in enumerate(pts))*1000
    assert info['max_timestamp_error_ms']<.05 and info['v_start']==info['a_start']==0, info
    info['bit_exact_frames']=sum(hashes[k]==original[1][j] for k,j in enumerate(expected))
    if mode=='retime':assert info['bit_exact_frames']==107
    diff=sum(float(np.square(img.astype(np.float32)-original[2][i]).sum(dtype='float64')) for img,i in zip(y,expected))
    info['Y_PSNR_dB']=round(10*math.log10(255**2*y[0].size*len(y)/diff),3) if diff else 'lossless'
    info['aac_packet_sha256']=audio
    return info
def main():
    version=sp.check_output(['ffmpeg','-version'],text=True).splitlines()[0]
    print(version)
    data=dict(source=source.relative_to(here.parents[1]).as_posix(),sha256=hashlib.sha256(source.read_bytes()).hexdigest(),ffmpeg=version,PyAV=av.__version__,drop=drop,results=[])
    raw=[]
    with tempfile.TemporaryDirectory(dir=here,prefix='pub_') as tmp:
        tmp=Path(tmp)
        for size in sizes:
            src=source
            if size!=sizes[0]:
                src=tmp/f'{size}.mp4'
                # Synthetic proxy for decoder/encoder cost only. Center crop to square pixels.
                w,h=size.split('x')
                run(['-i',source,'-vf',f'scale={w}:{h}:force_original_aspect_ratio=increase:flags=lanczos,crop={w}:{h},setsar=1','-c:v','libx264','-threads:v','4','-preset','veryfast','-crf','15','-pix_fmt','yuv420p','-c:a','copy',src])
            original=decode(src)
            assert original[0]['fps']=='24' and original[0]['n']==107 and original[0]['size']==size
            for cycle in range(7):
                order=methods[cycle%3:]+methods[:cycle%3]
                if cycle%2:order=list(reversed(order))
                for m in order:
                    dst=tmp/f'{size}-{m}.mp4'
                    start=time.perf_counter_ns()
                    publish(src,dst,size,m)
                    elapsed=(time.perf_counter_ns()-start)/1e6
                    raw.append(dict(size=size,mode=m,cycle=cycle,ms=elapsed,bytes=dst.stat().st_size))
            checks=[]
            for m in methods:
                rows=[r for r in raw if r['size']==size and r['mode']==m and r['cycle']>0]
                vals=sorted(r['ms'] for r in rows)
                info=validate(original,tmp/f'{size}-{m}.mp4',size,m)
                checks.append(info['aac_packet_sha256'])
                summary=dict(size=size,mode=m,n=len(vals),p50_ms=round(statistics.median(vals),3),min_ms=min(vals),max_ms=max(vals),bytes=rows[-1]['bytes'],**{k:v for k,v in info.items() if k!='size' and k!='n'},output_frames=info['n'])
                data['results'].append(summary)
                print(size,m,summary['p50_ms'],summary['bytes'],info['Y_PSNR_dB'],info['fps'],info['video_s'],info['audio_s'],flush=True)
            assert len(set(checks))==1,checks
    with (here/'publish_trials.csv').open('w',newline='') as f:
        w=csv.DictWriter(f,list(raw[0]));w.writeheader();w.writerows(raw)
    (here/'publish_results.json').write_text(json.dumps(data,indent=2)+'\n',encoding='utf8')
if __name__=='__main__': main()
