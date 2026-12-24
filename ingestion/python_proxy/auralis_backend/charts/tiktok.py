"""Read an optional local global edition. No remote chart jobs or credentials."""

import hashlib
import json
from datetime import datetime
import os
from pathlib import Path
import re
import sqlite3
from threading import Lock, Thread
import time
from urllib.parse import urlsplit

from .sound_match import prepare
from ..recommend.turso_store import sqlite_temporarily_unavailable

_RANGE = "tiktok:day"
_DAY = 24 * 60 * 60
_COVER_DOMAINS = ("tiktokcdn.com", "tiktokcdn-eu.com", "tiktokcdn-us.com")


def _sample_time(value):
    try:
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return stamp.timestamp() if stamp.tzinfo else 0
    except (AttributeError, ValueError):
        return 0


def _cover_url(value):
    if not isinstance(value, str) or not value or len(value) > 4096:
        return ""
    try:
        parsed = urlsplit(value)
        host = parsed.hostname or ""
        if (parsed.scheme == "https" and parsed.netloc == host and parsed.path
                and any(host == domain or host.endswith("." + domain) for domain in _COVER_DOMAINS)):
            return parsed._replace(fragment="").geturl()
    except ValueError:
        pass
    return ""


def sound_edition(country, rows, now):
    entries, used_ranks = {}, set()
    sample_at, sample_size = 0, 0
    vietnam = country == "VN"
    for row in rows:
        if not isinstance(row, dict) or row.get("error"):
            continue
        if vietnam:
            timestamp = _sample_time(row.get("scrapedAt"))
            size, plays = row.get("sampleSize"), row.get("videosInSample")
            if (row.get("country") != "VN" or not 0 <= now - timestamp < _DAY
                    or type(size) is not int or type(plays) is not int or not 2 <= plays <= size):
                continue
            if sample_at and (sample_at, sample_size) != (timestamp, size):
                return [], {}
            sample_at, sample_size = timestamp, size
            sound_id, url = str(row.get("musicId") or ""), row.get("musicUrl")
            title, artist = row.get("musicTitle"), row.get("musicAuthor")
            rank, original = row.get("position"), row.get("musicIsOriginal")
            thumbnail = _cover_url(row.get("musicCoverUrl"))
        else:
            if row.get("recordType") != "sound-summary" or row.get("trendChartType") != "viral":
                continue
            sound_id, url = str(row.get("soundId") or ""), row.get("soundUrl")
            title, artist = row.get("soundTitle"), row.get("soundAuthor")
            rank, original = row.get("trendRank"), row.get("soundIsOriginal")
            thumbnail = _cover_url(row.get("soundCoverUrl"))
        if (not re.fullmatch(r"[0-9]{15,24}", sound_id) or sound_id in entries
                or type(rank) is not int or not 1 <= rank <= (25 if vietnam else 50) or rank in used_ranks
                or not isinstance(title, str) or not title.strip() or not isinstance(url, str)):
            continue
        try:
            parsed = urlsplit(url)
        except ValueError:
            continue
        if (parsed.scheme != "https" or parsed.netloc not in {"www.tiktok.com", "tiktok.com"}
                or not re.fullmatch(r"/music/(?:[^/]+-)?" + sound_id, parsed.path)):
            continue
        seconds = row.get("musicDurationSeconds" if vietnam else "soundDuration")
        entries[sound_id] = {
            "entity_key": f"tiktok:{sound_id}", "sound_id": sound_id,
            "sound_url": f"https://www.tiktok.com{parsed.path}",
            "title": title.strip()[:200], "artist": str(artist or "")[:120],
            **({"thumbnail": thumbnail} if thumbnail else {}),
            "chart_providers": ["tiktok"], "provider_ranks": {"tiktok": rank},
            "original_sound": original is True,
            **({"clip_seconds": seconds} if type(seconds) is int and seconds > 0 else {}),
            **({"usage_count": row["soundUsageCount"]}
               if type(row.get("soundUsageCount")) is int and row["soundUsageCount"] >= 0 else {}),
            **({"videos_in_sample": plays} if vietnam else {}),
        }
        used_ranks.add(rank)
    facts = {"verification_status": "ok", "method": "explore_sample" if vietnam else "viral_chart"}
    if vietnam:
        facts.update(observed_at=sample_at, sample_size=sample_size, edition=str(sample_at))
    return sorted(entries.values(), key=lambda entry: entry["provider_ranks"]["tiktok"]), facts


def personal_chart_enabled(scope):
    """Scopes come from verified accounts. New users and guests default to denied."""
    if not scope or scope.startswith("guest"):
        return False
    digest = hashlib.sha256(scope.encode()).hexdigest()
    return digest in os.environ.get("NEATIE_TIKTOK_ACCOUNTS", "").split(",")


class TikTokCharts:
    def __init__(self, server, repository):
        self._server = server
        self._repository = repository
        self._history = os.environ.get("NEATIE_TIKTOK_HISTORY", "").strip()
        self._edition = os.environ.get("NEATIE_TIKTOK_EDITION", "").strip()
        self._lock = Lock()
        self._running = set()
        self._next_claim = {}

    def _refresh(self, country):
        try:
            if country == "GLOBAL" and self._history:
                from .regional import daily
                return daily(self._server,self._repository,self._history)
            if country != "GLOBAL" or not self._edition:
                return
            with Path(self._edition).open("rb") as stream:
                raw = stream.read(2_000_001)
            if len(raw) > 2_000_000:
                return
            edition = json.loads(raw)
            now = time.time()
            observed = _sample_time(edition.get("date"))
            rows = edition.get("rows")
            if (edition.get("country") != country or not 0 <= now - observed < 2 * _DAY
                    or not isinstance(rows, list) or not 25 <= len(rows) <= 50):
                return
            entries, facts = sound_edition(country, rows, now)
            ranks = [entry["provider_ranks"]["tiktok"] for entry in entries]
            if ranks != list(range(1, len(rows) + 1)):
                return
            previous = self._repository.latest(country, _RANGE)
            earlier = (previous or {}).get("provider_status", {}).get("tiktok", {})
            if observed < earlier.get("observed_at", 0):
                return
            if observed == earlier.get("observed_at", 0):
                if self._server is not None:
                    prepare(self._server, self._repository, previous["entries"])
                return
            facts.update(observed_at=observed, edition=str(observed))
            if self._server is not None:
                prepare(self._server, self._repository, entries)
                if previous and any(self._repository.sound_matches(previous["entries"], now).values()):
                    if not any(self._repository.sound_matches(entries, now).values()):
                        return
            for delay in (1, 3, 0):
                try:
                    self._repository.publish(country=country, range_key=_RANGE, entries=entries,
                                             provider_status={"tiktok": facts})
                    break
                except sqlite3.OperationalError as error:
                    # Only retry known lock collisions. An uncertain commit could already have published.
                    if not delay or getattr(error, "sqlite_errorname", "") not in {"SQLITE_BUSY", "SQLITE_LOCKED"}:
                        raise
                    time.sleep(delay)
        except Exception as exc:
            print(f"[EBB:tiktok-charts] market={country} error={type(exc).__name__} "
                  f"database_code={getattr(exc, 'sqlite_errorname', '')}", flush=True)
        finally:
            with self._lock:
                self._running.discard(country)

    def schedule(self, country):
        if country != "GLOBAL" or not (self._edition or self._history):
            return False
        with self._lock:
            now = time.time()
            if country not in self._running and self._next_claim.get(country, 0) <= now:
                self._next_claim[country] = now + 600
                self._running.add(country)
                Thread(target=self._refresh, args=(country,), daemon=True).start()
            return country in self._running

    def _matched(self, snapshot, now):
        entries = snapshot["entries"]
        matches = self._repository.sound_matches(entries, now)
        seen = set()
        for row in entries:
            match = matches.get(row["sound_id"])
            if match and match["playable_source_id"] not in seen:
                seen.add(match["playable_source_id"])
                yield {**row, **match}
            else:
                yield row

    def home_row(self):
        """Saved playable subset only. Preserve the provider's rank, including gaps."""
        from ..discovery.schema import DiscoveryRow

        now = time.time()
        snapshot = self._repository.latest("GLOBAL", _RANGE)
        if not snapshot or now - snapshot["generated_at"] > 2 * _DAY:
            return None
        observed = snapshot["provider_status"].get("tiktok", {}).get("observed_at")
        if not observed or not 0 <= now - observed < 2 * _DAY:
            return None
        tracks = []
        for entry in self._matched(snapshot, now):
            source = entry.get("playable_source_id")
            if not source:
                continue
            tracks.append({**entry, "id": source, "videoId": source, "track_key": source,
                           "channel": entry["artist"], "playable": True,
                           "tiktok_rank": entry["provider_ranks"]["tiktok"],
                           "playback": {"provider": "youtube", "source_id": source}})
        if len(tracks) < 3:
            return None
        market = "MULTI" if snapshot["provider_status"]["tiktok"].get("method") == "regional_growth" else "GLOBAL"
        return DiscoveryRow("tiktok-global", "Viral on TikTok", "tiktok_trending", "track",
                            tracks, meta={"observed_at": observed, "market": market})

    def get(self, country, include_history):
        result = {"source": "tiktok", "country": country, "range": "day",
                  "entries": [], "status": "unavailable", "refreshing": False}
        if country not in {"GLOBAL", "VN"}:
            return result
        now = time.time()
        with self._lock:
            refreshing = country in self._running
        snapshot = self._repository.latest(country, _RANGE)
        result["refreshing"] = refreshing
        if not snapshot:
            result["status"] = "warming" if refreshing else "unavailable"
            return result
        history = []
        history_available = True
        if include_history:
            try:
                history = self._repository.chart_history(
                    country=country, range_key=_RANGE, source="tiktok",
                    latest=snapshot["generated_at"], limit=8, entry_limit=100,
                )
            except sqlite3.OperationalError as error:
                if not sqlite_temporarily_unavailable(error):
                    raise
                history_available = False
        entries = self._matched(snapshot, now) if country == "GLOBAL" else snapshot["entries"]
        observed = snapshot["provider_status"].get("tiktok", {}).get("observed_at", 0)
        result.update(
            status="ready" if observed and 0 <= now - observed < 2 * _DAY else "stale",
            total_count=len(snapshot["entries"]),
            generated_at=snapshot["generated_at"], provider_status=snapshot["provider_status"],
            entries=[{**row, "rank": row["provider_ranks"]["tiktok"]} for row in entries],
            chart_history=history, history_available=history_available,
        )
        return result
