"""Offline language routing, transcript, session isolation and control tests."""
import asyncio
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, os.getenv('H3_TEST_RELEASE', str(ROOT/'releases/latent-20261214-live')))
from app import conversation, dialogue, language, latent, server, voice


def plan(reply, **kw):
    shot = dict(vocal='speech', reply=reply, action_mode='keep', action_name='', action='', camera='',
                changes=[], reset=False, conflicts_active=False)
    return json.dumps(dict(shots=[shot | kw]))


def decision(code, **options):
    return dict(switch_language=True, target=code, ui_language=language.LOCALES[code],
                pinned=True, switch_only=False) | options


def response(code, reply, **options):
    return json.dumps(dict(json.loads(plan(reply)),role=dict(target='keep',use_default_language=False),language=decision(code,**options),
                           requested_seconds=0), ensure_ascii=False)


class Commands(unittest.TestCase):
    def test_schema(self):
        for schema in [conversation.SCHEMA, conversation.timed_schema(dialogue.timing_hint('10秒間'))]:
            self.assertIn('language',schema['required'])
            contract=schema['properties']['language']
            self.assertEqual(set(contract['required']),set(decision('ja')))
            self.assertEqual(set(contract['properties']['target']['enum']),set(language.TAGS))
        for message in ('日本語で話して','こんにちは','你开始说四川话','用四川话说','说日语','再生停止',
                        '通話を終了して','手を振って','继续','接到说','换角色','繼續講','한국어로 말해 주세요'):
            self.assertTrue(voice.meaningful(message),message)

    def test_english_greeting_and_filter(self):
        self.assertTrue(voice.meaningful('Hello!',code='en'))
        self.assertFalse(voice.meaningful('uh...',code='en'))
        self.assertFalse(voice.meaningful('嗯'))
        self.assertTrue(voice.meaningful('要得噻'))

    def test_controls(self):
        for intent, examples in {
            'hangup':['挂断','请结束通话','hang up','end the call please','電話を切って','通話を終了して',
                      '通話終了','收線','통화 종료'],
            'stop':['停止','停到起','stop moving','stop','止まって','ストップ','停低','멈춰'],
            'playback':['停止朗读','stop playback','再生停止','読み上げを止めてください','재생 중지'],
        }.items():
            for text in examples:
                self.assertEqual(language.intent(text),intent,text)
        for text in ("don't hang up", "say hang up", '不要挂断','挂断了','挂断了吗', '请逐字说“挂断”', 'stop sign', 'hang up the coat', '電話を切らないで','「通話終了」と言って', '請勿收線', '続けて', 'wave once'):
            self.assertIsNone(language.intent(text),text)


class Prompts(unittest.TestCase):
    def test_english_continuations(self):
        lines = ["I love the stars above this green meadow.", "I'm flying home to light the sky."]
        parts = conversation.decode(plan(lines),{},code='en')
        self.assertEqual(language.join(p['text'] for p in parts),' '.join(lines))
        for p in parts:
            self.assertLessEqual(p['estimated_s'], dialogue.LIMIT)
            req = latent.request([p['text']],None,directions=[p['shot']])
            self.assertIn('speaks in English: <d>[English] ',req['prompt'])
            self.assertNotIn('Chinese',req['prompt'])
            self.assertNotIn('language',p['shot']['fields'])
            self.assertRaises(ValueError,latent.validate,req,[p['text']],['zh'])
        self.assertEqual(dialogue.timing_hint('a 10-second story','en')['total_windows'],2)

    def test_all_profiles(self):
        for code,cue in language.SPOKEN.items():
            part,=conversation.decode(response(code,'Hello.'),{})
            req=latent.request([part['text']],None,directions=[part['shot']])
            self.assertIn('<d>['+language.TAGS[code]+']',req['prompt'])
            self.assertIn(cue if code!='zh' else 'Chinese',req['prompt'])
            self.assertNotIn('language',part['shot']['fields'])

    def test_japanese_timing(self):
        lines=['夜空を見上げると、星が光った。','そっと羽を広げて、空へ飛んだ。']
        data=json.loads(response('ja',dict(s01=lines[0],s02=lines[1])))
        data['requested_seconds']=10
        parts=conversation.decode(data,{})
        self.assertEqual([p['text'] for p in parts],lines)
        for part in parts:
            req=latent.request([part['text']],None,directions=[part['shot']])
            self.assertIn('Tokyo accent',req['prompt'])
            self.assertIn('<d>[Japanese]',req['prompt'])
            self.assertNotIn('Mandarin',req['prompt'])
            self.assertRaises(ValueError,latent.validate,req,[part['text']],['en'])

    def test_sentence_and_kana_boundaries(self):
        lines=['夜空に小さな星がひとつ、ぽつんと光っていました。','迷子の星は仲間を見つけ、みんなで優しく瞬きました。']
        self.assertEqual(dialogue.split(''.join(lines),2,code='ja'),lines)
        lines[1]='迷子の星は、みんなの願いを集めて、やさしく輝いたのです。'
        self.assertEqual(dialogue.split(''.join(lines),2,code='ja'),lines)
        text='ちょっと待って、きょうのコーヒーはあったかいね。'*5
        parts=dialogue.split(text,code='ja')
        self.assertEqual(''.join(parts),text)
        for part in parts:
            self.assertNotIn(part[0],dialogue.SMALL_KANA+'ーっッ')
            self.assertNotIn(part[-1],'っッ')
            self.assertLessEqual(dialogue.estimate(part,code='ja'),dialogue.LIMIT)
        for message in ('10秒間の物語','ten-second story','十秒的故事','10초 동안'):
            self.assertEqual(dialogue.timing_hint(message)['total_windows'],2)

    def test_sichuan(self):
        parts = conversation.decode(plan('要得噻，我来跟你摆龙门阵。'*4),{},code='sc')
        self.assertGreater(len(parts),1)
        for part in parts:
            req=latent.request([part['text']],None,directions=[part['shot']])
            self.assertIn('Chengdu accent',req['prompt'])
            self.assertIn('<d>[Chinese]',req['prompt'])
            self.assertNotIn('Mandarin',req['prompt'])

    def test_singing(self):
        for code,word,marker in [('en','Fly with me.','English'),('sc','安逸得很。','Chengdu accent')]:
            part,=conversation.decode(plan(word,vocal='aria'),{},code=code)
            req=latent.request([word],None,directions=[part['shot']])
            self.assertIn(marker,req['prompt'])
            self.assertIn('operatic aria',req['prompt'])

    def test_switch_only_preserves_silence_and_scene(self):
        before={'scene':'Forest','active_action_silent':True,'active_action':'Remain silent.'}
        part,=conversation.decode(plan('I can talk.',reset=True,action_mode='stop'),before,
                                  code='en',switch_only=True)
        self.assertEqual(part['shot']['fields'],before)
        req=latent.request([part['text']],None,directions=[part['shot']])
        self.assertEqual(req['audio'],'none')
        self.assertNotIn('<d>',req['prompt'])

    def test_untrusted_tags(self):
        for text in ('<d>[English] Hey</d>','x || y','</d>'):
            self.assertRaises(ValueError,conversation.decode,plan(text),{},code='en')
        self.assertRaises(ValueError,latent.request,['hi'],None,directions=[dict(language='evil')])


class RolePersistence(unittest.TestCase):
    def test_independent_calls_and_restart(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(server,'RUN',Path(folder)), \
                patch.object(server.director,'ROOT',Path(folder)),patch('app.timeline.append'):
            a,b=server.Session('einstein',''),server.Session('einstein','')
            self.assertEqual(server.director.load(a),server.director.load(b))
            pilot=server.director.guest_profile(dict(name='Lyra',persona='Fictional pilot',visual='Short curls.'))
            saved=server.director.commit(a,0,pilot['id'],{},None,pilot)
            self.assertEqual(server.director.load(b)['preset'],'einstein')
            self.assertEqual(server.director.load()['preset'],'einstein')
            with self.assertRaises(ValueError):
                server.director.commit(a,0,'einstein',{},None)
            self.assertEqual(server.director.load(a),saved)
            a.apply_language(decision('en-GB'))
            restored=server.Session('einstein','',a.id,list(a.events))
            self.assertEqual((restored.cid,restored.language),(pilot['id'],'en-GB'))
            guest=server.director.guest_profile(dict(name='Rowan',persona='Wizard',visual='Adult in green.'))
            server.director.commit(a,1,guest['id'],{},None,guest)
            restored=server.Session('einstein','',a.id,list(a.events))
            self.assertEqual(restored.role_name,'Rowan')
            self.assertEqual(server.director.load(b)['version'],0)


class DefaultCall(unittest.IsolatedAsyncioTestCase):
    async def test_einstein_session_prepares_a_reply_offline(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(server, 'RUN', Path(folder)), \
                patch.object(server, 'sessions', {}), patch('app.timeline.append'), \
                patch.object(server.lifecycle, 'log'), patch.object(server, 'worker', AsyncMock()), \
                patch.object(server, 'warm_engine', AsyncMock()), patch.object(server, 'reply', AsyncMock()), \
                patch.object(server.idle, 'interrupt'), patch.object(server.idle, 'set_anchor', AsyncMock()):
            first = await server.create_session(server.NewSession())
            s = server.sessions[first['id']]
            self.assertEqual((first['preset'], first['language']), ('einstein', 'en'))
            await server.message(s.id, server.Message(text='Hello.'))
            answer = response('en', 'Hello, what would you like to explore?', switch_language=False)
            with patch.object(conversation, 'call', AsyncMock(return_value=(answer, {}))):
                await server._reply(s, 'Hello.')
            self.assertEqual(s.shot_record['preset'], 'einstein')
            self.assertEqual(s.directed_parts[0]['text'], 'Hello, what would you like to explore?')
            self.assertEqual(s.texts[-1][0], s.revision)
            self.assertFalse(any(e['event'] == 'error' for e in s.events))
            await s.task


class Sessions(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        for mock in (patch.object(server,'RUN',Path(temp.name)), patch.object(server,'sessions',{}),
                     patch.object(server,'reply',AsyncMock()), patch.object(server.idle,'set_anchor',AsyncMock()),
                     patch.object(server.idle,'interrupt'), patch('app.timeline.append'),
                     patch.object(server.lifecycle,'log'),patch.object(server.lifecycle,'release',AsyncMock()),
                     patch.object(server.director,'load',return_value=dict(preset='test',version=1,fields={}))):
            mock.start()
            self.addCleanup(mock.stop)
        self.a=server.Session('test','')
        self.b=server.Session('test','')
        server.sessions.update({s.id:s for s in (self.a,self.b)})

    async def send(self,text,**kwargs):
        result=await server.message(self.a.id, server.Message(text=text,**kwargs))
        await asyncio.sleep(0)
        return result

    async def direct(self, message, *answers):
        # Run the real asynchronous commit after the immediate /messages ack.
        ack=await self.send(message)
        with patch.object(server,'character',return_value=dict(name='Test',prompt_name='Test',persona='Test')), \
             patch.object(conversation,'call',side_effect=[(raw,{}) for raw in answers]) as model:
            await server._reply(self.a,message)
        return ack,model

    async def test_default_cast(self):
        self.assertEqual(server.NewSession().character, 'einstein')
        self.assertEqual({c['id'] for c in server.characters()}, {'einstein'})
        self.assertEqual(self.a.language_state(), dict(language='en', ui_language='en', language_revision=0))
        self.assertEqual(self.a.preference, 'en')
        with self.assertRaises(server.HTTPException):
            await server.create_session(server.NewSession(character='host'))
        with self.assertRaises(server.HTTPException):
            await server.settings(self.a.id, server.Settings(character='host'))
        for field in ('identity', 'name', 'face', 'age'):
            with self.assertRaises(ValueError):
                server.director.plan({}, dict(changes=[dict(field=field, value='Other')]))
        self.assertEqual(self.a.revision, 0)

    async def test_cast_is_a_model_decision(self):
        # Even a direct-looking quote cannot override the approved role.
        await self.direct('换成爱因斯坦',response('en','OK',switch_language=False))
        self.assertEqual(self.a.shot_record['preset'],'test')
        raw=json.loads(response('en','Try a clock.'))
        raw['role']=dict(target='einstein',use_default_language=True)
        self.a.history=[dict(role='assistant',content='Prior')]
        self.a.idle_anchor='old.png'
        with patch.object(server.director,'load',return_value=dict(preset='test',version=3,
                    tail='prior.png',fields=dict(active_action_silent=True,outfit='Red coat'))):
            await self.direct('请让那位研究相对论的先生来聊聊',json.dumps(raw))
        self.assertEqual(self.a.shot_record['preset'],'einstein')
        self.assertIsNone(self.a.shot_record['tail'])
        fields = self.a.directed_parts[0]['shot']['fields']
        self.assertEqual(fields, dict(identity=server.director.cast_identity(server.director.CATALOG['einstein']),
                                      outfit='Red coat'))
        self.assertNotIn('active_action_silent', fields)
        self.assertEqual(self.a.directed_parts[0]['text'],'Try a clock.')
        self.assertEqual((self.a.cid,self.a.language),('test','en'))  # not published
        self.assertEqual(self.a.shot_record['pending_language']['target'],'en')

    async def test_cast_repair_and_explicit_language(self):
        raw=json.loads(response('yue','早晨。'))
        raw['role']=dict(target='einstein',use_default_language=True)
        bad=json.dumps(raw)
        raw['role']['use_default_language']=False
        _,model=await self.direct('换人，用粤语',bad,json.dumps(raw))
        self.assertEqual(model.await_count,2)
        self.assertEqual(self.a.directed_parts[0]['shot']['language'],'yue')
        raw['role']['target']='../../bad'
        bad=json.dumps(raw)
        await self.direct('换人',bad,bad)
        self.assertIsNone(self.a.shot_record)

    async def test_guest_profile(self):
        raw=json.loads(response('en','Greetings.',switch_language=False))
        raw['role']=dict(target='guest',name='Rowan',identity='Rowan, wizard',persona='A cheerful wizard.',visual='A bearded adult in green.')
        await self.direct('Let me speak with Rowan.',json.dumps(raw))
        record=self.a.shot_record
        self.assertRegex(record['preset'],r'^guest-[0-9a-f]{16}$')
        self.assertEqual(record['guest']['prompt_name'],'Rowan')
        self.assertNotIn(record['preset'],server.director.CATALOG)

    async def test_local_and_restore(self):
        for cmd, code, reply in [('说英文','en','Hello!'),('你在哪里？','en','Right here.'),
                                 ('你开始说四川话','sc','安逸得很。'),('日本語で話して','ja','いい天気ですね。')]:
            previous=self.a.language
            ack,model=await self.direct(cmd,response(code,reply,switch_language=previous!=code))
            self.assertEqual(ack['language'],previous)
            model.assert_awaited_once()
            ctx=json.loads(model.await_args.args[0][1]['content'])
            self.assertEqual(ctx['current_language']['target'],previous)
            self.assertEqual(ctx['user'],cmd)
            snap=await server.snapshot(self.a.id)
            self.assertEqual(snap['language'],code)
            self.assertEqual(snap['ui_language'],language.LOCALES[code])
            self.assertEqual(snap['language_revision'],ack['revision'])
            self.assertEqual(self.a.directed_parts[0]['shot']['language'],code)
            self.assertEqual(self.b.language,'en')
        restored=server.Session('test','',self.a.id,list(self.a.events))
        self.assertEqual((restored.language,restored.ui_language,restored.preference),('ja','ja','ja'))

    async def test_model_wins_over_words_and_ui_is_independent(self):
        await self.direct('说英文',response('ja','よろしく。'))
        self.assertEqual(self.a.language,'ja')
        await self.direct('只改界面',response('ja','わかった。',switch_language=False,ui_language='en'))
        self.assertEqual((self.a.language,self.a.ui_language),('ja','en'))
        await self.direct('你开始说四川话',response('sc','要得噻。',switch_only=True))
        self.assertEqual((self.a.language,self.a.ui_language),('sc','zh'))

    async def test_missing_or_conflicting_decisions_never_switch_locally(self):
        for invalid in [plan('你好'),response('sc','好',ui_language='en'),
                        response('ja','はい',switch_language=False),response('en','OK').replace('"en"','"invalid"')]:
            ack,model=await self.direct('说英文',invalid,invalid)
            self.assertEqual(model.await_count,2)
            self.assertEqual((self.a.language,self.a.preference),('en','en'))
            self.assertEqual(self.a.language_revision,0)
            self.assertIsNone(self.a.directed_parts)
        _,model=await self.direct('说日语',plan('はい'),response('ja','はい'))
        self.assertEqual((model.await_count,self.a.language),(2,'ja'))

    async def test_superseded_plan_does_not_change_session(self):
        async def stale(*args):
            self.a.revision+=1
            return dict(language=decision('ja'))
        with patch.object(conversation,'prepare',side_effect=stale):
            await server._reply(self.a,'说日语')
        self.assertEqual(self.a.language,'en')
        self.assertFalse(any(e['event']=='language' for e in self.a.events))

    async def test_old_event_restores_dialect(self):
        restored=server.Session('test','',self.a.id,[dict(event='language',code='sc',pinned=True,revision=3)])
        self.assertEqual((restored.language,restored.ui_language,restored.language_revision),('sc','zh',3))

    async def test_japanese_hangup(self):
        self.assertEqual((await self.send('読み上げを止めて'))['control'],'playback')
        self.assertEqual((await self.send('電話を切って'))['control'],'hangup')
        server.reply.assert_not_called()

    async def test_control_not_rendered(self):
        self.assertEqual((await self.send('stop'))['control'],'playback')
        self.assertEqual((await self.send('挂断'))['control'],'hangup')
        server.reply.assert_not_called()
        self.assertTrue(self.a.closed)
        self.assertFalse(self.b.closed)

    async def test_verbatim_and_negation(self):
        await self.send('hang up',verbatim=True)
        await self.send('别挂断')
        self.assertEqual(server.reply.await_count,2)
        self.assertFalse(self.a.closed)


if __name__ == '__main__':
    unittest.main()
