"""Replay world plans as text, then compare captured H3 requests to this release."""
import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from regression_suite import ROOT, sandbox


def check(plan, directory, text_only):
    from app import conversation, director, handoff, latent
    row, = json.loads(plan.read_bytes())
    seconds = row['entry_seconds']
    actor = director.CATALOG[director.PRESET] if text_only else row['guest']
    home = (director.initial_fields(actor) if text_only else
            dict(row['fields']['world_return'], identity=actor['prompt_identity'], outfit='Orange jacket'))
    parts = conversation.decode(row['calls'][-1]['output'], home, entry_seconds=seconds)
    assert len(parts) == seconds // 5
    assert sum(p['shot']['entry_frames'] for p in parts) == len(parts) * 119
    if not text_only:
        clips = json.loads((directory/'render.json').read_bytes())
        assert len(clips) == len(parts)
    for index, part in enumerate(parts):
        shot = part['shot']
        fields = shot['fields']
        assert fields['identity'] == home['identity']
        continuing = index > 0 and not (shot['changed'] and shot['edits'].keys() - {'pose'})
        reference = 'previous.png' if continuing else actor.get('image')
        prompt = latent.request([part['text']], reference, character=actor, directions=[shot],
                                subject=actor['h3_subject'])['prompt']
        if continuing:
            prompt = handoff.without_picture(prompt, continuing=True)
        assert 'foreground player and on-screen protagonist is ' + fields['identity'] in prompt
        assert 'exactly once' in prompt and 'simplifying freely' in prompt
        assert fields['camera_mode'].rstrip(' .') in prompt
        assert ('Use only their identity cues' in prompt) == bool(actor.get('image') and not continuing)
        if not text_only:
            clip = clips[index]
            assert clip['frames'] == 119 and clip['state'] == fields, (directory, index)
            assert prompt == clip['prompt'], (directory, index, 'prompt mismatch')
    print(directory.name, actor['id'], len(parts), 'shots', len(parts)*119/24,
          's', 'text only' if text_only else 'captured prompts match', flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('cases', nargs='+')
    parser.add_argument('--text-only', action='store_true')
    args = parser.parse_args()
    out = ROOT/'docs/world-player'
    with TemporaryDirectory(dir=ROOT/'runtime') as tmp:
        sandbox(Path(tmp), False)
        for name in args.cases:
            plan = out/'long/reef.json' if name == 'max' else out/'plans'/f'{name}.json'
            check(plan, out/name, args.text_only)
