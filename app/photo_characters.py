"""Immutable private photo characters. One atomic directory per successful upload."""
from dataclasses import dataclass
from datetime import datetime, timezone
from email.message import Message
from email.parser import BytesHeaderParser
from functools import lru_cache
import asyncio
import hashlib
import io
import json
import os
from pathlib import Path
import re
import subprocess
import uuid
import wave

from fastapi import HTTPException
from PIL import Image

from . import character_pack as packs, temp_character as temp, pipeline


ID = re.compile(r'photo_[0-9a-f]{32}')
MAX_PHOTOS = 64
MAX_AUDIO = 10 * 1024 * 1024
MAX_UPLOAD = temp.MAX_BYTES + MAX_AUDIO + 3 * temp.MAX_HEADERS


def root(runtime):
    runtime = runtime.resolve()
    value = os.getenv('H3_PHOTO_CHARACTERS_DIR', '').strip()
    path = Path(value).expanduser() if value else runtime/'private/photo-characters'
    if not path.is_absolute():
        path = runtime.parent / path
    path = path.resolve()
    # Neither the raw references nor staging files belong on a static mount.
    if (path.is_relative_to(runtime) and not path.is_relative_to(runtime/'private')
            or path.is_relative_to((runtime.parent/'characters/motion').resolve())):
        raise ValueError('Unsafe photo root')
    return path


def display_name(value):
    if not isinstance(value, str):
        raise HTTPException(400, 'invalid_name')
    name = value.strip()
    if not 1 <= len(name) <= 40 or not name.isprintable():
        raise HTTPException(400, 'invalid_name')
    return name


def check_name(name, catalog):
    if sum(bool(c.get('photo')) for c in catalog.values()) >= MAX_PHOTOS:
        raise HTTPException(409, 'photo_limit')
    key = packs.normalized(name)
    if any(key in map(packs.normalized, packs.names(c)) for c in catalog.values()):
        raise HTTPException(409, 'duplicate_name')


async def upload(request):
    """Bound the complete form including chunked requests. Never spool to the runtime drive."""
    msg = Message()
    msg['Content-Type'] = request.headers.get('content-type', '')
    boundary = msg.get_boundary() or ''
    if (msg.get_content_type() != 'multipart/form-data'
            or not re.fullmatch(r"[0-9A-Za-z'()+_,./:=?-]{1,70}", boundary)):
        raise HTTPException(400, 'invalid_upload')
    try:
        if int(request.headers.get('content-length', 0)) > MAX_UPLOAD:
            raise HTTPException(413, 'upload_too_large')
    except ValueError:
        raise HTTPException(400, 'invalid_upload') from None
    buf = bytearray()
    async for chunk in request.stream():
        if len(buf) + len(chunk) > MAX_UPLOAD:
            raise HTTPException(413, 'upload_too_large')
        buf.extend(chunk)
    delimiter = b'--' + boundary.encode('ascii')
    parts = (b'\r\n' + bytes(buf)).split(b'\r\n' + delimiter, 5)
    if len(parts) not in (4, 5) or parts[0] or parts[-1] not in (b'--', b'--\r\n'):
        raise HTTPException(400, 'invalid_upload')
    fields = {}
    for part in parts[1:-1]:
        head, sep, data = part.partition(b'\r\n\r\n')
        if not head.startswith(b'\r\n') or not sep or len(head) > temp.MAX_HEADERS:
            raise HTTPException(400, 'invalid_upload')
        headers = BytesHeaderParser().parsebytes(head[2:] + b'\r\n\r\n')
        try:
            key = headers.get_param('name', header='content-disposition')
        except (LookupError, TypeError, ValueError, OverflowError):
            raise HTTPException(400, 'invalid_upload') from None
        if (headers.defects or headers.get_content_disposition() != 'form-data'
                or len(headers.get_all('content-disposition', [])) != 1
                or 'content-transfer-encoding' in headers
                or key not in ('name', 'file', 'voice') or key in fields):
            raise HTTPException(400, 'invalid_upload')
        if key == 'name':
            try:
                fields[key] = display_name(data.decode('utf8'))
            except UnicodeError:
                raise HTTPException(400, 'invalid_name') from None
        elif key == 'file':
            if len(headers.get_all('content-type', [])) != 1 or headers.get_content_type() not in temp.TYPES:
                raise HTTPException(415, 'unsupported_photo')
            if len(data) > temp.MAX_BYTES:
                raise HTTPException(413, 'photo_too_large')
            fields[key] = (data, headers.get_content_type())
        else:
            if len(data) > MAX_AUDIO:
                raise HTTPException(413, 'voice_too_large')
            fields[key] = data
    if not {'file', 'name'} <= fields.keys():
        raise HTTPException(400, 'invalid_upload')
    return fields


def voice_wav(data, folder):
    # Restrict FFmpeg to a specific demuxer. Use a seekable, private input for
    # M4A with trailing metadata and accurate MP3 padding removal.
    if data.startswith(b'RIFF') and data[8:12] == b'WAVE':
        fmt = 'wav'
    elif data.startswith(b'OggS'):
        fmt = 'ogg'
    elif data[4:8] == b'ftyp':
        fmt = 'mov'
    elif data.startswith(b'ID3') or (len(data) > 1 and data[0] == 255 and data[1] & 224 == 224):
        fmt = 'mp3'
    else:
        raise HTTPException(415, 'unsupported_voice')
    source = folder/'input.audio'
    source.write_bytes(data)
    options = ['-enable_drefs', '0', '-use_absolute_path', '0'] if fmt == 'mov' else []
    try:
        result = subprocess.run(
            ['ffmpeg', '-nostdin', '-v', 'error', '-xerror', '-protocol_whitelist', 'file',
             '-threads', '1', '-f', fmt, *options, '-i', str(source), '-map', '0:a:0', '-t', '30.1',
             '-ac', '1', '-ar', '16000', '-f', 's16le', 'pipe:1'],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=15)
    except OSError:
        raise HTTPException(503, 'voice_unavailable') from None
    except subprocess.TimeoutExpired:
        raise HTTPException(400, 'invalid_voice') from None
    finally:
        source.unlink()
    if result.returncode or not result.stdout:
        raise HTTPException(400, 'invalid_voice')
    if not 5*2*packs.RATE <= len(result.stdout) <= 30*2*packs.RATE:
        raise HTTPException(400, 'voice_duration')
    out = io.BytesIO()
    with wave.open(out, 'wb') as wav:
        wav.setparams((1, 2, packs.RATE, 0, 'NONE', ''))
        wav.writeframes(result.stdout)
    voice = out.getvalue()
    try:
        packs.check_voice(voice)
    except ValueError as exc:
        if 'H3_SPEAKER_EMBEDDING' not in str(exc):
            raise HTTPException(400, 'voice_speech') from None
        raise HTTPException(503, 'voice_unavailable') from None
    except Exception:
        raise HTTPException(503, 'voice_unavailable') from None
    return voice


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read(folder, name, limit, expected=None):
    file = folder/name
    if file.resolve() != file or not file.is_file() or file.stat().st_size > limit:
        raise ValueError('Invalid photo file')
    data = file.read_bytes()
    if expected is not None and digest(data) != expected:
        raise ValueError('Changed photo file')
    return data


@dataclass(frozen=True)
class SavedRef:
    folder: Path
    portrait_hash: str
    voice_hash: str
    thumb_hash: str

    @lru_cache(maxsize=4)
    def load(self):
        # Keep decoded transport data for a few active characters, not the entire catalog.
        png = read(self.folder, 'portrait.png', 8*1024*1024, self.portrait_hash)
        voice = read(self.folder, 'voice.wav', 960044, self.voice_hash) if self.voice_hash else b''
        return temp.Portrait(png, voice, refmod_available=False)

    @property
    def voice(self):
        return self.load().voice if self.voice_hash else b''

    @property
    def portrait(self):
        return self.load().portrait

    def thumbnail(self):
        return read(self.folder, 'thumb.jpg', 128*1024, self.thumb_hash)


def actor(folder, meta):
    ref = SavedRef(folder, meta['portrait_hash'], meta['voice_hash'], meta['thumb_hash'])
    for value in (ref.portrait_hash, ref.thumb_hash):
        if not re.fullmatch('[a-f0-9]{64}', value):
            raise ValueError('Invalid photo hash')
    if not re.fullmatch('(?:[a-f0-9]{64})?', ref.voice_hash):
        raise ValueError('Invalid voice hash')
    entry = temp.portrait_actor(folder.name, display_name(meta['name']), ref, ref.portrait_hash)
    entry.update(photo=True, created=meta['created'],
                 reference_mode='identity_voice' if ref.voice_hash else 'portrait')
    return entry


def discard(folder):
    # Never recursively delete unknown contents in a configured data directory.
    try:
        if folder.resolve() != folder or not folder.is_dir():
            return
        for name in ('input.audio', 'voice.wav', 'portrait.png', 'thumb.jpg', 'meta.json'):
            (folder/name).unlink(missing_ok=True)
        folder.rmdir()
    except OSError:
        pass


async def save(runtime, fields, before_commit):
    token = uuid.uuid4().hex
    folder = root(runtime)/('.h3-photo-pending-'+token)
    folder.mkdir(mode=0o700, parents=True)
    try:
        # Join the writer even on cancellation before cleaning up its staged files.
        entry, = await pipeline.settle(asyncio.to_thread(stage, folder, fields, token))
        before_commit()
        folder.rename(entry['ref'].folder)
        return entry
    except BaseException:
        discard(folder)
        raise


def stage(folder, fields, token):
    data, mime = fields['file']
    try:
        image = temp.decode(data, temp.TYPES[mime])
    except temp.INVALID_IMAGE:
        raise HTTPException(400, 'invalid_photo') from None
    # Bound both orientations to a full-HD envelope, without upscaling.
    image.thumbnail((1920, 1080) if image.width >= image.height else (1080, 1920),
                    Image.Resampling.LANCZOS)
    png, thumb = io.BytesIO(), io.BytesIO()
    image.save(png, 'PNG', compress_level=3)
    image.thumbnail((160, 160), Image.Resampling.LANCZOS)
    image.save(thumb, 'JPEG', quality=88)
    voice = voice_wav(fields['voice'], folder) if 'voice' in fields else b''
    meta = dict(version=1, id='photo_'+token, name=fields['name'],
                created=datetime.now(timezone.utc).isoformat(), portrait_hash=digest(png.getvalue()),
                thumb_hash=digest(thumb.getvalue()), voice_hash=digest(voice) if voice else '')
    (folder/'portrait.png').write_bytes(png.getvalue())
    (folder/'thumb.jpg').write_bytes(thumb.getvalue())
    if voice:
        (folder/'voice.wav').write_bytes(voice)
    (folder/'meta.json').write_text(json.dumps(meta, ensure_ascii=False), encoding='utf8')
    return actor(folder.with_name(meta['id']), meta)


def scan(runtime):
    try:
        directory = root(runtime)
        entries = sorted(directory.iterdir())
    except (OSError, ValueError):
        return {}
    result = {}
    for folder in entries:
        try:
            if folder.resolve() != folder or not folder.is_dir():
                continue
            if re.fullmatch(r'\.h3-photo-pending-[0-9a-f]{32}', folder.name):
                discard(folder)
                continue
            if not ID.fullmatch(folder.name):
                continue
            meta = json.loads(read(folder, 'meta.json', 4096))
            if meta['version'] != 1 or meta['id'] != folder.name:
                continue
            datetime.fromisoformat(meta['created'])
            item = actor(folder, meta)
            ref = item['ref']
            ref.thumbnail()
            read(folder, 'portrait.png', 8*1024*1024, ref.portrait_hash)
            if ref.voice_hash:
                read(folder, 'voice.wav', 960044, ref.voice_hash)
            result[folder.name] = item
        except (KeyError, ValueError, TypeError, OSError, HTTPException):
            continue
    return dict(sorted(result.items(), key=lambda pair: pair[1]['created']))
