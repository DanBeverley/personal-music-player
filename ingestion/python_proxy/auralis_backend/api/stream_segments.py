"""Expose completed segments of a pinned Opus conversion to native HLS."""
from pathlib import Path
import subprocess
import tempfile
from threading import Event
import time

from .stream_longform import Mix

# Exactly 150 AAC frames at 48 kHz. Fold a short tail into the last part.
_PERIOD = 3.2
MAX_SECONDS = 600


class Conversion:
    def __init__(self, directory, duration, timeout):
        self.storage = tempfile.TemporaryDirectory(dir=directory)
        self.root = Path(self.storage.name)
        self.count = int(duration / _PERIOD)
        self.duration = duration
        self.timeout = timeout
        self.finished = Event()
        self.complete = False

    def path(self, index):
        return self.root / f'part{index}.ts'

    def read(self, index):
        path = self.path(index)
        deadline = time.monotonic() + self.timeout
        last = index == self.count - 1
        while not self.finished.is_set() and (last or not path.exists()):
            if time.monotonic() >= deadline:
                raise TimeoutError('segment not ready')
            self.finished.wait(0.04)
        if last and not self.complete:
            raise ValueError('incomplete conversion')
        data = path.read_bytes()
        if last:
            for extra in (index+1, index+2):
                if self.path(extra).exists():
                    data += self.path(extra).read_bytes()
        if not data or data[0] != 0x47 or len(data) % 188:
            raise ValueError('invalid local transport stream')
        return data

    def encode(self, command, key, first):
        parts = [(0, 0, _PERIOD)] * (self.count - 1)
        parts.append((0, 0, self.duration - (self.count - 1) * _PERIOD))
        mix = Mix(key, {}, 0, b'', 0, parts, self.duration, read_ts=self.read,
                  expires=time.monotonic() + self.duration + 1200)
        # Atomic renames keep partial segments invisible. A bounded session
        # owns the files until expiry or eviction from the playlist registry.
        args = [*command, '-ar', '48000', '-ac', '2', '-f', 'hls',
                '-hls_time', str(_PERIOD), '-hls_flags', 'temp_file',
                '-hls_list_size', '0', '-hls_segment_filename', 'part%d.ts', 'audio.m3u8']
        end = time.monotonic() + self.timeout
        try:
            with subprocess.Popen(args, cwd=self.root, stdout=subprocess.DEVNULL,
                                  stderr=subprocess.DEVNULL) as process:
                try:
                    while process.poll() is None:
                        if time.monotonic() > end:
                            raise TimeoutError('conversion timeout')
                        if self.path(0).exists():
                            self.read(0)
                            first.set_result(mix)
                            break
                        time.sleep(0.025)
                    if process.wait(timeout=max(0, end - time.monotonic())):
                        raise ValueError('AAC conversion failed')
                finally:
                    if process.poll() is None:
                        process.kill()
            if not self.path(self.count - 1).exists() or self.path(self.count + 2).exists():
                raise ValueError('unexpected segment count')
            self.complete = True
        finally:
            self.finished.set()
        # The verifier normalizes the same transport packets to fast-start
        # M4A and decodes the entire recording before any replay is saved.
        for i in range(self.count):
            yield self.read(i)
