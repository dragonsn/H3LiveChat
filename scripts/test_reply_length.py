"""Long model sentences are repaired before planning, without a video retry."""
import json,unittest
from unittest.mock import patch
from app import server,latent

LONG='偏爱钢琴低语，如月光洒在湖面，静谧又带着暖意，让心慢慢沉下来。'
SHORT='我喜欢温柔的钢琴旋律，让心慢慢安静下来。'
class Response:
 is_success=True
 def raise_for_status(self):pass
 def json(self):return {'choices':[{'message':{'content':SHORT}}]}
class Stream:
 async def __aenter__(self):return self
 async def __aexit__(self,*args):pass
 def raise_for_status(self):pass
 async def aiter_lines(self):
  yield 'data: '+json.dumps({'choices':[{'delta':{'content':LONG}}]})
  yield 'data: [DONE]'
class Client:
 calls=[]
 def __init__(self,**kwargs):pass
 async def __aenter__(self):return self
 async def __aexit__(self,*args):pass
 async def get(self,*a,**kw):return Response()
 def stream(self,*a,**kw):return Stream()
 async def post(self,*a,**kw):self.calls.append(kw['json']);return Response()
class LengthRepair(unittest.IsolatedAsyncioTestCase):
 async def test_no_empty_plan_after_overlong_model_sentence(self):
  s=server.Session('einstein','');(s.directory/'TEST_FIXTURE').write_text('Mock LLM length repair, no GPU')
  with patch.object(server.httpx,'AsyncClient',Client):await server._reply(s,'喜欢什么旋律？')
  text=s.texts[0][1];self.assertEqual(text,SHORT);self.assertTrue(latent.plan(text)['texts'])
  self.assertTrue(any(e['event']=='reply_format_repair' for e in s.events))
  self.assertFalse(any(e['event'] in ('quality_retry','error') for e in s.events))
if __name__=='__main__':unittest.main()
