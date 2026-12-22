from __future__ import annotations

from collections import Counter
from contextlib import contextmanager
from contextvars import ContextVar
from copy import deepcopy
from concurrent.futures import (
    ThreadPoolExecutor,
    TimeoutError as FuturesTimeoutError,
    as_completed,
)
from dataclasses import replace
from difflib import SequenceMatcher
import json
import html
from ..playback_policy import demand_driven as metadata_discovery
import re
import time
from threading import Lock
from typing import Any, Dict, Iterable, List, Tuple

from ..domain.catalog import catalog_thumbnail_url, normalized_track_payload, normalize_album_title, normalize_artist_name, normalize_track_title
from ..recommend.feature_store import load_catalog_feature, store_catalog_feature
from ..recommend.store_runtime import (
    open_recommendation_store_connection,
    open_recommendation_store_connection_without_init,
    pack_catalog_payload,
)
from ..recommend.turso_store import turso_store_url
from ..search.intelligence import catalog_entity_key, infer_source_identity
from .config import POPULAR_RADIO_CARD_MIN_TRACKS, POPULAR_RADIO_CARD_TARGET_TRACKS
from .enrichment import MaterializedCandidateSupply
from .schema import TasteProfile
from .structured_providers import CanonicalRecording, configured_provider_value


_YOUTUBE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
_PROVIDER_HEALTH_KEY = "youtube_stream_verification"
_BLOCKED_TTL_SECONDS = 30 * 60
_FORMAT_UNAVAILABLE_TTL_SECONDS = 5 * 60
_TRANSIENT_RETRY_SECONDS = 15 * 60
_VERIFIED_TTL_SECONDS = 14 * 24 * 60 * 60
_LOOKUP_RETRY_SECONDS = 24 * 60 * 60
_EMPTY_LOOKUP_RETRY_SECONDS = 30 * 60
_LOOKUP_PROVIDER = "youtube_lookup"
_LOOKUP_SOURCE_ID = "exact_recording"
_MIN_ADAPTIVE_VERIFICATIONS = 8
_MAX_ADAPTIVE_VERIFICATIONS = 16
_MAX_VERIFICATION_WORKERS = 4
_FORMAT_FAILURE_CIRCUIT_THRESHOLD = 3
_SOURCE_MATCH_VERSION = "source-match-v2"
_source_batch = ContextVar("catalog_source_batch", default=None)
_NON_STUDIO_TAGS = {
    "acoustic", "cover", "demo", "instrumental", "karaoke", "live", "remix", "tribute",
}
_POOL_PRIORITY = {
    "similarity": 0,
    "artist_graph": 1,
    "profile_spine": 2,
    "genre_mood": 3,
    "collaborative": 4,
    "popularity": 5,
}


def _text(value: Any) -> str:
    return " ".join(str(value or "").strip().split())


def _json_loads(value: Any) -> Dict[str, Any]:
    if isinstance(value, dict):
        return dict(value)
    try:
        parsed = json.loads(str(value or "{}"))
    except Exception:
        return {}
    return dict(parsed) if isinstance(parsed, dict) else {}


def _recording_key(item: Dict[str, Any]) -> str:
    canonical = _text(item.get("canonical_entity_id"))
    if canonical:
        return canonical.removeprefix("track:")
    return catalog_entity_key("track", item)


def _track_key(item: Dict[str, Any]) -> str:
    mbid = _text(item.get("musicbrainz_recording_id") or item.get("recording_mbid"))
    if mbid:
        return f"recording:{mbid}"
    key = _recording_key(item)
    if key.startswith("musicbrainz:recording:"):
        return f"recording:{key.removeprefix('musicbrainz:recording:')}"
    if key.startswith("recording:"):
        return key
    return f"recording:{key}" if key else ""


def _artist(item: Dict[str, Any]) -> str:
    value = item.get("artist") or item.get("artist_name") or item.get("channel")
    if isinstance(value, dict):
        value = value.get("name") or value.get("title")
    if not value:
        for entry in item.get("artists") or []:
            if isinstance(entry, dict):
                value = entry.get("name") or entry.get("title")
            elif entry:
                value = entry
            if value:
                break
    return _text(value)


def _duration(value: Any) -> int:
    if isinstance(value, (int, float)):
        number = int(value)
        return number // 1000 if number > 10000 else max(number, 0)
    text = _text(value)
    if text.startswith("PT"):
        match = re.fullmatch(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", text)
        if match:
            return int(match.group(1) or 0) * 3600 + int(match.group(2) or 0) * 60 + int(match.group(3) or 0)
    if ":" in text:
        try:
            total = 0
            for part in text.split(":"):
                total = total * 60 + int(part)
            return total
        except ValueError:
            return 0
    return int(text) if text.isdigit() else 0


def _source_rank(source: Dict[str, Any]) -> Tuple[int, float, float, float]:
    authority = _text(source.get("authority")).casefold()
    authority_rank = {
        "official": 5,
        "official_artist_channel": 5,
        "topic": 4,
        "label": 4,
        "vevo": 4,
        "verified_catalog": 3,
        "album_relation": 3,
        "trusted_match": 2,
    }.get(authority, 1)
    return (
        authority_rank,
        float(source.get("identity_confidence") or source.get("confidence") or 0.0),
        float(source.get("duration_match_score") or 0.0),
        float(source.get("verified_at") or 0.0),
    )


def _version_tags(*values: Any) -> set[str]:
    text = " ".join(_text(value).casefold() for value in values if _text(value))
    patterns = {
        "live": r"\b(live|concert|festival|unplugged)\b",
        "acoustic": r"\bacoustic\b",
        "demo": r"\b(demo|rehearsal|session)\b",
        "remix": r"\b(remix|mix edit|club mix)\b",
        "instrumental": r"\binstrumental\b",
        "karaoke": r"\bkaraoke\b",
        "cover": r"\bcover(?: version)?\b",
        "tribute": r"\btribute\b",
    }
    return {tag for tag, pattern in patterns.items() if re.search(pattern, text)}


def _version_is_compatible(
    recording: CanonicalRecording,
    source: Dict[str, Any],
) -> tuple[bool, set[str], set[str]]:
    expected = _version_tags(recording.title, recording.album)
    actual = _version_tags(source.get("title"), source.get("album"), source.get("channel"))
    expected_special = expected & _NON_STUDIO_TAGS
    actual_special = actual & _NON_STUDIO_TAGS
    if expected_special:
        return (
            bool(expected_special & actual_special)
            and not bool(actual_special - expected_special),
            expected,
            actual,
        )
    return not actual_special, expected, actual


def playback_source_semantically_compatible(source: Dict[str, Any], canonical: Dict[str, Any] | None = None) -> bool:
    """Reject known wrong editions before a persisted source reaches playback."""

    if _text(source.get("source_match_version")) == _SOURCE_MATCH_VERSION:
        if source.get('match_compatible') is not True:
            return False
        if canonical and 'canonical_duration' in source:
            recording = CanonicalRecording.from_item(canonical)
            if (recording.duration_seconds and
                    _duration(source.get('canonical_duration')) != recording.duration_seconds):
                # A proof made before duration was known cannot certify a later
                # duration. Reuse the existing matcher, without provider I/O.
                return bool(_duration(source.get('duration')) and _match_source(recording, source))
        return True
    # Old rows only proved that a physical stream once resolved. They did not
    # prove that it represented this canonical recording, so force them back
    # through the current title/artist/version matcher on demand.
    return False


def _rematch_pending_source(
    recording: CanonicalRecording,
    source: Dict[str, Any],
) -> Dict[str, Any] | None:
    if not _text(source.get("title")) or not _text(source.get("channel")):
        return source if playback_source_semantically_compatible(source) else None
    return _match_source(recording, source)


@contextmanager
def catalog_source_batch():
    """Reuse SQLite catalog source reads within one Home refresh."""
    batch = _CatalogSourceBatch()
    token = _source_batch.set(batch)
    try:
        yield
    finally:
        _source_batch.reset(token)
        if batch.connection is not None:
            batch.connection.close()


class _CatalogSourceBatch:
    def __init__(self):
        self.connection = None
        self.server = None
        self.version = None
        self.records = {}

    def load(self, server, keys):
        if self.connection is None:
            self.connection = open_recommendation_store_connection(server)
            self.server = server
        elif self.server is not server:
            return None
        version = self.connection.execute("PRAGMA data_version").fetchone()[0]
        if self.version != version:
            self.records.clear()
            self.version = version
        missing = [key for key in keys if key not in self.records]
        loaded = _read_sources(self.connection, missing)
        results = {key: list(self.records.get(key, loaded.get(key, ()))) for key in keys}
        for key in missing[:max(0, 2048 - len(self.records))]:
            self.records[key] = results[key]
        return {key: deepcopy(values) for key, values in results.items() if values}


def _read_sources(connection, keys):
    output: Dict[str, List[Dict[str, Any]]] = {}
    for start in range(0, len(keys), 100):
        batch = keys[start : start + 100]
        placeholders = ",".join("?" for _ in batch)
        rows = connection.execute(
            f"""
            SELECT entity_key, source_provider, source_key, source_authority,
                   confidence, payload_json, updated_at
            FROM catalog_entity_sources
            WHERE entity_type = 'track' AND entity_key IN ({placeholders})
            """,
            batch,
        )
        for row in rows:
            output.setdefault(str(row["entity_key"]), []).append(
                {
                    **_json_loads(row["payload_json"]),
                    "provider": str(row["source_provider"] or "").lower(),
                    "source_id": str(row["source_key"] or ""),
                    "authority": str(row["source_authority"] or ""),
                    "confidence": float(row["confidence"] or 0.0),
                    "updated_at": float(row["updated_at"] or 0.0),
                }
            )
    return output


def _load_sources(server: Any, entity_keys: Iterable[str]) -> Dict[str, List[Dict[str, Any]]]:
    keys = list(dict.fromkeys(_text(value) for value in entity_keys if _text(value)))
    if not keys:
        return {}
    batch = _source_batch.get()
    if batch is not None and not turso_store_url():
        result = batch.load(server, keys)
        if result is not None:
            return result
    connection = open_recommendation_store_connection(server)
    try:
        return _read_sources(connection, keys)
    finally:
        connection.close()


def _store_sources(
    server: Any,
    sources: Iterable[Tuple[str, Dict[str, Any]]],
    *,
    store_initialized: bool = False,
) -> int:
    rows: Dict[Tuple[str, str, str], List[Any]] = {}
    now = time.time()
    for raw_entity_key, raw_source in sources:
        entity_key = _text(raw_entity_key)
        source = dict(raw_source or {})
        provider = _text(source.get("provider")).casefold()
        source_id = _text(source.get("source_id"))
        if not entity_key or not provider or not source_id:
            continue
        payload = {
            **source,
            "provider": provider,
            "source_id": source_id,
            "updated_at": now,
        }
        rows[(entity_key, provider, source_id)] = [
            entity_key,
            provider,
            source_id,
            _text(source.get("authority")) or "trusted_match",
            float(source.get("identity_confidence") or source.get("confidence") or 0.0),
            json.dumps(payload, ensure_ascii=False, sort_keys=True),
            now,
        ]
    if not rows:
        return 0
    connection = (
        open_recommendation_store_connection_without_init(server)
        if store_initialized
        else open_recommendation_store_connection(server)
    )
    try:
        source_keys = list(rows)
        existing: Dict[Tuple[str, str, str], Dict[str, Any]] = {}
        for start in range(0, len(source_keys), 100):
            batch = source_keys[start : start + 100]
            placeholders = ",".join("(?,?,?)" for _ in batch)
            for current in connection.execute(
                f"""
                WITH requested(entity_key, source_provider, source_key) AS
                    (VALUES {placeholders})
                SELECT s.entity_key, s.source_provider, s.source_key, s.payload_json
                FROM requested r CROSS JOIN catalog_entity_sources s
                WHERE s.entity_type = 'track' AND s.entity_key = r.entity_key
                  AND s.source_provider = r.source_provider AND s.source_key = r.source_key
                """,
                [value for key in batch for value in key],
            ).fetchall():
                existing[
                    (
                        str(current["entity_key"]),
                        str(current["source_provider"]),
                        str(current["source_key"]),
                    )
                ] = _json_loads(current["payload_json"])
        now = time.time()
        for key, values in list(rows.items()):
            current = existing.get(key) or {}
            current_state = _text(current.get("verification_state"))
            incoming = json.loads(values[5])
            incoming_state = _text(incoming.get("verification_state"))
            if (
                current_state == "verified"
                and incoming_state not in {"verified", "identity_mismatch"}
            ):
                # Rediscovery may improve metadata, but it must not erase the
                # proof that this exact provider source already resolved.
                for field in (
                    "verification_state",
                    "verified_at",
                    "verification_method",
                ):
                    if current.get(field) is not None:
                        incoming[field] = current[field]
                values[5] = json.dumps(
                    incoming,
                    ensure_ascii=False,
                    sort_keys=True,
                )
                incoming_state = "verified"
            terminal_unavailable = _source_is_terminal(current)
            blocked_until_retry = (
                _source_retry_at(current) > now
            )
            if (
                incoming_state in {"", "pending"}
                and (terminal_unavailable or blocked_until_retry)
            ):
                rows.pop(key, None)
        if not rows:
            return 0
        for values in rows.values():
            values[5] = pack_catalog_payload(values[5])
        connection.executemany(
            """
            INSERT INTO catalog_entity_sources(
                entity_type, entity_key, source_provider, source_key,
                source_authority, confidence, payload_json, updated_at
            ) VALUES ('track', ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(entity_type, entity_key, source_provider, source_key) DO UPDATE SET
                source_authority = excluded.source_authority,
                confidence = max(catalog_entity_sources.confidence, excluded.confidence),
                payload_json = excluded.payload_json,
                updated_at = excluded.updated_at
            """,
            list(rows.values()),
        )
        connection.commit()
    finally:
        connection.close()
    return len(rows)


def catalog_match(sources, item):
    """A matching recording can be offered without claiming a playable stream."""
    if not item or not _text(item.get("title")) or not _artist(item):
        return None
    recording = CanonicalRecording.from_item(item)
    matches = []
    for row in sources:
        if (row.get("provider") != "youtube" or _source_is_terminal(row)
                or not _YOUTUBE_ID_RE.fullmatch(_text(row.get("source_id")))
                or (row.get("failure_diagnostics") or {}).get("provider_reason") == "private_video"):
            continue
        match = _match_source(recording, row)
        if not match:
            continue
        if (match["authority"] == "user_upload" and (
                match["title_match_score"] < .95 or match["artist_match_score"] < .92
                or match["duration_match_score"] < .8)):
            continue
        matches.append({**match, "verification_state": "matched", "verified_at": 0})
    return max(matches, key=_source_rank, default=None)


def _catalog_source(sources, item):
    verified = _verified_source(sources, item)
    if verified or not metadata_discovery():
        return verified
    return catalog_match(sources, item)


def _verified_source(
    sources: Iterable[Dict[str, Any]],
    item: Dict[str, Any] | None = None,
) -> Dict[str, Any] | None:
    now = time.time()
    verified = [
        source
        for source in sources
        if source.get("verification_state") == "verified"
        and now - float(source.get("verified_at") or 0.0) <= _VERIFIED_TTL_SECONDS
    ]
    if item and _text(item.get("title")) and _artist(item):
        recording = CanonicalRecording.from_item(item)
        compatible: List[Dict[str, Any]] = []
        for source in verified:
            if not _text(source.get("title")) or not _text(source.get("channel")):
                if playback_source_semantically_compatible(source, item):
                    compatible.append(source)
                continue
            match = _match_source(recording, source)
            if match is not None:
                compatible.append({**source, **match, "verification_state": "verified"})
        verified = compatible
    return max(verified, key=_source_rank) if verified else None


def _source_retry_at(source: Dict[str, Any]) -> float:
    # Admission pressure says nothing about the source. Recover legacy rows
    # without a migration or extending their mistaken cooldown.
    if source.get("failure_reason") == "preparation_busy":
        return 0.0
    retry_at = float(source.get("retry_at") or 0.0)
    # Old generic resolver failures were incorrectly persisted as terminal.
    if source.get("verification_state") == "unavailable" and source.get("failure_reason") in {
        "stream_failed", "format_unavailable", "source_blocked",
    }:
        return retry_at or float(source.get("last_failure_at") or 0.0) + _TRANSIENT_RETRY_SECONDS
    return retry_at


def _source_is_terminal(source: Dict[str, Any]) -> bool:
    return source.get("verification_state") == "unavailable" and source.get("failure_reason") not in {
        "stream_failed", "format_unavailable", "source_blocked", "preparation_busy",
    }


def _source_can_verify(source: Dict[str, Any], *, now: float) -> bool:
    state = source.get("verification_state")
    return state == "pending" or (
        state == 'verified'
        and now - float(source.get('verified_at') or 0) >= _VERIFIED_TTL_SECONDS - 24*60*60
        and _source_retry_at(source) <= now
    ) or (
        state in {"temporarily_blocked", "unavailable"}
        and not _source_is_terminal(source)
        and _source_retry_at(source) <= now
    )


def _lookup_is_deferred(sources: Iterable[Dict[str, Any]], *, now: float) -> bool:
    return any(
        source.get("provider") == _LOOKUP_PROVIDER
        and source.get("source_id") == _LOOKUP_SOURCE_ID
        and float(source.get("retry_at") or 0.0) > now
        for source in sources
    )


def _lookup_no_match_is_deferred(
    sources: Iterable[Dict[str, Any]],
    *,
    now: float,
) -> bool:
    """Whether a prior empty lookup is still cooling down.

    Enumerated lookups may have pending source candidates that still need
    verification, so only an explicit no-match marker is excluded from a new
    bounded shortlist.
    """

    rows = list(sources)
    # A source learned after an empty lookup must still reach verification.
    # Semantic rematching remains the responsibility of the verifier below.
    if any(source.get("provider") == "youtube"
           and _source_can_verify(source, now=now)
           for source in rows):
        return False
    youtube_sources = [source for source in rows if source.get("provider") == "youtube"]
    if youtube_sources and all(
        _source_is_terminal(source) or _source_retry_at(source) > now
        for source in youtube_sources
    ) and _lookup_is_deferred(rows, now=now):
        return True
    return any(
        source.get("provider") == _LOOKUP_PROVIDER
        and source.get("source_id") == _LOOKUP_SOURCE_ID
        and source.get("verification_state") == "no_match"
        and float(source.get("retry_at") or 0.0) > now
        for source in rows
    )


def _lookup_marker(candidates: Iterable[Dict[str, Any]]) -> Dict[str, Any]:
    source_ids = list(
        dict.fromkeys(
            _text(source.get("source_id"))
            for source in candidates
            if _text(source.get("source_id"))
        )
    )
    now = time.time()
    return {
        "provider": _LOOKUP_PROVIDER,
        "source_id": _LOOKUP_SOURCE_ID,
        "authority": "canonical_resolution",
        "verification_state": "enumerated" if source_ids else "no_match",
        "returned_source_ids": source_ids,
        "attempted_at": now,
        "retry_at": now
        + (_LOOKUP_RETRY_SECONDS if source_ids else _EMPTY_LOOKUP_RETRY_SECONDS),
    }


def _provider_is_blocked(server: Any) -> bool:
    payload = load_catalog_feature(
        server,
        entity_type="playback_provider_health",
        entity_key=_PROVIDER_HEALTH_KEY,
    ) or {}
    return (
        payload.get("state")
        in {"temporarily_blocked", "temporarily_unavailable"}
        and float(payload.get("retry_at") or 0.0) > time.time()
    )


def youtube_background_resolution_blocked(server: Any) -> bool:
    """Shared circuit for automatic verification and stream warming only."""

    return _provider_is_blocked(server)


_next_probe_lock = Lock()


def admit_next_track_probe(server: Any) -> bool:
    """Allow one immediate successor per minute during a soft shared outage.

    The claim is local to this API process. Never reset the discovery circuit
    or a recording's failure cache just because a queue is advancing.
    """
    health = load_catalog_feature(
        server, entity_type="playback_provider_health", entity_key=_PROVIDER_HEALTH_KEY,
    ) or {}
    if health.get("failure_reason") not in {"source_blocked", "format_unavailable"}:
        return False
    if time.time() - float(health.get("updated_at") or 0) < 30:
        return False
    with _next_probe_lock:
        now = time.monotonic()
        if now < getattr(server, "_next_track_probe_after", 0):
            return False
        server._next_track_probe_after = now + 60
        return True


def _set_provider_health(
    server: Any,
    *,
    blocked: bool,
    failures: int = 0,
    reason: str = "source_blocked",
) -> None:
    now = time.time()
    existing = load_catalog_feature(
        server,
        entity_type="playback_provider_health",
        entity_key=_PROVIDER_HEALTH_KEY,
    ) or {}
    store_catalog_feature(
        server,
        entity_type="playback_provider_health",
        entity_key=_PROVIDER_HEALTH_KEY,
        payload={
            **existing,
            "state": (
                "temporarily_unavailable"
                if blocked and reason == "format_unavailable"
                else "temporarily_blocked"
                if blocked
                else "available"
            ),
            "consecutive_blocked_failures": int(failures if blocked else 0),
            "failure_reason": reason if blocked else "",
            "retry_at": (
                now
                + (
                    _FORMAT_UNAVAILABLE_TTL_SECONDS
                    if reason == "format_unavailable"
                    else _BLOCKED_TTL_SECONDS
                )
                if blocked
                else 0.0
            ),
            "updated_at": now,
        },
        source_kind="playback_verification",
        confidence=1.0,
    )


def record_youtube_background_failures(
    server: Any,
    failures: Dict[str, Dict[str, Any]],
) -> None:
    blocked = sum(
        1
        for failure in (failures or {}).values()
        if isinstance(failure, dict) and failure.get("code") == "source_blocked"
    )
    if blocked:
        limited = any(
            (failure.get("diagnostics") or {}).get("http_status") == 429
            for failure in failures.values() if isinstance(failure, dict)
        )
        _set_provider_health(server, blocked=True, failures=blocked,
                             reason="rate_limited" if limited else "source_blocked")


_data_retry_at = 0.0


def _youtube_api_get(server: Any, endpoint: str, params: Dict[str, Any], *, timeout_seconds: float = 8) -> Dict[str, Any]:
    key = configured_provider_value("YOUTUBE_DATA_API_KEY")
    if not key:
        return {}
    global _data_retry_at
    if time.monotonic() < _data_retry_at:
        raise TimeoutError("YouTube metadata cooldown")
    response = server.upstream_http.get(
        f"https://www.googleapis.com/youtube/v3/{endpoint}",
        params={**params, "key": key},
        timeout=max(.05, min(8, timeout_seconds)),
    )
    if getattr(response, "status_code", None) == 429:
        delay = str(response.headers.get("Retry-After", ""))
        seconds = int(delay) if delay.isdecimal() and len(delay) < 9 else 60
        _data_retry_at = max(_data_retry_at, time.monotonic() + max(60, seconds))
    response.raise_for_status()
    payload = response.json()
    return dict(payload) if isinstance(payload, dict) else {}


def search_youtube_video_items(server: Any, query: str, *, deadline: float) -> List[Dict[str, Any]]:
    """Public metadata coverage only; never borrow a recording's performer."""
    from ..search.cache_runtime import lookup_search_result, store_search_result
    remaining = deadline - time.monotonic()
    if remaining <= .05 or not configured_provider_value("YOUTUBE_DATA_API_KEY"):
        return []
    if lookup_search_result("provider_health", "youtube_search_cooldown"):
        raise TimeoutError("Metadata provider cooldown")
    try:
        payload = _youtube_api_get(server, "search", {"part": "snippet", "q": query,
            "type": "video", "maxResults": 12}, timeout_seconds=min(1.5, remaining))
    except Exception as exc:
        status = int(getattr(getattr(exc, "response", None), "status_code", 0) or 0)
        if status in {429, 503}:
            store_search_result("provider_health", "youtube_search_cooldown", True, ttl_seconds=60)
        raise
    rows = []
    for item in payload.get("items") or []:
        source_id = _text((item.get("id") or {}).get("videoId"))
        snippet = item.get("snippet") or {}
        if not _YOUTUBE_ID_RE.fullmatch(source_id):
            continue
        thumbnails = snippet.get("thumbnails") or {}
        rows.append({"id": source_id, "videoId": source_id,
            "playback": {"provider": "youtube", "source_id": source_id},
            "title": html.unescape(_text(snippet.get("title"))), "channel": html.unescape(_text(snippet.get("channelTitle"))),
            "artist_id": _text(snippet.get("channelId")), "channel_id": _text(snippet.get("channelId")),
            "thumbnail": _text(((thumbnails.get("high") or thumbnails.get("medium") or {}).get("url"))),
            "provider": "youtube", "source_provider": "youtube", "source_authority": "user_upload",
            "result_type": "video", "search_provider_kind": "videos"})
    return rows


def _youtube_metadata(server: Any, video_ids: Iterable[str]) -> List[Dict[str, Any]]:
    ids = [value for value in dict.fromkeys(video_ids) if _YOUTUBE_ID_RE.fullmatch(value)]
    if not ids:
        return []
    payload = _youtube_api_get(
        server,
        "videos",
        {"part": "snippet,contentDetails,status", "id": ",".join(ids[:50])},
    )
    output: List[Dict[str, Any]] = []
    for row in payload.get("items") or []:
        snippet = row.get("snippet") or {}
        status = row.get("status") or {}
        if status.get("privacyStatus") not in {None, "public"} or status.get("uploadStatus") not in {None, "processed"}:
            if metadata_discovery():
                output.append({"source_id": _text(row.get("id")), "excluded": True})
            continue
        output.append(
            {
                "source_id": _text(row.get("id")),
                "title": _text(snippet.get("title")),
                "channel": _text(snippet.get("channelTitle")),
                "channel_id": _text(snippet.get("channelId")),
                "duration": _duration((row.get("contentDetails") or {}).get("duration")),
                "thumbnail": (((snippet.get("thumbnails") or {}).get("high") or {}).get("url") or ""),
            }
        )
    return output


def _youtube_channel_thumbnails(
    server: Any,
    channel_ids: Iterable[str],
) -> Dict[str, str]:
    ids = [
        value
        for value in dict.fromkeys(_text(value) for value in channel_ids)
        if value
    ][:50]
    if not ids:
        return {}
    payload = _youtube_api_get(
        server,
        "channels",
        {"part": "snippet", "id": ",".join(ids)},
    )
    output: Dict[str, str] = {}
    for row in payload.get("items") or []:
        if not isinstance(row, dict):
            continue
        snippet = row.get("snippet") or {}
        thumbnails = snippet.get("thumbnails") or {}
        thumbnail = (
            (thumbnails.get("high") or {}).get("url")
            or (thumbnails.get("medium") or {}).get("url")
            or (thumbnails.get("default") or {}).get("url")
            or ""
        )
        channel_id = _text(row.get("id"))
        if channel_id and thumbnail:
            output[channel_id] = _text(thumbnail)
    return output


def _artist_browse_ids(source: Dict[str, Any]) -> List[str]:
    raw = source.get("artist_browse_ids") or []
    if isinstance(raw, str):
        raw = [raw]
    return list(
        dict.fromkeys(
            _text(value)
            for value in raw
            if _text(value)
        )
    )


def _match_source(recording: CanonicalRecording, source: Dict[str, Any]) -> Dict[str, Any] | None:
    if source.get("excluded"):
        return None
    version_compatible, expected_tags, actual_tags = _version_is_compatible(recording, source)
    if not version_compatible:
        return None
    wanted_title = normalize_track_title(recording.title)
    actual_title = normalize_track_title(source.get("title"))
    wanted_artist = normalize_artist_name(recording.artist)
    actual_artist = normalize_artist_name(source.get("channel"))
    catalog_artist = normalize_artist_name(source.get("catalog_artist"))
    title_score = SequenceMatcher(None, wanted_title, actual_title).ratio() if wanted_title and actual_title else 0.0
    artist_score = SequenceMatcher(None, wanted_artist, actual_artist).ratio() if wanted_artist and actual_artist else 0.0
    if wanted_artist and actual_artist and (wanted_artist in actual_artist or actual_artist in wanted_artist):
        artist_score = max(artist_score, 0.92)
    if wanted_artist and catalog_artist:
        catalog_artist_score = SequenceMatcher(None, wanted_artist, catalog_artist).ratio()
        if wanted_artist in catalog_artist or catalog_artist in wanted_artist:
            catalog_artist_score = max(catalog_artist_score, 0.96)
        artist_score = max(artist_score, catalog_artist_score)
    duration_score = 0.5
    actual_duration = _duration(source.get("duration"))
    if recording.duration_seconds and actual_duration:
        delta = abs(recording.duration_seconds - actual_duration)
        if delta > max(20, int(recording.duration_seconds * 0.12)):
            return None
        duration_score = 1.0 if delta <= 5 else 0.8 if delta <= 12 else 0.65
    wanted_album = normalize_album_title(recording.album)
    actual_album = normalize_album_title(source.get("album"))
    album_score = (
        SequenceMatcher(None, wanted_album, actual_album).ratio()
        if wanted_album and actual_album
        else 0.5
    )
    identity = infer_source_identity(
        {
            "id": source.get("source_id"),
            "videoId": source.get("source_id"),
            "title": source.get("title"),
            "channel": source.get("channel"),
            "provider": "youtube",
            "channel_id": source.get("channel_id") or source.get("channel"),
        }
    )
    authority = _text(identity.get("authority")) or "user_upload"
    if authority == "user_upload" and source.get("ytmusic_catalog") is True:
        authority = "verified_catalog"
    confidence = title_score * 0.5 + artist_score * 0.3 + duration_score * 0.15 + album_score * 0.05
    if title_score < 0.78 or artist_score < 0.78 or confidence < 0.76:
        return None
    return {
        **source,
        "provider": "youtube",
        "authority": authority,
        "identity_confidence": round(confidence, 4),
        "title_match_score": round(title_score, 4),
        "artist_match_score": round(artist_score, 4),
        "duration_match_score": round(duration_score, 4),
        "album_match_score": round(album_score, 4),
        "source_match_version": _SOURCE_MATCH_VERSION,
        "match_compatible": True,
        "canonical_title": recording.title,
        "canonical_artist": recording.artist,
        "canonical_album": recording.album,
        "canonical_duration": recording.duration_seconds,
        "canonical_version_tags": sorted(expected_tags),
        "source_version_tags": sorted(actual_tags),
        "verification_state": "pending",
    }


def _ytmusic_song_source(server: Any, source_id: str) -> Dict[str, Any]:
    """Read provider-owned identity fields for one physical source hint."""

    try:
        payload = server.ytmusic.get_song(source_id) or {}
    except Exception:
        return {}
    details = payload.get("videoDetails") or {}
    if not isinstance(details, dict):
        return {}
    thumbnails = (details.get("thumbnail") or {}).get("thumbnails") or []
    return {
        "source_id": source_id,
        "title": _text(details.get("title")),
        "channel": _text(details.get("author")),
        "channel_id": _text(details.get("channelId")),
        "catalog_artist": _text(details.get("author")),
        "duration": _duration(details.get("lengthSeconds")),
        "thumbnail": _text(
            next(
                (
                    entry.get("url")
                    for entry in reversed(thumbnails)
                    if isinstance(entry, dict) and _text(entry.get("url"))
                ),
                "",
            )
        ),
        "ytmusic_catalog": True,
    }


def _enumerate_youtube_sources(server: Any, item: Dict[str, Any], *,
                               distinguish_failures: bool = False,
                               allow_video_search: bool = True) -> List[Dict[str, Any]]:
    lookup_failed = False
    recording = CanonicalRecording.from_item(item)
    if not recording.title or not recording.artist:
        return []
    query = f"{recording.title} {recording.artist}"
    direct_id = _text(
        item.get("playable_source_id")
        or item.get("videoId")
        or item.get("video_id")
        or item.get("id")
    )
    direct_provider = _text(
        item.get("source_provider") or item.get("provider")
    ).casefold()
    video_ids: List[str] = []
    ytmusic_evidence: Dict[str, Dict[str, Any]] = {}
    if (
        direct_provider in {"ytmusic", "youtube", "youtube_music"}
        and _YOUTUBE_ID_RE.fullmatch(direct_id)
    ):
        video_ids.append(direct_id)
        ytmusic_evidence[direct_id] = {
            **({} if metadata_discovery() else _ytmusic_song_source(server, direct_id)),
            "catalog_artist": recording.artist,
            "album": _text(item.get("album") or item.get("album_title")),
            "album_id": _text(item.get("album_id")),
            "ytmusic_catalog": True,
        }
    try:
        raw = server.ytmusic.search(query, filter="songs", limit=8) or []
    except Exception:
        lookup_failed = True
        raw = []
    for row in raw:
        if not isinstance(row, dict):
            continue
        video_id = _text(row.get("videoId") or row.get("id"))
        if not video_id:
            continue
        video_ids.append(video_id)
        artists = [entry for entry in row.get("artists") or [] if isinstance(entry, dict)]
        album = row.get("album") if isinstance(row.get("album"), dict) else {}
        ytmusic_evidence[video_id] = {
            "source_id": video_id,
            "title": _text(row.get("title")),
            "channel": _text(
                ", ".join(
                    _text(entry.get("name"))
                    for entry in artists
                    if _text(entry.get("name"))
                )
            )
            or _artist(row),
            "catalog_artist": _text(
                ", ".join(_text(entry.get("name")) for entry in artists if _text(entry.get("name")))
            ),
            "artist_browse_ids": [
                _text(entry.get("id") or entry.get("browseId"))
                for entry in artists
                if _text(entry.get("id") or entry.get("browseId"))
            ],
            "album": _text(album.get("name") or album.get("title")),
            "album_id": _text(album.get("id") or album.get("browseId")),
            "duration": _duration(
                row.get("duration_seconds")
                or row.get("duration")
                or row.get("length")
            ),
            "thumbnail": _text(
                next(
                    (
                        entry.get("url")
                        for entry in reversed(row.get("thumbnails") or [])
                        if isinstance(entry, dict) and _text(entry.get("url"))
                    ),
                    "",
                )
            ),
            "ytmusic_video_type": _text(row.get("videoType")),
            "ytmusic_catalog": bool(
                album
                or any(_text(entry.get("id") or entry.get("browseId")) for entry in artists)
                or _text(row.get("videoType")).startswith("MUSIC_VIDEO_TYPE_")
            ),
        }
    try:
        youtube_metadata = _youtube_metadata(server, video_ids)
    except Exception:
        lookup_failed = True
        youtube_metadata = []
    metadata_by_id = {
        _text(row.get("source_id")): dict(row)
        for row in youtube_metadata
        if _text(row.get("source_id"))
    }
    # YTMusic catalog rows remain useful identity evidence when the optional
    # YouTube Data API is not configured or temporarily unavailable. Stream
    # resolution is deferred until playback in metadata-only mode.
    metadata = [
        {
            **ytmusic_evidence.get(source_id, {}),
            **metadata_by_id.get(source_id, {}),
            **{
                key: value
                for key, value in ytmusic_evidence.get(source_id, {}).items()
                if key.startswith("ytmusic_")
                or key in {"catalog_artist", "artist_browse_ids", "album", "album_id"}
            },
        }
        for source_id in dict.fromkeys(video_ids)
        if (source_id in metadata_by_id or source_id in ytmusic_evidence)
        and not metadata_by_id.get(source_id, {}).get("excluded")
    ]
    matched = [source for source in (_match_source(recording, row) for row in metadata) if source]
    if not matched and allow_video_search and configured_provider_value("YOUTUBE_DATA_API_KEY"):
        try:
            search_payload = _youtube_api_get(
                server,
                "search",
                {
                    "part": "snippet",
                    "q": query,
                    "type": "video",
                    "videoCategoryId": "10",
                    "maxResults": 8,
                },
            )
            searched_ids = [
                _text((row.get("id") or {}).get("videoId"))
                for row in search_payload.get("items") or []
                if isinstance(row, dict)
            ]
            metadata = _youtube_metadata(server, searched_ids)
            matched = [source for source in (_match_source(recording, row) for row in metadata) if source]
        except Exception:
            lookup_failed = True
            matched = []
    if distinguish_failures and lookup_failed and not matched:
        raise SourcePreparationError("incomplete_catalog_lookup")
    matched.sort(key=_source_rank, reverse=True)
    return matched


class SourcePreparationError(RuntimeError):
    """A compatible recording exists, but verification could not finish."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


def resolve_user_requested_playback_source(
    server: Any,
    *,
    track_key: str,
    title: str = "",
    artist: str = "",
    album: str = "",
    duration: int = 0,
    source_id: str = "",
    source_provider: str = "youtube",
    foreground: bool = False,
) -> Dict[str, Any] | None:
    """Resolve one canonical recording for an explicit playback request.

    This is the synchronous, user-priority counterpart to bounded background
    supply verification. It never accepts a physical hint by ID alone: the
    provider metadata must match the requested recording and the stream must
    resolve before the source is persisted as verified.
    """

    normalized_key = _text(track_key)
    normalized_source_id = _text(source_id)
    normalized_provider = _text(source_provider).casefold()
    if normalized_provider in {"ytmusic", "youtube_music"}:
        normalized_provider = "youtube"
    is_canonical = normalized_key.startswith(
        ("recording:", "musicbrainz:recording:")
    )
    if not is_canonical:
        return None

    recording_id = normalized_key.removeprefix("recording:").removeprefix(
        "musicbrainz:recording:"
    )
    canonical_recording_id = (
        recording_id
        if not re.fullmatch(r"[0-9a-fA-F]{8}-[0-9a-fA-F-]{27,}", recording_id)
        else ""
    )
    item: Dict[str, Any] = {
        "track_key": normalized_key,
        "title": _text(title),
        "artist": _text(artist),
        "channel": _text(artist),
        "album": _text(album),
        "duration": _duration(duration),
        "musicbrainz_recording_id": recording_id if not canonical_recording_id else "",
        "canonical_entity_id": canonical_recording_id,
    }
    if normalized_provider == "youtube" and _YOUTUBE_ID_RE.fullmatch(
        normalized_source_id
    ):
        item.update(
            {
                "id": normalized_source_id,
                "videoId": normalized_source_id,
                "playable_source_id": normalized_source_id,
                "provider": "youtube",
                "source_provider": "youtube",
            }
        )

    entity_key = _recording_key(item)
    if not entity_key or not item["title"] or not item["artist"]:
        return None
    known_sources = _load_sources(server, [entity_key]).get(entity_key) or []
    existing = _verified_source(known_sources, item)
    if existing is not None:
        print(
            "[EBB:playback-source] "
            f"track={normalized_key} outcome=registry_verified "
            f"source={_text(existing.get('source_id')) or '-'}"
        )
        return existing

    # Reuse the identity discovered during browsing. Actual playback still
    # passes through the same cache and acquisition owner as a direct ID.
    matches = []
    if metadata_discovery():
        matches = sorted(
            (match for row in known_sources
             if (match := catalog_match([row], item)) is not None
             and (_source_retry_at(row) <= time.time() or (foreground and row.get("background_retryable")))),
            key=_source_rank, reverse=True,
        )
    candidates = matches or _enumerate_youtube_sources(server, item)
    if not candidates:
        print(
            "[EBB:playback-source] "
            f"track={normalized_key} outcome=no_compatible_source "
            f"hint={normalized_source_id or '-'}"
        )
        return None
    if not matches:
        _store_sources(server, [(entity_key, source) for source in candidates])
    rejected_ids = {
        _text(source.get("source_id"))
        for source in known_sources
        if _source_is_terminal(source)
        or (
            _source_retry_at(source) > time.time()
            and not (foreground and source.get('background_retryable'))
        )
    }
    temporary_failure = None
    for candidate in candidates[:4]:
        if _text(candidate.get("source_id")) in rejected_ids:
            continue
        verified, outcome = _verify_source(server, entity_key, candidate, foreground=foreground)
        if outcome == "preparation_busy":
            raise SourcePreparationError(outcome)
        if outcome in {"preparation_timeout", "stream_failed", "source_blocked"}:
            temporary_failure = outcome
        if (metadata_discovery() and outcome == "source_blocked"
                and ((verified or {}).get("failure_diagnostics") or {}).get("provider_reason") == "bot_verification"):
            # This is provider-wide. Do not reject the recording or try its other uploads.
            raise SourcePreparationError(outcome)
        if verified is not None:
            _store_sources(server, [(entity_key, verified)])
        if verified is not None and outcome in {
            "verified_cache",
            "verified_resolver",
        }:
            print(
                "[EBB:playback-source] "
                f"track={normalized_key} outcome={outcome} "
                f"source={_text(verified.get('source_id')) or '-'}"
            )
            return verified
    if temporary_failure:
        raise SourcePreparationError(temporary_failure)
    print(
        "[EBB:playback-source] "
        f"track={normalized_key} outcome=verification_failed "
        f"candidates={len(candidates[:4])}"
    )
    return None


def _verify_discovery_source(server, entity_key, source):
    # Enter the context inside the worker thread. Queue preparation and
    # listener-requested source resolution have their own admission rules.
    from ..api.stream_sources import discovery_lookup
    with discovery_lookup():
        return _verify_source(server, entity_key, source)


def _verify_source(server: Any, entity_key: str, source: Dict[str, Any], *,
                   foreground: bool = False) -> Tuple[Dict[str, Any] | None, str]:
    from ..api.stream_cache import get_stream_cache
    from ..api.stream_sources import CachedStreamFailure, can_retry_background_failure
    from ..api.stream_core_runtime import classify_stream_failure, get_stream_info, stream_failure_diagnostics

    source_id = _text(source.get("source_id"))
    now = time.time()
    cache = get_stream_cache(server)
    try:
        cached = cache.head(source_id) if cache.enabled else None
        if cached:
            verified = {
                **source,
                "verification_state": "verified",
                "verified_at": now,
                "verification_method": "stream_cache",
                "failure_reason": "",
                "failure_diagnostics": {},
                "last_failure_at": 0.0,
                "retry_at": 0.0,
            }
            return verified, "verified_cache"
        info = get_stream_info(server, source_id, background=not foreground)
        if not _text((info or {}).get("url")):
            raise RuntimeError("stream_url_missing")
        verified = {
            **source,
            "verification_state": "verified",
            "verified_at": now,
            "verification_method": "stream_resolver",
            "failure_reason": "",
            "failure_diagnostics": {},
            "last_failure_at": 0.0,
            "retry_at": 0.0,
        }
        return verified, "verified_resolver"
    except Exception as exc:
        failure = classify_stream_failure(exc)
        code = failure.get("code") or "stream_failed"
        if code == "preparation_busy":
            return None, "preparation_busy"
        blocked = code == "source_blocked"
        diagnostics = failure.get("diagnostics") or stream_failure_diagnostics(exc)
        # An owner can make a private upload public later. Keep the track on
        # the existing retry schedule without retrying within a play attempt.
        transient = code != "video_unavailable" or diagnostics.get("provider_reason") == "private_video"
        failed = {
            **source,
            "background_retryable": (
                not foreground and can_retry_background_failure(code, diagnostics)
                and (not isinstance(exc, CachedStreamFailure) or bool(exc.payload.get('background')))
            ),
            "verification_state": "temporarily_blocked" if transient else "unavailable",
            "last_failure_at": now,
            "failure_reason": failure.get("code") or "stream_failed",
            "failure_diagnostics": diagnostics,
            "retry_at": now + (_BLOCKED_TTL_SECONDS if blocked else
                               _FORMAT_UNAVAILABLE_TTL_SECONDS if code == "format_unavailable"
                               else _TRANSIENT_RETRY_SECONDS) if transient else 0.0,
        }
        return failed, (
            "source_blocked"
            if blocked
            else str(failure.get("code") or "unavailable")
        )


def _apply_source(item: Dict[str, Any], source: Dict[str, Any]) -> Dict[str, Any]:
    source_id = _text(source.get("source_id"))
    track_key = _track_key(item)
    authority = _text(source.get("authority")) or "trusted_match"
    artist_ids = _artist_browse_ids(source)
    artist_id = _text(
        item.get("artist_id")
        or item.get("artistId")
        or item.get("artist_browse_id")
        or (artist_ids[0] if artist_ids else "")
        or (
            source.get("channel_id")
            if authority in {"official_artist_channel", "topic", "vevo"}
            else ""
        )
    )
    return normalized_track_payload({
        **dict(item),
        "id": source_id,
        "videoId": source_id,
        "track_key": track_key,
        "canonical_entity_id": _recording_key(item),
        "playable_source_id": source_id,
        "provider": "youtube",
        "source_provider": "youtube",
        "source_authority": "official" if authority in {"official_artist_channel", "vevo"} else authority,
        "source_identity_authority": authority,
        "source_resolution_confidence": float(source.get("identity_confidence") or source.get("confidence") or 0.0),
        "thumbnail": _text(item.get("thumbnail") or source.get("thumbnail"))
        or f"https://i.ytimg.com/vi/{source_id}/hqdefault.jpg",
        "artwork_source_urls": [
            *(item.get("artwork_source_urls") or []),
            item.get("thumbnail"),
            source.get("thumbnail"),
            *(source.get("thumbnails") or []),
        ],
        "channel": _text(item.get("channel") or source.get("channel")),
        "artist_id": artist_id,
        "artist_thumbnail": _text(
            item.get("artist_thumbnail") or source.get("artist_thumbnail")
        ),
        "playable": True,
        "playback": {
            "provider": "youtube",
            "source_id": source_id,
            "authority": authority,
            "verified_at": float(source.get("verified_at") or 0),
            **({"identity_matched": True} if source.get("verification_state") == "matched" else {}),
        },
    })


def _shortlist(
    supply: MaterializedCandidateSupply,
    taste: TasteProfile,
    verified_by_key: Dict[str, Dict[str, Any]],
    *,
    limit: int,
    rejection_counts: Dict[str, int] | None = None,
    source_registry_by_key: Dict[str, List[Dict[str, Any]]] | None = None,
    now: float | None = None,
) -> List[Tuple[str, str, Dict[str, Any]]]:
    history_keys = {_recording_key(item) for item in taste.full_history_tracks if isinstance(item, dict)}
    rejected = rejection_counts if rejection_counts is not None else {}
    registry = source_registry_by_key or {}
    current_time = time.time() if now is None else float(now)
    deferred_keys: set[str] = set()

    def lookup_cooling_down(key: str) -> bool:
        deferred = _lookup_no_match_is_deferred(
            registry.get(key) or [],
            now=current_time,
        )
        if deferred:
            deferred_keys.add(key)
            rejected["lookup_cooldown"] = len(deferred_keys)
        return deferred

    queues: Dict[str, List[Tuple[Tuple[int, float, float, str], str, Dict[str, Any]]]] = {}

    def verification_rank(item: Dict[str, Any], key: str) -> Tuple[int, float, float, str] | None:
        if not _text(item.get("title")) or not _artist(item):
            rejected["missing_identity"] = rejected.get("missing_identity", 0) + 1
            return None
        authority = _text(item.get("source_authority")).casefold()
        if authority == "search_only":
            rejected["search_only"] = rejected.get("search_only", 0) + 1
            return None
        feedback = _text(item.get("negative_feedback_state")).casefold()
        if feedback in {"hidden", "removed", "hard_suppressed"}:
            rejected["negative_feedback"] = rejected.get("negative_feedback", 0) + 1
            return None

        canonical_quality = 0.0
        if _text(item.get("musicbrainz_recording_id") or item.get("recording_mbid")):
            canonical_quality += 4.0
        elif _text(item.get("isrc")):
            canonical_quality += 3.0
        if _duration(item.get("duration") or item.get("duration_seconds") or item.get("duration_ms")):
            canonical_quality += 1.0
        if _text(item.get("year") or item.get("release_year") or item.get("date")):
            canonical_quality += 0.5
        if _text(item.get("language")) not in {"", "unknown"}:
            canonical_quality += 0.5
        relation_score = float(item.get("relationship_score") or item.get("listen_count") or 0.0)
        return (1 if key in history_keys else 0, -canonical_quality, -relation_score, key)

    # Spend the bounded proof budget on albums eligible for this listener
    # before unrelated retained metadata, using composition's same relationship
    # evidence. This changes verification order, never proof/admission rules.
    from .ranking import _album_taste_relation, _history_track_ids
    from .schema import DiscoveryCandidate, composition_facts
    related_albums: set[int] = set()
    with composition_facts():
        album_history = _history_track_ids(taste)
        for index, album in enumerate(supply.pools.get("album") or []):
            if taste.is_cold_start or _album_taste_relation(
                DiscoveryCandidate(dict(album), "album", item_type="album"),
                dict(album), taste, history_ids=album_history,
            )[0]:
                related_albums.add(index)
    played_artists = {
        _text(name).casefold()
        for name in [*taste.listened_artists, *taste.top_artists]
        if _text(name)
    }
    played_artists.update(
        _artist(track).casefold()
        for track in [
            *taste.full_history_tracks, *taste.recent_tracks, *taste.last_played_tracks,
            *taste.top_tracks, *taste.frequent_tracks,
        ]
        if isinstance(track, dict) and _artist(track)
    )
    album_groups = []
    radio_groups: Dict[str, List[Dict[str, Any]]] = {}
    radio_group_order: Dict[str, int] = {}
    for pool, items in supply.pools.items():
        if pool == "album":
            for album_index, album in enumerate(items or []):
                canonical_tracks = [
                    item
                    for item in album.get("canonical_tracks") or []
                    if isinstance(item, dict)
                ]
                canonical_count = max(len(canonical_tracks), int(album.get('canonical_track_count') or 0))
                required = (
                    canonical_count
                    if canonical_count < 6
                    else max(6, int(canonical_count * 0.8 + 0.999))
                )
                verified_count = sum(
                    _recording_key(item) in verified_by_key for item in canonical_tracks
                )
                missing = max(required - verified_count, 0)
                if not missing:
                    continue
                unresolved: List[
                    Tuple[Tuple[int, float, float, str], str, Dict[str, Any]]
                ] = []
                for item in canonical_tracks:
                    if not isinstance(item, dict):
                        continue
                    key = _recording_key(item)
                    if not key or key in verified_by_key or lookup_cooling_down(key):
                        continue
                    rank = verification_rank(item, key)
                    if rank is not None:
                        unresolved.append((rank, key, item))
                unresolved.sort(key=lambda row: row[0])
                if unresolved:
                    artist_key = _artist(album).casefold()
                    album_groups.append((int(album_index not in related_albums), missing, album_index,
                                         artist_key, artist_key in played_artists, unresolved))
            continue
        if pool == "radio_artist_catalog":
            for item in items or []:
                if not isinstance(item, dict):
                    continue
                seed_names = list(item.get("radio_seed_artists") or [])
                if item.get("radio_seed_artist"):
                    seed_names.append(item.get("radio_seed_artist"))
                if not seed_names and item.get("related_to_artist"):
                    seed_names.append(item.get("related_to_artist"))
                for seed_name in dict.fromkeys(_text(value) for value in seed_names):
                    seed_key = seed_name.casefold()
                    if not seed_key:
                        continue
                    radio_group_order.setdefault(seed_key, len(radio_group_order))
                    radio_groups.setdefault(seed_key, []).append(item)
            continue
        queue = queues.setdefault(pool, [])
        for item in items or []:
            if not isinstance(item, dict):
                continue
            key = _recording_key(item)
            if not key or key in verified_by_key or lookup_cooling_down(key):
                continue
            rank = verification_rank(item, key)
            if rank is not None:
                queue.append((rank, key, item))
    for pool, queue in queues.items():
        queue.sort(key=lambda row: row[0])
        if pool == "similarity" and metadata_discovery() and limit >= 40:
            # Qualify one complete relationship mix before distributing
            # remaining slots over other artists. Keep the rank within each group.
            queue.sort(key=lambda row: not row[2].get("primary_radio"))
        if not pool.startswith("lane_"):
            continue

        def artist_in_theme(item: Dict[str, Any]) -> tuple[str, str]:
            return (_text(item.get("structured_tag")).casefold(), normalize_artist_name(_artist(item)))

        verified_items = {
            _recording_key(item): item for item in supply.pools[pool]
            if isinstance(item, dict) and _recording_key(item) in verified_by_key
        }
        artist_counts = Counter(artist_in_theme(item) for item in verified_items.values())
        diversified = []
        for row in queue:
            artist = artist_in_theme(row[2])
            diversified.append((artist_counts[artist], row))
            artist_counts[artist] += 1
        # Keep the existing rank within each pass across artists. Reused
        # proofs count towards the same artist's share on the next batch.
        diversified.sort(key=lambda entry: entry[0])
        queue[:] = [row for _, row in diversified]

    if album_groups:
        required_rows = []
        extra_rows = []
        funded_keys: set[str] = set()
        artist_counts: Dict[str, int] = {}
        last_familiar: bool | None = None
        album_reserve = min(16, max(POPULAR_RADIO_CARD_TARGET_TRACKS, max(int(limit), 0) // 6),
                            max(int(limit), 0))
        while album_groups:
            # First prefer eligible and completable releases, then alternate
            # familiar and discovery artists when both have useful work. A
            # group stays together so the budget can cross an album threshold.
            def group_rank(group: Any) -> Tuple[int, int, int, int, int, int, int]:
                unrelated, missing, index, artist_key, familiar, unresolved = group
                keys = {row[1] for row in unresolved}
                remaining = max(missing - len(keys & funded_keys), 0)
                completable = len(keys - funded_keys) >= remaining
                budget_left = max(album_reserve - len(required_rows), 0)
                return (unrelated, int(not completable),
                        int(bool(budget_left) and remaining > budget_left),
                        int(last_familiar is not None and familiar == last_familiar),
                        artist_counts.get(artist_key, 0), remaining, index)

            group = min(album_groups, key=group_rank)
            album_groups.remove(group)
            _unrelated, missing, _album_index, artist_key, familiar, unresolved = group
            # Shared recordings already funded for another album count here;
            # extras must not strand an otherwise affordable album below its
            # unchanged minimum proof coverage.
            unique_rows = list({row[1]: row for row in unresolved}.values())
            remaining = max(missing - sum(row[1] in funded_keys for row in unique_rows), 0)
            if len([row for row in unique_rows if row[1] not in funded_keys]) < remaining:
                extra_rows.extend(row for row in unique_rows if row[1] not in funded_keys)
                continue
            if remaining:
                artist_counts[artist_key] = artist_counts.get(artist_key, 0) + 1
                last_familiar = familiar
            for row in unique_rows:
                if row[1] in funded_keys:
                    continue
                if remaining:
                    required_rows.append(row)
                    funded_keys.add(row[1])
                    remaining -= 1
                else:
                    extra_rows.append(row)
        queues["album"] = [*required_rows, *extra_rows]

    radio_queue: List[Tuple[Tuple[int, float, float, str], str, Dict[str, Any]]] = []
    ordered_radio_groups = []
    for seed_key, items in radio_groups.items():
        verified_items = [
            item for item in items if _recording_key(item) in verified_by_key
        ]
        unresolved = [
            item
            for item in items
            if _recording_key(item) not in verified_by_key
            and not lookup_cooling_down(_recording_key(item))
        ]
        if not unresolved:
            continue
        verified_count = len({_recording_key(item) for item in verified_items})
        gap = max(POPULAR_RADIO_CARD_MIN_TRACKS - verified_count, 0)
        own_verified = sum(
            _artist(item).casefold() == seed_key for item in verified_items
        )
        related_verified = verified_count - own_verified
        own = [item for item in unresolved if _artist(item).casefold() == seed_key]
        related = [item for item in unresolved if _artist(item).casefold() != seed_key]
        for group in (own, related):
            group.sort(
                key=lambda item: verification_rank(item, _recording_key(item))
                or (1, 0.0, 0.0, _recording_key(item))
            )
        own_needed = max(8 - own_verified, 0)
        related_needed = max(4 - related_verified, 0)
        preferred = [
            *own[:own_needed],
            *related[:related_needed],
            *own[own_needed:],
            *related[related_needed:],
        ]
        ordered_radio_groups.append(
            (
                1 if gap == 0 else 0,
                gap if gap else max(POPULAR_RADIO_CARD_TARGET_TRACKS - verified_count, 0),
                radio_group_order[seed_key],
                preferred,
            )
        )
    ordered_radio_groups.sort(key=lambda value: (value[0], value[1], value[2]))
    for _complete, _gap, _order, items in ordered_radio_groups:
        for item in items:
            key = _recording_key(item)
            rank = verification_rank(item, key)
            if key and rank is not None:
                radio_queue.append((rank, key, item))
    if radio_queue:
        queues["radio_artist_catalog"] = radio_queue

    special_pools = {"album", "radio_artist_catalog"}
    core_pools = sorted(
        (pool for pool in queues if pool not in special_pools),
        key=lambda pool: (-1 if pool.startswith("lane_") else _POOL_PRIORITY.get(pool, 8), pool),
    )
    positions = {pool: 0 for pool in queues}
    output: List[Tuple[str, str, Dict[str, Any]]] = []
    seen: set[str] = set()
    safe_limit = max(int(limit), 0)

    def append_next(pool: str) -> bool:
        queue = queues.get(pool) or []
        position = positions.get(pool, 0)
        while position < len(queue):
            _rank, key, item = queue[position]
            position += 1
            positions[pool] = position
            if key in seen:
                continue
            seen.add(key)
            output.append((pool, key, item))
            return True
        return False

    reserve_per_special = min(
        16,
        # Radio qualification and complete-album conversion both need enough
        # verified tracks to cross their publish threshold in one pass. An
        # eight-item reserve stranded both pools just below completion.
        max(POPULAR_RADIO_CARD_TARGET_TRACKS, safe_limit // 6),
    )
    if metadata_discovery() and safe_limit >= 40:
        lead = [row for row in queues.get("similarity", []) if row[2].get("primary_radio")]
        for _ in range(min(len(lead), 22)):
            append_next("similarity")
    for _index in range(reserve_per_special):
        if len(output) >= safe_limit:
            break
        append_next("radio_artist_catalog")
        if len(output) >= safe_limit:
            break
        append_next("album")

    while len(output) < safe_limit:
        progressed = False
        for pool in core_pools:
            if len(output) >= safe_limit:
                break
            if append_next(pool):
                progressed = True
        if not progressed:
            for pool in ("radio_artist_catalog", "album", *core_pools):
                if len(output) >= safe_limit:
                    break
                if append_next(pool):
                    progressed = True
            if not progressed:
                break
    return output


def _adaptive_verification_limit(unresolved_count: int) -> int:
    unresolved = max(int(unresolved_count or 0), 0)
    if unresolved <= _MIN_ADAPTIVE_VERIFICATIONS:
        return unresolved
    proportional = (unresolved + 2) // 3
    return min(
        unresolved,
        max(
            _MIN_ADAPTIVE_VERIFICATIONS,
            min(_MAX_ADAPTIVE_VERIFICATIONS, proportional),
        ),
    )


def _catalog_video_credit(item, row):
    """Recognise an exact Artist - Title credit on a matching channel only."""
    title = _text(row.get("title"))
    split = re.split(r"\s+[-–—]\s+", title, maxsplit=1)
    if len(split) != 2:
        return row
    artist = normalize_artist_name(_artist(item))
    channel = normalize_artist_name(row.get("channel")).replace(" ", "")
    duration = _duration(item.get("duration_seconds") or item.get("duration"))
    if (not artist or artist != normalize_artist_name(split[0])
            or channel not in {artist.replace(" ", ""), artist.replace(" ", "") + "vevo"}
            or not duration or abs(duration - _duration(row.get("duration"))) > 5
            or normalize_track_title(split[1]) != normalize_track_title(item.get("title"))):
        return row
    return {**row, "source_display_title": title, "title": split[1]}


def _batch_catalog_sources(server, tasks):
    """Verify known music catalog IDs in one videos request, preserving shortlist order."""
    if not configured_provider_value("YOUTUBE_DATA_API_KEY"):
        return {}
    ids = {}
    for _, key, item, rejected in tasks:
        video = _text(item.get("videoId"))
        if (video not in rejected and _YOUTUBE_ID_RE.fullmatch(video)
                and _text(item.get("source_provenance")).endswith(":ytmusic")
                and item.get("source_provider") == "ytmusic"):
            ids[key] = video
    if len(ids) < 2:
        return {}
    try:
        metadata = {row["source_id"]: row for row in _youtube_metadata(server, ids.values())}
    except (OSError, ValueError, RuntimeError):
        return {}
    matches = {}
    for _, key, item, rejected in tasks:
        video = ids.get(key)
        row = metadata.get(video)
        if not row:
            continue
        if row.get("excluded"):
            rejected.add(video)
            continue
        # Use independent channel/title evidence. Do not fill in the expected artist.
        fact = {**_catalog_video_credit(item, row), "provider": "youtube", "ytmusic_catalog": True}
        match = catalog_match([fact], item)
        if match and match["artist_match_score"] >= .92 and match["title_match_score"] >= .95:
            matches[key] = match
    return matches


def verify_materialized_supply(
    server: Any,
    supply: MaterializedCandidateSupply,
    taste: TasteProfile,
    *,
    max_new_verifications: int | None = None,
    max_workers: int = _MAX_VERIFICATION_WORKERS,
    time_budget_seconds: float | None = None,
    hydrate_artist_artwork: bool = True,
    persist_sources: bool = True,
    empty_chart_ranks: set[int] | None = None,
    catalog_pages: int = 0,
    batch_only: bool = False,
) -> MaterializedCandidateSupply:
    started = time.perf_counter()
    deadline = (
        started + max(float(time_budget_seconds), 0.05)
        if time_budget_seconds is not None
        else None
    )

    def remaining_seconds() -> float | None:
        if deadline is None:
            return None
        return max(deadline - time.perf_counter(), 0.0)

    all_items: List[Dict[str, Any]] = []
    for pool, items in supply.pools.items():
        if pool == "album":
            for album in items or []:
                all_items.extend(
                    track for track in album.get("canonical_tracks") or [] if isinstance(track, dict)
                )
        else:
            all_items.extend(item for item in items or [] if isinstance(item, dict))
    entity_keys = [_recording_key(item) for item in all_items]
    item_by_key = {
        _recording_key(item): item
        for item in all_items
        if _recording_key(item)
    }
    stored_by_key = {key:list(values) for key,values in _load_sources(server, entity_keys).items()}
    metadata_only = metadata_discovery()
    verified_by_key = {
        key: source
        for key, sources in stored_by_key.items()
        if (source := _catalog_source(sources, item_by_key.get(key))) is not None
    }
    registry_hits = len(verified_by_key)
    renewal_keys = {
        _recording_key(track) for album in supply.pools.get('album') or []
        if float(album.get('source_recheck_after') or float('inf')) <= time.time()
        for track in album.get('canonical_tracks') or []
        if (source := verified_by_key.get(_recording_key(track))) is not None
        and time.time() - float(source.get('verified_at') or 0) >= _VERIFIED_TTL_SECONDS - 24*60*60
        and _source_retry_at(source) <= time.time()
    } if not metadata_only and max_new_verifications != 0 else set()
    for key in renewal_keys:
        verified_by_key.pop(key, None)
    verified_new = 0
    unavailable = 0
    blocked_failures = 0
    format_failures = 0
    attempted = 0

    unresolved_count = len(set(entity_keys) - set(verified_by_key) - {""})
    verification_limit = (
        _adaptive_verification_limit(unresolved_count)
        if max_new_verifications is None
        else min(max(int(max_new_verifications), 0), unresolved_count)
    )
    scan_limit = min(unresolved_count, max(verification_limit * 2, verification_limit))
    pages = min(max(catalog_pages, 0), 2) if metadata_only and deadline is None else 0
    if pages and verification_limit:
        scan_limit = min(unresolved_count, max(scan_limit, 50 * pages))
    preverification_rejections: Dict[str, int] = {}
    shortlist_now = time.time()
    shortlist = _shortlist(
        supply,
        taste,
        verified_by_key,
        limit=scan_limit,
        rejection_counts=preverification_rejections,
        source_registry_by_key=stored_by_key,
        now=shortlist_now,
    )
    attempted_by_pool: Dict[str, int] = {}
    attempted_by_authority: Dict[str, int] = {}
    verified_by_pool: Dict[str, int] = {}
    source_lookup_misses = 0
    source_lookup_deferred = preverification_rejections.get("lookup_cooldown", 0)
    timed_out_tasks = 0
    capacity_deferred = 0
    shortlist_order = {key: index for index, (_pool, key, _item) in enumerate(shortlist)}
    matched_by_pool = Counter()
    if metadata_only or not _provider_is_blocked(server):
        pending_tasks: List[Tuple[str, str, Dict[str, Any], Dict[str, Any]]] = []
        lookup_tasks: List[Tuple[str, str, Dict[str, Any], set[str]]] = []
        now = time.time()
        for pool, entity_key, item in shortlist:
            known_sources = stored_by_key.get(entity_key) or []
            recording = CanonicalRecording.from_item(item)
            candidates = sorted(
                [
                    matched
                    for source in known_sources
                    if source.get("provider") == "youtube"
                    and _source_can_verify(source, now=now)
                    and _YOUTUBE_ID_RE.fullmatch(_text(source.get("source_id")))
                    and (matched := _rematch_pending_source(recording, source)) is not None
                ],
                key=_source_rank,
                reverse=True,
            )
            rejected_ids = {
                _text(source.get("source_id"))
                for source in known_sources
                if _source_is_terminal(source)
                or (
                    _source_retry_at(source) > now
                )
            }
            candidate = next(
                (source for source in candidates if _text(source.get("source_id")) not in rejected_ids),
                None,
            )
            if candidate:
                pending_tasks.append((pool, entity_key, item, candidate))
            elif _lookup_is_deferred(known_sources, now=now):
                source_lookup_deferred += 1
            else:
                lookup_tasks.append((pool, entity_key, item, rejected_ids))

        worker_count = max(1, min(int(max_workers), _MAX_VERIFICATION_WORKERS))
        if pages and verification_limit:
            # One Data API request can check up to 50 supplied IDs. Reserve
            # individual searches for gaps instead of re-searching matched rows.
            batch = {}
            for start in range(0, min(len(lookup_tasks), pages * 50), 50):
                batch.update(_batch_catalog_sources(server, lookup_tasks[start:start + 50]))
            if batch:
                if persist_sources:
                    _store_sources(server, batch.items(), store_initialized=True)
                for pool, key, item, _ in lookup_tasks:
                    if key in batch:
                        verified_by_key[key] = batch[key]
                        matched_by_pool[pool] += 1
                # Restrict individual discovery on top of batch work. Previously
                # gaps could issue one metadata lookup per candidate.
                verification_limit = min(4, max(0, verification_limit - len(batch)))
                lookup_tasks = [task for task in lookup_tasks if task[1] not in batch]
            else:
                verification_limit = min(4, verification_limit)
            # A usable Home already exists. Leave individual search gaps
            # for foreground demand or a later, deficient generation.
            if batch_only and configured_provider_value("YOUTUBE_DATA_API_KEY"):
                verification_limit = 0
            elif configured_provider_value("YOUTUBE_DATA_API_KEY"):
                # Budget attempts, including misses, rather than only successes.
                lookup_tasks = lookup_tasks[:verification_limit]
        if lookup_tasks and verification_limit:
            executor = ThreadPoolExecutor(
                max_workers=worker_count,
                thread_name_prefix="auralis-source-lookup",
            )
            lookup_futures = {}
            try:
                lookup_cursor = 0
                lookup_wave_size = worker_count * 2
                while (
                    lookup_cursor < len(lookup_tasks)
                ):
                    pending_tasks.sort(key=lambda task: shortlist_order[task[1]])
                    if (len(pending_tasks) >= verification_limit
                        and shortlist_order[lookup_tasks[lookup_cursor][1]]
                        > shortlist_order[pending_tasks[verification_limit - 1][1]]):
                        break
                    remaining = remaining_seconds()
                    if remaining is not None and remaining <= 0:
                        break
                    wave = lookup_tasks[
                        lookup_cursor : lookup_cursor + lookup_wave_size
                    ]
                    lookup_cursor += len(wave)
                    lookup_futures = {
                        executor.submit(
                            _enumerate_youtube_sources, server, item,
                            **({"allow_video_search": False} if pages else {}),
                            **({"distinguish_failures": True} if empty_chart_ranks is not None else {}),
                        ): (
                            pool,
                            entity_key,
                            item,
                            rejected_ids,
                        )
                        for pool, entity_key, item, rejected_ids in wave
                    }
                    lookup_results: Dict[
                        str,
                        Tuple[str, Dict[str, Any], set[str], List[Dict[str, Any]]],
                    ] = {}
                    wave_timed_out = False
                    try:
                        for future in as_completed(
                            lookup_futures,
                            timeout=(
                                max(remaining_seconds() or 0.0, 0.001)
                                if deadline is not None
                                else None
                            ),
                        ):
                            pool, entity_key, item, rejected_ids = lookup_futures[
                                future
                            ]
                            try:
                                candidates = list(future.result() or [])
                            except Exception:
                                candidates = []
                            else:
                                if empty_chart_ranks is not None and not candidates:
                                    empty_chart_ranks.add(item["chart_rank"])
                            lookup_results[entity_key] = (
                                pool,
                                item,
                                rejected_ids,
                                candidates,
                            )
                    except FuturesTimeoutError:
                        wave_timed_out = True
                        timed_out_tasks += sum(
                            not future.done() for future in lookup_futures
                        )
                    discovered_sources = [
                        (entity_key, source)
                        for entity_key, (
                            _pool,
                            _item,
                            _rejected,
                            candidates,
                        ) in lookup_results.items()
                        for source in candidates
                    ]
                    discovered_sources.extend(
                        (entity_key, _lookup_marker(candidates))
                        for entity_key, (
                            _pool,
                            _item,
                            _rejected,
                            candidates,
                        ) in lookup_results.items()
                        # A partial background lookup cannot declare a global miss.
                        if candidates or not pages
                    )
                    if persist_sources:
                        _store_sources(server, discovered_sources, store_initialized=True)
                    for pool, entity_key, item, _rejected_ids in wave:
                        result = lookup_results.get(entity_key)
                        if result is None:
                            source_lookup_misses += 1
                            continue
                        _result_pool, _result_item, rejected_ids, candidates = result
                        candidate = next(
                            (
                                source
                                for source in candidates
                                if _text(source.get("source_id")) not in rejected_ids
                            ),
                            None,
                        )
                        if candidate is None:
                            source_lookup_misses += 1
                            continue
                        pending_tasks.append((pool, entity_key, item, candidate))
                    if wave_timed_out:
                        break
            finally:
                for future in lookup_futures:
                    if not future.done():
                        future.cancel()
                executor.shutdown(wait=False, cancel_futures=True)
        pending_tasks.sort(key=lambda task: shortlist_order[task[1]])
        pending_tasks = pending_tasks[:verification_limit]
        if metadata_only:
            for pool, key, item, source in pending_tasks:
                match = catalog_match([source], item)
                if match:
                    verified_by_key[key] = match
                    matched_by_pool[pool] += 1
        else:
            from ..api.stream_core_runtime import BACKGROUND_EXTRACTION_CAPACITY
            resolution_workers = min(worker_count, BACKGROUND_EXTRACTION_CAPACITY)
            executor = ThreadPoolExecutor(
                max_workers=resolution_workers,
                thread_name_prefix="auralis-source-verify",
            )
            futures = {}
            try:
                for start in range(0, len(pending_tasks), resolution_workers):
                    remaining = remaining_seconds()
                    if remaining is not None and remaining <= 0:
                        break
                    batch = pending_tasks[start : start + resolution_workers]
                    futures = {
                        executor.submit(_verify_discovery_source, server, entity_key, source): (
                            pool,
                            entity_key,
                            _text(source.get("authority")) or "unknown",
                        )
                        for pool, entity_key, _item, source in batch
                    }
                    completed_sources: List[Tuple[str, Dict[str, Any]]] = []
                    batch_timed_out = False
                    try:
                        for future in as_completed(
                            futures,
                            timeout=(
                                max(remaining_seconds() or 0.0, 0.001)
                                if deadline is not None
                                else None
                            ),
                        ):
                            pool, entity_key, source_authority = futures[future]
                            try:
                                source, outcome = future.result()
                            except Exception:
                                source, outcome = None, "unavailable"
                            if outcome == "preparation_busy":
                                # Leave source records and failure budgets alone.
                                # The durable supply job owns the next attempt;
                                # do not spin through the remaining busy tasks.
                                capacity_deferred += len(pending_tasks) - start
                                continue
                            attempted += 1
                            attempted_by_pool[pool] = attempted_by_pool.get(pool, 0) + 1
                            attempted_by_authority[source_authority] = (
                                attempted_by_authority.get(source_authority, 0) + 1
                            )
                            if source is not None:
                                old = _verified_source(stored_by_key.get(entity_key) or [], item_by_key.get(entity_key))
                                if entity_key in renewal_keys and old is not None and source.get('verification_state') == 'temporarily_blocked':
                                    # Transient renewal failure does not extend or
                                    # revoke a still-valid proof. Retry is bounded.
                                    source = {**source, 'verification_state':'verified', 'verified_at':old['verified_at']}
                                stored_by_key[entity_key] = [s for s in stored_by_key.get(entity_key) or [] if s.get('source_id') != source.get('source_id')] + [source]
                                completed_sources.append((entity_key, source))
                            if source is not None and outcome in {
                                "verified_cache",
                                "verified_resolver",
                            }:
                                verified_by_key[entity_key] = source
                                verified_new += 1
                                verified_by_pool[pool] = (
                                    verified_by_pool.get(pool, 0) + 1
                                )
                            elif outcome == "source_blocked":
                                blocked_failures += 1
                            elif outcome == "format_unavailable":
                                format_failures += 1
                                unavailable += 1
                            else:
                                unavailable += 1
                    except FuturesTimeoutError:
                        batch_timed_out = True
                        timed_out_tasks += sum(not future.done() for future in futures)
                    if persist_sources:
                        _store_sources(server, completed_sources, store_initialized=True)
                    if (
                        blocked_failures >= 2
                        or format_failures >= _FORMAT_FAILURE_CIRCUIT_THRESHOLD
                    ):
                        break
                    if batch_timed_out or capacity_deferred:
                        break
            finally:
                for future in futures:
                    if not future.done():
                        future.cancel()
                executor.shutdown(wait=False, cancel_futures=True)
            if blocked_failures >= 2:
                _set_provider_health(server, blocked=True, failures=blocked_failures)
            elif format_failures >= _FORMAT_FAILURE_CIRCUIT_THRESHOLD:
                _set_provider_health(
                    server,
                    blocked=True,
                    failures=format_failures,
                    reason="format_unavailable",
                )
            elif attempted and not blocked_failures:
                _set_provider_health(server, blocked=False)

    # Renewal is best effort until the original proof expires. A capacity
    # deferral/deadline must not revoke or extend still-valid evidence.
    for key in renewal_keys - verified_by_key.keys():
        old = _verified_source(stored_by_key.get(key) or [], item_by_key.get(key))
        if old is not None:
            verified_by_key[key] = old

    radio_artwork_items = [
        item
        for item in supply.pools.get("radio_artist_catalog", []) or []
        if isinstance(item, dict)
    ]
    artwork_items = [*radio_artwork_items, *all_items]
    artwork_item_by_entity: Dict[str, Dict[str, Any]] = {}
    for item in artwork_items:
        entity_key = _recording_key(item)
        if entity_key:
            artwork_item_by_entity.setdefault(entity_key, item)
    missing_artwork_sources = []
    seen_artwork_entities: set[str] = set()
    for item in artwork_items:
        entity_key = _recording_key(item)
        source = verified_by_key.get(entity_key)
        if (
            not entity_key
            or source is None
            or _text(source.get("artist_thumbnail"))
            or entity_key in seen_artwork_entities
        ):
            continue
        if _artist_browse_ids(source) or (
            _text(source.get("channel_id"))
            and _text(source.get("authority")).casefold()
            in {"official_artist_channel", "topic", "vevo"}
        ):
            missing_artwork_sources.append((entity_key, source))
            seen_artwork_entities.add(entity_key)
    # Home supply owns artwork as an independent job. A bounded source pass
    # must never spend its remaining wall clock on channel artwork hydration.
    if missing_artwork_sources and hydrate_artist_artwork:
        artwork_source_ids: List[str] = []
        for _entity_key, source in missing_artwork_sources:
            artwork_source_ids.extend(_artist_browse_ids(source))
            if _text(source.get("authority")).casefold() in {
                "official_artist_channel",
                "topic",
                "vevo",
            }:
                artwork_source_ids.append(_text(source.get("channel_id")))
        try:
            channel_artwork = _youtube_channel_thumbnails(
                server,
                artwork_source_ids,
            )
        except Exception:
            channel_artwork = {}
        artwork_updates: List[Tuple[str, Dict[str, Any]]] = []
        artwork_by_artist: Dict[str, str] = {}
        for entity_key, source in verified_by_key.items():
            existing_thumbnail = _text(source.get("artist_thumbnail"))
            item = artwork_item_by_entity.get(entity_key) or {}
            artist_key = normalize_artist_name(
                _artist(item) or source.get("catalog_artist")
            )
            if artist_key and existing_thumbnail:
                artwork_by_artist.setdefault(artist_key, existing_thumbnail)
        for entity_key, source in missing_artwork_sources:
            thumbnail = next(
                (
                    channel_artwork[source_id]
                    for source_id in _artist_browse_ids(source)
                    if channel_artwork.get(source_id)
                ),
                "",
            )
            if (
                not thumbnail
                and _text(source.get("authority")).casefold()
                in {"official_artist_channel", "topic", "vevo"}
            ):
                thumbnail = channel_artwork.get(_text(source.get("channel_id")), "")
            if not thumbnail:
                item = artwork_item_by_entity.get(entity_key) or {}
                artist_key = normalize_artist_name(
                    _artist(item) or source.get("catalog_artist")
                )
                thumbnail = artwork_by_artist.get(artist_key, "")
            if not thumbnail:
                continue
            source["artist_thumbnail"] = thumbnail
            item = artwork_item_by_entity.get(entity_key) or {}
            artist_key = normalize_artist_name(
                _artist(item) or source.get("catalog_artist")
            )
            if artist_key:
                artwork_by_artist.setdefault(artist_key, thumbnail)
            artwork_updates.append((entity_key, source))
        updated_keys = {entity_key for entity_key, _source in artwork_updates}
        for entity_key, source in missing_artwork_sources:
            if entity_key in updated_keys:
                continue
            item = artwork_item_by_entity.get(entity_key) or {}
            artist_key = normalize_artist_name(
                _artist(item) or source.get("catalog_artist")
            )
            thumbnail = artwork_by_artist.get(artist_key, "")
            if not thumbnail:
                continue
            source["artist_thumbnail"] = thumbnail
            artwork_updates.append((entity_key, source))
        if persist_sources:
            _store_sources(server, artwork_updates, store_initialized=True)

    def source_for_item(item: Dict[str, Any]) -> Dict[str, Any] | None:
        # One canonical key may occur with different editions/credits across
        # albums. The key-level verification cache saves acquisition work;
        # it cannot authorize that source for every occurrence's metadata.
        key = _recording_key(item)
        selected = verified_by_key.get(key)
        return _catalog_source(
            [*(stored_by_key.get(key) or []), *([selected] if selected else [])],
            item,
        )

    pools: Dict[str, List[Dict[str, Any]]] = {}
    for pool, items in supply.pools.items():
        if pool != "album":
            pools[pool] = [
                _apply_source(item, source)
                for item in items or []
                if isinstance(item, dict)
                and (source := source_for_item(item)) is not None
            ]
            continue
        albums: List[Dict[str, Any]] = []
        for album in items or []:
            canonical_tracks = [
                item for item in album.get("canonical_tracks") or [] if isinstance(item, dict)
            ]
            matched_tracks = [(item, source_for_item(item)) for item in canonical_tracks]
            playable_tracks = [
                _apply_source(item, source)
                for item, source in matched_tracks
                if source is not None
            ]
            # Different canonical rows can resolve to the same physical song.
            # Keep the strongest match in track-list order; repeated bytes
            # cannot inflate an album's verified coverage.
            by_source: Dict[str, Tuple[int, Dict[str, Any]]] = {}
            for index, track in enumerate(playable_tracks):
                source_id = _text(track.get("playable_source_id"))
                previous = by_source.get(source_id)
                if previous is None or float(track.get("source_resolution_confidence") or 0) > float(previous[1].get("source_resolution_confidence") or 0):
                    by_source[source_id] = (index, track)
            playable_tracks = [track for _, track in sorted(by_source.values(), key=lambda value: value[0])]
            canonical_count = max(len(canonical_tracks), int(album.get("canonical_track_count") or 0))
            required = canonical_count if canonical_count < 6 else max(6, int(canonical_count * 0.8 + 0.999))
            album_thumbnail = catalog_thumbnail_url(album, entity_type="album")
            if not album_thumbnail:
                album_thumbnail = next(
                    (
                        _text(track.get("thumbnail") or track.get("image"))
                        for track in playable_tracks
                        if _text(track.get("thumbnail") or track.get("image"))
                    ),
                    "",
                )
            albums.append(
                {
                    **dict(album),
                    "canonical_tracks": playable_tracks,
                    "tracks": playable_tracks,
                    "track_count": len(playable_tracks),
                    "canonical_track_count": canonical_count,
                    "playable_coverage": round(len(playable_tracks) / max(canonical_count, 1), 4),
                    "playable": bool(canonical_tracks and len(playable_tracks) >= required),
                    'source_recheck_after': min((float(source.get('verified_at') or 0) + _VERIFIED_TTL_SECONDS - 24*60*60
                                                for _,source in matched_tracks if source is not None and not metadata_only), default=0),
                    "thumbnail": album_thumbnail,
                    "image": album_thumbnail,
                }
            )
        pools[pool] = albums

    diagnostics = {
        **dict(supply.diagnostics or {}),
        "new_catalog_matches": sum(matched_by_pool.values()),
        "catalog_metadata_matches": sum(s.get("verification_state") == "matched" for s in verified_by_key.values()),
        "source_registry_candidates": len(set(entity_keys) - {""}),
        "source_registry_hits": registry_hits,
        'source_renewal_due': len(renewal_keys),
        "source_verification_limit": verification_limit,
        "source_verification_shortlisted": len(shortlist),
        "source_preverification_rejections": preverification_rejections,
        "source_lookup_misses": source_lookup_misses,
        "source_lookup_deferred": source_lookup_deferred,
        "source_verification_timed_out": timed_out_tasks,
        "source_verification_deferred": capacity_deferred,
        "source_verification_attempted": attempted,
        "source_verification_verified": verified_new,
        "source_verification_attempted_by_pool": attempted_by_pool,
        "source_verification_attempted_by_authority": attempted_by_authority,
        "source_verification_verified_by_pool": verified_by_pool,
        "source_verification_unavailable": unavailable,
        "source_verification_format_unavailable": format_failures,
        "source_verification_blocked": blocked_failures,
        "source_verification_circuit_open": not metadata_only and _provider_is_blocked(server),
        "source_verification_elapsed_ms": int((time.perf_counter() - started) * 1000),
    }
    print(
        "[EBB:source-registry] "
        f"candidates={diagnostics['source_registry_candidates']} "
        f"hits={registry_hits} limit={verification_limit} "
        f"shortlisted={len(shortlist)} lookup_misses={source_lookup_misses} "
        f"lookup_deferred={source_lookup_deferred} "
        f"timed_out={timed_out_tasks} "
        f"capacity_deferred={capacity_deferred} "
        f"prefiltered={sum(preverification_rejections.values())} "
        f"attempted={attempted} verified={verified_new} "
        f"unavailable={unavailable} format_unavailable={format_failures} blocked={blocked_failures} "
        f"pools={','.join(f'{pool}:{count}' for pool, count in attempted_by_pool.items()) or '-'} "
        f"authority={','.join(f'{authority}:{count}' for authority, count in attempted_by_authority.items()) or '-'} "
        f"circuit_open={int(bool(diagnostics['source_verification_circuit_open']))} "
        f"elapsed_ms={diagnostics['source_verification_elapsed_ms']}"
    )
    return replace(supply, pools=pools, diagnostics=diagnostics)
