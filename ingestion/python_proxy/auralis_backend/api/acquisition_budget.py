"""Shared, persistent admission for speculative YouTube lookups on one host."""

from contextlib import closing, contextmanager
from contextvars import ContextVar
import logging
import os
import sqlite3
import time

from ..playback_policy import demand_driven


_successor = ContextVar("immediate_successor", default=False)


@contextmanager
def successor_request(enabled):
    token = _successor.set(enabled)
    try:
        yield
    finally:
        _successor.reset(token)


def allow_background_lookup(discovery):
    """Admission at the shared resolver, after cached and pinned selections."""
    if demand_driven() and (discovery or not _successor.get()):
        return False
    return shared_admission(discovery=discovery)


def _update(path, *, challenge=False, discovery=False, recovered=False):
    # The API and worker share a local volume. No identity or URL is stored.
    with closing(sqlite3.connect(path, timeout=.1)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        now = time.time()
        db.execute("CREATE TABLE IF NOT EXISTS events(kind TEXT, at REAL)")
        db.execute("DELETE FROM events WHERE kind='discovery' AND at <= ?", (now - 3600,))
        if challenge:
            db.execute("DELETE FROM events WHERE kind IN ('challenge','cooldown')")
            db.execute("INSERT INTO events VALUES ('challenge', ?)", (now,))
            return False
        if recovered:
            # Only a listener's fresh, validated extraction can rearm discovery.
            # A cache hit or a timer alone says nothing about provider health.
            db.execute("UPDATE events SET kind='cooldown' WHERE kind='challenge'")
            return True
        blocked, recent, hourly = db.execute("""
            SELECT count(*) FILTER (WHERE kind='challenge' OR (kind='cooldown' AND at > ?)),
                   count(*) FILTER (WHERE kind='discovery' AND at > ?),
                   count(*) FILTER (WHERE kind='discovery')
            FROM events
        """, (now - 1800, now - 60)).fetchone()
        if blocked or (discovery and (recent >= 2 or hourly >= 60)):
            return False
        if discovery:
            db.execute("INSERT INTO events VALUES ('discovery', ?)", (now,))
        return True


def shared_admission(*, discovery=False, challenge=False, recovered=False):
    """Return None when disabled. Storage failures defer only speculative work."""
    path = os.environ.get('NEATIE_ACQUISITION_BUDGET')
    if not path:
        return None
    try:
        return _update(path, discovery=discovery, challenge=challenge, recovered=recovered)
    except sqlite3.Error as exc:
        logging.getLogger(__name__).warning('Acquisition budget unavailable (%s)', type(exc).__name__)
        return False
