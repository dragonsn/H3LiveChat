"""Read-only linkage of existing job records to the current process log. No service access."""
from pathlib import Path
import re,json,hashlib,statistics as s,collections as c,csv,math
here=Path(__file__).resolve().parent
root=here.parents[1]
live='director-20261213-live'
def read(f):
    return json.loads(f.read_text(encoding='utf-8-sig'))
def save(f,d):
    (here/f).write_text(json.dumps(d,indent=2,ensure_ascii=False)+'\n',encoding='utf8')
def stats(g,k):
    v=sorted(x[k] for x in g if x[k] is not None)
    return {} if not v else dict(n=len(v),p50=round(s.median(v),4),p90=round(v[math.ceil(len(v)*.90)-1],4),min=round(min(v),4),max=round(max(v),4))
def summarize(g):
    return {**{'n':len(g)},**{k:stats(g,k) for k in ('wall_s','http_s','encode_s','dit_s','decode_s','io_s','publish_s','before_free','after_free','frame_diff_peak')},
            **{k:dict(c.Counter(str(x[k]) for x in g)) for k in ('text','has_first','refs','cache_hit','text_evictions','aux_delta','heap_parks','asr_exact','native','plan_MiB','streamed','overlap_encode','cuda_graph')}}
def value(key,line):
    m=re.search(r'\b'+key+r'=([^, ]+)',line)
    return m[1] if m else ''
def timing(key,line):
    return float(value(key,line).rstrip('s'))
def main():
    log=(root/'runtime/tela.stderr.log').read_text(encoding='utf-8',errors='replace').splitlines()
    assert read(root/'runtime/tela.owner.json')['pid']==106788 and 'RTX 4090' in log[0]
    perf=[i for i,l in enumerate(log) if l.startswith('[tela:perf]')]
    # Freeze at the first 668 completed renders, matching the recorded service generation.
    upto=668
    assert len(perf)>=upto
    inventory=c.Counter(); excluded=c.Counter(); out=[]; keys={}; seen=set()
    for folder in ('app','characters','evidence','mobile-candidate','qa-records','releases','runtime','scripts','tools'):
        for p in sorted((root/folder).rglob('*.request.json')):
            if p.stat().st_mtime>1797115188:continue  # 2026-12-13 06:39:48 CST cutoff
            try:d=read(p)
            except Exception: excluded['bad_json']+=1;continue
            k=(d.get('size'),d.get('frames'),d.get('steps'),d.get('sampler'))
            inventory[' | '.join(map(str,k))]+=1
            if k[0]!='320x512' or d.get('audio')!='generate' or d.get('cfg')!=1:continue
            stem=p.name.split('.')[0]
            qfile=p.with_name(stem+'.quality.json')
            if not qfile.exists():excluded['no_quality']+=1;continue
            q=read(qfile)[0]
            if 'render' not in q: excluded['no_render']+=1;continue
            z=q['render']; b=z.get('health_before',{});a=z.get('health_after',{});j=z.get('job',{})
            if j.get('created_at',0)<1797094299 or b.get('gpu')!='RTX 4090' or b.get('version')!='0.5.19' or j.get('status')!='completed' or j.get('size')!=k[0]:
                excluded['other_epoch_or_job']+=1;continue
            n=b['renders']
            if not n<a['renders']<=upto: excluded['out_of_range']+=1;continue
            if j['id'] in seen:excluded['duplicate_job']+=1;continue
            t=j['tela']
            matches=[]
            for cand in range(n,a['renders']):
                i=perf[cand];l=log[i]
                first=perf[cand-1]+1 if cand else 0
                lo=next((index for index in range(i-1,first-1,-1) if log[index].startswith('schedule source=')),first)
                block='\n'.join(log[lo:i])
                scheduled='schedule source=' in block
                enc_delta=abs(t['encode_ms']/1000-timing('enc',l))
                dec_delta=abs(t['decode_ms']/1000-timing('vae',l))
                dit_delta=abs(t['dit_ms']/1000-timing('dit',l))
                if enc_delta>.0051 or dec_delta>.0051 or dit_delta>.030:continue
                if scheduled and ' steps='+str(k[2])+' ' not in block:continue
                if f"{j['frames']/24:.1f} s at 0.16 MP" not in block:continue
                matches.append((cand,i,l,lo,block,scheduled))
            if len(matches)!=1:excluded['stage_or_shape_mismatch_or_ambiguous']+=1;continue
            n,i,l,lo,block,scheduled=matches[0]
            seen.add(j['id'])
            text=next((v for u,v in [('cache prompt=hit','L1'),('text_encoder prompt_cache=hit','L2'),('text_encoder prefix=hit','prefix'),('text_encoder prefix=miss','full')] if u in block),'unknown')
            prof=p.with_name(stem+'.profile.json')
            spans=read(prof)['spans'] if prof.exists() else []
            publish=next((v['duration_s'] for v in spans if v['stage']=='publish_transcode'),None)
            release=p.relative_to(root).parts[1]
            row=dict(render=n+1,release=release,source=p.relative_to(root).as_posix(),log_begin=lo+1,log_perf=i+1,frames=k[1],native=j['frames'],steps=k[2],sampler=k[3],refs=len(d.get('refs',[])),has_first=bool(d.get('first_frame')),seed=d.get('seed'),
                     wall_s=t['wall_ms']/1000,http_s=z['http_wall_s'],encode_s=t['encode_ms']/1000,dit_s=t['dit_ms']/1000,decode_s=t['decode_ms']/1000,io_s=t['io_ms']/1000,publish_s=publish,
                     text=text,cache_hit=t.get('cache_hit'),text_evictions=value('text_evictions',l),heap_parks=value('heap_parks',l),streamed=value('streamed_blocks',l),overlap_encode=value('overlap_encode',l),cuda_graph=value('cuda_graph',l),
                     aux_delta=a['residency']['aux_evictions']-b['residency']['aux_evictions'],before_free=b['vram_free_mb'],after_free=a['vram_free_mb'],plan_MiB=value('peak_mib',l),asr_exact=q.get('asr',{}).get('exact'),frame_diff_peak=q.get('quality',{}).get('frame_diff_peak'))
            row.update(schedule_logged=scheduled,renders_delta=a['renders']-b['renders'],created_epoch=j['created_at'])
            out.append(row)
            if k[1]==100:
                sig={a:b for a,b in d.items() if a not in ('steps','refs','first_frame')}
                def digest(path):
                    return hashlib.sha256(Path(path).read_bytes()).hexdigest()
                try:
                    sig['refs']=[digest(v) for v in d.get('refs',[])]
                    if d.get('first_frame'):sig['first_frame']=digest(d['first_frame'])
                except OSError:continue
                keys.setdefault(json.dumps(sig,sort_keys=True),[]).append(row)
    out.sort(key=lambda v:v['render'])
    with (here/'history.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,list(out[0]));w.writeheader();w.writerows(out)
    summary={}
    for label,subset in [('all',out),('live',[x for x in out if x['release']==live]),('mobile',[x for x in out if x['release'].startswith('mobile-')])]:
        for frames,steps,sampler in sorted(set((x['frames'],x['steps'],x['sampler']) for x in subset)):
            g=[x for x in subset if (x['frames'],x['steps'],x['sampler'])==(frames,steps,sampler)]
            name=f'{label}_{frames}_{steps}_{sampler}'
            summary[name]=summarize(g)
            if frames==100:
                for state in ('full','prefix','L1','L2'):
                    part=[x for x in g if x['text']==state]
                    if part:summary[name+'_'+state]=summarize(part)
            print(label,frames,steps,sampler,len(g),*[round(s.median(x[k] for x in g),4) for k in ('wall_s','http_s','encode_s','dit_s','decode_s')],summary[name]['text'],summary[name]['asr_exact'])
    matched=[[x['render'] for x in group] for group in keys.values() if {3,4}<=set(x['steps'] for x in group)]
    print('excluded',excluded,'pairs',matched)
    save('history_summary.json',{'scope':'first 668 perf lines, process 106788. Inventory counts files (incl fixtures), not distinct jobs. p90 nearest rank.', 'request_inventory':inventory,'screened_out_after_size_audio_cfg':excluded,'matched_3_4_by_request_and_current_refs':matched,'groups':summary})
if __name__=='__main__': main()
