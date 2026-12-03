from __future__ import annotations
from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping
import json
import time
from ..recommend.store_runtime import open_recommendation_store_connection
from ..storage.artist_artwork import artist_artwork_token
from .candidates import artist_name
from .config import POPULAR_RADIO_CARD_MIN_TRACKS
from .inventory import canonical_item_identity
from ..storage.inventory_codec import decode_inventory_payload


RADIO_INVENTORY_NAMESPACE = "discovery_artist_radio_inventory"
RADIO_INVENTORY_VERSION = "artist-radio-inventory-v5"
# Storage ceiling only. Readiness and replenishment are driven by the visible
# row plus missing unexposed/discovery supply, not by filling all 36 slots.
# A feed slice aims for six genuinely related/exploratory seeds. Four truly
# unexposed identities remain the minimum freshness admission threshold.
# One active rotation and its two queued successors must have independent
# discovery supply. A two-row reserve exhausted itself on the third rotation.
@dataclass
class ArtistRadioInventory:
    user_scope_id: str
    profile_fingerprint: str
    generated_at: float
    expires_at: float
    generation_id: str
    cards: List[Dict[str, Any]] = field(default_factory=list)
    # Materialized qualified supply. ``cards`` is the selected visible slice;
    # retaining the reservoir allows deterministic successor rotations without
    # re-running provider composition.
    reservoir_cards: List[Dict[str, Any]] = field(default_factory=list)
    # Ephemeral, unique repair inputs. They are deliberately omitted from the
    # persisted payload and scheduled only after local composition returns.
    artwork_repair_records: List[Dict[str, Any]] = field(default_factory=list)
    diagnostics: Dict[str, Any] = field(default_factory=dict)

    @property
    def is_ready(self) -> bool:
        if len(self.cards) < 10:
            return False
        # Visible radio cards must have a usable seed thumbnail and at least
        # one verified collage image; a track catalog alone is not publishable.
        qualified = all(
            str(card.get("thumbnail") or "").strip().startswith("/artist_artwork/")
            and str(card.get("seed_artist_identity") or "").strip()
            and (
                str(card.get("radio_mode") or "").strip() == "multi_artist_mix"
                or (
                    str(card.get("artwork_owner_token") or "").strip()
                    and str(card.get("artwork_owner_token") or "").strip()
                    == str(card.get("seed_artist_identity_token") or "").strip()
                    and str(card.get("seed_artist_identity_token") or "").strip()
                    == artist_artwork_token(card.get("seed_artist_identity"))
                    and str(card.get("artwork_owner_identity") or "").strip()
                    == str(card.get("seed_artist_identity") or "").strip()
                    and str(card.get("thumbnail") or "").strip()
                    == f"/artist_artwork/{artist_artwork_token(card.get('seed_artist_identity'))}"
                )
            )
            and bool(
                [
                    str(value or "").strip()
                    for value in (card.get("collage_images") or [])
                    if str(value or "").strip().startswith("/artist_artwork/")
                ]
            )
            and (str(card.get("radio_mode") or "").casefold() != "multi_artist_mix"
                 or _radio_mix_artwork_complete(card))
            and len(card.get("tracks") or card.get("items") or [])
            >= POPULAR_RADIO_CARD_MIN_TRACKS
            and all(_radio_metadata_complete(track) and _is_playable_radio_record(track)
                    for track in card.get("tracks") or card.get("items") or [])
            and len({_radio_source_key(track) for track in card.get("tracks") or card.get("items") or []})
            == len(card.get("tracks") or card.get("items") or [])
            for card in self.cards
        )
        if not qualified:
            return False
        from ..home_feed.contracts import evaluate_popular_radio_contract
        return evaluate_popular_radio_contract(self.cards).accepted


def _key(user_scope_id: str) -> str:
    return f"artist-radio-inventory:{str(user_scope_id or 'guest').strip() or 'guest'}"


def _artist_key(value: Any) -> str:
    return " ".join(str(value or "").strip().casefold().split())


def _track_key(item: Dict[str, Any]) -> str:
    return canonical_item_identity(item, item_type="track")


def _is_playable_radio_record(item: Dict[str, Any]) -> bool:
    """Require explicit playable evidence for customer-facing radio tracks."""
    for key in ("playable", "source_verified", "playback_verified"):
        if item.get(key) is True:
            return True
        if key in item and item.get(key) is False:
            return False
    playback = item.get("playback") if isinstance(item.get("playback"), dict) else {}
    return bool(str(item.get("playable_source_id") or item.get("videoId") or item.get("source_id")
                    or (playback.get("source_id") if playback.get("provider") else "") or "").strip())


def _radio_metadata_complete(item: Dict[str, Any]) -> bool:
    title = _artist_key(item.get("title") or item.get("name"))
    artist = _artist_key(artist_name(item))
    return bool(title and artist and title not in {"unknown", "unknown track", "untitled"}
                and artist not in {"unknown", "unknown artist"})


def _radio_source_key(item: Dict[str, Any]) -> str:
    playback = item.get("playback") if isinstance(item.get("playback"), dict) else {}
    source = str(playback.get("source_id") or item.get("playable_source_id") or item.get("playback_source_id")
                 or item.get("source_id") or item.get("videoId") or item.get("id") or _track_key(item)).strip()
    return source.removeprefix("youtube:").removeprefix("ytmusic:track:")


def _radio_mix_artwork_complete(card: Mapping[str, Any]) -> bool:
    """Mix images must belong to at least two distinct credited identities."""
    identities = {str(value or "").strip().casefold()
                  for value in card.get("seed_artist_identities") or []
                  if str(value or "").strip()}
    images = {str(value or "").strip() for value in card.get("collage_images") or []
              if str(value or "").startswith("/artist_artwork/")}
    expected = {f"/artist_artwork/{artist_artwork_token(identity)}" for identity in identities}
    return bool(len(identities) >= 2 and len(expected & images) >= 2
                and images.issubset(expected) and card.get("thumbnail") in expected)


def _payload(inventory: ArtistRadioInventory) -> Dict[str, Any]:
    return {
        "radio_inventory_version": RADIO_INVENTORY_VERSION,
        "user_scope_id": inventory.user_scope_id,
        "profile_fingerprint": inventory.profile_fingerprint,
        "generated_at": inventory.generated_at,
        "expires_at": inventory.expires_at,
        "generation_id": inventory.generation_id,
        "cards": [dict(card) for card in inventory.cards],
        "reservoir_cards": [dict(card) for card in (inventory.reservoir_cards or inventory.cards)],
        "diagnostics": dict(inventory.diagnostics or {}),
    }


def artist_radio_inventory_to_payload(
    inventory: ArtistRadioInventory,
) -> Dict[str, Any]:
    """Serialize the independent radio reservoir for durable Home storage."""

    return _payload(inventory)


def _from_payload(payload: Dict[str, Any] | None) -> ArtistRadioInventory | None:
    if not isinstance(payload, dict):
        return None
    if payload.get("radio_inventory_version") != RADIO_INVENTORY_VERSION:
        return None
    return ArtistRadioInventory(
        user_scope_id=str(payload.get("user_scope_id") or "guest"),
        profile_fingerprint=str(payload.get("profile_fingerprint") or ""),
        generated_at=float(payload.get("generated_at") or 0.0),
        expires_at=float(payload.get("expires_at") or 0.0),
        generation_id=str(payload.get("generation_id") or ""),
        cards=[dict(card) for card in payload.get("cards") or [] if isinstance(card, dict)],
        reservoir_cards=[dict(card) for card in payload.get("reservoir_cards") or payload.get("cards") or [] if isinstance(card, dict)],
        diagnostics=dict(payload.get("diagnostics") or {}),
    )


def artist_radio_inventory_from_payload(
    payload: Dict[str, Any] | None,
) -> ArtistRadioInventory | None:
    """Deserialize one radio reservoir from durable Home storage."""

    return _from_payload(payload)


def load_artist_radio_inventory(
    server: Any,
    user_scope_id: str,
    *,
    profile_fingerprint: str = "",
    allow_profile_mismatch: bool = False,
    allow_expired: bool = False,
) -> ArtistRadioInventory | None:
    try:
        connection = open_recommendation_store_connection(server)
        row = connection.execute(
            "SELECT payload_json FROM recommendation_feature_store WHERE namespace = ? AND entity_id = ?",
            [RADIO_INVENTORY_NAMESPACE, _key(user_scope_id)],
        ).fetchone()
    except Exception:
        return None
    finally:
        try:
            connection.close()
        except Exception:
            pass
    if row is None:
        return None
    try:
        inventory = _from_payload(decode_inventory_payload(json.loads(row["payload_json"] or "{}"), "radio"))
    except Exception:
        return None
    if inventory is None or (
        profile_fingerprint
        and inventory.profile_fingerprint != profile_fingerprint
        and not allow_profile_mismatch
    ):
        return None
    if inventory.expires_at <= time.time() and not allow_expired:
        return None
    return inventory
