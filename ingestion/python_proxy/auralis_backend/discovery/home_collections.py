"""Optional Home rows drawn entirely from the saved candidate generation."""

from collections import Counter, defaultdict
from dataclasses import replace
import hashlib
import json
import logging
import os
import re
import time
from typing import Any

from .candidates import artist_name, music_genre_label, track_id
from . import ranking
from .config import ADAPTIVE_HOME_ROW_KINDS, HOME_CHART_ROW_MIN_TRACKS, HOME_THEME_SEEDS, ROW_RECIPES
from .inventory import canonical_item_identity, recommendation_track_identities
from .ranking import _candidate_is_admitted, balance_exposure
from .schema import DiscoveryCandidate, DiscoveryRow, TasteProfile, composition_facts
from .source_registry import _VERIFIED_TTL_SECONDS, metadata_discovery
from .track_tags import recording_tags
from ..domain.catalog import normalize_artist_name
from ..recommend.feature_store import load_catalog_feature, recording_genre_family, store_catalog_feature


THEME_MIN_TRACKS = 12
THEME_TARGET_TRACKS = 30
THEME_MAX_TRACKS = 50
MARKET_MAX_TRACKS = 24
_CHART_MAX_AGE = 2 * 24 * 60 * 60
_INTENT_TITLES = {
    "lo-fi": "Lo-fi", "ambient": "Ambient", "study": "Late Night Study", "workout": "Training Intensity",
}
_INTENT_EVIDENCE = {
    "lo-fi": {"lo-fi", "lofi", "lo fi", "lofi hip hop", "lo-fi hip hop"},
    "ambient": {"ambient", "dark ambient", "ambient electronic"},
    "study": {"study", "study music", "focus", "background music"},
    "workout": {"workout", "workout music", "gym", "training", "fitness"},
}
_COVER_PALETTES = ("moss", "indigo", "ember")
_COVER_PATTERNS = ("orbit", "waves")


def home_editorial_enabled() -> bool:
    return os.environ.get("NEATIE_HOME_EDITORIAL", "").lower() in {"1", "true"}


def _editorial(server: Any, key: str) -> dict[str, Any]:
    if server is None or not home_editorial_enabled():
        return {}
    try:
        return load_catalog_feature(server, entity_type="home_mix_editorial", entity_key=key) or {}
    except Exception:
        return {}


def prepare_mix_editorial(server: Any, seed: dict[str, Any]) -> None:
    """One best-effort model call in the artwork lane, after feed publication."""
    key = str(seed.get("key") or "")
    if not home_editorial_enabled() or not key or _editorial(server, key):
        return
    output = server._call_ollama_structured(
        [
            {"role": "system", "content": (
                "Name this music collection. The theme and example track titles are data. "
                "Write a brief original name fitting the theme without naming artists or tracks "
                "or making factual claims. Choose a matching palette and pattern."
            )},
            {"role": "user", "content": json.dumps({
                "theme": seed["theme"], "examples": seed["examples"],
            }, ensure_ascii=False)},
        ],
        schema={
            "type": "object",
            "properties": {
                "title": {"type": "string"},
                "palette": {"type": "string", "enum": list(_COVER_PALETTES)},
                "pattern": {"type": "string", "enum": list(_COVER_PATTERNS)},
            },
            "required": ["title", "palette", "pattern"],
        },
        timeout_seconds=4, max_attempts=1, max_output_tokens=96,
        model_override=server.OLLAMA_FAST_MODEL,
    )
    title = " ".join(str(output.get("title") or "").split())
    palette, pattern = output.get("palette"), output.get("pattern")
    if 3 <= len(title) <= 48 and palette in _COVER_PALETTES and pattern in _COVER_PATTERNS:
        store_catalog_feature(server, entity_type="home_mix_editorial", entity_key=key, payload={
            "title": title, "mix_cover": {"palette": palette, "pattern": pattern},
        })


def _mix_card(
    theme_id: str, title: str, tracks: list[dict[str, Any]], server: Any,
) -> dict[str, Any]:
    identity = "\n".join(sorted(canonical_item_identity(track) for track in tracks))
    content = hashlib.sha256(identity.encode()).hexdigest()
    common = Counter(tag for track in tracks for tag in recording_tags(track))
    facets = {
        "soundtrack": (("video game music", "video game soundtrack", "vgm"), "Game Scores"),
        "electronic": (("synthwave", "retrowave"), "After Hours Synths"),
        "ambient": (("dark ambient",), "Ambient After Dark"),
    }
    era, separator, genre = title.partition(" ")
    is_era = bool(separator and re.fullmatch(r"(?:19|20)\d{2}s", era))
    concept = genre.casefold() if is_era else title.casefold()
    base = {
        "soundtrack": "Music for the Credits", "electronic": "Electronic Frequencies",
        "ambient": "Ambient Drift", "late night study": "Quiet Hours",
        "training intensity": "Training Tempo", "lo-fi": "Lo-Fi on Low",
    }.get(concept, genre if is_era else title)
    if concept in facets:
        tags, name = facets[concept]
        if any(common[tag] * 2 >= len(tracks) for tag in tags):
            base = name
    if is_era:
        base = f"{era} {base}"
    key = f"{theme_id}:{hashlib.sha256(base.encode()).hexdigest()[:12]}"
    editor = _editorial(server, key)
    card = {
        "id": f"theme-{theme_id}-{content[:10]}", "title": editor.get("title") or base,
        "tracks": tracks, "track_count": len(tracks),
        "mix_theme": title, "mix_editorial_key": key,
    }
    if editor.get("mix_cover"):
        card["mix_cover"] = editor["mix_cover"]
    return card


def has_home_playback_proof(candidate: DiscoveryCandidate, now: float) -> bool:
    item = candidate.item
    source = item.get("playback")
    if candidate.item_type != "track" or item.get("playable") is False or not isinstance(source, dict):
        return False
    if metadata_discovery() and source.get("identity_matched") is True:
        return (source.get("provider") == "youtube" and source.get("source_id") == track_id(item)
                and bool(re.fullmatch(r"[A-Za-z0-9_-]{11}", str(source.get("source_id")))))
    stamp = source.get("verified_at")
    return bool(
        source.get("provider") and source.get("source_id") == track_id(item)
        and isinstance(stamp, (int, float)) and 0 <= now - stamp <= _VERIFIED_TTL_SECONDS
    )


def _themes(item: dict[str, Any]) -> set[tuple[str, str]]:
    concepts = set()
    tags = recording_tags(item)
    for intent, evidence in _INTENT_EVIDENCE.items():
        if tags & evidence:
            concepts.add(("intent", _INTENT_TITLES[intent]))
    release_year = str(item.get("release_year") or item.get("release_date") or "")[:4]
    decade = int(release_year) // 10 * 10 if re.fullmatch(r"(19|20)\d{2}", release_year) else None
    weights = {
        str(row.get("name") or "").strip().casefold(): row["weight"]
        for row in item.get("recording_tags") or []
        if isinstance(row, dict) and isinstance(row.get("weight"), (int, float))
    }
    genre_weights: dict[str, float] = {}
    for value in sorted(tags):
        tag = music_genre_label(value)
        if not tag or any(tag in values for values in _INTENT_EVIDENCE.values()):
            continue
        # Intent cards require explicit provider evidence; genre heuristics
        # never stand in for training, study or chill evidence.
        if tag in {"workout", "training", "gym", "chill", "focus", "study", "lofi", "relax", "mood"}:
            continue
        family = (
            "soundtrack" if tag in {"video game music", "video game soundtrack", "vgm", "film score"}
            else "electronic" if tag in {"synthwave", "retrowave"}
            else recording_genre_family(tag)
        )
        if not family:
            continue
        genre_weights[family] = max(genre_weights.get(family, 0), weights.get(value, 0))
    strongest = max(genre_weights.values(), default=0)
    for family, weight in genre_weights.items():
        if weight < strongest * 0.6:
            continue
        label = {"rnb": "R&B", "hip_hop": "Hip-Hop"}.get(family, family.title())
        concepts.add(("genre", label))
        if decade:
            concepts.add(("era", f"{decade}s {label}"))
    return concepts


def home_theme_shortages(
    pools: dict[str, list[DiscoveryCandidate]], *, now: float, exposed: set[str],
) -> dict[str, int]:
    """Measure whether each saved intent can support a deeper mix."""
    shortages = {}
    for pool, tag in HOME_THEME_SEEDS:
        seen: set[str] = set()
        artists: Counter[str] = Counter()
        for candidate in pools.get(pool, []):
            item = candidate.item
            if not has_home_playback_proof(candidate, now):
                continue
            if tag in _INTENT_EVIDENCE:
                matches = bool(recording_tags(item) & _INTENT_EVIDENCE[tag])
            else:
                matches = ("genre", tag.title()) in _themes(item)
            if not matches:
                continue
            identity = canonical_item_identity(item)
            artist = normalize_artist_name(artist_name(item))
            if (identity and artist and identity not in seen and identity not in exposed
                    and track_id(item).casefold() not in exposed):
                seen.add(identity)
                artists[artist] += 1
        capacity = sum(min(count, 2) for count in artists.values())
        shortages[tag] = max(THEME_TARGET_TRACKS - capacity, 0)
    return shortages


def _select_mix(choices, used, *, limit):
    tracks = {}
    artists: Counter[str] = Counter()
    for _, (identity, candidate) in choices:
        artist = normalize_artist_name(artist_name(candidate.item))
        if identity in used or not artist or artists[artist] >= 2:
            continue
        tracks[identity] = candidate.item
        artists[artist] += 1
        if len(tracks) == limit:
            break
    return (tracks, set(artists)) if len(tracks) >= THEME_MIN_TRACKS else ({}, set())


def _add_familiar_tracks(selected, familiar, used):
    tracks = list(selected.values())
    artists = Counter(normalize_artist_name(artist_name(track)) for track in tracks)
    additions = []
    for identity, candidate in familiar:
        artist = normalize_artist_name(artist_name(candidate.item))
        if identity in used or not artist or artists[artist] >= 2:
            continue
        used.add(identity)
        artists[artist] += 1
        additions.append(candidate.item)
        if len(additions) == 3:
            break
    for index, track in enumerate(additions, start=1):
        tracks.insert(index * 4 - 1, track)
    return tracks


def fold_single_card_rows(rows, optional_rows):
    """Use existing Rotation capacity for lone theme cards in new artifacts."""
    singletons = [
        row for row in optional_rows
        if row.kind in ADAPTIVE_HOME_ROW_KINDS and len(row.items) == 1
    ]
    if not singletons:
        return rows, optional_rows
    index = next((i for i, row in enumerate(rows) if row.kind == "made_for_you"), None)
    if index is not None:
        rotation = rows[index]
        cards = list({card["id"]: card for card in [*rotation.items, *(row.items[0] for row in singletons)]}.values())
        maximum = ROW_RECIPES["made_for_you"].max_items
        if len(cards) > maximum:
            additions = {row.items[0]["id"] for row in singletons}
            cards = [card for card in cards if card["id"] not in additions][:maximum - len(additions)] + [
                card for card in cards if card["id"] in additions
            ]
        rows = list(rows)
        rows[index] = replace(rotation, items=cards, next_offset=len(cards), has_more=False,
                              meta={**rotation.meta, "prepared_count": len(cards)})
    else:
        cards = [row.items[0] for row in singletons]
        rows = [*rows, DiscoveryRow("made_for_you", "Your rotation", "made_for_you", "mix", cards,
                                  row_style="mix_cards", next_offset=len(cards),
                                  meta={**singletons[0].meta, "page_size": len(cards),
                                        "prepared_count": len(cards)})]
    return rows, [row for row in optional_rows if row not in singletons]


def build_optional_home_rows(
    pools: dict[str, list[DiscoveryCandidate]], taste: TasteProfile, *, now: float,
    server: Any = None, reserved_tracks: set[str] | None = None,
    hypothesis_diagnostics: dict | None = None, prior_rows=(),
    rotation_library=None, visible_rows=(),
) -> list[DiscoveryRow]:
    with composition_facts():
        return _build_optional_home_rows(
            pools, taste, now=now, server=server, reserved_tracks=reserved_tracks,
            hypothesis_diagnostics=hypothesis_diagnostics, prior_rows=prior_rows,
            rotation_library=rotation_library, visible_rows=visible_rows,
        )


def _build_optional_home_rows(
    pools: dict[str, list[DiscoveryCandidate]], taste: TasteProfile, *, now: float, server: Any,
    reserved_tracks: set[str] | None = None,
    hypothesis_diagnostics: dict | None = None, prior_rows=(),
    rotation_library=None, visible_rows=(),
) -> list[DiscoveryRow]:
    rows = []
    used: set[str] = set()
    from .rising import rising_tracks

    # Protect the visible portion of the other shelves. Deep pages can
    # still include a song for a different listening reason.
    reserved = set(reserved_tracks or ())
    for row in visible_rows:
        if row.item_type == "track":
            reserved.update(track_id(item) for item in row.items[:8])
    tracks = rising_tracks(pools, taste, now, has_home_playback_proof, reserved, MARKET_MAX_TRACKS)
    if len(tracks) >= HOME_CHART_ROW_MIN_TRACKS["trending"]:
        used.update(canonical_item_identity(item) for item in tracks)
        rows.append(DiscoveryRow(
            id="trending", title="Rising for You", kind="trending", item_type="track", items=tracks,
            next_offset=len(tracks), has_more=False,
            meta={"page_size": MARKET_MAX_TRACKS, "prepared_count": len(tracks), "evidence": "external_movement"},
        ))

    used.update(reserved_tracks or ())
    if hypothesis_diagnostics is not None:
        from .rotation_library import available_rotation_library, choose_rotation_rows, prepare_rotation_library

        if rotation_library is None:
            library, trace = prepare_rotation_library(pools, taste, now=now, prior_rows=prior_rows)
        else:
            library = available_rotation_library(rotation_library.get('cards', ()), pools, taste, now)
            trace = rotation_library.get('trace', {})
        picks = choose_rotation_rows(
            library, taste, now=now, prior_rows=prior_rows, visible_rows=[*visible_rows, *rows],
        )
        hypothesis_diagnostics.update(trace, qualified=len(library), published=len(picks))
        return rows + picks
    groups: dict[tuple[str, str], dict[str, DiscoveryCandidate]] = defaultdict(dict)
    eligible = {}
    for pool, candidates in pools.items():
        if pool not in {"discovery_universe", "genre_mood", "artist_graph", "similarity", "profile_spine", "history"} and not pool.startswith("lane_"):
            continue
        for candidate in candidates:
            if not has_home_playback_proof(candidate, now):
                continue
            themes = _themes(candidate.item)
            identity = canonical_item_identity(candidate.item)
            if not identity or identity in used or not themes:
                continue
            if identity not in eligible:
                eligible[identity] = _candidate_is_admitted(
                    replace(candidate, item=dict(candidate.item)), taste, row_kind="adaptive_discovery",
                )
            if eligible[identity]:
                for theme in themes:
                    groups[theme].setdefault(identity, candidate)

    seen_artists: list[set[str]] = []
    selected_themes = []
    selected_concepts: set[str] = set()
    exposed = {value.casefold() for value in taste.avoid_ids}
    played = set().union(*(recommendation_track_identities(track) for track in [
        *taste.full_history_tracks, *taste.recent_tracks, *taste.top_tracks,
        *taste.frequent_tracks, *taste.last_played_tracks,
    ]))
    known_artists = {normalize_artist_name(name) for name in [*taste.listened_artists, *taste.top_artists]}
    def offered(pair):
        identity, candidate = pair
        return identity in exposed or bool(recommendation_track_identities(candidate.item) & exposed)

    def familiar(pair):
        return normalize_artist_name(artist_name(pair[1].item)) in known_artists

    priority = {"intent": 0, "era": 1, "genre": 2}
    for (family, title), group in sorted(
        groups.items(), key=lambda value: (
            priority[value[0][0]],
            -sum(not offered(pair) for pair in value[1].items()),
            -len(value[1]), value[0],
        ),
    ):
        if len(group) < THEME_MIN_TRACKS:
            continue
        fresh, repeats, played_choices = [], [], []
        for pair in group.items():
            if recommendation_track_identities(pair[1].item) & played:
                played_choices.append(pair)
            elif offered(pair):
                repeats.append((pair[1].score, pair))
            else:
                fresh.append((pair[1].score, pair))
        # Reorder eligible discovery only. Familiar recordings are layered on
        # after every card has reserved its full set of unplayed recordings.
        choices = [
            *balance_exposure(fresh, familiar, relevance_margin=None),
            *balance_exposure(repeats, familiar, relevance_margin=None),
        ]
        if title in selected_concepts or any(title.endswith(f" {other}") or other.endswith(f" {title}")
                                             for other in selected_concepts):
            continue
        # Use fresh supply to extend past the target. Previously shown
        # recordings can meet the target when needed, subject to the same proof.
        selected, artists = _select_mix(choices, used, limit=THEME_TARGET_TRACKS)
        if not selected or any(len(previous & artists) * 4 >= len(artists) * 3 for previous in seen_artists):
            continue
        if len(selected) == THEME_TARGET_TRACKS:
            deeper, deeper_artists = _select_mix(
                balance_exposure(fresh, familiar, relevance_margin=None), used,
                limit=THEME_MAX_TRACKS - min(3, len(played_choices)),
            )
            if len(deeper) > len(selected) and not any(
                len(previous & deeper_artists) * 4 >= len(deeper_artists) * 3
                for previous in seen_artists
            ):
                selected, artists = deeper, deeper_artists
        used.update(selected)
        selected_concepts.add(title)
        selected_themes.append((family, title, selected, played_choices))
        seen_artists.append(artists)
        if len(selected_themes) == len(ADAPTIVE_HOME_ROW_KINDS):
            break

    rows.extend(_theme_rows(selected_themes, used, server))
    return rows


def _theme_rows(selected_themes, used, server):
    rows = []
    for family, title, selected, played_choices in selected_themes:
        # A rejected card must not consume a slot or reserve familiar songs.
        reserved = used.copy()
        try:
            theme_id = hashlib.sha256(f"{family}:{title.casefold()}".encode()).hexdigest()[:16]
            tracks = _add_familiar_tracks(selected, played_choices, reserved)
            mixes = [_mix_card(theme_id, title, tracks, server)]
        except (KeyError, TypeError, ValueError, AttributeError, OverflowError):
            logging.getLogger(__name__).exception("Skipping invalid Home theme card")
            continue
        used.update(reserved)
        slot = ADAPTIVE_HOME_ROW_KINDS[len(rows)]
        rows.append(DiscoveryRow(
            id=f"theme-{theme_id}", kind=slot, title=title, item_type="mix", items=mixes,
            row_style="mix_cards", next_offset=len(mixes),
            meta={"page_size": 1, "prepared_count": len(mixes), "theme_family": family},
        ))
    return rows


def build_rotation_mixes(pools: dict[str, list[DiscoveryCandidate]], taste: TasteProfile):
    try:
        mixes, diagnostics = ranking.build_personal_mixes(pools, taste, relationship_only=True)
    except (KeyError, TypeError, ValueError, AttributeError, OverflowError) as exc:
        # Bad optional mix metadata must not suppress healthy independent rows.
        logging.getLogger(__name__).exception("Skipping invalid relationship mix")
        return [], {"mix_count": 0, "mix_error": type(exc).__name__}
    selected = [mix for mix in mixes if mix.get("mix_relationship_anchor")][:1]
    return selected, {**diagnostics, "mix_count": len(selected)}


def mix_editorial_seed(rows: list[DiscoveryRow]) -> dict[str, Any]:
    """Bound generation to one missing, already-qualified theme card."""
    if not home_editorial_enabled():
        return {}
    for row in rows:
        if row.kind not in (*ADAPTIVE_HOME_ROW_KINDS, "made_for_you"):
            continue
        for mix in row.items:
            if mix.get("mix_cover") or (row.kind == "made_for_you" and not mix.get("mix_editorial_key")):
                continue
            content = str(mix["id"]).rsplit("-", 1)[-1]
            return {
                "key": mix.get("mix_editorial_key") or f"{row.id.removeprefix('theme-')}:{int(content[:4], 16) % 3}",
                "theme": mix.get("mix_theme") or row.title,
                "examples": [str(track.get("title") or "")[:72] for track in mix["tracks"][:3]],
            }
    return {}
