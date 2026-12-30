"""Game-only preferences and per-job negotiation with the optional Tela decoder."""
from dataclasses import dataclass
import json
import os
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from . import engine, handoff, storage

FILE = Path(__file__).resolve().parents[1] / 'runtime/game-accel.json'
DEFAULTS = dict(enabled=True, crispvae=True, selflift=False, liteca=False)
UNSUPPORTED = dict(selflift='no_split_sampler', liteca='no_liteca')
SIZES = ('384x640', '640x384')


def load():
    try:
        data = json.loads(FILE.read_bytes())
    except FileNotFoundError:
        return DEFAULTS.copy()
    except (OSError, ValueError):
        return dict.fromkeys(DEFAULTS, False)
    if not isinstance(data, dict) or any(type(data.get(k)) is not bool for k in DEFAULTS):
        return dict.fromkeys(DEFAULTS, False)
    return {key: data[key] for key in DEFAULTS}


def save(changes):
    if (not isinstance(changes, dict) or not changes or changes.keys() - DEFAULTS.keys()
            or any(type(v) is not bool for v in changes.values())):
        raise ValueError('Invalid game acceleration preferences')
    storage.atomic_json(FILE, load() | changes)


def port():
    raw = os.getenv('H3_CRISP_PORT', '')
    if raw.isascii() and raw.isdecimal() and len(raw) <= 5:
        value = int(raw)
        if 1024 <= value <= 65535 and value not in (8870, 8766):
            return value
    return None


def incompatible(size, kind):
    if handoff.DWD or kind != 'latent':
        return 'handoff'
    if size not in SIZES:
        return 'unsupported'
    if not port():
        return 'backend'
    return None


async def probe(tela, health=None):
    target = port()
    if not target or urlsplit(tela).hostname not in ('localhost', '127.0.0.1'):
        return 'backend'
    try:
        async with httpx.AsyncClient(timeout=.35, trust_env=False, verify=False) as client:
            if health is None:
                health = (await client.get(tela + '/health')).raise_for_status().json()
            if (not isinstance(health, dict) or not health.get('ready')
                    or health.get('crisp_v1_port') != target or health.get('dwd_single_pass')):
                return 'backend'
            response = await client.get(f'http://127.0.0.1:{target}/health')
            data = response.raise_for_status().json()
            if not isinstance(data, dict) or data.get('decoder') != 'crisp-v1':
                return 'sidecar'
            return None if data.get('ready') is True else 'vram'
    except (httpx.HTTPError, ValueError):
        return 'sidecar' if health is not None else 'backend'


def requested(settings, key):
    return settings['enabled'] and settings[key]


@dataclass
class Attempt:
    session: object
    version: int
    settings: dict
    reason: str | None

    def current(self):
        return self.session.performance_mode == 'game' and self.session.mode_version == self.version

    def headers(self):
        if not self.current() or self.settings != load():
            self.reason = 'changed'
        if self.reason is None:
            return {'X-H3-Game-Decoder': 'crisp-v1'}
        return {}

    def receipt(self, native):
        result = self.reason or native.get('crisp_v1')
        if result not in ('applied', 'unsupported', 'handoff', 'backend', 'sidecar', 'decode_failed',
                           'vram', 'changed', 'off'):
            result = 'unconfirmed'
        return dict(crispvae=result, **{k: reason if requested(self.settings, k) else 'off'
                                        for k, reason in UNSUPPORTED.items()})


async def plan(session, tela, health, payload):
    if session is None or session.performance_mode != 'game':
        return None
    settings = load()
    if not any(requested(settings, k) for k in ('crispvae', *UNSUPPORTED)):
        return None
    version = session.mode_version
    reason = 'off'
    if settings['crispvae']:
        reason = incompatible(payload.get('size'), payload.get('_handoff'))
        if payload['frames'] not in (100, 107, 124, 141) or 'window_frames' in payload:
            reason = 'unsupported'
        if reason is None:
            reason = await probe(tela, health)
    return Attempt(session, version, settings, reason)


async def status(session, tela):
    reason = incompatible(engine.size(), handoff.mode())
    if not reason and session.performance_mode == 'game':
        reason = await probe(tela)
    settings = load()
    game = session.performance_mode == 'game'
    last = getattr(session, 'last_game_accel', None) if game else None
    if last and last['mode_version'] != session.mode_version:
        last = None
    items = {}
    for key, unavailable in dict(crispvae=reason, **UNSUPPORTED).items():
        wanted = game and requested(settings, key)
        applied = bool(last and last['results'][key] == 'applied')
        items[key] = dict(requested=wanted, available=game and not unavailable, applied_last=applied,
                          reason=unavailable if game else 'mode')
    return dict(mode=session.performance_mode, settings=settings, items=items, last=last)
