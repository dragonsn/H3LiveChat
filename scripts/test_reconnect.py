"""Run against a disposable release copy. No GPU, media generation or production traffic."""
import asyncio
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path.cwd().resolve()
if ROOT.parent != (Path(__file__).resolve().parents[1] / 'runtime'):
    raise SystemExit('Run from a disposable copy in runtime/<test>/')
os.environ['H3_TELA_URL'] = 'http://127.0.0.1:1'
sys.path.insert(0, str(ROOT))
from app import server, lifecycle, director, timeline, conversation

# Isolated test catalogue only. Exercise a non-default role across reconnects.
director.CATALOG['rowan'] = dict(id='rowan', name='Rowan', prompt_name='Rowan',
    prompt_identity='Rowan, a fictional astronomer', persona='A thoughtful stargazer.',
    image=None, h3_subject='character', default_language='en-GB')

def publish(s, text, reply, fields):
    s.new_revision(s.cid, s.prompt)
    s.emit('user', text=text)
    shot = director.load(s)
    s.sequence += 1
    new = director.commit(s, shot['version'], 'rowan', fields, None)
    if s.cid != 'rowan':
        s.emit('role_changed', previous=s.cid, character='rowan')
        s.cid = 'rowan'
        s.apply_language(dict(switch_language=True, target='zh', ui_language='zh', pinned=True))
    s.emit('reply_delta', text=reply)
    s.emit('segment', sequence=s.sequence, shot_version=new['version'], character=s.cid)

async def timeout_test():
    start = time.monotonic()
    first = await server.create_session(server.NewSession(prompt='Keep it short'))
    sid = first['id']
    s = server.sessions[sid]
    assert first['preset']=='einstein' and first['language']=='en'
    print('fresh',first['preset'],first['language'],'timeout',lifecycle.TIMEOUT)
    fields = dict(identity=director.cast_identity(director.CATALOG['rowan']),hat='green hat',active_action='Remain silent.',active_action_silent=True)
    publish(s,'请切换成原创角色罗文','你好',{})
    publish(s,'记住蓝苹果','蓝苹果。',{})
    publish(s,'戴绿帽，保持沉默','',fields)
    print('fixture published: rowan, zh, 3 turns, green hat, silent')
    watch = asyncio.create_task(lifecycle.watch(server.sessions, server.close_session))
    try:
        while sid in server.sessions:
            await asyncio.sleep(.2)
            assert time.monotonic()-start < lifecycle.TIMEOUT+15
        elapsed = time.monotonic()-start
        assert elapsed >= lifecycle.TIMEOUT and (s.directory/'closed').exists()
        print('watchdog closed at %.2f s' % elapsed)
        try:
            await server.snapshot(sid)
        except server.HTTPException as e:
            assert e.status_code==410
        else:
            raise AssertionError('poll reawakened closed session')
        info = await server.resume_session(sid)
        reopened = server.sessions[sid]
        assert reopened is not s and info['id']==sid and info['preset']=='rowan'
        assert info['fields']==fields and info['language']==info['ui_language']=='zh'
        assert reopened.preference=='zh' and reopened.history_version==3
        assert reopened.sequence==3 and reopened.prompt=='Keep it short'
        assert info['cursor']==len(reopened.events) and not reopened.pending
        assert (await server.close(sid,first['attachment']))['superseded']
        async def capture(messages,*args,**kwargs):
            ctx=json.loads(messages[1]['content'])
            assert ctx['recent'][0]['content']=='记住蓝苹果' and ctx['current']==fields
            assert ctx['current_role']=='rowan'
            print('verified next director input:',json.dumps(ctx['recent'],ensure_ascii=False))
            raise asyncio.CancelledError
        conversation.call=capture
        try:
            await conversation.prepare(reopened,'刚才说了什么',server.LLM,reopened.trace)
        except asyncio.CancelledError:
            pass
        else:
            raise AssertionError('director context was not checked')
        print('PASS same ID, rowan, zh, shot, action, silence, prompt, sequence, cursor, stale close ignored')
        await server.close(sid)
    finally:
        watch.cancel()
        await asyncio.gather(watch,return_exceptions=True)
        timeline.flush()

if __name__=='__main__':
    asyncio.run(timeout_test())
