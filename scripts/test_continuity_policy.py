"""Policy regression. Run against H3_TEST_RELEASE, with fabricated latent tails and no GPU."""
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch, AsyncMock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts import test_world_continuity as base
from scripts.test_world_state import HOME, GAME, shot, plan
from app import conversation, director, handoff, idle, refresh, pipeline


def edits(**values):
    return [dict(field=k, value=v) for k, v in values.items()]


class Direction(unittest.TestCase):
    def test_new_hat_supersedes_cap_in_inherited_robe(self):
        robe = 'Wearing a pale grey-blue wide-sleeved robe with a dark sash'
        fields = dict(HOME, framing='Tight frontal close-up.', outfit=robe + ' and a simple cloth cap.')
        item = director.plan(fields, shot(changes=edits(hat='Wearing a bright green cloth cap.')))
        text = director.screen_direction(item)
        self.assertEqual(text.count('cap'), 1)
        self.assertIn('bright green cloth cap', text)
        self.assertIn(robe, text)
        self.assertIn('simple cloth cap', fields['outfit'])
        removed = director.plan(item['fields'], shot(changes=edits(hat='')))
        self.assertNotIn('cap', director.screen_direction(removed))

    def test_close_keeps_wardrobe_without_inventing_a_cut(self):
        fields = dict(HOME, framing='Tight frontal close-up.', hat='Green cap.',
                      eyewear='Round glasses.', accessories='Pearl earrings.')
        for quiet in (False, True):
            text = director.describe(fields, idle=quiet)
            for key in director.WARDROBE:
                self.assertIn(fields[key], text)
            self.assertNotIn(fields['scene'], text)
        same = director.plan(fields, shot(changes=edits(hat=fields['hat'])))
        self.assertFalse(same['changed'])
        self.assertEqual(same['fields'], fields)

    def test_wardrobe_crop_respects_motion_and_wider_views(self):
        for view in ('Tight frontal close-up.', director.CHAT_CAMERA, 'Headshot.'):
            item = director.plan(dict(HOME, framing=view),
                                 shot(camera='Push in to a close-up.', changes=edits(hat='Green cap.')))
            self.assertEqual(item['fields']['framing'], director.WARDROBE_VIEW)
            self.assertFalse(item['camera'])
            self.assertNotIn(view, director.screen_direction(item))
        for view in ('Medium shot.', director.FULL_VIEW):
            item = director.plan(dict(HOME, framing=view), shot(changes=edits(outfit='Blue coat.')))
            self.assertEqual(item['fields']['framing'], view)
        moving = director.plan(dict(HOME, framing='Close-up.'), shot(action_mode='once',
                               action='Jump.', changes=edits(outfit='Blue coat.')))
        self.assertEqual(moving['fields']['framing'], director.FULL_VIEW)
        path = 'Pull back from a close-up to a wide shot.'
        wide = director.plan(HOME, shot(camera=path, changes=edits(framing='Wide shot.', hat='Cap.')))
        self.assertEqual(wide['camera'], path)

    def test_motion_is_not_a_change_of_set(self):
        world = dict(HOME)
        director.transition(world, GAME)
        for place in (HOME, world):
            before = dict(place, active_action='Dance.', pose='Seated.', framing=director.FULL_VIEW)
            for command in [shot(action_mode='ongoing', action='Walk.'),
                            shot(action_mode='once', action='Jump.', conflicts_active=True),
                            shot(action_mode='stop'), shot(action_mode='silence'),
                            shot(changes=edits(pose='Standing.')), shot(changes=edits(pose=''))]:
                result = director.plan(before, command)
                self.assertFalse(result['changed'])
                self.assertEqual(director.intent(result), 'action')
                self.assertEqual(refresh.scope('c', result['fields']), refresh.scope('c', before))
            self.assertEqual(director.intent(director.plan(before, shot())), 'reply')
            self.assertEqual(director.intent(director.plan(before, shot(camera='Pan right.'))), 'camera')
            self.assertEqual(director.intent(director.plan(before, shot()), changing=True), 'scene')

    def test_echoed_posture_is_not_a_location(self):
        for value in ('Standing.', 'Home studio. Standing.'):
            result = director.plan(HOME, shot(changes=edits(scene=value, pose='Standing.')))
            self.assertEqual(result['fields'], dict(HOME, pose='Standing.'))
            self.assertEqual(result['edits'], {'pose':'Standing.'})
            self.assertEqual(director.intent(result), 'action')
        result = director.plan(HOME, shot(changes=edits(scene='Train platform.', pose='Standing.')))
        self.assertEqual(result['fields']['scene'], 'Train platform.')
        self.assertNotIn('lighting', result['fields'])
        self.assertEqual(director.intent(result), 'scene')

    def test_effective_changes_including_removal(self):
        for key in director.STYLING_FIELDS:
            before = dict(HOME, **{key:'Blue'})
            for value, changed in [('Blue',False), ('Red',True), ('',True)]:
                cmd = shot(changes=edits(**{key:value}, pose='Standing.'))
                result = director.plan(before, cmd)
                self.assertEqual(result['changed'], changed)
                self.assertEqual(key in result['edits'], changed)
            self.assertFalse(director.plan({}, shot(changes=edits(**{key:''})))['changed'])
        self.assertEqual(director.plan(HOME,shot(reset=True))['changed'],True)

    def test_repeat_no_retry(self):
        for reply in ('我现在就换上这件外套。',''):
            command = shot(reply, changes=edits(outfit=HOME['outfit']))
            item = conversation.decode(plan(dict(op='keep'),command),HOME,allow_quiet_motion=True)[0]['shot']
            self.assertFalse(item['changed'])
            if not reply:
                self.assertTrue(item['quiet_transition'])
        with self.assertRaises(ValueError):
            conversation.decode(plan(dict(op='keep'),shot('我现在就换上这件外套。')),HOME)

    def test_world_enter_keep_style_exit(self):
        start = conversation.decode(plan(GAME), HOME)[0]['shot']
        self.assertTrue(start['reset'])
        for op, expected, command in [
                ('keep','reply',shot()), ('keep','action',shot(action_mode='ongoing',action='Soar.')),
                ('style','reply',shot(changes=edits(style=GAME['style']))),
                ('style','scene',shot(changes=edits(style='Ink drawing'))), ('exit','scene',shot())]:
            item = conversation.decode(plan(dict(op=op),command),start['fields'])[0]['shot']
            self.assertEqual(director.intent(item), expected)
            self.assertEqual(item['reset'], op=='exit')

    def test_camera_endpoint_survives_motion_cuts_and_idle(self):
        view = 'Tight frontal close-up, face fills the frame.'
        path = 'The camera pushes in.'
        move = shot(camera=path, changes=edits(framing=view))
        result = conversation.decode(plan(dict(op='keep'), move), HOME)[0]['shot']
        self.assertEqual(director.intent(result), 'camera')
        self.assertFalse(result['changed'])
        self.assertEqual(result['fields']['framing'], view)
        held = result['fields']
        for cmd in [shot(action_mode='once', action='Rise.', changes=edits(pose='Standing.')),
                    shot(action_mode='ongoing', action='Dance.'), shot(action_mode='stop'),
                    shot(changes=edits(outfit='Blue sweater.')), shot(changes=edits(scene='Garden.')),
                    shot(changes=edits(style='Watercolor painting.')), shot(),
                    shot(changes=edits(framing='Wide shot.'))]:
            result = director.plan(held, cmd)
            held = result['fields']
            if cmd['action'] == 'Dance.':
                view = director.FULL_VIEW
            self.assertEqual(held['framing'], view)
            self.assertFalse(result['camera'])
            prompt = conversation.latent.request(['看看这里。'], 'ref.png', directions=[result])['prompt']
            self.assertIn(view, prompt)
            self.assertNotIn(path, prompt)
        _, _, req = idle.idle_request(dict(fields=held, tail='x'), {}, 'x', 'breathe')
        self.assertNotIn(view, req['prompt'])
        self.assertIn(director.HOLD_VIEW, req['prompt'])
        wide = director.plan(held, shot(camera='Pull back.', changes=edits(framing='Wide view.')))
        self.assertEqual(wide['fields']['framing'], 'Wide view.')
        reset = director.plan(wide['fields'], shot(camera='Return to default.', changes=edits(framing='')))
        self.assertNotIn('framing', reset['fields'])
        self.assertFalse(reset['changed'])

    def test_world_uses_own_view_and_releases_old_call_framing(self):
        fields = dict(HOME, framing='Close-up.')
        world = director.plan(fields, shot(), world=GAME)['fields']
        self.assertNotIn('Close-up.', director.describe(world))
        self.assertFalse(director.framing(world))
        result = conversation.decode(plan(dict(op='exit'), shot()), world)[0]['shot']
        self.assertNotIn('framing', result['fields'])
        self.assertEqual(result['camera'], director.CHAT_CAMERA)

    def test_unstaged_chat_does_not_opt_in(self):
        self.assertFalse(director.staged(dict(identity='Miro'),'guest-test'))
        self.assertFalse(director.staged(GAME,'guest-test'))
        self.assertTrue(director.staged(HOME,'guest-test'))
        for cid in director.CATALOG:
            initial=director.initial_fields(director.CATALOG[cid])
            self.assertFalse(director.staged(initial,cid))
            self.assertTrue(director.staged(dict(initial,pose='Standing.'),cid))
            self.assertTrue(director.staged(dict(initial,scene='Classroom.'),cid))


class Staged(base.WorldContinuity):
    def classroom(self):
        self.fields = dict(HOME, pose='Seated.', identity=self.fields['identity'])
        record = dict(director.load(self.s), fields=self.fields)
        (self.s.directory/'shot.json').write_text(json.dumps(record))
        self.scope = None
        self.save(self.root_tail, 1)
        self.make_idle(self.token, 2)
        self.make_idle('b'*24, 3)

    async def test_pose_idle_overlap_and_commit(self):
        self.classroom()
        await self.submit(self.token)
        await idle.set_anchor(self.s, 'b'*24, None)
        events = await self.play(shot(changes=edits(pose='Standing.')),3)
        self.assertEqual([c[0] for c in self.calls],[(2,False),(11,False),(12,False)])
        self.assertEqual(events[0]['idle_parent'],self.token)
        self.assertTrue(all(e.get('scene_shot') and not e.get('world_shot') for e in events))
        self.assertTrue(events[1]['prefetched'])
        self.assertEqual(director.load(self.s)['fields'],dict(self.fields,pose='Standing.'))
        self.assertEqual(self.calls[0][1]['frames'], 141)

    async def test_pose_never_tilts_camera(self):
        self.classroom()
        await self.submit(self.token)
        await self.play(shot(action_mode='once',action='Stand up.',changes=edits(pose='Standing.')),2)
        self.assertNotIn('vertical tilt',self.calls[0][1]['prompt'])
        self.assertNotIn('vertical tilt',self.calls[1][1]['prompt'])

    async def test_structured_refresh(self):
        self.s.debug = dict(prompt_version='v2')
        await self.test_pose_keeps_actual_prefix_at_auto_refresh()
        for _, payload in self.calls:
            self.assertTrue(payload['prompt'].startswith('integrated_multimodal_description: [Shot 1]'))
            self.assertNotIn('<Picture', payload['prompt'])

    async def test_structured_wardrobe(self):
        self.s.debug = dict(prompt_version='v2')
        await self.test_wardrobe_with_existing_crop_then_reply()
        for _, payload in self.calls:
            self.assertIn('[Shot 1]', payload['prompt'])
            self.assertNotIn('Final composition:', payload['prompt'])

    async def test_pose_keeps_actual_prefix_at_auto_refresh(self):
        self.classroom()
        root = str(handoff.context_path(self.root_tail,'latent'))
        path = str(handoff.context_path(self.visible,'latent'))
        scope = refresh.scope(self.s.cid,self.fields)
        self.s.refresh_roots[path] = refresh.Link(root,refresh.digest(base.blob(1)),8,True,scope,refresh.digest(base.blob(2)))
        await self.submit(self.token)
        await self.play(shot(action_mode='once',action='Stand.',changes=edits(pose='Standing.')),2)
        self.assertEqual([c[0] for c in self.calls],[(2,True),(11,False)])
        self.assertEqual(self.s.redraw_count,1)

    async def test_published_but_not_yet_acknowledged(self):
        self.classroom()
        await self.submit(self.token)
        await self.play(shot(action_mode='ongoing',action='Turn.'),2)
        await self.submit('speech:2')
        self.assertEqual(self.s.reply_parent,str(self.s.directory/'0002.tail.png'))
        await self.play(shot(action_mode='stop'))
        self.assertEqual([c[0][0] for c in self.calls],[2,11,11])

    async def test_displayed_idle_behind_speech_still_same_set(self):
        self.classroom()
        await self.submit(self.token)
        await self.play(shot(changes=edits(pose='Standing.')))
        await self.submit(self.token)
        self.assertEqual(self.s.reply_parent,str(self.visible))

    async def test_camera_persists_until_wardrobe_cut(self):
        self.classroom()
        view = 'Close-up, forehead to chin.'
        await self.submit(self.token)
        await self.play(shot(camera='Push in.', changes=edits(framing=view)), 2)
        self.assertEqual(self.calls[0][0], (2, False))
        self.assertIn('Push in.', self.calls[0][1]['prompt'])
        self.assertNotIn('Push in.', self.calls[1][1]['prompt'])
        self.assertNotIn(view, self.calls[1][1]['prompt'])
        self.assertIn(director.HOLD_VIEW, self.calls[1][1]['prompt'])
        self.assertEqual(director.load(self.s)['fields']['framing'], view)
        await self.submit('speech:3')
        await self.play(shot(changes=edits(outfit='Blue coat.')))
        context, payload = self.calls[-1]
        self.assertIsNone(context)
        self.assertFalse(payload.get('refs'))
        self.assertNotIn('<Picture', payload['prompt'])
        self.assertNotIn(view, payload['prompt'])
        self.assertIn('Blue coat.', payload['prompt'])
        self.assertIn(director.WARDROBE_VIEW, payload['prompt'])
        self.assertEqual(director.load(self.s)['fields']['framing'], director.WARDROBE_VIEW)

    async def test_wardrobe_with_existing_crop_then_reply(self):
        self.classroom()
        await self.submit(self.token)
        await self.play(shot(camera='Pull back.', changes=edits(framing='Medium shot.')))
        for key, value in [('hat','Green cap.'), ('outfit','Black robe.'), ('outfit','Red robe.'),
                           ('eyewear','Round glasses.'), ('accessories','Gold chain.'), ('hat','')]:
            await self.submit('speech:' + str(self.s.sequence))
            await self.play(shot(changes=edits(**{key:value})))
            context, payload = self.calls[-1]
            self.assertIsNone(context)
            self.assertFalse(payload.get('refs'))
            self.assertNotIn('first_frame', payload)
            self.assertNotIn('<Picture', payload['prompt'])
            self.assertIn('Medium shot.', payload['prompt'])
            if value:
                self.assertIn(value, payload['prompt'])
            else:
                self.assertNotIn('Green cap.', payload['prompt'])
        parent = self.s.sequence
        await self.submit('speech:' + str(parent))
        await self.play(shot())
        context, payload = self.calls[-1]
        self.assertIsNotNone(context)
        tail = self.s.directory/f'{parent:04d}.tail.png'
        self.assertEqual(payload['_context'], str(handoff.context_path(tail, 'latent')))
        self.assertIn('The same person.', payload['prompt'])
        self.assertIn(director.HOLD_VIEW, payload['prompt'])
        self.assertIn('Red robe.', payload['prompt'])
        await self.submit('speech:' + str(self.s.sequence))
        tail = self.s.directory/f'{self.s.sequence:04d}.tail.png'
        await self.play(shot(changes=edits(scene='Garden.')))
        self.assertEqual(self.calls[-1][1]['refs'], [str(tail)])
        self.assertIn('<Picture 1>', self.calls[-1][1]['prompt'])

    async def test_image_only_reply_uses_new_wardrobe_tail(self):
        self.classroom()
        with patch.object(handoff, 'mode', return_value='off'):
            await self.submit(self.token)
            await self.play(shot(changes=edits(hat='Green cap.')), 2)
        first, follow = (payload for _, payload in self.calls)
        self.assertIn(director.WARDROBE_VIEW, first['prompt'])
        self.assertNotIn('first_frame', first)
        self.assertFalse(first.get('refs'))
        tail = str(self.s.directory/'0002.tail.png')
        self.assertEqual(follow['refs'], [tail])
        self.assertEqual(follow['first_frame'], tail)
        self.assertIn('<Picture 1>', follow['prompt'])

    async def test_world_wardrobe_skips_layout_reference(self):
        await self.submit(self.token)
        with patch.object(director.worldcam, 'edit_layout') as layout:
            await self.play(shot(changes=edits(outfit='Red robe.')))
            layout.assert_not_called()
        context, payload = self.calls[-1]
        self.assertIsNone(context)
        self.assertFalse(payload.get('refs'))
        self.assertIn('Red robe.', payload['prompt'])
        self.assertNotIn(director.WARDROBE_VIEW, payload['prompt'])

    async def test_major_change_only_new_history(self):
        self.classroom()
        await self.submit(self.token)
        await self.play(shot(changes=edits(outfit='Blue coat.')),2)
        self.assertEqual([c[0] for c in self.calls],[None,(11,False)])
        state = self.calls[0][1]['_refresh']
        self.assertEqual((state['root'],state['age'],state['n']),(None,0,0))
        new = str(handoff.context_path(self.s.directory/'0002.tail.png','latent'))
        link = self.s.refresh_roots[new]
        self.assertEqual((link.root,link.age,link.sha),(new,1,refresh.digest(base.blob(11))))
        self.assertEqual(self.calls[1][1]['_refresh']['root'],new)
        self.assertIsNone(idle.screen_tail(self.s,director.load(self.s),self.token))
        await self.submit('speech:3')
        await self.play(shot(changes=edits(scene='Beach.')))
        self.assertIsNone(self.calls[-1][0])
        self.assertIsNone(idle.screen_tail(self.s,director.load(self.s),'speech:3'))

    async def test_cancel_does_not_promote_history(self):
        self.classroom()
        await self.submit(self.token)
        original = dict(self.s.refresh_roots)
        with patch.object(pipeline,'publish',AsyncMock(return_value=None)):
            await self.play(shot(changes=edits(style='Ink.')))
        self.assertEqual(original,self.s.refresh_roots)
        self.assertEqual(director.load(self.s)['version'],1)

    async def test_scope_guard_for_non_world(self):
        self.classroom()
        record = director.load(self.s)
        self.assertEqual(idle.screen_tail(self.s,record,'preview'),str(self.root_tail))
        self.scope = 'foreign-world'
        self.save(self.visible,6)
        self.assertIsNone(idle.screen_tail(self.s,record,self.token))
        self.assertIsNone(idle.screen_tail(self.s,record,'../bad'))
        self.assertIsNone(idle.screen_tail(self.s,dict(record,fields={'identity':'Miro'}),'preview'))

    async def test_unchanged_outfit_and_pose_keeps_parent_in_world(self):
        await self.submit(self.token)
        await self.play(shot(changes=edits(style=self.fields['style'],pose='Standing.')))
        self.assertEqual(self.calls[0][0],(2,False))


if __name__ == '__main__':
    unittest.main()
