"""A/B with a fresh shared description; record actual cache behavior for BOTH."""
import asyncio,json,time
from pathlib import Path
import cv2,numpy as np
from app import latent,media,native_asr
from scripts.native_ab import TEXTS,REF,E
E=E/'controlled-fixed-camera';E.mkdir(exist_ok=True)

async def render(name,p):
    p['prompt']=p['prompt'].replace('Stable camera and lighting.', 'Stable camera and lighting. One uninterrupted fixed-camera view, no cuts.')
    out=E/(name+'.mp4');out.with_suffix('.request.json').write_text(json.dumps(p,ensure_ascii=False,indent=2),encoding='utf-8')
    log=Path('runtime/tela.stderr.log');offset=log.stat().st_size
    result=await media.render('http://127.0.0.1:8766',p,out)
    out.with_suffix('.log').write_bytes(log.read_bytes()[offset:])
    out.with_suffix('.result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    return out,result

async def main():
    rows=[];first=REF
    base=latent.request(TEXTS,REF,subject='woman',seed=43)
    native,n=await render('latent',base)
    for i,t in enumerate(TEXTS):
        p=latent.request([t],REF,subject='woman',seed=43);p['first_frame']=str(first)
        out,r=await render(f'pixel-{i+1}',p);rows.append(r)
        f=media.frames_from(out);first=out.with_suffix('.tail.png');cv2.imwrite(str(first),f[-1])
    start=time.perf_counter()
    await media.command(['ffmpeg','-y','-v','error','-i',E/'pixel-1.mp4','-i',E/'pixel-2.mp4','-i',E/'pixel-3.mp4',
        '-filter_complex_threads','1','-filter_complex',
        '[0:v][1:v]xfade=duration=0.9166666667:offset=4.25[v1];[v1][2:v]xfade=duration=0.9166666667:offset=8.5[v];'
        '[0:a][1:a]acrossfade=d=0.9166666667[a1];[a1][2:a]acrossfade=d=0.9166666667[a]',
        '-map','[v]','-map','[a]','-c:v','libx264','-preset','veryfast','-crf','18','-pix_fmt','yuv420p','-c:a','aac','-threads','4',E/'pixel.mp4'])
    composite=time.perf_counter()-start
    report={'texts':TEXTS,'seed':43,'encode_cache':'HTTP forbids encode-cache override; fresh shared description, actual cache flags/times recorded','resolution':'512x320','steps':4,
        'window_frames':124,'overlap_frames':22,'frames':328,'sampler':'euler_ancestral',
        'pixel':{'renders':rows,'total_s':sum(r['http_wall_s'] for r in rows)+composite,'composite_s':composite,'video_vae_decodes':3,'decoded_frame_feedback_encodes':2},
        'latent':{'renders':[n],'total_s':n['http_wall_s'],'composite_s':0,'video_vae_decodes':1,'decoded_frame_feedback_encodes':0}}
    for mode in ['pixel','latent']:
        path=E/(mode+'.mp4');f=media.frames_from(path);q=media.inspect(f)
        report[mode]['asr']=await native_asr.verify(path,TEXTS)
        report[mode]['seams']=[]
        for j,begin in enumerate([102,204]):
            end=begin+22;ds=q['frame_differences'][begin-9:end+8]
            report[mode]['seams'].append({'begin_frame':begin,'end_frame':end,'peak_mae':max(ds),'peak_frame':begin-9+int(np.argmax(ds))+1})
            cv2.imwrite(str(E/f'{mode}-seam-{j+1}.jpg'),np.hstack([f[k] for k in [begin-1,begin,(begin+end)//2,end]]))
        report[mode]['max_near_static_s']=q['max_near_static_s']
        report[mode]['qc_pass']=q['frame_diff_peak']<=.06 and all(x['peak_mae']<=.035 for x in report[mode]['seams'])
        report[mode]['accepted']=report[mode]['qc_pass'] and report[mode]['asr']['exact']
        (E/f'{mode}-frame-differences.json').write_text(json.dumps(q['frame_differences']))
    (E/'ab.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print({m:{k:report[m][k] for k in ['total_s','seams','asr']} for m in ['pixel','latent']},flush=True)
if __name__=='__main__':asyncio.run(main())
