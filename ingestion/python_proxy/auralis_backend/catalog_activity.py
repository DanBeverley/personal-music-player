"""Bounded per-process outbound counters. No queries, identities or URLs."""
from collections import Counter
from threading import Lock
import json
import time

from requests import Session
from requests.adapters import HTTPAdapter

_lock = Lock()
_seconds = {}
_last_report = -10


def recent():
    now = int(time.monotonic())
    total = Counter()
    with _lock:
        for second, counts in _seconds.items():
            if 0 <= now - second < 60:
                total.update(counts)
    return dict(total)


def _count(provider, status):
    global _last_report
    second = int(time.monotonic())
    with _lock:
        for old in tuple(_seconds):
            if second - old >= 60:
                del _seconds[old]
        counts = _seconds.setdefault(second, Counter())
        counts[provider] += 1
        if status >= 400 or not status:
            counts[provider + ("_429" if status == 429 else "_403" if status == 403 else "_error")] += 1
        if second - _last_report < 10:
            return
        _last_report = second
    print("[EBB:catalog-window] " + json.dumps(recent()), flush=True)


class _CatalogAdapter(HTTPAdapter):
    def __init__(self, provider):
        super().__init__()
        self.provider = provider

    def send(self, request, **kwargs):
        status = 0
        try:
            response = super().send(request, **kwargs)
            status = response.status_code
            return response
        finally:
            _count(self.provider, status)


class MusicSession(Session):
    def __init__(self):
        super().__init__()
        self.mount("https://music.youtube.com/", _CatalogAdapter("music"))

    def request(self, *args, **kwargs):
        kwargs.setdefault("timeout", 30)
        return super().request(*args, **kwargs)


def upstream_session():
    session = Session()
    session.mount("https://www.googleapis.com/youtube/", _CatalogAdapter("data"))
    return session
