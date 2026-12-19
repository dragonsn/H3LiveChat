"""Historical native gates only; observation-only requests are a separate cohort."""
import collections,json,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];E=ROOT/'evidence/retry-audit'
def classify(reasons):
    found=set()
    for reason in reasons:
        low=reason.lower()
        if 'asr' in low:found.add('ASR 不一致')
        elif 'seam' in low or 'abrupt frame' in low:found.add('接缝跳变')
        elif 'face' in low:found.add('人脸闸门')
        elif 'static' in low:found.add('静止超时')
        else:found.add('其它')
    return sorted(found)
def main():
    rows=[];rejections=[];malformed=[]
    for p in (ROOT/'runtime').glob('*/events.jsonl'):
        events=[]
        for line in p.read_text('utf-8').splitlines():
            try:events.append(json.loads(line))
            except json.JSONDecodeError:malformed.append(str(p))
        for g in events:
            if g['event']!='generating' or g.get('audio')!='generate' or g.get('quality_policy')=='observe_only':continue
            subset=[e for e in events if e.get('revision')==g['revision'] and e.get('sequence')==g['sequence']]
            retries=[e for e in subset if e['event']=='quality_retry']
            final=next((e for e in reversed(subset) if e['event']=='segment'),None)
            errors=[e for e in subset if e['event']=='error']
            row={'session':p.parent.name,'revision':g['revision'],'sequence':g['sequence'],'started':g['at'],
                 'status':'accepted' if final else 'failed' if errors else 'incomplete',
                 'retry_events':len(retries),'actual_rerenders':sum(e['event']=='render_attempt' and e.get('attempt',0)>0 for e in subset),
                 'frames':final.get('frames') if final else None,'latency_s':final.get('request_latency_s') if final else None,'text':g['text']}
            rows.append(row)
            rejections.extend({'session':p.parent.name,**e,'categories':classify(e['reasons'])} for e in retries)
    counts=collections.Counter({name:0 for name in ['接缝跳变','人脸闸门','静止超时','ASR 不一致','其它']})
    for r in rejections:counts.update(r['categories'])
    terminal=[r for r in rows if r['status']!='incomplete'];retried=sum(r['retry_events']>0 for r in terminal)
    result={'snapshot_epoch':time.time(),'scope':'All persisted native generation events before observe_only; no TTS history or mock fixtures',
            'requests':rows,'rejections':rejections,'malformed_files':malformed,'completed_requests':len(terminal),
            'accepted_requests':sum(r['status']=='accepted' for r in terminal),'failed_requests':sum(r['status']=='failed' for r in terminal),
            'retried_requests':retried,'request_retry_rate':retried/len(terminal) if terminal else None,
            'quality_retry_event_count':len(rejections),'actual_rerenders':sum(r['actual_rerenders'] for r in rows),'reason_counts':dict(counts),
            'category_share_of_rejections':{k:v/len(rejections) for k,v in counts.items()} if rejections else {}}
    (E/'historical-audit.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({k:v for k,v in result.items() if k not in ['requests','rejections','malformed_files']},ensure_ascii=False,indent=2))
if __name__=='__main__':main()
