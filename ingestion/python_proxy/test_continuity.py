from unittest.mock import MagicMock
import pytest
import requests
from auralis_backend.api import (
    continuity as c,
    stream_sources as sources,
    stream_core_runtime as core,
)
from test_stream_prepare_latency import _fake_server
from test_stream_longform import sample


@pytest.fixture
def standard(monkeypatch):
    monkeypatch.setenv("NEATIE_STANDARD_ONLY", "1")
    monkeypatch.setenv("NEATIE_CONTINUITY", "1")
    monkeypatch.setattr(sources, "_defer_stream_store", lambda *a, **kw: None)
    server = _fake_server()
    with server.stream_warm_executor:
        yield server


def test_force_fresh_despite_delayed_delete(standard, monkeypatch):
    stale = MagicMock(side_effect=AssertionError("stale row read"))
    monkeypatch.setattr(sources, "_load_persisted_stream_info", stale)
    monkeypatch.setattr(
        sources,
        "extract_stream_info",
        lambda *a: {"url": "https://example.invalid/new"},
    )
    monkeypatch.setattr(sources, "validate_stream_info", lambda s, v, i: i)
    assert sources.refresh_stream_info(standard, "Y0000000001")["url"].endswith("new")
    stale.assert_not_called()
    assert sources._renewing_video.get() is None


def test_no_music_on_persistent_denial(standard, monkeypatch):
    calls = []

    def extract(s, v, *args):
        calls.append(
            sources._ytdlp_opts(s)["extractor_args"]["youtube"]["player_client"][0]
        )
        return {
            "url": f"https://example.invalid/{len(calls)}",
            "direct_client": "default",
        }

    def deny(*_):
        response = requests.Response()
        response.status_code = 403
        exc = requests.HTTPError(response=response)
        sources._mark_failure_stage(exc, "media_preflight")
        raise exc

    monkeypatch.setattr(sources, "_load_persisted_stream_info", lambda *_: None)
    monkeypatch.setattr(sources, "extract_stream_info", extract)
    monkeypatch.setattr(sources, "validate_stream_info", deny)
    with sources.verified_foreground_start(True), pytest.raises(requests.HTTPError):
        sources.get_stream_info(standard, "Y0000000002", session="play")
    assert calls == ["default", "default"]


def info(name):
    return dict(
        url=f"https://example.invalid/{name}?lmt=123",
        pinned=True,
        direct_client="default",
        validation_video_id="Y0000000001",
        format_id="140",
        audio_codec="mp4a.40.2",
        mime_type="audio/mp4",
    )


def prefix(data):
    return {"bytes": data, "total_length": len(data), "content_type": "audio/mp4"}


@pytest.mark.parametrize(
    "change",
    ["none", "version", "length", "prefix", "format", "codec", "recording", "etag"],
)
def test_guarded_resume(standard, monkeypatch, change):
    old = info("old")
    new = info("new")
    before = prefix(b"abcdef")
    after = before.copy()
    monkeypatch.setattr(c, "stream_chunk_matches", lambda *args: True)
    c.attach(old, before, "session")
    if change == "version":
        new["url"] += "4"
    if change == "prefix":
        after["bytes"] = b"zbcdef"
    if change == "length":
        after["total_length"] = 100
    if change == "format":
        new["format_id"] = "251"
    if change == "codec":
        new["audio_codec"] = "opus"
    if change == "recording":
        new["validation_video_id"] = "other"
    if change == "etag":
        after["etag"] = "different"
    monkeypatch.setenv("NEATIE_FOREGROUND_RENEWAL", "1")

    def foreground_only(*_):
        assert sources._verified_foreground_start.get()
        return new

    fresh = MagicMock(side_effect=foreground_only)
    monkeypatch.setattr(c, "refresh_stream_info", fresh)
    monkeypatch.setattr(c, "get_cached_stream_chunk", lambda *_: after)

    def response(status, start, data):
        r = requests.Response()
        r.status_code = status
        r.headers.update(
            {
                "content-range": f"bytes {start}-{start+len(data)-1}/6",
                "content-type": "audio/mp4",
            }
        )
        r._content = data
        r._content_consumed = True
        return r

    standard.upstream_http.get.side_effect = [
        response(403, 3, b""),
        response(206, 3, b"def"),
    ]
    chunks = core.iter_upstream_stream(
        standard,
        "Y0000000001",
        old,
        0,
        5,
        initial_response=response(206, 0, b"abc"),
        expected_total_length=6,
    )
    assert next(chunks) == b"abc"
    if change == "none":
        assert b"".join(chunks) == b"def"
        assert (
            standard.upstream_http.get.call_args.kwargs["headers"]["range"]
            == "bytes=3-5"
        )
        with pytest.raises(c.PlaybackSourceExpired):
            old["_continuation"].renew(
                standard, "Y0000000001", old["_continuation"].fresh
            )
    else:
        with pytest.raises(c.PlaybackSourceExpired):
            next(chunks)
    assert fresh.call_count == 1


def test_complete_only_replay(tmp_path):
    store = c.LongReplay(tmp_path)
    store.min_size = 0
    data = sample()
    size = len(data)

    def feed(offset, end, session="s"):
        store.append("mix", session, size, offset, data[offset:end])

    feed(0, 40)
    feed(50, size)
    feed(40, size, "other")
    assert not store.lookup("mix")
    feed(30, size)
    item = store.lookup("mix")
    assert item.path.read_bytes() == data
    feed(0, 40)
    assert not store.active
    assert c.LongReplay(tmp_path).lookup("mix").size == size
    item.path.write_bytes(data[:-1] + b"x")
    assert c.LongReplay(tmp_path).lookup("mix") is None


def test_budget(tmp_path):
    store = c.LongReplay(tmp_path)
    store.min_size = 0
    store.budget = len(sample()) - 1
    store.append("mix", "s", len(sample()), 0, sample())
    assert not store.active and not store.lookup("mix")


def test_expiry_precedes_request_and_excludes_background(standard, monkeypatch):
    from types import SimpleNamespace
    import time

    item = info("old")
    monkeypatch.setattr(c, "stream_chunk_matches", lambda *args: True)
    c.attach(item, prefix(b"abcdef"), "interactive")
    sources._remember_selected_stream(
        standard, "video", "interactive", item, time.time() - 1
    )
    renew = MagicMock()
    monkeypatch.setattr(item["_continuation"], "renew", renew)
    for params in (
        {"background": "1"},
        {"stream_version": "pin"},
        {"cache_variant": "aac-v1"},
    ):
        c.renew_if_expiring(
            standard, "video", "interactive", SimpleNamespace(query_params=params)
        )
    renew.assert_not_called()
    c.renew_if_expiring(
        standard, "video", "interactive", SimpleNamespace(query_params={})
    )
    renew.assert_called_once_with(standard, "video", item, expiry=True)


def test_hls_capture_complete_fragments_only(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from auralis_backend.api import stream_longform as hls

    data = sample()
    mix = hls.parse_mix("abc", {}, data, len(data))
    mix.capture_session = "play"
    token = hls.start_mix(mix).headers["location"].split("-")[0]
    store = c.LongReplay(tmp_path)
    store.min_size = 0
    monkeypatch.setattr(c, "store", store)
    monkeypatch.setattr(
        hls, "_fragment", lambda server, mix, off, n: data[off : off + n]
    )
    monkeypatch.setattr(hls, "_transport_stream", lambda mix, fragment: fragment)
    hls.serve_part(None, token, "0.ts", SimpleNamespace(headers={}))
    assert store.lookup("abc") is None
    hls.serve_part(None, token, "1.ts", SimpleNamespace(headers={}))
    assert store.lookup("abc").path.read_bytes() == data
