"""Join independently measured gains to playable inventory at composition time."""
from collections import Counter
from functools import lru_cache

from ..charts.artist_genres import styles
from ..charts.movement import directory, fresh_signal, key, load
from ..domain.catalog import normalize_artist_name
from . import ranking
from .candidates import artist_name, music_genre_label, track_id
from .inventory import canonical_item_identity, recommendation_track_identities
from .schema import DiscoveryCandidate
from .track_tags import recording_tags


@lru_cache(maxsize=2)
def _snapshot(path, revision):
    items = load(path, [])
    return [x for x in items if isinstance(x, dict)] if isinstance(items, list) else []


def saved_gains():
    path = directory() / "rising.json"
    try:
        return _snapshot(path, path.stat().st_mtime_ns)
    except OSError:
        return []


def genres(item):
    tags = [item.get(k) for k in ("genre", "primary_genre", "subgenre")]
    tags.extend(item.get("discovery_genres") or [])
    return {music_genre_label(t) for t in tags} - {""}


def momentum(item, now):
    if not fresh_signal(item, now):
        return 0
    rise = item.get("rise") or {}
    if rise.get("source") == "listenbrainz":
        daily, weekly = rise.get("daily") or 0, rise.get("weekly") or 0
        if daily < 0 or (daily < .3 and weekly < .25):
            return 0
        return min(1, max(daily, weekly) + .25 * max(0, min(daily, weekly)))
    gain = item.get("recommendation_chart_rank_gain")
    if not isinstance(gain, (float, int)) or gain < 5:
        return 0
    sustained = min(rise.get("daily") or 0, rise.get("weekly") or 0)
    return min(1, (gain + .25 * max(0, sustained)) / 30)


def rising_tracks(pools, taste, now, proof, reserved, limit):
    signals = [c.item for c in pools.get("trending", [])] + saved_gains()
    if not signals or taste.is_cold_start:
        return []
    history = taste.recent_tracks + taste.anchor_tracks + taste.top_tracks + taste.full_history_tracks[:100]
    recent = {normalize_artist_name(artist_name(t)) for t in taste.recent_tracks[:20]}
    artists = {normalize_artist_name(a) for a in taste.top_artists + taste.artist_hints + taste.listened_artists}
    artists.update(normalize_artist_name(artist_name(t)) for t in history)
    artists.discard("")
    tags = set().union(*(genres(t) | recording_tags(t) for t in history))
    # A broad family alone is too weak to establish a new artist link.
    broad = {"pop", "rock", "electronic", "dance", "hip hop", "metal", "indie", "alternative"}
    listener_styles = Counter(tag for style in styles(directory(), [artist_name(t) for t in history]).values()
                              for tag in style if tag not in broad)
    if listener_styles["drum and bass"] >= 2:
        tags.add("drum and bass")
    known = {}
    related = set()
    for name, pool in pools.items():
        if name == "trending":
            continue
        for candidate in pool:
            if candidate.item_type != "track":
                continue
            item = candidate.item
            artist = normalize_artist_name(artist_name(item))
            if artist in artists:
                tags.update(genres(item))
            if normalize_artist_name(item.get("related_to_artist") or "") in artists:
                related.add(artist)
            if proof(candidate, now):
                known.setdefault(key(item), item)
    blocked = {str(i).strip().casefold() for i in [*taste.hard_avoid_ids, *taste.avoid_ids]}
    ranked = []
    for signal in signals:
        growth = momentum(signal, now)
        if not growth:
            continue
        identity = key(signal)
        item = known.get(identity) or signal.get("recording") or signal
        if not track_id(item) or key(item) != identity or (blocked and recommendation_track_identities(item) & blocked):
            continue
        if (signal.get("musicbrainz_recording_id") and item.get("musicbrainz_recording_id")
                and signal["musicbrainz_recording_id"] != item["musicbrainz_recording_id"]):
            continue
        artist = normalize_artist_name(artist_name(item))
        genre = bool(tags & (genres(item) | genres(signal) | recording_tags(item)))
        affinity = (.32 if artist in artists else .18 if artist in related else 0) + .18 * genre
        overlap = set(signal.get("artist_styles") or ()) & listener_styles.keys()
        if overlap and (len(overlap) >= 2 or any(listener_styles[t] >= 2 for t in overlap)):
            affinity += .12
        if not artist or not affinity:
            continue
        entry = {**item, "recommendation_chart_observed_at": signal["recommendation_chart_observed_at"],
                 "rise": signal.get("rise") or {"source": "global", "reason": "Climbing the charts"}}
        if signal.get("artist_styles"):
            entry["artist_styles"] = signal["artist_styles"]
        if signal.get("recommendation_chart_rank_gain"):
            entry["recommendation_chart_rank_gain"] = signal["recommendation_chart_rank_gain"]
        candidate = DiscoveryCandidate(entry, "trending")
        if not proof(candidate, now) or not ranking._candidate_is_admitted(candidate, taste, row_kind="trending"):
            continue
        penalty, _ = ranking._negative_feedback_penalty(entry, taste)
        score = .4 * growth + affinity + .1 * (artist in recent) - penalty
        if score > 0:
            ranked.append((score, artist, entry))

    seen = set(reserved)
    counts = Counter()
    first, extra = [], []
    for _, artist, entry in sorted(ranked, key=lambda r: -r[0]):
        identity = canonical_item_identity(entry)
        aliases = {identity, track_id(entry), key(entry)}
        if not identity or aliases & seen or counts[artist] >= 2:
            continue
        seen.update(aliases)
        (first if not counts[artist] else extra).append(entry)
        counts[artist] += 1
    return (first + extra)[:limit] if len(first) >= 3 else []
