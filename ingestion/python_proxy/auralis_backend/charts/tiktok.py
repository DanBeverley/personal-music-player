"""Save daily TikTok sound rankings from Apify's free allowance."""

from datetime import datetime
import os
from pathlib import Path
import re
import sqlite3
from threading import Lock, Thread
import time
from urllib.parse import urlsplit

from ..recommend.turso_store import sqlite_temporarily_unavailable

_API = "https://api.apify.com/v2"
_RANGE = "tiktok:day"
_DAY = 24 * 60 * 60
_SECRET = Path("/run/neatie-secrets/apify-tiktok-token")
_COVER_DOMAINS = ("tiktokcdn.com", "tiktokcdn-eu.com", "tiktokcdn-us.com")
_SOURCES = {
    "VN": ("s_actors~tiktok-trending-sounds-scraper", 0.12, {
        "countries": ["VN"], "categories": ["All"], "sampleVideos": 1200,
        "maxSounds": 25, "minVideos": 2, "downloadAudio": False,
        "excludeOriginalSounds": False, "onlyNew": False, "monitorName": "neatie-vietnam",
    }),
    "GLOBAL": ("coregent~tiktok-sound-music-scraper", 0.01, {
        "inputMode": "trending_viral", "maxSounds": 25, "maxVideosPerSound": 1,
        "includeSoundSummary": True, "includeVideoFields": False,
        "enrichCreators": False, "downloadCovers": False,
    }),
}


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
                or type(rank) is not int or not 1 <= rank <= 25 or rank in used_ranks
                or not isinstance(title, str) or not title.strip() or not isinstance(url, str)):
            continue
        try:
            parsed = urlsplit(url)
        except ValueError:
            continue
        if (parsed.scheme != "https" or parsed.netloc not in {"www.tiktok.com", "tiktok.com"}
                or not re.fullmatch(r"/music/(?:[^/]+-)?" + sound_id, parsed.path)):
            continue
        entries[sound_id] = {
            "entity_key": f"tiktok:{sound_id}", "sound_id": sound_id,
            "sound_url": f"https://www.tiktok.com{parsed.path}",
            "title": title.strip()[:200], "artist": str(artist or "")[:120],
            **({"thumbnail": thumbnail} if thumbnail else {}),
            "chart_providers": ["tiktok"], "provider_ranks": {"tiktok": rank},
            "original_sound": original is True,
            **({"videos_in_sample": plays} if vietnam else {}),
        }
        used_ranks.add(rank)
    facts = {"verification_status": "ok", "method": "explore_sample" if vietnam else "viral_chart"}
    if vietnam:
        facts.update(observed_at=sample_at, sample_size=sample_size, edition=str(sample_at))
    return sorted(entries.values(), key=lambda entry: entry["provider_ranks"]["tiktok"]), facts


class TikTokCharts:
    def __init__(self, server, repository):
        self._server = server
        self._repository = repository
        self._token = os.environ.get("APIFY_API_TOKEN", "").strip()
        if not self._token and _SECRET.is_file():
            self._token = _SECRET.read_text(encoding="ascii").strip()
        self._lock = Lock()
        self._running = set()
        self._next_claim = {}

    def _request(self, method, path, **kwargs):
        response = getattr(self._server.upstream_http, method)(
            _API + path, headers={"Authorization": f"Bearer {self._token}"},
            timeout=(5, 14), allow_redirects=False, **kwargs,
        )
        response.raise_for_status()
        return response.json()

    def _recover_global_run(self, now, observed_at):
        actor, _, inputs = _SOURCES["GLOBAL"]
        runs = self._request("get", f"/acts/{actor}/runs",
                             params={"status": "SUCCEEDED", "desc": "true", "limit": 4})["data"]["items"]
        for run in runs:
            finished = _sample_time(run.get("finishedAt"))
            if not max(now - _DAY, observed_at) < finished <= now:
                continue
            store = run["defaultKeyValueStoreId"]
            saved = self._request("get", f"/key-value-stores/{store}/records/INPUT")
            if all(saved.get(key) == value for key, value in inputs.items()):
                return run, finished
        return None, 0

    def _refresh(self, country):
        try:
            now = time.time()
            previous = self._repository.latest(country, _RANGE)
            earlier = (previous or {}).get("provider_status", {}).get("tiktok", {})
            run, finished = None, 0
            if country == "GLOBAL" and (previous or {}).get("generated_at", 0) <= now - _DAY:
                run, finished = self._recover_global_run(now, earlier.get("observed_at", 0))
            if run is None:
                if not self._repository.claim_tiktok_refresh(country, now=now, interval=_DAY):
                    with self._lock:
                        self._next_claim[country] = now + 5 * 60
                    return
                with self._lock:
                    self._next_claim[country] = now + _DAY
                actor, cap, inputs = _SOURCES[country]
                limits = self._request("get", "/users/me/limits")["data"]
                if (limits["limits"]["maxMonthlyUsageUsd"] != 5
                        or limits["current"]["monthlyUsageUsd"] + cap > 5):
                    print(f"[EBB:tiktok-charts] market={country} result=allowance_guard", flush=True)
                    return
                run = self._request("post", f"/acts/{actor}/runs", json=inputs,
                                    params={"maxTotalChargeUsd": cap, "timeout": 165})["data"]
                deadline = time.monotonic() + 185
                while run["status"] not in {"SUCCEEDED", "ABORTED", "FAILED", "TIMED-OUT"}:
                    if time.monotonic() >= deadline:
                        return
                    run = self._request("get", f'/actor-runs/{run["id"]}',
                                        params={"waitForFinish": 8})["data"]
                if run["status"] != "SUCCEEDED":
                    print(f"[EBB:tiktok-charts] market={country} result={run['status']}", flush=True)
                    return
                finished = _sample_time(run.get("finishedAt"))
            rows = self._request("get", f'/datasets/{run["defaultDatasetId"]}/items', params={"limit": 25})
            now = time.time()
            entries, facts = sound_edition(country, rows, now)
            if not entries:
                print(f"[EBB:tiktok-charts] market={country} result=empty_edition", flush=True)
                return
            if country == "VN" and facts["observed_at"] <= earlier.get("observed_at", 0):
                return
            if country == "GLOBAL":
                facts["observed_at"] = finished or now
            for delay in (1, 3, 0):
                try:
                    self._repository.publish(country=country, range_key=_RANGE, entries=entries,
                                             provider_status={"tiktok": facts})
                    with self._lock:
                        self._next_claim[country] = facts["observed_at"] + _DAY if country == "GLOBAL" else now + _DAY
                    break
                except sqlite3.OperationalError as error:
                    # Only retry known lock collisions. An uncertain commit could already have published.
                    if not delay or getattr(error, "sqlite_errorname", "") not in {"SQLITE_BUSY", "SQLITE_LOCKED"}:
                        raise
                    time.sleep(delay)
        except Exception as exc:
            print(f"[EBB:tiktok-charts] market={country} error={type(exc).__name__} "
                  f"database_code={getattr(exc, 'sqlite_errorname', '')}", flush=True)
            with self._lock:
                self._next_claim[country] = max(self._next_claim.get(country, 0), time.time() + 60)
        finally:
            with self._lock:
                self._running.discard(country)

    def get(self, country, include_history):
        result = {"source": "tiktok", "country": country, "range": "day",
                  "entries": [], "status": "unavailable", "refreshing": False}
        if country not in _SOURCES:
            return result
        now = time.time()
        with self._lock:
            if self._token and country not in self._running and self._next_claim.get(country, 0) <= now:
                self._running.add(country)
                Thread(target=self._refresh, args=(country,), daemon=True).start()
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
                    latest=snapshot["generated_at"], limit=8,
                )
            except sqlite3.OperationalError as error:
                if not sqlite_temporarily_unavailable(error):
                    raise
                history_available = False
        result.update(
            status="stale" if now - snapshot["generated_at"] > 2 * _DAY else "ready",
            total_count=len(snapshot["entries"]),
            generated_at=snapshot["generated_at"], provider_status=snapshot["provider_status"],
            entries=[{**row, "rank": row["provider_ranks"]["tiktok"]} for row in snapshot["entries"]],
            chart_history=history, history_available=history_available,
        )
        return result
