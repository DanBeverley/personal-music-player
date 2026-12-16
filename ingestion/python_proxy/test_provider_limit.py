"""A real extractor against a deterministic, offline rate-limited transport."""
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from requests import HTTPError
from yt_dlp.networking.exceptions import HTTPError as YtdlpError
from yt_dlp.networking import Response
from io import BytesIO

from auralis_backend.api import acquisition_budget, stream_hls, stream_sources as sources
from test_stream_prepare_latency import _fake_server


@pytest.fixture
def offline(tmp_path, monkeypatch):
    monkeypatch.setenv('NEATIE_DEMAND_DRIVEN', '1')
    monkeypatch.setenv('NEATIE_STANDARD_ONLY', '1')
    monkeypatch.setenv('NEATIE_DIRECT_POOL', '0')
    monkeypatch.setenv('NEATIE_ACQUISITION_BUDGET', str(tmp_path / 'quota.sqlite'))
    monkeypatch.setattr(stream_hls, '_sessions', stream_hls.OrderedDict())
    monkeypatch.setattr(stream_hls, '_rejected_opens', stream_hls.OrderedDict())
    server = _fake_server()
    server.AURALIS_YTDLP_PO_PROVIDER_URL = ''
    return server


def deny(*_):
    raise HTTPError(response=SimpleNamespace(status_code=429))


def test_real_extractor_stops_at_first_watch_denial(offline, monkeypatch):
    sent = []
    def transport(self, req):
        sent.append(True)
        raise YtdlpError(Response(BytesIO(b''), url='https://www.youtube.com/watch',
                                  headers={}, status=429))
    monkeypatch.setattr(sources.yt_dlp.YoutubeDL, 'urlopen', transport)
    trace = {}
    token = sources.playback_trace_context.set(trace)
    try:
        with pytest.raises(HTTPException) as result:
            stream_hls.start(offline, 'TR19QSL7WuQ', 'first', False, 0, lambda *_: False)
    finally:
        sources.playback_trace_context.reset(token)
    assert result.value.status_code == 429
    assert len(sent) == 1
    assert trace['rateLimitStage'] == 'watch'
    assert 'verificationRequired' not in trace
    assert not acquisition_budget.shared_admission()


@pytest.mark.parametrize('path,stage', [('/watch', 'watch'), ('/youtubei/v1/player', 'player'),
                                        ('/master.m3u8', 'playlist')])
def test_wrapped_429_cannot_trigger_more_traffic(offline, monkeypatch, path, stage):
    sent = []
    def transport(*args):
        sent.append(True)
        deny()
    monkeypatch.setattr(sources.yt_dlp.YoutubeDL, 'urlopen', transport)
    def lookup(*args):
        with sources._ytdlp_extractor(sources._ytdlp_opts(offline)) as ydl:
            for _ in range(5):
                try:
                    ydl.urlopen(SimpleNamespace(url='https://www.youtube.com'+path))
                except Exception:
                    pass  # Simulate a nonfatal extractor warning or retry.
            raise ValueError('requested format is not available')
    monkeypatch.setattr(stream_hls, '_load', lookup)
    with pytest.raises(HTTPException) as result:
        stream_hls.start(offline, 'TR19QSL7WuQ', 'tap', False, 0, lambda *_: False)
    assert result.value.status_code == 429
    assert result.value.detail['code'] == 'provider_rate_limited'
    assert len(sent) == 1
    assert result.value.__context__.stage == stage


@pytest.mark.parametrize('at', ['playlist', 'segment'])
def test_rate_limit_cannot_poison_fresh_tap(offline, monkeypatch, at):
    def start(session):
        return stream_hls.start(offline, 'TR19QSL7WuQ', session, False, 0, lambda *_: False)
    def playlist(*_):
        return (6,), ['seg'], {}
    monkeypatch.setattr(stream_hls, '_load', deny if at == 'playlist' else playlist)
    monkeypatch.setattr(stream_hls, '_read', deny)
    with pytest.raises(HTTPException) as rejected:
        start('tap1')
    assert rejected.value.status_code == 429
    assert not acquisition_budget.shared_admission()
    monkeypatch.setattr(stream_hls, '_load', lambda *_: pytest.fail('duplicate upstream request'))
    with pytest.raises(HTTPException) as duplicate:
        start('tap1')
    assert duplicate.value.status_code == 429
    assert duplicate.value.detail == rejected.value.detail
    monkeypatch.setattr(stream_hls, '_load', playlist)
    monkeypatch.setattr(stream_hls, '_read', lambda *_: (b'G' + bytes(187)) * 2)
    assert start('tap2').status_code == 302
    assert acquisition_budget._challenge_at(acquisition_budget.os.environ['NEATIE_ACQUISITION_BUDGET']) is None
