"""Non-blocking shared Web admission and exclusive offline pose lease."""

import os
from contextlib import contextmanager
from pathlib import Path

LOCK = Path("E:/H3-20261229-director-night/pose-studio/admission.lock")


class Occupied(RuntimeError):
    pass


@contextmanager
def lease(*, exclusive):
    """Windows releases the byte range if its owner exits unexpectedly."""
    try:
        handle = LOCK.open("a+b")
    except OSError as exc:
        raise Occupied("Cannot open admission file") from exc
    with handle:
        try:
            if os.name == "nt":
                import msvcrt

                import pywintypes
                import win32con
                import win32file

                flags = win32con.LOCKFILE_FAIL_IMMEDIATELY
                if exclusive:
                    flags |= win32con.LOCKFILE_EXCLUSIVE_LOCK
                try:
                    win32file.LockFileEx(
                        msvcrt.get_osfhandle(handle.fileno()),
                        flags,
                        0,
                        1,
                        pywintypes.OVERLAPPED(),
                    )
                except pywintypes.error as exc:
                    raise Occupied("GPU admission busy") from exc
            else:
                import fcntl

                fcntl.flock(
                    handle,
                    fcntl.LOCK_NB | (fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH),
                )
        except OSError as exc:
            raise Occupied("GPU admission busy") from exc
        yield
