"""Offline, cross-connection admission tests."""
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from requests import HTTPError

from auralis_backend.api import acquisition_budget as budget, stream_hls, stream_sources
from test_stream_prepare_latency import _fake_server


@pytest.fixture(autouse=True)
def clock(monkeypatch, tmp_path):
    now = SimpleNamespace(value=100000)
    monkeypatch.setattr(budget, 'time', SimpleNamespace(time=lambda: now.value))
    monkeypatch.setenv('NEATIE_DEMAND_DRIVEN', '1')
    monkeypatch.setenv('NEATIE_STANDARD_ONLY', '1')
    monkeypatch.setenv('NEATIE_ACQUISITION_BUDGET', str(tmp_path / 'guard.db'))
    monkeypatch.setattr(stream_hls, '_sessions', stream_hls.OrderedDict())
    return now


def test_no_listener_lockout_after_timeout_or_challenge(clock):
    budget.shared_admission(challenge=True)
    with pytest.raises(TimeoutError):
        with budget.acquisition(foreground=True):
            raise TimeoutError
    with pytest.raises(RuntimeError):
        with budget.acquisition(foreground=False):
            pytest.fail('background recovery')
    with budget.acquisition(foreground=True):
        pass
    assert not budget.shared_admission()
    clock.value += 1800
    assert budget.shared_admission()


def test_concurrent_independent_listeners():
    from threading import Barrier
    budget.shared_admission(challenge=True)
    ready = Barrier(8, timeout=5)
    def play(_):
        with budget.acquisition(foreground=True):
            ready.wait()
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(play, range(8)))


def test_storage_error_only_defers_background(monkeypatch, tmp_path):
    monkeypatch.setenv('NEATIE_ACQUISITION_BUDGET', str(tmp_path))
    with budget.acquisition(foreground=True):
        pass
    with pytest.raises(RuntimeError, match='audio_resolver_busy'):
        with budget.acquisition(foreground=False):
            pytest.fail('speculative work')


def test_new_challenge_fences_old_success(clock):
    budget.shared_admission(challenge=True)
    with budget.acquisition(foreground=True):
        clock.value += 1
        budget.shared_admission(challenge=True)
    clock.value += 3600
    assert not budget.shared_admission()


@pytest.mark.parametrize('status,restricted', [(403, False), (429, True)])
def test_http_denials(status, restricted):
    with pytest.raises(HTTPError):
        with budget.acquisition(foreground=True):
            raise HTTPError(response=SimpleNamespace(status_code=status))
    assert budget.shared_admission() is not restricted


def test_hls_and_aac_share_challenge(clock, monkeypatch):
    def start(key):
        return stream_hls.start(None, key, 'session', False, 6, lambda *_: False)
    def challenge(*_):
        raise ValueError('Sign in to confirm you are not a bot')
    monkeypatch.setattr(stream_hls, '_load', challenge)
    with pytest.raises(HTTPException) as failure:
        start('original')
    assert failure.value.status_code == 403
    monkeypatch.setattr(stream_sources, '_load_persisted_stream_info', lambda *_: None)
    monkeypatch.setattr(stream_sources, 'extract_stream_info', lambda *_: pytest.fail('AAC leaked'))
    with pytest.raises(RuntimeError, match='audio_resolver_busy'):
        stream_sources.get_stream_info(_fake_server(), 'abcdefghijk')
    monkeypatch.setattr(stream_hls, '_load', lambda *_: ((6,), ['a'], {}))
    monkeypatch.setattr(stream_hls, '_read', lambda *_: (b'G' + bytes(187)) * 2)
    assert start('other').status_code == 302
    assert start('another').status_code == 302


def test_track_age_does_not_trip():
    with pytest.raises(ValueError):
        with budget.acquisition(foreground=True):
            raise ValueError('Sign in to confirm your age')
    assert budget.shared_admission()


def test_no_probe_without_listener_trace(monkeypatch, clock):
    budget.shared_admission(challenge=True)
    monkeypatch.setattr(stream_sources, '_load_persisted_stream_info', lambda *_: None)
    monkeypatch.setattr(stream_sources, 'extract_stream_info', lambda *_: pytest.fail('unowned probe'))
    with pytest.raises(RuntimeError, match='audio_resolver_busy'):
        stream_sources.get_stream_info(_fake_server(), 'abcdefghijk')
    with budget.acquisition(foreground=True):
        pass


def test_cached_hls_session_does_not_clear_gate(monkeypatch):
    monkeypatch.setattr(stream_hls, '_load', lambda *_: ((6,), ['a'], {}))
    monkeypatch.setattr(stream_hls, '_read', lambda *_: (b'G' + bytes(187)) * 2)
    args = (None, 'id', 'session', False, 6, lambda *_: False)
    assert stream_hls.start(*args).status_code == 302
    budget.shared_admission(challenge=True)
    assert stream_hls.start(*args).status_code == 302
    assert not budget.shared_admission()


@pytest.mark.parametrize('flags', [(), ('sign_in_required',), ('sign_in_required', 'token_missing')])
def test_play_immediately_retries_identical_recording(monkeypatch, flags):
    server = _fake_server()
    calls = []

    def extract(*_):
        calls.append(1)
        if len(calls) == 1:
            error = RuntimeError('Sign in to confirm you are not a bot')
            stream_sources._mark_failure_stage(error, 'extraction')
            error._auralis_extractor_flags = flags
            raise error
        return dict(url='https://media.example/ok', direct_client='default')

    monkeypatch.setattr(stream_sources, '_load_persisted_stream_info', lambda *_: None)
    monkeypatch.setattr(stream_sources, '_defer_stream_store', lambda *a, **kw: None)
    monkeypatch.setattr(stream_sources, 'extract_stream_info', extract)
    monkeypatch.setattr(stream_sources, 'validate_stream_info', lambda s, v, info: info)
    key = 'abcdefghijk'
    for i in range(2):
        token = stream_sources.playback_trace_context.set({'trackKey': key})
        try:
            if i == 0:
                with pytest.raises(RuntimeError, match='not a bot'):
                    stream_sources.get_stream_info(server, key, session='play1')
                assert len(calls) == 1
            else:
                result = stream_sources.get_stream_info(server, key, session='play2')
                assert result['url'].endswith('/ok')
                assert len(calls) == 2
        finally:
            stream_sources.playback_trace_context.reset(token)


def test_verification_without_login_flag_is_terminal(monkeypatch):
    def challenge(*_):
        raise ValueError('Please confirm you are not a bot')
    monkeypatch.setattr(stream_hls, '_load', challenge)
    trace = {}
    token = stream_sources.playback_trace_context.set(trace)
    try:
        with pytest.raises(HTTPException) as rejected:
            stream_hls.start(None, 'blocked', 'play', False, 6, lambda *_: False)
        assert rejected.value.status_code == 403
        assert trace['verificationRequired']
    finally:
        stream_sources.playback_trace_context.reset(token)


def test_verification_deduplicated_only_within_one_foreground_play(monkeypatch):
    clock = SimpleNamespace(now=1000)
    monkeypatch.setattr(stream_hls, 'time', SimpleNamespace(monotonic=lambda: clock.now))
    monkeypatch.setattr(stream_hls, '_rejected_opens', stream_hls.OrderedDict())
    monkeypatch.setattr(stream_hls, 'allow_background_lookup', lambda *_: True)
    calls = []

    def challenge(server, key, background):
        calls.append((key, background))
        raise ValueError('Please confirm you are not a bot')

    monkeypatch.setattr(stream_hls, '_load', challenge)
    def attempt(key='recording1', session='tap1', background=False):
        with pytest.raises(HTTPException) as denied:
            stream_hls.start(None, key, session, background, 0, lambda *_: False)
        assert denied.value.status_code == 403

    attempt(background=True)
    attempt()
    attempt()
    assert len(calls) == 2
    attempt(session='tap2')
    attempt(key='recording2')
    assert len(calls) == 4
    clock.now += 4
    attempt()
    assert len(calls) == 5
