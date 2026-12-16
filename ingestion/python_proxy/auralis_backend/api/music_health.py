"""Short-lived Music route health and optional private helper attribution."""
from collections import OrderedDict
import hmac
import secrets
from threading import Lock
from time import monotonic
from uuid import UUID

# These process-local lookup keys never leave the worker. A proof can be
# reused by the extractor without another call to the helper.
_key = secrets.token_bytes(32)
_labels = OrderedDict()
_lock = Lock()


def _lookup_key(proof):
    return hmac.digest(_key, proof.encode(), 'sha256')


def observe_generation(proof, label):
    """Called only by the optional diagnostic plugin. Ignore unknown labels."""
    if not isinstance(label, str) or not isinstance(proof, str) or not proof:
        return
    try:
        uid = UUID(label)
    except ValueError:
        return
    if uid.version != 4:
        return
    key = _lookup_key(proof)
    with _lock:
        _labels[key] = (monotonic() + 900, uid.hex)
        _labels.move_to_end(key)
        if len(_labels) > 512:
            _labels.popitem(last=False)


def generation_for(proof):
    if not isinstance(proof, str) or not proof:
        return None
    with _lock:
        expiry, label = _labels.get(_lookup_key(proof), (0, None))
        return label if expiry > monotonic() else None


class MusicHealth:
    """Bounded, advisory state. Never marks a recording unplayable."""

    def __init__(self, clock=monotonic):
        self._clock = clock
        self._lock = Lock()
        self._denials = OrderedDict()

    def record(self, route, generation, recording, *, denied):
        now = self._clock()
        with self._lock:
            key = (route, generation)
            if not denied:
                self._denials.pop(key, None)
                return
            expiry, tracks = self._denials.get(key, (0, set()))
            if expiry <= now:
                expiry, tracks = now + 60, set()
            if len(tracks) < 2:
                tracks.add(recording)
            self._denials[key] = (expiry, tracks)
            self._denials.move_to_end(key)
            if len(self._denials) > 32:
                self._denials.popitem(last=False)

    def pressure(self, route):
        # The generation is unknown until extraction. Count distinct tracks
        # within one generation, never combine unrelated generations.
        with self._lock:
            now = self._clock()
            return max((len(tracks) for (owner, _), (expiry, tracks)
                        in self._denials.items() if owner == route and expiry > now),
                       default=0)


def for_server(server):
    # Workers and isolated app instances must not share negative signals.
    with _lock:
        state = getattr(server, '_music_health', None)
        if state is None:
            state = server._music_health = MusicHealth()
        return state
