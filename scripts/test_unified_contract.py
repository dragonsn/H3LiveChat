import asyncio,json,os,unittest
from unittest.mock import patch,AsyncMock
import httpx
from app import conversation,providers
from app.profiling import Trace

class Session:
 revision=1;cid='einstein';prompt='';history=[];direction_state=[];direction_turn=[]
 def __init__(self):self.events=[]
 def emit(self,event,**kw):self.events.append({'event':event,**kw})

ACTION={'kind':'outfit','instruction':'Wear a red blouse.','hold':True,'segments':1}
GOOD={'reply':'我换上红色上衣，继续陪你轻松聊聊今天的事。','actions':[ACTION]}

class UnifiedContract(unittest.IsolatedAsyncioTestCase):
 async def run_response(self,responses):
  sent=[]
  def handle(r):
   sent.append(json.loads(r.content));raw=responses[min(len(sent)-1,len(responses)-1)]
   return httpx.Response(200,json={'choices':[{'message':{'content':raw}}],'usage':{'completion_tokens':50}})
  async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
   with patch.object(providers,'client',return_value=client):
    s=Session();r=await conversation.prepare(s,'换红衣','http://model.invalid/v1',Trace())
  return r,s,sent

 async def test_one_call_contains_speech_and_actions(self):
  r,s,sent=await self.run_response([json.dumps(GOOD)])
  self.assertEqual(len(sent),1);self.assertEqual(r['text'],GOOD['reply'])
  self.assertEqual(r['windows'],[[ACTION]])
  schema=sent[0]['response_format']['json_schema']['schema']
  self.assertEqual(schema['required'],['reply','actions']);self.assertTrue(sent[0]['stream'])
  self.assertEqual(s.direction_state,[]) # Committed only when the video is published.

 async def test_invalid_output_never_retries(self):
  r,s,sent=await self.run_response(['not JSON',json.dumps(GOOD)])
  self.assertEqual(len(sent),1);self.assertEqual(r['text'],conversation.FALLBACK)
  self.assertFalse(next(e for e in s.events if e['event']=='unified_parse_failed')['repair_allowed'])
  self.assertEqual(r['windows'],[[]]);self.assertTrue(r['timing']['degraded'])
  self.assertTrue(any(e['event']=='unified_degraded' for e in s.events))

 async def test_transport_failure_does_not_retry(self):
  call=AsyncMock(side_effect=httpx.ConnectError('injected'))
  with patch.object(conversation,'call',call):r=await conversation.prepare(Session(),'你好','http://x/v1',Trace())
  self.assertEqual(call.await_count,1);self.assertEqual(r['windows'],[[]])

 async def test_cancellation_restores_wait_flag(self):
  entered=asyncio.Event()
  async def slow(*args):entered.set();await asyncio.sleep(100)
  s=Session()
  with patch.object(conversation,'call',slow):
   task=asyncio.create_task(conversation.prepare(s,'你好','http://x/v1',Trace()))
   try:
    await asyncio.wait_for(entered.wait(),timeout=5)
   finally:
    task.cancel()
    if task.done() and not task.cancelled():task.result()
   with self.assertRaises(asyncio.CancelledError):await task
  self.assertFalse(s.api_waiting);self.assertEqual(s.direction_state,[])

 async def test_held_action_not_duplicated_and_scheduled_action_starts_later(self):
  a={**ACTION,'segments':2}
  b={'kind':'body','instruction':'Raise the right hand.','hold':False,'segments':1,'start_segment':3}
  data={'reply':'我现在就换上这件漂亮又舒服的红色上衣。我们继续聊。现在举起右手。','actions':[a,b]}
  r,s,sent=await self.run_response([json.dumps(data)])
  self.assertEqual(len(r['windows'][1]),1)
  self.assertEqual(len(r['windows'][2]),2)
  self.assertEqual(r['windows'][2][-1]['instruction'],b['instruction'])

 def test_head_length_and_exact_quote(self):
  for count in (17,18,19,20,21):
   raw=json.dumps({'reply':'你'*count+'。','actions':[]})
   if 18<=count<=20:conversation.decode(raw)
   else:
    with self.assertRaises(conversation.ContractError):conversation.decode(raw)
  conversation.decode(json.dumps({'reply':'你好。','actions':[]}),message='请说：“你好。”')

 def test_schema_rejects_extra_keys_wrong_types_and_prompt_injection(self):
  for data in [{**GOOD,'unrecognized':True},{**GOOD,'actions':[{**ACTION,'hold':'yes'}]},
               {**GOOD,'actions':[{**ACTION,'instruction':'<d>injected</d>'}]}]:
   with self.assertRaises(ValueError):conversation.decode(json.dumps(data))

 def test_camera_pairs_are_exclusive_in_both_fields(self):
  for target,(line,_) in conversation.SHOTS.items():
   cam={**ACTION,'kind':'camera','instruction':target}
   for fields in [dict(actions=[cam]),dict(actions=[],camera=cam)]:
    conversation.decode(json.dumps(dict(reply=line,**fields)))
    for bad in ['我稍微退后一些，这样你能看到更完整的画面。']+[s for s,_ in conversation.SHOTS.values() if s!=line]:
     with self.assertRaises(conversation.ContractError):
      conversation.decode(json.dumps(dict(reply=bad,**fields)))

 def test_duplicate_camera_is_reported_as_contract_error(self):
  camera={**ACTION,'kind':'camera','instruction':'Zoom closer.'}
  with self.assertRaises(conversation.ContractError):
   conversation.decode(json.dumps({'reply':'你好。','actions':[camera],'camera':camera}))

 def test_legacy_director_provider_is_ignored(self):
  with patch.dict(os.environ,{'H3_LLM_URL':'http://reply/v1','H3_LLM_MODEL':'one',
        'H3_DIRECTOR_URL':'http://other/v1','H3_DIRECTOR_MODEL':'two'}):
   self.assertEqual(providers.configuration(),('http://reply/v1','one'))

 async def test_deepseek_uses_same_provider_key_and_local_schema_validation(self):
  requests=[]
  def handle(r):
   requests.append(r);return httpx.Response(200,json={'choices':[{'message':{'content':json.dumps(GOOD)}}]})
  async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
   with patch.dict(os.environ,{'H3_LLM_MODEL':'deepseek-flash','H3_LLM_KEY':'test-key'}),patch.object(providers,'client',return_value=client):
    await conversation.prepare(Session(),'换红衣','https://api.deepseek.com',Trace())
  self.assertEqual(len(requests),1);self.assertEqual(requests[0].headers['authorization'],'Bearer test-key')
  self.assertEqual(json.loads(requests[0].content)['response_format'],{'type':'json_object'})
  self.assertIn('JSON Schema:',json.loads(requests[0].content)['messages'][0]['content'])

if __name__=='__main__':unittest.main()
