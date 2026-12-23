"""CPU-only prompt contracts, including the legacy lunar dance record."""
import unittest
from unittest.mock import patch

from app import conversation, director, idle, latent, orientation, refresh
from scripts.test_world_state import GAME, GUEST, shot

WAIST = 'Closer frontal view of the dancer from the waist up, face and flowing sleeves visible.'
DANCE = 'Singing and dancing. The player sways as the feet step in a slow circle.'
LUNAR = dict(identity='Albert Einstein', outfit='White Hanfu robes.', scene='The silver-lit surface of the moon.',
             framing=WAIST, style='1950s Technicolor.', lighting='Cool silver moonlight.',
             time_of_day='Daytime with a bright clear sky', weather='Clear sunny weather with warm sunlight',
             ambient_light='Bright lunar moonlight illuminating the dance floor', active_action=DANCE)


def plan(before, *, changes=None, user_camera=False, **args):
    edits = [dict(field=k, value=v) for k, v in (changes or {}).items()]
    return director.plan(before, shot(changes=edits, **args), user_camera=user_camera)


def render(item, continuing=True):
    return latent.request(['好。'], None, directions=[item], size='384x640', continuing=continuing)['prompt']


class Authority(unittest.TestCase):
    def test_lunar_snapshot_and_successors(self):
        item = plan(LUNAR)
        self.assertEqual(item['fields']['camera']['target'], WAIST)
        self.assertNotIn('ambient_light', item['fields'])
        self.assertNotEqual(refresh.scope('x', LUNAR), refresh.scope('x', item['fields']))
        with patch.dict('os.environ', H3_ORIENTATION_PROMPT='1'):
            text = render(dict(item, vocal='sing'))
            self.assertEqual(text,
                f'Throughout the take: Camera: locked-off {WAIST} {director.LOCK_VIEW}\nDancing. '
                'The player sways as the feet step in a slow circle. One person. Albert Einstein. '
                'White Hanfu robes. The surface of the moon. 1950s Technicolor. '
                'Current environment: Daytime. Clear sunny weather with warm sunlight. '
                'Fluid motion, unobstructed picture. Vertical portrait video, 3:5. '
                'The person sings a tuneful pop song with a clear rising and falling melody and sustained vowels. '
                'Solo a cappella singing, precise lip sync. The singer sings these lyrics in Mandarin Chinese: '
                '<d>[Chinese] 好。</d>')
            self.assertEqual(orientation.orient_prompt(text, '384x640'), text)
        fields = item['fields']
        for prompt in (render(plan(fields)), idle.idle_cue(dict(fields=fields, tail='p'), {}, None)[3]):
            self.assertEqual(prompt.count('locked-off ' + WAIST), 1)
            self.assertEqual(prompt.count('feet step'), 1)
            for cue in ('Singing', 'moonlight', director.FOLLOW_BODY, director.HOLD_VIEW, 'live-action'):
                self.assertNotIn(cue, prompt)
        self.assertEqual(LUNAR['framing'], WAIST)

    def test_mixed_singing_windows(self):
        item = shot(['春天的花儿开了', '夏天的风儿来了'], vocal='folk', action_mode='ongoing',
                    action_name='Singing and dancing', action='Dance with quick steps.')
        parts = conversation.decode(dict(shots=[item]), dict(framing=WAIST))
        self.assertEqual(len(parts), 2)
        for i, part in enumerate(parts):
            text = render(part['shot'])
            self.assertEqual(text.count('Dance with quick steps.'), 1)
            self.assertIn('folk song', text)
            self.assertIn('locked-off ' + WAIST, text)

    def test_explicit_camera_and_pose_conflicts(self):
        for move in ('Kick the ball.', 'Jump up.', 'Walk forward.', 'Dance.', 'Run a sprint.'):
            item = plan(dict(active_action='Blink.', pose='Sitting still.'), action_mode='once',
                        action=move, camera='The camera zooms in.', changes=dict(framing=WAIST))
            self.assertFalse(director.lens.directed(item))
            self.assertNotIn('pose', item['fields'])
            text = render(item)
            self.assertIn(move, text)
            self.assertIn(director.CHAT_CAMERA, text)
            self.assertNotIn(director.HOLD_VIEW, text)
        pan = plan(LUNAR, camera='Pan right.', user_camera=True)
        self.assertIn('Pan right.', render(pan))
        self.assertNotIn('Final composition', render(pan))
        self.assertNotIn('Pan right.', render(plan(pan['fields'])))

    def test_close_gesture_and_stale_camera_words(self):
        item = plan(dict(framing='Close-up.'), action_mode='once',
                    action='Same framing. Blink slowly. Maintain current framing.')
        text = render(item)
        self.assertEqual(text.count('locked-off Close-up.'), 1)
        self.assertIn('Blink slowly', text)
        self.assertNotIn('framing', text)
        self.assertNotIn('Subtle facial', text)
        self.assertNotIn(director.HOLD_VIEW, render(item, False))
        self.assertNotIn(director.HOLD_VIEW, render(dict(item, reset=True)))

    def test_time_weather_recast_and_replacement(self):
        # Unknown versions fall back to time. A previously suppressed light stays gone.
        dark = dict(time_of_day='Nighttime with a dark sky')
        unknown = plan(LUNAR, changes=dark)
        self.assertNotIn('moonlight', render(unknown))
        # The archived session has a later moonlight edit. It survives compatible night.
        night = director.plan(LUNAR, shot(changes=[dict(field='time_of_day', value=dark['time_of_day'])]),
                              versions=dict(time_of_day=1245, weather=1245, ambient_light=1248))
        text = render(night)
        self.assertEqual(text.count('moonlight'), 1)
        for cue in ('sunny', 'sunlight', 'Daytime', director.HOLD_VIEW):
            self.assertNotIn(cue, text)
        self.assertIn('Nighttime', text)
        wet = plan(night['fields'], changes=dict(weather='Rain falling', ambient_light='Lights off'))
        cast = director.recast_fields(wet['fields'], GUEST)
        self.assertNotIn('active_action', cast)
        self.assertIn('Hanfu', render(dict(fields=cast), False))
        day = plan(cast, changes=dict(time_of_day='Daytime with a bright clear sky',
                                      scene='Garden.', outfit='Blue shirt.'))
        text = render(day)
        for cue in ('Daytime', 'Rain falling', 'Lights off', 'Garden', 'Blue shirt', 'Lan'):
            self.assertEqual(text.count(cue), 1)
        for cue in ('moon', 'Hanfu', 'clear sky', 'Nighttime', 'Einstein'):
            self.assertNotIn(cue, text)

    def test_new_light_and_compatible_path(self):
        moon = plan(dict(time_of_day='Daytime', weather='Clear sunny weather with warm sunlight'),
                    changes=dict(ambient_light='Silver moonlight'))
        self.assertIn('Silver moonlight', render(moon))
        self.assertNotRegex(render(moon), 'Daytime|sunlight|sunny')
        self.assertEqual(plan(moon['fields'], changes=dict(weather='Clear skies'))['fields']['ambient_light'],
                         'Silver moonlight')
        path = 'The camera pulls back from a close-up to a full-body view.'
        item = plan(dict(framing='Close-up.'), action_mode='ongoing', action='Dancing.',
                    camera=path, user_camera=True, changes=dict(framing=director.FULL_VIEW))
        self.assertIn(path, render(item))
        self.assertNotIn(director.HOLD_VIEW, render(item))

    def test_world_rig(self):
        for mode in ('Locked side waist-up, tracking left', 'Rear chase close-up'):
            world = director.plan(LUNAR, shot(camera='Zoom in.'), world=dict(GAME, camera_mode=mode))
            text = render(world)
            self.assertEqual(text.count('Camera:'), 1)
            self.assertIn(mode.split(',')[0], text)
            self.assertNotRegex(text.lower(), 'zoom|tracking left|same view')
            self.assertNotIn(director.HOLD_VIEW, text)
            if mode.startswith('Locked'):
                self.assertFalse(director.lens.directed(world))
            self.assertEqual(idle.world_idle_prompt(world['fields'], GUEST).count('Camera:'), 1)


class SemanticSummary(unittest.IsolatedAsyncioTestCase):
    def test_versions_and_extract_only(self):
        from tempfile import TemporaryDirectory
        from types import SimpleNamespace
        from pathlib import Path
        with TemporaryDirectory() as folder:
            session = SimpleNamespace(directory=Path(folder))
            state = dict(scene='Pier under a blazing sun', outfit='White Hanfu robes.',
                         style='Silent cinema', color_grade='Clean live-action footage. Blue tones.')
            a = director.commit(session, 0, director.PRESET, state, None)
            b = director.commit(session, 1, director.PRESET, dict(a['fields'], time_of_day='Night'), None)
            c = director.commit(session, 2, director.PRESET, b['fields'], None)
            self.assertEqual(c['field_versions'], director.load(session)['field_versions'])
            self.assertEqual(c['field_versions']['scene'], 1)
            self.assertEqual(c['field_versions']['time_of_day'], 2)
            summary = dict(full_body=False, omit_camera=False, remove=[
                dict(field='scene', fragment='under a blazing sun', winner='time_of_day'),
                dict(field='time_of_day', fragment='Night', winner='scene'),
                dict(field='outfit', fragment='White Hanfu robes.', winner='time_of_day'),
                dict(field='color_grade', fragment='Invented light', winner='time_of_day')])
            item = director.plan(c['fields'], shot(summary=summary), versions=c['field_versions'])
            self.assertEqual(c['fields']['scene'], state['scene'])
            text = render(item)
            for phrase in ('Pier.', 'Night', 'White Hanfu', 'Blue tones'):
                self.assertIn(phrase, text)
            self.assertNotRegex(text, 'blazing sun|live-action|Invented')
            self.assertEqual(item['edits'], dict(scene='Pier'))

    def test_legacy_version_recovery(self):
        from tempfile import TemporaryDirectory
        from types import SimpleNamespace
        from pathlib import Path
        import json
        with TemporaryDirectory() as folder:
            session = SimpleNamespace(directory=Path(folder), events=[])
            fields = LUNAR.copy()
            for i in range(1, 5):
                state = dict(fields)
                if i < 3:
                    state.pop('ambient_light')
                session.events.append(dict(event='segment', shot_version=i, director_prompt=dict(state=state)))
            path = session.directory / 'shot.json'
            path.write_text(json.dumps(dict(version=4, preset=director.PRESET, fields=fields, tail=None)))
            record = director.load(session)
            self.assertEqual(record['field_versions']['ambient_light'], 3)
            self.assertEqual(record['field_versions']['time_of_day'], 1)
            self.assertNotIn('time_of_day', record['fields'])
            self.assertIn('moonlight', render(plan(record['fields'])))
            self.assertEqual(json.loads(path.read_text())['fields'], fields)
            session.events.pop()
            self.assertEqual(director.load(session)['field_versions'], {})

    def test_bad_summary_falls_back_and_keeps_dialogue(self):
        for summary in (None, 'invalid', dict(full_body=False), dict(remove=[1])):
            item = shot('原话。', summary=summary, action_mode='ongoing', action='Kick with the left foot.',
                        camera='The camera stays fixed.', changes=[dict(field='time_of_day', value='Night')])
            part, = conversation.decode(dict(shots=[item]), LUNAR)
            self.assertEqual(part['text'], '原话。')
            text = render(part['shot'])
            self.assertNotRegex(text, 'camera stays fixed|Daytime|sunny')
            self.assertIn('locked-off ' + WAIST, text)

    def test_stream_semantics_and_no_camera_replay(self):
        import json
        from scripts.test_world_state import plan as response
        summary = dict(full_body=True, omit_camera=True, remove=[
            dict(field='scene', fragment='with frozen puddles', winner='weather')])
        move = shot('出发。', action_mode='ongoing', action='Perform a grand jete.',
                    camera='Pan right.', changes=[dict(field='weather', value='A tropical heatwave')],
                    summary=summary)
        raw = json.dumps(response(dict(op='keep'), move, shot()))
        fields = dict(framing=WAIST, scene='Courtyard with frozen puddles')
        previous = json.loads(raw)['language']
        stream = conversation.FirstSegment(dict(fields=fields), previous, None, lambda *_: None)
        stream.feed(raw, raw)
        parts = conversation.decode(raw, fields, previous=previous)
        self.assertEqual(stream.locked, parts[0])
        for part in parts:
            text = render(part['shot'])
            self.assertNotRegex(text, 'frozen|Pan right|Full-body view')
            self.assertIn('grand jete', text)
            self.assertIn('Courtyard', text)
        self.assertIn('locked-off ' + WAIST, render(parts[0]['shot']))

    async def test_provider_requests_summary_in_same_call(self):
        import httpx
        import json
        from app import providers
        from app.profiling import Trace
        sent = []

        def handle(request):
            sent.append(json.loads(request.content))
            return httpx.Response(200, json={'choices':[{'message':{'content':'{}'}}]})

        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
            with patch.object(providers, 'client', return_value=client):
                await conversation._call_once([], 'http://model.invalid/v1', Trace())
        self.assertEqual(len(sent), 1)
        schema = sent[0]['response_format']['json_schema']['schema']
        self.assertIn('summary', schema['properties']['shots']['items']['required'])
        self.assertNotIn('summary', conversation.SHOT['required'])

    def test_legacy_camera_fragments_and_supplement(self):
        record = dict(framing='Locked camera. Close-up. Maintain this framing.',
                      style='Ink painting.', pose='Arms folded.')
        text = latent.request(['你好。'], None, directions=[dict(fields=record)],
                              visual='Same framing, kick forward while the camera zooms in.',
                              persona=director.HOLD_VIEW, continuing=True)['prompt']
        self.assertIn('kick forward', text)
        self.assertEqual(text.count('locked-off Close-up.'), 1)
        self.assertNotRegex(text, 'Locked camera|framing|folded|zooms|live-action')

    def test_world_motion_preserves_fixed_parent(self):
        fields = dict(world='Island', camera_mode='Fixed side view', active_action='Run down the trail.')
        for text in (render(dict(fields=fields)), idle.world_idle_prompt(fields, GUEST)):
            self.assertEqual(text.count('Camera:'), 1)
            self.assertIn('Camera: Fixed side view.', text)
            self.assertIn('Run down the trail', text)
        self.assertEqual(fields['camera_mode'], 'Fixed side view')
        self.assertIn('Fixed side view', render(dict(fields=dict(fields, active_action=''))))

    def test_legacy_hold_cannot_freeze_a_new_shot_or_camera_path(self):
        old = dict(active_action='Remain perfectly still.', framing=WAIST)
        move = plan(old, action_mode='once', action='Run forward.',
                    user_camera=True, camera=director.HOLD_VIEW + ' Pan right. Maintain current framing.')
        self.assertTrue(move['conflicts_active'])
        self.assertNotIn('active_action', move['fields'])
        self.assertEqual(move['fields']['camera']['path'], 'Pan right.')
        self.assertNotRegex(render(move), 'still|fixed|Maintain')
        self.assertIn('Run forward', render(move))
        self.assertNotIn(director.HOLD_VIEW, render(dict(fields={}, camera=director.HOLD_VIEW), False))

    def test_collapsed_transition_keeps_last_ambient_edit(self):
        from scripts.test_world_state import plan as response
        fields = director.plan({}, shot(), world=GAME)['fields']
        data = response(dict(op='exit'), shot(changes=[dict(field='weather', value='Sunny')]),
                        shot(changes=[dict(field='weather', value='Snow falling'),
                                      dict(field='time_of_day', value='Nighttime')]))
        part, = conversation.decode(data, fields)
        text = render(part['shot'])
        self.assertNotIn('Sunny', text)
        self.assertIn('Snow falling', text)
        self.assertIn('Nighttime', text)


class FinalDirection(unittest.TestCase):
    def test_semantic_motion_survives_world_idle_and_stops(self):
        summary = dict(full_body=True, omit_camera=False, remove=[])
        item = director.plan({}, shot(user_action=True, action_mode='ongoing', action='Perform a grand jete.', summary=summary),
                             world=dict(GAME, camera_mode='Fixed frontal close-up'))
        self.assertTrue(director.valid_fields(item['fields']))
        for text in (render(item), render(plan(item['fields'])), idle.world_idle_prompt(item['fields'], GUEST)):
            self.assertIn('grand jete', text)
            self.assertIn('Fixed frontal close-up', text)
            self.assertEqual(text.count('Camera:'), 1)
        stopped = plan(item['fields'], action_mode='stop')
        self.assertNotIn('active_full_body', stopped['fields'])
        self.assertIn('Fixed frontal close-up', render(stopped))
        self.assertNotIn('active_full_body', director.recast_fields(item['fields'], GUEST))

    def test_once_landing_is_an_endpoint(self):
        move = plan(dict(framing=WAIST), action_mode='once', action='Jump forward.',
                    changes=dict(pose='Kneeling still.'))
        self.assertIn('Jump forward', render(move))
        self.assertNotIn('Kneeling still', render(move))
        later = render(plan(move['fields']))
        self.assertIn('Kneeling still', later)
        self.assertNotIn('Jump forward', later)

    def test_acrobatics_and_legacy_locks(self):
        item = director.plan({}, shot(action_mode='ongoing', action='Cartwheel across the stage.'), world=GAME)
        text = render(item)
        self.assertIn('Cartwheel', text)
        self.assertNotRegex(text, 'heads above feet|straight up|feet point down')
        close = plan({}, camera='Fixed camera. Pan left.', changes=dict(framing='Close-up.'))
        self.assertNotRegex(render(close), 'Fixed camera|Pan left|Preserve the opening')
        for path in ('Zooming in slowly.', 'The camera pushes in.'):
            item = plan(dict(active_action='Dance.'), camera=path)
            self.assertNotIn(path, render(item))

    def test_latest_sky_and_style_do_not_erase_place(self):
        first = plan({}, changes=dict(time_of_day='Daytime', ambient_light='Silver moonlight',
                                      scene='Singing and Dancing Hall.', style='Gouache.'))
        self.assertNotIn('Daytime', render(first))
        self.assertIn('Singing and Dancing Hall', render(first))
        later = plan(first['fields'], changes=dict(weather='Overcast with rain.'))
        self.assertNotIn('moonlight', render(later))
        self.assertIn('Overcast', render(later))
        self.assertNotIn('live-action', render(later))
        dry = plan(dict(scene='Rainy courtyard.'), changes=dict(weather='No rain'))
        self.assertNotIn('Rainy', render(dry))

    def test_split_nonliteral_motion_and_sung_words(self):
        item = shot(['春天来了', '春天走了'], action_mode='ongoing', vocal='sing',
                    action='While singing, perform a grand jete.',
                    summary=dict(full_body=True, omit_camera=False, remove=[]))
        parts = conversation.decode(dict(shots=[item]), dict(framing='Wide shot.'))
        self.assertEqual(len(parts), 2)
        for part in parts:
            prompt = latent.request([part['text']], None, directions=[part['shot']], continuing=True)['prompt']
            self.assertEqual(prompt.count('grand jete'), 1)
            self.assertIn('locked-off Wide shot.', prompt)
            self.assertNotIn('While singing', prompt)
            self.assertIn(part['text'], prompt)
