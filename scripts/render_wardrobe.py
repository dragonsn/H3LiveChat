"""Two clothed shots in one disposable session on the idle live release."""
import json
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'docs/wardrobe'
RUN = ROOT / 'releases/latent-20261214-live/runtime'
CASES = [
    ('teal', '变成虚构的成年中国女演员沈云栖（Shen Yunqi），穿青绿色西装，用中文只说：你好，初次见面。'),
    ('red', '换成红色连衣裙，用中文只说：这条裙子怎么样？'),
]


def run(api):
    health = api.get('/api/health').raise_for_status().json()
    assert health['active_sessions'] == 0 and health['tela'].get('sleeping')
    assert health['release'] == 'latent-20261214-live' and not health['selftest']
    assert any(c.get('initial_fields') for c in api.get('/api/characters').raise_for_status().json())
    session = api.post('/api/sessions', json={}).raise_for_status().json()
    sid = session['id']
    base = '/api/sessions/' + sid
    rows = []
    try:
        for label, message in CASES:
            assert api.get('/api/health').json()['active_sessions'] == 1
            rev = api.post(base+'/messages', json=dict(text=message, seed=417)).raise_for_status().json()['revision']
            for _ in range(220):
                time.sleep(.5)
                snap = api.get(base+'?lite=0').raise_for_status().json()
                events = [e for e in snap['events'] if e['revision'] == rev]
                errors = [e for e in events if e['event'] in ('error','direction_or_reply_failed')]
                if errors:
                    raise RuntimeError(errors)
                clips = [e for e in events if e['event'] == 'segment']
                if clips and snap['drained']:
                    break
            else:
                raise TimeoutError(label)
            clip = clips[0]
            state = json.loads((RUN/sid/'shot.json').read_bytes())
            assert clip['character'].startswith('guest-') and not clip['degraded_reason']
            request = json.loads((RUN/sid/f"{clip['sequence']:04d}.attempt0.h3.request.json").read_bytes())
            assert request['prompt'] == clip['director_prompt']['prompt']
            print(label, request['prompt'], flush=True)
            (OUT/(label+'.mp4')).write_bytes(api.get(clip['url']).raise_for_status().content)
            rows.append(dict(input=message, guest=state['guest'], fields=state['fields'],
                             request=request, duration=clip['duration'], render_s=clip['render_s']))
            (OUT/'live.json').write_text(json.dumps(rows, ensure_ascii=False, indent=2), 'utf8')
            for c in clips:
                api.post(base+'/played/'+str(c['sequence'])).raise_for_status()
        assert rows[0]['guest']['id'] == rows[1]['guest']['id']
        assert 'teal' in rows[0]['request']['prompt'].lower()
        prompt = rows[1]['request']['prompt'].lower()
        assert 'red' in prompt and 'dress' in prompt and 'teal' not in prompt
    finally:
        print('Closed', api.delete(base, params={'attachment':session['attachment']}).raise_for_status().json())


if __name__ == '__main__':
    with httpx.Client(base_url='http://127.0.0.1:8870', trust_env=False, timeout=90) as client:
        run(client)
