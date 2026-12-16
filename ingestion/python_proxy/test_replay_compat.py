"""Saved AAC must initialize in a browser, even when FFmpeg can guess missing data."""
import asyncio
import shutil
import subprocess
import time

import pytest
from starlette.requests import Request

from auralis_backend.api import hls_capture, stream_runtime as rt, stream_longform
from auralis_backend.api.mp4_audio import check_replay_header, restore_fragmented_replay
from auralis_backend.api.stream_verified_audio import VerifiedAudioCache
from test_cached_aac import audio
from test_saved_playback import saved, read

pytestmark = pytest.mark.skipif(not (shutil.which('ffmpeg') and shutil.which('ffprobe')),
                                reason='Requires FFmpeg')


def ffmpeg(*args):
    return subprocess.check_output(['ffmpeg', '-nostdin', '-v', 'error', '-xerror', *args],
                                   timeout=45)


def test_missing_descriptor_repaired_without_changing_audio(tmp_path):
    src = tmp_path / 'source.aac'
    broken = tmp_path / 'legacy.mp4'
    fixed = tmp_path / 'new.mp4'
    ffmpeg('-f', 'lavfi', '-i', 'sine=duration=7', '-ac', '2', '-c:a', 'aac', str(src))
    ffmpeg('-i', str(src), '-map', '0:a:0', '-c:a', 'copy', '-bsf:a', 'aac_adtstoasc',
           '-movflags', '+dash+global_sidx+skip_trailer+default_base_moof',
           '-frag_duration', '5000000', str(broken))
    restored, _, _ = restore_fragmented_replay(broken.read_bytes(), tmp_path, 7)
    hls_capture._verify(src, fixed, 7)
    for path in (fixed, restored):
        check_replay_header(path.read_bytes())
        assert ffmpeg('-i', str(path), '-f', 'hash', '-') == ffmpeg('-i', str(src), '-f', 'hash', '-')
    assert b'moof' not in restored.read_bytes()[:2048]


def get_request(session, byte_range='bytes=0-1'):
    return Request({'type':'http', 'method':'GET',
        'query_string':f'preferred_cached_variant=aac-v1&playback_session={session}&hls=native'.encode(),
        'headers':[(b'user-agent', b'iPhone'), (b'range',byte_range.encode())]})


@pytest.mark.parametrize('seconds', [12.8, 17.3, 31.95])
def test_cached_apple_start_seek_and_restart(saved, monkeypatch, tmp_path, seconds):
    server, cache = saved
    monkeypatch.setenv('NEATIE_VERIFIED_REPLAY_DIR', str(tmp_path / 'disk'))
    monkeypatch.delenv('NEATIE_VERIFIED_R2_CACHE', raising=False)
    monkeypatch.delenv('AURALIS_YTDLP_COOKIES_PATH', raising=False)
    monkeypatch.setattr(stream_longform, '_sessions', stream_longform.OrderedDict())
    pool = VerifiedAudioCache()
    monkeypatch.setattr(rt, 'verified_audio', pool)
    src = tmp_path / 'source.webm'
    ffmpeg('-f', 'lavfi', '-i', f'sine=duration={seconds}', '-ac', '2', '-c:a', 'libopus', str(src))
    head = audio('opus-v1', content_length=src.stat().st_size)
    head['metadata']['duration'] = str(seconds)
    cache.head_variant.side_effect = lambda key, fmt: head if fmt == 'opus-v1' else None
    cache.iter_object.side_effect = lambda *a, **kw: iter([src.read_bytes()])
    key = 'saUDFU8xv3Y'
    response = rt._proxy_stream(server, key, get_request('play'))
    if response.status_code == 302:
        index = response.headers['location']
        assert rt._proxy_stream(server, key, get_request('play')).headers['location'] == index
        manifest = rt._playback_stream(server, index, get_request('part')).body.decode()
        parts = [line for line in manifest.splitlines() if line.endswith('.ts')]
        assert len(parts) >= 3
        def get(name, bounds='bytes=0-'):
            return rt._playback_stream(server, name, get_request('part', bounds)).body
        first = get(parts[0])
        assert get(parts[0], 'bytes=0-1') == first[:2]
        last = get(parts[-1])
        assert get(parts[-1], 'bytes=10-109') == last[10:110]
        ts = tmp_path / 'out.ts'
        ts.write_bytes(b''.join(get(name) for name in parts))
        ffmpeg('-i', str(ts), '-f', 'null', '-')
    else:
        assert response.status_code == 206
        asyncio.run(read(response))
    end = time.monotonic() + 12
    while not pool.disk._path(key).exists() and time.monotonic() < end:
        time.sleep(0.05)
    pool.publisher.shutdown(wait=True)
    restarted = VerifiedAudioCache()
    item = restarted.find(key)
    assert item is not None and abs(item.duration - seconds) < .2
    assert cache.iter_object.call_count == 1
