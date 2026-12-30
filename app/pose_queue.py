"""Web-side waiting slot before the separate pose worker accepts a validated job."""

import asyncio
import logging
import time

import httpx

from . import export_standby as standby
from .pose_admission import Admission, vacant, validate
from .pose_gate import lease

LOG = logging.getLogger("uvicorn.error")


class Queue(Admission):
    def __init__(self, *args):
        super().__init__(*args)
        self.priority = self.studio.priority
        self.waiting = {}
        self.tasks = set()

    def foreground(self):
        return self.priority.reason()

    def busy(self):
        if self.priority.owner == "pose":
            return None  # The pose sampler checks its own Web reservation.
        return super().busy()

    async def blocked(self):
        if self.priority.owner == "pose":
            return self.phase or "pose"
        if self.foreground():
            return self.foreground()
        if self.lc.child and not self.lc.lock.locked():
            return "standby" if self.lc.ready else "check"
        return await super().blocked()

    async def submit(self, path, data):
        async with httpx.AsyncClient(
            base_url=self.backend, timeout=4, trust_env=False
        ) as client:
            response = await client.get(path)
            if response.status_code == 404:
                return "expired"
            status = response.raise_for_status().json()
            if not validate(status, data):
                return "options"
        if path in self.waiting and self.waiting[path]["stage"] != "failed":
            return "started"
        if len(self.tasks) >= 3:
            return "queue"
        self.waiting[path] = dict(
            status,
            stage="queued",
            position=len(self.tasks) + 1,
            age=0,
            updated=time.time(),
        )
        task = asyncio.create_task(self.run(path, data))
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)
        return None

    async def run(self, path, data):
        self.priority.waiting += 1
        try:
            async with self.studio.queue.gpu:
                while True:
                    reason = self.priority.reason()
                    if reason or self.lc.lock.locked():
                        stage = {
                            "recording": "waitRecording",
                            "generating": "waitGenerating",
                            "upload": "waitUpload",
                        }.get(reason, "queued")
                        if self.waiting[path]["stage"] != stage:
                            self.waiting[path]["updated"] = time.time()
                        self.waiting[path].update(stage=stage, position=1)
                        await asyncio.sleep(0.5)
                        continue
                    async with self.lc.lock, self.priority.hold("pose") as held:
                        if not held:
                            continue
                        await self.process(path, data)
                        return
        except (Exception, asyncio.CancelledError) as exc:
            LOG.exception("Pose handoff failed for %s", path)
            if path in self.waiting:
                self.waiting[path].update(
                    stage="failed",
                    reason="resource" if isinstance(exc, TimeoutError) else "worker",
                )
        finally:
            self.priority.waiting -= 1
            self.phase = None
            while len(self.waiting) > 32:
                failed = next(
                    (k for k, v in self.waiting.items() if v["stage"] == "failed"), None
                )
                if failed is None:
                    break
                self.waiting.pop(failed)

    async def process(self, path, data):
        key = path.split("/")[-1]
        cfg = None
        drained = True
        self.failed = False
        try:
            with lease(exclusive=True):
                if self.lc.child or await asyncio.to_thread(standby.engine.pid_on_port):
                    self.phase = "releasing"
                    self.waiting[path].update(stage="releaseGpu", updated=time.time())
                    saved = await standby.prepare(self.priority)
                    if not saved:
                        raise RuntimeError("Cannot verify idle Tela")
                    cfg, before, pid = saved
                    self.lc.log("pose_releasing", run=key, before=before)
                    await standby.finish(standby.stop_locked(pid))
                    self.lc.log("pose_released", run=key, available=standby.memory())
                for _ in range(20):
                    if await asyncio.to_thread(vacant):
                        break
                    await asyncio.sleep(0.5)
                else:
                    raise TimeoutError("Pose memory check")
            self.phase = "pose"
            async with httpx.AsyncClient(
                base_url=self.backend, timeout=5, trust_env=False
            ) as client:
                drained = False
                try:
                    response = await client.post(
                        path, json=data, headers={"X-H3": "studio"}
                    )
                    response.raise_for_status()
                    self.waiting.pop(path)
                finally:
                    # A disconnected submit can already have started the worker.
                    async with asyncio.timeout(3600):
                        while True:
                            status = (
                                (await client.get("health")).raise_for_status().json()
                            )
                            if (
                                status.get("ok") is not True
                                or status.get("bridge") != 1
                            ):
                                raise RuntimeError("Worker health lost")
                            if status["pending"] == 0:
                                drained = True
                                break
                            await asyncio.sleep(1)
        finally:
            if cfg is not None:
                try:
                    with lease(exclusive=True):
                        if (
                            not drained
                            or self.lc.child
                            or standby.engine.load() != cfg
                            or not await asyncio.to_thread(vacant)
                        ):
                            raise RuntimeError("Cannot safely restore Tela")
                        self.phase = "restoring"
                        started = time.monotonic()
                        await standby.finish(standby.restart_locked(cfg))
                        self.lc.log(
                            "pose_restored",
                            run=key,
                            after=standby.memory(),
                            restore_s=time.monotonic() - started,
                        )
                except Exception:
                    self.failed = True
                    self.lc.log("pose_restore_failed", run=key)
                    LOG.exception("Pose engine recovery failed for %s", key)
