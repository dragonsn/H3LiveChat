"""One private portrait. The normalized PNG is also its atomic manifest."""
import asyncio
from email.message import Message
from email.parser import BytesHeaderParser
from functools import cached_property
import hashlib
import io
import os
from pathlib import Path
import re
import struct
from urllib.parse import unquote
import uuid
import zlib

import cv2
from fastapi import HTTPException
import numpy as np
from PIL import Image, ImageOps, PngImagePlugin

from . import character_pack, pipeline, storage


# Underscores are outside the on-disk pack ID grammar.
ID = 'h3_temp'
MAX_BYTES = 10 * 1024 * 1024
MAX_SIDE = 4096
PREVIEW_SIDE = 1920
MAX_HEADERS = 8192
TYPES = {'image/jpeg': 'JPEG', 'image/png': 'PNG', 'image/webp': 'WEBP'}
INVALID_IMAGE = (Image.DecompressionBombError, OSError, ValueError, TypeError, SyntaxError,
                 KeyError, IndexError, OverflowError, EOFError, struct.error, zlib.error)
PNG_END = b'\0\0\0\0IEND\xae\x42\x60\x82'
JPEG_MARKER = re.compile(rb'\xff[^\x00\xd0-\xd7\xff]')


def plain_filename(value):
    """Validate the multipart name only. It never becomes a filesystem path."""
    name = value or ''
    for _ in range(3):
        decoded = unquote(name)
        if decoded == name:
            return (bool(name.strip()) and name.strip() not in ('.', '..')
                    and not any(c in '/\\:' or ord(c) < 32 or ord(c) == 127 for c in name))
        name = decoded
    return False


async def upload(request):
    """Read a single, bounded browser FormData file without spooling to disk."""
    limit = MAX_BYTES + MAX_HEADERS
    try:
        if int(request.headers.get('content-length', 0)) > limit:
            raise HTTPException(413, 'photo_too_large')
    except ValueError:
        raise HTTPException(400, 'invalid_upload') from None
    message = Message()
    message['Content-Type'] = request.headers.get('content-type', '')
    boundary = message.get_boundary() or ''
    if (message.get_content_type() != 'multipart/form-data'
            or not re.fullmatch(r"[0-9A-Za-z'()+_,./:=?-]{1,70}", boundary)):
        raise HTTPException(400, 'invalid_upload')
    buf = bytearray()
    async for chunk in request.stream():
        if len(buf) + len(chunk) > limit:
            raise HTTPException(413, 'photo_too_large')
        buf.extend(chunk)

    # This route accepts just one binary part, with no form fields or epilogue.
    delimiter = b'--' + boundary.encode('ascii')
    closing = b'\r\n' + delimiter + b'--'
    if buf.endswith(b'\r\n'):
        del buf[-2:]
    if not buf.startswith(delimiter + b'\r\n') or not buf.endswith(closing):
        raise HTTPException(400, 'invalid_upload')
    start, end = len(delimiter) + 2, len(buf) - len(closing)
    header_end = buf.find(b'\r\n\r\n', start, min(end, MAX_HEADERS))
    if header_end < 0 or buf.find(b'\r\n' + delimiter, start, end) >= 0:
        raise HTTPException(400, 'one_photo_required')
    raw_headers = bytes(buf[start:header_end])
    part = BytesHeaderParser().parsebytes(raw_headers + b'\r\n\r\n')
    try:
        valid_name = plain_filename(part.get_filename())
        params = part.get_params(header='content-disposition') or ()
    except (LookupError, TypeError, ValueError, OverflowError):
        raise HTTPException(400, 'invalid_upload') from None
    if (part.defects or len(part.get_all('content-disposition', [])) != 1
            or len(part.get_all('content-type', [])) != 1 or 'content-transfer-encoding' in part
            or part.get_content_disposition() != 'form-data'
            or sorted(k for k, _ in params[1:]) != ['filename', 'name']
            or part.get_param('name', header='content-disposition') != 'file'
            or not valid_name or b'\\' in raw_headers):
        raise HTTPException(400, 'invalid_upload')
    mime = part.get_content_type()
    if mime not in TYPES:
        raise HTTPException(415, 'unsupported_photo')
    if end - header_end - 4 > MAX_BYTES:
        raise HTTPException(413, 'photo_too_large')
    return bytes(buf[header_end + 4:end]), mime


def single_jpeg(data):
    """Find the end of the main image without treating EXIF previews as frames."""
    if not data.startswith(b'\xff\xd8') or not data.endswith(b'\xff\xd9'):
        return False
    pos, scan = 2, None
    # Skip the contents of length-prefixed segments. In scan data, FF00
    # is a literal byte and restart markers D0..D7 carry no length.
    while marker := JPEG_MARKER.search(data, pos):
        pos = marker.end()
        code = data[pos-1]
        if code == 0xD9:
            return pos == len(data) and scan is not None and marker.start() > scan
        if code == 0xD8:
            return False
        if code == 0x01:  # TEM has no payload.
            continue
        length = int.from_bytes(data[pos:pos+2], 'big')
        if length < 2:
            return False
        pos += length
        if code == 0xDA:
            scan = pos
    return False


def decode(data, fmt, *, stored=False):
    """Check dimensions before decoding, then force a full single-frame read."""
    if fmt == 'WEBP':
        # The VP8X animation bit can remain set even with just one frame.
        if (int.from_bytes(data[4:8], 'little') + 8 != len(data)
                or (data[12:16] == b'VP8X' and data[20] & 2)):
            raise ValueError('Invalid WebP container')
    if fmt == 'JPEG' and not single_jpeg(data):
        raise ValueError('Invalid JPEG container')
    stream = io.BytesIO(data)
    with Image.open(stream, formats=[fmt]) as image:
        if (image.format != fmt or not 1 <= image.width <= MAX_SIDE
                or not 1 <= image.height <= MAX_SIDE or getattr(image, 'n_frames', 1) != 1
                or getattr(image, 'is_animated', False) or image.get_format_mimetype() == 'image/apng'):
            raise ValueError('Invalid photo')
        image.verify()
        # Pillow stops at the first IEND header without validating its CRC.
        if fmt == 'PNG' and (not data.endswith(PNG_END) or stream.tell() < len(data) - 4):
            raise ValueError('Invalid PNG terminator')
    with Image.open(io.BytesIO(data), formats=[fmt]) as image:
        image.load()
        if stored:
            if (image.mode != 'RGB' or image.info.get('h3_id') != ID
                    or not re.fullmatch('[a-f0-9]{32}', image.info.get('h3_version', ''))):
                raise ValueError('Invalid temporary character')
            return
        # A loaded RGB photo already owns its pixels. Avoid two full-size
        # copies for an upright image and one for an oriented camera shot.
        ImageOps.exif_transpose(image, in_place=True)
        rgb = image if image.mode == 'RGB' else image.convert('RGB')
        rgb.info.clear()
        return rgb


def normalize(data, mime):
    if len(data) > MAX_BYTES:
        raise HTTPException(413, 'photo_too_large')
    try:
        photo = decode(data, TYPES[mime])
    except INVALID_IMAGE:
        raise HTTPException(400, 'invalid_photo') from None
    # Keep no source filename, EXIF, embedded profiles or other image metadata.
    # A fresh version also retires old references on a same-pixels re-upload.
    metadata = PngImagePlugin.PngInfo()
    metadata.add_text('h3_id', ID)
    metadata.add_text('h3_version', uuid.uuid4().hex)
    output = io.BytesIO()
    photo.save(output, 'PNG', pnginfo=metadata, compress_level=3)
    return actor(output.getvalue())


class Portrait(character_pack.References):
    @cached_property
    def preview(self):
        """Limit the live page's standby canvases. The engine always uses portrait."""
        with Image.open(io.BytesIO(self.portrait)) as image:
            if max(image.size) <= PREVIEW_SIDE:
                return self.portrait
            image.thumbnail((PREVIEW_SIDE, PREVIEW_SIDE), Image.Resampling.LANCZOS)
            pixels = cv2.cvtColor(np.asarray(image), cv2.COLOR_RGB2BGR)
            ok, data = cv2.imencode('.png', pixels)
            return data.tobytes() if ok else self.portrait


def portrait_actor(cid, name, ref, portrait_hash):
    return dict(id=cid, name=name, prompt_name=name, aliases=[], ref=ref, portrait_hash=portrait_hash,
                default_language='en', h3_subject='character', audio_mode='generate',
                prompt_identity='The person in the reference portrait',
                visual='The facial features of the person in the portrait.',
                persona='You are the person in the portrait. Speak in the first person with the identity and voice the user gives you.',
                speech_style='Natural conversational delivery.',
                bio_summary='Use the background and memories established in the conversation.',
                reference_mode='portrait', initial_fields={}, knowledge=())


def actor(png):
    entry = portrait_actor(ID, 'Temporary character', Portrait(png, b'', refmod_available=False),
                           hashlib.sha256(png).hexdigest())
    entry.update(temporary=True, aliases=['\u4e34\u65f6\u89d2\u8272', '\u4e00\u6642\u30ad\u30e3\u30e9\u30af\u30bf\u30fc',
                         '\uc784\uc2dc \uce90\ub9ad\ud130'])
    return entry


def path(runtime):
    private = Path(runtime) / 'private' / 'temp-character'
    target = private / 'portrait.png'
    if target.resolve() != Path(runtime).resolve() / 'private' / 'temp-character' / 'portrait.png':
        raise ValueError('Invalid temporary character location')
    return target


async def save(runtime, character, *, before_replace=None):
    """Stage up to 48 MiB off the event loop, then publish on the caller's turn."""
    target = path(runtime)
    pending = storage.temporary(target)

    def write():
        target.parent.mkdir(parents=True, exist_ok=True)
        pending.write_bytes(character['ref'].portrait)

    try:
        # Join the writer before cleanup even if the request was cancelled.
        await pipeline.settle(asyncio.to_thread(write))
        if before_replace:
            before_replace()
        os.replace(pending, target)
    finally:
        pending.unlink(missing_ok=True)


def matches_saved(runtime, character):
    """The active portrait has already passed image validation at upload or startup."""
    expected = character['ref'].portrait
    try:
        with path(runtime).open('rb') as src:
            offset = 0
            while chunk := src.read(1024 * 1024):
                if not expected.startswith(chunk, offset):
                    return False
                offset += len(chunk)
            return offset == len(expected)
    except (OSError, ValueError):
        return False


def load(runtime):
    try:
        target = path(runtime)
        if target.stat().st_size > MAX_SIDE * MAX_SIDE * 3 + 1024 * 1024:
            return None
        png = target.read_bytes()
        decode(png, 'PNG', stored=True)
        return actor(png)
    except INVALID_IMAGE:
        return None
