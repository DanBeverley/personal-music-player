"""Replay, coalescing and privacy tests. No access to the origin is needed."""
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest

from auralis_backend.api import hls_capture, stream_hls


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setenv('NEATIE_SHARED_AAC_REPLAY', '1')
    monkeypatch.delenv('AURALIS_YTDLP_COOKIES_PATH', raising=False)
    monkeypatch.setattr(stream_hls, '_sessions', stream_hls.OrderedDict())
    monkeypatch.setattr(stream_hls, 'shared_admission', lambda **_: None)


def test_anonymous_only(monkeypatch):
    assert hls_capture.new_capture(SimpleNamespace(AURALIS_YTDLP_COOKIES_PATH='test'), 'id', (6,)) is None
    monkeypatch.setenv('AURALIS_YTDLP_COOKIES_PATH', 'test')
    assert hls_capture.new_capture(None, 'id', (6,)) is None


def test_same_recording_shared_but_different_tracks_independent(monkeypatch):
    loaded = []

    def load(server, key, background):
        loaded.append(key)
        return (6, 6), ['a', 'b'], {}

    monkeypatch.setattr(stream_hls, '_load', load)
    monkeypatch.setattr(stream_hls, '_read', lambda *_: (b'G' + bytes(187)) * 2)
    monkeypatch.setenv('NEATIE_HLS_CAPTURE', '0')
    monkeypatch.setenv('NEATIE_HLS_SHARE', '1')

    def open_session(i):
        return stream_hls.start(None, str(i % 2), str(i), False, 12, lambda x, y: x != y, inline=True)

    with ThreadPoolExecutor(max_workers=8) as pool:
        responses = list(pool.map(open_session, range(8)))
    assert sorted(loaded) == ['0', '1']
    assert len(set(r.body for r in responses)) == 2
    assert all(r.status_code == 200 and b'#EXT-X-ENDLIST' in r.body for r in responses)


def test_incomplete_skip_and_duplicate_release_budget(monkeypatch, tmp_path):
    monkeypatch.setattr(hls_capture.verified_audio, '_directory', lambda: str(tmp_path))
    initial = hls_capture._staged
    capture = hls_capture.Capture('id', (1, 1, 1))
    capture.add(0, b'one', 'ts')
    capture.add(2, b'three', 'ts')
    capture.add(0, b'duplicate', 'ts')
    assert capture.read(0) == b'one' and capture.read(2) == b'three'
    assert capture.read(1) is None and capture.size == 8
    capture.close()
    assert hls_capture._staged == initial


def test_publisher_orders_fragments_and_removes_id3(monkeypatch, tmp_path):
    observed = []
    monkeypatch.setattr(hls_capture.verified_audio, '_directory', lambda: str(tmp_path))
    monkeypatch.setattr(hls_capture, '_publish', lambda key, src, duration: observed.append(src.read_bytes()))
    capture = hls_capture.Capture('id', (6, 6))
    prefix = b'ID3' + bytes(7)
    capture.add(1, prefix + b'last', 'aac')
    capture.add(0, prefix + b'first', 'aac')
    hls_capture._worker.submit(lambda: None).result(timeout=5)
    assert observed == [b'firstlast']
    assert capture.file is None


def test_spool_budget_exhaustion_is_not_playback_failure(monkeypatch, tmp_path):
    monkeypatch.setattr(hls_capture.verified_audio, '_directory', lambda: str(tmp_path))
    monkeypatch.setattr(hls_capture, '_LIMIT', 1)
    c = hls_capture.Capture('id', (5, 5))
    c.add(0, b'too large', 'ts')
    assert c.closed and c.file is None


def test_partial_capture_never_publishes(monkeypatch, tmp_path):
    monkeypatch.setattr(hls_capture.verified_audio, '_directory', lambda: str(tmp_path))
    monkeypatch.setattr(hls_capture, '_verify', lambda *_: pytest.fail('unexpected verification'))
    c = hls_capture.Capture('id', (3, 3))
    c.add(0, b'partial', 'ts')
    c.close()
    assert not list(tmp_path.iterdir())




def test_failed_staged_segment_does_not_poison_a_fresh_play(monkeypatch):
    monkeypatch.setenv('NEATIE_HLS_CAPTURE', '0')
    monkeypatch.setattr(stream_hls, 'allow_background_lookup', lambda *_: True)
    monkeypatch.setattr(stream_hls, '_load', lambda *_: ((6, 6), ['a', 'b'], {}))

    def read(server, url, *_):
        if url == 'b':
            raise OSError('origin unavailable')
        return (b'G' + bytes(187)) * 2

    monkeypatch.setattr(stream_hls, '_read', read)
    stream_hls.start(None, 'id', 'queue', True, 12, lambda x, y: x != y)
    staged = stream_hls._sessions['id', 'queue']
    with pytest.raises(stream_hls.HTTPException) as error:
        stream_hls.serve(None, staged.token, '1.ts')
    assert error.value.status_code == 502
    fresh = stream_hls.start(None, 'id', 'play', False, 12, lambda x, y: x != y)
    assert staged.token not in fresh.headers['location']
