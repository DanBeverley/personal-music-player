"""Shared public Home collections and their resumable verification."""

from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import html
import re
import sqlite3
from threading import Lock, Thread
import time

from ..discovery.enrichment import MaterializedCandidateSupply
from ..discovery.schema import TasteProfile
from ..discovery.source_registry import _duration, _youtube_api_get, verify_materialized_supply
from ..discovery.structured_providers import LISTENBRAINZ_BASE_URL, ListenBrainzClient
from ..recommend.turso_store import sqlite_temporarily_unavailable


MARKETS = {
    "US": "United States", "GB": "United Kingdom", "VN": "Vietnam",
    "JP": "Japan", "KR": "South Korea", "AU": "Australia", "BR": "Brazil",
    "CA": "Canada", "DE": "Germany", "FR": "France", "IN": "India",
}
_PROVIDERS = ("youtube", "apple")
_GLOBAL_PROVIDERS = ("youtube_daily", "listenbrainz_week")
_SOURCE_NAMES = {"youtube": "YouTube", "apple": "Apple Music",
                 "youtube_daily": "YouTube Music", "listenbrainz_week": "ListenBrainz"}
_VIDEO_PROVIDERS = {"youtube", "youtube_daily"}
_BATCH_SIZE = 20
_REFRESH_SECONDS = 6 * 60 * 60
_RETRY_SECONDS = 10 * 60
_EMPTY_RETRY_SECONDS = 30 * 60
_STALE_SECONDS = 3 * 24 * 60 * 60
_LAST_GOOD_SECONDS = 14 * 24 * 60 * 60
_MIN_TRACKS = 4
_YOUTUBE_ID = re.compile(r"[A-Za-z0-9_-]{11}")


def _label(value):
    return " ".join(html.unescape(value).split()) if isinstance(value, str) else ""


def _youtube_tracks(server, country):
    response = _youtube_api_get(server, "videos", {
        "chart": "mostPopular", "part": "snippet,status,contentDetails", "regionCode": country,
        "videoCategoryId": "10", "maxResults": 25,
        "fields": "items(id,snippet(title,channelTitle,categoryId),status(privacyStatus),contentDetails(duration))",
    })
    rows = []
    for rank, item in enumerate(response.get("items") or [], 1):
        video = str(item.get("id") or "")
        snippet = item.get("snippet") or {}
        if (not _YOUTUBE_ID.fullmatch(video) or snippet.get("categoryId") != "10"
                or (item.get("status") or {}).get("privacyStatus") != "public"):
            continue
        title, artist = _label(snippet.get("title")), _label(snippet.get("channelTitle"))
        if title and artist:
            rows.append({
                "title": title, "artist": artist, "videoId": video, "id": video,
                "playable_source_id": video, "source_provider": "youtube",
                "source_authority": "verified_catalog", "chart_rank": rank,
                "entity_key": f"youtube:{video}",
                "duration": _duration((item.get("contentDetails") or {}).get("duration")),
                "thumbnail": f"https://i.ytimg.com/vi/{video}/hqdefault.jpg",
            })
    return rows, "", len(rows)


def _apple_tracks(server, country):
    market = country.lower()
    response = server.upstream_http.get(
        f"https://rss.marketingtools.apple.com/api/v2/{market}/music/most-played/100/songs.json",
        timeout=(3, 6),
    )
    response.raise_for_status()
    feed = response.json().get("feed") or {}
    rows = []
    ranked = (feed.get("results") or [])[:100]
    for rank, item in enumerate(ranked, 1):
        store_id = str(item.get("id") or "")
        title, artist = _label(item.get("name")), _label(item.get("artistName"))
        if store_id.isascii() and store_id.isdecimal() and title and artist:
            rows.append({
                "title": title, "artist": artist, "chart_rank": rank,
                "entity_key": f"apple:{store_id}", "source_authority": "catalog_metadata",
                "source_url": str(item.get("url") or ""),
            })
    try:
        edition = datetime.fromisoformat(feed.get("updated", "")).date().isoformat()
    except (TypeError, ValueError):
        try:
            edition = parsedate_to_datetime(feed.get("updated", "")).date().isoformat()
        except (TypeError, ValueError, OverflowError):
            edition = ""
    return rows, edition, len(ranked)


def _daily_global_videos(server, country):
    charts = server.ytmusic.get_charts(country="ZZ") or {}
    playlist = next((
        row.get("playlistId") for row in charts.get("videos") or ()
        if isinstance(row, dict) and row.get("playlistId")
        and "daily top music videos" in _label(row.get("title")).casefold()
        and "global" in _label(row.get("title")).casefold()
    ), None)
    if not playlist:
        return [], "", 0
    rows = []
    result = server.ytmusic.get_playlist(playlist, limit=100) or {}
    ranked = result.get("tracks") or ()
    for rank, item in enumerate(ranked, 1):
        video = str(item.get("videoId") or "")
        title = _label(item.get("title"))
        artist = ", ".join(filter(None, (
            _label(a.get("name")) for a in item.get("artists") or () if isinstance(a, dict)
        )))
        if _YOUTUBE_ID.fullmatch(video) and title and artist:
            rows.append({
                "id": video, "videoId": video, "title": title, "artist": artist,
                "playable_source_id": video, "source_provider": "youtube",
                "source_authority": "verified_catalog", "entity_key": f"youtube:{video}",
                "chart_rank": rank, "duration": _duration(item.get("duration_seconds") or item.get("duration")),
                "thumbnail": f"https://i.ytimg.com/vi/{video}/hqdefault.jpg",
            })
    return rows, "", len(ranked)


def _weekly_global_songs(server, country):
    result = ListenBrainzClient(server).get(
        f"{LISTENBRAINZ_BASE_URL}/stats/sitewide/recordings",
        params={"range": "week", "count": 100},
    )
    edition = result.get("payload") or {}
    rows = []
    ranked = edition.get("recordings") or ()
    for rank, item in enumerate(ranked, 1):
        title, artist = _label(item.get("track_name")), _label(item.get("artist_name"))
        mbid = _label(item.get("recording_mbid"))
        if title and artist:
            rows.append({
                "title": title, "artist": artist, "album": _label(item.get("release_name")),
                "musicbrainz_recording_id": mbid, "chart_rank": rank,
                "entity_key": f"listenbrainz:{mbid or rank}",
                "source_authority": "catalog_metadata",
            })
    end = edition.get("to_ts")
    return rows, datetime.fromtimestamp(end, timezone.utc).date().isoformat() if end else "", len(ranked)


class HomeChartCollections:
    def __init__(self, server, repository):
        self._server = server
        self._repository = repository
        self._lock = Lock()
        self._pending = {}
        self._current = None
        self._running = False
        self._retry_at = {}

    def get(self, country):
        if country not in MARKETS and country not in {"ALL", "GLOBAL"}:
            return {"country": country, "cards": [], "refreshing": False}
        now = time.time()
        states = self._repository.home_progress(None if country == "ALL" else country)
        legacy_markets = self._repository.regional_home_markets()
        if country == "ALL":
            markets = {"US", "VN"} | legacy_markets | {market for market, _ in states}
            targets = [("GLOBAL", key) for key in _GLOBAL_PROVIDERS]
            targets.extend((market, key) for market in sorted(markets & MARKETS.keys())
                           for key in _PROVIDERS)
        else:
            targets = [(country, key) for key in (
                _GLOBAL_PROVIDERS if country == "GLOBAL" else _PROVIDERS
            )]

        cards, due = [], []
        for market, key in targets:
            _, state = states.get((market, key), (0, {}))
            if state.get("next_at", 0) <= now:
                due.append((market, key))
            card = state.get("card")
            if card and card["published_at"] + _LAST_GOOD_SECONDS > now:
                cards.append({**card, "stale": card["published_at"] + _STALE_SECONDS <= now})
            elif market in legacy_markets and key in _PROVIDERS:
                previous = self._legacy_card(market, key, now)
                if previous:
                    cards.append(previous)

        with self._lock:
            for target in due:
                if target != self._current and self._retry_at.get(target, 0) <= now:
                    self._pending.setdefault(target, None)
            if self._pending and not self._running:
                self._running = True
                Thread(target=self._refresh, name="home-charts", daemon=True).start()
            refreshing = any(target == self._current or target in self._pending for target in targets)
        return {"country": country, "refreshing": refreshing, "cards": cards}

    def _legacy_card(self, country, key, now):
        snapshot = self._repository.latest(country, f"home:{key}")
        if not snapshot or snapshot["generated_at"] + _LAST_GOOD_SECONDS <= now:
            return None
        meta = snapshot["provider_status"].get(key, {})
        card = self._card(country, key, meta.get("edition"), meta.get("source_count"),
                          snapshot["entries"], snapshot["generated_at"])
        return {**card, "stale": snapshot["generated_at"] + _STALE_SECONDS <= now}

    @staticmethod
    def _card(country, key, edition, total, tracks, published_at):
        if key == "youtube":
            market = "the United States" if country == "US" else MARKETS[country]
            title = f"Trending in {market}"
        elif key == "apple":
            title = f"Top 100 · {MARKETS[country]}"
        else:
            title = ("Daily Top Music Videos - Global" if key == "youtube_daily"
                     else "Global Weekly Top Songs")
        return {
            "id": f"home-chart:{key}:{country}", "title": title,
            "source": _SOURCE_NAMES[key], "edition": edition or "",
            "source_count": total or len(tracks), "track_count": len(tracks),
            "tracks": tracks, "published_at": published_at,
        }

    def _refresh(self):
        while True:
            with self._lock:
                if not self._pending:
                    self._running = False
                    return
                target = self._current = next(iter(self._pending))
                del self._pending[target]
            try:
                more = self._advance(*target)
            except Exception as exc:
                print(f"[EBB:home-charts] country={target[0]} source={target[1]} "
                      f"error={type(exc).__name__} database_code={getattr(exc, 'sqlite_errorname', '')}",
                      flush=True)
                with self._lock:
                    self._retry_at[target] = time.time() + _RETRY_SECONDS
            else:
                if more:
                    with self._lock:
                        self._pending.setdefault(target, None)
            finally:
                with self._lock:
                    self._current = None

    def _advance(self, country, key):
        now = time.time()
        revision, state = self._repository.home_progress(country).get((country, key), (0, {}))
        if state.get("next_at", 0) > now:
            return False
        if not state.get("rows") or state.get("refresh_at", 0) <= now:
            load = {
                "youtube": _youtube_tracks, "apple": _apple_tracks,
                "youtube_daily": _daily_global_videos, "listenbrainz_week": _weekly_global_songs,
            }[key]
            rows, edition, source_count = load(self._server, country)
            if not rows:
                raise ValueError("empty chart edition")
            edition = edition or datetime.fromtimestamp(now, timezone.utc).date().isoformat()
            same_edition = state.get("edition") == edition and state.get("rows") == rows
            card = state.get("card") or self._legacy_card(country, key, now)
            refresh_at = now + _REFRESH_SECONDS
            state = {
                "rows": rows, "edition": edition, "source_count": source_count,
                "cursor": 0, "refresh_at": refresh_at,
                "empty_until": state.get("empty_until", {}) if same_edition else {},
                "verified": state.get("verified", []) if same_edition else [],
                "card": card, "next_at": now,
            }

        rows = state["rows"]
        working = {track["chart_rank"]: track for track in state.get("verified") or []}
        cursor = state["cursor"]
        batch = rows[cursor:cursor + _BATCH_SIZE]
        # Ranks are stable only while the edition and ordered rows match.
        # Keep misses in the existing chart transaction, never in playback.
        empty = {rank: until for rank, until in state.get("empty_until", {}).items()
                 if until > now}
        pending = [row for row in batch if row["chart_rank"] not in working
                   and str(row["chart_rank"]) not in empty]
        misses = set()
        for track in self._verify(country, key, pending, empty_chart_ranks=misses):
            working[track["chart_rank"]] = track
        empty.update({str(rank): now + _EMPTY_RETRY_SECONDS for rank in misses})
        state["empty_until"] = empty
        self._fill_durations([working[row["chart_rank"]] for row in batch
                             if row["chart_rank"] in working])
        seen = set()
        entries = []
        for rank in sorted(working):
            track = working[rank]
            video = track.get("playable_source_id") or track.get("videoId")
            if video not in seen:
                entries.append(track)
                seen.add(video)
        # Keep full previous editions visible while preparing the first batch of a new one.
        cursor += len(batch)
        finished = cursor >= len(rows)
        card = state.get("card")
        if len(entries) >= _MIN_TRACKS and (
            not card or finished or len(entries) >= card["track_count"]
        ):
            state["card"] = self._card(country, key, state["edition"], state["source_count"], entries, time.time())
        state["verified"] = list(working.values())
        state["cursor"] = 0 if finished else cursor
        state["next_at"] = (
            min(state["refresh_at"], time.time() + _RETRY_SECONDS)
            if finished and (len(working) < len(rows) or any(
                not _duration(entry.get("duration") or entry.get("duration_seconds"))
                for entry in entries
            ))
            else state["refresh_at"] if finished else time.time()
        )
        saved = self._save_progress(country, key, revision, state)
        if saved and finished:
            print(f"[EBB:home-charts] country={country} source={key} "
                  f"edition={state['edition']} source_tracks={len(rows)} playable={len(entries)} "
                  f"published={bool(state.get('card') and state['card']['edition'] == state['edition'])}",
                  flush=True)
        return saved and not finished

    def _save_progress(self, country, key, revision, state):
        for delay in (1, 3, 0):
            try:
                return self._repository.save_home_progress(country, key, revision, state)
            except sqlite3.OperationalError as error:
                if not delay or not sqlite_temporarily_unavailable(error):
                    raise
                time.sleep(delay)

    def _verify(self, country, key, rows, *, empty_chart_ranks=None):
        if not rows:
            return []
        ranked_videos = {item["chart_rank"]: item.get("videoId") for item in rows}
        supply = verify_materialized_supply(
            self._server, MaterializedCandidateSupply(pools={"popularity": [
                {**item, "relationship_score": 1.0 / item["chart_rank"]} for item in rows
            ]}),
            TasteProfile(user_scope_id="charts", profile_key=f"home:{key}:{country}",
                         signal_tier="cold_start"),
            max_new_verifications=_BATCH_SIZE, max_workers=2, time_budget_seconds=26.0,
            # The chart commits verified sources with its progress. A second cache
            # write for every discovery wave can hold up publishing the whole card.
            hydrate_artist_artwork=False, persist_sources=False,
            empty_chart_ranks=empty_chart_ranks,
        )
        entries = []
        for item in supply.pools.get("popularity", []):
            video = str(item.get("playable_source_id") or item.get("videoId") or "")
            if key in _VIDEO_PROVIDERS and video != ranked_videos.get(item["chart_rank"]):
                continue
            if item.get("playable") is True and _YOUTUBE_ID.fullmatch(video):
                entries.append(item)
        return entries

    def _fill_durations(self, entries):
        missing = {item.get("playable_source_id") or item.get("videoId") for item in entries
                   if not _duration(item.get("duration") or item.get("duration_seconds"))}
        if missing:
            try:
                response = _youtube_api_get(self._server, "videos", {
                    "id": ",".join(sorted(missing)), "part": "contentDetails",
                    "fields": "items(id,contentDetails(duration))",
                }, timeout_seconds=4)
            except Exception:
                response = {}
            durations = {row.get("id"): _duration((row.get("contentDetails") or {}).get("duration"))
                         for row in response.get("items", [])}
            for item in entries:
                video = item.get("playable_source_id") or item.get("videoId")
                if video in missing and durations.get(video):
                    item["duration"] = durations[video]
