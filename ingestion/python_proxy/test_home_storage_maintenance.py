from __future__ import annotations

from contextlib import closing
import gzip
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import sqlite3
from threading import Event
from types import SimpleNamespace

import pytest

from auralis_backend.api.playback_metrics import PlaybackMetric
from auralis_backend.home_feed.artifact_storage import expand_payload, read_payload, store_payload
from auralis_backend.home_feed.contracts import HomeJobType, home_supply_profile_fingerprint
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


def _deployment_module(name):
    source = Path(__file__).resolve().parents[2] / "deploy/production" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, source)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _retention_store(path):
    def connect():
        db = sqlite3.connect(path)
        db.row_factory = sqlite3.Row
        return db

    repositories = HomeRepositorySet(connect)
    with closing(connect()) as db:
        db.execute("""CREATE TABLE recommendation_feature_store (
            namespace TEXT NOT NULL, entity_id TEXT NOT NULL, model_id TEXT,
            payload_json TEXT NOT NULL, updated_at REAL NOT NULL DEFAULT 0,
            PRIMARY KEY(namespace, entity_id))""")
        db.execute("""CREATE TABLE recommendation_model_versions (
            id TEXT, source_signature TEXT, model_kind TEXT, created_at REAL,
            is_active INTEGER, artifact_json TEXT)""")
    return connect, repositories


def test_space_report_accounts_for_the_table_and_its_indexes(tmp_path):
    database = tmp_path / "recommendation_store.sqlite"
    with closing(sqlite3.connect(database)) as db, db:
        db.execute("CREATE TABLE bench (name TEXT PRIMARY KEY, payload BLOB)")
        db.execute("INSERT INTO bench VALUES ('fixture', zeroblob(32768))")
    before = database.read_bytes()
    report = _deployment_module("runtime_retention").space_report(database)
    assert report["allocated_bytes"] == len(before)
    assert report["reusable_bytes"] == 0
    with closing(sqlite3.connect(database)) as db:
        has_dbstat = db.execute("SELECT sqlite_compileoption_used('ENABLE_DBSTAT_VTAB')").fetchone()[0]
    if has_dbstat:
        assert report["table_and_index_bytes"]["bench"] >= 32768
        assert "sqlite_autoindex_bench_1" not in report["table_and_index_bytes"]
    else:
        assert report["table_and_index_bytes"] is None
    assert database.read_bytes() == before


def test_retention_sweeps_only_verified_expired_cache_namespaces(tmp_path):
    from auralis_backend.recommend.store_runtime import pack_local_json

    retention = _deployment_module("runtime_retention")
    path = tmp_path / "store.sqlite"
    connect, _ = _retention_store(path)
    acquisition = "discovery_acquisition_job"
    playback = "playback_stream_resolution"
    expired = '{"expires_at":99,"state":"resolved"}'
    kept = [
        (acquisition, "pending", "structured-acquisition", '{"expires_at":99,"state":"pending"}'),
        (acquisition, "retry", "structured-acquisition", '{"expires_at":99,"state":"retryable"}'),
        (acquisition, "fresh", "structured-acquisition", '{"expires_at":101,"state":"resolved"}'),
        (playback, "legacy", "other", expired),
        (playback, "corrupt", "youtube", "{"),
        (playback, "unknown-expiry", "youtube", '{"expires_at":0}'),
        ("lyrics", "a", "youtube", expired),
    ]
    candidates = [(namespace, identity, model, expired)
                  for namespace, model in ((acquisition, "structured-acquisition"), (playback, "youtube"))
                  for identity in ("a", "b", "c")]
    packed = pack_local_json(json.dumps({"expires_at": 99, "state": "resolved", "detail": "x" * 256}))
    assert isinstance(packed, bytes)
    candidates[0] = (*candidates[0][:3], packed)
    byte_budget = 2 * max(len(expired), len(packed))
    with closing(connect()) as db, db:
        db.executemany("""INSERT INTO recommendation_feature_store
            (namespace, entity_id, model_id, payload_json) VALUES (?, ?, ?, ?)""", kept + candidates)
    preview = retention.maintain(path, now=100, max_rows=2, max_payload_bytes=byte_budget)
    assert preview[acquisition]["removed"] == preview[playback]["removed"] == 0
    for _ in range(5):
        result = retention.maintain(path, apply=True, now=100, max_rows=2,
                                    max_payload_bytes=byte_budget)
        assert sum(result[ns]["removed"] for ns in (acquisition, playback)) <= 2
        assert sum(result[ns]["payload_bytes"] for ns in (acquisition, playback)) <= byte_budget
        assert all(result[ns]["scanned"] <= 4 for ns in (acquisition, playback))
    with closing(connect()) as db:
        assert set(map(tuple, db.execute("""SELECT namespace, entity_id, model_id, payload_json
            FROM recommendation_feature_store"""))) == set(kept)


def test_retention_budgets_terminal_job_bytes_and_preserves_live_jobs(tmp_path):
    retention = _deployment_module("runtime_retention")
    path = tmp_path / "store.sqlite"
    connect, repositories = _retention_store(path)
    now = 10 * retention.DAY
    jobs = [
        repositories.jobs.enqueue("listener", HomeJobType.COMPOSE_FEED, f"job-{i}",
                                  payload={"value": "x" * 40}, now=1)
        for i in range(3)
    ]
    with closing(connect()) as db, db:
        db.executemany("UPDATE home_feed_jobs SET status='succeeded' WHERE job_id=?",
                       [(job.job_id,) for job in jobs[:2]])
        size, = db.execute("SELECT length(payload_json) FROM home_feed_jobs").fetchone()

    result = retention.maintain(path, apply=True, now=now, max_payload_bytes=size)

    assert result["home_feed_jobs"]["payload_bytes"] == 2 * size
    assert result["home_feed_jobs"]["removed"] == 1
    assert repositories.jobs.get(jobs[2].job_id) is not None


def test_backup_verifier_reads_compressed_archive_once_and_rejects_bad_crc(tmp_path, monkeypatch):
    backup = _deployment_module("runtime_backup")
    source = tmp_path / "runtime"
    source.mkdir()
    database = source / "recommendation_store.sqlite"
    with closing(sqlite3.connect(database)) as db:
        db.execute("CREATE TABLE example (value TEXT)")
        db.commit()
    archive = tmp_path / "backup.tar.gz"
    expected = backup._archive_runtime(source, archive)
    original = archive.read_bytes()
    opens = []
    open_path = Path.open

    def counted(path, *args, **kwargs):
        if path == archive:
            opens.append(path)
        return open_path(path, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "open", counted)
        proof = backup.verify_archive(archive, expected)
    assert opens == [archive]
    assert proof["archive_sha256"] == hashlib.sha256(original).hexdigest()
    assert proof["members"] == expected

    bad_crc = original[:-8] + bytes([original[-8] ^ 1]) + original[-7:]
    archive.write_bytes(bad_crc)
    with pytest.raises(gzip.BadGzipFile):
        backup.verify_archive(archive, expected)
    archive.write_bytes(original[:-4])
    with pytest.raises(EOFError):
        backup.verify_archive(archive, expected)


def test_compact_backup_and_restore_preserve_rowids_and_keep_good_runtime(tmp_path):
    backup = _deployment_module("runtime_backup")
    source = tmp_path / "runtime"
    source.mkdir()
    database = source / "recommendation_store.sqlite"
    with closing(sqlite3.connect(database)) as db, db:
        db.execute("CREATE TABLE example (value TEXT)")
        db.executemany("INSERT INTO example VALUES (zeroblob(32768))", [()] * 24)
        db.execute("DELETE FROM example WHERE rowid NOT IN (2, 24)")
    archive = backup.backup(source, tmp_path / "archives", compact_snapshots=True)
    destination = tmp_path / "restored"
    uid = os.getuid() if hasattr(os, "getuid") else 0
    gid = os.getgid() if hasattr(os, "getgid") else 0
    backup.restore(archive, destination, uid, gid)
    restored = destination / database.name
    assert restored.stat().st_size < database.stat().st_size / 2
    with closing(sqlite3.connect(restored)) as db:
        assert db.execute("SELECT rowid FROM example ORDER BY rowid").fetchall() == [(2,), (24,)]
    original = archive.read_bytes()
    archive.write_bytes(original[:-8] + bytes([original[-8] ^ 1]) + original[-7:])
    with pytest.raises(gzip.BadGzipFile):
        backup.restore(archive, destination, uid, gid)
    assert restored.is_file()
    assert not list(tmp_path.glob(".neatie-restore-*"))


def test_previous_feed_is_replaced_atomically_and_retention_keeps_current_and_ready(tmp_path):
    retention = _deployment_module("runtime_retention")
    connection, _ = _retention_store(tmp_path / "home.sqlite")
    now = 10 * retention.DAY
    with closing(connection()) as db:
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


def test_published_stable_supply_bounds_old_profiles_and_preserves_live_references(tmp_path):
    retention = _deployment_module("runtime_retention")
    path = tmp_path / "store.sqlite"
    connect, repositories = _retention_store(path)
    now = 10 * retention.DAY
    old = now - 5 * retention.DAY
    with closing(connect()) as db:
        db.executemany(
            """INSERT INTO home_candidate_snapshots
              (snapshot_id,user_scope_id,profile_fingerprint,generated_at,expires_at,
               payload_json,content_hash,created_at)
              VALUES (?,?,?,?,?,'{}','fixture',?)""",
            [(f"old-{i}", "listener", f"profile-{i}", old+i, old+i+300, old+i)
             for i in range(30)]
            + [
                ("stable", "listener", home_supply_profile_fingerprint("listener"), old, old+300, old),
                ("uncut", "other", "previous-profile", old, old+300, old),
                ("recent", "listener", "recent-profile", now-60, now+300, now-60),
            ],
        )
        db.executemany(
            """INSERT INTO home_feed_artifacts
              (artifact_id,user_scope_id,candidate_snapshot_id,created_at,expires_at,
               payload_json,content_hash)
              VALUES (?,'listener',?,?,?,'{}','fixture')""",
            [("current", "stable", now-600, now+300),
             ("ready", "old-2", now-600, now+300)],
        )
        db.execute(
            """INSERT INTO home_feed_state
              (user_scope_id,active_artifact_id,ready_artifact_ids_json,updated_at)
              VALUES ('listener','current','["ready"]',?)""",
            (now,),
        )
        db.commit()
    repositories.jobs.enqueue("listener", HomeJobType.COMPOSE_FEED, "fixture",
                              payload={"candidate_snapshot_id": "old-3"}, now=now)

    result = retention.maintain(path, apply=True, now=now)

    assert result["home_candidate_snapshots"]["removed"] == 17
    with closing(connect()) as db:
        kept = {row[0] for row in db.execute("SELECT snapshot_id FROM home_candidate_snapshots")}
        assert kept == {"stable", "uncut", "recent", "old-2", "old-3",
                        *(f"old-{i}" for i in range(19, 30))}
        assert db.execute("PRAGMA quick_check").fetchone()[0] == "ok"


def test_database_target_can_wake_retention_and_still_requires_a_backup(tmp_path, monkeypatch):
    directory = Path(__file__).resolve().parents[2] / "deploy/production"
    monkeypatch.syspath_prepend(str(directory))
    maintenance = _deployment_module("runtime_maintenance")
    monkeypatch.setattr(maintenance.shutil, "disk_usage", lambda _: SimpleNamespace(free=4 * 1024**3))
    runtime = tmp_path / "runtime"
    backups = tmp_path / "backups"
    runtime.mkdir()
    backups.mkdir()
    database = runtime / "recommendation_store.sqlite"
    with closing(sqlite3.connect(database)) as db:
        db.execute("CREATE TABLE fixture (payload BLOB)")
    (runtime / "background-demand.touch").touch()

    idle = maintenance.run(runtime, backups, tmp_path)
    assert idle["skipped"] == "recent_or_unknown_demand"
    assert idle["storage"]["database_live_bytes"] > 0
    pressured = maintenance.run(runtime, backups, tmp_path, database_target_bytes=1)
    assert pressured["failed"] == "no_verified_backup"


def test_working_inventory_retains_lookup_ids_without_retaining_lineage():
    retention = _deployment_module("runtime_retention")
    refs = set()
    retention._references({
        "generation_id": "current",
        "base_generation_id": "older",
        "acquisition_ledger": {
            "consolidation_fragment_ids": ["merged"],
            "expired_generation_id": "expired",
            "candidate_snapshot_id": "requested",
        },
    }, None, refs, inventory=True)
    assert refs == {"current", "requested"}


def test_retention_retries_a_write_conflict_within_one_budget(tmp_path, monkeypatch):
    directory = Path(__file__).resolve().parents[2] / "deploy/production"
    monkeypatch.syspath_prepend(str(directory))
    maintenance = _deployment_module("runtime_maintenance")
    reserve = maintenance.backup_reserve_bytes()
    (tmp_path / "neatie-runtime-fixture.tar.gz.verified.json").touch()
    monkeypatch.setattr(maintenance, "storage_status", lambda *_: {
        "database_live_bytes": 2,
        "runtime_free_bytes": 2 * reserve,
        "staging_free_bytes": 1,
        "staging_required_bytes": 1,
        "archive_free_bytes": reserve,
    })
    ticks = iter([100, 101, 109, 112])
    monkeypatch.setattr(maintenance, "time", SimpleNamespace(monotonic=lambda: next(ticks)))
    budgets = []

    def execute(command, **_):
        budgets.append(int(command[command.index("--budget-seconds") + 1]))
        return SimpleNamespace(returncode=1, stderr="sqlite3.OperationalError: database is locked")

    monkeypatch.setattr(maintenance.subprocess, "run", execute)
    result = maintenance.run(tmp_path, tmp_path, budget_seconds=10, database_target_bytes=1)
    assert budgets == [9, 1]
    assert result["failed"] == "retention_write_conflict_or_budget_exhausted"


def test_small_backup_reserve_checks_source_and_rejects_invalid_retention_before_copy(tmp_path, monkeypatch):
    backup = _deployment_module("runtime_backup")
    source = tmp_path / "runtime"
    source.mkdir()
    archives = tmp_path / "archives"
    reserve = 64 * 1024**2
    monkeypatch.setenv("NEATIE_BACKUP_RESERVE_BYTES", str(reserve))
    monkeypatch.setattr(backup.shutil, "disk_usage", lambda _: SimpleNamespace(free=reserve - 1))

    with pytest.raises(RuntimeError, match="backup_source_capacity_insufficient"):
        backup.backup(source, archives)
    with pytest.raises(ValueError, match="Keep at least three"):
        backup.backup(source, archives, retention_count=2)
    assert not archives.exists()


@pytest.mark.parametrize("limit_exceeded", [False, True])
def test_online_backup_pins_wal_and_releases_it_on_failure(tmp_path, monkeypatch, limit_exceeded):
    backup = _deployment_module("runtime_backup")
    runtime, archives, staging = (tmp_path / name for name in ("runtime", "archives", "staging"))
    runtime.mkdir()
    staging.mkdir()
    source = runtime / "recommendation_store.sqlite"
    original_open = backup._open_source_database
    commits = []

    with closing(sqlite3.connect(source)) as writer:
        assert writer.execute("PRAGMA journal_mode=WAL").fetchone() == ("wal",)
        writer.execute("CREATE TABLE events (revision INTEGER, payload BLOB)")
        writer.executemany("INSERT INTO events VALUES (0, zeroblob(16384))", [()] * 96)
        writer.commit()
        writer.execute("PRAGMA wal_checkpoint(TRUNCATE)")

        class ObservedConnection(sqlite3.Connection):
            def backup(self, target, *, pages, progress):
                def write_between_steps(status, remaining, total):
                    if remaining:
                        writer.execute("INSERT INTO events VALUES (1, zeroblob(4096))")
                        writer.commit()
                        commits.append(1)
                    progress(status, remaining, total)

                super().backup(target, pages=pages, progress=write_between_steps)

        def open_source(path, mode):
            assert (path, mode) == (source, "ro")
            return sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, factory=ObservedConnection)

        monkeypatch.setattr(backup, "_open_source_database", open_source)
        if limit_exceeded:
            monkeypatch.setattr(backup, "SQLITE_WAL_GROWTH_LIMIT_BYTES", 1)
            with pytest.raises(RuntimeError, match="backup_sqlite_wal_budget_exhausted"):
                backup.backup(runtime, archives, staging_dir=staging)
            assert list(archives.iterdir()) == []
            assert list(staging.iterdir()) == []
        else:
            archive = backup.backup(runtime, archives, staging_dir=staging)
            receipt = json.loads(archive.with_name(archive.name + ".verified.json").read_text())
            database_stage, = receipt["timings"]["database_stages"]
            assert database_stage["database"] == source.name
            assert database_stage["method"] == "online_copy"
            assert database_stage["busy_steps"] == 0
            assert database_stage["copy_seconds"] >= 0
            assert database_stage["quick_check_seconds"] >= 0
            restored = tmp_path / "restored"
            monkeypatch.setattr(backup, "_open_source_database", original_open)
            monkeypatch.setattr(backup, "_chown_tree", lambda *_: None)
            backup.restore(archive, restored, 0, 0)
            with closing(sqlite3.connect(restored / source.name)) as recovered:
                assert recovered.execute("SELECT COUNT(*), MAX(revision) FROM events").fetchone() == (96, 0)

        assert commits
        assert writer.execute("SELECT MAX(revision) FROM events").fetchone() == (1,)
        assert writer.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0] == 0


def _sqlite_busy(tmp_path):
    path = tmp_path / "locked.sqlite"
    with closing(sqlite3.connect(path)) as lock, closing(sqlite3.connect(path, timeout=0)) as other:
        lock.execute("BEGIN IMMEDIATE")
        with pytest.raises(sqlite3.OperationalError) as caught:
            other.execute("BEGIN IMMEDIATE")
    return caught.value


def test_worker_lane_recovers_from_locked_jobs_and_diagnostic_writes(tmp_path, monkeypatch):
    from auralis_backend.home_feed import worker
    from auralis_backend.recommend import maintenance_runtime as maintenance

    busy = _sqlite_busy(tmp_path)
    stop = Event()
    attempts, diagnostics = [], []

    class Worker:
        def __init__(self, *_args, **_kwargs):
            pass

        def run_once(self):
            attempts.append(1)
            if len(attempts) == 1:
                raise busy
            if len(attempts) == 2:
                raise ValueError("fixture job failure")
            stop.set()
            return SimpleNamespace(claimed=True)

    def record(field, _value, *, busy_timeout_ms):
        assert busy_timeout_ms == 250
        diagnostics.append(field)
        raise busy

    monkeypatch.setattr(worker, "HomeFeedWorker", Worker)
    monkeypatch.setattr(maintenance, "_recommendation_sync_state_set", record)
    monkeypatch.setattr(stop, "wait", lambda _duration: False)
    maintenance._home_feed_lane_loop(None, stop, "compose", (), "fixture")

    assert len(attempts) == 3
    assert diagnostics == ["home_worker_compose_last_error", "home_worker_compose_last_run_at"]


def test_worker_maintenance_reports_busy_for_a_retry_without_writing_error_state(tmp_path, monkeypatch):
    from auralis_backend.recommend import maintenance_runtime as maintenance

    busy = _sqlite_busy(tmp_path)

    def initialize():
        raise busy

    def record(*_args, **_kwargs):
        pytest.fail("A locked maintenance cycle should report to its caller, without writing to SQLite")

    monkeypatch.setattr(maintenance, "_recommendation_init_store_db", initialize, raising=False)
    monkeypatch.setattr(maintenance, "_recommendation_sync_state_set", record)
    cycle = maintenance._recommendation_run_maintenance_cycle.__wrapped__()
    assert cycle["sqlite_busy"] is True
    assert cycle["trained"] is False


def test_playback_metrics_reject_account_id_and_disconnected_stall_end():
    base = {"attempt_id": "a" * 32, "kind": "selection"}
    assert PlaybackMetric(**base, event="attempt").event == "attempt"
    with pytest.raises(ValueError):
        PlaybackMetric(**base, event="attempt", user_scope_id="private")
    with pytest.raises(ValueError):
        PlaybackMetric(**base, event="stall_end", duration_ms=60)
