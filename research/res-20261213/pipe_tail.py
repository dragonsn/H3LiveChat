"""Offline tail extraction microbenchmark. No network, H3 imports, file media output or hardware decode."""
import csv
import ctypes
import hashlib
import json
import os
from statistics import median, quantiles
from time import perf_counter, sleep

from pipe_logs import OUT, RUN, measure

k = ctypes.WinDLL('kernel32', use_last_error=True)
k.GetCurrentProcess.restype = ctypes.c_void_p
p = ctypes.c_void_p(k.GetCurrentProcess())
if not k.SetPriorityClass(p, 0x4000) or k.GetPriorityClass(p)!=0x4000:
    raise RuntimeError('Cannot set below-normal priority')
for name in ['OPENBLAS_NUM_THREADS','MKL_NUM_THREADS','OMP_NUM_THREADS','OPENCV_FOR_THREADS_NUM']:
    os.environ[name] = '1'
os.environ['OPENCV_OPENCL_RUNTIME']='disabled'
import cv2
cv2.ocl.setUseOpenCL(False)
cv2.setNumThreads(1)


def fingerprint(frame):
    return hashlib.sha256(frame.tobytes()).digest()


def open_file(path, n):
    cap = cv2.VideoCapture(str(path), cv2.CAP_FFMPEG, [
        cv2.CAP_PROP_N_THREADS, n, cv2.CAP_PROP_HW_ACCELERATION, cv2.VIDEO_ACCELERATION_NONE])
    assert cap.isOpened()
    assert cap.get(cv2.CAP_PROP_N_THREADS) == n
    assert cap.get(cv2.CAP_PROP_HW_ACCELERATION) == cv2.VIDEO_ACCELERATION_NONE
    return cap


def check_full(path, nframes):
    cap = open_file(path, 1)
    for _ in range(nframes):
        ok, img = cap.read()
        assert ok
    assert img.shape == (512,320,3) and not cap.read()[0]
    cap.release()
    expected = fingerprint(img)
    anchor = path.with_name(path.name.replace('.attempt0.h3.mp4','.tail.png'))
    assert fingerprint(cv2.imread(str(anchor))) == expected
    return expected


def get_tail(path, n, expected, nframes):
    start = perf_counter()
    cap = open_file(path,n)
    count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    assert count==nframes
    assert cap.set(cv2.CAP_PROP_POS_FRAMES, count-1)
    ok, frame = cap.read()
    cap.release()
    decoded = perf_counter()
    assert ok
    success, png = cv2.imencode('.png', frame)
    encoded = perf_counter()
    assert success and fingerprint(frame)==expected
    assert fingerprint(cv2.imdecode(png,cv2.IMREAD_COLOR))==expected
    return dict(threads=n, decode_ms=round((decoded-start)*1000,4),
                png_ms=round((encoded-decoded)*1000,4), total_ms=round((encoded-start)*1000,4),
                match=True)


def main():
    timeline = RUN / 'pipeline_timeline.jsonl'
    initial = timeline.stat().st_size
    sleep(2)
    def require_quiet():
        if timeline.stat().st_size != initial:
            raise SystemExit('New H3 activity, exiting the test')
    require_quiet()
    rows,_,files = measure()
    samples = []
    for nframes in (107,124):
        samples.extend([r for r in rows if r['current'] and r['native_frames']==nframes][:4])
    assert len(samples)==8
    results = []
    for i, r in enumerate(samples):
        require_quiet()
        key, nframes = r['timeline_line'],r['native_frames']
        path=files[key]
        expected=check_full(path,nframes)
        for j in range(4):
            for m in range(3):
                require_quiet()
                n = (1,2,4)[(i+j+m)%3]
                item=get_tail(path,n,expected,nframes)
                if j>0:
                    results.append(dict(timeline_line=key, native_frames=nframes, repetition=j, **item))
                sleep(0.015)
    with (OUT/'pipe_tail.csv').open('w',encoding='utf8',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=results[0].keys())
        writer.writeheader()
        writer.writerows(results)
    summary={'opencv':cv2.__version__, 'threads_requested_verified':[1,2,4],
             'hardware_accel':'none','priority':'below_normal','sha256_all_match':all(i['match'] for i in results)}
    for nframes in (107,124):
        for n in (1,2,4):
            values=[r for r in results if r['threads']==n and r['native_frames']==nframes]
            g=summary[f'frames{nframes}_threads{n}']={'n':len(values)}
            for metric in ('decode_ms','png_ms','total_ms'):
                ys=[r[metric] for r in values]
                g[metric]=dict(p50=round(median(ys),4),p90=round(quantiles(ys,n=10,method='inclusive')[8],4))
    (OUT/'pipe_tail.json').write_text(json.dumps(summary,indent=2)+'\n',encoding='utf8')
    print(json.dumps(summary,indent=2))


if __name__=='__main__':
    main()
