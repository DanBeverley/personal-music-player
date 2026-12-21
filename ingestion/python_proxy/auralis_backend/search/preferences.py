"""Small, account-scoped memory for explicit web search selections."""
from __future__ import annotations

import json
import time
from difflib import SequenceMatcher
from typing import Any

from ..recommend.store_runtime import (
    init_recommendation_store,
    open_recommendation_store_connection,
)
from ..domain.catalog import normalize_catalog_text


SOURCE = "web_search_selection"


def _text(value: Any) -> str:
    return str(value or "").strip()


def _query_key(query: str) -> str:
    return normalize_catalog_text(query)


def _is_title_related(query_key: str, title_key: str, artist_key: str) -> bool:
    if not query_key or not title_key or len(query_key) < 3:
        return False
    if query_key == title_key or query_key in title_key:
        return True
    if title_key in query_key:
        extra = set(query_key.replace(title_key, " ").split())
        # A query that adds an explicit different artist/version qualifier must
        # keep its intent and cannot be rewritten from a clicked result.
        return not extra or extra.issubset(set(artist_key.split()))
    return (len(query_key.split()) == len(title_key.split()) and
            SequenceMatcher(None, query_key, title_key).ratio() >= 0.72)


def remember_selected_query(server: Any, *, user_scope_id: str, query: str,
                            item: dict[str, Any]) -> bool:
    scope = _text(user_scope_id)
    query = _text(query)
    title = _text(item.get("title"))
    artist = _text(item.get("artist"))
    entity_key = _text(item.get("canonical_recording_id") or
                       item.get("recording_id") or item.get("id") or
                       item.get("track_key"))
    query_key = _query_key(query)
    title_key = _query_key(title)
    if (not scope or scope.lower() in {"guest", "anonymous", ""} or
            not query_key or not title_key or not entity_key or
            not artist or _query_key(artist) in {"unknown", "unknown artist"} or
            len(query_key) < 3):
        return False
    # Record selections for title-first searches only.
    if not _is_title_related(query_key, title_key, _query_key(artist)):
        return False
    payload = json.dumps({"source": SOURCE, "title": title, "artist": artist,
                          "selected_id": _text(item.get("id") or item.get("track_key")),
                          "canonical_recording_id": entity_key}, ensure_ascii=False)
    init_recommendation_store(server)
    connection = open_recommendation_store_connection(server)
    try:
        connection.execute(
            """INSERT INTO search_query_memory(
                 user_scope_id, query_key, entity_type, entity_key, title_key,
                 artist_key, score, confidence, event_count, payload_json, updated_at
               ) VALUES (?, ?, 'track', ?, ?, ?, 1.0, 0.9, 1, ?, ?)
               ON CONFLICT(user_scope_id, query_key, entity_type, entity_key)
               DO UPDATE SET score=search_query_memory.score+1.0,
                 confidence=max(search_query_memory.confidence, 0.9),
                 event_count=search_query_memory.event_count+1,
                 payload_json=excluded.payload_json, updated_at=excluded.updated_at
            """, [scope, query_key, entity_key, title_key,
                  _query_key(artist), payload, time.time()])
        connection.commit()
        return True
    finally:
        connection.close()


def selected_index(server, scope, query, tracks):
    """Find the latest explicit choice inside the current inventory only."""
    key = _query_key(query)
    if not scope or scope.startswith("guest") or scope == "anonymous" or len(key) < 3 or not tracks:
        return None
    from contextlib import closing
    import sqlite3
    try:
        with closing(open_recommendation_store_connection(server)) as db:
            row = db.execute(
                """SELECT entity_key, json_extract(payload_json, '$.selected_id')
                   FROM search_query_memory
                   WHERE user_scope_id=? AND query_key=? AND entity_type='track'
                     AND json_extract(payload_json, '$.source')=?
                   ORDER BY updated_at DESC, entity_key LIMIT 1""",
                (scope, key, SOURCE),
            ).fetchone()
    except (sqlite3.Error, OSError, AttributeError):
        return None
    if row:
        identities = {str(v) for v in row if v}
        for index, item in enumerate(tracks):
            if identities.intersection(str(item[k]) for k in
                    ("canonical_recording_id", "recording_id", "id", "track_key") if item.get(k)):
                return index
    return None
