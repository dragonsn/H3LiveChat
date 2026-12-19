from pathlib import Path
import json,os
W=Path(__file__).resolve().parent
ROOT=W.parents[1]
L=ROOT/'releases/latent-20261214-live'
D=L/'runtime/h3idle/archived-cast'
MOV=next((Path(os.environ['LOCALAPPDATA'])/'hermes/profiles/tech-worker/cache/documents').glob('doc_6e5ab756c4c9*.mov'))
def read(p):return json.loads(p.read_bytes())
K={}
starts={}
import datetime as dt
for line in (L/'runtime/ed006a0da04b/events.jsonl').read_text().splitlines():
    for e in json.loads(line).get('items',[]):
        if e.get('media_event')=='playing' and '2026-12-14T14:11:55'<=e['at_iso']<'2026-12-14T14:12:59':
            k=Path(e['url']).stem
            n=read(D/(k+'.json'))['segment_index']
            K[n]=k
            starts[n]=dt.datetime.fromisoformat(e['at_iso'].replace('Z','+00:00')).timestamp()
def starts_by_token():return starts
def live(n,ext='.mp4'):return D/(K[n]+ext)
