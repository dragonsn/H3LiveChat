"""Opt-in isolated singing comparison on the live engine. See docs/singing.md."""
import argparse
import asyncio
import json
import os
import sys
import time
from types import SimpleNamespace

import measure_playback_buffer as qa


async def check_director(out):
    """Use the current provider on the test character, without 8870 or GPU work."""
    from app import conversation, director, profiling, providers, server
    assert director.SELFTEST and director.STATE == out/'state/selftest.json'
    record = director.load()
    cases = [(msg, style, LYRIC) for msg, style in zip(TURNS[:4], ('speech', 'sing', 'aria', 'folk'))]
    cases += [(f'{style}: “{LYRIC}”', style, LYRIC) for style in ('sing','aria','folk')]
    cases += [
        (f'用叹调唱出来：“{LYRIC}”', 'aria', LYRIC),
        (f'请用民俗唱法唱这句：“{LYRIC}”', 'folk', LYRIC),
        ('请唱一句关于晚风的歌。', 'sing', None),
        ('请解释民歌和咏叹调的区别。', 'speech', None),
        ('请逐字说“给我唱首歌”。', 'speech', None),
        ('只写一句歌词，别唱。', 'speech', None),
        ('先说“晚安”，再清唱“月亮啊照我回家”。', 'speech,sing', None),
        ('别唱了，正常说话。', 'speech', None),
        ('请保持沉默。', 'silent', None),
    ]
    rows = []
    try:
        for msg, expected, lyric in cases:
            s = SimpleNamespace(revision=1, cid=record['preset'], prompt='', closed=False,
                                history_version=record['version'], history=[])
            result = await conversation.prepare(s, msg, server.LLM, profiling.Trace())
            parts = result['parts']
            styles = [p['shot'].get('vocal', 'speech') if p['text'] else 'silent' for p in parts]
            modes = ','.join(v for i,v in enumerate(styles) if not i or v != styles[i-1])
            lines = [p['text'] for p in parts]
            match = modes == expected and (lyric is None or ''.join(lines).rstrip('。！') == lyric.rstrip('。！'))
            rows.append(dict(user=msg, expected=expected, modes=modes, matches=match, lines=lines,
                             calls=result['timing']['model_calls']))
            print(modes, match, msg, lines, flush=True)
            (out/'cases.json').write_text(json.dumps(rows, ensure_ascii=False, indent=2), 'utf8')
    finally:
        await providers.close()
    if not all(row['matches'] for row in rows):
        raise SystemExit('Review director mismatches in cases.json')


async def compare(out, count):
    from app import director, handoff, latent, media, native_asr, postprocess
    assert director.SELFTEST and director.STATE == out/'state/selftest.json'
    record = director.load()
    parent = director.tail(record)
    folder = out/'runtime/comparison'
    folder.mkdir()
    for seed in range(43, 43+count):
        for mode in ['speech', 'bare', 'sing', 'aria', 'folk']:
            shot = dict(fields=record['fields'], vocal='speech' if mode=='bare' else mode)
            req = latent.request([LYRIC], parent, size='320x512', seed=seed, directions=[shot])
            if mode == 'bare':
                req['prompt'] = req['prompt'].replace('speaks in Chinese:', 'sings in Chinese:')
            req.update(steps=int(os.environ['H3_DIALOGUE_STEPS']), frames=latent.head_frames())
            latent.validate(req, [LYRIC])
            assert handoff.condition(req, parent, 'latent') == 'latent'
            frames, skip = handoff.publication(req)
            name = f'{seed}-{mode}'
            raw = folder/(name+'.raw.mp4')
            final = folder/(name+'.mp4')
            print(time.strftime('%T'),name,flush=True)
            result = await media.render(qa.GPU, req, raw, session_id=out.name)
            publication = await asyncio.to_thread(media.publish_video, raw, final, frames, skip=skip,
                post=postprocess.paths(req, folder/(name+'.tail.png')))
            check = await native_asr.verify(final, [LYRIC])
            info = dict(request=req, job=result['job']['id'], asr=check, publication=publication)
            final.with_suffix('.json').write_text(json.dumps(info, ensure_ascii=False, indent=2), 'utf8')
            print(name, check['recognized'],check['audio_onset_s'], flush=True)


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--live', action='store_true', required=True, help='run real H3 or director requests')
    cli.add_argument('--candidate', action='store_true', help='use H3_TEST_RELEASE or qa-records/singing/candidate')
    mode = cli.add_mutually_exclusive_group()
    mode.add_argument('--director', action='store_true', help='intent checks only, no GPU')
    mode.add_argument('--browser', action='store_true', help='record a live Chrome call instead of two fixed seeds')
    group = cli.add_mutually_exclusive_group()
    group.add_argument('--commands', action='store_true', help='test quoted sing/aria/folk commands in Chrome')
    group.add_argument('--phrases', action='store_true', help='use different lyrics for each style in Chrome')
    words = cli.add_mutually_exclusive_group()
    words.add_argument('--plain', action='store_true', help='use a conversational sentence')
    words.add_argument('--lyric', default='月亮啊，照我回家。')
    opt = cli.parse_args()
    if (opt.commands or opt.phrases) and not opt.browser:
        cli.error('--commands and --phrases require --browser')
    LYRIC = '今天的天气真好。' if opt.plain else opt.lyric.strip()
    if not 1 <= len(LYRIC) <= 30 or any(token in LYRIC for token in ('<','>', '||', '“','”','"')):
        cli.error('Pass a single lyric without quotes or markup')
    TURNS = [
        '请用平常的说话声只说这句，别唱：“'+LYRIC+'”',
        '请清唱这句：“'+LYRIC+'”',
        '请用咏叹调唱这句：“'+LYRIC+'”',
        '请用民歌唱腔唱这句：“'+LYRIC+'”',
        '唱完了，现在正常说话，用十秒讲个小星星回家的故事。'
    ]
    if opt.commands:
        TURNS = [f'{style}: “{LYRIC}”' for style in ('sing','aria','folk')] + [
            '唱十秒的山歌，主题是春风。',
            '别唱了，用正常说话的声音，讲一个十秒的小故事。'
        ]
    elif opt.phrases:
        TURNS = [
            '请清唱这句：“晚风呀，吹过蓝天。”',
            '用咏叹调唱出来：“月亮啊，照我回家。”',
            '用民俗唱法唱一句山歌：“哎，山那边的花开喽！”',
            '唱十秒的山歌，主题是春风。',
            '别唱了。用正常说话的声音，讲一个二十秒的小故事，讲到结尾。',
        ]
    qa.QA = qa.ROOT/'qa-records/singing'
    candidate = os.getenv('H3_TEST_RELEASE', 'candidate') if opt.candidate else None
    if opt.director:
        name = 'director-' + time.strftime('%Y%m%d-%H%M%S')
        print(name, flush=True)
        source = qa.QA/candidate if candidate else qa.LIVE
        asyncio.run(check_director(qa.prepare(name, source)))
        raise SystemExit(0)
    label = ('browser-' if opt.browser else 'ab-') + time.strftime('%Y%m%d-%H%M%S')
    print(label, flush=True)
    qa.LONG = True
    qa.TURNS = [(1.1, msg) for msg in TURNS]
    if not opt.browser:
        qa.exercise = compare
    args = [sys.argv[0], label, str(len(TURNS) if opt.browser else 2)]
    if candidate:
        args.append(candidate)
    sys.argv[:] = args
    asyncio.run(qa.main())
