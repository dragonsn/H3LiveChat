"""Opt-in real browser and generation test. Uses only the isolated director state."""
import asyncio
import os
import sys
from pathlib import Path


if __name__ == '__main__':
    label = sys.argv[1] if len(sys.argv) > 1 else 'soft-scenes'
    source = [str(Path(sys.argv[2]).resolve())] if len(sys.argv)>2 else []
    sys.argv[:] = ['measure_playback_buffer.py', label, '3', *source, '--long-dialogue']
    import measure_playback_buffer as qa

    if os.getenv('H3_QA_DISABLE')=='1':
        os.environ['H3_POSTPROCESS'] = '0'
        original = qa.exercise
        async def disabled(out, count):
            from app import postprocess, server
            assert server.ROOT == out and not postprocess.enabled()
            await original(out,count)
            assert postprocess._worker is None and not list(out.rglob('*.soft.npz'))
        qa.exercise = disabled
    else:
        os.environ.pop('H3_POSTPROCESS', None)  # exercise the release default
    # In the optional timing stress test place input near the next idle request.
    follow = float(os.getenv('H3_QA_FOLLOW_SECONDS','1.2'))
    qa.TURNS = [
        (1.1, '保持成年精灵的形象，换到暖色的木屋，烛光照亮脸，固定镜头正面头肩大特写。请用十五秒讲一个小鸟在夜里迷路的故事。'),
        (follow, '保持画面、人物和光线不变，接着用十五秒说说你怎么帮小鸟找到方向。'),
        (follow, '现在切换到明亮的白色温室，清晨自然光充足，依然是成年精灵，正面头肩大特写。用二十五秒讲完小鸟和家人团聚的故事。'),
    ]
    asyncio.run(qa.main())
