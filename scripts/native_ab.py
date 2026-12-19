"""One-at-a-time GPU A/B. Native H3 audio for BOTH branches; no TTS."""
import asyncio,json,time
from pathlib import Path
import cv2,numpy as np
from app import media,latent

ROOT=Path(__file__).resolve().parents[1]
E=ROOT/'evidence/latent-ab'
TEXTS=['今天阳光很好，我们一起去公园走走，看看花朵。','路边的小鸟正在唱歌，微风吹过树叶，让人心情放松。','等太阳慢慢落下，我们就一起回家，明天还可以再来。']
REF=ROOT/'characters/images/einstein.png'

async def main():
    report={'texts':TEXTS,'seed':43,'size':'512x320','sampler':'euler_ancestral','audio':'generate','tts_calls':0,'segments':[]}
    first=REF
    for i,text in enumerate(TEXTS):
        out=E/f'pixel-final-{i+1}.mp4'
        if out.exists() and out.with_suffix('.json').exists():
            result=json.loads(out.with_suffix('.json').read_text(encoding='utf-8'))
        else:
            prompt='The man in <Picture 1> speaks naturally in Chinese. Stable camera and lighting. '+f'<d>[Chinese] {text}</d>'
            p={'prompt':prompt,'refs':[str(REF)],'first_frame':str(first),'audio':'generate','size':'512x320','frames':124,'steps':4,'cfg':1,'seed':43,'sampler':'euler_ancestral'}
            log=ROOT/'runtime/tela.stderr.log';offset=log.stat().st_size
            out.with_suffix('.request.json').write_text(json.dumps(p,ensure_ascii=False,indent=2),encoding='utf-8')
            result=await media.render('http://127.0.0.1:8766',p,out)
            out.with_suffix('.log').write_bytes(log.read_bytes()[offset:])
            out.with_suffix('.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
        frames=media.frames_from(out);first=out.with_suffix('.tail.png');cv2.imwrite(str(first),frames[-1])
        report['segments'].append(result)
    # Match the latent branch's 124f windows / 22f overlap / 328f final duration.
    # Legacy endpoint easing is 8f; A/B deliberately controls the overlap to 22f.
    start=time.perf_counter()
    await media.command(['ffmpeg','-y','-v','error',
        '-i',E/'pixel-final-1.mp4','-i',E/'pixel-final-2.mp4','-i',E/'pixel-final-3.mp4',
        '-filter_complex_threads','1','-filter_complex',
        '[0:v][1:v]xfade=transition=fade:duration=0.9166666667:offset=4.25[v1];[v1][2:v]xfade=transition=fade:duration=0.9166666667:offset=8.5[v];'
        '[0:a][1:a]acrossfade=d=0.9166666667[a1];[a1][2:a]acrossfade=d=0.9166666667[a]',
        '-map','[v]','-map','[a]','-c:v','libx264','-preset','veryfast','-crf','18','-pix_fmt','yuv420p','-c:a','aac','-threads','4',E/'pixel-final-joined.mp4'])
    report['pixel_composite_s']=time.perf_counter()-start
    report['pixel_total_s']=sum(r['http_wall_s'] for r in report['segments'])+report['pixel_composite_s']
    report['pixel_video_vae_decode_passes']=3
    report['pixel_decoded_frame_feedback_encodes']=2
    report['latent_video_vae_decode_passes']=1
    report['latent_decoded_frame_feedback_encodes']=0
    report['overlap_frames']=22
    for name,path in [('pixel-final',E/'pixel-final-joined.mp4'),('latent-final',E/'native-full-carry.mp4')]:
        frames=media.frames_from(path);metrics=media.inspect(frames)
        report[name+'_motion']={k:v for k,v in metrics.items() if k!='frame_differences'}
        report[name+'_seams']=[]
        for j,startframe in enumerate([102,204]):
            end=startframe+22
            ds=metrics['frame_differences'][startframe-9:end+8]
            peak=startframe-9+int(np.argmax(ds))+1
            report[name+'_seams'].append({'overlap_start_frame':startframe,'overlap_end_frame':end,'peak_frame':peak,'peak_mae':max(ds)})
            cv2.imwrite(str(E/f'{name}-seam{j+1}.jpg'),np.hstack([frames[k] for k in [startframe-1,startframe,(startframe+end)//2,end]]))
        (E/f'{name}-frame-differences.json').write_text(json.dumps(metrics['frame_differences']),encoding='utf-8')
    (E/'ab-final.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({k:v for k,v in report.items() if k!='segments'},ensure_ascii=False))

if __name__=='__main__':asyncio.run(main())
