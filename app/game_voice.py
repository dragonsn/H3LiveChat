"""One game microphone. Capture, recognition and command delivery run independently."""

import asyncio
import time
from collections import deque
from dataclasses import dataclass

import numpy as np
from fastapi import HTTPException, WebSocketDisconnect
from scipy.signal import resample_poly

from . import command_voiceprint, director, language, lead_switch, state_reset
from .game_audio import Playback


@dataclass
class Command:
    number: int
    text: str
    heard: int
    finished: float
    generation: int


class GameInput:
    """Owned by one open microphone epoch on the current page attachment."""

    def __init__(self, s, ws, epoch, vad, screen, message, submit, Message, stats):
        self.session = s
        self.attachment = s.attachment
        self.ws = ws
        self.epoch = epoch
        self.vad = vad
        self.screen = screen
        self.message = message
        self.submit = submit
        self.Message = Message
        self.stats = stats
        self.playback = Playback()
        self.observed = self.acknowledged = self.heard = 0
        self.ready_tail = self.final_ack = None
        self.generation = self.number = 0
        self.recordings = deque()
        self.commands = deque()
        self.tasks = set()
        self.recognition = self.delivery = self.preview = None
        self.lock = asyncio.Lock()
        self.dirty = False
        if getattr(s, 'game_input', None):
            s.game_input.close('replaced')
        s.game_input = self

    def current(self, generation=None):
        s = self.session
        return (not s.closed and s.game_input is self and s.attachment == self.attachment
                and s.performance_mode == 'game'
                and (generation is None or generation == self.generation))

    def invalidate(self, reason):
        """An explicit revision, stop or attachment change supersedes unsent input."""
        self.generation += 1
        from . import game_turn
        game_turn.stop(self.session, reason)
        self.ready_tail = self.final_ack = None
        self.dirty = True
        if self.commands or self.recordings:
            self.session.emit('game_cancelled', reason=reason, queued=len(self.commands),
                              recordings=len(self.recordings))
        self.recordings.clear()
        self.commands.clear()
        self.recognition = self.delivery = self.preview = None
        for task in tuple(self.tasks):
            if task is not asyncio.current_task() and not task.done():
                task.cancel()
        if self.current():
            self.start(self.status('cleared'))

    def close(self, reason):
        if self.session.game_input is self:
            self.session.game_input = None
            self.invalidate(reason)

    def start(self, coro):
        task = self.session.track(coro)
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)
        return task

    def acknowledge(self, sequence, segment):
        self.acknowledged = max(self.acknowledged, sequence)
        if segment.get('final_segment') and not segment.get('cutscene'):
            self.final_ack = (segment.get('revision'), sequence)

    async def select(self, sequence, wait_for_end, tail_ready=False):
        if type(wait_for_end) is not bool or type(tail_ready) is not bool:
            raise ValueError('Invalid game playout state')
        self.ready_tail = None
        revision = self.session.revision
        error = await asyncio.to_thread(self.playback.select, self.session, sequence, wait_for_end=wait_for_end)
        if error and self.current():
            self.session.emit('game_reference_unavailable', sequence=sequence, reason=error)
        if self.playback.sequence == sequence:
            self.observed = max(self.observed, sequence)
            if sequence and tail_ready and wait_for_end:
                self.ready_tail = (revision, sequence)

    def buffered_tail(self):
        """Both transports must identify the same final, fully appended segment."""
        s = self.session
        seq = self.playback.sequence
        if (seq and self.playback.wait_for_end and not s.pending and not s.recording
                and self.ready_tail == self.final_ack == (s.revision, seq)
                and self.observed == self.acknowledged == s.sequence == seq
                and s.displayed == f'speech:{seq}'):
            return seq

    def held(self):
        # HTTP played and WS clip_start travel independently. Do not roll the
        # revision while the client could still be playing a continuous stream.
        return (bool(self.session.pending) or self.playback.wait_for_end
                or self.observed < self.acknowledged)

    async def status(self, state, **data):
        if self.current():
            try:
                await self.ws.send_json(dict(game=state, epoch=self.epoch,
                                             queued=len(self.commands), **data))
            except (RuntimeError, WebSocketDisconnect, OSError):
                self.close('disconnected')

    async def report(self, item, state, **data):
        if self.current(item.generation):
            self.session.emit('game_command', state=state, number=item.number,
                              heard=item.heard, queued=len(self.commands),
                              elapsed_ms=round((time.monotonic()-item.finished)*1000),
                              **({'text': item.text} if state == 'queued' else {}))
            await self.status(state, number=item.number, **data)

    def process(self, pcm):
        if self.dirty:
            self.vad.reset()
            self.dirty = False
        if len(pcm) == 4800:
            pcm = resample_poly(pcm, 1, 3).astype(np.float32)
        clean = self.playback.filter(pcm)
        return self.vad.feed(resample_poly(clean, 3, 1).astype(np.float32))

    async def feed(self, pcm):
        from . import voice
        async with self.lock:
            generation = self.generation
            active = self.vad.active and not self.dirty
            result = await asyncio.to_thread(self.process, pcm)
            if not self.current(generation):
                return
            if self.vad.active and not active:
                self.session.last_seen = time.monotonic()
                self.heard = self.playback.sequence
                await self.status('capturing', sequence=self.heard)
            if result is not None:
                self.finish(result)
                return
            parts = getattr(self.vad, 'parts', None)
            if (self.vad.active and parts and not self.vad.silence and len(parts) % 7 == 0
                    and not self.recordings and not voice.lock.locked()
                    and (self.preview is None or self.preview.done())):
                self.preview = self.start(self.check_limit(parts, np.concatenate(parts), generation))

    async def check_limit(self, parts, samples, generation):
        """Only a limit result can turn cumulative recognition into a final."""
        from . import voice
        try:
            text = await voice.transcribe(samples)
            if voice.voice_cut(text) is not None:
                async with self.lock:
                    if self.current(generation) and self.vad.active and self.vad.parts is parts:
                        # New packets may have arrived during CPU recognition.
                        # Retain them as the beginning of the next capture.
                        following = parts[len(samples)//4800:]
                        self.vad.reset()
                        self.finish(samples, text)
                        for packet in following:
                            more = await asyncio.to_thread(self.vad.feed, packet)
                            if not self.current(generation):
                                return
                            if more is not None:
                                self.finish(more)
        except Exception:
            # The final recognition still runs and reports any failure.
            pass

    def finish(self, samples, text=None):
        echo = text is None and self.playback.only_echo(len(samples))
        self.recordings.append((samples, text, self.screen(), self.heard, time.monotonic(), echo))
        if self.recognition is None or self.recognition.done():
            self.recognition = self.start(self.recognize(self.generation))

    async def recognize(self, generation):
        from . import voice, game_turn
        s = self.session
        while self.current(generation) and self.recordings:
            samples, text, view, heard, finished, echo = self.recordings.popleft()
            try:
                if echo:
                    s.emit('game_ignored', reason='echo', heard=heard)
                    await self.status('ignored')
                    continue
                await self.status('transcribing', sequence=heard)
                allowed = await asyncio.to_thread(command_voiceprint.allows, samples, game=True)
                if not self.current(generation):
                    return
                if not allowed:
                    s.emit('game_ignored', reason='speaker', heard=heard)
                    await self.status('ignored')
                    continue
                if text is None:
                    text = await voice.transcribe(samples)
                if not self.current(generation):
                    return
                if view and voice.exit_fullscreen(text):
                    if view == self.screen():
                        await self.status('control', control='exit_fullscreen', fullscreen=view)
                    else:
                        await self.status('ignored')
                    continue
                # Session controls do not wait behind generation. Match the
                # original, complete recognition before applying the text cap.
                reset = state_reset.command(text)
                control = None if reset else language.intent(text or '')
                if (reset or lead_switch.voice_request(text) or voice.performance_command(text or '')
                        or control in ('playback', 'hangup')
                        or control == 'stop' and not game_turn.state(s)['fields'].get('active_action')):
                    result = await self.message(s.id, self.Message(text=text, attachment=self.attachment))
                    if (not s.closed and s.attachment == self.attachment
                            and result.get('control') == 'performance_mode'):
                        # The mode change can have retired this microphone.
                        await self.ws.send_json(dict(game='control', epoch=self.epoch, queued=0, **result))
                    elif not s.closed:
                        await self.status('control', **result)
                    continue
                text = voice.voice_cut(text) or text
                if not voice.meaningful(text, s.history, s.language):
                    await self.status('ignored')
                    continue
                self.number += 1
                item = Command(self.number, text, heard, finished, generation)
                self.commands.append(item)
                await self.report(item, 'queued', heard=text)
                if self.current(generation) and (self.delivery is None or self.delivery.done()):
                    self.delivery = self.start(self.deliver(generation))
            except Exception as exc:
                await self.error(exc, 'recognition')

    async def error(self, exc, stage, **data):
        self.session.emit('voice_error', stage=stage, error=type(exc).__name__)
        if isinstance(exc, HTTPException) and exc.status_code == 409 and data.get('heard'):
            await self.status('deferred', deferred=data['heard'])
        else:
            await self.status('error', **data)

    async def deliver(self, generation):
        s = self.session
        while self.current(generation) and self.commands:
            item = self.commands[0]
            try:
                result = await self.submit(self, item)
                if not self.current(generation):
                    return
                self.commands.popleft()
                if result.get('superseded'):
                    await self.report(item, 'superseded')
                    continue
                self.stats['submitted'] += 1
                await self.report(item, 'sent', text=item.text, **result)
            except Exception as exc:
                if not self.current(generation):
                    return
                if self.commands and self.commands[0] is item:
                    self.commands.popleft()
                await self.error(exc, 'planning', number=item.number, heard=item.text)
