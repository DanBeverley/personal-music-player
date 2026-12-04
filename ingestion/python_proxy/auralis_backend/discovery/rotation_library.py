"""Build reusable playlists and choose which of them to show together on Home."""
from collections import Counter, defaultdict, deque
import hashlib

from .config import ADAPTIVE_HOME_ROW_KINDS, ROW_RECIPES
from .home_collections import has_home_playback_proof
from .home_hypotheses import (
    ListeningHypothesis, _MIN_TRACKS, _entry, _era, _ideas, _inventory, _liked, _matching,
    _prior_cards, _signals, _tagged_supply,
)
from .inventory import canonical_item_identity, recommendation_track_identities
from .schema import DiscoveryCandidate, DiscoveryRow
from .candidates import artist_name
from ..domain.catalog import normalize_artist_name
from ..recommend.feature_store import recording_genre_family


LIBRARY_CAPACITY = 9
PLACEMENT_LIMIT = 3
ROTATION_INTERVAL_SECONDS = 86400
_REPAIR_MIN_TRACKS = 8
_PLAYLIST_CAPACITY = 100
_OPENING_TRACKS = 8
_PERSONAL_ORIGINS = {'profile', 'listening_anchor'}


def _concept(tag, era=None, *, intent='discovery', origin='pool'):
    return ListeningHypothesis(tag, era, intent, frozenset(), frozenset(), 0, 0, 0, origin=origin)


def _artist_key(item):
    name = normalize_artist_name(artist_name(item))
    canonical = str(item.get('musicbrainz_artist_id') or '').strip().casefold()
    return f'{name}|{canonical}' if canonical else name


def _artist_groups(inventory, genre_groups, signals, now):
    # Start from an artist already represented in a genre mix or in listening.
    supported = {_artist_key(inventory[key].item) for group in genre_groups.values()
                 for key in group if has_home_playback_proof(inventory[key], now)}
    supported.update(_artist_key(item) for item, _, _ in signals.values())
    groups = defaultdict(dict)
    for key, candidate in inventory.items():
        artist = _artist_key(candidate.item)
        if artist and artist in supported and has_home_playback_proof(candidate, now):
            groups[artist][key] = candidate
    return {artist: group for artist, group in groups.items() if len(group) >= _REPAIR_MIN_TRACKS}


def _anchor_tracks(idea, signals):
    anchors = [(key, *signals[key]) for key in idea.anchor_recordings if key in signals]
    return sorted(anchors, key=lambda row: (
        not _liked(row[1]), not row[3], not row[2],
        -float(row[1].get('last_played_at') or 0), row[0],
    ))[:4]


def _playlist_tracks(matching, played, exposed, *, artist_mix, prior_tracks=(), anchors=None):
    limit = min(_PLAYLIST_CAPACITY, max(_MIN_TRACKS, len(prior_tracks))) if prior_tracks else _PLAYLIST_CAPACITY
    anchors = anchors or {}
    anchor_ids = set().union(*(recommendation_track_identities(item) for item in anchors.values()))
    anchor_artists = {normalize_artist_name(artist_name(item)) for item in anchors.values()} - {''}

    def related(candidate):
        item = candidate.item
        return (str(item.get('related_to_track') or '').casefold() in anchor_ids
                or normalize_artist_name(item.get('related_to_artist') or '') in anchor_artists)

    ranked = sorted(matching.items(), key=lambda entry: (
        entry[0] not in played if anchors else entry[0] in played, not related(entry[1]),
        bool(recommendation_track_identities(entry[1].item) & exposed),
        -entry[1].score, entry[0],
    ))
    artists = defaultdict(deque)
    seen = set()
    songs = []

    def add(candidate):
        identities = recommendation_track_identities(candidate.item)
        if not identities or identities & seen:
            return
        songs.append(candidate.item)
        seen.update(identities)

    for track in prior_tracks:
        current = matching.get(canonical_item_identity(track))
        if current is not None:
            add(current)
    if len(songs) >= limit:
        return songs[:limit]

    if artist_mix:
        for _, candidate in ranked:
            add(candidate)
            if len(songs) >= limit:
                break
        return songs

    # Give different artists a turn at the start. Their other songs are
    # available further down the playlist.
    opening_anchors = deque(matching[key] for key in anchors if key in matching)
    anchor_keys = set(anchors)
    for _, candidate in ranked:
        if canonical_item_identity(candidate.item) in anchor_keys:
            continue
        artists[normalize_artist_name(artist_name(candidate.item))].append(candidate)
    while (artists or opening_anchors) and len(songs) < limit:
        if opening_anchors:
            add(opening_anchors.popleft())
        if len(songs) >= limit:
            break
        for artist in list(artists):
            queue = artists[artist]
            add(queue.popleft())
            if not queue:
                del artists[artist]
            if len(songs) >= limit:
                break
            if opening_anchors:
                add(opening_anchors.popleft())
                if len(songs) >= limit:
                    break
    return songs


def _selection_version(songs):
    return hashlib.sha256('\n'.join(canonical_item_identity(track) for track in songs).encode()).hexdigest()[:12]


def _as_card(idea, title, songs, prior, played):
    keys = [canonical_item_identity(track) for track in songs]
    version = _selection_version(songs)
    unchanged = version == prior.get('mix_selection_version')
    subtitle = 'Songs by this artist' if idea.intent == 'artist' else 'Tracks grouped by a shared sound'
    if idea.intent == 'decade':
        subtitle = 'Songs released in this decade'
    if idea.origin in _PERSONAL_ORIGINS:
        subtitle = 'Inspired by your listening'
    if idea.origin == 'exploration':
        subtitle = 'Explore this sound'
    if idea.intent == 'contextual':
        subtitle = 'Inspired by recent chart movement'
    return {
        **(prior if unchanged else {}),
        'id': prior.get('id') or f'hypothesis-{idea.id}', 'title': title,
        'subtitle': (prior.get('subtitle') if prior.get('mix_origin') == idea.origin else None) or subtitle,
        'tracks': songs, 'track_count': len(songs),
        'mix_theme': title, 'mix_concept_id': idea.id, 'mix_selection_version': version,
        'mix_intent': idea.intent, 'mix_origin': idea.origin, 'mix_theme_tag': idea.tag,
        'mix_theme_era': idea.era, 'mix_library_version': 1,
        'mix_familiar_count': sum(key in played for key in keys),
    }


def _same_tracks(left, right, *, opening_only=False):
    a, b = left, right
    if opening_only:
        a, b = a[:_OPENING_TRACKS], b[:_OPENING_TRACKS]
    keys_a = {canonical_item_identity(track) for track in a}
    keys_b = {canonical_item_identity(track) for track in b}
    return 4 * len(keys_a & keys_b) >= 3 * max(len(keys_a), len(keys_b), 1)


def prepare_rotation_library(pools, taste, *, now, previous=(), prior_rows=(), previous_refills=()):
    """Prepare a bounded per-listener library using only saved evidence."""
    inventory = _inventory(pools, now)
    signals = _signals(taste, inventory)
    played = set(signals) | {canonical_item_identity(track) for track in taste.full_history_tracks}
    ideas, decisions = _ideas(pools, signals, now)
    old_rows = DiscoveryRow('saved-rotation', '', 'made_for_you', 'mix', list(previous))
    old_concepts, old_cards = _prior_cards([old_rows, *prior_rows])
    concepts = {idea.id: idea for idea in ideas}
    for key, idea in old_concepts.items():
        concepts.setdefault(key, idea)

    # A saved track can outlive candidate pool compaction. Prefer fresh
    # catalog facts when they exist, including a source marked unavailable.
    for versions in old_cards.values():
        for card in versions:
            for song in card.get('tracks') or ():
                key = canonical_item_identity(song)
                if key:
                    inventory.setdefault(key, DiscoveryCandidate(song, 'retained_rotation'))

    tagged = _tagged_supply(inventory)
    for (tag, era), group in tagged.items():
        if len(group) >= _REPAIR_MIN_TRACKS:
            idea = _concept(tag, era)
            concepts.setdefault(idea.id, idea)
    artist_groups = _artist_groups(inventory, tagged, signals, now)
    for artist in artist_groups:
        idea = _concept(artist, intent='artist', origin='artist')
        concepts.setdefault(idea.id, idea)
    decades = defaultdict(dict)
    for key, candidate in inventory.items():
        era = _era(candidate.item)
        if era and has_home_playback_proof(candidate, now):
            decades[era][key] = candidate
    for era, group in decades.items():
        if len(group) >= _MIN_TRACKS:
            idea = _concept('release decade', era, intent='decade')
            concepts.setdefault(idea.id, idea)

    prepared, refills, artist_shortages = [], [], []
    exposed = set(taste.avoid_ids)
    admission_cache = {}
    for idea in concepts.values():
        artist_mix = idea.intent == 'artist'
        if artist_mix:
            topical = artist_groups.get(idea.tag, {})
        elif idea.intent == 'decade':
            topical = decades.get(idea.era, {})
        else:
            topical = tagged.get((idea.tag, idea.era), {})
        matching, validation = _matching(idea, topical, taste, now, admission_cache)
        prior = next(iter(old_cards.get(idea.id, ())), {})
        anchors = _anchor_tracks(idea, signals) if idea.origin in _PERSONAL_ORIGINS else []
        anchor_keys = [key for key, _, _, _ in anchors]
        prior_tracks = prior.get('tracks', ()) if prior.get('mix_library_version') else ()
        if anchor_keys and anchor_keys != prior.get('mix_anchor_keys'):
            prior_tracks = ()
        songs = _playlist_tracks(matching, played, exposed, artist_mix=artist_mix, prior_tracks=prior_tracks,
                                 anchors={key: track for key, track, _, _ in anchors})
        title = artist_name(songs[0]) if artist_mix and songs else idea.name
        if idea.intent == 'decade':
            title = f'{idea.era}s'
        if len(songs) < _MIN_TRACKS:
            decisions.append(_entry(idea, 'supply', 'deferred', 'insufficient_playable_supply',
                                    qualified=len(songs), minimum=_MIN_TRACKS, **validation))
            if idea.intent == 'discovery':
                unverified = [key for key, candidate in topical.items()
                              if not has_home_playback_proof(candidate, now)] if len(topical) >= _MIN_TRACKS else []
                refills.append({
                    'id': idea.id, 'tag': idea.tag, 'era': idea.era, 'origin': idea.origin,
                    'remaining': _MIN_TRACKS - len(songs), 'verify_ids': unverified[:16],
                    **({'anchors': [track for _, track, _, _ in anchors[:2]]} if anchors else {}),
                })
            elif artist_mix and len(songs) >= _REPAIR_MIN_TRACKS:
                artist_shortages.append((_MIN_TRACKS - len(songs), title))
            continue
        card = _as_card(idea, title, songs, prior, played)
        if anchor_keys:
            card['mix_anchor_keys'] = anchor_keys
        prepared.append((idea, card, validation))

    # Preserve the saved library and give distinct, well-stocked concepts
    # priority for the remaining reserve slots. Same-type aliases collapse.
    existing = {card['mix_concept_id']: index for index, card in enumerate(previous)}
    prepared.sort(key=lambda entry: (
        entry[0].id not in existing, existing.get(entry[0].id, 0),
        entry[0].intent == 'contextual',
        {'listening_anchor': 0, 'profile': 1, 'exploration': 2}.get(entry[0].origin, 3),
        -min(len(entry[1]['tracks']), 30), entry[0].intent != 'discovery',
        entry[0].era is not None, entry[0].tag == recording_genre_family(entry[0].tag), entry[0].id,
    ))
    if len(existing) >= LIBRARY_CAPACITY:
        requested = {refill['id']: index for index, refill in enumerate(previous_refills)}
        active = next((row.items for row in prior_rows if row.kind == 'made_for_you'), ())
        visible = {card.get('id') for card in active}
        has_exploration = any(card.get('mix_origin') == 'exploration' for card in previous)
        has_small_interest = any(card.get('mix_origin') == 'listening_anchor' for card in previous)
        for index, (idea, card, _) in sorted(
            enumerate(prepared), key=lambda entry: requested.get(entry[1][0].id, len(requested)),
        ):
            exploration_slot = idea.origin == 'exploration' and not has_exploration
            small_interest_slot = idea.origin == 'listening_anchor' and not has_small_interest
            if idea.id in existing or (idea.id not in requested and not exploration_slot and not small_interest_slot):
                continue
            if any(_same_tracks(card['tracks'], other['tracks']) for other in previous):
                continue
            replace_at = next((pos for pos in reversed(range(len(prepared)))
                               if prepared[pos][0].id in existing and prepared[pos][1]['id'] not in visible), None)
            if replace_at is not None and index > replace_at:
                prepared.insert(replace_at, prepared.pop(index))
            break
    saved = []
    qualified_tags = {idea.tag for idea, _, _ in prepared if idea.intent == 'discovery'}
    for idea, card, validation in prepared:
        if len(saved) >= LIBRARY_CAPACITY:
            break
        same = next((prior for prior in saved if _same_tracks(card['tracks'], prior['tracks'])), None)
        if same is not None:
            decisions.append(_entry(idea, 'concept_overlap', 'merged', 'same_recordings',
                                    matched_concept=same['title']))
            continue
        saved.append(card)
        decisions.append(_entry(idea, 'library', 'saved', 'verified_coherent_selection',
                                qualified=len(card['tracks']), **validation))
    demand = {}
    if len(saved) < LIBRARY_CAPACITY:
        tagged_keys = {key for group in tagged.values() for key in group}
        hinted = Counter()
        tags_with_refills = {refill['tag'] for refill in refills}
        for key, candidate in inventory.items():
            if key in tagged_keys or not has_home_playback_proof(candidate, now):
                continue
            tag = recording_genre_family(str(candidate.item.get('genre') or ''))
            if tag and tag not in qualified_tags and tag not in tags_with_refills:
                hinted[tag] += 1
        # Text guesses can earn a lookup budget, never a place in a playlist.
        if hinted and max(hinted.values()) >= _MIN_TRACKS:
            tag = min(hinted, key=lambda value: (-hinted[value], value))
            refills.append({
                'id': _concept(tag).id, 'tag': tag, 'era': None, 'origin': 'pool',
                'remaining': max(_MIN_TRACKS - len(tagged.get((tag, None), {})), 1), 'verify_ids': [],
            })
    refills.sort(key=lambda refill: (refill['origin'] != 'listening_anchor', refill['remaining'],
                                    refill['origin'] != 'profile', refill['id']))
    for refill in refills:
        demand.setdefault(refill['tag'], refill['remaining'])
    return saved, {
        'proposed': len(concepts), 'qualified': len(saved),
        'listening_recordings': len(signals), 'decisions': decisions,
        'theme_refills': refills,
        'theme_shortages': dict(list(demand.items())[:3]),
        'artist_shortages': [list(item) for item in sorted(set(artist_shortages))],
    }


def _placements(rows):
    placements = Counter()
    for row in rows:
        if row.item_type != 'track':
            continue
        count = int(row.meta.get('page_size') or getattr(ROW_RECIPES.get(row.kind), 'page_size', 8) or 8)
        placements.update({key for track in row.items[:count] for key in recommendation_track_identities(track)})
    return placements


def available_rotation_library(library, pools, taste, now):
    """Recheck saved cards against the current profile and playback proofs."""
    inventory = _inventory(pools, now)
    ready = []
    admission_cache = {}
    played = {canonical_item_identity(track) for track in taste.full_history_tracks}
    for card in library:
        idea = _concept(card['mix_theme_tag'], card.get('mix_theme_era'),
                        intent=card['mix_intent'], origin=card['mix_origin'])
        source = {}
        for track in card['tracks']:
            key = canonical_item_identity(track)
            source[key] = inventory.get(key) or DiscoveryCandidate(track, 'retained_rotation')
        if idea.intent == 'artist':
            topical = {key: candidate for key, candidate in source.items() if _artist_key(candidate.item) == idea.tag}
        elif idea.intent == 'decade':
            topical = {key: candidate for key, candidate in source.items() if _era(candidate.item) == idea.era}
        else:
            topical = _tagged_supply(source).get((idea.tag, idea.era), {})
        matching, _ = _matching(idea, topical, taste, now, admission_cache)
        if len(matching) >= _MIN_TRACKS:
            # The first-party worker repairs removals. Never serve a track
            # which lost its source proof or was explicitly hidden meanwhile.
            if len(matching) == len(card['tracks']):
                ready.append({**card, 'tracks': [candidate.item for candidate in matching.values()]})
            else:
                tracks = [candidate.item for candidate in matching.values()]
                ready.append(_as_card(idea, card['title'], tracks, card, played))
    return ready


def choose_rotation_rows(library, taste, *, now, prior_rows=(), visible_rows=(),
                         placement_limit=PLACEMENT_LIMIT):
    prior = next((row for row in reversed(prior_rows) if row.kind == 'made_for_you'), None)
    by_id = {card['id']: card for card in library}
    previous_ids = [card['id'] for card in prior.items] if prior is not None else []
    changed_at = float(prior.meta.get('rotation_changed_at') or now) if prior is not None else now
    recent_mix_ids = list(prior.meta.get('rotation_recent_mix_ids') or []) if prior is not None else []
    recent_order = {identity: index + 1 for index, identity in enumerate(recent_mix_ids)}
    exposure = taste.source_profile.get('recommendation_exposure_at') or {}
    placements = _placements(visible_rows)
    selected = []
    alternatives = sorted(library, key=lambda card: (
        card['id'] in recent_order, float(exposure.get(card['id'].casefold()) or 0),
        recent_order.get(card['id'], 0), card.get('mix_origin') != 'listening_anchor',
    ))

    def add(card):
        if len(selected) >= len(ADAPTIVE_HOME_ROW_KINDS):
            return False
        if any(card['id'] == existing['id'] for existing in selected):
            return False
        tracks = card['tracks']
        if any(placements[key] >= placement_limit for track in tracks[:_OPENING_TRACKS]
               for key in recommendation_track_identities(track)):
            opening, deferred = [], []
            for track in tracks:
                saturated = any(placements[key] >= placement_limit for key in recommendation_track_identities(track))
                (deferred if saturated else opening).append(track)
            if len(opening) < _OPENING_TRACKS:
                return False
            tracks = [*opening[:_OPENING_TRACKS], *deferred, *opening[_OPENING_TRACKS:]]
            card = {**card, 'tracks': tracks, 'mix_selection_version': _selection_version(tracks)}
        if any(_same_tracks(card['tracks'], existing['tracks'], opening_only=True) for existing in selected):
            return False
        selected.append(card)
        placements.update({key for track in tracks[:_OPENING_TRACKS]
                           for key in recommendation_track_identities(track)})
        return True

    swap_due = now - changed_at >= ROTATION_INTERVAL_SECONDS
    swap_id = previous_ids[0] if swap_due and previous_ids else None
    for card_id in previous_ids:
        if card_id == swap_id:
            continue
        if card_id in by_id:
            add(by_id[card_id])
    if swap_id in by_id:
        if not any(add(card) for card in alternatives if card['id'] not in previous_ids):
            if add(by_id[swap_id]):
                selected.insert(0, selected.pop())
    for card in alternatives:
        if len(selected) >= len(ADAPTIVE_HOME_ROW_KINDS):
            break
        add(card)
    selected_ids = [card['id'] for card in selected]
    if swap_id and swap_id not in selected_ids:
        recent_mix_ids = [key for key in recent_mix_ids if key != swap_id] + [swap_id]
    if previous_ids != selected_ids:
        changed_at = now
    return [
        DiscoveryRow(card['id'], card['title'], kind, 'mix', [card], row_style='mix_cards',
                     meta={'rotation_changed_at': changed_at,
                           'rotation_recent_mix_ids': recent_mix_ids[-LIBRARY_CAPACITY:],
                           'page_size': 1, 'prepared_count': 1},
                     next_offset=1)
        for card, kind in zip(selected, ADAPTIVE_HOME_ROW_KINDS)
    ]
