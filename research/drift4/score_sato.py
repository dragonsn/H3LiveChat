from score import *
from comfy_host import base
s=HERE/'sato'
def video(label,kind):
    x=read(s/f'{label}.history.json')
    return base/'output'/x['outputs']['373' if kind=='raw' else '374']['images'][0]['filename']
def score(prefix,start,end):
    rr=[];ss=[];bb=[]
    for n in range(start,end+1):
        label=prefix+str(n)
        x=read(s/f'{label}.history.json')
        g=read(s/f'{label}.api.json')
        assert x['status']['status_str']=='success'
        orig=base/'input'/g['264']['inputs']['file']
        if '356' not in g:assert sha(orig)==sha(live(n-1,'.raw.mp4'))
        else:
            assert sha(orig)==sha(video(prefix+str(n-1),'join'))
            assert g['356']['inputs']['latent_file']==read(s/f'{prefix}{n-1}.history.json')['outputs']['355']['text'][0]
        raw=readframes(video(label,'raw'))
        def length(p):
            cap=cv.VideoCapture(str(p))
            count=int(cap.get(cv.CAP_PROP_FRAME_COUNT))
            cap.release()
            return count
        def portion(p,first):
            cap=cv.VideoCapture(str(p));cap.set(1,first)
            result=[]
            while True:
                ok,v=cap.read()
                if not ok:break
                result.append(v)
            cap.release()
            assert len(result)==length(p)-first
            return result
        cut=length(video(label,'join'))-len(raw)
        drop=length(orig)-cut
        assert 0<cut<length(orig)
        a=[None]*(cut-1)+portion(orig,cut-1)
        b=[None]*(cut-1)+portion(video(label,'join'),cut-1)
        latent=base/'output/h3_latents'/x['outputs']['355']['text'][0]
        d=latent.read_bytes()
        h=json.loads(d[8:8+int.from_bytes(d[:8],'little')])
        q=dict(label=label,source=len(a),raw=len(raw),joined=len(b),cut=cut,drop=drop,net=len(b)-len(a),
            seam_direct=mae(a[-1],raw[0]),seam_at_cut=mae(a[cut-1],raw[0]),seam_actual=mae(b[cut-1],b[cut]),
            overlap8=np.mean([mae(a[cut+j],raw[j]) for j in range(8)]),
            final8=np.mean([mae(a[cut+j],b[cut+j]) for j in range(8)]),
            seconds=x['seconds'],tokens=h['video']['shape'][2],source_hash=sha(orig),latent_hash=sha(latent),raw_hash=sha(video(label,'raw')),out_hash=sha(video(label,'join')))
        bb.append(q)
        for name,v,prior in [('raw',raw,a[cut-1]),('join',b[cut:],b[cut-1])]:
            r,w=analyze(prefix+name,n,v,prior,drop,x['seconds'])
            rr+=r;ss+=w
        print(label,'cut',cut,'net',q['net'],'true seam',q['seam_actual'],flush=True)
        del b,a,raw
    if rr:m.write(s/f'{prefix}.frames.csv',rr)
    m.write(s/f'{prefix}.summary.csv',ss);m.write(s/f'{prefix}.seams.csv',bb)
if __name__=='__main__':score(sys.argv[1],int(sys.argv[2]),int(sys.argv[3]))


