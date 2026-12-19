"""Offline 124-frame publication test on existing raw MP4 bytes, no video decoding.
Exact temporary copy + parallel CPU presence check. PCM stays in memory.
"""
from pipe_logs import OUT,RUN,START,read_prefix,match_events
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import tempfile,shutil,uuid,os,statistics as st,time,subprocess as sp,hashlib,csv,json,collections
import av,numpy as np

def audio(src,mode):
    if mode=='external':
        pcm=sp.check_output(['ffmpeg','-v','error','-i',str(src),'-vn','-ac','1','-ar','16000','-f','f32le','pipe:1'],creationflags=sp.CREATE_NO_WINDOW|sp.BELOW_NORMAL_PRIORITY_CLASS)
        x=np.frombuffer(pcm,dtype=np.float32)
    else:
        with av.open(str(src)) as f:
            a=f.streams.audio[0];a.thread_count=1
            res=av.AudioResampler(format='flt',layout='mono',rate=16000)
            z=[out.to_ndarray().reshape(-1) for frame in f.decode(a) for out in res.resample(frame)]
            z.extend(out.to_ndarray().reshape(-1) for out in res.resample(None))
            x=np.concatenate(z)
    energy=np.sqrt(np.mean(x[:len(x)//160*160].reshape(-1,160)**2,axis=1))
    active=np.flatnonzero(energy>max(.008,energy.max()*.05))
    quiet=np.flatnonzero(energy>.004)
    return x,(int(active[0]),int(quiet[0]),bool(np.max(np.abs(x),initial=0)<=1e-5))
def copy(src,dst):
    start=time.perf_counter_ns()
    temp=dst.with_name('.pending-'+uuid.uuid4().hex+'.bin')
    shutil.copyfile(src,temp)
    os.replace(temp,dst)
    return (time.perf_counter_ns()-start)/1e6
def metadata(src):
    with av.open(str(src)) as f:
        v,a=f.streams.video[0],f.streams.audio[0]
        assert (v.width,v.height,v.frames,v.average_rate)==(320,512,124,24)
        info=dict(profile=v.profile,pix_fmt=v.pix_fmt,codec=v.name,acodec=a.name,channels=a.channels,sample_rate=a.rate,start_s=float(v.start_time*v.time_base),duration_s=float(v.duration*v.time_base),audio_s=float(a.duration*a.time_base))
    data=src.read_bytes()
    info.update(bytes=len(data),moov_first=0<data.find(b'moov')<data.find(b'mdat'))
    return info,hashlib.sha256(data).digest()
def main():
    rows=[];stages,turns,_,__,___=match_events(read_prefix())
    key=lambda pair:pair[1]['tela_http_total']['row']
    with tempfile.TemporaryDirectory(dir=OUT,prefix='copy_') as tmp,ThreadPoolExecutor(max_workers=2) as pool:
        dst=Path(tmp)/'sample.bin'
        for (sid,rev,seq),g in sorted(stages.items(),key=key):
            if turns[sid,rev]['start']<START or g['segment']['frames']!=124:continue
            src=RUN/sid/f'{seq:04d}.attempt0.h3.mp4'
            info,digest=metadata(src)
            for trial in range(2):
                compare={}
                for mode in (['external','inproc'] if not trial else ['inproc','external']):
                    start=time.perf_counter_ns()
                    p=pool.submit(audio,src,mode)
                    c=pool.submit(copy,src,dst)
                    x,gate=p.result()
                    copy_ms=c.result()
                    wall=(time.perf_counter_ns()-start)/1e6
                    assert hashlib.sha256(dst.read_bytes()).digest()==digest
                    compare[mode]=(x,gate)
                    rows.append(dict(timeline_line=g['tela_http_total']['row'],trial=trial,mode=mode,wall_ms=wall,copy_ms=copy_ms,**info))
                x,a=compare['external'];y,b=compare['inproc']
                for row in rows[-2:]:
                    row.update(gates_equal=a==b,pcm_equal=np.array_equal(x,y),length_delta=len(x)-len(y),max_abs_delta=float(np.max(np.abs(x[:min(len(x),len(y))]-y[:min(len(x),len(y))]))))
    summary={'source':'current release after 06:02:23, 124-frame jobs, 2 trials each, SHA256 of each byte copy checked',
             'av':av.__version__,'ffmpeg':sp.check_output(['ffmpeg','-version'],text=True).splitlines()[0]}
    for mode in ['external','inproc']:
        group=[r for r in rows if r['mode']==mode]
        entry={'n':len(group)}
        for key in ('wall_ms','copy_ms','bytes','audio_s','duration_s','max_abs_delta','length_delta'):
            v=[r[key] for r in group];entry[key]=dict(p50=st.median(v),p90=st.quantiles(v,n=10,method='inclusive')[8],min=min(v),max=max(v))
        for key in ('moov_first','gates_equal','pcm_equal','profile','pix_fmt','acodec','sample_rate','channels','codec'):
            entry[key]=dict(collections.Counter(str(r[key]) for r in group))
        summary[mode]=entry
        print(mode,entry)
    with (OUT/'copy124.csv').open('w',newline='') as f:
        w=csv.DictWriter(f,list(rows[0]));w.writeheader();w.writerows(rows)
    (OUT/'copy124.json').write_text(json.dumps(summary,indent=2)+'\n',encoding='utf8')
if __name__=='__main__':main()
