from __future__ import annotations

import json
import pathlib
import re
import sys
import tempfile
import time
import unittest
from threading import Lock
from types import SimpleNamespace
from unittest.mock import Mock, patch

CURRENT_DIR = pathlib.Path(__file__).resolve().parent
if str(CURRENT_DIR) not in sys.path:
    sys.path.insert(0, str(CURRENT_DIR))

import server
from auralis_backend.domain.catalog import normalized_artist_payload
from auralis_backend.recommend.store_runtime import open_recommendation_store_connection
from auralis_backend.search.canonical import source_quality_score
from auralis_backend.search.catalog_pipeline import (
    catalog_import_coverage_report,
    load_catalog_acceptance_fixtures,
)
from auralis_backend.search.intelligence import (
    annotate_source_identity,
    backfill_canonical_catalog,
    catalog_entity_key,
    enrich_query_with_musicbrainz,
    load_catalog_artist_records,
    load_catalog_entity_memories,
    load_fuzzy_catalog_entity_memories,
    remember_catalog_entity,
    remember_search_resolution,
    remember_source_identity,
    remove_untrusted_catalog_query_aliases,
)
from auralis_backend.search.musicbrainz import (
    musicbrainz_artist_to_item,
    musicbrainz_recording_to_item,
    musicbrainz_release_group_to_item,
    search_musicbrainz_recording_items,
)
from auralis_backend.search.runtime import search_canonical_album_for_track
from auralis_backend.search.server_adapter import SearchServerAdapter
from auralis_backend.search.service import SearchService
from auralis_backend.storage import artist_artwork as artist_artwork_module
from auralis_backend.storage.artist_artwork import (
    attach_cached_entity_artwork,
    entity_artwork_identity,
    entity_artwork_token,
    read_entity_artwork,
)


class _CatalogCoverageServer:
    def __init__(self, db_path: str) -> None:
        self.RECOMMENDATION_STORE_DB_PATH = db_path
        self.recommendation_store_lock = Lock()

    def _normalize_text(self, value) -> str:
        return re.sub(r"\s+", " ", str(value or "").strip().lower())


class CatalogAcceptanceTests(unittest.TestCase):
    def test_default_acceptance_fixtures_are_bounded_and_unique(self) -> None:
        fixtures = load_catalog_acceptance_fixtures()

        self.assertGreaterEqual(len(fixtures), 75)
        self.assertLessEqual(len(fixtures), 100)
        queries = [fixture["query"].strip().lower() for fixture in fixtures]
        self.assertEqual(len(queries), len(set(queries)))
        self.assertTrue(all(fixture["expected_title"] for fixture in fixtures))

    def test_catalog_match_without_playback_proof_is_not_production_ready(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            server = _CatalogCoverageServer(str(pathlib.Path(tmp_dir) / "coverage.sqlite"))
            stored = remember_catalog_entity(
                server,
                user_scope_id="catalog",
                query="bring me to life",
                entity_type="track",
                item={
                    "id": "evanescence_bring_me_to_life",
                    "title": "Bring Me To Life",
                    "artist": "Evanescence",
                    "channel": "Evanescence",
                    "source": "fixture",
                },
                confidence=0.98,
                event_weight=2.0,
                event_type="fixture_seed",
            )
            self.assertTrue(stored)

            report = catalog_import_coverage_report(
                server,
                fixtures=[
                    {
                        "query": "bring me to life",
                        "expected_title": "Bring Me To Life",
                        "expected_artist": "Evanescence",
                    }
                ],
            )

            self.assertEqual(1, report["fixture_total"])
            self.assertEqual(1, report["fixture_passed"])
            self.assertEqual(1.0, report["fixture_pass_rate"])
            self.assertEqual(0.0, report["track_playable_source_ratio"])
            self.assertFalse(report["production_usable"])

    def test_catalog_coverage_report_classifies_missing_fixture_memory(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            server = _CatalogCoverageServer(str(pathlib.Path(tmp_dir) / "coverage.sqlite"))

            report = catalog_import_coverage_report(
                server,
                fixtures=[
                    {
                        "query": "november rain",
                        "expected_title": "November Rain",
                        "expected_artist": "Guns N' Roses",
                    }
                ],
            )

            self.assertEqual(1, report["fixture_total"])
            self.assertEqual(0, report["fixture_passed"])
            self.assertEqual({"missing_resolution": 1}, report["fixture_failure_summary"])
            self.assertEqual(["november rain"], report["fixture_backfill_queries"])
            self.assertEqual("missing_resolution", report["fixture_results"][0]["failure_reason"])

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


class CatalogIdentityTests(unittest.TestCase):
    def test_short_alias_lookup_is_not_starved_by_internal_substrings(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            memory_server = _MemoryTestServer(
                str(pathlib.Path(temp_dir) / "short-alias.sqlite")
            )
            connection = open_recommendation_store_connection(memory_server)
            now = time.time()
            for index in range(1250):
                entity_key = f"provider:artist:radio-studio-{index}"
                connection.execute(
                    """
                    INSERT OR REPLACE INTO catalog_entities(
                        entity_type, entity_key, display_title, display_artist,
                        display_album, confidence, popularity,
                        learned_popularity, payload_json, updated_at
                    ) VALUES('artist', ?, '', ?, '', 1, 1, 1, ?, ?)
                    """,
                    [
                        entity_key,
                        f"Radio Studio {index}",
                        json.dumps(
                            {
                                "id": f"UC-Radio-Studio-{index}",
                                "name": f"Radio Studio {index}",
                            }
                        ),
                        now,
                    ],
                )
                connection.execute(
                    """
                    INSERT OR REPLACE INTO catalog_entity_aliases(
                        alias_key, entity_type, entity_key, score,
                        confidence, source, updated_at
                    ) VALUES(?, 'artist', ?, 100, 1, 'fixture', ?)
                    """,
                    [f"radio studio {index}", entity_key, now],
                )

            fixtures = [
                (
                    "artist",
                    "provider:artist:dio",
                    "",
                    "Dio",
                    {"id": "UC-Dio", "name": "Dio"},
                ),
                (
                    "track",
                    "provider:track:holy-diver",
                    "Holy Diver",
                    "Dio",
                    {
                        "id": "holy-diver",
                        "title": "Holy Diver",
                        "channel": "Dio",
                        "playback": {
                            "provider": "youtube",
                            "source_id": "holy-diver",
                        },
                    },
                ),
                (
                    "track",
                    "provider:track:dio-tameer",
                    "Dio",
                    "Tameer Hassan",
                    {
                        "id": "dio-tameer",
                        "title": "Dio",
                        "channel": "Tameer Hassan",
                    },
                ),
            ]
            for entity_type, entity_key, title, artist, payload in fixtures:
                connection.execute(
                    """
                    INSERT OR REPLACE INTO catalog_entities(
                        entity_type, entity_key, display_title, display_artist,
                        display_album, confidence, popularity,
                        learned_popularity, payload_json, updated_at
                    ) VALUES(?, ?, ?, ?, '', 1, 1, 1, ?, ?)
                    """,
                    [
                        entity_type,
                        entity_key,
                        title,
                        artist,
                        json.dumps(payload),
                        now,
                    ],
                )
                connection.execute(
                    """
                    INSERT OR REPLACE INTO catalog_entity_aliases(
                        alias_key, entity_type, entity_key, score,
                        confidence, source, updated_at
                    ) VALUES('dio', ?, ?, 1, 1, 'fixture', ?)
                    """,
                    [entity_type, entity_key, now],
                )
            connection.commit()
            connection.close()

            memories = load_fuzzy_catalog_entity_memories(
                memory_server,
                query="dio",
                limit=12,
                scan_limit=1200,
            )

        identities = {
            (memory.get("entity_type"), memory.get("entity_key"))
            for memory in memories
        }
        self.assertIn(("artist", "provider:artist:dio"), identities)
        self.assertIn(("track", "provider:track:holy-diver"), identities)
        self.assertIn(("track", "provider:track:dio-tameer"), identities)
        self.assertFalse(
            any("radio-studio" in str(entity_key) for _, entity_key in identities)
        )

    def test_fuzzy_catalog_lookup_filters_by_query_before_popularity_limit(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            memory_server = _MemoryTestServer(
                str(pathlib.Path(temp_dir) / "catalog.sqlite")
            )
            connection = open_recommendation_store_connection(memory_server)
            now = time.time()
            for index in range(1225):
                entity_key = f"provider:artist:unrelated-{index}"
                connection.execute(
                    """
                    INSERT OR REPLACE INTO catalog_entities(
                        entity_type, entity_key, display_title, display_artist,
                        display_album, confidence, popularity,
                        learned_popularity, payload_json, updated_at
                    ) VALUES('artist', ?, '', ?, '', 1, 1, 1, ?, ?)
                    """,
                    [
                        entity_key,
                        f"Popular Unrelated {index}",
                        json.dumps(
                            {
                                "id": f"UC-Unrelated-{index}",
                                "name": f"Popular Unrelated {index}",
                            }
                        ),
                        now,
                    ],
                )
                connection.execute(
                    """
                    INSERT OR REPLACE INTO catalog_entity_aliases(
                        alias_key, entity_type, entity_key, score,
                        confidence, source, updated_at
                    ) VALUES(?, 'artist', ?, 100, 1, 'test', ?)
                    """,
                    [f"popular unrelated {index}", entity_key, now],
                )
            target_key = "provider:artist:eric-clapton"
            connection.execute(
                """
                INSERT OR REPLACE INTO catalog_entities(
                    entity_type, entity_key, display_title, display_artist,
                    display_album, confidence, popularity,
                    learned_popularity, payload_json, updated_at
                ) VALUES('artist', ?, '', 'Eric Clapton', '', 0.8, 0, 0, ?, ?)
                """,
                [
                    target_key,
                    json.dumps({"id": "UC-EricClapton", "name": "Eric Clapton"}),
                    now,
                ],
            )
            connection.execute(
                """
                INSERT OR REPLACE INTO catalog_entity_aliases(
                    alias_key, entity_type, entity_key, score,
                    confidence, source, updated_at
                ) VALUES('eric clapton', 'artist', ?, 0.1, 0.8, 'test', ?)
                """,
                [target_key, now],
            )
            connection.commit()
            connection.close()

            memories = load_fuzzy_catalog_entity_memories(
                memory_server,
                query="Eric Clapton",
                entity_type="artist",
                limit=8,
                scan_limit=1200,
            )

        self.assertEqual(len(memories), 1)
        self.assertEqual(
            (memories[0].get("payload") or {}).get("id"),
            "UC-EricClapton",
        )

    def test_artist_normalization_preserves_explicit_provider_identity(self) -> None:
        artist = normalized_artist_payload(
            {
                "id": "musicbrainz:artist:mbid-queensryche",
                "provider_artist_id": "UC-Queensryche",
                "musicbrainz_artist_id": "mbid-queensryche",
                "name": "Queensr�che",
                "artist_aliases": ["Queensryche"],
            }
        )

        self.assertEqual(artist.get("id"), "UC-Queensryche")
        self.assertEqual(
            artist.get("provider_artist_id"),
            "UC-Queensryche",
        )
        self.assertEqual(
            artist.get("canonical_artist_id"),
            "musicbrainz:artist:mbid-queensryche",
        )
        self.assertIn("queensryche", artist.get("artist_aliases") or [])

    def test_transient_entity_object_read_failure_does_not_invalidate(self) -> None:
        token = "a" * 32
        cache = SimpleNamespace(
            read=Mock(return_value=None),
            object_missing=Mock(return_value=False),
        )
        listener = Mock()
        with (
            patch.object(
                artist_artwork_module,
                "get_entity_artwork_cache",
                return_value=cache,
            ),
            patch.object(
                artist_artwork_module,
                "_ENTITY_RECORDS",
                {token: (object(), {"artwork_cache_token": token})},
            ),
            patch.object(
                artist_artwork_module,
                "_ENTITY_INVALIDATION_LISTENERS",
                [listener],
            ),
        ):
            self.assertIsNone(read_entity_artwork(object(), token))

        listener.assert_not_called()

    def test_unverified_entity_proxy_is_not_reused_without_persisted_state(
        self,
    ) -> None:
        album = {
            "id": "MPRE-unverified-token",
            "title": "Unverified Token",
            "artist": "Test Artist",
        }
        token = entity_artwork_token(album, entity_type="album")

        attached = attach_cached_entity_artwork(
            object(),
            {
                **album,
                "thumbnail": f"/entity_artwork/{token}",
                "artwork_cache_token": token,
            },
            entity_type="album",
        )

        self.assertFalse(attached.get("thumbnail"))

    def test_persisted_entity_state_fails_closed_when_object_cache_is_disabled(
        self,
    ) -> None:
        album = {
            "id": "MPRE-cache-disabled",
            "title": "Cache Disabled",
            "artist": "Test Artist",
        }
        identity = entity_artwork_identity(album, entity_type="album")
        token = entity_artwork_token(album, entity_type="album")
        with patch(
            "auralis_backend.storage.artist_artwork.get_entity_artwork_cache",
            return_value=None,
        ):
            attached = attach_cached_entity_artwork(
                object(),
                {
                    **album,
                    "artwork_cache_identity": identity,
                    "artwork_cache_token": token,
                    "artwork_cache_status": "cached",
                    "thumbnail": f"/entity_artwork/{token}",
                },
                entity_type="album",
            )

        self.assertFalse(attached.get("thumbnail"))

    def test_musicbrainz_recording_maps_to_verified_catalog_item(self) -> None:
        item = musicbrainz_recording_to_item(
            {
                "id": "mb-rec-evanescence",
                "title": "Bring Me to Life",
                "score": "100",
                "artist-credit": [
                    {"name": "Evanescence", "artist": {"id": "mb-artist-evanescence"}}
                ],
                "releases": [
                    {
                        "id": "mb-release-fallen",
                        "title": "Fallen",
                        "date": "2003-03-04",
                        "country": "US",
                        "release-group": {"id": "mb-rg-fallen"},
                    }
                ],
            },
            query="bring me life",
        )

        self.assertEqual(item.get("source_provider"), "musicbrainz")
        self.assertEqual(item.get("source_authority"), "verified_catalog")
        self.assertEqual(item.get("musicbrainz_recording_id"), "mb-rec-evanescence")
        self.assertEqual(item.get("album"), "Fallen")
        self.assertIn("Evanescence Bring Me to Life", item.get("aliases") or [])

    def test_recording_prefers_original_album_over_single_and_compilation(self) -> None:
        item = musicbrainz_recording_to_item(
            {
                "id": "mb-rec-in-bloom",
                "title": "In Bloom",
                "score": "100",
                "artist-credit": [
                    {"name": "Nirvana", "artist": {"id": "mb-artist-nirvana"}}
                ],
                "releases": [
                    {
                        "id": "mb-release-compilation",
                        "title": "Greatest Hits",
                        "date": "2002-10-29",
                        "status": "Official",
                        "release-group": {
                            "id": "mb-rg-compilation",
                            "primary-type": "Album",
                            "secondary-types": ["Compilation"],
                        },
                    },
                    {
                        "id": "mb-release-single",
                        "title": "In Bloom",
                        "date": "1992-11-30",
                        "status": "Official",
                        "release-group": {
                            "id": "mb-rg-single",
                            "primary-type": "Single",
                        },
                    },
                    {
                        "id": "mb-release-nevermind",
                        "title": "Nevermind",
                        "date": "1991-09-24",
                        "status": "Official",
                        "release-group": {
                            "id": "mb-rg-nevermind",
                            "primary-type": "Album",
                        },
                    },
                ],
            },
            query="In Bloom",
        )

        self.assertEqual(item.get("album"), "Nevermind")
        self.assertEqual(
            item.get("musicbrainz_release_group_id"),
            "mb-rg-nevermind",
        )
        self.assertEqual(
            len(item.get("musicbrainz_release_candidates") or []),
            3,
        )

    def test_recording_lookup_constrains_title_artist_and_release_kind(self) -> None:
        class RecordingClient:
            def __init__(self) -> None:
                self.query = ""
                self.limit = 0

            def search_recordings(self, query, *, limit):
                self.query = query
                self.limit = limit
                return []

        client = RecordingClient()
        results = search_musicbrainz_recording_items(
            "The Trooper",
            artist="Iron Maiden",
            official_non_live=True,
            raise_errors=True,
            client=client,
            limit=25,
        )

        self.assertEqual(results, [])
        self.assertEqual(client.limit, 25)
        self.assertIn('recording:"The Trooper"', client.query)
        self.assertIn('artistname:"Iron Maiden"', client.query)
        self.assertIn("status:official", client.query)
        self.assertIn("-secondarytype:live", client.query)
        self.assertIn("video:false", client.query)

    def test_recording_lookup_can_report_provider_failure(self) -> None:
        class FailingRecordingClient:
            def search_recordings(self, _query, *, limit):
                del limit
                raise TimeoutError("musicbrainz timed out")

        with self.assertRaises(TimeoutError):
            search_musicbrainz_recording_items(
                "In Bloom",
                artist="Nirvana",
                raise_errors=True,
                client=FailingRecordingClient(),
            )

    def test_musicbrainz_artist_and_release_group_map_to_verified_catalog_items(self) -> None:
        artist = musicbrainz_artist_to_item(
            {
                "id": "mb-artist-prince",
                "name": "Prince",
                "score": "100",
                "country": "US",
            },
            query="purple rain",
        )
        album = musicbrainz_release_group_to_item(
            {
                "id": "mb-rg-purple-rain",
                "title": "Purple Rain",
                "score": "100",
                "first-release-date": "1984-06-25",
                "artist-credit": [
                    {"name": "Prince and The Revolution", "artist": {"id": "mb-artist-prince"}}
                ],
            },
            query="purple rain",
        )

        self.assertEqual(artist.get("source_authority"), "verified_catalog")
        self.assertEqual(artist.get("musicbrainz_artist_id"), "mb-artist-prince")
        self.assertEqual(album.get("musicbrainz_release_group_id"), "mb-rg-purple-rain")
        self.assertEqual(album.get("release_year"), "1984")

    def test_musicbrainz_enrichment_imports_alias_memory(self) -> None:
        class FakeMusicBrainzClient:
            def search_recordings(self, query: str, *, limit: int = 5):
                return [
                    {
                        "id": "mb-rec-november-rain",
                        "title": "November Rain",
                        "score": "100",
                        "artist-credit": [
                            {
                                "name": "Guns N' Roses",
                                "artist": {"id": "mb-artist-gnr"},
                            }
                        ],
                        "releases": [
                            {
                                "id": "mb-release-uyi",
                                "title": "Use Your Illusion I",
                                "date": "1991-09-17",
                                "release-group": {"id": "mb-rg-uyi"},
                            }
                        ],
                    }
                ]

            def search_artists(self, query: str, *, limit: int = 5):
                return [
                    {
                        "id": "mb-artist-gnr",
                        "name": "Guns N' Roses",
                        "score": "100",
                    }
                ]

            def search_release_groups(self, query: str, *, limit: int = 5):
                return [
                    {
                        "id": "mb-rg-uyi",
                        "title": "Use Your Illusion I",
                        "score": "100",
                        "first-release-date": "1991-09-17",
                        "artist-credit": [
                            {
                                "name": "Guns N' Roses",
                                "artist": {"id": "mb-artist-gnr"},
                            }
                        ],
                    }
                ]

        with tempfile.TemporaryDirectory() as tmp_dir:
            memory_server = _MemoryTestServer(str(pathlib.Path(tmp_dir) / "musicbrainz.sqlite"))

            result = enrich_query_with_musicbrainz(
                memory_server,
                user_scope_id="user-1",
                query="gnr november rain",
                client=FakeMusicBrainzClient(),
            )
            memories = load_catalog_entity_memories(
                memory_server,
                query="guns roses november rain",
                entity_type="track",
            )

            self.assertEqual(result.get("imported_tracks"), 1)
            self.assertEqual(result.get("imported_artists"), 1)
            self.assertEqual(result.get("imported_albums"), 1)
            self.assertTrue(memories)
            self.assertEqual(memories[0].get("artist_key"), "guns n roses")
            self.assertTrue(
                load_catalog_entity_memories(
                    memory_server,
                    query="guns n roses",
                    entity_type="artist",
                )
            )
            self.assertEqual(
                load_catalog_artist_records(
                    memory_server,
                    artist_names=["Guns N' Roses"],
                )["guns n roses"].get("musicbrainz_artist_id"),
                "mb-artist-gnr",
            )
            self.assertTrue(
                load_catalog_entity_memories(
                    memory_server,
                    query="use your illusion i",
                    entity_type="album",
                )
            )

    def test_bare_official_label_is_not_source_authority(self) -> None:
        score = source_quality_score(
            SearchService(server)._search_server(),
            {
                "id": "self-labeled",
                "title": "Exciting. official video",
                "channel": "Anh Loc official",
            },
        )

        self.assertLess(score, 0.0)

    def test_provider_official_video_type_beats_user_upload(self) -> None:
        search_server = SearchService(server)._search_server()
        official_score = source_quality_score(
            search_server,
            {
                "id": "official",
                "title": "Bohemian Rhapsody",
                "channel": "Queen",
                "video_type": "MUSIC_VIDEO_TYPE_OMV",
            },
        )
        upload_score = source_quality_score(
            search_server,
            {
                "id": "upload",
                "title": "Bohemian Rhapsody",
                "channel": "Cover Channel",
                "video_type": "MUSIC_VIDEO_TYPE_UGC",
            },
        )
        self.assertGreater(official_score, upload_score)

    def test_source_identity_cache_annotates_topic_channel_authority(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            memory_server = _MemoryTestServer(str(pathlib.Path(tmp_dir) / "source.sqlite"))
            item = {
                "id": "topic-track",
                "playback": {"provider": "youtube", "source_id": "00000000001"},
                "source_provider": "youtube",
                "title": "Purple Rain",
                "channel": "Prince & The Revolution - Topic",
                "channel_id": "UC-topic-prince",
            }

            self.assertTrue(remember_source_identity(memory_server, item))
            annotated = annotate_source_identity(
                memory_server,
                {
                    "id": "candidate",
                    "title": "Purple Rain",
                    "channel": "Prince & The Revolution - Topic",
                    "channel_id": "UC-topic-prince",
                },
            )

            self.assertEqual(annotated.get("source_identity_authority"), "topic")
            self.assertEqual(annotated.get("source_authority"), "official")
            self.assertGreaterEqual(
                source_quality_score(SearchServerAdapter(memory_server), annotated),
                1.0,
            )

    def test_broad_search_hydration_cannot_poison_exact_query_alias(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            memory_server = _MemoryTestServer(
                str(pathlib.Path(tmp_dir) / "catalog-alias-repair.sqlite")
            )
            wrong_track = {
                "id": "queen-catalog-track",
                "title": "Another One Bites the Dust",
                "channel": "Queen",
            }
            exact_track = {
                "id": "iron-maiden-trooper",
                "title": "The Trooper",
                "channel": "Iron Maiden",
            }
            self.assertTrue(
                remember_catalog_entity(
                    memory_server,
                    user_scope_id="global",
                    query="The Trooper",
                    entity_type="track",
                    item=wrong_track,
                    confidence=0.84,
                    event_weight=0.0,
                    event_type="search_catalog_hydration",
                    source="canonical_search_result",
                )
            )
            self.assertTrue(
                remember_catalog_entity(
                    memory_server,
                    user_scope_id="global",
                    query="The Trooper",
                    entity_type="track",
                    item=exact_track,
                    confidence=0.84,
                    event_weight=0.0,
                    event_type="search_catalog_hydration",
                    source="canonical_search_result",
                )
            )

            removed = remove_untrusted_catalog_query_aliases(
                memory_server,
                query="The Trooper",
            )
            memories = load_catalog_entity_memories(
                memory_server,
                query="The Trooper",
                entity_type="track",
                limit=8,
            )

            self.assertEqual(removed, 1)
            self.assertEqual(
                [memory.get("payload", {}).get("id") for memory in memories],
                ["iron-maiden-trooper"],
            )

    def test_catalog_hydration_learns_intrinsic_aliases_only(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            memory_server = _MemoryTestServer(
                str(pathlib.Path(tmp_dir) / "catalog-intrinsic-alias.sqlite")
            )
            track = {
                "id": "queen-catalog-track",
                "title": "Another One Bites the Dust",
                "channel": "Queen",
            }
            self.assertTrue(
                remember_catalog_entity(
                    memory_server,
                    user_scope_id="global",
                    query="The Trooper",
                    entity_type="track",
                    item=track,
                    confidence=0.84,
                    event_weight=0.0,
                    event_type="search_catalog_hydration",
                    source="canonical_search_result",
                    learn_query_alias=False,
                )
            )

            self.assertEqual(
                load_catalog_entity_memories(
                    memory_server,
                    query="The Trooper",
                    entity_type="track",
                ),
                [],
            )
            intrinsic = load_catalog_entity_memories(
                memory_server,
                query="Another One Bites the Dust",
                entity_type="track",
            )
            self.assertEqual(
                [memory.get("payload", {}).get("id") for memory in intrinsic],
                ["queen-catalog-track"],
            )

    def test_search_resolution_writes_catalog_entity_and_source_link(self) -> None:
        canonical_track = {
            "id": "evanescence",
            "title": "Bring Me To Life",
            "channel": "EvanescenceVEVO",
            "channel_id": "UC-vevo-evanescence",
        }
        with tempfile.TemporaryDirectory() as tmp_dir:
            memory_server = _MemoryTestServer(str(pathlib.Path(tmp_dir) / "catalog-resolution.sqlite"))

            self.assertTrue(
                remember_search_resolution(
                    memory_server,
                    user_scope_id="catalog-resolution-user",
                    query="bring me life evanescence",
                    entity_type="track",
                    item=canonical_track,
                    confidence=0.96,
                    event_weight=3.0,
                    event_type="play_start",
                    source="unit_test_catalog_resolution",
                )
            )
            memories = load_catalog_entity_memories(
                memory_server,
                query="evanescence bring me life",
                entity_type="track",
            )

            self.assertTrue(memories)
            self.assertEqual(
                memories[0].get("entity_key"),
                catalog_entity_key("track", canonical_track, query="bring me life evanescence"),
            )

    def test_canonical_backfill_promotes_older_search_interaction_events(self) -> None:
        canonical_track = {
            "id": "november-rain-topic",
            "title": "November Rain",
            "channel": "Guns N' Roses - Topic",
            "channel_id": "UC-topic-gnr",
        }
        with tempfile.TemporaryDirectory() as tmp_dir:
            memory_server = _MemoryTestServer(str(pathlib.Path(tmp_dir) / "backfill-events.sqlite"))
            connection = open_recommendation_store_connection(memory_server)
            try:
                connection.execute(
                    """
                    INSERT INTO recommendation_search_events(
                        id, user_scope_id, query, result_count, source,
                        metadata_json, occurred_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    [
                        "event-1",
                        "user-1",
                        "gnr november rain",
                        5,
                        "play_start",
                        json.dumps(
                            {
                                "selected_entity_type": "track",
                                "selected_item": canonical_track,
                                "event_type": "play_start",
                                "confidence": 0.96,
                            },
                            ensure_ascii=False,
                        ),
                        time.time(),
                    ],
                )
                connection.commit()
            finally:
                connection.close()

            result = backfill_canonical_catalog(memory_server)
            memories = load_catalog_entity_memories(
                memory_server,
                query="guns roses november rain",
                entity_type="track",
            )

            self.assertEqual(result.get("processed_search_events"), 1)
            self.assertTrue(memories)
            self.assertEqual(memories[0].get("artist_key"), "guns n roses")

    def test_canonical_backfill_replays_trusted_canonical_rows_into_alias_registry(self) -> None:
        canonical_track = {
            "id": "evanescence-topic",
            "playback": {"provider": "youtube", "source_id": "00000000001"},
            "title": "Bring Me To Life",
            "channel": "Evanescence - Topic",
            "channel_id": "UC-topic-evanescence",
        }
        with tempfile.TemporaryDirectory() as tmp_dir:
            memory_server = _MemoryTestServer(str(pathlib.Path(tmp_dir) / "backfill-canonical.sqlite"))
            connection = open_recommendation_store_connection(memory_server)
            try:
                connection.execute(
                    """
                    INSERT INTO search_canonical_entities(
                        entity_type, entity_key, title_key, artist_key, album_key,
                        source_authority, source_quality, popularity,
                        click_count, play_count, skip_count, payload_json,
                        official_source_provider, official_source_key,
                        official_source_authority, official_confidence,
                        learned_popularity, updated_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    [
                        "track",
                        "bring me to life|evanescence",
                        "bring me to life",
                        "evanescence",
                        "fallen",
                        "official",
                        1.2,
                        0.8,
                        2,
                        1,
                        0,
                        json.dumps(canonical_track, ensure_ascii=False),
                        "youtube",
                        "UC-topic-evanescence",
                        "topic",
                        0.92,
                        0.28,
                        time.time(),
                    ],
                )
                connection.commit()
            finally:
                connection.close()

            result = backfill_canonical_catalog(memory_server)
            memories = load_catalog_entity_memories(
                memory_server,
                query="evanescence bring me life",
                entity_type="track",
            )

            self.assertEqual(result.get("processed_canonical_entities"), 1)
            self.assertTrue(memories)
            self.assertEqual(memories[0].get("artist_key"), "evanescence")


    @patch("auralis_backend.search.runtime.search_albums_direct")
    def test_canonical_album_rejects_same_title_from_wrong_artist(
        self,
        mock_search_albums,
    ) -> None:
        mock_search_albums.return_value = [
            {"id": "wrong", "title": "Greatest Hits", "artist": "Other Artist"},
            {"id": "right", "title": "Greatest Hits", "artist": "Primary Artist"},
        ]

        album = search_canonical_album_for_track(
            {
                "id": "track_1",
                "title": "The Song",
                "channel": "Primary Artist",
                "album": "Greatest Hits",
            },
            server=server,
        )

        self.assertEqual((album or {}).get("id"), "right")


if __name__ == "__main__":
    unittest.main()
