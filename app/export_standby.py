"""Borrow memory from our own idle Tela process while holding the lifecycle lock."""

import asyncio
import json
import logging
import os
import subprocess
import time
from contextlib import asynccontextmanager

from . import engine, lifecycle, offline_gpu

LOG = logging.getLogger("uvicorn.error")
MEMORY_TIMEOUT = 120


def memory():
    try:
        sample = offline_gpu.device_metrics()
        if sample:
            _, used, total = sample
            return {"used_mib": used, "free_mib": total - used}
    except Exception:
        LOG.warning("GPU metrics unavailable", exc_info=True)
    return {}


def eligible(busy, *, probe=False):
    # A call can end during warmup. Probe only under the subsequent full health check.
    child = lifecycle.child
    return (
        os.getenv("H3_EXPORT_RELEASE_WARM", "1") == "1"
        and lifecycle.LOCAL
        and not lifecycle.switching
        and not lifecycle.launch_pid
        and not lifecycle.starting_at
        and (lifecycle.ready or probe)
        and (lifecycle.release_at is not None or getattr(lifecycle, 'offline', None) is not None)
        and child is not None
        and child.poll() is None
        and not busy()
    )


def previous_launch(pid, args):
    """Require evidence of this release's own detached FL2VA process."""
    if os.name != "nt" or engine.REF2VA or not pid:
        return False
    try:
        with (engine.ROOT / "runtime/hangup.jsonl").open("rb") as log:
            log.seek(max(0, log.seek(0, 2) - 4 * 1024**2))
            if log.tell():
                log.readline()
            for line in reversed(log.readlines()):
                row = json.loads(line)
                if row.get("event") in ("start", "released"):
                    break
            else:
                return False
        if row["event"] != "start" or row.get("pid") != pid:
            return False
        # Never log process arguments or import environment settings from a listener.
        probe = r"""
        $ErrorActionPreference='Stop'
        $item=Get-CimInstance Win32_Process -Filter "ProcessId=$env:H3_CHECK_PID"
        if (!$item -or $item.CommandLine -cne $env:H3_CHECK_ARGS) {exit 2}
        if (Get-Process -Id $item.ParentProcessId -ErrorAction SilentlyContinue) {exit 3}
        [DateTimeOffset]::new($item.CreationDate).ToUnixTimeMilliseconds()
        """
        stamp = subprocess.check_output(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", probe],
            env=dict(
                os.environ,
                H3_CHECK_PID=str(pid),
                H3_CHECK_ARGS=subprocess.list2cmdline(args),
            ),
            stderr=subprocess.DEVNULL,
            timeout=8,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        return abs(int(stamp) / 1000 - row["at"]) < 3 and engine.verify_listener(pid)
    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        RuntimeError,
        subprocess.SubprocessError,
    ):
        return False


def detached(busy):
    return (
        lifecycle.LOCAL
        and lifecycle.child is None
        and not engine.REF2VA
        and not lifecycle.switching
        and not lifecycle.starting_at
        and not lifecycle.launch_pid
        and os.getenv("H3_EXPORT_RELEASE_WARM", "1") == "1"
        and not busy()
    )


def snapshot(child, pid=None):
    before = memory()
    if not before or engine.pid_on_port() != (child.pid if child else pid):
        return None
    cfg = engine.load()
    if not lifecycle.keep_seconds():
        return None
    args = engine.args(cfg)
    matches = child.args == args if child else previous_launch(pid, args)
    if not matches:
        return None
    h = engine.health(2)
    if (
        not h
        or h.get("ready") is not True
        or h.get("jobs_in_progress") != 0
        or h.get("jobs_queued") != 0
        or (h.get("residency") or {}).get("degraded_reason")
    ):
        return None
    engine.check_profile(h, cfg)
    return cfg, before


async def prepare(busy):
    """Under lifecycle.lock, identify the exact child or verified former Web launch."""
    child = lifecycle.child
    pid = None
    if not eligible(busy, probe=True):
        if not detached(busy):
            return None
        pid = await asyncio.to_thread(engine.pid_on_port)
        if not pid:
            return None
    saved = await asyncio.to_thread(snapshot, child, pid)
    if not saved or lifecycle.child is not child:
        return None
    if not (eligible(busy, probe=True) if child else detached(busy)):
        return None
    return (*saved, pid)


async def stop_locked(pid):
    # Pin an inherited listener through the lifecycle's owner-checked stop path.
    if pid:
        lifecycle.launch_pid = pid
    try:
        await lifecycle.stop_locked()
    finally:
        if pid:
            lifecycle.launch_pid = None


async def finish(operation):
    """Do not abandon a stop or start thread when the parent task is cancelled."""
    task = asyncio.create_task(operation)
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        await task
        raise


def announce(job, event):
    cycle = job.doc["engine_cycle"]
    cycle["events"].append({"event": event, "at": time.time()})
    LOG.info("Export %s engine %s", job.id, event)
    try:
        job.save()
        lifecycle.log("export_" + event, export=job.id, engine_cycle=cycle.copy())
    except Exception:
        LOG.warning("Cannot record export transition %s", event, exc_info=True)


async def restart_locked(cfg):
    """Wait for ready and profile verification before renewing the idle timer."""
    await lifecycle.start_locked(cfg)
    lifecycle.release_at = time.monotonic() + lifecycle.KEEP_S


async def restore(job, child, cfg):
    cycle = job.doc["engine_cycle"]
    start = time.monotonic()
    job.doc["stage"] = "restoring"
    announce(job, "restoring")
    try:
        if child is not None and lifecycle.child is child and child.poll() is None:
            raise RuntimeError("Owned child did not stop")
        if lifecycle.child is not None or lifecycle.launch_pid:
            raise RuntimeError("Unexpected lifecycle owner")
        await restart_locked(cfg)
        cycle.update(restored=True, after=await asyncio.to_thread(memory))
    except Exception as exc:
        cycle.update(restore_error=type(exc).__name__)
        LOG.exception(
            "ALERT: Tela standby recovery failed for export %s. Check engine health before retrying.",
            job.id,
        )
    finally:
        cycle["restore_s"] = round(time.monotonic() - start, 3)
        announce(job, "restored" if cycle["restored"] else "restore_failed")


@asynccontextmanager
async def reserve(job, busy, enough):
    """Called under lifecycle.lock. Yield once, and recover before admitting new work."""
    if busy() or lifecycle.switching:
        yield False
        return
    if not enough or await asyncio.to_thread(enough):
        yield not busy() and not lifecycle.switching
        return
    child = lifecycle.child
    saved = await prepare(busy)
    job.check()
    if not saved:
        yield False
        return
    cfg, before, pid = saved
    cycle = job.doc["engine_cycle"] = {
        "released": False,
        "restored": False,
        "before": before,
        "events": [],
    }
    job.doc.update(status="running", stage="releasing")
    announce(job, "releasing")
    start = time.monotonic()
    try:
        await finish(stop_locked(pid))
        job.doc["released_warm_child"] = True
        cycle.update(released=True, release_s=round(time.monotonic() - start, 3))
        job.doc.update(status="waiting", stage="memory")
        announce(job, "released")
        while True:
            job.check()
            if busy() or lifecycle.switching:
                yield False
                return
            if await asyncio.to_thread(enough):
                break
            if time.monotonic() - start >= MEMORY_TIMEOUT:
                raise TimeoutError("GPU memory did not recover after releasing standby")
            await asyncio.sleep(0.5)
        cycle["available"] = await asyncio.to_thread(memory)
        job.check()
        announce(job, "memory_ready")
        yield not busy() and not lifecycle.switching
    finally:
        await finish(restore(job, child, cfg))
