"""Read a known QA clip, benchmark serial vs single-decode publication on CPU only."""
import csv
import json
import subprocess as sp
import tempfile
from pathlib import Path
from statistics import median
from time import perf_counter, sleep

from pipe_tail import OUT, RUN, check_full, open_file, fingerprint, k, p, ctypes, hashlib, cv2
import numpy as np

SOURCE_SHA = '1be929547fc80854f8df2b3e4c8113b7293f856b7d985567a9c03f4905c0abc3'
FLAGS = sp.BELOW_NORMAL_PRIORITY_CLASS | sp.CREATE_NO_WINDOW
LIVE = RUN / 'pipeline_timeline.jsonl'


def confine():
    mask = ctypes.c_size_t()
    whole = ctypes.c_size_t()
    assert k.GetProcessAffinityMask(p,ctypes.byref(mask),ctypes.byref(whole))
    cpus = [1 << i for i in range(64) if mask.value & (1 << i)]
    assert len(cpus) >= 4
    subset = ctypes.c_size_t(sum(cpus[-4:]))
    assert k.SetProcessAffinityMask(p,subset)
    assert k.GetProcessAffinityMask(p,ctypes.byref(mask),ctypes.byref(whole))
    assert mask.value == subset.value


def identify():
    for path in (RUN.parents[1]/'mobile-20261213-qa/runtime').glob('*/0007.attempt0.h3.mp4'):
        if path.stat().st_size == 1000303 and hashlib.sha256(path.read_bytes()).hexdigest()==SOURCE_SHA:
            return path
    raise FileNotFoundError('QA fixture no longer present')


def command(src, dst, joint):
    drop = [round((i+.5)*107/7) for i in range(7)]
    vf = "select='not(" + '+'.join(f'eq(n,{i})' for i in drop) + ")',setpts=N/(24*TB),"
    vf += "scale=320:512:flags=lanczos+accurate_rnd+full_chroma_int"
    args = ['ffmpeg','-nostdin','-loglevel','error','-y','-hwaccel','none',
            '-threads:v','2','-threads:a','1','-filter_threads','1','-filter_complex_threads','1','-i',str(src)]
    if joint:
        graph = f"[0:v]split=2[body][last];[body]{vf}[published];"
        graph += "[last]select='eq(n,106)',format=bgr24[anchor]"
        args.extend(['-filter_complex',graph,'-map','[published]'])
    else:
        args.extend(['-map','0:v','-vf',vf])
    args.extend(['-map','0:a','-af',f'atempo={107/100},apad,atrim=duration={100/24}',
                 '-c:v','libx264','-threads:v','1','-preset','veryfast','-crf','27','-maxrate','480k',
                 '-bufsize','480k','-profile:v','main','-pix_fmt','yuv420p','-g','24',
                 '-c:a','aac','-threads:a','1','-b:a','48k','-ac','1','-movflags','+faststart',str(dst)])
    if joint:
        args.extend(['-map','[anchor]','-an','-fps_mode','passthrough','-pix_fmt','bgr24',
                     '-c:v','rawvideo','-threads:v','1','-f','rawvideo','pipe:1'])
    return args


def run(src, dst, expected, joint):
    args = command(src,dst,joint)
    start=perf_counter()
    if not joint:
        cap=open_file(src,4)
        assert cap.set(cv2.CAP_PROP_POS_FRAMES,int(cap.get(cv2.CAP_PROP_FRAME_COUNT))-1)
        ok,frame=cap.read()
        cap.release()
        assert ok
        ok,png=cv2.imencode('.png',frame)
        assert ok
    call=perf_counter()
    data=sp.check_output(args,creationflags=FLAGS)
    returned=perf_counter()
    if joint:
        frame=np.frombuffer(data,dtype=np.uint8).reshape(512,320,3)
        ok,png=cv2.imencode('.png',frame)
        assert ok
    end=perf_counter()
    assert fingerprint(frame)==fingerprint(cv2.imdecode(png,cv2.IMREAD_COLOR))==expected
    a=hashlib.sha256(dst.read_bytes()).hexdigest()
    return dict(mode='split' if joint else 'separate', total_ms=round((end-start)*1000,4),
                ffmpeg_ms=round((returned-call)*1000,4), tail_match=True),a


def main():
    confine()
    initial=LIVE.stat().st_size
    src=identify()
    sleep(2)
    def quiet():
        if LIVE.stat().st_size!=initial:
            raise SystemExit('H3 timeline changed, exit')
    quiet()
    expected=check_full(src,107)
    outputs=set()
    results=[]
    with tempfile.TemporaryDirectory(prefix='pipe_tmp_',dir=OUT) as folder:
        for i in range(5):
            for joint in (bool(i%2),not bool(i%2)):
                quiet()
                dst=Path(folder)/f'{i}_{int(joint)}.mp4'
                record,checksum=run(src,dst,expected,joint)
                outputs.add(checksum)
                if i:
                    results.append(dict(round=i,**record))
                else:
                    info=json.loads(sp.check_output(['ffprobe','-v','error','-show_entries',
                        'stream=codec_type,codec_name,width,height,nb_frames,avg_frame_rate','-of','json',
                        str(dst)],creationflags=FLAGS))
                    v,a=info['streams']
                    assert (v['width'],v['height'],v['nb_frames'],v['avg_frame_rate'],v['codec_name'],a['codec_name'])==(320,512,'100','24/1','h264','aac')
                sleep(.1)
    assert len(outputs)==1,'Unmatched MP4 bytes'
    version=sp.check_output(['ffmpeg','-version'],creationflags=FLAGS).decode().splitlines()[0]
    report=dict(sha_source=SOURCE_SHA, ffmpeg=version, opencv=cv2.__version__, cpu_limit=4,
                h264_decoder_threads=2, x264_encoder_threads=1,
                matched_tail=True, all_encoded_mp4_identical=True, rounds_per_mode=4)
    for mode in ('separate','split'):
        times=[r['total_ms'] for r in results if r['mode']==mode]
        report[mode]=dict(p50_ms=round(median(times),4),min_ms=min(times),max_ms=max(times))
    paired=[sum(r['total_ms'] * (1 if r['mode']=='separate' else -1) for r in results if r['round']==i) for i in range(1,5)]
    report.update(paired_delta_ms=[round(x,4) for x in paired],paired_delta_p50_ms=round(median(paired),4))
    with (OUT/'pipe_split.csv').open('w',encoding='utf8',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=results[0].keys())
        writer.writeheader()
        writer.writerows(results)
    (OUT/'pipe_split.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf8')
    print(report)


if __name__=='__main__':
    main()
