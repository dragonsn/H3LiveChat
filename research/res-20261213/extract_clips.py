"""Extract unscaled frames and copy original private responses, without transcoding."""
import hashlib
import json
import shutil
import sys
import av
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

FRAMES=(0,53,106)
BG='#101923'
FG='#eff4fb'
ACC='#75e0ca'
def font(n):
    return ImageFont.truetype('C:/Windows/Fonts/seguisb.ttf',n)
def digest(src):
    return hashlib.sha256(src.read_bytes()).hexdigest()
def extract(src):
    with av.open(str(src)) as f:
        v=f.streams.video[0]
        assert v.average_rate==24 and f.streams.audio
        out=[]
        for n,frame in enumerate(f.decode(v)):
            if n in FRAMES:
                assert abs(float(frame.time)-n/24)<0.001
                out.append(frame.to_image())
        assert n==106 and len(out)==3
    return out
def main(base):
    folder=base.parent/'clips'
    folder.mkdir(exist_ok=True)
    rows=json.loads((base/'rows.json').read_text('utf8'))
    plan=json.loads((base/'plan.json').read_text('utf8'))
    assert plan['arm']=='euler4'
    cols={}
    manifest=[]
    for row in rows:
        if row['trial']!=1: continue
        size=row['size']
        src=base/size/'01-change.mp4'
        dst=folder/(size+'.attempt0.h3.mp4')
        shutil.copyfile(src,dst)
        assert digest(dst)==digest(src)
        imgs=extract(dst)
        w,h=imgs[0].size
        assert f'{w}x{h}'==size and row['seed']==20261214
        cols[size]=imgs
        strip=Image.new('RGB',(3*w+48,h+84),BG)
        d=ImageDraw.Draw(strip)
        d.text((12,6),size.replace('x',' × ')+'    /    Euler 4    /    seed 20261214',font=font(21),fill=FG)
        for j,img in enumerate(imgs):
            x=12+j*(w+12)
            strip.paste(img,(x,44))
            d.text((x,h+48),f'#{FRAMES[j]:03}     {FRAMES[j]/24:.3f} s',font=font(18),fill=ACC)
        strip.save(folder/(size+'.png'))
        manifest.append(dict(file=dst.name,sha256=digest(dst),source=src.relative_to(base.parent).as_posix(),
                             frames=FRAMES,seed=row['seed'],size=size))
    (folder/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
    if len(cols)==4:
        board=Image.new('RGB',(112+sum(col[0].width+16 for col in cols.values()),116+3*656),BG)
        d=ImageDraw.Draw(board)
        d.text((20,8),'H3    /    Euler 4     •     24 fps     •     seed 20261214     •     1:1',font=font(26),fill=FG)
        x=112
        for size,imgs in cols.items():
            w,h=imgs[0].size
            d.text((x,58),size.replace('x',' × '),font=font(25),fill=ACC)
            for j,img in enumerate(imgs):
                y=104+j*656
                board.paste(img,(x,y+(640-h)//2))
                if x==112:
                    d.text((16,y+287),f'#{FRAMES[j]:03}',font=font(24),fill=FG)
                    d.text((16,y+324),f'{FRAMES[j]/24:.3f} s',font=font(19),fill=ACC)
            x+=w+16
        board.save(folder/'compare.png')
if __name__=='__main__':
    main(Path(sys.argv[1]).resolve())
