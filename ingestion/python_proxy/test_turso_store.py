from concurrent.futures import ThreadPoolExecutor
import os
import sqlite3
from contextlib import closing
from threading import Event
from types import SimpleNamespace

import pytest

from auralis_backend.recommend.turso_store import (
    TursoConnection,
    _argument,
    _error,
    _thread,
    _value,
    set_catalog_deadline,
    set_sqlite_busy_timeout,
    turso_store_url,
)


def test_turso_requires_explicit_selection(monkeypatch):
    monkeypatch.delenv("AURALIS_RECOMMENDATION_STORE_BACKEND", raising=False)
    monkeypatch.setenv("TURSO_DATABASE_URL", "libsql://example.turso.io")
    assert turso_store_url() is None
    monkeypatch.setenv("AURALIS_RECOMMENDATION_STORE_BACKEND", "turso")
    assert turso_store_url() == "https://example.turso.io"
    monkeypatch.setenv("TURSO_DATABASE_URL", "https://user:secret@example.turso.io")
    with pytest.raises(ValueError, match="TURSO_DATABASE_URL"):
        turso_store_url()


def test_turso_rows_and_rollback(monkeypatch):
    db = sqlite3.connect(":memory:", isolation_level=None)
    batches = []

    def send(_url, *, json, **_kwargs):
        batches.append([request["stmt"]["sql"] if request["type"] == "execute"
                        else request["type"] for request in json["requests"]])
        results = []
        for request in json["requests"]:
            if request["type"] == "close":
                if db.in_transaction:
                    db.rollback()
                continue
            stmt = request["stmt"]
            cursor = db.execute(stmt["sql"], tuple(map(_value, stmt["args"])))
            results.append(dict(type="ok", response=dict(type="execute", result={
                "cols": [{"name": col[0]} for col in cursor.description or ()],
                "rows": [list(map(_argument, row)) for row in cursor.fetchall()],
                "affected_row_count": max(cursor.rowcount, 0),
                "last_insert_rowid": cursor.lastrowid,
            })))
        return SimpleNamespace(status_code=200, json=lambda: {
            "baton": "test-baton" if db.in_transaction else None, "results": results,
        })

    monkeypatch.setattr(_thread, "session", SimpleNamespace(post=send), raising=False)
    monkeypatch.setenv("TURSO_AUTH_TOKEN", "test")
    with closing(db), closing(TursoConnection("https://example.turso.io")) as connection:
        set_sqlite_busy_timeout(connection, 50)
        connection.executescript("CREATE TABLE items(id INTEGER PRIMARY KEY, label TEXT);")
        connection.execute("BEGIN IMMEDIATE")
        connection.executemany("INSERT INTO items VALUES(?,?)", [(1, "first"), (2, "second")])
        assert connection.total_changes == 2
        rows = connection.execute("SELECT * FROM items ORDER BY id")
        assert [dict(row) for row in rows] == [{"id": 1, "label": "first"}, {"id": 2, "label": "second"}]
        connection.rollback()
        assert connection.execute("SELECT count(*) FROM items").fetchone()[0] == 0
        connection.execute("INSERT INTO items VALUES(?,?)", (3, b"fixture"))
        connection.commit()
        assert connection.execute("SELECT label FROM items WHERE id=3").fetchone()[0] == b"fixture"
        assert connection.execute_atomic(
            "UPDATE items SET label = ? WHERE id = 3", ("committed",), priority=True,
        ).rowcount == 1
        assert batches[-1] == ["UPDATE items SET label = ? WHERE id = 3", "close"]
        with connection:
            connection.execute("INSERT INTO items VALUES(?,?)", (4, "context manager"))
        with pytest.raises(ValueError, match="cancel"):
            with connection:
                connection.execute("DELETE FROM items")
                raise ValueError("cancel")
        assert [row[0] for row in connection.execute("SELECT id FROM items ORDER BY id")] == [3, 4]
        set_catalog_deadline(connection, 0)
        with pytest.raises(sqlite3.OperationalError, match="read budget expired"):
            connection.execute("SELECT 1")


def test_turso_error_keeps_sqlite_busy_code():
    error = _error("SQLITE_BUSY_SNAPSHOT")
    assert isinstance(error, sqlite3.OperationalError)
    assert error.sqlite_errorcode & 0xff == sqlite3.SQLITE_BUSY


@pytest.mark.skipif(os.name != "posix", reason="the staging write lock uses POSIX flock")
def test_staging_writer_waits_while_readers_can_continue(monkeypatch, tmp_path):
    monkeypatch.setenv("TURSO_AUTH_TOKEN", "test")
    monkeypatch.setenv("AURALIS_TURSO_WRITE_LOCK", str(tmp_path / "turso-writer.lock"))
    writer_queued = Event()
    writer_called_server = Event()
    address = "https://example.turso.io"

    def send(_url, *, json, **_kwargs):
        results = []
        for operation in json["requests"]:
            if operation["type"] == "execute":
                results.append({"type": "ok", "response": {"type": "execute", "result": {
                    "cols": [], "rows": [], "affected_row_count": 0,
                }}})
        return SimpleNamespace(status_code=200, json=lambda: {
            "baton": None if json["requests"][-1]["type"] == "close" else "test-baton",
            "results": results,
        })

    def second_writer():
        def send_write(*args, **kwargs):
            writer_called_server.set()
            return send(*args, **kwargs)

        _thread.session = SimpleNamespace(post=send_write)
        with closing(TursoConnection(address)) as connection:
            writer_queued.set()
            connection.execute("INSERT INTO items DEFAULT VALUES")
            connection.commit()

    monkeypatch.setattr(_thread, "session", SimpleNamespace(post=send), raising=False)
    with closing(TursoConnection(address)) as first, ThreadPoolExecutor(max_workers=1) as pool:
        first.execute("BEGIN IMMEDIATE")
        pending = pool.submit(second_writer)
        try:
            assert writer_queued.wait(1)
            assert not writer_called_server.wait(.15)
            with closing(TursoConnection(address)) as reader:
                reader.execute("SELECT 1")
        finally:
            first.rollback()
        pending.result(timeout=2)
        assert writer_called_server.is_set()


@pytest.mark.parametrize("encoded", ["AP8=", "AP8"])
def test_turso_binary_cells_with_optional_padding(encoded):
    assert _value({"type": "blob", "base64": encoded}) == b"\x00\xff"

