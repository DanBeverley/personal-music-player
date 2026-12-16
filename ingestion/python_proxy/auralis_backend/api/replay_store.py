"""Bounded single-writer cache for repeat plays of already verified AAC."""
from .acquisition_metrics import observe
from .mp4_audio import restore_fragmented_replay
import hashlib
import os
import shutil
import struct
import subprocess
import tempfile
import time
from pathlib import Path


class ReplayStore:
    # Host-mounted, private to the API. No provider URLs or user metadata.
    budget = 256 * 1024 * 1024
    ttl = 24 * 3600
    header = struct.Struct('!dd32s')

    def __init__(self, directory, max_item):
        self.root = Path(directory)
        self.max_item = max_item
        try:
            self.budget = min(1024, max(1, int(os.getenv('NEATIE_REPLAY_MIB', '256')))) << 20
        except ValueError:
            pass

    def _path(self, key):
        return self.root / (hashlib.sha256(key.encode()).hexdigest() + '.aac1')

    def save(self, key, item):
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        if not 0 < item.size <= self.max_item or not 0 < item.duration <= 86400:
            return False
        now = time.time()
        used = item.size + self.header.size
        if used > self.budget or shutil.disk_usage(self.root).free < used + (512 << 20):
            return False
        for path in sorted(self.root.glob('*.aac1'), key=lambda p: p.stat().st_mtime, reverse=True):
            if path == self._path(key):
                continue
            stat = path.stat()
            if stat.st_mtime + self.ttl <= now or used + stat.st_size > self.budget:
                path.unlink(missing_ok=True)
            else:
                used += stat.st_size
        with item.path.open('rb') as audio:
            data = audio.read(self.max_item + 1)
        if len(data) != item.size:
            return False
        dest = self._path(key)
        # The API has one publisher. Reuse its staging name after a crash.
        pending = self.root / 'pending.tmp'
        try:
            with pending.open('wb') as output:
                output.write(self.header.pack(now, item.duration, hashlib.sha256(data).digest()))
                output.write(data)
            os.replace(pending, dest)
            return True
        finally:
            pending.unlink(missing_ok=True)

    def restore(self, key, directory):
        # Materialize a separate session file so eviction cannot break a seek.
        with self._path(key).open('rb') as source:
            header = source.read(self.header.size)
            if len(header) != self.header.size:
                return None
            created, duration, digest = self.header.unpack(header)
            if not 0 <= time.time() - created < self.ttl or not 0 < duration <= 86400:
                return None
            data = source.read(self.max_item + 1)
        if not 0 < len(data) <= self.max_item or hashlib.sha256(data).digest() != digest:
            return None
        # Legacy HLS captures used fragmented MP4 even on file-only clients.
        if data[4:12] == b'ftypiso5':
            try:
                return restore_fragmented_replay(data, directory, duration)
            except (ValueError, OSError, subprocess.SubprocessError):
                observe('invalid_replay')
                return None
        with tempfile.NamedTemporaryFile(dir=directory, suffix='.m4a', delete=False) as audio:
            try:
                audio.write(data)
                audio.flush()
            except OSError:
                audio.close()
                Path(audio.name).unlink(missing_ok=True)
                raise
        # Only recency changes. The immutable creation time still enforces TTL.
        try:
            os.utime(self._path(key), None)
        except OSError:
            pass
        observe('disk_restore')
        return Path(audio.name), len(data), duration
