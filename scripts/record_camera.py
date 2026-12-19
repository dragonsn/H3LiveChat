"""Opt-in 8870 end-to-end test using a fresh guest session. Only close our own call."""
import json, time, shutil, sys
import httpx
from measure_camera import LIVE, OUT, CASES

def run():
    with httpx.Client(base_url='http://127.0.0.1:8870/api/',trust_env=False,timeout=45) as web:
        def get(path):
            return web.get(path).raise_for_status().json()
        def post(path,**body):
            return web.post(path,json=body).raise_for_status().json()
        health=get('health')
        if health['active_sessions'] or not health['tela'].get('sleeping'):
            raise RuntimeError('8870 busy')
        call=post('sessions')
        sid=call['id']
        base='sessions/'+sid
        folder=LIVE/'runtime'/sid
        rows=[]
        print(sid,flush=True)
        try:
            intro='Switch to an original fictional adult botanist named Mira, with curly brown hair and a green linen jacket, standing in a sunlit greenhouse with tall plants and glass walls. Say only "Welcome."'
            for i,msg in enumerate([intro, *CASES[:6]]):
                if get('health')['active_sessions']!=1:
                    raise RuntimeError('Another user arrived')
                rev=post(base+'/messages',text=msg,seed=43+i)['revision']
                end=time.monotonic()+145
                while time.monotonic()<end:
                    time.sleep(.45)
                    events=[e for e in get(base+'?lite=0')['events'] if e['revision']==rev]
                    errors=[e for e in events if e['event'] in ('direction_or_reply_failed','error')]
                    if errors:raise RuntimeError(errors)
                    segments=[e for e in events if e['event']=='segment']
                    if segments and segments[-1]['final_segment']:break
                else:raise TimeoutError(msg)
                seg=segments[0]
                assert seg['character'].startswith('guest-'),seg['character']
                seq=seg['sequence']
                info=get(base+f'/prompt?sequence={seq}')
                request=json.loads((folder/f'{seq:04d}.attempt0.h3.request.json').read_bytes())
                job=json.loads((folder/f'{seq:04d}.attempt0.h3.submitted.json').read_bytes())
                assert info['prompt']==request['prompt']
                row=dict(input=msg,session=sid,sequence=seq,job_id=job['job_id'],intent=next(e['intent'] for e in events if e['event']=='direction'),
                         **{k:info[k] for k in ('camera','action','action_mode','prompt','steps','frames','size')},
                         duration=seg['duration'],published_frames=seg['frames'])
                rows.append(row)
                print(msg,row['intent'],row['camera'],flush=True)
                (OUT/'live.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2),'utf8')
                shutil.copyfile(folder/f'{seq:04d}.mp4',OUT/f'shot-{i}.mp4')
                for part in segments:post(base+'/played/'+str(part['sequence']))
        finally:
            print(post(base+'/hangup?attachment='+call['attachment']),flush=True)
        assert all(r['intent']=='camera' and r['camera'] and r['prompt'].startswith(r['camera'].rstrip(' .')) for r in rows[1:])
if __name__=='__main__' and sys.argv[1:]==['--live']:run()
