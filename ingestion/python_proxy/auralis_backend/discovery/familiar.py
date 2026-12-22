"""Quick Play and Familiar selection from stored listening and catalog evidence."""

from collections import Counter
from dataclasses import dataclass
from hashlib import blake2b
import math
import re
import sqlite3
from threading import Lock
import time

from .candidates import artist_name, is_recommendation_excluded
from .home_collections import has_home_playback_proof
from .inventory import recommendation_track_identities
from .schema import DiscoveryCandidate
from ..details.detail_runtime import _read_artist_works, _stored_artist_identities
from ..domain.catalog import (
    normalize_artist_name, normalize_track_title, normalized_popularity,
    verified_playback_source,
)
from ..domain.user_state import _load_persisted_history_snapshot
from ..home_feed.repositories import HomeRepositorySet
from ..home_feed.repository_records import record_queue_exposure
from ..recommend.feature_store import load_negative_feedback, recording_genre_family
from ..storage.cache_runtime import (
    detail_result_cache, detail_result_cache_lock, lookup_ttl_cache, store_ttl_cache,
)


_ROTATION = 24 * 60 * 60
_RADIO_WAIT = 2.0
_RADIO_LIMIT = 48
_RADIO_EPISODE = 24
_INVENTORY_LOCKS = tuple(Lock() for _ in range(8))
_RELATED_POOLS = {"artist_graph", "similarity"}
_ADJACENT_STYLES = {frozenset(pair) for pair in (
    ("rock", "metal"), ("pop", "rnb"), ("pop", "electronic"),
)}
_FEATURED_CREDIT = re.compile(r" (?:feat|featuring|ft) ")


def _list(value):
    return value if isinstance(value, list) else []


def _provider_ids(item):
    values = [item.get(field) for field in ("provider_artist_id", "artist_id", "artist_browse_id")]
    values += _list(item.get("artist_ids"))[:8]
    for field in ("artist_entities", "artists"):
        values += [row.get("id") or row.get("browseId")
                   for row in _list(item.get(field))[:8] if isinstance(row, dict)]
    ids = dict.fromkeys(value.strip().removeprefix("ytmusic:artist:").removeprefix("provider:artist:").removeprefix("MPLA")
                        for value in values if isinstance(value, str) and 0 < len(value.strip()) <= 128
                        and not value.startswith(("musicbrainz:", "artist-name:")))
    return tuple(key for key in ids if key)


def _artist_ids(item):
    ids = set(_provider_ids(item))
    for key in ("canonical_artist_id", "musicbrainz_artist_id", "artist_mbid"):
        value = item.get(key)
        if isinstance(value, str) and value.strip():
            ids.add("musicbrainz:artist:" + value.strip().casefold().removeprefix("musicbrainz:artist:"))
    return ids


def _keys(item):
    keys = recommendation_track_identities(item)
    source = verified_playback_source(item)
    if source:
        keys.add(source["source_id"].casefold())
    return keys


def _genres(item, *, queue=False):
    # Use musical styles only. Mood, decades and tags such as "seen live"
    # shouldn't make unrelated recordings count as close matches.
    weights = {}
    for row in _list(item.get("recording_tags"))[:16]:
        if not isinstance(row, dict) or not isinstance(row.get("name"), str):
            continue
        tag = row["name"].strip().casefold()
        weight = row.get("weight", 20)
        if isinstance(weight, (int, float)) and math.isfinite(weight) and weight >= 20:
            weights[tag] = weight
    strongest = max(weights.values(), default=0)
    def family(tag):
        known = recording_genre_family(tag)
        if not known and queue:
            # An observed compound style (e.g. alternative metal or teen pop)
            # can support its genre family. Titles and artist text cannot.
            main = tag.replace("-", " ").rpartition(" ")[-1]
            if main in {"metal", "pop", "rock", "rap"}:
                known = recording_genre_family(main)
            elif main == "punk":
                known = "rock"
        return known
    evidence = {value for tag, weight in weights.items() if weight >= .6 * strongest
                if (value := family(tag))}
    if evidence or not queue:
        return evidence
    return {value for tag in (item.get("genre"), item.get("subgenre"))
            if isinstance(tag, str) and (value := family(tag.casefold().strip()))}


def _related_track(item):
    return str(item.get("related_to_track") or "").strip().casefold()


def _related_artists(item):
    return {normalize_artist_name(value) for value in
            [item.get("related_to_artist"), *_list(item.get("artist_graph_keys"))[:12]]
            if isinstance(value, str) and value.strip()}


def _prepare_inventory_tracks(repository, snapshot_id, scope):
    lock = _INVENTORY_LOCKS[hash(snapshot_id) % len(_INVENTORY_LOCKS)]
    if not lock.acquire(blocking=False):
        return
    try:
        repository.prepare_familiar_tracks(snapshot_id, scope)
    except (ValueError, OSError, sqlite3.Error):
        # History/catalog supply already served this request. A later request
        # can retry preparation after a transient store or snapshot failure.
        pass
    finally:
        lock.release()


def _played_tracks(server, scope):
    key = (id(server), scope)
    cached = lookup_ttl_cache(detail_result_cache, detail_result_cache_lock, 'familiar_history', key)
    if cached is not None:
        return cached
    history = _load_persisted_history_snapshot(server, scope) or {}
    tracks = tuple(item for item in _list(history.get("history_track_snapshots"))[:384]
                   if isinstance(item, dict) and item.get("play_count"))
    if tracks:
        store_ttl_cache(detail_result_cache, detail_result_cache_lock, 'familiar_history', key, tracks, 10)
    return tracks


def _load_supply(server, scope, *, defer):
    repositories = HomeRepositorySet.from_server(server)
    snapshot_id, inventory = repositories.candidates.latest_familiar_tracks(scope)
    if inventory is None and defer is not None:
        defer(_prepare_inventory_tracks, repositories.candidates, snapshot_id, scope)
    return repositories, _played_tracks(server, scope), inventory


def _catalog_songs(server, anchors, *, queue=False):
    anchors = anchors[:32]
    cache_key = (id(server), tuple(anchors), queue)
    cached = lookup_ttl_cache(detail_result_cache, detail_result_cache_lock,
                              'familiar_catalog', cache_key)
    if cached is not None:
        return cached
    records = _stored_artist_identities(server, anchors)
    owners = {}
    links = []
    for artist in anchors:
        record = records.get(artist) or {}
        if record.get("provider_artist_id") != artist:
            continue
        profile = record.get("artist_catalog_profile") or {}
        top = (profile.get("previews") or {}).get("top_songs") or []
        catalog = (record.get("artist_catalog_songs") or {}).get("links") or []
        for index, link in enumerate([*top[:5], *catalog[:12]]):
            if not isinstance(link, (tuple, list)) or len(link) != 2:
                continue
            key, source = link
            if source in owners:
                continue
            owners[source] = (artist, index + 1 if index < min(len(top), 5) else None)
            links.append((key, source))
        if len(links) >= 220:
            break
    if not links:
        return []
    output = []
    for song in _read_artist_works(server, "songs", links):
        source = verified_playback_source(song).get("source_id")
        owner, rank = owners.get(source, (None, None))
        credits = _provider_ids(song)
        if owner and (not credits or owner in credits):
            item = {**song, "provider_artist_id": owner}
            if queue and rank is not None:
                item["familiar_catalog_rank"] = rank
            output.append(item)
    if output:
        store_ttl_cache(detail_result_cache, detail_result_cache_lock,
                        'familiar_catalog', cache_key, output, 60)
    return output


@dataclass(frozen=True)
class _Choice:
    track: dict
    keys: set
    artist: str
    known: bool
    close: int
    affinity: int
    last_shown: float
    order: int
    same_artist: bool = False
    quality: float = 0


def _same_artist(seed_ids, seed_name, item):
    credits = _artist_ids(item)
    if seed_ids and credits:
        return bool(seed_ids & credits)
    return bool(seed_name and seed_name == normalize_artist_name(artist_name(item)))


def _year(item):
    for key in ("release_year", "year", "release_date", "date"):
        value = str(item.get(key) or "")[:4]
        if re.fullmatch(r"(?:18|19|20|21)\d\d", value):
            return int(value)
    return None


def _composition_title(item):
    title = normalize_track_title(item.get("title"))
    return _FEATURED_CREDIT.split(title, maxsplit=1)[0]


def _positive(item, field):
    value = item.get(field)
    if type(value) in (float, int) and 0 < value < 1e30:
        return value
    return 0


def _popularity_fit(seed, item):
    rank = (_positive(item, "familiar_catalog_rank") or _positive(item, "chart_rank"))
    evidence = 1.3 / (1 + (rank - 1) / 5) if rank else 0
    for key in ("listeners",):
        a, b = _positive(seed, key), _positive(item, key)
        if a and b:
            return evidence + max(0, 1.25 - abs(math.log10(a) - math.log10(b)) * .6)
    fields = ("popularity", "view_count", "viewCount", "views")
    a = normalized_popularity({key: seed[key] for key in fields if key in seed})
    b = normalized_popularity({key: item[key] for key in fields if key in item})
    if a and b:
        return evidence + max(0, 1.25 - 3 * abs(a - b))
    return evidence


def _radio_supply(server, seed):
    """Reuse the same bounded upstream lane and seed-radio cache as related playback."""
    if getattr(server, "ytmusic", None) is None:
        return []
    from ..api.media_runtime import _related_watch
    from ..api.stream_runtime import playback_source_candidates
    from .source_registry import _version_tags
    from ..search.server_adapter import SearchServerAdapter
    from ..search.upstream_runtime import _search_http_deadline, normalize_song_result

    source = verified_playback_source(seed)
    if not source:
        track_key = str(seed.get("track_key") or seed.get("id") or "")[:256]
        source = next((item for item in playback_source_candidates(server, track_key)
                       if item.get("provider") == "youtube"), {})
    if source.get("provider") != "youtube":
        return []

    deadline = time.monotonic() + _RADIO_WAIT

    def fetch():
        token = _search_http_deadline.set(deadline)
        try:
            result = _related_watch(server, source["source_id"], _RADIO_LIMIT)
            rows = []
            for index, entry in enumerate((result.get("tracks") or [])[:_RADIO_LIMIT]):
                if (not isinstance(entry, dict) or not entry.get("title")
                        or entry.get("isAvailable") is False
                        or _version_tags(entry.get("title")) & {"cover", "karaoke", "tribute"}):
                    continue
                if item := normalize_song_result(server, entry):
                    rows.append({**item, "familiar_radio_rank": index,
                                 "playback": {**item["playback"], "authority": "ytmusic_radio"}})
            return rows
        finally:
            _search_http_deadline.reset(token)

    future = None
    try:
        future = SearchServerAdapter(server).submit_search_upstream(fetch, deadline=deadline)
        return future.result(timeout=max(0, deadline - time.monotonic())) if future else []
    except Exception:
        return []
    finally:
        if future:
            future.cancel()


def _play_count(item):
    count = item.get("play_count")
    return max(0, count) if type(count) is int else 0


def _quick_preview(server, request, scope, store):
    # The first page can use saved listening before the larger inventory read.
    played = _played_tracks(server, scope) if store and scope != "guest" else ()
    feedback = (load_negative_feedback(server, user_scope_id=scope)
                if store and scope != "guest" else {})
    occupied = {value.strip().casefold() for value in request.avoid_ids}
    rotation = int(time.time() // _ROTATION)
    limit = min(max(4, request.limit), 8)
    artists = set()
    selected, remaining = [], []
    def rank(item):
        key = min(_keys(item), default='')
        return (not _play_count(item), blake2b(f'{rotation}:{scope}:{key}'.encode(), digest_size=8).digest())

    for item in sorted([*played, *request.known], key=rank):
        keys = _keys(item)
        if (not keys or keys & occupied or not item.get("title")
                or not verified_playback_source(item)
                or is_recommendation_excluded(item, feedback)):
            continue
        occupied.update(keys)
        artist = normalize_artist_name(artist_name(item))
        if artist in artists:
            remaining.append(item)
        else:
            artists.add(artist)
            selected.append(item)
            if len(selected) == limit:
                break
    tracks = (selected + remaining)[:limit]
    return {"tracks": tracks[:len(tracks) // 4 * 4],
            "has_more": False, "eligible_known": []}


def familiar_tracks(server, request, scope, *, defer=None):
    started = time.perf_counter()
    now = time.time()
    rotation = int(now // _ROTATION)
    quick = not request.seed
    store = getattr(server, "RECOMMENDATION_STORE_DB_PATH", None)
    if quick and request.quick_preview:
        return _quick_preview(server, request, scope, store)
    repositories, played, inventory = (None, (), ())
    supply_pending = False
    if store and scope != "guest":
        repositories, played, inventory = _load_supply(server, scope, defer=defer)
        supply_pending = inventory is None
        inventory = inventory or ()
    feedback = load_negative_feedback(server, user_scope_id=scope) if repositories else {}
    row_kind = "quick_play" if quick else "queue_familiar"
    ledger = getattr(repositories, "exposures", None)
    shown = (ledger.recent_exposures(scope, since=now - 7 * _ROTATION,
             item_kind="track", row_kind=row_kind) if ledger else {})
    supply_ms = (time.perf_counter() - started) * 1000
    def playable(item):
        return (item.get("title") and verified_playback_source(item)
                and not is_recommendation_excluded(item, feedback))

    # Enrich current and historical tracks from the exact saved recording.
    saved_facts = {}
    sources = (item for _, item in inventory) if quick else (
        item for group in ((item for _, item in inventory), played, request.known) for item in group)
    for item in sources:
        if (not quick or _genres(item)):
            for key in _keys(item):
                if not quick and key in saved_facts:
                    previous = saved_facts[key]
                    saved_facts[key] = {**item, **{k: v for k, v in previous.items() if v}}
                else:
                    saved_facts.setdefault(key, item)

    def facts(item):
        stored = next((saved_facts[key] for key in sorted(_keys(item)) if key in saved_facts), {})
        return {**item, **{key: value for key, value in stored.items() if not item.get(key)}}

    seed = facts(request.seed) if request.seed else {}
    seed_keys, seed_artists = _keys(seed), _artist_ids(seed)
    seed_genres = _genres(seed, queue=not quick)
    seed_name = normalize_artist_name(artist_name(seed))
    seed_year = _year(seed) if not quick else None
    seed_title = _composition_title(seed) if not quick else ""
    known = [facts(item) for item in (*request.known, *played) if playable(item)]
    play_counts, last_played = {}, {}
    known_ids, taste_artists, taste_names = set(), set(), set()
    liked_ids, related_history = set(), set()
    taste_genres = Counter()
    anchors = {}
    for item in known:
        ids = _keys(item)
        count = _play_count(item)
        recency = min(now, _positive(item, "last_played_at")) or 0
        for key in ids:
            play_counts[key] = max(play_counts.get(key, 0), count)
            last_played[key] = max(last_played.get(key, 0), recency)
        families = _genres(item, queue=not quick)
        if not quick:
            if item.get("liked") is True:
                liked_ids.update(ids)
            if seed_genres & families or _same_artist(seed_artists, seed_name, item):
                related_history.update(ids)
        taste_artists.update(_artist_ids(item))
        name = normalize_artist_name(artist_name(item))
        if name:
            taste_names.add(name)
        if not (known_ids & ids):
            taste_genres.update(families)
        known_ids.update(ids)
        for identity in _provider_ids(item):
            evidence = (bool(families & seed_genres), min(count, 12), recency)
            anchors[identity] = max(anchors.get(identity, evidence), evidence)

    seed_key = min(seed_keys, default="")
    def order(value):
        return int.from_bytes(blake2b(f"{rotation}:{scope}:{seed_key}:{value}".encode(), digest_size=8).digest(), "big")

    if quick:
        anchor_order = sorted(anchors, key=order)
    else:
        related_anchors = sorted(anchors, key=lambda key: (anchors[key], -order(key)), reverse=True)
        anchor_order = list(dict.fromkeys([*_provider_ids(seed), *related_anchors]))
    catalog_started = time.perf_counter()
    catalog = (_catalog_songs(server, anchor_order) if quick
               else _catalog_songs(server, anchor_order, queue=True)) if store else []
    catalog_ms = (time.perf_counter() - catalog_started) * 1000
    occupied = {str(value).strip().casefold() for value in request.avoid_ids} | seed_keys
    choices = []
    def add_choice(origin, item):
        if not playable(item):
            return
        item = facts(item)
        keys = _keys(item)
        name = normalize_artist_name(artist_name(item))
        title = _composition_title(item) if not quick else ""
        if name and title:
            keys.add(f"familiar-title:{title}|{name}")
        if not keys or keys & occupied:
            return
        artists = _artist_ids(item)
        families = _genres(item, queue=not quick)
        known_track = bool(keys & known_ids)
        relation = _related_track(item)
        linked_artists = _related_artists(item) if origin in _RELATED_POOLS else set()
        direct_track = origin == "similarity" and relation in seed_keys
        familiar_artist = bool(artists & taste_artists)
        linked = (origin in _RELATED_POOLS
                  and (relation in known_ids or bool(linked_artists & taste_names)))
        familiar_style = any(taste_genres[family] >= 2 for family in families)
        affinity = (3 if known_track or familiar_artist else 2 if linked else
                    1 if origin == "genre_mood" and familiar_style else 0)
        same_artist = False
        close = 0
        quality = 0
        if quick:
            if not affinity:
                return
        else:
            same_style = bool(seed_genres & families)
            same_artist = _same_artist(seed_artists, seed_name, item)
            if seed_title and title == seed_title and (same_artist or origin == "seed_radio"):
                return
            seed_artist_link = bool(seed_name and seed_name in linked_artists)
            radio_match = origin == "seed_radio" and item["familiar_radio_rank"] < _RADIO_EPISODE
            if seed_genres and families and not same_style:
                trusted_link = direct_track or seed_artist_link or radio_match
                if not (trusted_link and any(frozenset((a, b)) in _ADJACENT_STYLES
                                             for a in seed_genres for b in families)):
                    return
            if same_artist or direct_track:
                close = 4
            elif seed_artist_link or (origin == "similarity" and relation in related_history):
                close = 3
            elif same_style:
                close = 2
            elif radio_match:
                close = 1
            else:
                return
            year = _year(item)
            distance = abs(year - seed_year) if year and seed_year else None
            era = (0 if distance is None else 2.4 if distance <= 3 else
                   1.3 if distance <= 7 else -.1 * min(distance - 7, 20))
            recent = max((last_played.get(key, 0) for key in keys), default=0)
            recency = 3.5 * math.exp(-(now - recent) / (21 * _ROTATION)) if recent else 0
            plays = max((play_counts.get(key, 0) for key in keys), default=0)
            quality = (2.2 * close + era + recency + _popularity_fit(seed, item)
                       + (2.5 if keys & liked_ids else 0)
                       + (1 if known_track else .45 * affinity)
                       + .55 * math.log2(1 + min(plays, 12)))
            if origin == "seed_radio":
                quality += 1 / (1 + item["familiar_radio_rank"] / 8)
        last_shown = max((shown.get(key, 0.0) for key in keys), default=0.0)
        choices.append(_Choice(item, keys, name or min(artists, default=""), known_track,
                               close, affinity, last_shown, order(min(keys)), same_artist, quality))

    def add_local_choices():
        for item in known:
            add_choice("known", item)
        for pool, item in inventory:
            if pool != "history" and (has_home_playback_proof(DiscoveryCandidate(item, pool, 0), now)
                                      or bool(_keys(item) & known_ids)):
                add_choice(pool, item)
        for item in catalog:
            add_choice("catalog", item)

    add_local_choices()

    radio_ms = 0
    if not quick:
        unique = set()
        local_count = 0
        for item in choices:
            if not (item.keys & unique):
                unique.update(item.keys)
                local_count += 1
        if local_count < request.limit:
            radio_started = time.perf_counter()
            radio = _radio_supply(server, seed)
            radio_ms = (time.perf_counter() - radio_started) * 1000
            if radio and not seed_artists:
                # A restored play can carry only a display credit. Reuse the
                # existing radio response to recover the exact recording's IDs.
                source = verified_playback_source(seed) or {}
                if source.get("provider") == "youtube":
                    exact = next((item for item in radio if item.get("videoId") == source["source_id"]), {})
                    artist_ids = _artist_ids(exact)
                    if artist_ids:
                        seed_artists = artist_ids
                        for item in known:
                            if _same_artist(seed_artists, seed_name, item):
                                related_history.update(_keys(item))
                        new_anchors = [value for value in _provider_ids(exact) if value not in anchor_order]
                        if store and new_anchors:
                            catalog_started = time.perf_counter()
                            catalog = [*_catalog_songs(server, new_anchors, queue=True), *catalog]
                            catalog_ms += (time.perf_counter() - catalog_started) * 1000
                        choices.clear()
                        add_local_choices()
            for item in radio:
                add_choice("seed_radio", item)

    selected = []
    page_artists = set()
    artist_counts = Counter()
    limit = request.limit
    replay_slots = 0
    if quick:
        replay_counts = {key: count for key, count in play_counts.items() if count >= 3}
        # Count unique recordings before planning pages. The reserve can add
        # pages beyond the usual 48 picks and stays available in thin pools.
        unique = set()
        regular_count = replay_count = 0
        for item in choices:
            if item.keys & unique:
                continue
            unique.update(item.keys)
            if item.keys & replay_counts.keys():
                replay_count += 1
            else:
                regular_count += 1
        limit = min(limit, min(48, regular_count) + min(16, replay_count)) // 4 * 4
        replay_slots = min(replay_count, 16, limit // 2)
    for position in range(limit):
        if position % 4 == 0:
            page_artists.clear()
        candidates = [item for item in choices if not item.keys & occupied]
        if not candidates:
            break
        want_known = position % 4 in (0, 2)
        if quick:
            page_index, offset = divmod(position, 4)
            page_count = limit // 4
            reserved = ((page_index + 1) * replay_slots // page_count
                        - page_index * replay_slots // page_count)
            want_replay = offset < reserved
            def rank(item):
                plays = max((replay_counts.get(key, 0) for key in item.keys), default=0)
                return (
                    bool(plays) != want_replay, item.artist in page_artists,
                    artist_counts[item.artist], -plays if want_replay else 0,
                    bool(item.last_shown), item.known != want_known,
                    item.last_shown, -item.affinity, item.order,
                )
        else:
            # Give one or two solid seed-artist works an early slot while
            # alternating voices and prioritizing well-fitting personal plays.
            previous_artist = selected[-1].artist if selected else ""
            seed_picks = sum(item.same_artist for item in selected[:6])
            def rank(item):
                opening = (3.0 if position == 0 else 1.6 if 2 <= position < 6 else 0)
                bonus = opening if item.same_artist and seed_picks < 2 else 0
                repeat = 1.15 * min(artist_counts[item.artist], 4) + .7 * bool(item.last_shown)
                return (bool(previous_artist and item.artist == previous_artist),
                        -item.quality - bonus + repeat, item.last_shown, item.order)
        chosen = min(candidates, key=rank)
        occupied.update(chosen.keys)
        artist_counts[chosen.artist] += 1
        page_artists.add(chosen.artist)
        selected.append(chosen)

    if quick:
        selected = selected[:len(selected) // 4 * 4]
    if ledger:
        repos_entries = {key for item in selected for key in item.keys
                         if key not in shown or shown[key] < rotation * _ROTATION}
        if repos_entries:
            entries = {(row_kind, "track", key) for key in repos_entries}
            if defer is None:
                record_queue_exposure(ledger, scope, entries, now)
            else:
                defer(record_queue_exposure, ledger, scope, entries, now)
    tracks = [item.track for item in selected]
    if not quick:
        from .track_tags import queue_metadata
        tracks = queue_metadata(tracks)
    return {
        "tracks": tracks,
        "has_more": supply_pending or any(not item.keys & occupied for item in choices),
        "supply_pending": supply_pending,
        "eligible_known": [item.get("track_key") or item.get("id") for item in (*request.known, *getattr(request, "rediscover", ()))
                           if playable(item)],
        "diagnostics": {"candidate_count": len(choices), "catalog_ms": round(catalog_ms, 1),
                        "supply_ms": round(supply_ms, 1),
                        "radio_ms": round(radio_ms, 1),
                        "total_ms": round((time.perf_counter() - started) * 1000, 1)},
    }
