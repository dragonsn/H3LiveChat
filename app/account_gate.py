"""ASGI access boundary for the public listener, including streaming and voice."""

import asyncio
import html
import logging
import math
import re
from datetime import datetime
from urllib.parse import parse_qs, quote, unquote

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from starlette.requests import HTTPConnection

from . import accounts

NO_STORE = {'Cache-Control': 'private, no-store', 'Referrer-Policy': 'no-referrer'}
LOGIN = '/_gate_login'
LOGOUT = '/_gate_logout'


def store():
    from .server import app
    if not hasattr(app.state, 'accounts'):
        app.state.accounts = accounts.Store()
    return app.state.accounts


def presets():
    """Isolated public text profiles. No reference directories or local uploads."""
    def actor(cid, name, subject, traits):
        return dict(id=cid, name=name, prompt_name=name, prompt_identity=name + ', ' + traits,
                    h3_subject=subject, aliases=[name.split()[0]], image=None, default_language='en',
                    persona='A friendly conversational partner.', visual=traits, initial_fields={})
    return {'nella-vey': actor('nella-vey', 'Nella Vey', 'woman', 'an adult woman with dark wavy hair'),
            'arthur-finch': actor('arthur-finch', 'Arthur Finch', 'man', 'an adult man with short brown hair')}


PUBLIC = presets()


def public_actor(name):
    from . import cast, character_pack
    key = character_pack.normalized(name or '')
    return next((c for c in PUBLIC.values() if key and key in cast.labels(c)), None)


def safe_next(value):
    if not isinstance(value, str) or len(value) > 2048:
        return '/'
    decoded = value
    for _ in range(5):
        if (not decoded.startswith('/') or decoded.startswith('//') or '\\' in decoded
                or 'h3k_' in decoded or not decoded.isprintable() or decoded.startswith('/_gate_')):
            return '/'
        plain = unquote(decoded)
        if plain == decoded:
            return value
        decoded = plain
    return '/'


def login_page(request, message='', status=200, retry=0, target=None):
    zh = request.headers.get('accept-language', 'zh').lower().startswith('zh')
    page = (request.app.state.account_static / 'gate-login.html').read_text('utf8')
    target = safe_next(target or request.query_params.get('next', '/'))
    headers = dict(NO_STORE, **{'Referrer-Policy': 'same-origin', 'Content-Security-Policy': "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'"})
    if retry:
        headers['Retry-After'] = str(retry)
    return HTMLResponse(page.replace('@lang', 'zh' if zh else 'en').replace('@error', html.escape(message))
                        .replace('@next', html.escape(target, quote=True)), status, headers)


def rate_limited(ip, key, now):
    # Bound memory and never retain a credential or trust forwarded addresses.
    buckets = store().attempts
    for tag, limit in ((('ip', ip), 30), (('key', accounts.digest(key)), 10)):
        start, count = buckets.pop(tag, (now, 0))
        if now - start >= 60:
            start, count = now, 0
        buckets[tag] = start, count + 1
        if len(buckets) > 4096:
            buckets.popitem(last=False)
        if count >= limit:
            return True
    return False


def public_engine():
    from . import engine
    from .libraries import libraries
    if libraries.mode != 'public' or libraries.target or engine.REF2VA:
        return False
    cfg = engine.load()
    base = engine.PUBLIC_DEFAULTS['base_model']
    rows = engine.PUBLIC_DEFAULTS['loras']
    return (cfg['base_model'] == base and engine.CHECKPOINT == str(engine.checkpoint_for({'base_model': base}))
            and cfg['loras'] == rows and engine.active_loras == rows)


def engine_view(path):
    from . import engine
    cfg = engine.PUBLIC_DEFAULTS
    base = cfg['base_model']
    bases = [dict(id=base, label=base, default=True, available=True, model_type='t2v')]
    rows = [dict(r, path='default') for r in cfg['loras']]
    if path.endswith('/generation'):
        from . import lifecycle
        return engine.generation_status(lifecycle.ready and public_engine(), cfg)
    if path.endswith('/loras'):
        return dict(count=1, total=1, items=[dict(path='default', name='Default')])
    if path.endswith('/bases'):
        return dict(base_models=bases, base_model=base, scan=dict(running=False))
    data = {**cfg, 'loras': rows, 'comfyui_path': ''}
    return dict(base_models=bases, base_model=base, active_base_model=base, config=data,
                defaults=data, choices={}, comfyui_paths=[], ready=public_engine(), resolution=engine.size())


def library_view():
    from .libraries import libraries
    state = libraries.status()
    available = public_engine()
    occupied = any(s.account['role'] == 'admin' for s in calls())
    problem = ('Administrator in session' if occupied else
               'The public model is unavailable' if not available or state['startup_error'] else None)
    return dict(mode='public', preset=next(iter(PUBLIC)), target=None, serial=state['serial'],
                ready=state['ready'] and not problem, loading=bool(state['loading']), error=None,
                startup_error=problem)


def allowed_guest(path, method, user):
    if path in ('/', '/v2/', '/v2', '/api/account', '/api/version', '/api/health', '/health',
                '/api/characters', '/api/director-tools', '/api/assets', '/api/library', '/characters/characters.json',
                '/characters/motion/manifest.json', '/api/dlss5/live'):
        return method in ('GET', 'HEAD') or path == '/api/library'
    if path.startswith('/static/'):
        return True
    if path == '/api/sessions':
        return method == 'POST'
    if match := re.fullmatch(r'/api/sessions/([0-9a-f]{12})(/.*)?', path):
        sid, suffix = match.groups()
        if not store().owns(sid, user) or any(s.account['role'] == 'admin' for s in calls()):
            return False
        if ((method == 'GET' and re.fullmatch(r'/renditions/[a-f0-9]{32}\.mp4', suffix or ''))
                or (method == 'POST' and suffix == '/renditions/resolve')):
            from .single_stream import enabled
            return enabled()
        if method == 'POST' and suffix == '/renditions/options':
            from .single_stream import current_profile
            profile = current_profile()
            return bool(profile and profile.serial)
        return (suffix is None or suffix in {
            '/resume', '/render-next', '/settings', '/messages', '/cancel', '/hangup', '/events',
            '/telemetry', '/playhead', '/game-accel', '/idle/activity', '/idle/next', '/redraw', '/refresh',
            '/performance-mode', '/full-reset', '/voice', '/dlss5', '/director-duration', '/director-cast',
            '/director-takes', '/camera', '/prompt', '/props', '/recordings'
        } or bool(re.fullmatch(r'/(?:played/\d+|segments/\d+\.mp4|portrait/\d+|props/[a-f0-9]+|recordings/[a-f0-9]+/(?:roll|stop))', suffix)))
    if match := re.fullmatch(r'/media/([a-f0-9]{12})/[\w-]+\.(?:mp4|png|jpg|webp)', path):
        return store().owns(match[1], user)
    if match := re.fullmatch(r'/media/einstein-idle/(arthur-finch|nella-vey)/([a-f0-9]{24})\.(?:mp4|tail\.png)', path):
        from . import idle
        return bool(idle.cached(match[2], match[1]))
    # Recording downloads have a separate account-bound owner check.
    return bool(re.fullmatch(r'/api/recordings(?:/[a-f0-9]+(?:/video|/clips/\d+)?)?', path) and method == 'GET')


def calls():
    from . import server
    return [s for s in server.sessions.values() if not s.closed and getattr(s, 'account', None)]


async def evict(reason='admin_takeover', kid=None):
    from . import server
    victims = [s for s in calls() if s.account['role'] == 'guest' and (not kid or kid == s.account['id'])]
    if reason == 'admin_takeover':
        for key in {s.account['id'] for s in victims}:
            store().end(key)
    await asyncio.gather(*(server.close_session(s.id, reason) for s in victims))
    return len(victims)


async def reap():
    from . import server
    available = None
    for s in calls():
        if s.account['role'] == 'guest' and available is None:
            available = public_engine()
        if not store().authenticate_hash(s.auth_hash):
            await server.close_session(s.id, 'access_ended')
        elif s.account['role'] == 'guest' and not available:
            await server.close_session(s.id, 'profile_changed')


async def watch():
    while True:
        await asyncio.sleep(1)
        if calls():
            try:
                await reap()
            except Exception:
                logging.getLogger(__name__).exception('Account expiry check failed')


class Gate:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope['type'] not in ('http', 'websocket'):
            return await self.app(scope, receive, send)
        req = HTTPConnection(scope)
        host = req.headers.get('host', '')
        path = scope['path']
        ws = scope['type'] == 'websocket'
        method = scope.get('method', 'WS')
        admin = path == '/api/admin' or path.startswith('/api/admin/')
        public = host.endswith(':8444')
        token = req.cookies.get(accounts.COOKIE, '')

        async def reply(status, detail, data=None):
            if ws:
                return await send(dict(type='websocket.close', code=4403 if status == 403 else 4401))
            await JSONResponse(data if data is not None else dict(detail=detail), status, NO_STORE)(scope, receive, send)

        if len(req.headers.getlist('host')) != 1:
            return await reply(400, 'Invalid host')
        if not public:
            if admin or path in (LOGIN, LOGOUT, '/api/account'):
                return await reply(403, 'Public login required')
            return await self.app(scope, receive, send)
        if method not in ('GET', 'HEAD') or ws or path == LOGOUT:
            origin = req.headers.get('origin')
            if (origin and origin.lower() != 'https://' + host.lower()) or req.headers.get('sec-fetch-site') == 'cross-site':
                return await reply(403, 'Invalid origin')
        if path in (LOGIN, LOGOUT):
            return await self.app(scope, receive, send)
        user = store().authenticate(token)
        if admin and (not user or user['role'] != 'admin'):
            return await reply(403, 'Administrator required')
        if not user:
            navigation = req.headers.get('sec-fetch-mode', 'navigate') == 'navigate'
            if not ws and navigation and method in ('GET', 'HEAD') and (path in ('/', '/v2/', '/v2') or (
                    (req.headers.get('sec-fetch-mode') == 'navigate' or 'text/html' in req.headers.get('accept', ''))
                    and not path.startswith(('/api/', '/media/', '/static/', '/characters/')))):
                target = safe_next(path + ('?' + req.url.query if req.url.query else ''))
                return await RedirectResponse(LOGIN + '?next=' + quote(target, safe=''), 303, NO_STORE)(scope, receive, send)
            return await reply(401, 'Login required')
        who = accounts.current.set(user)
        try:
            if user['role'] == 'admin':
                sid = re.match(r'/api/sessions/([a-f0-9]{12})(?:/|$)', path)
                if sid and not store().owns(sid[1], user):
                    return await reply(404, 'Unknown conversation')
            if user['role'] == 'guest':
                if path in ('/api/engine', '/api/engine/loras', '/api/engine/bases', '/api/engine/generation') and method == 'GET':
                    return await reply(200, '', engine_view(path))
                if path == '/api/library' and method == 'GET':
                    return await reply(200, '', library_view())
                if not allowed_guest(path, method, user):
                    return await reply(404 if path.endswith('/resume') else 403, 'Access restricted')
                if path.startswith('/api/sessions') and not public_engine():
                    return await reply(409, 'The public model is unavailable')
            async def private_send(event):
                if event['type'] == 'http.response.start':
                    from starlette.datastructures import MutableHeaders
                    MutableHeaders(scope=event)['cache-control'] = 'private, no-store'
                await send(event)

            async def run():
                if not (ws or path.endswith('/events')):
                    return await self.app(scope, receive, private_send)
                # Stream connections may remain open beyond cookie expiry.
                task = asyncio.create_task(self.app(scope, receive, private_send))
                try:
                    while not task.done():
                        await asyncio.wait([task], timeout=2)
                        if not task.done() and not store().authenticate(token):
                            await reap()
                            await asyncio.wait([task], timeout=.5)
                            if not task.done():
                                task.cancel()
                                if ws:
                                    await send(dict(type='websocket.close', code=4401))
                            return
                    await task
                finally:
                    if not task.done():
                        task.cancel()
                    await asyncio.gather(task, return_exceptions=True)

            await run()
        finally:
            accounts.current.reset(who)


def require_admin():
    if (accounts.current.get() or {}).get('role') != 'admin':
        raise HTTPException(403, 'Administrator required')


def options(body, allowed):
    if body.keys() - set(allowed):
        raise HTTPException(400, 'Unexpected setting')
    result = dict(body)
    if 'guest_session_minutes' in result:
        result['minutes'] = result.pop('guest_session_minutes')
    return result


def checked(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except (ValueError, TypeError, OverflowError):
        raise HTTPException(400, 'Invalid account settings') from None


def page(renderer, path, headers):
    user = accounts.current.get()
    if not user:
        return renderer(path, headers=headers)
    rendered = renderer(path, headers=headers) if user['role'] == 'admin' else None
    markup = rendered.body.decode('utf8') if isinstance(rendered, HTMLResponse) else path.read_text('utf8')
    tags = (f'<meta name="h3-role" content="{user["role"]}">'
            '<link rel="stylesheet" href="/static/accounts.css">'
            '<script src="/static/accounts.js"></script>')
    return HTMLResponse(markup.replace('<head>', '<head>' + tags, 1), headers=headers)


def check_identity(text):
    from . import lead_switch, system_commands
    name = lead_switch.known_assignment(text) or lead_switch.match(text)
    hint = system_commands.assignment_hint(text)
    match = re.fullmatch(r'(?:please\s+)?(?:add|cast|replace)\s+(.+?)\s+(?:as|to|in)\s+(?:slot\s+)?[mf][12][.!]?', text.strip(), re.I)
    for value in (name, hint and hint['name'], match and match[1]):
        if value and not public_actor(value):
            raise HTTPException(403, 'Choose a public preset')


async def admission(request: Request):
    """Serialize public call creation after parsing the body, never while a client is uploading."""
    user = accounts.current.get()
    if not user:
        yield
        return
    async with request.app.state.account_admission:
        if not store().authenticate_hash(user['auth_hash']):
            raise HTTPException(401, 'Login required')
        if user['role'] == 'guest':
            if any(s.account['role'] == 'admin' for s in calls()):
                raise HTTPException(409, 'Administrator in session')
            if not public_engine():
                raise HTTPException(409, 'The public model is unavailable')
        yield


async def profile_write(request: Request):
    """Drain public guest work before changing shared model or adapter settings."""
    body = await request.body()
    if request.url.path.endswith('/config') and body:
        data = await request.json()
        if not isinstance(data, dict) or not data.keys() & {'base_model', 'loras', 'startup_preset', 'comfyui_path'}:
            yield
            return
    async with request.app.state.account_admission:
        await evict(reason='profile_changed')
        yield


async def join():
    user = accounts.current.get()
    if user and user['role'] == 'admin':
        await evict()


async def check_preferences(request, model):
    if accounts.guest():
        data = await request.json()
        if data.keys() - model.model_fields.keys() or data.get('library') not in (None, 'public') or data.get('portrait_hash'):
            raise HTTPException(403, 'Public preset settings only')


def install(app, root):
    from . import server
    app.state.account_static = root / 'static'
    app.state.account_admission = asyncio.Lock()
    app.add_middleware(Gate)

    @app.on_event('startup')
    async def start():
        app.state.account_watch = asyncio.create_task(watch())

    @app.on_event('shutdown')
    async def stop():
        task = app.state.account_watch
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)

    @app.api_route(LOGIN, methods=['GET', 'POST'])
    async def login(request: Request):
        zh = request.headers.get('accept-language', 'zh').lower().startswith('zh')
        if request.method == 'GET':
            reason = request.query_params.get('reason')
            messages = {
                'admin_takeover': ('管理员已接管本次通话，请在冷却结束后重新登录。', 'An administrator took over. Sign in again after the cooldown.'),
                'access_ended': ('访问已结束，请重新登录。', 'Access ended. Please sign in again.')}
            return login_page(request, messages.get(reason, ('', ''))[not zh])
        raw = bytearray()
        async for chunk in request.stream():
            if len(raw) + len(chunk) > 8192:
                return login_page(request, 'Invalid request', 400)
            raw.extend(chunk)
        fields = parse_qs(raw.decode('utf8', 'replace'))
        key = fields.get('key', [''])[0].strip()
        target = safe_next(fields.get('next', ['/'])[0])
        db = store()
        if rate_limited(request.client.host if request.client else '-', key, db.clock()):
            return login_page(request, '尝试过多，请稍后再试。' if zh else 'Too many attempts. Try again shortly.', 429, 60, target)
        try:
            token, ttl = db.login(key)
        except accounts.Denied as exc:
            if exc.until:
                wait = max(1, math.ceil(exc.until - db.clock()))
                when = datetime.fromtimestamp(exc.until, accounts.zone(db.configure()['timezone'])).strftime('%Y-%m-%d %H:%M:%S %Z')
                minutes = math.ceil(wait / 60)
                message = (f'冷却中，还需 {minutes} 分钟。可登录时间 {when}' if zh else
                           f'Cooldown active. Try again in {minutes} min at {when}.')
                return login_page(request, message, 429, wait, target)
            return login_page(request, '密钥无效、已过期或已撤销。' if zh else 'Invalid, expired or revoked key.', 401, target=target)
        response = RedirectResponse(target, 303, NO_STORE)
        response.set_cookie(accounts.COOKIE, token, max_age=ttl, httponly=True, secure=True, samesite='lax')
        return response

    @app.api_route(LOGOUT, methods=['GET', 'POST'])
    async def logout(request: Request):
        store().logout(request.cookies.get(accounts.COOKIE, ''))
        await reap()
        response = RedirectResponse(LOGIN, 303, NO_STORE)
        response.delete_cookie(accounts.COOKIE, secure=True, httponly=True, samesite='lax')
        return response

    @app.get('/api/account')
    async def account():
        user = accounts.current.get()
        return dict(role=user['role'], deadline=user['deadline'])

    router = APIRouter(prefix='/api/admin', dependencies=[Depends(require_admin)])

    @router.get('/keys')
    async def keys():
        return store().list()

    @router.post('/keys')
    async def create(body: dict):
        return checked(store().create, **options(body, ('role', 'label', 'expires', 'guest_session_minutes')))

    @router.patch('/keys/{kid}')
    async def edit(kid: str, body: dict):
        checked(store().edit, kid, **options(body, ('expires', 'guest_session_minutes')))
        await reap()
        return dict(ok=True)

    @router.delete('/keys/{kid}')
    async def revoke(kid: str):
        checked(store().edit, kid, revoke=True)
        await reap()
        return dict(ok=True)

    @router.get('/settings')
    async def settings():
        return store().configure()

    @router.patch('/settings')
    async def configure(body: dict):
        return checked(store().configure, body)

    @router.get('/sessions')
    async def active():
        return [dict(id=s.id, role=s.account['role'], key_id=s.account['id'],
                     mode=s.performance_mode) for s in calls()]

    @router.post('/terminate', dependencies=[Depends(admission)])
    async def terminate(sid: str | None = None):
        key = None
        if sid is not None:
            victim = next((s for s in calls() if s.id == sid and s.account['role'] == 'guest'), None)
            if not victim:
                raise HTTPException(404, 'No such guest conversation')
            key = victim.account['id']
        return dict(closed=await evict(kid=key))

    @router.post('/takeover', dependencies=[Depends(admission)])
    async def takeover():
        await evict()
        own = next((s for s in calls() if s.account['id'] == accounts.current.get()['id']), None)
        if own:
            return dict(id=own.id, library=own.library)
        return await server.create_session(server.NewSession())

    app.include_router(router)
