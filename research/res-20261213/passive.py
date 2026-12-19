"""Associate read-only board samples to naturally occurring jobs. No device or service access.
First 668 render completions and first 3078 timeline records belong to historical analysis.
"""
import csv,hashlib,statistics as st,datetime as dt,collections,json,re
from pathlib import Path
from bench import markers
O=Path(__file__).resolve().parent; ROOT=O.parents[1]
R=ROOT/'releases/director-20261213-live/runtime'
def load(p):
    return json.loads(p.read_bytes())
def lines(p):
    for n,v in enumerate(p.read_bytes().splitlines(keepends=True),1):
        if v.endswith(b'\n') and v.strip():yield n,json.loads(v)
def summary(g,keys):
    out={'n':len(g)}
    for k in keys:
        v=[x[k] for x in g if x[k] is not None]
        if len(v)>=2:out[k]=dict(n=len(v),p50=round(st.median(v),5),min=min(v),max=max(v))
    for k in ['text','text_evictions','aux_delta','heap_parks','streamed_blocks','overlap_encode','max_interval_band','has_first','nrefs']:
        out[k]=collections.Counter(str(x[k]) for x in g)
    return out
def fmt(t):return dt.datetime.fromtimestamp(t,dt.timezone(dt.timedelta(hours=8))).isoformat(timespec='milliseconds')
def main():
    series=[];windows=[]
    for file in ['board.csv','board_active.csv']:
        pts=[]
        for i,line in enumerate((O/file).read_bytes().splitlines(keepends=True)[1:],2):
            if not line.endswith(b'\n'):continue
            t,tot,used,free,gpu,busy=map(float,line.split(b','))
            pts.append((t,int(used),int(free),int(gpu),file,i))
        series.extend(pts)
        windows.append(dict(file=file,n=len(pts),start=fmt(pts[0][0]),end=fmt(pts[-1][0]),free_min=min(v[2] for v in pts),free_max=max(v[2] for v in pts),board_max=max(v[1] for v in pts),gpu_max=max(v[3] for v in pts)))
    log=(ROOT/'runtime/tela.stderr.log').read_text(encoding='utf8',errors='replace').splitlines()
    process=[]
    for line in (O/'wddm.csv').read_bytes().splitlines(keepends=True)[1:]:
        if line.endswith(b'\n'):
            t,d,local,shared,committed=map(float,line.split(b','))
            process.append((t,d/2**20,local/2**20,shared/2**20))
    perf=[i for i,v in enumerate(log) if v.startswith('[tela:perf] qkv_chunk=')]
    rows=[];reject=[]
    def record(start,end,kind,q,rid,pre,post,meta,stats=None):
        pts=[v for v in series if start<=v[0]<=end]
        if post['renders']-pre['renders']!=1 or post['renders']>len(perf):
            reject.append([kind,rid,'nonunique render or not flushed']);return
        num=post['renders'];i=perf[num-1]
        if num<=668:return
        j=perf[num-2]+1
        first=next((k for k in range(i-1,j-1,-1) if log[k].startswith('schedule source=')),j)
        block='\n'.join(log[first:i+1])
        if not pts or max(pts[0][0]-start,end-pts[-1][0],max((b[0]-a[0] for a,b in zip(pts,pts[1:])),default=99))>.30:
            reject.append([kind,rid,'sampling gap >300ms']);return
        m=markers(block)
        def sec(key):return float(re.search(r'\b'+key+r'=([\d.]+)s',log[i])[1])
        if stats:
            assert abs(stats['decode_ms']*.001-sec('vae'))<.0052 and abs(stats['encode_ms']*.001-sec('enc'))<.0052
        if 'schedule source=' in block:assert ' steps='+str(q['steps'])+' ' in block
        band='50ms' if pts[0][4]=='board_active.csv' else '200ms'
        lag=round(max(b[0]-a[0] for a,b in zip(pts,pts[1:]))*1000,2)
        base=[v[1] for v in series if start-.5<=v[0]<start]
        before=st.median(base) if base else None
        w=[v for v in process if start<=v[0]<=end]
        if len(w)<2 or max(w[0][0]-start,end-w[-1][0],max(b[0]-a[0] for a,b in zip(w,w[1:])))>.2:w=[]
        rows.append(dict(render=num,kind=kind,evidence_line=rid,start=fmt(start),end=fmt(end),size=q['size'],frames=q['frames'],steps=q['steps'],sampler=q['sampler'],cfg=q['cfg'],audio=q['audio'],has_first=bool(q.get('first_frame')),nrefs=len(q.get('refs',[])),
            observed_s=round(end-start,5),engine_perf_s=sec('total'),wall_s=stats['wall_ms']/1000 if stats else None,
            encode_s=stats['encode_ms']/1000 if stats else sec('enc'),dit_s=stats['dit_ms']/1000 if stats else sec('dit'),decode_s=stats['decode_ms']/1000 if stats else sec('vae'),
            **meta,log_begin=first+1,log_perf=i+1,aux_delta=post['residency']['aux_evictions']-pre['residency']['aux_evictions'],
            file=pts[0][4],first_sample_line=pts[0][5],last_sample_line=pts[-1][5],n=len(pts),max_interval_band=band,max_interval_ms=lag,
            baseline_MiB=before,board_max_MiB=max(x[1] for x in pts),board_min_MiB=min(x[1] for x in pts),
            board_delta_MiB=max(x[1] for x in pts)-before if base else None,min_free_MiB=min(x[2] for x in pts),gpu_max_pct=max(x[3] for x in pts),
            wddm_n=len(w),dedicated_max_MiB=max((v[1] for v in w),default=None),
            dedicated_min_MiB=min((v[1] for v in w),default=None),shared_max_MiB=max((v[3] for v in w),default=None),
            plan_only_MiB=m.pop('peak_mib'),**m))
    completed=[(n,t) for n,t in lines(R/'pipeline_timeline.jsonl') if n>3078 and t['start']>=series[0][0] and t['end']<=series[-1][0]]
    for n,t in completed:
        if t['stage']!='tela_http_total':continue
        stem=R/t['session']/f"{t['sequence']:04d}"
        if not stem.with_suffix('.quality.json').exists():continue
        q=load(stem.with_suffix('.attempt0.h3.request.json'))
        item=load(stem.with_suffix('.quality.json'))[0]
        z=item['render'];stats=z['job']['tela']
        assert z['job']['status']=='completed' and stats==t['tela']
        e=next(e for _,e in lines(stem.parent/'events.jsonl') if e['event']=='segment' and e['revision']==t['revision'] and e['sequence']==t['sequence'])
        record(t['start'],t['end'],'speech',q,n,z['health_before'],z['health_after'],dict(native=z['job']['frames'],ready_s=e['total_s'],request_ready_s=e['request_latency_s'],peak_mae=item['quality'].get('frame_diff_peak'),asr_exact=item['asr'].get('exact')),stats)
    begins={}
    for n,e in lines(R/'h3idle/events.jsonl'):
        if e['at']<series[0][0] or e['at']>series[-1][0]:continue
        if e['event']=='idle_render_start':begins[e['id']]=e['at']
        if e['event']!='idle_render_done' or e['id'] not in begins:continue
        q=load(R/'h3idle'/e['character']/(e['id']+'.request.json'))
        record(begins[e['id']],e['at'],'idle',q,n,e['health_before'],e['health_after'],dict(native=e['frames'],ready_s=None,request_ready_s=None,peak_mae=None,asr_exact=None))
    rows.sort(key=lambda r:r['render'])
    groups=collections.defaultdict(list)
    for row in rows:
        name='/'.join(str(row[x]) for x in ('kind','size','frames','steps','sampler','audio'))
        groups[name].append(row)
        if row['kind']=='speech':groups[name+('/anchor' if row['has_first'] else '/ref' if row['nrefs'] else '/text')].append(row)
    keys='wall_s observed_s engine_perf_s ready_s request_ready_s encode_s dit_s decode_s board_max_MiB board_delta_MiB min_free_MiB max_interval_ms dedicated_max_MiB dedicated_min_MiB shared_max_MiB'.split()
    result=dict(windows=windows,reject=reject,groups={name:summary(group,keys) for name,group in groups.items()})
    with (O/'passive.csv').open('w',newline='') as f:
        w=csv.DictWriter(f,list(rows[0]));w.writeheader();w.writerows(rows)
    (O/'passive.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf8')
    for name,g in groups.items():print(name,len(g),[(k,result['groups'][name].get(k,{}).get('p50')) for k in keys[:5]+keys[8:10]])
    print(windows,reject)
if __name__=='__main__':main()
