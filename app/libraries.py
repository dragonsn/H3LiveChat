"""One shared library and one local Tela in a single uvicorn worker."""
import asyncio
import os
import time
from contextlib import contextmanager

from fastapi import HTTPException

from . import cast, character_pack, dialogue, director, engine, handoff, idle, lifecycle, photo_characters, storage, temp_character

QUIESCE_SECONDS = 12
EXAMPLES = ('nella-vey', 'arthur-finch')
TEXT_LEAD = director.TEXT_LEAD


def tier_file(runtime, cid):
    # Local overrides also work for shared read-only character packs.
    return runtime / 'private' / 'expression-tiers' / f'character-{cid}.txt'


class Libraries:
    def __init__(self):
        self.public = {k: c for k, c in director.CATALOG.items() if not c.get('ref') and not c.get('neutral')}
        self.private = {k: c for k, c in director.CATALOG.items() if c.get('ref')}
        self.text_profiles = ()
        self.scan_error = None
        self.tier_lock = asyncio.Lock()
        self.mode = 'private' if engine.REF2VA else 'public'
        self.target = self.task = self.error = self.phase = None
        self.started = self.serial = 0

    def scan(self, runtime=None):
        # The explicit reference startup profile already validated the packs.
        if self.mode != 'private' and not self.private:
            self.private = character_pack.startup_scan(self.public, director.FIELDS)
        if not self.private:
            self.scan_error = 'No validated reference packs. Check local diagnostics and restart Web.'
            # A missing local VAD or voice file must not prevent a text-only
            # casting request. These entries never enter the reference picker.
            self.text_profiles = character_pack.text_profiles(director.FIELDS)
        if runtime is not None:
            self.private = {k: c for k, c in self.private.items() if not c.get('photo')}
            for cid, entry in self.private.items():
                if entry.get('temporary'):
                    continue
                try:
                    tier = tier_file(runtime, cid).read_text(encoding='utf8').strip()
                except (OSError, UnicodeError):
                    continue
                if tier in dialogue.EXPRESSION_TIERS:
                    entry['expression_tier'] = tier
            actor = temp_character.load(runtime)
            if self.private.get(temp_character.ID, {}).get('temporary'):
                self.private.pop(temp_character.ID)
            if actor and self.temp_slot_available():
                self.private[temp_character.ID] = actor
            self.private.update(photo_characters.scan(runtime))
        if self.mode == 'private' and not self.private:
            engine.select_profile(False)
            engine.activate(engine.load())
            self.mode = 'public'
        self.publish(self.mode)

    async def set_expression_tier(self, runtime, cid, tier: dialogue.ExpressionTier):
        with self.admission('private'):
            actor = self.private.get(cid)
            if not actor or not self.visible(actor) or actor.get('temporary') or actor.get('photo'):
                raise HTTPException(404, 'Expected a saved custom character')
            path = tier_file(runtime, actor['id'])

            def save():
                path.parent.mkdir(parents=True, exist_ok=True)
                storage.atomic_bytes(path, tier.encode('utf8'))

            async with self.tier_lock:
                try:
                    await asyncio.to_thread(save)
                except OSError as exc:
                    raise HTTPException(500, 'Could not save expression tier') from exc
                actor['expression_tier'] = tier

    def temp_slot_available(self):
        cid = temp_character.ID
        return cid not in self.public and (cid not in self.private or self.private[cid].get('temporary'))

    def install_photo(self, actor):
        # Immutable photos are picker-only. No change to the director's switch targets.
        self.private = {**self.private, actor['id']: actor}
        if self.mode == 'private':
            self.publish(self.mode)

    def install_temp(self, actor):
        # Replace the actor object including all lazily cached reference data.
        self.private = {**self.private, temp_character.ID: actor}
        if self.mode == 'private':
            self.publish(self.mode)

    def visible(self, actor):
        return bool((actor['id'] == TEXT_LEAD['id'] and actor.get('neutral')) or
                    (self.mode == 'private' and actor.get('ref') and
                    (actor['id'] in EXAMPLES or actor.get('temporary') or actor.get('photo'))))

    def publish(self, mode):
        from . import conversation
        reference = mode == 'private'
        # The director resolves explicit names against the internal catalog.
        # Opening a picker or a new session must not enumerate these profiles.
        catalog = {cid: dict(actor, image=None) for cid, actor in self.public.items()}
        catalog[TEXT_LEAD['id']] = TEXT_LEAD
        preset = TEXT_LEAD['id']
        if reference:
            catalog = {**self.private, **{k: cast.text_profile(c, base=True) for k, c in self.public.items()}}
            preset = next((cid for cid in EXAMPLES if cid in self.private),
                          next((k for k, c in self.private.items() if c.get('temporary') or c.get('photo')), preset))
            if preset == TEXT_LEAD['id']:
                catalog[preset] = dict(TEXT_LEAD, base_text=True, reference_mode='text')
        conversation.select_cast(catalog, reference)
        director.CATALOG, director.PRESET = catalog, preset
        idle.IDLE_POLICY = idle.idle_policy(reference)
        self.mode = mode

    def status(self):
        managed = lifecycle.LOCAL and os.getenv('H3_WEB_ONLY') != '1'
        return dict(mode=self.mode, preset=director.PRESET, target=self.target, phase=self.phase,
                    serial=self.serial, error=self.error, ready=(lifecycle.ready or not managed) and not self.target,
                    startup_error=lifecycle.startup_error,
                    elapsed_s=round(time.monotonic()-self.started, 1) if self.target else 0,
                    loading=lifecycle.loading_status())

    def check(self, mode=None):
        if self.target or (mode and mode != self.mode):
            raise HTTPException(409, 'Character library changed or is switching')

    @contextmanager
    def admission(self, mode=None):
        self.check(mode)
        yield

    def request(self, mode, sessions, gpu_lock):
        if self.target:
            # Join an identical request. A conflicting client follows the
            # result and can explicitly switch later, never auto-switch back.
            return self.status()
        if mode == self.mode:
            return self.status()
        self.error = None
        self.started = time.monotonic()
        self.serial += 1
        self.target, self.phase = mode, 'cancelling'
        lifecycle.switching = True
        self.task = asyncio.create_task(self.switch(mode, sessions, gpu_lock))
        status = self.status()
        for session in list(sessions.values()):
            session.emit('library', **status)
        return status

    async def switch(self, mode, sessions, gpu_lock):
        try:
            if mode == 'private' and not self.private:
                raise ValueError(self.scan_error or 'No validated reference packs. Install a pack and restart Web.')
            if not lifecycle.LOCAL or handoff.DWD or os.getenv('H3_WEB_ONLY') == '1':
                raise ValueError('Switching requires a local Tela engine.')
            idle.interrupt('library_switch')
            for session in list(sessions.values()):
                if session.closed or session.library != self.mode:
                    continue
                session.new_revision(session.cid, session.prompt)
                session.interrupt_work()
            self.phase = 'releasing'
            # Only wait for native rendering and exclusive engine ownership.
            # Do not cancel a launch or rollback midway through a profile change.
            async with asyncio.timeout(QUIESCE_SECONDS) as deadline:
                while any(s.active_render for s in sessions.values() if not s.closed):
                    await asyncio.sleep(.05)
                async with lifecycle.lock, gpu_lock:
                    deadline.reschedule(None)
                    await self.replace(mode)
        except Exception as exc:
            self.error = str(exc) or ('GPU or engine did not release in time. Retry the switch.'
                                      if isinstance(exc, TimeoutError) else type(exc).__name__)
            lifecycle.logger.exception('Cannot select %s library', mode)
        finally:
            lifecycle.log('library', mode=self.mode, requested=mode, error=self.error,
                          seconds=round(time.monotonic()-self.started, 3))
            self.target = self.phase = None
            lifecycle.switching = False
            for session in list(sessions.values()):
                session.emit('library', **self.status())

    async def replace(self, mode):
        # Preflight without stopping the known-good process. Restore the
        # original selection before any await, including the owner check.
        previous = self.mode == 'private'
        active_checkpoint = engine.CHECKPOINT
        reference = mode == 'private'
        try:
            engine.select_profile(reference)
            cfg = engine.load()
            engine.args(cfg)
            engine.check_decoder(cfg)
            preset = engine.local_preset(cfg)
            verification_timeout = preset.timeout if preset and preset.timeout else 45
        finally:
            engine.select_profile(previous)
            engine.CHECKPOINT = active_checkpoint
        # Hash only after restoring the active process's global family.
        self.phase = 'validating'
        try:
            await asyncio.wait_for(asyncio.to_thread(engine.render_profiles.verify_local, cfg), verification_timeout)
        except TimeoutError as exc:
            raise TimeoutError('Model verification timed out. Retry the switch.') from exc
        self.phase = 'stopping'
        await lifecycle.stop_locked()
        try:
            self.phase = 'loading'
            engine.select_profile(reference)
            await lifecycle.start_locked(cfg)
            self.publish(mode)
        except Exception as failure:
            self.phase = 'restoring'
            try:
                # Never launch a replacement until the failing child has exited.
                if lifecycle.child is not None:
                    await lifecycle.stop_locked()
                engine.select_profile(previous)
                await lifecycle.start_locked(engine.load())
            except Exception as rollback:
                engine.select_profile(previous)
                engine.activate(engine.load())
                raise RuntimeError(f'{failure}. Previous engine recovery failed: {rollback}') from failure
            raise
        finally:
            if lifecycle.ready:
                # A disconnected requester might never create a session.
                lifecycle.release_at = time.monotonic() + (lifecycle.keep_seconds() or 5)


libraries = Libraries()
