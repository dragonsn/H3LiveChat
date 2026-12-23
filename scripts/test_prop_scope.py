"""Offline regression coverage for local props in the joint director response."""
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

import httpx

from app import conversation, director, idle, latent
from app.profiling import Trace
from scripts.test_world_state import GAME, GUEST, plan, shot


MIC = dict(target='silver handheld microphone', property='held', value='yes', previous='')
OFF = dict(MIC, value='no', previous='yes')
RING = dict(target='ring', property='color', value='gold', previous='silver')
STAGE = dict(scene='Concert stage.', accessories='Wearing a silver necklace, matching drop earrings, '
             'and holding a silver handheld microphone.', active_action='Dancing with microphone. Feet step in rhythm.',
             active_full_body=True, framing='Medium shot from the waist up, centered on the singer '
             'with the microphone and face clearly visible.', user_framing=True,
             user_fields=['active_action', 'accessories', 'framing', 'scene'], attributes=[MIC, RING])


def move(scene, *attrs):
    return shot('Okay.', explicit_fields=['scene'], changes=[dict(field='scene', value=scene)],
                attributes=list(attrs))


def render(item):
    return latent.request(['Okay.'], None, directions=[item], continuing=True)['prompt']


class PropScope(unittest.IsolatedAsyncioTestCase):
    def assert_clean(self, item, expected_view='Medium shot'):
        fields = item['fields']
        self.assertTrue(director.valid_fields(fields))
        for text in (json.dumps(fields), director.describe(fields), render(item),
                     render(director.plan(fields, shot())),
                     idle.idle_cue(dict(fields=fields, tail='parent.png'), {}, None)[3]):
            self.assertNotIn('microphone', text.lower())
        self.assertIn('gold ring', render(item))
        self.assertIn('necklace', render(item))
        self.assertIn('earrings', render(item))
        self.assertIn(expected_view, render(item))

    def test_load_old_record_and_publish_only_on_commit(self):
        with TemporaryDirectory() as tmp:
            s = SimpleNamespace(directory=Path(tmp))
            path = s.directory / 'shot.json'
            raw = json.dumps(dict(version=3, preset=director.PRESET, tail=None, field_versions=dict(attributes=2),
                                  fields=dict(STAGE, attributes=[OFF, RING])))
            path.write_text(raw, encoding='utf8')
            old = director.load(s)
            self.assertEqual(path.read_text('utf8'), raw)
            self.assertEqual(old['field_versions']['attributes'], 2)
            self.assertEqual([a['scope'] for a in old['fields']['attributes']], ['scene_prop', 'character'])
            self.assertNotIn('microphone', json.dumps(director.visible_fields(old['fields'])))
            self.assertNotIn('microphone', render(dict(fields=old['fields'])))
            item = director.plan(old['fields'], move('Study with a piano.'))
            self.assert_clean(item)
            director.commit(s, 3, director.PRESET, item['fields'], None)
            self.assertEqual(director.load(s)['fields']['attributes'], [dict(RING, scope='character')])

    def test_fallback_and_schema(self):
        for target in ('handheld mic', 'writing brush', 'calligraphy brush', 'teacup', 'grand piano'):
            self.assertEqual(director.scoped_attribute(dict(RING, target=target))['scope'], 'scene_prop')
        for target in ('glasses', 'hat', 'necklace', 'earrings', 'evening gown', 'hair'):
            self.assertEqual(director.scoped_attribute(dict(RING, target=target))['scope'], 'character')
        for scope in director.ATTRIBUTE_SCOPES:
            conversation.VALIDATOR.validate(plan(dict(op='keep'), shot(attributes=[dict(MIC, scope=scope)])))
        bad = dict(MIC, scope='other')
        self.assertFalse(director.valid_fields(dict(attributes=[bad])))
        self.assertFalse(conversation.VALIDATOR.is_valid(plan(dict(op='keep'), shot(attributes=[bad]))))

    def test_same_scene_release_and_reacquire(self):
        item = director.plan({}, move('Stage.', MIC, dict(MIC, property='color', value='silver')))
        self.assertIn('Holding the silver handheld microphone', render(item))
        self.assertNotIn('held:', render(item))
        still = director.plan(item['fields'], move('Stage.'))
        self.assertFalse(still['changed'])
        self.assertIn('microphone', render(still))
        off = director.plan(still['fields'], shot(attributes=[OFF], changes=[
            dict(field='pose', value='Seated at the piano, microphone set aside.')]))
        self.assertEqual(off['edits']['attributes'], [])
        self.assertTrue(director.wardrobe_edit(off['edits']))
        self.assertIn('Seated at the piano', render(off))
        self.assertNotIn('microphone', render(off))
        self.assertNotIn('microphone', render(director.plan(off['fields'], shot())))
        again = director.plan(off['fields'], shot(attributes=[dict(MIC, previous='no')]))
        self.assertIn('microphone', render(again))

    def test_scene_clear_recast_and_legacy_wardrobe(self):
        before = deepcopy(STAGE)
        for scene in ('Study with a piano.', '', 'Garden.'):
            item = director.plan(before, move(scene))
            self.assert_clean(item)
            self.assertIn('Dancing', render(item))
            self.assertTrue(item['changed'])
        self.assertEqual(STAGE, before)
        self.assert_clean(dict(fields=director.recast_fields(before, GUEST)))
        self.assert_clean(director.plan(dict(before, attributes=[RING]), move('Beach.')))

    def test_recast_then_request_the_prop_again(self):
        recast = director.recast_fields(STAGE, GUEST)
        item = director.plan(recast, shot(attributes=[dict(MIC, scope='scene_prop')]))
        self.assertIn('Holding the silver handheld microphone', render(item))
        self.assertIn('earrings', render(item))
        self.assertIn('Lan', render(item))

    def test_world_entry_switch_exit_and_home(self):
        stage = dict(STAGE, scene='Studio with a silver handheld microphone.')
        view = shot(changes=[dict(field='framing', value='Medium shot.')])
        entry = director.plan(stage, view, world=GAME, user_camera=True)
        self.assert_clean(entry)
        self.assertNotIn('microphone', str(entry['fields']['world_return']))
        playing = director.plan(entry['fields'], shot(attributes=[MIC]))['fields']
        self.assert_clean(director.plan(playing, view, world=dict(GAME, world='Other game'), user_camera=True))
        self.assert_clean(director.plan(playing, shot(), world=dict(op='exit')), director.CHAT_CAMERA)
        self.assertIn('microphone', render(director.plan(playing, shot(attributes=[MIC]), world=dict(op='exit'))))

    def test_local_unknown_and_character_survive_only_in_scope(self):
        prop = dict(RING, target='crystal orrery', scope='scene_prop')
        worn = dict(RING, target='amulet', scope='character')
        fields = director.plan({}, move('Studio.', prop, worn))['fields']
        same = director.plan(fields, shot(changes=[dict(field='style', value='Ink.')]))
        self.assertIn('orrery', render(same))
        new = director.plan(same['fields'], move('Garden.'))
        self.assertEqual(new['fields']['attributes'], [worn])
        self.assertNotIn('orrery', render(new))

    def test_negative_legacy_and_transient_cues(self):
        attrs = [OFF, dict(RING, target='microphone'), dict(OFF, property='present'), dict(OFF, target='piano', property='present'),
                 dict(OFF, target='evening gown', property='worn')]
        before = dict(STAGE, attributes=attrs, pose='Seated beside the piano.')
        for text in (render(dict(fields=before)), director.describe(before)):
            for stale in ('microphone', 'piano', 'evening gown', ': no'):
                self.assertNotIn(stale, text)
        off = director.plan(STAGE, shot(attributes=[OFF], action_mode='once',
                                        action='The player lowers the microphone. Wave.'))
        self.assertNotIn('microphone', render(off))
        self.assertIn('Wave.', render(off))

    def test_same_place_echo_and_world_style_are_not_boundaries(self):
        fields = dict(scene='Stage.', attributes=[MIC])
        echo = director.plan(fields, shot(changes=[dict(field='scene', value='Stage. Seated.'),
                                                   dict(field='pose', value='Seated.')]))
        self.assertIn('microphone', render(echo))
        entry = director.plan(fields, shot(attributes=[MIC]), world=GAME)
        style = shot('Okay.', changes=[dict(field='style', value='Ink.')])
        restyled = conversation.decode(plan(dict(op='style'), style), entry['fields'])[0]['shot']
        self.assertIn('microphone', render(restyled))
        self.assertIn('Ink.', render(restyled))

    async def test_fresh_wire_schema_requires_scope_without_changing_replay(self):
        requests = []

        def reply(request):
            requests.append(json.loads(request.content))
            return httpx.Response(200, json=dict(choices=[dict(message=dict(content='{}'))]))

        async with httpx.AsyncClient(transport=httpx.MockTransport(reply)) as client:
            with patch.object(conversation.providers, 'client', return_value=client):
                await conversation._call_once([], 'https://example.invalid/v1', Trace(), model='mock')
        self.assertEqual(len(requests), 1)
        schema = requests[0]['response_format']['json_schema']['schema']
        attr = schema['properties']['shots']['items']['properties']['attributes']['items']
        self.assertIn('scope', attr['required'])
        conversation.VALIDATOR.validate(plan(dict(op='keep'), shot(attributes=[MIC])))

    async def test_destination_request_one_call_and_successor(self):
        with TemporaryDirectory() as tmp:
            s = SimpleNamespace(directory=Path(tmp), revision=1, cid=director.PRESET,
                                history=[], history_version=1, prompt='', closed=False)
            director.commit(s, 0, s.cid, dict(STAGE, attributes=[OFF, RING]), None)
            raw = plan(dict(op='keep'), move('Study.', dict(MIC, scope='scene_prop')), shot('Still here.'))
            with patch.object(conversation, 'call', AsyncMock(return_value=(json.dumps(raw), {}))) as call:
                result = await conversation.prepare(s, 'Go to the study holding the microphone.', 'unused', Trace())
            call.assert_awaited_once()
            self.assertEqual(len(result['parts']), 2)
            for part in result['parts']:
                self.assertIn('Holding the silver handheld microphone', render(part['shot']))
                self.assertIn('Study.', render(part['shot']))


if __name__ == '__main__':
    unittest.main()
