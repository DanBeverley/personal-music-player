"""Recording descriptors from supplied metadata and a local MusicBrainz index."""
from dataclasses import replace
import time
from .schema import composition_fact
from itertools import zip_longest
from typing import Any

from .candidates import artist_name
from .inventory import CandidateInventory
from ..domain.catalog import normalize_artist_name
from ..charts.artist_genres import styles, normalized
from ..charts.movement import directory

_RECENT_HISTORY_WINDOW = 128
_OLDER_HISTORY_SAMPLE = 32


def recording_tags(item: dict[str, Any]) -> set[str]:
    return {
        str(row["name"]).strip().casefold()
        for row in item.get("recording_tags") or []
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


def enrich_recording_tags(inventory: CandidateInventory, *, taste=None):
    """Read local artist evidence once per distinct name. No remote lookups."""
    history = list(listening_recordings(taste)) if taste else []
    anchors = {normalize_artist_name(artist_name(track)) for track, *_ in history} - {""}
    artists = {artist_name(c.item) for pool in inventory.pools.values()
               for c in pool if c.item_type == "track"}
    tags = styles(directory(), artists)
    counts = set()
    covered = set()
    pools = {}
    for name, pool in inventory.pools.items():
        rows = []
        for c in pool:
            item = c.item
            if c.item_type == "track":
                artist = artist_name(item)
                evidence = tags.get(normalized(artist), [])
                # Artist styles are weak genre hints, never recording-specific votes.
                if evidence:
                    existing = item.get("discovery_genres") or []
                    if isinstance(existing, str):
                        existing = [existing]
                    genres = list(dict.fromkeys([*existing, *evidence]))
                    if genres != item.get("discovery_genres"):
                        c = replace(c, item={**item, "discovery_genres": genres})
                    counts.add(normalize_artist_name(artist))
                    covered.add((normalize_artist_name(artist), item.get("id") or item.get("title")))
            rows.append(c)
        pools[name] = rows
    stats = dict(anchors=len(history), anchor_artists=len(anchors),
                 tagged_anchor_artists=len(anchors & counts), tagged_supply=len(covered),
                 tagged_anchors=sum(normalize_artist_name(artist_name(t)) in counts for t, *_ in history),
                 pending=0, lookups=0, retry_at=None, provider_configured=bool(tags))
    return replace(inventory, pools=pools, acquisition_ledger={
        **inventory.acquisition_ledger, "recording_tag_enrichment": stats})


def queue_metadata(tracks):
    """Use local, unambiguous artist styles only as fallback queue filters."""

    def name(track):
        value = track.get("artist") or track.get("channel")
        return normalized(value) if isinstance(value, str) else ""

    missing = {name(t) for t in tracks if not any(
        t.get(field) for field in ("genre", "genres", "recording_tags", "discovery_genres"))}
    if not missing:
        return tracks
    hints = styles(directory(), missing)
    return [dict(t, queue_artist_styles=hints[name(t)]) if hints.get(name(t)) else t
            for t in tracks]


def _styles(track):
    values = recording_tags(track)
    for field in ("genre", "subgenre", "genres", "discovery_genres"):
        raw = track.get(field)
        for value in raw if isinstance(raw, (list, tuple)) else (raw,):
            if isinstance(value, str) and value.strip():
                values.add(normalized(value))
    return values


@composition_fact
def recent_focus(taste):
    """Require repeated listening across days. A single session has no effect."""
    now = taste.source_profile.get("recommendation_exposure_clock") or time.time()
    recent = {}
    for t in (*taste.full_history_tracks[:128], *taste.recent_tracks, *taste.last_played_tracks):
        stamp = t.get("last_played_at")
        if not isinstance(stamp, (int, float)) or not 0 < stamp <= now or now - stamp > 14 * 86400:
            continue
        artist = normalized(artist_name(t))
        if not artist or not t.get("id") or t.get("playable") is False:
            continue
        key = (artist, t["id"])
        if key not in recent or recent[key]["last_played_at"] < stamp:
            recent[key] = t
    if len(recent) < 3 or len({int(t["last_played_at"] // 86400) for t in recent.values()}) < 2:
        return {}, set()
    artists = {}
    genres = {}
    for (artist, _), t in recent.items():
        weight = 2 ** (-(now - t["last_played_at"]) / (7 * 86400))
        artists[artist] = max(artists.get(artist, 0), weight)
        for tag in _styles(t):
            genres.setdefault(tag, set()).add(artist)
    return artists, {tag for tag, names in genres.items() if len(names) >= 2}


def recent_bonus(item, taste):
    artists, tags = recent_focus(taste)
    if not artists:
        return 0.0
    direct = artists.get(normalized(artist_name(item)), 0)
    anchor = item.get("related_to_artist")
    linked = artists.get(normalized(anchor), 0) if isinstance(anchor, str) else 0
    style = 0.3 if tags and tags.intersection(_styles(item)) else 0
    return min(0.65, max(direct * 0.35, linked * 0.5) + style)
