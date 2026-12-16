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


def test_one_owner_and_restart(clock):
    budget.shared_admission(challenge=True)
    clock.value += budget.QUIET_SECONDS
    def attempt(_):
        try:
            with budget.acquisition(foreground=True):
                raise TimeoutError()
        except TimeoutError:
            return 1
        except RuntimeError:
            return 0
    with ThreadPoolExecutor(12) as pool:
        assert sum(pool.map(attempt, range(48))) == 1
    assert not attempt(None)
    clock.value += budget.PROBE_SECONDS
    with pytest.raises(RuntimeError):
        with budget.acquisition(foreground=False):
            pytest.fail('background recovery')
    with budget.acquisition(foreground=True):
        pass
    with budget.acquisition(foreground=True):
        pass
    assert not budget.shared_admission()
    clock.value += 1800
    assert budget.shared_admission()


def test_new_challenge_fences_old_success(clock):
    budget.shared_admission(challenge=True)
    clock.value += budget.QUIET_SECONDS
    with budget.acquisition(foreground=True):
        budget.shared_admission(challenge=True)
    with pytest.raises(RuntimeError, match='audio_resolver_busy'):
        with budget.acquisition(foreground=True):
            pytest.fail('stale success')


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
    clock.value += budget.QUIET_SECONDS - 1
    with pytest.raises(HTTPException) as blocked:
        start('other')
    assert blocked.value.status_code == 503
    clock.value += 1
    assert start('other').status_code == 302
    assert start('another').status_code == 302


def test_track_age_does_not_trip():
    with pytest.raises(ValueError):
        with budget.acquisition(foreground=True):
            raise ValueError('Sign in to confirm your age')
    assert budget.shared_admission()


def test_no_probe_without_listener_trace(monkeypatch, clock):
    budget.shared_admission(challenge=True)
    clock.value += budget.QUIET_SECONDS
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
