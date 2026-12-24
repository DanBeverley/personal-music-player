from __future__ import annotations

import time

from auralis_backend.runtime_context import resolve_server


def _recommendation_collaborative_neighbor_tracks(track_id: str, limit: int = 12):
    server = resolve_server()
    normalized_track_id = server._recommendation_trim_text(track_id)
    if not normalized_track_id:
        return []
    model = server._recommendation_get_collaborative_model()
    if not isinstance(model, dict) or not model.get("ready"):
        return []
    neighbor_ids = [
        server._recommendation_trim_text(item.get("track_id"))
        for item in (model.get("item_neighbors") or {}).get(normalized_track_id, [])[:limit]
        if server._recommendation_trim_text(item.get("track_id"))
    ]
    return _recommendation_fetch_tracks_for_ids(neighbor_ids, limit=limit)


def _recommendation_collaborative_track_scores(track, profile):
    from auralis_backend.domain.collaborative import track_scores
    return track_scores(resolve_server(), track, profile)


def _recommendation_fetch_tracks_for_ids(track_ids, limit: int = 12):
    server = resolve_server()
    ordered_ids = []
    seen = set()
    lookup_cap = min(max(limit + server.RECOMMENDATION_TRACK_LOOKUP_EXTRA, limit), 48)
    for raw_id in track_ids or []:
        normalized_id = server._recommendation_trim_text(raw_id)
        if not normalized_id or normalized_id in seen:
            continue
        seen.add(normalized_id)
        ordered_ids.append(normalized_id)
        if len(ordered_ids) >= lookup_cap:
            break
    if not ordered_ids:
        return []

    futures = {}
    resolved = {}
    deadline = time.time() + server.RECOMMENDATION_TRACK_FETCH_BUDGET_SECONDS
    for track_id in ordered_ids:
        cached = server._recommendation_cached_track(track_id)
        if cached is not None:
            resolved[track_id] = cached
        else:
            futures[track_id] = server.recommendation_executor.submit(
                server._recommendation_fetch_track_for_id,
                track_id,
            )

    tracks = []
    for track_id in ordered_ids:
        if len(tracks) >= limit or time.time() >= deadline:
            break
        track = resolved.get(track_id)
        if track is None:
            future = futures.get(track_id)
            if future is not None:
                try:
                    remaining = max(deadline - time.time(), 0.0)
                    if remaining <= 0:
                        break
                    track = future.result(
                        timeout=min(
                            server.RECOMMENDATION_TRACK_FETCH_PER_FUTURE_TIMEOUT_SECONDS,
                            remaining,
                        )
                    )
                except Exception:
                    track = None
        if track is not None:
            tracks.append(track)
    for future in futures.values():
        if not future.done():
            future.cancel()
    return tracks


def _recommendation_track_signature(track) -> str:
    server = resolve_server()
    if not isinstance(track, dict):
        return ""
    track_id = server._recommendation_trim_text(
        track.get("id") or track.get("videoId") or track.get("video_id")
    )
    if track_id:
        return f"id:{track_id}"
    title = server._normalize_text(track.get("title") or track.get("name") or "")
    artist = server._normalize_text(
        track.get("channel") or track.get("author") or track.get("artist") or ""
    )
    album = server._normalize_text(track.get("album") or track.get("album_title") or "")
    if not title and not artist:
        return ""
    return f"track:{title}|{artist}|{album}"
