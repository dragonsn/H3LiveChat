"""Keep the two complete browser captures; split-screen displays the shared time range."""
from pathlib import Path
import json, subprocess as sp, sys
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'docs/stutter-buffer'
LAB=ROOT/'qa-records/stutter'

def stamp(seconds):
    n=round(seconds*100)
    return f'0:{n//6000:02}:{n//100%60:02}.{n%100:02}'

def label(start,end,x,y,text,style='Body'):
    return f'Dialogue: 0,{stamp(start)},{stamp(end)},{style},,0,0,0,,{{\\pos({x},{y})}}{text}\n'

def encode(name,x,headline):
    run=LAB/name
    meta=json.loads((run/'browser.json').read_bytes())
    vid=run/'evidence/playback.webm'
    target=OUT/(name+'.mp4')
    sp.run(['ffmpeg','-nostdin','-y','-v','error','-i',str(vid),'-c:v','libx264','-preset','fast','-crf','15','-pix_fmt','yuv420p',
       # Chrome's suspended Web Audio graph leaves sparse Opus timestamps
       # during silent idles. Preserve those gaps as silence on the MP4 clock.
       '-fps_mode','vfr','-af','aresample=async=1:first_pts=0,apad','-shortest','-c:a','aac','-b:a','128k','-movflags','+faststart',str(target)],check=True)
    marks=meta['marks']
    start=next(m['at_ms'] for m in marks if m['name']=='recording_start')
    end=json.loads((run/'evidence/playback.json').read_bytes())['duration_s']
    text=label(0,end,x,31,headline,'Title')
    inputs=[m['at_ms'] for m in marks if m['name']=='input_submit']
    for i,t in enumerate(inputs):
        frame=next(m['at_ms'] for m in marks if m['name']=='first_frame' and m.get('sequence')==i+1)
        sound=next((m['at_ms'] for m in marks if m['name']=='first_sound' and m.get('sequence')==i+1),None)
        a=(t-start)/1000;b=(frame-start)/1000
        z=(inputs[i+1]-start)/1000 if i+1<len(inputs) else end
        text+=label(a,b,x,594,f'第 {i+1} 轮   已提交，等待回应')
        soundtext=f'{(sound-t)/1000:.2f} s' if sound else '未检出'
        text+=label(b,z,x,594,f'第 {i+1} 轮   首帧 {b-a:.2f} s    首声 {soundtext}')
    state=None
    for now,key,kind,ms,dropped,held in meta['samples']:
        t=(now-start)/1000
        if t<0 or t>end:continue
        reusing=any(m['name']=='replay_end' and m['at_ms']-m['ms']<=now<=m['at_ms'] for m in marks)
        desc='尾帧占位' if held else '对白' if kind=='speech' else '待机复用' if reusing else '待机'
        if desc!=state:
            if state:text+=label(begin,t,x,624,state,'Status')
            state=desc;begin=t
    if state:text+=label(begin,end,x,624,state,'Status')
    return text,target

def compare(a,b):
    atext,first=encode(a,176,'改前   /   idle2')
    btext,second=encode(b,528,'改后   /   连续播放')
    ass=OUT/'labels.ass'
    ass.write_text("""[Script Info]
ScriptType: v4.00+
PlayResX: 704
PlayResY: 650
[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Title,Microsoft YaHei,23,&H00FBFAF6,&H00FFFFFF,&H00000000,&H00000000,-1,0,0,0,100,100,0,0,1,0,0,5,0,0,0,1
Style: Body,Microsoft YaHei,18,&H00FBFAF6,&H00FFFFFF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,0,0,5,0,0,0,1
Style: Status,Microsoft YaHei,17,&H00B9E888,&H00FFFFFF,&H00000000,&H00000000,-1,0,0,0,100,100,0,0,1,0,0,5,0,0,0,1
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""+atext+btext,'utf8')
    graph=';'.join([f'[{i}:v]fps=30,pad=352:650:16:60:color=0x132327[p{i}]' for i in (0,1)]+
       ['[p0][p1]hstack=shortest=1,ass=labels.ass[out]'])
    sp.run(['ffmpeg','-nostdin','-y','-v','error','-i',str(first),'-i',str(second),'-filter_complex',graph,
        '-map','[out]','-map','1:a','-map','0:a','-metadata:s:a:0','title=改后','-metadata:s:a:1','title=改前',
        '-c:v','libx264','-crf','16','-preset','fast','-pix_fmt','yuv420p','-c:a','copy','-shortest','-movflags','+faststart','comparison.mp4'],
        check=True,cwd=OUT)
if __name__=='__main__':compare(*sys.argv[1:3])
