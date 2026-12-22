"""Scheduled once per day outside the web and recommendation processes."""
from __future__ import annotations

import argparse
import gzip
import json
import os
import tempfile
import logging
import time
from collections import defaultdict
from datetime import date, datetime, timezone, timedelta
from itertools import zip_longest

import requests

from .home_collections import MARKETS, _apple_tracks
from .listen_counts import ARCHIVE, collect_day
from .movement import chart_gains, directory, fresh_signal, key, listener_gains, load, save
from ..discovery import source_registry as registry

log = logging.getLogger(__name__)


def regional(server, folder, today, sources):
    for market in MARKETS:
        def path(day):
            return folder / f"apple-{market}-{day}.json"

        def ranks(day):
            return {i["entity_key"]: i["chart_rank"] for i in load(path(day), [])}

        if not path(today).exists():
            try:
                rows, edition, count = _apple_tracks(server, market)
                published = date.fromisoformat(edition)
                if count >= 80 and len(rows) == count and published in (today, today - timedelta(days=1)):
                    save(path(published), rows)
            except Exception as exc:
                log.warning("Apple %s skipped (%s)", market, type(exc).__name__)
        day = today if path(today).exists() else today - timedelta(days=1)
        if path(day).exists() and (path(day - timedelta(days=1)).exists() or path(day - timedelta(days=7)).exists()):
            sources.add(("apple", market))
        yield from chart_gains(market, day, load(path(day), []),
                               ranks(day - timedelta(days=1)), ranks(day - timedelta(days=7)))


def recording(server, item):
    """Exact catalog song only. Never call playback extraction or stream verification."""
    for row in server.ytmusic.search(f"{item['artist']} {item['title']}", filter="songs", limit=8):
        artists = row.get("artists") or []
        album = row.get("album") or {}
        if (not artists or not artists[0].get("id") or not album.get("id")
                or row.get("isAvailable") is False or not row.get("videoId")):
            continue
        track = {"artist": artists[0]["name"], "title": row["title"], "artists": artists,
                 "album": album.get("name"), "album_id": album["id"],
                 "duration_seconds": row.get("duration_seconds"), "videoId": row.get("videoId"),
                 "thumbnail": (row.get("thumbnails") or [{}])[-1].get("url")}
        if key(track) != key(item):
            continue
        fact = {"provider": "youtube", "source_id": track["videoId"],
                "title": track["title"], "channel": track["artist"], "catalog_artist": track["artist"],
                "artist_browse_ids": [artists[0]["id"]], "ytmusic_catalog": True,
                "album_id": album["id"], "duration": track["duration_seconds"]}
        match = registry.catalog_match([fact], track)
        if match:
            return registry._apply_source(track, match)
    return None


_FAMILIES = (
    ("jazz", {"jazz", "bebop", "swing", "jazz fusion"}),
    ("soul", {"soul", "funk", "neo soul", "r&b"}),
    ("bass", {"drum and bass", "dubstep", "jungle"}),
    ("punk", {"punk rock", "punk", "pop punk", "hardcore punk"}),
    ("classic", {"classic rock", "progressive rock", "blues rock"}),
    ("heavy", {"metal", "heavy metal", "metalcore"}),
    ("alternative", {"grunge", "alternative rock", "post-grunge"}),
    ("guitar", {"rock", "hard rock", "classic rock", "punk rock"}),
    ("electronic", {"electronic", "drum and bass", "house", "techno"}),
    ("hip-hop", {"hip hop", "rap", "trap"}),
    ("indie", {"indie rock", "indie pop"}),
    ("pop", {"k-pop", "pop", "dance pop"}),
)


def _family(item):
    styles = set(item.get("artist_styles") or [])
    return next((name for name, tags in _FAMILIES if tags & styles), None)


def interleave(signals):
    # One entry per artist before offering additional tracks. Rotate markets.
    groups = defaultdict(list)
    for item in signals:
        rise = item["rise"]
        # Give sustained weekly gains a turn alongside daily spikes.
        # A broad global audience can crowd out entire styles before the
        # catalog matching budget is reached. Share slots across music families.
        family = _family(item)
        groups[(rise["source"], rise.get("market"), rise.get("days"), family)].append(item)
    for group in groups.values():
        group.sort(key=lambda i: -(i.get("recommendation_chart_rank_gain") or
                                   i["rise"].get("listeners", 0)))
    seen = set()
    later = []
    for wave in zip_longest(*groups.values()):
        for item in wave:
            if item:
                artist = key(item)[0]
                if artist in seen:
                    later.append(item)
                else:
                    seen.add(artist)
                    yield item
    yield from later


def publish(server, folder, signals, budget, now, sources):
    from .artist_genres import styles

    signals = list(signals)
    styles(folder, signals=signals)
    path = folder / "rising.json"
    old = load(path, [])
    matched = {key(i): i["recording"] for i in old if i.get("recording") and
               fresh_signal(i, now)}
    # Do not spend consecutive refresh budgets on the same unmatched recordings.
    misses = {key(i): i["miss_at"] for i in old if isinstance(i.get("miss_at"), (float, int))
              and 0 <= now - i["miss_at"] < 86400}
    # Reserve at most one initial lookup for each verified style family,
    # starting with those least represented among still-current matches.
    ordered = list(interleave(signals))
    coverage = defaultdict(set)
    first = {}
    for item in ordered:
        family = _family(item)
        identity = key(item)
        if not family:
            continue
        if identity in matched:
            coverage[family].add(identity)
        elif identity not in misses:
            first.setdefault(family, item)
    priority = sorted(first, key=lambda family: len(coverage[family]))[:budget]
    selected = {}
    for item in [*(first[family] for family in priority), *ordered]:
        identity = key(item)
        if identity in selected:
            continue
        hit = matched.get(identity)
        if not hit and budget and identity not in misses:
            budget -= 1
            try:
                hit = recording(server, item)
                if not hit:
                    misses[identity] = now
            except Exception as exc:
                log.warning("Stopping metadata resolution (%s)", type(exc).__name__)
                budget = 0
        selected[identity] = {**item, "recording": hit}
        selected[identity].pop("miss_at", None)
        if not hit and identity in misses:
            selected[identity]["miss_at"] = misses[identity]
        if len(selected) == 2000:
            break
    # A provider outage can keep the previous evidence only until its original expiry.
    for item in old:
        if fresh_signal(item, now):
            channel = (item["rise"]["source"], item["rise"].get("market"))
            if channel not in sources:
                selected.setdefault(key(item), item)
    edition = list(selected.values())[:2000]
    save(path, edition)
    return len(edition), sum(bool(x.get("recording")) for x in edition)


def main():
    from ..runtime_context import resolve_server

    parser = argparse.ArgumentParser()
    parser.add_argument("--days", type=int, choices=range(15), default=0,
                        help="Opt into large ListenBrainz archives (0 disables downloads)")
    parser.add_argument("--matches", type=int, choices=range(51), default=48)
    parser.add_argument("--daily", action="store_true", help="Run at 03:00 UTC each day")
    args = parser.parse_args()
    server = resolve_server()
    if not args.daily:
        run(server, args.days, args.matches)
        return
    # A single, dedicated process. Do not start one collector per API worker.
    while True:
        now = datetime.now(timezone.utc)
        due = now.replace(hour=3, minute=0, second=0, microsecond=0)
        if now >= due:
            try:
                run(server, args.days, args.matches)
            except Exception as exc:
                log.warning("Rising refresh failed (%s)", type(exc).__name__)
            due += timedelta(days=1)
        time.sleep(max(1, due.timestamp() - time.time()))


def collect_listeners(folder, today, days):
    """Keep a usable daily comparison even when an older archive is missing."""
    latest = today - timedelta(days=1)
    window = [today - timedelta(days=i) for i in range(1, max(2, days) + 1)]
    def available(day):
        return (folder / f"counts-{day}.parquet").exists()
    if any(not available(day) for day in window):
        with requests.Session() as session:
            response = session.get(ARCHIVE, timeout=20)
            response.raise_for_status()
            for day in window:
                if available(day):
                    continue
                try:
                    collect_day(session, response.text, day, folder)
                except ValueError as exc:
                    log.warning("Missing comparable edition %s (%s)", day, exc)
                    if day == latest:
                        # A late dump can still leave the preceding day inside
                        # the 48-hour window. Never change its observation time.
                        window.append(window[-1] - timedelta(days=1))
                    else:
                        break
    for day in (latest, latest - timedelta(days=1)):
        if available(day) and available(day - timedelta(days=1)):
            return list(listener_gains(folder, day))
    return None


def export_gains(folder, gains):
    """Only the collector needs daily archives. Share aggregate movements only."""
    columns = ("artist", "title", "musicbrainz_artist_id", "musicbrainz_recording_id",
               "recommendation_chart_observed_at", "rise")
    data = [{k: item.get(k) for k in columns} for item in gains]
    if not data:
        return
    raw = json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()
    if len(raw) > 4000000:
        raise ValueError("Movement edition too large")
    with tempfile.NamedTemporaryFile(dir=folder, delete=False) as f:
        f.write(gzip.compress(raw, mtime=0))
    os.replace(f.name, folder / "movements.json.gz")


def read_gains(folder, now):
    path = folder / "movements.json.gz"
    if not path.is_file():
        return None
    with gzip.open(path, "rb") as f:
        raw = f.read(4000001)
    if len(raw) > 4000000:
        raise ValueError("Movement edition too large")
    data = json.loads(raw)
    if not isinstance(data, list):
        return None
    rows = []
    for item in data:
        if not isinstance(item, dict):
            continue
        rise = item.get("rise")
        if (not isinstance(rise, dict) or rise.get("source") != "listenbrainz"
                or rise.get("days") not in (1, 7) or not fresh_signal(item, now)
                or not all(isinstance(item.get(k), str) and item[k].strip() for k in ("artist", "title"))
                or not all(isinstance(rise.get(k), int) and rise[k] >= 0 for k in ("listeners", "previous"))
                or not isinstance(rise.get("daily"), (float, int))):
            continue
        rows.append({k: item.get(k) for k in ("artist", "title", "musicbrainz_artist_id",
                     "musicbrainz_recording_id", "recommendation_chart_observed_at", "rise")})
    return rows or None


def run(server, days, matches):
    today = datetime.now(timezone.utc).date()
    folder = directory()
    folder.mkdir(parents=True, exist_ok=True)
    marker = folder / "last-success.json"
    if load(marker, {}) == {"date": str(today)} and (folder / "rising.json").exists():
        return
    sources = set()
    from .regional_daily import collect

    signals = list(regional(server, folder, today, sources))
    with requests.Session() as session:
        signals.extend(collect(session, today, sources))
    try:
        gains = collect_listeners(folder, today, days) if days else read_gains(folder, time.time())
        if days and gains:
            export_gains(folder, gains)
        if gains is not None:
            signals.extend(gains)
            sources.add(("listenbrainz", None))
    except Exception as exc:
        log.warning("ListenBrainz skipped (%s)", type(exc).__name__)
    if not sources:
        if not days and any(folder.glob("apple-??-????-??-??.json")):
            log.info("Waiting for comparable chart history")
            return
        if ((folder / f"counts-{today - timedelta(days=1)}.parquet").exists()
                and not (folder / f"counts-{today - timedelta(days=2)}.parquet").exists()):
            log.info("First edition collected, waiting for comparable history")
            return
        raise RuntimeError("No usable chart editions")
    total, matched = publish(server, folder, signals, matches, time.time(), sources)
    save(marker, {"date": str(today)})
    print(f"Rising recordings={total} catalog_matches={matched}")
    for pattern in ("counts-????-??-??.parquet", "apple-??-????-??-??.json"):
        for p in folder.glob(pattern):
            if p.stem[-10:] < str(today - timedelta(days=21)):
                p.unlink()


if __name__ == "__main__":
    main()
