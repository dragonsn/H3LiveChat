"""Check paired inputs and raw videos. CPU only. Extract real frames into contact sheets."""
from pathlib import Path
from measure import b,HERE
import numpy as np,av,json,hashlib,csv,sys,os,functools
from PIL import Image,ImageDraw,ImageFont
import cv2
cv2.setNumThreads(1)
cv2.ocl.setUseOpenCL(False)
def read(p):return json.loads(p.read_text('utf8'))
def hashes(p):
    h=[hashlib.sha256(),hashlib.sha256()]
    with av.open(str(p)) as f:
        v=f.streams.video[0]
        assert (v.width,v.height,v.frames,v.average_rate)==(320,512,107,24)
        for pkt in f.demux():
            if pkt.size:h[pkt.stream.type=='audio'].update(bytes(pkt))
    return [a.hexdigest() for a in h]
def frames(p):
    with av.open(str(p)) as f:
        st=f.streams.video[0]
        st.thread_count=1
        for x in f.decode(st):yield x.to_ndarray(format='rgb24')
@functools.lru_cache(maxsize=3)
def baseframes(key):return np.stack(list(frames(key)))
def stats(clip,base):
    ref=baseframes(base)
    assert len(ref)==107
    sums=[]; diffs=[]; luma=[]; last=None
    for i,rgb in enumerate(frames(clip)):
        sums.append(sum(cv2.mean(cv2.absdiff(rgb,ref[i]))[:3])/3)
        gray=cv2.cvtColor(rgb,cv2.COLOR_RGB2GRAY)
        luma.append(cv2.mean(gray)[0])
        if last is not None:diffs.append(cv2.mean(cv2.absdiff(gray,last))[0])
        last=gray
    assert len(sums)==107
    return dict(mae=round(np.mean(sums),4),max_mae=round(max(sums),3),motion=round(np.mean(diffs),3),
                peak_jump=round(max(diffs),3),jump_at=int(np.argmax(diffs)+1),luma=round(np.mean(luma),3))
def data():
    rec=None
    import sherpa_onnx
    import exclusive_qa as qa
    model=b.ROOT/'releases/director-20261213-live/runtime/asr'
    out={};ac={};vc={}
    if (HERE/'qa.json').exists():out=read(HERE/'qa.json')
    for v in out.values():
        ac[v['a']]=v['recognized']
        vc[(v['v'],v['ref'])]={k:v[k] for k in ['mae','max_mae','motion','peak_jump','jump_at','luma']}
    for n in [3,4]:
        d=HERE/f'base-{n}'
        if not (d/'rows.json').exists():continue
        orig=read(d/'plan.json')
        for folder in sorted(HERE.glob(f'*-{n}')):
            if not (folder/'rows.json').exists():continue
            spec=read(folder/'plan.json')
            assert orig['anchor_sha256']==spec['anchor_sha256']
            for r,j in zip(read(folder/'rows.json'),spec['jobs']):
                i=r['trial'];src=folder/f"{i:02d}-{r['role']}.mp4"
                name=src.relative_to(HERE).as_posix()
                if name in out:continue
                ix=2 if i in [3,4] else 1 if i==5 else i
                assert j['wire']==orig['jobs'][ix]['wire']
                refdir=d
                if 'image' in j:
                    refdir=HERE/f'rotate-{n}'
                    assert j['image_sha256']==read(refdir/'plan.json')['jobs'][i]['image_sha256']
                ref=refdir/('00-cold.mp4' if ix==0 else f'0{ix}-change.mp4')
                v,a=hashes(src)
                h=hashes(ref)[0]
                if (v,h) not in vc:vc[v,h]=stats(src,ref)
                expected=j['wire']['prompt'].split('[Chinese] ')[1].split('</d>')[0]
                if a not in ac:
                    if rec is None:
                        rec=sherpa_onnx.OfflineRecognizer.from_sense_voice(model=str(model/'model.int8.onnx'),tokens=str(model/'tokens.txt'),num_threads=2,use_itn=False,language='zh',provider='cpu')
                    pcm=np.frombuffer(qa.ffmpeg('-i',src,'-vn','-ac','1','-ar','16000','-f','f32le','pipe:1'),np.float32)
                    stream=rec.create_stream()
                    stream.accept_waveform(16000,pcm);rec.decode_stream(stream)
                    ac[a]=qa.normal(stream.result.text)
                out[name]=dict(v=v,a=a,ref=h,same_v=h==v,same_a=a==hashes(ref)[1],**vc[v,h],expected=expected,recognized=ac[a],exact=qa.normal(expected)==ac[a])
                print(name,out[name]['mae'],out[name]['same_v'],out[name]['same_a'],out[name]['exact'],flush=True)
            b.save(HERE/'qa.json',out)
    with (HERE/'qa.csv').open('w',newline='',encoding='utf-8-sig') as f:
        w=csv.DictWriter(f,['file']+list(next(iter(out.values()))))
        w.writeheader()
        for k,v in out.items():w.writerow(dict(file=k,**v))
def sheet(name,n,cases,indices=(18,52,90),trials=(1,2),width=200):
    height=int(width*1.6); cols=len(indices)*len(trials); pad=6
    img=Image.new('RGB',(148+(width+pad)*cols,46+(height+pad)*len(cases)),'#131d28')
    draw=ImageDraw.Draw(img)
    font=ImageFont.truetype('C:/Windows/Fonts/consola.ttf',min(18,width//8))
    draw.text((9,12),f'{n} steps',font=font,fill='#f6c762')
    for c,tag in enumerate(cases):
        y=46+c*(height+pad)
        draw.text((8,y+height//2-12),tag,font=font,fill='#e7eff5')
        for col,t in enumerate(trials):
            p=next((HERE/f'{tag}-{n}').glob(f'{t:02d}-*.mp4'))
            for i,rgb in enumerate(frames(p)):
                if i not in indices:continue
                x=148+(col*len(indices)+indices.index(i))*(width+pad)
                if c==0:draw.text((x,12),f'{"WABBBA"[t]}  frame {i:03}',font=font,fill='#addef7')
                img.paste(Image.fromarray(rgb).resize((width,height),Image.Resampling.LANCZOS),(x,y))
    img.save(HERE/f'{name}-{n}.png',compress_level=2)
if __name__=='__main__':
    if len(sys.argv)==1:data()
    else:
        for n in [3,4]:sheet(sys.argv[1],n,sys.argv[2:])
