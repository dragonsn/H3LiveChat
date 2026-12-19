"""Measure process-cold startup to first ready video; never call it audible latency."""
import json
import subprocess
import time
from pathlib import Path
import httpx
ROOT=Path(__file__).resolve().parents[1]

def main():
    client=httpx.Client(timeout=3,trust_env=False)
    for port in (8870,8871,8766):
        try:
            client.get(f'http://127.0.0.1:{port}/health')
        except httpx.ConnectError:continue
        raise RuntimeError(f'{port} is already running; cold probe refuses to stop it')
    started=time.time();clock=time.perf_counter()
    p=subprocess.Popen(['powershell.exe','-NoProfile','-File',str(ROOT/'scripts/start.ps1')],cwd=ROOT,
        stdout=subprocess.PIPE,stderr=subprocess.PIPE,creationflags=subprocess.CREATE_NO_WINDOW)
    report={'started_at':started,'method':'new processes; OS disk cache not flushed','cold_start_to_audible_s':None}
    sid=None;deadline=time.monotonic()+240
    while time.monotonic()<deadline:
        if p.poll() is not None and p.returncode:
            out,err=p.communicate()
            raise RuntimeError(err.decode(errors='replace'))
        for key,url in [('web_ready_s','http://127.0.0.1:8870/api/characters'),('llm_ready_s','http://127.0.0.1:8871/v1/models'),('tela_ready_s','http://127.0.0.1:8766/health')]:
            if key in report:continue
            try:
                r=client.get(url)
                if r.is_success and (key!='tela_ready_s' or r.json().get('ready')):report[key]=time.perf_counter()-clock
            except httpx.HTTPError:pass
        if not sid and 'web_ready_s' in report and 'llm_ready_s' in report:
            r=client.post('http://127.0.0.1:8870/api/sessions',json={'character':'einstein'});r.raise_for_status();sid=r.json()['id']
            client.post(f'http://127.0.0.1:8870/api/sessions/{sid}/messages',json={'text':'你好，请用一句短话和我打个招呼。'}).raise_for_status()
            report['message_submitted_s']=time.perf_counter()-clock
        if sid:
            s=client.get(f'http://127.0.0.1:8870/api/sessions/{sid}').json()
            errors=[e for e in s['events'] if e['event']=='error']
            if errors:raise RuntimeError(errors)
            segments=[e for e in s['events'] if e['event']=='segment']
            if segments:
                report['first_video_ready_s']=time.perf_counter()-clock;report['first_segment']=segments[0];report['session']=sid
                client.delete(f'http://127.0.0.1:8870/api/sessions/{sid}');break
        time.sleep(.2)
    else:raise TimeoutError('Cold startup test timed out')
    out,err=p.communicate(timeout=10)
    report['launcher_exit_code']=p.returncode
    (ROOT/'evidence/cold-start.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print({k:v for k,v in report.items() if k!='first_segment'},flush=True)

if __name__=='__main__':main()
