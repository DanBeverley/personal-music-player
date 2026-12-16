"""Shared, persistent admission for speculative YouTube lookups on one host."""

from contextlib import closing, contextmanager
from contextvars import ContextVar
import logging
import os
import sqlite3
import time

from ..playback_policy import demand_driven
from .acquisition_metrics import observe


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
            db.execute("DELETE FROM events WHERE kind IN ('challenge','cooldown','probe')")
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


def _challenge_at(path):
    # Read a snapshot without a write lease. An unrelated play must never wait
    # for another recording to finish or for a provider-wide timer.
    with closing(sqlite3.connect(path, timeout=.05)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='events'").fetchone():
            return None
        return db.execute("SELECT max(at) FROM events WHERE kind='challenge'").fetchone()[0]


def _accept(path, token):
    # A slow success cannot undo a more recent rejection on another request.
    with closing(sqlite3.connect(path, timeout=.1)) as db, db:
        return db.execute(
            "UPDATE events SET kind='cooldown', at=? WHERE kind='challenge' AND at=?",
            (time.time(), token),
        ).rowcount > 0


@contextmanager
def acquisition(*, foreground):
    """Gate only fresh upstream work, never local playback. No I/O under DB lock."""
    path = os.getenv('NEATIE_ACQUISITION_BUDGET')
    if not path or not demand_driven():
        yield
        return
    token = None
    try:
        token = _challenge_at(path)
        if token is not None and not foreground:
            observe('deferred')
            raise RuntimeError('audio_resolver_busy')
    except sqlite3.Error as exc:
        logging.getLogger(__name__).warning('Admission unavailable (%s)', type(exc).__name__)
        if not foreground:
            raise RuntimeError('audio_resolver_busy') from None
    observe('foreground' if foreground else 'other')
    try:
        yield
    except Exception as exc:
        status = getattr(getattr(exc, 'response', None), 'status_code', None) or getattr(exc, 'status', None)
        if status == 429 or 'not a bot' in str(exc).casefold():
            shared_admission(challenge=True)
            observe('rate_limit' if status == 429 else 'verification')
        raise
    else:
        if token is not None:
            try:
                if _accept(path, token):
                    observe('recovered')
            except sqlite3.Error as exc:
                logging.getLogger(__name__).warning('Recovery deferred (%s)', type(exc).__name__)
