from __future__ import annotations

from contextlib import closing
import importlib.util
import json
from pathlib import Path
import sqlite3

import pytest

from auralis_backend.api.playback_metrics import PlaybackMetric
from auralis_backend.home_feed.artifact_storage import expand_payload, read_payload, store_payload
from auralis_backend.home_feed.repositories import HomeRepositorySet


def test_home_payload_roundtrips_and_rejects_truncation():
    raw = json.dumps({"rows": [{"title": "Bài hát", "items": ["song"] * 5000}]},
                     ensure_ascii=False, separators=(",", ":"))
    packed = store_payload(raw, enabled=True)
    assert isinstance(packed, bytes)
    assert len(packed) < len(raw.encode())
    assert expand_payload(packed) == raw
    assert read_payload(packed) == read_payload(raw)
    with pytest.raises(ValueError):
        read_payload(packed[:-2])


def test_previous_feed_is_replaced_atomically_and_retention_keeps_current_and_ready(tmp_path):
    source = Path(__file__).resolve().parents[2] / "deploy/production/runtime_retention.py"
    spec = importlib.util.spec_from_file_location("runtime_retention_test", source)
    retention = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(retention)
    path = tmp_path / "home.sqlite"

    def connection():
        db = sqlite3.connect(path)
        db.row_factory = sqlite3.Row
        return db

    HomeRepositorySet(connection)
    now = 10 * retention.DAY
    with closing(connection()) as db:
        db.execute("""CREATE TABLE recommendation_feature_store (
            namespace TEXT, model_id TEXT, payload_json TEXT)""")
        db.execute("""CREATE TABLE recommendation_model_versions (
            id TEXT, source_signature TEXT, model_kind TEXT, created_at REAL,
            is_active INTEGER, artifact_json TEXT)""")
        db.executemany("""INSERT INTO home_feed_artifacts (
                artifact_id, user_scope_id, candidate_snapshot_id,
                created_at, expires_at, payload_json, content_hash
            ) VALUES (?, 'listener', '', ?, ?, '{}', 'fixture')""",
            [(name, now - 1800, now + 3600) for name in
             ("old", "previous", "current", "next-1", "next-2")]
            + [("building", now - 60, now + 3600)])
        db.execute("""INSERT INTO home_feed_state (user_scope_id,active_artifact_id,updated_at)
                    VALUES ('listener','old',?)""", (now - 1800,))
        db.execute("""UPDATE home_feed_state SET active_artifact_id='previous',updated_at=?
                    WHERE user_scope_id='listener'""", (now - 1500,))
        db.execute("""UPDATE home_feed_state SET active_artifact_id='current',updated_at=?,
                    ready_artifact_ids_json='["next-1","next-2"]' WHERE user_scope_id='listener'""",
                   (now - 30,))
        assert db.execute("SELECT artifact_id FROM home_feed_previous").fetchone()[0] == "previous"
        db.execute("UPDATE home_feed_artifacts SET expires_at = 0 WHERE artifact_id = 'previous'")
        planned, _ = retention.plan(db, now)
        assert planned["home_feed_artifacts"] == ["old"]
        db.execute("DELETE FROM home_feed_state WHERE user_scope_id = 'listener'")
        assert db.execute("SELECT COUNT(*) FROM home_feed_previous").fetchone()[0] == 0


def test_playback_metrics_reject_account_id_and_disconnected_stall_end():
    base = {"attempt_id": "a" * 32, "kind": "selection"}
    assert PlaybackMetric(**base, event="attempt").event == "attempt"
    with pytest.raises(ValueError):
        PlaybackMetric(**base, event="attempt", user_scope_id="private")
    with pytest.raises(ValueError):
        PlaybackMetric(**base, event="stall_end", duration_ms=60)
