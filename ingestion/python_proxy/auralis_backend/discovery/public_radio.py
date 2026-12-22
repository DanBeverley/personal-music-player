"""Short-lived public track radio pages. Never store account filtering or rankings."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import time

_TTL = 6 * 3600
_LIMIT = 2048


def _page_key(server, seed):
    client = server.ytmusic
    if getattr(getattr(client, "auth_type", None), "name", "") != "UNAUTHORIZED":
        return None
    path = getattr(server, "RECOMMENDATION_STORE_DB_PATH", None)
    if not path or str(path) == ":memory:":
        return None
    market = (getattr(client, "context", {}) or {}).get("client", {}).get("gl", "")
    key = f"ytmusic:radio:v1:{market}:{getattr(client, 'language', '')}:{seed}"
    return Path(path).with_suffix(".radio.sqlite"), key


def _read(path, key, now):
    if not path.is_file():
        return None
    with closing(sqlite3.connect(path, timeout=.05)) as db:
        row = db.execute(
            "SELECT page FROM radio WHERE seed=? AND fetched BETWEEN ? AND ?",
            (key, now - _TTL, now),
        ).fetchone()
    if row:
        page = json.loads(row[0])
        if isinstance(page, list) and page and all(isinstance(item, dict) and
                item.get("id") and item.get("artist") and item.get("title") for item in page):
            return page
    return None


def _write(path, key, now, items):
    page = []
    for item in items[:50]:
        public = {k: item.get(k) for k in (
            "id", "videoId", "title", "artist", "channel", "duration", "album", "album_id",
        )}
        for field in ("year", "release_year", "release_date", "releaseDate", "genre"):
            value = item.get(field)
            if isinstance(value, (int, str)) and len(str(value)) <= 64:
                public[field] = value
        public["artists"] = [{"name": a.get("name"), "id": a.get("id")}
                             for a in item.get("artists", []) if isinstance(a, dict)]
        # Only recording identities and public credits cross account boundaries.
        # Home rechecks video details and attaches fresh artwork on every read.
        page.append(public)
    payload = json.dumps(page, separators=(",", ":"))
    if len(payload) > 65536:
        return
    with closing(sqlite3.connect(path, timeout=.1)) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS radio(seed TEXT PRIMARY KEY, fetched REAL, page TEXT)")
        db.execute("CREATE INDEX IF NOT EXISTS radio_age ON radio(fetched)")
        db.execute("INSERT OR REPLACE INTO radio VALUES(?,?,?)", (key, now, payload))
        db.execute("DELETE FROM radio WHERE fetched < ?", (now - _TTL,))
        db.execute("DELETE FROM radio WHERE seed IN (SELECT seed FROM radio "
                   "ORDER BY fetched DESC LIMIT -1 OFFSET ?)", (_LIMIT,))


def public_radio(server, seed, fetch):
    location = _page_key(server, seed)
    if not location:
        return fetch()
    now = time.time()
    try:
        page = _read(*location, now)
        if page:
            return page
    except (ValueError, OSError, sqlite3.Error):
        pass
    items = fetch()
    if len(items) >= 12:
        try:
            _write(*location, now, items)
        except (ValueError, TypeError, OSError, sqlite3.Error):
            pass
    return items
