"""Run live director probes against an isolated fictional guest and assemble H3 payloads."""
import asyncio, json, os, sys
from pathlib import Path
from types import SimpleNamespace
ROOT=Path(__file__).resolve().parents[1]
LIVE=ROOT/'releases/latent-20261214-live'
QA=ROOT/'qa-records/camera'
OUT=ROOT/'docs/camera'
CASES=['相机拉近','相机拉远','相机旋转','zoom in','zoom out','rotate the camera',
       'カメラを引いて全身を映して','把镜头往前推，同时挥一下手','Turn your body around once',
       '解释一下什么是相机拉远','说英语，并把镜头拉远','不要移动相机，只点一下头']
def configure(source):
    sys.path.insert(0,str(source))
    os.environ.update(H3_SELFTEST='1', H3_CPU_PARTITION='0', H3_HANDOFF='latent',
        H3_EXTERNAL_LLM='1',H3_LLM_URL='http://192.0.2.10:8081/v1',
        H3_LLM_MODEL='qwen3.8-flash-next-iq3_s',H3_LLM_KEY_FILE=str(ROOT/'.strata_key'),
        H3_LLM_FALLBACK_URL='https://api.deepseek.com/v1',H3_LLM_FALLBACK_MODEL='deepseek-chat',
        H3_LLM_FALLBACK_KEY=(ROOT/'.deepseek_key').read_text().strip())
def guest(director):
    return director.guest_profile(dict(target='guest',name='Mira',persona='A friendly adult botanist.',
        visual='An adult botanist with curly brown hair in a green linen jacket in a sunlit greenhouse with tall leafy plants and glass walls.'))
async def probe(label,source,cases,*,force_fallback=False):
    configure(source)
    from app import conversation as c, director, providers, server, latent, profiling
    g=guest(director)
    directory=QA/label
    directory.mkdir(exist_ok=True,parents=True)
    (directory/'shot.json').write_text(json.dumps(dict(version=1,preset=g['id'],guest=g,fields={},tail=None)),'utf8')
    s=SimpleNamespace(directory=directory,revision=1,cid=g['id'],prompt='',closed=False,
                      history_version=1,history=[],preference=None,language='zh')
    real=c._call_once
    async def record(*args,**kw):
        if force_fallback and args[1]==server.LLM:
            raise ConnectionError('Simulated primary outage for isolated fallback probe')
        raw,info=await real(*args,**kw)
        try:
            parsed=json.loads(raw)
        except ValueError:
            parsed=raw
        calls.append(dict(model=args[3],raw=parsed))
        return raw,info
    c._call_once=record
    rows=[]
    try:
        for msg in cases:
            calls=[]
            row=dict(input=msg,calls=calls)
            if force_fallback:
                row['simulated_primary_outage']=True
            try:
                result=await c.prepare(s,msg,server.LLM,profiling.Trace())
                p=result['parts'][0]
                shot=p['shot']
                prompt=latent.request([p['text']],None,directions=[shot],character=g,subject='character')['prompt']
                row.update(camera=shot['camera'],action=shot['action'],mode=shot['action_mode'],assembled_prompt=prompt)
                print(msg, calls[-1]['model'],shot['action_mode'],shot['camera'] or 'EMPTY',p['text'],flush=True)
            except Exception as exc:
                row['error']=str(exc)[:300]
                print(msg,row['error'],flush=True)
            rows.append(row)
            (OUT/(label+'.json')).write_text(json.dumps(rows,ensure_ascii=False,indent=2),'utf8')
    finally:
        await providers.close()
if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('label')
    parser.add_argument('--source',type=Path,default=LIVE)
    parser.add_argument('--force-fallback',action='store_true')
    args=parser.parse_args()
    if not args.label.isidentifier():
        parser.error('Use a simple run label')
    asyncio.run(probe(args.label,args.source.resolve(),CASES[:6] if args.force_fallback else CASES,
                      force_fallback=args.force_fallback))
