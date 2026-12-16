"""Regression checks with fake media only, no external helper or network."""
from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest
import requests

from test_stream_prepare_latency import _fake_server, stream_sources as sources
from auralis_backend.api import music_health


def test_generation_attribution_survives_interleaved_responses():
    first, second = uuid4(), uuid4()
    music_health.observe_generation('fixture-a', str(first))
    music_health.observe_generation('fixture-b', str(second))
    music_health.observe_generation('fixture-a', 'invalid')
    assert music_health.generation_for('fixture-a') == first.hex
    assert music_health.generation_for('fixture-b') == second.hex
    assert music_health.generation_for('unobserved') is None
    assert 'fixture-a' not in repr(music_health._labels)


def test_health_has_bounded_window_and_independent_routes():
    now = 0
    health = music_health.MusicHealth(lambda: now)
    for _ in range(2):
        health.record('helper', 'one', 'a', denied=True)
    assert health.pressure('helper') == 1
    assert health.pressure('elsewhere') == 0
    health.record('helper', 'two', 'b', denied=True)
    assert health.pressure('helper') == 1
    health.record('helper', 'one', 'b', denied=True)
    assert health.pressure('helper') == 2
    health.record('helper', 'one', 'a', denied=False)
    assert health.pressure('helper') == 1
    now = 60
    assert health.pressure('helper') == 0


@pytest.mark.parametrize('size', [800000, 1048576, 1048577, 2000000])
@pytest.mark.parametrize('retained', ['0', '1'])
@pytest.mark.parametrize('mode', ['opening', 'late', 'truncated', 'healthy'])
def test_readiness_checks_received_bytes(monkeypatch, size, retained, mode):
    server = _fake_server()
    monkeypatch.setenv('NEATIE_RETAIN_STARTUP_READ', retained)
    monkeypatch.setenv('NEATIE_COLD_COMBINED_READ', '1')
    calls = []

    def read(url, *, headers, **kwargs):
        start, end = map(int, headers['range'][6:].split('-'))
        end = min(end, size - 1)
        calls.append((start, end))
        if mode == ('late' if start else 'opening'):
            response = requests.Response()
            response.status_code = 403
            response.raw = MagicMock()
            return response
        response = MagicMock(status_code=206)
        response.__enter__.return_value = response
        response.headers = {'content-range': f'bytes {start}-{end}/{size}',
                            'content-type': 'audio/mp4'}
        length = 1 if start and mode == 'truncated' else end - start + 1
        response.iter_content.side_effect = lambda chunk_size: (
            b'a' * min(length - offset, chunk_size) for offset in range(0, length, chunk_size))
        return response

    server.upstream_http.get.side_effect = read
    info = dict(url='https://media.googlevideo.com/audio?c=WEB_REMIX&pot=fixture',
                direct_client='web_music')
    with server.stream_warm_executor, patch.object(sources, '_keep_initial_read'):
        if mode == 'healthy':
            assert sources.validate_stream_info(server, 'VIDEO_ID_01', info)['validated_at']
        elif mode == 'truncated':
            with pytest.raises(ValueError, match='Incomplete seek'):
                sources.validate_stream_info(server, 'VIDEO_ID_01', info)
        else:
            with pytest.raises(requests.HTTPError) as error:
                sources.validate_stream_info(server, 'VIDEO_ID_01', info)
            assert error.value._neatie_music_phase == (
                'preflight_seek' if mode == 'late' else 'preflight')
    if mode != 'opening':
        assert calls[1][0] == size * 4 // 5


def test_music_cooldown_defers_fallback_then_reopens(monkeypatch):
    monkeypatch.setenv('NEATIE_DIRECT_CLIENT', 'web_music')
    server = _fake_server()
    server.AURALIS_YTDLP_PO_PROVIDER_URL = 'http://test.invalid'
    now = 0
    health = server._music_health = music_health.MusicHealth(lambda: now)
    for video in ['one', 'two']:
        health.record(server.AURALIS_YTDLP_PO_PROVIDER_URL, 'generation', video, denied=True)
    calls = []

    def extract(*args):
        client = sources._direct_client_override.get() or 'web_music'
        calls.append(client)
        return dict(url='https://example.invalid/audio', direct_client=client)

    def validate(server, video, info):
        if info['direct_client'] == 'default':
            response = requests.Response()
            response.status_code = 403
            error = requests.HTTPError(response=response)
            sources._mark_failure_stage(error, 'media_preflight')
            raise error
        return info

    with (server.stream_warm_executor,
          patch.object(sources, 'extract_stream_info', side_effect=extract),
          patch.object(sources, 'validate_stream_info', side_effect=validate)):
        from auralis_backend.api.acquisition_budget import successor_request
        with successor_request(True), pytest.raises(RuntimeError, match='audio_resolver_busy'):
            sources.get_stream_info(server, 'VIDEO_ID_01', background=True)
        assert not server.stream_failure_cache
        with pytest.raises(requests.HTTPError) as failure:
            sources.get_stream_info(server, 'VIDEO_ID_01')
        assert failure.value.response.status_code == 403
        assert not server.stream_failure_cache
        now = 60
        assert sources.get_stream_info(server, 'VIDEO_ID_01')['direct_client'] == 'web_music'
        assert calls == ['default', 'default', 'web_music']


def test_verified_music_denial_uses_standard_before_repeating_music(monkeypatch):
    monkeypatch.setenv('NEATIE_DIRECT_CLIENT', 'web_music')
    server = _fake_server()
    calls = []

    def extract(*args):
        client = sources._direct_client_override.get() or 'web_music'
        calls.append(client)
        return dict(url=f'https://example.invalid/audio/{len(calls)}', direct_client=client)

    def validate(server, video, info):
        if len(calls) == 3:
            return info
        response = requests.Response()
        response.status_code = 403
        error = requests.HTTPError(response=response)
        sources._mark_failure_stage(error, 'media_preflight')
        if info['direct_client'] == 'web_music':
            error._neatie_music_integrity_denied = True
            error._neatie_music_phase = 'preflight_seek'
        raise error

    with (server.stream_warm_executor, sources.verified_foreground_start(True),
          patch.object(sources, 'extract_stream_info', side_effect=extract),
          patch.object(sources, 'validate_stream_info', side_effect=validate),
          patch.object(sources, '_reset_music_integrity_session') as reset,
          patch.object(sources.time, 'perf_counter', return_value=0),
          patch.object(sources.time, 'sleep') as delay):
        assert sources.get_stream_info(server, 'VIDEO_ID_01')['direct_client'] == 'default'
        assert calls == ['web_music', 'default', 'default']
        reset.assert_not_called()
        delay.assert_called_once_with(.75)
        assert not server.stream_failure_cache


@pytest.mark.parametrize("elapsed", [.75, 1.2, 6.6])
def test_slow_standard_denial_keeps_one_renewal_without_extra_delay(monkeypatch, elapsed):
    monkeypatch.setenv('NEATIE_DIRECT_CLIENT', 'default')
    server = _fake_server()
    now = 0
    calls = []

    def extract(server, video, refresh=False):
        calls.append((sources._direct_client_override.get() or 'default', refresh))
        return dict(url=f'https://example.invalid/{len(calls)}', direct_client='default')

    def validate(server, video, info):
        nonlocal now
        if len(calls) > 1:
            return info
        now = elapsed
        response = requests.Response()
        response.status_code = 403
        error = requests.HTTPError(response=response)
        sources._mark_failure_stage(error, 'media_preflight')
        raise error

    with (server.stream_warm_executor, sources.verified_foreground_start(True),
          patch.object(sources, 'extract_stream_info', side_effect=extract),
          patch.object(sources, 'validate_stream_info', side_effect=validate),
          patch.object(sources.time, 'perf_counter', side_effect=lambda: now),
          patch.object(sources.time, 'sleep') as delay):
        sources.get_stream_info(server, 'VIDEO_ID_01')
        assert calls == [('default', False), ('default', True)]
        delay.assert_not_called()
