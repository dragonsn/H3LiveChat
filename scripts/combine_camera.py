"""Combine unaltered H3 shots, placing the input label outside each frame."""
import json, subprocess,sys
from pathlib import Path
root=Path(sys.argv[1])
rows=json.loads((root/'live.json').read_bytes())[1:]
assert len(rows)==6
cmd=['ffmpeg','-y','-v','error']
filters=[]
for i,row in enumerate(rows):
    cmd+=['-i',str(root/f'shot-{i+1}.mp4')]
    text=row['input']
    filters.append(f"[{i}:v]pad=320:560:0:48:color=0x10232A,drawtext=fontfile='C\\:/Windows/Fonts/msyhbd.ttc':text='{text}':fontcolor=white:fontsize=21:x=(w-tw)/2:y=(48-th)/2,setpts=PTS-STARTPTS[v{i}]")
    filters.append(f"[{i}:a]apad,atrim=duration={row['duration']:.6f},asetpts=PTS-STARTPTS[a{i}]")
filters.append(''.join(f'[v{i}][a{i}]' for i in range(len(rows)))+'concat=n=6:v=1:a=1[v][a]')
cmd+=['-filter_complex',';'.join(filters),'-map','[v]','-map','[a]','-c:v','libx264','-crf','16','-preset','veryfast','-c:a','aac','-b:a','128k','-movflags','+faststart',str(root/'camera.mp4')]
subprocess.run(cmd,check=True)
