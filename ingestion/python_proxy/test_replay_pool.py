"""Offline regression checks for the anonymous pool and verified replay disk."""
from contextlib import contextmanager
from types import SimpleNamespace
import time

import pytest

from auralis_backend.api import youtube_acquisition as acquisition
from auralis_backend.api.stream_verified_audio import VerifiedAudio, VerifiedAudioCache


def test_exclusive_standard_leases_expire_and_refresh(monkeypatch):
    acquisition.close_idle_extractors()
    now = 0
    monkeypatch.setattr(acquisition, 'time', SimpleNamespace(monotonic=lambda: now))
    closed = []

    @contextmanager
    def factory():
        instance = SimpleNamespace(params={})
        try:
            yield instance
        finally:
            closed.append(instance)

    def lease(**kw):
        return acquisition.reuse_extractor(factory, {}, None, standard=True, **kw)

    try:
        with lease() as first:
            assert not first._neatie_extractor_reused
        with lease() as second:
            assert second is first and second._neatie_extractor_reused
            with lease() as other:
                assert other is not first
        now = 181
        with lease() as third:
            assert not third._neatie_extractor_reused
            assert len(closed) == 2
        with lease(refresh=True) as fresh:
            assert fresh is not third
        with pytest.raises(ValueError):
            with acquisition.reuse_extractor(factory, {}, 'private', standard=True):
                pytest.fail('credentialed standard lease')
    finally:
        acquisition.close_idle_extractors()


@pytest.fixture
def replay(tmp_path, monkeypatch):
    monkeypatch.setenv('NEATIE_VERIFIED_REPLAY_DIR', str(tmp_path / 'cache'))
    monkeypatch.delenv('AURALIS_YTDLP_COOKIES_PATH', raising=False)
    monkeypatch.delenv('NEATIE_VERIFIED_R2_CACHE', raising=False)
    path = tmp_path / 'verified.m4a'
    path.write_bytes(b'verified')
    return VerifiedAudio(path, 8, 15.0, time.monotonic() + 1200)


def test_replay_survives_restart_without_refreshing_expiry(replay):
    original = VerifiedAudioCache()
    original.ready['song'] = replay
    original.persist_replay(None, 'song', replay)
    assert not original.disk.root.exists()
    original.persist_replay(None, 'song', replay, explicit_retry=True)
    original.publisher.shutdown(wait=True)
    restarted = VerifiedAudioCache()
    item = restarted.find('song')
    assert item.path != replay.path and item.path.read_bytes() == b'verified'
    assert item.path in restarted.published
    assert restarted.find('different') is None
    restarted.directory.cleanup()


def test_replay_miss_on_corruption_expiry_and_eviction(replay):
    cache = VerifiedAudioCache()
    disk = cache.disk
    disk.budget = disk.header.size + replay.size
    assert disk.save('one', replay)
    assert disk.save('two', replay)
    assert cache.find('one') is None
    path = disk._path('two')
    path.write_bytes(path.read_bytes()[:-1] + b'X')
    assert cache.find('two') is None
    assert disk.save('three', replay)
    disk.ttl = 0
    assert cache.find('three') is None
    cache.directory.cleanup()


def test_no_private_or_parallel_r2_publication(replay, monkeypatch):
    monkeypatch.setenv('AURALIS_YTDLP_COOKIES_PATH', 'private')
    assert VerifiedAudioCache().disk is None
    monkeypatch.delenv('AURALIS_YTDLP_COOKIES_PATH')
    monkeypatch.setenv('NEATIE_VERIFIED_R2_CACHE', '1')
    assert VerifiedAudioCache().disk is None
