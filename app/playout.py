"""Per-session deadline and parent tracking for silent, versioned H3 playback."""
import asyncio
import time
import os
from statistics import median
from collections import deque
from . import director

LONG_REPLY_SECONDS = 5.68


def silent_key(payload):
    return payload['size'], payload['frames'], payload['steps'], payload.get('spark')


def wait_policy(lead, budget, available, eta, uncertainty):
    """Do not extend the original wait cap. Only skip a predicted miss
    outside the error allowance. An unknown ETA may be a cache hit.
    """
    if not available:
        return 'unavailable', 0.
    if lead <= 0 or lead >= budget:
        return ('expired' if lead <= 0 else 'covered'), 0.
    cap = min(3.85, lead + .10)
    if eta is not None and eta - uncertainty > cap:
        return 'too_late', 0.
    return 'bridge', cap


class Playout:
    def __init__(self):
        self.version = self.planning = None
        self.pending = self.finish = self.preempt = None
        self.captures = set()
        self.ready = deque(maxlen=4)  # Displayed clip plus three published successors.
        self.warm = None
        self.parent = self.deadline = None
        self.samples = {}
        self.candidate = None

    def rendering(self, payload, parent, *, started=None):
        if asyncio.current_task() is not self.pending:
            return
        key = silent_key(payload)
        valid = (parent == self.parent and payload.get('audio') == 'none'
                 and payload.get('_publish_fps') == 16 and bool(payload.get('_context')))
        self.candidate = (key, started if started is not None else time.monotonic(), valid)

    def idle_reserve(self, payload):
        """Reserve the long-reply budget and at least 50% over recent same-size work."""
        if payload.get('audio') != 'none' or payload.get('_publish_fps') != 16:
            return None
        recent = self.samples.get(silent_key(payload))
        return max(LONG_REPLY_SECONDS, 1.5 * max(recent)) if recent else None

    def estimate(self, now):
        if self.candidate is None:
            return None, .0, True
        key, started, valid = self.candidate
        recent = self.samples.get(key, ())
        if len(recent) >= 2:
            expected = median(recent)
            slack = max(.45, expected - min(recent) + .20)
        else:
            # Warm silent 85/16 priors. Leave more room for first clips,
            # custom sizes, decoder changes and an unknown warmup state.
            size, frames, steps, _ = key
            expected = {'320x512':3.57, '384x640':4.78, '512x640':5.58}.get(size)
            if not expected or steps != 4 or frames not in (90, 107):
                return None, 0., valid
            slack = 1.1 if frames == 90 else .80
        return max(0., expected - (now - started)), slack, valid

    def matches(self, version):
        return bool(version and self.version == version)

    def yield_pending(self):
        # Keep published parents. The idle renderer observes this exact task
        # at its next poll and DELETEs only its own Tela job.
        if self.pending and not self.pending.done():
            self.preempt = self.pending

    def on_input(self, revision):
        self.planning = revision
        self.yield_pending()

    def confirm(self, token, remaining):
        # Position comes from the playing element on the client. An old
        # notification cannot resurrect a discarded branch.
        if not token or not isinstance(remaining, (int, float)) or not 0 <= remaining <= 6:
            return
        for item, end in self.ready:
            if item == token:
                delta = time.monotonic() + remaining - end
                self.ready = deque(((key, t + delta) for key, t in self.ready if t >= end), maxlen=self.ready.maxlen)
                if self.parent and any(key == self.parent for key, _ in self.ready):
                    self.deadline += delta
                return

    def launch(self, s, body, generate):
        # lead runs to the end of the *parent*, not the requested clip.
        version = body['version']
        if not self.matches(version):
            self.version = version
            self.ready.clear()
        lead = body.get('lead', 0)
        if not isinstance(lead, (int, float)) or not 0 <= lead <= 18:
            lead = 0
        self.candidate = None
        self.parent = body.get('parent')
        self.deadline = time.monotonic() + lead

        async def run():
            result = await generate(s, body, flow=self)
            successor = result.pop('_successor', None) if isinstance(result, dict) else None
            if (self is s.playout and not s.closed and self.pending is asyncio.current_task()
                    and self.pending is not self.preempt
                    and isinstance(result, dict) and result.get('audible') is False
                    and result.get('parent') == self.parent and result.get('version') == self.version
                    and result.get('session') == s.id):
                if self.candidate:
                    key, started, valid = self.candidate
                    if valid:
                        self.samples.setdefault(key, deque(maxlen=7)).append(time.monotonic() - started)
                end = max(time.monotonic(), self.deadline) + result['duration']
                self.ready.append((result['id'], end))
                if successor:
                    successor.adopt(end - time.monotonic())
            elif successor:
                await successor.discard()
            return result

        self.pending = s.track(run())
        return self.pending

    async def reserve(self, s, result):
        """Only finish a needed silent clip. Never wait for a speculative grandchild."""
        if not self.matches(result['record']['version']):
            return
        shot = result['parts'][0]['shot']
        directed = director.motion(shot) or director.lens.directed(shot) or shot['changed']
        long = directed or result.get('multi_shot') or len(result['parts']) > 1 or not result['parts'][0]['text']
        budget = LONG_REPLY_SECONDS if long else 4.55
        start = time.monotonic()
        lead = (self.ready[-1][1] if self.ready else self.deadline or start) - start
        task = self.pending
        revision = getattr(s, 'revision', None)
        eta, slack, valid = self.estimate(start)
        current = bool(task and task is not self.preempt and not task.done())
        same_branch = not self.ready or self.parent == self.ready[-1][0]
        available = current and valid and same_branch and self is s.playout and not s.closed
        if os.getenv('H3_IDLE_ETA', '1') == '0':
            eta, available = None, current
        decision, timeout = wait_policy(lead, budget, available, eta, slack)
        old_anchor = self.ready[-1][0] if self.ready else None
        if timeout:
            self.finish = task
            try:
                await asyncio.wait([task], timeout=timeout)
            finally:
                if self.finish is task:
                    self.finish = None
        if (s.closed or self is not s.playout or getattr(s, 'revision', None) != revision
                or not self.matches(result['record']['version'])):
            return
        if current and self.pending is task and not task.done():
            self.preempt = task
        now = time.monotonic()
        anchor = None
        for token, end in self.ready:
            anchor = token
            if end >= now + budget:
                break
        s.emit('playout', lead_s=round(lead, 3), wait_s=round(now-start, 3),
               budget_s=budget, anchor=anchor, decision=decision, available=available,
               eta_s=round(eta, 3) if eta is not None else None, uncertainty_s=round(slack, 3),
               cap_s=round(timeout, 3), hit=bool(timeout and anchor and anchor != old_anchor))
        return anchor
