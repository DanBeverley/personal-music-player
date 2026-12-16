import json
import pathlib
import re
import sys
import tempfile
import unittest
from concurrent.futures import Future
from threading import Lock
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

CURRENT_DIR = pathlib.Path(__file__).resolve().parent
if str(CURRENT_DIR) not in sys.path:
    sys.path.insert(0, str(CURRENT_DIR))

from auralis_backend.details.detail_runtime import _artist_works, build_artist_details_payload
from auralis_backend.details.server_adapter import DetailServerAdapter
from auralis_backend.domain.catalog import normalized_artist_payload
from auralis_backend.recommend.store_runtime import open_recommendation_store_connection
from auralis_backend.search.catalog_pipeline import catalog_album_is_detail_ready
from auralis_backend.search.intelligence import load_catalog_artist_records, remember_catalog_entity
from auralis_backend.storage import artist_artwork as artist_artwork_module
from auralis_backend.storage.artist_artwork import (
    artist_artwork_path,
    artist_artwork_token,
    attach_cached_artist_artwork,
    attach_cached_entity_artwork,
    entity_artwork_identity,
    entity_artwork_token,
    schedule_artist_artwork_cache,
    schedule_entity_artwork_cache,
)


class _FakeYTMusic:
    def get_artist(self, _artist_id):
        return {
            "name": "Primary Artist",
            "songs": {"results": [{"videoId": "song_1"}]},
            "albums": {"results": [{"browseId": "album_1"}]},
            "related": {"results": [{"browseId": "related_1", "name": "Related"}]},
        }


class _PartialFailureServer:
    DETAIL_RESULT_CACHE_TTL_SECONDS = 60
    detail_result_cache = {}
    detail_result_cache_lock = None
    ytmusic = _FakeYTMusic()

    def _recommendation_trim_text(self, value):
        return str(value or "").strip()

    def _cache_lookup(self, *_args):
        return None

    def _cache_store(self, *_args):
        return None

    def _normalize_artist_song_entries(self, *_args, **_kwargs):
        raise RuntimeError("songs unavailable")

    def _normalize_artist_album_entries(self, *_args, **_kwargs):
        raise RuntimeError("albums unavailable")

    def normalize_artist_results(self, results):
        return [{"id": "related_1", "name": "Related"}] if results else []

    def _rank_artist_detail_related_artists(self, *_args, **_kwargs):
        raise RuntimeError("related ranking unavailable")

    def _summarize_artist_description(self, description):
        return description

    def _normalize_artist_stats(self, _artist):
        raise RuntimeError("stats unavailable")

    def extract_thumbnail(self, _payload):
        raise RuntimeError("thumbnail unavailable")


class DetailReliabilityTests(unittest.TestCase):
    def test_song_count_requires_an_exact_preview_source(self):
        server = DetailServerAdapter(_PartialFailureServer())
        server.ytmusic = Mock()
        server.ytmusic.get_song.side_effect = [
            {"videoDetails": {"videoId": "exact", "viewCount": "42"}},
            {"videoDetails": {"videoId": "alternate", "viewCount": "99"}},
        ]
        result = _artist_works(server, {
            "id": "artist", "name": "Artist",
            "top_songs": [{"videoId": "exact"}, {"videoId": "unmatched"}],
        }, "song_counts", "exact,unmatched,unrelated")
        self.assertEqual(result["items"], [{"id": "exact", "views": 42}])
        self.assertEqual([call.args[0] for call in server.ytmusic.get_song.call_args_list],
                         ["exact", "unmatched"])

    def test_optional_sections_and_deferred_write_leave_artist_playable(self):
        server = _PartialFailureServer()
        server.ytmusic = Mock()
        server.ytmusic.get_artist.return_value = {
            "name": "Primary",
            "songs": {"results": [{"videoId": "song"}]},
            "singles": {"results": [{"browseId": "single"}]},
            "playlists": {"results": [{"playlistId": "PLone", "title": "Feature"}]},
        }
        server._normalize_artist_song_entries = lambda rows, **_: [
            {"id": row["videoId"]} for row in rows
        ]
        defer = Mock()
        with patch("auralis_backend.details.detail_runtime._persist_artist_details") as persist:
            result = build_artist_details_payload(
                server, "UCprimary", lightweight=True, defer_persist=defer)
            persist.assert_not_called()
        defer.assert_called_once()
        self.assertEqual(result["top_songs"], [{"id": "song"}])
        self.assertEqual(result["singles"], [])
        self.assertEqual(result["featuring"], [])

    def test_overview_preserves_the_primary_credit_on_guest_appearances(self):
        server = _PartialFailureServer()
        server.ytmusic = Mock()
        server.ytmusic.get_artist.return_value = {
            "name": "Guest",
            "songs": {"results": [{
                "videoId": "song",
                "album": {"id": "MPRErelease", "name": "Shared release"},
                "artists": [{"id": "UCmain", "name": "Lead"}, {"id": "UCguest", "name": "Guest"}],
            }]},
        }
        server._normalize_artist_album_entries = Mock(side_effect=lambda rows, **_: rows)
        with patch("auralis_backend.details.detail_runtime._persist_artist_details"):
            result = build_artist_details_payload(server, "UCguest", lightweight=True)
        server._normalize_artist_album_entries.assert_called_with(
            [{"id": "MPRErelease", "name": "Shared release", "artist": "Lead"}],
            fallback_artist="",
        )
        self.assertEqual(result["appears_on"][0]["artist"], "Lead")

    def test_creator_header_falls_back_to_the_channel_parser(self):
        server = _PartialFailureServer()
        server.ytmusic = Mock()
        server.ytmusic.get_artist.side_effect = KeyError("musicImmersiveHeaderRenderer")
        server.ytmusic.get_user.return_value = {
            "name": "Creator",
            "videos": {"browseId": "UCcreator", "results": [{"videoId": "upload"}]},
            "playlists": {"results": [{"playlistId": "PLcreator", "title": "Playlist"}]},
        }
        server.ytmusic.get_playlist.return_value = {"tracks": [{"videoId": "curated"}]}
        server.extract_thumbnail = lambda _: None
        server._normalize_artist_song_entries = lambda rows, *, fallback_artist: [
            {"id": row["videoId"]} for row in rows
        ]
        with patch("auralis_backend.details.detail_runtime._persist_artist_details"):
            result = build_artist_details_payload(server, "UCcreator", lightweight=True)
            featured = build_artist_details_payload(
                server, "UCcreator", lightweight=True, section="featuring", collection_id="PLcreator")
            legacy = build_artist_details_payload(server, "UCcreator")
        self.assertEqual(result["name"], "Creator")
        self.assertEqual(result["top_songs"], [{"id": "upload"}])
        self.assertNotIn("songs", result["work_sections"])
        self.assertEqual(featured["items"], [{"id": "curated"}])
        self.assertEqual(legacy["name"], "Creator")
        self.assertTrue(all(call.args == ("UCcreator",) for call in server.ytmusic.get_user.call_args_list))

    def test_unrelated_provider_key_error_is_not_treated_as_creator_header(self):
        server = _PartialFailureServer()
        server.ytmusic = Mock()
        server.ytmusic.get_artist.side_effect = KeyError("unexpected")
        with self.assertRaisesRegex(KeyError, "unexpected"):
            build_artist_details_payload(server, "UCartist")
        server.ytmusic.get_user.assert_not_called()

    def test_artist_details_preserve_partial_payload_when_optional_sections_fail(self) -> None:
        payload = build_artist_details_payload(
            _PartialFailureServer(),
            "artist_1",
        )

        self.assertEqual(payload.get("status"), "success")
        self.assertEqual(payload.get("name"), "Primary Artist")
        self.assertEqual(payload.get("top_songs"), [])
        self.assertEqual(payload.get("albums"), [])
        self.assertEqual(payload.get("related_artists")[0].get("id"), "related_1")
        self.assertEqual(payload.get("stats"), {})
        self.assertIsNone(payload.get("thumbnail"))

    def test_web_overview_defers_full_discography_and_keeps_exact_song_credits(self):
        server = _PartialFailureServer()
        server.ytmusic = Mock()
        server.ytmusic.get_artist.return_value = {
            "name": "Credited Person",
            "albums": {"browseId": "UCperson", "params": "albums", "results": []},
            "singles": {"results": [{"browseId": "MPREsingle", "title": "Single"}]},
        }
        server.ytmusic.get_artist_albums.return_value = [
            {"browseId": f"MPREalbum{i}", "title": f"Release {i}"} for i in range(40)
        ]
        server.ytmusic.search.return_value = [
            {"videoId": "wrong", "artists": [{"id": "UCband", "name": "Credited Person"}]},
            {"videoId": "right", "artists": [{"id": "UCperson", "name": "Credited Person"}]},
        ]
        server._normalize_artist_album_entries = lambda rows, **_: [
            {"id": row["browseId"], "title": row["title"]} for row in rows
        ]
        server._normalize_artist_song_entries = lambda rows, **_: [
            {"id": row["videoId"]} for row in rows
        ]
        server.extract_thumbnail = lambda _: None
        cache = {}
        server._cache_lookup = lambda _, __, ns, key: cache.get((ns, key))
        server._cache_store = lambda _, __, ns, key, value, ttl: cache.update({(ns, key): value})
        with patch("auralis_backend.details.detail_runtime._persist_artist_details") as persist:
            artist = build_artist_details_payload(server, "MPLAUCperson", lightweight=True)
            self.assertEqual(artist["singles"][0]["id"], "MPREsingle")
            server.ytmusic.get_artist.assert_called_once_with("UCperson")
            server.ytmusic.get_artist_albums.assert_not_called()
            server.ytmusic.search.assert_not_called()
            albums = build_artist_details_payload(server, "MPLAUCperson", lightweight=True, section="albums")
            self.assertEqual(len(albums["items"]), 40)
            songs = build_artist_details_payload(server, "MPLAUCperson", lightweight=True, section="songs")
            self.assertEqual(songs["items"], [{"id": "right"}])
            build_artist_details_payload(server, "MPLAUCperson", lightweight=True)
            persist.assert_called_once()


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


class ArtworkReliabilityTests(unittest.TestCase):
    def test_album_detail_readiness_contract(self) -> None:
        cases = [
            (
                "provider album",
                {
                    "id": "MPREb_everlong",
                    "title": "The Colour and the Shape",
                    "artist": "Foo Fighters",
                    "musicbrainz_release_group_id": "release-group-everlong",
                    "playable": False,
                },
                True,
            ),
            (
                "unprepared canonical album",
                {
                    "id": "musicbrainz:release-group:release-id",
                    "musicbrainz_release_group_id": "release-id",
                    "title": "Flight of Icarus",
                    "artist": "Iron Maiden",
                },
                False,
            ),
            (
                "prepared canonical album",
                {
                    "id": "musicbrainz:release-group:release-id",
                    "musicbrainz_release_group_id": "release-id",
                    "playable": True,
                    "tracks": [{"track_key": "recording:recording-id", "playable": True}],
                },
                True,
            ),
        ]
        for label, album, expected in cases:
            with self.subTest(label=label):
                self.assertEqual(catalog_album_is_detail_ready(album), expected)

    def test_thin_artist_update_cannot_erase_cached_r2_artwork(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            memory_server = _MemoryTestServer(
                str(pathlib.Path(tmp_dir) / "artist-artwork.sqlite")
            )
            cached_path = (
                "/artist_artwork/0123456789abcdef0123456789abcdef"
            )
            self.assertTrue(
                remember_catalog_entity(
                    memory_server,
                    user_scope_id="global",
                    query="Iron Maiden",
                    entity_type="artist",
                    item={
                        "id": "UC-IronMaiden",
                        "name": "Iron Maiden",
                        "thumbnail": cached_path,
                    },
                    confidence=0.88,
                    event_weight=0.0,
                    event_type="artist_metadata",
                    source="test_cached_artwork",
                )
            )
            self.assertTrue(
                remember_catalog_entity(
                    memory_server,
                    user_scope_id="global",
                    query="Iron Maiden",
                    entity_type="artist",
                    item={
                        "id": "UC-IronMaiden",
                        "name": "Iron Maiden",
                        "thumbnail": "",
                    },
                    confidence=0.88,
                    event_weight=0.0,
                    event_type="artist_metadata",
                    source="test_thin_refresh",
                )
            )

            loaded = load_catalog_artist_records(
                memory_server,
                artist_names=["Iron Maiden"],
            )
            self.assertEqual(
                loaded["iron maiden"].get("thumbnail"),
                cached_path,
            )

    def test_live_artist_artwork_replaces_stale_internal_path(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            memory_server = _MemoryTestServer(
                str(pathlib.Path(tmp_dir) / "artist-artwork-repair.sqlite")
            )
            for thumbnail, source in (
                (
                    "/artist_artwork/0123456789abcdef0123456789abcdef",
                    "test_stale_artwork",
                ),
                ("https://example.test/dio.jpg", "test_live_artwork"),
            ):
                self.assertTrue(
                    remember_catalog_entity(
                        memory_server,
                        user_scope_id="global",
                        query="Dio",
                        entity_type="artist",
                        item={
                            "id": "UC-Dio",
                            "name": "Dio",
                            "thumbnail": thumbnail,
                        },
                        confidence=0.88,
                        event_weight=0.0,
                        event_type="artist_metadata",
                        source=source,
                    )
                )

            loaded = load_catalog_artist_records(
                memory_server,
                artist_names=["Dio"],
            )
            self.assertEqual(
                loaded["dio"].get("thumbnail"),
                "https://example.test/dio.jpg",
            )

    def test_thin_track_and_album_updates_cannot_erase_artwork(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            memory_server = _MemoryTestServer(
                str(pathlib.Path(tmp_dir) / "catalog-artwork.sqlite")
            )
            fixtures = (
                (
                    "track",
                    {
                        "id": "abcdefghijk",
                        "videoId": "abcdefghijk",
                        "title": "The Trooper",
                        "artist": "Iron Maiden",
                        "thumbnail": "https://example.test/trooper.jpg",
                    },
                ),
                (
                    "album",
                    {
                        "id": "MPRE-piece-of-mind",
                        "title": "Piece of Mind",
                        "artist": "Iron Maiden",
                        "thumbnail": "https://example.test/piece-of-mind.jpg",
                    },
                ),
            )
            for entity_type, rich_item in fixtures:
                self.assertTrue(
                    remember_catalog_entity(
                        memory_server,
                        user_scope_id="global",
                        query=rich_item["title"],
                        entity_type=entity_type,
                        item=rich_item,
                        confidence=0.88,
                        event_weight=0.0,
                        event_type="catalog_metadata",
                        source="test_rich",
                    )
                )
                self.assertTrue(
                    remember_catalog_entity(
                        memory_server,
                        user_scope_id="global",
                        query=rich_item["title"],
                        entity_type=entity_type,
                        item={
                            **rich_item,
                            "thumbnail": "",
                        },
                        confidence=0.88,
                        event_weight=0.0,
                        event_type="catalog_metadata",
                        source="test_thin",
                    )
                )

            connection = open_recommendation_store_connection(memory_server)
            try:
                rows = connection.execute(
                    """
                    SELECT entity_type, payload_json
                    FROM catalog_entities
                    WHERE entity_type IN ('track', 'album')
                    """
                ).fetchall()
            finally:
                connection.close()
            payloads = {
                row["entity_type"]: json.loads(row["payload_json"])
                for row in rows
            }
            self.assertEqual(
                payloads["track"].get("thumbnail"),
                "https://example.test/trooper.jpg",
            )
            self.assertEqual(
                payloads["album"].get("thumbnail"),
                "https://example.test/piece-of-mind.jpg",
            )

    def test_artist_artwork_path_is_stable_per_canonical_artist(self) -> None:
        first = artist_artwork_token("artist-name:queen")
        second = artist_artwork_token("ARTIST-NAME:QUEEN")
        self.assertEqual(first, second)
        self.assertEqual(len(first), 32)
        self.assertEqual(
            artist_artwork_path("artist-name:queen"),
            f"/artist_artwork/{first}",
        )

    def test_artist_artwork_rejects_channel_id_video_thumbnail(self) -> None:
        valid_source = "https://yt3.googleusercontent.com/nirvana-avatar"
        artist = normalized_artist_payload(
            {
                "id": "UCrPe3hLA51968GwxHSZ1llw",
                "name": "Nirvana",
                "thumbnail": (
                    "https://i.ytimg.com/vi/"
                    "UCrPe3hLA51968GwxHSZ1llw/hqdefault.jpg"
                ),
                "artwork_source_urls": [valid_source],
            }
        )

        self.assertEqual(artist.get("thumbnail"), valid_source)
        self.assertEqual(artist.get("artwork_source_urls"), [valid_source])

    def test_canonical_artist_reuses_valid_provider_artwork_candidate(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            memory_server = _MemoryTestServer(
                str(pathlib.Path(tmp_dir) / "artist-artwork-repair.sqlite")
            )
            provider_id = "UCrPe3hLA51968GwxHSZ1llw"
            valid_source = "https://yt3.googleusercontent.com/nirvana-avatar"
            self.assertTrue(
                remember_catalog_entity(
                    memory_server,
                    user_scope_id="global",
                    query="Nirvana",
                    entity_type="artist",
                    item={
                        "id": provider_id,
                        "provider_artist_id": provider_id,
                        "name": "Nirvana",
                        "thumbnail": valid_source,
                    },
                    confidence=0.88,
                    event_weight=0.0,
                    event_type="artist_metadata",
                    source="provider_artist_detail",
                )
            )
            self.assertTrue(
                remember_catalog_entity(
                    memory_server,
                    user_scope_id="global",
                    query="Nirvana",
                    entity_type="artist",
                    item={
                        "id": "musicbrainz:artist:mbid-nirvana",
                        "provider_artist_id": provider_id,
                        "musicbrainz_artist_id": "mbid-nirvana",
                        "canonical_artist_id": (
                            "musicbrainz:artist:mbid-nirvana"
                        ),
                        "name": "Nirvana",
                        "thumbnail": (
                            "https://i.ytimg.com/vi/"
                            f"{provider_id}/hqdefault.jpg"
                        ),
                    },
                    confidence=0.92,
                    event_weight=0.0,
                    event_type="artist_metadata",
                    source="musicbrainz_artist",
                )
            )

            loaded = load_catalog_artist_records(
                memory_server,
                artist_names=["Nirvana"],
            )["nirvana"]

        self.assertEqual(loaded.get("thumbnail"), valid_source)
        self.assertEqual(loaded.get("artwork_source_urls"), [valid_source])

    def test_artist_artwork_cache_tries_next_valid_source(self) -> None:
        first_source = "https://yt3.googleusercontent.com/unavailable-avatar"
        second_source = "https://example.test/verified-avatar.jpg"
        cache = SimpleNamespace(
            head=Mock(return_value=None),
            store=Mock(side_effect=[False, True]),
        )
        completed = []

        def run_immediately(callback):
            callback()
            future = Future()
            future.set_result(None)
            return future

        with (
            patch(
                "auralis_backend.storage.artist_artwork.get_artist_artwork_cache",
                return_value=cache,
            ),
            patch(
                "auralis_backend.storage.artist_artwork._EXECUTOR.submit",
                side_effect=run_immediately,
            ),
        ):
            scheduled = schedule_artist_artwork_cache(
                object(),
                {
                    "id": "UC-Nirvana",
                    "name": "Nirvana",
                    "artwork_source_urls": [first_source, second_source],
                },
                on_cached=completed.append,
            )

        self.assertTrue(scheduled)
        self.assertEqual(cache.store.call_count, 2)
        self.assertEqual(completed[0].get("artwork_source_url"), second_source)
        self.assertEqual(
            completed[0].get("artwork_failed_source_urls"),
            [first_source],
        )

    @pytest.mark.search_artwork
    def test_entity_artwork_cache_bounds_alternates_and_persists_retry_state(
        self,
    ) -> None:
        sources = [f"https://example.test/cover-{index}.jpg" for index in range(6)]
        cache = SimpleNamespace(store=Mock(return_value=False))
        completed = []

        def run_immediately(callback):
            callback()
            future = Future()
            future.set_result(None)
            return future

        item = {
            "id": "MPRE-bounded-artwork",
            "title": "Bounded Artwork",
            "artist": "Test Artist",
            "artwork_source_urls": sources,
        }
        with (
            patch(
                "auralis_backend.storage.artist_artwork.get_entity_artwork_cache",
                return_value=cache,
            ),
            patch(
                "auralis_backend.storage.artist_artwork._EXECUTOR.submit",
                side_effect=run_immediately,
            ),
        ):
            scheduled = schedule_entity_artwork_cache(
                object(),
                item,
                entity_type="album",
                on_cached=completed.append,
            )
            retry_scheduled = schedule_entity_artwork_cache(
                object(),
                completed[0],
                entity_type="album",
            )

        self.assertTrue(scheduled)
        self.assertFalse(retry_scheduled)
        self.assertEqual(cache.store.call_count, 4)
        self.assertEqual(completed[0].get("artwork_cache_status"), "source_failed")
        self.assertEqual(len(completed[0].get("artwork_source_failures") or {}), 4)
        self.assertFalse(completed[0].get("thumbnail"))

    def test_album_artwork_identity_requires_stable_id_and_preserves_bridge(
        self,
    ) -> None:
        release_only = {
            "musicbrainz_release_group_id": "release-group-only",
            "title": "Shared Title",
            "artist": "Shared Artist",
        }
        self.assertEqual(
            entity_artwork_identity(release_only, entity_type="album"),
            "",
        )
        provider_album = {"id": "MPRE-stable-one", **release_only}
        identity = entity_artwork_identity(provider_album, entity_type="album")
        self.assertEqual(identity, "album:MPRE-stable-one")
        self.assertEqual(
            entity_artwork_identity(
                {
                    **provider_album,
                    "id": "MPRE-later-alias",
                    "artwork_cache_identity": identity,
                },
                entity_type="album",
            ),
            identity,
        )

    def test_existing_provider_artwork_object_is_reused_without_source_url(
        self,
    ) -> None:
        cache = SimpleNamespace(
            head=Mock(
                side_effect=lambda token: (
                    {"content_length": 100}
                    if token
                    == artist_artwork_token("provider:artist:uc-ironmaiden")
                    else None
                )
            )
        )
        with patch(
            "auralis_backend.storage.artist_artwork.get_artist_artwork_cache",
            return_value=cache,
        ):
            artist = attach_cached_artist_artwork(
                object(),
                {
                    "id": "UC-IronMaiden",
                    "name": "Iron Maiden",
                    "canonical_artist_id": "artist-name:iron maiden",
                },
            )
        self.assertTrue(str(artist.get("thumbnail")).startswith("/artist_artwork/"))
        self.assertEqual(
            artist.get("artwork_cache_identity"),
            "provider:artist:uc-ironmaiden",
        )

    def test_provider_artist_rejects_legacy_same_name_artwork_object(self) -> None:
        legacy_name_token = artist_artwork_token("artist-name:in bloom")
        cache = SimpleNamespace(
            head=Mock(
                side_effect=lambda token: (
                    {"content_length": 100}
                    if token == legacy_name_token
                    else None
                )
            )
        )
        with patch(
            "auralis_backend.storage.artist_artwork.get_artist_artwork_cache",
            return_value=cache,
        ):
            artist = attach_cached_artist_artwork(
                object(),
                {
                    "id": "UC-InBloom",
                    "name": "In Bloom",
                    "thumbnail": f"/artist_artwork/{legacy_name_token}",
                    "artwork_cache_token": legacy_name_token,
                },
            )

        self.assertFalse(artist.get("thumbnail"))
        self.assertNotEqual(artist.get("artwork_cache_token"), legacy_name_token)

    def test_stale_artist_artwork_path_uses_source_or_is_removed(self) -> None:
        with patch(
            "auralis_backend.storage.artist_artwork.get_artist_artwork_cache",
            return_value=SimpleNamespace(head=Mock(return_value=None)),
        ):
            for source_url, expected in (
                ("https://example.test/dio.jpg", "https://example.test/dio.jpg"),
                ("", ""),
            ):
                payload = {
                    "id": "UC-Dio",
                    "name": "Dio",
                    "thumbnail": "/artist_artwork/0123456789abcdef0123456789abcdef",
                }
                if source_url:
                    payload["artwork_source_url"] = source_url
                with self.subTest(source_url=source_url):
                    artist = attach_cached_artist_artwork(object(), payload)
                    self.assertEqual(artist.get("thumbnail") or "", expected)

    def test_cached_playlist_artwork_reattaches_by_identity(self) -> None:
        server_instance = object()
        playlist = {
            "id": "playlist-1",
            "title": "Generated Mix",
            "artwork_cache_identity": "playlist:playlist-1",
            "artwork_cache_status": "cached",
            "artwork_cache_token": entity_artwork_token(
                {"id": "playlist-1", "title": "Generated Mix"}, entity_type="playlist"
            ),
        }
        token = playlist["artwork_cache_token"]
        playlist["thumbnail"] = f"/entity_artwork/{token}"
        with artist_artwork_module._ENTITY_RECORDS_LOCK:
            artist_artwork_module._ENTITY_RECORDS[token] = (server_instance, dict(playlist))
        with patch.object(artist_artwork_module, "get_entity_artwork_cache", return_value=object()):
            incoming = attach_cached_entity_artwork(
                server_instance,
                {"id": "playlist-1", "title": "Generated Mix"},
                entity_type="playlist",
            )
        self.assertEqual(incoming.get("thumbnail"), f"/entity_artwork/{token}")

    def test_cached_playlist_artwork_rehydrates_from_catalog_after_memory_reset(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            memory_server = _MemoryTestServer(str(pathlib.Path(temp_dir) / "playlist.sqlite"))
            playlist = {"id": "generated-playlist", "title": "Generated", "artwork_cache_identity": "playlist:generated-playlist", "artwork_cache_status": "cached"}
            playlist["artwork_cache_token"] = entity_artwork_token(playlist, entity_type="playlist")
            remember_catalog_entity(memory_server, user_scope_id="global", query="Generated", entity_type="playlist", item=playlist, confidence=0.98, event_weight=0.0, event_type="entity_artwork_metadata", source="verified_entity_artwork", learn_query_alias=False)
            with artist_artwork_module._ENTITY_RECORDS_LOCK:
                artist_artwork_module._ENTITY_RECORDS.clear()
            with patch.object(artist_artwork_module, "get_entity_artwork_cache", return_value=object()):
                restored = attach_cached_entity_artwork(memory_server, {"id": "generated-playlist", "title": "Generated"}, entity_type="playlist")
            self.assertTrue(str(restored.get("thumbnail") or "").startswith("/entity_artwork/"))


if __name__ == "__main__":
    unittest.main()
