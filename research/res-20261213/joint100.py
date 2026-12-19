"""Compare the full local CPU head path on the fixed QA clip, preserving 100 frames / 24 fps.
Research-only. Standard path uses a limited software thread count. No app imports.
"""
from pipe_tail import OUT,RUN,open_file,cv2,fingerprint
from publish_ab import source,drop,publish,validate,decode
from copy124 import audio
from pathlib import Path
import tempfile,os,hashlib,csv,json,time,statistics as st
import av,numpy as np
from fractions import Fraction
from concurrent.futures import ThreadPoolExecutor

def extract_and_compress(src,out):
    # One AAC input decode feeds the original presence test and a separate speed change.
    with av.open(str(src)) as f:
        a=f.streams.audio[0]
        a.thread_count=1
        g=av.filter.Graph()
        nodes=[g.add_abuffer(template=a),g.add('atempo','1.07'),g.add('apad'),
               g.add('atrim','duration=4.166666666666667'),g.add('aformat','sample_fmts=fltp:channel_layouts=mono'),g.add('abuffersink')]
        g.link_nodes(*nodes);g.configure()
        res=av.AudioResampler(format='flt',layout='mono',rate=16000)
        buf=[];packets=[]
        for frame in f.decode(a):
            buf.extend(t.to_ndarray().reshape(-1) for t in res.resample(frame))
            g.push(frame)
        buf.extend(t.to_ndarray().reshape(-1) for t in res.resample(None))
        g.push(None)
        while True:
            try:v=g.pull()
            except av.error.EOFError:break
            packets.extend(out.encode(v))
        packets.extend(out.encode())
    x=np.concatenate(buf)
    rms=np.sqrt(np.mean(x[:len(x)//160*160].reshape(-1,160)**2,axis=1))
    active=np.flatnonzero(rms>max(.008,rms.max()*.05));quiet=np.flatnonzero(rms>.004)
    return packets,(x,(int(active[0]),int(quiet[0]),bool(np.max(np.abs(x),initial=0)<=1e-5)))
def joint(src,dest,tail,pool,mode):
    with av.open(str(src)) as f,av.open(str(dest),'w',options={'movflags':'+faststart'}) as mux:
        v=f.streams.video[0];v.thread_count=2;v.thread_type='FRAME'
        assert v.frames==107 and v.average_rate==24 and v.pix_fmt=='yuv420p' and (v.width,v.height)==(320,512)
        new=mux.add_stream('libx264',rate=24);new.thread_count=4
        new.width,new.height=v.width,v.height
        new.pix_fmt='yuv420p'
        new.options={'profile':'main','g':'24',**({'preset':'ultrafast','crf':'18'} if mode=='joint_fast' else {'preset':'veryfast','crf':'27','maxrate':'480k','bufsize':'480k'})}
        sound=mux.add_stream('aac',rate=f.streams.audio[0].rate);sound.layout='mono';sound.bit_rate=48000;sound.thread_count=1
        mux.start_encoding()
        task=pool.submit(extract_and_compress,src,sound)
        count=0
        for i,pic in enumerate(f.decode(v)):
            if i==106:
                assert cv2.imwrite(str(tail),pic.to_ndarray(format='bgr24'))
            if i in drop:continue
            pic.pts=count;pic.time_base=Fraction(1,24);pic.pict_type=0
            mux.mux(new.encode(pic))
            count+=1
        assert count==100 and i==106
        mux.mux(new.encode())
        packets,samples=task.result()
        mux.mux(packets)
    return samples
def standard(src,dest,tail,pool):
    cap=open_file(src,4)
    cap.set(cv2.CAP_PROP_POS_FRAMES,106)
    ok,frame=cap.read();cap.release()
    assert ok and cv2.imwrite(str(tail),frame)
    run=pool.submit(audio,src,'external')
    publish(src,dest,'320x512','cap')
    return run.result()
def main():
    original=decode(source)
    expected=fingerprint(cv2.imread(str(source.with_name('0007.tail.png'))))
    initial=(RUN/'pipeline_timeline.jsonl').stat().st_size
    assert hashlib.sha256(source.read_bytes()).hexdigest()=='1be929547fc80854f8df2b3e4c8113b7293f856b7d985567a9c03f4905c0abc3'
    baseline,gate=audio(source,'external')
    modes=['standard','joint_cap','joint_fast']
    results=[];summary={}
    with tempfile.TemporaryDirectory(dir=OUT,prefix='joint_') as tmp,ThreadPoolExecutor(max_workers=1) as pool:
        tmp=Path(tmp)
        for trial in range(10):
            order=modes[trial%3:]+modes[:trial%3]
            for mode in order:
                if initial!=(RUN/'pipeline_timeline.jsonl').stat().st_size:raise SystemExit('Timeline changed')
                dest=tmp/(mode+'.mp4');tail=tmp/(mode+'.png')
                pending=tmp/'temp.mp4'
                t=time.perf_counter_ns()
                x,g=standard(source,pending,tail,pool) if mode=='standard' else joint(source,pending,tail,pool,mode)
                os.replace(pending,dest)
                elapsed=(time.perf_counter_ns()-t)/1e6
                assert np.array_equal(x,baseline) and g==gate
                assert fingerprint(cv2.imread(str(tail)))==expected
                results.append(dict(mode=mode,trial=trial,ms=elapsed,bytes=dest.stat().st_size,tail_match=True,pcm_match=True))
                if trial==0:print(mode,elapsed,flush=True)
        for mode in modes:
            info=validate(original,tmp/(mode+'.mp4'),'320x512',mode)
            times=[r['ms'] for r in results if r['mode']==mode and r['trial']>0]
            info.update(p50_ms=st.median(times),p90_ms=st.quantiles(times,n=10,method='inclusive')[8],min_ms=min(times),max_ms=max(times),file_bytes=(tmp/(mode+'.mp4')).stat().st_size)
            summary[mode]=info
            print(mode,info,flush=True)
    with (OUT/'joint100.csv').open('w',newline='') as f:
        w=csv.DictWriter(f,list(results[0]));w.writeheader();w.writerows(results)
    (OUT/'joint100.json').write_text(json.dumps(summary,indent=2)+'\n',encoding='utf8')
if __name__=='__main__':main()
