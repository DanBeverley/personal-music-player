from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

from ..domain.catalog import normalize_artist_name
from ..search.intelligence import remember_catalog_entity
from ..storage.artist_artwork import artist_artwork_retry_after, cache_artist_artwork_now


@dataclass(frozen=True)
class ArtworkRepairOutcome:
    stored: bool
    record: dict[str, Any]
    retry_after: float | None = None
    stage: str = "unavailable"
    deferred: bool = False

    def __bool__(self) -> bool:
        return self.stored


class ArtworkSupplyService:
    """Sole blocking owner of Home artist-artwork repair jobs."""

    def __init__(self, server: Any) -> None:
        self._server = server

    @staticmethod
    def _thumbnail_urls(value: Mapping[str, Any]) -> list[str]:
        output: list[str] = []
        for raw in sorted(
            (v for v in value.get("thumbnails") or [] if isinstance(v, Mapping)),
            key=lambda v: int(v.get("width") or 0) * int(v.get("height") or 0), reverse=True,
        ):
            if isinstance(raw, Mapping):
                url = str(raw.get("url") or "").strip()
                if url.startswith(("http://", "https://")):
                    output.append(url)
        for key in ("artist_thumbnail", "artwork_source_url"):
            url = str(value.get(key) or "").strip()
            if url.startswith(("http://", "https://")):
                output.append(url)
        output.extend(
            str(url).strip() for url in value.get("artwork_source_urls") or []
            if str(url).strip().startswith(("http://", "https://"))
        )
        return list(dict.fromkeys(output))

    def _resolve_sources(self, record: Mapping[str, Any]) -> dict[str, Any]:
        """Resolve portraits in the artwork worker, outside feed composition."""

        resolved = dict(record)
        artist = str(record.get("name") or record.get("artist") or "").strip()
        if not artist:
            return resolved
        urls = self._thumbnail_urls(resolved)
        client = getattr(self._server, "ytmusic", None)
        if client is not None:
            wanted = " ".join(artist.casefold().split())
            expected_provider_id = str(record.get("provider_artist_id") or "").strip()
            if expected_provider_id.casefold().startswith("provider:artist:"):
                expected_provider_id = expected_provider_id[len("provider:artist:"):]
            mbid = str(record.get("musicbrainz_artist_id") or "").strip().casefold()
            canonical = str(record.get("canonical_artist_id") or "").strip()
            if not mbid and canonical.casefold().startswith("musicbrainz:artist:"):
                mbid = canonical[len("musicbrainz:artist:"):].casefold()
            if not expected_provider_id and canonical.casefold().startswith("provider:artist:"):
                expected_provider_id = canonical[len("provider:artist:"):]
            matches: list[Any] = []
            if not expected_provider_id and mbid:
                try:
                    matches = client.search(
                        artist,
                        filter="artists",
                        limit=8,
                    ) or []
                except Exception:
                    matches = []
            match = next(
                (
                    value
                    for value in matches
                    if isinstance(value, Mapping)
                    and " ".join(
                        str(value.get("artist") or value.get("name") or "")
                        .strip().casefold().split()
                    ) == wanted
                    and str(value.get("musicbrainz_artist_id") or value.get("mbid") or "").strip().casefold() == mbid
                ),
                None,
            )
            if isinstance(match, Mapping):
                artist_id = str(match.get("browseId") or match.get("id") or "").strip()
                urls.extend(self._thumbnail_urls(match))
                if artist_id:
                    resolved.setdefault("provider_artist_id", artist_id)
                    resolved.setdefault(
                        "canonical_artist_id",
                        f"provider:artist:{artist_id.casefold()}",
                    )
            artist_id = expected_provider_id or str(
                resolved.get("provider_artist_id") or ""
            ).strip()
            if artist_id and hasattr(client, "get_artist"):
                try:
                    detail = client.get_artist(artist_id) or {}
                except Exception:
                    detail = {}
                if normalize_artist_name(detail.get("name") or detail.get("artist")) == normalize_artist_name(artist):
                    urls = self._thumbnail_urls(detail) + urls
        urls = list(dict.fromkeys(urls))
        if urls:
            resolved["artwork_source_url"] = urls[0]
            resolved["artwork_source_urls"] = urls
            resolved.setdefault("artist_thumbnail", urls[0])
        return resolved

    def repair(self, record: Mapping[str, Any]) -> ArtworkRepairOutcome:
        retry_after = artist_artwork_retry_after(dict(record))
        if retry_after is not None:
            return ArtworkRepairOutcome(False, dict(record), retry_after, "source_cooldown", True)
        resolved = dict(record) if record.get("artwork_sources_resolved") else self._resolve_sources(record)
        resolved["artwork_sources_resolved"] = True
        updated = cache_artist_artwork_now(
            self._server,
            resolved,
        )
        if updated is None or not str(updated.get("thumbnail") or "").startswith(
            "/artist_artwork/"
        ):
            failed = dict(updated or resolved)
            return ArtworkRepairOutcome(
                False, failed, failed.get("artwork_retry_after"),
                str(failed.get("artwork_failure_stage") or "unavailable"),
            )
        name = str(updated.get("name") or "").strip()
        if name:
            remember_catalog_entity(
                self._server,
                user_scope_id="global",
                query=name,
                entity_type="artist",
                item=updated,
                confidence=0.98,
                event_weight=0.0,
                event_type="artist_metadata",
                source="home_radio_artwork_worker",
                learn_query_alias=False,
            )
        return ArtworkRepairOutcome(True, updated)
