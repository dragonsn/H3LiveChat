"""Persistent public access keys. Neither API keys nor cookie values are stored."""

from collections import OrderedDict
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
import hashlib
import hmac
import json
import math
import os
import secrets
import sqlite3
import time

current = ContextVar('h3_account', default=None)
DEFAULTS = dict(guest_session_minutes=15, cooldown_base=15, cooldown_multiplier=2,
                cooldown_max=240, timezone='Asia/Shanghai')
ADMIN_TTL = 30 * 86400
COOKIE = '__Host-h3gate'


def guest():
    return (current.get() or {}).get('role') == 'guest'


def guest_scope():
    """Separate guest idle files and recordings from both owner and other guest windows."""
    return digest('guest:' + current.get()['window']) if guest() else None


def location():
    return Path(os.environ.get('H3_ACCOUNTS_DB') or
                Path(__file__).resolve().parents[1] / 'runtime/private/accounts.sqlite3')


def digest(text):
    return hashlib.sha256(text.encode('utf8')).hexdigest()


def zone(name):
    try:
        return ZoneInfo(name)
    except ZoneInfoNotFoundError:
        # Windows may lack the IANA database.
        if name in ('Asia/Shanghai', 'UTC'):
            return timezone(timedelta(hours=8 if name == 'Asia/Shanghai' else 0))
        raise ValueError('Unknown time zone') from None


class Denied(Exception):
    def __init__(self, reason, until=0):
        self.reason, self.until = reason, until


class Store:
    def __init__(self, path=None, clock=time.time):
        self.path = Path(path or location())
        self.clock = clock
        self.attempts = OrderedDict()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS keys(
                  id TEXT PRIMARY KEY, hash TEXT UNIQUE NOT NULL, role TEXT NOT NULL,
                  label TEXT NOT NULL, created REAL NOT NULL, expires REAL, revoked REAL,
                  minutes INTEGER, last_used REAL, uses INTEGER DEFAULT 0,
                  day TEXT, daily INTEGER DEFAULT 0, window_id TEXT, ends REAL, next_at REAL);
                CREATE TABLE IF NOT EXISTS tokens(
                  hash TEXT PRIMARY KEY, kid TEXT, window_id TEXT, deadline REAL);
                CREATE INDEX IF NOT EXISTS token_key ON tokens(kid);
                CREATE TABLE IF NOT EXISTS config(id INTEGER PRIMARY KEY, body TEXT);
                CREATE TABLE IF NOT EXISTS calls(sid TEXT PRIMARY KEY, kid TEXT, window_id TEXT);
            """)

    @contextmanager
    def db(self, write=False):
        db = sqlite3.connect(self.path, timeout=3)
        db.row_factory = sqlite3.Row
        try:
            with db:
                if write:
                    db.execute('BEGIN IMMEDIATE')
                yield db
        finally:
            db.close()

    @staticmethod
    def settings(db):
        row = db.execute('SELECT body FROM config WHERE id=1').fetchone()
        return DEFAULTS | (json.loads(row[0]) if row else {})

    def configure(self, changes=None):
        with self.db(changes is not None) as db:
            cfg = self.settings(db)
            if changes is not None:
                cfg.update(changes)
                if cfg.keys() != DEFAULTS.keys() or not isinstance(cfg['timezone'], str):
                    raise ValueError('Invalid settings')
                zone(cfg['timezone'])
                for k, limit in [('guest_session_minutes', 1440), ('cooldown_base', 10080),
                                 ('cooldown_multiplier', 16), ('cooldown_max', 10080)]:
                    if type(cfg[k]) is not int or not 1 <= cfg[k] <= limit:
                        raise ValueError('Invalid ' + k)
                if cfg['cooldown_base'] > cfg['cooldown_max']:
                    raise ValueError('Cooldown cap is below the base')
                db.execute('INSERT OR REPLACE INTO config VALUES(1,?)', (json.dumps(cfg),))
            return cfg

    @staticmethod
    def validate(expires, minutes):
        if expires is not None and (type(expires) not in (int, float) or not 0 < expires < 253402300800):
            raise ValueError('Invalid expiration timestamp')
        if minutes is not None and (type(minutes) is not int or not 1 <= minutes <= 1440):
            raise ValueError('Invalid window length')

    def create(self, role='guest', label='', expires='default', minutes=None):
        if role not in ('admin', 'guest') or not isinstance(label, str) or len(label) > 100 or 'h3k_' in label:
            raise ValueError('Invalid role or label')
        now = self.clock()
        if expires == 'default':
            expires = None if role == 'admin' else now + 7 * 86400
        self.validate(expires, minutes)
        kid = secrets.token_hex(12)
        secret = 'h3k_' + role + '_' + secrets.token_urlsafe(32)
        with self.db(True) as db:
            db.execute('INSERT INTO keys(id,hash,role,label,created,expires,minutes) VALUES(?,?,?,?,?,?,?)',
                       (kid, digest(secret), role, label.strip(), now, expires, minutes))
        return dict(id=kid, key=secret)

    def list(self):
        with self.db() as db:
            rows = db.execute('''SELECT id,role,label,created,expires,revoked,minutes,last_used,
                                 uses,ends,next_at FROM keys ORDER BY created DESC''')
            return [dict(r, status=self.status(r, self.clock())) for r in rows]

    @staticmethod
    def status(row, now):
        if row['revoked'] is not None:
            return 'revoked'
        return 'expired' if row['expires'] is not None and row['expires'] <= now else 'active'

    def edit(self, kid, **changes):
        with self.db(True) as db:
            row = db.execute('SELECT * FROM keys WHERE id=?', (kid,)).fetchone()
            if not row or changes.keys() - {'expires', 'minutes', 'revoke'}:
                raise ValueError('Invalid key or settings')
            now = self.clock()
            expires = changes.get('expires', row['expires'])
            minutes = changes.get('minutes', row['minutes'])
            self.validate(expires, minutes)
            revoked = now if changes.get('revoke') else row['revoked']
            if revoked is not None or self.status(row, now) != 'active' or (expires and expires <= now):
                self._end(db, kid, now)
            db.execute('UPDATE keys SET expires=?,minutes=?,revoked=? WHERE id=?',
                       (expires, minutes, revoked, kid))
            if expires:
                db.execute('UPDATE tokens SET deadline=min(deadline,?) WHERE kid=?', (expires, kid))

    @staticmethod
    def _schedule(cfg, end, count, start_day):
        local = datetime.fromtimestamp(end, zone(cfg['timezone']))
        if local.date().isoformat() != start_day:
            count = 1
        wait = min(cfg['cooldown_max'], cfg['cooldown_base'] * cfg['cooldown_multiplier'] ** min(count-1, 20))
        midnight = (local + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
        return min(end + wait * 60, midnight.timestamp())

    def _end(self, db, kid, now):
        row = db.execute('SELECT * FROM keys WHERE id=?', (kid,)).fetchone()
        if row and row['role'] == 'guest' and (row['ends'] or 0) > now:
            retry = self._schedule(self.settings(db), now, row['daily'], row['day'])
            db.execute('UPDATE keys SET ends=?,next_at=? WHERE id=?', (now, retry, kid))
        db.execute('DELETE FROM tokens WHERE kid=?', (kid,))

    def end(self, kid):
        with self.db(True) as db:
            self._end(db, kid, self.clock())

    def logout(self, token):
        with self.db(True) as db:
            row = db.execute('SELECT * FROM tokens WHERE hash=?', (digest(token),)).fetchone()
            if row and row['deadline'] > self.clock():
                if row['window_id']:
                    self._end(db, row['kid'], self.clock())
                else:
                    db.execute('DELETE FROM tokens WHERE hash=?', (row['hash'],))

    def login(self, key):
        now = self.clock()
        hashed = digest(key)
        with self.db(True) as db:
            row = db.execute('SELECT * FROM keys WHERE hash=?', (hashed,)).fetchone()
            if not hmac.compare_digest(hashed, row['hash'] if row else '0'*64) or not row:
                raise Denied('invalid')
            status = self.status(row, now)
            if status != 'active':
                raise Denied(status)
            cfg = self.settings(db)
            today = datetime.fromtimestamp(now, zone(cfg['timezone'])).date().isoformat()
            count = row['daily'] if row['day'] == today else 0
            kid, window = row['id'], None
            end, retry = now + ADMIN_TTL, None
            reuse = row['role'] == 'guest' and (row['ends'] or 0) > now
            if row['role'] == 'guest':
                if reuse:
                    window, end = row['window_id'], row['ends']
                elif (row['next_at'] or 0) > now:
                    raise Denied('cooldown', row['next_at'])
                else:
                    window = secrets.token_hex(16)
                    end = now + (row['minutes'] or cfg['guest_session_minutes']) * 60
                    retry = self._schedule(cfg, end, count+1, today)
            if not reuse:
                db.execute('''UPDATE keys SET uses=uses+1,last_used=?,day=?,daily=?,window_id=?,ends=?,next_at=?
                              WHERE id=?''', (now, today, count+1, window, end if window else None, retry, kid))
            end = min(end, row['expires'] or end)
            token = secrets.token_urlsafe(32)
            db.execute('DELETE FROM tokens WHERE deadline<=?', (now,))
            db.execute('INSERT INTO tokens VALUES(?,?,?,?)', (digest(token), kid, window, end))
            return token, math.ceil(end-now)

    def authenticate(self, token):
        if not token or len(token) > 128:
            return None
        return self.authenticate_hash(digest(token))

    def authenticate_hash(self, hashed):
        with self.db() as db:
            row = db.execute('''SELECT k.id,k.role,k.expires,k.revoked,t.deadline,t.window_id,t.hash
                              FROM tokens t JOIN keys k ON k.id=t.kid WHERE t.hash=?''', (hashed,)).fetchone()
            now = self.clock()
            if (not row or not hmac.compare_digest(row['hash'], hashed)
                    or row['deadline'] <= now or self.status(row, now) != 'active'):
                return None
            return dict(auth_hash=hashed, id=row['id'], role=row['role'], window=row['window_id'], deadline=row['deadline'])

    def bind(self, sid, account):
        with self.db(True) as db:
            db.execute('INSERT INTO calls VALUES(?,?,?)', (sid, account['id'], account['window']))

    def owns(self, sid, account):
        with self.db() as db:
            row = db.execute('SELECT * FROM calls WHERE sid=?', (sid,)).fetchone()
            return bool(row and row['kid'] == account['id'] and row['window_id'] == account['window'])
