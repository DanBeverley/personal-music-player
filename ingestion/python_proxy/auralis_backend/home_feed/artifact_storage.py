"""Backward-readable Home feed payload encoding and previous-feed ownership."""
from __future__ import annotations

import json
import os
import sqlite3
import zlib


_MAGIC = b"NEATIE-HOME-Z1\0"
_MIN_BYTES = 16 * 1024
_MAX_BYTES = 128 * 1024 * 1024


def store_payload(raw: str, *, enabled: bool | None = None) -> str | bytes:
    if enabled is None:
        enabled = os.environ.get("NEATIE_COMPRESS_HOME_FEEDS", "").lower() in {"1", "true"}
    if not enabled:
        return raw
    data = raw.encode("utf-8")
    if not _MIN_BYTES <= len(data) <= _MAX_BYTES:
        return raw
    packed = _MAGIC + zlib.compress(data, level=3)
    return packed if len(packed) < len(data) else raw


def expand_payload(raw: str | bytes) -> str:
    if isinstance(raw, str):
        return raw
    if not isinstance(raw, bytes) or not raw.startswith(_MAGIC):
        raise ValueError("Unknown Home feed payload format")
    decompressor = zlib.decompressobj()
    try:
        data = decompressor.decompress(raw[len(_MAGIC):], _MAX_BYTES + 1)
        if len(data) > _MAX_BYTES or not decompressor.eof or decompressor.unused_data:
            raise ValueError("Invalid Home feed compressed payload length")
        return data.decode("utf-8")
    except (UnicodeError, zlib.error) as exc:
        raise ValueError("Unreadable Home feed compressed payload") from exc


def read_payload(raw: str | bytes) -> dict:
    result = json.loads(expand_payload(raw))
    if not isinstance(result, dict):
        raise ValueError("Home feed payload must be an object")
    return result


def ensure_previous_feed_schema(db: sqlite3.Connection) -> None:
    db.execute("""
        CREATE TABLE IF NOT EXISTS home_feed_previous (
            user_scope_id TEXT PRIMARY KEY,
            artifact_id TEXT NOT NULL,
            retired_at REAL NOT NULL
        )
    """)
    # Track changes made by current and rollback writers in the same transaction.
    db.execute("""
        CREATE TRIGGER IF NOT EXISTS home_feed_record_previous
        AFTER UPDATE OF active_artifact_id ON home_feed_state
        WHEN OLD.active_artifact_id <> '' AND OLD.active_artifact_id <> NEW.active_artifact_id
          AND EXISTS (
              SELECT 1 FROM home_feed_artifacts
              WHERE artifact_id = OLD.active_artifact_id AND user_scope_id = OLD.user_scope_id
          )
        BEGIN
            INSERT INTO home_feed_previous (user_scope_id, artifact_id, retired_at)
            VALUES (OLD.user_scope_id, OLD.active_artifact_id, NEW.updated_at)
            ON CONFLICT(user_scope_id) DO UPDATE SET
                artifact_id = excluded.artifact_id, retired_at = excluded.retired_at;
        END
    """)
    db.execute("""
        CREATE TRIGGER IF NOT EXISTS home_feed_remove_previous
        AFTER DELETE ON home_feed_state
        BEGIN
            DELETE FROM home_feed_previous WHERE user_scope_id = OLD.user_scope_id;
        END
    """)
