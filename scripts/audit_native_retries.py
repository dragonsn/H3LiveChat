"""All persisted native-generation requests before observe-only deployment."""
import collections,json,math
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];E=ROOT/'evidence/retry-audit';E.mkdir(exist_ok=True)
def category(reasons):
    result=set()
    for reason in reasons:
        if 'ASR' in reason:result.add('ASR 不一致')
        elif 'seam' in reason:result.add('接缝跳变')
        elif 'face' in reason or 'identity' in reason:result.add('人脸闸门')
        elif 'static' in reason:result.add('静止超时')
        elif reason=='abrupt frame change' and any('seam' in r for r in reasons):continue
        else:result.add('其它')
    return result
def main():
    requests=[];rejections=[];malformed=[]
    for p in (ROOT/'runtime').glob('*/events.jsonl'):
        if (p.parent/'TEST_FIXTURE').exists():continue
        try:events=[json.loads(l) for l in p.read_text('utf-8').splitlines() if l.strip()]
        except Exception as e:malformed.append({'path':str(p),'error':str(e)});continue
        for start in events:
            if start['event']!='generating' or start.get('audio')!='generate' or start.get('quality_policy')=='observe_only':continue
            related=[e for e in events if e.get('revision')==start['revision'] and e.get('sequence')==start['sequence']]
            rejects=[e for e in related if e['event']=='quality_retry']
            ready=next((e for e in related if e['event']=='segment'),None)
            errors=[e for e in related if e['event']=='error']
            row={'session':p.parent.name,'revision':start['revision'],'sequence':start['sequence'],
                 'started':start['at'],'status':'accepted' if ready else 'failed' if errors else 'incomplete',
                 'retry_events':len(rejects),'actual_rerenders':sum(e['event']=='render_attempt' and e.get('attempt',0)>0 for e in related),
                 'frames':ready.get('frames') if ready else None,'latency_s':ready.get('request_latency_s') if ready else None,
                 'text':start['text']}
            requests.append(row)
            for e in rejects:rejections.append({'session':p.parent.name,**e,'categories':sorted(category(e['reasons']))})
    counts=collections.Counter(c for e in rejections for c in e['categories'])
    complete=[r for r in requests if r['status']!='incomplete']
    retried=sum(r['actual_rerenders']>0 for r in complete)
    data={'scope':'All persisted native H3 generation events before observe_only; no TTS history or mock fixtures',
          'requests':requests,'rejections':rejections,'malformed_files':malformed,
          'completed_requests':len(complete),'failed_requests':sum(r['status']=='failed' for r in complete),
          'retried_requests':retried,'request_retry_rate':retried/len(complete) if complete else None,
          'quality_retry_event_count':len(rejections),'actual_rerenders':sum(r['actual_rerenders'] for r in complete),
          'reason_counts':{k:counts[k] for k in ['接缝跳变','人脸闸门','静止超时','ASR 不一致','其它']}}
    (E/'historical-audit.json').write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')
    print({k:v for k,v in data.items() if k not in ['requests','rejections','malformed_files']})
if __name__=='__main__':main()
