"""Same session/character/text/seed/audio; only visual direction changes."""
import json
from pathlib import Path
import shutil
import time
import httpx

ROOT=Path(__file__).resolve().parents[1]
def main():
    c=httpx.Client(base_url='http://127.0.0.1:8870',timeout=20,trust_env=False)
    before_health=c.get('/api/health').json()
    sid=c.post('/api/sessions',json={'character':'einstein'}).json()['id']
    base=f'/api/sessions/{sid}';records=[]
    for name,prompt in [('prompt-v2-before','神情平静，目光温柔，身体保持端正，轻轻说话。'),
                        ('prompt-v2-after','露出开心的微笑，眉毛轻轻上扬，轻微点头，语气轻快。')]:
        c.post(base+'/settings',json={'character':'einstein','prompt':prompt}).raise_for_status()
        revision=c.post(base+'/messages',json={'text':'今天真开心，和你聊聊生活吧。','verbatim':True,'seed':112348}).json()['revision']
        deadline=time.monotonic()+180
        while time.monotonic()<deadline:
            s=c.get(base).json()
            errors=[e for e in s['events'] if e['event']=='error' and e['revision']==revision]
            if errors:raise RuntimeError(errors)
            segments=[e for e in s['events'] if e['event']=='segment' and e['revision']==revision]
            if segments:
                ev=segments[0];source=ROOT/'runtime'/sid/Path(ev['url']).name
                shutil.copy2(source,ROOT/'evidence'/f'{name}.mp4')
                # Exact same synthesized input track is included for reproducibility.
                shutil.copy2(source.with_suffix('.wav'),ROOT/'evidence'/f'{name}.wav')
                records.append(ev);print(name,round(ev['request_latency_s'],3),flush=True);break
            time.sleep(.15)
        else:raise TimeoutError(name)
    after_health=c.get('/api/health').json();c.delete(base)
    (ROOT/'evidence/prompt-comparison-v2.json').write_text(json.dumps({
        'session':sid,'same_seed':112348,'records':records,'before_health':before_health,'after_health':after_health},
        ensure_ascii=False,indent=2),encoding='utf-8')

if __name__=='__main__':main()

