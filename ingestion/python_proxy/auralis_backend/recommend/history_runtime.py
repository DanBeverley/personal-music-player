from __future__ import annotations

import time
from typing import Any, Dict

from ..contracts import RecommendationInteractionEventRequest
from ..domain.server_adapter import adapt_domain_server
from ..domain.user_state import _build_scope_history_seed_from_events, _history_build_lock
from ..storage.cache_runtime import (
    detail_result_cache, detail_result_cache_lock, lookup_ttl_cache, store_ttl_cache,
)
from .store_runtime import open_recommendation_store_connection


def _committed_history(server, scope, pending):
    if scope == 'guest':
        return {}
    key = f'{id(server)}:{scope}'
    with _history_build_lock(scope):
        connection = open_recommendation_store_connection(server)
        try:
            row = connection.execute(
                'SELECT revision FROM recommendation_training_revision WHERE id=1'
            ).fetchone()
        finally:
            connection.close()
        cached = lookup_ttl_cache(detail_result_cache, detail_result_cache_lock,
                                  'committed_history', key)
        stamp = (row[0], pending) if row is not None else None
        if stamp is not None and cached is not None and cached[0] == stamp:
            return cached[1]
        seed = _build_scope_history_seed_from_events(
            adapt_domain_server(server), scope, pending_play_keys=pending, strict_errors=True,
        )
        if stamp is not None:
            store_ttl_cache(detail_result_cache, detail_result_cache_lock,
                            'committed_history', key, (stamp, seed), 30)
        return seed


def older_plays(seed, now):
    """Rotate a bounded window of older recordings from the same committed read."""
    # The seed is newest first and already grouped by recording. Skip the
    # Recently Played window before budgeting older songs. Likes are client-side.
    played = [item for item in seed.get("history_track_snapshots") or ()
              if item.get("playable") is not False and (item.get("play_count") or 0) > 0
              and 0 < (item.get("last_played_at") or 0) <= now]
    older = [item for item in played[30:] if item["last_played_at"] <= now - 7 * 86400]
    regular = [item for item in older if item["play_count"] >= 2]
    occasional = [item for item in older if item["play_count"] == 1]
    day = int(now // 86400)

    def rotate(items):
        if not items:
            return []
        start = day * (17 if len(items) > 48 else 1) % len(items)
        return items[start:] + items[:start]

    # Leave room for one-play likes and discoveries even on repeat-heavy accounts.
    repeats = rotate(regular)
    return (repeats[:32] + rotate(occasional) + repeats[32:])[:48]


def history_seed(server: Any, req: Any) -> Dict[str, Any]:
    normalized_scope = server._assistant_safe_scope_id(
        getattr(req, "user_scope_id", "guest") or "guest"
    )
    limit = max(1, min(int(getattr(req, "limit", 24) or 24), 50))
    diagnostics: Dict[str, Any] = {}
    try:
        pending = frozenset(str(value) for value in (getattr(req, 'pending_play_keys', []) or [])[:512])
        # Use the original web event identity and durable feedback path. A
        # committed batch can safely be retried after a lost response.
        plays = getattr(req, "pending_plays", ()) or ()
        if plays:
            if normalized_scope == "guest" or normalized_scope.startswith("guest:"):
                raise ValueError("Account required for listening history")
            events = []
            for play in plays:
                metadata = dict(play.metadata)
                metadata.pop("reason", None)
                metadata["web_play_key"] = play.key
                event = RecommendationInteractionEventRequest(
                    user_scope_id=normalized_scope, event_type="play", source="web_playback",
                    track_id=play.track_id, occurred_at=play.occurred_at,
                    artist_name=metadata.get("artist") or metadata.get("channel"),
                    metadata=metadata,
                )
                events.append(event)
            if not server._recommendation_store_interaction_batch(events):
                raise RuntimeError("Play write failed")
            pending = pending.union(play.key for play in plays)
        seed = _committed_history(server, normalized_scope, pending)
    except Exception as exc:
        # An unavailable store is not an empty account. Clients retain their
        # last confirmed history and retry without replacing it with emptiness.
        return {"status": "error", "user_scope_id": normalized_scope,
                "diagnostics": {"history_seed_error": type(exc).__name__}}
    recent_tracks = [item for item in (seed.get("history_track_snapshots") or [])
                     if int(item.get("play_count") or 0) > 0][:limit]
    top_tracks = list(seed.get("top_track_snapshots") or [])[:limit]
    last_played = recent_tracks[:limit]
    frequent_tracks = list(seed.get("frequent_track_snapshots") or [])[:limit]
    diagnostics.update(dict(seed.get("_diagnostics") or {}))
    return {
        "status": "success",
        "user_scope_id": normalized_scope,
        "older_plays": older_plays(seed, time.time()),
        "recent_track_snapshots": recent_tracks,
        "top_track_snapshots": top_tracks,
        "last_played_tracks": last_played,
        "frequent_track_snapshots": frequent_tracks,
        "acknowledged_play_keys": list(seed.get("acknowledged_play_keys") or []),
        "recent_track_ids": list(seed.get("recent_track_ids") or [])[:limit],
        "top_track_ids": list(seed.get("top_track_ids") or [])[:limit],
        "diagnostics": diagnostics,
    }
