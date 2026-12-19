import asyncio,unittest
from types import SimpleNamespace
from app import server
from fastapi.testclient import TestClient

class EarlyMedia(unittest.IsolatedAsyncioTestCase):
 async def test_waits_for_publication_not_file_creation_and_supports_range(self):
  s=server.Session('einstein','');server.sessions[s.id]=s
  (s.directory/'TEST_FIXTURE').write_text('HTTP publication invariant test; no GPU')
  f=s.directory/'0001.mp4';f.write_bytes(b'partial')
  async def connected():return False
  task=asyncio.create_task(server.early_segment(s.id,1,0,SimpleNamespace(is_disconnected=connected)))
  await asyncio.sleep(.04);self.assertFalse(task.done())
  f.write_bytes(b'0123456789');s.emit('segment',sequence=1,revision=0)
  response=await asyncio.wait_for(task,1);self.assertEqual(response.path,f)
  client=TestClient(server.app)
  r=await asyncio.to_thread(client.get,f'/api/sessions/{s.id}/segments/1.mp4?revision=0',headers={'Range':'bytes=2-4'})
  self.assertEqual(r.status_code,206);self.assertEqual(r.content,b'234');client.close();s.closed=True

if __name__=='__main__':unittest.main()
