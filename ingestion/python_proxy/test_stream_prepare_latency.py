from __future__ import annotations

from collections import deque
from concurrent.futures import ThreadPoolExecutor
from threading import Event, Lock
import pytest
from types import SimpleNamespace
import pathlib
import requests
import sys
import time
import unittest
from unittest.mock import MagicMock, patch

CURRENT_DIR = pathlib.Path(__file__).resolve().parent
if str(CURRENT_DIR) not in sys.path:
    sys.path.insert(0, str(CURRENT_DIR))

from fastapi import HTTPException

from auralis_backend.api import (
    media_runtime,
    stream_cache,
    stream_core_runtime,
    stream_runtime,
    stream_sources,
)


def test_pinned_media_denial_stops_repeating_the_same_upstream_range():
    server = _fake_server()
    video = 'VIDEO_ID_01'
    source = {'url': 'https://media.example/signed', 'pinned': True}
    until = time.time() + 300
    for session in ('', 'one', 'two'):
        stream_sources._remember_selected_stream(server, video, session, source, until)
    server.stream_info_cache[video] = {'payload': source, 'expires_at': until}
    response = requests.Response()
    response.status_code = 403
    server.upstream_http.get.side_effect = None
    server.upstream_http.get.return_value = response
    with patch.object(response, 'close'), patch.object(stream_sources, '_defer_stream_store') as deferred:
        with unittest.TestCase().assertRaises(stream_sources.PlaybackSourceExpired):
            next(stream_core_runtime.iter_upstream_stream(server, video, source, start=1048576))
        deferred.assert_called_once()
    assert server.upstream_http.get.call_count == 1
    assert video not in server.stream_info_cache
    assert stream_sources.selected_stream_info(server, video) is None
    for session in ('one', 'two'):
        with unittest.TestCase().assertRaises(stream_sources.PlaybackSourceExpired):
            stream_sources.selected_stream_info(server, video, session)


def test_media_diagnostics_compare_leases_and_exclude_upstream_secrets():
    server = _fake_server()
    video = 'VIDEO_ID_01'
    expires = int(time.time()) + 500
    source = {'url': f'https://media.example/audio?sig=secret-value&c=VISIONOS&expire={expires}', 'pinned': True,
              'direct_client': 'default', 'format_id': '140'}
    replacement = {**source, 'url': 'https://media.example/audio?sig=fresh-secret'}
    denied = requests.Response()
    denied.status_code = 403
    denied.raw = MagicMock()
    denied.headers['x-goog-error-code'] = 'AccessDenied'
    denied.headers['Set-Cookie'] = 'private-cookie'
    allowed = requests.Response()
    allowed.status_code = 206
    trace = {'bytes': 32768}
    token = stream_sources.playback_trace_context.set(trace)
    try:
        server.upstream_http.get.side_effect = [denied, allowed, allowed]
        with patch.object(stream_core_runtime, 'retire_rejected_stream'):
            with unittest.TestCase().assertRaises(stream_sources.PlaybackSourceExpired):
                stream_core_runtime.open_upstream_stream(server, video, source, start=65536)
        stream_core_runtime.open_upstream_stream(server, video, source, start=65536)
        stream_core_runtime.open_upstream_stream(server, video, replacement)
        entries = trace['providerMedia']
        assert entries[0]['providerReasonCode'] == 'AccessDenied'
        assert entries[0]['providerOffset'] == 65536
        assert entries[0]['apiBytesSent'] == 32768
        assert entries[0]['phase'] == 'continuation_range'
        assert entries[0]['mediaClientLabel'] == 'VISIONOS'
        assert 495 <= entries[0]['providerLeaseSeconds'] <= 500
        assert [item['status'] for item in entries] == [403, 206, 206]
        assert entries[0]['leaseFingerprint'] == entries[1]['leaseFingerprint']
        assert entries[0]['leaseFingerprint'] != entries[2]['leaseFingerprint']
        assert 'sig=' not in str(trace) and 'private-cookie' not in str(trace)
        for _ in range(12):
            stream_sources.record_media_response(source, allowed, phase='opening_range')
        assert len(trace['providerMedia']) == 8
        assert trace['providerMedia'][0]['status'] == 403
    finally:
        stream_sources.playback_trace_context.reset(token)
        server.stream_warm_executor.shutdown(wait=True)


def test_cold_standard_stream_reuses_one_open_response_past_one_mib(monkeypatch):
    monkeypatch.setenv('NEATIE_COLD_COMBINED_READ', '1')
    monkeypatch.setenv('NEATIE_RETAIN_STARTUP_READ', '1')
    server = _fake_server()
    video = 'VIDEO_ID_01'
    source = {'url': 'https://media.example/audio', 'direct_client': 'default'}
    audio = bytes(range(256)) * 6000
    response = MagicMock(status_code=206, headers={
        'content-type': 'audio/mp4',
        'content-range': f'bytes 0-{len(audio)-1}/{len(audio)}',
        'content-length': str(len(audio)),
    })
    response.iter_content.return_value = (
        audio[start:start+65536] for start in range(0, len(audio), 65536)
    )
    server.upstream_http.get.side_effect = [response, AssertionError('unnecessary continuation')]
    try:
        validated = stream_sources.validate_stream_info(server, video, source)
        cached = stream_core_runtime.get_cached_stream_chunk(server, video)
        assert len(cached['bytes']) == 65536
        assert validated['startup_read_retained']
        continuation = stream_core_runtime.iter_initial_read(server, video, validated, cached, len(cached['bytes']))
        assert cached['bytes'] + b''.join(continuation) == audio
        assert server.upstream_http.get.call_args.kwargs['headers']['range'] == 'bytes=0-'
        server.upstream_http.get.assert_called_once()
        response.close.assert_called_once()
    finally:
        server.stream_warm_executor.shutdown()


def test_standard_pinned_continuation_requests_remaining_bytes():
    server = _fake_server()
    source = {'url': 'https://media.example/audio', 'direct_client': 'default', 'pinned': True}
    start = 1048576
    end = start + 2 * 1048576 - 1
    response = MagicMock(status_code=206, headers={
        'content-type': 'audio/mp4', 'content-range': f'bytes {start}-{end}/{end+1}',
    })
    response.iter_content.return_value = iter([b'a' * (end-start+1)])
    server.upstream_http.get.side_effect = [response]
    try:
        chunks = stream_core_runtime.iter_upstream_stream(server, 'VIDEO_ID_01', source,
                                                          start=start, expected_total_length=end+1)
        assert sum(map(len, chunks)) == end-start+1
        assert server.upstream_http.get.call_args.kwargs['headers']['range'] == f'bytes={start}-'
    finally:
        server.stream_warm_executor.shutdown()


def test_music_integrity_denial_revalidates_or_uses_standard_playback():
    old = 'https://media.googlevideo.com/videoplayback?c=WEB_REMIX&pot=old'
    new = 'https://media.googlevideo.com/videoplayback?c=WEB_REMIX&pot=new'
    standard = 'https://media.googlevideo.com/videoplayback?c=VISIONOS'
    total = 2_000_000
    for refresh_recovers in (True, False):
        server = _fake_server()
        try:
            def upstream(url, *, headers, **_kwargs):
                start, end = map(int, headers['range'].removeprefix('bytes=').split('-'))
                if start > 1_000_000 and (url == old or url == new and not refresh_recovers):
                    response = requests.Response()
                    response.status_code = 403
                    response.url = url
                    response.raw = MagicMock()
                    return response
                response = MagicMock(status_code=206)
                response.__enter__.return_value = response
                response.headers = {'content-type': 'audio/mp4',
                                    'content-range': f'bytes {start}-{end}/{total}'}
                response.iter_content.side_effect = lambda **_kw: iter([b'a' * (end - start + 1)])
                return response

            def extracted(*_args):
                options = stream_sources._ytdlp_opts(server)
                client = options['extractor_args']['youtube']['player_client'][0]
                refreshed = stream_sources._music_session_retry.get()
                if refreshed:
                    assert 'player_skip' not in options['extractor_args']['youtube']
                    assert options['cachedir'] is False
                    assert options['neatie_fast_acquisition'] is False
                return {'url': standard if client == 'default' else new if refreshed else old,
                        'direct_client': client, 'protocol': 'https'}

            server.upstream_http.get.side_effect = upstream
            trace = {}
            trace_token = stream_sources.playback_trace_context.set(trace)
            with patch.dict('os.environ', {'NEATIE_DIRECT_CLIENT': 'web_music',
                                          'NEATIE_RETAIN_STARTUP_READ': '0'}), patch.object(
                stream_sources, 'extract_stream_info', side_effect=extracted,
            ) as extract, patch.object(stream_sources, '_reset_music_integrity_session',
                                       return_value=True) as reset:
                info = stream_sources.get_stream_info(server, 'BLZWkjBXfN8', session='seek-test')
            assert info['url'] == (new if refresh_recovers else standard), [
                (entry.get('exceptionType'), entry.get('failureHttpStatus'))
                for entry in trace.get('acquisitionAttempts', [])
            ]
            assert extract.call_count == (2 if refresh_recovers else 3)
            reset.assert_called_once_with(server)
            assert not server.stream_failure_cache
        finally:
            stream_sources.playback_trace_context.reset(trace_token)
            server.stream_warm_executor.shutdown()


def test_music_integrity_reset_has_a_shared_cooldown_and_skips_background():
    server = _fake_server()
    server.AURALIS_YTDLP_PO_PROVIDER_URL = 'http://pot-provider:4416'
    server.upstream_http.post.return_value.__enter__.return_value.status_code = 200
    try:
        with patch.object(stream_sources, '_music_reset_attempts', {}):
            scope = stream_sources._background_acquisition.set(True)
            try:
                assert not stream_sources._reset_music_integrity_session(server)
                server.upstream_http.post.assert_not_called()
            finally:
                stream_sources._background_acquisition.reset(scope)
            assert stream_sources._reset_music_integrity_session(server)
            assert not stream_sources._reset_music_integrity_session(server)
        assert [call.args[0].rsplit('/', 1)[1] for call in server.upstream_http.post.call_args_list] == [
            'invalidate_it', 'invalidate_caches',
        ]
    finally:
        server.stream_warm_executor.shutdown()


def _audio_range_response(_url, *, headers, **_kwargs):
    media_size = 1024
    first, last = map(int, headers["range"].removeprefix("bytes=").split("-"))
    last = min(last, media_size - 1)
    response = MagicMock(status_code=206)
    response.headers = {
        "content-type": "audio/mp4",
        "content-range": f"bytes {first}-{last}/{media_size}",
    }
    response.iter_content.return_value = [b"x" * (last - first + 1)]
    return response


def _fake_server() -> SimpleNamespace:
    upstream_http = MagicMock()
    upstream_http.get.side_effect = _audio_range_response
    return SimpleNamespace(
        STREAM_CHUNK_TTL_SECONDS=1800,
        STREAM_INFO_TTL_SECONDS=21600,
        STREAM_WARM_CHUNK_BYTES=786432,
        PREPARE_SESSION_WORKERS=2,
        PREPARE_BACKGROUND_MAX_LOOKAHEAD=3,
        stream_info_cache={},
        stream_info_inflight={},
        stream_info_lock=Lock(),
        stream_failure_cache={},
        stream_failure_lock=Lock(),
        STREAM_FAILURE_COOLDOWN_SECONDS=900,
        AURALIS_YTDLP_COOKIES_PATH="",
        AURALIS_YTDLP_JS_RUNTIME="node",
        AURALIS_YTDLP_JS_RUNTIME_PATH="",
        AURALIS_YTDLP_PO_PROVIDER_URL="",
        upstream_http=upstream_http,
        stream_chunk_cache={},
        stream_chunk_lock=Lock(),
        stream_chunk_inflight={},
        stream_chunk_inflight_lock=Lock(),
        prepare_metrics=deque(maxlen=20),
        prepare_metrics_lock=Lock(),
        stream_warm_executor=ThreadPoolExecutor(max_workers=1),
    )


@pytest.mark.parametrize('overlap', [False, True])
def test_play_takes_over_failed_speculative_resolution(overlap):
    server = _fake_server()
    video = 'VIDEO_ID_01'
    entered, release, joined = Event(), Event(), Event()
    calls = []
    original = stream_sources._BackgroundResolution.result

    def wait_for_lookup(future, timeout=None):
        joined.set()
        return original(future, timeout)

    def extract(*args):
        background = stream_sources._background_acquisition.get()
        calls.append(background)
        if background:
            entered.set()
            assert release.wait(3)
            raise TimeoutError('speculative lookup failed')
        return {'url': 'https://media.example/accepted'}

    with (
        server.stream_warm_executor,
        patch.object(stream_sources, 'extract_stream_info', side_effect=extract),
        patch.object(stream_sources, 'validate_stream_info', side_effect=lambda s, v, info: info),
        patch.object(stream_sources._BackgroundResolution, 'result', wait_for_lookup),
        ThreadPoolExecutor(max_workers=3) as workers,
    ):
        lookup = stream_sources.get_stream_info
        def stage():
            from auralis_backend.api.acquisition_budget import successor_request
            with successor_request(True):
                return lookup(server, video, background=True)

        background = workers.submit(stage)
        assert entered.wait(3)
        if overlap:
            play = workers.submit(lookup, server, video)
            assert joined.wait(3)
        release.set()
        with pytest.raises(TimeoutError):
            background.result(timeout=4)
        if not overlap:
            with pytest.raises(stream_sources.CachedStreamFailure):
                lookup(server, video, background=True)
            play = workers.submit(lookup, server, video)
        assert play.result(timeout=4)['url'].endswith('/accepted')
        assert lookup(server, video, session='second')['url'].endswith('/accepted')
        assert calls == [True, False]
        assert not server.stream_failure_cache


@pytest.mark.parametrize('status,allowed', [(403, True), (429, False)])
def test_background_media_denial_can_be_reconsidered_once(status, allowed):
    server = _fake_server()
    video = 'VIDEO_ID_01'
    response = requests.Response()
    response.status_code = status
    denial = requests.HTTPError(response=response)
    stream_sources._mark_failure_stage(denial, 'media_preflight')
    from auralis_backend.api.acquisition_budget import successor_request
    with successor_request(True), server.stream_warm_executor, patch.object(stream_sources, 'extract_stream_info',
            return_value={'url': 'https://media.example/rejected'}) as extract, patch.object(
            stream_sources, 'validate_stream_info', side_effect=denial):
        with pytest.raises(requests.HTTPError):
            stream_sources.get_stream_info(server, video, background=True)
        first = extract.call_count
        with pytest.raises(requests.HTTPError if allowed else stream_sources.CachedStreamFailure):
            stream_sources.get_stream_info(server, video)
        assert extract.call_count == first * (2 if allowed else 1)
        with pytest.raises(stream_sources.CachedStreamFailure):
            stream_sources.get_stream_info(server, video)


@pytest.mark.parametrize('failure,status,code', [
    (RuntimeError('audio_resolver_busy'), 503, 'preparation_busy'),
    (TimeoutError(), 504, 'preparation_timeout'),
])
def test_canonical_play_preserves_transient_verification_errors(failure, status, code):
    from auralis_backend.discovery import source_registry as registry
    server = _fake_server()
    candidate = {'provider': 'youtube', 'source_id': 'BQxs17l4GEQ'}
    with (
        server.stream_warm_executor,
        patch.object(stream_runtime, 'playback_source_candidates', return_value=[]),
        patch.object(registry, '_load_sources', return_value={}),
        patch.object(registry, '_store_sources'),
        patch.object(registry, '_enumerate_youtube_sources', return_value=[candidate]),
        patch.object(stream_cache, 'get_stream_cache', return_value=SimpleNamespace(enabled=False)),
        patch.object(stream_core_runtime, 'get_stream_info', side_effect=failure) as resolve,
    ):
        with pytest.raises(HTTPException) as caught:
            stream_runtime.playback_resolve(server, 'recording:cochise|audioslave',
                                            title='Cochise', artist='Audioslave')
        resolve.assert_called_once_with(server, 'BQxs17l4GEQ', background=False)
        assert caught.value.status_code == status
        assert caught.value.detail['code'] == code
        if status == 503:
            assert caught.value.headers['Retry-After'] == '1'


def test_verified_foreground_denial_returns_to_fresh_standard_once(monkeypatch):
    monkeypatch.setenv('NEATIE_DIRECT_CLIENT', 'default')
    now = 0
    monkeypatch.setattr(stream_sources.time, 'perf_counter', lambda: now)
    for foreground, repeat_url, failures in (
        (True, False, 1), (True, False, 2), (True, True, 1),
        (True, False, 3), (False, False, 2),
    ):
        server = _fake_server()
        extractions, validations = [], []

        def extract(_server, _video_id, refresh=False):
            route = stream_sources._direct_client_override.get() or 'default'
            extractions.append((route, refresh))
            number = len(extractions)
            if repeat_url and number == 2:
                number = 1
            return {'url': f'https://media.example/{number}', 'direct_client': route}

        def validate(_server, _video_id, info):
            nonlocal now
            validations.append(info['url'])
            now += .25
            if len(validations) <= failures:
                denied = requests.Response()
                denied.status_code = 403
                error = requests.HTTPError(response=denied)
                stream_sources._mark_failure_stage(error, 'media_preflight')
                raise error
            return info

        try:
            with (
                stream_sources.verified_foreground_start(foreground),
                patch.object(stream_sources, 'extract_stream_info', side_effect=extract),
                patch.object(stream_sources, 'validate_stream_info', side_effect=validate),
                patch.object(stream_sources.time, 'sleep') as delay,
            ):
                if foreground and failures < 3:
                    info = stream_sources.get_stream_info(server, 'VIDEO_ID_01')
                    music = repeat_url or failures == 2
                    assert info['direct_client'] == ('web_music' if music else 'default')
                    assert info['url'].endswith('/3' if music else '/2')
                else:
                    with unittest.TestCase().assertRaises(requests.HTTPError):
                        stream_sources.get_stream_info(server, 'VIDEO_ID_01')
            expected = [('default', False)]
            if foreground:
                expected.append(('default', True))
                delay.assert_called_once_with(.50)
            else:
                delay.assert_not_called()
            if not foreground or repeat_url or failures >= 2:
                expected.append(('web_music', False))
            assert extractions == expected
            assert len(validations) == len(expected) - int(repeat_url)
            assert len(set(validations)) == len(validations)
        finally:
            server.stream_warm_executor.shutdown(wait=True)


class StreamPrepareLatencyTests(unittest.TestCase):
    def test_preparation_uses_playback_identity_only_for_its_lead_recording(self):
        server = _fake_server()
        lead = 'recording:lead'
        identity = {'track_key': lead, 'title': 'Fixture', 'duration': 240}
        source = {'provider': 'youtube', 'source_id': 'VIDEO_ID_01'}
        metrics = {'prepared': True, 'playback_path': '/stream/VIDEO_ID_01',
                   'expires_at': time.time() + 300}
        try:
            with patch.object(stream_runtime, 'playback_source_candidates_batch', return_value={}), \
                 patch.object(stream_runtime, 'playback_resolve', return_value=source) as resolve, \
                 patch.object(stream_runtime, 'prepare_streams_with_failures',
                              return_value=({'VIDEO_ID_01': metrics}, {})):
                prepared, failed = stream_runtime.prepare_playback_tracks(
                    server, [lead, 'recording:other'], limit=2,
                    current_track_key=lead, current_track_identity=identity,
                )
                self.assertEqual(prepared[lead]['source_id'], 'VIDEO_ID_01')
                self.assertEqual(failed['recording:other']['code'], 'playback_source_missing')
                resolve.assert_called_once_with(server, **identity)
        finally:
            server.stream_warm_executor.shutdown(wait=True)

    def test_known_recording_duration_rejects_mismatched_provider_before_delivery(self):
        server = _fake_server()
        req = SimpleNamespace(headers={}, query_params={'duration':'342'})
        cache = MagicMock(enabled=False)
        cache.head.return_value = None
        try:
            with patch.object(stream_runtime, 'get_stream_cache', return_value=cache), \
                 patch.object(stream_runtime, 'get_stream_info', return_value={'duration':685}), \
                 self.assertRaises(HTTPException) as caught:
                stream_runtime._proxy_stream(server, 'VIDEO_ID_01', req)
            self.assertEqual(caught.exception.detail['code'], 'playback_duration_mismatch')
            server.upstream_http.get.assert_not_called()
        finally:
            server.stream_warm_executor.shutdown(wait=True)

    def test_only_one_overlapping_full_response_spools_to_r2(self) -> None:
        cache = MagicMock()
        cache.enabled = True
        cache.backend_name = "r2"
        cache.head.return_value = None
        cache.put_file.return_value = True
        server = SimpleNamespace(
            AURALIS_STREAM_CACHE_MIN_BYTES=1,
            AURALIS_STREAM_CACHE_MAX_BYTES=1024,
            AURALIS_STREAM_CACHE_TMP_DIR="",
        )

        with patch.object(
            stream_cache, "get_stream_cache", return_value=cache
        ), patch.object(stream_cache, "normalize_source_file", return_value=""):
            leader = stream_cache.iter_and_store_full_stream(
                server,
                "shared-track",
                iter([b"first", b"second"]),
                content_type="audio/webm",
            )
            self.assertEqual(next(leader), b"first")
            follower = list(
                stream_cache.iter_and_store_full_stream(
                    server,
                    "shared-track",
                    iter([b"follower"]),
                    content_type="audio/webm",
                )
            )
            self.assertEqual(follower, [b"follower"])
            self.assertEqual(list(leader), [b"second"])

        cache.put_file.assert_called_once()

    def test_ytdlp_uses_supported_runtime_and_automatic_token_provider(self) -> None:
        server = _fake_server()
        server.AURALIS_YTDLP_PO_PROVIDER_URL = "http://pot-provider:4416/"

        with patch.object(stream_sources.shutil, "which", return_value="C:/node.exe"):
            options = stream_core_runtime._ytdlp_opts(server)

        self.assertEqual(
            options["js_runtimes"],
            {"node": {"path": "C:/node.exe"}},
        )
        self.assertEqual(
            options["extractor_args"]["youtubepot-bgutilhttp"]["base_url"],
            ["http://pot-provider:4416"],
        )
        self.assertNotIn("po_token", options["extractor_args"]["youtube"])

    def test_format_selection_falls_back_to_a_real_audio_format(self) -> None:
        server = _fake_server()
        server.AURALIS_YTDLP_COOKIES_PATH = "C:/test/cookies.txt"
        first = MagicMock()
        first.__enter__.return_value.extract_info.side_effect = RuntimeError(
            "Requested format is not available"
        )
        second = MagicMock()
        second.__enter__.return_value.extract_info.return_value = {
            "duration": 123,
            "http_headers": {"User-Agent": "test"},
            "formats": [
                {
                    "url": "https://example.test/video",
                    "acodec": "aac",
                    "vcodec": "h264",
                    "ext": "mp4",
                    "abr": 96,
                },
                {
                    "url": "https://example.test/audio",
                    "acodec": "mp4a",
                    "vcodec": "none",
                    "ext": "m4a",
                    "abr": 128,
                },
            ],
        }

        with patch.object(
            stream_sources,
            "_ytdlp_extractor",
            side_effect=[first, second],
        ) as youtube_dl:
            result = stream_core_runtime.extract_stream_info(
                server,
                "00000000001",
            )

        self.assertEqual(result.get("url"), "https://example.test/audio")
        self.assertEqual(result.get("duration"), 123)
        first_options = youtube_dl.call_args_list[0].args[0]
        fallback_options = youtube_dl.call_args_list[1].args[0]
        self.assertEqual(
            first_options.get("format"),
            stream_sources._ytdlp_opts(server)["format"],
        )
        self.assertEqual(first_options.get("cookiefile"), "C:/test/cookies.txt")
        self.assertNotIn("format", fallback_options)

    def test_music_route_unavailable_uses_standard_clients_once(self) -> None:
        for available in (True, False):
            with self.subTest(available=available):
                server = _fake_server()
                self.addCleanup(server.stream_warm_executor.shutdown)
                music, standard = MagicMock(), MagicMock()
                music.__enter__.return_value.extract_info.side_effect = RuntimeError("Video unavailable")
                selected = standard.__enter__.return_value.extract_info
                if available:
                    selected.return_value = {"url": "https://example.test/audio", "ext": "m4a"}
                else:
                    selected.side_effect = RuntimeError("This video is unavailable")

                with patch.dict("os.environ", {
                    "NEATIE_DIRECT_CLIENT": "web_music", "NEATIE_FAST_ACQUISITION": "1",
                }), patch.object(stream_sources, "_ytdlp_extractor",
                                side_effect=[music, standard]) as extractor:
                    if available:
                        info = stream_sources.get_stream_info(server, "00000000001")
                        self.assertEqual(info["direct_client"], "default")
                        self.assertEqual(info["url"], "https://example.test/audio")
                        self.assertFalse(server.stream_failure_cache)
                    else:
                        with self.assertRaisesRegex(RuntimeError, "This video is unavailable"):
                            stream_sources.get_stream_info(server, "00000000001")
                        self.assertEqual(server.stream_failure_cache["00000000001"]["code"],
                                         "video_unavailable")

                primary, fallback = (call.args[0] for call in extractor.call_args_list)
                self.assertEqual(primary["extractor_args"]["youtube"]["player_client"], ["web_music"])
                self.assertEqual(fallback["extractor_args"]["youtube"]["player_client"], ["default"])
                self.assertNotIn("player_skip", fallback["extractor_args"]["youtube"])
                self.assertFalse(fallback["neatie_fast_acquisition"])

    def test_private_video_is_unavailable_without_retrying_the_same_upload(self) -> None:
        for message in ("Private video. Sign in if you've been granted access to this video",
                        "This video is private"):
            with self.subTest(message=message):
                server = _fake_server()
                self.addCleanup(server.stream_warm_executor.shutdown)
                private_source = MagicMock()
                error = RuntimeError(message)
                error._auralis_extractor_flags = ('sign_in_required',)
                private_source.__enter__.return_value.extract_info.side_effect = error
                with patch.dict('os.environ', {'NEATIE_DIRECT_CLIENT': 'web_music'}), patch.object(
                    stream_sources, '_ytdlp_extractor', return_value=private_source,
                ) as extractor:
                    with self.assertRaises(RuntimeError):
                        stream_sources.get_stream_info(server, '00000000001')
                    extractor.assert_called_once()
                failure = server.stream_failure_cache['00000000001']
                self.assertEqual(failure['code'], 'video_unavailable')
                self.assertEqual(failure['diagnostics']['provider_reason'], 'private_video')
        self.assertEqual(stream_sources.classify_stream_failure(
            RuntimeError("Sign in to confirm you're not a bot"),
        )['code'], 'source_blocked')

    def test_media_denial_uses_a_fallback_the_session_can_access(self) -> None:
        for primary, cookie_path, expected in (
            ("web_music", None, "default"),
            ("web_music", "mock-provider-cookies", "web_creator"),
            ("default", None, "web_music"),
        ):
            with self.subTest(primary=primary, cookie_path=cookie_path):
                server = _fake_server()
                self.addCleanup(server.stream_warm_executor.shutdown)
                primary_url = "https://example.test/music-audio"
                fallback_url = "https://example.test/fallback-audio"
                denied = requests.Response()
                denied.status_code = 403
                denied.url = primary_url
                denied.raw = MagicMock()
                server.upstream_http.get.side_effect = [
                    denied, _audio_range_response(fallback_url, headers={"range": "bytes=0-1023"}),
                ]
                music, fallback = MagicMock(), MagicMock()
                music.__enter__.return_value._neatie_fast_acquisition = primary == "web_music"
                music.__enter__.return_value.extract_info.return_value = {"url": primary_url, "ext": "m4a"}
                fallback.__enter__.return_value.extract_info.return_value = {"url": fallback_url, "ext": "m4a"}
                trace = {}
                trace_token = stream_sources.playback_trace_context.set(trace)
                try:
                    with patch.dict("os.environ", {
                        "NEATIE_DIRECT_CLIENT": primary, "NEATIE_FAST_ACQUISITION": "1",
                        "NEATIE_RETAIN_STARTUP_READ": "0",
                    }), patch.object(stream_sources, "_ytdlp_extractor",
                                    side_effect=[music, fallback]) as extractor, patch(
                        "auralis_backend.api.youtube_acquisition.cookie_session",
                        return_value=(cookie_path, None),
                    ):
                        info = stream_sources.get_stream_info(server, "BLZWkjBXfN8")
                finally:
                    stream_sources.playback_trace_context.reset(trace_token)

                self.assertEqual(info["url"], fallback_url)
                self.assertFalse(server.stream_failure_cache)
                self.assertEqual(trace["freshRetryReason"], "media_denied")
                self.assertEqual(trace["freshRetryClient"], expected)
                self.assertEqual(trace["acquisitionAttempts"][0]["failureHttpStatus"], 403)
                self.assertEqual(
                    extractor.call_args_list[1].args[0]["extractor_args"]["youtube"]["player_client"],
                    [expected],
                )

    @patch.dict("os.environ", NEATIE_DEMAND_DRIVEN="0")
    def test_legacy_background_prepare_limits_speculative_resolution_to_three_tracks(self) -> None:
        server = _fake_server()
        server.PREPARE_SESSION_MAX_LOOKAHEAD = 18
        request = SimpleNamespace(
            track_keys=[f"recording:{index}" for index in range(12)],
            current_track_key="recording:0",
            active_queue=True,
            lookahead=12,
            background=True,
        )
        try:
            with patch(
                "auralis_backend.discovery.source_registry.youtube_background_resolution_blocked",
                return_value=False,
            ), patch(
                "auralis_backend.api.stream_runtime.prepare_playback_tracks",
                return_value=({}, {}),
            ) as prepare:
                media_runtime.prepare_session(server, request)
        finally:
            server.stream_warm_executor.shutdown(wait=True)

        self.assertEqual(prepare.call_args.kwargs["limit"], 3)

    def test_starting_prefixes_are_small_and_intent_weighted(self) -> None:
        server = _fake_server()

        self.assertEqual(stream_core_runtime.chunk_target_bytes(server, 0, True), 262144)
        self.assertEqual(stream_core_runtime.chunk_target_bytes(server, 1, True), 196608)
        self.assertEqual(stream_core_runtime.chunk_target_bytes(server, 2, True), 131072)

    def test_background_full_prefetch_does_not_enter_youtube_resolver_when_blocked(self) -> None:
        request = SimpleNamespace(query_params={"background": "1"}, headers={})
        with patch.object(
            stream_runtime,
            "playback_source_candidates",
            return_value=[{"provider": "youtube", "source_id": "youtube-id"}],
        ), patch(
            "auralis_backend.discovery.source_registry.youtube_background_resolution_blocked",
            return_value=True,
        ), patch.object(stream_runtime, "proxy_stream") as proxy:
            with self.assertRaises(HTTPException):
                stream_runtime.playback_stream(SimpleNamespace(), "recording:test", request)

        proxy.assert_not_called()

    @patch.dict("os.environ", NEATIE_DEMAND_DRIVEN="0")
    def test_legacy_background_prepare_skips_shared_youtube_block_without_marking_tracks_failed(self) -> None:
        server = _fake_server()
        server.PREPARE_SESSION_MAX_LOOKAHEAD = 8
        request = SimpleNamespace(
            track_keys=["recording:test"],
            current_track_key=None,
            active_queue=False,
            lookahead=1,
            background=True,
        )
        try:
            with patch(
                "auralis_backend.discovery.source_registry.youtube_background_resolution_blocked",
                return_value=True,
            ), patch(
                "auralis_backend.api.stream_runtime.prepare_playback_tracks"
            ) as prepare:
                response = media_runtime.prepare_session(server, request)
        finally:
            server.stream_warm_executor.shutdown(wait=True)

        prepare.assert_not_called()
        self.assertTrue(response["background_skipped"])
        self.assertEqual(response["failed"], {})

    @patch.dict("os.environ", NEATIE_DEMAND_DRIVEN="0")
    def test_legacy_user_requested_prepare_ignores_background_youtube_block(self) -> None:
        server = _fake_server()
        server.PREPARE_SESSION_MAX_LOOKAHEAD = 8
        request = SimpleNamespace(
            track_keys=["recording:test"],
            current_track_key=None,
            active_queue=False,
            lookahead=1,
            background=False,
        )
        try:
            with patch(
                "auralis_backend.discovery.source_registry.youtube_background_resolution_blocked",
                return_value=True,
            ), patch(
                "auralis_backend.api.stream_runtime.prepare_playback_tracks",
                return_value=({"recording:test": {"prepared": True}}, {}),
            ) as prepare:
                response = media_runtime.prepare_session(server, request)
        finally:
            server.stream_warm_executor.shutdown(wait=True)

        prepare.assert_called_once()
        self.assertFalse(response["background_skipped"])
        self.assertIn("recording:test", response["prepared"])

    def test_user_requested_prepare_returns_a_ready_lead_prefix(self) -> None:
        server = _fake_server()

        def fake_extract(_server, video_id: str):
            return {
                "url": f"https://example.test/{video_id}.m4a",
                "headers": {},
                "mime_type": "audio/mp4",
                "duration": 180,
            }

        def fake_warm(_server, video_id: str, _stream_info: dict, _target_bytes: int):
            return {
                "bytes": b"x" * 128,
                "content_type": "audio/mp4",
                "total_length": 1024,
            }

        try:
            with patch.object(stream_sources, "extract_stream_info", fake_extract), patch.object(
                stream_core_runtime,
                "warm_initial_stream_chunk",
                fake_warm,
            ):
                prepared, failed = stream_core_runtime.prepare_streams_with_failures(
                    server,
                    ["lead_track", "next_track"],
                    limit=2,
                    current_video_id="lead_track",
                    active_queue=True,
                )
        finally:
            server.stream_warm_executor.shutdown(wait=True)

        self.assertEqual(failed, {})
        self.assertTrue(prepared["lead_track"]["prepared"])
        self.assertFalse(prepared["lead_track"]["chunk_deferred"])
        self.assertGreater(prepared["lead_track"]["cached_prefix_bytes"], 0)
        self.assertFalse(prepared["next_track"]["chunk_deferred"])
        self.assertGreater(prepared["next_track"]["cached_prefix_bytes"], 0)

    def test_three_track_resolve_cycle_returns_only_backend_proxy_urls(self) -> None:
        server = _fake_server()

        def sources(_server, track_key: str):
            suffix = track_key.rsplit(":", 1)[-1]
            return [{"provider": "youtube", "source_id": f"video-{suffix}"}]

        try:
            with patch.object(
                stream_runtime,
                "playback_source_candidates",
                side_effect=sources,
            ), patch.object(
                stream_runtime,
                "get_stream_info",
                return_value={
                    "url": "https://googlevideo.example/signed",
                    "headers": {"User-Agent": "test"},
                    "mime_type": "audio/webm",
                    "duration": 180,
                    "expires_at": time.time() + 3600,
                },
            ):
                resolved = [
                    stream_runtime.playback_resolve(server, f"recording:{index}")
                    for index in range(3)
                ]
        finally:
            server.stream_warm_executor.shutdown(wait=True)

        self.assertEqual(
            [item["url"] for item in resolved],
            [
                "/playback/stream/recording%3A0",
                "/playback/stream/recording%3A1",
                "/playback/stream/recording%3A2",
            ],
        )
        self.assertTrue(all(item["source_kind"] == "youtube_proxy" for item in resolved))
        self.assertTrue(all(item["headers"] == {} for item in resolved))

    def test_proxy_rejection_is_reported_before_streaming_response_starts(self) -> None:
        server = _fake_server()
        cache = MagicMock()
        cache.head.return_value = None
        cache.enabled = False
        request = SimpleNamespace(headers={}, query_params={})
        rejected = requests.HTTPError(
            "403 Client Error",
            response=SimpleNamespace(status_code=403),
        )

        try:
            with patch.object(stream_runtime, "get_stream_cache", return_value=cache), patch.object(
                stream_runtime,
                "get_stream_info",
                return_value={
                    "url": "https://googlevideo.example/rejected",
                    "headers": {},
                    "mime_type": "audio/mp4",
                },
            ), patch.object(
                stream_runtime,
                "open_upstream_stream",
                side_effect=rejected,
            ):
                with self.assertRaises(HTTPException) as raised:
                    stream_runtime.proxy_stream(server, "rejected-video", request)
        finally:
            server.stream_warm_executor.shutdown(wait=True)

        self.assertEqual(raised.exception.status_code, 502)
        self.assertEqual(raised.exception.detail["code"], "source_blocked")

    def test_playback_stream_falls_back_before_returning_a_response(self) -> None:
        request = SimpleNamespace(headers={}, query_params={})
        expected = object()
        sources = [
            {"provider": "youtube", "source_id": "rejected"},
            {"provider": "youtube", "source_id": "working"},
        ]

        with patch.object(
            stream_runtime,
            "playback_source_candidates",
            return_value=sources,
        ), patch.object(
            stream_runtime,
            "proxy_stream",
            side_effect=[
                HTTPException(
                    status_code=502,
                    detail={"code": "source_blocked"},
                ),
                expected,
            ],
        ) as proxy:
            result = stream_runtime.playback_stream(
                SimpleNamespace(),
                "recording:test",
                request,
            )

        self.assertIs(result, expected)
        self.assertEqual(
            [call.args[1] for call in proxy.call_args_list],
            ["rejected", "working"],
        )

    def test_small_prefix_target_is_not_expanded_to_legacy_global_size(self) -> None:
        server = _fake_server()
        observed_ranges: list[str] = []

        response = MagicMock()
        response.status_code = 206
        response.headers = {
            "content-type": "audio/mp4",
            "content-range": "bytes 0-131071/1048576",
        }
        response.iter_content.return_value = [b"x" * 131072]
        response.raise_for_status.return_value = None
        server.upstream_http = MagicMock()
        server.upstream_http.get.return_value = response
        server.upstream_http.get.side_effect = lambda _url, **kwargs: (
            observed_ranges.append(kwargs["headers"]["range"]) or response
        )
        try:
            payload = stream_core_runtime.warm_initial_stream_chunk(
                server,
                "small-prefix",
                {"url": "https://example.test/audio", "headers": {}},
                131072,
            )
        finally:
            server.stream_warm_executor.shutdown(wait=True)

        self.assertEqual(observed_ranges, ["bytes=0-131071"])
        self.assertEqual(len(payload["bytes"]), 131072)

    def test_r2_head_result_is_reused_for_prepare_and_playback(self) -> None:
        cache = object.__new__(stream_cache.R2StreamCache)
        cache.bucket = "test-bucket"
        cache.prefix = "streams"
        cache._head_cache = {}
        cache._head_cache_lock = Lock()
        cache._head_inflight = {}
        cache._head_hit_ttl = 45.0
        cache._head_miss_ttl = 8.0
        cache._client = MagicMock()
        cache._client.head_object.return_value = {
            "ContentLength": 1048576,
            "ContentType": "audio/mp4",
            "ETag": '"etag"',
            "Metadata": {},
        }

        first = cache.head("youtube-id")
        second = cache.head("youtube-id")

        self.assertEqual(first, second)
        self.assertEqual(cache._client.head_object.call_count, 1)

    def test_signed_stream_resolution_is_persisted_until_before_url_expiry(self) -> None:
        server = _fake_server()
        signed_expiry = int(time.time()) + 3600
        persisted = MagicMock()
        try:
            with patch.object(
                stream_sources,
                "_load_persisted_stream_info",
                return_value=None,
            ), patch.object(
                stream_sources,
                "extract_stream_info",
                return_value={
                    "url": f"https://example.test/audio?expire={signed_expiry}",
                    "headers": {},
                    "mime_type": "audio/mp4",
                    "duration": 180,
                },
            ), patch.object(
                stream_sources,
                "_persist_stream_info",
                persisted,
            ):
                result = stream_core_runtime.get_stream_info(server, "signed-track")
        finally:
            server.stream_warm_executor.shutdown(wait=True)

        persisted.assert_called_once()
        stored_expiry = persisted.call_args.args[3]
        self.assertLess(stored_expiry, signed_expiry)
        self.assertGreater(stored_expiry, time.time())
        self.assertEqual(result["expires_at"], stored_expiry)

    def test_persisted_stream_resolution_avoids_ytdlp_after_memory_reset(self) -> None:
        server = _fake_server()
        expires_at = time.time() + 1800
        payload = {
            "url": "https://example.test/persisted-audio",
            "headers": {},
            "mime_type": "audio/mp4",
            "duration": 180,
            "expires_at": expires_at,
        }
        try:
            with patch.object(
                stream_sources,
                "_load_persisted_stream_info",
                return_value=(payload, expires_at),
            ), patch.object(
                stream_sources,
                "extract_stream_info",
            ) as extract:
                result = stream_core_runtime.get_stream_info(
                    server,
                    "persisted-track",
                )
        finally:
            server.stream_warm_executor.shutdown(wait=True)

        extract.assert_not_called()
        self.assertEqual(result["url"], payload["url"])
        self.assertIn("persisted-track", server.stream_info_cache)

    def test_unreachable_persisted_url_is_replaced_before_reuse(self) -> None:
        server = _fake_server()
        expires_at = time.time() + 1800
        stale = {
            "url": "https://example.test/stale",
            "headers": {},
            "mime_type": "audio/mp4",
            "duration": 180,
            "expires_at": expires_at,
        }
        replacement = {
            "url": "https://example.test/fresh",
            "headers": {},
            "mime_type": "audio/mp4",
            "duration": 180,
        }
        stale_response = MagicMock()
        stale_response.raise_for_status.side_effect = requests.HTTPError(
            "403 Client Error",
            response=SimpleNamespace(status_code=403),
        )
        def upstream(url, **kwargs):
            if url == stale["url"]:
                return stale_response
            return _audio_range_response(url, **kwargs)

        server.upstream_http.get.side_effect = upstream

        with patch.object(
            stream_sources,
            "_load_persisted_stream_info",
            return_value=(stale, expires_at),
        ), patch.object(
            stream_sources,
            "_delete_persisted_stream_info",
        ) as deleted, patch.object(
            stream_sources,
            "extract_stream_info",
            return_value=replacement,
        ):
            result = stream_core_runtime.get_stream_info(server, "replaced-track")

        deleted.assert_called_once_with(server, "replaced-track")
        self.assertEqual(result["url"], replacement["url"])
        self.assertGreater(result["validated_at"], 0)

    def test_refresh_removes_persisted_resolution_before_extracting_again(self) -> None:
        server = _fake_server()
        server.stream_info_cache["refresh-track"] = {
            "payload": {"url": "https://example.test/stale"},
            "expires_at": time.time() + 1800,
        }
        deleted = MagicMock()
        try:
            with patch.object(
                stream_sources,
                "_delete_persisted_stream_info",
                deleted,
            ), patch.object(
                stream_sources,
                "_load_persisted_stream_info",
                return_value=None,
            ), patch.object(
                stream_sources,
                "extract_stream_info",
                return_value={
                    "url": "https://example.test/fresh",
                    "headers": {},
                    "mime_type": "audio/mp4",
                    "duration": 180,
                },
            ):
                result = stream_core_runtime.refresh_stream_info(
                    server,
                    "refresh-track",
                )
        finally:
            server.stream_warm_executor.shutdown(wait=True)

        deleted.assert_called_once_with(server, "refresh-track")
        self.assertEqual(result["url"], "https://example.test/fresh")

    @patch.dict("os.environ", NEATIE_DEMAND_DRIVEN="0")
    def test_legacy_background_prepare_defers_every_chunk_after_resolution(self) -> None:
        server = _fake_server()

        def fake_extract(_server, video_id: str):
            return {
                "url": f"https://example.test/{video_id}.m4a",
                "headers": {},
                "mime_type": "audio/mp4",
                "duration": 180,
            }

        def fake_warm(_server, _video_id: str, _stream_info: dict, _target_bytes: int):
            return {
                "bytes": b"x" * 128,
                "content_type": "audio/mp4",
                "total_length": 1024,
            }

        try:
            with patch.object(
                stream_sources,
                "extract_stream_info",
                fake_extract,
            ), patch.object(
                stream_core_runtime,
                "warm_initial_stream_chunk",
                fake_warm,
            ):
                prepared, failed = stream_core_runtime.prepare_streams_with_failures(
                    server,
                    ["lead_track", "next_track"],
                    limit=2,
                    current_video_id="lead_track",
                    active_queue=False,
                    defer_all_chunks=True,
                )
        finally:
            server.stream_warm_executor.shutdown(wait=True)

        self.assertEqual(failed, {})
        self.assertTrue(prepared["lead_track"]["chunk_deferred"])
        self.assertTrue(prepared["next_track"]["chunk_deferred"])
        self.assertEqual(prepared["lead_track"]["chunk_ms"], 0)
        self.assertEqual(prepared["next_track"]["chunk_ms"], 0)

    def test_source_blocked_failure_is_cooled_down(self) -> None:
        server = _fake_server()
        calls = {"count": 0}

        def blocked_extract(_server, _video_id: str):
            calls["count"] += 1
            raise RuntimeError("Sign in to confirm you’re not a bot")

        with patch.object(stream_sources, "extract_stream_info", blocked_extract):
            prepared, failed = stream_core_runtime.prepare_streams_with_failures(
                server,
                ["blocked_track", "blocked_track"],
                limit=2,
                current_video_id="blocked_track",
                active_queue=True,
            )
            prepared_again, failed_again = stream_core_runtime.prepare_streams_with_failures(
                server,
                ["blocked_track"],
                limit=1,
                current_video_id="blocked_track",
                active_queue=True,
            )

        self.assertEqual(prepared, {})
        self.assertEqual(prepared_again, {})
        self.assertEqual(failed["blocked_track"]["code"], "source_blocked")
        self.assertEqual(failed_again["blocked_track"]["code"], "source_blocked")
        self.assertEqual(calls["count"], 1)


if __name__ == "__main__":
    unittest.main()
