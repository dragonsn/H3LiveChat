"""Transfer an owned warm engine to the independent pose worker, then resume standby."""

import asyncio
import logging
import time

import httpx

from . import export_standby as standby
from .pose_gate import Occupied, lease

LOG = logging.getLogger("uvicorn.error")
# pose_freeze_probe checks whole-card usage and nerd_d2 requires a vacant listener.
MAX_USED_MIB = 4096


def vacant():
    return (
        not standby.engine.pid_on_port()
        and standby.memory().get("used_mib", float("inf")) <= MAX_USED_MIB
    )


def validate(status, data):
    if not isinstance(data, dict):
        return False
    if status.get("stage") == "choose":
        return type(data.get("frame")) is int and 0 <= data["frame"] <= 72
    return (
        status.get("stage") == "ready"
        and data.get("mode") in ("short", "long", "arc")
        and data.get("route") in ("pose", "depth")
        and (data.get("prop") is not True or status.get("scene") == "raised")
        and (status.get("count") != 1 or data.get("actor") in ("nella", "arthur"))
    )


class Admission:
    def __init__(self, lifecycle, sessions, studio, libraries, gpu_lock, backend):
        self.lc = lifecycle
        self.sessions = sessions
        self.studio = studio
        self.libraries = libraries
        self.gpu_lock = gpu_lock
        self.backend = backend
        self.recovery = None
        self.failed = False
        self.phase = None

    def foreground(self):
        if any(
            not getattr(s, "closed", False) for s in self.sessions.values()
        ) or getattr(self.studio, "takes", None):
            return "live"
        if self.studio.queue.active or getattr(
            getattr(self.studio, "redraws", None), "active", None
        ):
            return "export"
        if (
            self.sessions
            or self.gpu_lock.locked()
            or self.libraries.target
            or self.lc.switching
        ):
            return "engine"
        return None

    def busy(self):
        # Also called from /api/health by each GPU stage. Do not block our own worker.
        reason = self.foreground()
        if reason:
            return reason
        lc = self.lc
        if lc.lock.locked() or lc.launch_pid or lc.starting_at:
            return "engine"
        if lc.child and not lc.ready and standby.eligible(self.foreground, probe=True):
            return "check"
        if lc.ready or lc.child:
            return "standby" if standby.eligible(self.foreground) else "engine"
        return None

    async def blocked(self):
        state = self.foreground() or self.phase or self.busy()
        if (
            state in (None, "engine")
            and not self.lc.lock.locked()
            and not self.lc.child
        ):
            pid = await asyncio.to_thread(standby.engine.pid_on_port)
            if pid:
                return "check" if standby.detached(self.foreground) else "engine"
        return self.foreground() or self.phase or self.busy()

    async def release(self, key):
        lc = self.lc
        with lease(exclusive=True):
            if self.phase or self.foreground() or lc.lock.locked():
                return None
            async with lc.lock:
                saved = await standby.prepare(self.foreground)
                if not saved:
                    return None
                cfg, before, pid = saved
                lc.log("pose_releasing", run=key, before=before)
                self.phase = "releasing"
                try:
                    await standby.finish(standby.stop_locked(pid))
                    for _ in range(20):
                        if await asyncio.to_thread(vacant):
                            lc.log("pose_released", run=key, available=standby.memory())
                            return cfg
                        await asyncio.sleep(0.5)
                    raise TimeoutError("Pose GPU admission")
                except BaseException:
                    self.schedule(key, cfg)
                    raise

    async def submit(self, path, data):
        """Only standby needs a transition. The worker takes the OS lease itself."""
        key = path.split("/")[-1]
        async with httpx.AsyncClient(
            base_url=self.backend, timeout=4, trust_env=False
        ) as client:
            response = await client.get(path)
            if response.status_code == 404:
                return "expired"
            status = response.raise_for_status().json()
            if not validate(status, data):
                return "options"
            cfg = await self.release(key)
            if cfg is None:
                return self.foreground() or "engine"
            try:
                if self.foreground():
                    return self.foreground()
                response = await client.post(
                    path, json=data, headers={"X-H3": "studio"}
                )
                if response.status_code != 200:
                    return "queue" if response.status_code == 429 else "worker"
                return None
            finally:
                self.schedule(key, cfg)

    def schedule(self, key, cfg):
        self.phase = "pose"
        self.recovery = asyncio.create_task(self.recover(key, cfg))

    async def recover(self, key, cfg):
        # Detached from the browser. pending includes queued work and drops on all
        # exits, including manual selection, worker failure and interruption.
        lc = self.lc
        started = time.monotonic()
        try:
            async with httpx.AsyncClient(
                base_url=self.backend, timeout=3, trust_env=False
            ) as client:
                while True:
                    status = (await client.get("health")).raise_for_status().json()
                    if status.get("ok") is not True or status.get("bridge") != 1:
                        raise RuntimeError("Pose worker unavailable")
                    if time.monotonic() - started > 3600:
                        raise TimeoutError("Pose queue did not drain")
                    if status["pending"] == 0:
                        break
                    await asyncio.sleep(1)
            with lease(exclusive=True):
                if self.busy() or standby.engine.load() != cfg or not lc.keep_seconds():
                    lc.log("pose_resume_on_demand", run=key)
                    return
                async with lc.lock:
                    if not await asyncio.to_thread(vacant) or self.foreground():
                        lc.log("pose_resume_on_demand", run=key)
                        return
                    self.phase = "restoring"
                    self.failed = False
                    await standby.finish(standby.restart_locked(cfg))
                    lc.log(
                        "pose_restored",
                        run=key,
                        after=standby.memory(),
                        cycle_s=round(time.monotonic() - started, 3),
                    )
        except Occupied:
            lc.log("pose_resume_on_demand", run=key)
        except Exception:
            LOG.exception(
                "Pose standby recovery failed for %s. Check worker and engine health.",
                key,
            )
            self.failed = True
            lc.log("pose_restore_failed", run=key)
        finally:
            self.phase = None
