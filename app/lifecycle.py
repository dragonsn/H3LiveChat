"""Single uvicorn worker. Serialize engine transitions separately from GPU work."""
import asyncio
import logging
import os
import time

from . import engine, timeline

TIMEOUT = max(1, int(os.getenv('H3_SESSION_TIMEOUT_S', '300')))
KEEP_S = max(0, int(os.getenv('H3_ENGINE_KEEP_S', '0')))
ESTIMATE_S = max(1, int(os.getenv('H3_ENGINE_LOAD_ESTIMATE_S', '34')))
LOCAL = engine.NAME == 'h3' and engine.URL.rstrip('/') == engine.LOCAL_URL
lock = asyncio.Lock()
child = None
ready = False
release_at = None
starting_at = None
logger = logging.getLogger('uvicorn.error')


def log(event, **data):
    timeline.append(engine.ROOT/'runtime/hangup.jsonl', dict(at=time.time(), event=event, **data))


def stop_owned():
    # A warm instance may have been started by live-latent.ps1 before Web.
    global child
    if child is not None and child.poll() is None:
        child.terminate()
        child.wait(timeout=15)
        return child.pid
    pid = engine.pid_on_port()
    if not pid:
        return None
    engine.stop_listener(pid)
    return pid


def keep_seconds():
    if not LOCAL or not KEEP_S or not engine.load()['keep_warm_enabled']:
        return 0
    return KEEP_S


def loading_status():
    if starting_at is None:
        return None
    return dict(elapsed_s=round(max(0, time.monotonic()-starting_at), 1), estimate_s=ESTIMATE_S)


async def ensure(s):
    global child, ready, release_at, starting_at
    if not LOCAL:
        return
    async with lock:
        if s.closed:
            return
        reuse = release_at is not None
        release_at = None
        if child is not None and child.poll() is not None:
            child = None
            ready = False
        if ready:
            if not reuse:
                return
            # A launcher-owned listener can disappear during the idle window.
            health = await asyncio.to_thread(engine.health, 1)
            if health and health.get('ready'):
                engine.check_profile(health)
                log('reused', sid=s.id)
                return
            ready = False
        starting_at = time.monotonic()
        try:
            cfg = engine.load()
            if child is None and not await asyncio.to_thread(engine.pid_on_port):
                if s.closed:
                    return
                child = engine.launch(cfg)
                log('start', pid=child.pid, sid=s.id)
            while not s.closed and time.monotonic()-starting_at < engine.START_TIMEOUT:
                if child is not None and child.poll() is not None:
                    child = None
                    raise RuntimeError('Tela exited during startup')
                h = await asyncio.to_thread(engine.health, 1)
                if h and h.get('ready'):
                    engine.check_profile(h)
                    engine.activate(cfg)
                    ready = True
                    log('ready', sid=s.id, seconds=round(time.monotonic()-starting_at, 3))
                    return
                await asyncio.sleep(.2)
            if not s.closed:
                raise TimeoutError('Tela startup timed out')
        finally:
            starting_at = None


async def release(sessions, *, expired=False, flush=False):
    """A single deadline is consumed by the existing session watchdog."""
    global ready, child, release_at
    if not LOCAL or any(not s.closed for s in sessions.values()):
        return
    async with lock:
        if any(not s.closed for s in sessions.values()):
            return
        if expired and (release_at is None or time.monotonic() < release_at):
            return
        if flush and release_at is None:
            return
        if not expired and not flush and keep_seconds():
            release_at = time.monotonic() + KEEP_S
            log('keep_warm', seconds=KEEP_S)
            return
        release_at = None
        ready = False
        pid = await asyncio.to_thread(stop_owned)
        child = None
        log('released', pid=pid)


async def watch(sessions, close):
    while True:
        await asyncio.sleep(1)
        if release_at is not None and time.monotonic() >= release_at:
            try:
                await release(sessions, expired=True)
            except Exception:
                logger.exception('Delayed Tela release failed')
        for s in list(sessions.values()):
            if not s.closed and time.monotonic()-s.last_seen >= TIMEOUT:
                try:
                    await close(s.id, 'timeout')
                except Exception:
                    logger.exception('Session close failed for %s', s.id)
