from unittest.mock import MagicMock

import pytest
import requests

from auralis_backend.api import stream_sources as sources
from test_stream_prepare_latency import _fake_server


def test_immediate_successor_during_cooldown(monkeypatch):
    from types import SimpleNamespace
    from fastapi import HTTPException
    from auralis_backend.api import stream_runtime as runtime
    from auralis_backend.discovery import source_registry as registry

    server = _fake_server()
    health = dict(state='temporarily_blocked', failure_reason='source_blocked',
                  updated_at=registry.time.time(), retry_at=registry.time.time() + 1800)
    monkeypatch.setattr(registry, 'load_catalog_feature', lambda *a, **kw: health)
    monkeypatch.setattr(runtime, 'playback_source_candidates', lambda *a: [
        {'provider': 'youtube', 'source_id': 'o6xtQGGz5ss'}])
    proxy = MagicMock(return_value='audio')
    monkeypatch.setattr(runtime, 'proxy_stream', proxy)
    req = SimpleNamespace(query_params={'background': '1', 'stage_next': '1',
        'playback_session': 'next-12345-4'}, headers={})

    def play():
        return runtime.playback_stream(server, 'o6xtQGGz5ss', req)

    try:
        with pytest.raises(HTTPException):
            play()
        health['updated_at'] -= 60
        health['failure_reason'] = 'rate_limited'
        with pytest.raises(HTTPException):
            play()
        health['failure_reason'] = 'source_blocked'
        proxy.assert_not_called()
        assert play() == 'audio'
        with pytest.raises(HTTPException):
            play()
        proxy.assert_called_once()
        key = 'selected:next-12345-4:o6xtQGGz5ss'
        server.stream_info_cache[key] = {
            'expires_at': registry.time.time()+120, 'payload': {'hybrid_location': '/mix/index.m3u8'},
        }
        assert play() == 'audio'
        del server.stream_info_cache[key]
        server.stream_info_cache['o6xtQGGz5ss'] = {'expires_at': registry.time.time()+120}
        assert play() == 'audio'
        assert registry.youtube_background_resolution_blocked(server)
        assert not server.stream_failure_cache
    finally:
        server.stream_warm_executor.shutdown()


@pytest.mark.parametrize('message,reason', [
    ("Sign in to confirm you’re not a bot", "bot_verification"),
    ("Sign in to confirm your age", "age_verification"),
    ("Login required", "login_required"),
    ("Private video. Login required", "private_video"),
    ("Other failure", None),
])
def test_verification_reason_is_sanitized(message, reason):
    error = RuntimeError(message + " https://example.test/?token=secret")
    sources._mark_failure_stage(error, 'extraction')
    facts = sources.stream_failure_diagnostics(error)
    assert facts.get('provider_reason') == reason
    assert 'secret' not in str(facts)


@pytest.mark.parametrize('http,flags,eligible', [
    (None, ['sign_in_required'], True),
    (None, ['cookies_invalid', 'sign_in_required'], False),
    (401, ['sign_in_required'], False),
    (403, ['sign_in_required'], False),
    (429, ['sign_in_required'], False),
])
def test_sign_in_during_background_does_not_repeat_failed_play(monkeypatch, http, flags, eligible):
    server = _fake_server()
    error = requests.HTTPError('provider verification')
    if http:
        error.response = requests.Response()
        error.response.status_code = http
    error._auralis_extractor_flags = flags
    sources._mark_failure_stage(error, 'extraction')
    initial = MagicMock(side_effect=error)
    monkeypatch.setattr(sources, 'extract_stream_info', initial)
    from auralis_backend.api.acquisition_budget import successor_request
    with successor_request(True), pytest.raises(requests.HTTPError):
        sources.get_stream_info(server, 'VIDEO_ID_01', background=True)
    # Invalid cookie state already gets one repair within the background owner.
    background_calls = 2 if 'cookies_invalid' in flags else 1
    assert initial.call_count == background_calls
    with pytest.raises(sources.CachedStreamFailure):
        sources.get_stream_info(server, 'VIDEO_ID_01', background=True)
    assert initial.call_count == background_calls
    with pytest.raises(requests.HTTPError if eligible else sources.CachedStreamFailure):
        sources.get_stream_info(server, 'VIDEO_ID_01')
    with pytest.raises(sources.CachedStreamFailure):
        sources.get_stream_info(server, 'VIDEO_ID_01')
    assert initial.call_count == background_calls + int(eligible)


def test_bot_challenge_recovers_after_fixed_delay(monkeypatch, tmp_path):
    monkeypatch.setenv('NEATIE_ACQUISITION_BUDGET', str(tmp_path / 'guard.db'))
    server = _fake_server()
    error = RuntimeError('Sign in to confirm you’re not a bot')
    sources._mark_failure_stage(error, 'extraction')
    error._auralis_extractor_flags = ('sign_in_required',)
    extract = MagicMock(side_effect=[error, {'url': 'https://media.example/ok'}])
    monkeypatch.setattr(sources, 'extract_stream_info', extract)
    monkeypatch.setattr(sources, 'validate_stream_info', lambda s, v, info: info)
    trace = {}
    token = sources.playback_trace_context.set(trace)
    try:
        video = 'VIDEO_ID_01'
        with pytest.raises(RuntimeError, match='not a bot'):
            sources.get_stream_info(server, video)
        assert trace['verificationRequired']
        with pytest.raises(RuntimeError, match='audio_resolver_busy'):
            sources.get_stream_info(server, 'VIDEO_ID_02', background=True)
        assert 'VIDEO_ID_02' not in server.stream_failure_cache
        entry = server.stream_failure_cache[video]
        entry['created_at'] -= 25
        for retry in [True, False, True]:
            trace.clear()
            with sources.explicit_source_retry(retry), pytest.raises(sources.CachedStreamFailure):
                sources.get_stream_info(server, video)
            assert trace['verificationRequired'] and trace['resolutionOrigin'] == 'failure_cache'
        assert extract.call_count == 1
        entry['created_at'] -= 6
        with pytest.raises(sources.CachedStreamFailure):
            sources.get_stream_info(server, video, background=True)
        assert sources.get_stream_info(server, video)['url'].endswith('/ok')
        assert extract.call_count == 2 and video not in server.stream_failure_cache
    finally:
        sources.playback_trace_context.reset(token)
        server.stream_warm_executor.shutdown()


def test_legacy_discovery_budget_preserves_play_and_queue(monkeypatch):
    monkeypatch.setenv('NEATIE_DEMAND_DRIVEN', '0')
    from auralis_backend.discovery import source_registry as registry
    monkeypatch.delenv('NEATIE_ACQUISITION_BUDGET', raising=False)
    server = _fake_server()
    extract = MagicMock(return_value={'url': 'https://media.example/ok'})
    monkeypatch.setattr(sources, 'extract_stream_info', extract)
    monkeypatch.setattr(sources, 'validate_stream_info', lambda s, v, info: info)
    monkeypatch.setattr(sources, '_DISCOVERY_STARTS_PER_MINUTE', 1)

    def verify(video):
        return registry._verify_discovery_source(server, video, {'source_id': video})[1]

    with server.stream_warm_executor:
        assert verify('VIDEO_ID_01') == 'verified_resolver'
        assert verify('VIDEO_ID_02') == 'preparation_busy'
        assert verify('VIDEO_ID_01') == 'verified_resolver'
        assert extract.call_count == 1 and not server.stream_failure_cache
        sources.get_stream_info(server, 'VIDEO_ID_02')
        sources.get_stream_info(server, 'VIDEO_ID_03', background=True)
        server._discovery_starts[0] -= 61
        assert verify('VIDEO_ID_04') == 'verified_resolver'
        assert extract.call_count == 4


def test_shared_budget_windows_and_challenge(monkeypatch, tmp_path):
    from types import SimpleNamespace
    from auralis_backend.api import acquisition_budget as budget
    path = tmp_path / 'budget.db'
    now = 10000
    monkeypatch.setattr(budget, 'time', SimpleNamespace(time=lambda: now))
    for _ in range(30):
        assert budget._update(path, discovery=True)
        assert budget._update(path, discovery=True)
        assert not budget._update(path, discovery=True)
        now += 60
    assert not budget._update(path, discovery=True)
    assert budget._update(path)
    budget._update(path, challenge=True)
    now += 1799
    assert not budget._update(path)
    now += 1
    assert not budget._update(path)
    budget._update(path, recovered=True)
    assert budget._update(path, discovery=True)
    budget._update(path, challenge=True)
    budget._update(path, recovered=True)
    assert not budget._update(path)
    now += 1800
    assert budget._update(path)


def test_shared_budget_storage_failure(monkeypatch, tmp_path):
    monkeypatch.setenv('NEATIE_ACQUISITION_BUDGET', str(tmp_path))
    assert sources.shared_admission(discovery=True) is False
