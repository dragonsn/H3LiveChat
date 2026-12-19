from tables import *
import json,sys,re
t=(D/'report.in').read_text('utf8')
def fill(k,v):
    global t
    t=t.replace('{{'+k+'}}',v.strip())
def block(path):
    f=D/(path+'.mdpart')
    if f.exists():fill(path,f.read_text('utf8'))
for k in ['summary','budget','visual','footer','encnote','graphnote']:block(k)
fill('gap',f"{max(max(r['pdh_gap_ms'],r['max_sample_interval_ms']) for r in raw):.1f}")
fill('cold',cold_table());fill('graphs',graph_table());fill('text',text_table())
labels.update(vconfirm=('vk10 独立复测','眼线可辨'),vkref=('kref + 解码 int4','参看细节图'),vk10=('k10 + 解码 int4','参看细节图'),vcheck=('vkref 独立复测','参看细节图'),vstack0=('stack0 + 解码 int4','参看细节图'),skip=('tea 阈值 1.4','需复核嘴型'),tail=('tea 阈值 0.90','需复核嘴型'),extrap=('taylor 阈值 1.4','需复核嘴型'),skfast=('k10 + tea 1.4','检查相邻帧'),sktail=('k10 + tea 0.90','检查相邻帧'))
for key,note in dict(end='重启后姿态变化',k40='眼线清楚，表情变化',all10='头部角度改变',tea='眼线、衣领可辨',taylor='眼线、衣领可辨',rotate='换图，姿态变化',rotatefp='与换图对照近似').items():
    labels[key]=(labels[key][0],note)
details=D/'details.json'
if details.exists():
    for key,note in sm.load(details).items():labels[key]=(labels[key][0],note)
main='base again end spark low k10 k40 w0 all10 auto graph reuse tea taylor ref uncached bf fp nofp rotate rotatefp dec4'
for n in [3,4]:fill('main'+str(n),main_table(n,main))
fill('combos','\n\n'.join('### '+str(n)+' 步\n\n'+main_table(n,'gcheck kref stack stack0 vk10 vconfirm vkref vcheck vstack0 skip tail extrap skfast sktail') for n in (3,4)))
if '--final' in sys.argv:
    assert not any(x in t for x in ['{{','待验','字幕候选','TODO','```\n```'])
    assert len(raw)==len(quality)
    for path,anchor in re.findall(r'\]\(([^)#]+)(#[^)]+)?\)',t):
        f=D.parent/path
        assert f.exists(),path
        if anchor.startswith('#L'):
            num=int(anchor[2:])
            assert len(f.read_bytes().splitlines())>=num,(path,num)
(D.parent/'LATENCY.md').write_text(t,'utf8')
print(len(t),len(raw),len(quality))

