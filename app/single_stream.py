"""Single-file delivery, with experimental serial enhancement before playout."""
import asyncio
from collections import OrderedDict
from contextlib import nullcontext
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import tempfile
import threading
import time

import httpx
from fastapi import HTTPException, Request
from fastapi.responses import FileResponse

from . import accounts, lifecycle, live_dlss5, offline_gpu
from .single_worker import PROFILES, Profile, nr_profile, relay_profile

LOG = logging.getLogger("uvicorn.error")
LIMIT = 8 * 1024 * 1024
DEADLINE = 25.0
SERIAL_DEADLINE = 180.0


def current_profile(s=None):
    base = PROFILES.get(os.getenv("H3_SINGLE_STREAM"))
    if not s or not base or not base.serial:
        return base
    return (getattr(s, "single_relay", None) if base.relay else s.single_nr) or base


def enabled(s=None):
    profile = current_profile()
    return bool(profile and (not s or (getattr(s, 'performance_mode', None) != 'game'
                and (not profile.serial or s.single_enabled))))


def serial(s=None):
    profile = current_profile(s)
    return bool(profile and profile.serial and enabled(s) and
                (s is None or (playback_binding(s) and not s.closed and lifecycle.current(s)
                                       and not getattr(s, "rendition_disconnected", False))))


def owner(account):
    return (account["id"], account["window"]) if account else None


def playback_binding(s):
    return s.attachment or getattr(s, "restored_playback", None)


def session_file(s, name):
    """Only server-generated basenames inside this session's real directory."""
    from . import idle, server
    path = s.directory / name
    if (not re.fullmatch(r"(?:[0-9]{4,}|display-redraw)\.mp4", name)
            or not re.fullmatch(r"[0-9a-f]{12}", s.id) or s.directory != server.RUN / s.id
            or any(idle.redirected(p) for p in (server.RUN, s.directory, path)) or not path.is_file()):
        raise live_dlss5.Unavailable("source")
    return path


@dataclass(frozen=True)
class Clip:
    owner: tuple | None
    sid: str
    revision: int | None
    sequence: int | None
    idle: str | None
    character: str | None
    fps: int
    frames: int
    redraw: int | None = None

    @classmethod
    def published(cls, s, item):
        seq = item.get("sequence")
        revision = item.get("revision", s.revision)
        redraw = item.get("redraw")
        if seq is None:
            from . import idle
            token, cid = item.get("id"), item.get("character")
            revision = None  # Idle IDs belong to published cache entries, independent of turn.
            url = f"/media/einstein-idle/{cid}/{token}.mp4"
            if redraw is not None:
                if type(redraw) is not int:
                    return None
                url = f"/media/{s.id}/display-redraw.mp4?seed={redraw}"
            if (item.get("kind") != "h3idle" or not idle.valid_cache_id(token, cid)
                    or item.get("url") != url
                    or item.get("session") not in (None, s.id)):
                return None
        elif (type(seq) is not int or seq < 1 or type(revision) is not int
              or not 0 <= revision <= s.revision or redraw is not None):
            return None
        frames = item.get("frames")
        fps = item.get("fps", 24)
        if (type(frames) is not int or not 0 < frames <= 600 or type(fps) is not int or fps not in (16, 24)
                or not playback_binding(s) or s.closed):
            return None
        return cls(owner(s.account), s.id, revision, seq, None if seq else item["id"],
                   None if seq else item["character"], fps, frames, redraw)

    def source(self, s):
        path = live_dlss5.approved(s, dict(sequence=self.sequence, idle=self.idle, character=self.character),
                                  revision=self.revision)
        if self.sequence:
            return session_file(s, path.name)
        if self.redraw is not None:
            # Non-dialogue idle redraws share one replaceable display file.
            last = next((e for e in reversed(s.events) if e.get("event") == "redraw_ready"
                         and "sequence" in e and e["sequence"] is None), None)
            if not last or last.get("clip") != self.idle or last.get("seed") != self.redraw:
                raise live_dlss5.Unavailable("source")
            return session_file(s, "display-redraw.mp4")
        return path

    def current(self, s, attachment):
        return (s and lifecycle.current(s) and s.id == self.sid and attachment and playback_binding(s) == attachment
                and owner(s.account) == self.owner)


@dataclass(frozen=True)
class CacheKey:
    clip: Clip
    sha256: bytes
    profile: Profile


def published_item(s, ref):
    """Reconstruct the selection from server records. Never accept paths or timing."""
    from . import idle
    if ref.keys() in ({"sequence"}, {"sequence", "revision"}):
        seq = ref["sequence"]
        event = live_dlss5.published_segment(s, seq)
        if not event:
            return
        rev = event["revision"]
        if "revision" in ref and (type(ref["revision"]) is not int or ref["revision"] != rev):
            return
        url = f"/api/sessions/{s.id}/segments/{seq}.mp4?revision={rev}"
        # An in-place display redraw replaces the published MP4. Keep its
        # cache buster on raw fallback, including later history selections.
        redraw = next((e for e in reversed(s.events) if e.get("event") == "redraw_ready"
                       and e.get("sequence") == seq), None)
        if redraw and type(redraw.get("seed")) is int:
            url += f"&seed={redraw['seed']}"
        item = dict(sequence=seq, revision=rev, url=url)
    elif ref.keys() in ({"idle", "character"}, {"idle", "character", "redraw"}):
        event = idle.playback_item(s, ref["idle"], ref["character"])
        if not event:
            return
        item = dict(kind="h3idle", id=event["id"], character=event["character"], url=event["url"])
        if "redraw" in ref:
            if type(ref["redraw"]) is not int:
                return
            item.update(redraw=ref["redraw"], url=f"/media/{s.id}/display-redraw.mp4?seed={ref['redraw']}")
    else:
        return
    item.update(frames=event.get("frames"), fps=event.get("fps", 24))
    return item


def digest(source):
    from .idle import redirected
    if redirected(source) or not 0 < source.stat().st_size <= LIMIT:
        raise ValueError("Unsupported source")
    with source.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").digest()


def admission(client, tela, minimum):
    live_dlss5.memory(minimum)
    health = offline_gpu.read_health(client, tela.rstrip("/") + "/health")
    if (health.get("ready") is not True or health.get("jobs_in_progress") != 0
            or health.get("jobs_queued") != 0 or health.get("residency", {}).get("degraded_reason")):
        raise offline_gpu.YieldGPU("Tela unavailable")


def supervise(source, clip, tela, stop, deadline, profile):
    """Dispatch native RelayVSR or the existing supervised NR/VSR worker."""
    if profile.relay:
        from .relayvsr import supervise as relay_supervise
        return relay_supervise(source, clip, tela, stop, deadline, profile)

    def check():
        if stop.is_set() or time.monotonic() >= deadline:
            raise offline_gpu.YieldGPU("Cancelled or expired")

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        path = Path(folder)
        original, target = path / "source.mp4", path / "verified.mp4"
        check()
        fingerprint = digest(source)
        with source.open("rb") as handle:
            original.write_bytes(handle.read(LIMIT + 1))
        if digest(original) != fingerprint:
            raise ValueError("Source changed")
        with offline_gpu.worker_scope() as env, httpx.Client(timeout=.25, trust_env=False) as client:
            admission(client, tela, live_dlss5.start_free(profile.vsr, profile.scale))
            check()
            command = [sys.executable, "-m", "app.single_worker", str(original), str(target),
                       str(clip.fps), str(clip.frames), profile.name]
            if profile.nr:
                command.append(json.dumps(profile.options(), allow_nan=False))
            child = subprocess.Popen(command, cwd=Path(__file__).resolve().parents[1], env=env,
                                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            try:
                while child.poll() is None:
                    check()
                    admission(client, tela, live_dlss5.RESERVE)
                    stop.wait(.1)
                if child.returncode or not 0 < target.stat().st_size <= LIMIT:
                    raise ValueError("Failed or oversized rendition")
            finally:
                if child.poll() is None:
                    child.kill()
                    child.wait()
        check()
        if digest(source) != fingerprint:
            raise ValueError("Source changed")
        return fingerprint, target.read_bytes()


def save_debug_rendition(directory, clip, source, profile, data, elapsed):
    """Copy the published bytes verbatim; diagnostics must never affect delivery."""
    try:
        stamp = datetime.now(timezone.utc)
        # No owner, attachment, source path or user text in the filename.
        name = stamp.strftime("%Y%m%dT%H%M%S%fZ") + "-" + secrets.token_hex(16)
        folder = Path(directory)
        folder.mkdir(parents=True, exist_ok=True)
        with (folder / (name + ".mp4")).open("xb") as handle:
            handle.write(data)
        metadata = dict(time=stamp.isoformat(), session_id=clip.sid, sequence=clip.sequence,
                        idle=clip.idle, character=clip.character, source=str(source),
                        frames=clip.frames, fps=clip.fps, profile=profile.name,
                        options=profile.options(), bytes=len(data), elapsed_seconds=elapsed)
        with (folder / (name + ".json")).open("x", encoding="utf-8") as handle:
            json.dump(metadata, handle, indent=2, allow_nan=False)
    except Exception as exc:
        # Do not log paths, credentials or exception text from the filesystem.
        LOG.warning("Single stream debug save failed (%s)", type(exc).__name__)


class Renditions:
    def __init__(self, sessions, busy, tela, gpu=None):
        self.sessions, self.busy, self.tela = sessions, busy, tela
        self.pending = {}
        self.retiring = set()
        self.slot = asyncio.Lock()
        self.gpu = gpu or asyncio.Lock()
        self.pipeline = asyncio.Lock()
        self.leases = {}
        self.closing = False
        self.render_interrupted = False
        self.ready = OrderedDict()
        self.tickets = OrderedDict()
        self.completed = OrderedDict()
        self.last_log = {}
        self.debug_directory = os.getenv("H3_DEBUG_SAVE_RENDITION")

    async def render(self, function, *args, **kwargs):
        """Keep NR paused after a render abort until Tela completes a later render.

        DELETE acknowledges removal before the renderer's CUDA work necessarily
        stops. An empty health counter alone must not admit an NR child then.
        Tela serializes its own subsequent render behind that cleanup.
        """
        guarded = serial()
        if guarded:
            self.render_interrupted = True
        result = await function(*args, **kwargs)
        if guarded and not result.get("pending_media"):
            self.render_interrupted = False
        return result

    async def begin(self, s, *, idle=False):
        """Reserve render -> publication -> NR, without reserving an unwatched session."""
        if getattr(s, 'performance_mode', None) == 'game':
            self.cancel_pending(s)
            return
        if not idle:
            for (clip, profile, binding), task in list(self.pending.items()):
                if clip.idle:
                    self.pending.pop((clip, profile, binding), None)
                    self.retiring.add(task)
                    task.cancel()
        while serial(s) and not self.closing:
            try:
                await asyncio.wait_for(self.pipeline.acquire(), .1)
                self.leases[asyncio.current_task()] = s.id
                return
            except asyncio.TimeoutError:
                pass

    def end(self):
        if self.leases.pop(asyncio.current_task(), None) is not None:
            self.pipeline.release()

    async def require(self, s, item, cancelled=lambda: False):
        if getattr(s, 'performance_mode', None) == 'game':
            return True
        perf = item.get("perf")
        clip = Clip.published(s, item) if perf and serial(s) else None
        if clip is None or self.lookup(clip):
            return await self._require(s, item, cancelled)
        started = time.monotonic()
        fields = dict(revision=item.get("revision", s.revision))
        if clip.sequence is not None:
            fields["sequence"] = clip.sequence
        if clip.idle:
            fields["idle"] = clip.idle
        s.emit("quality_diagnostic", **fields, perf=dict(perf, enhancement_pending=True))
        ready = await self._require(s, item, cancelled)
        elapsed = time.monotonic() - started
        perf["enhancement_ms"] = elapsed * 1000
        for key in ("total_s", "request_latency_s"):
            if key in perf:
                perf[key] += elapsed
        perf["enhancement_pending"] = False
        s.emit("quality_diagnostic", **fields, perf=dict(perf))
        return ready

    async def _require(self, s, item, cancelled=lambda: False):
        """Failure pauses this producer. Only a verified copy admits the next render."""
        while serial(s) and not self.closing and not cancelled():
            clip = Clip.published(s, item)
            if clip is None:
                return True  # Explicitly ineligible metadata.
            if self.lookup(clip):
                return True
            result = self.enqueue(s, clip)
            task = self.pending.get((clip, current_profile(s), playback_binding(s)))
            if task is None:
                s.signal.set()
                if result == "pending_full":
                    await asyncio.sleep(.1)
                    continue
                LOG.warning("Experimental serial enhancement paused (%s)", result)
                return False
            try:
                await asyncio.wait([task], timeout=.1)
                if not task.done():
                    continue
                if task.cancelled():
                    continue  # Settings/attachment changed: re-evaluate, never reuse stale work.
                if task.result() != "ready":
                    LOG.warning("Experimental serial enhancement paused (%s)", task.result())
                    if current_profile(s).relay and task.result() not in ("not_current", "render_interrupted"):
                        # Retain the pipeline lease: a failed segment must be
                        # retried before any successor is allowed to render.
                        await asyncio.sleep(2)
                        continue
                    return False
            except asyncio.CancelledError:
                self.cancel_pending(s)
                raise
        return not self.closing and not cancelled()

    def debug_save(self, clip, source, profile, data, elapsed):
        try:
            threading.Thread(target=save_debug_rendition,
                             args=(self.debug_directory, clip, source, profile, data, elapsed),
                             name="rendition-debug-save", daemon=True).start()
        except Exception as exc:
            LOG.warning("Single stream debug save failed (%s)", type(exc).__name__)

    def diagnostic(self, reason, error=None):
        now = time.monotonic()
        if now >= self.last_log.get(reason, 0):
            self.last_log[reason] = now + 30
            action = "waiting" if serial() else "kept raw"
            LOG.info("Single stream %s (%s%s, pending=%d)", action, reason,
                     ", " + type(error).__name__ if error else "", len(self.pending))
        return reason

    def lookup(self, clip):
        # SSE selection is speculative. Explicit selection and delivery verify the digest.
        profile = current_profile(self.sessions.get(clip.sid))
        return next((key for key in reversed(self.ready) if key.clip == clip and key.profile == profile), None)

    def offer(self, s, item):
        # No source reads, waits or unbounded executor submissions at publication.
        profile = current_profile()
        if not profile:
            return
        if not enabled(s):
            return 'off'
        if profile.serial and not s.single_enabled:
            return "off"
        clip = Clip.published(s, item)
        if not clip:
            if not playback_binding(s):
                return self.diagnostic("no_attachment")
            if s.closed or item.get("revision", s.revision) != s.revision:
                return self.diagnostic("not_current")
            return self.diagnostic("unsupported")
        return self.enqueue(s, clip)

    def enqueue(self, s, clip):
        if self.closing:
            return self.diagnostic("shutdown")
        profile = current_profile(s)
        if not enabled(s):
            return "off"
        if not profile.relay and not os.getenv("H3_DLSS5_ROOT"):
            return self.diagnostic("tool")
        binding = playback_binding(s)
        job = (clip, profile, binding)
        if job in self.pending:
            return "processing"
        if self.lookup(clip):
            return "ready"
        if len(self.pending) >= 2:
            return self.diagnostic("pending_full")
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError as exc:
            return self.diagnostic("error", exc)

        def finished(task):
            if self.pending.get(job) is not task:
                self.retiring.discard(task)
                return
            del self.pending[job]
            if not task.cancelled() and clip.current(self.sessions.get(clip.sid), binding):
                name, result = task.get_name(), task.result()
                s.rendition_results.append((name, result))
                if result == "ready" and (key := self.lookup(clip)):
                    self.completed[name] = (binding, key)
                    if len(self.completed) > 12:
                        self.completed.popitem(last=False)
                s.signal.set()

        task = loop.create_task(self.build(clip, binding, time.monotonic() + DEADLINE, profile),
                                name=secrets.token_hex(8))
        self.pending[job] = task
        task.add_done_callback(finished)
        return "processing"

    async def build(self, clip, attachment, deadline, profile):
        def stop_reason():
            if self.closing or stop.is_set():
                return "not_current"
            session = self.sessions.get(clip.sid)
            if (not clip.current(session, attachment) or not enabled(session)
                    or current_profile(session) != profile
                    or (profile.serial and not serial(session))):
                return "not_current"
            if time.monotonic() >= deadline:
                return "deadline"
            if profile.serial and self.render_interrupted:
                return "render_interrupted"
            if profile.serial and clip.idle and any(
                    not x.closed and (x.active_render or x.texts or
                    (x.reply_task and not x.reply_task.done())) for x in self.sessions.values()):
                return "not_current"
            if not profile.serial and self.busy():
                return "busy"

        async def wait_for_gpu():
            while (reason := stop_reason()) == "busy":
                self.diagnostic("busy_wait")
                await asyncio.sleep(min(.1, max(0, deadline - time.monotonic())))
            return reason

        stop = threading.Event()
        started = time.monotonic()
        try:
            async with self.slot, (self.gpu if profile.serial else nullcontext()):
                if profile.serial:
                    deadline = time.monotonic() + (900 if profile.relay else SERIAL_DEADLINE)
                # The producer releases its render lock before waiting for NR.
                if reason := await wait_for_gpu():
                    return self.diagnostic(reason)
                source = await asyncio.to_thread(clip.source, self.sessions[clip.sid])
                # Recheck settings and cancellation after the filesystem lookup.
                if reason := await wait_for_gpu():
                    return self.diagnostic(reason)
                if profile.serial:
                    LOG.info("Serial enhancement start sequence=%s idle=%s t=%.6f",
                             clip.sequence, clip.idle, time.monotonic())
                work = asyncio.create_task(asyncio.to_thread(
                    supervise, source, clip, self.tela, stop, deadline, profile))
                try:
                    while not work.done():
                        if reason := stop_reason():
                            return self.diagnostic(reason)
                        await asyncio.wait([work], timeout=.05)
                finally:
                    if not work.done():
                        stop.set()
                    # A second cancel (hangup during an option edit) must not
                    # release the GPU lock while the supervisor still owns its child.
                    drained = asyncio.gather(work, return_exceptions=True)
                    while not drained.done():
                        try:
                            await asyncio.shield(drained)
                        except asyncio.CancelledError:
                            stop.set()
                if profile.serial:
                    LOG.info("Serial enhancement end sequence=%s idle=%s t=%.6f",
                             clip.sequence, clip.idle, time.monotonic())
                fingerprint, data = work.result()
                if reason := stop_reason():
                    return self.diagnostic(reason)
                # Immutable MP4 bytes, published by one assignment after validation.
                self.ready[CacheKey(clip, fingerprint, profile)] = data
                LOG.info("Single stream ready (%s, %d bytes, %.2f s including queue)",
                         profile.name, len(data), time.monotonic() - started)
                if len(self.ready) > 12:
                    self.ready.popitem(last=False)
                if self.debug_directory:
                    self.debug_save(clip, source, profile, data, time.monotonic() - started)
                return "ready"
        except live_dlss5.Unavailable as exc:
            if not clip.current(self.sessions.get(clip.sid), attachment):
                return self.diagnostic("not_current")
            reason = str(exc)
            return self.diagnostic(reason if reason in ("memory", "gpu", "source") else "error", exc)
        except offline_gpu.YieldGPU as exc:
            return self.diagnostic("deadline" if time.monotonic() >= deadline else "busy", exc)
        except (FileNotFoundError, PermissionError) as exc:
            return self.diagnostic("source", exc)
        except Exception as exc:
            return self.diagnostic("error", exc)
        finally:
            stop.set()

    def cancel_pending(self, s):
        s.rendition_results.clear()
        # Release queue capacity immediately. A retiring supervisor keeps the
        # worker lock until its child exits, even on a rapid off/on cycle.
        for job, task in list(self.pending.items()):
            clip, _, _ = job
            if clip.sid == s.id:
                del self.pending[job]
                self.retiring.add(task)
                task.cancel()

    async def shutdown(self):
        self.closing = True
        tasks = list(self.pending.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, *self.retiring, return_exceptions=True)
        self.ready.clear()
        self.tickets.clear()
        self.completed.clear()

    def files(self, s):
        # A lookahead item can still be JSON-only when its copy finishes.
        # Grant the file through the same attachment checks as a fresh selection.
        files = {}
        if not enabled(s) or owner(accounts.current.get()) != owner(s.account):
            return files
        for name, result in s.rendition_results:
            if result != "ready" or name not in self.completed:
                continue
            binding, key = self.completed[name]
            if (key.clip.current(s, binding) and key in self.ready
                    and key.profile == current_profile(s)):
                files[name] = self.grant(s, key)
        return files

    def select(self, s, item):
        profile = current_profile()
        if s and getattr(s, 'performance_mode', None) == 'game':
            raw = dict(item)
            if raw.get('original_url'):
                raw['url'] = raw['original_url']
            for field in ('original_url', 'rendition', 'bytes', 'single_job', 'single_options',
                          'single_profile', 'single_stream'):
                raw.pop(field, None)
            return dict(raw, single_status='off', single_required=False, enhancement_disabled='game')
        if not profile:
            return item
        item = dict(item, single_stream=True, single_profile=profile.name)
        item.pop('enhancement_disabled', None)
        # Re-selecting previously returned metadata must start from the raw URL.
        if item.get("original_url"):
            item["url"] = item.pop("original_url")
            item.pop("rendition", None)
            item.pop("bytes", None)
        for field in ("single_job", "single_options", "single_status"):
            item.pop(field, None)
        if not s or owner(accounts.current.get()) != owner(s.account) or not lifecycle.current(s):
            return dict(item, single_status=self.diagnostic("not_current"), single_required=bool(profile.serial))
        if profile.serial and not s.single_enabled:
            return dict(item, single_status="off")
        clip = Clip.published(s, item)
        profile = current_profile(s)
        if profile.serial:
            item["single_required"] = True
            item["single_options"] = profile.options()
        key = clip and self.lookup(clip)
        if not key:
            item["single_status"] = self.offer(s, item)
            if item["single_status"] == "unsupported":
                item["single_required"] = False
            if task := self.pending.get((clip, profile, playback_binding(s))):
                item["single_job"] = task.get_name()
            return item
        return dict(item, original_url=item.get("url"), **self.grant(s, key))

    async def resolve(self, s, binding, ref):
        """Read-only history selection. Never wait for the worker or advance playout."""
        if (not enabled() or not s or not lifecycle.current(s) or not binding
                or binding != playback_binding(s) or owner(accounts.current.get()) != owner(s.account)):
            raise HTTPException(404)
        try:
            item = await asyncio.to_thread(published_item, s, ref)
            clip = item and Clip.published(s, item)
            if not clip:
                raise HTTPException(404)
            source = await asyncio.to_thread(clip.source, s)
            key = enabled(s) and self.lookup(clip)
            if key and await asyncio.to_thread(digest, source) != key.sha256:
                self.ready.pop(key, None)
        except (live_dlss5.Unavailable, OSError, ValueError):
            raise HTTPException(404) from None
        if not clip.current(self.sessions.get(s.id), binding):
            raise HTTPException(404)
        return self.select(s, item)

    def grant(self, s, key):
        # Reuse the same opaque URL for repeated snapshots on one attachment.
        ticket = (playback_binding(s), key)
        token = next((t for t in reversed(self.tickets) if self.tickets[t] == ticket), None)
        if token is None:
            token = secrets.token_hex(16)
            self.tickets[token] = ticket
        else:
            self.tickets.move_to_end(token)
        if len(self.tickets) > 256:
            self.tickets.popitem(last=False)
        return dict(url=f"/api/sessions/{s.id}/renditions/{token}.mp4",
                    rendition=key.profile.name, bytes=len(self.ready[key]), fps=key.clip.fps)

    def install(self, app, ranges):
        @app.post("/api/sessions/{sid}/renditions/resolve")
        async def resolve(sid: str, request: Request):
            try:
                body = await request.json()
            except (ValueError, RecursionError):
                raise HTTPException(400, "Invalid clip") from None
            if not isinstance(body, dict):
                raise HTTPException(400, "Invalid clip")
            return await self.resolve(self.sessions.get(sid), body.pop("attachment", None), body)

        @app.post("/api/sessions/{sid}/renditions/options")
        async def configure(sid: str, request: Request):
            # Keep the attachment out of URLs, validation diagnostics and event history.
            try:
                body = await request.json()
            except (ValueError, RecursionError):
                raise HTTPException(400, "Invalid options") from None
            s = self.sessions.get(sid)
            profile = current_profile()
            if (not profile or not profile.serial or not s or not lifecycle.current(s)
                    or owner(accounts.current.get()) != owner(s.account)):
                raise HTTPException(404)
            if (not isinstance(body, dict)
                    or not {"attachment", "revision"} <= body.keys()
                    or body.keys() - {"attachment", "revision", "options", "enabled"}
                    or not ({"options", "enabled"} & body.keys())
                    or ("enabled" in body and type(body["enabled"]) is not bool)):
                raise HTTPException(400, "Invalid options")
            if (not s.attachment or body["attachment"] != s.attachment
                    or type(body["revision"]) is not int or body["revision"] != s.revision):
                raise HTTPException(409, "Attachment or revision changed")
            try:
                if "options" in body:
                    selected_profile = (relay_profile if profile.relay else nr_profile)(body["options"])
                    if selected_profile != current_profile(s):
                        self.cancel_pending(s)
                    if profile.relay:
                        s.single_relay = selected_profile
                    else:
                        s.single_nr = selected_profile
            except live_dlss5.Unavailable:
                raise HTTPException(400, "Invalid options") from None
            if "enabled" in body:
                s.single_enabled = body["enabled"]
                if not s.single_enabled:
                    self.cancel_pending(s)
            s.signal.set()
            result = {"options": current_profile(s).options()}
            if "enabled" in body:
                result["enabled"] = s.single_enabled
            return result

        @app.get("/api/sessions/{sid}/renditions/{token}.mp4")
        async def selected(sid: str, token: str, request: Request, raw: bool = False):
            s = self.sessions.get(sid)
            ticket = self.tickets.get(token)
            if not enabled() or not ticket:
                raise HTTPException(404)
            attachment, key = ticket
            clip = key.clip
            if owner(accounts.current.get()) != clip.owner or not clip.current(s, attachment):
                raise HTTPException(404)
            try:
                source = await asyncio.to_thread(clip.source, s)
            except (live_dlss5.Unavailable, OSError):
                raise HTTPException(404)
            data = self.ready.get(key)
            if not raw and data and enabled(s) and key.profile == current_profile(s):
                try:
                    if await asyncio.to_thread(digest, source) != key.sha256:
                        self.ready.pop(key, None)
                    elif enabled(s) and key.profile == current_profile(s):
                        if not clip.current(self.sessions.get(sid), attachment):
                            raise HTTPException(404)
                        response = ranges(data, request, key.profile.name)
                        response.headers["Cache-Control"] = "private, no-store"
                        return response
                except (OSError, ValueError):
                    # A path changed between approval and hashing. Never open
                    # the unverified replacement through a fallback response.
                    raise HTTPException(404) from None
            if not clip.current(self.sessions.get(sid), attachment):
                raise HTTPException(404)
            # A speculative selection may have raced eviction or replacement.
            # Preserve this transfer and warm the next play of the same clip.
            if not raw and enabled(s) and key.profile == current_profile(s) and key not in self.ready:
                self.enqueue(s, clip)
            if (not raw or current_profile().relay) and current_profile().serial and enabled(s):
                raise HTTPException(503, "Experimental serial enhancement waiting; retry selection", headers={"Retry-After": "1"})
            return FileResponse(source, media_type="video/mp4", headers={"Cache-Control": "private, no-store"})
