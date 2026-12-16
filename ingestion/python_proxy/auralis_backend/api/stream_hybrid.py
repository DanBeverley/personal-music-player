"""Feed startup and full verification from the same pinned audio response."""
from collections import OrderedDict
from concurrent.futures import Future, ThreadPoolExecutor
from contextvars import copy_context
from tempfile import TemporaryFile
from threading import BoundedSemaphore, Condition, Lock

from . import stream_longform
from .stream_verified_audio import MAX_AUDIO_BYTES

_workers = ThreadPoolExecutor(max_workers=2, thread_name_prefix='hybrid')
_slots = BoundedSemaphore(2)
_files = OrderedDict()
_lock = Lock()
_BUDGET = 3 * MAX_AUDIO_BYTES


class Recording:
    """Raw offsets stay valid even when normalization rewrites the replay file."""

    def __init__(self, size):
        self.size = size
        self.file = TemporaryFile()
        self.available = 0
        self.done = False
        self.changed = Condition()

    def append(self, block):
        with self.changed:
            if self.available + len(block) > self.size:
                raise ValueError('recording exceeded declared length')
            self.file.seek(self.available)
            self.file.write(block)
            self.available += len(block)
            self.changed.notify_all()

    def finish(self):
        with self.changed:
            self.done = True
            self.changed.notify_all()

    def read(self, offset, length):
        end = offset + length
        with self.changed:
            self.changed.wait_for(lambda: self.available >= end or self.done, timeout=5)
            if self.available < end:
                return None
            self.file.seek(offset)
            return self.file.read(length)


def _retain(recording):
    # Only keep a bounded set of original fragment files. Sessions hold a key,
    # never a file handle, and can still use pinned range delivery on eviction.
    key = object()
    with _lock:
        while _files and sum(item.size for item in _files.values()) + recording.size > _BUDGET:
            _files.popitem(last=False)
        _files[key] = recording
    def read(offset, length):
        with _lock:
            current = _files.get(key)
            if current:
                _files.move_to_end(key)
        return current.read(offset, length) if current else None
    return read


def tee(mix, chunks, first):
    recording = Recording(mix.total)
    offset, length, _ = mix.parts[0]
    try:
        for block in chunks:
            recording.append(block)
            if not first.done() and recording.available >= offset + length:
                fragment = recording.read(offset, length)
                if fragment[4:8] == b'moof':
                    mix.read_local = _retain(recording)
                    first.set_result(mix)
            yield block
        if recording.available != mix.total:
            raise ValueError('truncated recording')
    finally:
        recording.finish()
        chunks.close()


def prepare(video_id, verify):
    """Return at the first complete fragment, keeping the existing owner active."""
    if not _slots.acquire(blocking=False):
        return verify(None)
    first = Future()

    def work():
        try:
            item = verify(first)
            if not first.done():
                first.set_result(item)
        except Exception as exc:
            if not first.done():
                first.set_exception(exc)
            else:
                print(f'[EBB:hybrid] video={video_id} verification={type(exc).__name__}', flush=True)
        finally:
            _slots.release()

    try:
        _workers.submit(copy_context().run, work)
    except RuntimeError:
        _slots.release()
        return verify(None)
    result = first.result(timeout=85)
    if isinstance(result, stream_longform.Mix):
        raise stream_longform.IndexedAudio(result)
    return result
