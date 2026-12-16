"""SQLite-style access to the hosted libSQL recommendation store."""
import base64
from collections import Counter
from itertools import islice
import json
import os
import re
import sqlite3
import sys
from threading import Lock, local
import time
from urllib.parse import urlsplit

import requests

if os.name == "posix":
    import fcntl


_thread = local()
_WRITES = {"INSERT", "UPDATE", "DELETE", "REPLACE"}
_SCHEMA_WRITES = {"CREATE", "ALTER", "DROP", "REINDEX", "ANALYZE", "VACUUM"}
_BUSY = {sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED}
_USAGE_INTERVAL = 60
_USAGE_TABLE = re.compile(r"\b(?:FROM|JOIN|INTO|UPDATE)\s+([a-z_][a-z_0-9]*)", re.I)
_usage_lock = Lock()
_usage_started = time.monotonic()
_usage_total = Counter()
_usage_reads = Counter()


def _record_usage(operations, results):
    global _usage_started
    with _usage_lock:
        for operation, item in zip(operations, results):
            if item["type"] != "ok":
                _usage_total["statement_errors"] += 1
                continue
            if item["response"]["type"] != "execute":
                continue
            result = item["response"]["result"]
            reads = result.get("rows_read", 0)
            _usage_total["rows_read"] += reads
            _usage_total["rows_written"] += result.get("rows_written", 0)
            _usage_total["statements"] += 1
            _usage_total["missing_counters"] += int("rows_read" not in result)
            if reads:
                sql = operation["stmt"]["sql"]
                name = "/".join(sorted(set(_USAGE_TABLE.findall(sql)))) or "other"
                if name not in _usage_reads and len(_usage_reads) >= 64:
                    name = "other"
                _usage_reads[name] += reads
        now = time.monotonic()
        elapsed = now - _usage_started
        if elapsed >= _USAGE_INTERVAL:
            report = {"process": os.path.basename(sys.argv[0]),
                      "seconds": round(elapsed, 1), **_usage_total,
                      "top_reads": _usage_reads.most_common(6)}
            print("[neatie:turso-usage] " + json.dumps(report), flush=True)
            _usage_total.clear()
            _usage_reads.clear()
            _usage_started = now


def _https_origin(raw: str) -> str:
    parsed = urlsplit(raw)
    if (parsed.scheme not in {"libsql", "https"} or not parsed.hostname
            or parsed.username or parsed.password or parsed.port
            or parsed.query or parsed.fragment or parsed.path not in {"", "/"}):
        raise ValueError("TURSO_DATABASE_URL must be a libSQL or HTTPS database URL")
    return "https://" + parsed.hostname


def turso_store_url() -> str | None:
    backend = os.environ.get("AURALIS_RECOMMENDATION_STORE_BACKEND", "sqlite").strip().lower()
    if backend == "sqlite":
        return None
    if backend != "turso":
        raise ValueError("AURALIS_RECOMMENDATION_STORE_BACKEND must be sqlite or turso")
    return _https_origin(os.environ.get("TURSO_DATABASE_URL", "").strip())


class TransientTursoError(sqlite3.OperationalError):
    """A lost or unavailable remote response, with no assumed write outcome."""


def sqlite_temporarily_unavailable(error):
    return isinstance(error, TransientTursoError) or isinstance(error, sqlite3.OperationalError) and (
        (getattr(error, "sqlite_errorcode", -1) & 0xff) in _BUSY
    )


def execute_single_write(connection, statement, values=(), *, priority=False):
    if isinstance(connection, TursoConnection):
        return connection.execute_atomic(statement, values, priority=priority)
    with connection:
        return connection.execute(statement, values)


def begin_priority_write(connection):
    if isinstance(connection, TursoConnection):
        connection.begin_priority_write()
    else:
        connection.execute("BEGIN IMMEDIATE")


def _error(code: str, message: str = "", *, transient=False):
    number = getattr(sqlite3, code, sqlite3.SQLITE_ERROR)
    if not isinstance(number, int):
        number = sqlite3.SQLITE_ERROR
    if transient:
        error_type = TransientTursoError
    elif number & 0xff == sqlite3.SQLITE_CONSTRAINT:
        error_type = sqlite3.IntegrityError
    else:
        error_type = sqlite3.OperationalError
    error = error_type(message or f"Turso operation failed ({code})")
    error.sqlite_errorcode = number
    error.sqlite_errorname = code
    return error


def _argument(value):
    if value is None:
        return {"type": "null"}
    if isinstance(value, bytes):
        return {"type": "blob", "base64": base64.b64encode(value).decode("ascii")}
    if isinstance(value, str):
        return {"type": "text", "value": value}
    if isinstance(value, int):
        return {"type": "integer", "value": str(int(value))}
    if isinstance(value, float):
        return {"type": "float", "value": value}
    raise TypeError(f"Unsupported Turso argument type: {type(value).__name__}")


def _value(cell):
    kind = cell["type"]
    if kind == "blob":
        encoded = cell["base64"]
        return base64.b64decode(encoded + "=" * (-len(encoded) % 4), validate=True)
    value = cell.get("value")
    if kind == "integer":
        return int(value)
    if kind == "float":
        return float(value)
    return value


def _statement(sql, values=()):
    statement = {"sql": sql}
    if isinstance(values, dict):
        statement["named_args"] = [
            {"name": name, "value": _argument(value)} for name, value in values.items()
        ]
    else:
        statement["args"] = [_argument(value) for value in values]
    return {"type": "execute", "stmt": statement}


class _Row:
    def __init__(self, columns, values):
        self._columns = columns
        self._values = values

    def keys(self):
        return list(self._columns)

    def __getitem__(self, key):
        if isinstance(key, str):
            key = key.lower()
            for index, name in enumerate(self._columns):
                if key == name.lower():
                    return self._values[index]
            raise IndexError("No item with that key")
        return self._values[key]

    def __iter__(self):
        return iter(self._values)

    def __len__(self):
        return len(self._values)


class _Cursor:
    def __init__(self, result, *, write=False):
        self._columns = tuple(column["name"] for column in result["cols"])
        self._rows = iter(result["rows"])
        self.rowcount = result["affected_row_count"] if write else -1
        row_id = result.get("last_insert_rowid")
        self.lastrowid = int(row_id) if row_id is not None else None

    def fetchone(self):
        row = next(self._rows, None)
        return _Row(self._columns, tuple(map(_value, row))) if row is not None else None

    def fetchall(self):
        return list(self)

    def __iter__(self):
        return iter(self.fetchone, None)


class TursoConnection:
    def __init__(self, url):
        token = os.environ.get("TURSO_AUTH_TOKEN", "").strip()
        if not token:
            raise ValueError("TURSO_AUTH_TOKEN is required with the Turso recommendation store")
        if not hasattr(_thread, "session"):
            _thread.session = requests.Session()
        self._session = _thread.session
        self._headers = {"Authorization": f"Bearer {token}"}
        self._origin = self._route = url
        self._baton = None
        self._writing = False
        self._writer_lock_path = os.environ.get("AURALIS_TURSO_WRITE_LOCK", "").strip()
        if self._writer_lock_path and os.name != "posix":
            raise ValueError("AURALIS_TURSO_WRITE_LOCK requires a shared POSIX filesystem")
        self._writer_lock = None
        self._deadline = None
        self._log_usage = os.environ.get("AURALIS_TURSO_USAGE_LOG") == "1"
        self.total_changes = 0

    @property
    def origin(self):
        return self._origin

    def _lock_writer(self, *, priority=False):
        if not self._writer_lock_path or self._writer_lock is not None:
            return
        handle = open(self._writer_lock_path, "a+b")
        deadline = time.monotonic() + (12 if priority else 4)
        # Background writers relinquish the turnstile between attempts. An
        # interactive promotion can wait for the current writer without being
        # overtaken by another background transaction.
        turn_mode = fcntl.LOCK_EX if priority else fcntl.LOCK_SH
        try:
            with open(self._writer_lock_path + ".turn", "a+b") as turn:
                while True:
                    try:
                        fcntl.flock(turn, turn_mode | fcntl.LOCK_NB)
                        try:
                            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        finally:
                            if not priority:
                                fcntl.flock(turn, fcntl.LOCK_UN)
                        self._writer_lock = handle
                        return
                    except BlockingIOError:
                        if time.monotonic() >= deadline:
                            raise _error("SQLITE_BUSY", "Another Neatie process is writing to Turso") from None
                        time.sleep(.025)
        finally:
            if self._writer_lock is not handle:
                handle.close()

    def _unlock_writer(self):
        if self._writer_lock is not None:
            self._writer_lock.close()
            self._writer_lock = None

    def _pipeline(self, operations, *, close=False):
        remaining = 8.0
        if self._deadline is not None:
            remaining = min(remaining, self._deadline - time.perf_counter())
            if remaining <= 0:
                raise _error("SQLITE_INTERRUPT", "Turso read budget expired before the next statement")
        requests_body = [*operations, {"type": "close"}] if close else operations
        try:
            response = self._session.post(
                self._route + "/v2/pipeline",
                headers=self._headers,
                json={"baton": self._baton, "requests": requests_body},
                timeout=(min(2.0, remaining), remaining),
                allow_redirects=False,
            )
            if response.status_code != 200:
                raise _error(
                    "SQLITE_IOERR", f"Turso request returned HTTP {response.status_code}",
                    transient=response.status_code == 429 or response.status_code >= 500,
                )
            payload = response.json()
        except (requests.RequestException, ValueError):
            raise _error("SQLITE_IOERR", "Turso request failed or timed out", transient=True) from None
        self._baton = payload.get("baton")
        if not self._baton:
            self._route = self._origin
        elif payload.get("base_url"):
            route = _https_origin(payload["base_url"])
            if route == self._origin or (
                self._origin.endswith(".turso.io") and route.endswith(".turso.io")
            ):
                self._route = route
            else:
                raise _error("SQLITE_IOERR", "Turso returned an unexpected database address")

        results = []
        if self._log_usage:
            _record_usage(operations, payload["results"])
        for item in payload["results"]:
            if item["type"] != "ok":
                code = item.get("error", {}).get("code", "SQLITE_ERROR")
                if not code.startswith(("SQLITE_", "SQL_")) or not code.replace("_", "").isalnum():
                    code = "SQLITE_ERROR"
                raise _error(code)
            if item["response"]["type"] == "execute":
                results.append(item["response"]["result"])
        return results

    def _begin(self, statement, *, priority=False):
        # A busy BEGIN has performed no write. Retry it within the write-lock budget.
        end = time.monotonic() + 1.0
        delay = .015
        while True:
            self._lock_writer(priority=priority)
            try:
                cursor = _Cursor(self._pipeline([_statement(statement)])[0])
                self._writing = True
                return cursor
            except sqlite3.OperationalError as error:
                self.close()
                if error.sqlite_errorcode & 0xff not in _BUSY or time.monotonic() >= end:
                    raise
                time.sleep(delay)
                delay = min(delay * 2, .12)

    def begin_priority_write(self):
        return self._begin("BEGIN IMMEDIATE", priority=True)

    def execute(self, statement, values=()):
        keyword = statement.lstrip().split(maxsplit=1)[0].upper()
        if keyword == "BEGIN":
            return self._begin(statement)
        writes = keyword in _WRITES
        if writes and not self._writing:
            self._begin("BEGIN IMMEDIATE")
        standalone_schema = keyword in _SCHEMA_WRITES and not self._writing
        if standalone_schema:
            self._lock_writer()
        try:
            result = self._pipeline([_statement(statement, values)], close=not self._writing)[0]
        finally:
            if standalone_schema:
                self._unlock_writer()
        cursor = _Cursor(result, write=writes)
        self.total_changes += max(cursor.rowcount, 0)
        return cursor

    def execute_atomic(self, statement, values=(), *, priority=False):
        """Commit a single guarded mutation without a separate remote transaction."""
        if self._writing or self._baton:
            raise sqlite3.ProgrammingError("Atomic write needs an idle connection")
        self._lock_writer(priority=priority)
        try:
            result = self._pipeline([_statement(statement, values)], close=True)[0]
            cursor = _Cursor(result, write=True)
            self.total_changes += max(cursor.rowcount, 0)
            return cursor
        finally:
            self.close()

    def executemany(self, statement, values):
        batches = iter(values)
        inserted = 0
        cursor = _Cursor({"cols": [], "rows": [], "affected_row_count": 0}, write=True)
        while batch := list(islice(batches, 32)):
            if not self._writing:
                self._begin("BEGIN IMMEDIATE")
            results = self._pipeline([_statement(statement, parameters) for parameters in batch])
            cursor = _Cursor(results[-1], write=True)
            inserted += sum(item["affected_row_count"] for item in results)
        cursor.rowcount = inserted
        self.total_changes += inserted
        return cursor

    def executescript(self, script):
        self.commit()
        self._lock_writer()
        try:
            start = 0
            for index, character in enumerate(script):
                if character == ";" and sqlite3.complete_statement(script[start:index+1]):
                    self._pipeline([_statement(script[start:index+1])], close=True)
                    start = index + 1
            if script[start:].strip():
                self._pipeline([_statement(script[start:])], close=True)
        finally:
            self._unlock_writer()

    def set_read_deadline(self, deadline):
        self._deadline = deadline

    def commit(self):
        if self._writing:
            self._pipeline([_statement("COMMIT")], close=True)
            self._writing = False
            self._unlock_writer()

    def rollback(self):
        # Closing a Hrana stream rolls back any open transaction.
        self.close()

    def __enter__(self):
        return self

    def __exit__(self, exception_type, exception, traceback):
        if exception_type is None:
            try:
                self.commit()
            except sqlite3.Error:
                self.rollback()
                raise
        else:
            self.rollback()

    def close(self):
        if self._baton:
            try:
                self._pipeline([], close=True)
            except sqlite3.Error:
                pass
        self._baton = None
        self._writing = False
        self._route = self._origin
        self._unlock_writer()


def set_sqlite_busy_timeout(connection, milliseconds: int) -> None:
    if not isinstance(connection, TursoConnection):
        connection.execute(f"PRAGMA busy_timeout={milliseconds:d}")


def set_catalog_deadline(connection, deadline: float) -> None:
    if isinstance(connection, TursoConnection):
        connection.set_read_deadline(deadline)
    else:
        set_sqlite_busy_timeout(connection, 50)
        connection.set_progress_handler(lambda: time.perf_counter() >= deadline, 1000)

