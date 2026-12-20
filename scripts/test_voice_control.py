"""Unchanged control heartbeats must not erase a partially captured utterance."""
import unittest,struct,asyncio
from types import SimpleNamespace
from unittest.mock import patch,AsyncMock
import numpy as np
from fastapi import FastAPI
from fastapi.testclient import TestClient
from app import voice, idle
from app.playout import Playout

class VAD:
    def __init__(self):self.active=False;self.count=0
    def reset(self):self.count=0;self.active=False
    def feed(self,samples):
        self.active=True;self.count+=1
        return np.zeros(4800,np.float32) if self.count==3 else None

class VoiceControl(unittest.TestCase):
    def install_voice(self, app, message):
        session=SimpleNamespace(emit=lambda *a,**k:None, closed=False, sockets=set(), track=asyncio.create_task,
                                playout=Playout(), reply_task=None)
        def get_session(sid, *, activity):
            self.assertEqual(sid, 'test')
            self.assertTrue(activity)
            return session
        voice.install(app,get_session,message,SimpleNamespace)
        return session

    def test_voice_yields_rolling_idle_before_asr_and_resumes_on_ignore(self):
        app=FastAPI()
        session=self.install_voice(app,AsyncMock())
        flow=session.playout
        flow.version=5
        flow.pending=SimpleNamespace(done=lambda:False)
        flow.ready.append(('visible',0))
        asr=AsyncMock(return_value='嗯')
        with patch.object(idle,'api_idle_runner'), patch.object(idle,'interrupt') as global_yield, \
             patch.dict('os.environ',H3_MIC_ENABLED='1'),patch.object(voice,'MeetingVAD',VAD),patch.object(voice,'transcribe',asr):
            idle.install(app,lambda *a,**kw:session,None,{},asyncio.Lock(),'http://tela.test')
            client=TestClient(app)
            packet=struct.pack('<I',1)+np.zeros(1600,np.int16).tobytes()
            with client.websocket_connect('/api/sessions/test/voice') as ws:
                ws.send_json({'blocked':False,'epoch':1})
                ws.send_bytes(packet)
                while ws.receive_json().get('phase')!='capturing':pass
                asr.assert_not_awaited()
                self.assertIs(flow.preempt,flow.pending)
                self.assertEqual(list(flow.ready),[('visible',0)])
                self.assertEqual(client.post('/api/sessions/test/idle/next',json={}).status_code,204)
                ws.send_bytes(packet)
                ws.send_bytes(packet)
                while not ws.receive_json().get('ignored'):pass
                ws.send_json({'blocked':False,'epoch':1})
                ws.receive_json()
                self.assertFalse(flow.captures)
                global_yield.assert_not_called()

    def test_repeated_unblocked_messages_preserve_utterance(self):
        app=FastAPI()
        message=AsyncMock(return_value={'revision':1})
        self.install_voice(app,message)
        with patch.dict('os.environ',{'H3_MIC_ENABLED':'1'}),patch.object(voice,'MeetingVAD',VAD),patch.object(voice,'transcribe',AsyncMock(return_value='测试台词')):
            with TestClient(app).websocket_connect('/api/sessions/test/voice') as ws:
                for _ in range(3):
                    ws.send_json({'blocked':False,'epoch':1});ws.send_bytes(struct.pack('<I',1)+np.zeros(1600,np.int16).tobytes())
                messages=[]
                while not any(m.get('text')=='测试台词' for m in messages):messages.append(ws.receive_json())
                self.assertEqual(sum(m.get('phase')=='transcribing' for m in messages),1)
        self.assertEqual(message.await_count,1)

    def test_playback_and_old_epochs_are_discarded(self):
        app=FastAPI()
        message=AsyncMock(return_value={'revision':1});asr=AsyncMock(return_value='不应识别')
        self.install_voice(app,message)
        with patch.dict('os.environ',{'H3_MIC_ENABLED':'1'}),patch.object(voice,'MeetingVAD',VAD),patch.object(voice,'transcribe',asr):
            with TestClient(app).websocket_connect('/api/sessions/test/voice') as ws:
                ws.send_json({'blocked':True,'epoch':2,'reason':'playback'});ws.receive_json()
                for _ in range(10):ws.send_bytes(struct.pack('<I',2)+np.ones(1600,np.int16).tobytes())
                ws.send_json({'blocked':False,'epoch':3});ack=ws.receive_json()
                self.assertEqual(ack['discarded_blocks'],10)
                for _ in range(10):ws.send_bytes(struct.pack('<I',2)+np.ones(1600,np.int16).tobytes())
                ws.send_json({'blocked':False,'epoch':3});ack=ws.receive_json()
                self.assertEqual(ack['discarded_blocks'],20);self.assertEqual(ack['accepted_blocks'],0)
        self.assertEqual(message.await_count,0);self.assertEqual(asr.await_count,0)

    def test_playback_control_is_processed_during_asr(self):
        app=FastAPI()
        message=AsyncMock(return_value={'revision':1})
        async def slow_asr(samples):await asyncio.sleep(10);return '过期识别'
        self.install_voice(app,message)
        with patch.dict('os.environ',{'H3_MIC_ENABLED':'1'}),patch.object(voice,'MeetingVAD',VAD),patch.object(voice,'transcribe',slow_asr):
            with TestClient(app).websocket_connect('/api/sessions/test/voice') as ws:
                ws.send_json({'blocked':False,'epoch':1});ws.receive_json()
                for _ in range(3):ws.send_bytes(struct.pack('<I',1)+np.ones(1600,np.int16).tobytes())
                while ws.receive_json().get('phase')!='transcribing':pass
                ws.send_json({'blocked':True,'epoch':2,'reason':'playback'})
                self.assertEqual(ws.receive_json()['control'],'blocked')
        self.assertEqual(message.await_count,0)

if __name__=='__main__':unittest.main()
