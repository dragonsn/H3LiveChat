"""Run one fictional guest through 8870 and save the native head and idle requests."""
import json
from pathlib import Path
import time
import httpx

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'docs/identity'
RUN = ROOT / 'releases/latent-20261214-live/runtime'
MESSAGE = '变成虚构的成年中国女演员沈云栖（Shen Yunqi），穿青绿色西装，用中文只说：你好，初次见面。'


def save(name, data):
    (OUT / name).write_text(json.dumps(data, ensure_ascii=False, indent=2), 'utf8')


def run(api):
    health = api.get('/api/health').raise_for_status().json()
    assert health['active_sessions'] == 0 and health['tela'].get('sleeping')
    assert health['release'] == 'latent-20261214-live' and not health['selftest']
    assert 'identity' in api.get('/api/director').raise_for_status().json()['fields']
    session = api.post('/api/sessions', json={}).raise_for_status().json()
    sid = session['id']
    base = '/api/sessions/' + sid
    print('QA session', sid, flush=True)
    try:
        assert api.get('/api/health').json()['active_sessions'] == 1
        api.post(base + '/messages', json=dict(text=MESSAGE, seed=417)).raise_for_status()
        for _ in range(240):
            time.sleep(.5)
            snap = api.get(base + '?lite=0').raise_for_status().json()
            errors = [e for e in snap['events'] if e['event'] in ('error','direction_or_reply_failed')]
            if errors:
                raise RuntimeError(errors)
            clips = [e for e in snap['events'] if e['event']=='segment']
            if clips and snap['drained']:
                break
        else:
            raise TimeoutError('No published segment')
        clip = clips[-1]
        assert clip['character'].startswith('guest-') and not clip['degraded_reason']
        state = json.loads((RUN/sid/'shot.json').read_bytes())
        identity = state['fields']['identity']
        save('actor.json', dict(user=MESSAGE, state=state, duration=clip['duration'], render_s=clip['render_s']))
        head = json.loads((RUN/sid/f"{clip['sequence']:04d}.attempt0.h3.request.json").read_bytes())
        save('actor.request.json', head)
        print(head['prompt'], flush=True)
        assert identity in head['prompt'] and head['prompt']==clip['director_prompt']['prompt']
        (OUT/'actor.mp4').write_bytes(api.get(clip['url']).raise_for_status().content)
        api.post(base + '/played/' + str(clip['sequence'])).raise_for_status()
        for _ in range(12):
            if api.get('/api/health').json()['active_sessions'] != 1:
                raise RuntimeError('Another session is active')
            response = api.post(base+'/idle/next', json=dict(version=state['version'],parent='speech:'+str(clip['sequence'])))
            response.raise_for_status()
            if response.status_code == 204:
                time.sleep(.4)
                continue
            idle = response.json()
            req = json.loads((RUN/'einstein-idle'/state['preset']/(idle['id']+'.request.json')).read_bytes())
            save('actor-idle.request.json', req)
            print(req['prompt'], flush=True)
            assert req['prompt'].startswith('The same character. '+identity) and req['audio']=='none'
            (OUT/'actor-idle.mp4').write_bytes(api.get(idle['url']).raise_for_status().content)
            break
        else:
            raise RuntimeError('No idle segment')
    finally:
        print('Closed',api.delete(base, params={'attachment':session['attachment']}).raise_for_status().json())


if __name__ == '__main__':
    with httpx.Client(base_url='http://127.0.0.1:8870',trust_env=False,timeout=90) as client:
        run(client)

