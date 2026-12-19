"""Check lineage and decisions, summarize actual timing and quality, collect compact receipts."""
from run import *
from batch import keys,tags
from movies import VIDEO,mode_of,rate,quant,switch,exact
import statistics as st, csv, zipfile, re
def table(p):
    with p.open() as f:return list(csv.DictReader(f))
def write(p,data):
    with (D/p).open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=data[0]);w.writeheader()
        for row in data:w.writerow({k:round(v,6) if isinstance(v,float) else v for k,v in row.items()})
def mean(a,k):
    x=[float(r[k]) for r in a if r[k]!='']
    return st.mean(x) if x else ''
def quality(a):
    valid=[r for r in a if r['cos']!='']
    strict=[r for r in valid if float(r['rmse'])<3.5]
    return dict(total=len(a),detected=len(valid),dark=sum(int(r['dark']) for r in valid),
        **{k:mean(a,k) for k in ('e100','skin','white','nose','cos','delta')},
        minY=min((float(r['skin']) for r in valid),default=''),
        seam=mean([r for r in a if r['f']=='0'],'delta'),rescue=sum(int(r['detect'])==2 for r in valid),
        strict=len(strict),strictCos=mean(strict,'cos'),strictNose=mean(strict,'nose'))
def rec(tag,n):return read(segment(tag,n).with_suffix('.json'))
def check(tag,rows):
    n,c,f=mode_of(tag)
    parent=rec('anchor',6)['tail']
    for j,r in enumerate(rows,7):
        p=segment(tag,j)
        s=read(p.with_suffix('.raw.submitted.json'))
        assert r['parent']==s['parent_sha256']==parent==r['payload']['_digest']
        assert (r['j'],r['frames'],r['new'],Fraction(r['fps']))==(j,n,c,f)
        assert r['tag']==tag and r['dec'].upper()==quant(tag)
        assert s['job_id']==r['job']['id'] and s['canvas'] and s['tail_header']=='7' and s['skip_frames']==22
        assert all(r['payload'][k]==v for k,v in wire.items() if k!='frames')
        assert f'canvas_t={7+5*((n-22)//17)} frames={n}' in ' '.join(r['proof'])
        assert r['queue']['before_jobs_in_progress']==r['queue']['before_jobs_queued']==0
        for k,suffix in [('pub','.mp4'),('raw','.raw.mp4'),('tail','.tail')]:
            assert sha(p.with_suffix(suffix))==r[k]
        test=rec(tag[-3:],j)
        assert test['tail']==r['tail'],(tag,j,'changed latent')
        if tag[-3]=='s':assert r['tail']==rec('q'+tag[-2:],j)['tail']
        if tag[-3]=='a':assert r['tail']!=rec('q'+tag[-2:],j)['tail']
        parent=r['tail']
        if len(tag)==4:
            proof=[l for l in r['proof'] if l.startswith('drift5 ')]
            assert len(proof)==4,(tag,j,proof)
            for step,line in enumerate(proof):
                assert f'step={step} ' in line and f'min={r["spark"] or 12288} requested={int(bool(r["spark"]))} dense={int(not(step and r["spark"]==4096))}' in line
def timing(r):
    v=r['job']['tela']
    return dict(loop=r['loop'],render=r['render'],wall=v['wall_ms']/1000,dit=v['dit_ms']/1000,
         decode=v['decode_ms']/1000,encode=v['encode_ms']/1000,io=v['io_ms']/1000,publish=r['publish'])
def extract():
    segments=[];summary=[];raw=[];alternates=[]
    for tag in tags:
        if not (TMP/tag/'native.csv').exists():continue
        rr=[rec(tag,j) for j in range(7,11)]
        check(tag,rr)
        rows=table(TMP/tag/'frames.csv')
        n,c,f=mode_of(tag)
        meta=dict(tag=tag,budget='18GB' if len(tag)==3 else '6GB',fps=float(f),seconds=float(c/f),native=n,
                 frames=c,decoder=quant(tag),spark=rr[0]['spark'])
        assert len(rows)==4*c
        for k,r in enumerate(rr):
            j=k+7
            part=[a for a in rows if int(a['segment'])==j]
            interval=rr[k+1]['epoch']-r['epoch'] if k<3 else ''
            segments.append(dict(**meta,segment=j,**timing(r),start_interval=interval,**quality(part),
                   job=r['job']['id'],prompt_cache=r['job']['tela']['cache_hit'],parent=r['parent'],tail=r['tail'],raw_sha=r['raw'],pub_sha=r['pub']))
        times=segments[-4:]
        summary.append(dict(**meta,**{k:mean(times,k) for k in (*timing(rr[0]),'start_interval')},
                 max_loop=max(v['loop'] for v in times),within=sum(v['loop']<float(c/f) for v in times),**quality(rows)))
        raw.append(dict(**meta,**quality(table(TMP/tag/'native.csv'))))
    for tag in exact:
        if not (TMP/tag/'frames.csv').exists():continue
        n,c,f=mode_of(tag)
        rr=[rec(tag,j) for j in range(7,11)]
        assert all(r['raw']==rec(r['source'],r['j'])['raw'] and not r['drop'] for r in rr)
        alternates.append(dict(tag=tag,source=rr[0]['source'],fps=float(f),seconds=float(c/f),transcode=mean(rr,'transcode'),**quality(table(TMP/tag/'frames.csv'))))
    write('summary.csv',summary)
    write('segments.csv',segments)
    write('raw.csv',raw)
    write('exact.csv',alternates)
    return {r['tag']:r for r in summary}
def scenarios(s):
    residual=[float(r['residual']) for r in table(D/'history.csv') if r['residual']]
    rows=[]
    for tag in keys:
        if tag not in s:continue
        r=s[tag]
        for bit in (8,4):
            if bit==4 and ('i'+tag not in s or 'l'+tag not in s):continue
            delta=0 if bit==8 else s['i'+tag]['decode']-s['l'+tag]['decode']
            net=r['loop']+delta
            pred=[net+x for x in residual]
            rows.append(dict(tag=tag,decoder=bit,decode_delta=delta,backend=net,
                playback=r['seconds'],remaining=r['seconds']-net,median_demand=st.median(pred),
                demand_below_play=sum(x<=r['seconds'] for x in pred),count=len(pred),median_gap=max(0,st.median(pred)-r['seconds'])))
    write('scenarios.csv',rows)
def archive():
    assert len(table(D/'segments.csv'))==4*len(tags)
    with zipfile.ZipFile(D/'evidence.zip','w',zipfile.ZIP_DEFLATED,compresslevel=7) as z:
        for name in tags+['anchor','warmlq16','warmiq16']+list(exact):
            for p in (TMP/name).iterdir():
                if p.suffix=='.json' or p.name in ('frames.csv','native.csv'):
                    z.write(p,p.relative_to(TMP))
        for p in (TMP/'anchor').glob('6.*'):
            if p.suffix in ('.tail','.mp4'):z.write(p,p.relative_to(TMP))
    with zipfile.ZipFile(D/'evidence.zip') as z:assert not z.testzip()
if __name__=='__main__':
    s=extract()
    scenarios(s)
    if '--archive' in sys.argv:archive()
    for tag,r in s.items():
        print(tag,*[round(r[k],3) for k in ('loop','start_interval','wall','dit','decode','dark','e100','white','nose','cos')])
