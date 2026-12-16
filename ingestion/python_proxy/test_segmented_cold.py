"""Offline invariants for the opt-in segmented playback route."""
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from requests import HTTPError

from auralis_backend.api import stream_hls as hls
from auralis_backend.api.acquisition_budget import successor_request

URL = 'https://example.googlevideo.com/audio/index.m3u8'
TAG = b'ID3\x03' + bytes(6) + b'\xff\xf1' + bytes(2048)
TS = (b'G' + bytes(187)) * 2


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    monkeypatch.setenv('NEATIE_DEMAND_DRIVEN', '1')
    monkeypatch.setattr(hls, 'shared_admission', lambda **_: None)
    monkeypatch.setattr(hls, '_sessions', hls.OrderedDict())


def start(background=False):
    return hls.start(None, 'abcdef12345', 'next-123-1', background, 10, lambda a, b: a != b)


def test_playlist():
    raw = b'#EXTM3U\n#EXTINF:6.5,\na.aac\n#EXTINF:3.5,\nb.aac\n#EXT-X-ENDLIST'
    times, urls = hls.parse_playlist(URL, raw)
    assert times == (6.5, 3.5)
    assert urls[1] == URL.replace('index.m3u8', 'b.aac')


@pytest.mark.parametrize('entry', ['https://badgooglevideo.com/a', 'http://example.googlevideo.com/a',
                                    '//127.0.0.1/a', 'https://foo.googlevideo.com@localhost/a',
                                    '#EXT-X-KEY:METHOD=AES-128\na', '#EXT-X-MAP:URI="u"\na', ''])
def test_invalid_entry(entry):
    with pytest.raises(ValueError):
        hls.parse_playlist(URL, f'#EXTM3U\n#EXTINF:10,\n{entry}\n#EXT-X-ENDLIST'.encode())


@pytest.mark.parametrize('fragment,extension', [(TS, 'ts'), (TAG, 'aac')])
def test_replay_retains_first_segment_and_hides_upstream(monkeypatch, fragment, extension):
    calls = []
    monkeypatch.setattr(hls, '_load', lambda *_: ((6, 4), [URL, URL], {}))
    monkeypatch.setattr(hls, '_read', lambda *_: calls.append(1) or fragment)
    first = start().headers['location']
    token = hls.PART.fullmatch(first)[1]
    assert start().headers['location'] == first
    manifest = hls.serve(None, token, 'index.m3u8').body
    assert b'googlevideo' not in manifest
    assert hls.serve(None, token, f'0.{extension}').body == fragment
    assert len(calls) == 1
    with pytest.raises(HTTPException) as err:
        hls.serve(None, token, f'2.{extension}')
    assert err.value.status_code == 404


def test_bad_background_read_does_not_pin_or_block_foreground(monkeypatch):
    monkeypatch.setattr(hls, '_load', lambda *_: ((10,), [URL], {}))
    reads = iter([b'invalid', TAG])
    monkeypatch.setattr(hls, '_read', lambda *_: next(reads))
    with pytest.raises(HTTPException) as err:
        start(True)
    assert err.value.status_code == 503
    with successor_request(True):
        assert start(True) is None
    assert not hls._sessions
    assert start().status_code == 302


def test_restricted_track_is_not_retried(monkeypatch):
    def restricted(*_):
        raise ValueError('Sign in to confirm your age')
    monkeypatch.setattr(hls, '_load', restricted)
    with pytest.raises(HTTPException) as err:
        start()
    assert err.value.status_code == 403
    assert not hls._sessions


@pytest.mark.parametrize('changed', [False, True])
def test_midstream_renewal_requires_unchanged_timing(monkeypatch, changed):
    paths = []
    def read(server, url, *args):
        paths.append(url)
        if url == URL:
            raise HTTPError(response=SimpleNamespace(status_code=403))
        return TAG
    monkeypatch.setattr(hls, '_read', read)
    monkeypatch.setattr(hls, '_load', lambda *_: ((9 if changed else 10,), [URL+'2'], {}))
    item = hls.Session('abcdef12345', (10,), [URL], {})
    if changed:
        with pytest.raises(ValueError):
            item.segment(None, 0)
        assert len(paths) == 1
    else:
        assert item.segment(None, 0) == TAG
        assert paths == [URL, URL+'2']




def redirect_server(locations):
    import io
    from requests import Response

    calls = []

    def get(url, **kwargs):
        assert kwargs['allow_redirects'] is False
        calls.append((url, kwargs['headers']))
        reply = Response()
        reply.raw = io.BytesIO(TAG)
        reply.status_code = 200
        if locations:
            reply.status_code = 302
            reply.headers['Location'] = locations.pop(0)
        return reply

    return SimpleNamespace(upstream_http=SimpleNamespace(get=get)), calls


def test_redirect_uses_final_base_and_only_safe_headers():
    server, calls = redirect_server(['https://b.googlevideo.com/v/list', 'next'])
    base, data = hls._fetch(server, URL, {'Cookie': 'private', 'Authorization': 'private',
                                          'User-Agent': 'test'}, 4096)
    assert data == TAG and base == 'https://b.googlevideo.com/v/next'
    assert calls[1][1] == calls[2][1] == {'User-Agent': 'test'}


@pytest.mark.parametrize('target', ['https://localhost/', 'http://b.googlevideo.com/',
                                    '//other.com/', 'https://a.googlevideo.com:444/',
                                    'https://test@b.googlevideo.com/', ''])
def test_redirect_denied_before_next_request(target):
    server, calls = redirect_server([target])
    with pytest.raises(ValueError):
        hls._read(server, URL, {}, 4096)
    assert len(calls) == 1


def test_redirect_loop_is_bounded():
    server, calls = redirect_server([URL] * 4)
    with pytest.raises(ValueError):
        hls._read(server, URL, {}, 4096)
    assert len(calls) == 3
