"""Real API integration + paced buffer consumer. This is NOT a browser/recording test."""
import hashlib
import json
import shutil
import statistics
import subprocess
import time
from pathlib import Path
import httpx

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'evidence'
BASE='http://127.0.0.1:8870'

def run():
    OUT.mkdir(exist_ok=True)
    c=httpx.Client(base_url=BASE,timeout=30,trust_env=False)
    def post(path,data):
        r=c.post(path,json=data);r.raise_for_status();return r.json()
    sid=post('/api/sessions',{'character':'einstein','prompt':'微笑，自然地讲故事，保持相同机位和光线。'})['id']
    p=f'/api/sessions/{sid}'
    started=time.time()
    post(p+'/messages',{'text':'请讲一个关于小猫和星星的温柔童话。至少400字，分成20句短句，每句约20字，不要标题，一口气讲完整个故事。'})
    timeline=[];seen={};cursor=0;playing=None;end_at=0;begun=False;next_start=0
    deadline=time.monotonic()+360
    print('REAL API SESSION',sid,flush=True)
    while time.monotonic()<deadline:
        snap=c.get(p).json()
        for ev in snap['events'][cursor:]:
            if ev['event']=='error':raise RuntimeError(ev)
            if ev['event']=='segment':
                seen[ev['sequence']]=ev
                print('segment',ev['sequence'],'total',round(ev['total_s'],3),'render',round(ev['render_s'],3),flush=True)
        cursor=len(snap['events'])
        now=time.time()
        if playing and now>=end_at:
            timeline.append({'type':'end','sequence':playing['sequence'],'at':end_at})
            next_start=end_at;playing=None
            if len([e for e in timeline if e['type']=='start'])>=13:break
        remaining=[x for seq,x in sorted(seen.items()) if not any(e['type']=='start' and e['sequence']==seq for e in timeline)]
        if playing is None and remaining and (begun or len(remaining)>=2 or (snap['text_done'] and not snap['text_queue'])):
            ev=remaining[0];now=time.time()
            timeline.append({'type':'start','sequence':ev['sequence'],'at':now,'gap_s':max(0,now-next_start) if begun else None})
            post(p+f"/played/{ev['sequence']}",{})
            playing=ev;end_at=now+ev['duration'];begun=True
        time.sleep(.04)
    else:raise RuntimeError('Timed out before 13 paced segments')
    selected=[seen[e['sequence']] for e in timeline if e['type']=='start']
    chain=OUT/'chain-segments';chain.mkdir(exist_ok=True)
    for ev in selected:
        source=ROOT/'runtime'/sid/Path(ev['url']).name
        shutil.copy2(source,chain/source.name)
    listing=OUT/'chain-concat.txt'
    listing.write_text('\n'.join("file 'chain-segments/"+Path(e['url']).name+"'" for e in selected),encoding='utf-8')
    subprocess.run(['ffmpeg','-hide_banner','-loglevel','error','-y','-f','concat','-safe','0','-i',str(listing),'-c','copy',str(OUT/'chain-67s-NOT-screen-recording.mp4')],check=True)
    before_pid=c.get('/api/health').json()['tela']['renders']
    sentence='今天的阳光真好，我们一起聊聊生活吧。'
    def one(cid,prompt,label,*,guest=False):
        rev=post(p+'/settings',{'character':cid,'prompt':prompt})['revision']
        text='换成原创画家林月岚，面对镜头用普通话问好。' if guest else sentence
        rev=post(p+'/messages',{'text':text,'verbatim':not guest})['revision']
        limit=time.monotonic()+90
        while time.monotonic()<limit:
            snap=c.get(p).json()
            error=next((e for e in snap['events'] if e['event']=='error' and e['revision']==rev),None)
            if error:raise RuntimeError(error)
            ev=next((e for e in snap['events'] if e['event']=='segment' and e['revision']==rev),None)
            if ev:
                src=ROOT/'runtime'/sid/Path(ev['url']).name
                shutil.copy2(src,OUT/(label+'.mp4'))
                subprocess.run(['ffmpeg','-hide_banner','-loglevel','error','-y','-i',str(src),'-ss','2','-frames:v','1',str(OUT/(label+'-generated-frame.png'))],check=True)
                print(label,ev['total_s'],flush=True)
                return ev
            time.sleep(.15)
        raise RuntimeError(label+' timeout')
    before=one('einstein','神情平静，身体保持端正，轻轻说话。','prompt-before')
    after=one('einstein','开心地微笑，眉毛上扬，轻轻点头，用一只手在胸前打招呼。','prompt-after')
    switched=one('einstein','面对镜头自信地说话，适度手势，保持自然。','character-after',guest=True)
    assert switched['character'].startswith('guest-'), switched['character']
    snap=c.get(p).json()
    after_renders=c.get('/api/health').json()['tela']['renders']
    c.delete(p)
    links=[]
    for a,b in zip(selected,selected[1:]):
        links.append({'previous':a['sequence'],'next':b['sequence'],'same_file':a['tail_frame']==b['first_frame'],'sha256':hashlib.sha256(Path(b['first_frame']).read_bytes()).hexdigest()})
    gaps=[x['gap_s'] for x in timeline if x['type']=='start' and x['gap_s'] is not None]
    report={'test_kind':'API integration with paced consumer, NOT browser playback',
            'session':sid,'started_at':started,'duration_s':sum(e['duration'] for e in selected),
            'first_segment_latency_s':selected[0]['request_latency_s'],
            'two_segment_ready_s':selected[1]['request_latency_s'],
            'generation_realtime_factor':sum(e['total_s'] for e in selected)/sum(e['duration'] for e in selected),
            'render_realtime_factor':sum(e['render_s'] for e in selected)/sum(e['duration'] for e in selected),
            'paced_consumer_gap_median_s':statistics.median(gaps),'paced_consumer_gap_max_s':max(gaps),
            'browser_gap_median_s':None,'browser_gap_max_s':None,'cold_start_to_audible_s':None,
            'segments':selected,'tail_chain':links,'timeline':timeline,'prompt_before':before,'prompt_after':after,
            'character_after':switched,'renders_before_switch':before_pid,'renders_after_switch':after_renders}
    (OUT/'acceptance.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    (OUT/'session-events.json').write_text(json.dumps(snap['events'],ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({k:v for k,v in report.items() if k not in ('segments','tail_chain','timeline','prompt_before','prompt_after','character_after')},ensure_ascii=False,indent=2),flush=True)

if __name__=='__main__':run()
