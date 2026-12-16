from threading import RLock
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from auralis_backend.contracts import SearchRequest
from auralis_backend.recommend.store_runtime import (
    init_recommendation_store,
    open_recommendation_store_connection,
)
from auralis_backend.search import service


@pytest.fixture
def server(tmp_path):
    owner = SimpleNamespace(
        RECOMMENDATION_STORE_DB_PATH=str(tmp_path / "search.sqlite"),
        recommendation_store_lock=RLock(),
    )
    init_recommendation_store(owner)
    return owner


def _snapshot(revision=1, **fields):
    return {"schema": 1, "revision": revision, **fields}


def test_memory_snapshot_hit_does_not_open_sqlite(server):
    search = service.SearchService(server)
    key = service._key("Fast Hit")
    search._remember(key, _snapshot(tracks=[{"id": "fast"}]))

    with patch.object(
        service, "open_recommendation_store_connection",
        side_effect=AssertionError("SQLite opened for a memory hit"),
    ) as connect:
        assert search._load(key)["tracks"] == [{"id": "fast"}]
    connect.assert_not_called()


def test_snapshot_survives_restart_with_verified_artwork(server):
    key = service._key("Dio")
    service._persist(server, key, _snapshot(tracks=[{"title": "Holy Diver"}]))
    newer = _snapshot(2, tracks=[{"title": "Holy Diver"}], artists=[
        {"id": "dio", "thumbnail": "/artist_artwork/verified"},
    ])
    service._persist(server, key, newer)
    assert service.SearchService(server)._load(service._key("dio")) == newer


def test_late_older_write_cannot_replace_newer_snapshot(server):
    key = service._key("Dio")
    newer = _snapshot(4, tracks=[{"id": "new"}])
    service._persist(server, key, newer)
    service._persist(server, key, _snapshot(3, tracks=[{"id": "old"}]))
    assert service.SearchService(server)._load(key) == newer


def test_search_retention_bounds_current_namespace_and_preserves_older_keys(server):
    legacy_key = "canonical-target-search-v4||legacy"
    service._persist(server, legacy_key, _snapshot())
    with patch.object(service, "_MAX_ENTRIES", 3):
        for index in range(5):
            service._persist(server, service._key(f"query {index}"), _snapshot())

    connection = open_recommendation_store_connection(server)
    try:
        keys = {row[0] for row in connection.execute("SELECT snapshot_key FROM search_snapshots")}
    finally:
        connection.close()
    assert keys == {legacy_key, *(service._key(f"query {i}") for i in range(2, 5))}


def test_revision_wait_times_out_without_change(server):
    search = service.SearchService(server)
    search._remember(service._key("No change"), _snapshot())
    with patch.object(search, "_maybe_schedule"):
        result = search.search(SearchRequest(query="No change", revision=1, revision_wait_ms=25))
    assert result["not_modified"] is True
    assert result["diagnostics"]["revision_wait_timed_out"] is True
