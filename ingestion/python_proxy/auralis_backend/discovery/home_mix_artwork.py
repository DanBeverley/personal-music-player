"""Generate optional Home mix covers in the existing artwork worker."""

import base64
from collections import Counter
import hashlib
from io import BytesIO
import json
import os
import re
from typing import Any

from PIL import Image, ImageOps
import requests

from .config import ADAPTIVE_HOME_ROW_KINDS
from .schema import DiscoveryRow
from .track_tags import recording_tags
from ..recommend.feature_store import (
    load_catalog_feature, recording_genre_family, store_catalog_feature,
)
from ..storage.artist_artwork import get_entity_artwork_cache


_MODEL = "@cf/black-forest-labs/flux-2-klein-4b"
_ENTITY_TYPE = "home_mix_image"
_PROMPT_VERSION = "abstract-v2"
_PREVIOUS_PROMPT_VERSION = "editorial-v1"
_MAX_RESPONSE_BYTES = 8 * 1024 * 1024
_MIX_ROWS = {*ADAPTIVE_HOME_ROW_KINDS, "made_for_you"}
_GENRE_DIRECTIONS = {
    "pop": "Bright melodic momentum. Use glossy coral and pink resin shapes against sunlit yellow, with a small mint accent.",
    "indie rock": "A restless handmade rhythm. Use overlapping torn bands of dusty blue and rust-colored screen-print ink on warm paper.",
    "alternative rock": "Weight and tension. Use a single fractured graphite sculpture against deep indigo, with a thin ember seam.",
    "rock": "Strong, offbeat motion. Use angled cut-paper planes and a strong contrast between deep ink and warm color.",
    "metal": "Dense weight and energy. Use heavy sculptural metal forms with sharp light, deep charcoal and one bright accent.",
    "electronic": "A precise pulse. Use interlocking translucent geometric forms, hard light and electric accents.",
    "hip hop": "An offbeat, grounded rhythm. Use staggered color blocks, tactile ink and a bold offset focal shape.",
    "jazz": "Improvisation and swing. Use loose, layered brush marks with one deliberate accent and generous open space.",
    "folk": "An intimate, earthy feeling. Use tactile handmade paper, organic shapes, soft shadows and warm natural colors.",
}


def workers_ai_covers_enabled() -> bool:
    return os.environ.get("NEATIE_WORKERS_AI_COVERS", "").lower() in {"1", "true"}


def _cover_context(seed: dict[str, Any]) -> dict[str, Any]:
    return {key: seed[key] for key in ("title", "theme", "styles")}


def _cover_key(context: dict[str, Any], version: str) -> str:
    return hashlib.sha256(json.dumps(
        [_MODEL, version, context], sort_keys=True, ensure_ascii=False,
    ).encode()).hexdigest()[:32]


def _cover_seed(mix: dict[str, Any]) -> dict[str, Any] | None:
    title = " ".join(str(mix.get("title") or "").split())[:72]
    theme = " ".join(str(mix.get("mix_theme") or "").split())[:72]
    tracks = [item for item in mix.get("tracks") or [] if isinstance(item, dict)]
    if not title or len(tracks) < 2:
        return None
    votes: Counter[str] = Counter()
    for item in tracks:
        # Each recording votes once per style. Reject free-form tag prose.
        votes.update({
            tag for tag in recording_tags(item)
            if re.fullmatch(r"[a-z][a-z0-9 -]{1,30}", tag) and recording_genre_family(tag)
        })
    styles = sorted(tag for tag, count in votes.items() if count >= 2)
    styles = sorted(styles, key=votes.__getitem__, reverse=True)[:4]
    if not styles and not theme:
        return None
    context = {"title": title, "theme": theme, "styles": styles}
    return {**context, "key": _cover_key(context, _PROMPT_VERSION)}


def _mixes(rows: list[DiscoveryRow]):
    for row in rows:
        if row.item_type == "mix" and row.kind in _MIX_ROWS:
            yield from row.items


def _stored_cover(server: Any, key: str) -> bool:
    try:
        saved = load_catalog_feature(server, entity_type=_ENTITY_TYPE, entity_key=key)
    except Exception:
        return False
    return bool(saved and saved.get("token") == key)


def next_mix_cover_seed(server: Any, rows: list[DiscoveryRow]) -> dict[str, Any]:
    if not workers_ai_covers_enabled() or not os.environ.get("WORKER_AI_API_TOKEN", "").strip():
        return {}
    for mix in _mixes(rows):
        seed = _cover_seed(mix)
        if seed and not _stored_cover(server, seed["key"]):
            return seed
    return {}


def attach_mix_covers(server: Any, rows: list[DiscoveryRow]) -> None:
    """Attach persisted metadata only. This can decorate an existing artifact."""
    if not workers_ai_covers_enabled():
        return
    for mix in _mixes(rows):
        seed = _cover_seed(mix)
        if seed is None:
            continue
        key = seed["key"]
        if not _stored_cover(server, key):
            key = _cover_key(_cover_context(seed), _PREVIOUS_PROMPT_VERSION)
            if not _stored_cover(server, key):
                continue
        mix["mix_cover_url"] = f"/entity_artwork/{key}?size=384"


def _cover_prompt(seed: dict[str, Any]) -> str:
    context = _cover_context(seed)
    theme = re.sub(r"^\d{4}s\s+", "", (context["theme"] or context["title"]).casefold())
    direction = next(
        (_GENRE_DIRECTIONS[style] for style in (theme, *context["styles"]) if style in _GENRE_DIRECTIONS),
        "Choose a distinct material, visual rhythm and palette that reflect the theme and common styles.",
    )
    return (
        "Create original, square, edge-to-edge abstract editorial cover art for a music collection. "
        "Express the music through shape, texture, movement and color. Use one clear focal composition "
        "with strong contrast that reads at thumbnail size. Artwork only, free of people, faces, lettering, "
        "logos, borders, stock-photo scenes and existing artwork. "
        f"Art direction: {direction} "
        f"Playlist context for inspiration: {json.dumps(context, ensure_ascii=False)}"
    )


def _generate_cover(account: str, token: str, seed: dict[str, Any]) -> bytes:
    fields = {"prompt": _cover_prompt(seed), "width": "1024", "height": "1024",
              "seed": str(int(seed["key"][:8], 16) & 0x7FFFFFFF)}
    with requests.post(
        f"https://api.cloudflare.com/client/v4/accounts/{account}/ai/run/{_MODEL}",
        headers={"Authorization": f"Bearer {token}"},
        files={key: (None, value) for key, value in fields.items()},
        timeout=(5, 45), allow_redirects=False, stream=True,
    ) as response:
        if response.status_code != 200:
            raise ValueError(f"workers_ai_status_{response.status_code}")
        body = bytearray()
        for chunk in response.iter_content(64 * 1024):
            body.extend(chunk)
            if len(body) > _MAX_RESPONSE_BYTES:
                raise ValueError("workers_ai_response_too_large")
        if not response.headers.get("Content-Type", "").startswith("image/"):
            result = json.loads(body)["result"]
            encoded = result if isinstance(result, str) else result["image"]
            body = base64.b64decode(encoded.split(",")[-1], validate=True)
    with Image.open(BytesIO(body)) as image:
        if image.format not in {"JPEG", "PNG", "WEBP"} or not all(
            256 <= side <= 2048 for side in image.size
        ):
            raise ValueError("workers_ai_image_dimensions")
        cover = ImageOps.fit(image.convert("RGB"), (640, 640), Image.Resampling.LANCZOS)
        output = BytesIO()
        cover.save(output, format="JPEG", quality=86, optimize=True)
        return output.getvalue()


def prepare_mix_cover(server: Any, seed: dict[str, Any]) -> str:
    key = str(seed.get("key") or "")
    token = os.environ.get("WORKER_AI_API_TOKEN", "").strip()
    account = (os.environ.get("WORKER_AI_ACCOUNT_ID") or
               getattr(server, "AURALIS_R2_ACCOUNT_ID", "") or "").strip()
    if (not workers_ai_covers_enabled() or not token
            or not re.fullmatch(r"[a-fA-F0-9]{32}", account)
            or not re.fullmatch(r"[a-f0-9]{32}", key)):
        return "disabled"
    if not {"title", "theme", "styles"} <= seed.keys() or key != _cover_key(_cover_context(seed), _PROMPT_VERSION):
        return "superseded"
    if _stored_cover(server, key):
        return "reused"
    cache = get_entity_artwork_cache(server)
    if cache is None:
        return "storage_unavailable"
    if cache.head(key) is None:
        cover = _generate_cover(account, token, seed)
        result = cache.store_image(key, cover, "image/jpeg", cache_identity=f"{_ENTITY_TYPE}:{key}")
        if not result.stored:
            return "storage_failed"
    store_catalog_feature(
        server, entity_type=_ENTITY_TYPE, entity_key=key, payload={"token": key},
        source_kind="cloudflare_workers_ai", confidence=1.0,
    )
    return "stored"
