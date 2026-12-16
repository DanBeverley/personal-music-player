from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import time
import unicodedata
from difflib import SequenceMatcher
from typing import Any, Dict, Iterable, List

from ..domain.catalog import (
    catalog_artwork_source_urls,
    catalog_thumbnail_url,
    catalog_source_authority,
    canonical_title_artist_identity,
    normalize_album_title,
    normalize_artist_name,
    normalize_track_title,
    normalized_popularity,
)
from ..recommend.store_runtime import (
    open_recommendation_store_connection,
    open_recommendation_store_connection_without_init,
    pack_catalog_payload,
)
from ..recommend.turso_store import set_catalog_deadline
from .canonical import canonical_track_fields, source_quality_score
from .musicbrainz import (
    search_musicbrainz_album_items,
    search_musicbrainz_artist_items,
    search_musicbrainz_recording_items,
)
from .server_adapter import SearchServerAdapter


GLOBAL_SEARCH_SCOPE = "__global__"


def _text(value: Any) -> str:
    return str(value or "").strip()


def _json_dumps(value: Any) -> str:
    return json.dumps(value if value is not None else {}, ensure_ascii=False, sort_keys=True)


def _json_loads(value: Any) -> Dict[str, Any]:
    if isinstance(value, dict):
        return dict(value)
    if not value:
        return {}
    try:
        parsed = json.loads(str(value))
    except Exception:
        return {}
    return dict(parsed) if isinstance(parsed, dict) else {}


def search_title_aliases(item: Dict[str, Any]) -> List[str]:
    """Read alternate titles supplied on the recording itself."""
    values = []
    for field in (
        "title_aliases", "alternate_titles", "native_title", "original_title",
        "romanized_title", "translated_title",
    ):
        raw = item.get(field) or []
        for value in raw if isinstance(raw, (list, tuple)) else [raw]:
            title = value.get("name") or value.get("title") if isinstance(value, dict) else value
            title = _text(title)
            if title and title not in values:
                values.append(title)
    return values[:32]


def search_query_key(query: str) -> str:
    # Apostrophes within words are optional in typed queries. Keep this
    # normalization local to Search so catalog identities do not change.
    return normalize_track_title(re.sub(r"(?<=\w)['’](?=\w)", "", str(query or "")))


def search_folded_key(value: str) -> str:
    text = unicodedata.normalize("NFKD", search_query_key(value).casefold())
    return "".join(char for char in text if not unicodedata.combining(char)).replace("đ", "d")


def search_spacing_equivalent(query: str, candidate: str) -> bool:
    left = search_folded_key(query).replace(" ", "")
    right = search_folded_key(candidate).replace(" ", "")
    return len(left) >= 5 and left == right


def search_folded_key(value: str) -> str:
    """Accent-insensitive comparison only; never rewrite catalog identities."""
    text = unicodedata.normalize('NFKD', search_query_key(value).casefold())
    return ''.join(c for c in text if not unicodedata.combining(c)).replace('đ', 'd')


def search_match_key(value: str) -> str:
    """Numeric spelling is retrieval evidence; canonical IDs stay unchanged."""
    units = dict(zip(('zero one two three four five six seven eight nine ten eleven '
                      'twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen').split(), range(20)))
    tens = dict(zip('twenty thirty forty fifty sixty seventy eighty ninety'.split(), range(20, 100, 10)))
    words = search_folded_key(value).split()
    output = []
    i = 0
    while i < len(words):
        word = words[i]
        if word in tens:
            number = tens[word]
            if i + 1 < len(words) and 0 < units.get(words[i + 1], 0) < 10:
                i += 1
                number += units[words[i]]
            output.append(str(number))
        else:
            output.append(str(units[word]) if word in units else word)
        i += 1
    return ' '.join(output)


def query_is_artist(query: str, artist: str) -> bool:
    left, right = search_match_key(query), search_match_key(artist)
    for marker in ('artist', 'band', 'singer'):
        if left == marker + ' ' + right or left == right + ' ' + marker:
            return True
    return bool(right and (left.replace(' ', '') == right.replace(' ', '')
                          or len(left.split()) == len(right.split())
                          and search_text_similarity(left, right) >= .90))


def search_word_distance(a: str, b: str, limit: int = 2) -> int:
    """Bounded word edits, including adjacent transpositions."""
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    prev2 = None
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        row = [i]
        for j, cb in enumerate(b, 1):
            value = min(row[-1] + 1, prev[j] + 1, prev[j - 1] + (ca != cb))
            if (prev2 is not None and i > 1 and j > 1
                    and ca == b[j - 2] and a[i - 2] == cb):
                value = min(value, prev2[j - 2] + 1)
            row.append(value)
        prev2, prev = prev, row
    return prev[-1]


def search_typo_equivalent(query: str, candidate: str) -> bool:
    left, right = search_folded_key(query).split(), search_folded_key(candidate).split()
    if len(''.join(left)) < 6 or len(left) != len(right):
        return False
    changes = [(a, b) for a, b in zip(left, right) if a != b]
    if not changes or len(changes) > 2:
        return False
    if any(min(len(a), len(b)) < (5 if len(left) == 1 else 3) for a, b in changes):
        return False
    distances = [search_word_distance(a, b) for a, b in changes]
    return max(distances) <= 2 and sum(distances) <= 3


def track_query_similarity(query: str, title: str, artist: str) -> float:
    """Require title evidence after removing a matched credited artist."""
    q, t, a = map(search_match_key, (query, title, artist))
    score = search_text_similarity(query, title)
    if search_typo_equivalent(query, title):
        score = max(score, .94)
    # Video titles often retain a translated title or a soundtrack descriptor.
    # A complete phrase is useful retrieval evidence, not an exact ID/credit.
    def phrase_score(needle):
        return .96 if len(needle) >= 5 and len(needle.split()) >= 2 and f' {needle} ' in f' {t} ' else 0.0
    score = max(score, phrase_score(q))
    if not t or not a:
        return score
    words = q.split()
    credits = [artist, *re.split(r'\s+(?:&|and|feat\.?|featuring|with)\s+|,\s*', artist, flags=re.IGNORECASE)]
    for name in credits:
        credit = search_match_key(name).split()
        if not credit:
            continue
        for at in range(len(words) - len(credit) + 1):
            if words[at:at + len(credit)] == credit:
                residual = ' '.join(words[:at] + words[at + len(credit):])
                if residual:
                    score = max(score, search_text_similarity(residual, t), phrase_score(residual))
                    if search_typo_equivalent(residual, t):
                        score = max(score, .94)
    return score


def search_title_aliases(item: Dict[str, Any]) -> List[str]:
    """Intrinsic alternate titles, never inferred queries, tags or artist names."""
    values = []
    for field in ("title_aliases", "alternate_titles", "native_title", "original_title",
                  "romanized_title", "translated_title"):
        raw = item.get(field) or []
        for value in raw if isinstance(raw, (list, tuple)) else [raw]:
            text = _text(value.get("name") or value.get("title")) if isinstance(value, dict) else _text(value)
            if text and text not in values:
                values.append(text)
    return values[:32]


def track_query_evidence(query: str, item: Dict[str, Any]) -> Dict[str, float]:
    """Combine title evidence with bounded, query-scoped provider relationships.

    A provider's top soundtrack result may have a native or different title.
    Position alone is insufficient: require album/alternate-script evidence,
    a stable credited artist and meaningful popularity. No identity is inferred.
    """
    title = _text(item.get("title") or item.get("name"))
    artist = _source_name(item)
    alias = max((track_query_similarity(query, value, artist)
                 for value in search_title_aliases(item)), default=0.0)
    title_score = max(track_query_similarity(query, title, artist), alias)
    album_score = search_text_similarity(query, _text(item.get("album") or item.get("album_title")))
    try:
        provider_rank = int(item.get("search_provider_rank") or 0)
    except (TypeError, ValueError):
        provider_rank = 0
    scoped = (item.get("search_provider_query") == search_query_key(query)
              and item.get("search_provider_kind") in {"songs", "videos"}
              and 0 < provider_rank <= 5
              and bool(item.get("artist_id") or item.get("artist_ids")))
    popular = normalized_popularity(item) >= .5
    query_words = search_folded_key(query).split()
    folded_title = search_folded_key(title)
    native_prefix = (len(query_words) >= 3
                     and len(" ".join(query_words[:2])) >= 5
                     and f" {' '.join(query_words[:2])} " in f" {folded_title} "
                     and any(c.isalpha() and not c.isascii() for c in folded_title))
    context = (.92 if scoped and popular and title_score < .9
               and (album_score >= .8 or native_prefix) else 0.0)
    return {"title": title_score, "alias": alias, "album": album_score, "context": context}


def link_provider_title_aliases(items: List[Dict[str, Any]]) -> None:
    """Link bilingual provider titles only through exact native title + artist ID.

    Alternate titles come from provider text, never the submitted query. An
    artist name, duration or album match alone cannot bridge two recordings.
    """
    groups = {}
    for item in items:
        segments = [part.strip() for part in re.split(r"\s+(?:-|–|—|\||/)\s+", _text(item.get("title"))) if part.strip()]
        if len(segments) < 2:
            continue
        artists = set(item.get("artist_ids") or []) | {item.get("artist_id")}
        for segment in segments[:4]:
            native = search_folded_key(segment)
            if len(native) < 6 or sum(c.isalpha() and not c.isascii() for c in native) < 2:
                continue
            for artist in artists - {None, ""}:
                groups.setdefault((artist, native), []).append((item, segments[:4]))
    for matches in groups.values():
        if len(matches) < 2:
            continue
        aliases = list(dict.fromkeys(title for _, parts in matches for title in parts))[:16]
        for item, _ in matches:
            item["title_aliases"] = list(dict.fromkeys([*search_title_aliases(item), *aliases]))[:32]


def search_text_similarity(query: str, candidate: str) -> float:
    """Order-tolerant lexical similarity for canonical search entities."""
    query_key = search_folded_key(query)
    candidate_key = search_folded_key(candidate)
    if not query_key or not candidate_key:
        return 0.0
    if query_key == candidate_key:
        return 1.0
    if search_spacing_equivalent(query, candidate):
        # Retrieval evidence only: never change catalog IDs or exact aliases.
        return 0.98
    if query_key in candidate_key or candidate_key in query_key:
        shorter = min(len(query_key), len(candidate_key))
        longer = max(len(query_key), len(candidate_key))
        return min(0.98, 0.86 + (0.12 * shorter / max(longer, 1)))

    query_tokens = query_key.split()
    candidate_tokens = candidate_key.split()
    ordered = SequenceMatcher(None, query_key, candidate_key).ratio()
    reordered = SequenceMatcher(
        None,
        " ".join(sorted(query_tokens)),
        " ".join(sorted(candidate_tokens)),
    ).ratio()
    token_scores = [
        max(
            (
                SequenceMatcher(None, query_token, candidate_token).ratio()
                for candidate_token in candidate_tokens
            ),
            default=0.0,
        )
        for query_token in query_tokens
    ]
    token_match = sum(token_scores) / max(len(token_scores), 1)
    coverage = min(len(query_tokens), len(candidate_tokens)) / max(
        len(query_tokens),
        len(candidate_tokens),
        1,
    )
    return max(
        ordered,
        reordered * 0.96,
        token_match * (0.82 + (0.18 * coverage)),
    )


def _entity_display_fields(item: Dict[str, Any]) -> Dict[str, str]:
    title = _text(item.get("title") or item.get("name"))
    artist = _text(
        item.get("artist")
        or item.get("artist_name")
        or item.get("channel")
        or item.get("author")
        or item.get("uploader")
    )
    album = _text(item.get("album") or item.get("album_title") or item.get("album_name"))
    return {
        "display_title": title,
        "display_artist": artist,
        "display_album": album,
    }


def catalog_entity_key(entity_type: str, item: Dict[str, Any], *, query: str = "") -> str:
    normalized_type = _text(entity_type).lower() or "track"
    if normalized_type == "track":
        mbid = _text(
            item.get("musicbrainz_recording_id")
            or item.get("recording_mbid")
            or item.get("mb_recording_id")
        )
        if mbid:
            return f"musicbrainz:recording:{mbid.casefold()}"
        isrcs = item.get("isrcs") or []
        if isinstance(isrcs, str):
            isrcs = [isrcs]
        isrc = re.sub(
            r"[^A-Z0-9]",
            "",
            _text(item.get("isrc") or next(iter(isrcs), "")).upper(),
        )
        if isrc:
            return f"isrc:{isrc}"
        canonical = _text(item.get("canonical_entity_id"))
        if canonical.startswith(("musicbrainz:recording:", "isrc:")):
            return canonical
        title_key, artist_key, _album_key = canonical_track_fields(item, query=query)
        if title_key and artist_key:
            return f"{title_key}|{artist_key}"
        return title_key
    if normalized_type == "artist":
        mbid = _text(item.get("musicbrainz_artist_id") or item.get("mb_artist_id"))
        if mbid:
            return f"musicbrainz:artist:{mbid.casefold()}"
        provider_id = _text(
            item.get("provider_artist_id")
            or item.get("browseId")
            or item.get("artist_id")
            or item.get("id")
        )
        if provider_id and not provider_id.startswith(
            ("musicbrainz:artist:", "artist-name:", "derived:")
        ):
            return f"provider:artist:{provider_id.casefold()}"
        return normalize_artist_name(
            item.get("name")
            or item.get("artist")
            or item.get("artist_name")
            or item.get("channel")
            or item.get("author")
            or item.get("uploader")
        )
    if normalized_type == "album":
        mbid = _text(
            item.get("musicbrainz_release_group_id")
            or item.get("musicbrainz_release_id")
            or item.get("mb_release_group_id")
            or item.get("mb_release_id")
        )
        if mbid:
            return f"musicbrainz:release:{mbid}"
        album_key = normalize_album_title(
            item.get("album")
            or item.get("album_title")
            or item.get("album_name")
            or item.get("title")
            or item.get("name")
        )
        artist_key = normalize_artist_name(
            item.get("artist")
            or item.get("artist_name")
            or item.get("channel")
            or item.get("author")
            or item.get("uploader")
        )
        return f"{album_key}|{artist_key}" if album_key and artist_key else album_key
    return _text(item.get("id") or item.get("videoId") or item.get("browseId"))


def _source_provider(item: Dict[str, Any]) -> str:
    provider = _text(item.get("provider") or item.get("source_provider"))
    source = _text(item.get("source") or item.get("source_name"))
    combined = f"{provider} {source}".lower()
    if "youtube" in combined or "ytmusic" in combined:
        return "youtube"
    if (
        "musicbrainz" in combined
        or _text(item.get("metadata_source")).lower() == "musicbrainz"
    ):
        return "musicbrainz"
    return provider.lower()


def _source_name(item: Dict[str, Any]) -> str:
    return _text(
        item.get("channel")
        or item.get("artist")
        or item.get("artist_name")
        or item.get("author")
        or item.get("uploader")
    )


def _source_key(item: Dict[str, Any]) -> str:
    explicit = _text(
        item.get("playback_source_id")
        or item.get("videoId")
        or item.get("video_id")
        or item.get("channel_id")
        or item.get("channelId")
        or item.get("uploader_id")
        or item.get("uploaderId")
        or item.get("artist_id")
        or item.get("artistId")
        or item.get("musicbrainz_recording_id")
        or item.get("musicbrainz_artist_id")
        or item.get("musicbrainz_release_group_id")
        or item.get("musicbrainz_release_id")
    )
    if explicit:
        return explicit
    name = _source_name(item)
    if not name:
        return ""
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def _has_structured_source_identity(item: Dict[str, Any]) -> bool:
    return bool(
        _text(
            item.get("channel_id")
            or item.get("channelId")
            or item.get("uploader_id")
            or item.get("uploaderId")
            or item.get("artist_id")
            or item.get("artistId")
            or item.get("album_id")
            or item.get("albumId")
            or item.get("browseId")
            or item.get("musicbrainz_recording_id")
            or item.get("musicbrainz_artist_id")
            or item.get("musicbrainz_release_id")
            or item.get("musicbrainz_release_group_id")
        )
    )


def infer_source_identity(item: Dict[str, Any]) -> Dict[str, Any]:
    """Infer provider/channel authority from structured source evidence.

    This intentionally avoids hardcoded artist names. It caches source classes
    such as Topic, VEVO, official artist channel, and album-linked catalog item.
    """
    if not isinstance(item, dict):
        return {}
    provider = _source_provider(item)
    key = _source_key(item)
    name = _source_name(item)
    if not key and not name:
        return {}
    text = " ".join(
        _text(item.get(field))
        for field in (
            "channel",
            "artist",
            "artist_name",
            "author",
            "uploader",
            "description",
            "source",
            "source_name",
        )
    ).lower()
    structured = _has_structured_source_identity(item)
    authority = "user_upload"
    confidence = 0.25 if structured else 0.1
    if provider == "musicbrainz" or _text(item.get("metadata_source")) == "musicbrainz":
        authority = "verified_catalog"
        confidence = 0.96
    elif "vevo" in text:
        authority = "vevo"
        confidence = 0.92 if structured else 0.72
    elif re.search(r"(^|\s|-)topic($|\s)", text) or text.endswith("- topic"):
        authority = "topic"
        confidence = 0.9 if structured else 0.72
    elif "provided to youtube" in text or "auto generated by youtube" in text or "auto-generated by youtube" in text:
        authority = "topic"
        confidence = 0.86
    elif _text(item.get("album_id") or item.get("albumId")) and _text(
        item.get("album") or item.get("album_title") or item.get("album_name")
    ):
        authority = "album_relation"
        confidence = 0.78
    elif "official" in text and structured:
        authority = "official_artist_channel"
        confidence = 0.76
    explicit = catalog_source_authority(item)
    if explicit in {"official", "canonical", "verified_catalog"}:
        authority = "verified_catalog" if authority == "user_upload" else authority
        confidence = max(confidence, 0.74)
    playback = item.get("playback") if isinstance(item.get("playback"), dict) else {}
    playback_source_id = _text(playback.get("source_id"))
    verified_at = float(playback.get("verified_at") or 0.0)
    verification = (
        {
            "verification_state": "verified",
            "verified_at": verified_at,
            "verification_method": _text(playback.get("verification_method"))
            or "search_source_registry",
        }
        if verified_at > 0.0 and (not playback_source_id or playback_source_id == key)
        else {}
    )
    return {
        "source_provider": provider,
        "source_key": key or re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-"),
        "source_name": name,
        "authority": authority,
        "confidence": round(confidence, 4),
        "evidence": {
            "structured_source": structured,
            "album_id": _text(item.get("album_id") or item.get("albumId")),
            "browse_id": _text(item.get("browseId")),
            "source_authority": explicit,
        },
        **verification,
    }


def _identity_source_authority(authority: str, confidence: float) -> str:
    normalized = _text(authority).lower()
    if normalized in {"vevo", "topic", "official_artist_channel"} and confidence >= 0.68:
        return "official"
    if normalized in {"album_relation", "verified_catalog"} and confidence >= 0.7:
        return "verified_catalog"
    return ""


def _identity_payload_for_item(item: Dict[str, Any]) -> Dict[str, Any]:
    identity = infer_source_identity(item)
    return identity if identity else {}


def _event_popularity_delta(event_type: str, event_weight: float) -> float:
    normalized = _text(event_type).lower()
    weight = max(float(event_weight or 0.0), 0.0)
    if normalized in {"play_start", "play", "playback_start", "queue_play"}:
        return 0.06 + (weight * 0.025)
    if normalized in {"detail_open", "artist_open", "album_open", "playlist_open", "click", "tap"}:
        return 0.035 + (weight * 0.015)
    if normalized in {"add_to_playlist", "save", "like"}:
        return 0.08 + (weight * 0.03)
    if normalized in {"skip", "hide", "dislike"}:
        return -0.08
    return 0.02 + (weight * 0.01)


def _event_counter_columns(event_type: str) -> tuple[int, int, int]:
    normalized = _text(event_type).lower()
    if normalized in {
        "play_start",
        "suggestion_play_start",
        "result_play",
        "search_result_play",
        "play",
        "playback_start",
        "queue_play",
    }:
        return (0, 1, 0)
    if normalized in {"skip", "hide", "dislike"}:
        return (0, 0, 1)
    if normalized in {
        "detail_open",
        "artist_open",
        "album_open",
        "playlist_open",
        "result_click",
        "click",
        "tap",
        "save",
        "like",
        "add_to_playlist",
    }:
        return (1, 0, 0)
    return (0, 0, 0)


def _official_source_fields(item: Dict[str, Any]) -> Dict[str, Any]:
    identity = _identity_payload_for_item(item)
    authority = _text(identity.get("authority"))
    confidence = float(identity.get("confidence") or 0.0)
    if not authority or confidence < 0.55:
        return {
            "official_source_provider": "",
            "official_source_key": "",
            "official_source_authority": "",
            "official_confidence": 0.0,
        }
    return {
        "official_source_provider": _text(identity.get("source_provider")),
        "official_source_key": _text(identity.get("source_key")),
        "official_source_authority": authority,
        "official_confidence": confidence,
    }


def load_source_identity(server: Any, item: Dict[str, Any]) -> Dict[str, Any]:
    inferred = infer_source_identity(item)
    provider = _text(inferred.get("source_provider"))
    source_key = _text(inferred.get("source_key"))
    if not provider or not source_key:
        return inferred
    try:
        connection = open_recommendation_store_connection(server)
    except Exception:
        return inferred
    try:
        row = connection.execute(
            """
            SELECT source_provider, source_key, source_name, authority,
                   confidence, evidence_json, updated_at
            FROM search_source_identities
            WHERE source_provider = ? AND source_key = ?
            """,
            [provider, source_key],
        ).fetchone()
    except Exception:
        return inferred
    finally:
        connection.close()
    if not row:
        return inferred
    cached = {
        "source_provider": row["source_provider"],
        "source_key": row["source_key"],
        "source_name": row["source_name"],
        "authority": row["authority"],
        "confidence": float(row["confidence"] or 0.0),
        "evidence": _json_loads(row["evidence_json"]),
        "cached": True,
    }
    if float(inferred.get("confidence") or 0.0) > cached["confidence"]:
        return inferred
    return cached


def annotate_source_identity(server: Any, item: Dict[str, Any]) -> Dict[str, Any]:
    if not isinstance(item, dict):
        return {}
    annotated = dict(item)
    identity = load_source_identity(server, annotated)
    if not identity:
        return annotated
    annotated["source_identity_provider"] = identity.get("source_provider") or ""
    annotated["source_identity_key"] = identity.get("source_key") or ""
    annotated["source_identity_name"] = identity.get("source_name") or ""
    annotated["source_identity_authority"] = identity.get("authority") or ""
    annotated["source_identity_confidence"] = identity.get("confidence") or 0.0
    mapped_authority = _identity_source_authority(
        _text(identity.get("authority")),
        float(identity.get("confidence") or 0.0),
    )
    if mapped_authority and _text(annotated.get("source_authority")) in {"", "unknown"}:
        annotated["source_authority"] = mapped_authority
    return annotated


def annotate_source_identities(server: Any, items: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [annotate_canonical_entity(server, item) for item in items or [] if isinstance(item, dict)]


def _entity_key(entity_type: str, item: Dict[str, Any]) -> str:
    explicit = _text(
        item.get("canonical_title_artist_identity")
        or item.get("canonical_track_identity")
        or item.get("canonical_source_identity")
    )
    if explicit:
        return explicit
    if entity_type == "track":
        mbid = _text(item.get("musicbrainz_recording_id") or item.get("mb_recording_id"))
        if mbid:
            return f"musicbrainz:recording:{mbid}"
    elif entity_type == "artist":
        mbid = _text(item.get("musicbrainz_artist_id") or item.get("mb_artist_id"))
        if mbid:
            return f"musicbrainz:artist:{mbid}"
        provider_id = _text(
            item.get("provider_artist_id")
            or item.get("browseId")
            or item.get("artist_id")
            or item.get("id")
        )
        if provider_id and not provider_id.startswith(
            ("musicbrainz:artist:", "artist-name:", "derived:")
        ):
            return f"provider:artist:{provider_id.casefold()}"
    elif entity_type == "album":
        mbid = _text(
            item.get("musicbrainz_release_group_id")
            or item.get("musicbrainz_release_id")
            or item.get("mb_release_group_id")
            or item.get("mb_release_id")
        )
        if mbid:
            return f"musicbrainz:release:{mbid}"
    if entity_type == "track":
        return canonical_title_artist_identity(item)
    title_key, artist_key, _album_key = canonical_track_fields(item)
    if title_key and artist_key:
        return f"{title_key}|{artist_key}"
    return _text(item.get("id") or item.get("videoId") or item.get("browseId"))


def load_canonical_entity(
    server: Any,
    *,
    entity_type: str,
    item: Dict[str, Any],
) -> Dict[str, Any]:
    normalized_type = _text(entity_type) or "track"
    key = _entity_key(normalized_type, item)
    if not key:
        return {}
    try:
        connection = open_recommendation_store_connection(server)
    except Exception:
        return {}
    try:
        row = connection.execute(
            """
            SELECT entity_type, entity_key, title_key, artist_key, album_key,
                   source_authority, source_quality, popularity,
                   click_count, play_count, skip_count, payload_json,
                   official_source_provider, official_source_key,
                   official_source_authority, official_confidence,
                   learned_popularity, updated_at
            FROM search_canonical_entities
            WHERE entity_type = ? AND entity_key = ?
            """,
            [normalized_type, key],
        ).fetchone()
    except Exception:
        return {}
    finally:
        connection.close()
    if not row:
        return {}
    return {
        "entity_type": row["entity_type"],
        "entity_key": row["entity_key"],
        "title_key": row["title_key"],
        "artist_key": row["artist_key"],
        "album_key": row["album_key"],
        "source_authority": row["source_authority"],
        "source_quality": float(row["source_quality"] or 0.0),
        "popularity": float(row["popularity"] or 0.0),
        "click_count": int(row["click_count"] or 0),
        "play_count": int(row["play_count"] or 0),
        "skip_count": int(row["skip_count"] or 0),
        "payload": _json_loads(row["payload_json"]),
        "official_source_provider": row["official_source_provider"],
        "official_source_key": row["official_source_key"],
        "official_source_authority": row["official_source_authority"],
        "official_confidence": float(row["official_confidence"] or 0.0),
        "learned_popularity": float(row["learned_popularity"] or 0.0),
        "updated_at": float(row["updated_at"] or 0.0),
    }


def annotate_canonical_entity(server: Any, item: Dict[str, Any]) -> Dict[str, Any]:
    annotated = annotate_source_identity(server, item)
    entity = load_canonical_entity(server, entity_type="track", item=annotated)
    if not entity:
        return annotated
    annotated["canonical_registry_entity_key"] = entity.get("entity_key") or ""
    annotated["learned_popularity"] = entity.get("learned_popularity") or 0.0
    annotated["search_click_count"] = entity.get("click_count") or 0
    annotated["search_play_count"] = entity.get("play_count") or 0
    annotated["search_skip_count"] = entity.get("skip_count") or 0
    annotated["official_source_provider"] = entity.get("official_source_provider") or ""
    annotated["official_source_key"] = entity.get("official_source_key") or ""
    annotated["official_source_authority"] = entity.get("official_source_authority") or ""
    annotated["official_confidence"] = entity.get("official_confidence") or 0.0
    if (
        not _text(annotated.get("source_identity_authority"))
        and _text(entity.get("official_source_authority"))
    ):
        annotated["source_identity_authority"] = entity.get("official_source_authority")
        annotated["source_identity_confidence"] = entity.get("official_confidence") or 0.0
    mapped_authority = _identity_source_authority(
        _text(annotated.get("source_identity_authority")),
        float(annotated.get("source_identity_confidence") or 0.0),
    )
    if mapped_authority and _text(annotated.get("source_authority")) in {"", "unknown"}:
        annotated["source_authority"] = mapped_authority
    return annotated






def _trusted_catalog_alias(connection, row, alias_key: str, cache=None) -> bool:
    """Reject stale learned aliases without acquiring a database write lock."""
    source = _text(row["source"])
    key = (row['entity_type'], row['entity_key'], source)
    if cache is not None and key in cache:
        value = cache[key]
        return alias_key in value if isinstance(value, set) else value
    if source == "canonical_search_result":
        item = _json_loads(row["payload_json"])
        if item.get("metadata_source") == "musicbrainz" and "title_aliases" not in item:
            # Old recording adapters appended query text and genre tags to
            # aliases. Neither establishes an intrinsic alternate title.
            item.pop("aliases", None)
            item.pop("search_aliases", None)
        title, artist, album = canonical_track_fields(item, query="")
        aliases = set(_catalog_alias_keys(
            "", entity_type=row["entity_type"], item=item,
            title_key=title, artist_key=artist, album_key=album, include_query_alias=False,
        ))
        if cache is not None:
            cache[key] = aliases
        return alias_key in aliases
    if source in {"search_interaction", "canonical_search_response"}:
        events = connection.execute(
            "SELECT event_type FROM search_entity_events WHERE entity_type=? AND entity_key=?",
            [row["entity_type"], row["entity_key"]],
        )
        types = {str(event[0]) for event in events}
        inferred = {"exact_query_intent", "search_resolution"}
        confirmed = {"play_start", "suggestion_play_start", "result_play", "search_result_play", "play",
                     "detail_open", "artist_open", "album_open", "playlist_open", "result_click", "click",
                     "tap", "save", "like", "add_to_playlist"}
        trusted = not (types & inferred) or bool(types & confirmed)
        if cache is not None:
            cache[key] = trusted
        return trusted
    return True


def load_catalog_entity_memories(
    server: Any,
    *,
    query: str,
    entity_type: str = "track",
    limit: int = 6,
) -> List[Dict[str, Any]]:
    alias_key = search_query_key(query)
    normalized_type = _text(entity_type) or "track"
    if not alias_key:
        return []
    try:
        connection = open_recommendation_store_connection(server)
    except Exception:
        return []
    try:
        rows = connection.execute(
            """
            SELECT a.entity_type, a.entity_key, a.score, a.confidence, a.source,
                   e.display_title, e.display_artist, e.display_album,
                   e.learned_popularity, e.popularity, e.payload_json, e.updated_at
            FROM catalog_entity_aliases a
            JOIN catalog_entities e
              ON e.entity_type = a.entity_type AND e.entity_key = a.entity_key
            WHERE a.alias_key = ? AND a.entity_type = ?
            ORDER BY a.score DESC, a.confidence DESC,
                     e.learned_popularity DESC, e.popularity DESC, a.updated_at DESC
            LIMIT ?
            """,
            [alias_key, normalized_type, max(int(limit or 0), 1)],
        ).fetchall()
        rows = [row for row in rows if _trusted_catalog_alias(connection, row, alias_key)]
    except Exception:
        return []
    finally:
        connection.close()
    memories: List[Dict[str, Any]] = []
    for row in rows:
        payload = _json_loads(row["payload_json"])
        payload["popularity"] = max(
            float(payload.get("popularity") or 0.0),
            float(row["popularity"] or 0.0),
            float(row["learned_popularity"] or 0.0),
        )
        payload["learned_popularity"] = max(
            float(payload.get("learned_popularity") or 0.0),
            float(row["learned_popularity"] or 0.0),
        )
        payload["_catalog_confidence"] = float(row["confidence"] or 0.0)
        payload["_catalog_entity_key"] = str(row["entity_key"] or "")
        title_key, artist_key, _album_key = canonical_track_fields(payload, query=query)
        if not title_key:
            title_key = normalize_track_title(row["display_title"])
        if not artist_key:
            artist_key = normalize_artist_name(row["display_artist"])
        memories.append(
            {
                "user_scope_id": GLOBAL_SEARCH_SCOPE,
                "entity_type": row["entity_type"],
                "entity_key": row["entity_key"],
                "title_key": title_key,
                "artist_key": artist_key,
                "score": float(row["score"] or 0.0)
                + (float(row["learned_popularity"] or 0.0) * 2.0)
                + (float(row["popularity"] or 0.0) * 0.8),
                "confidence": float(row["confidence"] or 0.0),
                "event_count": 1,
                "source": "catalog_entity_alias",
                "payload": payload,
                "updated_at": float(row["updated_at"] or 0.0),
            }
        )
    return memories


def load_catalog_artist_records(
    server: Any,
    *,
    artist_names: Iterable[str],
) -> Dict[str, Dict[str, Any]]:
    """Load artist records by intrinsic aliases and stable identity keys."""
    artist_keys = list(
        dict.fromkeys(
            normalize_artist_name(name)
            for name in artist_names
            if normalize_artist_name(name)
        )
    )
    if not artist_keys:
        return {}
    # Reject legacy query/backfill aliases during reading. A metadata read
    # must never wait for a SQLite writer just to delete unrelated aliases.
    requested = ",".join("(?)" for _ in artist_keys)
    try:
        connection = open_recommendation_store_connection(server)
    except Exception:
        return {}
    try:
        rows = connection.execute(
            f"""
            WITH requested(key) AS (VALUES {requested}), matched_aliases AS MATERIALIZED (
                SELECT a.entity_key, a.alias_key, a.source, a.confidence
                FROM requested r CROSS JOIN catalog_entity_aliases a
                  ON a.alias_key = r.key AND a.entity_type = 'artist'
            ), matches AS (
                SELECT entity_key, alias_key, source, confidence FROM matched_aliases
                UNION ALL
                SELECT r.key, r.key, '', 0 FROM requested r
                WHERE NOT EXISTS (SELECT 1 FROM matched_aliases a WHERE a.entity_key = r.key)
            )
            SELECT e.entity_key, e.confidence, e.learned_popularity,
                   e.popularity, e.payload_json, e.updated_at,
                   a.alias_key AS matched_key,
                   coalesce(a.source, '') AS alias_source,
                   coalesce(a.confidence, 0) AS alias_confidence
            FROM matches a CROSS JOIN catalog_entities e
              ON e.entity_key = a.entity_key AND e.entity_type = 'artist'
            ORDER BY e.confidence DESC, e.learned_popularity DESC,
                     e.popularity DESC, e.updated_at DESC, e.entity_key, a.alias_key
            """,
            artist_keys,
        ).fetchall()
    except Exception:
        return {}
    finally:
        connection.close()
    records: Dict[str, Dict[str, Any]] = {}

    def record_keys(payload: Dict[str, Any], matched_key: Any) -> set[str]:
        keys = {normalize_artist_name(matched_key)}
        musicbrainz_id = _text(
            payload.get("musicbrainz_artist_id")
            or payload.get("artist_mbid")
            or payload.get("mb_artist_id")
        ).casefold()
        canonical_id = _text(
            payload.get("canonical_artist_id")
            or payload.get("canonical_artist_key")
        ).casefold()
        if not musicbrainz_id and canonical_id.startswith(
            "musicbrainz:artist:"
        ):
            musicbrainz_id = canonical_id.removeprefix(
                "musicbrainz:artist:"
            )
        provider_id = _text(
            payload.get("provider_artist_id")
            or payload.get("browseId")
            or payload.get("artist_id")
            or payload.get("id")
        )
        if provider_id.startswith(
            ("musicbrainz:artist:", "artist-name:", "derived:")
        ):
            provider_id = ""
        if musicbrainz_id:
            keys.add(f"mbid:{musicbrainz_id}")
        if provider_id:
            keys.add(f"provider:{provider_id.casefold()}")
        keys.discard("")
        return keys

    def record_priority(payload: Dict[str, Any]) -> tuple[Any, ...]:
        has_musicbrainz_id = any(
            key.startswith("mbid:") for key in record_keys(payload, "")
        )
        has_provider_id = any(
            key.startswith("provider:") for key in record_keys(payload, "")
        )
        return (
            has_musicbrainz_id and has_provider_id,
            has_provider_id,
            str(payload.get("thumbnail") or "").startswith(
                "/artist_artwork/"
            ),
            float(payload.get("_catalog_confidence") or 0.0),
            float(payload.get("_catalog_alias_confidence") or 0.0),
            float(payload.get("_catalog_updated_at") or 0.0),
        )

    for row in rows:
        payload = _json_loads(row["payload_json"])
        alias_source = _text(row["alias_source"]).casefold()
        if alias_source in {
            "query", "search", "backfill", "catalog_backfill", "musicbrainz_query_backfill",
            "catalog_backfill_search_event",
        } or "query_backfill" in alias_source or "search_backfill" in alias_source:
            intrinsic = {
                normalize_artist_name(payload.get("name")),
                *(normalize_artist_name(v) for v in (payload.get("artist_aliases") or [])),
                *(normalize_artist_name(v) for v in (payload.get("aliases") or [])),
            }
            if normalize_artist_name(row["matched_key"]) not in intrinsic:
                continue
        payload["popularity"] = max(
            float(payload.get("popularity") or 0.0),
            float(row["popularity"] or 0.0),
            float(row["learned_popularity"] or 0.0),
        )
        payload["learned_popularity"] = max(
            float(payload.get("learned_popularity") or 0.0),
            float(row["learned_popularity"] or 0.0),
        )
        if not isinstance(payload, dict):
            continue
        payload["_catalog_entity_key"] = _text(row["entity_key"])
        payload["_catalog_confidence"] = float(row["confidence"] or 0.0)
        payload["_catalog_alias_confidence"] = float(
            row["alias_confidence"] or 0.0
        )
        payload["_catalog_alias_source"] = _text(row["alias_source"])
        payload["_catalog_updated_at"] = float(row["updated_at"] or 0.0)
        for key in record_keys(payload, row["matched_key"]):
            previous = records.get(key)
            if previous is None:
                records[key] = payload
                continue
            preferred, secondary = (
                (payload, previous)
                if (normalize_artist_name(payload.get("name")) == key, record_priority(payload))
                > (normalize_artist_name(previous.get("name")) == key, record_priority(previous))
                else (previous, payload)
            )
            combined = _merge_entity_metadata_payload(
                secondary,
                preferred,
                entity_type="artist",
            )
            for metadata_key in (
                "_catalog_entity_key",
                "_catalog_confidence",
                "_catalog_alias_confidence",
                "_catalog_alias_source",
                "_catalog_updated_at",
            ):
                if metadata_key in preferred:
                    combined[metadata_key] = preferred[metadata_key]
            records[key] = combined
    return records


def query_mentions_artist(query: str, artist: str) -> bool:
    """Catalog popularity cannot turn a partial name into an artist query."""
    query_tokens = search_match_key(query).split()
    artist_tokens = search_match_key(artist).split()
    if not artist_tokens:
        return False
    if ''.join(query_tokens) == ''.join(artist_tokens):
        return True
    exact = any(
        query_tokens[i:i + len(artist_tokens)] == artist_tokens
        for i in range(len(query_tokens) - len(artist_tokens) + 1))
    typo = len(query_tokens) == len(artist_tokens) and all(
        a == b or min(len(a), len(b)) >= 4 and SequenceMatcher(None, a, b).ratio() >= .88
        for a, b in zip(query_tokens, artist_tokens))
    return exact or typo


def _intrinsic_catalog_prefix_matches(connection, query_key, entity_type, limit):
    """Read enough display metadata for typeahead without hydrating track bodies."""
    matches = []
    try:
        for row in connection.execute(
            """
            SELECT a.entity_type, e.display_title, e.display_artist, e.display_album
            FROM (
                SELECT entity_type, entity_key FROM catalog_entity_aliases
                WHERE alias_key >= ? AND alias_key < ?
                  AND (? = '' OR entity_type = ?)
                ORDER BY alias_key, score DESC, confidence DESC, updated_at DESC
                LIMIT ?
            ) a
            JOIN catalog_entities e
              ON e.entity_type = a.entity_type AND e.entity_key = a.entity_key
            """,
            [query_key, query_key + chr(0x10ffff), entity_type, entity_type,
             max(8, min(16, limit))],
        ):
            kind, title, artist, album = row
            if kind == "artist":
                name = artist or title
                payload = {"name": name}
                keys = (search_query_key(name),)
            elif kind == "album":
                name = title or album
                payload = {"title": name}
                keys = (search_query_key(name),)
            else:
                payload = {"title": title, "artist": artist}
                keys = tuple(map(search_query_key, (title, artist, f"{title} {artist}")))
            if not any(key.startswith(query_key) for key in keys):
                continue
            matches.append({
                "entity_type": kind,
                "payload": payload,
                "confidence": 1.0 if query_key in keys else 0.85,
                "source": "catalog_entity_prefix",
            })
    except sqlite3.Error:
        # A stalled read can interrupt the cursor after it has yielded a match.
        pass
    return matches[:max(1, limit)]


def load_fuzzy_catalog_entity_memories(
    server: Any,
    *,
    query: str,
    entity_type: str = "",
    limit: int = 12,
    scan_limit: int = 1200,
    deadline: float | None = None,
) -> List[Dict[str, Any]]:
    """Return the best typo/partial/alias matches from the existing catalog."""
    query_key = search_query_key(query)
    normalized_type = _text(entity_type).lower()
    if not query_key:
        return []
    try:
        connection = (
            open_recommendation_store_connection(server) if deadline is None
            else open_recommendation_store_connection_without_init(server)
        )
    except Exception:
        return []
    # Keep short names on token boundaries.  A substring lookup for ``dio``
    # also matches radio/studio/audio and can consume the SQL limit before the
    # real artist or its catalog tracks reach Python's similarity scorer.
    escaped_query = (
        query_key.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    )
    alias_clauses = [
        "a.alias_key = ?",
        "a.alias_key LIKE ? ESCAPE '\\'",
        "a.alias_key LIKE ? ESCAPE '\\'",
        "a.alias_key LIKE ? ESCAPE '\\'",
    ]
    alias_parameters: List[Any] = [
        query_key,
        f"{escaped_query} %",
        f"% {escaped_query}",
        f"% {escaped_query} %",
    ]
    joined = escaped_query.replace(" ", "")
    if len(joined) >= 5:
        alias_clauses.append("replace(a.alias_key, ' ', '') LIKE ? ESCAPE '\\'")
        alias_parameters.append(f"%{joined}%")
    if len(query_key) > 3:
        alias_clauses.append("a.alias_key LIKE ? ESCAPE '\\'")
        alias_parameters.append(f"%{escaped_query}%")
    for token in list(dict.fromkeys(query_key.split()))[:6]:
        if len(token) <= 3:
            continue
        fragment = token[:3].replace("%", "\\%").replace("_", "\\_")
        alias_clauses.extend(
            [
                "a.alias_key LIKE ? ESCAPE '\\'",
                "a.alias_key LIKE ? ESCAPE '\\'",
            ]
        )
        alias_parameters.extend([f"{fragment}%", f"% {fragment}%"])

    requested_types = [normalized_type] if normalized_type else [
        "artist",
        "track",
        "album",
    ]
    row_budget = max(int(scan_limit or 0), 1)
    per_type_budget = row_budget if normalized_type else max(
        row_budget // len(requested_types),
        max(int(limit or 0), 1) * 8,
        64,
    )
    rows = []
    verified_prefix = []
    select_sql = """
        SELECT a.alias_key, a.entity_type, a.entity_key, a.score,
               a.confidence, a.source, e.display_title,
               e.display_artist, e.display_album, e.learned_popularity,
               e.popularity, e.payload_json, e.updated_at
        FROM catalog_entity_aliases a
        JOIN catalog_entities e
          ON e.entity_type = a.entity_type AND e.entity_key = a.entity_key
    """
    try:
        trust_cache = {}
        if deadline is not None:
            # Typeahead can still use history and provider suggestions when the
            # catalog misses its budget. Avoid waiting behind schema migration.
            set_catalog_deadline(connection, deadline)
            intrinsic = _intrinsic_catalog_prefix_matches(connection, query_key, normalized_type, limit)
            if intrinsic:
                return intrinsic
            if time.perf_counter() >= deadline:
                return []
            # Bound the alias index walk before joining full catalog rows.
            # Read every entity type before starting any single type's FTS scan.
            for row in connection.execute(
                """
                SELECT a.alias_key, a.entity_type, a.entity_key, a.score,
                       a.confidence, a.source, e.display_title, e.display_artist,
                       e.display_album, e.learned_popularity, e.popularity,
                       e.payload_json, e.updated_at
                FROM (
                    SELECT alias_key, entity_type, entity_key, score, confidence, source
                    FROM catalog_entity_aliases
                    WHERE alias_key >= ? AND alias_key < ?
                      AND (? = '' OR entity_type = ?)
                    ORDER BY alias_key, score DESC, confidence DESC, updated_at DESC
                    LIMIT ?
                ) a
                JOIN catalog_entities e
                  ON e.entity_type = a.entity_type AND e.entity_key = a.entity_key
                """,
                [query_key, query_key + chr(0x10ffff), normalized_type, normalized_type,
                 max(16, min(48, limit * 3))],
            ).fetchall():
                if _trusted_catalog_alias(connection, row, row["alias_key"], trust_cache):
                    verified_prefix.append(row)
        for requested_type in requested_types:
            if deadline is not None:
                trusted_prefix = [row for row in verified_prefix if row["entity_type"] == requested_type]
            else:
                prefix_rows = connection.execute(
                    select_sql + """
                    WHERE a.alias_key >= ? AND a.alias_key < ? AND a.entity_type = ?
                    ORDER BY CASE WHEN a.alias_key = ? THEN 1 ELSE 0 END DESC,
                             a.score DESC, a.confidence DESC, e.learned_popularity DESC
                    LIMIT ?
                    """,
                    [query_key, query_key + chr(0x10ffff), requested_type, query_key,
                     min(per_type_budget, max(limit * 4, 32))],
                ).fetchall()
                trusted_prefix = [row for row in prefix_rows
                                  if _trusted_catalog_alias(connection, row, row["alias_key"], trust_cache)]
            # Missing domains/typos retain the existing broad similarity path.
            # Never let an unrelated prefix suppress a stronger fuzzy match.
            exact_prefix = any(row['alias_key'] == query_key for row in trusted_prefix)
            indexed = connection.execute("SELECT 1 FROM sqlite_master WHERE name='catalog_search_fts'").fetchone()
            if indexed and any(len(word) >= 3 for word in query_key.split()):
                # MATCH selects compact catalog fields through the inverted
                # index. Payload hydration is bounded; no alias-table scan.
                terms = list(dict.fromkeys([query_key, *query_key.split()]))
                grams = [word[i:i+3] for word in query_key.split() if len(word) >= 4
                         for i in range(len(word)-2)]
                expression = ' OR '.join('"' + term.replace('"', '""') + '"'
                                         for term in terms if len(term) >= 3)
                indexed_sql = """
                    SELECT e.display_title AS alias_key, e.entity_type, e.entity_key,
                           1.0 AS score, e.confidence, 'catalog_field' AS source,
                           e.display_title, e.display_artist, e.display_album,
                           e.learned_popularity, e.popularity, e.payload_json, e.updated_at
                    FROM catalog_search_fts JOIN catalog_entities e ON e.rowid=catalog_search_fts.rowid
                    WHERE catalog_search_fts MATCH ? AND e.entity_type=?
                    ORDER BY bm25(catalog_search_fts, 6.0, 3.0, 1.0) LIMIT ?
                """
                type_rows = connection.execute(indexed_sql, [expression, requested_type, min(per_type_budget, 96)]).fetchall()
                if not type_rows and grams:
                    expression = ' OR '.join('"' + gram.replace('"', '""') + '"'
                                             for gram in list(dict.fromkeys(grams))[:24])
                    type_rows = connection.execute(indexed_sql, [expression, requested_type, min(per_type_budget, 96)]).fetchall()
                rows.extend(type_rows)
                rows.extend(trusted_prefix)
                continue
            type_rows = [] if exact_prefix else connection.execute(
                    f"""
                    SELECT a.alias_key, a.entity_type, a.entity_key, a.score,
                           a.confidence, a.source, e.display_title,
                           e.display_artist, e.display_album, e.learned_popularity,
                           e.popularity, e.payload_json, e.updated_at
                    FROM catalog_entity_aliases a
                    JOIN catalog_entities e
                      ON e.entity_type = a.entity_type AND e.entity_key = a.entity_key
                    WHERE ({' OR '.join(alias_clauses)})
                      AND a.entity_type = ?
                    ORDER BY CASE WHEN a.alias_key = ? THEN 1 ELSE 0 END DESC,
                             a.score DESC, a.confidence DESC,
                             e.learned_popularity DESC, e.popularity DESC,
                             a.updated_at DESC
                    LIMIT ?
                    """,
                    [
                        *alias_parameters,
                        requested_type,
                        query_key,
                        per_type_budget,
                    ],
                ).fetchall()
            rows.extend(trusted_prefix)
            rows.extend(row for row in type_rows if _trusted_catalog_alias(connection, row, row["alias_key"], trust_cache))
    except sqlite3.Error:
        if deadline is None:
            return []
        rows = verified_prefix
    except Exception:
        return []
    finally:
        connection.close()

    if deadline is not None and time.perf_counter() >= deadline:
        # Finish only the small set of verified prefix hits already read. A
        # slow fuzzy expansion should not erase them from typeahead.
        rows = verified_prefix[:max(limit, 1)]
        deadline = None
    best_by_entity: Dict[tuple[str, str], Dict[str, Any]] = {}
    for row in rows:
        if deadline is not None and time.perf_counter() >= deadline:
            break
        alias_key = _text(row["alias_key"])
        payload = _json_loads(row["payload_json"])
        similarity = max(search_text_similarity(query_key, alias_key),
                         track_query_similarity(query_key, row['display_title'], row['display_artist'])
                         if row['entity_type'] == 'track' else 0.0,
                         track_query_evidence(query_key, payload)["alias"]
                         if row['entity_type'] == 'track' else 0.0)
        if similarity < 0.62:
            continue
        payload["popularity"] = max(
            float(payload.get("popularity") or 0.0),
            float(row["popularity"] or 0.0),
            float(row["learned_popularity"] or 0.0),
        )
        payload["learned_popularity"] = max(
            float(payload.get("learned_popularity") or 0.0),
            float(row["learned_popularity"] or 0.0),
        )
        payload["_catalog_confidence"] = float(row["confidence"] or 0.0)
        payload["_catalog_entity_key"] = str(row["entity_key"] or "")
        entity_key = (str(row["entity_type"]), str(row["entity_key"]))
        memory = {
            "user_scope_id": GLOBAL_SEARCH_SCOPE,
            "entity_type": row["entity_type"],
            "entity_key": row["entity_key"],
            "title_key": normalize_track_title(row["display_title"]),
            "artist_key": normalize_artist_name(row["display_artist"]),
            "score": (
                similarity * 6.0
                + min(float(row["score"] or 0.0), 6.0) * 0.15
                + float(row["learned_popularity"] or 0.0)
                + float(row["popularity"] or 0.0) * 0.4
            ),
            "confidence": max(
                similarity,
                min(float(row["confidence"] or 0.0), 1.0) * 0.85,
            ),
            "event_count": 1,
            "source": "catalog_entity_fuzzy",
            "matched_alias": alias_key,
            "match_similarity": similarity,
            "payload": payload,
            "updated_at": float(row["updated_at"] or 0.0),
        }
        previous = best_by_entity.get(entity_key)
        if previous is None or float(memory["score"]) > float(previous["score"]):
            best_by_entity[entity_key] = memory
    ranked = sorted(
        best_by_entity.values(),
        key=lambda item: (
            float(item.get("score") or 0.0),
            float(item.get("confidence") or 0.0),
        ),
        reverse=True,
    )
    result_limit = max(int(limit or 0), 1)
    if normalized_type:
        return ranked[:result_limit]

    # Preserve representation from every entity domain before using remaining
    # space for the strongest candidates.  This prevents a long list of exact
    # title tracks from hiding an exact artist with the same short name.
    reserved_per_type = max(2, min(8, max(result_limit // 3, 1)))
    selected: List[Dict[str, Any]] = []
    selected_keys: set[tuple[str, str]] = set()
    for requested_type in requested_types:
        for memory in (
            item for item in ranked if item.get("entity_type") == requested_type
        ):
            entity_key = (
                str(memory.get("entity_type") or ""),
                str(memory.get("entity_key") or ""),
            )
            if entity_key in selected_keys:
                continue
            selected.append(memory)
            selected_keys.add(entity_key)
            if sum(
                1
                for item in selected
                if item.get("entity_type") == requested_type
            ) >= reserved_per_type:
                break
    for memory in ranked:
        if len(selected) >= result_limit:
            break
        entity_key = (
            str(memory.get("entity_type") or ""),
            str(memory.get("entity_key") or ""),
        )
        if entity_key in selected_keys:
            continue
        selected.append(memory)
        selected_keys.add(entity_key)
    return selected[:result_limit]




def enrich_query_with_musicbrainz(
    server: Any,
    *,
    user_scope_id: str,
    query: str,
    limit: int = 5,
    client: Any | None = None,
) -> Dict[str, Any]:
    """Import trusted MusicBrainz metadata for a query into canonical memory.

    This is a bounded enrichment step. It never returns playable tracks by
    itself; it seeds canonical title/artist/album identity so the existing
    YouTube/YTMusic candidate ranker can choose the right playable source.
    """
    query_key = search_query_key(query)
    result: Dict[str, Any] = {
        "attempted": False,
        "imported": 0,
        "imported_tracks": 0,
        "imported_artists": 0,
        "imported_albums": 0,
        "candidate_count": 0,
        "track_candidate_count": 0,
        "artist_candidate_count": 0,
        "album_candidate_count": 0,
        "error": "",
    }
    if not query_key:
        return result
    existing_tracks = load_catalog_entity_memories(
        server,
        query=query,
        entity_type="track",
        limit=1,
    )
    existing_artists = load_catalog_entity_memories(
        server,
        query=query,
        entity_type="artist",
        limit=1,
    )
    existing_albums = load_catalog_entity_memories(
        server,
        query=query,
        entity_type="album",
        limit=1,
    )
    if existing_tracks and existing_artists and existing_albums:
        result["candidate_count"] = (
            len(existing_tracks) + len(existing_artists) + len(existing_albums)
        )
        return result
    result["attempted"] = True
    try:
        track_items = search_musicbrainz_recording_items(
            query,
            client=client,
            limit=max(1, min(int(limit or 1), 8)),
        )
        artist_items = search_musicbrainz_artist_items(
            query,
            client=client,
            limit=max(1, min(int(limit or 1), 5)),
        )
        album_items = search_musicbrainz_album_items(
            query,
            client=client,
            limit=max(1, min(int(limit or 1), 5)),
        )
    except Exception as exc:
        result["error"] = str(exc)[:240]
        return result
    result["track_candidate_count"] = len(track_items)
    result["artist_candidate_count"] = len(artist_items)
    result["album_candidate_count"] = len(album_items)
    result["candidate_count"] = len(track_items) + len(artist_items) + len(album_items)

    def import_item(item: Dict[str, Any], *, entity_type: str) -> bool:
        try:
            score = float(item.get("musicbrainz_score") or item.get("popularity") or 0.0)
        except (TypeError, ValueError):
            score = 0.0
        confidence = max(0.72, min(0.98, 0.72 + (score * 0.24)))
        return remember_catalog_entity(
            server,
            user_scope_id=user_scope_id or "guest",
            query=query,
            entity_type=entity_type,
            item=item,
            confidence=confidence,
            event_weight=max(0.2, score),
            event_type="musicbrainz_import",
            source="musicbrainz",
        )

    for item in track_items:
        if import_item(item, entity_type="track"):
            result["imported"] += 1
            result["imported_tracks"] += 1
    for item in artist_items:
        if import_item(item, entity_type="artist"):
            result["imported"] += 1
            result["imported_artists"] += 1
    for item in album_items:
        if import_item(item, entity_type="album"):
            result["imported"] += 1
            result["imported_albums"] += 1
    return result


def _search_event_selected_item(payload: Dict[str, Any]) -> tuple[Dict[str, Any], str]:
    selected_item: Dict[str, Any] = {}
    for key in (
        "selected_item",
        "clicked_item",
        "track",
        "item",
        "entity",
    ):
        value = payload.get(key)
        if isinstance(value, dict):
            selected_item = dict(value)
            break
    selected_type = _text(
        payload.get("selected_entity_type")
        or payload.get("clicked_entity_type")
        or payload.get("entity_type")
        or ("track" if selected_item else "")
    )
    return selected_item, selected_type or "track"


def _backfill_seen_keys(server: Any, keys: Iterable[str]) -> set[str]:
    key_list = [_text(key) for key in keys if _text(key)]
    if not key_list:
        return set()
    try:
        connection = open_recommendation_store_connection(server)
    except Exception:
        return set()
    try:
        seen: set[str] = set()
        for index in range(0, len(key_list), 128):
            chunk = key_list[index : index + 128]
            placeholders = ",".join("?" for _ in chunk)
            rows = connection.execute(
                f"""
                SELECT event_key
                FROM search_catalog_backfill_events
                WHERE event_key IN ({placeholders})
                """,
                chunk,
            ).fetchall()
            seen.update(_text(row["event_key"]) for row in rows)
        return seen
    except Exception:
        return set()
    finally:
        connection.close()


def _mark_backfill_events(server: Any, rows: Iterable[tuple[str, str]]) -> int:
    payload = [
        (_text(event_key), _text(source) or "catalog_backfill", time.time())
        for event_key, source in rows
        if _text(event_key)
    ]
    if not payload:
        return 0
    try:
        connection = open_recommendation_store_connection(server)
    except Exception:
        return 0
    try:
        connection.executemany(
            """
            INSERT OR IGNORE INTO search_catalog_backfill_events(
                event_key, source, processed_at
            )
            VALUES (?, ?, ?)
            """,
            payload,
        )
        connection.commit()
        return int(connection.total_changes or 0)
    except Exception:
        return 0
    finally:
        connection.close()


def _stable_backfill_key(prefix: str, values: Dict[str, Any]) -> str:
    raw = json.dumps(values, ensure_ascii=False, sort_keys=True)
    return f"{prefix}:{hashlib.sha1(raw.encode('utf-8')).hexdigest()}"


def backfill_canonical_catalog(
    server: Any,
    *,
    search_event_limit: int = 150,
    canonical_entity_limit: int = 150,
    musicbrainz_query_limit: int = 4,
) -> Dict[str, Any]:
    """Backfill the canonical catalog from stored trusted evidence.

    This is intentionally offline/maintenance-oriented. Live search keeps using
    the direct path; this worker converts past selections and trusted canonical
    rows into stable aliases, source links, and popularity signals.
    """
    result: Dict[str, Any] = {
        "processed_search_events": 0,
        "processed_canonical_entities": 0,
        "processed_musicbrainz_queries": 0,
        "stored_entities": 0,
        "stored_source_identities": 0,
        "marked": 0,
        "error": "",
    }
    try:
        connection = open_recommendation_store_connection(server)
    except Exception as exc:
        result["error"] = str(exc)[:240]
        return result
    try:
        search_rows = connection.execute(
            """
            SELECT id, user_scope_id, query, source, metadata_json, occurred_at
            FROM recommendation_search_events
            ORDER BY occurred_at DESC
            LIMIT ?
            """,
            [max(int(search_event_limit or 0), 1)],
        ).fetchall()
        canonical_rows = connection.execute(
            """
            SELECT entity_type, entity_key, title_key, artist_key, album_key,
                   source_authority, source_quality, popularity,
                   click_count, play_count, skip_count, payload_json,
                   official_source_authority, official_confidence,
                   learned_popularity, updated_at
            FROM search_canonical_entities
            WHERE payload_json IS NOT NULL
              AND payload_json != '{}'
              AND (
                    official_confidence >= 0.68
                 OR source_quality >= 0.72
                 OR play_count > 0
                 OR click_count > 1
                 OR learned_popularity >= 0.08
              )
            ORDER BY learned_popularity DESC, play_count DESC,
                     click_count DESC, official_confidence DESC, updated_at DESC
            LIMIT ?
            """,
            [max(int(canonical_entity_limit or 0), 1)],
        ).fetchall()
    except Exception as exc:
        connection.close()
        result["error"] = str(exc)[:240]
        return result
    finally:
        try:
            connection.close()
        except Exception:
            pass

    search_candidates: List[Dict[str, Any]] = []
    musicbrainz_candidates: List[Dict[str, Any]] = []
    seen_musicbrainz_query_keys: set[str] = set()
    for row in search_rows:
        payload = _json_loads(row["metadata_json"])
        item, entity_type = _search_event_selected_item(payload)
        if not item:
            query = _text(row["query"])
            query_key = search_query_key(query)
            if (
                query
                and query_key
                and query_key not in seen_musicbrainz_query_keys
                and len(musicbrainz_candidates) < max(int(musicbrainz_query_limit or 0), 0)
            ):
                seen_musicbrainz_query_keys.add(query_key)
                musicbrainz_candidates.append(
                    {
                        "event_key": _stable_backfill_key(
                            "musicbrainz_query",
                            {"query_key": query_key},
                        ),
                        "source": "musicbrainz_query_backfill",
                        "user_scope_id": row["user_scope_id"] or "guest",
                        "query": query,
                    }
                )
            continue
        event_key = f"search_event:{row['id']}"
        search_candidates.append(
            {
                "event_key": event_key,
                "source": "recommendation_search_events",
                "user_scope_id": row["user_scope_id"] or "guest",
                "query": row["query"] or "",
                "entity_type": entity_type,
                "item": item,
                "confidence": max(0.62, min(float(payload.get("confidence") or 0.82), 0.98)),
                "event_weight": max(1.0, float(payload.get("event_weight") or 1.0)),
                "event_type": _text(payload.get("event_type") or row["source"]) or "search_interaction",
            }
        )

    canonical_candidates: List[Dict[str, Any]] = []
    for row in canonical_rows:
        payload = _json_loads(row["payload_json"])
        if not payload:
            continue
        event_key = f"canonical_entity:{row['entity_type']}:{row['entity_key']}"
        confidence = max(
            float(row["official_confidence"] or 0.0),
            min(float(row["source_quality"] or 0.0), 1.0),
            min(1.0, 0.52 + float(row["learned_popularity"] or 0.0)),
        )
        canonical_candidates.append(
            {
                "event_key": event_key,
                "source": "search_canonical_entities",
                "user_scope_id": GLOBAL_SEARCH_SCOPE,
                "query": row["title_key"] or payload.get("title") or "",
                "entity_type": row["entity_type"] or "track",
                "item": payload,
                "confidence": max(0.62, min(confidence, 0.98)),
                "event_weight": max(
                    0.5,
                    float(row["learned_popularity"] or 0.0)
                    + (float(row["play_count"] or 0) * 0.12)
                    + (float(row["click_count"] or 0) * 0.05),
                ),
                "event_type": "canonical_backfill",
            }
        )

    all_keys = [
        candidate["event_key"]
        for candidate in search_candidates + canonical_candidates + musicbrainz_candidates
    ]
    seen_keys = _backfill_seen_keys(server, all_keys)
    marked_rows: List[tuple[str, str]] = []

    for candidate in musicbrainz_candidates:
        if candidate["event_key"] in seen_keys:
            continue
        enrichment = enrich_query_with_musicbrainz(
            server,
            user_scope_id=candidate["user_scope_id"],
            query=candidate["query"],
            limit=5,
        )
        if enrichment.get("imported") or enrichment.get("candidate_count"):
            result["processed_musicbrainz_queries"] += 1
            result["stored_entities"] += int(enrichment.get("imported") or 0)
            marked_rows.append((candidate["event_key"], candidate["source"]))

    for candidate in search_candidates:
        if candidate["event_key"] in seen_keys:
            continue
        if remember_search_resolution(
            server,
            user_scope_id=candidate["user_scope_id"],
            query=candidate["query"],
            entity_type=candidate["entity_type"],
            item=candidate["item"],
            confidence=candidate["confidence"],
            event_weight=candidate["event_weight"],
            event_type=candidate["event_type"],
            source="catalog_backfill_search_event",
        ):
            result["processed_search_events"] += 1
            result["stored_entities"] += 1
            if remember_source_identity(server, candidate["item"], confidence_floor=0.55):
                result["stored_source_identities"] += 1
            marked_rows.append((candidate["event_key"], candidate["source"]))

    for candidate in canonical_candidates:
        if candidate["event_key"] in seen_keys:
            continue
        if remember_catalog_entity(
            server,
            user_scope_id=candidate["user_scope_id"],
            query=candidate["query"],
            entity_type=candidate["entity_type"],
            item=candidate["item"],
            confidence=candidate["confidence"],
            event_weight=candidate["event_weight"],
            event_type=candidate["event_type"],
            source="canonical_catalog_backfill",
        ):
            result["processed_canonical_entities"] += 1
            result["stored_entities"] += 1
            if remember_source_identity(server, candidate["item"], confidence_floor=0.55):
                result["stored_source_identities"] += 1
            marked_rows.append((candidate["event_key"], candidate["source"]))

    result["marked"] = _mark_backfill_events(server, marked_rows)
    return result


def _memory_scopes(user_scope_id: str) -> List[str]:
    normalized_scope = _text(user_scope_id) or "guest"
    if normalized_scope and normalized_scope != "guest":
        return [normalized_scope, GLOBAL_SEARCH_SCOPE]
    return [GLOBAL_SEARCH_SCOPE]


def _alias_keys_for_entity(
    query_key: str,
    *,
    title_key: str,
    artist_key: str,
    extra_aliases: Iterable[Any] = (),
) -> List[str]:
    aliases: List[str] = []

    def add(value: str) -> None:
        key = search_query_key(value)
        if key and key not in aliases:
            aliases.append(key)

    add(query_key)
    for alias in extra_aliases or []:
        add(_text(alias))
    if title_key:
        add(title_key)
    if title_key and artist_key:
        add(f"{artist_key} {title_key}")
        add(f"{title_key} {artist_key}")
        compact_title = re.sub(r"\b(the|and|n|of|a|an|to)\b", " ", title_key)
        compact_title = re.sub(r"\s+", " ", compact_title).strip()
        if compact_title and compact_title != title_key:
            add(compact_title)
            add(f"{artist_key} {compact_title}")
            add(f"{compact_title} {artist_key}")
        compact_artist = re.sub(r"\b(the|and|n|of|a|an)\b", " ", artist_key)
        compact_artist = re.sub(r"\s+", " ", compact_artist).strip()
        if compact_artist and compact_artist != artist_key:
            add(f"{compact_artist} {title_key}")
            add(f"{title_key} {compact_artist}")
            if compact_title and compact_title != title_key:
                add(f"{compact_artist} {compact_title}")
                add(f"{compact_title} {compact_artist}")
        initials = "".join(
            token[0]
            for token in artist_key.split()
            if token and token not in {"the", "and", "of", "a", "an"}
        )
        if len(initials) >= 2:
            add(f"{initials} {title_key}")
            add(f"{title_key} {initials}")
    return aliases


def _item_alias_values(item: Dict[str, Any]) -> List[str]:
    aliases: List[str] = []

    def add(value: Any) -> None:
        text = _text(value)
        if text and text not in aliases:
            aliases.append(text)

    title = _text(item.get("title") or item.get("name"))
    artist = _text(
        item.get("artist")
        or item.get("artist_name")
        or item.get("channel")
        or item.get("author")
    )
    album = _text(item.get("album") or item.get("album_name"))
    add(title)
    add(artist)
    add(album)
    if title and artist:
        add(f"{artist} {title}")
        add(f"{title} {artist}")
    if album and artist:
        add(f"{artist} {album}")
        add(f"{album} {artist}")
    stripped_title = re.sub(r"\([^)]*\)|\[[^\]]*\]", " ", title)
    stripped_title = re.sub(
        r"\b(official|audio|video|lyrics?|remaster(?:ed)?|deluxe|edition|single|live)\b",
        " ",
        stripped_title,
        flags=re.IGNORECASE,
    )
    stripped_title = re.sub(r"\s+", " ", stripped_title).strip()
    if stripped_title and stripped_title != title:
        add(stripped_title)
        if artist:
            add(f"{artist} {stripped_title}")
            add(f"{stripped_title} {artist}")
    for alias in search_title_aliases(item):
        add(alias)
    raw_aliases = item.get("aliases") or item.get("search_aliases") or []
    if isinstance(raw_aliases, str):
        add(raw_aliases)
    elif isinstance(raw_aliases, (list, tuple, set)):
        for alias in raw_aliases:
            add(alias)
    return aliases


def _catalog_alias_keys(
    query_key: str,
    *,
    entity_type: str,
    item: Dict[str, Any],
    title_key: str,
    artist_key: str,
    album_key: str,
    include_query_alias: bool = True,
) -> List[str]:
    normalized_type = _text(entity_type) or "track"
    aliases: List[str] = []

    def add(value: str) -> None:
        key = search_query_key(value)
        if key and key not in aliases:
            aliases.append(key)

    if normalized_type == "track":
        for key in _alias_keys_for_entity(
            query_key if include_query_alias else "",
            title_key=title_key,
            artist_key=artist_key,
            extra_aliases=_item_alias_values(item),
        ):
            add(key)
    elif normalized_type == "artist":
        if include_query_alias:
            add(query_key)
        add(artist_key)
        add(_text(item.get("name") or item.get("artist") or item.get("channel")))
        for alias in item.get("artist_aliases") or []:
            add(_text(alias))
    elif normalized_type == "album":
        if include_query_alias:
            add(query_key)
        add(album_key)
        if album_key and artist_key:
            add(f"{artist_key} {album_key}")
            add(f"{album_key} {artist_key}")
    else:
        if include_query_alias:
            add(query_key)
    raw_aliases = item.get("aliases") or item.get("search_aliases") or []
    if isinstance(raw_aliases, (list, tuple, set)):
        for alias in raw_aliases:
            add(_text(alias))
    elif isinstance(raw_aliases, str):
        add(raw_aliases)
    return aliases


def remove_untrusted_catalog_query_aliases(
    server: Any,
    *,
    query: str,
) -> int:
    """Remove broad response aliases while retaining intrinsic entity aliases.

    Search-result hydration previously attached the submitted query to every
    returned track and album. That made an unrelated lower-ranked result a
    future exact match. Clean only those hydration aliases; selected-result
    and interaction aliases remain authoritative.
    """

    alias_key = search_query_key(query)
    if not alias_key:
        return 0
    try:
        connection = open_recommendation_store_connection(server)
    except Exception:
        return 0
    removed = 0
    try:
        rows = connection.execute(
            """
            SELECT a.entity_type, a.entity_key, e.payload_json
            FROM catalog_entity_aliases a
            JOIN catalog_entities e
              ON e.entity_type = a.entity_type AND e.entity_key = a.entity_key
            WHERE a.alias_key = ? AND a.source = ?
            """,
            [alias_key, "canonical_search_result"],
        ).fetchall()
        for row in rows:
            entity_type = _text(row["entity_type"]) or "track"
            item = _json_loads(row["payload_json"])
            title_key, artist_key, album_key = canonical_track_fields(
                item,
                query="",
            )
            safe_aliases = _catalog_alias_keys(
                "",
                entity_type=entity_type,
                item=item,
                title_key=title_key,
                artist_key=artist_key,
                album_key=album_key,
                include_query_alias=False,
            )
            if alias_key in safe_aliases:
                continue
            cursor = connection.execute(
                """
                DELETE FROM catalog_entity_aliases
                WHERE alias_key = ? AND entity_type = ? AND entity_key = ?
                  AND source = ?
                """,
                [
                    alias_key,
                    entity_type,
                    row["entity_key"],
                    "canonical_search_result",
                ],
            )
            removed += max(int(cursor.rowcount or 0), 0)
        connection.commit()
    except Exception:
        return 0
    finally:
        connection.close()
    return removed


def remove_unconfirmed_display_memories(
    server: Any,
    *,
    query: str,
) -> int:
    """Remove query links learned from display alone, preserving real actions.

    Older clients sent the first displayed track as ``exact_query_intent`` and
    the backend stored each automatic ``search_resolution`` as if it were a
    selection. Neither is a click or play, but both could train an incorrect
    homonym repeatedly.
    """
    query_key = search_query_key(query)
    if not query_key:
        return 0
    try:
        connection = open_recommendation_store_connection(server)
    except Exception:
        return 0
    removed = 0
    confirmed_event_types = (
        "play_start",
        "suggestion_play_start",
        "result_play",
        "search_result_play",
        "play",
        "detail_open",
        "artist_open",
        "album_open",
        "playlist_open",
        "result_click",
        "click",
        "tap",
        "save",
        "like",
        "add_to_playlist",
    )
    placeholders = ",".join("?" for _ in confirmed_event_types)
    try:
        rows = connection.execute(
            """
            SELECT DISTINCT entity_type, entity_key
            FROM (
                SELECT entity_type, entity_key
                FROM search_query_memory
                WHERE query_key = ?
                UNION ALL
                SELECT entity_type, entity_key
                FROM search_query_aliases
                WHERE alias_key = ?
                  AND source IN ('search_interaction', 'canonical_search_response')
            )
            """,
            [query_key, query_key],
        ).fetchall()
        for row in rows:
            entity_type = _text(row["entity_type"])
            entity_key = _text(row["entity_key"])
            inferred = connection.execute(
                """
                SELECT sum(event_count) AS event_count
                FROM search_entity_events
                WHERE entity_type = ? AND entity_key = ?
                  AND event_type IN ('exact_query_intent', 'search_resolution')
                """,
                [entity_type, entity_key],
            ).fetchone()
            if not inferred or int(inferred["event_count"] or 0) <= 0:
                continue
            confirmed = connection.execute(
                f"""
                SELECT 1
                FROM search_entity_events
                WHERE entity_type = ? AND entity_key = ?
                  AND event_type IN ({placeholders})
                LIMIT 1
                """,
                [entity_type, entity_key, *confirmed_event_types],
            ).fetchone()
            if confirmed:
                continue
            cursor = connection.execute(
                """
                DELETE FROM search_query_memory
                WHERE query_key = ? AND entity_type = ? AND entity_key = ?
                """,
                [query_key, entity_type, entity_key],
            )
            removed += max(int(cursor.rowcount or 0), 0)
            cursor = connection.execute(
                """
                DELETE FROM search_query_aliases
                WHERE alias_key = ? AND entity_type = ? AND entity_key = ?
                  AND source IN ('search_interaction', 'canonical_search_response')
                """,
                [query_key, entity_type, entity_key],
            )
            removed += max(int(cursor.rowcount or 0), 0)
            cursor = connection.execute(
                """
                DELETE FROM catalog_entity_aliases
                WHERE alias_key = ? AND entity_type = ? AND entity_key = ?
                  AND source IN ('search_interaction', 'canonical_search_response')
                """,
                [query_key, entity_type, entity_key],
            )
            removed += max(int(cursor.rowcount or 0), 0)
            cursor = connection.execute(
                """
                DELETE FROM search_entity_events
                WHERE entity_type = ? AND entity_key = ?
                  AND event_type IN ('exact_query_intent', 'search_resolution')
                """,
                [entity_type, entity_key],
            )
            removed += max(int(cursor.rowcount or 0), 0)
        connection.commit()
    except Exception:
        return 0
    finally:
        connection.close()
    return removed


def _artist_metadata_conflicts(existing: Dict[str, Any], incoming: Dict[str, Any]) -> bool:
    def identities(payload):
        provider = _text(payload.get('provider_artist_id') or payload.get('browseId')
                         or payload.get('artist_id') or payload.get('id'))
        if provider.startswith(('musicbrainz:', 'artist-name:', 'derived:', 'provider:')):
            provider = ''
        canonical = _text(payload.get('canonical_artist_id') or payload.get('canonical_artist_key')).casefold()
        if not canonical.startswith('musicbrainz:artist:'):
            canonical = ''
        name = normalize_artist_name(payload.get('name') or payload.get('artist'))
        return provider, canonical, name
    left, right = identities(existing), identities(incoming)
    if left[1] and right[1] and left[1] != right[1]:
        return True
    same_canonical = bool(left[1] and left[1] == right[1])
    same_provider = bool(left[0] and left[0] == right[0])
    if left[0] and right[0] and left[0] != right[0] and not same_canonical:
        return True
    return bool(left[2] and right[2] and left[2] != right[2]
                and not same_canonical and not same_provider)


def _merge_entity_metadata_payload(
    existing: Dict[str, Any],
    incoming: Dict[str, Any],
    *,
    entity_type: str,
) -> Dict[str, Any]:
    """Preserve rich catalog metadata when a thinner search row arrives."""
    if entity_type == 'artist' and _artist_metadata_conflicts(existing, incoming):
        # Alias overlap or popularity cannot transfer identity, art or aliases
        # across two distinct artists. The caller's preferred record stands alone.
        return dict(incoming)
    merged = dict(existing or {})
    for key, value in dict(incoming or {}).items():
        if value not in (None, "", [], {}):
            merged[key] = value

    incoming_thumbnail = catalog_thumbnail_url(
        incoming,
        entity_type=entity_type,
    )
    existing_thumbnail = catalog_thumbnail_url(
        existing,
        entity_type=entity_type,
    )
    supplied_artwork = []
    for key in (
            "thumbnail",
            "thumbnails",
            "artwork_url",
            "artwork",
            "cover_url",
            "cover",
            "image_url",
            "image",
            "images",
            "artwork_source_url",
            "artwork_source_urls",
        ):
        value = incoming.get(key)
        supplied_artwork.extend(value if isinstance(value, list) else [value])
    valid_sources = catalog_artwork_source_urls(incoming, entity_type=entity_type)
    incoming_has_explicit_artwork = any(
        (value.get("url") or value.get("src") if isinstance(value, dict) else value)
        in [*valid_sources, *([incoming_thumbnail] if incoming_thumbnail.startswith("/") else [])]
        for value in supplied_artwork if value
    )
    existing_has_verified_entity_artwork = existing_thumbnail.startswith(
        "/entity_artwork/"
    )
    incoming_has_verified_entity_artwork = incoming_thumbnail.startswith(
        "/entity_artwork/"
    )
    incoming_invalidates_entity_artwork = bool(
        entity_type in {"album", "playlist"}
        and _text(incoming.get("artwork_cache_status")).casefold() == "missing"
        and _text(incoming.get("artwork_cache_token"))
        == _text(existing.get("artwork_cache_token"))
    )
    if incoming_invalidates_entity_artwork:
        merged.pop("thumbnail", None)
    elif existing_has_verified_entity_artwork and not incoming_has_verified_entity_artwork:
        merged["thumbnail"] = existing_thumbnail
        for key in (
            "artwork_cache_status",
            "artwork_cache_identity",
            "artwork_cache_token",
            "artwork_cached_at",
        ):
            if existing.get(key) not in (None, "", [], {}):
                merged[key] = existing[key]
    elif incoming_thumbnail and (
        incoming_has_explicit_artwork or not existing_thumbnail
    ):
        merged["thumbnail"] = incoming_thumbnail
    elif existing_thumbnail:
        merged["thumbnail"] = existing_thumbnail
    else:
        merged.pop("thumbnail", None)

    if entity_type != "artist":
        sources = catalog_artwork_source_urls(merged, entity_type=entity_type)
        if sources:
            merged["artwork_source_urls"] = sources
            merged["artwork_source_url"] = sources[0]
        else:
            merged.pop("artwork_source_urls", None)
            merged.pop("artwork_source_url", None)
        return merged

    artwork_sources: List[str] = []
    for payload in (incoming, existing):
        for url in catalog_artwork_source_urls(payload, entity_type="artist"):
            if url not in artwork_sources:
                artwork_sources.append(url)
    if artwork_sources:
        merged["artwork_source_urls"] = artwork_sources
        merged["artwork_source_url"] = artwork_sources[0]
        if not str(merged.get("thumbnail") or "").startswith(
            "/artist_artwork/"
        ):
            merged["thumbnail"] = artwork_sources[0]

    aliases: List[str] = []
    for payload in (existing, incoming):
        for value in (
            payload.get("name"),
            payload.get("artist"),
            *(payload.get("artist_aliases") or []),
            *(payload.get("aliases") or []),
        ):
            alias = normalize_artist_name(value)
            if alias and alias not in aliases:
                aliases.append(alias)
    if aliases:
        merged["artist_aliases"] = aliases

    existing_canonical_id = _text(
        existing.get("canonical_artist_id")
        or existing.get("canonical_artist_key")
    )
    incoming_canonical_id = _text(
        incoming.get("canonical_artist_id")
        or incoming.get("canonical_artist_key")
    )
    if existing_canonical_id.startswith("musicbrainz:artist:") and not (
        incoming_canonical_id.startswith("musicbrainz:artist:")
    ):
        merged["canonical_artist_id"] = existing_canonical_id
    return merged


def _artist_catalog_duplicate_keys(
    item: Dict[str, Any],
    *,
    canonical_key: str,
) -> List[str]:
    if not canonical_key.startswith("musicbrainz:artist:"):
        return []
    provider_id = _text(
        item.get("provider_artist_id")
        or item.get("browseId")
        or item.get("artist_id")
        or item.get("id")
    )
    if not provider_id or provider_id.startswith(
        ("musicbrainz:artist:", "artist-name:", "derived:")
    ):
        return []
    provider_key = f"provider:artist:{provider_id.casefold()}"
    return [provider_key] if provider_key != canonical_key else []


def remember_catalog_entity(
    server: Any,
    *,
    user_scope_id: str,
    query: str,
    entity_type: str,
    item: Dict[str, Any],
    confidence: float,
    event_weight: float = 1.0,
    event_type: str = "",
    source: str = "search_catalog",
    learn_query_alias: bool = True,
) -> bool:
    if not isinstance(item, dict):
        return False
    normalized_type = _text(entity_type) or "track"
    query_key = search_query_key(query)
    entity_key = catalog_entity_key(normalized_type, item, query=query)
    if not entity_key:
        return False
    title_key, artist_key, album_key = canonical_track_fields(item, query=query)
    if normalized_type == "artist" and not artist_key:
        artist_key = catalog_entity_key("artist", item, query=query)
    if normalized_type == "album" and not album_key:
        album_key = normalize_album_title(item.get("title") or item.get("name") or item.get("album"))
    safe_confidence = max(0.0, min(float(confidence or 0.0), 1.0))
    weight = max(float(event_weight or 0.0), 0.0)
    popularity_delta = _event_popularity_delta(event_type or source, weight)
    now = time.time()
    try:
        connection = open_recommendation_store_connection(server)
    except Exception:
        return False
    try:
        stored_item = dict(item)
        duplicate_popularity = 0.0
        duplicate_keys = (
            _artist_catalog_duplicate_keys(
                stored_item,
                canonical_key=entity_key,
            )
            if normalized_type == "artist"
            else []
        )
        if duplicate_keys:
            placeholders = ",".join("?" for _ in duplicate_keys)
            duplicate_rows = connection.execute(
                f"""
                SELECT entity_key, confidence, popularity,
                       learned_popularity, payload_json
                FROM catalog_entities
                WHERE entity_type = 'artist'
                  AND entity_key IN ({placeholders})
                """,
                duplicate_keys,
            ).fetchall()
            for row in duplicate_rows:
                stored_item = _merge_entity_metadata_payload(
                    _json_loads(row["payload_json"]),
                    stored_item,
                    entity_type=normalized_type,
                )
                safe_confidence = max(
                    safe_confidence,
                    float(row["confidence"] or 0.0),
                )
                popularity_delta = max(
                    popularity_delta,
                    float(row["learned_popularity"] or 0.0),
                )
                duplicate_popularity = max(
                    duplicate_popularity,
                    float(row["popularity"] or 0.0),
                )
        existing_row = connection.execute(
            """
            SELECT confidence, payload_json
            FROM catalog_entities
            WHERE entity_type = ? AND entity_key = ?
            """,
            [normalized_type, entity_key],
        ).fetchone()
        if existing_row:
            existing_payload = _json_loads(existing_row["payload_json"])
            stored_item = _merge_entity_metadata_payload(
                existing_payload,
                stored_item,
                entity_type=normalized_type,
            )
            safe_confidence = max(
                safe_confidence,
                float(existing_row["confidence"] or 0.0),
            )
        repaired_thumbnail = catalog_thumbnail_url(stored_item, entity_type=normalized_type)
        if repaired_thumbnail:
            stored_item["thumbnail"] = repaired_thumbnail
        else:
            stored_item.pop("thumbnail", None)
        artwork_sources = catalog_artwork_source_urls(stored_item, entity_type=normalized_type)
        if artwork_sources:
            stored_item["artwork_source_urls"] = artwork_sources
            stored_item["artwork_source_url"] = artwork_sources[0]
        else:
            stored_item.pop("artwork_source_urls", None)
            stored_item.pop("artwork_source_url", None)
        display = _entity_display_fields(stored_item)
        identity = infer_source_identity(stored_item)
        alias_keys = _catalog_alias_keys(
            query_key,
            entity_type=normalized_type,
            item=stored_item,
            title_key=title_key,
            artist_key=artist_key,
            album_key=album_key,
            include_query_alias=learn_query_alias,
        )
        connection.execute(
            """
            INSERT INTO catalog_entities(
                entity_type, entity_key, display_title, display_artist, display_album,
                confidence, popularity, learned_popularity, payload_json, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(entity_type, entity_key) DO UPDATE SET
                display_title = CASE
                    WHEN excluded.confidence >= catalog_entities.confidence
                    THEN excluded.display_title
                    ELSE catalog_entities.display_title
                END,
                display_artist = CASE
                    WHEN excluded.confidence >= catalog_entities.confidence
                    THEN excluded.display_artist
                    ELSE catalog_entities.display_artist
                END,
                display_album = CASE
                    WHEN excluded.confidence >= catalog_entities.confidence
                    THEN excluded.display_album
                    ELSE catalog_entities.display_album
                END,
                confidence = max(catalog_entities.confidence, excluded.confidence),
                popularity = max(catalog_entities.popularity, excluded.popularity),
                learned_popularity = max(0, min(1.0, catalog_entities.learned_popularity + excluded.learned_popularity)),
                payload_json = CASE
                    WHEN excluded.confidence >= catalog_entities.confidence
                    THEN excluded.payload_json
                    ELSE catalog_entities.payload_json
                END,
                updated_at = excluded.updated_at
            """,
            [
                normalized_type,
                entity_key,
                display["display_title"],
                display["display_artist"],
                display["display_album"],
                safe_confidence,
                max(normalized_popularity(stored_item), duplicate_popularity),
                popularity_delta,
                pack_catalog_payload(_json_dumps(stored_item)),
                now,
            ],
        )
        for duplicate_key in duplicate_keys:
            for table in (
                "catalog_entity_aliases",
                "catalog_entity_sources",
                "catalog_entity_metrics",
            ):
                connection.execute(
                    f"""
                    UPDATE OR IGNORE {table}
                    SET entity_key = ?
                    WHERE entity_type = 'artist' AND entity_key = ?
                    """,
                    [entity_key, duplicate_key],
                )
                connection.execute(
                    f"""
                    DELETE FROM {table}
                    WHERE entity_type = 'artist' AND entity_key = ?
                    """,
                    [duplicate_key],
                )
            connection.execute(
                """
                DELETE FROM catalog_entities
                WHERE entity_type = 'artist' AND entity_key = ?
                """,
                [duplicate_key],
            )
        for alias_key in alias_keys:
            connection.execute(
                """
                INSERT INTO catalog_entity_aliases(
                    alias_key, entity_type, entity_key, score, confidence, source, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(alias_key, entity_type, entity_key) DO UPDATE SET
                    score = catalog_entity_aliases.score + excluded.score,
                    confidence = max(catalog_entity_aliases.confidence, excluded.confidence),
                    source = excluded.source,
                    updated_at = excluded.updated_at
                """,
                [
                    alias_key,
                    normalized_type,
                    entity_key,
                    (safe_confidence * 1.8) + weight,
                    safe_confidence,
                    source,
                    now,
                ],
            )
        if identity:
            connection.execute(
                """
                INSERT INTO catalog_entity_sources(
                    entity_type, entity_key, source_provider, source_key,
                    source_authority, confidence, payload_json, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(entity_type, entity_key, source_provider, source_key) DO UPDATE SET
                    source_authority = CASE
                        WHEN excluded.confidence >= catalog_entity_sources.confidence
                        THEN excluded.source_authority
                        ELSE catalog_entity_sources.source_authority
                    END,
                    confidence = max(catalog_entity_sources.confidence, excluded.confidence),
                    payload_json = excluded.payload_json,
                    updated_at = excluded.updated_at
                """,
                [
                    normalized_type,
                    entity_key,
                    _text(identity.get("source_provider")),
                    _text(identity.get("source_key")),
                    _text(identity.get("authority")),
                    float(identity.get("confidence") or 0.0),
                    pack_catalog_payload(_json_dumps(identity)),
                    now,
                ],
            )
        metric_name = _text(event_type or source) or "catalog_resolution"
        connection.execute(
            """
            INSERT INTO catalog_entity_metrics(
                entity_type, entity_key, metric_name, score, event_count, updated_at
            )
            VALUES (?, ?, ?, ?, 1, ?)
            ON CONFLICT(entity_type, entity_key, metric_name) DO UPDATE SET
                score = catalog_entity_metrics.score + excluded.score,
                event_count = catalog_entity_metrics.event_count + 1,
                updated_at = excluded.updated_at
            """,
            [normalized_type, entity_key, metric_name, popularity_delta, now],
        )
        connection.commit()
        return True
    except Exception:
        return False
    finally:
        connection.close()


def remember_source_identity(
    server: Any,
    item: Dict[str, Any],
    *,
    confidence_floor: float = 0.0,
) -> bool:
    identity = infer_source_identity(item)
    provider = _text(identity.get("source_provider"))
    source_key = _text(identity.get("source_key"))
    if not provider or not source_key:
        return False
    confidence = float(identity.get("confidence") or 0.0)
    if confidence < confidence_floor:
        return False
    now = time.time()
    try:
        connection = open_recommendation_store_connection(server)
    except Exception:
        return False
    try:
        connection.execute(
            """
            INSERT INTO search_source_identities(
                source_provider, source_key, source_name, authority,
                confidence, evidence_json, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(source_provider, source_key) DO UPDATE SET
                source_name = CASE
                    WHEN excluded.confidence >= search_source_identities.confidence
                    THEN excluded.source_name
                    ELSE search_source_identities.source_name
                END,
                authority = CASE
                    WHEN excluded.confidence >= search_source_identities.confidence
                    THEN excluded.authority
                    ELSE search_source_identities.authority
                END,
                confidence = max(search_source_identities.confidence, excluded.confidence),
                evidence_json = excluded.evidence_json,
                updated_at = excluded.updated_at
            """,
            [
                provider,
                source_key,
                _text(identity.get("source_name")),
                _text(identity.get("authority")),
                confidence,
                _json_dumps(identity.get("evidence")),
                now,
            ],
        )
        connection.commit()
        return True
    except Exception:
        return False
    finally:
        connection.close()




def remember_search_resolution(
    server: Any,
    *,
    user_scope_id: str,
    query: str,
    entity_type: str,
    item: Dict[str, Any],
    confidence: float,
    event_weight: float = 1.0,
    event_type: str = "",
    source: str = "search_resolution",
) -> bool:
    if not isinstance(item, dict):
        return False
    item = annotate_source_identity(server, item)
    query_key = search_query_key(query)
    if not query_key:
        return False
    normalized_type = _text(entity_type) or "track"
    adapter = SearchServerAdapter(server)
    title_key, artist_key, album_key = canonical_track_fields(item, query=query)
    entity_key = _entity_key(normalized_type, item)
    if not entity_key:
        return False
    now = time.time()
    safe_confidence = max(0.0, min(float(confidence or 0.0), 1.0))
    weight = max(float(event_weight or 0.0), 0.0)
    normalized_event_type = _text(event_type) or _text(source) or "search_resolution"
    popularity_delta = _event_popularity_delta(normalized_event_type, weight)
    click_delta, play_delta, skip_delta = _event_counter_columns(normalized_event_type)
    selected_result_bonus = (
        1.25
        if normalized_event_type in {"result_click", "result_play", "play", "search_result_play"}
        else 0.0
    )
    entity_payload = dict(item)
    canonical_query_key = title_key or query_key
    source_identity = infer_source_identity(item)
    official_fields = _official_source_fields(item)
    memory_payload = {
        "source": source,
        "title": item.get("title") or item.get("name") or "",
        "artist": item.get("artist") or item.get("artist_name") or item.get("channel") or "",
        "thumbnail": item.get("thumbnail") or item.get("image") or "",
        "source_quality_score": item.get("source_quality_score"),
        "source_identity_authority": item.get("source_identity_authority") or "",
        "canonical_query_key": canonical_query_key,
    }
    try:
        connection = open_recommendation_store_connection(server)
    except Exception:
        return False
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
            ON CONFLICT(entity_type, entity_key) DO UPDATE SET
                title_key = excluded.title_key,
                artist_key = excluded.artist_key,
                album_key = excluded.album_key,
                source_authority = excluded.source_authority,
                source_quality = max(search_canonical_entities.source_quality, excluded.source_quality),
                popularity = max(search_canonical_entities.popularity, excluded.popularity),
                click_count = search_canonical_entities.click_count + excluded.click_count,
                play_count = search_canonical_entities.play_count + excluded.play_count,
                skip_count = search_canonical_entities.skip_count + excluded.skip_count,
                payload_json = excluded.payload_json,
                official_source_provider = CASE
                    WHEN excluded.official_confidence >= search_canonical_entities.official_confidence
                    THEN excluded.official_source_provider
                    ELSE search_canonical_entities.official_source_provider
                END,
                official_source_key = CASE
                    WHEN excluded.official_confidence >= search_canonical_entities.official_confidence
                    THEN excluded.official_source_key
                    ELSE search_canonical_entities.official_source_key
                END,
                official_source_authority = CASE
                    WHEN excluded.official_confidence >= search_canonical_entities.official_confidence
                    THEN excluded.official_source_authority
                    ELSE search_canonical_entities.official_source_authority
                END,
                official_confidence = max(search_canonical_entities.official_confidence, excluded.official_confidence),
                learned_popularity = max(0, min(1.0, search_canonical_entities.learned_popularity + excluded.learned_popularity)),
                updated_at = excluded.updated_at
            """,
            [
                normalized_type,
                entity_key,
                title_key,
                artist_key,
                album_key,
                catalog_source_authority(item),
                source_quality_score(adapter, item),
                normalized_popularity(item),
                click_delta,
                play_delta,
                skip_delta,
                _json_dumps(entity_payload),
                official_fields["official_source_provider"],
                official_fields["official_source_key"],
                official_fields["official_source_authority"],
                official_fields["official_confidence"],
                popularity_delta,
                now,
            ],
        )
        connection.execute(
            """
            INSERT INTO search_entity_events(
                entity_type, entity_key, event_type, event_count, score, updated_at
            )
            VALUES (?, ?, ?, 1, ?, ?)
            ON CONFLICT(entity_type, entity_key, event_type) DO UPDATE SET
                event_count = search_entity_events.event_count + 1,
                score = search_entity_events.score + excluded.score,
                updated_at = excluded.updated_at
            """,
            [
                normalized_type,
                entity_key,
                normalized_event_type,
                popularity_delta,
                now,
            ],
        )
        for scope in _memory_scopes(user_scope_id):
            connection.execute(
                """
                INSERT INTO search_query_memory(
                    user_scope_id, query_key, entity_type, entity_key, title_key, artist_key,
                    score, confidence, event_count, payload_json, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
                ON CONFLICT(user_scope_id, query_key, entity_type, entity_key) DO UPDATE SET
                    score = search_query_memory.score + excluded.score,
                    confidence = max(search_query_memory.confidence, excluded.confidence),
                    event_count = search_query_memory.event_count + 1,
                    payload_json = excluded.payload_json,
                    updated_at = excluded.updated_at
                """,
                [
                    scope,
                    query_key,
                    normalized_type,
                    entity_key,
                    title_key,
                    artist_key,
                    (safe_confidence * 1.8) + weight + selected_result_bonus,
                    safe_confidence,
                    _json_dumps(memory_payload),
                    now,
                ],
            )
        for alias_key in _alias_keys_for_entity(
            query_key,
            title_key=title_key,
            artist_key=artist_key,
            extra_aliases=_item_alias_values(item),
        ):
            connection.execute(
                """
                INSERT INTO search_query_aliases(
                    alias_key, canonical_query_key, entity_type, entity_key,
                    title_key, artist_key, score, confidence, event_count,
                    source, payload_json, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?)
                ON CONFLICT(alias_key, entity_type, entity_key) DO UPDATE SET
                    canonical_query_key = excluded.canonical_query_key,
                    title_key = excluded.title_key,
                    artist_key = excluded.artist_key,
                    score = search_query_aliases.score + excluded.score,
                    confidence = max(search_query_aliases.confidence, excluded.confidence),
                    event_count = search_query_aliases.event_count + 1,
                    source = excluded.source,
                    payload_json = excluded.payload_json,
                    updated_at = excluded.updated_at
                """,
                [
                    alias_key,
                    canonical_query_key,
                    normalized_type,
                    entity_key,
                    title_key,
                    artist_key,
                    (safe_confidence * 2.4) + weight + selected_result_bonus,
                    safe_confidence,
                    source,
                    _json_dumps(memory_payload),
                    now,
                ],
            )
        if source_identity:
            connection.execute(
                """
                INSERT INTO search_source_identities(
                    source_provider, source_key, source_name, authority,
                    confidence, evidence_json, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(source_provider, source_key) DO UPDATE SET
                    source_name = CASE
                        WHEN excluded.confidence >= search_source_identities.confidence
                        THEN excluded.source_name
                        ELSE search_source_identities.source_name
                    END,
                    authority = CASE
                        WHEN excluded.confidence >= search_source_identities.confidence
                        THEN excluded.authority
                        ELSE search_source_identities.authority
                    END,
                    confidence = max(search_source_identities.confidence, excluded.confidence),
                    evidence_json = excluded.evidence_json,
                    updated_at = excluded.updated_at
                """,
                [
                    _text(source_identity.get("source_provider")),
                    _text(source_identity.get("source_key")),
                    _text(source_identity.get("source_name")),
                    _text(source_identity.get("authority")),
                    float(source_identity.get("confidence") or 0.0),
                    _json_dumps(source_identity.get("evidence")),
                    now,
                ],
            )
        connection.commit()
        connection.close()
        remember_catalog_entity(
            server,
            user_scope_id=user_scope_id,
            query=query,
            entity_type=normalized_type,
            item=item,
            confidence=safe_confidence,
            event_weight=weight,
            event_type=normalized_event_type,
            source=source,
        )
        return True
    except Exception:
        return False
    finally:
        connection.close()
