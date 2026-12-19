"""CPU cross-over. Run with ComfyUI's embedded Python. No sampler."""
from pathlib import Path
import os,sys,csv
here=Path(__file__).resolve().parent
sys.path.extend([str(here),str(here.parent/'drift3')])
from common import *
sys.argv=[__file__,'--cpu','--base-directory',str(here/'comfy_lab')]
os.environ['CUDA_VISIBLE_DEVICES']=''
import comfy.options
comfy.options.enable_args_parsing()
import torch,av
torch.set_num_threads(4)
import comfy_kitchen
comfy_kitchen.int8_attention_is_available=lambda:False  # CPU-only, disable CUDA capability probe
import nodes
import author
from author.stitch_continuation import MiniMaxH3EasyStitchContinuation
from types import SimpleNamespace
def load(p):
    with av.open(str(p)) as f:
        return torch.stack([torch.from_numpy(x.to_ndarray(format='rgb24')) for x in f.decode(video=0)]).float()/255.
def video(x):
    return SimpleNamespace(get_components=lambda:SimpleNamespace(images=x,audio=None,frame_rate=24.))
def mae(a,b):return float((a-b).abs().mean()*255)
def run():
    rows=[]
    for g,expected in [('p2',5),('p4',13),('p7',22),('p12',39),('p17',56),('net7',22)]:
        a=load(live(6,'.raw.mp4'))
        for n in range(7,11):
            b=load(here/g/f'{n}.raw.mp4')
            args=(video(a),video(b),'auto',expected,20,8)
            z,_,_,cut,report=MiniMaxH3EasyStitchContinuation().stitch(*args,color_match='mean + contrast')
            direct=mae(a[-1],b[0])
            aligned=mae(a[cut-1],b[0])
            matched=mae(z[cut-1],z[cut])
            w=8
            rows.append(dict(group=g,n=n,expected=expected,actual=len(a)-cut,net=len(z)-len(a),direct=direct,
                             aligned=aligned,matched=matched,overlap=mae(a[cut:cut+w],b[:w]),
                             matched_overlap=mae(a[cut:cut+w],z[cut:cut+w]),report=report.replace('\n',' / ')))
            a=b
            print(g,n,expected,rows[-1]['actual'],*[round(m,2) for m in (direct,aligned,matched)],flush=True)
        del a,b,z
    with (here/'post.csv').open('w',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=rows[0]);writer.writeheader();writer.writerows(rows)
if __name__=='__main__':run()


