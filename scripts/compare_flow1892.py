"""Side-by-side playback with external labels, in real time, sound from right."""
import sys,subprocess,json,csv
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
DOC=ROOT/'docs/stutter-flow'
def read(path):
    return list(csv.DictReader(path.open(encoding='utf-8-sig')))

def title(s,x,y,size,color='f5f9ff',start=0,stop=1000):
    return (r"drawtext=fontfile='C\:/Windows/Fonts/msyh.ttc':text='"+s+
            f"':fontsize={size}:fontcolor=0x{color}:x={x}:y={y}:enable='between(t,{start},{stop})'")

def compare(left,right,name):
    labels=(left,right)
    summaries=[json.loads((DOC/label/'summary.json').read_bytes()) for label in labels]
    duration=max(d['seconds'] for d in summaries)
    args=['ffmpeg','-nostdin','-v','error','-n']
    graph=[]
    for n,(label,info) in enumerate(zip(labels,summaries)):
        folder=DOC/label
        args.extend(['-i',str(ROOT/'qa-records/flow1892'/label/'evidence/playback.webm')])
        filters=[f'fps=30,tpad=stop_mode=add:stop_duration={duration+1}:color=0x101923',
                 f'trim=end={duration},pad=350:650:15:68:color=0x101923',
                 title('修复前' if n==0 else '修复后    ·    右侧音频',16,12,19,'fdc69b' if not n else '75e4ca'),
                 title(f"{info['build']}     {info['seconds']:.2f} s",16,40,14,'b0c1d4')]
        for r in read(folder/'turns.csv'):
            start=float(r['submit_ms'])/1000
            end=start+float(r['frame_ms'])/1000
            filters.append(title(f"第 {r['revision']} 句    等待回复",17,592,16,'e4edff',start,end-.002))
            filters.append(title(f"第 {r['revision']} 句    回复首帧 {end-start:.2f} 秒",17,592,16,'75e4ca',end,end+1.7))
        for r in read(folder/'holds.csv'):
            if float(r['span_ms'])>=100:
                filters.append(title('画面停播',17,619,16,'ff907f',float(r['start_ms'])/1000,float(r['end_ms'])/1000))
        filters.append(title('本侧录制结束',100,309,18,'b0c1d4',info['seconds']))
        graph.append(f'[{n}:v]'+','.join(filters)+f'[v{n}]')
    graph.append('[v0][v1]hstack=inputs=2:shortest=1[v]')
    subprocess.run([*args,'-filter_complex_threads','2','-filter_complex',';'.join(graph),
        '-map','[v]','-map','1:a','-c:v','libx264','-preset','fast','-crf','13','-pix_fmt','yuv420p',
        '-threads','4','-c:a','aac','-b:a','160k','-movflags','+faststart',str(DOC/(name+'.mp4'))],check=True)
if __name__=='__main__':compare(*sys.argv[1:])

