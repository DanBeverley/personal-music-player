"""Session-scoped relay for standard YouTube VOD audio. No signed URLs leave the API."""
from collections import OrderedDict
from dataclasses import dataclass, field
import math
import os
import re
import threading
import time
from urllib.parse import urljoin, urlsplit
from uuid import uuid4

from fastapi import HTTPException
from fastapi.responses import RedirectResponse, Response

from . import stream_sources as sources
from . import hls_capture
from .acquisition_metrics import observe, SegmentWindow
from ..playback_policy import demand_driven
from .acquisition_budget import acquisition, allow_background_lookup, shared_admission

PART = re.compile(r'hls-([a-f0-9]{32})-(index\.m3u8|[0-9]{1,5}\.(?:ts|aac))')
_HEADERS = {'Cache-Control': 'private, no-store', 'X-Auralis-Stream-Cache': 'hls'}
_sessions = OrderedDict()
# Native media may open the same URL twice. Never carry a provider denial
# across playback sessions or from speculative queue work into a real play.
_rejected_opens = OrderedDict()
_DUPLICATE_SECONDS = 3.0
_window = SegmentWindow()
_lock = threading.Lock()
# Serialize duplicate opens without holding the session registry during I/O.
_slots = [threading.Lock() for _ in range(64)]


def _check_url(url):
    parts = urlsplit(url)
    if ('\\' in url or parts.scheme != 'https' or not (parts.hostname or '').endswith('.googlevideo.com')
            or parts.port not in (None, 443) or parts.username is not None):
        raise ValueError('invalid media origin')
    return url


def _fetch(server, url, headers, limit):
    # CDN hand-offs can change the base for relative playlist entries.
    # Validate each hop before issuing a request and never forward credentials.
    url = _check_url(url)
    for hop in range(3):
        with server.upstream_http.get(url, headers=headers, stream=True,
                                      allow_redirects=False, timeout=(4, 10)) as response:
            response.raise_for_status()
            if response.status_code in (301, 302, 303, 307, 308):
                location = response.headers.get('Location')
                if not location or hop == 2:
                    raise ValueError('invalid media redirect')
                url = _check_url(urljoin(url, location))
                headers = {k: v for k, v in headers.items()
                           if k.lower() in ('user-agent', 'accept', 'accept-language')}
                continue
            if response.status_code != 200:
                raise ValueError('unexpected upstream response')
            data = bytearray()
            for chunk in response.iter_content(65536):
                if len(data) + len(chunk) > limit:
                    raise ValueError('oversized media response')
                data.extend(chunk)
            return url, bytes(data)


def _read(server, url, headers, limit):
    return _fetch(server, url, headers, limit)[1]


def parse_playlist(url, data):
    lines = data.decode('utf-8-sig').strip().splitlines()
    if not lines or lines[0] != '#EXTM3U' or lines[-1] != '#EXT-X-ENDLIST':
        raise ValueError('expected finite media playlist')
    durations, urls = [], []
    for line in lines:
        if line.startswith(('#EXT-X-KEY:', '#EXT-X-MAP:', '#EXT-X-BYTERANGE:', '#EXT-X-DISCONTINUITY')):
            raise ValueError('unsupported playlist feature')
        if line.startswith('#EXTINF:'):
            duration = float(line[8:].split(',')[0])
            if not 0 < duration <= 30 or len(durations) != len(urls) or len(urls) >= 10000:
                raise ValueError('invalid segment timing')
            durations.append(duration)
        elif line and not line.startswith('#'):
            if len(durations) != len(urls) + 1:
                raise ValueError('missing segment timing')
            urls.append(_check_url(urljoin(url, line)))
    if not urls or len(durations) != len(urls) or sum(durations) > 86400:
        raise ValueError('invalid playlist length')
    return tuple(durations), urls


def _load(server, video_id, background):
    info = sources.extract_hls_info(server, video_id, background)
    trace = sources.playback_trace_context.get()
    if trace is not None:
        trace['extractionStage'] = 'playlist'
    url, headers = info['url'], info['headers']
    base, manifest = _fetch(server, url, headers, 16 << 20)
    durations, urls = parse_playlist(base, manifest)
    if abs(sum(durations) - float(info['duration'])) > 2:
        raise ValueError('incomplete playlist')
    return durations, urls, headers


def _container(data):
    if len(data) >= 376 and len(data) % 188 == 0 and data[0] == data[188] == 71:
        return 'ts'
    # Packed AAC starts with the HLS timestamp ID3 tag, followed by ADTS.
    if data.startswith(b'ID3') and len(data) >= 10 and max(data[6:10]) < 128:
        offset = 10 + sum(value << shift for value, shift in zip(data[6:10], (21, 14, 7, 0)))
        if len(data) >= offset + 7 and data[offset] == 255 and data[offset+1] & 0xf6 == 0xf0:
            return 'aac'
    raise ValueError('invalid media segment')


@dataclass
class Session:
    video_id: str
    durations: tuple
    urls: list
    headers: dict
    extension: str = ''
    token: str = field(default_factory=lambda: uuid4().hex)
    lock: threading.Lock = field(default_factory=threading.Lock)
    recent: OrderedDict = field(default_factory=OrderedDict)
    capture: hls_capture.Capture | None = None
    shareable: bool = True
    created: float = field(default_factory=time.monotonic)

    def playlist(self):
        lines = ['#EXTM3U', '#EXT-X-VERSION:3', '#EXT-X-PLAYLIST-TYPE:VOD',
                 f'#EXT-X-TARGETDURATION:{math.ceil(max(self.durations))}']
        for i, duration in enumerate(self.durations):
            lines.extend((f'#EXTINF:{duration:.8f},', f'hls-{self.token}-{i}.{self.extension}'))
        return '\n'.join(lines + ['#EXT-X-ENDLIST', ''])

    def segment(self, server, index, *, opening=False):
        if not 0 <= index < len(self.urls):
            raise HTTPException(404, 'Unknown segment')
        with self.lock:
            if index in self.recent:
                self.recent.move_to_end(index)
                observe('fragment_hit')
                return self.recent[index]
            if self.capture:
                retained = _window.get((self.token, index))
                if retained is not None:
                    observe('fragment_hit')
                    return retained
                saved = self.capture.read(index)
                if saved is not None:
                    observe('fragment_hit')
                    return saved
            for attempt in range(2):
                try:
                    observe('fragment_fetch')
                    data = _read(server, self.urls[index], self.headers, 2 << 20)
                    break
                except Exception as exc:
                    if getattr(getattr(exc, 'response', None), 'status_code', None) == 403:
                        observe('media_403')
                    if (opening or attempt or
                            getattr(getattr(exc, 'response', None), 'status_code', None) != 403):
                        raise
                    with acquisition(foreground=False):
                        durations, urls, headers = _load(server, self.video_id, False)
                    if durations != self.durations or urls[index] == self.urls[index]:
                        raise ValueError('incompatible or unchanged playlist') from exc
                    self.urls, self.headers = urls, headers
            container = _container(data)
            if self.extension and self.extension != container:
                raise ValueError('segment container changed')
            self.extension = container
            if self.capture:
                _window.put((self.token, index), data)
                self.capture.add(index, data, container)
            self.recent[index] = data
            while len(self.recent) > 4:
                self.recent.popitem(last=False)
            return data


def _remember_denial(key, background, status):
    if background or not key[1]:
        return
    with _lock:
        _rejected_opens[key] = (time.monotonic() + _DUPLICATE_SECONDS, status)
        _rejected_opens.move_to_end(key)
        while len(_rejected_opens) > 128:
            _rejected_opens.popitem(last=False)


def _denial(status):
    trace = sources.playback_trace_context.get()
    if trace is not None:
        if status == 429:
            trace['providerHttpStatus'] = 429
            trace.setdefault('rateLimitStage', 'hls_open')
        else:
            trace['verificationRequired'] = True
    code = 'provider_rate_limited' if status == 429 else 'provider_restricted'
    return HTTPException(status, detail={'code': code}, headers={'Cache-Control': 'no-store'})


def start(server, video_id, session, background, expected, mismatch, *, inline=False):
    key = (video_id, session)
    with _slots[hash(video_id) % len(_slots)]:
        with _lock:
            current = _sessions.get(key)
            if (current and current.shareable and time.monotonic() - current.created < 86400
                    and not mismatch(expected, sum(current.durations))):
                _sessions.move_to_end(key)
                return _response(current, inline)
            # Only share a validated public recording with a recent, overlapping
            # listener. Failed preparation has no registry entry.
            if (not getattr(server, 'AURALIS_YTDLP_COOKIES_PATH', None)
                    and not os.getenv('AURALIS_YTDLP_COOKIES_PATH')
                    and os.getenv('NEATIE_HLS_SHARE', '1') == '1'):
                for other_key in reversed(_sessions):
                    other = _sessions[other_key]
                    if (other.shareable and other.video_id == video_id
                            and time.monotonic() - other.created < 90
                            and not mismatch(expected, sum(other.durations))):
                        _sessions.move_to_end(other_key)
                        return _response(other, inline)
            rejected = _rejected_opens.get(key)
            if session and not background and rejected and rejected[0] > time.monotonic():
                trace = sources.playback_trace_context.get()
                if trace is not None:
                    trace['duplicateOpen'] = True
                raise _denial(rejected[1]) from None
        if background and allow_background_lookup(False) is False:
            raise HTTPException(503, detail={'code': 'preparation_busy'})
        try:
            with acquisition(foreground=not background):
                item = Session(video_id, *_load(server, video_id, background))
                if mismatch(expected, sum(item.durations)):
                    raise HTTPException(422, detail={'code': 'playback_duration_mismatch'})
                item.capture = hls_capture.new_capture(server, video_id, item.durations)
                trace = sources.playback_trace_context.get()
                if trace is not None:
                    trace['extractionStage'] = 'first_segment'
                item.segment(server, 0, opening=True)
                if trace is not None:
                    trace['extractionStage'] = 'ready'
        except HTTPException:
            raise
        except Exception as exc:
            flags = getattr(exc, '_auralis_extractor_flags', ())
            status = sources.provider_status(exc)
            if status == 429:
                _remember_denial(key, background, 429)
                raise _denial(429) from None
            failure = sources.classify_stream_failure(exc)
            reason = str(exc).casefold()
            verification = 'not a bot' in reason
            if (verification or 'sign_in_required' in flags
                    or 'sign in to confirm' in reason):
                if not demand_driven() and 'confirm your age' not in str(exc).lower():
                    shared_admission(challenge=True)
                if verification:
                    _remember_denial(key, background, 403)
                    raise _denial(403) from None
                raise HTTPException(403, detail={'code': 'provider_restricted'}) from None
            if failure['code'] in ('video_unavailable', 'preparation_busy'):
                raise HTTPException(failure['status_code'], detail={'code': failure['code']}) from None
            # Don't cache a failed probe, particularly one for a staged successor.
            print(f'[hls] opening failed type={type(exc).__name__} status={status}', flush=True)
            return None
        with _lock:
            _sessions[key] = item
            while len(_sessions) > 32:
                _sessions.popitem(last=False)
        if not background and not demand_driven():
            shared_admission(recovered=True)
        return _response(item, inline)


def _response(item, inline):
    if inline:
        return Response(item.playlist(), media_type='application/vnd.apple.mpegurl', headers=_HEADERS)
    return RedirectResponse(f'hls-{item.token}-index.m3u8', status_code=302, headers=_HEADERS)


def serve(server, token, name):
    with _lock:
        found = next(((key, s) for key, s in _sessions.items() if s.token == token), None)
        if not found or time.monotonic() - found[1].created >= 86400:
            raise HTTPException(410, 'Expired HLS session')
        key, item = found
        _sessions.move_to_end(key)
    if name == 'index.m3u8':
        return Response(item.playlist(), media_type='application/vnd.apple.mpegurl', headers=_HEADERS)
    if not name.endswith('.' + item.extension):
        raise HTTPException(404, 'Unknown segment')
    try:
        data = item.segment(server, int(name.split('.')[0]))
    except HTTPException:
        raise
    except Exception as exc:
        if sources.provider_status(exc) == 429:
            shared_admission(challenge=True)
            observe('rate_limit')
            raise HTTPException(429, detail={'code': 'provider_rate_limited'},
                                headers={'Cache-Control': 'no-store'}) from None
        # Existing listeners can still retry, but a fresh play must resolve again.
        with _lock:
            item.shareable = False
        raise HTTPException(502, 'Segment delivery failed') from None
    return Response(data, media_type='video/mp2t' if item.extension == 'ts' else 'audio/aac', headers=_HEADERS)
