"""Verify generated file audio only; independent ASR, no microphone/service reuse."""
import asyncio,json
from pathlib import Path
from app import native_asr
from scripts.native_ab import TEXTS,E

async def main():
    results=[]
    for name,texts in [(f'pixel-{i+1}.mp4',[t]) for i,t in enumerate(TEXTS)]+[('native-window.mp4',TEXTS)]:
        result=await native_asr.verify(E/name,texts)
        result['file']=name;results.append(result)
        print(json.dumps(result,ensure_ascii=False),flush=True)
        (E/'asr-checks.json').write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding='utf-8')
if __name__=='__main__':asyncio.run(main())
