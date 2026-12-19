"""Unchanged control heartbeats must not erase a partially captured utterance."""
import unittest,struct,asyncio
from types import SimpleNamespace
from unittest.mock import patch,AsyncMock
import numpy as np
from fastapi import FastAPI
from fastapi.testclient import TestClient
from app import voice

class VAD:
    def __init__(self):self.active=False;self.count=0
    def reset(self):self.count=0;self.active=False
    def feed(self,samples):
        self.active=True;self.count+=1
        return np.zeros(4800,np.float32) if self.count==3 else None

class VoiceControl(unittest.TestCase):
    def install_voice(self, app, message):
        session=SimpleNamespace(emit=lambda *a,**k:None, closed=False, sockets=set(), track=asyncio.create_task)
        def get_session(sid, *, activity):
            self.assertEqual(sid, 'test')
            self.assertTrue(activity)
            return session
        voice.install(app,get_session,message,SimpleNamespace)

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
