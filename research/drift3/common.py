from pathlib import Path
import json,hashlib
W=Path(__file__).resolve().parent
ROOT=W.parents[1]
REL=ROOT/'releases/latent-20261214-live'
SESSION='cb1592dbb3e8'
D=REL/'runtime'/SESSION
I=REL/'runtime/h3idle/archived-cast'
MOV=Path('C:/Users/<user>/AppData/Local/hermes/profiles/tech-worker/cache/documents/doc_1b39563c2b3e_3255454409.mov')
def read(p):return json.loads(p.read_bytes())
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
K={}
token='acc0171cdf8b3ef2830e831d'
for n in range(11,0,-1):
    a=read(I/(token+'.json'))
    assert (a['session'],a['version'],a['segment_index'])==(SESSION,52,n)
    K[n]=token
    token=a['parent']
assert token=='speech:3'
def live(n,suffix='.mp4'):
    return I/(K[n]+suffix) if n else D/('0003'+suffix)
def request(n):return read(live(n,'.request.json'))
def tail(n):return REL/'handoff-cache/h3idle/archived-cast'/(K[n]+'.tail.safetensors')

def starts_by_token():
    import datetime as dt
    starts={}
    for line in (D/'events.jsonl').read_text('utf8').splitlines():
        if '2026-12-14T10:3' not in line:continue
        for a in json.loads(line).get('items',[]):
            if a.get('media_event')!='playing' or a.get('at_iso','')>='2026-12-14T10:39:00':continue
            for n,k in K.items():
                if k in a['url']:
                    starts.setdefault(n,dt.datetime.fromisoformat(a['at_iso'].replace('Z','+00:00')).timestamp())
    assert sorted(starts)==list(range(1,11))
    return starts

