"""Range delivery for a bounded queue window made from existing AAC objects."""
from __future__ import annotations

import os
import re
import time
from dataclasses import dataclass
from threading import Lock
from uuid import uuid4

from botocore.exceptions import BotoCoreError, ClientError
from fastapi import HTTPException, Response

from .mp4_audio import IndexedAacWindow, build_indexed_aac_window
from .stream_buffers import parse_byte_range, prepared_cached_object
from .stream_cache import cached_resource_version, current_audio_index, get_stream_cache
from .stream_runtime import _audio_response, playback_source_candidates_batch

_PREFIX_BYTES = 320 * 1024
_SPAN_BYTES = 32 * 1024**2
_TTL_SECONDS = 45 * 60
_MAX_WINDOWS = 16
_lock = Lock()
_build_slot = Lock()
_windows = {}
_misses = {}
_build_times = []


@dataclass(frozen=True)
class QueueWindow:
    token: str
    tracks: tuple[str, ...]
    sources: tuple
    index: IndexedAacWindow
    expires: float

    @property
    def total(self):
        return len(self.index.header) + sum(last - first + 1 for first, last in self.index.ranges)

    def describe(self):
        return {
            'path': f'/playback/stream/window/{self.token}',
            'tracks': self.tracks,
            'boundaries': self.index.boundaries,
            'expires_at': self.expires,
        }

    def read(self, cache, start, end):
        header = self.index.header
        if start < len(header):
            yield header[start:min(len(header), end + 1)]
        offset = len(header)
        for (key, metadata), (first, last) in zip(self.sources, self.index.ranges):
            limit = offset + last - first + 1
            if start < limit and end >= offset:
                yield from cache.iter_object(
                    key, start=first + max(0, start - offset),
                    end=first + min(last - first, end - offset), expected=metadata,
                )
            offset = limit
            if end < offset:
                break


def _build(server, ids, now):
    cache = get_stream_cache(server)
    if cache.backend_name != 'r2':
        return None
    candidates = playback_source_candidates_batch(server, ids)
    sources, inputs = [], []
    total = 0
    for key in ids:
        source = next((s['source_id'] for s in candidates.get(key, [])
                       if s['provider'] == 'youtube'), None)
        if not source:
            break
        head = (prepared_cached_object(server, source, 'aac-v1')
                or cache.head_variant(source, 'aac-v1')
                or prepared_cached_object(server, source)
                or cache.head_variant(source, 'seek-v2'))
        if not head or not head.get('etag') or not (
            head.get('content_type', '').split(';')[0] == 'audio/mp4'
            and current_audio_index(head) and cached_resource_version(head)
        ):
            break
        length = int(head.get('content_length') or 0)
        if not 0 < length or total + length > _SPAN_BYTES:
            break
        prefix = b''.join(cache.iter_object(
            source, start=0, end=min(length, _PREFIX_BYTES) - 1, expected=head,
        ))
        if len(prefix) != min(length, _PREFIX_BYTES):
            break
        inputs.append((prefix, length))
        sources.append((source, head))
        total += length
    while len(inputs) >= 2:
        try:
            index = build_indexed_aac_window(inputs)
            if index.boundaries[-1] > 1200:
                raise ValueError('Audio window is longer than twenty minutes')
        except (ValueError, OverflowError):
            inputs.pop()
            sources.pop()
        else:
            return QueueWindow(uuid4().hex, ids[:len(inputs)], tuple(sources), index,
                               now + _TTL_SECONDS)
    return None


def prepare_playback_window(server, tracks):
    if os.environ.get('NEATIE_INDEXED_AUDIO_WINDOW') != '1':
        return {'window': None}
    ids = tuple(tracks)
    if not 2 <= len(ids) <= 4 or len(set(ids)) != len(ids) or any(
        not 0 < len(track) <= 160 for track in ids
    ):
        raise HTTPException(422, 'Invalid playback window')
    now = time.time()
    with _lock:
        for token, window in list(_windows.items()):
            if window.expires <= now:
                del _windows[token]
        for key, until in list(_misses.items()):
            if until <= now:
                del _misses[key]
        existing = next((w for w in _windows.values() if
                         w.expires > now + 1200 and
                         w.tracks == ids[:len(w.tracks)] and
                         (w.tracks == ids or ids in _misses)), None)
        if existing:
            return {'window': existing.describe()}
        _build_times[:] = [at for at in _build_times if now - at < 60]
        if (len(_windows) >= _MAX_WINDOWS or ids in _misses or len(_build_times) >= 12
                or not _build_slot.acquire(False)):
            return {'window': None}
        _build_times.append(now)
    try:
        try:
            window = _build(server, ids, now)
        except (BotoCoreError, ClientError, OSError, ValueError):
            window = None
        with _lock:
            if len(_misses) < 64:
                _misses[ids] = now + 30
            if window is not None:
                _windows[window.token] = window
        return {'window': window.describe() if window else None}
    finally:
        _build_slot.release()


def deliver_playback_window(server, token, request):
    if not re.fullmatch('[a-f0-9]{32}', token):
        raise HTTPException(404, 'Playback window not found')
    with _lock:
        window = _windows.get(token)
    if window is None or time.time() >= window.expires:
        raise HTTPException(404, 'Playback window not found')
    total = window.total
    requested = request.headers.get('range')
    byte_range = parse_byte_range(requested, total)
    headers = {'Accept-Ranges': 'bytes', 'Cache-Control': 'private, no-store'}
    if requested and byte_range is None:
        return Response(status_code=416, headers={**headers, 'Content-Range': f'bytes */{total}'})
    start, end = byte_range or (0, total - 1)
    headers['Content-Length'] = str(end - start + 1)
    if byte_range:
        headers['Content-Range'] = f'bytes {start}-{end}/{total}'
    status = 206 if byte_range else 200
    if request.method == 'HEAD':
        return Response(status_code=status, headers=headers, media_type='audio/mp4')
    return _audio_response(window.read(get_stream_cache(server), start, end),
                           status_code=status, headers=headers, media_type='audio/mp4')
