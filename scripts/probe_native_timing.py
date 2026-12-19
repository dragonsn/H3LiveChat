"""Diagnose native speech loss at window overlaps; retain every failed sample."""
import asyncio,json,time
from pathlib import Path
from app import media,native_asr
from scripts.native_ab import TEXTS,E,REF

async def run(name,window=124,overlap=22,timing='',seed=43,carry='warmup:2:5',frames=328):
    p={'prompt':' || '.join('The woman in <Picture 1> speaks naturally in Chinese. Stable camera and lighting. '+timing+f' <d>[Chinese] {t}</d>' for t in TEXTS),
       'refs':[str(REF)],'audio':'generate','size':'512x320','frames':frames,'steps':4,'cfg':1,'seed':seed,
       'window_frames':window,'window_overlap':overlap,'window_blend':carry,'sampler':'euler_ancestral'}
    out=E/(name+'.mp4');out.with_suffix('.request.json').write_text(json.dumps(p,ensure_ascii=False,indent=2),encoding='utf-8')
    log=Path('runtime/tela.stderr.log');offset=log.stat().st_size
    r=await media.render('http://127.0.0.1:8766',p,out)
    out.with_suffix('.log').write_bytes(log.read_bytes()[offset:])
    a=await native_asr.verify(out,TEXTS)
    r['asr']=a;out.with_suffix('.result.json').write_text(json.dumps(r,ensure_ascii=False,indent=2),encoding='utf-8')
    print(name,json.dumps(a,ensure_ascii=False),flush=True)
    return a['exact']

async def main():
    if await run('native-short-overlap'):return
    if await run('native-timed-speech',timing='Wait silently for half a second, then say the entire line clearly in four seconds. Finish speaking before the end.'):return
    await run('native-timed-speech-seed44',timing='Wait silently for half a second, then say the entire line clearly in four seconds. Finish speaking before the end.',seed=44)
if __name__=='__main__':asyncio.run(main())
