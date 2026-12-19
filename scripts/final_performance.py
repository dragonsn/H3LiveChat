import httpx,time,json,csv,sys
from pathlib import Path
tag=sys.argv[1] if len(sys.argv)>1 else 'final-performance'
E=Path('evidence/reply-contract');c=httpx.Client(base_url='http://127.0.0.1:8870',trust_env=False,timeout=30);rows=[]
for i,prompt in enumerate(['温柔认真，像朋友一样回答。','表情平静自然，说话时轻轻微笑。','目光亲切，语气轻松一点。']):
 sid=c.post('/api/sessions',json={'character':'einstein','prompt':prompt+('自然地和面前的朋友聊天。' if tag!='final-performance' else '')}).json()['id'];base='/api/sessions/'+sid;t=time.perf_counter();c.post(base+'/messages',json={'text':(['今天心情真不错。','窗外的小鸟在唱歌。','很开心又见到你。'][i] if tag=='new-dialogue' else '你好，今天过得怎么样。'),'verbatim':True,'seed':43}).raise_for_status()
 try:
  while time.perf_counter()-t<90:
   s=c.get(base).json();errors=[e for e in s['events'] if e['event']=='error'];assert not errors,errors
   segments=[e for e in s['events'] if e['event']=='segment']
   if segments:break
   time.sleep(.03)
  else:raise TimeoutError(s)
  e=segments[0];assert e['frames']==124,e['frames'];rows.append({'trial':i,'session':sid,'request_to_ready_s':time.perf_counter()-t,'segment':e});(E/(tag+'.json')).write_text(json.dumps(rows,ensure_ascii=False,indent=2),encoding='utf-8');print(i,round(rows[-1]['request_to_ready_s'],3),round(e['total_s'],3),e['tela'],e['vram_free_mb'],repr(e['degraded_reason']),flush=True)
 finally:c.delete(base)
