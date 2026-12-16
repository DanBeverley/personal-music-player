"""Offline contracts for discovery, staging, and foreground recovery."""

from concurrent.futures import ThreadPoolExecutor
from threading import Event
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from auralis_backend.api import media_runtime, stream_runtime, stream_sources as sources
from auralis_backend.api.acquisition_budget import successor_request
from auralis_backend.discovery import source_registry as registry
from auralis_backend.discovery.enrichment import MaterializedCandidateSupply
from auralis_backend.discovery.schema import DiscoveryCandidate
from auralis_backend.discovery.home_collections import has_home_playback_proof
from test_source_registry_pipeline import _taste, _track, _entity_key
from test_stream_prepare_latency import _fake_server


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    monkeypatch.setenv("NEATIE_DEMAND_DRIVEN", "1")
    monkeypatch.setenv("NEATIE_ACQUISITION_BUDGET", str(tmp_path / "budget.sqlite"))
    monkeypatch.setattr(sources, "_load_persisted_stream_info", lambda *_: None)
    monkeypatch.setattr(sources, "_defer_stream_store", lambda *a, **kw: None)
    monkeypatch.setattr(sources, "validate_stream_info", lambda s, v, info: info)


def row(i):
    return dict(
        provider="youtube",
        source_id=f"Y{i:010d}",
        title=_track(i)["title"],
        channel=_track(i)["artist"] + " - Topic",
        duration=220,
        verification_state="pending",
    )


def test_album_coverage_and_temporary_block(monkeypatch):
    rows = {_entity_key(i): [row(i)] for i in range(10)}
    rows[_entity_key(0)][0].update(
        verification_state="temporarily_blocked", failure_reason="source_blocked"
    )
    rows[_entity_key(8)][0].update(
        verification_state="unavailable", failure_reason="video_unavailable"
    )
    rows[_entity_key(9)][0]["title"] += " (Live at Wembley)"
    monkeypatch.setattr(registry, "_load_sources", lambda *a: rows)
    monkeypatch.setattr(
        registry, "_verify_source", lambda *a: pytest.fail("audio requested")
    )
    album = {"title": "Test", "canonical_tracks": [_track(i) for i in range(10)]}
    result = registry.verify_materialized_supply(
        object(),
        MaterializedCandidateSupply(pools={"album": [album]}),
        _taste(),
        max_new_verifications=0,
        hydrate_artist_artwork=False,
    )
    card = result.pools["album"][0]
    assert card["playable"] and card["track_count"] == 8
    for track in card["tracks"]:
        assert track["playback"]["verified_at"] == 0
        assert has_home_playback_proof(
            DiscoveryCandidate(track, "album"), registry.time.time()
        )


def test_metadata_uses_no_player_and_excludes_private(monkeypatch):
    server = SimpleNamespace(ytmusic=MagicMock())
    video = "Y0000000001"
    server.ytmusic.search.return_value = [
        dict(
            videoId=video,
            title="Song",
            artists=[dict(name="Queen", id="channel")],
            duration_seconds=220,
        )
    ]
    monkeypatch.setattr(
        registry,
        "_youtube_api_get",
        lambda *a, **kw: {
            "items": [dict(id=video, status={"privacyStatus": "private"})]
        },
    )
    monkeypatch.setattr(registry, "configured_provider_value", lambda *_: None)
    assert not registry._enumerate_youtube_sources(
        server,
        dict(
            provider="youtube",
            videoId=video,
            title="Song",
            artist="Queen",
            duration=220,
        ),
    )
    server.ytmusic.get_song.assert_not_called()


def test_catalog_identity_is_reused_and_block_is_not_persisted(monkeypatch):
    a = row(1)
    b = dict(a, source_id="Y0000000002")
    monkeypatch.setattr(registry, "_load_sources", lambda *a_: {_entity_key(1): [a, b]})
    monkeypatch.setattr(
        registry,
        "_enumerate_youtube_sources",
        lambda *_: pytest.fail("duplicate lookup"),
    )
    store = MagicMock()
    monkeypatch.setattr(registry, "_store_sources", store)
    verification = MagicMock(
        return_value=(
            {"failure_diagnostics": {"provider_reason": "bot_verification"}},
            "source_blocked",
        )
    )
    monkeypatch.setattr(registry, "_verify_source", verification)
    with pytest.raises(registry.SourcePreparationError):
        registry.resolve_user_requested_playback_source(
            object(),
            track_key=_entity_key(1),
            title=a["title"],
            artist=_track(1)["artist"],
            duration=220,
            foreground=True,
        )
    verification.assert_called_once()
    store.assert_not_called()


def test_legacy_hints_cannot_start_audio(monkeypatch):
    mock = MagicMock(return_value=({}, {}))
    monkeypatch.setattr(stream_runtime, "prepare_playback_tracks", mock)
    media_runtime.prepare_session(
        object(), SimpleNamespace(track_keys=["recording:a"], active_queue=True)
    )
    assert mock.call_args.kwargs["cached_only"]
    queue = media_runtime.prepare_session(object(), SimpleNamespace(queue_cache_id="q"))
    assert queue["queue_cache"]["status"] == "disabled"


def test_only_successor_can_start_an_uncached_background_request(monkeypatch):
    s = _fake_server()
    extract = MagicMock(return_value={"url": "https://example.invalid/audio"})
    monkeypatch.setattr(sources, "extract_stream_info", extract)

    def proxy(server, key, req):
        return sources.get_stream_info(server, key, background=True)

    monkeypatch.setattr(stream_runtime, "proxy_stream", proxy)
    monkeypatch.setattr(
        stream_runtime,
        "playback_source_candidates",
        lambda *_: [{"provider": "youtube", "source_id": "Y0000000001"}],
    )
    monkeypatch.setattr(
        registry, "youtube_background_resolution_blocked", lambda *_: False
    )
    request = SimpleNamespace(query_params={"background": "1"}, headers={})
    with s.stream_warm_executor:
        with pytest.raises(RuntimeError, match="audio_resolver_busy"):
            stream_runtime.playback_stream(s, "Y0000000001", request)
        assert not s.stream_failure_cache and extract.call_count == 0
        request.query_params.update(stage_next="1", playback_session="next-123-4")
        assert stream_runtime.playback_stream(s, "Y0000000001", request)
        assert sources.get_stream_info(s, "Y0000000001")
        assert extract.call_count == 1


def test_foreground_joins_successor(monkeypatch):
    s = _fake_server()
    entered, release, joined = Event(), Event(), Event()

    def extract(*_):
        entered.set()
        assert release.wait(4)
        return {"url": "https://example.invalid/audio"}

    original = sources._BackgroundResolution.result

    def wait(future, timeout=None):
        joined.set()
        return original(future, timeout)

    mock = MagicMock(side_effect=extract)
    monkeypatch.setattr(sources, "extract_stream_info", mock)
    monkeypatch.setattr(sources._BackgroundResolution, "result", wait)

    def stage():
        with successor_request(True):
            return sources.get_stream_info(s, "Y0000000001", background=True)

    with s.stream_warm_executor, ThreadPoolExecutor(max_workers=2) as pool:
        warm = pool.submit(stage)
        assert entered.wait(3)
        play = pool.submit(sources.get_stream_info, s, "Y0000000001")
        assert joined.wait(3)
        release.set()
        assert warm.result()["url"] == play.result()["url"]
        assert mock.call_count == 1
