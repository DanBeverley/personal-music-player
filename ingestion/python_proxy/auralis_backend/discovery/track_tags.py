"""Bounded, recording-level Last.fm evidence for the Home candidate worker."""

from dataclasses import replace
from itertools import zip_longest
import re
from typing import Any
from requests import HTTPError

from .candidates import artist_name, track_id
from .inventory import CandidateInventory, canonical_item_identity, recommendation_track_identities
from .structured_providers import LastFmClient
from ..domain.catalog import normalize_artist_name
from ..recommend.feature_store import load_catalog_feature, recording_genre_family, store_catalog_feature


ENTITY_TYPE = "lastfm_recording_tags"
TAG_LOOKUP_BUDGET = 8
_ANCHOR_WINDOW = 48
_RECENT_HISTORY_WINDOW = 128
_OLDER_HISTORY_SAMPLE = 32
_SUPPLY_WINDOW = 192
_RETRY_DELAY = 15 * 60
TRACK_TAG_POOLS = {"history", "profile_spine", "discovery_universe",
                   "genre_mood", "similarity", "artist_graph"}
_MBID = re.compile(r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}")


def recording_tags(item: dict[str, Any]) -> set[str]:
    return {
        str(row["name"]).strip().casefold()
        for row in item.get("lastfm_track_tags") or []
        if isinstance(row, dict) and row.get("name")
        and isinstance(row.get("weight"), (int, float)) and row["weight"] >= 20
    }


def listening_recordings(taste):
    history = taste.full_history_tracks
    older_count = max(0, len(history) - _RECENT_HISTORY_WINDOW)
    sample_count = min(older_count, _OLDER_HISTORY_SAMPLE)
    older = (history[_RECENT_HISTORY_WINDOW + index * older_count // sample_count]
             for index in range(sample_count))
    groups = (
        [(track, True, False) for track in (*taste.recent_tracks, *taste.last_played_tracks)],
        [(track, False, True) for track in (*taste.frequent_tracks, *taste.top_tracks)],
        [(track, False, False) for track in (*taste.anchor_tracks, *history[:_RECENT_HISTORY_WINDOW])],
        ((track, False, False) for track in older),
    )
    for row in zip_longest(*groups):
        yield from (entry for entry in row if entry is not None)


def recording_tag_refresh_due(inventory: CandidateInventory, now: float) -> bool:
    stats = inventory.acquisition_ledger.get("recording_tag_enrichment")
    if stats is None:
        return bool(inventory.pools.get("history") or inventory.pools.get("profile_spine"))
    retry_at = stats.get("retry_at")
    return retry_at is not None and retry_at <= now


def _tag_targets(inventory: CandidateInventory, taste, *, include_charts: bool,
                 priority_tags, known, now):
    from .home_collections import has_home_playback_proof

    lanes = [name for name in inventory.pools if name.startswith("lane_")]
    pool_names = ["history", "profile_spine", *lanes, "genre_mood", "similarity",
                  "artist_graph", "discovery_universe", *(["trending"] if include_charts else [])]
    candidates = {}
    source_index = {}
    playable = set()
    for row in zip_longest(*(inventory.pools.get(name) or () for name in pool_names)):
        for candidate in row:
            if candidate is None or candidate.item_type != "track":
                continue
            item = candidate.item
            key = canonical_item_identity(item)
            if key and item.get("title") and artist_name(item):
                candidates.setdefault(key, item)
                if has_home_playback_proof(candidate, now):
                    candidates[key] = item
                    playable.add(key)
                if source := track_id(item):
                    source_index.setdefault(source, key)
    anchors = {}
    if taste is not None:
        for item, _, _ in listening_recordings(taste):
            key = canonical_item_identity(item)
            if key not in candidates:
                key = source_index.get(track_id(item))
            if key in candidates:
                anchors.setdefault(key, candidates[key])
    by_artist = {}
    for key, item in anchors.items():
        if key not in known:
            artist = normalize_artist_name(artist_name(item))
            by_artist.setdefault(artist, []).append((key, item))
    untagged_anchors = [
        entry for row in zip_longest(*by_artist.values())
        for entry in row if entry is not None
    ][:_ANCHOR_WINDOW]
    other = [(key, item) for key, item in candidates.items() if key not in anchors]
    exposed = set(taste.avoid_ids) if taste is not None else set()
    families = {recording_genre_family(tag) for tag in priority_tags} - {""}

    def priority(entry):
        key, item = entry
        hinted = str(item.get("structured_tag") or "").casefold() in priority_tags
        inferred = recording_genre_family(str(item.get("genre") or "")) in families
        return (key not in playable, bool(recommendation_track_identities(item) & exposed),
                not hinted, not inferred)

    # Genre guesses guide lookup order. A saved recording tag still decides
    # whether the recording fits the finished mix.
    other.sort(key=priority)
    targets = {}
    # Keep acquisition for both the listener's evidence and the songs that
    # could fill the resulting mix, even if either side has a deep backlog.
    for pair in zip_longest(untagged_anchors, other):
        targets.update(entry for entry in pair if entry is not None)
        if len(targets) >= _SUPPLY_WINDOW:
            break
    return anchors, targets


def _not_found(error: Exception) -> bool:
    return isinstance(error, RuntimeError) and str(error).startswith("lastfm_6:")


def _provider_backoff(error: Exception) -> bool:
    if isinstance(error, HTTPError):
        return error.response is not None and error.response.status_code in {401, 403, 429}
    return isinstance(error, RuntimeError) and str(error).startswith(
        ("lastfm_4:", "lastfm_10:", "lastfm_11:", "lastfm_26:", "lastfm_29:")
    )


def enrich_recording_tags(
    server: Any, inventory: CandidateInventory, *, now: float, budget: int,
    include_charts: bool = False, taste=None, priority_tags=(),
    previous: CandidateInventory | None = None,
) -> tuple[CandidateInventory, int]:
    """Hydrate persisted evidence and make at most budget live calls in the worker."""

    client = LastFmClient(server, timeout_seconds=3)
    stats = {"anchors": 0, "tagged_anchors": 0, "anchor_artists": 0,
             "tagged_anchor_artists": 0, "tagged_supply": 0, "pending": 0,
             "lookups": 0, "not_found": 0, "lookup_errors": 0, "mbid_fallbacks": 0,
             "cache_errors": 0, "retry_at": None, "provider_configured": bool(client.api_key)}
    if not client.api_key:
        return replace(inventory, acquisition_ledger={
            **inventory.acquisition_ledger, "recording_tag_enrichment": stats}), 0

    known = {}
    for source in (previous, inventory):
        if source is None or source.user_scope_id != inventory.user_scope_id:
            continue
        for values in source.pools.values():
            for candidate in values:
                item = candidate.item
                if candidate.item_type != "track" or item.get("lastfm_tags_until", 0) <= now:
                    continue
                key = canonical_item_identity(item)
                if key and item.get("lastfm_tags_until", 0) > known.get(key, {}).get("lastfm_tags_until", 0):
                    known[key] = item

    anchors, chosen = _tag_targets(
        inventory, taste, include_charts=include_charts,
        priority_tags={str(tag).casefold() for tag in priority_tags},
        known=known, now=now,
    )
    stats["anchors"] = len(anchors)
    pending = set()
    request_blocked = False
    consecutive_errors = 0

    def lookup(item, mbid=""):
        stats["lookups"] += 1
        try:
            return client.track_top_tags(title=str(item["title"]), artist=artist_name(item), mbid=mbid)
        except HTTPError as exc:
            # Last.fm can reject an unknown MBID with a bare HTTP 400.
            # Treat only MBID lookup errors for missing/invalid IDs this way.
            if mbid and exc.response is not None and exc.response.status_code in {400, 404}:
                return []
            raise
        except RuntimeError as exc:
            if not _not_found(exc):
                raise
            return []

    for identity, item in chosen.items():
        if identity in known:
            continue
        try:
            cached = load_catalog_feature(server, entity_type=ENTITY_TYPE, entity_key=identity) or {}
        except Exception:
            stats["cache_errors"] += 1
            pending.add(identity)
            continue
        if cached.get("lastfm_tags_until", 0) > now:
            known[identity] = cached
            continue
        if cached.get("lastfm_tags_retry_at", 0) > now:
            pending.add(identity)
            continue
        mbid = str(item.get("musicbrainz_recording_id") or item.get("recording_mbid") or "").casefold()
        mbid = mbid if _MBID.fullmatch(mbid) else ""
        if request_blocked or budget - stats["lookups"] < (2 if mbid else 1):
            pending.add(identity)
            continue
        try:
            tags = lookup(item, mbid)
            if mbid and not tags:
                stats["mbid_fallbacks"] += 1
                tags = lookup(item)
        except Exception as exc:
            stats["lookup_errors"] += 1
            pending.add(identity)
            consecutive_errors += 1
            request_blocked = _provider_backoff(exc) or consecutive_errors >= 2
            payload = {"lastfm_tags_retry_at": now + _RETRY_DELAY}
        else:
            consecutive_errors = 0
            stats["not_found"] += not tags
            payload = {"lastfm_track_tags": tags,
                       "lastfm_tags_until": now + (14 if tags else 1) * 86400}
        try:
            store_catalog_feature(server, entity_type=ENTITY_TYPE, entity_key=identity,
                                  payload=payload, source_kind="lastfm")
        except Exception:
            stats["cache_errors"] += 1
        if "lastfm_track_tags" in payload:
            known[identity] = payload

    tagged = {key for key, item in known.items() if recording_tags(item)}
    tagged_anchors = anchors.keys() & tagged
    stats["tagged_anchors"] = len(tagged_anchors)
    artist_keys = {key: normalize_artist_name(artist_name(item)) for key, item in anchors.items()}
    stats["anchor_artists"] = len(set(artist_keys.values()) - {""})
    stats["tagged_anchor_artists"] = len({artist_keys[key] for key in tagged_anchors} - {""})
    stats["tagged_supply"] = len((chosen.keys() & tagged) - anchors.keys())
    pending.update(anchors.keys() - known.keys())
    stats["pending"] = len(pending)
    if pending and anchors:
        stats["retry_at"] = now + _RETRY_DELAY
    elif len(anchors) >= 3 and stats["tagged_anchors"] < 3:
        stats["retry_at"] = min(
            (known[key]["lastfm_tags_until"] for key in anchors.keys() & known.keys()
             if key not in tagged),
            default=None,
        )
    pools = {}
    for name, values in inventory.pools.items():
        if (name not in TRACK_TAG_POOLS and not name.startswith("lane_")
                and not (name == "trending" and include_charts)):
            pools[name] = values
            continue
        hydrated = []
        for candidate in values:
            item = candidate.item
            evidence = known.get(canonical_item_identity(item))
            if evidence:
                item = {**item, "lastfm_track_tags": evidence.get("lastfm_track_tags", []),
                        "lastfm_tags_until": evidence["lastfm_tags_until"]}
            elif item.get("lastfm_tags_until", 0) <= now and "lastfm_track_tags" in item:
                item = {key: value for key, value in item.items()
                        if key not in {"lastfm_track_tags", "lastfm_tags_until"}}
            hydrated.append(replace(candidate, item=item) if item is not candidate.item else candidate)
        pools[name] = hydrated
    return replace(inventory, pools=pools, acquisition_ledger={
        **inventory.acquisition_ledger, "recording_tag_enrichment": stats}), stats["lookups"]
