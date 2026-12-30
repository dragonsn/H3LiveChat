"""Opt-in, same-origin bridge to the local pose worker. No general URL relay."""

import json
import os
import re
import time
from pathlib import Path

import httpx
from fastapi import Request
from fastapi.responses import HTMLResponse, JSONResponse, Response, StreamingResponse
from starlette.background import BackgroundTask

from . import pose_admission
from .pose_gate import Occupied, lease

BACKEND = "http://127.0.0.1:8896/"
PREFIX = "/pose-studio/"
ID = r"[a-f0-9]{32}"
FILES = r"(?:(?:result|place)\.mp4|(?:target|overlay|pose|depth|key|f(?:[0-6]\d|7[0-2]))\.png|params\.json)"
GET = re.compile(
    rf"(?:|health|ui/(?:app\.js|style\.css|help\.html)|preset/(?:raised|hug|fight|wrestle)|jobs/{ID}|files/{ID}/{FILES})",
    re.ASCII,
)
POST = re.compile(rf"(?:preview/(?:raised|hug|fight|wrestle|upload)|jobs/{ID})")
ENTRY = """<link rel="stylesheet" href="/pose-studio/ui/panel.css">
<script defer src="/pose-studio/ui/panel.js"></script>"""
BUTTON = """<button id="poseStudioEntry" type="button" aria-haspopup="dialog" aria-controls="poseStudioPanel">姿势与冻结 <small>实验</small></button>"""
PANEL = """<dialog id="poseStudioPanel" aria-labelledby="poseStudioTitle">
<div class="pose-bar">
  <strong id="poseStudioTitle">姿势与冻结</strong><small>实验</small>
  <select id="poseHistory" aria-label="本机最近镜头"><option value="">最近镜头</option></select>
  <button id="poseClose" type="button" autofocus>返回导演 <span aria-hidden="true">×</span></button>
</div>
<iframe title="姿势与冻结工作区" id="poseWorkspace" referrerpolicy="no-referrer"></iframe>
</dialog>"""
OFFLINE = """<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>姿势与冻结</title><main style="margin:12vh auto;max-width:33em;padding:20px;font:16px/1.8 system-ui"><h2>姿势与冻结（实验）暂时离线</h2><p>请联系工作站管理员启动姿势服务。管理员可在夜间工作区运行 <code>python scripts/pose_service.py start --loopback</code>。原任务会保留。</p><a href="./">重新连接</a> · <a href="/">返回通话</a></main></html>"""


def panel_offline():
    return HTMLResponse(
        '<p lang="zh-CN" style="color:white;padding:20px">姿势服务暂时离线。'
        '<a style="color:aquamarine" href="./panel">重新连接</a></p>',
        status_code=503,
        headers={
            "Cache-Control": "no-store",
            "Content-Security-Policy": "frame-ancestors 'self'",
        },
    )


def page(path, headers):
    html = path.read_text(encoding="utf-8")
    if os.getenv("H3_POSE_INLINE") != "1":
        return HTMLResponse(html, headers=headers)
    return HTMLResponse(
        html.replace("</head>", ENTRY + "</head>", 1)
        .replace('<strong id="roleName">', BUTTON + '<strong id="roleName">', 1)
        .replace("</body>", PANEL + "</body>", 1),
        headers=headers,
    )


class Admission:
    """Hold shared access across Web admission. Active sessions outlive the HTTP call."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        path = scope.get("path", "")
        if (
            scope["type"] != "http"
            or not path.startswith("/api/")
            or (
                scope["method"] in ("GET", "HEAD")
                and not path.startswith(("/api/sessions", "/api/director"))
            )
        ):
            return await self.app(scope, receive, send)
        priority = getattr(scope["app"].state, "priority", None)
        # EventSource stays open after the last render. It only reads published events.
        if (
            priority
            and scope["method"] == "GET"
            and re.fullmatch(r"/api/sessions/[0-9a-f]{12}/events", path)
        ):
            return await self.app(scope, receive, send)
        if (
            priority
            and priority.owner == "pose"
            and (
                path == "/api/sessions"
                or re.fullmatch(r"/api/sessions/[0-9a-f]{12}/resume", path)
            )
        ):
            return await self.app(scope, receive, send)
        try:
            with lease(exclusive=False):
                return await self.app(scope, receive, send)
        except Occupied:
            await JSONResponse(
                {"detail": "姿势镜头正在生成，显卡暂时占用，请稍后再试。"},
                status_code=409,
            )(scope, receive, send)


def error(reason, code=409):
    return JSONResponse(
        {"ok": False, "detail": reason},
        status_code=code,
        headers={"Cache-Control": "no-store"},
    )


async def bounded(request, limit):
    body = bytearray()
    async for part in request.stream():
        if len(part) + len(body) > limit:
            return None
        body.extend(part)
    return bytes(body)


async def upstream(method, path, body, headers):
    client = httpx.AsyncClient(
        timeout=httpx.Timeout(100, connect=1.5), trust_env=False, follow_redirects=False
    )
    try:
        response = await client.send(
            client.build_request(method, BACKEND + path, headers=headers, content=body),
            stream=True,
        )
    except BaseException:
        await client.aclose()
        raise

    async def close():
        await response.aclose()
        await client.aclose()

    return response, close


async def forward(request, path, control):
    writing = request.method == "POST"
    if not writing and path in ("ui/panel.css", "ui/panel.js"):
        return Response(
            Path(__file__).with_name("pose_" + path[3:]).read_bytes(),
            media_type="text/css" if path.endswith(".css") else "text/javascript",
            headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
        )
    embedded = not writing and path == "panel"
    if embedded:
        path = ""
    if not (POST if writing else GET).fullmatch(path):
        return error("unknown", 404)
    headers = {"Accept-Encoding": "identity"}
    body = b""
    if not writing and path in getattr(control, "waiting", {}):
        status = control.waiting[path]
        return JSONResponse(
            dict(status, age=max(0, int(time.time() - status["updated"]))),
            headers={"Cache-Control": "no-store"},
        )
    if writing:
        if request.headers.get("x-h3") != "studio" or request.headers.get(
            "sec-fetch-site"
        ) not in (None, "same-origin", "none"):
            return error("origin", 403)
        body = await bounded(request, 10 * 1024**2 if path == "preview/upload" else 512)
        if body is None:
            return error("size", 413)
        headers["X-H3"] = "studio"
        if path.startswith("jobs/"):
            blocked = await control.blocked()
            if hasattr(control, "waiting") or blocked in ("standby", "check"):
                try:
                    data = json.loads(body)
                except ValueError:
                    return error("options", 400)
                try:
                    reason = await control.submit(path, data)
                except (httpx.HTTPError, ValueError):
                    return error("offline", 503)
                except TimeoutError:
                    return error("resource")
                except (Occupied, OSError, RuntimeError):
                    return error(control.foreground() or "engine")
                if reason:
                    return error(reason, 400 if reason == "options" else 409)
                return JSONResponse({"ok": True}, headers={"Cache-Control": "no-store"})
            if blocked:
                return error(blocked)
    elif path.startswith("files/") and "range" in request.headers:
        value = request.headers["range"]
        if not re.fullmatch(r"bytes=(?:\d{1,14}-\d{0,14}|-\d{1,14})", value, re.ASCII):
            return error("range", 416)
        headers["Range"] = value
    try:
        r, close = await upstream(request.method, path, body, headers)
    except httpx.HTTPError:
        if embedded:
            return panel_offline()
        if path == "":
            return HTMLResponse(
                OFFLINE, status_code=503, headers={"Cache-Control": "no-store"}
            )
        return error("offline", 503)
    if embedded and (
        r.status_code != 200
        or not r.headers.get("content-type", "").startswith("text/html")
    ):
        await close()
        return panel_offline()
    if path == "health" or r.status_code >= 500 or 300 <= r.status_code < 400:
        try:
            if path == "health" and r.status_code == 200:
                await r.aread()
                status = r.json()
                if (
                    status.get("ok") is True
                    and status.get("bridge") == 1
                    and type(status.get("pending")) is int
                ):
                    return JSONResponse(
                        {
                            "ok": True,
                            "pending": status["pending"],
                            "blocked": await control.blocked(),
                            "recovery_failed": control.failed,
                        },
                        headers={"Cache-Control": "no-store"},
                    )
        except (httpx.HTTPError, ValueError, AttributeError):
            pass
        finally:
            await close()
        return error("offline", 503)
    allowed = {
        "content-type",
        "content-length",
        "content-range",
        "accept-ranges",
        "content-disposition",
        "content-security-policy",
        "x-content-type-options",
        "referrer-policy",
    }
    fields = {k: v for k, v in r.headers.items() if k.lower() in allowed}
    fields["Cache-Control"] = "no-store"

    if embedded:
        try:
            html = (await r.aread()).decode("utf-8")
            html = re.sub(r"<header>.*?</header>", "", html, count=1, flags=re.DOTALL)
            html = html.replace(
                "</head>", '<link rel="stylesheet" href="./ui/panel.css"></head>', 1
            )
            fields.pop("content-length", None)
            # Only this fixed document may be embedded. Keep the standalone CSP intact.
            fields["content-security-policy"] = (
                "default-src 'self'; img-src 'self' blob:; frame-ancestors 'self'; "
                "object-src 'none'; base-uri 'none'; form-action 'none'"
            )
            return HTMLResponse(html, headers=fields)
        except (httpx.HTTPError, UnicodeDecodeError):
            return panel_offline()
        finally:
            await close()

    # The loopback service also serves the previous Web version. Scope the
    # admission UI to this gateway, without updating the running worker.
    if r.status_code == 200 and path in ("ui/app.js", "ui/help.html"):
        try:
            content = await r.aread()
            fields.pop("content-length", None)
            if path == "ui/app.js":
                content += (
                    b"\n" + Path(__file__).with_name("pose_admission.js").read_bytes()
                )
            else:
                content = content.replace(
                    "若提示保温，可确认释放本机空闲引擎，下次通话需要重新加载。其他通话或导出进行中时，请稍后再试。".encode(),
                    "生成时自动释放空闲待机引擎，无需等保温结束。正在生成、录制或上传时会排队，完成后自动开始。".encode(),
                )
            return Response(content, headers=fields)
        finally:
            await close()

    async def data():
        try:
            async for chunk in r.aiter_raw():
                yield chunk
        finally:
            await close()

    return StreamingResponse(
        data(),
        status_code=r.status_code,
        headers=fields,
        background=BackgroundTask(close),
    )


def install(app, sessions, lifecycle, studio, libraries, gpu_lock):
    app.add_middleware(Admission)

    from .pose_queue import Queue

    app.state.priority = getattr(studio, "priority", None)
    admission = Queue if app.state.priority is not None else pose_admission.Admission
    control = admission(lifecycle, sessions, studio, libraries, gpu_lock, BACKEND)
    app.state.pose_busy = control.busy
    app.state.pose_control = control

    @app.api_route(
        PREFIX + "{path:path}", methods=["GET", "POST"], include_in_schema=False
    )
    async def gateway(request: Request, path: str):
        return await forward(request, path, control)
