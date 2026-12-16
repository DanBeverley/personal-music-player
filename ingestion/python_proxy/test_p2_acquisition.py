import os
from types import SimpleNamespace

import pytest

from auralis_backend.api import acquisition_metrics as metrics, acquisition_budget as budget
from auralis_backend.api.replay_store import ReplayStore


def test_fragment_window(monkeypatch):
    current = SimpleNamespace(monotonic=lambda: 100)
    monkeypatch.setattr(metrics, 'time', current)
    window = metrics.SegmentWindow(5)
    window.put(('a', 1), b'123')
    window.put(('a', 2), b'45')
    assert window.get(('b', 1)) is None
    assert window.get(('a', 1)) == b'123'
    window.put(('b', 1), b'67')
    assert window.used == 5 and window.get(('a', 2)) is None
    current.monotonic = lambda: 401
    assert window.get(('a', 1)) is None and window.used == 2


def test_hot_track_survives_eviction_without_ttl_extension(tmp_path, monkeypatch):
    monkeypatch.setenv('NEATIE_REPLAY_MIB', '999999')
    store = ReplayStore(tmp_path, 10)
    assert store.budget == 1024 << 20
    item = SimpleNamespace(path=tmp_path / 'src', size=2, duration=5)
    item.path.write_bytes(b'aa')
    store.budget = 2 * (store.header.size + 2)
    assert store.save('A', item) and store.save('B', item)
    import time
    old = time.time() - 3600
    os.utime(store._path('A'), (old, old))
    os.utime(store._path('B'), (old+1, old+1))
    original = store._path('A').read_bytes()
    assert store.restore('A', tmp_path)
    assert store._path('A').read_bytes() == original
    assert store.save('C', item)
    assert store._path('A').exists() and not store._path('B').exists()
    store.ttl = 0
    assert store.restore('A', tmp_path) is None


def test_safe_verification_counter(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv('NEATIE_DEMAND_DRIVEN', '1')
    monkeypatch.setenv('NEATIE_ACQUISITION_BUDGET', str(tmp_path / 'db'))
    with pytest.raises(ValueError):
        with budget.acquisition(foreground=True):
            raise ValueError('not a bot, secret provider URL')
    msg = capsys.readouterr().out
    assert 'verification' in msg and 'secret' not in msg

