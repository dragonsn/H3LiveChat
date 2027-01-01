"""One shared playback credit ledger per revision, for every live performance mode."""
import asyncio
import math
import uuid

BUFFER_S = 10.0
SUCCESSORS = 2
NATIVE_WINDOW_S = 124 / 24  # Preserve a complete existing native window (5.167 s).


class Clock:
    def __init__(self, s):
        self.session = s
        self.revision, self.attachment = s.revision, getattr(s,'attachment',None)
        self.epoch = uuid.uuid4().hex
        self.generated = self.played = 0.
        self.reservations = {}
        self.items = {}
        self.current = None
        self.position = 0.
        self.paused = False
        self.slow_link = False

    @property
    def reserved(self):
        return next(iter(self.reservations), None)

    @property
    def pending(self):
        # Before the first observation every published file counts. Only a
        # verified transition into a clip moves it out of the waiting queue.
        started = self.items[self.current]['order'] + 1 if self.current is not None else 0
        return len(self.items) - started

    @property
    def remaining(self):
        if self.current is None:
            return 0.
        return max(0., self.items[self.current]['duration'] - self.position)

    def emit(self, state, **values):
        self.session.emit('playback_buffer', state=state, playback_epoch=self.epoch,
            generated_s=self.generated, played_s=self.played, lead_s=self.generated-self.played,
            reserved=self.reserved, buffer_s=BUFFER_S, native_window_s=NATIVE_WINDOW_S,
            current_key=self.current,current_remaining_s=self.remaining,buffer_slots=self.pending+len(self.reservations),**values)

    def can_admit(self, key):
        if key in self.reservations:
            return True
        if self.pending + len(self.reservations) >= SUCCESSORS:
            return False
        if not self.reservations:
            return True
        # The native worker may submit the exact next latent window while
        # its predecessor's MP4 writer finishes. Never let idle work race it.
        first = self.reserved
        return (first.startswith('segment:') and first[8:].isdigit()
                and key == f'segment:{int(first[8:])+1}')

    def reserve(self, key):
        if not self.can_admit(key):
            if not self.paused:
                self.paused = True
                self.emit('paused', reason='buffer_full', next_key=key)
            return False
        if key not in self.reservations:
            self.reservations[key] = None
            self.emit('resumed' if self.paused else 'reserved', next_key=key)
            self.paused = False
        return True

    def release(self, key):
        if key in self.reservations:
            del self.reservations[key]
            self.session.pipeline_signal.set()

    def publish(self, key, item):
        if key not in self.items:
            self.items[key] = dict(order=len(self.items), duration=float(item['duration']))
            self.generated += float(item['duration'])
        self.release(key)
        item.update(playback_epoch=self.epoch, playback_key=key, playback_buffer_s=BUFFER_S,revision=self.revision)
        self.emit('published', key=key)
        return item

    def observe(self, data):
        s = self.session
        if (not isinstance(data,dict) or data.get('attachment') != s.attachment
                or data.get('revision') != self.revision or data.get('playback_epoch') != self.epoch
                or type(data.get('playing')) is not bool):
            return False
        key = data.get('playback_key')
        if not isinstance(key,str) or key not in self.items:
            return False
        if key.startswith('segment:') and data.get('sequence') != int(key.split(':')[1]):return False
        pos, played = data.get('position'), data.get('played_s')
        item = self.items[key]
        if (any(type(v) not in (int,float) or not math.isfinite(v) for v in (pos,played))
                or not 0 <= pos <= item['duration']+.05 or not self.played <= played <= self.generated+.001
                or (self.current in self.items and item['order'] < self.items[self.current]['order'])):
            return False
        if self.current is None:
            if item['order'] != 0 or played > pos+.05:return False
        else:
            old=self.items[self.current]
            available=max(0,pos-self.position) if key==self.current else max(0,old['duration']-self.position)+pos
            if item['order'] > old['order']+1 or played-self.played > available+.05:return False
        changed = played > self.played or key != self.current
        self.slow_link = data.get('slow_link') is True
        # Buffered media describes transport health, never playback credit.
        # Only validated observations can change the next publisher's rate.
        ahead = data.get('ahead_s')
        kbps = data.get('delivery_kbps')
        if (type(ahead) in (float,int) and 0 <= ahead <= 12 and
                type(kbps) is int and 1 <= kbps <= 100000 and
                getattr(s,'performance_mode',None) in ('dialogue','game')):
            if data['playing'] and ahead < min(.6, item['duration'] - pos - .1):
                self.slow_link = True
            # Leave room for audio, control traffic and variable-rate peaks.
            budget = int(kbps * .72) - (56 if s.performance_mode == 'dialogue' else 0)
            s.live_kbps = max(rate for rate in (192, 256, 320, 400, 480) if rate <= max(192,budget))
        self.current, self.position, self.played = key, min(pos,item['duration']), min(played,self.generated)
        if changed:
            self.emit('progress', key=key, position=self.position, playing=data['playing'])
            # Verified start/progress also releases legacy outstanding metadata slots.
            seq = data.get('sequence')
            if type(seq) is int:
                s.pipeline_outstanding.difference_update(k for k in list(s.pipeline_outstanding) if k<=seq)
            s.pipeline_signal.set()
        return True


def ledger(s):
    clock = getattr(s,'playback_clock',None)
    if clock is None or (clock.revision,clock.attachment)!=(s.revision,getattr(s,'attachment',None)):
        clock = s.playback_clock = Clock(s)
    return clock


async def reserve(s, key, cancelled=lambda:False):
    clock = ledger(s)
    while not s.closed and ledger(s) is clock and not cancelled():
        if clock.reserve(key):
            return True
        s.pipeline_signal.clear()
        try:await asyncio.wait_for(s.pipeline_signal.wait(),.2)
        except asyncio.TimeoutError:pass
    return False


def cached(s, item):
    key='idle:'+item['id']
    clock=ledger(s)
    if key not in clock.items and not clock.reserve(key):return None
    return clock.publish(key,dict(item))
