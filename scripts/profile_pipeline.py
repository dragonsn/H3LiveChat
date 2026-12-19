"""Uncached real generation throughput. Eager consumer, NOT browser playback."""
import json
import time
from pathlib import Path
import httpx
ROOT=Path(__file__).resolve().parents[1]
TEXT='''阳光照进窗前，小猫慢慢睁开眼睛。它听见风穿过树叶，发出轻轻的响声。今天又是一个充满希望的清晨。它伸了一个懒腰，决定出去走走。院子里有一朵刚刚开放的小花。花瓣上挂着露珠，像小小的星星。小猫安静地坐着，看了很久很久。原来小小的快乐，就藏在生活里。它又走到河边，遇见一只小鸭子。小鸭子说，你好，今天过得好吗？小猫笑着点头，坐在柔软的草地上。天空飘过一朵云，像一艘小小的船。它们聊起昨晚，看见的明亮星星。每一颗星星，都像一个温暖的故事。小鸭子说，我也想去看看远方。小猫说，先看看脚下盛开的小花。远方很美，眼前也有值得珍惜的事。朋友们一起笑了，风也轻轻吹过。太阳渐渐落下，天空变成了橘色。小猫慢慢回家，心里装满了温柔。'''

def main():
    c=httpx.Client(base_url='http://127.0.0.1:8870',timeout=30,trust_env=False)
    sid=c.post('/api/sessions',json={'character':'einstein','prompt':'温柔地讲故事，小幅自然动作。'}).json()['id'];base='/api/sessions/'+sid
    c.post(base+'/messages',json={'text':TEXT,'verbatim':True}).raise_for_status()
    seen=set();records=[];deadline=time.monotonic()+360;start=time.perf_counter()
    try:
        while time.monotonic()<deadline:
            s=c.get(base).json()
            errors=[e for e in s['events'] if e['event']=='error']
            if errors:raise RuntimeError(errors)
            for e in s['events']:
                if e['event']=='segment' and e['sequence'] not in seen:
                    seen.add(e['sequence']);records.append(e);c.post(base+'/played/'+str(e['sequence']),json={})
                    print(e['sequence'],round(e['render_s'],2),round(e['total_s'],2),'attempts',e['attempts'],flush=True)
            if records and s['drained']:break
            time.sleep(.1)
        else:raise TimeoutError('Pipeline profile exceeded 360s')
    finally:c.delete(base)
    duration=sum(e['duration'] for e in records)
    report={'test_kind':'eager API consumer, no browser', 'session':sid,'output_duration_s':duration,
        'elapsed_wall_s':time.perf_counter()-start,'first_segment_s':records[0]['request_latency_s'],
        'render_rtf':sum(e['render_s'] for e in records)/duration,
        'service_rtf':sum(e['total_s'] for e in records)/duration,'segments':records,'events':s['events']}
    (ROOT/'evidence/pipeline-profile.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print({k:v for k,v in report.items() if k not in ('segments','events')},flush=True)

if __name__=='__main__':main()
