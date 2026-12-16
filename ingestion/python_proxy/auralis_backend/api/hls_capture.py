"""Capture only requested HLS fragments, verify locally, then publish AAC for replay."""
from concurrent.futures import ThreadPoolExecutor
import logging
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
import time
from uuid import uuid4

from . import continuity
from .mp4_audio import check_replay_header
from .stream_cache import normalize_source_file
from .stream_longform import parse_mix
from .stream_verified_audio import MAX_AUDIO_BYTES, VerifiedAudio, verified_audio

_log = logging.getLogger(__name__)
_worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix='hls-replay')
_queue = threading.BoundedSemaphore(3)
_budget = threading.Lock()
_staged = 0
_LIMIT = 512 << 20


def _verify(src, dest, duration):
    # Stream copy only. A separate decode pass verifies the actual stored bytes.
    subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-xerror', '-i', str(src),
                    '-map', '0:a:0', '-c:a', 'copy', '-bsf:a', 'aac_adtstoasc',
                    '-movflags', '+dash+global_sidx+skip_trailer+default_base_moof+delay_moov',
                    '-frag_duration', '5000000', str(dest)],
                   timeout=90, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    with dest.open('rb') as file:
        prefix = file.read(262144)
        check_replay_header(prefix)
        mix = parse_mix('', {}, prefix, dest.stat().st_size)
    if abs(mix.duration - duration) > 0.5:
        raise ValueError('incomplete remux')
    result = subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-xerror', '-i', str(dest),
                             '-progress', 'pipe:1', '-map', '0:a:0', '-f', 'null', '-'],
                            timeout=300, check=True, capture_output=True)
    stats = dict(line.split('=', 1) for line in result.stdout.decode().splitlines() if '=' in line)
    if stats.get('progress') != 'end' or abs(int(stats['out_time_us']) / 1e6 - duration) > 0.5:
        raise ValueError('incomplete decode')
    return mix.duration


def _publish(video, src, duration):
    directory = Path(verified_audio._directory())
    dest = directory / (uuid4().hex + '.mp4')
    try:
        seconds = _verify(src, dest, duration)
        size = dest.stat().st_size
        if size > MAX_AUDIO_BYTES:
            if continuity.store and size <= continuity.store.max_size:
                with dest.open('rb') as f:
                    while block := f.read(1 << 20):
                        continuity.store.append(video, dest.name, size, f.tell()-len(block), block)
            return
        # Short replays are served as files. Keep the indexed fragments only
        # for long mixes, which are delivered as native HLS.
        flat = Path(normalize_source_file(str(dest), 'audio/mp4'))
        dest.unlink(missing_ok=True)
        dest = flat
        item = VerifiedAudio(dest, dest.stat().st_size, seconds, time.monotonic()+1200)
        with verified_audio.lock:
            if video in verified_audio.ready or video in verified_audio.pending:
                return
            verified_audio._prune(reserve=item.size)
            verified_audio.ready[video] = item
            dest = None
        if verified_audio.disk:
            verified_audio.persist_replay(None, video, item, explicit_retry=True)
    finally:
        if dest is not None:
            dest.unlink(missing_ok=True)


class Capture:
    """One private spool per active recording. No work is scheduled on a partial play."""

    def __init__(self, video, durations):
        self.video = video
        self.count = len(durations)
        self.duration = sum(durations)
        self.file = None
        self.offsets = {}
        self.size = 0
        self.closed = False

    def close(self):
        global _staged
        self.closed = True
        if self.file is not None:
            with _budget:
                _staged -= self.size
            file, self.file = self.file, None
            file.close()

    def __del__(self):
        self.close()

    def read(self, index):
        if self.closed or index not in self.offsets:
            return None
        try:
            start, size = self.offsets[index]
            self.file.seek(start)
            data = self.file.read(size)
            if len(data) == size:
                return data
        except OSError:
            pass
        self.close()

    def add(self, index, data, extension):
        global _staged
        if self.closed or index in self.offsets:
            return
        try:
            if self.file is None:
                directory = verified_audio._directory()
                if shutil.disk_usage(directory).free < 1024 << 20:
                    self.closed = True
                    return
                self.file = tempfile.TemporaryFile(dir=directory)
            with _budget:
                allowed = _staged + len(data) <= _LIMIT
                if allowed:
                    _staged += len(data)
                    self.offsets[index] = (self.size, len(data))
                    self.size += len(data)
            if not allowed:
                self.close()
                return
            self.file.seek(0, os.SEEK_END)
            if self.file.write(data) != len(data):
                raise OSError('short spool write')
            if len(self.offsets) == self.count:
                self.closed = True
                if not _queue.acquire(blocking=False):
                    self.close()
                    return
                try:
                    _worker.submit(self._finish, extension)
                except RuntimeError:
                    _queue.release()
                    self.close()
        except OSError:
            self.close()

    def _finish(self, extension):
        try:
            with tempfile.TemporaryDirectory(dir=verified_audio._directory()) as directory:
                if shutil.disk_usage(directory).free < self.size * 2 + (512 << 20):
                    return
                path = Path(directory) / ('source.' + extension)
                with path.open('wb') as output:
                    for index in range(self.count):
                        start, size = self.offsets[index]
                        self.file.seek(start)
                        data = self.file.read(size)
                        if len(data) != size:
                            raise ValueError('incomplete spool')
                        if extension == 'aac':
                            # Remove the per-fragment ID3 transport timestamp before joining ADTS.
                            tag = 10 + sum(v << shift for v, shift in zip(data[6:10], (21, 14, 7, 0)))
                            data = data[tag:]
                        output.write(data)
                self.close()
                _publish(self.video, path, self.duration)
        except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
            _log.warning('HLS replay skipped (%s)', type(exc).__name__)
        finally:
            self.close()
            _queue.release()


def new_capture(server, video, durations):
    if (os.getenv('NEATIE_SHARED_AAC_REPLAY') != '1'
            or getattr(server, 'AURALIS_YTDLP_COOKIES_PATH', None)
            or os.getenv('AURALIS_YTDLP_COOKIES_PATH')
            or os.getenv('NEATIE_HLS_CAPTURE', '1') != '1'):
        return None
    return Capture(video, durations)

