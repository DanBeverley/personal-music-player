"""Bounded, local AAC files for playback that must not expose fragmented MP4."""

from collections import OrderedDict
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from threading import BoundedSemaphore, Lock
import json
import os
import shutil
import subprocess
import tempfile
import time

from .stream_cache import R2StreamCache, get_stream_cache, normalize_source_file
from .replay_store import ReplayStore
from .stream_sources import (PlaybackSourceExpired, can_retry_background_failure,
                             classify_stream_failure, stream_failure_diagnostics)


MAX_AUDIO_BYTES = 32 * 1024 * 1024
MAX_CACHE_BYTES = 192 * 1024 * 1024
VERIFY_SECONDS = 40
_TTL_SECONDS = 20 * 60


@dataclass(frozen=True)
class VerifiedAudio:
    path: Path
    size: int
    duration: float
    expires: float


class VerifiedAudioBusy(Exception):
    pass


class VerifiedAudioCache:
    def __init__(self):
        self.lock = Lock()
        self.slots = BoundedSemaphore(2)
        self.background_slot = BoundedSemaphore(1)
        self.ready = OrderedDict()
        self.pending = {}
        self.directory = None
        self.published = set()
        self.publish_slot = BoundedSemaphore(1)
        self.publisher = ThreadPoolExecutor(max_workers=1, thread_name_prefix='verified-r2')
        self.writer = None
        self.next_publish = 0.0
        directory = os.environ.get('NEATIE_VERIFIED_REPLAY_DIR')
        self.disk = ReplayStore(directory, MAX_AUDIO_BYTES) if (
            directory and os.environ.get('NEATIE_VERIFIED_R2_CACHE') != '1'
            and not os.environ.get('AURALIS_YTDLP_COOKIES_PATH')) else None
        self.restore_slot = BoundedSemaphore(1)

    def _prune(self, reserve=0):
        for key, item in list(self.ready.items()):
            if item.expires <= time.monotonic():
                self.ready.pop(key).path.unlink(missing_ok=True)
                self.published.discard(item.path)
        while sum(item.size for item in self.ready.values()) + reserve > MAX_CACHE_BYTES:
            item = self.ready.popitem(last=False)[1]
            item.path.unlink(missing_ok=True)
            self.published.discard(item.path)

    def find(self, key):
        with self.lock:
            self._prune()
            item = self.ready.get(key)
            if item is not None:
                self.ready.move_to_end(key)
                return item
            if not self.disk or key in self.pending or not self.restore_slot.acquire(blocking=False):
                return None
        try:
            restored = self.disk.restore(key, self._directory())
            if not restored:
                return None
            item = VerifiedAudio(*restored, time.monotonic() + _TTL_SECONDS)
            with self.lock:
                if key in self.ready or key in self.pending:
                    item.path.unlink(missing_ok=True)
                    return self.ready.get(key)
                self._prune(reserve=item.size)
                self.ready[key] = item
                self.published.add(item.path)
            return item
        except OSError:
            return None  # Missing or unavailable local storage is a cache miss.
        finally:
            self.restore_slot.release()

    def persist_replay(self, server, key, item, *, explicit_retry=False):
        # Parallel opening probes belong to the first play. Give normal replay
        # requests a short separation before spending a durable cache write.
        if not explicit_retry and item.expires - time.monotonic() >= _TTL_SECONDS - 10:
            return
        if not self.disk:
            credentials = (os.environ.get('NEATIE_VERIFIED_R2_WRITE_ACCESS_KEY_ID'),
                           os.environ.get('NEATIE_VERIFIED_R2_WRITE_SECRET_ACCESS_KEY'))
            if os.environ.get('NEATIE_VERIFIED_R2_CACHE') != '1' or not all(credentials):
                return
            reader = get_stream_cache(server)
            if reader.backend_name != 'r2':
                return
        with self.lock:
            if (item.path in self.published or time.monotonic() < self.next_publish
                    or not self.publish_slot.acquire(blocking=False)):
                return

        def publish():
            try:
                if self.disk:
                    stored = self.disk.save(key, item)
                else:
                    if self.writer is None:
                        self.writer = R2StreamCache(getattr(server, 'raw', server), credentials=credentials)
                    with item.path.open('rb') as body:
                        stored = self.writer.publish_verified_audio(key, body, item.size, item.duration)
                    if stored:
                        reader.invalidate(key)
                with self.lock:
                    if not stored:
                        self.next_publish = time.monotonic() + 300
                    elif self.ready.get(key) is item:
                        self.published.add(item.path)
            except FileNotFoundError:
                pass
            except Exception as exc:
                with self.lock:
                    self.next_publish = time.monotonic() + 60
                print(f'[EBB:verified-replay] event=publication_failed error={type(exc).__name__}', flush=True)
            finally:
                self.publish_slot.release()

        try:
            self.publisher.submit(publish)
        except RuntimeError:  # The process is shutting down.
            self.publish_slot.release()

    def prepare(self, key, source, recover, *, background=False, allow_takeover=True, expected_seconds=0):
        with self.lock:
            self._prune()
            if key in self.ready:
                self.ready.move_to_end(key)
                return self.ready[key]
            entry = self.pending.get(key)
            owner = entry is None
            if owner:
                pending = Future()
                self.pending[key] = (pending, background)
            else:
                pending, speculative = entry
        if not owner:
            try:
                return pending.result(timeout=VERIFY_SECONDS)
            except Exception as exc:
                if (not allow_takeover or background or not speculative or not pending.done()
                        or not can_retry_background_failure(
                            classify_stream_failure(exc)['code'], stream_failure_diagnostics(exc))):
                    raise
                return self.prepare(key, source, recover, allow_takeover=False,
                                    expected_seconds=expected_seconds)
        reserved = background and self.background_slot.acquire(blocking=False)
        try:
            if background and not reserved:
                raise VerifiedAudioBusy('background verification slot occupied')
            if not self.slots.acquire(blocking=False):
                raise VerifiedAudioBusy('verification slots occupied')
            try:
                try:
                    item = self._prepare(source)
                except PlaybackSourceExpired as exc:
                    # No response has opened this file. Discard the partial
                    # transfer before trying the renewed lease from byte zero.
                    item = self._prepare(lambda: recover(exc))
                if expected_seconds and abs(item.duration - expected_seconds) > 2:
                    item.path.unlink(missing_ok=True)
                    raise ValueError('Converted recording duration mismatch')
                with self.lock:
                    self._prune(reserve=item.size)
                    self.ready[key] = item
            finally:
                self.slots.release()
            pending.set_result(item)
            return item
        except Exception as exc:
            with self.lock:
                self.pending.pop(key, None)
            pending.set_exception(exc)
            raise
        finally:
            if reserved:
                self.background_slot.release()
            with self.lock:
                if self.pending.get(key, (None,))[0] is pending:
                    self.pending.pop(key)

    def from_cached_opus(self, key, cache, head, *, background=False, first=None):
        """Convert only a pinned local object, sharing the normal verification limits."""
        def encode():
            expected = int(head['content_length'])
            with tempfile.TemporaryDirectory(dir=self._directory()) as tmp:
                source = Path(tmp) / 'recording.webm'
                target = Path(tmp) / 'recording.m4a'
                with source.open('wb') as output:
                    for chunk in cache.iter_object(key, expected=head):
                        if output.tell() + len(chunk) > expected:
                            raise ValueError('Oversized cached recording')
                        output.write(chunk)
                    if output.tell() != expected:
                        raise ValueError('Incomplete cached recording')
                command = [
                    'ffmpeg', '-nostdin', '-v', 'error', '-xerror', '-threads', '1',
                    '-protocol_whitelist', 'file', '-f', 'matroska', '-i', str(source),
                    '-map', '0:a:0', '-vn', '-c:a', 'aac', '-threads', '1',
                    '-aac_coder', 'fast', '-b:a', '128k', '-fs', str(MAX_AUDIO_BYTES)]
                if first is not None:
                    from .stream_segments import Conversion, MAX_SECONDS
                    result = subprocess.run([
                        'ffprobe', '-v', 'error', '-protocol_whitelist', 'file',
                        '-f', 'matroska', '-show_entries', 'format=duration',
                        '-of', 'json', str(source)], capture_output=True, timeout=5, check=True)
                    duration = float(json.loads(result.stdout)['format'].get('duration') or 0)
                    if 10 <= duration <= MAX_SECONDS and abs(duration - expected_seconds) <= 2:
                        conversion = Conversion(self._directory(), duration, VERIFY_SECONDS)
                        yield from conversion.encode(command, key, first)
                        return
                subprocess.run([*command, str(target)], check=True, capture_output=True,
                               timeout=VERIFY_SECONDS)
                if target.stat().st_size >= MAX_AUDIO_BYTES:
                    raise ValueError('Converted recording exceeds replay limit')
                with target.open('rb') as audio:
                    yield from iter(lambda: audio.read(65536), b'')

        def expired(exc):
            raise exc

        expected_seconds = float(head.get('metadata', {}).get('duration') or 0)
        item = self.prepare(key, encode, expired, background=background,
                            expected_seconds=expected_seconds)
        if self.disk and not background:
            self.persist_replay(None, key, item, explicit_retry=True)
        return item

    def _directory(self):
        with self.lock:
            if self.directory is None:
                self.directory = tempfile.TemporaryDirectory(prefix='neatie-verified-')
            return self.directory.name

    def _prepare(self, source):
        directory = self._directory()
        if shutil.disk_usage(directory).free < 8 * MAX_AUDIO_BYTES:
            raise VerifiedAudioBusy('insufficient disk for audio verification')
        deadline = time.monotonic() + VERIFY_SECONDS
        normalized = None
        keep = False
        with tempfile.NamedTemporaryFile(dir=directory, suffix='.mp4', delete=False) as raw:
            path = Path(raw.name)
            try:
                chunks = iter(source())
                try:
                    for chunk in chunks:
                        if raw.tell() + len(chunk) > MAX_AUDIO_BYTES or time.monotonic() > deadline:
                            raise ValueError('audio verification limit exceeded')
                        raw.write(chunk)
                finally:
                    chunks.close()
                raw.close()
                normalized = Path(normalize_source_file(str(path), 'audio/mp4'))
                probe = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'a:0',
                    '-show_entries', 'format=duration:stream=codec_name', '-of', 'json',
                    str(normalized)], check=True, capture_output=True, timeout=10)
                facts = json.loads(probe.stdout)
                size = normalized.stat().st_size
                duration = float(facts['format']['duration'])
                if (facts['streams'] != [{'codec_name': 'aac'}]
                        or not 0 < size <= MAX_AUDIO_BYTES or not 0 < duration <= 86400):
                    raise ValueError('verified audio is not a complete AAC file')
                keep = True
                return VerifiedAudio(normalized, size, duration, time.monotonic() + _TTL_SECONDS)
            finally:
                raw.close()
                path.unlink(missing_ok=True)
                if normalized and not keep:
                    normalized.unlink(missing_ok=True)


verified_audio = VerifiedAudioCache()
