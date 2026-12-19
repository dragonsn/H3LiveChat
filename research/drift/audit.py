"""Audit actual model logs, raw frame conversion and cache inventory. No service calls."""
from measure import *
import datetime as dt
import av
from collections import Counter
def audit():
    log=Path('runtime/tela.stderr.log').read_text(encoding='utf-8',errors='replace').splitlines()
    hist=list(csv.DictReader((lat.parent/'history.csv').open(encoding='utf-8-sig')))
    rows=[]
    for x in hist:
        if main.name not in x['source']:continue
        p=Path(x['source']); i=int(p.name[:4]); q=read(p)
        job=read(main/f'{i:04d}.quality.json')[0]['render']['job']
        assert job['id']==read(main/f'{i:04d}.attempt0.h3.submitted.json')['job_id']
        start,end=int(x['log_begin']),int(x['log_perf'])
        block='\n'.join(log[start-1:end])
        assert 'ViT3DDecoder int8' in block and 'ref_cache=OFF' in log[end-1] and x['cache_hit']=='False'
        assert not set(q).difference('refs first_frame prompt audio size frames steps cfg seed sampler'.split())
        assert q['seed']==20261212+i and q['size']=='320x512' and q['sampler']=='euler_ancestral'
        assert len(q.get('refs',[]))<=1
        if 'first_frame' in q:assert q['first_frame']==str(main.resolve()/f'{i-1:04d}.tail.png')
        if q.get('refs') and i>1:assert q['refs']==[str(main.resolve()/f'{i-1:04d}.tail.png')]
        rows.append(dict(i=i,render=x['render'],start=start,end=end,dec='int8',ref_cache='off',hit=0,
                         keyframe_miss=int('keyframes=miss' in block),sheet_miss=int('sheet=miss' in block),
                         steps=q['steps'],frames=q['frames'],wall_s=x['wall_s'],decode_s=x['decode_s']))
    assert len(rows)==74
    write('log_match.csv',rows)
    print('history',len(rows),sum(x['keyframe_miss'] for x in rows))
def conversion():
    rows=[]
    for p in sorted(main.glob('*.attempt0.h3.mp4')):
        i=int(p.name[:4]); row={'i':i}
        with av.open(str(p)) as vc:
            v=vc.streams.video[0]; v.thread_count=1
            for j,f in enumerate(vc.decode(video=0)):
                if j not in (0,v.frames-1):continue
                assert f.format.name=='yuv420p'
                yuv=f.to_ndarray(format='yuv420p')
                a=f.to_ndarray(format='bgr24')
                alt=c.cvtColor(yuv,c.COLOR_YUV2BGR_I420)
                if j:assert np.array_equal(a,c.imread(str(main/f'{i:04d}.tail.png')))
                pre='tail_' if j else 'head_'
                gm=global_m(a); other=global_m(alt)
                for k in ['Y','R','G','B','RG','BG','C','H']:
                    row[pre+k]=gm[k]
                    row[pre+'alt_'+k]=other[k]
                row[pre+'nominal']=(yuv[:f.height].mean()-16)*255/219
                row[pre+'range']=f.color_range;row[pre+'space']=f.colorspace
        q=read(main/f'{i:04d}.attempt0.h3.request.json')
        if q.get('first_frame'):
            for k in ['Y','RG','BG','R','G','B','C','H']:
                row['head_delta_'+k]=row['head_'+k]-rows[-1]['tail_'+k]
                row['within_'+k]=row['tail_'+k]-row['head_'+k]
                row['net_'+k]=row['tail_'+k]-rows[-1]['tail_'+k]
                row['head_alt_minus_input_'+k]=row['head_alt_'+k]-rows[-1]['tail_'+k]
        rows.append(row)
    write('conversion.csv',rows)
def inventory():
    cutoff=dt.datetime(2026,12,13,23,40)
    entries=[]
    for p in sorted((live/'runtime/h3idle').rglob('*.mp4')):
        stamp=dt.datetime.fromtimestamp(p.stat().st_mtime)
        if stamp>=cutoff:continue
        with av.open(str(p)) as ctn:
            v=ctn.streams.video[0]
            entries.append(dict(file=p.name,time=stamp.isoformat(timespec='seconds'),src='raw' if '.raw.' in p.name else 'pub',size=f'{v.width}x{v.height}'))
    write('idle_inventory.csv',entries)
    print('idle',Counter((x['src'],x['size']) for x in entries))
if __name__=='__main__':
    audit()
    conversion()
    inventory()
