"""Read-only admission checks for optional local offline GPU tools."""
from contextlib import contextmanager
import os
import subprocess
import time
import uuid

import httpx

from .gpu_guard import device_metrics


class YieldGPU(RuntimeError):
    """The offline job must release the device."""


@contextmanager
def worker_scope():
    """Serialize local neural jobs and bind the actual interpreter to this supervisor."""
    import win32api
    import win32event
    import win32job
    import winerror

    lock = win32event.CreateMutex(None, False, r"Local\H3LiveChat-Offline-NR")
    try:
        if win32api.GetLastError() == winerror.ERROR_ALREADY_EXISTS:
            raise YieldGPU("Another H3 offline neural export is running")
        name = "Local\\H3LiveChat-NR-" + uuid.uuid4().hex
        job = win32job.CreateJobObject(None, name)
        try:
            kind = win32job.JobObjectExtendedLimitInformation
            info = win32job.QueryInformationJobObject(job, kind)
            info["BasicLimitInformation"]["LimitFlags"] |= win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            win32job.SetInformationJobObject(job, kind, info)
            yield dict(os.environ, H3_NR_JOB=name)
        finally:
            job.Close()
    finally:
        lock.Close()


def join_worker_scope():
    """A venv can spawn an interpreter behind a launcher. Join before loading D3D."""
    import win32api
    import win32job

    name = os.environ.pop("H3_NR_JOB", None)
    if not name:
        raise YieldGPU("Use the supervised app.dlss5 entry point")
    job = win32job.OpenJobObject(win32job.JOB_OBJECT_ASSIGN_PROCESS, False, name)
    try:
        win32job.AssignProcessToJobObject(job, win32api.GetCurrentProcess())
    finally:
        job.Close()


def read_health(client, endpoint):
    try:
        data = client.get(endpoint).raise_for_status().json()
    except (httpx.HTTPError, ValueError) as error:
        raise YieldGPU(f"GPU work stopped. Health check failed at {endpoint} ({type(error).__name__})") from error
    if not isinstance(data, dict):
        raise YieldGPU(f"Unexpected health response at {endpoint}")
    return data


def check_idle(client, minimum_mib, *, check_queue=True):
    health = read_health(client, "http://127.0.0.1:8870/api/health")
    count = health.get("active_sessions")
    from .gpu_priority import reserved
    admitted = reserved.get() == 'export' and health.get('gpu_owner') == 'export'
    if type(count) is not int or count < 0 or (count and not admitted):
        raise YieldGPU(f"Live active_sessions must be zero, got {count!r}")
    # The local lifecycle releases its engine when the keep-warm interval
    # expires. Only accept an explicit sleep report for the known local URL.
    engine = health.get("tela")
    sleeping = (isinstance(engine, dict) and engine.get("sleeping") is True
                and engine.get("ok") is False and engine.get("base") == "http://127.0.0.1:8766")
    if check_queue and not sleeping:
        tela = read_health(client, "http://127.0.0.1:8766/health")
        if (tela.get("ready") is not True or tela.get("jobs_in_progress") != 0
                or tela.get("jobs_queued") != 0 or tela.get("residency", {}).get("degraded_reason")):
            raise YieldGPU("Tela is busy, degraded or unavailable")
    metrics = device_metrics()
    if not metrics:
        raise YieldGPU("Expected exactly one NVML device")
    _, used, total = metrics
    if total - used < minimum_mib:
        raise YieldGPU(f"Only {total-used} MiB free, need {minimum_mib} MiB")
    return used, total


def monitor(child, client, timeout, reserve_mib, completed=None, stop=None, tick=None):
    """Own just this child. Terminate it even if a health read fails or Ctrl+C arrives."""
    start = time.monotonic()
    peak = samples = 0
    closing = None
    try:
        while True:
            if stop and stop.is_set():
                raise YieldGPU("Offline worker cancelled")
            used, _ = check_idle(client, reserve_mib)
            peak = max(peak, used)
            samples += 1
            if tick:
                tick()
            if completed and completed.with_suffix(".error").exists():
                raise RuntimeError("Offline worker reported a failure")
            if completed and completed.is_file():
                closing = closing or time.monotonic()
                if time.monotonic() - closing > 3:
                    return dict(peak_card_mib=peak, samples=samples, seconds=time.monotonic()-start,
                                shutdown_timeout=True)
            elif time.monotonic() - start >= timeout:
                raise YieldGPU("Offline GPU worker timed out")
            try:
                code = child.wait(timeout=0.1)
            except subprocess.TimeoutExpired:
                continue
            if code:
                raise RuntimeError(f"Offline GPU worker failed (exit {code})")
            return dict(peak_card_mib=peak, samples=samples, seconds=time.monotonic()-start)
    finally:
        if child.poll() is None:
            child.kill()
            child.wait()


def guarded_worker(command, minimum_mib, timeout=1800, reserve_mib=2048, completed=None, stop=None, tick=None,
                   *, offline_dir=None):
    with worker_scope() as env, httpx.Client(timeout=0.5, trust_env=False) as client:
        check_idle(client, minimum_mib)
        if stop and stop.is_set():
            raise YieldGPU("Cancelled before worker start")
        if offline_dir is not None:
            env.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HOME=str(offline_dir / "hf"),
                       TORCH_HOME=str(offline_dir / "torch"))
        child = subprocess.Popen(command, env=env, cwd=offline_dir, creationflags=subprocess.CREATE_NO_WINDOW)
        return monitor(child, client, timeout, reserve_mib, completed, stop, tick)
