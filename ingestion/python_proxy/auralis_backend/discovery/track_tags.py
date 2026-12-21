"""Recording descriptors from supplied metadata and a local MusicBrainz index."""
from dataclasses import replace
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
