"""Public movement evidence. No account data or provider requests in this module."""
from __future__ import annotations

import json
import os
import tempfile
import unicodedata
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

DAY = 86400


def directory():
    configured = os.getenv("NEATIE_RISING_DIR")
    return Path(configured) if configured else Path(os.getenv("AURALIS_RUNTIME_DIR", ".")) / "rising"


def save(path, value):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode="w", encoding="utf8") as f:
        json.dump(value, f, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    os.replace(f.name, path)


def load(path, default):
    try:
        return json.loads(path.read_text(encoding="utf8"))
    except (OSError, ValueError):
        return default


def key(item):
    # Keep edition qualifiers, accents and punctuation. Skip fuzzy joins.
    return tuple(" ".join(unicodedata.normalize("NFC", str(item.get(k) or "")).casefold().split())
                 for k in ("artist", "title"))


def timestamp(day):
    return datetime.combine(day, time.min, timezone.utc).timestamp()


def chart_gains(market, day, current, previous, weekly):
    for item in current:
        ident = item["entity_key"]
        rank = item["chart_rank"]
        daily = previous[ident] - rank if ident in previous else None
        week = weekly[ident] - rank if ident in weekly else None
        if daily is not None and daily < 0:
            continue
        change = max(daily or 0, week or 0)
        if change >= 5:
            period = 1 if change == daily else 7
            yield {**item, "recommendation_chart_rank_gain": change,
                   "recommendation_chart_observed_at": timestamp(day),
                   "rise": {"source": "apple", "market": market, "days": period,
                            "daily": daily, "weekly": week,
                            "reason": f"Up {change} places in {market} over {period}d"}}


def listener_gains(folder, day):
    """Compare complete daily cohorts or two full weeks of daily listener counts."""
    import duckdb

    files = []
    for age in range(14):
        path = folder / f"counts-{day - timedelta(days=age)}.parquet"
        if not path.exists():
            break
        files.append(path)
    if len(files) < 2:
        return
    with duckdb.connect(config={"threads": 2, "memory_limit": "384MB"}) as db:
        # Normalize each day's audience to the latest population. Weekly
        # figures count listener-days, never claim unique weekly listeners.
        parts = [f"SELECT *, {i} age FROM read_parquet(?)" for i in range(len(files))]
        db.execute("CREATE TEMP TABLE daily AS " + " UNION ALL BY NAME ".join(parts), list(map(str, files)))
        if "artist_mbid" not in db.table("daily").columns:
            db.execute("ALTER TABLE daily ADD COLUMN artist_mbid VARCHAR")
        if db.execute("SELECT min(population) < max(population)*0.6 FROM daily").fetchone()[0]:
            raise ValueError("incomparable listener populations")
        rows = db.execute("""
            WITH normalized AS (
                SELECT *, listeners * (SELECT max(population) FROM daily WHERE age=0)
                       / population AS n FROM daily
            )
            SELECT artist,title,min(mbid),max(artist_mbid) FILTER (age=0),
                   max(listeners) FILTER (age=0),
                   max(listeners) FILTER (age=1),max(n) FILTER (age=1),
                   sum(n) FILTER (age<7),sum(n) FILTER (age>=7),count(*)
            FROM normalized GROUP BY artist,title
            HAVING count(distinct mbid)<=1 AND max(listeners) FILTER (age=0)>=10
            ORDER BY artist,title
        """).fetchall()
    for artist, title, mbid, artist_mbid, today, yesterday, base, current, prior, days in rows:
        if not yesterday or not base:
            continue
        daily = today / base - 1
        weekly = current / prior - 1 if days == 14 and prior else None
        if today >= 20 and yesterday >= 10 and today-yesterday >= 10 and daily >= .3:
            period, growth = 1, daily
        elif weekly is not None and daily >= 0 and prior >= 50 and current-prior >= 30 and weekly >= .25:
            period, growth = 7, weekly
        else:
            continue
        yield {"artist": artist, "title": title, "musicbrainz_recording_id": mbid, "musicbrainz_artist_id": artist_mbid,
               "recommendation_chart_observed_at": timestamp(day + timedelta(days=1)),
               "rise": {"source": "listenbrainz", "days": period, "daily": round(daily, 4),
                        "weekly": round(weekly, 4) if weekly is not None else None,
                        "listeners": today, "previous": yesterday,
                        "reason": (f"{yesterday} to {today} listeners in a day" if period == 1 else
                                   f"Listener share up {growth:.0%} this week")}}


def fresh_signal(item, now):
    stamp = item.get("recommendation_chart_observed_at")
    rise = item.get("rise") or {}
    ttl = 7 if rise.get("source") == "dnbhq" and rise.get("days") == 7 else 2
    return isinstance(stamp, (int, float)) and 0 <= now - stamp < ttl * DAY
