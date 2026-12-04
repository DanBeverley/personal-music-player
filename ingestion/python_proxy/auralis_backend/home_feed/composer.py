from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any, Iterable, Mapping, Sequence
import hashlib
import json
import time
import uuid

from ..discovery.artifact import (
    artifact_to_dict,
    build_diagnostics,
    evaluate_quality,
    _artifact_from_dict,
)
from ..discovery.config import (
    ADAPTIVE_HOME_ROW_KINDS,
    ENGINE_MODEL_VERSION,
    FEED_PROMOTION_CONTRACT_VERSION,
    ROW_ORDER,
    ROW_RECIPES,
    home_discovery_trial_enabled,
)
from ..discovery.inventory import (
    CandidateInventory,
    candidate_inventory_from_payload,
    canonical_item_identity,
    recommendation_track_identities,
)
from ..discovery.home_collections import build_optional_home_rows, fold_single_card_rows, mix_editorial_seed
from ..discovery.home_mix_artwork import next_mix_cover_seed
from ..discovery.home_hypotheses import enabled as hypotheses_enabled
from ..discovery.radio_inventory import (
    ArtistRadioInventory,
)
from ..discovery.ranking import admitted_artist_candidates, build_rows_from_pools, _album_identity_keys
from ..discovery.schema import DiscoveryArtifact, DiscoveryRow
from ..search.intelligence import load_catalog_artist_records, normalize_artist_name
from ..storage.artist_artwork import attach_persisted_artist_artwork
from .listening_mix import listening_mix_ready, prepare_listening_mix
from .contracts import (
    ACTIVE_ARTIFACT_TTL_SECONDS,
    HOME_DISCOVERY_EXPOSURE_COOLDOWN_SECONDS,
    HOME_ROW_CONTRACT_BY_KIND,
    QUEUE_TARGET_DEPTH,
    FeedArtifactRecord,
    artist_identity_aliases,
    evaluate_feed_contract,
)
from .bundles import with_feed_bundle_manifest
from .repositories import (
    HomeRepositorySet,
    HomeRepositoryConflict,
    ImmutableRecordConflict,
    QueueFull,
    StaleRevision,
)


_OPTIONAL_ROW_KINDS = {
    "recommended_albums",
}

_MUTABLE_SUCCESSOR_ROWS = {
    "todays_pick",
    "featured_new_albums",
    "made_for_you",
    "because_you_played",
    "recommended_albums",
    "recommended_artists",
    "quiet_picks",
}


def _earned_row_kinds(taste: Any, rows: Sequence[Any] | None = None) -> set[str]:
    """Return earned rows the row builder is actually eligible to emit.

    History rows have explicit minimum-history gates in ``build_rows_from_pools``.
    Treating any non-empty history as earned makes a 1-7 track history require
    an 8-track row that the builder deliberately omits. Other rows are gated by
    anchor existence and remain required when any anchor exists; their output
    quality is still enforced by the feed contract.
    """

    earned: set[str] = set()
    row_counts = {
        str(getattr(row, "kind", "")): len(getattr(row, "items", []) or [])
        for row in rows or []
    }
    for kind, evidence in (
        ("last_played", getattr(taste, "last_played_tracks", [])),
        ("frequently_listened", getattr(taste, "frequent_tracks", [])),
    ):
        minimum = HOME_ROW_CONTRACT_BY_KIND[kind].min_items
        eligible_count = row_counts.get(kind, 0) if rows is not None else len(evidence or [])
        if eligible_count >= minimum:
            earned.add(kind)
    if (
        getattr(taste, "full_history_tracks", [])
        or getattr(taste, "recent_tracks", [])
        or getattr(taste, "anchor_tracks", [])
    ):
        earned.add("because_you_played")
    return earned


def _stable_artist_ids(value: Mapping[str, Any]) -> set[tuple[str, str]]:
    identities: set[tuple[str, str]] = set()
    canonical = str(value.get("canonical_artist_id") or "").strip()
    if canonical.casefold().startswith("musicbrainz:artist:"):
        identities.add(("musicbrainz", canonical.removeprefix("musicbrainz:artist:").casefold()))
    elif canonical.casefold().startswith("provider:artist:"):
        identities.add(("provider", canonical.removeprefix("provider:artist:")))
    for key in ("musicbrainz_artist_id", "artist_mbid", "mb_artist_id"):
        raw = str(value.get(key) or "").strip().casefold().removeprefix("musicbrainz:artist:")
        if raw:
            identities.add(("musicbrainz", raw))
    for key in ("provider_artist_id", "artist_id", "artistId", "browseId"):
        raw = str(value.get(key) or "").strip()
        if raw.casefold().startswith("provider:artist:"):
            raw = raw.removeprefix("provider:artist:")
        if raw:
            identities.add(("provider", raw))
    raw_id = str(value.get("id") or "").strip()
    if raw_id.casefold().startswith("musicbrainz:artist:"):
        identities.add(("musicbrainz", raw_id.removeprefix("musicbrainz:artist:").casefold()))
    elif raw_id.casefold().startswith("provider:artist:"):
        identities.add(("provider", raw_id.removeprefix("provider:artist:")))
    elif raw_id and not raw_id.casefold().startswith(("artist-name:", "mix:")):
        identities.add(("provider", raw_id))
    return identities


def candidate_artist_artwork_repairs(
    candidate: CandidateInventory,
    server: Any,
    *,
    limit: int = 8,
    taste: Any = None,
) -> list[dict[str, Any]]:
    """Return bounded artist-only candidates without verified persisted art."""
    artists: list[dict[str, Any]] = []
    seen: set[tuple[tuple[str, str], ...]] = set()
    pools = ({"admitted": list(admitted_artist_candidates(candidate.pools, taste))}
             if taste is not None else candidate.pools)
    for pool in (pools or {}).values():
        for entry in pool or []:
            if getattr(entry, "item_type", "track") != "artist":
                continue
            item = dict(getattr(entry, "item", {}) or {})
            name = str(item.get("name") or item.get("artist") or "").strip()
            stable_ids = _stable_artist_ids(item)
            if str(item.get("id") or "") == normalize_artist_name(name) and not any(
                item.get(field) for field in ("provider_artist_id", "musicbrainz_artist_id", "canonical_artist_id", "artist_id")
            ):
                stable_ids = set()
            if not name or not stable_ids:
                continue
            identity = tuple(sorted(stable_ids))
            if identity in seen:
                continue
            seen.add(identity)
            if not item.get("provider_artist_id"):
                provider_id = next((value for kind, value in stable_ids if kind == "provider"), "")
                if provider_id:
                    item["provider_artist_id"] = provider_id
            item["name"] = name
            artists.append(item)
            if len(artists) >= max(0, limit) * 3:
                break
        if len(artists) >= max(0, limit) * 3:
            break
    if not artists or limit <= 0:
        return []

    persisted = load_catalog_artist_records(
        server,
        artist_names=[str(item.get("name") or "") for item in artists],
    )
    repairs: list[dict[str, Any]] = []
    for item in artists:
        name_key = normalize_artist_name(item.get("name"))
        record = persisted.get(name_key) or {}
        item_ids = _stable_artist_ids(item)
        record_ids = _stable_artist_ids(record)
        matching_record = record if item_ids & record_ids else {}
        verified_candidate = attach_persisted_artist_artwork(server, dict(item))
        verified_record = attach_persisted_artist_artwork(server, dict(matching_record))
        if str(verified_candidate.get("thumbnail") or "").startswith("/artist_artwork/"):
            continue
        if str(verified_record.get("thumbnail") or "").startswith("/artist_artwork/"):
            continue
        repairs.append(item)
        if len(repairs) >= limit:
            break
    return repairs


def _attach_inventory_portraits(
    rows: Sequence[DiscoveryRow],
    radio: ArtistRadioInventory | None,
    server: Any = None,
) -> None:
    """Reuse artist-owned portraits from persisted radio supply; never fetch."""
    portraits: dict[tuple[str, str], set[str]] = {}
    for card in (radio.reservoir_cards or radio.cards) if radio is not None else []:
        thumbnail = str(card.get('thumbnail') or '')
        owner = str(card.get('artwork_owner_identity') or '')
        if (card.get('radio_mode') != 'artist_inventory'
                or not thumbnail.startswith('/artist_artwork/')
                or not owner or owner != card.get('seed_artist_identity')):
            continue
        for identity in _stable_artist_ids({"id": owner}):
            portraits.setdefault(identity, set()).add(thumbnail)
    artist_items = [
        item for row in rows if row.item_type == "artist"
        for item in row.items
    ]
    persisted = load_catalog_artist_records(
        server,
        artist_names=[str(item.get("name") or item.get("artist") or "") for item in artist_items],
    ) if server is not None else {}
    for row in rows:
        if row.item_type != 'artist':
            continue
        for item in row.items:
            item_ids = _stable_artist_ids(item)
            if server is not None and item_ids:
                name_key = normalize_artist_name(item.get("name") or item.get("artist"))
                record = persisted.get(name_key) or {}
                if item_ids & _stable_artist_ids(record):
                    verified = attach_persisted_artist_artwork(server, dict(record))
                    thumbnail = str(verified.get("thumbnail") or "")
                    if thumbnail.startswith("/artist_artwork/"):
                        item.update({key: value for key, value in verified.items()
                                     if key.startswith("artwork_") or key in
                                     {"thumbnail", "canonical_artist_id", "musicbrainz_artist_id"}})
                        continue
            if str(item.get('thumbnail') or '').startswith('/artist_artwork/'):
                continue
            matches = set().union(*(portraits.get(identity, set()) for identity in item_ids)) if item_ids else set()
            if len(matches) == 1:
                item['thumbnail'] = next(iter(matches))
                item['artwork_cache_status'] = 'cached'


def qualify_home_artist_rows(rows: Sequence[DiscoveryRow]) -> list[DiscoveryRow]:
    visible = []
    for row in rows:
        if row.kind == "popular":
            continue
        if row.kind == "recommended_artists":
            recipe = ROW_RECIPES[row.kind]
            items = [
                item for item in row.items
                if item.get("home_artist_relevance_verified") is True
                and item.get("artwork_cache_status") == "cached"
                and str(item.get("thumbnail") or "").startswith("/artist_artwork/")
            ][:recipe.max_items]
            if not items:
                continue
            preview = min(recipe.page_size, len(items))
            row = replace(row, items=items, next_offset=preview, has_more=len(items) > preview,
                          meta={**row.meta, "page_size": recipe.page_size, "prepared_count": len(items)})
        visible.append(row)
    return visible


def restore_home_artist_reserve(artifact: DiscoveryArtifact) -> None:
    """Restore admitted credits before delivery applies exclusions and portraits."""
    reserve = artifact.diagnostics.pop("_home_artist_portrait_reserve", [])
    if not reserve:
        return
    for index, row in enumerate(artifact.rows):
        if row.kind == "recommended_artists":
            saved_ids = {item.get("id") for item in row.items}
            artifact.rows[index] = replace(
                row, items=[*row.items, *(item for item in reserve
                                          if item.get("id") not in saved_ids)],
            )
            return
    recipe = ROW_RECIPES["recommended_artists"]
    order = list(HOME_ROW_CONTRACT_BY_KIND)
    index = order.index(recipe.kind)
    position = next((i for i, row in enumerate(artifact.rows)
                     if row.kind in order and order.index(row.kind) > index), len(artifact.rows))
    artifact.rows.insert(position, DiscoveryRow(
        id=recipe.kind, title=recipe.title, kind=recipe.kind,
        item_type="artist", items=reserve,
    ))


@dataclass(frozen=True)
class ComposeOutcome:
    stored: bool = False
    initialized_active: bool = False
    artifact_id: str = ""
    candidate_snapshot_id: str = ""
    radio_snapshot_id: str = ""
    failed_contracts: tuple[str, ...] = ()
    reason: str = ""
    editorial_seed: dict[str, Any] | None = None
    hypothesis_trace: dict[str, Any] | None = None


def artifact_from_record(record: FeedArtifactRecord | None) -> DiscoveryArtifact | None:
    if record is None:
        return None
    artifact = _artifact_from_dict(dict(record.payload or {}))
    if artifact is not None:
        artifact.rows = [row for row in artifact.rows if row.kind != 'popular_radio']
    return artifact


def artifact_exposure_entries(
    artifact: DiscoveryArtifact,
    *,
    visible_only: bool = False,
    row_offset: int = 0,
    row_limit: int | None = None,
) -> set[tuple[str, str, str]]:
    entries: set[tuple[str, str, str]] = set()
    rows = list(artifact.rows or [])[max(int(row_offset or 0), 0):]
    if row_limit is not None:
        rows = rows[:max(int(row_limit or 0), 0)]
    for row in rows:
        items = list(row.items or [])
        if visible_only:
            recipe = ROW_RECIPES.get(row.kind)
            items = items[: max(int(getattr(recipe, "page_size", 0) or 8), 1)]
        for item in items:
            if not isinstance(item, Mapping):
                continue
            item_kind = str(row.item_type or "track").strip() or "track"
            raw_id = str(item.get("id") or item.get("videoId") or "").strip()
            canonical = canonical_item_identity(dict(item), item_type=item_kind)
            if item_kind == 'track':
                entries.update((row.kind, 'track', key)
                               for key in recommendation_track_identities(dict(item)))
            for identity in (raw_id, canonical):
                if identity:
                    entries.add((row.kind, item_kind, identity.casefold()))
            if item_kind == "album":
                artist = " ".join(str(item.get("artist") or "").strip().casefold().split())
                title = " ".join(
                    str(item.get("title") or item.get("album") or "")
                    .strip().casefold().split()
                )
                release_group = str(
                    item.get("musicbrainz_release_group_id")
                    or item.get("release_group_mbid")
                    or ""
                ).strip().casefold()
                if title:
                    entries.add((row.kind, item_kind, f"{title}|{artist}"))
                if release_group:
                    entries.add((row.kind, item_kind, f"release-group:{release_group}"))
                # Album identity alone allowed a successor to replace every
                # album while retaining the exact same artist shelf.  Keep a
                # separate artist exposure so Featured Albums can rank unseen
                # artists first and use familiar artists only as backfill.
                if artist:
                    entries.add((row.kind, "artist", f"artist:{artist}"))
            if item_kind == "artist":
                name = " ".join(
                    str(item.get("name") or item.get("artist") or "")
                    .strip().casefold().split()
                )
                if name:
                    entries.add((row.kind, item_kind, name))
            if row.kind == "popular_radio":
                artist_name = " ".join(
                    str(item.get("artist_name") or "")
                    .strip()
                    .casefold()
                    .split()
                )
                if artist_name:
                    entries.add((row.kind, "artist", f"artist:{artist_name}"))
                for artist_identity in (
                    item.get("seed_artist_identity"),
                    item.get("seed_artist_key"),
                    *(item.get("seed_artist_identities") or []),
                ):
                    normalized_artist = " ".join(
                        str(artist_identity or "").strip().casefold().split()
                    )
                    if normalized_artist:
                        entries.add((row.kind, "artist", normalized_artist))
            if item_kind == "mix" and item.get("mix_library_version"):
                continue
            for nested in list(item.get("tracks") or item.get("items") or [])[:24]:
                if not isinstance(nested, Mapping):
                    continue
                nested_id = str(
                    nested.get("id") or nested.get("videoId") or ""
                ).strip()
                nested_canonical = canonical_item_identity(
                    dict(nested), item_type="track"
                )
                entries.update((row.kind, 'track', key)
                               for key in recommendation_track_identities(dict(nested)))
                for identity in (nested_id, nested_canonical):
                    if identity:
                        entries.add((row.kind, "track", identity.casefold()))
    return entries


def _visible_track_ids(artifacts: Iterable[DiscoveryArtifact]) -> list[str]:
    output: list[str] = []
    seen: set[str] = set()
    for artifact in artifacts:
        for _row_kind, _item_kind, identity in artifact_exposure_entries(
            artifact,
            visible_only=True,
        ):
            if identity and identity not in seen:
                seen.add(identity)
                output.append(identity)
    return output


def current_feed_artifacts(repositories: HomeRepositorySet, state) -> list[DiscoveryArtifact]:
    if state is None:
        return []
    ids = [state.active_artifact_id, *state.ready_artifact_ids]
    return [
        artifact for artifact_id in ids if artifact_id
        if (artifact := artifact_from_record(repositories.artifacts.get(artifact_id))) is not None
    ]


def rotation_exposure_taste(
    taste, prior_artifacts, *, now, exposure_times=None, exposure_ids=(), active_artifact_id="",
):
    exposure_values = {
        key for value in [*exposure_ids, *(exposure_times or {})]
        if (key := str(value or "").strip().casefold())
    }
    visible = _visible_track_ids(prior_artifacts)
    selection_taste = replace(
        taste,
        avoid_ids=list(dict.fromkeys([*taste.avoid_ids, *visible, *exposure_values])),
        hard_avoid_ids=visible,
        rotation_active_track_ids=_visible_track_ids(
            artifact for artifact in prior_artifacts if active_artifact_id and artifact.session_id == active_artifact_id
        ),
        source_profile={**taste.source_profile,
                        'recommendation_exposure_at': dict(exposure_times or {}),
                        'recommendation_exposure_clock': now},
    )
    return selection_taste, len(exposure_values)


def _preserve_complete_optional_rows(
    rows: list[DiscoveryRow],
    parent: DiscoveryArtifact | None,
    *,
    now: float | None = None,
    exclude=(),
) -> tuple[list[DiscoveryRow], list[str]]:
    if parent is None:
        return rows, []
    output = list(rows)
    positions = {row.kind: index for index, row in enumerate(output)}
    featured_keys = set().union(*(
        _album_identity_keys(item)
        for row in rows if row.kind == 'featured_new_albums' for item in row.items
    ))
    preserved: list[str] = []
    for row in parent.rows or []:
        if row.kind not in _OPTIONAL_ROW_KINDS or row.kind in exclude:
            continue
        contract = HOME_ROW_CONTRACT_BY_KIND[row.kind]
        retained_since = float(row.meta.get('retained_since') or parent.generated_at)
        if (not contract.allow_reuse or
                (time.time() if now is None else now) - retained_since > contract.max_reuse_age_seconds):
            continue
        # Parent restoration happens after ranking. Reapply the cross-shelf
        # invariant to the final items, including physical/canonical aliases.
        if row.kind == 'recommended_albums':
            seen = set(featured_keys)
            items = []
            for item in row.items:
                identities = _album_identity_keys(item)
                if identities & seen:
                    continue
                seen.update(identities)
                items.append(item)
            row = replace(row, items=items)
        recipe = ROW_RECIPES.get(row.kind)
        if recipe is None or len(row.items or []) < recipe.min_items:
            continue
        existing_index = positions.get(row.kind)
        existing = output[existing_index] if existing_index is not None else None
        if existing is not None and len(existing.items or []) >= recipe.min_items:
            continue
        row = replace(row, meta={**row.meta, 'retained_since': retained_since})
        if existing_index is None:
            positions[row.kind] = len(output)
            output.append(row)
        else:
            output[existing_index] = row
        preserved.append(row.kind)
    order = {kind: index for index, kind in enumerate(ROW_ORDER)}
    output.sort(key=lambda row: order.get(row.kind, len(order)))
    return output, preserved


def _new_row_artist_count(
    current: DiscoveryRow | None,
    previous: DiscoveryRow | None,
) -> int:
    if current is None:
        return 0
    prior_aliases: set[str] = set()
    for item in (previous.items if previous is not None else []) or []:
        if isinstance(item, Mapping):
            prior_aliases.update(artist_identity_aliases(item))
    count = 0
    seen: set[str] = set()
    for item in current.items or []:
        if not isinstance(item, Mapping):
            continue
        aliases = artist_identity_aliases(item)
        identity = next(iter(sorted(aliases)), "")
        if not identity or aliases & seen:
            continue
        seen.update(aliases)
        if not (aliases & prior_aliases):
            count += 1
    return count


def _content_signature(artifact: DiscoveryArtifact) -> str:
    payload = [
        {
            "kind": row.kind,
            **({"complete_mix": True} if listening_mix_ready(row) else {}),
            "items": [
                [
                    canonical_item_identity(track)
                    for track in item.get("tracks") or item.get("items") or []
                    if isinstance(track, dict)
                ] if row.item_type == "mix" else str(item.get("id") or item.get("videoId") or "")
                for item in row.items or []
                if isinstance(item, Mapping)
            ],
        }
        for row in artifact.rows or []
    ]
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _successor_item_identity(kind: str, item: Mapping[str, Any]) -> str:
    if kind == "popular_radio":
        return str(
            item.get("seed_artist_identity")
            or item.get("seed_artist_key")
            or item.get("id")
            or ""
        ).strip().casefold()
    return str(item.get("id") or item.get("videoId") or "").strip().casefold()


def _meaningfully_differs(
    previous: DiscoveryArtifact,
    candidate: DiscoveryArtifact,
) -> bool:
    """Require visible novelty, not changes hidden in pageable reserves."""

    return bool(_successor_novelty(previous, candidate)["accepted"])


def _successor_novelty(
    previous: DiscoveryArtifact,
    candidate: DiscoveryArtifact,
) -> dict[str, Any]:
    """Describe the user-visible difference between two feed artifacts."""

    def comparison_rows(artifact: DiscoveryArtifact) -> dict[str, DiscoveryRow]:
        rows = {row.kind: row for row in artifact.rows or []}
        mixes = [item for kind in ADAPTIVE_HOME_ROW_KINDS
                 if kind in rows for item in rows[kind].items]
        rotation = rows.get("made_for_you")
        if rotation:
            personal = []
            for card in rotation.items:
                if card.get("mix_concept_id") or str(card.get("id") or "").startswith("theme-"):
                    mixes.append(card)
                else:
                    personal.append(card)
            rows["made_for_you"] = replace(rotation, items=personal)
        if mixes:
            rows["adaptive_mixes"] = DiscoveryRow(
                "adaptive_mixes", "", "adaptive_mixes", "mix", mixes,
            )
        return rows

    previous_rows = comparison_rows(previous)
    candidate_rows = comparison_rows(candidate)
    changed_rows = 0
    comparable_rows = 0
    total_new = 0
    total_after = 0
    row_fractions = []
    rows: dict[str, dict[str, Any]] = {}
    def visible_identities(kind: str, items: Sequence[Mapping], limit: int) -> set[str]:
        if kind in {"made_for_you", "adaptive_mixes"}:
            # A mix row gets one vote, based on its offered recordings.
            # Renaming a permanent card must not count as new content.
            return {canonical_item_identity(dict(track), item_type='track')
                    for item in list(items)[:limit] if isinstance(item, Mapping)
                    and str(item.get('id') or '') != 'picked_again'
                    for track in list(item.get('tracks') or item.get('items') or [])[
                        :8 if kind == "made_for_you" else None]
                    if isinstance(track, Mapping)} - {''}
        return {_successor_item_identity(kind, item) for item in list(items)[:limit]
                if isinstance(item, Mapping)} - {''}
    for kind in sorted(_MUTABLE_SUCCESSOR_ROWS | {"adaptive_mixes"}):
        before = previous_rows.get(kind)
        after = candidate_rows.get(kind)
        recipe = ROW_RECIPES.get(kind)
        before_items = before.items if before else []
        after_items = after.items if after else []
        visible_limit = (max(len(before_items), len(after_items)) if kind == "adaptive_mixes"
                         else max(int(getattr(recipe, "page_size", 0) or 8), 1))
        before_ids = visible_identities(kind, before_items, visible_limit)
        after_ids = visible_identities(kind, after_items, visible_limit)
        if not before_ids and not after_ids:
            continue
        comparable_rows += 1
        new_count = len(after_ids - before_ids)
        new_fraction = new_count / max(len(after_ids), 1)
        if kind in {'featured_new_albums', 'recommended_albums'}:
            old_artists = set().union(*(artist_identity_aliases(item)
                                       for item in before_items[:visible_limit]))
            new_artists = sum(not (artist_identity_aliases(item) & old_artists)
                              for item in after_items[:visible_limit])
            # A new edition by the same artist earns partial novelty, not a
            # claim that artist discovery improved.
            new_fraction = (new_fraction + new_artists / max(len(after_ids), 1)) / 2
        else:
            new_artists = None
        row_fractions.append(new_fraction)
        changed = new_fraction >= .5
        if changed:
            changed_rows += 1
        total_new += new_count
        total_after += len(after_ids)
        rows[kind] = {
            "before": len(before_ids),
            "after": len(after_ids),
            "new": new_count,
            "changed": changed,
            "new_fraction": round(new_fraction, 4),
            **({'new_artist_items': new_artists} if new_artists is not None else {}),
        }
    # Each visible row has equal influence. Deep mix contents cannot swamp
    # unchanged album rows; removing a row cannot be rewarded as freshness.
    mean_fraction = sum(row_fractions) / max(len(row_fractions), 1)
    # A distinct, fully qualified listening idea can justify promoting a
    # snapshot while the user's utility shelves stay stable. Track-level
    # evidence prevents a title-only change from qualifying.
    new_hypothesis_tracks = 0
    prior_mix_recordings = visible_identities(
        "adaptive_mixes", [item for kind in ("adaptive_mixes", "made_for_you")
                           for item in (previous_rows[kind].items if kind in previous_rows else [])],
        32,
    )
    adaptive = candidate_rows.get("adaptive_mixes")
    if adaptive and candidate.diagnostics.get("home_hypotheses") is not None:
        for item in adaptive.items:
            if not item.get("mix_concept_id"):
                continue
            members = visible_identities("adaptive_mixes", [item], 1)
            new_count = len(members - prior_mix_recordings) - int(item.get("mix_familiar_count") or 0)
            if new_count >= 12 and new_count * 2 >= len(members):
                new_hypothesis_tracks = max(new_hypothesis_tracks, new_count)
    accepted = bool(new_hypothesis_tracks or (
        total_after > 0 and mean_fraction >= .5
        and changed_rows >= min(2, comparable_rows)
    ))
    return {
        "accepted": accepted,
        "changed_rows": changed_rows,
        "comparable_rows": comparable_rows,
        "new_visible_identities": total_new,
        "new_verified_hypothesis_tracks": new_hypothesis_tracks,
        "visible_identity_count": total_after,
        "required_row_novelty_fraction": .5,
        "row_novelty_fraction": round(mean_fraction, 4),
        "rows": rows,
    }


def compose_snapshot_artifact(
    *,
    taste: Any,
    candidate: CandidateInventory,
    radio: ArtistRadioInventory | None,
    prior_artifacts: Sequence[DiscoveryArtifact],
    active_artifact_id: str = "",
    exposure_ids: Iterable[str] = (),
    exposure_times: Mapping[str, float] | None = None,
    rotation_epoch: int,
    reason: str,
    server: Any = None,
    now: float | None = None,
    first_feed: bool = False,
    rotation_library=None,
) -> DiscoveryArtifact:
    """Compose an immutable artifact, enriching artist art from local records."""

    started = time.perf_counter()
    stage_ms: dict[str, int] = {}
    generated_at = time.time() if now is None else float(now)
    selection_taste, exposure_count = rotation_exposure_taste(
        taste, prior_artifacts, now=generated_at,
        exposure_times=exposure_times, exposure_ids=exposure_ids, active_artifact_id=active_artifact_id,
    )
    rotation_taste = replace(
        selection_taste,
        force_refresh=True,
        rotation_epoch=max(int(rotation_epoch or 0), 0),
        refresh_token=(
            f"{taste.user_scope_id}:{taste.profile_key}:"
            f"{candidate.generation_id}:{max(int(rotation_epoch or 0), 0)}:{reason}"
        ),
    )
    pools = {
        name: list(values or []) for name, values in candidate.pools.items()
        if name != 'popular_radio_cards' and not name.startswith('radio_')
    }
    parent = prior_artifacts[-1] if prior_artifacts else None
    hypothesis_diagnostics = {} if hypotheses_enabled() else None
    row_started = time.perf_counter()
    rows, row_status, lanes, lane_diagnostics = build_rows_from_pools(
        pools,
        rotation_taste,
        **({"personal_mix": False} if hypothesis_diagnostics is not None else {}),
    )
    stage_ms['rows'] = int((time.perf_counter() - row_started) * 1000)
    portrait_started = time.perf_counter()
    _attach_inventory_portraits(rows, radio, server)
    ranked_artists = next((row.items for row in rows if row.kind == "recommended_artists"), [])
    rows = qualify_home_artist_rows(rows)
    qualified_artists = next((row.items for row in rows if row.kind == "recommended_artists"), [])
    qualified_ids = {item.get("id") for item in qualified_artists}
    portrait_reserve = [item for item in ranked_artists if item.get("id") not in qualified_ids]
    if "recommended_artists" in row_status:
        artist_count = next((len(row.items) for row in rows if row.kind == "recommended_artists"), 0)
        row_status["recommended_artists"] = {
            "status": "emitted" if artist_count else "filtered_out",
            "reason": "qualified_identity_portrait_and_relevance",
            "count": artist_count,
        }
    stage_ms['portraits'] = int((time.perf_counter() - portrait_started) * 1000)
    quality_started = time.perf_counter()
    # A history list can contain repeated or unplayable records. Only publish
    # the earned row when the builder produced its contracted eligible count.
    rows = [
        row for row in rows
        if row.kind not in {"last_played", "frequently_listened"}
        or len(row.items or []) >= HOME_ROW_CONTRACT_BY_KIND[row.kind].min_items
    ]
    rows, preserved = _preserve_complete_optional_rows(
        rows, parent, now=generated_at,
        exclude={'made_for_you'} if hypothesis_diagnostics is not None else (),
    )
    mix_parent = next((
        prior for prior in reversed(prior_artifacts)
        if any(listening_mix_ready(row) for row in prior.rows)
    ), parent)
    rows = prepare_listening_mix(rows, mix_parent, rotation_taste, generated_at, pools=pools)
    rotation_theme_tracks = {
        canonical_item_identity(track)
        for row in rows if row.kind == "made_for_you"
        for card in row.items
        for track in card.get("tracks") or []
    }
    optional_rows = build_optional_home_rows(
        pools, rotation_taste, now=generated_at, server=server, reserved_tracks=rotation_theme_tracks,
        hypothesis_diagnostics=hypothesis_diagnostics,
        prior_rows=tuple(row for artifact in prior_artifacts for row in artifact.rows),
        rotation_library=rotation_library, visible_rows=rows,
    )
    rows, optional_rows = fold_single_card_rows(rows, optional_rows)
    rotation = next((row for row in rows if row.kind == "made_for_you"), None)
    if rotation is not None:
        row_status["made_for_you"] = {**row_status.get("made_for_you", {}), "count": len(rotation.items)}
    rows.extend(optional_rows)
    order = {kind: index for index, kind in enumerate(HOME_ROW_CONTRACT_BY_KIND)}
    rows.sort(key=lambda row: order.get(row.kind, len(order)))
    row_status.update({
        row.kind: {"status": "emitted", "count": len(row.items)} for row in optional_rows
    })
    history_row = DiscoveryRow(id='familiar', title='', kind='', item_type='artist', items=[
        *taste.full_history_tracks, *taste.frequent_tracks, *taste.recent_tracks,
        *taste.top_tracks, *taste.last_played_tracks,
        *({'artist': name} for name in [*taste.listened_artists, *taste.top_artists, *taste.artist_hints])])
    album_discovery = {
        row.kind: {
            'albums': len(row.items),
            'artists': _new_row_artist_count(row, None),
            'never_listened_artists': _new_row_artist_count(row, history_row),
            'different_artists_from_parent': _new_row_artist_count(row, next(
                (prior for prior in parent.rows if prior.kind == row.kind), None) if parent else None),
        } for row in rows if row.kind in {'featured_new_albums', 'recommended_albums'}
    }
    for kind in preserved:
        row = next(value for value in rows if value.kind == kind)
        row_status[kind] = {
            "status": "emitted",
            "count": len(row.items or []),
            "warnings": ["preserved_parent_until_replacement"],
        }
    accepted, quality_reasons, artifact_quality = evaluate_quality(
        rows=rows,
        taste=rotation_taste,
        home_tab_diagnostics=lane_diagnostics,
        first_feed=first_feed,
    )
    earned = _earned_row_kinds(rotation_taste, rows)
    final_contract = evaluate_feed_contract(
        [
            {"kind": row.kind, "items": list(row.items or [])}
            for row in rows
        ],
        earned_row_kinds=earned,
        first_feed=first_feed,
    )
    if not final_contract.accepted:
        accepted = False
        quality_reasons = [*quality_reasons, *final_contract.violations]
        artifact_quality = "rejected"
    stage_ms['quality'] = int((time.perf_counter() - quality_started) * 1000)
    candidate_counts = dict(candidate.candidate_counts or {})
    candidate_counts.pop('popular_radio_cards', None)
    candidate_counts.pop('radio_artist_catalog', None)
    diagnostics = build_diagnostics(
        artifact_source="home_snapshot_v2",
        artifact_quality=artifact_quality,
        row_status=row_status,
        rows=rows,
        candidate_pool_counts=candidate_counts,
        provider_timings_ms=dict(candidate.provider_timings_ms or {}),
        home_tab_lanes=lanes,
        home_tab_diagnostics=lane_diagnostics,
        quality_reasons=quality_reasons,
        elapsed_ms=int((time.perf_counter() - started) * 1000),
        taste=rotation_taste,
    )
    if hypothesis_diagnostics is not None:
        diagnostics["home_hypotheses"] = hypothesis_diagnostics
    if portrait_reserve:
        diagnostics["_home_artist_portrait_reserve"] = portrait_reserve
    diagnostics.update(
        {
            "model_version": ENGINE_MODEL_VERSION,
            "first_feed": first_feed,
            "composition_stage_ms": stage_ms,
            "album_discovery": album_discovery,
            "discovery_trial": home_discovery_trial_enabled(),
            "feed_promotion_contract": FEED_PROMOTION_CONTRACT_VERSION,
            "candidate_snapshot_id": candidate.generation_id,
            "inventory_generation_id": candidate.generation_id,
            "rotation_epoch": max(int(rotation_epoch or 0), 0),
            "feed_external_calls": 0,
            "provider_network_work_count": 0,
            "preserved_optional_rows": preserved,
            "composition_reason": reason,
            "exposure_cooldown_identity_count": exposure_count,
            "home_repository_cutover": True,
        }
    )
    if parent is not None:
        preview = DiscoveryArtifact(
            session_id="novelty-preview",
            user_scope_id=taste.user_scope_id,
            profile_key=taste.profile_key,
            generated_at=generated_at,
            expires_at=generated_at + ACTIVE_ARTIFACT_TTL_SECONDS,
            rows=rows,
            diagnostics={"home_hypotheses": hypothesis_diagnostics} if hypothesis_diagnostics is not None else {},
            candidate_pool_counts={},
            provider_timings_ms={},
            home_tab_lanes={},
            accepted=accepted,
        )
        diagnostics["successor_novelty"] = _successor_novelty(parent, preview)
    return DiscoveryArtifact(
        session_id=str(uuid.uuid4()),
        user_scope_id=taste.user_scope_id,
        profile_key=taste.profile_key,
        generated_at=generated_at,
        expires_at=generated_at + ACTIVE_ARTIFACT_TTL_SECONDS,
        rows=rows,
        diagnostics=diagnostics,
        candidate_pool_counts=candidate_counts,
        provider_timings_ms=dict(candidate.provider_timings_ms or {}),
        home_tab_lanes=lanes,
        accepted=accepted,
        quality_reasons=list(dict.fromkeys(quality_reasons)),
        artifact_source="home_snapshot_v2",
    )


class HomeFeedComposer:
    """Load immutable inputs, call the pure composer, and commit via CAS."""

    def __init__(self, repositories: HomeRepositorySet) -> None:
        self._repositories = repositories

    def _attach_materialized(
        self,
        record: FeedArtifactRecord,
        *,
        state: Any,
    ) -> ComposeOutcome:
        if record.artifact_id == state.active_artifact_id or record.artifact_id in set(
            state.ready_artifact_ids
        ):
            return ComposeOutcome(
                candidate_snapshot_id=record.candidate_snapshot_id,
                radio_snapshot_id=record.radio_snapshot_id,
                reason="supply_pair_consumed",
            )
        try:
            if not state.active_artifact_id:
                self._repositories.state.initialize_active(
                    record.user_scope_id,
                    record.artifact_id,
                    expected_revision=state.revision,
                )
                return ComposeOutcome(
                    stored=True,
                    initialized_active=True,
                    artifact_id=record.artifact_id,
                    candidate_snapshot_id=record.candidate_snapshot_id,
                    radio_snapshot_id=record.radio_snapshot_id,
                    reason="existing_supply_initialized",
                )
            self._repositories.state.append_ready(
                record.user_scope_id,
                record.artifact_id,
                expected_revision=state.revision,
            )
            return ComposeOutcome(
                stored=True,
                artifact_id=record.artifact_id,
                candidate_snapshot_id=record.candidate_snapshot_id,
                radio_snapshot_id=record.radio_snapshot_id,
                reason="existing_supply_attached",
            )
        except QueueFull:
            return ComposeOutcome(
                candidate_snapshot_id=record.candidate_snapshot_id,
                radio_snapshot_id=record.radio_snapshot_id,
                reason="queue_full",
            )
        except (StaleRevision, HomeRepositoryConflict):
            return ComposeOutcome(
                candidate_snapshot_id=record.candidate_snapshot_id,
                radio_snapshot_id=record.radio_snapshot_id,
                reason="state_commit_conflict",
            )

    def compose(
        self,
        taste: Any,
        *,
        reason: str,
        candidate_snapshot_id: str = "",
        radio_snapshot_id: str = "",
        allocation_epoch: int = 0,
        server: Any = None,
    ) -> ComposeOutcome:
        scope = str(taste.user_scope_id or "guest")
        state = self._repositories.state.reconcile(scope)
        if len(state.ready_artifact_ids) >= QUEUE_TARGET_DEPTH:
            return ComposeOutcome(reason="queue_full")
        next_slot = state.active_version + len(state.ready_artifact_ids) + 1
        requested_slot = int(allocation_epoch or 0)
        if 0 < requested_slot < next_slot:
            return ComposeOutcome(reason="supply_pair_consumed")
        epoch = max(requested_slot, next_slot)
        first_feed = state.active_version == 0 and epoch == 1
        candidate_record = (
            self._repositories.candidates.get(candidate_snapshot_id)
            if candidate_snapshot_id
            else (
                self._repositories.candidates.latest_fresh(
                    scope,
                    profile_fingerprint=str(taste.profile_key or ""),
                )
                or self._repositories.candidates.latest_usable(
                    scope,
                    profile_fingerprint=str(taste.profile_key or ""),
                )
            )
        )
        if (
            candidate_record is None
            or candidate_record.user_scope_id != scope
            or not candidate_record.is_usable()
        ):
            return ComposeOutcome(reason="candidate_snapshot_missing")
        candidate = candidate_inventory_from_payload(dict(candidate_record.payload))
        if candidate is None or not candidate.ready_for_home(first_feed=first_feed):
            return ComposeOutcome(reason="candidate_snapshot_invalid")
        composition_taste = replace(
            taste,
            profile_key=candidate_record.profile_fingerprint,
        )
        epoch, existing_pair = self._repositories.artifacts.allocation_for_slot(
            scope,
            candidate_record.snapshot_id,
            first_epoch=epoch,
            referenced_ids={state.active_artifact_id, *state.ready_artifact_ids},
            require_promotable=bool(state.active_artifact_id),
            now=time.time(),
        )
        if existing_pair is not None:
            return self._attach_materialized(existing_pair, state=state)
        prior_artifacts = current_feed_artifacts(self._repositories, state)
        artifact = compose_snapshot_artifact(
            taste=composition_taste,
            candidate=candidate,
            radio=None,
            prior_artifacts=prior_artifacts,
            active_artifact_id=state.active_artifact_id,
            exposure_times=self._repositories.exposures.recent_exposures(
                scope,
                since=time.time() - HOME_DISCOVERY_EXPOSURE_COOLDOWN_SECONDS,
            ),
            rotation_epoch=epoch,
            reason=reason,
            server=server,
            first_feed=first_feed,
            rotation_library=(self._repositories.rotation.get(scope)[1] or None
                              if hypotheses_enabled() else None),
        )
        hypothesis_trace = artifact.diagnostics.get("home_hypotheses")
        if hypothesis_trace is not None:
            hypothesis_trace = {**hypothesis_trace, "generated_at": artifact.generated_at}
        if not artifact.accepted:
            return ComposeOutcome(
                candidate_snapshot_id=candidate_record.snapshot_id,
                radio_snapshot_id="",
                failed_contracts=tuple(artifact.quality_reasons or ()),
                reason="artifact_contract_rejected",
                hypothesis_trace=hypothesis_trace,
            )
        if prior_artifacts and _content_signature(prior_artifacts[-1]) == _content_signature(
            artifact
        ):
            return ComposeOutcome(
                candidate_snapshot_id=candidate_record.snapshot_id,
                radio_snapshot_id="",
                reason="artifact_unchanged",
                hypothesis_trace=hypothesis_trace,
            )
        enforce_novelty = not home_discovery_trial_enabled()
        first_finished_mix = (
            any(listening_mix_ready(row) for row in artifact.rows)
            and not any(listening_mix_ready(row) for prior in prior_artifacts for row in prior.rows)
        )
        if (prior_artifacts and enforce_novelty and not first_finished_mix
                and not _meaningfully_differs(prior_artifacts[-1], artifact)):
            novelty = _successor_novelty(prior_artifacts[-1], artifact)
            return ComposeOutcome(
                candidate_snapshot_id=candidate_record.snapshot_id,
                radio_snapshot_id="",
                failed_contracts=(
                    "successor_visible_novelty:"
                    f"row_fraction={novelty['row_novelty_fraction']}/"
                    f"{novelty['required_row_novelty_fraction']}:"
                    f"changed_rows={novelty['changed_rows']}",
                ),
                reason="artifact_too_similar",
                hypothesis_trace=hypothesis_trace,
            )
        artifact.diagnostics.update({
            'novelty_enforced': enforce_novelty,
            'novelty_would_reject': bool(prior_artifacts and not _meaningfully_differs(prior_artifacts[-1], artifact)),
        })
        artifact_payload = with_feed_bundle_manifest(artifact_to_dict(artifact))
        artifact.diagnostics = dict(artifact_payload.get("diagnostics") or {})
        record = FeedArtifactRecord(
            artifact_id=artifact.session_id,
            user_scope_id=scope,
            profile_fingerprint=composition_taste.profile_key,
            candidate_snapshot_id=candidate_record.snapshot_id,
            radio_snapshot_id="",
            allocation_epoch=epoch,
            created_at=artifact.generated_at,
            expires_at=artifact.expires_at,
            payload=artifact_payload,
        )
        try:
            self._repositories.artifacts.put(record)
        except ImmutableRecordConflict:
            existing_pair = self._repositories.artifacts.get_by_supply(
                scope,
                candidate_record.snapshot_id,
                "",
                allocation_epoch=epoch,
            )
            if existing_pair is None:
                raise
            return self._attach_materialized(
                existing_pair,
                state=self._repositories.state.reconcile(scope),
            )
        try:
            if not state.active_artifact_id:
                self._repositories.state.initialize_active(
                    scope,
                    record.artifact_id,
                    expected_revision=state.revision,
                )
                return ComposeOutcome(
                    stored=True,
                    initialized_active=True,
                    artifact_id=record.artifact_id,
                    candidate_snapshot_id=candidate_record.snapshot_id,
                    radio_snapshot_id="",
                    reason="active_initialized",
                    editorial_seed=next_mix_cover_seed(server, artifact.rows)
                    or mix_editorial_seed(artifact.rows),
                )
            self._repositories.state.append_ready(
                scope,
                record.artifact_id,
                expected_revision=state.revision,
            )
        except (QueueFull, StaleRevision, HomeRepositoryConflict):
            return ComposeOutcome(
                artifact_id=record.artifact_id,
                candidate_snapshot_id=candidate_record.snapshot_id,
                radio_snapshot_id="",
                reason="state_commit_conflict",
            )
        return ComposeOutcome(
            stored=True,
            artifact_id=record.artifact_id,
            candidate_snapshot_id=candidate_record.snapshot_id,
            radio_snapshot_id="",
            reason="ready_appended",
            editorial_seed=next_mix_cover_seed(server, artifact.rows)
            or mix_editorial_seed(artifact.rows),
        )
