import pathlib
import re
import sqlite3
import sys
import tempfile
import time
import unittest
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import closing
import json
from threading import Event, Lock
from types import SimpleNamespace
from unittest.mock import patch

import pytest

CURRENT_DIR = pathlib.Path(__file__).resolve().parent
if str(CURRENT_DIR) not in sys.path:
    sys.path.insert(0, str(CURRENT_DIR))

import server
from auralis_backend.domain.server_adapter import adapt_domain_server
from auralis_backend.search import intelligence, runtime as search_runtime
from auralis_backend.search.cache_runtime import (
    SEARCH_RESULT_CACHE_TTL_SECONDS,
    SUGGESTION_CACHE_GRACE_SECONDS,
)
from auralis_backend.search.intelligence import search_text_similarity
from auralis_backend.search.runtime import semantic_search_suggestion_items
from auralis_backend.search.service import SearchService
from auralis_backend.search.upstream_runtime import normalize_song_result
from auralis_backend.storage import cache_runtime
from auralis_backend.storage.artist_artwork import (
    entity_artwork_identity,
    entity_artwork_token,
)


def test_metadata_lookup_checks_expiry_after_acquiring_the_cache_lock(monkeypatch):
    now = 100.0
    monkeypatch.setattr(
        cache_runtime, "time", SimpleNamespace(time=lambda: now, monotonic=lambda: now)
    )
    lock = Lock()
    waiting = Event()

    class ContendedLock:
        def __enter__(self):
            waiting.set()
            lock.acquire()

        def __exit__(self, *_args):
            lock.release()

    cache = {}
    cache_runtime.store_ttl_cache(cache, lock, "suggestions", "fixture", ["stale"], 5)
    cache_runtime.store_ttl_cache(cache, lock, "artists", "neighbor", ["fresh"], 15)

    with ThreadPoolExecutor(max_workers=1) as executor:
        with lock:
            result = executor.submit(
                cache_runtime.lookup_ttl_cache,
                cache, ContendedLock(), "suggestions", "fixture",
            )
            assert waiting.wait(3)
            now = 106.0
        assert result.result(timeout=3) is None

    assert "fixture" not in cache["suggestions"]
    assert cache_runtime.lookup_ttl_cache(cache, lock, "artists", "neighbor") == ["fresh"]


def test_suggestion_catalog_deadline_interrupts_sqlite_work(monkeypatch):
    interrupted = []

    class SlowCatalog(sqlite3.Connection):
        def execute(self, sql, parameters=()):
            if "FROM catalog_entity_aliases" not in sql:
                return super().execute(sql, parameters)
            try:
                return super().execute("""
                    WITH RECURSIVE rows(n) AS (
                        SELECT 1 UNION ALL SELECT n + 1 FROM rows WHERE n < 1000000
                    )
                    SELECT SUM(n) FROM rows
                """)
            except sqlite3.OperationalError as error:
                interrupted.append(error.sqlite_errorcode)
                raise

    monkeypatch.setattr(
        intelligence, "open_recommendation_store_connection_without_init",
        lambda _server: sqlite3.connect(":memory:", factory=SlowCatalog),
    )
    assert intelligence.load_fuzzy_catalog_entity_memories(
        server, query="dense catalog", deadline=time.perf_counter(),
    ) == []
    assert interrupted == [sqlite3.SQLITE_INTERRUPT]


@pytest.mark.parametrize("query", ["fixture artist", "fixture ar"])
def test_suggestion_catalog_keeps_verified_prefix_when_fuzzy_scan_times_out(monkeypatch, query):
    now = [10.0]
    artist = {
        "alias_key": "fixture artist", "entity_type": "artist", "entity_key": "fixture",
        "payload_json": '{"name":"Fixture Artist"}', "display_title": "Fixture Artist",
        "display_artist": "Fixture Artist", "score": 1, "confidence": 1,
        "learned_popularity": 0, "popularity": 0, "updated_at": 0,
    }

    class SlowFuzzyLookup(sqlite3.Connection):
        def execute(self, sql, parameters=()):
            if "catalog_search_fts MATCH" in sql:
                now[0] = 11.0
                raise sqlite3.OperationalError("interrupted")
            if "SELECT a.entity_type, e.display_title" in sql:
                return iter(())
            if "FROM catalog_entity_aliases" in sql:
                return SimpleNamespace(fetchall=lambda: [artist])
            if "sqlite_master WHERE name='catalog_search_fts'" in sql:
                return SimpleNamespace(fetchone=lambda: (1,))
            return super().execute(sql, parameters)

    monkeypatch.setattr(
        intelligence, "open_recommendation_store_connection_without_init",
        lambda _server: sqlite3.connect(":memory:", factory=SlowFuzzyLookup),
    )
    monkeypatch.setattr(intelligence, "_trusted_catalog_alias", lambda *_: True)
    monkeypatch.setattr(intelligence, "time", SimpleNamespace(perf_counter=lambda: now[0]))
    results = intelligence.load_fuzzy_catalog_entity_memories(
        server, query=query, deadline=10.5,
    )
    assert [memory["payload"]["name"] for memory in results] == ["Fixture Artist"]


def test_suggestion_prefix_uses_display_fields_without_hydrating_catalog_payload(monkeypatch):
    database = sqlite3.connect(":memory:")
    database.executescript("""
        CREATE TABLE catalog_entity_aliases (
            alias_key, entity_type, entity_key, score, confidence, updated_at
        );
        CREATE TABLE catalog_entities (entity_type, entity_key, display_title, display_artist, display_album);
        INSERT INTO catalog_entity_aliases VALUES
            ('fixture artist', 'artist', 'canonical', 1, 1, 1),
            ('fixture artist', 'artist', 'unrelated', 1, 1, 1);
        INSERT INTO catalog_entities VALUES
            ('artist', 'canonical', 'Fixture Artist', 'Fixture Artist', ''),
            ('artist', 'unrelated', 'Another Artist', 'Another Artist', '');
    """)
    monkeypatch.setattr(intelligence, "open_recommendation_store_connection_without_init", lambda _: database)
    results = intelligence.load_fuzzy_catalog_entity_memories(
        server, query="fixture ar", deadline=time.perf_counter() + 1,
    )
    assert [memory["payload"]["name"] for memory in results] == ["Fixture Artist"]


def test_typeahead_keeps_exact_catalog_entity_instead_of_only_completions(tmp_path, monkeypatch):
    local = SimpleNamespace(
        RECOMMENDATION_STORE_DB_PATH=tmp_path / "suggestions.sqlite",
        _recommendation_trim_text=server._recommendation_trim_text,
        _recommendation_unique_strings=server._recommendation_unique_strings,
        _normalize_text=server._normalize_text,
        _query_tokens=server._query_tokens,
    )
    monkeypatch.setattr(search_runtime, "lookup_search_result", lambda *_: None)
    monkeypatch.setattr(search_runtime, "lookup_persistent_suggestion_base", lambda *_: None)
    monkeypatch.setattr(search_runtime, "store_search_result", lambda *_: None)
    monkeypatch.setattr(search_runtime, "schedule_suggestion_base_write", lambda *_: None)
    monkeypatch.setattr(
        search_runtime, "load_fuzzy_catalog_entity_memories",
        lambda *_args, **_kwargs: [
            {"entity_type": "artist", "payload": {"name": "The Beatles"}, "confidence": 1.0}
        ],
    )
    request = SimpleNamespace(query="the beatles", limit=8)
    results = semantic_search_suggestion_items(request, server=local)
    assert [(item["text"], item["suggestion_type"]) for item in results] == [("The Beatles", "artist")]


@pytest.mark.parametrize("past_grace", [False, True])
def test_expired_suggestions_remain_available_briefly_during_refresh_failure(
    tmp_path, monkeypatch, past_grace,
):
    database = tmp_path / "suggestions.sqlite"
    local = SimpleNamespace(
        RECOMMENDATION_STORE_DB_PATH=database,
        _recommendation_trim_text=server._recommendation_trim_text,
        _recommendation_unique_strings=server._recommendation_unique_strings,
        _normalize_text=server._normalize_text,
        _query_tokens=server._query_tokens,
    )
    request = SimpleNamespace(query="Fixture recording", limit=8)
    saved = [{"text": "Fixture recording 1", "suggestion_type": "query"}]
    key = search_runtime._fast_suggestion_cache_key(request, server=local)
    age = SEARCH_RESULT_CACHE_TTL_SECONDS + 30
    if past_grace:
        age += SUGGESTION_CACHE_GRACE_SECONDS
    with closing(sqlite3.connect(database)) as connection:
        connection.execute("CREATE TABLE search_suggestion_cache(cache_key, payload_json, updated_at)")
        connection.execute(
            "INSERT INTO search_suggestion_cache VALUES (?, ?, ?)",
            (key, json.dumps(saved), time.time() - age),
        )
        connection.commit()

    monkeypatch.setattr(search_runtime, "lookup_search_result", lambda *_: None)
    monkeypatch.setattr(search_runtime, "load_fuzzy_catalog_entity_memories", lambda *_args, **_kwargs: [])
    cached_for = []
    monkeypatch.setattr(
        search_runtime, "store_search_result",
        lambda *_args, ttl_seconds: cached_for.append(ttl_seconds),
    )
    diagnostics = {}
    results = semantic_search_suggestion_items(request, server=local, diagnostics_out=diagnostics)
    assert results == ([] if past_grace else saved)
    assert diagnostics["stale_cache_hit"] is (not past_grace)
    assert cached_for == ([] if past_grace else [5])


def _visible_declared_artwork(
    artists,
    excluded_artist=None,
    **_kwargs,
):
    excluded_id = str((excluded_artist or {}).get("id") or "").strip()
    excluded_name = str((excluded_artist or {}).get("name") or "").strip().casefold()
    return [
        dict(artist)
        for artist in artists
        if str((artist or {}).get("thumbnail") or "").startswith(
            ("http://", "https://", "/artist_artwork/")
        )
        and not (
            excluded_id
            and str((artist or {}).get("id") or "").strip() == excluded_id
        )
        and not (
            excluded_name
            and str((artist or {}).get("name") or "").strip().casefold()
            == excluded_name
        )
    ]


def _verified_declared_entity_artwork(_server, item, *, entity_type, **_kwargs):
    updated = dict(item or {})
    source = str(updated.get("thumbnail") or "").strip()
    identity = entity_artwork_identity(updated, entity_type=entity_type)
    token = entity_artwork_token(updated, entity_type=entity_type)
    if source.startswith(("http://", "https://")):
        updated["artwork_source_url"] = source
    updated["artwork_entity_type"] = entity_type
    updated["artwork_cache_identity"] = identity
    updated["artwork_cache_token"] = token
    updated["artwork_cache_status"] = "cached"
    updated["thumbnail"] = f"/entity_artwork/{token}"
    return updated


def _test_resolved_target(
    entity_type,
    item,
    *,
    lead_artist=None,
    containing_album=None,
):
    entity_id = str(
        item.get("videoId")
        or item.get("id")
        or item.get("browseId")
        or ""
    ).strip().casefold()
    return {
        "entity_type": entity_type,
        "item": dict(item),
        "lead_artist": dict(lead_artist or (item if entity_type == "artist" else {})),
        "containing_album": dict(
            containing_album or (item if entity_type == "album" else {})
        ),
        "target_identity": f"provider:{entity_type}:{entity_id}",
        "confidence": 0.9,
        "confidence_tier": "corroborated",
        "decision_margin": 1.0,
        "evidence": ["test_provider_identity"],
        "resolver": "evidence_first_v1",
    }


@pytest.mark.search_core
class SearchLatencyTests(unittest.TestCase):
    def test_cached_search_response_and_cursor_keep_their_revision(self):
        import time

        from auralis_backend.contracts import SearchRequest
        from auralis_backend.search.service import _key

        search = SearchService(SimpleNamespace())
        key = _key("fixture")
        old = {
            "inventory_id": "a" * 16,
            "fetched_at": time.time(),
            "metadata_version": 3,
            "metadata_state": "complete",
            "tracks": [{"id": "first"}, {"id": "second"}],
            "provider_states": {"songs": "complete"},
            "ranking": {"ranked": ["first", "second"]},
        }
        with patch("auralis_backend.search.service._persist"):
            search._publish(key, old)
            first = search.search(SearchRequest(query="fixture", result_type="tracks", limit=1))
            self.assertEqual(first["diagnostics"]["ranking_backend"], "provider_search_v1")
            first["tracks"][0]["id"] = "changed"
            first["diagnostics"]["provider_states"]["songs"] = "changed"
            first["diagnostics"]["ranking"]["ranked"].append("changed")
            current = search.search(SearchRequest(query="fixture", limit=1))
            self.assertEqual(current["tracks"][0]["id"], "first")
            self.assertEqual(current["diagnostics"]["provider_states"]["songs"], "complete")
            self.assertEqual(current["diagnostics"]["ranking"]["ranked"], ["first", "second"])
            search._publish(key, {
                **old,
                "inventory_id": "b" * 16,
                "fetched_at": time.time(),
                "tracks": [{"id": "new-first"}, {"id": "new-second"}],
            })
        second = search.search(SearchRequest(
            query="fixture", result_type="tracks", limit=1, offset=1,
            cursor=first["pagination"]["tracks"]["cursor"],
        ))
        self.assertEqual(second["tracks"][0]["id"], "second")
        self.assertEqual(second["diagnostics"]["inventory_id"], "a" * 16)

    def test_incomplete_provider_results_do_not_become_a_complete_direct_cache_hit(self):
        import auralis_backend.search.runtime as runtime
        partial = {'id':'00000000001','title':'Work','search_provider_missing':['videos']}
        with patch.object(runtime,'lookup_search_result',return_value=[partial]), \
             patch.object(runtime,'store_search_result') as store, \
             patch.object(runtime,'resolve_ytmusic_song_search',return_value=[partial]) as acquire:
            runtime.search_tracks_direct('Partial work',16,server=server,first_page_only=True)
        acquire.assert_called_once()
        store.assert_not_called()



    def test_full_songs_results_retain_video_candidates_until_ranking(self):
        import auralis_backend.search.runtime as runtime
        rows = [{'id':f'{i:011d}','title':'Work','channel':'Artist'} for i in range(48)]
        with patch.object(runtime,'lookup_search_result',return_value=None), \
             patch.object(runtime,'store_search_result'), \
             patch.object(runtime,'resolve_ytmusic_song_search',return_value=rows):
            result = runtime.search_tracks_direct('Full quality work',24,server=server)
        self.assertEqual(len(result),48)
        self.assertEqual(result[-1]['id'],rows[-1]['id'])

    def test_cancelled_running_provider_call_keeps_its_admission_slot(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import BoundedSemaphore, Event
        from auralis_backend.search.server_adapter import SearchServerAdapter
        started, release = Event(), Event()
        admission = BoundedSemaphore(1)
        def work():
            started.set()
            release.wait(timeout=.5)
        with ThreadPoolExecutor(max_workers=1) as executor:
            adapter = SearchServerAdapter(SimpleNamespace(search_upstream_executor=executor,
                search_upstream_admission=admission))
            future = adapter.submit_search_upstream(work,deadline=time.monotonic()+1)
            try:
                self.assertTrue(started.wait(timeout=.2))
                self.assertFalse(future.cancel())
                self.assertIsNone(adapter.submit_search_upstream(lambda:None,deadline=time.monotonic()+.1))
            finally:
                release.set()
            future.result(timeout=1)
        self.assertTrue(admission.acquire(blocking=False))
        admission.release()





    def test_core_artwork_scheduling_avoids_remote_head_on_the_response_thread(self):
        import auralis_backend.storage.artist_artwork as artwork
        artist = {'id':'UC-one','name':'One','thumbnail':'/artist_artwork/verified'}
        with patch.object(artwork,'attach_persisted_artist_artwork',return_value=artist), \
             patch.object(artwork,'attach_cached_artist_artwork',side_effect=AssertionError('remote HEAD')), \
             patch.object(artwork,'notify_artist_metadata_updated'):
            self.assertTrue(artwork.schedule_artist_artwork_cache(server,artist,local_only=True))


    def test_weak_song_shelf_adds_typed_video_coverage_with_shared_deadline(self):
        from auralis_backend.search.upstream_runtime import ytmusic_song_search
        from auralis_backend.search.server_adapter import SearchServerAdapter
        from concurrent.futures import ThreadPoolExecutor
        from threading import BoundedSemaphore, Barrier
        from unittest.mock import Mock
        upstream = Mock()
        primary = [{'id': str(i), 'title': 'Bury the Light', 'views': 100} for i in range(25)]
        wanted = {'id': 'wanted', 'title': 'Bury the Light - soundtrack', 'resultType': 'video', 'views': 33000000}
        barrier = Barrier(2)
        deadlines = []
        def lookup(query, *, filter, limit):
            from auralis_backend.search.upstream_runtime import _search_http_deadline
            deadlines.append(_search_http_deadline.get())
            barrier.wait(timeout=1)
            return primary if filter == 'songs' else [wanted]
        upstream.search.side_effect = lookup
        with ThreadPoolExecutor(max_workers=2) as executor:
            adapter = SearchServerAdapter(SimpleNamespace(ytmusic=upstream,
                search_upstream_executor=executor, search_upstream_admission=BoundedSemaphore(2)))
            with patch('auralis_backend.search.upstream_runtime.adapt_search_server', return_value=adapter), \
                 patch('auralis_backend.search.upstream_runtime.normalize_song_result', side_effect=lambda _, item: dict(item)):
                results = ytmusic_song_search(adapter, 'Bury the Light', 16, first_page_only=True)
        self.assertEqual(results[1]['id'], wanted['id'])
        self.assertLessEqual(len(results), 32)
        self.assertEqual({c.kwargs['filter'] for c in upstream.search.call_args_list}, {'songs', 'videos'})
        self.assertEqual(deadlines[0], deadlines[1])

    def test_exhausted_song_budget_never_starts_video_request(self):
        from auralis_backend.search.upstream_runtime import ytmusic_song_search
        from auralis_backend.search.server_adapter import SearchServerAdapter
        from itertools import chain, repeat
        from unittest.mock import Mock
        upstream = Mock(search=Mock(return_value=[]))
        adapter = SearchServerAdapter(SimpleNamespace(ytmusic=upstream))
        with patch('auralis_backend.search.upstream_runtime.adapt_search_server', return_value=adapter), \
             patch('auralis_backend.search.upstream_runtime.time.monotonic', side_effect=chain([10], repeat(12.1))):
            with self.assertRaises(TimeoutError):
                ytmusic_song_search(adapter, 'unseen query', 16, first_page_only=True)
        self.assertEqual(upstream.search.call_count, 0)






    def test_preview_compares_both_typed_shelves_without_broad_refill(self):
        from auralis_backend.search.upstream_runtime import ytmusic_song_search
        from auralis_backend.search.server_adapter import SearchServerAdapter
        from unittest.mock import Mock
        upstream = Mock()
        upstream.search.return_value = [{'id': str(i), 'title': 'Fresh Query', 'views': 1000000} for i in range(5)]
        adapter = SearchServerAdapter(SimpleNamespace(ytmusic=upstream,
            search_upstream_executor=server.search_upstream_executor,
            search_upstream_admission=server.search_upstream_admission))
        with patch('auralis_backend.search.upstream_runtime.adapt_search_server', return_value=adapter), \
             patch('auralis_backend.search.upstream_runtime.normalize_song_result', side_effect=lambda _, item: dict(item)):
            result = ytmusic_song_search(adapter, 'fresh query', 16, first_page_only=True)
            self.assertEqual(len(result), 5)
            self.assertEqual(upstream.search.call_count, 2)
            ytmusic_song_search(adapter, 'fresh query', 16)
            self.assertEqual(upstream.search.call_count, 4)

    def test_preview_retains_empty_primary_fallback(self):
        from auralis_backend.search.upstream_runtime import ytmusic_song_search
        from auralis_backend.search.server_adapter import SearchServerAdapter
        from unittest.mock import Mock
        upstream = Mock()
        upstream.search.side_effect = lambda query, **kw: ([] if kw['filter'] == 'songs' else
            [{'id': 'source', 'title': 'Recovered', 'resultType': 'song'}])
        adapter = SearchServerAdapter(SimpleNamespace(ytmusic=upstream,
            search_upstream_executor=server.search_upstream_executor,
            search_upstream_admission=server.search_upstream_admission))
        with patch('auralis_backend.search.upstream_runtime.adapt_search_server', return_value=adapter), \
             patch('auralis_backend.search.upstream_runtime.normalize_song_result', side_effect=lambda _, item: item):
            result = ytmusic_song_search(adapter, 'fresh query', 16, first_page_only=True)
            self.assertEqual(result[0]['id'], 'source')
            self.assertEqual(upstream.search.call_count, 2)














    @pytest.mark.search_artwork
    def test_album_artwork_identity_prefers_provider_detail_id_across_aliases(self) -> None:
        search_album = {
            "id": "MPRE-shared-album",
            "provider_album_id": "MPRE-shared-album",
            "canonical_album_identity": "musicbrainz:release-group:rg-1",
            "musicbrainz_release_group_id": "rg-1",
            "title": "Shared Album",
            "artist": "Test Artist",
        }
        detail_album = {
            "id": "MPRE-shared-album",
            "title": "Shared Album",
            "artist": "Test Artist",
        }

        self.assertEqual(
            entity_artwork_token(search_album, entity_type="album"),
            entity_artwork_token(detail_album, entity_type="album"),
        )

    def test_artist_details_adapter_preserves_lightweight_contract(self) -> None:
        expected = {
            "id": "UC-Dio",
            "name": "Dio",
            "top_songs": [],
            "albums": [],
        }
        with patch.object(
            server,
            "_detail_build_artist_details_payload",
            return_value=expected,
        ) as builder:
            payload = adapt_domain_server(server).build_artist_details_payload(
                "UC-Dio",
                enrich_related=False,
                lightweight=False,
            )

        self.assertEqual(payload, expected)
        builder.assert_called_once_with(
            server,
            "UC-Dio",
            enrich_related=False,
            lightweight=False,
        )














    def test_partial_and_reordered_text_match_canonical_title(self) -> None:
        self.assertGreaterEqual(
            search_text_similarity("water smoke", "Smoke on the Water"),
            0.75,
        )
        self.assertGreaterEqual(
            search_text_similarity("bohemain rapsody", "Bohemian Rhapsody"),
            0.75,
        )




    def test_provider_track_keeps_credited_artist_identity(self) -> None:
        normalized = normalize_song_result(
            server,
            {
                "videoId": "000trooper0",
                "title": "The Trooper",
                "artists": [
                    {
                        "name": "Iron Maiden",
                        "id": "UC-IronMaiden",
                    }
                ],
                "album": {
                    "name": "Piece of Mind",
                    "id": "MPRE-piece-of-mind",
                },
            },
        )
        self.assertEqual(normalized.get("artist_id"), "UC-IronMaiden")
        self.assertEqual(
            (normalized.get("artist_entities") or [])[0].get("name"),
            "Iron Maiden",
        )















































class _MemoryTestServer:
    def __init__(self, db_path: str) -> None:
        self.RECOMMENDATION_STORE_DB_PATH = db_path
        self.recommendation_store_lock = Lock()

    def _normalize_text(self, value) -> str:
        return re.sub(r"\s+", " ", str(value or "").strip().lower())

    def _query_tokens(self, query: str):
        return [
            token
            for token in re.split(r"[^a-z0-9]+", self._normalize_text(query))
            if len(token) >= 3
        ]


class SuggestionRegressionTests(unittest.TestCase):
    def test_suggestions_promote_recent_playable_track_rows(self) -> None:
        class InlineExecutor:
            def submit(self, fn, *args, **kwargs):
                future = Future()
                try:
                    future.set_result(fn(*args, **kwargs))
                except Exception as exc:
                    future.set_exception(exc)
                return future

        class FakeSuggestionServer(_MemoryTestServer):
            class FakeYtMusic:
                def get_search_suggestions(self, query: str):
                    return ["creep radiohead", "creep remix"]

            def __init__(self, db_path: str) -> None:
                super().__init__(db_path)
                self.ytmusic = self.FakeYtMusic()
                self.search_executor = InlineExecutor()
                self.search_upstream_executor = InlineExecutor()
                self.recommendation_executor = self.search_executor

            def _assistant_safe_scope_id(self, value):
                return str(value or "guest")

            def _recommendation_trim_text(self, value):
                return str(value or "").strip()

            def _recommendation_unique_strings(self, values, limit=None):
                result = []
                for value in values or []:
                    text = str(value or "").strip()
                    if text and text not in result:
                        result.append(text)
                    if limit and len(result) >= limit:
                        break
                return result

        with tempfile.TemporaryDirectory() as tmp_dir:
            suggestion_server = FakeSuggestionServer(
                str(pathlib.Path(tmp_dir) / "suggestions.sqlite")
            )
            req = SimpleNamespace(
                query="creep",
                limit=5,
                user_scope_id="user-1",
                recent_queries=[],
                taste_queries=[],
                last_played_tracks=[
                    {
                        "id": "radiohead-creep",
                        "title": "Creep",
                        "artist": "Radiohead",
                        "thumbnail": "thumb",
                    }
                ],
                recent_tracks=[],
                recent_track_snapshots=[],
            )

            suggestions = semantic_search_suggestion_items(req, server=suggestion_server)

            self.assertTrue(suggestions)
            self.assertEqual(suggestions[0].get("suggestion_type"), "track_play")
            self.assertTrue(suggestions[0].get("direct_play"))
            self.assertEqual(suggestions[0].get("track", {}).get("id"), "radiohead-creep")

    @pytest.mark.search_latency
    def test_direct_play_suggestion_returns_without_upstream_wait(self) -> None:
        class FailingExecutor:
            def submit(self, *_args, **_kwargs):
                raise AssertionError("direct-play suggestion should return before upstream submit")

        class FastLocalSuggestionServer(_MemoryTestServer):
            def __init__(self, db_path: str) -> None:
                super().__init__(db_path)
                self.search_executor = FailingExecutor()
                self.search_upstream_executor = FailingExecutor()
                self.recommendation_executor = self.search_executor

            def _assistant_safe_scope_id(self, value):
                return str(value or "guest")

            def _recommendation_trim_text(self, value):
                return str(value or "").strip()

            def _recommendation_unique_strings(self, values, limit=None):
                result = []
                for value in values or []:
                    text = str(value or "").strip()
                    if text and text not in result:
                        result.append(text)
                    if limit and len(result) >= limit:
                        break
                return result

        with tempfile.TemporaryDirectory() as tmp_dir:
            suggestion_server = FastLocalSuggestionServer(
                str(pathlib.Path(tmp_dir) / "suggestions-fast.sqlite")
            )
            req = SimpleNamespace(
                query="creep",
                limit=5,
                user_scope_id="user-1",
                recent_queries=[],
                taste_queries=[],
                last_played_tracks=[
                    {
                        "id": "radiohead-creep",
                        "title": "Creep",
                        "artist": "Radiohead",
                        "thumbnail": "thumb",
                    }
                ],
                recent_tracks=[],
                recent_track_snapshots=[],
                top_track_snapshots=[],
            )

            started_at = time.perf_counter()
            suggestions = semantic_search_suggestion_items(req, server=suggestion_server)

            self.assertLess(time.perf_counter() - started_at, 0.05)
            self.assertEqual(suggestions[0].get("suggestion_type"), "track_play")
            self.assertEqual(suggestions[0].get("track", {}).get("id"), "radiohead-creep")


if __name__ == "__main__":
    unittest.main()
