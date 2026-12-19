"""Offline failure-path tests. Never start Chrome, ASR or a GPU."""
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from voice_regression import TABLE, Runner, continuity, validate, word_errors


class SubtitleTest(unittest.TestCase):
    def test_bad_subtitle_ranges(self):
        from voice_verify import check_subtitles
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)/'test.srt'
            cue = "1\n00:00:00,100 --> 00:00:02,000\nHello.\n\n"
            p.write_text(cue,'utf8')
            self.assertEqual(check_subtitles(p,2),1)
            with self.assertRaises(ValueError):
                check_subtitles(p,1)
            p.write_text(cue+cue,'utf8')
            with self.assertRaises(ValueError):
                check_subtitles(p,3)


class GuardTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.runner = Runner(SimpleNamespace(base='http://127.0.0.1:1'), Path(tmp.name))
        self.addCleanup(self.runner.client.close)
        self.runner.api = Mock()

    def test_busy_before_writes(self):
        self.runner.api.return_value = {'active_sessions':1}
        with self.assertRaisesRegex(RuntimeError,'active_sessions'):
            self.runner.run([])
        self.runner.api.assert_called_once_with('health')

    def test_restore_only_own_dimensions(self):
        r = self.runner
        r.original, r.changed = '416x416', '640x384'
        r.api.return_value = dict(config=dict(width=640,height=384,steps=7,debug={'steps':6}))
        r.restore()
        r.api.assert_called_with('engine/config',dict(width=416,height=416))
        self.assertIsNone(r.changed)

    def test_concurrent_size(self):
        r = self.runner
        r.original, r.changed = '416x416', '640x384'
        r.api.return_value = dict(config=dict(width=320,height=512))
        with self.assertRaisesRegex(RuntimeError,'External'):
            r.restore()
        r.api.assert_called_once_with('engine')


class EvidenceTest(unittest.TestCase):
    def setUp(self):
        self.specs = {x['id']:x for x in json.loads(TABLE.read_text('utf8'))}
        self.obs = dict(packets=[{'partial':'Enter'},{'text':'Enter a neon city'}],
            frames=[[i, 1] for i in range(1000,4000,100)],echo=[[800,'Enter']],end=4000,
            marks=[dict(name='input_submit',source='microphone',at_ms=500),
                   dict(name='cutscene_release',at_ms=990),
                   dict(name='segment_received',sequence=1,at_ms=995),
                   dict(name='first_frame',sequence=1,at_ms=1000),
                   dict(name='segment_received',sequence=2,at_ms=1500),
                   dict(name='speech_end',sequence=1,at_ms=2000),
                   dict(name='first_frame',sequence=2,at_ms=2010),
                   dict(name='speech_end',sequence=2,at_ms=3000,final_segment=True)])
        self.events = [dict(revision=1,event='user',text='Enter a neon city'),
                       dict(revision=1,event='direction'),
                       dict(revision=1,event='language',code='en'),
                       dict(revision=1,event='segment',director_prompt={'prompt':'Show a neon street.'},sequence=1),
                       dict(revision=1,event='segment',director_prompt={'prompt':'Show a neon street.'},sequence=2)]

    def check(self,key='city',typed=None,cam='behind player'):
        row = dict(self.specs[key], revision=1, heard='Enter a neon city', checks={},
                   layout=dict(full=True,fit='contain',bg='rgb(0, 0, 0)',size='640x384',layout='landscape'))
        row['say'] = 'Enter a neon city'
        after = dict(fields=dict(world='neon city' if key=='city' else 'arcade fight',
                                 world_rules='walk',camera_mode=cam))
        validate(row,self.obs,self.events,dict(fields={}),after,dict(character='test'),
                 '640x384',typed or [],[])
        return [k for k,v in row['checks'].items() if not v]

    def test_guest_switch_requires_matching_identity_and_clip(self):
        cid = 'guest-0123456789abcdef'
        self.events[1]['target_role'] = cid
        self.events[3]['character'] = cid
        self.obs['marks'].append(dict(name='clip_start',character=cid,kind='speech',at_ms=1000))
        def check(identity, player):
            row = dict(self.specs['cast'], revision=1, heard='Switch to a fictional wizard named Rowan.',
                       checks={},layout=dict(full=True,fit='contain',bg='rgb(0, 0, 0)',size='640x384',layout='landscape'))
            validate(row,self.obs,self.events,dict(fields={},preset='einstein'),
                     dict(preset=cid,fields=dict(identity=identity)),dict(character=player),'640x384',[],[])
            return row['checks']['character']
        self.assertTrue(check('Rowan, fictional wizard', cid))
        self.assertFalse(check('Lyra, fictional pilot', cid))
        self.assertFalse(check('Rowan, fictional wizard', 'einstein'))
        self.obs['marks'][-1]['character'] = 'einstein'
        self.assertFalse(check('Rowan, fictional wizard', cid))

    def test_word_accuracy(self):
        self.assertEqual(word_errors('Enter G T A five.', 'Enter GTA 5!'), (0,3))
        self.assertEqual(word_errors('Switch to Rowan.', 'Switch to Lyra.'), (1,3))
        self.assertEqual(word_errors('Stand up now.', 'Stand up.'), (1,3))
        self.assertEqual(word_errors("What's your favorite color?", 'Whats your favorite color'),(0,4))

    def test_english_route(self):
        self.events[2]['code']='fr'
        self.assertIn('english_direction',self.check())
        self.events[3]['director_prompt']['prompt']=''
        self.assertIn('english_prompt',self.check())

    def test_language_tags_required_only_on_spoken_clips(self):
        self.events[2]['code']='en-GB'
        self.assertEqual(self.check(),[])
        self.events[3]['text']='Watch the lights.'
        self.assertIn('english_prompt',self.check())
        self.events[3]['director_prompt']['prompt']='[English] Watch the lights.'
        self.assertEqual(self.check(),[])

    def test_live_dictation(self):
        self.obs['echo']=[[800,'Unrelated text']]
        self.assertIn('partial_echo',self.check())
        self.obs['packets'].pop(0)
        self.assertIn('partial',self.check())

    def test_missing_last_frame_and_stall(self):
        self.obs['marks'][-1]['final_segment']=False
        self.assertIn('finished',self.check())
        self.obs['marks'][-2]['at_ms']=2550
        self.assertIn('join',self.check())

    def test_first_frame_before_last_publish(self):
        self.assertEqual(self.check(),[])
        self.obs['marks'][4]['at_ms']=999
        self.assertEqual(self.check(),['streaming'])

    def test_no_fallback_or_stale_frames(self):
        self.assertEqual(self.check(typed=['/messages']),['voice_only'])
        self.obs['marks'][3]['sequence']=9
        self.assertIn('ordered_frames',self.check())
        self.obs['packets'].append({'text':'A second submission'})
        self.assertIn('ws_final',self.check())

    def test_freeze_and_clock_loss(self):
        self.obs['frames']=[[i,0] for i in range(1000,4000,100)]
        self.assertIn('moving',self.check())
        self.assertEqual(continuity([[1,1],[1201,1]])['sampling_ms'],1200)

    def test_cross_world_single_shot(self):
        self.events.pop()
        self.obs['marks']=[d for d in self.obs['marks'] if d.get('sequence')!=2 and d['name']!='cutscene_release']
        self.obs['marks'][-1]['final_segment']=True
        self.assertEqual(self.check('arena',cam='locked side view'),[])
        self.assertIn('side_view',self.check('arena'))
        self.assertIn('cutscene',self.check('city'))


if __name__ == '__main__':
    unittest.main()
