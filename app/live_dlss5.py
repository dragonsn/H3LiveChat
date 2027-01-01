"""Best-effort playback of approved H3 clips. No changes to generation or audio."""
import asyncio
from contextlib import asynccontextmanager, suppress
import logging
import multiprocessing
import os
from pathlib import Path
import struct
import subprocess
import tempfile

from fastapi import WebSocket, WebSocketDisconnect

from . import dlss5, offline_gpu
from .gpu_guard import device_metrics

LOG = logging.getLogger("uvicorn.error")
BATCH = 6
RESERVE = 2048
# Allow 1024 MiB above the running reserve for 2x VSR startup (MP4 or overlay).
START_FREE = RESERVE + 1024
OTHER_START_FREE = 3584
NR_KEYS = ("intensity", "local_tone", "local_struct")
DEFAULTS = dict.fromkeys(NR_KEYS, 1.0) | dict(scale=2, vsr=True, preserve_tone=True)


class Unavailable(Exception):
    """Stable reason codes for the player. Keep host paths out of the response."""


def options(raw):
    if not isinstance(raw, dict) or raw.keys() - DEFAULTS.keys():
        raise Unavailable("options")
    values = DEFAULTS | raw
    for key in NR_KEYS:
        value = values[key]
        if type(value) not in (int, float) or not 0 <= value <= 5:
            raise Unavailable("options")
    if (type(values["scale"]) is not int or values["scale"] not in (2, 4)
            or type(values["vsr"]) is not bool or type(values["preserve_tone"]) is not bool):
        raise Unavailable("options")
    return values


def eligible(width, height):
    return (256 <= width <= 384 and 256 <= height <= 672
            and width % 32 == height % 32 == 0)


def memory(minimum):
    metrics = device_metrics()
    if not metrics:
        raise Unavailable("gpu")
    if metrics[2] - metrics[1] < minimum:
        LOG.info("DLSS5 needs %d MiB free, found %d MiB", minimum, metrics[2] - metrics[1])
        raise Unavailable("memory")


def start_free(vsr, scale):
    return START_FREE if vsr and scale == 2 else OTHER_START_FREE


def preflight(root, vsr=True, scale=2):
    try:
        name = dlss5.hardware(live=True)
        if dlss5.inspect_tool(root, vsr, rtx50="RTX 50" in name):
            raise Unavailable("tool")
        memory(start_free(vsr, scale))
    except (OSError, RuntimeError, AttributeError, subprocess.SubprocessError) as error:
        raise Unavailable("gpu") from error


def published_segment(session, seq):
    """Sequence numbers identify publications across turns in a session."""
    if type(seq) is int and 0 < seq <= session.sequence:
        return next((e for e in reversed(session.events)
                     if e.get("event") == "segment" and e.get("sequence") == seq), None)


def approved(session, request, *, revision=None):
    """Only resolve published session segments or validated H3 idle cache IDs."""
    from . import idle
    seq = request.get("sequence")
    if event := published_segment(session, seq):
        # Only an internal publication can supply a captured revision. A socket
        # request always resolves against the current session revision.
        if revision is None:
            revision = session.revision
        if event.get("revision") == revision:
            return session.directory / f"{seq:04d}.mp4"
    elif seq is None:
        path = idle.playback_source(session, request.get("idle"), request.get("character"))
        if path:
            return path
    raise Unavailable("source")


class Decoder:
    """Keep a forward cursor and NR history only for contiguous frames."""

    def __init__(self, size, live, vsr, scale=2):
        self.size, self.live, self.vsr = size, live, vsr
        self.config = DEFAULTS | dict(scale=scale, vsr=vsr is not None)
        self.source = self.path = None

    def close(self):
        if self.source:
            self.source.close()
        self.source = self.path = None

    def batch(self, path, start, config=None):
        import av
        import cv2
        if config is not None and self.config != config:
            changes = {k: config[k] for k in NR_KEYS if config[k] != self.config[k]}
            if changes:
                self.live.update(changes)
            self.config = config
            # Even repeated frames must be rendered again after a control change.
            self.history = dlss5.FrameHistory()
        if self.path != path or start < self.cursor:
            self.close()
            self.source = av.open(str(path))
            video = self.source.streams.video[0]
            if (video.width, video.height) != self.size or not eligible(*self.size):
                raise Unavailable("size")
            if video.average_rate not in (16, 24) or video.start_time != 0 or not 0 < video.frames <= 600:
                raise Unavailable("source")
            self.fps, self.count = int(video.average_rate), video.frames
            self.frames = self.source.decode(video=0)
            self.path, self.cursor = path, 0
            self.history = dlss5.FrameHistory()
        if not 0 <= start < self.count:
            raise Unavailable("source")
        if start != self.cursor:
            self.history = dlss5.FrameHistory()
        payload = bytearray(struct.pack(">III", start, self.fps, self.count))
        while self.cursor < min(start + BATCH, self.count):
            frame = next(self.frames)
            index = self.cursor
            self.cursor += 1
            if index < start:
                continue
            if (frame.is_corrupt or frame.pts is None or (frame.width, frame.height) != self.size
                    or frame.pts * frame.time_base * self.fps != index):
                raise Unavailable("source")
            image = self.history.process(frame.to_ndarray(format="rgba"), self.live,
                                         self.config["scale"], self.vsr, self.config["preserve_tone"])
            ok, jpeg = cv2.imencode(".jpg", cv2.cvtColor(image, cv2.COLOR_RGBA2BGR),
                                    [cv2.IMWRITE_JPEG_QUALITY, 92])
            if not ok:
                raise Unavailable("worker")
            payload.extend(struct.pack(">I", jpeg.size))
            payload.extend(jpeg.tobytes())
        return payload


def run_worker(pipe, job, root, size, log, config):
    """Dedicated process. Job close also releases a hung D3D host."""
    os.environ["H3_NR_JOB"] = job
    offline_gpu.join_worker_scope()
    import cv2
    cv2.setNumThreads(1)
    width, height = size
    live = dlss5.open_nr(root, width, height)
    scale = config["scale"]
    vsr = None
    if config["vsr"]:
        vsr = dlss5.VideoSuperResolution(dict(width=width, height=height, scale=scale), log, live.adapter_info)
    decoder = Decoder(size, live, vsr, scale)
    pipe.send_bytes(b"ready")
    while True:
        try:
            pipe.send_bytes(decoder.batch(*pipe.recv()))
        except Unavailable as error:
            pipe.send_bytes(str(error).encode())
            return


@asynccontextmanager
async def worker(root, size, config=DEFAULTS):
    # The mutex is shared with Studio and the standalone offline adapter.
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder, offline_gpu.worker_scope() as env:
        ctx = multiprocessing.get_context("spawn")
        parent, child = ctx.Pipe()
        process = ctx.Process(target=run_worker, args=(
            child, env["H3_NR_JOB"], root, size, Path(folder) / "vsr.log", config), daemon=True)
        try:
            starting = asyncio.create_task(asyncio.to_thread(process.start))
            try:
                await asyncio.shield(starting)
            except asyncio.CancelledError:
                await starting
                raise
            child.close()
            yield parent
        finally:
            child.close()
            if process.pid:
                if process.is_alive():
                    process.terminate()
                await asyncio.to_thread(process.join, 1)
            parent.close()


async def serve(ws, session, root, size, check, requests, config):
    await asyncio.wait_for(asyncio.to_thread(preflight, root, config["vsr"], config["scale"]), 8)
    check()
    async with worker(root, size, config) as pipe:
        async def stream():
            current = config
            if await asyncio.wait_for(asyncio.to_thread(pipe.recv_bytes), 10) != b"ready":
                raise Unavailable("worker")
            await ws.send_json({"ready": True})
            while True:
                request = await asyncio.wait_for(requests.get(), 3)
                check()
                if request.keys() - {"sequence", "idle", "character", "start", "options"}:
                    raise Unavailable("options")
                requested = options(request.get("options", current))
                start = request["start"]
                if type(start) is not int or not 0 <= start < 600:
                    raise Unavailable("source")
                path = await asyncio.to_thread(approved, session, request)
                if any(requested[k] != current[k] for k in ("scale", "vsr")):
                    # Retire this worker before re-admission. Ask for fresh PTS after startup.
                    await ws.send_json({"rebuilding": True})
                    return requested
                current = requested
                await asyncio.to_thread(pipe.send, (path, start, current))
                data = await asyncio.wait_for(asyncio.to_thread(pipe.recv_bytes), 1)
                if data in (b"size", b"source"):
                    raise Unavailable(data.decode())
                if len(data) <= 12:
                    raise Unavailable("worker")
                check()
                await asyncio.wait_for(ws.send_bytes(data), 1)

        task = asyncio.create_task(stream())
        try:
            while not task.done():
                check()
                await asyncio.to_thread(memory, RESERVE)
                await asyncio.wait([task], timeout=.1)
            return await task
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


async def connected(ws, session, root, size, check, config):
    # Observe disconnect even while the native worker is warming up or hung.
    requests = asyncio.Queue(1)

    async def read():
        while True:
            request = await ws.receive_json()
            if requests.full() or not isinstance(request, dict):
                raise Unavailable("source")
            requests.put_nowait(request)

    async def supervise():
        current = config
        while True:
            current = await serve(ws, session, root, size, check, requests, current)

    tasks = [asyncio.create_task(read()), asyncio.create_task(supervise())]
    try:
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            await task
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


def install(app, sessions, studio):
    from . import engine, lifecycle, single_stream

    def availability():
        if not eligible(*engine.resolution):
            return "size"
        if not os.getenv("H3_DLSS5_ROOT"):
            return "tool"
        if studio.queue.gpu.locked():
            return "busy"
        return None

    @app.get("/api/dlss5/live")
    async def status():
        if profile := single_stream.current_profile():
            return {"single_stream": profile.name, "reason": None}
        return {"reason": availability()}

    @app.websocket("/api/sessions/{sid}/dlss5")
    async def playback(ws: WebSocket, sid: str):
        await ws.accept()
        reason = None
        try:
            # An older tab can outlive a deployment. Never start a second worker.
            if single_stream.enabled():
                raise Unavailable("single_stream")
            hello = await asyncio.wait_for(ws.receive_json(), 3)
            if not isinstance(hello, dict) or hello.keys() - {"attachment", "options"}:
                raise Unavailable("options")
            config = options(hello.get("options", {}))
            session = sessions.get(sid)
            size = tuple(engine.resolution)

            def check():
                if session and getattr(session, 'performance_mode', None) == 'game':
                    raise Unavailable('game')
                if (not session or sessions.get(sid) is not session or not lifecycle.current(session)
                        or not session.attachment or session.attachment != hello.get("attachment")
                        or lifecycle.switching or session.refreshing_idle):
                    raise Unavailable("source")
                if error := availability():
                    raise Unavailable(error)
                if tuple(engine.resolution) != size:
                    raise Unavailable("size")

            check()
            await connected(ws, session, Path(os.environ["H3_DLSS5_ROOT"]).resolve(), size, check, config)
        except WebSocketDisconnect:
            LOG.info("DLSS5 viewer disconnected")
            return
        except Unavailable as error:
            reason = str(error)
        except offline_gpu.YieldGPU:
            reason = "busy"
        except TimeoutError:
            reason = "slow"
        except Exception:
            reason = "worker"
            LOG.exception("DLSS5 playback worker failed")
        finally:
            if reason:
                LOG.info("DLSS5 playback using original video (%s)", reason)
                with suppress(Exception):
                    await ws.close(code=4001, reason=reason)
