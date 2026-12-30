"""Admission for a single Web process. An open tab need not consume GPU time."""

import time
from contextlib import asynccontextmanager
from contextvars import ContextVar

from starlette.responses import Response

from . import lifecycle

# Copied to the supervised export thread by asyncio.to_thread. Independent
# scripts must still pass the ordinary zero-session health check.
reserved = ContextVar("reserved_gpu", default=None)


def activity(s):
    if getattr(s, "closed", False):
        return None
    if (
        getattr(s, "recording", None)
        or getattr(s, "voice_captures", None)
        or getattr(getattr(s, "playout", None), "captures", None)
        or getattr(
            getattr(getattr(s, "game_input", None), "vad", None), "active", False
        )
    ):
        return "recording"
    if (
        lifecycle.foreground(s)
        or getattr(s, "deciding", False)
        or getattr(s, "root_pending", False)
    ):
        return "generating"
    return None


class Priority:
    def __init__(self, studio, sessions, libraries, gpu_lock):
        self.studio = studio
        self.sessions = sessions
        self.libraries = libraries
        self.lock = gpu_lock
        self.owner = None
        self.uploads = 0
        self.waiting = 0

    def reason(self):
        if self.owner:
            return "offlineBusy"
        if self.uploads:
            return "upload"
        if self.studio.takes:
            return "recording"
        if self.libraries.target or lifecycle.switching or lifecycle.starting_at:
            return "engine"
        for s in self.sessions.values():
            reason = activity(s)
            if reason:
                return reason
        if self.lock.locked():
            return "generating"
        return None

    def __call__(self):
        # The holder has both locks. New live work waits behind them.
        return self.reason() if not self.owner or reserved.get() != self.owner else None

    def touch(self):
        for s in self.sessions.values():
            if not s.closed:
                s.last_seen = time.monotonic()

    @asynccontextmanager
    async def hold(self, kind):
        """Enter under lifecycle.lock, always in lifecycle -> render lock order."""
        if self.reason():
            yield False
            return
        async with self.lock:
            self.owner = kind
            token = reserved.set(kind)
            lifecycle.offline = self
            try:
                self.touch()
                yield True
            finally:
                self.touch()
                if any(not s.closed for s in self.sessions.values()):
                    lifecycle.release_at = None
                lifecycle.offline = None
                self.owner = None
                reserved.reset(token)


class Uploads:
    def __init__(self, app, priority):
        self.app, self.priority = app, priority

    async def __call__(self, scope, receive, send):
        path = scope.get("path", "")
        if scope["type"] != "http" or scope["method"] not in ("POST", "PUT", "PATCH"):
            return await self.app(scope, receive, send)
        if path.endswith(("/idle/next", "/refresh")) and (
            self.priority.owner or self.priority.waiting
        ):
            return await Response(status_code=204)(scope, receive, send)
        if not (
            path.startswith("/api/evidence/")
            or path.endswith(
                (
                    "/characters/temp",
                    "/characters/photos",
                    "/command-voiceprint",
                    "/pose-view",
                    "/props",
                    "/preview/upload",
                )
            )
        ):
            return await self.app(scope, receive, send)
        self.priority.uploads += 1
        try:
            return await self.app(scope, receive, send)
        finally:
            self.priority.uploads -= 1
