"""Inspect real MP4 streams and decoded Canvas capture. No frame synthesis."""
import csv,hashlib,json,sys
from pathlib import Path
import av,cv2,numpy as np

ROOT=Path(__file__).resolve().parents[1]
LAB=ROOT/'qa-records/flow1892'
DOC=ROOT/'docs/stutter-flow'
def metrics(values):
    if not values:return {}
    return dict(zip(('median','p95','max'),np.percentile(values,[50,95,100]).round(3).tolist()))

def capture(path,segments):
    boundaries=[float(r['start_ms'])/1e3 for r in segments[1:]]
    changes=[]
    prev=None
    with av.open(str(path)) as rec:
        for frame in rec.decode(video=0):
            im=cv2.resize(frame.to_ndarray(format='gray'),(120,160),interpolation=cv2.INTER_AREA)
            if prev is not None:
                changes.append((frame.time,frame.time-prevtime,float(cv2.absdiff(im,prev).mean())))
            prev=im
            prevtime=frame.time
    edges=[max((d for t,_,d in changes if abs(t-s)<.125),default=0) for s in boundaries]
    # Show the largest gaps in actual submitted capture frames separately from
    # player holds. A breathing transform can have nonzero pixel differences.
    return dict(capture_pts_delta_s=metrics([dt for _,dt,_ in changes]),
                luma_mad=metrics([d for _,_,d in changes]),
                cut_window_peak_luma_mad=metrics(edges),
                cuts=[dict(s=t,peak=round(v,3)) for t,v in zip(boundaries,edges)])

def audit(label):
    run=LAB/label
    dst=DOC/label
    info=json.loads((dst/'summary.json').read_bytes())
    segments=list(csv.DictReader((dst/'segments.csv').open(encoding='utf-8-sig')))
    data=[]
    for row in segments:
        silent=row['kind']=='idle'
        path=run/'runtime'/(('h3idle/archived-cast/'+row['id']) if silent else (info['session']+'/%04d'%int(row['id'])))
        path=path.with_suffix('.mp4')
        with av.open(str(path)) as movie:
            stream=movie.streams.video[0]
            size=f'{stream.width}x{stream.height}'
            rate=float(stream.average_rate)
            count=stream.frames
            assert size==row['size']=='320x512'
            assert rate==int(row['fps'])==(16 if silent else 24)
            assert count==int(row['frames'])
            assert int(row['steps']) in ((4,) if silent else (3,4))
            data.append(dict(id=row['id'],sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                codec=stream.codec_context.name,format=stream.format.name,dimensions=size,frames=count,
                fps=rate,steps=int(row['steps']),seed=int(row['seed']),bytes=path.stat().st_size))
    unique=len({r['seed'] for r in data})
    checks=dict(engine_sha256=hashlib.sha256((run/'runtime/engine.json').read_bytes()).hexdigest(),
                unique_seeds=unique,files=data)
    if not info.get('webkit') and not info.get('direct'):checks.update(capture(run/'evidence/playback.webm',segments))
    (dst/'audit.json').write_text(json.dumps(checks,indent=2),'utf8')
    print(label,len(data),unique,checks.get('capture_pts_delta_s'),checks.get('cut_window_peak_luma_mad'))

if __name__=='__main__':
    for label in sys.argv[1:]:audit(label)

