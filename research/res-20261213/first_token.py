"""Decompose recorded LLM response timings without making calls or retaining message content."""
from pipe_logs import RUN,OUT,START
from passive import lines
import json, csv,statistics as st,collections
def main():
    end=float((OUT/'board_active.csv').read_text().splitlines()[-1].split(',')[0])
    calls=[];turns=collections.defaultdict(list);jobs=[];stats={}
    for i,v in lines(RUN/'pipeline_timeline.jsonl'):
        if v['start']<START or v['end']>end or v['stage'] not in ('unified_model','llm_total'):continue
        section='history' if i<=3078 else 'passive'
        key=(v['session'],v['revision'])
        if v['stage']=='unified_model':
            token=v.get('first_token_s');byte=v.get('first_response_byte_s')
            item=dict(line=i,section=section,mode=v.get('response_mode'),first_line_s=byte,first_content_s=token,elapsed_s=v['duration_s'],
                      after_content_ms=(v['duration_s']-token)*1000 if token is not None else None,
                      prompt_tokens=(v.get('usage') or {}).get('prompt_tokens'),reply_tokens=(v.get('usage') or {}).get('completion_tokens'))
            turns[key].append(item);calls.append(item)
        if v['stage']=='llm_total':
            jobs.append(dict(line=i,section=section,elapsed_s=v['duration_s'],calls=len(turns[key]),model_lines=','.join(str(x['line']) for x in turns[key])))
    for group in ('history','passive'):
        c=[r for r in calls if r['section']==group];j=[r for r in jobs if r['section']==group]
        s=dict(model_calls=len(c),mode=collections.Counter(r['mode'] for r in c),turns=len(j),calls_per_turn=collections.Counter(r['calls'] for r in j))
        for k in ('first_line_s','first_content_s','elapsed_s','after_content_ms','reply_tokens','prompt_tokens'):
            arr=[r[k] for r in c if r[k] is not None]
            if len(arr)>1:s[k]=dict(n=len(arr),p50=st.median(arr),p90=st.quantiles(arr,n=10,method='inclusive')[8],max=max(arr))
        stats[group]=s
        print(group,s)
    for name,g in [('calls',calls),('turns',jobs)]:
        with (OUT/('llm_'+name+'.csv')).open('w',newline='') as f:
            w=csv.DictWriter(f,list(g[0]));w.writeheader();w.writerows(g)
    (OUT/'llm_summary.json').write_text(json.dumps(stats,indent=2)+'\n',encoding='utf8')
if __name__=='__main__':main()
