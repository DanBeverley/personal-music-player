"""Bounded standard playback renewal and completed long AAC replay."""

from dataclasses import dataclass, field
import hashlib
import os
import shutil
import threading
import time
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .stream_buffers import get_cached_stream_chunk, stream_chunk_matches
from .stream_sources import (
    PlaybackSourceExpired,
    refresh_stream_info,
    verified_foreground_start,
    _remember_selected_stream,
)


def enabled():
    return (
        os.getenv("NEATIE_CONTINUITY") == "1"
        and os.getenv("NEATIE_STANDARD_ONLY") == "1"
    )


def identity(info, chunk):
    if not chunk or not stream_chunk_matches(chunk, info):
        return None
    query = parse_qs(urlsplit(info["url"]).query)
    version = query.get("lmt", [""])[0]
    etag = chunk.get("etag") or ""
    if not version.isdigit() and (not etag or etag.startswith("W/")):
        return None
    return (
        info.get("validation_video_id"),
        info.get("format_id"),
        info.get("audio_codec"),
        chunk["total_length"],
        chunk["content_type"],
        version,
        etag,
        hashlib.sha256(chunk["bytes"][:65536]).digest(),
    )


class Continuation:
    """One recovery and one expiry refresh per active foreground session."""

    def __init__(self, session, fingerprint, duration):
        self.session = session
        self.fingerprint = fingerprint
        self.lock = threading.Lock()
        self.used = False
        self.expiry_used = False
        self.ends = time.monotonic() + min(86400, max(0, duration)) + 1200
        self.fresh = None

    def renew(self, server, video, rejected, *, expiry=False):
        with self.lock:
            if self.fresh and self.fresh["url"] != rejected["url"]:
                return self.fresh
            if expiry:
                if self.expiry_used:
                    raise PlaybackSourceExpired("Session lifetime exceeded")
                self.expiry_used = True
            else:
                if self.used:
                    raise PlaybackSourceExpired("Continuation renewal exhausted")
                self.used = True
            try:
                # A dropped connection may be followed by a denied replacement.
                # Use the same bounded foreground validation as an initial tap.
                with verified_foreground_start(
                    os.getenv("NEATIE_FOREGROUND_RENEWAL") == "1"
                ):
                    new = refresh_stream_info(server, video)
                prefix = get_cached_stream_chunk(server, video)
                if (
                    new["url"] == rejected["url"]
                    or new.get("direct_client") != "default"
                    or self.fingerprint != identity(new, prefix)
                ):
                    raise PlaybackSourceExpired("Recording identity changed")
                self.fresh = {**new, "pinned": True, "_continuation": self}
                _remember_selected_stream(
                    server,
                    video,
                    self.session,
                    self.fresh,
                    float(new.get("expires_at") or time.time() + 1200),
                )
                return self.fresh
            except Exception as exc:
                raise PlaybackSourceExpired("Cannot resume this recording") from exc


def attach(info, chunk, session):
    if (
        enabled()
        and session
        and info.get("pinned")
        and info.get("direct_client") == "default"
        and "_continuation" not in info
    ):
        key = identity(info, chunk)
        if key and all(key[:3]):
            info.setdefault(
                "_continuation",
                Continuation(session, key, float(info.get("duration") or 0)),
            )


def renew_if_expiring(server, video, session, request):
    """A long listening session can outlast the original provider URL."""
    if not enabled() or not session or not hasattr(server, "stream_info_lock"):
        return
    params = request.query_params
    if params.get("background", "").lower() in {"1", "true", "yes"} or any(
        params.get(k) for k in ("stream_version", "cache_version", "cache_variant")
    ):
        return
    with server.stream_info_lock:
        entry = server.stream_info_cache.get(f"selected:{session}:{video}")
        if not entry or not 0 < entry["expires_at"] <= time.time() + 15:
            return
        info = entry["payload"]
        continuation = info.get("_continuation")
    if continuation and time.monotonic() < continuation.ends:
        continuation.renew(server, video, info, expiry=True)


@dataclass
class _Capture:
    session: str
    size: int
    written: int = 0
    digest: object = field(default_factory=hashlib.sha256)
    touched: float = field(default_factory=time.time)


class LongReplay:
    """Single API writer. Only sequentially consumed, complete indexed mixes qualify."""

    min_size = 32 << 20
    max_size = 480 << 20
    budget = 1024 << 20
    ttl = 86400

    def __init__(self, directory):
        self.root = Path(directory) / "long"
        self.lock = threading.Lock()
        self.active = {}
        self.checked = {}
        self.pins = {}

    def _key(self, video):
        return hashlib.sha256(video.encode()).hexdigest()

    def _reserve(self, size):
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        now = time.time()
        for key, state in list(self.active.items()):
            if state.touched + 1800 < now:
                self.active.pop(key)
        used = size + sum(state.size for state in self.active.values())
        for part in self.root.glob("*.part"):
            if part.stem not in self.active:
                part.unlink(missing_ok=True)
        for file in sorted(
            self.root.glob("*.mp4"), key=lambda f: f.stat().st_mtime, reverse=True
        ):
            st = file.stat()
            if self.pins.get(file, 0) < now and (
                used + st.st_size > self.budget or now - st.st_mtime > self.ttl
            ):
                file.unlink(missing_ok=True)
                self.checked.pop(file, None)
                self.pins.pop(file, None)
            else:
                used += st.st_size
        return used <= self.budget and shutil.disk_usage(self.root).free > used + (
            512 << 20
        )

    def append(self, video, session, size, offset, block):
        if not self.min_size < size <= self.max_size:
            return
        key = self._key(video)
        path = self.root / (key + ".part")
        with self.lock:
            try:
                state = self.active.get(key)
                if state and state.touched + 1800 < time.time():
                    self.active.pop(key)
                    state = None
                if not state:
                    # A zero-based seek on the original session must not
                    # allocate a second copy after a complete capture.
                    if (
                        offset
                        or any(
                            time.time() - f.stat().st_mtime < self.ttl
                            for f in self.root.glob(key + "-*.mp4")
                        )
                        or not self._reserve(size)
                    ):
                        return
                    path.write_bytes(b"")
                    state = self.active[key] = _Capture(session, size)
                if (
                    state.session != session
                    or state.size != size
                    or offset > state.written
                    or offset + len(block) > size
                ):
                    return
                data = block[state.written - offset :]
                if not data:
                    return
                with path.open("ab") as out:
                    if out.write(data) != len(data):
                        raise OSError("Short replay write")
                state.written += len(data)
                state.digest.update(data)
                state.touched = time.time()
                if state.written == size:
                    self.active.pop(key)
                    dest = self.root / (key + "-" + state.digest.hexdigest() + ".mp4")
                    path.replace(dest)
            except OSError:
                self.active.pop(key, None)

    def lookup(self, video):
        from .stream_longform import parse_mix
        from .stream_verified_audio import VerifiedAudio

        try:
            now = time.time()
            with self.lock:
                files = list(self.root.glob(self._key(video) + "-*.mp4"))
                if not files:
                    return None
                file = max(files, key=lambda p: p.stat().st_mtime)
                stat = file.stat()
                if (
                    # Windows can round a new file's write time ahead of the
                    # process clock by a tick. Bound that tolerance to one second.
                    not -1 <= now - stat.st_mtime < self.ttl
                    or stat.st_size > self.max_size
                ):
                    return None
                checked = self.checked.get(file) == (stat.st_mtime_ns, stat.st_size)
            with file.open("rb") as src:
                mix = parse_mix(video, {}, src.read(262144), stat.st_size)
                if not checked:
                    src.seek(0)
                    if (
                        hashlib.file_digest(src, "sha256").hexdigest()
                        != file.stem.split("-")[1]
                    ):
                        return None
            lifetime = mix.duration + 1200
            with self.lock:
                if not file.exists():
                    return None
                self.checked[file] = (stat.st_mtime_ns, stat.st_size)
                self.pins[file] = now + lifetime
            return VerifiedAudio(
                file, stat.st_size, mix.duration, time.monotonic() + lifetime
            )
        except (OSError, ValueError, IndexError):
            return None


def _store():
    directory = os.getenv("NEATIE_VERIFIED_REPLAY_DIR")
    if directory and enabled() and not os.getenv("AURALIS_YTDLP_COOKIES_PATH"):
        return LongReplay(directory)


store = _store()


def capture(chunks, video, session, size, start):
    offset = start
    try:
        for block in chunks:
            store.append(video, session, size, offset, block)
            offset += len(block)
            yield block
    finally:
        chunks.close()
