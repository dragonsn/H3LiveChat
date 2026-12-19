"""One configured provider for the joint reply/performance contract."""
import os
from urllib.parse import urlsplit
import httpx
from .config import load
load()
_clients={}

def configuration(url=None):
    url=(url or os.getenv('H3_LLM_URL','http://127.0.0.1:8871/v1')).rstrip('/')
    p=urlsplit(url)
    if p.scheme not in ('http','https') or not p.hostname or p.username or p.password or p.query:
        raise ValueError('模型地址必须是无凭据、无查询参数的 HTTP(S) 地址')
    return url,os.getenv('H3_LLM_MODEL','local')

def fallback(url=None):
    target=os.getenv('H3_LLM_FALLBACK_URL','').strip()
    if not target:return None
    target=target.rstrip('/')
    p=urlsplit(target)
    if p.scheme not in ('http','https') or not p.hostname:
        return None
    return target,os.getenv('H3_LLM_FALLBACK_MODEL','deepseek-chat')

def client(url):
    cloud=urlsplit(url).scheme=='https';proxy=os.getenv('H3_LLM_PROXY')
    signature=(url,cloud,proxy)
    if signature not in _clients:
        # Keep the connection across actual video playback and user think time.
        _clients[signature]=httpx.AsyncClient(timeout=35,trust_env=cloud,proxy=proxy,
                                             limits=httpx.Limits(keepalive_expiry=90))
    return _clients[signature]

async def close():
    for c in _clients.values():await c.aclose()
    _clients.clear()
