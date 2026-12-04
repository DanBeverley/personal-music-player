from __future__ import annotations

from typing import Any, Dict
import json
import logging
import re
import time
from urllib.parse import urlparse

from ..domain.catalog import (
    cache_albums,
    cache_artists,
    normalize_artist_name,
    normalized_album_payload,
    normalized_artist_payload,
    normalized_track_payload,
    artist_credit,
    verified_playback_source,
)
from ..recommend.store_runtime import open_recommendation_store_connection
from ..search.intelligence import (
    catalog_entity_key,
    load_catalog_artist_records,
    remember_catalog_entity,
    search_query_key,
)
from ..storage.artist_artwork import (
    attach_cached_entity_artwork,
    notify_artist_metadata_updated,
    schedule_entity_artwork_cache,
    schedule_artist_artwork_cache,
)
from .server_adapter import adapt_detail_server

_LOG = logging.getLogger(__name__)
_ARTIST_CATALOG_TTL = 6 * 60 * 60
_ARTIST_WORK_SECTIONS = {"songs", "albums", "singles"}
_ARTIST_PROFILE_FIELDS = (
    "description", "full_description", "stats", "related_artists",
    "appears_on", "featuring", "radio_id", "work_sections",
)


def _optional_artist_section(section, load):
    try:
        return load()
    except Exception as exc:
        _LOG.warning("Artist section %s unavailable (%s)", section, type(exc).__name__)
        return []


def _persist_artist_details(server: Any, payload: Dict[str, Any], cache_key: str = "") -> None:
    artist_id = str(payload.get("id") or "").strip()
    if not artist_id or not artist_credit(payload.get("name")):
        return
    artist = normalized_artist_payload(
        {
            "id": artist_id,
            "provider_artist_id": payload.get("provider_artist_id"),
            "name": payload.get("name") or "Unknown Artist",
            "thumbnail": payload.get("thumbnail") or "",
            "description": payload.get("description") or "",
            "stats": dict(payload.get("stats") or {}),
            "source_authority": "ytmusic_artist_detail",
        }
    )

    if artist.get("provider_artist_id") and "work_sections" in payload:
        previews = {}
        for section, field in (("songs", "top_songs"), ("albums", "albums"),
                               ("singles", "singles")):
            links = _store_artist_works(server, section, payload.get(field, []))
            if links:
                previews[field] = links
        if previews:
            artist["artist_catalog_profile"] = {
                "verified_at": time.time(),
                "metadata": {field: payload[field] for field in _ARTIST_PROFILE_FIELDS
                             if field in payload},
                "previews": previews,
            }

    def persist(record: Dict[str, Any]) -> None:
        cache_artists([record])
        remember_catalog_entity(
            server,
            user_scope_id="global",
            query=str(record.get("name") or ""),
            entity_type="artist",
            item=record,
            confidence=0.98,
            event_weight=0.0,
            event_type="artist_metadata",
            source="ytmusic_artist_detail",
        )
        notify_artist_metadata_updated(record)
        thumbnail = str(record.get("thumbnail") or "")
        if cache_key and thumbnail.startswith("/artist_artwork/"):
            server.cache_store("artist", cache_key, {**payload, "thumbnail": thumbnail})

    try:
        persist(artist)
        schedule_artist_artwork_cache(server, artist, on_cached=persist)
    except Exception:
        return


def _with_persisted_artist_artwork(
    server: Any,
    payload: Dict[str, Any],
) -> Dict[str, Any]:
    artist = dict(payload)
    name = str(artist.get("name") or "").strip()
    if not name:
        return artist
    persisted = load_catalog_artist_records(
        server,
        artist_names=[name],
    ).get(normalize_artist_name(name)) or {}
    wanted_provider = str(artist.get("provider_artist_id") or artist.get("id") or "").strip()
    stored_provider = str(persisted.get("provider_artist_id") or persisted.get("browseId") or "").strip()
    # Names alone are insufficient: homonymous artists must keep their own art.
    if not wanted_provider or wanted_provider != stored_provider:
        return artist
    thumbnail = str(persisted.get("thumbnail") or "").strip()
    if thumbnail.startswith("/artist_artwork/"):
        artist["thumbnail"] = thumbnail
    if persisted.get("canonical_artist_id"):
        artist["canonical_artist_id"] = persisted["canonical_artist_id"]
    return artist


def normalize_album_details(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Repair legacy detail shape at read/persistence boundaries, without provider work."""
    album = dict(payload)
    parent = artist_credit(album.get("artist"), album.get("artist_name"), album.get("channel"))
    tracks = []
    for raw in album.get("tracks") or []:
        if not isinstance(raw, dict):
            continue
        track = dict(raw)
        credit = artist_credit(track.get("artist"), track.get("channel"), track.get("artist_name"), parent)
        if credit:
            track.update(artist=credit, channel=credit)
        identity = str(track.get("id") or "")
        provider = track.get("source_provider") or track.get("provider")
        image = urlparse(str(track.get("thumbnail") or ""))
        match = re.search(r"/vi(?:_webp)?/([^/]+)/", image.path)
        if (not track.get("playback") and not track.get("videoId")
                and provider in {None, "youtube", "ytmusic"}
                and re.fullmatch(r"[A-Za-z0-9_-]{11}", identity)
                and image.hostname in {"i.ytimg.com", "img.youtube.com"}
                and match and match.group(1) == identity):
            track["videoId"] = identity
        tracks.append(normalized_track_payload(track))
    album["tracks"] = tracks
    if parent:
        album["artist"] = parent
    return album


def _persist_album_details(
    server: Any,
    cache_key: str,
    payload: Dict[str, Any],
) -> Dict[str, Any]:
    album = normalized_album_payload(normalize_album_details(dict(payload or {})))
    if cache_key and any(verified_playback_source(track) for track in album.get("tracks", [])):
        album["album_catalog_verified_at"] = time.time()
        # The canonical release row can be found by its exact provider ID
        # through the existing indexed alias registry.
        album["aliases"] = list(dict.fromkeys([
            *(album.get("aliases") or []), f"ytmusic album {cache_key}",
        ]))

    def persist(record: Dict[str, Any]) -> None:
        if cache_key:
            server.cache_store("album", cache_key, record)
        cache_albums([record])
        remember_catalog_entity(
            server,
            user_scope_id="global",
            query=str(record.get("title") or ""),
            entity_type="album",
            item=record,
            confidence=0.98,
            event_weight=0.0,
            event_type="album_detail_metadata",
            source="ytmusic_album_detail",
            learn_query_alias=False,
        )

    prepared = attach_cached_entity_artwork(
        server,
        album,
        entity_type="album",
    )
    try:
        persist(prepared)
        if not str(prepared.get("thumbnail") or "").startswith(
            "/entity_artwork/"
        ):
            schedule_entity_artwork_cache(
                server,
                prepared,
                entity_type="album",
                on_cached=persist,
            )
    except Exception:
        return prepared
    return prepared


def _stored_artist_identity(server, artist_id):
    return _stored_artist_identities(server, [artist_id]).get(artist_id, {})


def _stored_artist_identities(server, artist_ids):
    keys = {key for value in artist_ids for key in
            (value.casefold(), f"provider:artist:{value.casefold()}")}
    if not keys:
        return {}
    marks = ",".join("?" for _ in keys)
    lookup = {value.casefold(): value for value in artist_ids}
    try:
        connection = open_recommendation_store_connection(server)
        try:
            rows = connection.execute(
                f"SELECT entity_key, payload_json FROM catalog_entities "
                f"WHERE entity_type='artist' AND entity_key IN ({marks}) "
                "ORDER BY confidence DESC", sorted(keys),
            ).fetchall()
        finally:
            connection.close()
        output = {}
        for key, raw in rows:
            provider = lookup.get(key.removeprefix("provider:artist:").casefold())
            if provider is not None:
                output.setdefault(provider, json.loads(raw))
        return output
    except Exception:
        return {}


def _artist_work_identity(section, item):
    if section == "songs":
        return verified_playback_source(item).get("source_id", "")
    return str(item.get("browseId") or item.get("id") or "")


def _store_artist_works(server, section, items):
    # One shared catalog body per recording/release. The artist keeps only
    # ordered links and the exact provider ID observed for each work.
    if not items or len(items) > 200:
        return []
    entity_type = "track" if section == "songs" else "album"
    links = []
    for item in items:
        source_id = _artist_work_identity(section, item)
        key = catalog_entity_key(entity_type, item)
        if not source_id or not key or not remember_catalog_entity(
            server, user_scope_id="global", query=str(item.get("title") or ""),
            entity_type=entity_type, item=item, confidence=0.98,
            event_weight=0.0, event_type="artist_catalog_work",
            source="ytmusic_artist_detail", learn_query_alias=False,
        ):
            return []
        links.append([key, source_id])
    return links


def _read_artist_works(server, section, links):
    if not links:
        return []
    entity_type = "track" if section == "songs" else "album"
    keys = list(dict.fromkeys(key for key, _ in links))
    placeholders = ",".join("?" for _ in keys)
    connection = open_recommendation_store_connection(server)
    try:
        rows = connection.execute(
            f"SELECT entity_key, payload_json FROM catalog_entities "
            f"WHERE entity_type = ? AND entity_key IN ({placeholders})",
            [entity_type, *keys],
        ).fetchall()
    finally:
        connection.close()
    works = {row[0]: json.loads(row[1]) for row in rows}
    # If another edition replaced a shared body, ask the provider again.
    return [works[key] for key, source_id in links
            if key in works and _artist_work_identity(section, works[key]) == source_id]


def _with_appearance_artwork(server, payload):
    appearances = payload.get("appears_on") or []
    missing = [item for item in appearances if not item.get("thumbnail")]
    if not missing:
        return payload

    def release_id(item, field="id"):
        value = item.get(field) or (item.get("browseId") if field == "id" else "")
        return str(value or "").removeprefix("ytmusic:album:")

    releases = {}
    release_ids = {identity for item in missing if (identity := release_id(item))}
    keys = {
        key for identity in release_ids
        for key in (identity, f"ytmusic:album:{identity}")
    }
    aliases = {search_query_key(f"ytmusic album {identity}") for identity in release_ids}
    if keys:
        try:
            connection = open_recommendation_store_connection(server)
            try:
                placeholders = ",".join("?" for _ in keys)
                alias_placeholders = ",".join("?" for _ in aliases)
                rows = connection.execute(
                    "SELECT payload_json FROM catalog_entities WHERE entity_type = 'album' "
                    f"AND (entity_key IN ({placeholders}) OR entity_key IN ("
                    "SELECT entity_key FROM catalog_entity_aliases WHERE entity_type = 'album' "
                    f"AND alias_key IN ({alias_placeholders}))) ORDER BY updated_at DESC",
                    [*sorted(keys), *sorted(aliases)],
                ).fetchall()
            finally:
                connection.close()
            for row in rows:
                album = json.loads(row[0])
                if (identity := release_id(album)) in release_ids and album.get("thumbnail"):
                    releases.setdefault(identity, album["thumbnail"])
        except Exception as exc:
            _LOG.debug("Appearance artwork cache unavailable (%s)", type(exc).__name__)
    for track in payload.get("top_songs") or []:
        if (identity := release_id(track, "album_id")) and track.get("thumbnail"):
            releases.setdefault(identity, track["thumbnail"])
    return {**payload, "appears_on": [
        {**item, "thumbnail": releases[release_id(item)]}
        if not item.get("thumbnail") and release_id(item) in releases else item
        for item in appearances
    ]}


def _stored_artist_catalog(server, artist_id, provider_id, section="", *, stale=False):
    if not provider_id:
        return None
    try:
        stored = _stored_artist_identity(server, provider_id)
        if stored.get("provider_artist_id") != provider_id:
            return None
        if section in _ARTIST_WORK_SECTIONS:
            saved = stored.get(f"artist_catalog_{section}") or {}
            if stale or time.time() - saved.get("verified_at", 0) < _ARTIST_CATALOG_TTL:
                links = saved.get("links") or []
                items = _read_artist_works(server, section, links)
                if items and len(items) == len(links):
                    return {"status": "success", "items": items, "catalog_saved": True}
            return None
        profile = stored.get("artist_catalog_profile") or {}
        if not profile or not stale and time.time() - profile["verified_at"] >= _ARTIST_CATALOG_TTL:
            return None
        payload = {**profile["metadata"], "status": "success", "id": artist_id,
                   "provider_artist_id": provider_id, "name": stored["name"],
                   "thumbnail": stored.get("thumbnail"), "catalog_saved": True}
        for field, links in profile["previews"].items():
            items = _read_artist_works(
                server, "songs" if field == "top_songs" else field, links)
            if len(items) != len(links) and not stale:
                return None
            payload[field] = items
        if any(payload.get(field) for field in profile["previews"]):
            return _with_appearance_artwork(server, payload)
    except Exception as exc:
        _LOG.warning("Stored artist catalog unavailable (%s)", type(exc).__name__)
    return None


def _persist_expanded_artist_works(server, overview, section, items):
    provider_id = overview.get("provider_artist_id")
    if not provider_id:
        return
    links = _store_artist_works(server, section, items)
    if links:
        remember_catalog_entity(
            server, user_scope_id="global", query=overview["name"], entity_type="artist",
            item={"id": provider_id, "provider_artist_id": provider_id,
                  "name": overview["name"],
                  f"artist_catalog_{section}": {"verified_at": time.time(), "links": links}},
            confidence=0.98, event_weight=0.0, event_type="artist_catalog_work",
            source="ytmusic_artist_detail", learn_query_alias=False,
        )


def build_artist_details_payload(
    server: Any,
    artist_id: str,
    *,
    enrich_related: bool = True,
    lightweight: bool = False,
    section: str = "",
    collection_id: str = "",
    defer_persist=None,
) -> Dict[str, Any]:
    server = adapt_detail_server(server)
    cache_key = server.trim_text(artist_id)
    if cache_key:
        cache_key = (
            f"{cache_key}:"
            f"{'expanded' if enrich_related else 'basic'}:"
            f"{'light' if lightweight else 'full'}"
        )
    if cache_key:
        cached = server.cache_lookup("artist", cache_key)
        if cached is not None:
            if section:
                return _artist_works(server, cached, section, collection_id, defer_persist)
            return _with_appearance_artwork(server, dict(cached))

    provider_id = artist_id.removeprefix("ytmusic:artist:").removeprefix("MPLA")
    saved = {}
    if lightweight and artist_id.startswith(("musicbrainz:artist:", "artist-name:", "derived:")):
        saved = _stored_artist_identity(server, artist_id)
        provider_id = str(saved.get("provider_artist_id") or "").removeprefix("MPLA")
    if lightweight:
        if section in _ARTIST_WORK_SECTIONS:
            known = _stored_artist_catalog(server, artist_id, provider_id, section)
            if known is not None:
                return known
        known = _stored_artist_catalog(server, artist_id, provider_id)
        if known is not None:
            return (_artist_works(server, known, section, collection_id, defer_persist)
                    if section else known)
    creator_page = False
    try:
        try:
            raw_artist = server.ytmusic.get_artist(provider_id) if provider_id else {}
        except KeyError as exc:
            if exc.args != ("musicImmersiveHeaderRenderer",):
                raise
            raw_artist = server.ytmusic.get_user(provider_id)
            if not isinstance(raw_artist, dict) or not artist_credit(raw_artist.get("name")):
                raise
            creator_page = True
    except Exception:
        if not lightweight:
            raise
        known = _stored_artist_catalog(server, artist_id, provider_id, section, stale=True)
        if known is not None:
            return (_artist_works(server, known, section, collection_id, defer_persist)
                    if section and section not in _ARTIST_WORK_SECTIONS else known)
        if section in _ARTIST_WORK_SECTIONS:
            known = _stored_artist_catalog(server, artist_id, provider_id, stale=True)
            if known is not None:
                field = "top_songs" if section == "songs" else section
                return {"status": "success", "items": known.get(field, []),
                        "catalog_saved": True}
        saved = saved or _stored_artist_identity(server, provider_id)
        if not artist_credit(saved.get("name")):
            raise
        raw_artist = {}
    artist = dict(raw_artist) if isinstance(raw_artist, dict) else {}
    name = artist_credit(artist.get("name"), saved.get("name")) or "Unknown Artist"

    def artist_section(key):
        value = artist.get(key)
        return value if isinstance(value, dict) else {}

    songs_section = ({"results": artist_section("videos").get("results") or []}
                     if creator_page else artist_section("songs"))
    album_section = artist_section("albums")
    related_section = artist_section("related")

    try:
        top_songs = server.normalize_artist_song_entries(
            songs_section.get("results") or [],
            fallback_artist=name,
        )
    except Exception:
        top_songs = []

    try:
        albums = server.normalize_artist_album_entries(
            album_section.get("results") or [],
            fallback_artist=name,
        )
    except Exception:
        albums = []
    album_browse_id = album_section.get("browseId")
    album_params = album_section.get("params")
    if album_browse_id and album_params and not lightweight:
        try:
            more_albums = server.ytmusic.get_artist_albums(
                album_browse_id,
                album_params,
                limit=12,
            )
        except Exception:
            more_albums = []
        try:
            normalized_more_albums = server.normalize_artist_album_entries(
                more_albums,
                fallback_artist=name,
            )
        except Exception:
            normalized_more_albums = []
        for album in normalized_more_albums:
            album_id = album.get("id")
            if album_id and any(existing.get("id") == album_id for existing in albums):
                continue
            albums.append(album)
            if len(albums) >= 12:
                break

    try:
        normalized_related = server.normalize_artist_results(
            related_section.get("results") or []
        )
    except Exception:
        normalized_related = []
    if lightweight:
        related_artists = normalized_related
    else:
        try:
            related_artists = server.rank_artist_detail_related_artists(
                {
                    "id": artist_id,
                    "name": name,
                    "description": artist.get("description") or "",
                    "thumbnail": server.extract_thumbnail(artist),
                },
                top_songs,
                normalized_related,
                enrich_related=enrich_related,
            )
        except Exception:
            related_artists = normalized_related if enrich_related else []

    try:
        thumbnail = server.extract_thumbnail(artist)
    except Exception:
        thumbnail = None
    try:
        description = server.summarize_artist_description(
            artist.get("description") or ""
        )
    except Exception:
        description = artist.get("description") or ""
    try:
        stats = server.normalize_artist_stats(artist)
    except Exception:
        stats = {}

    payload = {
        "status": "success",
        "id": artist_id,
        "name": name,
        "description": description,
        "full_description": artist.get("description") or "",
        "thumbnail": thumbnail or saved.get("thumbnail"),
        "stats": stats,
        "top_songs": top_songs[:12],
        "albums": albums[:12],
        "related_artists": related_artists[:12],
    }
    if lightweight:
        singles_section = artist_section("singles")
        raw_appearances = artist_section("appears_on").get("results")
        appearances = list(raw_appearances) if isinstance(raw_appearances, list) else []
        for song in songs_section.get("results") or []:
            if not isinstance(song, dict):
                continue
            album = song.get("album")
            credits = song.get("artists") or []
            if (isinstance(album, dict) and len(credits) > 1
                    and any(isinstance(credit, dict)
                            and str(credit.get("id") or "").removeprefix("MPLA") == provider_id
                            for credit in credits)
                    and isinstance(credits[0], dict) and credits[0].get("id")
                    and str(credits[0]["id"]).removeprefix("MPLA") != provider_id):
                appearance = {**album, "artist": credits[0].get("name")}
                if not (album.get("thumbnail") or album.get("thumbnails")):
                    if song.get("thumbnails") or song.get("thumbnail"):
                        appearance["thumbnails"] = song.get("thumbnails") or song["thumbnail"]
                appearances.append(appearance)
        payload.update(
            provider_artist_id=provider_id,
            singles=_optional_artist_section("singles", lambda:
                server.normalize_artist_album_entries(singles_section.get("results") or [],
                                                      fallback_artist=name)),
            appears_on=_optional_artist_section("appears_on", lambda:
                server.normalize_artist_album_entries(appearances, fallback_artist=""))
                if appearances else [],
            featuring=_optional_artist_section("featuring", lambda: [
                {"id": item["playlistId"], "title": item["title"],
                 "thumbnail": server.extract_thumbnail(item)}
                for item in artist_section("playlists").get("results") or []
                if isinstance(item, dict) and item.get("playlistId") and item.get("title")
            ][:12]),
            radio_id=artist.get("radioId"),
            work_sections={
                key: {"browse_id": value["browseId"], "params": value.get("params")}
                for key, value in (("albums", album_section), ("singles", singles_section),
                                   ("songs", songs_section))
                if value.get("browseId")
            },
        )
    payload = _with_appearance_artwork(server, _with_persisted_artist_artwork(server, payload))
    if cache_key and artist_credit(name):
        server.cache_store("artist", cache_key, payload)
    if artist:
        if defer_persist is None:
            _persist_artist_details(server, payload, cache_key)
        else:
            defer_persist(_persist_artist_details, server, payload, cache_key)
    return (_artist_works(server, payload, section, collection_id, defer_persist)
            if section else payload)


def _artist_works(server, overview, section, collection_id, defer_persist=None):
    descriptor = (overview.get("work_sections") or {}).get(section) or {}
    key = f"{overview['id']}:works:{section}:{collection_id}"
    cached = server.cache_lookup("artist", key)
    if cached is not None:
        return dict(cached)
    provider_id = overview.get("provider_artist_id")
    if section in _ARTIST_WORK_SECTIONS:
        saved = _stored_artist_catalog(server, overview["id"], provider_id, section)
        if saved is not None:
            return saved
    name = overview["name"]
    expanded = []
    if section in {"albums", "singles"}:
        items = overview.get(section, [])
        if descriptor.get("params"):
            releases = _optional_artist_section(section, lambda: server.ytmusic.get_artist_albums(
                descriptor["browse_id"], descriptor["params"], limit=None))
            if not releases:
                return (_stored_artist_catalog(server, overview["id"], provider_id, section, stale=True)
                        or {"status": "success", "items": items})
            expanded = server.normalize_artist_album_entries(releases, fallback_artist=name)
            items = list({item["id"]: item for item in [*items, *expanded]}.values())
    elif section == "songs":
        items = overview.get("top_songs", [])
        if descriptor:
            playlist = _optional_artist_section(section, lambda: server.ytmusic.get_playlist(
                descriptor["browse_id"].removeprefix("VL"), limit=None))
            if not playlist:
                return (_stored_artist_catalog(server, overview["id"], provider_id, section, stale=True)
                        or {"status": "success", "items": items})
            expanded = server.normalize_artist_song_entries(
                playlist.get("tracks") or [], fallback_artist=name)
            # Preserve the provider's popularity order and retain any playable
            # preview entries that did not appear in its expanded playlist.
            catalog = {item["id"]: item for item in expanded}
            for item in items:
                catalog.setdefault(item["id"], item)
            items = list(catalog.values())
        if not descriptor and artist_credit(name) and provider_id:
            # A similarly named channel or the artist's band is not a credit.
            results = _optional_artist_section("songs", lambda:
                server.ytmusic.search(name, filter="songs", limit=40))
            expanded = server.normalize_artist_song_entries([
                item for item in results
                if any(isinstance(credit, dict)
                       and str(credit.get("id") or "").removeprefix("MPLA") == provider_id
                       for credit in item.get("artists") or [])
            ], fallback_artist=name)
            ordered = {item["id"]: item for item in items}
            for item in expanded:
                ordered.setdefault(item["id"], item)
            items = list(ordered.values())
    elif section == "song_counts":
        requested = set(collection_id.split(",", 5)[:5])
        preview = overview.get("top_songs") or (
            server.cache_lookup("artist", f"{overview['id']}:works:songs:") or {}
        ).get("items", [])
        items = []
        for track in preview[:12]:
            source = track.get("videoId")
            if not source or source not in requested:
                continue
            count = server.cache_lookup("track", f"{source}:views")
            if count is None:
                try:
                    details = server.ytmusic.get_song(source).get("videoDetails") or {}
                    if details.get("videoId") != source:
                        continue
                    count = int(details["viewCount"])
                except (KeyError, TypeError, ValueError):
                    continue
                except Exception as exc:
                    _LOG.warning("Artist song count unavailable (%s)", type(exc).__name__)
                    continue
                server.cache_store("track", f"{source}:views", count)
            items.append({"id": source, "views": count})
        # Cache individual successful values, not a partial batch.
        return {"status": "success", "items": items}
    elif section == "radio" and overview.get("radio_id"):
        radio = server.ytmusic.get_watch_playlist(playlistId=overview["radio_id"], limit=25)
        items = server.normalize_artist_song_entries(
            radio.get("tracks") or [], fallback_artist="")
    elif section == "featuring" and any(
        item["id"] == collection_id for item in overview.get("featuring", [])
    ):
        playlist = server.ytmusic.get_playlist(collection_id, limit=100)
        items = server.normalize_artist_song_entries(
            playlist.get("tracks") or [], fallback_artist="")
    else:
        return {"status": "success", "items": []}
    result = {"status": "success", "items": items}
    if items:
        server.cache_store("artist", key, result)
        if section in _ARTIST_WORK_SECTIONS and (
                descriptor or section == "songs" and expanded):
            if defer_persist is None:
                _persist_expanded_artist_works(server, overview, section, items)
            else:
                defer_persist(_persist_expanded_artist_works, server, overview, section, items)
    return result


def build_track_details_payload(server: Any, video_id: str) -> Dict[str, Any]:
    server = adapt_detail_server(server)
    cache_key = server.trim_text(video_id)
    if cache_key:
        cached = server.cache_lookup("track", cache_key)
        if cached is not None:
            return dict(cached)

    release_date = ""
    artist = ""
    album_title = ""
    album_id = None

    try:
        song = server.ytmusic.get_song(video_id)
        if "microformat" in song and "microformatDataRenderer" in song["microformat"]:
            release_date = song["microformat"]["microformatDataRenderer"].get("publishDate", "")
        vd = song.get("videoDetails", {})
        artist = vd.get("author", "")
        song_album = server.extract_album_info(song) or server.extract_album_info(vd)
        if song_album:
            album_title = song_album.get("title") or ""
            album_id = song_album.get("id")
    except Exception:
        pass

    watch = server.ytmusic.get_watch_playlist(videoId=video_id)
    video_details = watch.get("videoDetails", {})
    # Some watch responses omit videoDetails while their selected queue item
    # still carries authoritative metadata. Match the requested source only.
    selected_track = next((track for track in watch.get("tracks", [])
                           if track.get("videoId") == video_id), {})
    video_details = {**selected_track, **{key: value for key, value in video_details.items() if value}}
    track_title = video_details.get("title") or ""
    if not artist:
        artist = server.extract_artist(video_details)
    if not album_title:
        looked_up_album = server.lookup_album_for_song(video_id, track_title, artist)
        if looked_up_album:
            album_title = looked_up_album.get("title") or ""
            album_id = looked_up_album.get("id")

    similar_tracks = []
    for track in watch.get("tracks", []):
        if track.get("videoId") == video_id or not track.get("videoId"):
            continue
        similar_tracks.append({
            "id": track["videoId"],
            "title": track.get("title"),
            "duration": track.get("length") or track.get("duration_seconds") or 0,
            "thumbnail": server.extract_thumbnail(track),
            "channel": server.extract_artist(track),
            "album": (server.extract_album_info(track) or {}).get("title"),
            "album_id": (server.extract_album_info(track) or {}).get("id"),
        })
    payload = {
        "status": "success",
        "video_id": video_id,
        "title": track_title,
        "author": artist,
        "thumbnail": server.extract_thumbnail(video_details),
        "duration": video_details.get("lengthSeconds"),
        "release_date": release_date,
        "album": album_title,
        "album_title": album_title,
        "album_id": album_id,
        "lyrics_available": bool(watch.get("lyrics")),
        "similar_tracks": similar_tracks,
    }
    if cache_key:
        server.cache_store("track", cache_key, payload)
    return payload


def build_album_details_payload(server: Any, album_id: str) -> Dict[str, Any]:
    server = adapt_detail_server(server)
    cache_key = server.trim_text(album_id)
    if cache_key:
        cached = server.cache_lookup("album", cache_key)
        if cached is not None:
            return dict(cached)

    saved = _saved_album_details(server, cache_key)
    if saved and time.time() - saved["album_catalog_verified_at"] < _ARTIST_CATALOG_TTL:
        return saved
    try:
        album = server.ytmusic.get_album(album_id)
    except Exception:
        if saved:
            return saved
        raise
    album_thumbnail = server.extract_thumbnail(album)
    album_artist = server.extract_artist(album)
    tracks = []

    for entry in album.get("tracks", []):
        video_id = entry.get("videoId")
        if not video_id:
            continue
        tracks.append({
            "id": video_id,
            "title": entry.get("title"),
            "duration": server.parse_duration_seconds(
                entry.get("duration_seconds")
                or entry.get("duration")
                or entry.get("length")
            ),
            "thumbnail": server.extract_thumbnail(entry) or album_thumbnail,
            "channel": artist_credit(server.extract_artist(entry), album_artist),
            "videoId": video_id,
            "album": album.get("title"),
            "album_title": album.get("title"),
            "album_id": album_id,
            "year": album.get("year") or "",
            "release_date": entry.get("releaseDate") or entry.get("release_date")
            or album.get("releaseDate") or album.get("release_date") or "",
            "views": entry.get("views"),
        })

    payload = {
        "status": "success",
        "id": album_id,
        "title": album.get("title"),
        "artist": album_artist,
        "thumbnail": album_thumbnail,
        "year": album.get("year") or "",
        "release_date": album.get("releaseDate") or album.get("release_date") or "",
        "track_count": len(tracks),
        "views": album.get("views"),
        "tracks": tracks,
    }
    return _persist_album_details(server, cache_key, payload)


def _saved_album_details(server, album_id):
    if not album_id:
        return None
    try:
        connection = open_recommendation_store_connection(server)
        try:
            rows = connection.execute(
                "SELECT e.payload_json FROM catalog_entity_aliases a "
                "JOIN catalog_entities e ON e.entity_type=a.entity_type AND e.entity_key=a.entity_key "
                "WHERE a.alias_key=? AND a.entity_type='album'",
                (search_query_key(f"ytmusic album {album_id}"),),
            ).fetchall()
        finally:
            connection.close()
        for row in rows:
            payload = json.loads(row[0])
            if (payload.get("id") == album_id and payload.get("album_catalog_verified_at")
                    and any(verified_playback_source(track) for track in payload.get("tracks", []))):
                return {**payload, "catalog_saved": True}
    except Exception as exc:
        _LOG.warning("Stored album catalog unavailable (%s)", type(exc).__name__)
    return None
