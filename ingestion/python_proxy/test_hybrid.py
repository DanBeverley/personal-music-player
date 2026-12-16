from concurrent.futures import Future, ThreadPoolExecutor
from threading import Event
from unittest.mock import Mock

import pytest

from auralis_backend.api import stream_hybrid as hybrid
from auralis_backend.api import stream_longform as hls
from test_stream_longform import sample


@pytest.fixture
def recording(monkeypatch):
    monkeypatch.setattr(hybrid, '_files', hybrid.OrderedDict())
    data = sample()
    mix = hls.parse_mix('song', {}, data, len(data))
    return data, mix


def test_first_complete_fragment_unlocks_before_verification(recording):
    data, mix = recording
    arrived = Event()
    resume = Event()
    finished = Event()

    def chunks():
        yield data[:-25]
        assert not opening.done()
        yield data[-25:-24]
        arrived.set()
        assert resume.wait(4)
        yield data[-24:]

    def verify(first):
        nonlocal opening
        opening = first
        assert b''.join(hybrid.tee(mix, chunks(), first)) == data
        finished.set()
        return object()

    opening = None
    try:
        with pytest.raises(hls.IndexedAudio) as result:
            hybrid.prepare('song', verify)
        assert result.value.mix is mix
        assert arrived.wait(2)
        assert not finished.is_set()
        assert hls._fragment(None, mix, *mix.parts[0][:2]) == data[-48:-24]
        with ThreadPoolExecutor(1) as pool:
            later = pool.submit(hls._fragment, None, mix, *mix.parts[1][:2])
            resume.set()
            assert later.result(timeout=2) == data[-24:]
        assert finished.wait(2)
    finally:
        resume.set()


def test_truncated_file_does_not_supply_partial_bytes(recording):
    data, mix = recording
    first = Future()
    with pytest.raises(ValueError, match='truncated'):
        list(hybrid.tee(mix, (x for x in [data[:-1]]), first))
    assert first.result(timeout=1) is mix
    assert mix.read_local(*mix.parts[-1][:2]) is None


def test_eviction_never_returns_another_song(recording, monkeypatch):
    data, mix = recording
    monkeypatch.setattr(hybrid, '_BUDGET', len(data))
    list(hybrid.tee(mix, (x for x in [data]), Future()))
    assert mix.read_local(0, 4) == data[:4]
    hybrid._retain(hybrid.Recording(8))
    assert mix.read_local(0, 4) is None


def test_oversize_block_rejected_before_publishing(recording):
    data, mix = recording
    first = Future()
    with pytest.raises(ValueError, match='exceeded'):
        list(hybrid.tee(mix, (x for x in [data+b'!']), first))
    assert not first.done()


def test_full_verification_fallback_and_failure():
    done = object()
    assert hybrid.prepare('song', lambda _: done) is done
    with pytest.raises(TimeoutError):
        hybrid.prepare('song', Mock(side_effect=TimeoutError()))


def test_busy_worker_falls_back_to_synchronous_verification(monkeypatch):
    slots = Mock()
    slots.acquire.return_value = False
    monkeypatch.setattr(hybrid, '_slots', slots)
    verified = Mock(return_value=object())
    assert hybrid.prepare('song', verified) == verified.return_value
    verified.assert_called_once_with(None)
    slots.release.assert_not_called()
