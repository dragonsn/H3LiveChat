"""CPU only. Apply the author's actual stitch to the archived live raw renders."""
from pathlib import Path
import os,sys,csv,time,json
W=Path(__file__).resolve().parent
K={int(r['n']):r['token'] for r in csv.DictReader((W.parent/'drift7/lineage.csv').open()) if r['arm']=='live'}
folder=W/'transfer'
folder.mkdir(exist_ok=True)
sys.path.insert(0,str(W/'lab/custom_nodes'))
sys.argv=[__file__,'--cpu','--base-directory',str(W/'lab')]
os.environ['CUDA_VISIBLE_DEVICES']=''
import comfy.options
comfy.options.enable_args_parsing()
import torch,av,numpy as np
torch.set_num_threads(4)
import comfy_kitchen
comfy_kitchen.int8_attention_is_available=lambda:False
import nodes
from author.stitch_continuation import MiniMaxH3EasyStitchContinuation
from author.nodes import bind_segment_media,_MediaInput
from types import SimpleNamespace
D=W.parents[1]/'releases/latent-20261214-live/runtime/h3idle/archived-cast'
def load(n,ext):
    with av.open(str(D/(K[n]+ext))) as f:
        return torch.stack([torch.from_numpy(x.to_ndarray(format='rgb24')) for x in f.decode(video=0)]).float()/255.
def video(x):
    return SimpleNamespace(get_components=lambda:SimpleNamespace(images=x,audio=None,frame_rate=24.))
def mae(a,b):return float((a-b).abs().mean()*255)
def run():
    prompt=json.loads((D/(K[2]+'.request.json')).read_bytes())['prompt']
    items=[_MediaInput(0,'video',None)]
    for tag in ('',' <Video 1>'):
        chosen,rewritten=bind_segment_media(prompt+tag,items)
        print('tag',tag,'bound',len(chosen),'unchanged',rewritten==prompt+tag)
        assert len(chosen)==int(bool(tag)) and rewritten==prompt+tag
    a=load(2,'.mp4')
    rows=[]
    for n in range(3,12):
        b=load(n,'.raw.mp4')
        t=time.perf_counter()
        z,_,_,cut,report=MiniMaxH3EasyStitchContinuation().stitch(video(a),video(b),'auto',22,20,8,color_match='mean + contrast')
        ms=(time.perf_counter()-t)*1000
        r=dict(n=n,drop=len(a)-cut,net=len(z)-len(a),align_mae=mae(a[cut-1],b[0]),match_mae=mae(z[cut-1],z[cut]),
            overlap=mae(a[cut:cut+8],b[:8]),matched_overlap=mae(a[cut:cut+8],z[cut:cut+8]),cpu_ms=ms,report=report.replace('\n',' / '))
        print(r,flush=True)
        rows.append(r)
        # Last full continuation. No further geometry/codec change.
        a=z[cut:].contiguous()
        np.save(folder/f'I{n}.npy',(a*255).round().byte().numpy()[:,:,:,::-1])
    with (W/'transfer_cuts.csv').open('w',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=rows[0]);writer.writeheader();writer.writerows(rows)
if __name__=='__main__':run()
