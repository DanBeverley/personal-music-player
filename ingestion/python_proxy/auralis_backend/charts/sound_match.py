"""Resolve named global sounds off the Home request path, without opening media."""
import logging
import re
import time
import unicodedata

log = logging.getLogger(__name__)


def _words(value):
    text = unicodedata.normalize("NFKD", (value or "").casefold().replace("đ", "d"))
    return " ".join(re.findall(r"[^\W_]+", "".join(c for c in text if not unicodedata.combining(c))))


def _title(value):
    text = re.sub(r"\b(?:ft|featuring)\b", "feat", _words(value))
    return text.replace("live mtv unplugged", "mtv unplugged").replace("sped up version", "sped up")


def _catalog_title(raw, wanted):
    """Only remove a parallel title when the complete requested title remains."""
    raw = raw or ""
    native, sep, latin = raw.partition(" - ")
    if not sep:
        native, sep, latin = raw.partition(" ")
        if not re.fullmatch(r"[가-힣]+", native):
            return _title(raw)
    if (sep and re.search(r"[가-힣ぁ-ヿ一-鿿]", native)
            and not re.search(r"ライブ|カバー|リミックス|バージョン|伴奏|歌ってみた|倍速|編集|短縮|原曲|版|カラオケ|라이브|커버|리믹스|버전", native)
            and re.search("[a-z]", wanted) and _title(latin) == wanted
            and all(token in wanted.split() for token in re.findall("[a-z0-9]+", native.casefold()))):
        return wanted
    return _title(raw)


def localized_match(sound, candidates, localized):
    """Require the same recording and credited artist IDs in both locales."""
    ids = {r["videoId"]: [a.get("id") for a in r.get("artists") or []]
           for r in candidates if r.get("videoId") and r.get("isAvailable") is not False
           and _title((r.get("title") or "").partition(" - ")[0]) == _title(sound["title"])}
    for row in localized:
        credits = [a for a in row.get("artists") or [] if a.get("id") or
                   not re.fullmatch(r"再生回数 [0-9.,]+[万億]? 回", a.get("name") or "")]
        channels = [a.get("id") for a in credits]
        if channels and all(channels) and channels == ids.get(row.get("videoId")):
            if result := match(sound, dict(row, artists=credits)):
                return result
    return None


def match(sound, row, *, video=False):
    """A clip duration is a lower bound. Never strip a remix, speed or edit label."""
    source = row.get("id" if video else "videoId")
    if row.get("isAvailable") is False or not re.fullmatch(r"[\w-]{11}", source or "", re.ASCII):
        return None
    seconds = row.get("duration" if video else "duration_seconds")
    if not isinstance(seconds, (int, float)) or not max(45, sound.get("clip_seconds", 0) - 4) <= seconds <= 900:
        return None
    artist = _words(sound["artist"])
    wanted = _title(sound["title"])
    title = _title(row.get("title")) if video else _catalog_title(row.get("title"), wanted)
    if not artist or not wanted or sound.get("original_sound"):
        return None
    if video:
        channel = re.sub(r" (?:topic|official)$", "", _words(row.get("channel")))
        if channel != artist:
            return None
        title = re.sub(r" (?:official )?(?:(?:lyric|music) )?(?:video|audio|visualizer)$", "", title)
        title = title.removeprefix(artist + " ")
    else:
        credit = _words(" ".join(a["name"] for a in row.get("artists") or [] if a.get("name")))
        if credit != artist:
            remixer = credit.removeprefix(artist + " ")
            if remixer == credit or not wanted.endswith(" " + remixer + " remix"):
                return None
            title = title.replace(artist + " vs " + remixer + " ", "")
    if " feat " not in wanted:
        title = re.sub(r" feat (?!.*\b(?:remix|edit|live|instrumental|cover|slowed|sped|acoustic|mashup)\b).+$", "", title)
    if title != wanted:
        return None
    return {"playable_source_id": source, "duration": int(seconds),
            "thumbnail": f"https://i.ytimg.com/vi/{source}/hqdefault.jpg",
            "matched_by": "youtube" if video else "ytmusic"}


def resolve(server, sound):
    from ..search.upstream_runtime import ytdlp_song_search

    if sound.get("original_sound") or not _words(sound["artist"]):
        return None
    query = f"{sound['title']} {sound['artist']}"
    error = None
    for video in (False, True):
        try:
            rows = (ytdlp_song_search(server, query, 8) if video else
                    server.ytmusic.search(query, filter="songs", limit=8))
        except Exception as exc:
            error = exc
            continue
        for row in (rows or [])[:8]:
            if result := match(sound, row, video=video):
                return result
        if not video and re.search(r"[ぁ-ヿ一-鿿]", sound["artist"]):
            # Only confirm a localized credit on an already observed title.
            same = [r for r in (rows or [])[:8]
                    if _title((r.get("title") or "").partition(" - ")[0]) == _title(sound["title"])]
            if same:
                try:
                    from ytmusicapi import YTMusic
                    local = YTMusic(language="ja").search(query, filter="songs", limit=5)
                    if result := localized_match(sound, same, local):
                        return result
                except Exception as exc:
                    error = exc
    if error:
        raise error
    return None


def signature(sound):
    return (sound["sound_id"], sound["title"], sound["artist"],
            sound.get("clip_seconds"), sound.get("original_sound"))


def prepare(server, repository, entries, *, limit=None):
    """Share positive and negative decisions, never cache a provider exception."""
    now = time.time()
    cached = repository.sound_matches(entries, now)
    pending = [s for s in entries if s["sound_id"] not in cached]
    if not pending or not repository.claim_tiktok_refresh("resolve:global", now=now, interval=600):
        return
    changes = []
    failures = 0
    for sound in pending[:limit]:
        try:
            result = resolve(server, sound)
        except Exception as exc:
            log.warning("TikTok lookup unavailable (%s)", type(exc).__name__)
            failures += 1
            if failures >= 3:
                break
            continue
        changes.append((sound, result, now + (7 * 86400 if result else 6 * 3600)))
    if changes:
        repository.save_sound_matches(changes, now)
