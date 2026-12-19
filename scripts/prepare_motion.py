"""Build real H3 idle/listening/ack clips, once, using the existing Tela service."""
import asyncio
import hashlib
import json
from pathlib import Path
import sys
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from app.media import render,prepare,finish_video,FPS,audio_metrics

MOTIONS={
 'breathe': 'The person breathes visibly but gently, shoulders rise and fall, natural blinking. Relaxed lips closed, gentle friendly expression.',
 'glance': 'The person gently glances a little to the side, then looks back into the lens, a tiny thoughtful head tilt. Lips closed. Soft natural blinking.',
 'settle': 'The person subtly shifts their shoulders, relaxes their posture, gives one tiny nod and breathes gently. Lips remain closed.',
 'listen': 'The person listens attentively to someone beside the camera, leans slightly forward and nods twice in understanding. Soft focused gaze. Lips closed.',
 'ack': 'The person looks attentively into the camera and says in a warm natural voice: <d>[Chinese] 嗯，我在听。</d> Precise lip synchronization, a gentle nod.'
}

async def main():
    folder=ROOT/'characters/motion';folder.mkdir(exist_ok=True)
    manifest_path=folder/'manifest.json'
    manifest=json.loads(manifest_path.read_text(encoding='utf-8')) if manifest_path.exists() else {}
    chars=json.loads((ROOT/'characters/characters.json').read_text(encoding='utf-8'))
    for c in chars:
        anchor=ROOT/'characters/images'/c['image']
        for kind,prompt in MOTIONS.items():
            if kind=='ack':continue  # retired SAPI audio asset; idle/listening are silent
            key=c['id']+'/'+kind;folder_c=folder/c['id'];folder_c.mkdir(exist_ok=True)
            stem=folder_c/kind;dest=stem.with_suffix('.mp4')
            fingerprint=hashlib.sha256(anchor.read_bytes()+prompt.encode()+b'512x320-quality-v3'+(b'audio-v4' if kind=='ack' else b'')).hexdigest()
            if manifest.get(key,{}).get('fingerprint')==fingerprint and dest.exists():continue
            frames=56 if kind=='ack' else 73;duration=frames/FPS
            audio=None
            start=time.time();accepted=False
            for attempt in range(3):
                payload={'first_frame':str(anchor),'last_frame':str(anchor),'size':'512x320',
                    'frames':frames,'steps':4,'cfg':1,'seed':501+attempt*1009+len(manifest),
                    'prompt':prompt+' Static tripod camera. Same identity, framing, background, exposure and white balance throughout. '
                    'No cuts. Start and finish in the exact pose of the first frame. Subtle small natural human movements.'}
                if audio:payload['audio_file']=str(audio)
                raw=stem.with_suffix(f'.attempt{attempt}.raw.mp4')
                result=await render('http://127.0.0.1:8766',payload,raw)
                silent=stem.with_suffix('.silent.mp4')
                qc=await asyncio.to_thread(prepare,raw,anchor,anchor,silent,kind)
                stem.with_suffix(f'.attempt{attempt}.json').write_text(json.dumps({'request':payload,'quality':qc,'render':result},ensure_ascii=False,indent=2),encoding='utf-8')
                print(key,'attempt',attempt,'accepted',qc['accepted'],'reasons',qc['reasons'],'render',round(result['http_wall_s'],2),flush=True)
                if qc['accepted']:
                    await finish_video(silent,audio,dest,duration);accepted=True;break
            if not accepted:print('FAILED',key,flush=True);continue
            manifest[key]={'character':c['id'],'kind':kind,'url':f'/characters/motion/{key}.mp4',
                'duration':duration,'fingerprint':fingerprint,'build_s':time.time()-start,
                'quality':qc,'audio':bool(audio)}
            if audio:manifest[key].update(audio_metrics(audio))
            manifest_path.write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
    print('Prepared',len(manifest),'motion clips',flush=True)

if __name__=='__main__':asyncio.run(main())
