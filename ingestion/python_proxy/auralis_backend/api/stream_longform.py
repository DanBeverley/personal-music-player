"""Serve indexed AAC as native HLS without buffering a whole mix."""
import math
import re
import struct
import subprocess
import time
import uuid
from collections import OrderedDict
from dataclasses import dataclass, field
from threading import Lock
from typing import Callable

from fastapi import HTTPException
from fastapi.responses import RedirectResponse, Response

from .stream_core_runtime import (
    PlaybackSourceExpired, get_cached_stream_chunk, iter_upstream_stream,
    parse_byte_range, stream_chunk_matches,
)
from .stream_sources import refresh_stream_info

PART = re.compile(r'([a-f0-9]{32})-(index\.m3u8|[0-9]{1,5}\.ts)')
_sessions = OrderedDict()
_lock = Lock()


@dataclass
class Mix:
    video_id: str
    info: dict
    total: int
    header: bytes
    init_size: int
    parts: list
    duration: float
    read_local: Callable | None = None
    capture_session: str = ""
    read_ts: Callable | None = None
    renewal: Lock = field(default_factory=Lock)
    expires: float = field(default_factory=lambda: time.monotonic() + 86400)


class IndexedAudio(Exception):
    """Hand off from shared verification before writing any media bytes."""

    def __init__(self, mix):
        super().__init__('indexed_audio')
        self.mix = mix


def parse_mix(video_id, info, data, total):
    # Only accept a flat, contiguous MP4 segment index. Bound memory and
    # upstream work even if the provider returns corrupt lengths.
    pos = 0
    for kind in (b'ftyp', b'moov', b'sidx'):
        if pos + 8 > len(data):
            raise ValueError('incomplete init')
        size, tag = struct.unpack_from('>I4s', data, pos)
        end = pos + size
        if tag != kind or size < 8 or end > min(len(data), 131072):
            raise ValueError('unsupported box')
        if kind != b'sidx':
            pos = end
    if size < 32 or b'mp4a' not in data[:pos] or b'mvex' not in data[:pos]:
        raise ValueError('expected fragmented AAC')
    version = data[pos+8]
    scale = int.from_bytes(data[pos+16:pos+20], 'big')
    first = pos + (32 if version == 0 else 40)
    count = int.from_bytes(data[first-2:first], 'big')
    if (version > 1 or not scale or not count or first + count*12 != end
            or any(data[pos+20:first-4]) or data[end+4:end+8] != b'moof'):
        raise ValueError('invalid index')
    offset = end
    parts = []
    ticks = 0
    for length, duration, _ in struct.iter_unpack('>III', data[first:end]):
        if not 16 <= length <= 2**20 or not 0 < duration <= 30*scale:
            raise ValueError('invalid fragment')
        parts.append((offset, length, duration/scale))
        offset += length
        ticks += duration
    if offset != total or not 0 < ticks/scale <= 86400:
        raise ValueError('inconsistent index')
    return Mix(video_id, info, total, data[:end], pos, parts, ticks/scale)


def start_mix(mix):
    token = uuid.uuid4().hex
    with _lock:
        for old in [k for k, v in _sessions.items() if v.expires <= time.monotonic()]:
            _sessions.pop(old)
        _sessions[token] = mix
        while len(_sessions) > 48:
            _sessions.popitem(last=False)
    return RedirectResponse(f'{token}-index.m3u8', status_code=302, headers={
        'Cache-Control': 'no-store', 'X-Auralis-Stream-Cache': 'indexed_aac'})


def _playlist(token, mix):
    target = math.ceil(max(part[2] for part in mix.parts))
    lines = ['#EXTM3U', '#EXT-X-VERSION:3', '#EXT-X-PLAYLIST-TYPE:VOD',
             f'#EXT-X-TARGETDURATION:{target}']
    for i, (_, _, duration) in enumerate(mix.parts):
        lines.extend((f'#EXTINF:{duration:.8f},', f'{token}-{i}.ts'))
    return '\n'.join(lines + ['#EXT-X-ENDLIST', ''])


def _renew(server, mix, previous):
    with mix.renewal:
        if mix.info is not previous:
            return
        fresh = refresh_stream_info(server, mix.video_id)
        prefix = get_cached_stream_chunk(server, mix.video_id)
        if (not stream_chunk_matches(prefix, fresh) or prefix['total_length'] != mix.total
                or not prefix['bytes'].startswith(mix.header)):
            raise HTTPException(410, 'Long-form recording changed')
        mix.info = fresh


def _fragment(server, mix, offset, length):
    info = mix.info
    if mix.read_local:
        data = mix.read_local(offset, length)
        if data and len(data) == length and data[4:8] == b'moof':
            return data
    prefix = get_cached_stream_chunk(server, mix.video_id)
    if (stream_chunk_matches(prefix, info) and len(prefix['bytes']) >= offset+length
            and prefix['total_length'] == mix.total and prefix['bytes'].startswith(mix.header)):
        data = prefix['bytes'][offset:offset+length]
        if data[4:8] == b'moof':
            return data
    renewed = float(info.get('expires_at') or 0) <= time.time() + 30
    if renewed:
        _renew(server, mix, info)
    for attempt in range(2):
        info = mix.info
        try:
            data = b''.join(iter_upstream_stream(
                server, mix.video_id, {**info, 'pinned': True}, offset, offset+length-1,
                expected_total_length=mix.total))
            if len(data) != length or data[4:8] != b'moof':
                raise ValueError('invalid fragment')
            return data
        except PlaybackSourceExpired:
            if renewed or attempt:
                raise
            _renew(server, mix, info)


def _transport_stream(mix, fragment):
    # Preserve the absolute decode clock across independent range requests.
    # Stream copy only: no transcoding, no temporary media files.
    result = subprocess.run([
        'ffmpeg', '-nostdin', '-v', 'error', '-xerror', '-copyts',
        '-protocol_whitelist', 'pipe', '-f', 'mov', '-i', 'pipe:0',
        '-map', '0:a:0', '-c:a', 'copy', '-muxdelay', '0',
        '-mpegts_copyts', '1', '-f', 'mpegts', 'pipe:1',
    ], input=mix.header[:mix.init_size] + fragment, stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL, timeout=5, check=True)
    if not result.stdout or len(result.stdout) % 188:
        raise ValueError('invalid transport stream')
    return result.stdout


def serve_part(server, token, name, request):
    with _lock:
        mix = _sessions.get(token)
        if not mix or mix.expires <= time.monotonic():
            _sessions.pop(token, None)
            raise HTTPException(410, 'Long-form session expired')
        _sessions.move_to_end(token)
    headers = {'Cache-Control': 'private, no-store'}
    if name == 'index.m3u8':
        return Response(_playlist(token, mix), media_type='application/vnd.apple.mpegurl', headers=headers)
    index = int(name.split('.')[0])
    if index >= len(mix.parts):
        raise HTTPException(404)
    try:
        if mix.read_ts:
            data = mix.read_ts(index)
        else:
            fragment = _fragment(server, mix, *mix.parts[index][:2])
            data = _transport_stream(mix, fragment)
        if mix.capture_session and not mix.read_ts:
            from .continuity import store
            if store:
                offset = mix.parts[index][0]
                if index == 0:
                    store.append(mix.video_id, mix.capture_session, mix.total, 0, mix.header)
                store.append(mix.video_id, mix.capture_session, mix.total, offset, fragment)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(502, 'Long-form fragment unavailable') from exc
    headers['Accept-Ranges'] = 'bytes'
    requested = request.headers.get('range')
    if requested:
        bounds = parse_byte_range(requested, len(data))
        if not bounds:
            raise HTTPException(416, headers={'Content-Range': f'bytes */{len(data)}'})
        start, end = bounds
        headers['Content-Range'] = f'bytes {start}-{end}/{len(data)}'
        data = data[start:end+1]
    return Response(data, status_code=206 if requested else 200, media_type='video/mp2t', headers=headers)
