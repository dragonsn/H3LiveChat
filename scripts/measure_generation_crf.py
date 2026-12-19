"""Compare the same 100-frame publication against lossless x264 with identical trimming."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
SRC = Path(os.environ.get('H3_TEST_RELEASE', ROOT/'releases/latent-20261214-live'))
OUT = ROOT/'docs/generation-options'
sys.path.insert(0, str(SRC))
os.environ['H3_SUBTITLE_REPAIR']='0'
from app import media


def inspect(path):
    args=['ffprobe','-v','error','-select_streams','v:0','-show_entries',
          'stream=duration,bit_rate,nb_frames,profile,width,height','-of','json',str(path)]
    info=json.loads(subprocess.check_output(args))['streams'][0]
    sei=re.search(rb'\b(crf|qp)=([\d.]+)',path.read_bytes())
    return dict(info,bytes=path.stat().st_size,x264=sei[0].decode() if sei else None)


def measure():
    data=json.loads((OUT/'gpu.json').read_bytes())
    segments={}
    for row in data:
        segments[row['path']]={k:inspect(ROOT/row[k]) for k in ('raw','final')}
        for item in segments[row['path']].values():
            assert item['x264']==f"crf={row['published_crf']}.0",item
    src=ROOT/data[0]['raw']
    comparison={}
    with tempfile.TemporaryDirectory() as tmp:
        ref=Path(tmp)/'0.mp4'
        for crf in (0,27,23,20,51):
            dst=Path(tmp)/f'{crf}.mp4'
            published=media.publish_video(src,dst,100,crf=crf)
            assert published['crf']==crf
            info=inspect(dst)
            assert info['nb_frames']=='100'
            if crf:
                for metric,pattern in [('ssim',r'All:([.\d]+)'),('psnr',r'average:([.\d]+)')]:
                    proc=subprocess.run(['ffmpeg','-hide_banner','-i',str(dst),'-i',str(ref),
                        '-lavfi',metric,'-f','null','-'],capture_output=True,check=True)
                    info[metric]=float(re.findall(pattern,proc.stderr.decode(errors='replace'))[-1])
            comparison[crf]=info
            print(crf,info)
    (OUT/'quality.json').write_text(json.dumps(dict(same_source=data[0]['raw'],comparison=comparison,
                                       segments=segments),indent=2),'utf8')

if __name__=='__main__':
    measure()
