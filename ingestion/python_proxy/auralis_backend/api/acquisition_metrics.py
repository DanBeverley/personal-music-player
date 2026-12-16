"""Process-level acquisition counters. Never record identifiers or provider text."""
from collections import Counter, OrderedDict
import json
from uuid import uuid4
import threading
import time

_lock = threading.Lock()
_instance = uuid4().hex
_totals = Counter()
_next_report = 0.0


def observe(event):
    global _next_report
    with _lock:
        _totals[event] += 1
        now = time.monotonic()
        if now < _next_report and event not in ('verification', 'media_403', 'rate_limit', 'recovered'):
            return
        _next_report = now + 60
        sample = dict(_totals)
    print('[EBB:acquisition] ' + json.dumps(dict(instance=_instance, totals=sample)), flush=True)


class SegmentWindow:
    """Small, process-wide byte limit for revisits within the same HLS session."""
    def __init__(self, limit=32 << 20):
        self.limit = limit
        self.used = 0
        self.parts = OrderedDict()
        self.lock = threading.Lock()

    def get(self, key):
        with self.lock:
            pair = self.parts.get(key)
            if pair is None:
                return None
            end, data = pair
            if time.monotonic() >= end:
                del self.parts[key]
                self.used -= len(data)
                return None
            self.parts.move_to_end(key)
            return data

    def put(self, key, data):
        if len(data) > self.limit:
            return
        with self.lock:
            old = self.parts.pop(key, None)
            if old:
                self.used -= len(old[1])
            self.parts[key] = (time.monotonic() + 300, data)
            self.used += len(data)
            while self.used > self.limit:
                _, (_, evicted) = self.parts.popitem(last=False)
                self.used -= len(evicted)

