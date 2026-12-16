import struct
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from auralis_backend.api import stream_longform as hls


def box(tag, payload):
    return struct.pack('>I4s', len(payload)+8, tag) + payload


def sample():
    init = box(b'ftyp', b'dash') + box(b'moov', b'mvexmp4a')
    # Full box flags, track, timescale, earliest presentation, first offset, count.
    index = struct.pack('>IIIIIHH', 0, 1, 1000, 0, 0, 0, 2)
    index += struct.pack('>III', 24, 9900, 0) * 2
    return init + box(b'sidx', index) + box(b'moof', bytes(16)) * 2


def test_index_is_bounded_and_exact():
    data = sample()
    mix = hls.parse_mix('id', {}, data, len(data))
    assert mix.duration == 19.8
    assert mix.parts == [(len(data)-48, 24, 9.9), (len(data)-24, 24, 9.9)]
    for invalid in (data[:-1], data + b'x', data.replace(b'sidx', b'free'),
                    data.replace(b'mp4a', b'xxxx'), data[:12]):
        with pytest.raises(ValueError):
            hls.parse_mix('id', {}, invalid, len(invalid))


def test_private_playlist_and_ranges(monkeypatch):
    monkeypatch.setattr(hls, '_sessions', hls.OrderedDict())
    data = sample()
    mix = hls.parse_mix('id', {'url': 'private-provider'}, data, len(data))
    token, name = hls.PART.fullmatch(hls.start_mix(mix).headers['location']).groups()
    playlist = hls.serve_part(None, token, name, None)
    assert b'private-provider' not in playlist.body
    assert playlist.body.count(b'.ts') == 2
    assert b'#EXT-X-TARGETDURATION:10' in playlist.body
    monkeypatch.setattr(hls, '_fragment', lambda server, mix, off, size: data[off:off+size])
    monkeypatch.setattr(hls, '_transport_stream', lambda mix, fragment: fragment)
    request = SimpleNamespace(headers={'range': 'bytes=4-7'})
    part = hls.serve_part(None, token, '1.ts', request)
    assert part.status_code == 206 and part.body == b'moof'
    for bad_token, bad_part, status in [(token, '2.ts', 404), ('missing', '0.ts', 410)]:
        with pytest.raises(HTTPException) as error:
            hls.serve_part(None, bad_token, bad_part, request)
        assert error.value.status_code == status


def test_expiry_requires_matching_index(monkeypatch):
    data = sample()
    mix = hls.parse_mix('id', {'url': 'old'}, data, len(data))
    fresh = {'url': 'new'}
    prefix = {'bytes': data, 'total_length': len(data)}
    monkeypatch.setattr(hls, 'refresh_stream_info', lambda *_: fresh)
    monkeypatch.setattr(hls, 'get_cached_stream_chunk', lambda *_: prefix)
    monkeypatch.setattr(hls, 'stream_chunk_matches', lambda *_: True)
    prefix['bytes'] = data.replace(b'mp4a', b'xxxx')
    with pytest.raises(HTTPException) as error:
        hls._renew(None, mix, mix.info)
    assert error.value.status_code == 410
    assert mix.info['url'] == 'old'
    prefix['bytes'] = data
    hls._renew(None, mix, mix.info)
    assert mix.info is fresh
