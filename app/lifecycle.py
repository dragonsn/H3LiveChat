"""Single uvicorn worker. Serialize engine transitions separately from GPU work."""
import asyncio
import logging
import os
import time

from . import engine, timeline

TIMEOUT = max(1, int(os.getenv('H3_SESSION_TIMEOUT_S', '300')))
KEEP_S = max(0, int(os.getenv('H3_ENGINE_KEEP_S', '3600')))  # 1h: avoid 16-22s Tela cold start after short idle
ESTIMATE_S = max(1, int(os.getenv('H3_ENGINE_LOAD_ESTIMATE_S', '34')))
LOCAL = engine.URL.rstrip('/') == engine.LOCAL_URL
lock = asyncio.Lock()
child = None
# The launcher can start loading before the listener binds its socket.
launch_pid = int(os.getenv('H3_LAUNCH_PID') or 0) or None
ready = False
release_at = None
starting_at = None
switching = False
offline = None
startup_error = None
logger = logging.getLogger('uvicorn.error')


def log(event, **data):
    timeline.append(engine.ROOT/'runtime/hangup.jsonl', dict(at=time.time(), event=event, **data))


def stop_owned():
    # A warm instance may have been started by live-latent.ps1 before Web.
    global child
    if child is not None:
        if child.poll() is not None:
            return None
        child.terminate()
        child.wait(timeout=15)
        return child.pid
    pid = launch_pid or engine.pid_on_port()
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
    global child, ready, release_at, starting_at, startup_error, launch_pid
    if not LOCAL:
        return
    async with lock:
        if getattr(s, 'library', None) not in (None, 'private' if engine.REF2VA else 'public'):
            raise RuntimeError('Session belongs to a different library')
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
        startup_error = None
        starting_at = time.monotonic()
        try:
            cfg = engine.load()
            pid = None if child else launch_pid or await asyncio.to_thread(engine.pid_on_port)
            if pid and not await asyncio.to_thread(engine.verify_listener, pid):
                launch_pid = pid = None
            if child is None and not pid:
                if s.closed:
                    return
                if engine.local_preset(cfg):
                    await asyncio.to_thread(engine.render_profiles.verify_local, cfg)
                    if s.closed:
                        return
                    starting_at = time.monotonic()
                child = engine.launch(cfg)
                log('start', pid=child.pid, sid=s.id)
            fast = engine.fast_start_probe(child)
            deadline = starting_at + engine.startup_timeout(cfg)
            while not s.closed and time.monotonic() < deadline:
                if child is not None and child.poll() is not None:
                    child = None
                    raise RuntimeError('Tela exited during startup')
                h = await asyncio.to_thread(engine.health, 1, starting=fast)
                if h and h.get('ready'):
                    engine.check_profile(h, cfg)
                    engine.activate(cfg)
                    ready = True
                    log('ready', sid=s.id, seconds=round(time.monotonic()-starting_at, 3))
                    return
                await asyncio.sleep(.06 if fast else .2)
            if not s.closed:
                raise TimeoutError('Tela startup timed out')
        except Exception as exc:
            startup_error = str(exc)
            if child is not None:
                await stop_locked()
            raise
        finally:
            starting_at = None


async def stop_locked():
    global ready, child, release_at, launch_pid
    pid = await asyncio.to_thread(stop_owned)
    ready = False
    child = release_at = launch_pid = None
    log('released', pid=pid)


async def start_locked(cfg):
    # Keep the process handle even while it has no listening socket.
    global child, ready, starting_at, startup_error
    startup_error = None
    starting_at = time.monotonic()
    try:
        child = await asyncio.to_thread(engine.launch, cfg)
        log('start', pid=child.pid, reference=engine.REF2VA)
        await asyncio.to_thread(engine.wait_ready, child, cfg)
        ready = True
        log('ready', pid=child.pid, seconds=round(time.monotonic()-starting_at, 3))
    except Exception as exc:
        startup_error = str(exc)
        if child is not None:
            await stop_locked()
        raise
    finally:
        starting_at = None


def foreground(s):
    from . import game_turn
    return (getattr(s, 'active_render', False) or getattr(s, 'texts', None)
            or game_turn.busy(s)
            or getattr(s, 'preparing', False) or getattr(s, 'prepared', None)
            or (getattr(s, 'reply_task', None) and not s.reply_task.done()))


def busy(s):
    return foreground(s) or getattr(s, 'background_tasks', None)


def current(s):
    return not s.closed and getattr(s, 'library', None) in (None, 'private' if engine.REF2VA else 'public')


async def release(sessions, *, expired=False, flush=False, idle_since=None):
    """A single deadline is consumed by the existing session watchdog."""
    global ready, child, release_at
    if not LOCAL or switching or any(current(s) for s in sessions.values()):
        return
    async with lock:
        if switching or any(current(s) for s in sessions.values()):
            return
        if expired and (release_at is None or time.monotonic() < release_at):
            return
        if flush and release_at is None:
            return
        if not expired and not flush and keep_seconds():
            if not ready and child is None and not launch_pid:
                return
            deadline = (idle_since if idle_since is not None else time.monotonic()) + KEEP_S
            if deadline > time.monotonic():
                release_at = deadline
                log('keep_warm', seconds=round(deadline-time.monotonic(), 2))
                return
        await stop_locked()


async def watch(sessions, close):
    while True:
        await asyncio.sleep(1)
        if offline is not None:
            offline.touch()
            continue
        if release_at is not None and time.monotonic() >= release_at:
            try:
                await release(sessions, expired=True)
            except Exception:
                logger.exception('Delayed Tela release failed')
        # Short standby windows can expire before the session timeout. Idle
        # prefetch alone must never keep a listener alive or wake a sleeping one.
        if LOCAL and ready and KEEP_S and not switching:
            async with lock:
                live = [s for s in sessions.values() if current(s)]
                if (live and ready and not switching and all(
                        time.monotonic()-s.last_seen >= KEEP_S and not busy(s) for s in live)
                        and keep_seconds()):
                    try:
                        await stop_locked()
                    except Exception:
                        logger.exception('Standby release failed')
        for s in list(sessions.values()):
            if not switching and not s.closed and not foreground(s) and time.monotonic()-s.last_seen >= TIMEOUT:
                try:
                    await close(s.id, 'timeout')
                except Exception:
                    logger.exception('Session close failed for %s', s.id)
