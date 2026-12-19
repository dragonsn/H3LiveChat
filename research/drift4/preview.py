"""Side-by-side playback of the measured equal-duration tracks. No grading or tweening."""
from bench import *
import subprocess
def playback():
    src=[HERE/'comfy_lab/input/I6.mp4']
    filters=["[0:v]trim=start_frame=100:end_frame=124,setpts=PTS-STARTPTS,split=2[a0][b0]"]
    for key,prefix,skip,title in [('p2','a',5,'2 steps    /    124 - 5'),('net7','b',22,'7 steps    /    141 - 22')]:
        for j in range(1,5):
            filters.append(f'[{len(src)}:v]trim=start_frame={skip},setpts=PTS-STARTPTS[{prefix}{j}]')
            src.append(HERE/key/f'{6+j}.raw.mp4')
        chain=''.join(f'[{prefix}{i}]' for i in range(5))
        label="drawtext=fontfile='C\\:/Windows/Fonts/arialbd.ttf':fontsize=18:fontcolor=white"
        filters.append(chain+"concat=n=5:v=1:a=0,pad=320:556:0:44:color=0x15283d,"+label+f":x=14:y=14:text='{title}'[{prefix}]")
    filters.append('[a][b]hstack=inputs=2[out]')
    args=['ffmpeg','-y','-v','error','-filter_complex_threads','2']
    for f in src:args+=['-threads','1','-i',str(f)]
    out=HERE/'equal.mp4'
    subprocess.run(args+['-filter_complex',';'.join(filters),'-map','[out]','-an','-threads','3','-c:v','libx264','-crf','15','-preset','fast','-pix_fmt','yuv420p','-movflags','+faststart',str(out)],check=True)
    import cv2 as cv
    q=cv.VideoCapture(str(out))
    assert q.get(cv.CAP_PROP_FRAME_COUNT)==500 and q.get(cv.CAP_PROP_FPS)==24
    q.release()
def branches():
    import csv,cv2 as cv
    n=int(next(csv.DictReader((HERE/'sato/common.csv').open()))['until'])
    args=['ffmpeg','-y','-v','error','-filter_complex_threads','2']
    filters=[]
    for i,(name,title) in enumerate([('v','Original loader   /   no LoRA'),('fix','Turbo   /   original prompt'),('ref','Turbo   /   video reference')]):
        label=name+str(n)
        filename=read(HERE/f'sato/{label}.history.json')['outputs']['374']['images'][0]['filename']
        path=HERE/'comfy_lab/output'/filename
        cap=cv.VideoCapture(str(path))
        assert int(cap.get(7))==124+102*(n-1)
        cap.release()
        args+=['-threads','1','-i',str(path)]
        filters.append(f"[{i}:v]pad=320:556:0:44:color=0x15283d,drawtext=fontfile='C\\:/Windows/Fonts/arialbd.ttf':fontsize=17:fontcolor=white:x=14:y=14:text='{title}'[x{i}]")
    filters.append('[x0][x1][x2]hstack=inputs=3[out]')
    out=HERE/'sato/branches.mp4'
    subprocess.run(args+['-filter_complex',';'.join(filters),'-map','[out]','-an','-threads','3','-c:v','libx264','-crf','15','-preset','veryfast','-pix_fmt','yuv420p','-movflags','+faststart',str(out)],check=True)
    cap=cv.VideoCapture(str(out))
    assert int(cap.get(7))==124+102*(n-1) and cap.get(5)==24
    cap.release()
if __name__=='__main__':
    if sys.argv[1:]==['branches']:branches()
    else:playback()
