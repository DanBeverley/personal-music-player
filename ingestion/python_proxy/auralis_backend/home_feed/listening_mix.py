"""Finish the listening mix while preparing an immutable Home edition."""

from dataclasses import replace

from ..discovery.config import ROW_RECIPES
from ..discovery.home_collections import has_home_playback_proof
from ..discovery.inventory import canonical_item_identity, recommendation_track_identities
from ..discovery.ranking import rank_tracks
from ..discovery.schema import DiscoveryCandidate, DiscoveryRow, TasteProfile, composition_facts


LISTENING_MIX_TITLE = "More Like Your Plays"
MIN_MIX_TRACKS = 21


def _played_anchors(taste: TasteProfile) -> dict:
    anchors = {}
    for track in (
        *taste.last_played_tracks, *taste.frequent_tracks, *taste.recent_tracks,
        *taste.top_tracks, *taste.full_history_tracks,
    ):
        title = str(track.get("title") or track.get("name") or "").strip()
        key = canonical_item_identity(track)
        if key and title:
            for alias in recommendation_track_identities(track):
                anchors.setdefault(alias, title)
    return anchors


def _verified_listening_tracks(items, taste, now):
    anchors = _played_anchors(taste)
    tracks = []
    seen = set()
    for item in items:
        if not has_home_playback_proof(
            DiscoveryCandidate(item=item, source="similarity", score=0, item_type="track"), now
        ):
            continue
        aliases = recommendation_track_identities(item)
        if not aliases or seen & aliases:
            continue
        seen.update(aliases)
        track = {key: value for key, value in item.items() if key != "listening_seed_title"}
        link = str(track.get("related_to_track") or "").strip().casefold()
        if link and link not in aliases and link in anchors:
            track["listening_seed_title"] = anchors[link]
        tracks.append(track)
    return tracks


def _ranked_listening_tracks(pools, taste, now):
    recipe = ROW_RECIPES["because_you_played"]
    verified = {
        source: [candidate for candidate in pools.get(source, ())
                 if has_home_playback_proof(candidate, now)]
        for source in recipe.candidate_sources
    }
    with composition_facts():
        ranked = rank_tracks(verified, taste, recipe)
    return _verified_listening_tracks(ranked, taste, now)


def listening_mix_shortage(pools, taste, now) -> int:
    if not _played_anchors(taste):
        return 0
    return max(0, MIN_MIX_TRACKS - len(_ranked_listening_tracks(pools, taste, now)))


def listening_mix_ready(row: DiscoveryRow) -> bool:
    return (row.kind == "because_you_played" and row.meta.get("listening_mix_ready") is True
            and not row.has_more and len(row.items) >= MIN_MIX_TRACKS)


def finish_listening_mix(row: DiscoveryRow, taste: TasteProfile, now: float) -> DiscoveryRow:
    return _finish(row, _verified_listening_tracks(row.items, taste, now))


def _finish(row, tracks):
    if len(tracks) < MIN_MIX_TRACKS:
        return replace(row, title=LISTENING_MIX_TITLE, meta={
            key: value for key, value in row.meta.items() if key != "listening_mix_ready"
        })

    return replace(
        row, title=LISTENING_MIX_TITLE, items=tracks, has_more=False, next_offset=len(tracks),
        meta={**row.meta, "listening_mix_ready": True},
    )


def prepare_listening_mix(rows, parent, taste, now, *, pools=None):
    current = next((row for row in rows if row.kind == "because_you_played"), None)
    latest = None
    if current:
        latest = finish_listening_mix(current, taste, now)
        if pools is not None and not listening_mix_ready(latest):
            latest = _finish(current, _ranked_listening_tracks(pools, taste, now))
    if latest is None or not listening_mix_ready(latest):
        previous = next((row for row in (parent.rows if parent else ())
                         if listening_mix_ready(row)), None)
        if previous:
            retained = finish_listening_mix(previous, taste, now)
            if listening_mix_ready(retained):
                latest = retained
    if latest is None:
        return rows
    if current is None:
        return [*rows, latest]
    return [latest if row is current else row for row in rows]
