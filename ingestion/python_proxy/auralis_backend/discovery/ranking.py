from __future__ import annotations

from collections import Counter, defaultdict, deque
from dataclasses import replace
from typing import Any, Callable, Dict, Iterable, List, Sequence, Set, Tuple, TypeVar
import hashlib
import time

from .admission import (
    DISCOVERY_ROWS,
    TRUSTED_AUTHORITIES,
    candidate_profile_compatibility,
)
from .allocation import allocate_home_rows, _allocation_key, _history_ids as allocation_history_ids
from .candidates import (
    _contains_token_phrase,
    album_name,
    artist_name,
    is_recommendation_excluded,
    item_signature,
    metadata_text,
    music_genre_label,
    normalize_text,
    track_id,
)
from .config import LANE_ORDER, LANE_RECIPES, ROW_RECIPES
from ..domain.catalog import artist_credit, normalize_artist_name
from .schema import DiscoveryCandidate, DiscoveryRow, LaneRecipe, RowRecipe, TasteProfile, composition_fact, composition_facts


_RankedItem = TypeVar("_RankedItem")


def balance_exposure(
    scored: Sequence[Tuple[float, _RankedItem]],
    is_exposed: Callable[[_RankedItem], bool],
    *,
    relevance_margin: float | None = 1.0,
) -> List[Tuple[float, _RankedItem]]:
    """Prefer a familiar/new balance among similarly relevant eligible items.

    No candidate is discarded or reserved to fill a quota. A materially better
    head wins, and either partition can fill the remainder of a shallow pool.
    Admission, canonical deduplication and row diversity remain with callers.
    Use no score margin when admitted source groups use incomparable scores.
    """
    partitions = [deque(), deque()]
    for entry in sorted(scored, key=lambda value: value[0], reverse=True):
        partitions[int(is_exposed(entry[1]))].append(entry)
    counts = [0, 0]
    output = []
    while partitions[0] or partitions[1]:
        preferred = int(counts[1] < counts[0])
        other = 1 - preferred
        if not partitions[preferred]:
            preferred = other
        elif relevance_margin is not None and partitions[other] and partitions[other][0][0] > partitions[preferred][0][0] + relevance_margin:
            preferred = other
        output.append(partitions[preferred].popleft())
        counts[preferred] += 1
    return output


SOURCE_WEIGHTS = {
    "history": 0.9,
    "profile_spine": 1.35,
    "similarity": 1.25,
    "artist_graph": 1.0,
    "genre_mood": 0.95,
    "album": 1.0,
    "freshness": 1.1,
    "ytmusic_home": 0.65,
    "popularity": 0.55,
    "collaborative": 0.25,
    "lane_chill": 1.15,
    "lane_workout": 1.15,
    "lane_focus": 1.15,
    "lane_mood": 1.15,
    "discovery_universe": 0.8,
}

ROW_INTENT_HINTS = {
    "daily_pick": ("favorite", "hit", "best", "classic", "official", "popular"),
    "personal_mix": ("favorite", "mix", "best", "hit", "popular"),
    "anchor_recommendation": ("similar", "classic", "radio", "official"),
    "artist_radio": ("radio", "artist", "similar", "classic", "official", "popular"),
    "taste_discovery": ("favorite", "classic", "official", "hit", "session", "live", "popular"),
}

REFRESH_MUTABLE_ROWS = {
    "todays_pick",
    "featured_new_albums",
    "made_for_you",
    "because_you_played",
    "popular_radio",
    "recommended_albums",
    "recommended_artists",
    "quiet_picks",
    "home_lane",
    "personal_mix_slice",
}


def _number(value: Any) -> float:
    try:
        return float(value or 0.0)
    except (TypeError, ValueError):
        return 0.0


@composition_fact
def _negative_feedback_by_type(taste: TasteProfile) -> Dict[str, Dict[str, float]]:
    profile = dict(taste.source_profile or {})
    raw = profile.get("negative_feedback") or {}
    if isinstance(raw, dict) and isinstance(raw.get("by_type"), dict):
        raw = raw.get("by_type") or {}
    output: Dict[str, Dict[str, float]] = {}
    if not isinstance(raw, dict):
        return output
    for feedback_type, entries in raw.items():
        if not isinstance(entries, dict):
            continue
        typed: Dict[str, float] = {}
        for key, value in entries.items():
            normalized = normalize_text(key)
            if not normalized:
                continue
            typed[normalized] = _number(value)
        if typed:
            output[str(feedback_type or "")] = typed
    return output


def _item_feedback_keys(item: Dict[str, Any]) -> Dict[str, Set[str]]:
    title_key = normalize_text(item.get("title_key") or item.get("title") or item.get("name"))
    artist_key = normalize_text(item.get("artist_key") or artist_name(item))
    album_key = normalize_text(album_name(item))
    primary_genre = normalize_text(item.get("primary_genre") or item.get("genre"))
    subgenre = normalize_text(item.get("subgenre"))
    language = normalize_text(item.get("language"))
    script = normalize_text(item.get("script"))
    scene_clusters = {
        normalize_text(value)
        for value in item.get("scene_cluster_ids") or []
        if normalize_text(value)
    }
    duplicate = f"{title_key}|{artist_key}" if title_key and artist_key else ""
    return {
        "exact_track": {normalize_text(track_id(item))},
        "duplicate_track": {duplicate},
        "artist_cluster": {artist_key},
        "genre_cluster": {primary_genre},
        "subgenre_cluster": {subgenre},
        "language_cluster": {language},
        "script_cluster": {script},
        "scene_cluster": scene_clusters,
        "album_cluster": {album_key},
    }


def _negative_feedback_penalty(item: Dict[str, Any], taste: TasteProfile) -> Tuple[float, bool]:
    feedback = _negative_feedback_by_type(taste)
    if not feedback:
        return 0.0, False
    if is_recommendation_excluded(item, feedback):
        return 0.0, True
    weights = {
        "exact_track": 3.4,
        "duplicate_track": 2.2,
        "artist_cluster": 1.05,
        "album_cluster": 0.8,
        "genre_cluster": 0.82,
        "subgenre_cluster": 0.62,
        "language_cluster": 0.75,
        "script_cluster": 0.45,
        "scene_cluster": 0.7,
    }
    penalty = 0.0
    hard_suppressed = False
    for feedback_type, keys in _item_feedback_keys(item).items():
        keys.discard("")
        entries = feedback.get(feedback_type) or {}
        for key in keys:
            strength = _number(entries.get(key))
            if strength <= 0:
                continue
            penalty += strength * weights.get(feedback_type, 0.5)
            if feedback_type in {"exact_track", "duplicate_track"} and strength >= 0.85:
                hard_suppressed = True
    return penalty, hard_suppressed


@composition_fact
def _avoid_ids(taste: TasteProfile) -> Set[str]:
    output: Set[str] = set()
    for value in taste.avoid_ids or []:
        raw = str(value or "").strip()
        if not raw:
            continue
        output.add(raw)
        normalized = normalize_text(raw)
        if normalized:
            output.add(normalized)
    return output


@composition_fact
def _hard_avoid_ids(taste: TasteProfile) -> Set[str]:
    output: Set[str] = set()
    for value in getattr(taste, "hard_avoid_ids", []) or []:
        raw = str(value or "").strip()
        if not raw:
            continue
        output.add(raw.casefold())
        normalized = normalize_text(raw)
        if normalized:
            output.add(normalized)
    return output


def _refresh_jitter(taste: TasteProfile, identity: Any) -> float:
    token = str(taste.refresh_token or "").strip()
    key = str(identity or "").strip()
    if not token or not key:
        return 0.0
    digest = hashlib.sha256(f"{token}:{key}".encode("utf-8")).digest()
    return (int.from_bytes(digest[:2], "big") / 65535.0) - 0.5


def _album_identity_keys(item: Dict[str, Any]) -> Set[str]:
    title = normalize_text(item.get("title") or item.get("album"))
    artist = normalize_text(item.get("artist") or item.get("artist_name") or item.get("channel"))
    release_group = normalize_text(
        item.get("musicbrainz_release_group_id")
        or item.get("release_group_mbid")
        or item.get("canonical_release_group_id")
    )
    if release_group:
        return {f"release-group:{release_group}"}
    canonical = normalize_text(
        item.get("canonical_album_identity")
        or item.get("canonical_source_identity")
    )
    keys = {canonical} if canonical else set()
    if not keys:
        if title:
            keys.add(normalize_text(f"{title}|{artist}"))
        elif item.get('id'):
            keys.add(f"album-id:{str(item['id']).strip().casefold()}")
    keys.discard("")
    return keys


def _candidate_sources(candidates: Iterable[DiscoveryCandidate]) -> Dict[str, DiscoveryCandidate]:
    merged: Dict[str, DiscoveryCandidate] = {}
    for candidate in candidates or []:
        signature = item_signature(candidate.item)
        if not signature:
            continue
        current = merged.get(signature)
        if current is None:
            merged[signature] = DiscoveryCandidate(
                item=dict(candidate.item),
                source=candidate.source,
                score=float(candidate.score),
                reasons=list(candidate.reasons or []),
                item_type=candidate.item_type,
            )
            continue
        current.score = max(current.score, candidate.score) + 0.08
        if candidate.source not in current.source.split("+"):
            current.source = f"{current.source}+{candidate.source}"
        for reason in candidate.reasons or []:
            if reason not in current.reasons:
                current.reasons.append(reason)
        merged_genres = list(current.item.get("discovery_genres") or [])
        for genre in candidate.item.get("discovery_genres") or []:
            if genre not in merged_genres:
                merged_genres.append(genre)
        if merged_genres:
            current.item["discovery_genres"] = merged_genres
    return merged


def _collect_candidates(
    pools: Dict[str, List[DiscoveryCandidate]],
    sources: Sequence[str],
    *,
    item_type: str = "track",
) -> List[DiscoveryCandidate]:
    candidates: List[DiscoveryCandidate] = []
    for source in sources or ():
        for candidate in pools.get(source, []) or []:
            if candidate.item_type == item_type:
                item = dict(candidate.item)
                item.setdefault("candidate_pool_source", source)
                candidates.append(
                    DiscoveryCandidate(
                        item=item,
                        source=candidate.source,
                        score=candidate.score,
                        reasons=list(candidate.reasons or []),
                        item_type=candidate.item_type,
                    )
                )
    return list(_candidate_sources(candidates).values())


@composition_fact
def _favorite_artists(taste: TasteProfile) -> Set[str]:
    return {normalize_text(artist_name(t)) for t in taste.anchor_tracks
            if t.get("is_favorite") is True} - {""}


@composition_fact
def _taste_artist_keys(taste: TasteProfile) -> Set[str]:
    artists = set()
    for artist in (taste.artist_hints + taste.top_artists + taste.listened_artists):
        key = normalize_text(artist)
        if key:
            artists.add(key)
    for track in taste.recent_tracks + taste.top_tracks + taste.last_played_tracks:
        key = normalize_text(artist_name(track))
        if key:
            artists.add(key)
    return artists


@composition_fact
def _history_track_ids(taste: TasteProfile) -> Set[str]:
    ids = set()
    for track in taste.recent_tracks + taste.top_tracks + taste.last_played_tracks:
        item_id = track_id(track)
        if item_id:
            ids.add(item_id)
    return ids


@composition_fact
def _history_track_identity_keys(taste: TasteProfile) -> Set[str]:
    keys: Set[str] = set()
    for track in taste.recent_tracks + taste.top_tracks + taste.last_played_tracks + taste.anchor_tracks:
        item_id = track_id(track)
        title = normalize_text(track.get("title") or track.get("name"))
        artist = normalize_text(artist_name(track))
        album = normalize_text(album_name(track))
        for value in (
            item_id,
            track.get("canonical_track_identity"),
            track.get("canonical_source_identity"),
            f"{title}|{artist}",
        ):
            normalized = normalize_text(value)
            if normalized:
                keys.add(normalized)
        if album and artist:
            keys.add(f"album:{album}|{artist}")
    return keys


@composition_fact
def _listened_album_keys(taste: TasteProfile) -> Tuple[Set[str], Set[str]]:
    titles = {
        normalize_text(value)
        for value in [*taste.album_hints, *taste.top_albums]
        if normalize_text(value)
    }
    exact: Set[str] = set()
    for track in (*taste.recent_tracks, *taste.top_tracks, *taste.last_played_tracks,
                  *taste.anchor_tracks, *taste.frequent_tracks, *taste.full_history_tracks):
        title = normalize_text(album_name(track))
        artist = normalize_text(artist_name(track))
        if title:
            titles.add(title)
            exact.add(f"{title}|{artist}")
    return titles, exact


@composition_fact
def listening_album_ids(taste: TasteProfile) -> dict[str, set[str]]:
    albums: dict[str, set[str]] = defaultdict(set)
    for track in (*taste.anchor_tracks, *taste.frequent_tracks, *taste.top_tracks,
                  *taste.recent_tracks, *taste.full_history_tracks):
        artist = normalize_artist_name(artist_name(track))
        album = str(track.get("album_id") or track.get("album_browse_id") or "")
        album = album.strip().removeprefix("ytmusic:album:")
        if artist and album:
            albums[artist].add(album.casefold())
    return albums


@composition_fact
def _profile_string_set(taste: TasteProfile, *keys: str) -> Set[str]:
    output: Set[str] = set()
    pending: List[Any] = [taste.source_profile]
    while pending:
        value = pending.pop()
        if isinstance(value, dict):
            for key, child in value.items():
                if key in keys:
                    if isinstance(child, dict):
                        child = child.keys()
                    if isinstance(child, (list, tuple, set)):
                        output.update(normalize_text(item) for item in child if normalize_text(item))
                    else:
                        normalized = normalize_text(child)
                        if normalized:
                            output.add(normalized)
                elif isinstance(child, dict):
                    pending.append(child)
    return output


@composition_fact
def _taste_genre_keys(taste: TasteProfile) -> Set[str]:
    genres: Set[str] = set()
    for track in taste.recent_tracks + taste.top_tracks + taste.last_played_tracks:
        for key in ("genre", "subgenre", "primary_genre"):
            value = normalize_text(track.get(key))
            if value:
                genres.add(value)
        for key in ("genres", "discovery_genres", "styles", "tags", "track_type_tags"):
            values = track.get(key) or []
            if isinstance(values, str):
                values = [values]
            for value in values:
                normalized = normalize_text(value)
                if normalized:
                    genres.add(normalized)
    for value in _profile_string_set(
        taste,
        "top_genres",
        "genres",
        "genre",
        "dominant_genres",
        "supported_genres",
        "discovery_genres",
        "styles",
        "tags",
    ):
        normalized = normalize_text(value)
        if normalized:
            genres.add(normalized)
    for cluster in _profile_string_set(taste, "scene_cluster_scores", "scene_cluster_ids"):
        if cluster.startswith("genre:"):
            genres.add(cluster.split(":", 1)[1])
    return genres


def _candidate_strong_personal_match(
    candidate: DiscoveryCandidate,
    taste: TasteProfile,
) -> bool:
    artist_key = normalize_text(artist_name(candidate.item))
    if artist_key and artist_key in _taste_artist_keys(taste):
        return True
    item_id = track_id(candidate.item)
    return bool(item_id and item_id in _history_track_ids(taste))


def _candidate_recommendation_path(candidate: DiscoveryCandidate) -> str:
    path = normalize_text(candidate.item.get("recommendation_path"))
    if path:
        return path
    source = normalize_text(candidate.source)
    origin = normalize_text(candidate.item.get("discovery_origin"))
    if source == "discovery_universe" and origin:
        return {
            "history": "direct_history",
            "profile_spine": "profile_history_anchor",
            "similarity": "track_radio",
            "artist_graph": "artist_neighbor",
            "collaborative": "collaborative_neighbor",
            "genre_mood": "structured_tag",
            "ytmusic_home": "broad_global",
            "popularity": "broad_global",
        }.get(origin, "unproven")
    if source.startswith("lane_"):
        return "structured_tag"
    return {
        "history": "direct_history",
        "profile_spine": "profile_history_anchor",
        "similarity": "track_radio",
        "artist_graph": "artist_neighbor",
        "collaborative": "collaborative_neighbor",
        "genre_mood": "structured_tag",
        "ytmusic_home": "broad_global",
        "popularity": "broad_global",
    }.get(source, "unproven")


def _candidate_matches_taste(candidate: DiscoveryCandidate, taste: TasteProfile) -> bool:
    artist_key = normalize_text(artist_name(candidate.item))
    if artist_key and artist_key in _taste_artist_keys(taste):
        return True
    related_artist_keys = _profile_string_set(
        taste,
        "artist_neighborhood_preferences",
        "peer_scene_keys",
        "peer_artist_keys",
    )
    if artist_key and artist_key in related_artist_keys:
        return True
    item_artist_graph = {
        normalize_text(value)
        for value in candidate.item.get("artist_graph_keys") or []
        if normalize_text(value)
    }
    if item_artist_graph & (_taste_artist_keys(taste) | related_artist_keys):
        return True
    candidate_genres = {
        normalize_text(candidate.item.get("genre")),
        normalize_text(candidate.item.get("subgenre")),
        *{
            normalize_text(value)
            for value in candidate.item.get("genres") or []
            if normalize_text(value)
        },
        *{
            normalize_text(value)
            for value in candidate.item.get("discovery_genres") or []
            if normalize_text(value)
        },
        *{
            normalize_text(value)
            for value in candidate.item.get("styles") or []
            if normalize_text(value)
        },
        *{
            normalize_text(value)
            for value in candidate.item.get("tags") or []
            if normalize_text(value)
        },
    }
    candidate_genres.discard("")
    return bool(candidate_genres & _taste_genre_keys(taste))


def _because_you_played_relation(
    candidate: DiscoveryCandidate,
    taste: TasteProfile,
) -> tuple[bool, str]:
    """Validate anchor rows by entity relation, never title text alone."""

    item = dict(candidate.item or {})
    artist_key = normalize_text(artist_name(item))
    taste_artists = _taste_artist_keys(taste)
    related_artist_keys = _profile_string_set(
        taste,
        "artist_neighborhood_preferences",
        "peer_scene_keys",
        "peer_artist_keys",
    )
    if artist_key and artist_key in taste_artists:
        return True, "same_artist"
    if artist_key and artist_key in related_artist_keys:
        return True, "artist_neighbor"

    item_artist_graph = {
        normalize_text(value)
        for value in item.get("artist_graph_keys") or []
        if normalize_text(value)
    }
    if item_artist_graph & (taste_artists | related_artist_keys):
        return True, "artist_neighbor"

    item_id = track_id(item)
    title = normalize_text(item.get("title") or item.get("name"))
    album = normalize_text(album_name(item))
    item_keys = {
        normalize_text(item_id),
        normalize_text(item.get("canonical_track_identity")),
        normalize_text(item.get("canonical_source_identity")),
        normalize_text(f"{title}|{artist_key}"),
    }
    if album and artist_key:
        item_keys.add(f"album:{album}|{artist_key}")
    item_keys.discard("")
    history_keys = _history_track_identity_keys(taste)
    related_track_id = str(item.get("related_to_track") or "").strip()
    if (
        _candidate_recommendation_path(candidate) == "track_radio"
        and related_track_id
        and related_track_id in _history_track_ids(taste)
    ):
        return True, "track_radio"
    if item_keys & history_keys:
        return True, "same_album" if any(key.startswith("album:") for key in item_keys & history_keys) else "track_radio"

    candidate_genres = _item_genre_keys(item)
    if candidate_genres & _taste_genre_keys(taste):
        authority = normalize_text(item.get("source_authority"))
        sources = set(str(candidate.source or "").split("+"))
        graph_bridge = bool(
            item_artist_graph & (taste_artists | related_artist_keys)
            or sources & {"artist_graph"}
        )
        if graph_bridge and authority in TRUSTED_AUTHORITIES:
            return True, "same_genre_family"

    compatibility = candidate_profile_compatibility(
        candidate,
        taste,
        row_kind="because_you_played",
        relation_context="trusted_popular_neighbor",
        taste_match=_candidate_matches_taste(candidate, taste),
        strong_personal_match=_candidate_strong_personal_match(candidate, taste),
    )
    try:
        relation_strength = float(item.get("relation_strength") or 0.0)
    except (TypeError, ValueError):
        relation_strength = 0.0
    if (
        normalize_text(item.get("source_authority")) in TRUSTED_AUTHORITIES
        and compatibility.allowed
        and relation_strength >= 0.6
    ):
        item.update(compatibility.diagnostics())
        return True, "trusted_popular_neighbor"

    return False, "title_only_or_unrelated"


def _item_genre_keys(item: Dict[str, Any]) -> Set[str]:
    genres = {
        normalize_text(item.get("genre")),
        normalize_text(item.get("subgenre")),
        *{
            normalize_text(value)
            for value in item.get("genres") or []
            if normalize_text(value)
        },
        *{
            normalize_text(value)
            for value in item.get("discovery_genres") or []
            if normalize_text(value)
        },
        *{
            normalize_text(value)
            for value in item.get("styles") or []
            if normalize_text(value)
        },
        *{
            normalize_text(value)
            for value in item.get("tags") or []
            if normalize_text(value)
        },
    }
    genres.discard("")
    return genres


def _album_taste_relation(
    candidate: DiscoveryCandidate,
    item: Dict[str, Any],
    taste: TasteProfile,
    *,
    history_ids: Set[str],
    preferred_track_ids: Set[str] | None = None,
) -> Tuple[bool, str, float]:
    """Return whether an album is connected enough for home album rows.

    Album discovery can be broader than track rows, but it still needs a clear
    bridge to the listener. Editorial/popularity-only albums without artist,
    genre, or source-track evidence belong in explicit explore surfaces, not
    Albums For You.
    """

    artist_key = normalize_text(artist_name(item))
    taste_artists = _taste_artist_keys(taste)
    related_artist_keys = _profile_string_set(
        taste,
        "artist_neighborhood_preferences",
        "peer_scene_keys",
        "peer_artist_keys",
    )
    source_track_id = str(item.get("source_track_id") or "").strip()
    source_authority = normalize_text(item.get("source_authority"))
    album_segment = normalize_text(item.get("album_segment"))
    pool_source = normalize_text(item.get("candidate_pool_source"))
    album_source = normalize_text(item.get("album_source"))
    sources = set(str(candidate.source or "").split("+"))
    candidate_genres = _item_genre_keys(item)
    genre_match = bool(candidate_genres & _taste_genre_keys(taste))
    preferred_track_ids = set(preferred_track_ids or set())

    if artist_key and artist_key in taste_artists:
        return True, "known_artist", 1.0
    if source_track_id and source_track_id in history_ids:
        return True, "history_track_album", 1.25
    if source_track_id and source_track_id in preferred_track_ids:
        return True, "lane_track_album", 1.15
    if (
        item.get("artist_neighborhood") is True
        and (
            normalize_text(candidate.source) == "artist_graph"
            or _candidate_recommendation_path(candidate) == "artist_neighbor"
        )
    ):
        return True, "artist_neighborhood", 1.15
    if artist_key and artist_key in related_artist_keys:
        return True, "related_artist", 1.05
    item_artist_graph = {
        normalize_text(value)
        for value in item.get("artist_graph_keys") or []
        if normalize_text(value)
    }
    if item_artist_graph & (taste_artists | related_artist_keys):
        return True, "artist_graph", 1.0
    compatibility = candidate_profile_compatibility(
        candidate,
        taste,
        row_kind="recommended_albums",
        relation_context="same_genre_family",
        taste_match=genre_match,
        strong_personal_match=False,
    )
    try:
        relation_strength = float(item.get("relation_strength") or 0.0)
    except (TypeError, ValueError):
        relation_strength = 0.0
    if (
        album_segment in {"known_artist_albums", "adjacent_artist_albums", "classic_neighbor_albums"}
        or pool_source in {"known_artist_albums", "adjacent_artist_albums", "classic_neighbor_albums"}
    ) and compatibility.allowed and (genre_match or relation_strength >= 0.6):
        item.update(compatibility.diagnostics())
        return True, album_segment or pool_source, 0.5
    if (
        (album_segment == "genre_album_discovery" or pool_source == "genre_album_discovery")
        and compatibility.allowed
        and genre_match
    ):
        item.update(compatibility.diagnostics())
        return True, "genre_album_discovery", 0.45
    if (
        pool_source == "fresh_or_recent_albums"
        and compatibility.allowed
        and genre_match
        and relation_strength >= 0.55
    ):
        item.update(compatibility.diagnostics())
        return True, "fresh_genre_match", 0.45
    if album_source == "artist_catalog" and artist_key:
        return False, "artist_catalog_not_in_taste_graph", -1.75
    return False, "off_profile_album", -2.25


def _candidate_is_admitted(
    candidate: DiscoveryCandidate,
    taste: TasteProfile,
    *,
    row_kind: str,
    verified_recording_theme: bool = False,
) -> bool:
    _penalty, hard_suppressed = _negative_feedback_penalty(candidate.item, taste)
    recommendation_path = _candidate_recommendation_path(candidate)
    candidate.item["recommendation_path"] = recommendation_path
    strong_personal_match = _candidate_strong_personal_match(candidate, taste)
    taste_match = _candidate_matches_taste(candidate, taste)
    compatibility = candidate_profile_compatibility(
        candidate,
        taste,
        row_kind=row_kind,
        relation_context=recommendation_path,
        taste_match=taste_match,
        strong_personal_match=strong_personal_match,
        negative_suppressed=hard_suppressed,
        verified_recording_theme=verified_recording_theme,
    )
    candidate.item.update(compatibility.diagnostics())
    return compatibility.allowed


def _hint_score(text: str, positive: Sequence[str], negative: Sequence[str]) -> float:
    score = 0.0
    for hint in positive or ():
        if _contains_token_phrase(text, hint):
            score += 0.55
    for hint in negative or ():
        if _contains_token_phrase(text, hint):
            score -= 1.15
    return score


def _lane_score(
    candidate: DiscoveryCandidate,
    lane: LaneRecipe | None,
    taste: TasteProfile,
) -> Tuple[float, bool]:
    if lane is None or lane.lane_id == "all":
        return 0.0, True
    text = metadata_text(candidate.item)
    score = _hint_score(text, lane.positive_hints, lane.negative_hints)
    strong_history = candidate.source.startswith("history") or track_id(candidate.item) in _history_track_ids(taste)
    mood_axes = candidate.item.get("mood_axes") or candidate.item.get("audio_traits")
    mood_axes = mood_axes if isinstance(mood_axes, dict) else {}
    energy = _number(mood_axes.get("energy"))
    drive = _number(mood_axes.get("drive"))
    calmness = _number(mood_axes.get("calmness"))
    softness = _number(mood_axes.get("softness"))
    if lane.lane_id == "workout":
        has_negative = any(_contains_token_phrase(text, hint) for hint in lane.negative_hints)
        has_positive = any(_contains_token_phrase(text, hint) for hint in lane.positive_hints)
        if has_negative and not (strong_history and has_positive):
            return score - 4.0, False
        if energy and energy < 0.45 and not (strong_history and has_positive):
            return score - 3.0, False
        if not has_positive and any(_contains_token_phrase(text, term) for term in ("ballad", "slow", "ambient", "sleep")):
            return score - 2.0, False
        score += (energy + drive) * 0.8
    if lane.lane_id == "focus" and any(_contains_token_phrase(text, term) for term in ("party", "hardcore", "thrash")):
        return score - 2.0, False
    if lane.lane_id == "focus":
        score += calmness * 0.55
        score -= energy * 0.2
    if lane.lane_id == "chill":
        score += (calmness + softness) * 0.45
    return score, True


def _item_lane_positive_match(item: Dict[str, Any], lane_id: str) -> bool:
    from .track_tags import recording_tags

    lane = LANE_RECIPES.get(lane_id)
    if lane is None or lane_id == "all":
        return True
    tags = []
    query_tag = normalize_text(item.get("structured_tag"))
    for key in ("genre", "genres", "subgenre", "discovery_genres", "track_type_tags"):
        values = item.get(key)
        tags.extend(normalize_text(tag) for tag in (values if isinstance(values, list) else [values])
                    if isinstance(tag, str) and normalize_text(tag) != query_tag)
    text = " ".join(tags)
    if any(_contains_token_phrase(text, hint) for hint in lane.negative_hints):
        return False
    observed = recording_tags(item)
    if lane_id == "workout":
        return bool(observed & {"workout", "workout music", "training", "gym", "fitness", "hiit"})
    if lane_id == "focus" and observed & {"ambient", "study", "study music", "focus", "background music"}:
        return True
    if lane_id == "chill" and observed & {"lo-fi", "lofi", "lo fi", "lofi hip hop", "chillout"}:
        return True
    text = " ".join([text, *sorted(observed)])
    hints = lane.positive_hints
    return any(_contains_token_phrase(text, hint) for hint in hints)


def _score_candidate(
    candidate: DiscoveryCandidate,
    *,
    row: RowRecipe,
    taste: TasteProfile,
    lane: LaneRecipe | None = None,
) -> Tuple[float, bool]:
    sources = candidate.source.split("+")
    score = float(candidate.score)
    score += sum(SOURCE_WEIGHTS.get(source, 0.0) for source in sources)
    if "collaborative" in sources:
        score += {
            "listenbrainz_first": 1.15,
            "blended": 0.45,
            "neatie": 0.0,
        }.get(taste.taste_mode, 0.0)
    score -= _number(candidate.item.get("discovery_quality_penalty"))
    feedback_penalty, hard_suppressed = _negative_feedback_penalty(candidate.item, taste)
    if hard_suppressed:
        return score - 8.0, False
    score -= feedback_penalty
    if feedback_penalty > 0:
        candidate.item["negative_feedback_penalty"] = round(feedback_penalty, 4)
    score += _number(candidate.item.get("feature_confidence")) * 0.25
    score += _number(candidate.item.get("popularity")) * 0.12
    authority = normalize_text(candidate.item.get("source_authority"))
    score += {
        "official": 0.45,
        "canonical": 0.35,
        "verified_catalog": 0.18,
        "unknown": -0.2,
        "search_only": -4.0,
    }.get(authority, -0.1)
    if row.kind in DISCOVERY_ROWS:
        score += _number(candidate.item.get("freshness")) * 0.12
        compatibility = candidate_profile_compatibility(
            candidate,
            taste,
            row_kind=row.kind,
            relation_context=normalize_text(candidate.item.get("recommendation_relation")),
            taste_match=_candidate_matches_taste(candidate, taste),
            strong_personal_match=_candidate_strong_personal_match(candidate, taste),
        )
        candidate.item.update(compatibility.diagnostics())
        if not compatibility.allowed:
            return score - 5.0, False
        score += (compatibility.score - 0.5) * 1.15
    artist_key = normalize_text(artist_name(candidate.item))
    if artist_key and artist_key in _taste_artist_keys(taste):
        score += 0.25 if row.kind in {"quiet_picks", "personal_mix_slice"} else 0.7
    if row.kind in DISCOVERY_ROWS and feedback_penalty <= 0:
        from .track_tags import recent_bonus
        score += recent_bonus(candidate.item, taste)
        favorites = _favorite_artists(taste)
        if artist_key in favorites or normalize_text(candidate.item.get("related_to_artist")) in favorites:
            score += 0.85
    item_id = track_id(candidate.item)
    in_history = item_id and item_id in _history_track_ids(taste)
    if row.kind in DISCOVERY_ROWS and in_history:
        score -= 1.1
    if taste.force_refresh and row.kind in REFRESH_MUTABLE_ROWS:
        avoid = _avoid_ids(taste)
        from .inventory import recommendation_track_identities
        identities = recommendation_track_identities(candidate.item)
        if identities & avoid:
            # As with albums, let older familiar recommendations return before
            # immediately repeating the same high-scoring tracks. The existing
            # soft familiar/new balance and all admission rules still apply.
            exposure = taste.source_profile.get('recommendation_exposure_at') or {}
            last_seen = max((_number(exposure.get(key)) for key in identities), default=0)
            clock = _number(taste.source_profile.get('recommendation_exposure_clock'))
            age = max(0, clock - last_seen) if last_seen and clock else 0
            score -= 4.5 * max(0.1, 1 - age / (7 * 24 * 60 * 60))
        identity = candidate.item.get("canonical_track_identity") or candidate.item.get("canonical_source_identity")
        score += _refresh_jitter(taste, identity or item_id or item_signature(candidate.item)) * 0.55
    if row.kind == "last_played" and "last_played" in candidate.reasons:
        score += 2.0
    if row.kind == "frequently_listened" and ("frequent" in candidate.reasons or candidate.item in taste.top_tracks):
        score += 1.8
    text = metadata_text(candidate.item)
    score += _hint_score(text, ROW_INTENT_HINTS.get(row.ranking_intent, ()), ())
    if row.kind == "quiet_picks":
        if candidate.source in {"similarity", "artist_graph"}:
            score += 1.25
        if not _candidate_matches_taste(candidate, taste):
            score -= 0.75  # This path already requires an admitted relationship.
    lane_delta, lane_allowed = _lane_score(candidate, lane, taste)
    return score + lane_delta, lane_allowed


def _select_diverse(
    scored: Sequence[Tuple[float, DiscoveryCandidate]],
    *,
    limit: int,
    row_kind: str,
    exclude_ids: Set[str] | None = None,
) -> List[Dict[str, Any]]:
    exclude_ids = set(exclude_ids or set())
    selected: List[Dict[str, Any]] = []
    seen_signatures: Set[str] = set()
    artist_reserve: List[DiscoveryCandidate] = []
    artist_counts: Dict[str, int] = defaultdict(int)
    album_counts: Dict[str, int] = defaultdict(int)
    max_same_artist = 3 if row_kind in {"last_played", "frequently_listened"} else 2
    max_same_album = 2 if row_kind in {"last_played", "frequently_listened"} else 1
    if row_kind in {"made_for_you", "because_you_played", "popular_radio"}:
        max_same_artist = 1
    if row_kind == "because_you_played":
        max_same_album = 2
    if row_kind == "quiet_picks":
        max_same_artist = 4
        max_same_album = 2
    if row_kind == "personal_mix_slice":
        # These are ranked reservoirs for several cards, not one visible
        # shelf. Leave room for related artists below the top-scoring catalog.
        max_same_artist = 8
        max_same_album = 4
    if row_kind == "personal_replay_slice":
        max_same_artist = max(limit, 1)
        max_same_album = max(limit, 1)
    for _score, candidate in scored:
        item = dict(candidate.item)
        item_id = track_id(item)
        if item_id and item_id in exclude_ids:
            continue
        signature = item_signature(item)
        if not signature or signature in seen_signatures:
            continue
        artist_key = normalize_text(artist_name(item))
        album_key = normalize_text(album_name(item))
        if album_key and album_counts[album_key] >= max_same_album:
            continue
        if artist_key and artist_counts[artist_key] >= max_same_artist:
            if row_kind == "because_you_played":
                artist_reserve.append(candidate)
            continue
        if candidate.reasons:
            item.setdefault("recommendation_reason", candidate.reasons[0])
        selected.append(item)
        seen_signatures.add(signature)
        if artist_key:
            artist_counts[artist_key] += 1
        if album_key:
            album_counts[album_key] += 1
        if len(selected) >= limit:
            break
    # Keep the distinct-artist prefix. Fill deeper slots only from candidates
    # that passed the same admission and anchor relationship checks.
    if row_kind == "because_you_played" and len(selected) >= min(limit, 8):
        for candidate in artist_reserve:
            if len(selected) >= limit:
                break
            item = dict(candidate.item)
            signature = item_signature(item)
            artist_key = normalize_text(artist_name(item))
            album_key = normalize_text(album_name(item))
            if (signature in seen_signatures or artist_counts[artist_key] >= 2
                    or (album_key and album_counts[album_key] >= max_same_album)):
                continue
            if candidate.reasons:
                item.setdefault("recommendation_reason", candidate.reasons[0])
            selected.append(item)
            seen_signatures.add(signature)
            artist_counts[artist_key] += 1
            if album_key:
                album_counts[album_key] += 1
    if row_kind == "quiet_picks" and len(selected) < limit:
        for _score, candidate in scored:
            item = dict(candidate.item)
            item_id = track_id(item)
            signature = item_signature(item)
            if (
                (item_id and item_id in exclude_ids)
                or not signature
                or signature in seen_signatures
            ):
                continue
            if candidate.reasons:
                item.setdefault("recommendation_reason", candidate.reasons[0])
            selected.append(item)
            seen_signatures.add(signature)
            if len(selected) >= limit:
                break
    return selected


def rank_tracks(
    pools: Dict[str, List[DiscoveryCandidate]],
    taste: TasteProfile,
    row: RowRecipe,
    *,
    limit: int | None = None,
    exclude_ids: Set[str] | None = None,
    lane_id: str = "all",
) -> List[Dict[str, Any]]:
    lane = LANE_RECIPES.get(lane_id)
    candidate_sources = row.candidate_sources
    if lane is not None and lane_id != "all" and any(pools.get(source) for source in lane.candidate_sources):
        candidate_sources = lane.candidate_sources
    candidates = _collect_candidates(pools, candidate_sources, item_type="track")
    scored: List[Tuple[float, DiscoveryCandidate]] = []
    history_ids = _history_track_ids(taste)
    # Alternate video IDs can represent the same recording. Apply the
    # allocator's history exclusion before truncating the daily shortlist.
    heard = allocation_history_ids(taste) if row.kind == "todays_pick" else set()
    for candidate in candidates:
        if heard and _allocation_key(candidate.item) in heard:
            continue
        if not _item_lane_positive_match(candidate.item, lane_id):
            continue
        if (row.kind in DISCOVERY_ROWS and row.kind != "because_you_played"
                and track_id(candidate.item) in history_ids):
            continue
        if not _candidate_is_admitted(candidate, taste, row_kind=row.kind):
            continue
        if row.kind == "because_you_played":
            related, relation_reason = _because_you_played_relation(candidate, taste)
            if not related:
                continue
            candidate = DiscoveryCandidate(
                item={**candidate.item, "recommendation_relation": relation_reason},
                source=candidate.source,
                score=candidate.score,
                reasons=[relation_reason, *[reason for reason in candidate.reasons if reason != relation_reason]],
                item_type=candidate.item_type,
            )
        if row.kind == "quiet_picks" and not _candidate_matches_taste(candidate, taste):
            if _candidate_recommendation_path(candidate) not in {
                "track_radio",
                "artist_neighbor",
                "collaborative_neighbor",
            }:
                continue
        score, allowed = _score_candidate(candidate, row=row, taste=taste, lane=lane)
        if not allowed:
            continue
        scored.append((score, candidate))
    scored.sort(key=lambda item: item[0], reverse=True)
    requested_limit = min(int(limit or row.max_items), row.max_items)
    if taste.taste_mode in {"blended", "listenbrainz_first"}:
        ratio = 0.3 if taste.taste_mode == "blended" else 0.6
        collaborative_cap = max(1, int(requested_limit * ratio + 0.999))
        bounded: List[Tuple[float, DiscoveryCandidate]] = []
        collaborative_count = 0
        for entry in scored:
            evidence = normalize_text(
                entry[1].item.get("relationship_evidence")
                or entry[1].item.get("relation_type")
            )
            is_listenbrainz_personal = evidence == "personal_collaborative"
            if is_listenbrainz_personal:
                if collaborative_count >= collaborative_cap:
                    continue
                collaborative_count += 1
            bounded.append(entry)
        scored = bounded
    effective_excludes = set(exclude_ids or set())
    if taste.force_refresh and row.kind in REFRESH_MUTABLE_ROWS:
        from .inventory import recommendation_track_identities
        prior_visible = _hard_avoid_ids(taste) | _avoid_ids(taste)
        scored = balance_exposure(scored, lambda candidate: bool(
            recommendation_track_identities(candidate.item) & prior_visible))
    return _select_diverse(
        scored,
        limit=requested_limit,
        row_kind=row.kind,
        exclude_ids=effective_excludes,
    )


def _rank_lane_rescue_tracks(
    pools: Dict[str, List[DiscoveryCandidate]],
    taste: TasteProfile,
    lane_id: str,
    *,
    limit: int,
    exclude_ids: Set[str] | None = None,
) -> List[Dict[str, Any]]:
    lane = LANE_RECIPES.get(lane_id)
    row = replace(
        ROW_RECIPES["made_for_you"],
        kind="home_lane",
        item_type="track",
        max_items=48,
    )
    if lane is None:
        return []
    candidates = _collect_candidates(pools, row.candidate_sources, item_type="track")
    scored: List[Tuple[float, DiscoveryCandidate]] = []
    for candidate in candidates:
        if not _item_lane_positive_match(candidate.item, lane_id):
            continue
        base_score, allowed = _score_candidate(candidate, row=row, taste=taste, lane=None)
        lane_delta, lane_allowed = _lane_score(candidate, lane, taste)
        if lane_id != "all" and (not allowed or not lane_allowed):
            continue
        scored.append((base_score + lane_delta, candidate))
    scored.sort(key=lambda item: item[0], reverse=True)
    return _select_diverse(
        scored,
        limit=limit,
        row_kind=row.kind,
        exclude_ids=exclude_ids,
    )


def rank_albums(
    pools: Dict[str, List[DiscoveryCandidate]],
    taste: TasteProfile,
    row: RowRecipe,
    *,
    lane_id: str = "all",
    preferred_track_ids: Set[str] | None = None,
    exclude_album_keys: Set[str] | None = None,
    other_shelf_artists: Set[str] | None = None,
) -> Tuple[List[Dict[str, Any]], bool]:
    candidates = _collect_candidates(pools, row.candidate_sources, item_type="album")
    taste_artists = _taste_artist_keys(taste)
    history_ids = _history_track_ids(taste)
    scored: List[Tuple[float, DiscoveryCandidate]] = []
    has_release_metadata = False
    seen = set()
    lane = LANE_RECIPES.get(lane_id)
    preferred_track_ids = set(preferred_track_ids or set())
    exclude_album_keys = set(exclude_album_keys or set())
    avoid_identities = _avoid_ids(taste)
    _, listened_album_exact = _listened_album_keys(taste)
    heard_album_ids = listening_album_ids(taste)
    favorite_artists = _favorite_artists(taste)
    album_times = {**(taste.source_profile.get("recommendation_exposure_at") or {}),
                   **(taste.source_profile.get("album_exposure_at") or {})}
    clock = _number(taste.source_profile.get("recommendation_exposure_clock")) or time.time()
    other_shelf_artists = set(other_shelf_artists or ())
    familiar_artists = {normalize_text(value) for value in [*taste.listened_artists, *taste.top_artists]} | {
        normalize_text(artist_name(track)) for track in
        [*taste.full_history_tracks, *taste.frequent_tracks, *taste.recent_tracks,
         *taste.top_tracks, *taste.last_played_tracks]
    }
    for candidate in candidates:
        item = dict(candidate.item)
        if normalize_text(item.get("source_authority")) == "search_only":
            continue
        title = normalize_text(item.get("title"))
        artist = normalize_text(item.get("artist"))
        artist_exposure_identity = f"artist:{artist}" if artist else ""
        signature = normalize_text(item.get("id") or f"{title}|{artist}")
        identity_keys = _album_identity_keys(item)
        if not title or identity_keys & seen:
            continue
        feedback_penalty, hard_suppressed = _negative_feedback_penalty(item, taste)
        if hard_suppressed:
            continue
        if identity_keys & exclude_album_keys:
            continue
        release = str(
            item.get("release_year")
            or item.get("release_date")
            or item.get("year")
            or ""
        ).strip()
        has_release_metadata = has_release_metadata or bool(release)
        score = candidate.score + SOURCE_WEIGHTS.get(candidate.source, 0.0)
        score -= _number(item.get("discovery_quality_penalty"))
        score -= feedback_penalty
        if feedback_penalty > 0:
            item["negative_feedback_penalty"] = round(feedback_penalty, 4)
        authority = normalize_text(item.get("source_authority"))
        score += {
            "official": 0.65,
            "canonical": 0.5,
            "verified_catalog": 0.25,
            "unknown": -0.5,
        }.get(authority, -0.15)
        album_key = f"{title}|{artist}"
        ids = {str(item.get(key) or "").strip().removeprefix("ytmusic:album:").casefold()
               for key in ("id", "album_id", "browseId")}
        ids.discard("")
        from_listening = bool(
            artist and (album_key in listened_album_exact
                        or ids & heard_album_ids.get(normalize_artist_name(artist), set()))
        )
        source_track_id = str(item.get("source_track_id") or "").strip()
        if row.kind in {"featured_new_albums", "recommended_albums"}:
            admitted, relation_reason, relation_bonus = _album_taste_relation(
                candidate,
                item,
                taste,
                history_ids=history_ids,
                preferred_track_ids=preferred_track_ids,
            )
            item["album_relation_reason"] = relation_reason
            item["album_relation_score"] = round(relation_bonus, 4)
            if not admitted and not taste.is_cold_start and not from_listening:
                continue
            if from_listening:
                item["home_from_listening"] = True
                item["album_relation_reason"] = "history_track_album"
                relation_reason = "history_track_album"
                score += 1.0
            from .track_tags import recent_bonus
            score += recent_bonus(item, taste)
            if artist in favorite_artists:
                score += 2.0
            if row.kind == "featured_new_albums" and not taste.is_cold_start:
                strong_featured_relations = {
                    "known_artist",
                    "history_track_album",
                    "lane_track_album",
                    "artist_neighborhood",
                    "related_artist",
                    "artist_graph",
                    "genre_match",
                    "verified_genre_match",
                    "fresh_genre_match",
                    "known_artist_albums",
                    "adjacent_artist_albums",
                    "classic_neighbor_albums",
                }
                if str(relation_reason or "").strip() not in strong_featured_relations:
                    continue
            score += relation_bonus
            if item.get("album_source") == "artist_catalog":
                score += 1.5
            if source_track_id and source_track_id in history_ids:
                score -= 0.35
            if candidate.source in {"freshness", "popularity"}:
                score += 0.5
        elif artist and artist in taste_artists:
            score += 0.45
        if release:
            score += 0.35
        if artist in other_shelf_artists:
            score -= 1.5
        if taste.force_refresh and row.kind in REFRESH_MUTABLE_ROWS:
            if _album_identity_keys(item) & avoid_identities:
                # The durable ledger records last shown time. Prefer albums
                # resting longest rather than penalizing every old exposure
                # equally and endlessly recycling the highest base scores.
                exposure = taste.source_profile.get('recommendation_exposure_at') or {}
                last_seen = max((_number(exposure.get(key)) for key in identity_keys), default=0)
                age = max(0, clock - last_seen) if last_seen and clock else 0
                score -= 4.5 * max(0.1, 1 - age / (7 * 24 * 60 * 60))
            if (
                row.kind == "featured_new_albums"
                and artist_exposure_identity
                and artist_exposure_identity in avoid_identities
            ):
                score -= 3.0
            score += _refresh_jitter(
                taste,
                item.get("canonical_album_identity")
                or item.get("canonical_source_identity")
                or signature,
            ) * 0.65
        if lane is not None and lane.lane_id != "all":
            lane_text = metadata_text(item)
            preview_track = item.get("preview_track")
            if isinstance(preview_track, dict):
                lane_text = f"{lane_text} {metadata_text(preview_track)}"
            lane_delta = _hint_score(lane_text, lane.positive_hints, lane.negative_hints)
            source_track_id = str(item.get("source_track_id") or "").strip()
            preferred_album = bool(source_track_id and source_track_id in preferred_track_ids)
            if preferred_album:
                lane_delta += 2.0
            if lane_delta <= 0 and not preferred_album:
                continue
            score += lane_delta
        seen.update(identity_keys)
        entry = (
            score,
            DiscoveryCandidate(
                item=item,
                source=candidate.source,
                score=score,
                item_type="album",
            ),
        )
        scored.append(entry)
    scored.sort(key=lambda item: item[0], reverse=True)
    def familiar(candidate):
        artist = normalize_text(artist_name(candidate.item))
        return artist in familiar_artists or f"artist:{artist}" in avoid_identities
    # All entries have passed relation/admission and playable supply checks.
    # Acquisition scores use different scales; compare them within familiar /
    # discovery groups, rather than letting a high catalog score erase discovery.
    scored = balance_exposure(scored, familiar, relevance_margin=None)
    # Prefer other qualified artists before reusing the first shelf's artists.
    # Reuse remains possible when the available inventory is shallow.
    scored = [entry for entry in scored if normalize_text(artist_name(entry[1].item)) not in other_shelf_artists] + [
        entry for entry in scored if normalize_text(artist_name(entry[1].item)) in other_shelf_artists]
    if row.kind in {"recommended_albums", "featured_new_albums"}:
        scored = balance_exposure(
            [(len(scored) - index, candidate) for index, (_, candidate) in enumerate(scored)],
            lambda candidate: candidate.item.get("home_from_listening") is not True,
            relevance_margin=None,
        )
    prior_featured = (set(taste.source_profile.get("last_featured_keys") or ())
                      if row.kind == "featured_new_albums" else set())
    if (album_times or prior_featured) and lane_id == "all":
        # Stable sort keeps personal relevance within rested releases. For
        # small catalogs reuse the least recently presented releases first.
        def last_exposure(entry):
            album = entry[1].item
            keys = _album_identity_keys(album) | {
                str(album.get("id") or "").casefold(),
                f"{normalize_text(album.get('title'))}|{normalize_text(artist_name(album))}",
            }
            stamp = max((_number(album_times.get(key)) for key in keys if key), default=0)
            return bool(keys & prior_featured), stamp if stamp > clock - 7 * 86400 else 0
        scored.sort(key=last_exposure)
    output: List[Dict[str, Any]] = []
    artist_counts: Dict[str, int] = defaultdict(int)
    max_per_artist = 1 if row.kind == "featured_new_albums" else 2
    for _score, candidate in scored:
        item = dict(candidate.item)
        artist_key = normalize_text(item.get("artist"))
        if artist_key and artist_counts[artist_key] >= max_per_artist:
            continue
        output.append(item)
        if artist_key:
            artist_counts[artist_key] += 1
        if len(output) >= row.max_items:
            break
    if favorite_artists and lane_id == "all":
        # Mix favorites and adjacent artists in the lead positions, preserving
        # ranking within each group and backfilling when a group runs out.
        preferred = [a for a in output if normalize_text(artist_name(a)) in favorite_artists]
        other = [a for a in output if normalize_text(artist_name(a)) not in favorite_artists]
        pairs = min(len(preferred), len(other), 2)
        output = [a for pair in zip(preferred[:pairs], other[:pairs]) for a in pair] + [
            a for a in output if a not in preferred[:pairs] and a not in other[:pairs]]
    return output, has_release_metadata


def catalog_release_cards(pools, taste):
    """Browsable releases from matched radio tracks, separate from verified album inventory."""
    from .home_collections import has_home_playback_proof
    import re

    now = taste.source_profile.get("recommendation_exposure_clock") or time.time()
    known = _taste_artist_keys(taste)
    seen = set()
    for pool in ("similarity", "profile_spine"):
        for candidate in pools.get(pool, ()):
            track = candidate.item
            release = str(track.get("album_id") or "")
            if release in seen or not re.fullmatch(r"MPRE[A-Za-z0-9_-]{6,80}", release):
                continue
            title = track.get("album_title") or track.get("album")
            artist = artist_name(track)
            anchor = normalize_text(track.get("related_to_artist"))
            if (not artist or not isinstance(title, str) or not title.strip()
                    or not track.get("thumbnail") or not has_home_playback_proof(candidate, now)
                    or not str(track.get("source_provenance") or "").endswith(":ytmusic")
                    or (normalize_text(artist) not in known and anchor not in known)
                    or normalize_text(title) == normalize_text(track.get("title"))
                    or _negative_feedback_penalty(track, taste)[1]):
                continue
            seen.add(release)
            yield DiscoveryCandidate({
                "id": f"ytmusic:album:{release}", "browseId": release, "album_id": release,
                "canonical_album_identity": f"ytmusic:album:{release}", "title": title,
                "artist": artist, "artist_graph_keys": [anchor] if anchor else [],
                "thumbnail": track["thumbnail"], "source": "ytmusic",
                "album_source": "track_catalog", "catalog_detail_required": True,
            }, "album", score=1.0, item_type="album")


def allocate_album_shelves(pools, taste):
    """Reserve two complete shelves when possible, using the same policy in coverage and composition."""
    featured = ROW_RECIPES["featured_new_albums"]
    recommended = ROW_RECIPES["recommended_albums"]
    first, first_dates = rank_albums(pools, taste, featured)
    if len(first) < featured.min_items:
        first = []
    keys = {key for album in first for key in _album_identity_keys(album)}
    second, second_dates = rank_albums(
        pools, taste, recommended, exclude_album_keys=keys,
        other_shelf_artists={normalize_text(artist_name(i)) for i in first},
    )
    missing = recommended.min_items - len(second)
    if 0 < missing <= len(first) - featured.min_items:
        # Retry only on shallow supply. Keep the recommended row's own
        # admission rules, including its artist cap and release aliases.
        kept = first[:featured.min_items]
        reserved = {key for album in kept for key in _album_identity_keys(album)}
        retry, dates = rank_albums(
            pools, taste, recommended, exclude_album_keys=reserved,
            other_shelf_artists={normalize_text(artist_name(i)) for i in kept},
        )
        if len(retry) >= recommended.min_items:
            first, second, second_dates = kept, retry, dates
    return {featured.kind: (first, first_dates), recommended.kind: (second, second_dates)}


def admitted_artist_candidates(
    pools: Dict[str, List[DiscoveryCandidate]],
    taste: TasteProfile,
    *,
    source_pools: Iterable[str] = ("artist_graph", "similarity", "genre_mood", "popularity"),
    row_kind: str = "recommended_artists",
) -> Iterable[DiscoveryCandidate]:
    """Project admitted credits for both ranking and identity-owned repairs."""
    for pool in source_pools:
        for candidate in pools.get(pool) or []:
            if candidate.item_type not in {"artist", "track"}:
                continue
            item = dict(candidate.item)
            name = _artist_candidate_name(item)
            if not _artist_key(name):
                continue
            item["artist"] = name
            admitted = replace(candidate, item=item)
            if not _candidate_is_admitted(admitted, taste, row_kind=row_kind):
                continue
            if candidate.item_type == "artist":
                item["name"] = name
            else:
                # Do not project the recording ID or cover as artist evidence.
                identity = _artist_identity(candidate.item)
                item = {key: value for key, value in item.items() if key in {
                    "provider_artist_id", "artist_id", "artistId", "artist_browse_id",
                    "musicbrainz_artist_id", "canonical_artist_id", "artist_mbid", "mb_artist_id",
                    "source_authority", "recommendation_path", "compatibility_reason",
                    "profile_compatibility_score", "artist_graph_keys", "relation_type",
                    "related_to_artist", "profile_evidence", "profile_spine",
                }}
                item.update(id=identity or _artist_key(name), name=name,
                            thumbnail=_artist_specific_thumbnail(candidate.item))
                if identity:
                    if identity.startswith("musicbrainz:artist:"):
                        item["canonical_artist_id"] = identity
                    elif not item.get("musicbrainz_artist_id"):
                        item["provider_artist_id"] = identity.removeprefix("provider:artist:")
            yield replace(admitted, item=item, item_type="artist")


def rank_artists(
    pools: Dict[str, List[DiscoveryCandidate]],
    taste: TasteProfile,
    row: RowRecipe,
) -> List[Dict[str, Any]]:
    activity = {}
    for track in (*taste.anchor_tracks, *taste.recent_tracks, *taste.frequent_tracks,
                  *taste.top_tracks, *taste.full_history_tracks):
        identity = _artist_identity(track)
        if not identity:
            continue
        score = 1 + min(6, _number(track.get("play_count")))
        if track in taste.anchor_tracks:
            score += 2
        if identity not in activity or activity[identity].score < score:
            activity[identity] = DiscoveryCandidate(
                item=track, source="history", item_type="track", score=score,
            )
    projected = [*admitted_artist_candidates(pools, taste),
                 *admitted_artist_candidates({"history": list(activity.values())},
                                             taste, source_pools=("history",))]
    counts: Counter[str] = Counter()
    thumbnails: Dict[str, str] = {}
    labels: Dict[str, str] = {}
    ids: Dict[str, str] = {}
    metadata: Dict[str, Dict[str, Any]] = {}
    taste_artists = _taste_artist_keys(taste) | {
        normalize_text(artist_name(candidate.item)) for candidate in activity.values()
    }
    for candidate in projected:
        item = candidate.item
        name = _artist_candidate_name(item)
        name_key = _artist_key(name)
        if not name_key:
            continue
        identity = _artist_identity(item)
        anchor = normalize_text(item.get("related_to_artist"))
        graph = {normalize_text(value) for value in item.get("artist_graph_keys") or []}
        if not identity or not (normalize_text(name) in taste_artists or anchor in taste_artists or graph & taste_artists):
            continue
        # Homonymous credits with different provider IDs do not share portraits.
        key = identity
        weight = candidate.score + SOURCE_WEIGHTS.get(candidate.source.split("+")[0], 0.0)
        if name_key in taste_artists:
            weight += 0.35
        counts[key] += weight
        labels[key] = name
        ids[key] = identity
        metadata[key] = {field: item[field] for field in (
            "provider_artist_id", "musicbrainz_artist_id", "canonical_artist_id",
            "recommendation_path", "compatibility_reason", "profile_compatibility_score",
        ) if item.get(field)}
        portrait = str(item.get("thumbnail") or "")
        if portrait and not thumbnails.get(key):
            thumbnails[key] = portrait
    ranked = counts.most_common()
    if taste.force_refresh:
        avoid = _avoid_ids(taste)
        hard_avoid = _hard_avoid_ids(taste)
        fresh = [
            entry
            for entry in ranked
            if _artist_key(labels.get(entry[0], "")) not in avoid
            and _artist_key(labels.get(entry[0], "")) not in hard_avoid
            and entry[0] not in avoid
            and entry[0] not in hard_avoid
            and str(ids.get(entry[0]) or "").casefold() not in avoid
            and str(ids.get(entry[0]) or "").casefold() not in hard_avoid
        ]
        exposed = [entry for entry in ranked if entry not in fresh]
        ranked = [*fresh, *exposed]
    ranked = [(key, counts[key]) for _, key in balance_exposure(
        [(len(ranked) - index, key) for index, (key, _) in enumerate(ranked)],
        lambda key: key not in activity, relevance_margin=None,
    )]
    output: List[Dict[str, Any]] = []
    for key, score in ranked[: row.max_items]:
        output.append(
            {
                **metadata.get(key, {}),
                "id": ids.get(key) or key,
                "name": labels.get(key) or key.title(),
                "thumbnail": thumbnails.get(key) or "",
                "score": float(score),
                "home_artist_relevance_verified": True,
            }
        )
    return output


def _artists_from_tracks(tracks: Iterable[Dict[str, Any]], *, limit: int = 12) -> List[Dict[str, Any]]:
    artists: List[Dict[str, Any]] = []
    indexes: Dict[str, int] = {}
    for track in tracks or []:
        name = _artist_candidate_name(track)
        key = _artist_key(name)
        if not key:
            continue
        if key in indexes:
            existing = artists[indexes[key]]
            identity = _artist_identity(track)
            if identity and existing["id"] == key:
                existing["id"] = identity
            portrait = _artist_specific_thumbnail(track)
            if portrait and not existing["thumbnail"]:
                existing["thumbnail"] = portrait
            continue
        indexes[key] = len(artists)
        artists.append(
            {
                "id": _artist_identity(track) or key,
                "name": name,
                "thumbnail": _artist_specific_thumbnail(track),
            }
        )
        if len(artists) >= limit:
            break
    return artists


def _artist_candidate_name(item: Dict[str, Any]) -> str:
    """Read an artist credit whether providers return it as text or an entity."""
    artist = item.get("artist")
    if isinstance(artist, dict):
        return str(artist.get("name") or artist.get("title") or "").strip()
    if item.get("name") and not artist:
        return str(item.get("name") or "").strip()
    return artist_name(item)


def _artist_key(name: str) -> str:
    normalized = normalize_artist_name(name)
    if normalized.casefold() in {"", "unknown", "unknown artist"}:
        return ""
    return normalize_text(normalized)


def _artist_identity(item: Dict[str, Any]) -> str:
    """Keep a supplied artist/provider identity instead of synthesizing one from its name."""
    artist = item.get("artist")
    records = [artist] if isinstance(artist, dict) else []
    artists = item.get("artists")
    if isinstance(artists, list):
        records.extend(entry for entry in artists if isinstance(entry, dict))
    fields = (
        "provider_artist_id",
        "artist_id",
        "artistId",
        "artist_browse_id",
        "musicbrainz_artist_id",
        "canonical_artist_id",
        "id",
    )
    for record in records:
        if _artist_key(str(record.get("name") or record.get("title") or "")) != _artist_key(_artist_candidate_name(item)):
            continue
        for field in fields:
            value = str(record.get(field) or "").strip()
            if value:
                return f"musicbrainz:artist:{value.removeprefix('musicbrainz:artist:')}" if field == "musicbrainz_artist_id" else value
    for field in fields[:-1]:
        value = str(item.get(field) or "").strip()
        if value:
            return f"musicbrainz:artist:{value.removeprefix('musicbrainz:artist:')}" if field == "musicbrainz_artist_id" else value
    return ""


def _artist_specific_thumbnail(item: Dict[str, Any]) -> str:
    """Return artist artwork evidence; a track's own cover is never a portrait."""
    for field in ("artist_thumbnail", "artist_artwork", "artist_image", "artist_image_url"):
        value = str(item.get(field) or "").strip()
        if value:
            return value
    artist = item.get("artist")
    if isinstance(artist, dict):
        return str(artist.get("thumbnail") or artist.get("image") or "").strip()
    artists = item.get("artists")
    if isinstance(artists, list):
        for record in artists:
            if isinstance(record, dict) and _artist_key(str(record.get("name") or record.get("title") or "")) == _artist_key(_artist_candidate_name(item)):
                value = str(record.get("thumbnail") or record.get("image") or "").strip()
                if value:
                    return value
    return ""


def build_personal_mixes(
    pools: Dict[str, List[DiscoveryCandidate]],
    taste: TasteProfile,
    *,
    relationship_only: bool = False,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    from .inventory import recommendation_track_identities
    from .track_tags import recording_tags
    from .home_collections import has_home_playback_proof

    listened = set().union(*(recommendation_track_identities(track) for track in [
        *taste.full_history_tracks, *taste.recent_tracks, *taste.top_tracks,
        *taste.last_played_tracks, *taste.frequent_tracks,
    ]))
    def is_familiar(track):
        return bool(recommendation_track_identities(track) & listened)

    base = ROW_RECIPES["made_for_you"]
    definitions = [
        ("daily_mix_1", ("profile_spine", "similarity", "artist_graph", "discovery_universe"), True),
        ("daily_mix_2", ("genre_mood", "similarity", "profile_spine", "discovery_universe"), True),
        ("daily_mix_3", ("artist_graph", "similarity", "profile_spine", "collaborative", "discovery_universe"), True),
        ("picked_again", ("history", "profile_spine", "similarity"), False),
        ("fresh_for_you", ("genre_mood", "popularity", "collaborative", "similarity", "discovery_universe"), True),
    ]
    if relationship_only:
        definitions = [("daily_mix_1", ("artist_graph", "similarity", "discovery_universe"), True)]
    min_tracks = 12 if relationship_only else 8
    target_tracks = 47 if relationship_only else 24
    discovery_reserve = 192
    max_deep_overlap = max(1, int(target_tracks * 0.20))
    track_counts: Dict[str, int] = {}
    candidate_counts: Dict[str, int] = {}
    rejection_reasons: Dict[str, str] = {}
    overlap_counts: Dict[str, int] = defaultdict(int)

    discovery_recipe = replace(
        base,
        kind="personal_mix_slice",
        item_type="track",
        candidate_sources=(*base.candidate_sources, "genre_mood", "discovery_universe",
                           *(pool for pool in pools if pool.startswith("lane_"))),
        max_items=discovery_reserve,
    )
    replay_recipe = replace(
        base,
        kind="personal_replay_slice",
        item_type="track",
        candidate_sources=("history", "profile_spine", "similarity"),
        max_items=96,
    )
    taste_artist_keys = _taste_artist_keys(taste)

    def relationship_keys(track):
        values = track.get("artist_graph_keys")
        keys = {normalize_text(v) for v in values} if isinstance(values, (list, tuple, set)) else set()
        anchor = normalize_text(track.get("related_to_artist"))
        path = track.get("recommendation_path")
        if anchor in taste_artist_keys and (
            (path == "artist_neighbor" and track.get("relationship_evidence"))
            or (path == "track_radio" and track.get("related_to_track"))
        ):
            keys.add(anchor)
        return keys - {""}

    if relationship_only:
        # Filter before the ranking caps. A thousand unrelated high scorers
        # should not crowd out a smaller, coherent and playable neighborhood.
        now = taste.source_profile.get("recommendation_exposure_clock") or time.time()
        eligible = defaultdict(list)
        support = defaultdict(set)
        for source in dict.fromkeys((*discovery_recipe.candidate_sources, *definitions[0][1])):
            for candidate in pools.get(source, ()):
                keys = relationship_keys(candidate.item)
                if not keys or not has_home_playback_proof(candidate, now):
                    continue
                eligible[source].append((candidate, keys))
                if is_familiar(candidate.item):
                    continue
                for anchor in keys:
                    support[anchor].add(track_id(candidate.item))
        viable = {k for k, ids in support.items() if len(ids) >= min_tracks}
        pools = {source: [c for c, keys in items if keys & viable]
                 for source, items in eligible.items()}

    global_discovery = rank_tracks(pools, taste, discovery_recipe, limit=discovery_reserve)
    global_replay = [] if relationship_only else rank_tracks(pools, taste, replay_recipe, limit=96)
    history_recipe = replace(
        replay_recipe,
        candidate_sources=("history",),
    )
    replay_history = [] if relationship_only else rank_tracks(pools, taste, history_recipe, limit=48)

    candidate_overrides: Dict[str, List[Dict[str, Any]]] = {}
    mix_genres: Dict[str, str] = {}
    discovery_visible_budget = max(len(global_discovery) - (4 * min_tracks), 0)
    extra_mix_count = min(
        max(base.max_items - len(definitions), 0),
        discovery_visible_budget // min_tracks,
    )
    if relationship_only:
        extra_mix_count = 0
    def structured_genres(track: Dict[str, Any]) -> Set[str]:
        tags = recording_tags(track)
        query_tag = str(track.get("structured_tag") or "").strip().casefold()
        return {
            label
            for value in [*tags, *(
                value
                for key in ("genre", "subgenre", "genres", "discovery_genres", "styles")
                for value in (
                track.get(key)
                if isinstance(track.get(key), (list, tuple, set))
                else [track.get(key)]
                )
                if str(value).strip().casefold() != query_tag
            )]
            if (label := music_genre_label(value))
        }

    genre_candidates: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for track in ([] if relationship_only else global_discovery):
        for genre in sorted(structured_genres(track)):
            genre_candidates[genre].append(track)

    used_genre_signatures: Set[Tuple[str, ...]] = set()
    dynamic_index = 1
    for genre, tracks in sorted(
        genre_candidates.items(),
        key=lambda row: (-len(row[1]), row[0]),
    ):
        if dynamic_index > extra_mix_count or len(tracks) < min_tracks:
            continue
        candidate_signature = tuple(
            sorted(
                signature
                for track in tracks
                if (signature := normalize_text(
                    track.get("canonical_entity_id")
                    or track.get("canonical_track_identity")
                    or track.get("track_key")
                    or track_id(track)
                ))
            )
        )
        if not candidate_signature or candidate_signature in used_genre_signatures:
            continue
        used_genre_signatures.add(candidate_signature)
        mix_id = f"taste_cluster_{dynamic_index}"
        definitions.append(
            (
                mix_id,
                ("genre_mood", "similarity", "artist_graph", "discovery_universe"),
                True,
            )
        )
        candidate_overrides[mix_id] = tracks
        mix_genres[mix_id] = genre
        dynamic_index += 1

    while dynamic_index <= extra_mix_count:
        mix_id = f"discovery_mix_{dynamic_index}"
        offset = ((dynamic_index - 1) * min_tracks) % max(len(global_discovery), 1)
        rotated = [*global_discovery[offset:], *global_discovery[:offset]]
        definitions.append(
            (
                mix_id,
                ("similarity", "artist_graph", "genre_mood", "collaborative", "discovery_universe"),
                True,
            )
        )
        candidate_overrides[mix_id] = rotated
        dynamic_index += 1

    def signature(track: Dict[str, Any]) -> str:
        canonical = normalize_text(
            track.get("canonical_entity_id")
            or track.get("canonical_track_identity")
            or track.get("canonical_source_identity")
            or track.get("track_key")
        )
        return canonical or item_signature(track)

    candidate_lists: Dict[str, List[Dict[str, Any]]] = {}
    mix_themes: Dict[str, Dict[Tuple[str, str], List[Dict[str, Any]]]] = {}
    selected: Dict[str, List[Dict[str, Any]]] = {
        mix_id: [] for mix_id, _sources, _discovery in definitions
    }
    selected_signatures: Dict[str, Set[str]] = {
        mix_id: set() for mix_id in selected
    }
    theme_uses: Dict[Tuple[str, str], int] = defaultdict(int)
    for mix_id, sources, discovery_mix in definitions:
        recipe = replace(
            base,
            kind="personal_mix_slice" if discovery_mix else "personal_replay_slice",
            item_type="track",
            candidate_sources=sources,
            max_items=96,
        )
        candidate_counts[mix_id] = len(_collect_candidates(pools, sources, item_type="track"))
        preferred_tracks = candidate_overrides.get(mix_id) or rank_tracks(
            pools,
            taste,
            recipe,
            limit=96,
        )
        fallback = (
            global_discovery
            if discovery_mix
            else [*replay_history, *global_replay, *global_discovery]
        )
        ranked_inputs = (
            [*preferred_tracks, *fallback]
            if discovery_mix
            else [*replay_history, *preferred_tracks, *fallback]
        )
        merged: List[Dict[str, Any]] = []
        seen: Set[str] = set()
        for track in ranked_inputs:
            if relationship_only and not has_home_playback_proof(
                DiscoveryCandidate(track, "similarity"),
                taste.source_profile.get("recommendation_exposure_clock") or time.time(),
            ):
                continue
            track_signature = signature(track)
            if not track_signature or track_signature in seen:
                continue
            seen.add(track_signature)
            merged.append(track)
        if discovery_mix:
            themes: Dict[Tuple[str, str], List[Dict[str, Any]]] = defaultdict(list)
            for track in merged:
                if not relationship_only:
                    for genre in sorted(structured_genres(track)):
                        themes[("genre", genre)].append(track)
                for key in sorted(relationship_keys(track)):
                    themes[("artist_graph", key)].append(track)
            named_genre = mix_genres.get(mix_id)
            mix_themes[mix_id] = {
                key: tracks for key, tracks in themes.items()
                if len(tracks) >= min_tracks and (not named_genre or key == ("genre", named_genre))
            }
        candidate_lists[mix_id] = merged

    # Reserve complete previews before filling any mix beyond the preview.
    # A mix with too little matching supply must not reserve other cards' tracks.
    visible_used: Set[str] = set()
    mix_artist_counts: Dict[str, Counter[str]] = defaultdict(Counter)
    mix_album_counts: Dict[str, Counter[str]] = defaultdict(Counter)

    def diversity_allows(mix_id: str, track: Dict[str, Any], *, visible: bool) -> bool:
        artist = normalize_text(artist_name(track))
        album = normalize_text(album_name(track))
        return not ((artist and mix_artist_counts[mix_id][artist] >= (2 if visible else 6))
                    or (album and mix_album_counts[mix_id][album] >= (1 if visible else 3)))

    def count_diversity(mix_id: str, track: Dict[str, Any]) -> None:
        mix_artist_counts[mix_id][normalize_text(artist_name(track))] += 1
        mix_album_counts[mix_id][normalize_text(album_name(track))] += 1

    selected_themes = {}
    for mix_id, _sources, discovery_mix in definitions:
        preview = selected[mix_id]
        preview_signatures = selected_signatures[mix_id]
        themes = mix_themes.get(mix_id, {})
        options = sorted(themes, key=lambda key: (theme_uses[key], key[0] != "genre", key))
        track_lists = [(key, themes[key]) for key in options] if discovery_mix else [
            (None, candidate_lists[mix_id]),
        ]
        best_count = 0
        for theme, tracks in track_lists:
            for track in tracks:
                track_signature = signature(track)
                if ((discovery_mix and is_familiar(track)) or
                        track_signature in visible_used or
                        not diversity_allows(mix_id, track, visible=True)):
                    continue
                preview.append(track)
                preview_signatures.add(track_signature)
                count_diversity(mix_id, track)
                if len(preview) == min_tracks:
                    break
            if len(preview) == min_tracks:
                visible_used.update(preview_signatures)
                candidate_lists[mix_id] = tracks
                if theme is not None:
                    theme_uses[theme] += 1
                    selected_themes[mix_id] = theme
                break
            best_count = max(best_count, len(preview))
            preview.clear()
            preview_signatures.clear()
            mix_artist_counts[mix_id].clear()
            mix_album_counts[mix_id].clear()
        if len(preview) < min_tracks:
            rejection_reasons[mix_id] = f"below_min_unique_tracks:{best_count}/{min_tracks}"

    occurrence_counts: Counter[str] = Counter(visible_used)
    complete_mix_ids = [
        mix_id for mix_id, tracks in selected.items() if len(tracks) >= min_tracks
    ]
    discovery_ids = {mix_id for mix_id, _, is_discovery in definitions if is_discovery}

    # Grow deeper catalogues with unused tracks first, shared tracks second.
    # Shared deep tracks are bounded and no recording can occur in more than
    # two mixes.
    for mix_id in complete_mix_ids:
        for track in candidate_lists[mix_id]:
            if len(selected[mix_id]) >= target_tracks:
                break
            track_signature = signature(track)
            if (
                not track_signature
                or (mix_id in discovery_ids and is_familiar(track))
                or track_signature in selected_signatures[mix_id]
                or occurrence_counts[track_signature] > 0
                or not diversity_allows(mix_id, track, visible=False)
            ):
                continue
            selected[mix_id].append(track)
            selected_signatures[mix_id].add(track_signature)
            occurrence_counts[track_signature] += 1
            count_diversity(mix_id, track)
    for mix_id in complete_mix_ids:
        for track in candidate_lists[mix_id]:
            if (
                len(selected[mix_id]) >= target_tracks
                or overlap_counts[mix_id] >= max_deep_overlap
                or (overlap_counts[mix_id] + 1)
                / max(len(selected[mix_id]) + 1, 1)
                > 0.20
            ):
                break
            track_signature = signature(track)
            if (
                not track_signature
                or (mix_id in discovery_ids and is_familiar(track))
                or track_signature in selected_signatures[mix_id]
                or occurrence_counts[track_signature] <= 0
                or occurrence_counts[track_signature] >= 2
                or not diversity_allows(mix_id, track, visible=False)
            ):
                continue
            selected[mix_id].append(track)
            selected_signatures[mix_id].add(track_signature)
            occurrence_counts[track_signature] += 1
            overlap_counts[mix_id] += 1
            count_diversity(mix_id, track)

    mixes: List[Dict[str, Any]] = []
    history_ids = _history_track_ids(taste)
    used_titles: set[str] = set()
    discovery_track_total = 0
    discovery_unplayed_total = 0
    for mix_id, _sources, discovery_mix in definitions:
        tracks = selected[mix_id]
        if len(tracks) < min_tracks:
            rejection_reasons.setdefault(
                mix_id,
                f"below_min_tracks:{len(tracks)}/{min_tracks}",
            )
            continue
        if discovery_mix:
            additions = []
            for track in candidate_lists[mix_id]:
                key = signature(track)
                if (not key or occurrence_counts[key] or not is_familiar(track)
                        or not diversity_allows(mix_id, track, visible=True)):
                    continue
                additions.append(track)
                occurrence_counts[key] += 1
                count_diversity(mix_id, track)
                if len(additions) == 3:
                    break
            for position, track in enumerate(additions, start=1):
                tracks.insert(position * 4 - 1, track)
        first = tracks[0]
        genres = Counter(genre for track in tracks for genre in structured_genres(track))
        shared_genres = sorted(
            (genre for genre, count in genres.items() if count * 2 >= len(tracks)),
            key=lambda genre: (-genres[genre], genre),
        )
        artists: dict[str, str] = {}
        counts: Counter[str] = Counter()
        for track in tracks:
            name = artist_credit(artist_name(track))
            key = normalize_artist_name(name)
            if key:
                artists.setdefault(key, name)
                counts[key] += 1
        featured = [artists[key] for key in sorted(counts, key=lambda key: (-counts[key], key))[:3]]
        genre = mix_genres.get(mix_id) or next(iter(shared_genres), "")
        if genre and genres[genre] * 2 >= len(tracks):
            title = f"{genre.title()} Sessions"
        elif len(featured) >= 2:
            title = f"{featured[0]} & {featured[1]}"
        elif featured:
            title = f"{featured[0]} Mix"
        else:
            title = str(first.get("title") or "Listening Mix")
        if title in used_titles:
            # Reuse a real track as the identifying hook for another mix with
            # the same artists or genre. The internal collection ID stays put.
            title = next(
                (f"Featuring {track['title']}" for track in tracks
                 if track.get("title") and f"Featuring {track['title']}" not in used_titles),
                title,
            )
        theme = selected_themes.get(mix_id)
        relationship_anchor = theme[1] if theme and theme[0] == "artist_graph" else ""
        if relationship_only and relationship_anchor:
            display_anchor = next(
                (name for name in [*taste.listened_artists, *taste.top_artists]
                 if normalize_text(name) == relationship_anchor),
                relationship_anchor.title(),
            )
            title = f"In the orbit of {display_anchor}"
        used_titles.add(title)
        subtitle = " · ".join(featured)
        mixes.append(
            {
                "id": mix_id,
                "title": title,
                "subtitle": subtitle,
                "description": subtitle,
                "thumbnail": str(first.get("thumbnail") or first.get("image") or ""),
                "tracks": tracks,
                "items": tracks,
                "track_count": len(tracks),
                **({"mix_relationship_anchor": relationship_anchor} if relationship_only else {}),
            }
        )
        track_counts[mix_id] = len(tracks)
        if discovery_mix:
            discovery_track_total += len(tracks)
            discovery_unplayed_total += sum(
                1 for track in tracks if track_id(track) not in history_ids
            )
    return mixes, {
        "mix_count": len(mixes),
        "dynamic_mix_count": sum(
            1 for mix in mixes if str(mix.get("id") or "") in candidate_overrides
        ),
        "requested_mix_count": len(definitions),
        "global_candidate_count": len(_collect_candidates(pools, base.candidate_sources, item_type="track")),
        "global_ranked_track_count": len(global_discovery),
        "mix_candidate_counts": candidate_counts,
        "mix_track_counts": track_counts,
        "mix_deep_overlap_counts": dict(overlap_counts),
        "mix_rejection_reasons": rejection_reasons,
        "unique_visible_tracks": len(visible_used),
        "unique_mix_tracks": len(occurrence_counts),
        "discovery_mix_unplayed_ratio": round(
            discovery_unplayed_total / max(discovery_track_total, 1),
            4,
        ),
    }


def build_popular_radio_cards(
    pools: Dict[str, List[DiscoveryCandidate]],
    taste: TasteProfile,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    del taste
    row = ROW_RECIPES["popular_radio"]
    cards = [
        dict(candidate.item or {})
        for candidate in pools.get("popular_radio_cards", []) or []
        if candidate.item_type == "radio"
    ][: row.max_items]
    return cards, {
        "source": "artist_radio_inventory",
        "card_count": len(cards),
        "direct_card_count": sum(
            1 for card in cards if card.get("seed_affinity") == "direct"
        ),
        "related_card_count": sum(
            1 for card in cards if card.get("seed_affinity") == "related"
        ),
        "exploratory_card_count": sum(
            1 for card in cards if card.get("seed_affinity") == "exploratory"
        ),
        # Keep the legacy name for clients that still read it, but expose the
        # real affinity lanes so a direct-only radio is visible in diagnostics.
        "similar_card_count": sum(
            1 for card in cards if card.get("seed_affinity") in {"related", "similar"}
        ),
        "selected_discovery_count": sum(
            1 for card in cards if card.get("seed_affinity") in {"related", "exploratory", "similar"}
        ),
        "novel_identity_count": int(
            max((int(card.get("radio_novel_identity_count") or 0) for card in cards), default=0)
        ),
        "fresh_rotation": bool(cards and any(bool(card.get("fresh_rotation")) for card in cards)),
        "rotation_pending": any(bool(card.get("rotation_pending")) for card in cards),
        "supply_generation_id": str(cards[0].get("radio_supply_generation_id") or "") if cards else "",
        "radio_discovery_cursor_next": int(cards[0].get("radio_discovery_cursor_next") or 0) if cards else 0,
    }
def build_home_lanes(
    pools: Dict[str, List[DiscoveryCandidate]],
    taste: TasteProfile,
) -> Tuple[Dict[str, Dict[str, Any]], Dict[str, Any]]:
    lane_row = replace(
        ROW_RECIPES["made_for_you"],
        kind="home_lane",
        item_type="track",
        max_items=48,
    )
    lanes: Dict[str, Dict[str, Any]] = {}
    rejection_reasons: List[str] = []
    lane_item_counts: Dict[str, int] = {}
    prior_visible_lanes: Dict[str, List[str]] = {}
    lane_pool_counts: Dict[str, int] = {}
    lane_pool_selected_counts: Dict[str, int] = {}
    used_non_all_ids: Set[str] = set()
    for lane_id in LANE_ORDER:
        exclude: Set[str] = set()
        if lane_id != "all":
            exclude.update(used_non_all_ids)
        tracks = rank_tracks(
            pools,
            taste,
            lane_row,
            limit=LANE_RECIPES[lane_id].target_items,
            exclude_ids=exclude,
            lane_id=lane_id,
        )
        lane_source = f"lane_{lane_id}"
        lane_pool_counts[lane_id] = len(pools.get(lane_source, []) or [])
        lane_pool_ids = {
            track_id(candidate.item)
            for candidate in pools.get(lane_source, []) or []
            if track_id(candidate.item)
        }
        if len(tracks) < LANE_RECIPES[lane_id].min_items:
            tracks = _rank_lane_rescue_tracks(
                pools,
                taste,
                lane_id,
                limit=LANE_RECIPES[lane_id].target_items,
                exclude_ids=exclude,
            )
        lane_pool_selected_counts[lane_id] = sum(
            1 for track in tracks if track_id(track) in lane_pool_ids
        )
        visible_track_ids = {track_id(track) for track in tracks if track_id(track)}
        lane_albums, _has_release_metadata = rank_albums(
            pools,
            taste,
            ROW_RECIPES["recommended_albums"],
            lane_id=lane_id,
            preferred_track_ids=visible_track_ids,
        )
        discovery_start = min(max(LANE_RECIPES[lane_id].min_items // 2, 6), len(tracks))
        lanes[lane_id] = {
            "tracks": tracks,
            "discoveries": tracks[discovery_start:],
            "albums": lane_albums[:12],
            "artists": _artists_from_tracks(tracks, limit=12),
        }
        lane_item_counts[lane_id] = len(tracks)
        prior_visible_lanes[lane_id] = [track_id(track) for track in tracks[:12] if track_id(track)]
        if lane_id != "all":
            used_non_all_ids.update(prior_visible_lanes[lane_id][:12])
        if len(tracks) < LANE_RECIPES[lane_id].min_items:
            rejection_reasons.append(f"{lane_id}:below_min_items")

    for left, right in (("chill", "workout"), ("chill", "focus"), ("workout", "focus")):
        left_ids = prior_visible_lanes.get(left, [])
        right_ids = prior_visible_lanes.get(right, [])
        visible = max(min(len(left_ids), len(right_ids), 12), 1)
        overlap = len(set(left_ids[:12]) & set(right_ids[:12]))
        if (visible - overlap) / visible < 0.60:
            rejection_reasons.append(f"{left}_{right}:too_similar")

    accepted = not rejection_reasons and all(lane_id in lanes for lane_id in LANE_ORDER)
    diagnostics = {
        "accepted": accepted,
        "min_count": 12,
        "lane_item_counts": lane_item_counts,
        "lane_pool_counts": lane_pool_counts,
        "lane_pool_selected_counts": lane_pool_selected_counts,
        "rejection_reasons": rejection_reasons,
    }
    return lanes, diagnostics


def _finalize_allocated_rows(
    rows: List[DiscoveryRow],
    row_status: Dict[str, Dict[str, Any]],
) -> Tuple[List[DiscoveryRow], Dict[str, Dict[str, Any]]]:
    final_rows: List[DiscoveryRow] = []
    for row in rows:
        if row.item_type in {"mix", "radio"}:
            populated = []
            for container in row.items or []:
                nested = container.get("tracks") or container.get("items")
                if not isinstance(nested, list) or nested:
                    populated.append(container)
            row.items = populated
        if not row.items:
            previous = dict(row_status.get(row.kind) or {})
            row_status[row.kind] = {
                **previous,
                "status": "filtered_out",
                "reason": "empty_after_allocation",
                "count": 0,
                "warnings": list((row.meta or {}).get("quality_warnings") or []),
            }
            continue
        warnings = list((row.meta or {}).get("quality_warnings") or [])
        if len(row.items) < ROW_RECIPES[row.kind].min_items:
            warnings.append("below_min_items_after_allocation")
        previous = dict(row_status.get(row.kind) or {})
        row_status[row.kind] = {
            **previous,
            "status": "emitted",
            "count": len(row.items),
            "warnings": list(dict.fromkeys(warnings)),
        }
        final_rows.append(row)
    return final_rows, row_status


def build_rows_from_pools(
    pools: Dict[str, List[DiscoveryCandidate]],
    taste: TasteProfile,
    *,
    personal_mix: bool = True,
) -> Tuple[List[DiscoveryRow], Dict[str, Dict[str, Any]], Dict[str, Dict[str, Any]], Dict[str, Any]]:
    with composition_facts():
        return _build_rows_from_pools(pools, taste, personal_mix=personal_mix)


def _build_rows_from_pools(
    pools: Dict[str, List[DiscoveryCandidate]],
    taste: TasteProfile,
    *,
    personal_mix: bool = True,
) -> Tuple[List[DiscoveryRow], Dict[str, Dict[str, Any]], Dict[str, Dict[str, Any]], Dict[str, Any]]:
    from .home_collections import build_rotation_mixes

    rows: List[DiscoveryRow] = []
    row_status: Dict[str, Dict[str, Any]] = {}
    selected_recent_ids: Set[str] = set()
    # Never count browse cards as complete in the worker's supply ledger.
    albums = list(pools.get("album", []))
    if len(albums) < 22:
        albums.extend(catalog_release_cards(pools, taste))
    album_shelves = allocate_album_shelves({**pools, "album": albums}, taste)

    home_lanes, home_tab_diagnostics = build_home_lanes(pools, taste)

    for row_kind, row in ROW_RECIPES.items():
        if row.kind == "made_for_you":
            if not personal_mix:
                continue
            items, mix_diagnostics = build_rotation_mixes(pools, taste)
            if not items:
                row_status[row_kind] = {
                    "status": "filtered_out",
                    "reason": "empty",
                    "count": len(items),
                    "diagnostics": mix_diagnostics,
                }
                continue
            warnings = ["below_target_mixes"] if len(items) < row.min_items else []
            rows.append(_row_payload(row, items, meta={"mix_diagnostics": mix_diagnostics, "quality_warnings": warnings}))
            row_status[row_kind] = {
                "status": "emitted",
                "count": len(items),
                "diagnostics": mix_diagnostics,
                "warnings": warnings,
            }
            continue
        if row.item_type == "album":
            items, has_release_metadata = album_shelves[row.kind]
            title = ("Featured new albums" if row.kind == "featured_new_albums"
                     and has_release_metadata
                     and not any(item.get("home_from_listening") for item in items)
                     else row.title)
            if len(items) < row.min_items:
                row_status[row_kind] = {"status": "filtered_out", "reason": "below_min_items", "count": len(items)}
                continue
            meta = {
                "has_release_metadata": has_release_metadata,
                "excluded_featured_album_count": (
                    len(album_shelves["featured_new_albums"][0])
                    if row.kind == "recommended_albums"
                    else 0
                ),
            }
            rows.append(_row_payload(row, items, title=title, meta=meta))
            row_status[row_kind] = {"status": "emitted", "count": len(items)}
            continue

        if row.item_type == "artist":
            items = rank_artists(pools, taste, row)
            if len(items) < row.min_items:
                row_status[row_kind] = {"status": "filtered_out", "reason": "below_min_items", "count": len(items)}
                continue
            rows.append(_row_payload(row, items))
            row_status[row_kind] = {"status": "emitted", "count": len(items)}
            continue

        if row.item_type == "radio":
            items, radio_diagnostics = build_popular_radio_cards(pools, taste)
            if len(items) < row.min_items:
                row_status[row_kind] = {
                    "status": "filtered_out",
                    "reason": "below_min_items",
                    "count": len(items),
                    "diagnostics": radio_diagnostics,
                }
                continue
            warnings = ["popular_radio_below_target"] if len(items) < row.min_items else []
            rows.append(_row_payload(row, items, meta={"radio_diagnostics": radio_diagnostics, "quality_warnings": warnings}))
            row_status[row_kind] = {
                "status": "emitted",
                "count": len(items),
                "diagnostics": radio_diagnostics,
                "warnings": warnings,
            }
            continue

        if row.kind == "last_played":
            if len(taste.last_played_tracks) < row.min_items:
                row_status[row_kind] = {
                    "status": "not_applicable",
                    "reason": "insufficient_history",
                    "count": len(taste.last_played_tracks),
                }
                continue
            items = rank_tracks(pools, taste, row, limit=row.max_items)
        elif row.kind == "because_you_played" and not (
            taste.full_history_tracks or taste.recent_tracks or taste.anchor_tracks
        ):
            row_status[row_kind] = {
                "status": "not_applicable",
                "reason": "no_play_anchor",
                "count": 0,
            }
            continue
        elif row.kind == "frequently_listened":
            if len(taste.frequent_tracks) < row.min_items:
                row_status[row_kind] = {
                    "status": "not_applicable",
                    "reason": "insufficient_qualified_plays",
                    "count": len(taste.frequent_tracks),
                }
                continue
            frequent_seen: Set[str] = set()
            items = []
            for track in sorted(
                [dict(track) for track in taste.frequent_tracks],
                key=lambda track: (
                    int(track.get("play_count") or 0),
                    float(track.get("last_played_at") or 0.0),
                ),
                reverse=True,
            ):
                identity = normalize_text(
                    track.get("canonical_entity_id")
                    or track.get("canonical_track_identity")
                    or item_signature(track)
                )
                if not identity or identity in frequent_seen:
                    continue
                frequent_seen.add(identity)
                items.append(track)
                if len(items) >= row.max_items:
                    break
        elif row.kind == "quiet_picks":
            items = rank_tracks(
                pools,
                taste,
                row,
                limit=row.max_items,
                exclude_ids=selected_recent_ids,
            )
        else:
            items = rank_tracks(pools, taste, row, limit=row.max_items, exclude_ids=selected_recent_ids)

        if not items:
            row_status[row_kind] = {"status": "filtered_out", "reason": "below_min_items", "count": len(items)}
            continue
        warnings = ["below_target_items"] if len(items) < row.min_items else []
        rows.append(_row_payload(row, items, meta={"quality_warnings": warnings}))
        row_status[row_kind] = {"status": "emitted", "count": len(items), "warnings": warnings}
        if row.kind in {"todays_pick", "made_for_you", "because_you_played"}:
            for item in items[:8]:
                item_id = track_id(item)
                if item_id:
                    selected_recent_ids.add(item_id)
    rows, allocation_diagnostics = allocate_home_rows(rows, taste)
    rows, row_status = _finalize_allocated_rows(rows, row_status)
    home_tab_diagnostics = {
        **dict(home_tab_diagnostics or {}),
        "allocation": allocation_diagnostics,
    }
    return rows, row_status, home_lanes, home_tab_diagnostics


def _row_payload(
    recipe: RowRecipe,
    items: List[Dict[str, Any]],
    *,
    title: str | None = None,
    meta: Dict[str, Any] | None = None,
) -> DiscoveryRow:
    visible = items[: recipe.max_items]
    row_meta = dict(meta or {})
    row_meta.update(
        {
            "page_size": recipe.page_size,
            "prepared_count": len(visible),
            "reserve_count": max(len(visible) - recipe.page_size, 0) if recipe.can_page else 0,
        }
    )
    has_more = bool(recipe.can_page and len(visible) > recipe.page_size)
    return DiscoveryRow(
        id=recipe.kind,
        title=title or recipe.title,
        kind=recipe.kind,
        item_type=recipe.item_type,
        row_style=recipe.row_style,
        items=visible,
        meta=row_meta,
        next_offset=min(recipe.page_size, len(visible)),
        has_more=has_more,
    )


def _dedupe_track_dicts(items: Iterable[Dict[str, Any]], limit: int) -> List[Dict[str, Any]]:
    output: List[Dict[str, Any]] = []
    seen = set()
    for item in items or []:
        signature = item_signature(item)
        if not signature or signature in seen:
            continue
        seen.add(signature)
        output.append(dict(item))
        if len(output) >= limit:
            break
    return output
