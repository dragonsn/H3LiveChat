"""Export a synchronized view of the two real-time recordings. No playback time edits."""
import csv, json, subprocess, sys
from summarize_continuity import REPORT, DATA

HEADER="""[Script Info]
ScriptType: v4.00+
PlayResX: 672
PlayResY: 628
ScaledBorderAndShadow: yes
[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Label,Microsoft YaHei,17,&H00FFFFFF,&H00FFFFFF,&H00251B17,&H00251B17,0,0,0,0,100,100,0,0,1,0,0,5,0,0,0,1
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
def stamp(s):
    cs=max(0,round(s*100))
    return f'0:{cs//6000:02d}:{cs//100%60:02d}.{cs%100:02d}'

def annotate(label, title, cx, color):
    marks=json.loads((REPORT/(label+'.json')).read_bytes())['marks']
    t0=next(m['at_ms'] for m in marks if m['name']=='recording_start')
    out=[]
    def text(start,end,y,line,c='F7F4EB',size=16):
        if end-start<.01:return
        tag=r'{\pos(%d,%d)\c&H%s&\fs%d}'%(cx,y,c,size)
        out.append(f'Dialogue: 0,{stamp(start)},{stamp(end)},Label,,0,0,0,,{tag}{line}\n')
    text(0,120,22,title,color,19)
    clips=[m for m in marks if m['name']=='clip_start']
    for i,m in enumerate(clips):
        pause=m.get('motion')=='tail-breathe'
        end=(clips[i+1]['at_ms']-t0)/1000 if i+1<len(clips) else 120
        caption='尾帧过渡' if pause else '对白播放' if m.get('sequence') else '无声视频播放'
        text((m['at_ms']-t0)/1000,end,601,caption,'81A1FF' if pause else 'CCEF8D',17)
    with (REPORT/(label+'-turns.csv')).open(encoding='utf-8-sig') as f:
        for row in csv.DictReader(f):
            a=float(row['input_s'])
            b=a+float(row['first_frame_s'])
            text(a,b,50,'第'+row['turn']+'轮  '+row['command'])
            text(b,b+3.6,50,f"首帧 {row['first_frame_s'][:4]} 秒    首声 {row['first_sound_s'][:4]} 秒")
    return ''.join(out)

def run(before,after):
    ass=REPORT/'timeline.ass'
    ass.write_text(HEADER+annotate(before,'改动前',172,'8EB7FF')+annotate(after,'改动后',500,'C1F28B'),'utf8')
    inputs=[]
    for label in (before,after):
        path=DATA/label/'evidence/playback.webm'
        inputs.extend(['-i',str(path)])
        subprocess.run(['ffmpeg','-loglevel','error','-y','-i',str(path),'-c:v','libx264','-crf','15',
            '-preset','veryfast','-threads','4','-pix_fmt','yuv420p','-c:a','aac','-b:a','128k','-movflags',
            '+faststart',str(REPORT/(label+'.mp4'))],check=True)
    subprocess.run(['ffmpeg','-v','error','-y',*inputs,'-filter_complex',
       '[0:v]fps=30,pad=336:628:12:68:color=0x14212a[left];[1:v]fps=30,pad=336:628:4:68:color=0x14212a[right];'
       '[left][right]hstack=shortest=1,ass=timeline.ass[out]','-map','[out]','-map','1:a','-map','0:a',
       '-metadata:s:a:0','title=After','-metadata:s:a:1','title=Before','-c:v','libx264','-crf','15',
       '-pix_fmt','yuv420p','-threads','4','-preset','veryfast','-c:a','aac','-b:a','128k','-shortest',
       '-movflags','+faststart','compare.mp4'],cwd=REPORT,check=True)

if __name__=='__main__':run(*sys.argv[1:])
