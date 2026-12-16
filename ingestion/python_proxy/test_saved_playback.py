"""Regression coverage for saved playback under provider suspension."""
import asyncio
from unittest.mock import Mock

import pytest
from fastapi import HTTPException
from starlette.requests import Request

from auralis_backend.api import stream_runtime as rt, stream_cache
from test_cached_aac import audio
from test_stream_prepare_latency import _fake_server


@pytest.fixture
def saved(monkeypatch):
    monkeypatch.setenv('NEATIE_DEMAND_DRIVEN', '1')
    monkeypatch.setenv('NEATIE_VERIFIED_IOS_AUDIO', '1')
    monkeypatch.setenv('NEATIE_SHARED_AAC_REPLAY', '1')
    server = _fake_server()
    cache = Mock(enabled=True, backend_name='r2', read_only=True)
    cache.head.return_value = None
    cache.head_variant.side_effect = lambda key, fmt: audio(fmt) if fmt == 'opus-v1' else None
    cache.iter_object.side_effect = lambda key, **kw: iter([b'recorded'])
    monkeypatch.setitem(stream_cache._STREAM_CACHE_CLIENTS, id(server), cache)
    monkeypatch.setattr(rt.stream_hls, 'start', lambda *a, **kw: pytest.fail('provider called'))
    monkeypatch.setattr(rt, 'get_stream_info', lambda *a, **kw: pytest.fail('provider called'))
    return server, cache


def request(extra='', agent='Windows', byte_range='bytes=0-'):
    return Request({'type': 'http', 'method': 'GET',
        'query_string': ('preferred_cached_variant=aac-v1&playback_session=next-123-1'
                         '&stage_next=1&background=1' + extra).encode(),
        'headers': [(b'user-agent', agent.encode()), (b'range', byte_range.encode())]})


async def read(response):
    return b''.join([chunk async for chunk in response.body_iterator])


def test_opus_staged_during_outage(saved):
    server, cache = saved
    req = request('&accept_opus=1&hls=mse')
    req.scope['neatie_cache_only'] = True
    probe = rt._proxy_stream(server, 'saUDFU8xv3Y', req)
    assert probe.status_code == 204 and probe.headers['X-Neatie-Cached-Audio'] == '1'
    playback = rt._proxy_stream(server, 'saUDFU8xv3Y', request('&accept_opus=1&cache_only=1'))
    assert playback.status_code == 206
    assert asyncio.run(read(playback)) == b'recorded'
    assert cache.iter_object.call_args.kwargs['expected']['etag'] == 'etag-one'


def test_missing_cached_retry_never_acquires(saved):
    server, cache = saved
    cache.head_variant.side_effect = None
    cache.head_variant.return_value = None
    with pytest.raises(HTTPException) as error:
        rt._proxy_stream(server, 'saUDFU8xv3Y', request('&cache_only=1'))
    assert error.value.status_code == 503


def test_apple_uses_saved_conversion(saved, monkeypatch):
    server, cache = saved
    converted = Mock()
    monkeypatch.setattr(rt.verified_audio, 'from_cached_opus', converted)
    monkeypatch.setattr(rt, '_verified_audio_response', lambda *a, ready: ready)
    result = rt._proxy_stream(server, 'MNMqyrhPrXY', request('&hls=native', 'iPhone', 'bytes=0-1'))
    assert result is converted.return_value
    assert converted.call_args.kwargs['background']

def test_queue_checks_saved_file_even_when_background_blocked(saved, monkeypatch):
    from auralis_backend.discovery import source_registry
    server, _ = saved
    monkeypatch.setattr(source_registry, 'youtube_background_resolution_blocked', lambda *_: True)
    monkeypatch.setattr(source_registry, 'admit_next_track_probe', lambda *_: False)
    req = request('&accept_opus=1')
    response = rt._playback_stream(server, 'saUDFU8xv3Y', req)
    assert req.scope['neatie_cache_only']
    assert asyncio.run(read(response)) == b'recorded'


def test_invalid_opus_never_treated_as_verified(saved):
    server, cache = saved
    cache.head_variant.side_effect = lambda key, fmt: audio(fmt, metadata={}) if fmt == 'opus-v1' else None
    with pytest.raises(HTTPException) as error:
        rt._proxy_stream(server, 'saUDFU8xv3Y', request('&accept_opus=1&cache_only=1'))
    assert error.value.status_code == 503
    cache.iter_object.assert_not_called()
