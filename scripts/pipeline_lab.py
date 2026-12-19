"""Isolated in-process scheduling tests. Never binds a port or restarts 8870."""
import asyncio,json,os,re,sys,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
def configuration():
    # Use this application's existing credential configuration, without logging
    # its value or starting/stopping any configured service.
    from app.config import load
    load()
    source=(ROOT/'scripts/start.ps1').read_text('utf-8-sig')
    for name in ('H3_LLM_URL','H3_LLM_MODEL','H3_EXTERNAL_LLM'):
        m=re.search(r"\$env:"+name+r"='([^']*)'",source)
        if m:os.environ.setdefault(name,m[1])
    if not os.getenv('H3_LLM_KEY') and os.getenv('H3_LLM_URL')=='http://192.0.2.10:8081/v1':
        line=next((x for x in source.splitlines() if x.strip().startswith('$env:H3_LLM_KEY=((')), '')
        m=re.search(r"Get-Content '([^']+)'",line)
        if m:os.environ['H3_LLM_KEY']=Path(m[1]).read_text('utf-8').strip()

INPUT='请逐字只说这三句：今天阳光很好，我们一起去公园走走，看看花朵。走过安静的小路，慢慢看看树影，听听风的声音。回家以后泡一杯热茶，坐在窗边，聊聊今天的见闻。'
async def main(label):
    configuration();out=ROOT/'evidence/pipeline'/label;out.mkdir(parents=True,exist_ok=True)
    if label=='03-api-idle':os.environ['H3_API_IDLE']='1'
    os.environ['H3_PIPELINE_TIMELINE']=str(out/'pipeline_timeline.jsonl')
    from app import server,director,timeline
    partition=None
    if label=='04-cpu-partition':
        from app import cpu_partition
        partition=cpu_partition.activate()
        (out/'cpu-affinity.json').write_text(json.dumps(partition,indent=2))
    rows=[]
    try:
        for i in range(3):
            s=server.Session('einstein','');s.new_revision(s.cid,s.prompt);s.last_user=INPUT;s.request_at=time.time();s.seed=43
            server.sessions[s.id]=s
            await server.reply(s,INPUT)
            if label!='01-concurrent-api':
                server.sessions[s.id]=s
                task=asyncio.create_task(server.worker(s));played=set();deadline=time.monotonic()+70
                while time.monotonic()<deadline:
                    for seq,event in list(s.pending.items()):
                        if seq not in played and time.time()>=event['segment_ready_at']+event['duration']:
                            await server.played(s.id,seq);played.add(seq)
                    if (not s.texts and not s.active_render and s.sequence>0) or s.pipeline_error:break
                    await asyncio.sleep(.02)
                s.closed=True;await task
                if s.background_tasks:await asyncio.gather(*s.background_tasks,return_exceptions=True)
                if s.diagnostic_tasks:await asyncio.gather(*s.diagnostic_tasks)
            row={'session':s.id,'input':INPUT,'events':s.events,'profile':s.trace.export()};rows.append(row)
            (out/'results.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2),'utf-8')
            spans=row['profile']['spans'];a=next((x for x in spans if x['stage']=='llm_http_generation'),None);b=next((x for x in spans if x['stage']=='director_parse'),None)
            overlap=max(0,min(a['end_epoch'],b['end_epoch'])-max(a['start_epoch'],b['start_epoch'])) if a and b else 0
            print(i,'reply',round(a['duration_s'],3) if a else None,'director',round(b['duration_s'],3) if b else None,'overlap',round(overlap,3),'queued',list(s.texts),flush=True)
    finally:
        await director.close();await asyncio.to_thread(timeline.flush)
        if partition:cpu_partition.restore(partition)
if __name__=='__main__':asyncio.run(main(sys.argv[1] if len(sys.argv)>1 else '01-concurrent-api'))
