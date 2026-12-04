"""Discover musical concepts from evidence and fulfil them from saved supply."""
from collections import defaultdict
from dataclasses import dataclass, replace
import hashlib
import os
import re

from .candidates import artist_name, music_genre_label, track_id
from .config import ADAPTIVE_HOME_ROW_KINDS
from .home_collections import has_home_playback_proof
from .inventory import canonical_item_identity
from .ranking import _candidate_is_admitted
from .schema import DiscoveryCandidate
from .track_tags import listening_recordings, recording_tags
from ..domain.catalog import normalize_artist_name
from ..recommend.feature_store import recording_genre_family


_POOLS = {'discovery_universe', 'genre_mood', 'artist_graph', 'similarity',
          'profile_spine', 'history', 'collaborative', 'trending'}
_INTENTS = {
    'lo-fi': ('lo-fi', 'lofi', 'lo fi', 'lofi hip hop', 'lo-fi hip hop'),
    'study music': ('study', 'study music', 'focus', 'background music'),
    'workout music': ('workout', 'workout music', 'gym', 'training', 'fitness'),
}
_TAG_ALIASES = {tag: intent for intent, tags in _INTENTS.items() for tag in tags}
_DISPLAY = {'rnb': 'R&B', 'r&b': 'R&B', 'hip_hop': 'Hip-Hop', 'lo-fi': 'Lo-fi', 'trip hop': 'Trip-Hop',
            'trip-hop': 'Trip-Hop', 'study music': 'Quiet Focus',
            'vgm': 'Game Scores', 'video game soundtrack': 'Game Scores', 'k-pop': 'K-pop'}
_NORMAL_TAGS = {'trip-hop': 'trip hop', 'r&b': 'rnb', 'video game music': 'vgm',
                'video game soundtrack': 'vgm', 'kpop': 'k-pop', 'k pop': 'k-pop', 'korean pop': 'k-pop'}
_SUBGENRES = {'trip hop', 'shoegaze', 'dream pop', 'post rock', 'synthwave', 'retrowave', 'vaporwave', 'k-pop'}
_POOL_FAMILIES = {'vgm': 'soundtrack', 'synthwave': 'electronic', 'retrowave': 'electronic', 'k-pop': 'pop'}
_EVIDENCE_MIN = 3
_UNKNOWN_MAX_AGE = 2 * 86400
_MIN_TRACKS = 12


def enabled():
    return os.environ.get('NEATIE_HOME_HYPOTHESES', '').casefold() in {'1', 'true'}


@dataclass(frozen=True)
class ListeningHypothesis:
    tag: str
    era: int | None
    intent: str
    anchor_recordings: frozenset[str]
    anchor_artists: frozenset[str]
    recent_count: int
    repeat_count: int
    listening_days: int
    market_count: int = 0
    origin: str = 'profile'

    @property
    def id(self):
        key = f'{self.tag}|{self.era or 0}|{self.intent}'
        return hashlib.sha256(key.encode()).hexdigest()[:16]

    @property
    def name(self):
        label = _DISPLAY.get(self.tag, self.tag.title())
        return f'{self.era}s {label}' if self.era else label

    @property
    def priority(self):
        # Corroboration outweighs one burst of activity. A repeated signal
        # across multiple new recordings then moves a distinct concept up.
        return (self.intent != 'contextual', self.recent_count + self.repeat_count,
                len(self.anchor_artists), self.era is not None,
                self.tag != recording_genre_family(self.tag), len(self.anchor_recordings))

    def evidence(self):
        return {'recordings': len(self.anchor_recordings), 'artists': len(self.anchor_artists),
                'recent': self.recent_count, 'repeated': self.repeat_count,
                'listening_days': self.listening_days, 'charted': self.market_count}


def _era(item):
    year = str(item.get('release_year') or item.get('release_date') or '')[:4]
    return int(year) // 10 * 10 if re.fullmatch(r'(19|20)\d{2}', year) else None


def _descriptors(item):
    activity, music = set(), {}
    weights = {str(row.get('name') or '').strip().casefold(): row['weight']
               for row in item.get('lastfm_track_tags') or []
               if isinstance(row, dict) and isinstance(row.get('weight'), (int, float))}
    for value in recording_tags(item):
        tag = _TAG_ALIASES.get(value) or music_genre_label(value)
        if not tag or len(tag) > 48:
            continue
        tag = _NORMAL_TAGS.get(tag, tag)
        if tag in _INTENTS:
            activity.add(tag)
        elif tag == 'vgm' or tag in _SUBGENRES or recording_genre_family(tag):
            music[tag] = max(music.get(tag, 0), weights.get(value, 0))
    strongest = max(music.values(), default=0)
    return activity | {tag for tag, weight in music.items() if weight >= .60 * strongest}


def _inventory(pools, now):
    indexed = {}
    for pool, candidates in pools.items():
        if pool not in _POOLS and not pool.startswith('lane_'):
            continue
        for candidate in candidates:
            if candidate.item_type != 'track':
                continue
            key = canonical_item_identity(candidate.item)
            if not key:
                continue
            old = indexed.get(key)
            if old is None or (
                has_home_playback_proof(candidate, now), len(recording_tags(candidate.item)), candidate.score
            ) > (has_home_playback_proof(old, now), len(recording_tags(old.item)), old.score):
                indexed[key] = candidate
    return indexed


def _signals(taste, inventory):
    aliases = {track_id(candidate.item): candidate
               for candidate in inventory.values() if track_id(candidate.item)}
    signals = {}
    for track, recent, repeated in listening_recordings(taste):
        candidate = inventory.get(canonical_item_identity(track)) or aliases.get(track_id(track))
        stored = candidate.item if candidate is not None else track
        key = canonical_item_identity(stored)
        if not key:
            continue
        item, was_recent, was_repeated = signals.get(key, (stored, False, False))
        if _liked(track) and not _liked(item):
            item = {**item, 'is_favorite': True}
        stamp = track.get('last_played_at')
        prior_stamp = item.get('last_played_at')
        if (isinstance(stamp, (int, float))
                and (not isinstance(prior_stamp, (int, float)) or stamp > prior_stamp)):
            item = {**item, 'last_played_at': stamp}
        signals[key] = (item, was_recent or recent, was_repeated or repeated)
    return signals


def _liked(item):
    return any(item.get(key) is True for key in ('is_favorite', 'favorite', 'liked'))


def _entry(concept, stage, decision, reason, **metadata):
    return dict(concept=concept.name, concept_id=concept.id, stage=stage,
                decision=decision, reason=reason, evidence=concept.evidence(),
                origin=concept.origin, **metadata)


def _ideas(pools, signals, now):
    observed = defaultdict(dict)
    for key, (item, recent, repeated) in signals.items():
        era = _era(item)
        for tag in _descriptors(item):
            observed[(tag, None, 'discovery')][key] = (item, recent, repeated)
            if era:
                observed[(tag, era, 'discovery')][key] = (item, recent, repeated)
    for candidate in pools.get('trending', []):
        item = candidate.item
        stamp = item.get('recommendation_chart_observed_at')
        gain = item.get('recommendation_chart_rank_gain')
        if not isinstance(stamp, (int, float)) or not 0 <= now-stamp <= _UNKNOWN_MAX_AGE:
            continue
        if not isinstance(gain, (int, float)) or gain < 5:
            continue
        key = canonical_item_identity(item)
        if not key:
            continue
        for tag in _descriptors(item):
            observed[(tag, None, 'contextual')][key] = (item, False, False)
    proposals = []
    for (tag, era, intent), tracks in observed.items():
        artists = frozenset(normalize_artist_name(artist_name(item))
                            for item, _, _ in tracks.values()) - {''}
        days = {int(stamp // 86400) for item, _, _ in tracks.values()
                for stamp in [item.get('last_played_at')]
                if isinstance(stamp, (int, float)) and 0 < stamp <= now}
        proposals.append(ListeningHypothesis(
            tag, era, intent, frozenset(tracks), artists,
            sum(recent for _, recent, _ in tracks.values()),
            sum(repeated for _, _, repeated in tracks.values()),
            len(days),
            len(tracks) if intent == 'contextual' else 0,
            origin='chart' if intent == 'contextual' else 'profile',
        ))
    kept, decisions = [], []
    for idea in sorted(proposals, key=lambda h: (h.priority, h.id), reverse=True):
        if (len(idea.anchor_recordings) < _EVIDENCE_MIN or len(idea.anchor_artists) < 2
                or not (idea.repeat_count >= 2 or idea.listening_days >= 2
                        or idea.market_count >= 3)):
            if idea.origin == 'profile':
                tracks = observed[(idea.tag, idea.era, idea.intent)]
                liked = sum(_liked(item) for item, _, _ in tracks.values())
                # Give a small but deliberate musical interest its own mix.
                # One isolated play still earns only an exploration idea.
                if (idea.era is None and idea.tag not in _INTENTS
                        and ((len(tracks) >= 2 and (liked or idea.repeat_count))
                             or (idea.repeat_count and (liked or idea.recent_count)))):
                    anchored = replace(idea, origin='listening_anchor')
                    kept.append(anchored)
                    decisions.append(_entry(anchored, 'evidence', 'qualified', 'strong_small_interest'))
                    continue
                exploration = replace(idea, origin='exploration')
                kept.append(exploration)
                decisions.append(_entry(exploration, 'evidence', 'exploration', 'limited_listening_evidence'))
                continue
            decisions.append(_entry(idea, 'evidence', 'rejected', 'insufficient_distinct_evidence'))
            continue
        kept.append(idea)
    return kept, decisions


def _tagged_supply(inventory):
    tagged = defaultdict(dict)
    for key, candidate in inventory.items():
        era = _era(candidate.item)
        tags = _descriptors(candidate.item)
        families = {_POOL_FAMILIES.get(tag) or recording_genre_family(tag)
                    for tag in tags - _INTENTS.keys()} - {''}
        for tag in tags | families:
            tagged[tag, None][key] = candidate
            if era:
                tagged[tag, era][key] = candidate
    return tagged


def _matching(idea, topical, taste, now, admission_cache):
    proven = {key: candidate for key, candidate in topical.items()
              if has_home_playback_proof(candidate, now)}
    admitted = {}
    admitted_by_theme = 0
    for key, candidate in proven.items():
        cache_key = idea.intent, key
        if cache_key not in admission_cache:
            probe = replace(candidate, item=dict(candidate.item))
            allowed = _candidate_is_admitted(
                probe, taste, row_kind='adaptive_discovery',
                verified_recording_theme=idea.intent in {'discovery', 'artist', 'decade'},
            )
            admission_cache[cache_key] = allowed, probe.item.get('compatibility_reason')
        allowed, reason = admission_cache[cache_key]
        if allowed:
            admitted[key] = candidate
            admitted_by_theme += reason == 'verified_recording_theme'
    return admitted, {'theme_matches': len(topical), 'playback_verified': len(proven),
                      'admitted_matches': len(admitted),
                      'admitted_by_theme': admitted_by_theme}


def _prior_cards(rows):
    cards = defaultdict(list)
    concepts = {}
    for row in rows:
        if row.kind not in (*ADAPTIVE_HOME_ROW_KINDS, 'made_for_you') or row.item_type != 'mix':
            continue
        for card in row.items:
            concept_id = card.get('mix_concept_id')
            tag = card.get('mix_theme_tag')
            options = [(tag, card.get('mix_theme_era'))] if tag else _tagged_supply({
                canonical_item_identity(track): DiscoveryCandidate(track, 'retained_rotation')
                for track in card.get('tracks') or ()
            })
            for tag, era in sorted(options, key=lambda group: (group[0], group[1] or 0)):
                idea = ListeningHypothesis(
                    tag, era, card.get('mix_intent', 'discovery'), frozenset(), frozenset(),
                    0, 0, 0, origin=card.get('mix_origin', 'profile' if concept_id else 'pool'),
                )
                if (idea.id == concept_id if concept_id else idea.name == card.get('mix_theme')):
                    concepts.setdefault(idea.id, idea)
                    cards[idea.id].append(card)
                    break
    return concepts, cards
